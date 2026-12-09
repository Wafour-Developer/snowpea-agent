"""M90 WP8: human steps of core-launched browsers and the view relay (§9, browser reply §6).

The browser is a FAKE module executable written from the Python literal below
and launched by core exactly as it launches the module (as in
``test_m90_agent_browser.py``).  It opens a step with ``host.human.needed``
when it is sent to a ``/login`` URL, answers ``host.human.answer`` and
``host.view.*`` and logs what it received to its profile folder.  The real
browser is never run; every process is stopped through core's own handle.
Codes, tickets and typed text are Python literals of this file only.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
from _support import Daemon, connect, make_daemon

from snowpea_core import browser_agents
from snowpea_core.config.settings import Settings
from snowpea_core.jarvis import login_handoff
from snowpea_core.jarvis.login_handoff import HandoffStore, StepError
from snowpea_core.server import login_handoff_handlers as handlers
from snowpea_core.server import protocol
from snowpea_core.server.errors import RpcError
from snowpea_core.server.person_gate import PERSON_METHODS
from snowpea_core.server.settings_gate import REMOTE_LOGIN_ALLOWED
from snowpea_core.session.manager import person_only_event
from snowpea_core.tools import browser
from snowpea_core.tools.host_tools import HOST_TOOLS, _Host
from snowpea_core.tools.registry import ToolContext

FAKE_BROWSER = r'''
import asyncio, base64, json, os, sys
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

flags = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
role = flags["snowpea-host-role"]
profile = Path(flags["user-data-dir"])
client_id = flags["snowpea-host-client-id"]
here = Path(__file__).resolve().parent
mode_file = here / "mode.json"
log_file = profile / "fake-log.jsonl"


def mode():
    return json.loads(mode_file.read_text()) if mode_file.exists() else {}


def note(**fields):
    with open(log_file, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(fields) + "\n")


NAMES = ["browser_navigate", "browser_click", "browser_type", "browser_press",
         "browser_scroll", "browser_snapshot", "browser_screenshot", "browser_console"]
NAMES.append("browser_fill" if role == "agents" else "repl")
TOOLS = [{"name": n, "description": n, "permission": "network",
          "inputSchema": {"type": "object", "properties": {}}} for n in NAMES]
JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"F" * 300).decode()
BIG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"B" * (210 * 1024)).decode()


async def main():
    home = Path(os.environ["SNOWPEA_HOME"])
    advert = json.loads((home / "daemon.json").read_text())
    pending = {}
    counter = [0]
    steps = {}
    async with aiohttp.ClientSession() as http:
        ws = await http.ws_connect(f"http://127.0.0.1:{advert['port']}/ws",
                                   max_msg_size=16 * 1024 * 1024)

        async def call(method, params):
            counter[0] += 1
            fut = asyncio.get_running_loop().create_future()
            pending[counter[0]] = fut
            await ws.send_json({"jsonrpc": "2.0", "id": counter[0], "method": method,
                                "params": params})
            return await fut

        async def notify(method, params):
            await ws.send_json({"jsonrpc": "2.0", "method": method, "params": params})

        async def reply(frame, result):
            await ws.send_json({"jsonrpc": "2.0", "id": frame["id"], "result": result})

        async def invoke(frame):
            p = frame["params"]
            note(event="invoke", name=p["name"], ttl=p.get("humanStepTtlMs"))
            url = str(p["args"].get("url") or "")
            if "/login" not in url:
                await reply(frame, {"ok": True, "output": "page"})
                return
            parts = urlsplit(url)
            live = mode()
            step_id = "st-" + str(len(steps) + 1)
            done = asyncio.get_running_loop().create_future()
            steps[step_id] = done
            step = {"stepId": step_id, "sessionId": p["sessionId"], "targetId": "t1",
                    "origin": f"{parts.scheme}://{parts.netloc}", "url": url,
                    "state": "waiting", "attempt": 1, "canView": bool(live.get("canView")),
                    "need": {"kind": live.get("needKind", "otp"), "otpChannel": "sms",
                             "hint": "Enter the code we sent\x07 to your phone",
                             "extraFutureField": 1},
                    "futureField": True}
            await notify("host.human.needed", {"step": step})
            if live.get("pending"):
                await reply(frame, {"ok": False, "error": "HumanStepPending",
                                    "meta": {"humanStepPending": {"stepId": step_id}}})
                return
            outcome = await done
            await reply(frame, {"ok": outcome == "resolved", "output": f"login {outcome}"})

        async def answer(frame):
            p = frame["params"]
            a = p["answer"]
            note(event="answer", stepId=p["stepId"], type=a.get("type"), code=a.get("code"),
                 reason=a.get("reason"))
            outcome = {"otp": "resolved", "done": "resolved",
                       "cancel": "cancelled"}.get(a.get("type"), "resolved")
            await reply(frame, {"state": "resolved" if outcome == "resolved" else "cancelled",
                                "wall": {"present": False}})
            await notify("host.human.ended", {"stepId": p["stepId"], "outcome": outcome,
                                              "wall": {"present": False}})
            fut = steps.get(p["stepId"])
            if fut is not None and not fut.done():
                fut.set_result(outcome)

        async def view_start(frame):
            p = frame["params"]
            note(event="view.start", viewId=p["viewId"], maxFps=p["maxFps"])
            await reply(frame, {"width": 800, "height": 600})
            for seq in range(4):
                await notify("host.view.frame", {"viewId": p["viewId"], "seq": seq,
                                                 "data": JPEG, "width": 800, "height": 600})
            await notify("host.view.frame", {"viewId": p["viewId"], "seq": 9, "data": BIG,
                                             "width": 800, "height": 600})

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
                method = frame["method"]
                if method == "tool.invoke":
                    asyncio.ensure_future(invoke(frame))
                elif method == "host.human.answer":
                    asyncio.ensure_future(answer(frame))
                elif method == "host.view.start":
                    asyncio.ensure_future(view_start(frame))
                elif method == "host.human.status":
                    await reply(frame, {"steps": []})
                elif frame.get("id") is None:
                    note(event="notify", method=method, params=frame.get("params"))

        reader = asyncio.ensure_future(read())
        hello = {"token": advert["token"], "clientVersion": "fake-module",
                 "protocolVersion": advert["protocolVersion"], "clientKind": "browser",
                 "clientId": client_id, "hostRole": role,
                 "launchNonce": os.environ.get("SNOWPEA_LAUNCH_NONCE")}
        await call("system.hello", hello)
        await call("tool.register", {"tools": TOOLS, "capabilities": ["hostHumanSteps"]})
        note(event="registered")
        await reader


asyncio.run(main())
'''

#: Test data only (Python literals): a one-time code and typed text.
CODE_TYPED = "482 913"
CODE_SENT = "482913"
TYPED_TEXT = "s3cret-typed-in-view"


def write_fake(folder: Path, mode: dict[str, Any] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "fake-snowpea-browser"
    exe.write_text(f"#!{sys.executable} -I\n" + FAKE_BROWSER, encoding="utf-8")
    exe.chmod(0o755)
    (folder / "mode.json").write_text(json.dumps(mode or {}), encoding="utf-8")
    return exe


def write_locator(home: Path, exe: Path) -> None:
    data = {"path": str(exe), "version": "154.0.1.1-40", "headlessAgent": True,
            "minCore": "0.0.0", "roles": ["jarvis", "agents"]}
    (home / "browser-install.json").write_text(json.dumps(data), encoding="utf-8")


def fake_log(home: Path) -> list[dict[str, Any]]:
    path = home / "jarvis" / "browser" / "profile" / "fake-log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


async def until(check: Any, timeout: float = 15.0) -> Any:
    for _ in range(int(timeout / 0.05)):
        found = check()
        if found:
            return found
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met in time")


@pytest.fixture
async def daemon(tmp_path: Path) -> AsyncIterator[Daemon]:
    daemon = await make_daemon(tmp_path / "home", {"memory": {"enabled": False}})
    service = browser_agents.service_of(daemon.core)
    service.ready_timeout = 20.0
    service.stop_grace = 2.0
    try:
        yield daemon
    finally:
        await daemon.stop()


async def _worker(daemon: Daemon, tmp_path: Path) -> Any:
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE

    workdir = tmp_path / "project"
    workdir.mkdir(exist_ok=True)
    return await daemon.core.sessions.create(workdir=workdir, origin_surface=TASK_WORKER_SURFACE)


def _ctx(daemon: Daemon, session: Any, call: str = "c1") -> ToolContext:
    return ToolContext(session=session, core=daemon.core, backend=None,  # type: ignore[arg-type]
                       call_id=call)


def _all_bytes(home: Path) -> bytes:
    """Every file core wrote under the home, except the fake browser's own log."""
    out = b""
    for path in sorted(home.rglob("*")):
        if path.is_file() and path.name != "fake-log.jsonl":
            out += path.read_bytes()
    return out


# ---------------------------------------------------------------------------
# contract
# ---------------------------------------------------------------------------


def test_contract_capabilities_methods_events_and_gates() -> None:
    for cap in ("hostHumanSteps", "browserLoginHandoff", "browserRemoteView"):
        assert cap in protocol.CAPABILITIES
    person = ["browser.login.list", "browser.login.open", "browser.login.code",
              "browser.login.done", "browser.login.cancel", "browser.view.open",
              "browser.view.input", "browser.view.ack", "browser.view.close"]
    host = ["host.human.needed", "host.human.ended", "host.view.frame", "host.view.ended"]
    for name in person + host:
        assert name in protocol.METHODS and name in protocol.IMPLEMENTED_METHODS, name
    for name in person:
        assert PERSON_METHODS[name] is False, name  # a person, a remote web login too
        assert name in REMOTE_LOGIN_ALLOWED, name
    for name in host:
        assert name not in PERSON_METHODS and name not in REMOTE_LOGIN_ALLOWED, name
    for name in ("host.human.answer", "host.human.status", "host.view.start",
                 "host.view.input", "host.view.ack", "host.view.stop"):
        assert protocol.METHODS[name].direction == "s2c", name
    assert person_only_event("browser.login.pending")
    assert person_only_event("browser.login.resolved")
    for event in ("browser.login.pending", "browser.login.resolved", "browser.view.frame",
                  "browser.view.ended"):
        assert event in protocol.EVENTS
    settings = Settings()
    assert settings.jarvis.browser.loginTimeoutMinutes == 20
    assert settings.jarvis.browser.remoteView is True
    # A newer browser's extra step fields are ignored, not refused.
    protocol.HostHumanNeededParams.model_validate(
        {"step": {"stepId": "s", "sessionId": "x", "newField": 1,
                  "need": {"kind": "otp", "newer": True}}})


# ---------------------------------------------------------------------------
# end to end with the fake module
# ---------------------------------------------------------------------------


async def test_a_code_step_end_to_end(daemon: Daemon, tmp_path: Path) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin", {"needKind": "otp"}))
    worker = await _worker(daemon, tmp_path)
    async with aiohttp.ClientSession() as http:
        person = await connect(http, daemon)
        call = asyncio.ensure_future(browser.browser_navigate(
            _ctx(daemon, worker), {"url": "https://shop.test/login"}))
        pending = await until(lambda: person.of_method("browser.login.pending"))
        handoff = pending[0]["handoff"]
        assert handoff["sessionId"] == worker.id and handoff["role"] == "jarvis"
        assert handoff["origin"] == "https://shop.test"
        assert handoff["need"]["kind"] == "otp" and "code" in handoff["modes"]
        # The page's hint is cleaned (no control characters) and stays a hint.
        assert "\x07" not in handoff["need"]["hint"]
        listed = await person.ok("browser.login.list", {"sessionId": worker.id})
        assert [h["id"] for h in listed["handoffs"]] == [handoff["id"]]
        # The host call's deadline waits for the person while the step is open.
        assert login_handoff.waiting(daemon.core, worker.id)
        # A code that is not one is refused before it reaches the browser.
        bad = await person.call("browser.login.code", {"id": handoff["id"], "code": "1;rm"})
        assert bad["error"]["data"]["details"]["reason"] == "bad_code"
        state = await person.ok("browser.login.code", {"id": handoff["id"], "code": CODE_TYPED})
        assert state["wall"] is False
        result = await asyncio.wait_for(call, 15)
        assert result.ok, result.error
        resolved = await until(lambda: person.of_method("browser.login.resolved"))
        assert resolved[0]["outcome"] == "resolved"
        await person.stop()
    answers = [e for e in fake_log(home) if e["event"] == "answer"]
    assert answers == [{"event": "answer", "stepId": "st-1", "type": "otp", "code": CODE_SENT,
                        "reason": None}]
    invoked = [e for e in fake_log(home) if e["event"] == "invoke"]
    assert invoked[0]["ttl"] == 20 * 60_000
    assert login_handoff.store_of(daemon.core).list() == []
    # The login is recorded (origin and time only), and the ledger has no code.
    status = browser_agents.service_of(daemon.core).jarvis_status(with_size=False)
    assert [r["origin"] for r in status["logins"]] == ["https://shop.test"]
    ledger = (home / "jarvis" / "ledger.jsonl").read_text(encoding="utf-8")
    assert "handoff_opened" in ledger and "handoff_ended" in ledger
    # The code is nowhere core writes: store, ledger, logs, logins.
    assert CODE_SENT.encode() not in _all_bytes(home)
    assert b"482 913" not in _all_bytes(home)


async def test_a_pending_step_resumes_the_session_when_done(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from snowpea_core.agent import loop as agent_loop

    started: list[dict[str, Any]] = []
    monkeypatch.setattr(agent_loop, "start_turn",
                        lambda core, session, text, **kw: started.append(
                            {"session": session.id, **kw}) or "turn-x")
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin", {"needKind": "device_approval",
                                                      "pending": True}))
    worker = await _worker(daemon, tmp_path)
    result = await browser.browser_navigate(_ctx(daemon, worker),
                                            {"url": "https://bank.test/login"})
    assert not result.ok  # HumanStepPending: the call came back, the step stays open
    store = login_handoff.store_of(daemon.core)
    step = store.list(worker.id)[0]
    assert step.resume is True and step.need["kind"] == "device_approval"
    assert "code" not in step.wire()["modes"]
    async with aiohttp.ClientSession() as http:
        person = await connect(http, daemon)
        # A code is refused for a step that does not ask for one.
        refused = await person.call("browser.login.code", {"id": step.id, "code": "123456"})
        assert refused["error"]["data"]["details"]["reason"] == "not_otp"
        await person.ok("browser.login.done", {"id": step.id})
        await person.stop()
    await until(lambda: started)
    assert started[0]["session"] == worker.id and started[0]["initiator"] == "system"
    assert "finished the login step on https://bank.test" in started[0]["model_text"]


async def test_the_view_relays_frames_within_caps_and_input_from_its_viewer_only(
    daemon: Daemon, tmp_path: Path
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin", {"needKind": "captcha", "canView": True}))
    worker = await _worker(daemon, tmp_path)
    async with aiohttp.ClientSession() as http:
        person = await connect(http, daemon)
        other = await connect(http, daemon)
        call = asyncio.ensure_future(browser.browser_navigate(
            _ctx(daemon, worker), {"url": "https://forum.test/login"}))
        pending = await until(lambda: person.of_method("browser.login.pending"))
        handoff = pending[0]["handoff"]
        assert {"view", "remote", "done", "cancel"} <= set(handoff["modes"])
        opened = await person.ok("browser.view.open", {"handoffId": handoff["id"]})
        assert (opened["width"], opened["height"], opened["maxFps"]) == (800, 600, 5)
        frames = await until(lambda: person.of_method("browser.view.frame"))
        await asyncio.sleep(0.5)
        frames = person.of_method("browser.view.frame")
        # 5 fps and 2 unacknowledged at most: a burst of four sent at once passes one
        # frame (two when the machine is slow enough to space them 0.2 s apart); the
        # 210 KB frame never passes.
        seqs = [f["seq"] for f in frames]
        assert seqs[0] == 0 and len(seqs) <= 2 and 9 not in seqs, seqs
        assert other.of_method("browser.view.frame") == []
        view_id = opened["viewId"]
        for seq in seqs:
            await person.ok("browser.view.ack", {"viewId": view_id, "seq": seq})
        events = [{"kind": "pointer", "type": "down", "x": 10, "y": 20, "button": "left"},
                  {"kind": "text", "text": TYPED_TEXT}]
        await person.ok("browser.view.input", {"viewId": view_id, "events": events})
        # Another connection cannot type into this view, nor close it.
        stolen = await other.call("browser.view.input", {"viewId": view_id, "events": events})
        assert stolen["error"]["data"]["details"]["reason"] == "view_unknown"
        assert "error" in await other.call("browser.view.close", {"viewId": view_id})
        # Input outside the frame is refused.
        outside = await person.call("browser.view.input", {
            "viewId": view_id, "events": [{"kind": "pointer", "type": "move", "x": 5000,
                                           "y": 1}]})
        assert outside["error"]["data"]["details"]["reason"] == "bad_input"
        # Cancel stops the view and tells the host and the viewer.
        await person.ok("browser.login.cancel", {"id": handoff["id"]})
        ended = await until(lambda: person.of_method("browser.view.ended"))
        assert ended[0]["reason"] == "step_closed"
        result = await asyncio.wait_for(call, 15)
        assert not result.ok
        await person.stop()
        await other.stop()
    log = fake_log(home)
    inputs = [e for e in log if e["event"] == "notify" and e["method"] == "host.view.input"]
    assert len(inputs) == 1 and inputs[0]["params"]["events"][1]["text"] == TYPED_TEXT
    acks = [e["params"]["seq"] for e in log
            if e["event"] == "notify" and e["method"] == "host.view.ack"]
    assert sorted(acks) == [0, 1, 2, 3, 9]  # dropped frames are acked so the host never stalls
    assert any(e["event"] == "notify" and e["method"] == "host.view.stop" for e in log)
    assert [e["type"] for e in log if e["event"] == "answer"] == ["cancel"]
    # Nothing of the view is stored: no typed text, no frame bytes.
    stored = _all_bytes(home)
    assert TYPED_TEXT.encode() not in stored
    assert base64.b64encode(b"\xff\xd8\xff\xe0" + b"F" * 300) not in stored


async def test_host_methods_are_refused_from_people_and_plain_browsers(
    daemon: Daemon, tmp_path: Path
) -> None:
    worker = await _worker(daemon, tmp_path)
    step = {"step": {"stepId": "x", "sessionId": worker.id, "origin": "https://a.test"}}
    async with aiohttp.ClientSession() as http:
        person = await connect(http, daemon)
        refused = await person.call("host.human.needed", step)
        assert refused["error"]["data"]["details"]["reason"] == "not_core_host"
        frame = await person.call("host.view.frame", {"viewId": "v", "seq": 0, "data": "AA==",
                                                      "width": 1, "height": 1})
        assert "error" in frame
        await person.stop()
    assert login_handoff.store_of(daemon.core).list() == []


# ---------------------------------------------------------------------------
# the store with fake connections
# ---------------------------------------------------------------------------


class FakeHost:
    """A core-launched host connection (``hostRole`` jarvis) registered with HOST_TOOLS."""

    def __init__(self, surface: str = "s-fake-host") -> None:
        self.surface_id = surface
        self.client_kind = "browser"
        self.host_role = "jarvis"
        self.closed = False
        self.on_close: list[Any] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.notes: list[tuple[str, dict[str, Any]]] = []

    async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                   ) -> dict[str, Any]:
        self.calls.append((method, params))
        if method == "host.view.start":
            return {"width": 640, "height": 480}
        return {"state": "resolved", "wall": {"present": False}}

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        self.notes.append((method, params))


class Viewer:
    def __init__(self, *, remote: bool = False, tunnel: bool = False,
                 unlocked: bool = False) -> None:
        self.client_kind = "web"
        self.authenticated = True
        self.closed = False
        self.on_close: list[Any] = []
        self.remote_login = remote
        self.via_tunnel = tunnel
        self.tunnel_unlocked = lambda: unlocked
        self.surface_id = f"viewer-{id(self)}"
        self.got: list[tuple[str, dict[str, Any]]] = []

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        self.got.append((method, params))


class Hub:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        self.sent.append((method, params))


@pytest.fixture
def clean_host_tools() -> Any:
    """HOST_TOOLS is process-wide: in a serial run an earlier file can leave hosts,
    gone hosts, a role check or a server lookup behind (a browser service attached
    and never shut down). The test starts from an empty registry and gets the
    earlier state back afterwards."""
    saved = (dict(HOST_TOOLS._hosts), dict(HOST_TOOLS._gone),
             list(HOST_TOOLS.role_checks), list(HOST_TOOLS.servers))
    HOST_TOOLS._hosts.clear()
    HOST_TOOLS._gone.clear()
    HOST_TOOLS.role_checks.clear()
    HOST_TOOLS.servers.clear()
    try:
        yield HOST_TOOLS
    finally:
        HOST_TOOLS._hosts.clear()
        HOST_TOOLS._hosts.update(saved[0])
        HOST_TOOLS._gone.clear()
        HOST_TOOLS._gone.update(saved[1])
        HOST_TOOLS.role_checks[:] = saved[2]
        HOST_TOOLS.servers[:] = saved[3]


@pytest.fixture
async def fake(tmp_path: Path) -> AsyncIterator[SimpleNamespace]:
    settings = Settings()
    settings.web.remote.enabled = True
    sessions = SimpleNamespace(get=lambda sid: SimpleNamespace(id=sid), on_close=[])
    listener = SimpleNamespace(listening=True)
    core = SimpleNamespace(settings=settings, hub=Hub(), sessions=sessions,
                           paths=SimpleNamespace(home=tmp_path), web_remote=listener,
                           tunnel=SimpleNamespace(active=True, origin="https://tun.example"))
    store = HandoffStore(core)
    core.login_handoffs = store
    host = FakeHost()
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    store.check_host = lambda conn, session_id: "jarvis"  # type: ignore[method-assign]
    try:
        yield SimpleNamespace(core=core, store=store, host=host)
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)
        store.detach()


async def _open(fake: SimpleNamespace, **step: Any) -> Any:
    raw = {"stepId": "h1", "sessionId": "sess-1", "targetId": "t", "origin": "https://a.test",
           "need": {"kind": "captcha"}, "canView": True, **step}
    return await fake.store.needed(fake.host, raw)


async def test_a_remote_login_needs_a_fresh_ticket_and_the_tunnel_unlock(
    fake: SimpleNamespace,
) -> None:
    step = await _open(fake)
    other = await _open(fake, stepId="h2", sessionId="sess-2")
    local = Viewer()
    opened = await handlers.view_open_handler(
        local, protocol.BrowserViewOpenParams(handoffId=step.id), fake.core)
    assert opened.width == 640  # a local person needs no ticket
    remote = Viewer(remote=True)
    for ticket in (None, "made-up-ticket"):
        with pytest.raises(RpcError) as info:
            await handlers.view_open_handler(
                remote, protocol.BrowserViewOpenParams(handoffId=step.id, ticket=ticket),
                fake.core)
        assert info.value.data["reason"] == "bad_ticket"
    link = await handlers.login_open_handler(
        local, protocol.BrowserLoginOpenParams(id=step.id, mode="remote"), fake.core)
    assert link.link == f"https://tun.example/web/#/jarvis/login/{step.id}?ticket={link.ticket}"
    # Bound to its step: not for another one.
    with pytest.raises(RpcError):
        await handlers.view_open_handler(
            remote, protocol.BrowserViewOpenParams(handoffId=other.id, ticket=link.ticket),
            fake.core)
    # Through the tunnel without the unlock: refused, the ticket is not used up.
    locked = Viewer(remote=True, tunnel=True, unlocked=False)
    with pytest.raises(RpcError) as info:
        await handlers.view_open_handler(
            locked, protocol.BrowserViewOpenParams(handoffId=step.id, ticket=link.ticket),
            fake.core)
    assert info.value.data["reason"] == "terminal_locked"
    unlocked = Viewer(remote=True, tunnel=True, unlocked=True)
    await handlers.view_open_handler(
        unlocked, protocol.BrowserViewOpenParams(handoffId=step.id, ticket=link.ticket),
        fake.core)
    # The new viewer replaced the local one; the ticket is single use.
    assert ("browser.view.ended", {"viewId": opened.viewId, "reason": "replaced"}) in local.got
    with pytest.raises(RpcError) as info:
        await handlers.view_open_handler(
            remote, protocol.BrowserViewOpenParams(handoffId=step.id, ticket=link.ticket),
            fake.core)
    assert info.value.data["reason"] == "bad_ticket"
    # An expired ticket is refused.
    late = await handlers.login_open_handler(
        local, protocol.BrowserLoginOpenParams(id=step.id, mode="remote"), fake.core)
    base = fake.store.clock()
    fake.store.clock = lambda: base + login_handoff.TICKET_TTL_SEC + 1
    with pytest.raises(RpcError):
        await handlers.view_open_handler(
            remote, protocol.BrowserViewOpenParams(handoffId=step.id, ticket=late.ticket),
            fake.core)


async def test_remote_view_off_or_remote_web_down_offers_no_phone_link(
    fake: SimpleNamespace,
) -> None:
    step = await _open(fake)
    local = Viewer()
    fake.core.settings.jarvis.browser.remoteView = False
    with pytest.raises(RpcError) as info:
        await handlers.login_open_handler(
            local, protocol.BrowserLoginOpenParams(id=step.id, mode="remote"), fake.core)
    assert info.value.data["reason"] == "remote_view_off"
    fake.core.settings.jarvis.browser.remoteView = True
    fake.core.web_remote.listening = False
    with pytest.raises(RpcError) as info:
        await handlers.login_open_handler(
            local, protocol.BrowserLoginOpenParams(id=step.id, mode="remote"), fake.core)
    assert info.value.data["reason"] == "remote_not_running"
    # Viewing on this PC still works.
    assert (await handlers.login_open_handler(
        local, protocol.BrowserLoginOpenParams(id=step.id, mode="window"), fake.core)
            ).mode == "view"


async def test_core_expires_a_step_at_its_deadline_and_stops_its_view(
    fake: SimpleNamespace,
) -> None:
    fake.core.settings.jarvis.browser.loginTimeoutMinutes = 0.01  # 0.6 s
    step = await _open(fake)
    viewer = Viewer()
    await fake.store.open_view(step, viewer, None)
    await until(lambda: step.ended, timeout=5)
    assert ("browser.login.resolved", {"id": step.id, "sessionId": "sess-1",
                                       "origin": "https://a.test", "outcome": "expired"}
            ) in fake.core.hub.sent
    cancels = [p for m, p in fake.host.calls if m == "host.human.answer"]
    assert cancels[-1]["answer"] == {"type": "cancel", "reason": "expired"}
    assert any(m == "host.view.stop" for m, _ in fake.host.notes)
    assert viewer.got[-1][0] == "browser.view.ended"
    with pytest.raises(StepError):
        fake.store.get(step.id)


async def test_a_host_s_expiry_shortens_core_s_deadline_never_lengthens_it(
    fake: SimpleNamespace,
) -> None:
    now = fake.store.clock()
    soon = await _open(fake, expiresAt=(now + 60) * 1000)  # epoch milliseconds
    assert abs(soon.expires_at - (now + 60)) < 2
    late = await _open(fake, stepId="h9", sessionId="s9", expiresAt="2999-01-01T00:00:00Z")
    assert late.expires_at <= now + 20 * 60 + 2


async def test_only_the_step_s_own_host_ends_it_or_sends_frames(fake: SimpleNamespace) -> None:
    step = await _open(fake)
    stranger = FakeHost("s-other-host")
    assert await fake.store.ended_by_host(stranger, "h1", "resolved") is None
    viewer = Viewer()
    view = await fake.store.open_view(step, viewer, None)
    frame = {"viewId": view.view_id, "seq": 1, "width": 640, "height": 480,
             "data": base64.b64encode(b"\xff\xd8" + b"x" * 10).decode()}
    assert await fake.store.frame(stranger, frame) is False
    assert not any(m == "browser.view.frame" for m, _ in viewer.got)
    # Not a JPEG: dropped.
    assert await fake.store.frame(fake.host, {**frame, "data": "AAAA"}) is False
    assert await fake.store.frame(fake.host, frame) is True
    assert not step.ended
    assert await fake.store.ended_by_host(fake.host, "h1", "weird") is step
    assert fake.core.hub.sent[-1][1]["outcome"] == "failed"


async def test_a_closing_session_or_host_ends_its_steps(fake: SimpleNamespace) -> None:
    step = await _open(fake)
    await fake.store._session_closed("sess-1")
    assert step.ended and fake.core.hub.sent[-1][1]["outcome"] == "session_ended"
    second = await _open(fake, stepId="h2")
    fake.store._host_dropped(fake.host)
    await until(lambda: second.ended, timeout=5)
    assert fake.core.hub.sent[-1][1]["outcome"] == "host_gone"


async def test_a_code_through_the_tunnel_needs_the_terminal_unlock(
    fake: SimpleNamespace,
) -> None:
    step = await _open(fake, need={"kind": "otp"})
    params = protocol.BrowserLoginCodeParams(id=step.id, code="246810")
    locked = Viewer(remote=True, tunnel=True, unlocked=False)
    with pytest.raises(RpcError) as info:
        await handlers.login_code_handler(locked, params, fake.core)
    assert info.value.data["reason"] == "terminal_locked"
    assert not [p for m, p in fake.host.calls if m == "host.human.answer"]
    # Unlocked through the tunnel, or a remote login on the LAN: the code goes through.
    for conn in (Viewer(remote=True, tunnel=True, unlocked=True), Viewer(remote=True)):
        out = await handlers.login_code_handler(conn, params, fake.core)
        assert out.state == "resolved"
    sent = [p["answer"] for m, p in fake.host.calls if m == "host.human.answer"]
    assert sent == [{"type": "otp", "code": "246810"}] * 2


async def test_email_codes_are_off_until_the_person_opts_in(
    fake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    step = await _open(fake, need={"kind": "otp", "otpChannel": "email"})
    with pytest.raises(StepError) as info:
        await fake.store.answer_email_code(step.id, "123456", "no-reply@a.test", 9e12)
    assert info.value.reason == "email_codes_off"
    monkeypatch.setattr(login_handoff, "EMAIL_CODE_POLICY", lambda core, s: {"a.test"})
    for sender, when, code, reason in (
        ("no-reply@evil.test", 9e12, "123456", "sender"),
        ("no-reply@a.test.evil.test", 9e12, "123456", "sender"),
        ("no-reply@mail.a.test", step.opened_at - 5, "123456", "stale"),
        ("no-reply@mail.a.test", 9e12, "12ab56", "bad_code"),
    ):
        with pytest.raises(StepError) as info:
            await fake.store.answer_email_code(step.id, code, sender, when)
        assert info.value.reason == reason, sender
    out = await fake.store.answer_email_code(step.id, "123456", "no-reply@mail.a.test",
                                             step.opened_at + 1)
    assert out["state"] == "resolved"
    sent = [p for m, p in fake.host.calls if m == "host.human.answer"]
    assert sent[-1]["answer"] == {"type": "otp", "code": "123456"}


async def test_a_jarvis_step_tells_the_private_chat_only(tmp_path: Path) -> None:
    from snowpea_core.jarvis.messenger import MessengerBridge

    sent: list[tuple[str, str]] = []
    binding = SimpleNamespace(id="b1", state="active", user_id="u1")
    group_binding = SimpleNamespace(id="b2", state="active", user_id="u2")

    class Router:
        core = None

        def list(self) -> list[Any]:
            return [binding, group_binding]

        def private_chat(self, b: Any) -> str | None:
            return "dm-1" if b is binding else None

        async def no_private_chat(self, b: Any) -> None:
            return None

        async def send(self, b: Any, channel: str, text: str) -> None:
            sent.append((channel, text))

    bridge = MessengerBridge(Router())  # type: ignore[arg-type]
    bridge.service = SimpleNamespace(core=SimpleNamespace(settings=Settings()))  # type: ignore[assignment]
    await bridge.notify("login_step", {"id": "hs_1", "origin": "https://shop.test",
                                       "kind": "otp", "link": None})
    assert [c for c, _ in sent] == ["dm-1"]
    assert "https://shop.test" in sent[0][1] and "Never type passwords" in sent[0][1]


async def test_a_project_session_s_step_is_not_sent_to_the_messenger(
    fake: SimpleNamespace,
) -> None:
    told: list[Any] = []

    async def run(kind: str, params: dict[str, Any]) -> None:
        told.append((kind, params))

    fake.core.jarvis = SimpleNamespace(hooks=SimpleNamespace(notify=[run]), _run_hooks=run)
    fake.store.check_host = lambda conn, sid: "agents"  # type: ignore[method-assign]
    await _open(fake, stepId="p1", sessionId="proj")
    assert told == []
    fake.store.check_host = lambda conn, sid: "jarvis"  # type: ignore[method-assign]
    await _open(fake, stepId="j1", sessionId="jw")
    assert [k for k, _ in told] == ["login_step"]
    assert "ticket" not in json.dumps(told)


async def test_check_host_refuses_people_and_hosts_that_do_not_serve_the_session(
    tmp_path: Path, clean_host_tools: Any,
) -> None:
    sessions = SimpleNamespace(get=lambda sid: SimpleNamespace(id=sid, host_tools_from=None,
                                                               origin_surface=None,
                                                               origin_conn=None),
                               on_close=[])
    core = SimpleNamespace(settings=Settings(), hub=Hub(), sessions=sessions,
                           paths=SimpleNamespace(home=tmp_path))
    store = HandoffStore(core)
    with pytest.raises(StepError) as info:
        store.check_host(Viewer(), "s1")
    assert info.value.reason == "not_core_host"
    host = FakeHost("s-not-serving")
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    try:
        with pytest.raises(StepError) as info:
            store.check_host(host, "s1")
        assert info.value.reason == "not_serving"
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)
