"""Push resolved documents to a DIAL Core, for testing and test environments.

The resolver writes files; this module optionally also sends the same resolved
specs to a running Core. It is not a deployer: there is no deletion, no rollback
and no drift detection, and it is not meant for production.

The pieces, in the order a run uses them:

  order(resources)         dependency order, from each kind's `references`
  describe_plan(...)       what a dry run prints
  push(plan, settings)     PUT per resource; the admin apply batch when the
                           server has no per-resource endpoint
  report(result)           the applied / failed / skipped summary

Nothing here reads the config or imports `resolve.py`: the pipeline hands over
`Resource` entries and a `Settings`. Request bodies, headers and the API key
are never put into a message.
"""

import heapq
import http.client
import ipaddress
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace

from . import kinds, terraform

__all__ = [
    "ApplyError",
    "Resource",
    "Result",
    "Settings",
    "check_url",
    "describe_plan",
    "order",
    "push",
    "report",
    "warnings_for",
]

# Kinds that go first when the references leave a choice; the rest follow in
# registry order. Roles and schemas lead because other kinds refer to them.
TIERS = ("CatalogSchema", "Role", "Key", "Model", "Route")

# Core's admin manifest names ApplicationTypeSchema `Schema` and GlobalSettings
# `Settings`.
MANIFEST_KINDS = {"ApplicationTypeSchema": "Schema", "GlobalSettings": "Settings"}

RETRIES = 3
RETRY_STATUSES = frozenset({502, 503, 504})
# An answer that says "no such endpoint": the server cannot take a PUT per
# resource, so the run falls back to the batch.
MISSING_STATUSES = frozenset({404, 405, 501})
BACKOFF_SECONDS = 0.5
LOCAL_HOSTS = frozenset({"localhost", "core", "host.docker.internal"})
APPLY_PATH = "/v1/admin/apply"


class ApplyError(Exception):
    """A fatal, user-facing apply error."""


@dataclass(frozen=True)
class Settings:
    """The `apply` section of the config, validated, plus the dry-run flag."""

    url: str
    api_key: str | None = None
    timeout: float = 30
    insecure: bool = False
    dry_run: bool = False
    # An opaque bearer token (for example a CI OIDC token), instead of api_key.
    bearer_token: str | None = None

    def __post_init__(self):
        if bool(self.api_key) == bool(self.bearer_token):
            raise ApplyError("set exactly one of an API key and a bearer token")

    @property
    def secret(self):
        """The raw credential, for scrubbing it from anything printed."""
        return self.bearer_token or self.api_key

    @property
    def credential_header(self):
        """The (name, value) header that carries the credential."""
        if self.bearer_token:
            return "Authorization", f"Bearer {self.bearer_token}"
        return "Api-Key", self.api_key


@dataclass(frozen=True)
class Resource:
    """One resolved document and where Core keeps it."""

    kind: kinds.Kind
    name: str
    spec: dict
    bucket: str
    path: str
    # Resources of this run this one refers to; filled in by order().
    deps: frozenset = frozenset()

    @property
    def key(self):
        return (self.kind.name, self.name)

    @property
    def label(self):
        return f"{self.kind.name} '{self.name}'"

    @property
    def location(self):
        """`<collection>/<bucket>/<path>`: the URL tail, and the batch name."""
        bucket = urllib.parse.quote(self.bucket, safe="")
        path = urllib.parse.quote(self.path, safe="/")
        return f"{self.kind.collection}/{bucket}/{path}"


@dataclass
class Result:
    applied: list = field(default_factory=list)
    # [(Resource, reason)]
    failed: list = field(default_factory=list)
    skipped: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.failed and not self.skipped


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


def _tier(kind):
    if kind.name in TIERS:
        return TIERS.index(kind.name)
    return len(TIERS) + kinds.KINDS.index(kind)


def _reference_values(spec, attribute):
    """The strings a spec holds under a reference field.

    `Reference.attribute` is the provider's snake_case name, so each top-level
    spec key is compared in that spelling.
    """
    values = []
    for key, value in terraform.flatten_alias_target(spec).items():
        if terraform.camel_to_snake(key) != attribute:
            continue
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, list):
            values.extend(item for item in value if isinstance(item, str))
    return values


def _link_index(resources):
    """{target kind name: {value a reference holds: resource key}}.

    A kind lists the values that name a document weakest first; a stronger one
    replaces a weaker one from another document, as for Terraform links.
    """
    entries = []
    for resource in resources:
        if resource.kind.link_values is None:
            continue
        values = resource.kind.link_values(
            resource.spec,
            resource.name,
            {"bucket": resource.bucket, "path": resource.path},
        )
        entries.append((resource, values))

    index = {}
    for rank in range(max((len(values) for _, values in entries), default=0)):
        for resource, values in entries:
            if rank < len(values) and isinstance(values[rank], str):
                index.setdefault(resource.kind.name, {})[values[rank]] = resource.key
    return index


def _cycle(remaining, deps):
    """One reference cycle among resources that could not be ordered."""
    node = min(remaining)
    path = []
    while node not in path:
        path.append(node)
        node = min(dep for dep in deps[node] if dep in remaining)
    return path[path.index(node) :] + [node]


def order(resources):
    """The resources in push order, each with its `deps` filled in.

    A resource follows every resource of the run it refers to. Among those free
    to go, the kind decides (see TIERS), then the name, so the order is the
    same on every run. A reference to something outside the run is not checked:
    Core may already hold it.
    """
    index = _link_index(resources)
    by_key = {}
    for resource in resources:
        deps = set()
        for reference in resource.kind.references:
            for value in _reference_values(resource.spec, reference.attribute):
                found = reference.locate(value)
                if found is None:
                    continue
                target_kind, key, _ = found
                dep = index.get(target_kind, {}).get(key)
                if dep is not None:
                    deps.add(dep)
        by_key[resource.key] = replace(resource, deps=frozenset(deps))

    waiting = {key: set(resource.deps) for key, resource in by_key.items()}
    dependents = {key: [] for key in by_key}
    for key, deps in waiting.items():
        for dep in deps:
            dependents[dep].append(key)

    def rank(key):
        resource = by_key[key]
        return (_tier(resource.kind), resource.name, key)

    ready = [rank(key) for key, deps in waiting.items() if not deps]
    heapq.heapify(ready)
    ordered = []
    while ready:
        key = heapq.heappop(ready)[-1]
        ordered.append(by_key[key])
        for dependent in dependents[key]:
            waiting[dependent].discard(key)
            if not waiting[dependent]:
                heapq.heappush(ready, rank(dependent))

    if len(ordered) != len(by_key):
        remaining = {key for key in by_key if key not in {r.key for r in ordered}}
        circle = _cycle(remaining, {key: by_key[key].deps for key in remaining})
        raise ApplyError(
            "references form a cycle: "
            + " -> ".join(f"{kind} '{name}'" for kind, name in circle)
        )
    return ordered


# ---------------------------------------------------------------------------
# Plan and report
# ---------------------------------------------------------------------------


def _base(settings):
    return settings.url.rstrip("/")


def describe_plan(plan, settings):
    """The lines a dry run prints: method, URL and the resource, no bodies."""
    base = _base(settings)
    lines = [f"Plan for {base}: {len(plan)} resources, in push order"]
    for resource in plan:
        lines.append(f"  PUT {base}/v1/{resource.location}  # {resource.label}")
    lines.append(
        f"  (a server without these endpoints is sent POST {base}{APPLY_PATH} instead)"
    )
    return lines


def report(result, settings):
    """The applied / failed / skipped summary, as lines."""
    lines = [f"Applied {len(result.applied)} resources to {_base(settings)}"]
    if result.failed:
        lines.append(f"Failed {len(result.failed)}:")
        lines.extend(f"  {r.label}: {reason}" for r, reason in result.failed)
    if result.skipped:
        lines.append(f"Skipped {len(result.skipped)}:")
        lines.extend(f"  {r.label}: {reason}" for r, reason in result.skipped)
    return lines


def warnings_for(settings):
    """Warnings about where the push goes, before anything is sent."""
    parsed = urllib.parse.urlsplit(settings.url)
    warnings = []
    if parsed.scheme == "http" and not _is_local(parsed.hostname):
        warnings.append(
            f"apply.url uses plain http to {parsed.hostname}: the credential and "
            "any secrets in the documents are sent unencrypted"
        )
    if parsed.scheme == "https" and settings.insecure:
        warnings.append("apply.insecure is on: TLS certificates are not verified")
    return warnings


def _is_local(host):
    if host is None:
        return False
    if host in LOCAL_HOSTS or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_url(url):
    """Fail on a URL that is not a plain http(s) address without credentials."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ApplyError("apply.url must be an http:// or https:// URL")
    if parsed.username or parsed.password:
        raise ApplyError(
            "apply.url must not hold credentials; use apply.apiKey or apply.bearerToken"
        )


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the credential header would go with it."""

    def redirect_request(self, *args, **kwargs):
        return None


class _Unreachable(Exception):
    """The server could not be reached, even after retries."""


def _opener(settings):
    handlers = [_NoRedirect()]
    if settings.insecure:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers)


def _send(opener, settings, method, url, payload, sleep):
    """One request, retried on connection errors and 502/503/504 only.

    Returns `(status, body bytes)`; any other HTTP status is the caller's to
    judge. Raises _Unreachable when the server cannot be reached.
    """
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(RETRIES + 1):
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                settings.credential_header[0]: settings.credential_header[1],
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        last = attempt == RETRIES
        try:
            with opener.open(request, timeout=settings.timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            body = error.read()
            if error.code in RETRY_STATUSES and not last:
                sleep(BACKOFF_SECONDS * 2**attempt)
                continue
            return error.code, body
        except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
            if last:
                raise _Unreachable(_describe_error(error)) from None
            sleep(BACKOFF_SECONDS * 2**attempt)
    raise AssertionError("unreachable")


def _describe_error(error):
    reason = getattr(error, "reason", error)
    return f"{type(reason).__name__}: {reason}" if reason else type(error).__name__


def _detail(body, settings):
    """A short, single-line reason from a response body, key removed."""
    text = body.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        text = str(parsed.get("error") or parsed.get("message") or text)
    text = " ".join(text.split()).replace(settings.secret, "***")
    return text[:200]


def _failure(status, body, settings):
    detail = _detail(body, settings)
    return f"HTTP {status}" + (f": {detail}" if detail else "")


# ---------------------------------------------------------------------------
# Push
# ---------------------------------------------------------------------------


def push(plan, settings, sleep=time.sleep):
    """Send an ordered plan to Core and return what happened to each resource.

    Each resource is a `PUT`, which creates or updates. A failure does not stop
    the run: everything independent of it is still pushed, and everything that
    depends on it, directly or not, is skipped. The one exception is a server
    that cannot be reached, which skips what is left. If the first request is
    answered as a missing endpoint, the whole plan goes through the admin apply
    batch instead.
    """
    opener = _opener(settings)
    base = _base(settings)
    result = Result()
    lost = {}
    first = True
    for position, resource in enumerate(plan):
        blocked = next((dep for dep in sorted(resource.deps) if dep in lost), None)
        if blocked is not None:
            reason = f"depends on {blocked[0]} '{blocked[1]}', which was not applied"
            result.skipped.append((resource, reason))
            lost[resource.key] = reason
            continue
        try:
            status, body = _send(
                opener,
                settings,
                "PUT",
                f"{base}/v1/{resource.location}",
                resource.spec or {},
                sleep,
            )
        except _Unreachable as error:
            result.failed.append((resource, f"cannot reach Core ({error})"))
            lost[resource.key] = "failed"
            for later in plan[position + 1 :]:
                result.skipped.append((later, "Core cannot be reached"))
            return result
        if first and status in MISSING_STATUSES:
            return _push_batch(plan, settings, opener, sleep)
        first = False
        if 200 <= status < 300:
            result.applied.append(resource)
        else:
            result.failed.append((resource, _failure(status, body, settings)))
            lost[resource.key] = "failed"
    return result


def _push_batch(plan, settings, opener, sleep):
    """Send every resource in one `POST /v1/admin/apply` and read the verdicts."""
    manifests = [
        {
            "kind": MANIFEST_KINDS.get(resource.kind.name, resource.kind.name),
            "name": resource.location,
            "spec": resource.spec or {},
        }
        for resource in plan
    ]
    result = Result()
    try:
        status, body = _send(
            opener,
            settings,
            "POST",
            f"{_base(settings)}{APPLY_PATH}",
            {"manifests": manifests},
            sleep,
        )
    except _Unreachable as error:
        reason = f"cannot reach Core ({error})"
        result.failed.extend((resource, reason) for resource in plan)
        return result

    try:
        entries = json.loads(body.decode("utf-8")).get("results")
    except ValueError, AttributeError:
        entries = None
    if not isinstance(entries, list):
        reason = _failure(status, body, settings)
        result.failed.extend((resource, reason) for resource in plan)
        return result

    verdicts = {
        entry.get("entityId"): entry for entry in entries if isinstance(entry, dict)
    }
    for resource in plan:
        entry = verdicts.get(resource.location, {})
        verdict = entry.get("status")
        if verdict in ("APPLIED", "APPLIED_INVALID"):
            result.applied.append(resource)
        elif verdict == "SKIPPED":
            result.skipped.append((resource, "skipped by Core"))
        else:
            reason = _detail((entry.get("error") or "").encode(), settings)
            result.failed.append((resource, reason or f"HTTP {status}"))
    return result
