"""M90 WP6 + WP28: the headless snowpea browser core launches (§7.2, §7.3, §7.8).

The "browser" here is a FAKE module executable: a small Python script this test
writes (from a Python literal) and core launches exactly as it would launch the
module.  It reads ``$SNOWPEA_HOME/daemon.json``, connects with ``clientKind:
"browser"``, ``hostRole`` and the ``SNOWPEA_LAUNCH_NONCE`` core put in its
environment, and registers fake ``browser_*`` tools (and ``repl`` for Jarvis).
Every process is started by core and stopped through core's own handle; the
test never signals a pid itself.  The real browser is never run.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import stat
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
from _support import Daemon, connect, make_daemon

from snowpea_core import browser_agents, browser_module, browser_nonce
from snowpea_core.config.settings import Settings
from snowpea_core.server import protocol
from snowpea_core.server.person_gate import PERSON_METHODS
from snowpea_core.server.settings_gate import owns_session
from snowpea_core.session.session import Session
from snowpea_core.setup import catalog
from snowpea_core.tools import browser, browser_providers
from snowpea_core.tools.browser_providers.base import PageState
from snowpea_core.tools.host_tools import HOST_TOOLS, JARVIS_BROWSER_ALIAS, HostTools
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

# ---------------------------------------------------------------------------
# the fake module executable (written from this literal, never through a shell)
# ---------------------------------------------------------------------------

FAKE_BROWSER = r'''
import asyncio, json, os, signal, sys, time
from pathlib import Path

import aiohttp

flags = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
role = flags["snowpea-host-role"]
profile = Path(flags["user-data-dir"])
client_id = flags["snowpea-host-client-id"]
here = Path(__file__).resolve().parent
mode_file = here / "mode.json"
mode = json.loads(mode_file.read_text()) if mode_file.exists() else {}
log_file = profile / "fake-log.jsonl"


def note(**fields):
    with open(log_file, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(fields) + "\n")


note(event="start", argv=sys.argv[1:], pid=os.getpid(), env=sorted(os.environ),
     nonceInEnv=bool(os.environ.get("SNOWPEA_LAUNCH_NONCE")))
if mode.get("ignoreTerm"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if mode.get("noConnect"):
    while True:
        time.sleep(1)

NAMES = ["browser_navigate", "browser_click", "browser_type", "browser_press",
         "browser_scroll", "browser_snapshot", "browser_screenshot", "browser_console"]
if role == "agents":
    NAMES.append("browser_fill")
else:
    NAMES.append("repl")
TOOLS = [{"name": n, "description": n, "permission": "network",
          "inputSchema": {"type": "object", "properties": {}}} for n in NAMES]


async def main():
    home = Path(os.environ["SNOWPEA_HOME"])
    advert = json.loads((home / "daemon.json").read_text())
    pending = {}
    counter = [0]
    counts = {}
    async with aiohttp.ClientSession() as http:
        ws = await http.ws_connect(f"http://127.0.0.1:{advert['port']}/ws")

        async def call(method, params):
            counter[0] += 1
            fut = asyncio.get_running_loop().create_future()
            pending[counter[0]] = fut
            await ws.send_json({"jsonrpc": "2.0", "id": counter[0], "method": method,
                                "params": params})
            return await fut

        async def read():
            async for message in ws:
                if message.type is not aiohttp.WSMsgType.TEXT:
                    continue
                frame = json.loads(message.data)
                if "method" not in frame:
                    fut = pending.pop(frame.get("id"), None)
                    if fut is not None and not fut.done():
                        fut.set_result(frame)
                    continue
                if frame["method"] == "tool.invoke":
                    p = frame["params"]
                    note(event="invoke", name=p["name"], args=p["args"], sessionId=p["sessionId"],
                         downloadDir=p.get("downloadDir"))
                    asyncio.ensure_future(answer_later(frame))
                elif frame["method"].startswith("host.") and frame.get("id") is not None:
                    asyncio.ensure_future(answer_host(frame))
                elif frame.get("id") is None:
                    note(event="notify", method=frame["method"], params=frame.get("params"))

        async def answer_later(frame):
            p = frame["params"]
            live = json.loads(mode_file.read_text()) if mode_file.exists() else {}
            delay = live.get("answerDelay", 0)
            await asyncio.sleep(float(delay))
            args = json.dumps(p["args"], sort_keys=True)
            answer = {"ok": True, "output": f"fake:{role}:{p['name']}:{args}"}
            await ws.send_json({"jsonrpc": "2.0", "id": frame["id"], "result": answer})

        async def answer_host(frame):
            # M90 B9 (WP26): login form facts and fills, scripted by mode.json
            # "login".  A filled value is logged only as its sha256.
            import hashlib
            p = frame.get("params") or {}
            live = json.loads(mode_file.read_text()) if mode_file.exists() else {}
            login = live.get("login") or {}
            method = frame["method"]
            safe = {k: v for k, v in p.items() if k != "value"}
            if "value" in p:
                safe["valueSha"] = hashlib.sha256(str(p["value"]).encode()).hexdigest()
            note(event="host", method=method, params=safe)
            def scripted(value, slot):
                # A list scripts one answer per call (the last one repeats).
                if isinstance(value, list):
                    index = counts.get(slot, 0)
                    counts[slot] = index + 1
                    return value[min(index, len(value) - 1)] if value else None
                return value

            if method in login.get("unsupported", []):
                await ws.send_json({"jsonrpc": "2.0", "id": frame["id"], "error": {
                    "code": -32601, "message": "Method not found"}})
                return
            if method == "host.loginForm.inspect":
                result = scripted(login.get("inspect"), "inspect") or {}
            elif method == "host.credential.fill":
                kind = p.get("kind")
                result = scripted((login.get("fills") or {}).get(kind), "fill-" + str(kind)) \
                    or {"filled": True}
                # Final B9: credential answers are marked sensitive.
                result = {**result, "meta": {"sensitive": True}}
            elif method == "host.credential.submit":
                result = scripted(login.get("submit"), "submit") or {"submitted": True}
                result = {**result, "meta": {"sensitive": True}}
            elif method == "host.loginWall.check":
                result = login.get("check") or {"targetId": p.get("targetId"),
                                                "wall": False,
                                                "outcome": login.get("outcome", "ok")}
            elif method == "host.site.forget":
                origins = p.get("origins") or ([p["origin"]] if p.get("origin") else [])
                bad = [o for o in origins if not str(o).startswith("https://")]
                if not 1 <= len(origins) <= 20 or bad:
                    # Final B3: one bad origin refuses the whole call.
                    await ws.send_json({"jsonrpc": "2.0", "id": frame["id"], "error": {
                        "code": -32602, "message": "invalid origins"}})
                    return
                result = {"forgotten": len(origins)}
            else:
                await ws.send_json({"jsonrpc": "2.0", "id": frame["id"], "error": {
                    "code": -32601, "message": "unknown method: " + method}})
                return
            await ws.send_json({"jsonrpc": "2.0", "id": frame["id"], "result": result})

        reader = asyncio.ensure_future(read())
        hello = {"token": advert["token"], "clientVersion": "fake-module",
                 "protocolVersion": advert["protocolVersion"], "clientKind": "browser",
                 "clientId": client_id, "hostRole": role,
                 "launchNonce": os.environ.get("SNOWPEA_LAUNCH_NONCE")}
        answer = await call("system.hello", hello)
        note(event="hello", ok="error" not in answer)
        await call("tool.register", {"tools": TOOLS})
        note(event="registered")
        if mode.get("exitAfter") is not None:
            await asyncio.sleep(float(mode["exitAfter"]))
            os._exit(3)
        await reader


asyncio.run(main())
'''


def write_fake(folder: Path, mode: dict[str, Any] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "fake-snowpea-browser"
    exe.write_text(f"#!{sys.executable} -I\n" + FAKE_BROWSER, encoding="utf-8")
    exe.chmod(0o755)
    set_mode(folder, mode or {})
    return exe


def set_mode(folder: Path, mode: dict[str, Any]) -> None:
    (folder / "mode.json").write_text(json.dumps(mode), encoding="utf-8")


def write_locator(home: Path, exe: Path, **extra: Any) -> None:
    data = {"path": str(exe), "version": "154.0.1.1-40", "headlessAgent": True,
            "minCore": "0.0.0", "roles": ["jarvis", "agents"], **extra}
    (home / "browser-install.json").write_text(json.dumps(data), encoding="utf-8")


def fake_log(profile: Path) -> list[dict[str, Any]]:
    path = profile / "fake-log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


class FakeChromium:
    """Stands in for Playwright Chromium (``local_chromium``)."""

    meta = SimpleNamespace(id="local_chromium", label="Fake Chromium")

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def available(self, settings: Any = None) -> bool:
        return True

    async def navigate(self, session_id: str, url: str) -> PageState:
        self.calls.append((session_id, url))
        return PageState(url=url, title="chromium", text="chromium page")

    async def close_session(self, session_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.fixture
def chromium(monkeypatch: pytest.MonkeyPatch) -> FakeChromium:
    fake = FakeChromium()
    monkeypatch.setitem(browser_providers._REGISTRY, "local_chromium", fake)
    return fake


@pytest.fixture
async def daemon(tmp_path: Path) -> AsyncIterator[Daemon]:
    home = tmp_path / "home"
    daemon = await make_daemon(home, {"memory": {"enabled": False}})
    service = browser_agents.service_of(daemon.core)
    service.ready_timeout = 20.0
    service.stop_grace = 2.0
    try:
        yield daemon
    finally:
        await daemon.stop()


def _service(daemon: Daemon) -> browser_agents.AgentBrowserService:
    return browser_agents.service_of(daemon.core)


async def _session(daemon: Daemon, tmp_path: Path, **extra: Any) -> Session:
    workdir = tmp_path / "project"
    workdir.mkdir(exist_ok=True)
    return await daemon.core.sessions.create(workdir=workdir, **extra)


def _ctx(daemon: Daemon, session: Session, call: str = "c1") -> ToolContext:
    return ToolContext(session=session, core=daemon.core, backend=None,  # type: ignore[arg-type]
                       call_id=call)


async def _gone(pid: int, timeout: float = 10.0) -> bool:
    for _ in range(int(timeout / 0.05)):
        if browser_nonce.process_start(pid) is None:
            return True
        await asyncio.sleep(0.05)
    return False


# ---------------------------------------------------------------------------
# contract
# ---------------------------------------------------------------------------


def test_contract_capabilities_methods_and_settings() -> None:
    for name in ("hostRole", "jarvisBrowser", "agentBrowserDefault"):
        assert name in protocol.CAPABILITIES
        assert name not in protocol.PENDING_CAPABILITIES
    for method in ("jarvis.browser.status", "jarvis.browser.start", "jarvis.browser.stop"):
        assert method in protocol.METHODS and method in protocol.IMPLEMENTED_METHODS
    assert PERSON_METHODS["jarvis.browser.start"] is True  # it runs an executable
    assert PERSON_METHODS["jarvis.browser.status"] is False
    assert {"jarvis.browser.state", "browser.agents.state"} <= set(protocol.EVENTS)
    assert {"agentBrowser", "jarvisBrowser"} <= set(protocol.SessionSummary.model_fields)
    settings = Settings()
    assert settings.browser.provider == "snowpea"
    assert settings.browser.agents.maxSessions == 8
    assert settings.browser.agents.sessionIdleMinutes == 15
    assert settings.jarvis.browser.idleMinutes == 10
    assert browser_providers.PROVIDER_ORDER[0] == "snowpea"
    assert catalog.DEFAULT_BROWSER_PROVIDER == "snowpea"


def test_migration_keeps_an_explicit_local_chromium() -> None:
    assert Settings.model_validate({}).browser.provider == "snowpea"
    kept = Settings.model_validate({"browser": {"provider": "local_chromium"}})
    assert kept.browser.provider == "local_chromium"
    other = Settings.model_validate({"browser": {"provider": "camoufox"}})
    assert other.browser.provider == "camoufox"
    # An old core reading "snowpea" falls back to Chromium (resolve's unknown id).
    unknown = SimpleNamespace(browser=SimpleNamespace(provider="no-such"))
    assert browser_providers.resolve(unknown).meta.id == "local_chromium"


def test_the_switch_notice_shows_once_and_never_for_a_persons_choice(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    session = Session(id="s1", workdir=tmp_path)
    person = SimpleNamespace(client_kind="ide", authenticated=True, closed=False,
                             remote_login=False)
    # Review #12: an unattended run never uses the one offer up.
    unattended = Session(id="s0", workdir=tmp_path)
    unattended.unattended = True

    def ctx(chosen_by: str | None, target: Session = session) -> Any:
        settings = SimpleNamespace(browser=SimpleNamespace(provider="local_chromium",
                                                           providerChosenBy=chosen_by))
        return SimpleNamespace(session=target,
                               core=SimpleNamespace(settings=settings,
                                                    paths=SimpleNamespace(home=home)))

    assert browser.switch_notice(ctx("setup", unattended)) is None
    assert browser.switch_notice(ctx("setup")) is None  # nobody attached
    session.origin_conn = person
    assert browser.switch_notice(ctx("person")) is None
    assert browser.switch_notice(ctx("setup")) == browser.SWITCH_NOTICE
    assert browser.switch_notice(ctx("setup")) is None
    assert browser.switch_notice(ctx(None)) is None


def test_the_wizard_records_who_chose_the_provider(tmp_path: Path) -> None:
    from snowpea_core.config.paths import Paths
    from snowpea_core.setup.state import WizardState

    paths = Paths.create(tmp_path / "home")
    state = WizardState.from_settings(Settings())
    assert state.browser_provider == "snowpea"
    saved = state.write(paths, Settings())
    assert saved.browser.provider == "snowpea"
    assert saved.browser.providerChosenBy == "setup"
    state.browser_provider = "local_chromium"
    saved = state.write(paths, saved)
    assert saved.browser.providerChosenBy == "person"
    # An older wizard's stored local_chromium, unchanged, counts as the wizard's.
    old = Settings.model_validate({"browser": {"provider": "local_chromium"}})
    again = WizardState.from_settings(old).write(paths, old)
    assert (again.browser.provider, again.browser.providerChosenBy) == ("local_chromium", "setup")


# ---------------------------------------------------------------------------
# launch arguments, discovery
# ---------------------------------------------------------------------------


def test_launch_argv_has_the_b1_flags_and_never_the_nonce_or_token(tmp_path: Path) -> None:
    exe = tmp_path / "chrome"
    argv = browser_agents.launch_argv(exe, "agents", tmp_path / "p", "snowpea-browser-agents-k1",
                                      platform="linux")
    assert argv == [str(exe), "--snowpea-headless-agent", "--snowpea-host-role=agents",
                    f"--user-data-dir={tmp_path / 'p'}",
                    "--snowpea-host-client-id=snowpea-browser-agents-k1", "--headless=new"]
    mac = browser_agents.launch_argv(exe, "jarvis", tmp_path / "p", "snowpea-browser-jarvis",
                                     platform="darwin")
    assert "--headless=new" not in mac
    env = browser_agents.launch_env(tmp_path, "N" * 43)
    assert env["SNOWPEA_LAUNCH_NONCE"] == "N" * 43
    assert env["SNOWPEA_HOME"] == str(tmp_path)
    # Review #3: no daemon token and no desktop session in the environment.
    assert "SNOWPEA_CORE_TOKEN" not in env
    assert not {"DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS"} & set(env)
    assert not any("N" * 43 in part or "tok" == part for part in argv + mac)


def _core(home: Path, **settings: Any) -> Any:
    from snowpea_core.config.paths import Paths

    paths = Paths.create(home)
    return SimpleNamespace(settings=Settings.model_validate(settings), paths=paths)


def test_discovery_order_and_checks(tmp_path: Path) -> None:
    home = tmp_path / "home"
    core = _core(home)
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        browser_agents.discover(core, "agents")
    assert info.value.code == "not_installed"
    exe = write_fake(tmp_path / "bin")
    write_locator(home, exe)
    found = browser_agents.discover(core, "agents")
    assert found.source == "locator" and found.path == exe.resolve()
    # A locator without the headless agent mode, or a too new minCore, is ignored.
    write_locator(home, exe, headlessAgent=False)
    with pytest.raises(browser_agents.BrowserUnavailable):
        browser_agents.discover(core, "jarvis")
    write_locator(home, exe, minCore="999.0.0")
    with pytest.raises(browser_agents.BrowserUnavailable):
        browser_agents.discover(core, "jarvis")
    # A build without B10 (no "agents" role) serves Jarvis only.
    write_locator(home, exe, roles=None)
    assert browser_agents.discover(core, "jarvis").source == "locator"
    with pytest.raises(browser_agents.BrowserUnavailable):
        browser_agents.discover(core, "agents")
    # A world-writable executable is never launched.
    write_locator(home, exe)
    exe.chmod(0o777)
    with pytest.raises(browser_agents.BrowserUnavailable):
        browser_agents.discover(core, "agents")
    exe.chmod(0o755)
    # jarvis.browser.path wins over everything, with the same checks.
    other = write_fake(tmp_path / "other")
    core = _core(home, jarvis={"browser": {"path": str(other)}})
    assert browser_agents.discover(core, "agents").source == "path"
    core = _core(home, jarvis={"browser": {"path": "relative/chrome"}})
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        browser_agents.discover(core, "agents")
    assert info.value.code == "bad_path"


def test_the_module_core_installed_is_preferred(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    core = _core(home)
    exe = write_fake(tmp_path / "bin")
    module_exe = write_fake(tmp_path / "module")
    write_locator(home, exe)
    monkeypatch.setattr(browser_module, "usable_record", lambda ctx: {
        "path": str(module_exe), "version": "154.0.1.1-41", "roles": ["jarvis", "agents"]})
    found = browser_agents.discover(core, "agents")
    assert (found.source, found.path) == ("module", module_exe)
    monkeypatch.setattr(browser_module, "usable_record", lambda ctx: {
        "path": str(module_exe), "version": "154.0.1.1-41", "roles": ["jarvis"]})
    # The module lacks the agents role: the full browser's locator is next.
    assert browser_agents.discover(core, "agents").source == "locator"


def test_profile_keys_are_validated_and_paths_exact(tmp_path: Path) -> None:
    for bad in ("../x", "a/b", "", ".", "x" * 81, "a b", "a\\b"):
        assert not browser_agents.valid_key(bad)
        with pytest.raises(browser_agents.BrowserUnavailable):
            browser_agents.profile_dir(tmp_path, "agents", bad)
    assert browser_agents.profile_dir(tmp_path, "agents", "s-1") == (
        tmp_path / "browser" / "sessions" / "s-1" / "profile")
    assert browser_agents.key_of("job-abc_1") == "job-abc_1"
    assert browser_agents.valid_key(browser_agents.key_of("job/../../x"))


def test_profile_key_is_the_root_session_or_the_routine_job(tmp_path: Path) -> None:
    root = Session(id="root-1", workdir=tmp_path)
    child = Session(id="child-1", workdir=tmp_path)
    child.parent_session_id = "root-1"
    run = Session(id="run-1", workdir=tmp_path)
    run.kind = "scheduled"
    run.job_id = "j42"
    sessions = {s.id: s for s in (root, child, run)}
    core = SimpleNamespace(sessions=SimpleNamespace(get=sessions.get))
    import asyncio as _asyncio

    def key(session: Any) -> str:
        return _asyncio.run(browser_agents.profile_key_for(core, session))

    assert key(root) == "root-1"
    assert key(child) == "root-1"
    assert key(run) == "job-j42"


# ---------------------------------------------------------------------------
# the alias split (§7.3) — fake connections, no daemon
# ---------------------------------------------------------------------------


def _conn(surface: str, client_id: str, role: str | None, key: str | None = None) -> Any:
    return SimpleNamespace(surface_id=surface, client_id=client_id, client_kind="browser",
                           host_role=role, browser_profile_key=key, closed=False, on_close=[])


def _tool(name: str) -> Tool:
    async def run(ctx: Any, args: dict[str, Any]) -> ToolResult:
        return ToolResult(ok=True)

    return Tool(name=name, category="host", description=name,
                input_schema={"type": "object"}, permission="read", run=run)


def _hosts() -> HostTools:
    hosts = HostTools()
    from snowpea_core.tools.host_tools import _Host

    for conn, names in (
        (_conn("s-person", "snowpea-browser-A", "person"), ["browser_navigate", "use_tab"]),
        (_conn("s-jarvis", "snowpea-browser-jarvis", "jarvis"), ["browser_navigate", "repl"]),
        (_conn("s-agents", "snowpea-browser-agents-k1", "agents", "k1"), ["browser_navigate"]),
    ):
        hosts._hosts[conn.surface_id] = _Host(conn=conn, tools={n: _tool(n) for n in names})
    return hosts


def _sess(host: str | None, origin_surface: str | None = None, origin_conn: Any = None) -> Any:
    return SimpleNamespace(host_tools_from=host, origin_surface=origin_surface,
                           origin_conn=origin_conn)


def test_three_roles_resolve_apart() -> None:
    hosts = _hosts()
    assert [c.surface_id for c in hosts.browser_hosts()] == ["s-person"]
    # "browser" is the person's only, whatever else is connected.
    assert hosts.owner_of(_sess("browser")) == "s-person"
    assert hosts.owner_of(_sess("browser", origin_surface="jarvis")) == "s-person"
    # "jarvis-browser" is Jarvis's, and only for a session Jarvis created.
    assert hosts.owner_of(_sess(JARVIS_BROWSER_ALIAS, origin_surface="jarvis")) == "s-jarvis"
    assert hosts.for_session(_sess(JARVIS_BROWSER_ALIAS)) == {}
    assert hosts.for_session(_sess(JARVIS_BROWSER_ALIAS, origin_surface="ide")) == {}
    # A core-launched host is never reached by its clientId or surface id.
    for host in ("snowpea-browser-jarvis", "s-jarvis", "snowpea-browser-agents-k1", "s-agents"):
        assert hosts.for_session(_sess(host)) == {}, host
        assert hosts.for_session(_sess(host, origin_surface="jarvis")) == {}, host
    # Nor is it anybody's origin host.
    agents_conn = hosts._hosts["s-agents"].conn
    assert hosts.for_session(_sess(None, origin_conn=agents_conn)) == {}
    assert [s for s, _ in hosts.role_hosts("agents")] == ["s-agents"]
    assert [s for s, _ in hosts.role_hosts("jarvis", "snowpea-browser-jarvis")] == ["s-jarvis"]


def test_with_only_jarvis_connected_browser_finds_nothing() -> None:
    hosts = _hosts()
    del hosts._hosts["s-person"]
    assert hosts.browser_hosts() == []
    assert hosts.for_session(_sess("browser")) == {}


def test_a_core_launched_browser_owns_no_session() -> None:
    jarvis = _conn("s-jarvis", "snowpea-browser-jarvis", "jarvis")
    assert owns_session(jarvis, "snowpea-browser-jarvis", "browser", None) is False
    assert owns_session(jarvis, "browser", "browser", "snowpea-browser-jarvis") is False
    person = _conn("s-person", "snowpea-browser-A", "person")
    assert owns_session(person, "snowpea-browser-A", "browser", None) is True


# ---------------------------------------------------------------------------
# end to end with the fake module
# ---------------------------------------------------------------------------


async def test_a_project_session_browses_in_its_own_agents_process(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin"))
    service = _service(daemon)
    first = await _session(daemon, tmp_path)
    result = await browser.browser_navigate(_ctx(daemon, first), {"url": "example.com"})
    assert result.ok, result.error
    assert result.output.startswith("fake:agents:browser_navigate:")
    assert '"url": "https://example.com"' in result.output
    assert first.agent_browser == "module"
    assert first.summary().agentBrowser == "module"
    assert chromium.calls == []
    inst = service.instance("agents", first.id)
    assert inst is not None and inst.alive and inst.state == "ready"
    # The host was granted the agents role, for this key only, by the nonce.
    conn = HOST_TOOLS.connection(inst.surface)
    assert conn.host_role == "agents" and conn.browser_profile_key == first.id
    profile = home / "browser" / "sessions" / first.id / "profile"
    assert stat.S_IMODE(profile.stat().st_mode) == 0o700
    started = [e for e in fake_log(profile) if e["event"] == "start"][0]
    assert started["nonceInEnv"] is True
    assert not any("SNOWPEA_LAUNCH_NONCE" in a or "TOKEN" in a for a in started["argv"])
    assert "--snowpea-host-role=agents" in started["argv"]
    # A sub-agent shares its root's process; another root gets its own.
    child = await daemon.core.sessions.create(workdir=first.workdir, parent_session_id=first.id,
                                              kind="subagent")
    await browser.browser_snapshot(_ctx(daemon, child, "c2"), {})
    assert service.instance("agents", child.id) is None
    second = await _session(daemon, tmp_path)
    result = await browser.browser_click(_ctx(daemon, second, "c3"), {"selector": "#go"})
    assert result.ok and result.output.startswith("fake:agents:browser_click:")
    assert len(service.running("agents")) == 2
    assert {i["role"] for i in service.instances_info()} == {"agents"}
    # Its downloads go to the session's own folder.
    from snowpea_core.session.paths import resolve

    invoked = [e for e in fake_log(profile) if e["event"] == "invoke"]
    assert invoked[0]["downloadDir"] == resolve(first, daemon.core).wire()["downloadsDir"]
    # Review #6: no call of the session runs on it now: it may not ask in it.
    other = service.instance("agents", second.id)
    assert not HOST_TOOLS.serves(first, inst.surface)
    assert not HOST_TOOLS.serves(first, other.surface)


async def test_payment_asks_from_a_core_launched_browser_are_denied(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    from snowpea_core.server.host_handlers import approval_ask_handler
    from snowpea_core.server.protocol import ApprovalAskParams

    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir))
    session = await _session(daemon, tmp_path)
    await browser.browser_navigate(_ctx(daemon, session), {"url": "https://shop.test"})
    inst = _service(daemon).instance("agents", session.id)
    conn = HOST_TOOLS.connection(inst.surface)
    set_mode(bin_dir, {"answerDelay": 3})
    # The asks come while the click runs on that host (review #6).
    click = asyncio.ensure_future(
        browser.browser_click(_ctx(daemon, session, "c-click"), {"selector": "#buy"}))
    for _ in range(100):
        if any(c.session_id == session.id for c in HOST_TOOLS._inflight.values()):
            break
        await asyncio.sleep(0.02)
    for extra in ({"risk": "payment"}, {"tool": "browser_click.checkout"}):
        params = ApprovalAskParams.model_validate({
            "sessionId": session.id, "tool": "browser_click", "permission": "network",
            "args": {"selector": "#buy"}, "reason": "buy it", **extra})
        answer = await approval_ask_handler(conn, params, daemon.core)
        assert answer.decision == "deny", extra
    await click


async def test_not_installed_falls_back_to_chromium_with_one_notice(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    session = await _session(daemon, tmp_path)
    first = await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    assert first.ok
    assert "snowpea install browser" in first.output
    assert first.meta and "notice" in first.meta
    second = await browser.browser_navigate(_ctx(daemon, session, "c2"), {"url": "https://b.test"})
    assert second.ok and "[notice]" not in second.output
    assert session.agent_browser == "chromium"
    assert session.summary().agentBrowser == "chromium"
    # Sticky: the module installed later does not move this session.
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    await browser.browser_navigate(_ctx(daemon, session, "c3"), {"url": "https://c.test"})
    assert [url for _, url in chromium.calls] == ["https://a.test", "https://b.test",
                                                  "https://c.test"]
    assert _service(daemon).running("agents") == []


async def test_max_sessions_overflow_falls_back_to_chromium(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    daemon.core.settings.browser.agents.maxSessions = 1
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    one = await _session(daemon, tmp_path)
    two = await _session(daemon, tmp_path)
    assert (await browser.browser_navigate(_ctx(daemon, one), {"url": "https://a.test"})).ok
    result = await browser.browser_navigate(_ctx(daemon, two), {"url": "https://b.test"})
    assert result.ok and "maxSessions" in result.output
    assert two.agent_browser == "chromium"
    assert chromium.calls == [(two.id, "https://b.test")]
    assert len(_service(daemon).running("agents")) == 1


async def test_idle_stop_kills_the_process_and_revokes_its_nonce(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium, http: aiohttp.ClientSession
) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    service = _service(daemon)
    session = await _session(daemon, tmp_path)
    await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    inst = service.instance("agents", session.id)
    pid = inst.pid
    assert browser_nonce.process_start(pid) is not None
    records = json.loads(browser_nonce.nonce_file(daemon.core.paths.home).read_text())
    # The launch nonce and, once the host said hello, its rotated successor.
    assert {r["pid"] for r in records["nonces"].values()} == {pid}
    # Not idle yet: nothing stops.
    assert await service.reap_idle() == []
    daemon.core.settings.browser.agents.sessionIdleMinutes = 0.0001
    await asyncio.sleep(0.05)
    stopped = await service.reap_idle()
    assert stopped == [inst]
    assert await _gone(pid)
    assert inst.state == "stopped" and not inst.alive
    assert service.instance("agents", session.id) is None
    records = json.loads(browser_nonce.nonce_file(daemon.core.paths.home).read_text())
    assert records["nonces"] == {}
    # The profile stays; the next call launches the key again.
    assert (daemon.core.paths.home / "browser" / "sessions" / session.id / "profile").is_dir()
    daemon.core.settings.browser.agents.sessionIdleMinutes = 15
    again = await browser.browser_navigate(_ctx(daemon, session, "c2"), {"url": "https://b.test"})
    assert again.ok and again.output.startswith("fake:agents:")
    assert service.instance("agents", session.id).pid != pid


async def test_a_process_that_ignores_sigterm_is_killed_with_its_group(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir, {"ignoreTerm": True}))
    service = _service(daemon)
    service.stop_grace = 0.5
    session = await _session(daemon, tmp_path)
    await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    inst = service.instance("agents", session.id)
    pid = inst.pid
    await service.stop("agents", session.id, reason="test")
    assert await _gone(pid)
    assert inst.proc.returncode is not None


async def test_session_close_ends_it_in_the_host(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    session = await _session(daemon, tmp_path)
    await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    profile = daemon.core.paths.home / "browser" / "sessions" / session.id / "profile"
    await daemon.core.sessions.close(session.id)
    for _ in range(100):
        notes = [e for e in fake_log(profile) if e["event"] == "notify"]
        if notes:
            break
        await asyncio.sleep(0.05)
    assert {"event": "notify", "method": "host.session.end",
            "params": {"sessionId": session.id}} in notes


async def test_clear_profile_stops_the_process_then_deletes_exactly_its_folder(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin"))
    service = _service(daemon)
    one = await _session(daemon, tmp_path)
    two = await _session(daemon, tmp_path)
    for session in (one, two):
        await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    pid = service.instance("agents", one.id).pid
    assert await service.clear_profile(one.id) is True
    assert await _gone(pid)
    assert not (home / "browser" / "sessions" / one.id).exists()
    assert (home / "browser" / "sessions" / two.id / "profile").is_dir()
    assert service.instance("agents", two.id).alive
    assert await service.clear_profile(one.id) is False  # nothing left
    for bad in ("../x", "..", "a/b"):
        with pytest.raises(browser_agents.BrowserUnavailable):
            await service.clear_profile(bad)
    # A key folder that is a link is never followed.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    (home / "browser" / "sessions" / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(browser_agents.BrowserUnavailable):
        await service.clear_profile("linked")
    assert (outside / "keep.txt").exists()


async def test_session_delete_clears_its_profile(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium, http: aiohttp.ClientSession
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin"))
    client = await connect(http, daemon)
    workdir = tmp_path / "project"
    workdir.mkdir()
    created = await client.ok("session.create", {"workdir": str(workdir)})
    session = daemon.core.sessions.get(created["sessionId"])
    await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    pid = _service(daemon).instance("agents", session.id).pid
    await client.ok("session.delete", {"sessionId": session.id})
    assert await _gone(pid)
    assert not (home / "browser" / "sessions" / session.id).exists()


async def test_profile_busy_when_another_live_process_holds_the_lock(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin"))
    session = await _session(daemon, tmp_path)
    profile = browser_agents.ensure_profile(home, "agents", session.id)
    lock = profile / "SingletonLock"
    lock.symlink_to(f"{socket.gethostname()}-{os.getpid()}")
    result = await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
    assert result.ok and "another process" in result.output  # Chromium, with the notice
    assert lock.is_symlink()  # never deleted
    assert _service(daemon).running("agents") == []


async def test_a_browser_that_never_connects_is_stopped(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin", {"noConnect": True}))
    service = _service(daemon)
    service.ready_timeout = 1.0
    service.stop_grace = 0.5
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        await service.ensure("agents", "k-1")
    assert info.value.code == "not_ready"
    profile = daemon.core.paths.home / "browser" / "sessions" / "k-1" / "profile"
    pid = [e for e in fake_log(profile) if e["event"] == "start"][0]["pid"]
    assert await _gone(pid)
    assert service.running("agents") == []


async def test_the_module_hooks_busy_report_and_stopped(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = write_fake(tmp_path / "module")
    monkeypatch.setattr(browser_module, "usable_record", lambda ctx: {
        "path": str(exe), "version": "154.0.1.1-41", "roles": ["jarvis", "agents"]})
    module = browser_module.service_of(daemon.core)
    reports: list[bool] = []
    stopped: list[str] = []
    monkeypatch.setattr(module, "report_launch", lambda *, ok: reports.append(ok))
    monkeypatch.setattr(module, "processes_stopped", lambda: stopped.append("x"))
    service = _service(daemon)
    assert module.busy_probe is not None and module.busy_probe() is False
    await service.ensure("agents", "k-2")
    assert reports == [True]
    assert module.busy_probe() is True
    await service.stop("agents", "k-2")
    assert module.busy_probe() is False
    assert stopped == ["x"]


# ---------------------------------------------------------------------------
# the Jarvis instance
# ---------------------------------------------------------------------------


async def test_jarvis_browser_start_status_stop_and_ledger(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    home = daemon.core.paths.home
    client = await connect(http, daemon)
    status = await client.ok("jarvis.browser.status")
    assert status["state"] == "unavailable" and status["reason"] == "not_installed"
    frame = await client.call("jarvis.browser.start")
    assert frame["error"]["data"]["details"]["reason"] == "not_installed"
    write_locator(home, write_fake(tmp_path / "bin"))
    status = await client.ok("jarvis.browser.start")
    assert status["state"] == "ready" and status["provider"] == "snowpea"
    pid = status["pid"]
    assert status["profile"]["path"] == str(home / "jarvis" / "browser" / "profile")
    inst = _service(daemon).instance("jarvis")
    conn = HOST_TOOLS.connection(inst.surface)
    assert conn.host_role == "jarvis" and conn.client_id == "snowpea-browser-jarvis"
    # A Jarvis worker sees its tools through the alias; nobody else does.
    worker = await daemon.core.sessions.create(workdir=tmp_path, origin_surface="jarvis")
    worker.host_tools_from = JARVIS_BROWSER_ALIAS
    assert "repl" in HOST_TOOLS.for_session(worker)
    assert worker.summary().jarvisBrowser is True
    project = await _session(daemon, tmp_path)
    project.host_tools_from = JARVIS_BROWSER_ALIAS
    assert HOST_TOOLS.for_session(project) == {}
    assert browser_providers.host_browser_attached(project) is False
    # Downloads of the Jarvis browser go to <jarvis folder>/downloads with a cap.
    from snowpea_core.tools.host_tools import role_invoke_fields

    fields = role_invoke_fields(daemon.core, worker, "jarvis", {})
    assert fields["downloadDir"].endswith(os.sep + "downloads")
    assert fields["maxDownloadBytes"] == 50 * 1024 * 1024
    # It is kept while a Jarvis browser session is open, then stops when idle.
    daemon.core.settings.jarvis.browser.idleMinutes = 0.0001
    await asyncio.sleep(0.05)
    assert await _service(daemon).reap_idle() == []
    await daemon.core.sessions.close(worker.id)
    stopped = await client.ok("jarvis.browser.stop")
    assert stopped["state"] in ("stopped", "unavailable")
    assert await _gone(pid)
    ledger = (home / "jarvis" / "ledger.jsonl").read_text(encoding="utf-8")
    actions = [json.loads(line)["action"] for line in ledger.splitlines()
               if json.loads(line).get("type") == "browser"]
    assert actions[:3] == ["launched", "ready", "stopped"]
    assert "Nonce" not in ledger and daemon.token not in ledger


async def test_jarvis_crash_restarts_once_then_stays_failed(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir, {"exitAfter": 0.3}))
    service = _service(daemon)

    async def crash() -> None:
        await service.ensure("jarvis")
        inst = service.instance("jarvis")
        for _ in range(200):
            if not inst.alive and inst.watcher is not None and inst.watcher.done():
                return
            await asyncio.sleep(0.05)
        raise AssertionError("the fake did not exit")

    await crash()
    assert service.jarvis_status()["state"] != "failed"
    await crash()
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        await service.ensure("jarvis")
    assert info.value.code == "failed"
    client = await connect(http, daemon)
    assert (await client.ok("jarvis.browser.status"))["state"] == "failed"
    # The person's start clears it.
    set_mode(bin_dir, {})
    status = await client.ok("jarvis.browser.start")
    assert status["state"] == "ready"
    await client.ok("jarvis.browser.stop")


async def test_a_jarvis_task_worker_browses_in_jarvis_s_instance(
    daemon: Daemon, tmp_path: Path, chromium: FakeChromium
) -> None:
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE

    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    worker = await _session(daemon, tmp_path, origin_surface=TASK_WORKER_SURFACE)
    result = await browser.browser_navigate(_ctx(daemon, worker), {"url": "https://a.test"})
    assert result.ok and result.output.startswith("fake:jarvis:browser_navigate:")
    service = _service(daemon)
    assert service.instance("jarvis") is not None
    assert service.running("agents") == []
    assert not (daemon.core.paths.home / "browser" / "sessions" / worker.id).exists()


async def test_jarvis_browser_off_is_refused(daemon: Daemon, tmp_path: Path) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    daemon.core.settings.jarvis.browser.provider = "off"
    with pytest.raises(browser_agents.BrowserUnavailable) as info:
        await _service(daemon).ensure("jarvis")
    assert info.value.code == "off"


async def test_daemon_stop_stops_every_launched_process(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home", {"memory": {"enabled": False}})
    try:
        write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
        service = _service(daemon)
        await service.ensure("agents", "k-a")
        await service.ensure("jarvis")
        pids = [inst.pid for inst in service.instances.values()]
        assert len(pids) == 2
    finally:
        await daemon.stop()
    for pid in pids:
        assert await _gone(pid)


def test_a_stopped_daemon_leaves_no_approval_hook(tmp_path: Path) -> None:
    async def run() -> None:
        daemon = await make_daemon(tmp_path / "home", {"memory": {"enabled": False}})
        hook = _service(daemon).serving_surface
        assert hook in HOST_TOOLS.servers
        await daemon.stop()
        assert hook not in HOST_TOOLS.servers

    asyncio.run(run())
