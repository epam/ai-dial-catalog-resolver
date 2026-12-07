"""Locate and obtain the models catalog named by the config's `catalog` section.

Three source kinds, picked by `catalog.source` or inferred from the location:

  local    a directory next to the consumer repo, used as-is, never fetched
  git      an HTTPS repository, fetched at a branch, tag or commit SHA
  archive  an HTTPS link to a .zip / .tar.gz / .tgz

Remote catalogs land in a temporary directory that is removed when the run
ends. Git is spoken by dulwich, a pure-Python implementation, so no `git`
executable is needed on the machine or in the Docker image. SSH is deliberately
unsupported, and so is plain HTTP, so a token is never sent in clear text.

Everything here fails loudly with CatalogError, and no message ever carries the
token or credentials embedded in a URL.
"""

from __future__ import annotations

import contextlib
import os
import pathlib
import re
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

SOURCES = ("local", "git", "archive")
ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz")

# Schemes a remote location may use. A module constant so tests can serve a
# fixture repo from localhost without a certificate; nothing else changes it.
SECURE_SCHEMES = ("https",)

_SCP_LIKE = re.compile(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+:")
_SHA = re.compile(r"[0-9a-fA-F]{40}\Z")
_USERINFO = re.compile(r"(://)[^/@\s]+@")


class CatalogError(Exception):
    """A fatal, user-facing problem locating or fetching the catalog."""


def mask_url(text):
    """Hide credentials embedded in any URL inside `text`."""
    return _USERINFO.sub(r"\1***@", text)


def _scrub(text, secrets):
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return mask_url(text)


# ---------------------------------------------------------------------------
# Source selection
# ---------------------------------------------------------------------------


def infer_source(location, source=None):
    """Return "local", "git" or "archive" for a location, or raise.

    An explicit `source` wins over inference but never over the transport
    rules: a remote location must be HTTPS whatever kind it is.
    """
    if source is not None and source not in SOURCES:
        raise CatalogError(
            f"catalog.source {source!r} is not supported; use one of: "
            + ", ".join(SOURCES)
        )

    scheme = urllib.parse.urlsplit(location).scheme.lower()
    if location.lower().startswith("ssh://") or (
        _SCP_LIKE.match(location) and "://" not in location
    ):
        raise CatalogError(
            f"catalog.location {mask_url(location)!r}: SSH is not supported, "
            "use the HTTPS URL of the repository"
        )
    if scheme and len(scheme) > 1:  # a one-letter "scheme" is a Windows drive
        if scheme not in SECURE_SCHEMES:
            raise CatalogError(
                f"catalog.location {mask_url(location)!r}: only https:// is "
                f"supported (got {scheme}://), so a token is never sent in clear text"
            )
        remote = True
    else:
        remote = False

    if source == "local" and remote:
        raise CatalogError(
            f"catalog.source is local but catalog.location {mask_url(location)!r} "
            "is a URL"
        )
    if source in ("git", "archive") and not remote:
        raise CatalogError(
            f"catalog.source is {source} but catalog.location {location!r} "
            "is not an https:// URL"
        )
    if source:
        return source
    if not remote:
        return "local"
    path = urllib.parse.urlsplit(location).path.lower()
    return "archive" if path.endswith(ARCHIVE_SUFFIXES) else "git"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def open_catalog(location, ref, source, token_env, token_env_explicit, project_root):
    """Yield the catalog root directory, fetching it first when it is remote.

    `location`, `ref` are already env-expanded. The token is read here, only
    for remote sources: a configured `token_env` that is unset is an error,
    the default one being unset just means an anonymous request.
    """
    kind = infer_source(location, source)

    if kind == "local":
        root = (pathlib.Path(project_root) / location).resolve()
        if root.is_file():
            raise CatalogError(
                f"catalog.location {location!r} is a file; a local location "
                "must be a directory"
            )
        if not root.is_dir():
            raise CatalogError(f"catalog directory not found: {root}")
        yield root
        return

    token = os.environ.get(token_env)
    if token_env_explicit and token is None:
        raise CatalogError(f"env var ${token_env} (catalog.tokenEnv) is not set")
    token = token or None

    with tempfile.TemporaryDirectory(prefix="dial-catalog-") as tmp:
        target = pathlib.Path(tmp) / "catalog"
        target.mkdir()
        if kind == "git":
            fetch_git(location, ref, token, target)
            root = target
        else:
            fetch_archive(location, token, target)
            root = _unwrap(target)
        yield root.resolve()


# ---------------------------------------------------------------------------
# Git
# ---------------------------------------------------------------------------


def _git_wants(refs, ref):
    """Pick the object to fetch for `ref` out of the remote's advertised refs."""
    wanted = ref.encode()
    for name in (
        b"refs/tags/" + wanted + b"^{}",  # annotated tag, peeled to its commit
        b"refs/heads/" + wanted,
        b"refs/tags/" + wanted,
    ):
        if name in refs:
            return refs[name]
    if _SHA.match(ref):
        return ref.lower().encode()
    return None


def _git_username(token):
    """Basic-auth username for `token`; None when anonymous.

    GitHub (personal access tokens, fine-grained tokens, the Actions
    `GITHUB_TOKEN`) accepts any non-empty username, so `x-access-token` is used.
    GitLab accepts its CI job token only with the username `gitlab-ci-token`, so
    that is used when the token's value equals `CI_JOB_TOKEN`. The comparison is by
    value, so it works whatever variable carries the token. `CI_JOB_TOKEN` is
    never sent on its own: an unset token variable stays anonymous.
    """
    if not token:
        return None
    if token == os.environ.get("CI_JOB_TOKEN"):
        return "gitlab-ci-token"
    return "x-access-token"


def fetch_git(url, ref, token, target):
    """Check out `url` at `ref` (branch, tag or SHA) into `target`, without .git."""
    from dulwich import client, index, objects, repo

    secrets = [token]

    chosen = {}

    def determine_wants(refs, depth=None):
        sha = _git_wants(refs, ref)
        chosen["sha"] = sha
        return [] if sha is None else [sha]

    def full_wants(refs, depth=None):
        sha = _git_wants(refs, ref)
        chosen["sha"] = sha
        return [] if sha is None else list(dict.fromkeys(refs.values()))

    git_dir = pathlib.Path(target)
    try:
        local = repo.Repo.init(str(git_dir))
        try:
            transport, path = client.get_transport_and_path(
                url,
                quiet=True,
                username=_git_username(token),
                password=token,
            )
            try:
                transport.fetch(path, local, determine_wants=determine_wants, depth=1)
            except Exception:
                if chosen.get("sha") is None:
                    raise
                # Shallow fetch by SHA is server-dependent: take everything.
                transport.fetch(path, local, determine_wants=full_wants)
            sha = chosen.get("sha")
            if sha is None:
                raise CatalogError(
                    f"ref {ref!r} not found in {mask_url(url)}: "
                    "expected a branch, tag or full commit SHA"
                )
            try:
                commit = local[sha]
                while isinstance(commit, objects.Tag):
                    commit = local[commit.object[1]]
            except KeyError:
                raise CatalogError(
                    f"ref {ref!r} not found in {mask_url(url)}: "
                    "the server did not provide that commit"
                ) from None
            index.build_index_from_tree(
                local.path, local.index_path(), local.object_store, commit.tree
            )
        finally:
            local.close()
    except CatalogError:
        raise
    except Exception as error:  # noqa: BLE001 - dulwich raises many types; all are fatal
        raise CatalogError(
            f"cannot fetch {mask_url(url)} at ref {ref!r}: "
            + _scrub(f"{type(error).__name__}: {error}", secrets)
        ) from None
    shutil.rmtree(git_dir / ".git", ignore_errors=True)


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------


class _SameHostRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but only over HTTPS and never leak the token off-host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = urllib.parse.urlsplit(newurl)
        if new.scheme.lower() not in SECURE_SCHEMES:
            raise urllib.error.URLError(f"redirect to non-HTTPS URL {mask_url(newurl)}")
        request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if (
            request is not None
            and new.netloc != urllib.parse.urlsplit(req.full_url).netloc
        ):
            request.remove_header("Authorization")
        return request


def download(url, token, destination):
    """Download `url` to the file `destination`, over HTTPS only.

    Shared by every remote fetch that is a single file. A token, when given, is
    sent as a bearer token to the original host only.
    """
    secrets = [token]
    request = urllib.request.Request(url)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    opener = urllib.request.build_opener(_SameHostRedirects)

    try:
        with (
            opener.open(request, timeout=60) as response,
            pathlib.Path(destination).open("wb") as out,
        ):
            shutil.copyfileobj(response, out)
    except urllib.error.HTTPError as error:
        raise CatalogError(
            f"cannot download {mask_url(url)}: HTTP {error.code} {error.reason}"
        ) from None
    except Exception as error:  # noqa: BLE001 - any transport failure is fatal
        raise CatalogError(
            f"cannot download {mask_url(url)}: "
            + _scrub(f"{type(error).__name__}: {error}", secrets)
        ) from None


def fetch_archive(url, token, target):
    """Download `url` and extract it into `target`."""
    archive = pathlib.Path(target).parent / "download"
    path = urllib.parse.urlsplit(url).path.lower()
    try:
        download(url, token, archive)
        if path.endswith(".zip"):
            _extract_zip(archive, target)
        else:
            _extract_tar(archive, target)
    except CatalogError:
        raise
    except (zipfile.BadZipFile, tarfile.TarError, OSError) as error:
        raise CatalogError(
            f"cannot extract {mask_url(url)}: {type(error).__name__}: {error}"
        ) from None
    finally:
        archive.unlink(missing_ok=True)


def _inside(target, name):
    destination = (target / name).resolve()
    return destination == target.resolve() or target.resolve() in destination.parents


def _extract_zip(archive, target):
    target = pathlib.Path(target)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            mode = info.external_attr >> 16
            if (mode & 0o170000) == 0o120000:
                raise CatalogError(f"unsafe archive entry (symlink): {info.filename}")
            if info.filename.startswith(("/", "\\")) or not _inside(
                target, info.filename
            ):
                raise CatalogError(f"unsafe archive entry: {info.filename}")
        zf.extractall(target)


def _extract_tar(archive, target):
    try:
        with tarfile.open(archive) as tf:
            tf.extractall(target, filter="data")
    except tarfile.FilterError as error:
        raise CatalogError(f"unsafe archive entry: {error}") from None


def _unwrap(target):
    """GitHub archives wrap everything in one directory: step into it."""
    entries = list(pathlib.Path(target).iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return pathlib.Path(target)
