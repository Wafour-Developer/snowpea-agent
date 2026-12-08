"""M90 WP6/WP28: the fixes of the Codex security review of 7344e9e2 / b4bdf867.

Each test names its finding (#1-#12).  The browser is the same fake module
executable as ``test_m90_agent_browser`` (a Python script written from a
literal); every process is started by core or by this test and ended through
its own handle.  Test addresses are Python literals, never shell commands.
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import test_m90_agent_browser as base
from _support import Daemon
from test_m90_agent_browser import (
    FakeChromium,
    _ctx,
    _gone,
    _hosts,
    _service,
    _sess,
    _session,
    fake_log,
    set_mode,
    write_fake,
    write_locator,
)

from snowpea_core import browser_agents
from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE
from snowpea_core.server.protocol import PROTOCOL_VERSION
from snowpea_core.server.settings_gate import kind_method_refusal
from snowpea_core.tools import browser
from snowpea_core.tools.browser_providers import url_policy
from snowpea_core.tools.browser_providers.base import PageState
from snowpea_core.tools.host_tools import HOST_TOOLS, JARVIS_BROWSER_ALIAS, HostTools

#: The fixtures of the base suite (a daemon, a fake Playwright Chromium).
daemon = base.daemon
chromium = base.chromium

LOCAL_FILE = "file:///etc/hostname"
LAN = "http://192.168.0.10:8080/"
LOOPBACK = "http://127.0.0.1:5173/"


class GuardedChromium(FakeChromium):
    """A fake Chromium that keeps the guard core gives it (``set_guard``)."""

    def __init__(self) -> None:
        super().__init__()
        self.guards: dict[str, Any] = {}

    def set_guard(self, session_id: str, guard: Any) -> None:
        self.guards[session_id] = guard

    async def click(self, session_id: str, selector: str) -> PageState:
        self.calls.append((session_id, f"click {selector}"))
        return PageState(url="https://a.test", text="clicked")


@pytest.fixture
def guarded(monkeypatch: pytest.MonkeyPatch) -> GuardedChromium:
    from snowpea_core.tools import browser_providers

    fake = GuardedChromium()
    monkeypatch.setitem(browser_providers._REGISTRY, "local_chromium", fake)
    return fake


# -- #1 the Chromium fallback follows the agent browser's url policy ------------------------------


async def test_1_fallback_refuses_local_files_and_private_hosts(
    daemon: Daemon, tmp_path: Path, guarded: GuardedChromium
) -> None:
    session = await _session(daemon, tmp_path)
    for url in (LOCAL_FILE, LAN, LOOPBACK, "http://nas/"):
        result = await browser.browser_navigate(_ctx(daemon, session, url), {"url": url})
        assert not result.ok and "url_blocked" in (result.error or ""), url
    assert guarded.calls == []
    ok = await browser.browser_navigate(_ctx(daemon, session, "c9"), {"url": "https://a.test"})
    assert ok.ok
    # Every request of the session's context passes the same policy.
    guard = guarded.guards[session.id]
    assert guard(LOCAL_FILE) and guard(LAN) and guard("http://169.254.169.254/latest")
    assert guard("https://93.184.215.14/") is None


async def test_1_guarded_route_aborts_refused_requests() -> None:
    from snowpea_core.tools.browser_providers.local_chromium import _guarded_route

    class Route:
        def __init__(self, url: str) -> None:
            self.request = SimpleNamespace(url=url)
            self.done = ""

        async def abort(self, reason: str) -> None:
            self.done = f"abort:{reason}"

        async def continue_(self) -> None:
            self.done = "continue"

    handle = _guarded_route(lambda url: "no" if "192.168" in url else None)
    blocked, passed = Route(LAN), Route("https://93.184.215.14/")
    await handle(blocked)
    await handle(passed)
    assert blocked.done.startswith("abort") and passed.done == "continue"


async def test_1_jarvis_work_on_chromium_is_read_only_and_strict(
    daemon: Daemon, tmp_path: Path, guarded: GuardedChromium
) -> None:
    # Since WP7 core's own Chromium checks each action (test_m90_chromium_fallback);
    # a fallback that cannot read the element (this fake) still keeps Jarvis read only.
    daemon.core.settings.jarvis.browser.provider = "chromium"
    worker = await _session(daemon, tmp_path, origin_surface=TASK_WORKER_SURFACE)
    click = await browser.browser_click(_ctx(daemon, worker), {"selector": "#send"})
    assert not click.ok and "not available to Jarvis" in (click.error or "")
    lan = await browser.browser_navigate(_ctx(daemon, worker, "c2"), {"url": LAN})
    assert not lan.ok and "url_blocked" in (lan.error or "")
    assert guarded.calls == []


async def test_1_jarvis_browser_off_is_off_for_a_running_instance_and_the_fallback(
    daemon: Daemon, tmp_path: Path, guarded: GuardedChromium
) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    service = _service(daemon)
    await service.ensure("jarvis")
    daemon.core.settings.jarvis.browser.provider = "off"
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        await service.ensure("jarvis")
    assert info.value.code == "off"
    worker = await _session(daemon, tmp_path, origin_surface=TASK_WORKER_SURFACE)
    result = await browser.browser_navigate(_ctx(daemon, worker), {"url": "https://a.test"})
    assert not result.ok and "off" in (result.error or "")
    assert guarded.calls == []
    await service.stop("jarvis")


# -- #2 a fork never inherits a core-owned origin -------------------------------------------------


def test_2_a_fork_of_a_jarvis_worker_is_the_callers_own() -> None:
    from snowpea_core.server.fork_handlers import _fork_origin

    ide = SimpleNamespace(client_kind="ide", authenticated=True, closed=False,
                          remote_login=False, surface_id="s-ide")
    for origin in (TASK_WORKER_SURFACE, "jarvis", "scheduler", "agent:jarvis", "gateway:x"):
        source = SimpleNamespace(origin_surface=origin)
        assert _fork_origin(ide, source) != origin
        assert _fork_origin(None, source) is None
    assert _fork_origin(ide, SimpleNamespace(origin_surface="tui")) == "tui"


async def test_2_a_forked_worker_does_not_browse_in_jarvis_s_profile(
    daemon: Daemon, tmp_path: Path, guarded: GuardedChromium
) -> None:
    from snowpea_core.server.fork_handlers import _fork_origin

    fork = await _session(daemon, tmp_path, origin_surface=_fork_origin(
        None, SimpleNamespace(origin_surface=TASK_WORKER_SURFACE)))
    assert not browser_agents.jarvis_worker(daemon.core, fork)


# -- #3 the role is bound to the launched process; no daemon token --------------------------------


async def test_3_a_stolen_nonce_from_another_process_grants_no_role(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    if not sys.platform.startswith("linux"):
        pytest.skip("the peer check reads /proc (Linux)")
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin", {"noConnect": True}))
    service = _service(daemon)
    service.ready_timeout = 8.0
    service.stop_grace = 0.5
    launch = asyncio.ensure_future(service.ensure("agents", "k-steal"))
    profile = daemon.core.paths.home / "browser" / "sessions" / "k-steal" / "profile"
    for _ in range(200):
        if fake_log(profile):
            break
        await asyncio.sleep(0.02)
    pid = fake_log(profile)[0]["pid"]
    # Another process of the same user reads the nonce (here: this test).
    environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    nonce = next(e.split(b"=", 1)[1].decode() for e in environ
                 if e.startswith(b"SNOWPEA_LAUNCH_NONCE="))
    ws = await http.ws_connect(f"http://127.0.0.1:{daemon.port}/ws")
    await ws.send_json({"jsonrpc": "2.0", "id": 1, "method": "system.hello", "params": {
        "token": daemon.token, "clientVersion": "x", "protocolVersion": PROTOCOL_VERSION,
        "clientKind": "browser", "clientId": "snowpea-browser-agents-k-steal",
        "hostRole": "agents", "launchNonce": nonce}})
    await ws.receive_json(timeout=5)
    stolen = [c for c in daemon.core.hub.clients()
              if getattr(c, "client_id", None) == "snowpea-browser-agents-k-steal"]
    assert stolen and all(c.host_role == "person" for c in stolen)
    await ws.close()
    with pytest.raises(browser_agents.BrowserUnavailable):
        await launch
    assert await _gone(pid)


async def test_3_no_token_in_the_environment_and_the_generation_is_revoked(
    daemon: Daemon, tmp_path: Path
) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    service = _service(daemon)
    surface = await service.ensure("agents", "k-gen")
    conn = HOST_TOOLS.connection(surface)
    assert conn.host_role == "agents" and conn.launch_pid == service.instance(
        "agents", "k-gen").pid
    profile = daemon.core.paths.home / "browser" / "sessions" / "k-gen" / "profile"
    started = fake_log(profile)[0]
    assert "SNOWPEA_CORE_TOKEN" not in started["env"]
    await service.stop("agents", "k-gen")
    assert conn.closed or conn.host_role == "revoked"
    assert all(c is not conn for _s, c in HOST_TOOLS.role_hosts("agents"))


async def test_3_a_live_host_of_an_ended_launch_loses_its_role(daemon: Daemon) -> None:
    from test_m90_agent_browser import _tool

    from snowpea_core.tools.host_tools import _Host

    closed: list[bool] = []

    async def close() -> None:
        closed.append(True)

    conn = SimpleNamespace(surface_id="s-old", client_id="snowpea-browser-agents-k",
                           client_kind="browser", host_role="agents", launch_pid=4242,
                           browser_profile_key="k", closed=False, on_close=[], close=close)
    HOST_TOOLS._hosts["s-old"] = _Host(conn=conn, tools={"browser_navigate": _tool("x")})
    try:
        _service(daemon)._revoke_connections(4242)
        await asyncio.sleep(0)
        assert conn.host_role == "revoked" and closed == [True]
        assert HOST_TOOLS.role_hosts("agents") == [] or all(
            c is not conn for _s, c in HOST_TOOLS.role_hosts("agents"))
        assert conn not in HOST_TOOLS.browser_hosts()  # never a person's browser
    finally:
        HOST_TOOLS._hosts.pop("s-old", None)


# -- #4 routines and restored children keep their own keys ----------------------------------------


async def test_4_a_routine_inside_a_named_agent_uses_the_job_profile() -> None:
    named = SimpleNamespace(id="named-1", kind="chat", parent_session_id=None,
                            current_turn="t1", scheduler_job_ids={"t1": "J7"})
    core = SimpleNamespace(sessions=SimpleNamespace(get=lambda _i: None), store=None)
    assert await browser_agents.profile_key_for(core, named) == "job-J7"
    named.current_turn = "t2"  # the agent's own interactive turn
    assert await browser_agents.profile_key_for(core, named) == "named-1"


async def test_4_a_restored_child_keeps_its_roots_key() -> None:
    child = SimpleNamespace(id="child-1", kind="subagent", parent_session_id="mid-1")

    class Store:
        async def session(self, sid: str) -> Any:
            return {"mid-1": {"parent_session_id": "root-1", "kind": "subagent"},
                    "root-1": {"parent_session_id": None, "kind": "chat"}}.get(sid)

    core = SimpleNamespace(sessions=SimpleNamespace(get=lambda _i: None), store=Store())
    assert await browser_agents.profile_key_for(core, child) == "root-1"
    gone = SimpleNamespace(id="child-2", kind="subagent", parent_session_id="deleted-1")
    assert await browser_agents.profile_key_for(core, gone) == "deleted-1"


# -- #5 the legacy "browser" alias stays with the browser that opened the session -----------------


def _person(surface: str, client_id: str) -> Any:
    return SimpleNamespace(surface_id=surface, client_id=client_id, client_kind="browser",
                           host_role="person", closed=False, on_close=[])


def test_5_the_alias_never_moves_to_another_persons_browser() -> None:
    from test_m90_agent_browser import _tool

    from snowpea_core.tools.host_tools import _Host

    hosts = HostTools()
    a = _person("s-a", "browser-A")
    hosts._hosts["s-a"] = _Host(conn=a, tools={"browser_navigate": _tool("browser_navigate")})
    opened_by_a = SimpleNamespace(host_tools_from="browser", origin_surface="browser",
                                  origin_client_id="browser-A", origin_conn=None)
    assert hosts.owner_of(opened_by_a) == "s-a"
    b = _person("s-b", "browser-B")
    hosts._hosts["s-b"] = _Host(conn=b, tools={"browser_navigate": _tool("browser_navigate")})
    assert hosts.owner_of(opened_by_a) == "s-a"  # B is newer: still A
    del hosts._hosts["s-a"]
    assert hosts.for_session(opened_by_a) == {}  # A gone: never B
    # A person's "whichever browser": only while exactly one is connected.
    anyone = SimpleNamespace(host_tools_from="browser", origin_surface="ide",
                             origin_client_id="ide-1", origin_conn=None)
    assert hosts.owner_of(anyone) == "s-b"
    hosts._hosts["s-a"] = _Host(conn=a, tools={"browser_navigate": _tool("browser_navigate")})
    assert hosts.for_session(anyone) == {}


# -- #6 approvals only during the call; a narrow method list --------------------------------------


async def test_6_payment_evaluate_is_denied_to_a_core_host(daemon: Daemon, tmp_path: Path) -> None:
    from snowpea_core.server.host_handlers import approval_evaluate_handler
    from snowpea_core.server.protocol import ApprovalEvaluateParams

    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    surface = await _service(daemon).ensure("agents", "k-pay")
    conn = HOST_TOOLS.connection(surface)
    for extra in ({"risk": "payment"}, {"tool": "repl.checkout"}):
        params = ApprovalEvaluateParams.model_validate({
            "tool": "browser_click", "permission": "read", "mode": "auto",
            "args": {}, **extra})
        answer = await approval_evaluate_handler(conn, params, daemon.core)
        assert answer.decision == "deny", extra
    await _service(daemon).stop("agents", "k-pay")


def test_6_a_core_host_calls_only_tool_host_methods() -> None:
    from snowpea_core.server.errors import RpcError

    core_host = SimpleNamespace(client_kind="browser", host_role="agents", authenticated=True,
                                closed=False, remote_login=False, client_id="x", surface_id="y")
    for method in ("session.prompt", "session.create", "settings.get", "fs.read", "job.schedule"):
        with pytest.raises(RpcError):
            kind_method_refusal(method, {}, core_host, None)
    for method in ("tool.register", "approval.ask", "llm.sample", "site.get"):
        kind_method_refusal(method, {}, core_host, None)
    person_browser = SimpleNamespace(**{**vars(core_host), "host_role": "person"})
    kind_method_refusal("session.prompt", {}, person_browser, None)


# -- #7 a profile is never deleted under a browser ------------------------------------------------


async def test_7_clear_waits_for_a_held_lock_and_retries(daemon: Daemon, tmp_path: Path) -> None:
    home = daemon.core.paths.home
    service = _service(daemon)
    profile = browser_agents.ensure_profile(home, "agents", "k-held")
    lock = profile / "SingletonLock"
    lock.symlink_to(f"{socket.gethostname()}-{os.getpid()}")
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        await service.clear_profile("k-held")
    assert info.value.code == "profile_busy"
    assert profile.is_dir() and lock.is_symlink()
    assert "k-held" in browser_agents._pending(home)
    lock.unlink()  # the link this test made, by its exact path
    assert await service.retry_clears() == ["k-held"]
    assert not (home / "browser" / "sessions" / "k-held").exists()
    assert browser_agents._pending(home) == []


def test_7_an_unreadable_or_foreign_lock_counts_as_held(tmp_path: Path) -> None:
    profile = tmp_path / "p"
    profile.mkdir()
    lock = profile / "SingletonLock"
    lock.symlink_to("garbage")
    assert browser_agents.profile_lock_holder(profile)
    lock.unlink()
    lock.symlink_to("some-other-host-1234")
    assert browser_agents.profile_lock_holder(profile)
    lock.unlink()
    lock.symlink_to(f"{socket.gethostname()}-999999999")  # a pid that is not running
    assert browser_agents.profile_lock_holder(profile) is None


# -- #8 the group is signalled only while it exists -----------------------------------------------


def test_8_no_group_signal_after_the_group_is_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    if not sys.platform.startswith("linux"):
        pytest.skip("group membership is read from /proc")
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             start_new_session=True)
    try:
        assert child.pid in browser_agents.group_members(child.pid)
    finally:
        child.kill()  # by its own handle
        child.wait(timeout=10)
    assert browser_agents.group_members(child.pid) == []
    sent: list[int] = []
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: sent.append(pgid))
    browser_agents.AgentBrowserService._sweep_group(SimpleNamespace(pid=child.pid))
    assert sent == []


# -- #9 one registry: no adoption, leases, sticky sessions ----------------------------------------


def test_9_a_host_of_an_untracked_launch_is_unreachable() -> None:
    hosts = _hosts()
    hosts.role_checks.append(lambda conn: False)  # no launch of this run has it
    assert hosts.for_session(_sess(JARVIS_BROWSER_ALIAS, origin_surface="jarvis")) == {}
    hosts.role_checks[:] = [lambda conn: True]
    assert hosts.owner_of(_sess(JARVIS_BROWSER_ALIAS, origin_surface="jarvis")) == "s-jarvis"


async def test_9_a_call_in_flight_keeps_its_instance_and_a_lost_one_stays_sticky(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir))
    service = _service(daemon)
    session = await _session(daemon, tmp_path)
    assert (await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})).ok
    daemon.core.settings.browser.agents.sessionIdleMinutes = 0.0001
    set_mode(bin_dir, {"answerDelay": 1.5})
    call = asyncio.ensure_future(
        browser.browser_snapshot(_ctx(daemon, session, "c2"), {}))
    await asyncio.sleep(0.5)
    assert await service.reap_idle() == []  # leased: not idle while it runs
    assert (await call).ok
    await asyncio.sleep(0.05)
    stopped = await service.reap_idle()
    assert len(stopped) == 1
    # The module is gone now (uninstalled): the session does not move to Chromium.
    (daemon.core.paths.home / "browser-install.json").unlink()
    lost = await browser.browser_snapshot(_ctx(daemon, session, "c3"), {})
    assert not lost.ok and "not available now" in (lost.error or "")
    assert session.agent_browser == "module" and chromium.calls == []


# -- #10 the executable's folders -----------------------------------------------------------------


def test_10_a_folder_others_can_write_above_the_executable_is_refused(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("POSIX modes")
    shared = tmp_path / "shared"
    exe = write_fake(shared / "bin")
    assert browser_agents.check_executable(exe) == exe.resolve()
    shared.chmod(0o777)  # world-writable, not sticky
    try:
        with pytest.raises(browser_agents.BrowserUnavailable):
            browser_agents.check_executable(exe)
    finally:
        shared.chmod(0o755)


# -- #11 core's floor before a call reaches the module --------------------------------------------


async def test_11_a_local_file_never_reaches_the_module(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    session = await _session(daemon, tmp_path)
    assert (await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})).ok
    refused = await browser.browser_navigate(_ctx(daemon, session, "c2"), {"url": LOCAL_FILE})
    assert not refused.ok and "url_blocked" in (refused.error or "")
    meta = await browser.browser_navigate(
        _ctx(daemon, session, "c3"), {"url": "http://169.254.169.254/latest/meta-data"})
    assert not meta.ok
    profile = daemon.core.paths.home / "browser" / "sessions" / session.id / "profile"
    urls = [e["args"].get("url") for e in fake_log(profile) if e["event"] == "invoke"]
    assert urls == ["https://a.test"]


def test_11_policy_unit() -> None:
    assert url_policy.agent_refusal("about:blank", None, None, "agents") is None
    assert url_policy.agent_refusal("data:text/html,x", None, None, "agents")
    assert url_policy.agent_refusal("http://printer.local/", None, None, "jarvis")
    assert url_policy.agent_refusal("https://93.184.215.14/", None, None, "jarvis") is None
