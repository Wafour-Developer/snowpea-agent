"""M90 WP14: the fixes for the Codex security review of the browser module.

Each test names the finding it covers.  Hostile archive names and redirect
targets are Python literals; nothing goes through a shell.  The fake module
is the same small Python script as in ``test_m90_browser_module``.
"""

# ruff: noqa: F811 - the shared pytest fixtures are imported by name
from __future__ import annotations

import os
import signal
import sys
import tarfile
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_m90_browser_module import (  # noqa: F401 - pytest fixtures
    V0,
    V1,
    V2,
    FeedServer,
    _tar_member,
    argv_log,
    ctx_for,
    entry,
    key,
    listing,
    make_tar,
    module_files,
    publish,
    server,
)

from snowpea_core import browser_module as bm
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server.app_server import Core
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import SettingsSetParams

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake module is a script")

V3 = "154.0.8037.57-42"


# ---------------------------------------------------------------------------
# High: settings only a local person changes (the agent tool, remote, browser, disk)
# ---------------------------------------------------------------------------


def _core(home: Path, document: dict[str, Any] | None = None) -> Core:
    made = Core(settings=Settings.model_validate(document or {}), paths=Paths.create(home),
                token="t")

    async def notify(*_a: Any, **_k: Any) -> None:
        return None

    made.hub.notify = notify  # type: ignore[method-assign]
    return made


@pytest.mark.parametrize("mode", ["auto", "accept", "plan"])
@pytest.mark.parametrize(("key_", "value"), [
    ("browser.module.allowNoSandbox", True),
    ("browser.module.feed", "https://evil.example/latest.json"),
    ("browser.module.autoUpdate", False),
    ("browser", {"module": {"allowNoSandbox": True}}),
])
async def test_the_agent_settings_tool_never_changes_the_module_settings(
        tmp_path: Path, mode: str, key_: str, value: Any) -> None:
    from snowpea_core.tools.settings_tools import settings_set

    core = _core(tmp_path / "home", {"security": {"enabled": False}})
    session = SimpleNamespace(mode=mode, workdir=tmp_path)
    ctx = SimpleNamespace(core=core, session=session, call_id="c")
    result = await settings_set(ctx, {"key": key_, "value": value})
    assert not result.ok and "local person" in (result.error or "")
    module = core.settings.browser.module
    assert (module.allowNoSandbox, module.feed, module.autoUpdate) == (False, None, True)


async def test_the_agent_settings_tool_still_changes_other_browser_keys(tmp_path: Path) -> None:
    from snowpea_core.tools.settings_tools import settings_set

    core = _core(tmp_path / "home")
    ctx = SimpleNamespace(core=core, session=SimpleNamespace(mode="auto", workdir=tmp_path),
                          call_id="c")
    result = await settings_set(ctx, {"key": "browser.siteMemory", "value": False})
    assert result.ok, result.error


def _conn(kind: str, *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0", client_id=f"{kind}-1")


@pytest.mark.parametrize("who", ["browser", "remote"])
async def test_deleting_the_browser_section_cannot_reset_protected_values(
        tmp_path: Path, who: str) -> None:
    from snowpea_core.server.settings_handlers import settings_set_handler

    core = _core(tmp_path / "home")
    await settings_set_handler(_conn("tui"), SettingsSetParams(
        patch={"browser": {"module": {"autoUpdate": False}}}), core)
    assert core.settings.browser.module.autoUpdate is False
    conn = _conn("browser") if who == "browser" else _conn("web", remote=True)
    extra = {"actor": "person"} if who == "browser" else {}
    with pytest.raises(RpcError):
        await settings_set_handler(conn, SettingsSetParams(patch={"browser": None}, **extra),
                                   core)
    assert core.settings.browser.module.autoUpdate is False


def test_an_edit_of_settings_json_on_disk_waits_for_a_person() -> None:
    from snowpea_core.config import hot_reload

    held, waiting = hot_reload.hold_back(
        Settings(), Settings.model_validate({"browser": {"module": {"allowNoSandbox": True}}}))
    assert held.browser.module.allowNoSandbox is False
    assert any(key.startswith("browser.module") for key in waiting)


# ---------------------------------------------------------------------------
# Medium: replay and downgrade
# ---------------------------------------------------------------------------


def test_history_without_expires_is_refused(tmp_path: Path, server: FeedServer,
                                            key: Ed25519PrivateKey) -> None:
    old = entry(server, V0, make_tar(module_files(V0)), core_min="0.2.100", core_max="0.2.111")
    new = entry(server, V1, make_tar(module_files(V1)), core_min="0.2.112", core_max="0.2.112")
    publish(server, key, V1, new, history=[(V0, old)], history_expires=None)
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx_for(tmp_path / "home", server))
    assert info.value.code == "feed_invalid"


def test_expired_history_is_refused(tmp_path: Path, server: FeedServer,
                                    key: Ed25519PrivateKey) -> None:
    old = entry(server, V0, make_tar(module_files(V0)), core_min="0.2.100", core_max="0.2.111")
    new = entry(server, V1, make_tar(module_files(V1)), core_min="0.2.112", core_max="0.2.112")
    publish(server, key, V1, new, history=[(V0, old)], history_expires="2020-01-01T00:00:00Z")
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx_for(tmp_path / "home", server))
    assert info.value.code == "feed_expired"


def test_a_replayed_older_feed_is_refused(tmp_path: Path, server: FeedServer,
                                          key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    bm.install(ctx_for(home, server))
    # A still-valid, properly signed, OLDER latest.json served again.
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    with pytest.raises(bm.ModuleError) as info:
        bm.find_candidate(ctx_for(home, server))
    assert info.value.code == "feed_replayed"


def test_no_automatic_downgrade_below_the_installed_version(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    old = entry(server, V1, make_tar(module_files(V1)))
    newest = entry(server, V3, make_tar(module_files(V3)), core_min="0.2.200",
                   core_max="0.2.200")
    publish(server, key, V3, newest, history=[(V1, old)])
    assert bm.install(ctx) == {"result": "current", "version": V2}
    assert bm.read_record(ctx.layout.current)["version"] == V2  # type: ignore[index]
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx, want=V1)
    assert info.value.code == "downgrade"
    assert bm.install(ctx, want=V1, downgrade=True)["result"] == "installed"
    assert bm.read_record(ctx.layout.current)["version"] == V1  # type: ignore[index]


def test_a_rolled_back_version_needs_an_explicit_downgrade(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    bm.report_launch(ctx, ok=True)
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    bm.install(ctx, update_only=True)
    bm.report_launch(ctx, ok=False)
    assert bm.report_launch(ctx, ok=False) == "rolled_back"
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx, want=V2)
    assert info.value.code == "rejected"


def test_rollback_needs_a_previous_that_still_fits(tmp_path: Path, server: FeedServer,
                                                   key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1)),
                                   core_min="0.2.100", core_max="0.2.111"))
    bm.install(ctx_for(home, server))
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2)),
                                   core_min="0.2.100", core_max="0.2.112"))
    newer_core = ctx_for(home, server)
    bm.install(newer_core, update_only=True)
    newer_core.core_version = "0.2.112"  # V1's range ends at 0.2.111
    assert bm.report_launch(newer_core, ok=False) is None
    assert bm.report_launch(newer_core, ok=False) is None
    assert bm.read_record(newer_core.layout.current)["version"] == V2  # type: ignore[index]


# ---------------------------------------------------------------------------
# Medium: the probe (environment, output, process tree)
# ---------------------------------------------------------------------------


def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(0o755)
    return path


def test_the_probe_output_is_capped_while_it_is_read(tmp_path: Path) -> None:
    exe = _script(tmp_path / "chrome", (
        "import sys\n"
        "chunk = b'x' * 65536\n"
        "for _ in range(160):\n"  # 10 MB on each stream
        "    sys.stdout.buffer.write(chunk)\n"
        "    sys.stderr.buffer.write(chunk)\n"
        "print('{\"version\": \"late\"}')\n"))
    with pytest.raises(bm.ModuleError) as info:
        bm.probe_version_json(exe, tmp_path / "scratch", timeout=60)
    assert info.value.code == "smoke_failed"  # the JSON past the cap is never read
    assert len(info.value.details["stderr"]) <= bm.MAX_STDERR_BYTES


def test_a_hung_probe_is_stopped_with_its_children(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    exe = _script(tmp_path / "chrome", (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(120)\n"))
    with pytest.raises(bm.ModuleError) as info:
        bm.probe_version_json(exe, tmp_path / "scratch", timeout=3)
    assert info.value.code == "smoke_failed"
    child = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        # A zombie still answers kill(0); reap it if it is ours to reap (it is not).
        if Path(f"/proc/{child}/stat").exists() and \
                Path(f"/proc/{child}/stat").read_text().split(") ")[1].startswith("Z"):
            break
        time.sleep(0.1)
    else:
        os.kill(child, signal.SIGKILL)  # the grandchild this test's script started
        pytest.fail("the probe's child outlived the probe")


# ---------------------------------------------------------------------------
# Medium: archives
# ---------------------------------------------------------------------------


def _extract_tar(tmp_path: Path, extra: list[tarfile.TarInfo]) -> bm.ModuleError:
    work = tmp_path / "work"
    work.mkdir()
    (work / "archive").write_bytes(make_tar(module_files(V1), extra=extra))
    with pytest.raises(bm.ModuleError) as info:
        bm.extract(work / "archive", work / "module", work)
    assert listing(work / "module") == []
    return info.value


@pytest.mark.parametrize("name", [
    "lib/CON", "lib/nul.txt", "lib/com1.dll", "lib/x.", "lib/x ", "lib/a:stream",
    "lib/" + "n" * 300, "lib/\x1bname",
])
def test_names_windows_or_a_terminal_would_misread_are_refused(tmp_path: Path,
                                                                name: str) -> None:
    assert _extract_tar(tmp_path, [_tar_member(name)]).code == "unsafe_archive"


@pytest.mark.parametrize(("first", "second"), [
    ("lib/Readme", "lib/README"),
    ("lib/" + unicodedata.normalize("NFC", "é"), "lib/" + unicodedata.normalize("NFD", "é")),
])
def test_names_that_collide_are_refused(tmp_path: Path, first: str, second: str) -> None:
    error = _extract_tar(tmp_path, [_tar_member(first), _tar_member(second)])
    assert error.code == "unsafe_archive"


def test_tar_entries_are_capped_while_they_are_read(tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bm, "MAX_ENTRIES", 3)

    def whole_table(_self: Any) -> Any:
        raise AssertionError("the whole entry table was read before the caps")

    monkeypatch.setattr(tarfile.TarFile, "getmembers", whole_table)
    error = _extract_tar(tmp_path, [_tar_member(f"lib/f{i}") for i in range(10)])
    assert "too many entries" in str(error)


def test_tar_without_the_data_filter_is_refused(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(tarfile, "data_filter")
    assert _extract_tar(tmp_path, []).code == "unsupported_archive"


def test_zip_entries_are_capped_before_parsing(tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    import zipfile

    from test_m90_browser_module import make_zip

    monkeypatch.setattr(bm, "MAX_ENTRIES", 3)
    opened: list[Any] = []
    real = zipfile.ZipFile

    def spy(*args: Any, **kwargs: Any) -> Any:
        opened.append(args)
        return real(*args, **kwargs)

    work = tmp_path / "work"
    work.mkdir()
    (work / "archive").write_bytes(make_zip(module_files(V1)))
    monkeypatch.setattr(bm.zipfile, "ZipFile", spy)
    with pytest.raises(bm.ModuleError) as info:
        bm.extract(work / "archive", work / "module", work)
    assert "too many entries" in str(info.value)
    assert opened == []  # refused from the end record, before the directory was parsed


# ---------------------------------------------------------------------------
# Medium: redirects and URLs in errors
# ---------------------------------------------------------------------------


def _mock_client(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[str]:
    seen: list[str] = []
    real = httpx.Client

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return handler(request)

    def factory(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(recording)
        return real(*args, **kwargs)

    monkeypatch.setattr(bm.httpx, "Client", factory)
    return seen


def test_a_redirect_is_checked_before_it_is_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _mock_client(monkeypatch, lambda request: httpx.Response(
        302, headers={"location": "http://internal.example/secret"}))
    with pytest.raises(bm.ModuleError) as info:
        bm._get_bytes("https://browser.snowpea.ai/releases/latest.json", 1000)
    assert info.value.code == "feed_invalid"
    assert seen == ["https://browser.snowpea.ai/releases/latest.json"]


def test_loopback_http_needs_the_dev_feed_override(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _mock_client(monkeypatch, lambda request: httpx.Response(
        302, headers={"location": "http://127.0.0.1:9/x"}))
    with pytest.raises(bm.ModuleError):
        bm._get_bytes("https://browser.snowpea.ai/releases/latest.json", 1000)
    assert seen == ["https://browser.snowpea.ai/releases/latest.json"]
    assert not bm.secure_url("http://127.0.0.1:9/x")
    assert bm.secure_url("http://127.0.0.1:9/x", allow_loopback=True)


def test_errors_do_not_carry_credentials_or_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom https://u:pw@x/?token=abc", request=request)

    _mock_client(monkeypatch, refuse)
    with pytest.raises(bm.ModuleError) as info:
        bm._get_bytes("https://user:pw@browser.snowpea.ai/latest.json?token=abc", 1000)
    text = str(info.value)
    assert "pw" not in text and "token" not in text and "abc" not in text
    assert "browser.snowpea.ai/latest.json" in text


@pytest.mark.parametrize("feed", [
    "https://user:pw@browser.example/latest.json",
    "https://browser.example/latest.json?token=abc",
])
def test_a_feed_override_may_not_hold_credentials(feed: str) -> None:
    settings = SimpleNamespace(browser=SimpleNamespace(module=SimpleNamespace(feed=feed)))
    with pytest.raises(bm.ModuleError):
        bm.feed_url(settings)


def test_progress_events_go_to_people_only() -> None:
    from snowpea_core.session.manager import person_only_event

    assert person_only_event("browser.module.progress")


# ---------------------------------------------------------------------------
# Medium: the probe runs from the final path; a sandbox-less update is not switched
# ---------------------------------------------------------------------------


def test_the_probe_runs_from_the_final_path(tmp_path: Path, server: FeedServer,
                                            key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    seen: list[Path] = []
    real = ctx.probe

    def probe(exe: Path, scratch: Path) -> dict[str, Any]:
        seen.append(exe)
        return real(exe, scratch)

    ctx.probe = probe
    bm.install(ctx)
    assert seen == [home / "browser" / "versions" / V1 / "chrome"]


def test_an_update_without_a_sandbox_keeps_the_working_module(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2, sandbox="none"))))
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx, update_only=True)
    assert info.value.code == "sandbox_none"
    assert bm.read_record(ctx.layout.current)["version"] == V1  # type: ignore[index]
    assert listing(ctx.layout.versions) == [V1]


# ---------------------------------------------------------------------------
# Medium: crash-safe switch, uninstall order, pending, leftovers, repair
# ---------------------------------------------------------------------------


def test_a_crash_between_previous_and_current_is_finished_at_start(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
        monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2))))
    real = bm._write_json

    def crash_on_current(path: Path, payload: Any) -> None:
        if path.name == "current.json":
            raise OSError("power cut")
        real(path, payload)

    monkeypatch.setattr(bm, "_write_json", crash_on_current)
    with pytest.raises(OSError):
        bm.install(ctx, update_only=True)
    monkeypatch.setattr(bm, "_write_json", real)
    assert ctx.layout.switching.exists()
    assert V2 in listing(ctx.layout.versions)  # the intent keeps its folder
    done = bm.recover(ctx.layout)
    assert done["switch"] is True
    assert bm.read_record(ctx.layout.current)["version"] == V2  # type: ignore[index]
    assert bm.read_record(ctx.layout.previous)["version"] == V1  # type: ignore[index]
    assert not ctx.layout.switching.exists()


def test_uninstall_drops_the_pointers_before_the_folders(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey,
        monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)

    def crash(*_a: Any, **_k: Any) -> bool:
        raise OSError("crash while deleting")

    monkeypatch.setattr(bm, "remove_version_dir", crash)
    with pytest.raises(OSError):
        bm.uninstall(ctx)
    assert bm.read_record(ctx.layout.current) is None  # nothing names a half-deleted folder
    assert bm.created_versions(ctx.layout) == [V1]  # a second run finishes it
    monkeypatch.undo()
    assert bm.uninstall(ctx)["removed"] == [V1]


def test_a_module_staged_for_another_core_waits_for_it(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    # V2 fits the running core too, but was staged for 0.2.112.
    publish(server, key, V2, entry(server, V2, make_tar(module_files(V2)),
                                   core_min="0.2.110", core_max="0.2.112"))
    assert bm.install(ctx, for_core="0.2.112", update_only=True)["result"] == "staged"
    assert bm.apply_pending(ctx) is None
    assert bm.apply_pending(ctx_for(home, server, core="0.2.112")) == V2


def test_a_killed_jobs_staging_folder_is_removed_at_start(tmp_path: Path) -> None:
    layout = bm.Layout(tmp_path / "home")
    bm._ensure_dirs(layout)
    job = "ab" * 16
    bm._record_job(layout, job)
    (layout.job_dir(job) / "module").mkdir(parents=True)
    (layout.job_dir(job) / "module" / "chrome").write_text("x")
    assert bm.recover(layout)["jobs"] == [job]
    assert listing(layout.staging) == []


def test_a_missing_install_is_repaired_not_reported_as_installed(
        tmp_path: Path, server: FeedServer, key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    (home / "browser" / "versions" / V1 / "chrome").unlink()
    assert bm.install(ctx)["result"] == "installed"
    assert (home / "browser" / "versions" / V1 / "chrome").is_file()


def test_a_failed_recheck_is_an_error_not_already(tmp_path: Path, server: FeedServer,
                                                  key: Ed25519PrivateKey) -> None:
    home = tmp_path / "home"
    publish(server, key, V1, entry(server, V1, make_tar(module_files(V1))))
    ctx = ctx_for(home, server)
    bm.install(ctx)
    (home / "browser" / "versions" / V1 / "chrome").write_text("#!/bin/false\n")
    with pytest.raises(bm.ModuleError) as info:
        bm.install(ctx)
    assert info.value.code == "smoke_failed"


# ---------------------------------------------------------------------------
# Low: junctions
# ---------------------------------------------------------------------------


def test_a_reparse_point_counts_as_a_link(tmp_path: Path) -> None:
    import stat

    info = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_file_attributes=0x400)
    assert bm._is_link(info, tmp_path)  # type: ignore[arg-type]
    plain = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_file_attributes=0)
    assert not bm._is_link(plain, tmp_path)  # type: ignore[arg-type]

