"""M90 §16 / WP14: the headless browser module core installs (``snowpea install browser``).

A local fixture feed is served over http on loopback (``browser.module.feed``),
signed with a test ed25519 key that replaces the pinned one.  The module
archives are built here from Python literals, including the hostile ones
(zip-slip, absolute paths, links that leave the folder): nothing dangerous
goes through a shell.  The fake module executable is a small Python script
that answers ``--version-json`` only when it gets a ``--user-data-dir`` (the
real Chromium would hand the call to the person's running browser).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import sys
import tarfile
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from snowpea_core import __version__ as CORE_VERSION
from snowpea_core import browser_module as bm

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake module is a script")

V1 = "154.0.8037.57-40"
V2 = "154.0.8037.57-41"
V0 = "154.0.8037.57-38"
TARGET = "linux_x64"
#: The running core (the RPC paths read ``snowpea_core.__version__``), the one
#: before it and the next one: no release bump can break these tests.
CORE = CORE_VERSION
_MAJOR, _MINOR, _PATCH = (int(part) for part in CORE.split(".")[:3])
PREV = f"{_MAJOR}.{_MINOR}.{max(_PATCH - 1, 0)}"
NEXT = f"{_MAJOR}.{_MINOR}.{_PATCH + 1}"
PROTO = "1.85.0"


# ---------------------------------------------------------------------------
# fixtures: a loopback feed server and a test signing key
# ---------------------------------------------------------------------------


class FeedServer:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.hits: list[str] = []
        files, hits = self.files, self.hits

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server API
                hits.append(self.path)
                body = files.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server() -> Iterator[FeedServer]:
    found = FeedServer()
    try:
        yield found
    finally:
        found.close()


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    monkeypatch.setattr(bm, "PINNED_KEYS", (raw,))
    return private


@pytest.fixture
def argv_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # The fake module logs its argv and environment names to <home>/argv.jsonl
    # (four folders above versions/<v>/chrome); a daemon secret must not reach it.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-for-the-module")
    monkeypatch.setenv("SNOWPEA_CORE_TOKEN", "core-token-not-for-the-module")
    return tmp_path / "home" / "argv.jsonl"


def sign(private: Ed25519PrivateKey, data: bytes) -> bytes:
    return base64.b64encode(private.sign(data)) + b"\n"


# ---------------------------------------------------------------------------
# module archives (Python literals only)
# ---------------------------------------------------------------------------


def fake_exe(version: str, sandbox: str = "userns", target: str = TARGET) -> bytes:
    info = json.dumps({"version": version, "chromium": "154.0.8037.57", "target": target,
                       "protocolMin": "1.7.0", "sandbox": sandbox,
                       "roles": ["jarvis", "agents"]})
    return (
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "here = os.path.abspath(sys.argv[0])\n"
        "home = here\n"
        "for _ in range(4):\n"
        "    home = os.path.dirname(home)\n"
        "if os.path.basename(os.path.dirname(os.path.dirname(here))) == 'versions':\n"
        "    with open(os.path.join(home, 'argv.jsonl'), 'a') as fh:\n"
        "        fh.write(json.dumps({'argv': args, 'env': sorted(os.environ)}) + '\\n')\n"
        "if '--version-json' in args:\n"
        "    if not any(a.startswith('--user-data-dir=') for a in args):\n"
        "        sys.stderr.write('forwarded to the running browser\\n')\n"
        "        sys.exit(3)\n"
        f"    print({info!r})\n"
        "    sys.exit(0)\n"
        "sys.exit(2)\n"
    ).encode()


TEMPLATE = (
    b"abi <abi/4.0>,\ninclude <tunables/global>\n\n"
    b'profile snowpea-browser-module "@@VERSIONS_DIR@@/*/chrome" flags=(unconfined) {\n'
    b"  userns,\n}\n"
)


def module_files(version: str, sandbox: str = "userns") -> dict[str, tuple[bytes, int]]:
    marker = json.dumps({"schema": 1, "kind": "snowpea-browser-module", "version": version,
                         "chromium": "154.0.8037.57", "build": 40, "target": TARGET,
                         "exe": "chrome"}).encode()
    return {
        "chrome": (fake_exe(version, sandbox), 0o755),
        "snowpea-module.json": (marker, 0o644),
        "snowpea-module-apparmor.template": (TEMPLATE, 0o644),
        "lib/libfake.so": (b"\x7fELF fake", 0o644),
    }


def make_tar(files: dict[str, tuple[bytes, int]], *, extra: list[tarfile.TarInfo] | None = None,
             gz: bool = True) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if gz else "w") as tar:
        for name, (data, mode) in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info, io.BytesIO(b"x" * info.size) if info.isfile() else None)
    return buf.getvalue()


def make_zip(files: dict[str, tuple[bytes, int]], *, links: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, (data, mode) in files.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info, data)
        for name, target in (links or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120000 | 0o777) << 16
            archive.writestr(info, target)
    return buf.getvalue()


def entry(server: FeedServer, version: str, archive: bytes, *, core_min: str = PREV,
          core_max: str = CORE, sha: str | None = None, size: int | None = None
          ) -> dict[str, Any]:
    name = f"snowpea-browser-module-{version}-linux-x64.tar.zst"
    server.files[f"/downloads/{version}/{name}"] = archive
    return {"name": name, "url": f"{server.base}/downloads/{version}/{name}",
            "size": len(archive) if size is None else size,
            "sha256": sha or hashlib.sha256(archive).hexdigest(),
            "core_min": core_min, "core_max": core_max, "protocol_min": "1.7.0",
            "exe": "chrome"}


def publish(server: FeedServer, private: Ed25519PrivateKey, version: str, module: dict[str, Any],
            *, history: list[tuple[str, dict[str, Any]]] | None = None,
            expires: str = "2099-01-01T00:00:00Z",
            history_expires: str | None = "2099-01-01T00:00:00Z") -> bytes:
    feed = {"version": version, "chromium": "154.0.8037.57", "expires": expires,
            "modules": {TARGET: module},
            "modules_history": f"{server.base}/releases/modules-history.json"}
    data = json.dumps(feed, indent=2).encode()
    server.files["/releases/latest.json"] = data
    server.files["/releases/latest.json.sig"] = sign(private, data)
    releases = [{"version": version, "modules": {TARGET: module}}]
    releases += [{"version": v, "modules": {TARGET: m}} for v, m in (history or [])]
    history_doc: dict[str, Any] = {"schema": 1, "releases": releases}
    if history_expires is not None:
        history_doc["expires"] = history_expires
    hist = json.dumps(history_doc).encode()
    server.files["/releases/modules-history.json"] = hist
    server.files["/releases/modules-history.json.sig"] = sign(private, hist)
    return data


def ctx_for(home: Path, server: FeedServer, *, busy: bool = False, core: str = CORE,
            allow_no_sandbox: bool = False) -> bm.Context:
    settings = SimpleNamespace(browser=SimpleNamespace(module=SimpleNamespace(
        feed=f"{server.base}/releases/latest.json", allowNoSandbox=allow_no_sandbox,
        autoUpdate=True)))
    state = {"busy": busy}
    ctx = bm.Context(layout=bm.Layout(home), settings=settings, core_version=core, proto=PROTO,
                     target=TARGET, busy=lambda: state["busy"])
    ctx.state = state  # type: ignore[attr-defined]
    return ctx


def listing(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# ---------------------------------------------------------------------------
# install
# ---------------------------------------------------------------------------


def test_a_good_install(tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
                        argv_log: Path) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    phases: list[str] = []
    done = bm.install(ctx, progress=lambda phase, _d, _t: phases.append(phase))
    assert done["result"] == "installed" and done["version"] == V1
    current = bm.read_record(ctx.layout.current)
    assert current is not None and current["version"] == V1
    assert current["path"] == str(home / "browser" / "versions" / V1 / "chrome")
    assert current["sandbox"] == "userns" and current["roles"] == ["jarvis", "agents"]
    assert current["coreRange"] == [PREV, CORE]
    assert Path(current["path"]).is_file() and os.access(current["path"], os.X_OK)
    assert listing(ctx.layout.versions) == [V1]
    assert listing(ctx.layout.staging) == []  # the job folder is gone
    assert bm.created_versions(ctx.layout) == [V1]
    assert {"download", "verify", "extract", "switch"} <= set(phases)
    status = bm.status(ctx)
    assert status["compatible"] is True and status["installed"]["version"] == V1
    lines = [json.loads(x) for x in ctx.layout.log.read_text().splitlines()]
    assert lines[-1]["action"] == "installed" and lines[-1]["version"] == V1
    # Installing again is "already installed" (it probes the sandbox again).
    assert bm.install(ctx)["result"] == "already"


def test_a_sha256_mismatch_is_refused_and_leaves_nothing(tmp_path: Path, server: FeedServer,
                                                         key: Ed25519PrivateKey) -> None:
    archive = make_tar(module_files(V1))
    publish(server, key, V1, entry(server, V1, archive, sha="0" * 64))
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "sha_mismatch"
    assert listing(ctx.layout.versions) == []
    assert listing(ctx.layout.staging) == []
    assert bm.read_record(ctx.layout.current) is None


def test_a_size_mismatch_is_refused(tmp_path: Path, server: FeedServer,
                                    key: Ed25519PrivateKey) -> None:
    archive = make_tar(module_files(V1))
    publish(server, key, V1, entry(server, V1, archive, size=len(archive) - 1))
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "size_mismatch"
    assert listing(ctx.layout.versions) == [] and listing(ctx.layout.staging) == []


def test_a_bad_signature_is_refused(tmp_path: Path, server: FeedServer,
                                    key: Ed25519PrivateKey) -> None:
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    other = Ed25519PrivateKey.generate()
    server.files["/releases/latest.json.sig"] = sign(other, server.files["/releases/latest.json"])
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "bad_signature"
    assert not any(h.startswith("/downloads/") for h in server.hits)  # nothing downloaded
    assert listing(ctx.layout.versions) == []


def test_one_changed_byte_of_the_feed_is_refused(tmp_path: Path, server: FeedServer,
                                                  key: Ed25519PrivateKey) -> None:
    data = publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    changed = bytearray(data)
    at = data.index(b'"size": ') + len(b'"size": ')
    changed[at] = ord("9") if changed[at] != ord("9") else ord("8")
    server.files["/releases/latest.json"] = bytes(changed)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx_for(tmp_path / "home", server))
    assert info.value.code == "bad_signature"


def test_an_expired_feed_is_refused(tmp_path: Path, server: FeedServer,
                                    key: Ed25519PrivateKey) -> None:
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))),
            expires="2020-01-01T00:00:00Z")
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "feed_expired"
    assert listing(ctx.layout.versions) == []


def test_a_feed_without_expires_is_refused(tmp_path: Path, server: FeedServer,
                                           key: Ed25519PrivateKey) -> None:
    feed = {"version": V1, "modules": {TARGET: entry(server, V1, make_tar(module_files(V1)))}}
    data = json.dumps(feed).encode()
    server.files["/releases/latest.json"] = data
    server.files["/releases/latest.json.sig"] = sign(key, data)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx_for(tmp_path / "home", server))
    assert info.value.code == "feed_invalid"


def test_an_insecure_feed_url_is_refused(tmp_path: Path) -> None:
    settings = SimpleNamespace(browser=SimpleNamespace(module=SimpleNamespace(
        feed="http://browser.example.com/releases/latest.json")))
    with pytest.raises(bm.ModuleError):
        bm.feed_url(settings)
    assert bm.feed_url(SimpleNamespace()) == bm.FEED_URL


def test_the_pinned_key_is_the_browser_key() -> None:
    # SHA-256 fingerprint from the browser reply §5 / update_signing_key.h.
    assert hashlib.sha256(bm.PINNED_KEYS[0]).hexdigest() == (
        "7ceb89aac03f6ed5207ad57ec27bb83d86c10b0690e761a3cf4ecfb3443fb6e7")


# ---------------------------------------------------------------------------
# compatibility
# ---------------------------------------------------------------------------


def test_core_max_below_the_running_core_is_incompatible(tmp_path: Path, server: FeedServer,
                                                         key: Ed25519PrivateKey) -> None:
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1)),
                                   core_min="0.2.100", core_max=PREV))
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "incompatible"
    assert listing(ctx.layout.versions) == []


def test_an_installed_module_outside_the_core_range_is_not_used(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    bm.install(ctx_for(home, server))
    newer_core = ctx_for(home, server, core=NEXT)
    status = bm.status(newer_core)
    assert status["compatible"] is False and status["reason"] == "core_range"
    assert bm.usable_record(newer_core) is None  # the launcher falls back
    assert bm.usable_record(ctx_for(home, server)) is not None


def test_the_history_supplies_an_older_compatible_module(tmp_path: Path, server: FeedServer,
                                                         key: Ed25519PrivateKey) -> None:
    old = entry(server, V0, make_tar(module_files(V0)), core_min="0.2.100", core_max=CORE)
    new = entry(server, V1, make_tar(module_files(V1)), core_min=NEXT, core_max=NEXT)
    publish(server, key, V1, new, history=[(V0, old)])
    ctx = ctx_for(tmp_path / "home", server)
    assert bm.install(ctx)["version"] == V0


def test_a_tampered_history_is_refused(tmp_path: Path, server: FeedServer,
                                       key: Ed25519PrivateKey) -> None:
    old = entry(server, V0, make_tar(module_files(V0)), core_min="0.2.100", core_max=CORE)
    new = entry(server, V1, make_tar(module_files(V1)), core_min=NEXT, core_max=NEXT)
    publish(server, key, V1, new, history=[(V0, old)])
    hist = server.files["/releases/modules-history.json"]
    server.files["/releases/modules-history.json"] = hist.replace(b"0.2.100", b"0.2.101")
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx_for(tmp_path / "home", server))
    assert info.value.code == "bad_signature"


def test_sandbox_none_is_installed_but_not_used(tmp_path: Path, server: FeedServer,
                                                key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1, sandbox="none"))))
    bm.install(ctx_for(home, server))
    status = bm.status(ctx_for(home, server))
    assert status["compatible"] is False and status["reason"] == "sandbox_none"
    assert bm.status(ctx_for(home, server, allow_no_sandbox=True))["compatible"] is True


# ---------------------------------------------------------------------------
# update, staging, rollback
# ---------------------------------------------------------------------------


def test_an_update_while_the_browser_runs_is_staged(tmp_path: Path, server: FeedServer,
                                                    key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    ctx.state["busy"] = True  # type: ignore[attr-defined]
    done = bm.install(ctx, update_only=True)
    assert done["result"] == "pending_restart_of_browser"
    assert bm.read_record(ctx.layout.current)["version"] == V1  # type: ignore[index]
    assert bm.read_record(ctx.layout.pending)["version"] == V2  # type: ignore[index]
    assert listing(ctx.layout.versions) == [V1, V2]
    assert bm.apply_pending(ctx) is None  # still running: no switch
    ctx.state["busy"] = False  # type: ignore[attr-defined]
    assert bm.apply_pending(ctx) == V2
    assert bm.read_record(ctx.layout.current)["version"] == V2  # type: ignore[index]
    assert bm.read_record(ctx.layout.previous)["version"] == V1  # type: ignore[index]
    assert bm.read_record(ctx.layout.pending) is None


def test_update_for_a_new_core_is_staged_until_that_core_starts(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    bm.install(ctx_for(home, server))
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2)),
                                   core_min=NEXT, core_max=NEXT))
    ctx = ctx_for(home, server)
    done = bm.install(ctx, for_core=NEXT, update_only=True)
    assert done["result"] == "staged"
    assert bm.apply_pending(ctx) is None  # the old core keeps V1
    assert bm.read_record(ctx.layout.current)["version"] == V1  # type: ignore[index]
    assert bm.apply_pending(ctx_for(home, server, core=NEXT)) == V2


def test_staging_for_a_new_core_keeps_a_module_that_already_fits(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1)),
                                   core_min=PREV, core_max=NEXT))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    done = bm.install(ctx, for_core=NEXT, update_only=True)
    assert done == {"result": "current", "version": V1}
    assert bm.read_record(ctx.layout.pending) is None
    assert listing(ctx.layout.versions) == [V1]


def test_rollback_after_a_failed_first_start(tmp_path: Path, server: FeedServer,
                                             key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    assert bm.report_launch(ctx, ok=True) is None
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    assert bm.install(ctx, update_only=True)["result"] == "installed"
    assert bm.report_launch(ctx, ok=False) is None  # one failure: try again
    assert bm.report_launch(ctx, ok=False) == "rolled_back"
    current = bm.read_record(ctx.layout.current)
    assert current is not None and current["version"] == V1 and current["rolledBackFrom"] == V2
    assert bm.read_record(ctx.layout.previous) is None
    assert listing(ctx.layout.versions) == [V1]
    assert V2 in bm.rejected_versions(ctx.layout)
    # The rolled-back version is not offered again.
    with pytest.raises(bm.ModuleError) as info:
        bm.find_candidate(ctx)
    assert info.value.code == "incompatible" or info.value.code == "no_module"


def test_failures_after_a_good_first_start_do_not_roll_back(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    bm.install(ctx, update_only=True)
    bm.report_launch(ctx, ok=True)
    assert bm.report_launch(ctx, ok=False) is None
    assert bm.report_launch(ctx, ok=False) is None
    assert bm.read_record(ctx.layout.current)["version"] == V2  # type: ignore[index]


def test_cleanup_keeps_current_and_previous_only(tmp_path: Path, server: FeedServer,
                                                 key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    ctx = ctx_for(home, server)
    for version in (V0, V1, V2):
        publish(server, key, version, entry(server, version, make_tar(module_files(version))))
        bm.install(ctx, want=version)
    assert listing(ctx.layout.versions) == [V1, V2]
    assert bm.created_versions(ctx.layout) == [V1, V2]


# ---------------------------------------------------------------------------
# uninstall
# ---------------------------------------------------------------------------


def test_uninstall_removes_only_recorded_folders(tmp_path: Path, server: FeedServer,
                                                 key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    ctx = ctx_for(home, server)
    for version in (V1, V2):
        publish(server, key, version, entry(server, version, make_tar(module_files(version))))
        bm.install(ctx, want=version)
    stranger = ctx.layout.versions / "9.9.9.9-9"
    stranger.mkdir()
    (stranger / "keep.txt").write_text("not core's")
    jarvis_profile = home / "jarvis" / "browser" / "profile"
    jarvis_profile.mkdir(parents=True)
    (jarvis_profile / "Cookies").write_text("cookies")
    session_profile = home / "browser" / "sessions" / "s-1" / "profile"
    session_profile.mkdir(parents=True)
    (session_profile / "Cookies").write_text("cookies")
    done = bm.uninstall(ctx)
    assert sorted(done["removed"]) == [V1, V2]
    assert listing(ctx.layout.versions) == ["9.9.9.9-9"]
    assert (stranger / "keep.txt").read_text() == "not core's"
    assert (jarvis_profile / "Cookies").exists() and (session_profile / "Cookies").exists()
    for record in (ctx.layout.current, ctx.layout.previous, ctx.layout.created):
        assert not record.exists()


def test_uninstall_is_refused_while_a_module_process_runs(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    bm.install(ctx_for(home, server))
    with pytest.raises(bm.ModuleError) as info:
        bm.uninstall(ctx_for(home, server, busy=True))
    assert info.value.code == "busy"
    assert listing(home / "browser" / "versions") == [V1]


def test_a_symlink_in_place_of_a_version_folder_is_never_followed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    layout = bm.Layout(home)
    layout.versions.mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep")
    (layout.versions / V1).symlink_to(victim, target_is_directory=True)
    with pytest.raises(bm.ModuleError) as info:
        bm.remove_version_dir(layout, V1)
    assert info.value.code == "unsafe_path"
    assert (victim / "precious.txt").read_text() == "keep"


@pytest.mark.parametrize("name", ["..", "../x", "a/b", "", ".", "1.2.3.4-5/..", "/abs"])
def test_guarded_delete_refuses_odd_names(tmp_path: Path, name: str) -> None:
    layout = bm.Layout(tmp_path / "home")
    layout.versions.mkdir(parents=True)
    with pytest.raises(bm.ModuleError):
        bm.remove_version_dir(layout, name)


def test_a_symlinked_versions_folder_is_never_deleted_through(tmp_path: Path) -> None:
    home = tmp_path / "home"
    layout = bm.Layout(home)
    layout.root.mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / V1).mkdir(parents=True)
    (elsewhere / V1 / "precious.txt").write_text("keep")
    layout.versions.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(bm.ModuleError):
        bm.remove_version_dir(layout, V1)
    assert (elsewhere / V1 / "precious.txt").exists()


# ---------------------------------------------------------------------------
# hostile archives (zip-slip, absolute paths, links, devices)
# ---------------------------------------------------------------------------


def _tar_member(name: str, *, kind: bytes = tarfile.REGTYPE, link: str = "",
                size: int = 1) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = link
    info.size = size if kind == tarfile.REGTYPE else 0
    info.mode = 0o644
    return info


HOSTILE_TAR: list[tuple[str, tarfile.TarInfo]] = [
    ("dotdot", _tar_member("../escaped.txt")),
    ("nested-dotdot", _tar_member("lib/../../escaped.txt")),
    ("absolute", _tar_member("/tmp/snowpea-wp14-absolute.txt")),
    ("symlink-out", _tar_member("lib/out", kind=tarfile.SYMTYPE, link="../../escaped")),
    ("symlink-abs", _tar_member("lib/abs", kind=tarfile.SYMTYPE, link="/etc")),
    ("hardlink-out", _tar_member("lib/hard", kind=tarfile.LNKTYPE, link="../outside")),
    ("device", _tar_member("lib/dev", kind=tarfile.CHRTYPE)),
    ("fifo", _tar_member("lib/fifo", kind=tarfile.FIFOTYPE)),
]


@pytest.mark.parametrize(("label", "member"), HOSTILE_TAR, ids=[x[0] for x in HOSTILE_TAR])
def test_hostile_tar_entries_are_refused(tmp_path: Path, label: str,
                                         member: tarfile.TarInfo) -> None:
    work = tmp_path / "work"
    work.mkdir()
    archive = work / "archive"
    archive.write_bytes(make_tar(module_files(V1), extra=[member]))
    dest = tmp_path / "work" / "module"
    with pytest.raises(bm.ModuleError) as info:
        bm.extract(archive, dest, work)
    assert info.value.code == "unsafe_archive", label
    assert listing(dest) == []  # checked before anything was written
    assert not (tmp_path / "escaped.txt").exists()
    assert not Path("/tmp/snowpea-wp14-absolute.txt").exists()


def test_a_symlink_inside_the_module_is_kept(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    archive = work / "archive"
    archive.write_bytes(make_tar(module_files(V1), extra=[
        _tar_member("lib/current", kind=tarfile.SYMTYPE, link="libfake.so")]))
    bm.extract(archive, work / "module", work)
    assert (work / "module" / "lib" / "current").is_symlink()


HOSTILE_ZIP: list[tuple[str, dict[str, Any]]] = [
    ("dotdot", {"files": {"../escaped.txt": (b"x", 0o644)}}),
    ("absolute", {"files": {"/tmp/snowpea-wp14-absolute.txt": (b"x", 0o644)}}),
    ("drive", {"files": {"C:/Windows/evil.dll": (b"x", 0o644)}}),
    ("backslash", {"files": {"..\\escaped.txt": (b"x", 0o644)}}),
    ("symlink", {"files": {}, "links": {"lib/out": "../../escaped"}}),
]


@pytest.mark.parametrize(("label", "spec"), HOSTILE_ZIP, ids=[x[0] for x in HOSTILE_ZIP])
def test_hostile_zip_entries_are_refused(tmp_path: Path, label: str, spec: dict[str, Any]) -> None:
    work = tmp_path / "work"
    work.mkdir()
    archive = work / "archive"
    files = {**module_files(V1), **spec["files"]}
    archive.write_bytes(make_zip(files, links=spec.get("links")))
    dest = work / "module"
    with pytest.raises(bm.ModuleError) as info:
        bm.extract(archive, dest, work)
    assert info.value.code == "unsafe_archive", label
    assert listing(dest) == []
    assert not (tmp_path / "escaped.txt").exists()


def test_a_zip_module_keeps_exec_bits(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    archive = work / "archive"
    archive.write_bytes(make_zip(module_files(V1)))
    bm.extract(archive, work / "module", work)
    assert os.access(work / "module" / "chrome", os.X_OK)


def test_a_zip_slip_archive_installs_nothing(tmp_path: Path, server: FeedServer,
                                             key: Ed25519PrivateKey) -> None:
    hostile = make_tar(module_files(V1), extra=[_tar_member("../../escaped.txt")])
    publish(server, key, V1, entry(server, V1, hostile))
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "unsafe_archive"
    assert listing(ctx.layout.versions) == [] and listing(ctx.layout.staging) == []
    assert not (tmp_path / "home" / "browser" / "escaped.txt").exists()


def test_a_zstd_archive_is_read(tmp_path: Path) -> None:
    import shutil
    import subprocess

    try:
        from compression import zstd  # type: ignore[import-not-found]
        packed = zstd.compress(make_tar(module_files(V1), gz=False))
    except ImportError:
        binary = shutil.which("zstd")
        if binary is None:
            pytest.skip("no zstd backend")
        done = subprocess.run([binary, "-q", "-c"], input=make_tar(module_files(V1), gz=False),
                              capture_output=True, check=True)
        packed = done.stdout
    work = tmp_path / "work"
    work.mkdir()
    (work / "archive").write_bytes(packed)
    bm.extract(work / "archive", work / "module", work)
    assert (work / "module" / "snowpea-module.json").is_file()


def test_a_marker_for_another_version_is_refused(tmp_path: Path, server: FeedServer,
                                                 key: Ed25519PrivateKey) -> None:
    files = module_files(V1)
    files["snowpea-module.json"] = module_files(V0)["snowpea-module.json"]
    publish(server, key, V1, entry(server, V1, make_tar(files)))
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "bad_module"
    assert listing(ctx.layout.versions) == []


# ---------------------------------------------------------------------------
# --version-json
# ---------------------------------------------------------------------------


def test_version_json_always_gets_a_scratch_user_data_dir(tmp_path: Path, server: FeedServer,
                                                          key: Ed25519PrivateKey,
                                                          argv_log: Path) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    bm.install(ctx)  # "already": the sandbox re-probe
    calls = [json.loads(x) for x in argv_log.read_text().splitlines()]
    assert len(calls) == 2
    staging = str(home / "browser" / "staging") + os.sep
    for call in calls:
        args = call["argv"]
        assert "--snowpea-headless-agent" in args and "--version-json" in args
        dirs = [a.split("=", 1)[1] for a in args if a.startswith("--user-data-dir=")]
        assert len(dirs) == 1 and dirs[0].startswith(staging)
        assert dirs[0].endswith("version-json-profile")
        assert not Path(dirs[0]).exists()  # removed with the job folder


def test_version_json_argv_names_a_user_data_dir() -> None:
    argv = bm.version_json_argv(Path("/x/chrome"), Path("/home/u/.snowpea/browser/staging/j/p"))
    assert argv == ["/x/chrome", "--snowpea-headless-agent", "--version-json",
                    "--user-data-dir=/home/u/.snowpea/browser/staging/j/p"]


def test_a_version_json_for_another_version_is_refused(tmp_path: Path, server: FeedServer,
                                                       key: Ed25519PrivateKey) -> None:
    files = module_files(V1)
    files["chrome"] = (fake_exe(V0), 0o755)
    publish(server, key, V1, entry(server, V1, make_tar(files)))
    ctx = ctx_for(tmp_path / "home", server)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "smoke_failed"
    assert listing(ctx.layout.versions) == []


def test_the_probe_gets_only_the_minimal_environment(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey, argv_log: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNOWPEA_LAUNCH_NONCE", "secret-nonce")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-for-the-module")
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    bm.install(ctx_for(tmp_path / "home", server))
    env = json.loads(argv_log.read_text().splitlines()[0])["env"]
    assert set(env) <= set(bm.PROBE_ENV_KEYS)
    for secret in ("SNOWPEA_CORE_TOKEN", "SNOWPEA_LAUNCH_NONCE", "OPENAI_API_KEY",
                   "ANTHROPIC_API_KEY"):
        assert secret not in env


# ---------------------------------------------------------------------------
# AppArmor
# ---------------------------------------------------------------------------


def test_apparmor_profile_is_filled_with_the_resolved_versions_dir(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    profile = bm.apparmor_profile(ctx.layout, bm.read_record(ctx.layout.current) or {})
    resolved = os.path.realpath(home / "browser" / "versions")
    assert f'"{resolved}/*/chrome"' in profile["text"]
    assert "@@" not in profile["text"]
    assert profile["sha256"] == hashlib.sha256(profile["text"].encode()).hexdigest()
    assert profile["target"] == "/etc/apparmor.d/snowpea-browser-module"
    assert profile["commands"][0] == ["/usr/bin/sudo", "/usr/bin/tee",
                                      "/etc/apparmor.d/snowpea-browser-module"]
    # Core's own template: the module's file is not read (a changed one changes nothing).
    template = home / "browser" / "versions" / V1 / "snowpea-module-apparmor.template"
    template.write_text('profile evil "/**" flags=(unconfined) { userns, }')
    assert bm.apparmor_profile(ctx.layout)["text"] == profile["text"]
    assert "evil" not in profile["text"] and "include if exists" not in profile["text"]


def test_apparmor_fill_refuses_a_symlinked_versions_dir(tmp_path: Path) -> None:
    home = tmp_path / "home"
    layout = bm.Layout(home)
    layout.root.mkdir(parents=True)
    real = tmp_path / "real-versions"
    (real / V1).mkdir(parents=True)
    (real / V1 / "snowpea-module-apparmor.template").write_bytes(TEMPLATE)
    layout.versions.symlink_to(real, target_is_directory=True)
    with pytest.raises(bm.ModuleError) as info:
        bm.apparmor_profile(layout, {"version": V1})
    assert info.value.code == "unsafe_path"


def test_apparmor_fill_refuses_a_symlinked_browser_dir(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    real = tmp_path / "real-browser"
    (real / "versions" / V1).mkdir(parents=True)
    (real / "versions" / V1 / "snowpea-module-apparmor.template").write_bytes(TEMPLATE)
    (home / "browser").symlink_to(real, target_is_directory=True)
    with pytest.raises(bm.ModuleError) as info:
        bm.apparmor_profile(bm.Layout(home), {"version": V1})
    assert info.value.code == "unsafe_path"


def test_apparmor_fill_refuses_a_relative_path_and_pattern_characters(tmp_path: Path) -> None:
    with pytest.raises(bm.ModuleError):
        bm.versions_dir_for_profile(bm.Layout(Path("relative/home")))
    home = tmp_path / "ho*me"
    layout = bm.Layout(home)
    (layout.versions / V1).mkdir(parents=True)
    (layout.versions / V1 / "snowpea-module-apparmor.template").write_bytes(TEMPLATE)
    with pytest.raises(bm.ModuleError) as info:
        bm.apparmor_profile(layout, {"version": V1})
    assert info.value.code == "unsafe_path"


# ---------------------------------------------------------------------------
# the daemon: RPCs, the person gate, system.info, the start check
# ---------------------------------------------------------------------------


async def _nothing(_obj: dict[str, Any]) -> None:
    return None


def _core(home: Path, feed: str) -> Any:
    from snowpea_core.config.paths import Paths
    from snowpea_core.config.settings import Settings
    from snowpea_core.server.app_server import Core

    settings = Settings.model_validate({"browser": {"module": {"feed": feed}}})
    return Core(settings=settings, paths=Paths.create(home), token="t")


def _conn(kind: str | None = "tui") -> Any:
    from snowpea_core.server.rpc import RpcConnection

    conn = RpcConnection(_nothing)
    conn.authenticated = True
    conn.client_kind = kind
    conn.client_version = "0.4.0"
    return conn


async def test_rpc_install_status_info_and_uninstall(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.server import browser_module_handlers as handlers
    from snowpea_core.server.app_server import build_dispatcher

    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    core = _core(tmp_path / "home", f"{server.base}/releases/latest.json")
    monkeypatch.setattr(bm, "detect_target", lambda: TARGET)
    events: list[dict[str, Any]] = []

    async def capture(_core: Any, payload: dict[str, Any]) -> None:
        events.append(payload)

    monkeypatch.setattr(handlers, "_notify", capture)
    dispatcher = build_dispatcher(core)
    conn = _conn()
    status = await dispatcher._invoke(conn, {"method": "browser.module.status", "params": {}})
    assert status["compatible"] is False and status["reason"] == "not_installed"
    started = await dispatcher._invoke(conn, {"method": "browser.module.install", "params": {}})
    assert started["started"] is True
    await handlers.wait_job(core)
    assert events[-1]["phase"] == "done" and events[-1]["result"] == "installed"
    assert all(e["jobId"] == started["jobId"] for e in events)
    status = await dispatcher._invoke(conn, {"method": "browser.module.status", "params": {}})
    assert status["installed"]["version"] == V1 and status["compatible"] is True
    info = await dispatcher._invoke(conn, {"method": "system.info", "params": {}})
    assert info["browserModule"] == {"version": V1, "compatible": True}
    check = await dispatcher._invoke(conn, {"method": "browser.module.update",
                                            "params": {"check": True}})
    assert check["available"] is False and check["current"] == V1
    gone = await dispatcher._invoke(conn, {"method": "browser.module.uninstall", "params": {}})
    assert gone["removed"] == [V1]
    info = await dispatcher._invoke(conn, {"method": "system.info", "params": {}})
    assert info.get("browserModule") is None


async def test_rpc_failures_come_as_a_failed_event(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.server import browser_module_handlers as handlers
    from snowpea_core.server.app_server import build_dispatcher

    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1)), sha="1" * 64))
    core = _core(tmp_path / "home", f"{server.base}/releases/latest.json")
    monkeypatch.setattr(bm, "detect_target", lambda: TARGET)
    events: list[dict[str, Any]] = []

    async def capture(_core: Any, payload: dict[str, Any]) -> None:
        events.append(payload)

    monkeypatch.setattr(handlers, "_notify", capture)
    dispatcher = build_dispatcher(core)
    await dispatcher._invoke(_conn(), {"method": "browser.module.install", "params": {}})
    await handlers.wait_job(core)
    assert events[-1]["phase"] == "failed" and events[-1]["reason"] == "sha_mismatch"


@pytest.mark.parametrize("method", ["browser.module.install", "browser.module.update",
                                    "browser.module.uninstall", "browser.module.apparmor"])
async def test_only_a_local_person_installs(tmp_path: Path, method: str) -> None:
    from snowpea_core.server import errors
    from snowpea_core.server.app_server import build_dispatcher
    from snowpea_core.server.errors import RpcError

    core = _core(tmp_path / "home", "https://browser.snowpea.ai/releases/latest.json")
    dispatcher = build_dispatcher(core)
    browser = _conn("browser")
    remote = _conn("web")
    remote.remote_login = True
    for conn in (browser, remote):
        with pytest.raises(RpcError) as info:
            await dispatcher._invoke(conn, {"method": method, "params": {}})
        assert info.value.code == errors.JARVIS_PERSON_ONLY
    # A remote web login may read the status.
    status = await dispatcher._invoke(remote, {"method": "browser.module.status", "params": {}})
    assert status["reason"] == "not_installed"


def test_browser_module_settings_are_a_local_persons() -> None:
    from snowpea_core.server import settings_gate

    for kind, actor in (("browser", "person"), ("remote_login", None), ("connector", None)):
        refused, _on, _rel = settings_gate.judge_patch(
            kind, {"browser": {"module": {"feed": "http://127.0.0.1:1/latest.json"}}},
            project=False, actor=actor)
        assert refused == ["browser.module.feed"], kind
    refused, _on, _rel = settings_gate.judge_patch(
        "browser", {"browser": {"siteMemory": False}}, project=False, actor="person")
    assert refused == []


def test_daemon_start_applies_a_staged_switch_and_checks_compat(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
        monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    bm.install(ctx_for(home, server))
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    bm.install(ctx_for(home, server, busy=True), update_only=True)
    core = _core(home, f"{server.base}/releases/latest.json")
    monkeypatch.setattr(bm, "detect_target", lambda: TARGET)
    found = bm.service_of(core).at_start()
    assert found["switched"] == V2 and found["compatible"] is True
    ctx = bm.service_of(core).context()
    ctx.core_version = "0.2.200"  # a later core outside the module's range
    assert bm.status(ctx)["reason"] == "core_range"


def test_choose_skips_a_newer_incompatible_without_history() -> None:
    feed = {"version": V1, "modules": {TARGET: {
        "name": "m", "url": "https://browser.snowpea.ai/m", "size": 1, "sha256": "a" * 64,
        "core_min": NEXT, "core_max": NEXT, "protocol_min": "1.7.0", "exe": "chrome"}}}
    with pytest.raises(bm.ModuleError) as info:
        bm.choose(feed, target=TARGET, core_version=CORE, proto=PROTO, history=lambda: [])
    assert info.value.code == "incompatible"


def test_an_entry_naming_another_exe_is_refused() -> None:
    bad = {"name": "m", "url": "https://browser.snowpea.ai/m", "size": 1, "sha256": "a" * 64,
           "core_min": "0.2.1", "core_max": "0.2.200", "protocol_min": "1.7.0",
           "exe": "snowpea-browser"}
    with pytest.raises(bm.ModuleError):
        bm.validate_entry(TARGET, bad)
    assert dt.datetime.now(dt.UTC).year >= 2026


def test_the_launcher_path_ignores_a_tampered_record(tmp_path: Path, server: FeedServer,
                                                     key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    record = bm.read_record(ctx.layout.current) or {}
    bm._write_json(ctx.layout.current, {**record, "path": "/usr/bin/somewhere-else"})
    usable = bm.usable_record(ctx)
    assert usable is not None
    assert usable["path"] == str(home / "browser" / "versions" / V1 / "chrome")


async def test_rpc_update_stages_for_a_new_core_and_honours_auto_update(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.server import browser_module_handlers as handlers
    from snowpea_core.server.app_server import build_dispatcher

    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    bm.install(ctx_for(home, server))
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2)),
                                   core_min=NEXT, core_max=NEXT))
    core = _core(home, f"{server.base}/releases/latest.json")
    monkeypatch.setattr(bm, "detect_target", lambda: TARGET)
    events: list[dict[str, Any]] = []

    async def capture(_core: Any, payload: dict[str, Any]) -> None:
        events.append(payload)

    monkeypatch.setattr(handlers, "_notify", capture)
    dispatcher = build_dispatcher(core)
    conn = _conn()
    # For the running core nothing newer fits.
    plain = await dispatcher._invoke(conn, {"method": "browser.module.update",
                                            "params": {"check": True}})
    assert plain["available"] is False
    staged = await dispatcher._invoke(conn, {"method": "browser.module.update",
                                             "params": {"forCore": NEXT, "auto": True}})
    assert staged["started"] is True and staged["version"] == V2
    await handlers.wait_job(core)
    assert events[-1]["result"] == "staged"
    layout = bm.Layout(home)
    assert bm.read_record(layout.current)["version"] == V1  # type: ignore[index]
    assert bm.read_record(layout.pending)["version"] == V2  # type: ignore[index]
    core.settings = core.settings.model_copy(update={"browser": core.settings.browser.model_copy(
        update={"module": core.settings.browser.module.model_copy(update={"autoUpdate": False})})})
    off = await dispatcher._invoke(conn, {"method": "browser.module.update",
                                          "params": {"auto": True}})
    assert off["started"] is False and off["reason"] == "auto_update_off"


async def test_rpc_update_without_a_module_is_not_found(tmp_path: Path) -> None:
    from snowpea_core.server import errors
    from snowpea_core.server.app_server import build_dispatcher
    from snowpea_core.server.errors import RpcError

    core = _core(tmp_path / "home", "https://browser.snowpea.ai/releases/latest.json")
    with pytest.raises(RpcError) as info:
        await build_dispatcher(core)._invoke(_conn(), {"method": "browser.module.update",
                                                       "params": {}})
    assert info.value.code == errors.NOT_FOUND
