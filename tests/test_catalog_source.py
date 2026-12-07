"""Catalog location and fetching: local, git over HTTPS, archives.

Remote sources are served from localhost over plain HTTP, so the tests flip
catalog_source.SECURE_SCHEMES; the production rule (HTTPS only) has its own
tests. The git server is dulwich's own WSGI app and no test needs a `git`
executable -- one runs with PATH emptied to prove the resolver doesn't either.
"""

import functools
import http.server
import io
import pathlib
import sys
import tarfile
import threading
import wsgiref.simple_server
import zipfile
from typing import ClassVar

import pytest
from dulwich import porcelain
from dulwich.server import FileSystemBackend
from dulwich.web import HTTPGitApplication

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import catalog_source
import resolve

FIXTURES = ROOT / "tests/fixtures"

TOKEN = "s3cr3t-token-value"


@pytest.fixture(autouse=True)
def allow_http(monkeypatch):
    monkeypatch.setattr(catalog_source, "SECURE_SCHEMES", ("https", "http"))


class _Backend(FileSystemBackend):
    """FileSystemBackend, tolerating the leading slash of an HTTP request path."""

    def open_repository(self, path):
        if isinstance(path, bytes):
            path = path.decode()
        return super().open_repository(path.lstrip("/"))


class _Quiet(wsgiref.simple_server.WSGIRequestHandler):
    def log_message(self, *args):
        pass


def _serve(server):
    thread = threading.Thread(
        target=functools.partial(server.serve_forever, poll_interval=0.01), daemon=True
    )
    thread.start()
    return server


@pytest.fixture
def git_server(tmp_path):
    """Serve every repo under tmp_path/srv, recording Authorization headers."""
    served = tmp_path / "srv"
    served.mkdir()
    seen = []
    app = HTTPGitApplication(_Backend(str(served)))

    def wrapper(environ, start_response):
        seen.append(environ.get("HTTP_AUTHORIZATION"))
        return app(environ, start_response)

    server = wsgiref.simple_server.make_server(
        "127.0.0.1", 0, wrapper, handler_class=_Quiet
    )
    _serve(server)
    yield {
        "root": served,
        "seen": seen,
        "url": lambda name: f"http://127.0.0.1:{server.server_port}/{name}",
    }
    server.shutdown()


def make_repo(path, files, tag=None, annotated=False):
    """Create a repo with one commit holding `files`; return the commit sha."""
    path.mkdir(parents=True)
    repo = porcelain.init(str(path))
    for name, text in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        porcelain.add(repo, [str(target)])
    sha = porcelain.commit(repo, message=b"c", author=b"t <t@x>", committer=b"t <t@x>")
    repo.refs[b"refs/heads/master"] = sha
    if tag:
        porcelain.tag_create(
            repo,
            tag,
            author=b"t <t@x>" if annotated else None,
            message=b"tag" if annotated else None,
            annotated=annotated,
        )
    repo.close()
    return sha.decode()


def fetch(url, ref="master", token=None, tmp_path=None):
    with catalog_source.open_catalog(
        url, ref, None, "CATALOG_TOKEN", False, tmp_path or pathlib.Path(".")
    ) as root:
        return {
            str(p.relative_to(root)): p.read_text()
            for p in root.rglob("*")
            if p.is_file()
        }


# --- source selection -------------------------------------------------------


@pytest.mark.parametrize(
    "location, source, expected",
    [
        ("../models-catalog", None, "local"),
        ("https://git.example.com/team/catalog.git", None, "git"),
        ("https://x.example.com/c-1.0.zip", None, "archive"),
        ("https://x.example.com/c-1.0.tar.gz?sig=1", None, "archive"),
        ("https://x.example.com/c-1.0.tgz", None, "archive"),
        ("https://x.example.com/c.zip", "git", "git"),
        ("../c", "local", "local"),
    ],
)
def test_source_inference(location, source, expected):
    assert catalog_source.infer_source(location, source) == expected


@pytest.mark.parametrize(
    "location, message",
    [
        ("git@git.example.com:team/catalog.git", "SSH is not supported"),
        ("ssh://git@git.example.com/team/catalog.git", "SSH is not supported"),
    ],
)
def test_ssh_urls_are_rejected(location, message):
    with pytest.raises(catalog_source.CatalogError, match=message):
        catalog_source.infer_source(location)


def test_plain_http_is_rejected_without_the_test_override(monkeypatch):
    monkeypatch.setattr(catalog_source, "SECURE_SCHEMES", ("https",))
    with pytest.raises(catalog_source.CatalogError, match="only https://"):
        catalog_source.infer_source("http://git.example.com/team/catalog.git")


def test_unknown_source_names_the_supported_ones():
    with pytest.raises(catalog_source.CatalogError, match="local, git, archive"):
        catalog_source.infer_source("../c", "s3")


# --- local ------------------------------------------------------------------


def test_local_directory_is_used_without_fetching(tmp_path):
    (tmp_path / "cat").mkdir()
    (tmp_path / "cat/a.txt").write_text("x")
    assert fetch("cat", tmp_path=tmp_path) == {"a.txt": "x"}


def test_local_file_is_rejected(tmp_path):
    (tmp_path / "cat.zip").write_text("x")
    with pytest.raises(catalog_source.CatalogError, match="must be a directory"):
        fetch("cat.zip", tmp_path=tmp_path)


def test_missing_local_directory_is_named(tmp_path):
    with pytest.raises(catalog_source.CatalogError, match="not found"):
        fetch("nope", tmp_path=tmp_path)


# --- git --------------------------------------------------------------------


def test_git_branch_tag_and_sha(git_server, tmp_path):
    sha = make_repo(
        git_server["root"] / "cat.git",
        {"models/a.yaml": "v: 1\n"},
        tag=b"v1",
    )
    url = git_server["url"]("cat.git")
    expected = {"models/a.yaml": "v: 1\n"}
    assert fetch(url, "master", tmp_path=tmp_path) == expected
    assert fetch(url, "v1", tmp_path=tmp_path) == expected
    assert fetch(url, sha, tmp_path=tmp_path) == expected


def test_git_annotated_tag(git_server, tmp_path):
    make_repo(
        git_server["root"] / "cat.git",
        {"models/a.yaml": "v: 1\n"},
        tag=b"v2",
        annotated=True,
    )
    assert fetch(git_server["url"]("cat.git"), "v2", tmp_path=tmp_path) == {
        "models/a.yaml": "v: 1\n"
    }


def test_git_checkout_has_no_dot_git(git_server, tmp_path):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    with catalog_source.open_catalog(
        git_server["url"]("cat.git"), "master", None, "CATALOG_TOKEN", False, tmp_path
    ) as root:
        assert not (root / ".git").exists()


def test_git_unknown_ref_names_repo_and_ref(git_server, tmp_path):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    with pytest.raises(catalog_source.CatalogError, match="'nope' not found"):
        fetch(git_server["url"]("cat.git"), "nope", tmp_path=tmp_path)


def test_git_needs_no_git_executable(git_server, tmp_path, monkeypatch):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    monkeypatch.setenv("PATH", "")
    assert fetch(git_server["url"]("cat.git"), tmp_path=tmp_path) == {"a.txt": "x"}


def test_git_token_is_sent_as_basic_auth(git_server, tmp_path, monkeypatch):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    with catalog_source.open_catalog(
        git_server["url"]("cat.git"), "master", None, "CATALOG_TOKEN", False, tmp_path
    ):
        pass
    import base64

    expected = "Basic " + base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    assert expected in git_server["seen"]


def test_git_without_token_is_anonymous(git_server, tmp_path, monkeypatch):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    fetch(git_server["url"]("cat.git"), tmp_path=tmp_path)
    assert set(git_server["seen"]) == {None}


def test_git_failure_does_not_leak_the_token(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    with pytest.raises(catalog_source.CatalogError) as error:
        fetch("http://127.0.0.1:1/cat.git", tmp_path=tmp_path)
    assert TOKEN not in str(error.value)


def test_credentials_in_a_url_are_masked_in_errors(tmp_path):
    with pytest.raises(catalog_source.CatalogError) as error:
        fetch(f"http://oauth2:{TOKEN}@127.0.0.1:1/cat.git", tmp_path=tmp_path)
    assert TOKEN not in str(error.value)


def test_explicit_token_env_that_is_unset_fails(tmp_path, monkeypatch):
    monkeypatch.delenv("MY_TOKEN", raising=False)
    with (
        pytest.raises(catalog_source.CatalogError, match=r"\$MY_TOKEN"),
        catalog_source.open_catalog(
            "http://127.0.0.1:1/c.git", "master", None, "MY_TOKEN", True, tmp_path
        ),
    ):
        pass


def test_custom_token_env_is_read(git_server, tmp_path, monkeypatch):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    monkeypatch.setenv("MY_TOKEN", TOKEN)
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    with catalog_source.open_catalog(
        git_server["url"]("cat.git"), "master", None, "MY_TOKEN", True, tmp_path
    ):
        pass
    assert any(h and h.startswith("Basic ") for h in git_server["seen"])


def _basic(user, token=TOKEN):
    import base64

    return "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()


def _open_git(git_server, tmp_path, token_env, explicit=False):
    make_repo(git_server["root"] / "cat.git", {"a.txt": "x"})
    with catalog_source.open_catalog(
        git_server["url"]("cat.git"), "master", None, token_env, explicit, tmp_path
    ):
        pass


def test_git_token_uses_x_access_token_username(git_server, tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    _open_git(git_server, tmp_path, "CATALOG_TOKEN")
    assert _basic("x-access-token") in git_server["seen"]


def test_git_token_in_a_custom_token_env(git_server, tmp_path, monkeypatch):
    monkeypatch.setenv("MY_TOKEN", TOKEN)
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    _open_git(git_server, tmp_path, "MY_TOKEN", explicit=True)
    assert _basic("x-access-token") in git_server["seen"]


def test_git_job_token_uses_gitlab_ci_token_username(git_server, tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    monkeypatch.setenv("CI_JOB_TOKEN", TOKEN)
    _open_git(git_server, tmp_path, "CATALOG_TOKEN")
    assert _basic("gitlab-ci-token") in git_server["seen"]
    assert _basic("x-access-token") not in git_server["seen"]


def test_git_job_token_in_a_custom_token_env(git_server, tmp_path, monkeypatch):
    monkeypatch.setenv("MY_TOKEN", TOKEN)
    monkeypatch.setenv("CI_JOB_TOKEN", TOKEN)
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    _open_git(git_server, tmp_path, "MY_TOKEN", explicit=True)
    assert _basic("gitlab-ci-token") in git_server["seen"]


def test_git_job_token_in_ci_job_token_env(git_server, tmp_path, monkeypatch):
    monkeypatch.setenv("CI_JOB_TOKEN", TOKEN)
    _open_git(git_server, tmp_path, "CI_JOB_TOKEN", explicit=True)
    assert _basic("gitlab-ci-token") in git_server["seen"]


def test_git_other_token_keeps_x_access_token(git_server, tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    monkeypatch.setenv("CI_JOB_TOKEN", "different-job-token")
    _open_git(git_server, tmp_path, "CATALOG_TOKEN")
    assert _basic("x-access-token") in git_server["seen"]


def test_git_job_token_alone_is_not_sent(git_server, tmp_path, monkeypatch):
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    monkeypatch.setenv("CI_JOB_TOKEN", TOKEN)
    _open_git(git_server, tmp_path, "CATALOG_TOKEN")
    assert set(git_server["seen"]) == {None}


def test_git_without_a_token_is_anonymous(git_server, tmp_path, monkeypatch):
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    _open_git(git_server, tmp_path, "CATALOG_TOKEN")
    assert set(git_server["seen"]) == {None}


# --- archives ---------------------------------------------------------------


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buffer.getvalue()


def _tgz(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tf:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class _Handler(http.server.BaseHTTPRequestHandler):
    routes: ClassVar[dict] = {}
    seen: ClassVar[list] = []

    def do_GET(self):
        type(self).seen.append((self.path, self.headers.get("Authorization")))
        route = self.routes.get(self.path)
        if route is None:
            self.send_error(404)
        elif isinstance(route, tuple):  # ("redirect", location)
            self.send_response(302)
            self.send_header("Location", route[1])
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(route)

    def log_message(self, *args):
        pass


@pytest.fixture
def web():
    """Start HTTP servers on demand; each gets its own routes and request log."""
    servers = []

    def start(routes):
        handler = type("H", (_Handler,), {"routes": routes, "seen": []})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        _serve(server)
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}", handler.seen

    yield start
    for server in servers:
        server.shutdown()


def test_zip_and_tarball(web, tmp_path):
    files = {"models/a.yaml": "v: 1\n", "schema/s.json": "{}"}
    base, _ = web(
        {"/c.zip": _zip(files), "/c.tar.gz": _tgz(files), "/c.tgz": _tgz(files)}
    )
    for name in ("c.zip", "c.tar.gz", "c.tgz"):
        assert fetch(f"{base}/{name}", tmp_path=tmp_path) == files


def test_single_top_level_directory_is_unwrapped(web, tmp_path):
    base, _ = web({"/c.zip": _zip({"cat-1.0/models/a.yaml": "v: 1\n"})})
    assert fetch(f"{base}/c.zip", tmp_path=tmp_path) == {"models/a.yaml": "v: 1\n"}


def test_several_top_level_entries_are_not_unwrapped(web, tmp_path):
    files = {"models/a.yaml": "1", "schema/s.json": "2"}
    base, _ = web({"/c.zip": _zip(files)})
    assert fetch(f"{base}/c.zip", tmp_path=tmp_path) == files


def test_zip_path_traversal_is_rejected(web, tmp_path):
    base, _ = web({"/c.zip": _zip({"../evil.txt": "x"})})
    with pytest.raises(catalog_source.CatalogError, match="unsafe archive entry"):
        fetch(f"{base}/c.zip", tmp_path=tmp_path)
    assert not (tmp_path / "evil.txt").exists()


def test_tar_path_traversal_is_rejected(web, tmp_path):
    base, _ = web({"/c.tgz": _tgz({"../evil.txt": "x"})})
    with pytest.raises(catalog_source.CatalogError, match="unsafe archive entry"):
        fetch(f"{base}/c.tgz", tmp_path=tmp_path)


def test_http_error_names_url_and_status(web, tmp_path):
    base, _ = web({})
    with pytest.raises(catalog_source.CatalogError, match="HTTP 404"):
        fetch(f"{base}/missing.zip", tmp_path=tmp_path)


def test_archive_token_is_sent_as_bearer(web, tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    base, seen = web({"/c.zip": _zip({"a.txt": "x"})})
    fetch(f"{base}/c.zip", tmp_path=tmp_path)
    assert seen == [("/c.zip", f"Bearer {TOKEN}")]


def test_archive_without_token_is_anonymous(web, tmp_path, monkeypatch):
    monkeypatch.delenv("CATALOG_TOKEN", raising=False)
    base, seen = web({"/c.zip": _zip({"a.txt": "x"})})
    fetch(f"{base}/c.zip", tmp_path=tmp_path)
    assert seen == [("/c.zip", None)]


def test_token_is_not_sent_to_another_host_on_redirect(web, tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", TOKEN)
    other, other_seen = web({"/real.zip": _zip({"a.txt": "x"})})
    base, seen = web({"/c.zip": ("redirect", f"{other}/real.zip")})
    assert fetch(f"{base}/c.zip", tmp_path=tmp_path) == {"a.txt": "x"}
    assert seen == [("/c.zip", f"Bearer {TOKEN}")]
    assert other_seen == [("/real.zip", None)]


def test_temporary_copy_is_removed(web, tmp_path):
    base, _ = web({"/c.zip": _zip({"a.txt": "x"})})
    with catalog_source.open_catalog(
        f"{base}/c.zip", "master", None, "CATALOG_TOKEN", False, tmp_path
    ) as root:
        kept = root
        assert kept.is_dir()
    assert not kept.exists()


# --- end to end through the CLI --------------------------------------------


def _config(consumer, catalog_block):
    path = consumer / "config.yaml"
    body = path.read_text()
    start = body.index("catalog:")
    end = body.index("groupsPath:")
    path.write_text(body[:start] + catalog_block + "\n" + body[end:])


def _run(consumer, monkeypatch, *args):
    monkeypatch.chdir(consumer)
    monkeypatch.setenv("FIXTURE_KEY", "fixture-secret")
    monkeypatch.setenv("FIXTURE_ENV", "dev")
    return resolve.main(["--config", "config.yaml", *args])


def _tree(directory):
    return {
        str(p.relative_to(directory)): p.read_text()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def consumers(tmp_path):
    import shutil

    shutil.copytree(FIXTURES, tmp_path / "local")
    shutil.copytree(FIXTURES, tmp_path / "remote")
    return tmp_path / "local/consumer", tmp_path / "remote/consumer"


def _catalog_files():
    base = FIXTURES / "catalog"
    return {
        str(p.relative_to(base)): p.read_text() for p in base.rglob("*") if p.is_file()
    }


def test_git_catalog_resolves_like_the_local_one(consumers, git_server, monkeypatch):
    local, remote = consumers
    make_repo(git_server["root"] / "cat.git", _catalog_files())
    url = git_server["url"]("cat.git")
    _config(remote, f"catalog:\n  location: {url}\n  ref: master\n  path: models/")
    assert _run(local, monkeypatch) == 0
    assert _run(remote, monkeypatch) == 0
    assert _tree(remote / "resolved") == _tree(local / "resolved")


def test_archive_catalog_resolves_like_the_local_one(consumers, web, monkeypatch):
    local, remote = consumers
    base, _ = web(
        {"/c.zip": _zip({f"cat/{k}": v for k, v in _catalog_files().items()})}
    )
    _config(remote, f"catalog:\n  location: {base}/c.zip\n  path: models/")
    assert _run(local, monkeypatch) == 0
    assert _run(remote, monkeypatch) == 0
    assert _tree(remote / "resolved") == _tree(local / "resolved")


def test_env_references_in_location_ref_and_path(
    consumers, git_server, monkeypatch, capsys
):
    local, remote = consumers
    make_repo(git_server["root"] / "cat.git", _catalog_files())
    monkeypatch.setenv("CAT_URL", git_server["url"]("cat.git"))
    monkeypatch.setenv("CAT_REF", "master")
    monkeypatch.setenv("CAT_DIR", "models")
    _config(
        remote,
        "catalog:\n  location: '@{env.CAT_URL}'\n  ref: '@{env.CAT_REF}'\n"
        "  path: '@{env.CAT_DIR}/'",
    )
    assert _run(local, monkeypatch) == 0
    assert _run(remote, monkeypatch) == 0
    assert _tree(remote / "resolved") == _tree(local / "resolved")


def test_unset_env_reference_in_catalog_setting_fails_first(
    consumers, monkeypatch, capsys
):
    _, remote = consumers
    monkeypatch.delenv("CAT_URL", raising=False)
    _config(remote, "catalog:\n  location: '@{env.CAT_URL}'")
    assert _run(remote, monkeypatch) == 1
    err = capsys.readouterr().err
    assert "$CAT_URL" in err and "catalog.location" in err


def test_escaped_reference_stays_literal(consumers, monkeypatch, capsys):
    _, remote = consumers
    _config(remote, "catalog:\n  location: '../@@{env.KEEP}'")
    assert _run(remote, monkeypatch) == 1
    assert "@{env.KEEP}" in capsys.readouterr().err


def test_field_reference_in_catalog_setting_is_rejected(consumers, monkeypatch, capsys):
    _, remote = consumers
    _config(remote, "catalog:\n  location: ../catalog\n  path: '@{spec.name}'")
    assert _run(remote, monkeypatch) == 1
    assert "only @{env.NAME}" in capsys.readouterr().err


def test_legacy_base_section_is_rejected(consumers, monkeypatch, capsys):
    _, remote = consumers
    _config(remote, "base:\n  repo: ../catalog\n  path: models/")
    assert _run(remote, monkeypatch) == 1
    err = capsys.readouterr().err
    assert "'base' was renamed to 'catalog'" in err and "'location'" in err
    assert not (remote / "resolved").exists()


def test_token_env_is_not_expanded(consumers, monkeypatch):
    _, remote = consumers
    _config(
        remote,
        "catalog:\n  location: ../catalog\n  path: models/\n  tokenEnv: '@{env.X}'",
    )
    # A local catalog never reads the token, so a literal tokenEnv is harmless.
    assert _run(remote, monkeypatch) == 0


def test_defaults_point_at_the_public_resource_catalog():
    defaults = resolve.DEFAULTS["catalog"]
    assert defaults["location"].startswith(
        "https://github.com/epam/ai-dial-resource-catalog"
    )
    assert defaults["ref"] == "development"
    assert defaults["tokenEnv"] == "CATALOG_TOKEN"
    assert defaults["source"] is None
