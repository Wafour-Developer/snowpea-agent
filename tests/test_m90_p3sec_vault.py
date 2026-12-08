"""P3 security review, vault lane (p3sec-vault): the vault, browser_login and the hand-off.

Each test reproduces one finding of the Codex review of m90-p3 (b2f4dacd) and
failed on that commit.  Passwords, codes and hostile pages are Python literals
here, never shell strings.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_m90_browser_login as bl
import test_m90_vault as vt
from test_m90_agent_browser import write_fake, write_locator
from test_m90_browser_login import (
    ORIGIN,
    SENTINEL,
    TIMEOUT,
    USER,
    _answers,
    _ctx,
    _host_calls,
    _login_mode,
    _StepHost,
    _worker,
)
from test_m90_vault import PERSON, Rig, _Echo, _person, _vault

from snowpea_core import browser_agents
from snowpea_core.jarvis import login_handoff, vault, vault_capture, vault_login
from snowpea_core.jarvis.vault_login import LoginRefused, pick_field
from snowpea_core.providers.base import ChatMessage

OTHER_PW = "Old-Pw-1c7e!x"

daemon = bl.daemon
steps = bl.steps
rig = vt.rig


def _local_person() -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind="tui",
                           remote_login=False, client_version="0.3.0", client_id="tui-1",
                           surface_id="tui-s", locale=None)


async def _login_request(daemon: Any, seen: set[str]) -> Any:
    for _ in range(int(TIMEOUT / 0.02)):
        found = [r for r in daemon.core.approvals.list()
                 if r.tool == "browser_login" and r.requestId not in seen]
        if found:
            seen.add(found[-1].requestId)
            return found[-1]
        await asyncio.sleep(0.02)
    raise AssertionError("no browser_login approval")


def _fake_browser(daemon: Any, tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir))
    _login_mode(bin_dir)
    return bin_dir


def _fills(daemon: Any) -> list[dict[str, Any]]:
    return [c for c in _host_calls(daemon) if c["method"] == "host.credential.fill"]


# ---------------------------------------------------------------------------
# High: the secure hand-off bypasses allowSessions (fillStep)
# ---------------------------------------------------------------------------


async def test_a_hand_off_fill_follows_the_step_session_s_allowance(
        daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    core = daemon.core
    project = tmp_path / "proj"
    project.mkdir()
    session = await core.sessions.create(workdir=project)
    v = vault.vault_of(core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    store = login_handoff.store_of(core)
    host = _StepHost()
    host.surface_id = "s-p3sec-hand-off"
    host.host_role = "agents"
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    store.check_host = lambda conn, session_id: "agents"  # type: ignore[method-assign]
    try:
        step = await store.needed(host, {
            "stepId": "h1", "sessionId": session.id, "targetId": "t", "origin": ORIGIN,
            "need": {"kind": "credential"}, "canView": False})
        with pytest.raises(vault.VaultError) as info:
            await vault_login.fill_step(core, step.id, ref="example")
        assert info.value.code == "credential_not_allowed"
        assert [m for m, _p in host.calls if m == "host.human.answer"] == []
        # Allowed for that project: the person's choice in the secure form fills it.
        v.update("example", allow_sessions=[str(project)])
        out = await vault_login.fill_step(core, step.id, ref="example")
        assert out["step"]["state"] == "resolved"
        assert [p["answer"]["values"]["password"] for m, p in host.calls
                if m == "host.human.answer"] == [SENTINEL]
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)


# ---------------------------------------------------------------------------
# High: an in-flight browser_login uses stale authorization
# ---------------------------------------------------------------------------


async def test_an_in_flight_login_rechecks_the_policy_right_before_it_fills(
        daemon: Any, tmp_path: Path) -> None:
    _fake_browser(daemon, tmp_path)
    project = tmp_path / "proj"
    project.mkdir()
    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example",
          allow_sessions=[str(project)])
    person = _local_person()
    seen: set[str] = set()

    # 1. allowSessions withdrawn while the person's confirmation was pending.
    one = await daemon.core.sessions.create(workdir=project)
    task = asyncio.ensure_future(one.session_tools["browser_login"].run(
        _ctx(daemon, one), {"credential": "example"}))
    request = await _login_request(daemon, seen)
    v.update("example", allow_sessions=False)
    await daemon.core.approvals.respond(request.requestId, "allow", by="tui-s", conn=person)
    result = await asyncio.wait_for(task, TIMEOUT)
    assert not result.ok and result.meta["code"] == "credential_not_allowed"
    assert _fills(daemon) == []

    # 2. "ask me before each use" turned on during the wait: asked again.
    v.update("example", allow_sessions=[str(project)])
    two = await daemon.core.sessions.create(workdir=project)
    task = asyncio.ensure_future(two.session_tools["browser_login"].run(
        _ctx(daemon, two, "c2"), {"credential": "example"}))
    request = await _login_request(daemon, seen)
    v.update("example", confirm_each_use=True)
    await daemon.core.approvals.respond(request.requestId, "allow", by="tui-s", conn=person)
    again = await _login_request(daemon, seen)
    await daemon.core.approvals.respond(again.requestId, "deny", by="tui-s", conn=person)
    result = await asyncio.wait_for(task, TIMEOUT)
    assert not result.ok and result.meta["code"] == "declined"
    assert _fills(daemon) == []

    # 3. The vault switched off during the wait.
    v.update("example", confirm_each_use=False)
    three = await daemon.core.sessions.create(workdir=project)
    task = asyncio.ensure_future(three.session_tools["browser_login"].run(
        _ctx(daemon, three, "c3"), {"credential": "example"}))
    request = await _login_request(daemon, seen)
    daemon.core.settings.jarvis.vault.enabled = False
    await daemon.core.approvals.respond(request.requestId, "allow", by="tui-s", conn=person)
    result = await asyncio.wait_for(task, TIMEOUT)
    assert not result.ok and result.meta["code"] == "credential_not_allowed"
    assert _fills(daemon) == []


# ---------------------------------------------------------------------------
# High: Chromium can submit credentials outside their approved origin
# ---------------------------------------------------------------------------


class _Submitter:
    """A form's submit control (a JS handle of the fake page)."""

    def __init__(self) -> None:
        self.connected = True
        self.clicks = 0
        self.on_click: Any = None

    async def click(self) -> None:
        self.clicks += 1
        if self.on_click is not None:
            await self.on_click()


class _Form:
    def __init__(self, submitter: Any = "default") -> None:
        self.submitter = _Submitter() if submitter == "default" else submitter
        self.request_submits = 0

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        from snowpea_core.jarvis import vault_login as vl

        assert script == getattr(vl, "_REQUEST_SUBMIT_JS", None)
        self.request_submits += 1


class _Handle:
    def __init__(self, kind: str, name: str, page: Any = None, form: Any = "own") -> None:
        self.facts: dict[str, Any] = {
            "type": kind, "name": name, "ac": "", "visible": True, "enabled": True,
            "action": ORIGIN + "/login", "submitAction": None}
        self.filled: list[str] = []
        self.pressed: list[str] = []
        self.page = page
        self.on_fill: Any = None
        self.form = _Form() if form == "own" else form
        self.connected = True

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        from snowpea_core.jarvis import vault_login as vl

        if script == getattr(vl, "_BOUND_JS", None):
            form, submitter = arg
            return bool(self.connected and self.form is form and (
                (submitter is None and form.submitter is None)
                or (submitter is not None and submitter.connected
                    and form.submitter is submitter)))
        return {**self.facts, "hasForm": self.form is not None,
                "hasSubmitter": self.form is not None and self.form.submitter is not None}

    async def evaluate_handle(self, script: str) -> Any:
        from snowpea_core.jarvis import vault_login as vl

        if script == getattr(vl, "_FORM_JS", None):
            return self.form
        assert script == getattr(vl, "_SUBMITTER_JS", None)
        return self.form.submitter if self.form is not None else None

    async def fill(self, value: str) -> None:
        self.filled.append(value)
        if self.on_fill is not None:
            await self.on_fill(value)

    async def press(self, key: str) -> None:
        self.pressed.append(key)


class _Frame:
    def __init__(self, url: str, handles: list[_Handle]) -> None:
        self.url = url
        self.handles = handles

    async def query_selector_all(self, _selector: str) -> list[_Handle]:
        return list(self.handles)


class _Route:
    def __init__(self, method: str, url: str) -> None:
        self.request = SimpleNamespace(method=method, url=url)
        self.done: str | None = None

    async def abort(self, *_: Any) -> None:
        self.done = "abort"

    async def fallback(self) -> None:
        self.done = "fallback"

    async def continue_(self) -> None:
        self.done = "continue"


class _Page:
    def __init__(self, url: str, frames: list[_Frame]) -> None:
        self.url = url
        self.frames = frames
        self.main_frame = frames[0]
        self.routes: list[Any] = []
        self.listeners: dict[str, list[Any]] = {}

    async def route(self, _pattern: str, handler: Any) -> None:
        self.routes.append(handler)

    async def unroute(self, _pattern: str, handler: Any = None) -> None:
        if handler in self.routes:
            self.routes.remove(handler)

    def on(self, event: str, handler: Any) -> None:
        self.listeners.setdefault(event, []).append(handler)

    def console(self, text: str) -> None:
        for handler in self.listeners.get("console", []):
            handler(SimpleNamespace(type="error", text=text))

    async def title(self) -> str:
        return "Sign in"

    async def inner_text(self, _sel: str) -> str:
        return "Sign in to example"

    async def screenshot(self, **_: Any) -> bytes:
        return b"\x89PNG\r\n\x1a\n"

    async def wait_for_load_state(self, *_: Any, **__: Any) -> None:
        return None

    def set_default_timeout(self, _ms: int) -> None:
        return None

    async def goto(self, url: str, **_: Any) -> None:
        self.gotos = [*getattr(self, "gotos", []), url]
        if getattr(self, "on_goto", None) is not None:
            self.on_goto(url)
        self.url = url
        self.frames = [_Frame(url, [])]
        self.main_frame = self.frames[0]


class _Provider:
    def __init__(self, page: _Page) -> None:
        self.page = page

    async def _page(self, _sid: str) -> _Page:
        return self.page


async def test_chromium_fill_and_submit_are_bound_to_the_checked_form() -> None:
    user, password = _Handle("email", "email"), _Handle("password", "pw")
    page = _Page(ORIGIN + "/login", [_Frame(ORIGIN + "/login", [user, password])])
    driver = vault_login.ChromiumDriver(_Provider(page), "s1")
    target = pick_field(await driver.inspect(None), [ORIGIN], "password")
    # The form's destination changed after the inspect: nothing is filled.
    password.facts["action"] = "https://evil.test/steal"
    assert (await driver.fill("f1", target, SENTINEL)).get("filled") is not True
    assert password.filled == []
    password.facts["action"] = ORIGIN + "/login"
    assert (await driver.fill("f1", target, SENTINEL)) == {"filled": True}
    # A submit that is not for this fill presses nothing.
    assert (await driver.submit("f-other", None, None)).get("submitted") is not True
    # The submit control overrides the form's action with another site: refused.
    password.facts["submitAction"] = "https://evil.test/steal"
    assert (await driver.submit("f1", None, None)).get("submitted") is not True
    assert password.pressed == [] and user.pressed == []
    password.facts["submitAction"] = ORIGIN + "/session"
    assert (await driver.submit("f1", None, None)) == {"submitted": True}
    assert password.form.submitter.clicks == 1 and password.pressed == []
    # While the login is submitted, a credential-bearing request to another
    # site (a script's fetch) is blocked; the login's own origin goes on.
    assert page.routes, "no request guard during the submit"
    guard = page.routes[-1]
    evil, own, image = (_Route("POST", "https://evil.test/c"), _Route("POST", ORIGIN + "/s"),
                        _Route("GET", "https://cdn.test/x.png"))
    for route in (evil, own, image):
        await guard(route)
    assert (evil.done, own.done, image.done) == ("abort", "fallback", "abort")
    await driver.check(None)
    await driver.finish()
    assert page.routes == []


# ---------------------------------------------------------------------------
# High: Chromium exposes autofilled values through ordinary browser tools
# ---------------------------------------------------------------------------


async def test_a_chromium_login_hides_the_page_from_browser_tools_while_it_fills(
        daemon: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.tools.browser_providers.base import ActionRefused
    from snowpea_core.tools.browser_providers.local_chromium import LocalChromiumProvider

    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    worker = await _worker(daemon, tmp_path, "example")
    user, password = _Handle("email", "email"), _Handle("password", "pw")
    page = _Page(ORIGIN + "/login", [_Frame(ORIGIN + "/login", [user, password])])
    provider = LocalChromiumProvider()
    provider._pages[worker.id] = (None, page)
    provider._watch_console(worker.id, page)
    seen: list[Any] = []

    async def page_script(value: str) -> None:
        # The page echoes the value in its console; the model asks for a snapshot
        # and the console in a parallel tool call.
        page.console(f"typed {value}")
        for read in (provider.snapshot, provider.console, provider.screenshot):
            try:
                seen.append(await read(worker.id))
            except Exception as exc:  # noqa: BLE001 - the refusal is what is checked
                seen.append(exc)

    password.on_fill = page_script
    user.on_fill = page_script

    async def chromium(_ctx: Any) -> Any:
        return vault_login.ChromiumDriver(provider, worker.id)

    monkeypatch.setattr(vault_login, "driver_for", chromium)
    result = await vault_login.browser_login(_ctx(daemon, worker), {"credential": "example"})
    assert result.ok, result.error
    assert seen and all(isinstance(s, ActionRefused) for s in seen), seen
    assert {getattr(s, "code", None) for s in seen} == {"login_in_progress"}
    after = await provider.console(worker.id)
    assert not [line for line in after.console if SENTINEL in line or USER in line]
    assert SENTINEL not in result.output and USER not in result.output


# ---------------------------------------------------------------------------
# High (partly): a credential grant is bound to the person's request and the task
# ---------------------------------------------------------------------------


async def test_a_tainted_turn_cannot_grant_once_a_writer_fills_tainted_turns(
        daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.jarvis import tools as jt
    from snowpea_core.server.person_gate import CallerSnapshot
    from snowpea_core.tools.registry import ToolContext

    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    session = SimpleNamespace(current_turn="t1", turn_origins={"t1": "human"},
                              turn_callers={"t1": CallerSnapshot(kind="person")},
                              noticed_turns=set(), role="jarvis", id="j-1",
                              user_turn={"messageId": "m1", "text": "log in to example",
                                         "steers": []})
    service = SimpleNamespace(core=daemon.core)
    ctx = ToolContext(session=session, core=daemon.core, backend=None)  # type: ignore[arg-type]
    # No writer exists yet (P4 fills it): a set filled directly is honoured.
    session.tainted_turns = {"t1"}
    with pytest.raises(jt.Refused):
        jt.credential_allowance(ctx, service, {"credentials": ["example"]})
    session.tainted_turns = set()
    grant = jt.credential_allowance(ctx, service, {"credentials": ["example"]})
    assert grant == {v.find("example")["id"]}


async def test_a_task_uses_only_a_grant_bound_to_it(daemon: Any, tmp_path: Path) -> None:
    _fake_browser(daemon, tmp_path)
    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE

    async def bare_worker() -> Any:
        workdir = tmp_path / "jw"
        workdir.mkdir(exist_ok=True)
        made = await daemon.core.sessions.create(workdir=workdir,
                                                 origin_surface=TASK_WORKER_SURFACE)
        made.credential_allowance = frozenset({v.find("example")["id"]})
        vault_login.install(made)
        return made

    worker = await bare_worker()
    # An allowance with no grant record of the person's request for THIS task
    # (copied over, or set by anything but session_create): refused.
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "credential_not_allowed"
    assert _fills(daemon) == []
    # Bound to this task by the person's request: it logs in.
    cred = v.find("example")["id"]
    vault_login.bind_grant(worker, frozenset({cred}), person_turn="t-h", message_id="m-1")
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker, "c2"), {"credential": "example"})
    assert result.ok, result.error
    # A grant bound to another task does not carry over.
    other = await bare_worker()
    other.credential_grant = dict(worker.credential_grant)
    result = await other.session_tools["browser_login"].run(
        _ctx(daemon, other, "c3"), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "credential_not_allowed"


# ---------------------------------------------------------------------------
# Medium: origin canonicalisation (IDNA 2008 / UTS 46, trailing dot)
# ---------------------------------------------------------------------------


def test_origins_are_canonicalised_the_way_the_browser_does() -> None:
    # Chromium (UTS 46, non-transitional): ß stays, so faß.de is not fass.de.
    assert vault.normalize_origin("https://faß.de") == "https://xn--fa-hia.de"
    assert vault.normalize_origin("https://faß.de") != vault.normalize_origin("https://fass.de")
    # A trailing dot is a different origin in a browser.
    assert vault.normalize_origin("https://example.test.") != vault.normalize_origin(
        "https://example.test")
    assert vault.normalize_origin("https://Example.TEST") == "https://example.test"


# ---------------------------------------------------------------------------
# Medium: HTTP steps forwarding secrets
# ---------------------------------------------------------------------------


async def test_no_secret_is_answered_to_an_http_step(steps: Any) -> None:
    step = await steps.store.needed(steps.host, {
        "stepId": "h1", "sessionId": "sess-1", "targetId": "t",
        "origin": "http://example.test", "need": {"kind": "credential"}, "canView": False})
    with pytest.raises(login_handoff.StepError) as info:
        await steps.store.answer_credential(step.id, {"username": USER, "password": SENTINEL})
    assert info.value.reason == "insecure"
    code = await steps.store.needed(steps.host, {
        "stepId": "h2", "sessionId": "sess-1", "targetId": "t",
        "origin": "http://example.test", "need": {"kind": "otp"}, "canView": False})
    with pytest.raises(login_handoff.StepError) as info:
        await steps.store.answer_code(code.id, "123456")
    assert info.value.reason == "insecure"
    assert _answers(steps) == []


# ---------------------------------------------------------------------------
# Medium: concurrent view opens
# ---------------------------------------------------------------------------


class _ViewHost(_StepHost):
    def __init__(self) -> None:
        super().__init__()
        self.surface_id = "s-p3sec-view-host"
        self.gate = asyncio.Event()
        self.notes: list[tuple[str, dict[str, Any]]] = []

    async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                   ) -> dict[str, Any]:
        if method == "host.view.start":
            await self.gate.wait()
            return {"width": 800, "height": 600}
        return await super().call(method, params, timeout)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        self.notes.append((method, params))


class _Viewer:
    def __init__(self) -> None:
        self.closed = False
        self.on_close: list[Any] = []
        self.got: list[tuple[str, dict[str, Any]]] = []

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        self.got.append((method, params))


async def test_two_view_opens_leave_one_live_viewer(steps: Any) -> None:
    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    host = _ViewHost()
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    try:
        step = await steps.store.needed(host, {
            "stepId": "hv", "sessionId": "sess-1", "targetId": "t", "origin": ORIGIN,
            "need": {"kind": "captcha"}, "canView": True})
        one, two = _Viewer(), _Viewer()
        first = asyncio.ensure_future(steps.store.open_view(step, one, None))
        second = asyncio.ensure_future(steps.store.open_view(step, two, None))
        await asyncio.sleep(0.05)
        host.gate.set()
        views = [v for v in await asyncio.gather(first, second, return_exceptions=True)
                 if isinstance(v, login_handoff.View)]
        current = step.view
        assert current is not None
        stale = [v for v in views if v is not current]
        assert [v.view_id for v in steps.store.views.values()] == [current.view_id]
        jpeg = base64.b64encode(b"\xff\xd8" + b"0" * 30).decode()
        for seq, view in enumerate(views, 1):
            await asyncio.sleep(0.25)
            await steps.store.frame(host, {"viewId": view.view_id, "seq": seq, "data": jpeg})
        for view in stale:
            assert not [m for m, _p in view.conn.got if m == "browser.view.frame"]
            with pytest.raises(login_handoff.StepError):
                steps.store.view_of(view.view_id, view.conn)
            assert await steps.store.input(view, [{"type": "mouseMove", "x": 1, "y": 1}]) \
                is False
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)


# ---------------------------------------------------------------------------
# Medium: chat capture on session.steer, messenger OTP replies, leak reports
# ---------------------------------------------------------------------------


async def test_a_login_steered_into_a_running_jarvis_turn_is_captured(rig: Rig) -> None:
    from snowpea_core.server.host_handlers import session_steer_handler
    from snowpea_core.server.protocol import SessionSteerParams

    jarvis = await rig.jarvis_on()
    jarvis.current_turn = "t-running"
    try:
        await session_steer_handler(_person("tui"), SessionSteerParams(
            sessionId=jarvis.id, text=f"github 아이디 kimdev 비번 {SENTINEL}"), rig.core)
        steered = list(jarvis.rpc_steers)
    finally:
        jarvis.current_turn = None
        jarvis.rpc_steers.clear()
    assert steered and not [s for s in steered if SENTINEL in s]
    assert any(vault_capture.MARK in s for s in steered)


async def test_a_code_replied_in_the_messenger_never_reaches_jarvis(rig: Rig) -> None:
    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    jarvis = await rig.jarvis_on()
    store = login_handoff.store_of(rig.core)
    host = _StepHost()
    host.surface_id = "s-p3sec-otp-host"
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    store.check_host = lambda conn, session_id: "jarvis"  # type: ignore[method-assign]
    try:
        await store.needed(host, {
            "stepId": "otp1", "sessionId": jarvis.id, "targetId": "t", "origin": ORIGIN,
            "need": {"kind": "otp", "otpChannel": "sms"}, "canView": False})
        await rig.adapter.push("482913", channel_id=PERSON, user_id=PERSON, message_id="m-c")
        for _ in range(200):
            if [t for t in rig.adapter.texts() if "secure" in t.lower()]:
                break
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.3)
        for _ in range(200):
            if not getattr(jarvis, "turn_live", False):
                break
            await asyncio.sleep(0.02)
        assert not [m for m in _Echo.seen if "482913" in m]
        assert [t for t in rig.adapter.texts() if "secure" in t.lower()]
        assert [m for m, _p in host.calls if m == "host.human.answer"] == []
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)


async def test_a_leak_report_copies_no_free_text_and_redacts_the_message(rig: Rig) -> None:
    from snowpea_core.jarvis import vault_tools
    from snowpea_core.tools.registry import ToolContext

    jarvis = await rig.jarvis_on()
    jarvis.history.append(ChatMessage(role="user", content=f"my token is {SENTINEL} ok"))
    jarvis.history.append(ChatMessage(role="assistant", content="noted"))
    ctx = ToolContext(session=jarvis, core=rig.core, backend=None)  # type: ignore[arg-type]
    result = await vault_tools.credential_report_leak(
        ctx, {"where": f"the message that says {SENTINEL}", "messagesBack": 1})
    assert result.ok
    await asyncio.sleep(0.1)
    ledger = rig.core.paths.home / "jarvis" / "ledger.jsonl"
    assert SENTINEL not in (ledger.read_text() if ledger.exists() else "")
    assert not [t for t in rig.adapter.texts() if SENTINEL in t]
    assert not [m for m in jarvis.history.messages if SENTINEL in str(m.content)]


# ---------------------------------------------------------------------------
# Medium: vault policy metadata is authenticated
# ---------------------------------------------------------------------------


def test_policy_fields_edited_in_the_index_are_not_trusted(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    home = tmp_path / "home"
    v = _vault(home)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example",
          confirm_each_use=True)
    v.record_outcome("example", "locked")
    index = home / "jarvis" / "vault" / "index.json"
    data = json.loads(index.read_text())
    data["credentials"][0].update(allowSessions="all", confirmEachUse=False, state="active")
    index.write_text(json.dumps(data))
    fresh = _vault(home)
    row = fresh.find("example")
    assert row is not None
    assert row["allowSessions"] is False and row["confirmEachUse"] is True
    assert fresh.usable(row) is not None  # suspect until the person re-confirms
    assert not vault.allows_project(row, str(tmp_path))


# ---------------------------------------------------------------------------
# Medium: file-key permissions and a cached key after the fallback is off
# ---------------------------------------------------------------------------


def test_a_loose_key_file_is_refused_and_turning_the_fallback_off_drops_the_key(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    home = tmp_path / "home"
    v = _vault(home)
    row = v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    assert v.reveal(row["id"]) == (USER, SENTINEL)
    # The fallback switched off: the cached file key is no longer used.
    v._settings().jarvis.vault.keyFileFallback = False
    with pytest.raises(vault.VaultError) as info:
        v.reveal(row["id"])
    assert info.value.code == "vault_no_keychain"
    # A key file another user could read (a restore, a copy) is not used.
    key = home / "jarvis" / "vault" / "key"
    os.chmod(key, 0o644)
    with pytest.raises(vault.VaultError) as info:
        _vault(home).reveal(row["id"])
    assert info.value.code == "vault_unsafe"
    os.chmod(key, 0o600)
    os.chmod(key.parent, 0o777)
    try:
        with pytest.raises(vault.VaultError) as info:
            _vault(home).reveal(row["id"])
        assert info.value.code == "vault_unsafe"
    finally:
        os.chmod(key.parent, 0o700)
    assert _vault(home).reveal(row["id"]) == (USER, SENTINEL)


# ---------------------------------------------------------------------------
# Medium: revoke with logout reports an incomplete logout and cleans up later
# ---------------------------------------------------------------------------


async def test_an_incomplete_logout_is_reported_and_done_before_the_profile_is_used(
        daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.server import jarvis_vault_handlers as h
    from snowpea_core.server.protocol import JarvisVaultRevokeParams

    v = vault.vault_of(daemon.core)
    row = v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    home = daemon.core.paths.home
    # Jarvis's browser was used before (its profile is there) and is not
    # running now: its cookies could not be cleared at once.
    browser_agents.ensure_profile(home, "jarvis", None)
    out = await h.vault_revoke_handler(
        _local_person(), JarvisVaultRevokeParams(id=row["id"], logout=True), daemon.core)
    assert out.logoutComplete is False
    from snowpea_core.jarvis import vault_cleanup

    assert vault_cleanup.pending(home) == [ORIGIN]
    # The next start of the browser forgets the site before anything uses it.
    _fake_browser(daemon, tmp_path)
    await browser_agents.service_of(daemon.core).ensure("jarvis")
    for _ in range(int(TIMEOUT / 0.05)):
        if not vault_cleanup.pending(home):
            break
        await asyncio.sleep(0.05)
    forgets = [c for c in _host_calls(daemon) if c["method"] == "host.site.forget"]
    assert forgets and forgets[0]["params"]["origins"] == [ORIGIN]
    assert vault_cleanup.pending(home) == []


# ---------------------------------------------------------------------------
# Medium: pending secret slots are capped and expire on their own
# ---------------------------------------------------------------------------


async def test_pending_slots_are_capped_and_expire_without_more_activity() -> None:
    cap = getattr(vault_capture, "MAX_SLOTS", 20)
    slots = vault_capture.PendingSlots(ttl=0.1)
    made = [slots.put(vault_capture.Found(f"user{i}", f"Pw-{i}!xyz", 0, 1), site=None,
                      origin=None, surface="app") for i in range(cap + 5)]
    assert len(slots._slots) == cap
    assert made[0].password == ""  # the oldest was wiped to make room
    await asyncio.sleep(0.4)
    assert slots._slots == {}  # no sweep was asked for: the timer did it
    assert all(s.password == "" for s in made)


# ---------------------------------------------------------------------------
# Low: add, replace and revoke survive a crash between the two files
# ---------------------------------------------------------------------------


def test_a_crash_between_the_vault_files_leaves_a_consistent_vault(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    home = tmp_path / "home"
    v = _vault(home)
    row = v.add(origins=[ORIGIN], username=USER, password=OTHER_PW, handle="example")
    v.record_outcome("example", "locked")  # suspect: the person must re-enter it
    real = vault.write_atomic
    writes: list[str] = []

    def crash_on_second(path: Any, *args: Any, **kwargs: Any) -> Any:
        writes.append(Path(path).name)
        if len(writes) == 2:
            raise OSError("crash")
        return real(path, *args, **kwargs)

    # replace: the new password must not pair with the stale state.
    monkeypatch.setattr(vault, "write_atomic", crash_on_second)
    with pytest.raises(OSError):
        _vault(home).replace("example", password=SENTINEL)
    monkeypatch.setattr(vault, "write_atomic", real)
    after = _vault(home)
    found = after.find("example")
    secret = after.reveal(row["id"])[1]
    assert (found["state"], secret) in (("suspect", OTHER_PW), ("active", SENTINEL))
    # revoke: never a visible login whose record is gone.
    writes.clear()
    monkeypatch.setattr(vault, "write_atomic", crash_on_second)
    with pytest.raises(OSError):
        _vault(home).revoke("example")
    monkeypatch.setattr(vault, "write_atomic", real)
    after = _vault(home)
    if after.find("example") is not None:
        assert after.reveal(row["id"])[1] in (OTHER_PW, SENTINEL)
    # An orphan record (a crash after its row went) is dropped at the next write.
    after.add(origins=["https://other.test"], username="x", password="Zz-12345!", handle="o")
    records = json.loads((home / "jarvis" / "vault" / "vault.enc").read_text())["records"]
    assert set(records) == {r["id"] for r in after.list()}


# ---------------------------------------------------------------------------
# Coverage note: answer_email_code is bound to the step's credential
# ---------------------------------------------------------------------------


async def test_email_codes_follow_the_credential_the_step_used(steps: Any) -> None:
    v = vault.vault_of(steps.core)
    v.add(origins=[ORIGIN], username="a", password="Pw-aaaa!1", handle="a",
          email_code_from=["a.test"], auto_email_code=True, allow_sessions="all")
    v.add(origins=[ORIGIN], username="b", password="Pw-bbbb!1", handle="b",
          email_code_from=["b.test"], auto_email_code=True, allow_sessions="all")
    vault_login.attach(SimpleNamespace(sessions=None))
    code = await steps.store.needed(steps.host, {
        "stepId": "e1", "sessionId": "sess-1", "targetId": "t", "origin": ORIGIN,
        "need": {"kind": "otp", "otpChannel": "email"}, "canView": False})
    # No credential is known for this step: nothing is answered from mail.
    with pytest.raises(login_handoff.StepError) as info:
        await steps.store.answer_email_code(code.id, "123456", "x@b.test", code.opened_at + 1)
    assert info.value.reason == "email_codes_off"
    # The session logged in with b: only b's senders count.
    cred = await steps.store.needed(steps.host, {
        "stepId": "c1", "sessionId": "sess-1", "targetId": "t", "origin": ORIGIN,
        "need": {"kind": "credential"}, "canView": False})
    await vault_login.fill_step(steps.core, cred.id, ref="b")
    with pytest.raises(login_handoff.StepError) as info:
        await steps.store.answer_email_code(code.id, "123456", "x@a.test", code.opened_at + 1)
    assert info.value.reason == "sender"
    out = await steps.store.answer_email_code(code.id, "123456", "x@b.test",
                                              code.opened_at + 1)
    assert out["state"] == "resolved"


def test_pick_field_targets_carry_the_login_s_origins() -> None:
    from test_m90_browser_login import facts

    target = pick_field(facts(), [ORIGIN, "https://login.example.test"], "password")
    assert set(target.origins) == {ORIGIN, "https://login.example.test"}
    with pytest.raises(LoginRefused):
        pick_field(facts(action="https://evil.test"), [ORIGIN], "password")


# ---------------------------------------------------------------------------
# High (partly), owner's rule: named in the person's words -> given; otherwise
# a one-press card and the task waits; a tainted turn -> refused
# ---------------------------------------------------------------------------


async def _until(check: Any) -> None:
    for _ in range(int(TIMEOUT / 0.02)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def test_session_create_gives_named_logins_asks_for_others_and_refuses_tainted(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from _support import make_daemon

    from snowpea_core.server.person_gate import CallerSnapshot
    from snowpea_core.tools.registry import ToolContext

    monkeypatch.setattr(vault, "_keyring", lambda: None)
    started = await make_daemon(tmp_path / "home", {
        "memory": {"enabled": False}, "jarvis": {"folder": str(tmp_path / "JF")}})
    try:
        core = started.core
        core.providers.get = lambda _p, _m: bl._Echo()
        _fake_browser(started, tmp_path)
        cred = vault.vault_of(core).add(origins=[ORIGIN], username=USER, password=SENTINEL,
                                        handle="work", label="work account")["id"]
        await core.jarvis.enable()
        jarvis = core.jarvis.session()
        ctx = ToolContext(session=jarvis, core=core, backend=None)  # type: ignore[arg-type]
        create = jarvis.session_tools["session_create"].run

        def person_says(turn: str, text: str) -> None:
            jarvis.current_turn = turn
            jarvis.turn_origins[turn] = "human"
            jarvis.turn_callers[turn] = CallerSnapshot(kind="person")
            jarvis.user_turn = {"messageId": f"m-{turn}", "text": text, "steers": []}

        async def idle(session: Any) -> None:
            await _until(lambda: not session.turn_live)

        # 1. The person's words name the site: given at once, the task starts.
        person_says("t1", "check my orders on example.test")
        made = await create(ctx, {"browser": True, "prompt": "check orders",
                                  "credentials": ["work"]})
        assert made.ok, made.error
        one = core.sessions.get(made.meta["sessionId"])
        assert one.credential_allowance == {cred}
        assert one.credential_grant[cred]["personTurn"] == "t1"
        await idle(one)

        # 2. Not named: a one-press card naming the login and the task; the task
        #    waits, with no login, until the person confirms.
        person_says("t2", "do the usual thing for me")
        made = await create(ctx, {"browser": True, "prompt": "the usual",
                                  "credentials": ["work"]})
        assert made.ok, made.error
        assert "waiting for the person to confirm the login" in made.output
        two = core.sessions.get(made.meta["sessionId"])
        assert two.credential_allowance == frozenset()
        assert not two.turn_origins and not two.turn_live
        card = None
        for _ in range(int(TIMEOUT / 0.02)):
            card = next((r for r in core.approvals.list() if r.proposal is not None
                         and r.proposal.kind == "credential_confirm"), None)
            if card is not None:
                break
            await asyncio.sleep(0.02)
        assert card is not None and card.personOnly is True
        assert "work account" in card.proposal.title
        assert SENTINEL not in json.dumps(card.model_dump())
        await core.approvals.respond(card.requestId, "allow", by="tui-s",
                                     conn=_local_person())
        await _until(lambda: two.credential_allowance == {cred})
        await _until(lambda: bool(two.turn_origins))
        assert two.credential_grant[cred]["task"] == two.id
        await idle(two)

        # 3. A tainted turn (web, mail or worker output read): refused outright.
        person_says("t3", "log in to example.test")
        jarvis.tainted_turns = {"t3"}
        refused = await create(ctx, {"browser": True, "prompt": "log in",
                                     "credentials": ["work"]})
        # Refused by the vault's own check (P3), or, in a tree with the P4 taint
        # gate, earlier by that gate (the same rule: no credential from a tainted turn).
        assert not refused.ok and ("person's own request" in refused.error
                                   or "untrusted content" in refused.error)
    finally:
        await started.stop()


# ---------------------------------------------------------------------------
# Browser team (B9 window): a loginWall.check follows every fill and submit,
# on every path
# ---------------------------------------------------------------------------


def _forget_attempts(v: Any) -> None:
    """Each path is a new task: the per-origin and per-day limits are not tested here."""
    rows = v._rows()
    for row in rows:
        row["attempts"] = []
    v._save_rows(rows)


class _ScriptedHost:
    """A core-launched host connection answering the B9 calls from a script."""

    def __init__(self, **script: Any) -> None:
        self.script = script
        self.calls: list[str] = []
        self.closed = False
        self.gate = asyncio.Event()

    async def call(self, method: str, params: dict[str, Any], timeout: Any = None) -> Any:
        self.calls.append(method)
        step = self.script.get(method)
        if callable(step):
            step = step(len([m for m in self.calls if m == method]))
        if step == "hang":
            await self.gate.wait()
        if isinstance(step, BaseException):
            raise step
        if step is not None:
            return step
        if method == "host.loginForm.inspect":
            return bl.facts()
        if method == "host.credential.fill":
            return {"filled": True}
        if method == "host.credential.submit":
            return {"submitted": True}
        return {"wall": False}

    def checks_after_last_write(self) -> bool:
        writes = [i for i, m in enumerate(self.calls)
                  if m in ("host.credential.fill", "host.credential.submit")]
        checks = [i for i, m in enumerate(self.calls) if m == "host.loginWall.check"]
        return not writes or bool(checks and checks[-1] > writes[-1])


async def test_every_fill_and_submit_is_followed_by_a_login_wall_check(
        daemon: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vault_login, "FINISH_CHECK_TIMEOUT", 0.3, raising=False)
    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    host: _ScriptedHost

    async def driver(_ctx: Any) -> Any:
        return vault_login.HostDriver(host, "sess")

    monkeypatch.setattr(vault_login, "driver_for", driver)
    paths = {
        "ok": ({}, "ok"),
        "fill refused": ({"host.credential.fill": {"filled": False, "refused": "insecure"}},
                         "insecure"),
        "submit refused": ({"host.credential.submit": {"submitted": False,
                                                       "refused": "submit_failed"}},
                           "submit_failed"),
        "fill timeout": ({"host.credential.fill": TimeoutError()}, "host_error"),
        "exception": ({"host.credential.submit": RuntimeError("boom")}, RuntimeError),
        "check hangs": ({"host.credential.submit": {"submitted": False,
                                                    "refused": "taken_over"},
                         "host.loginWall.check": "hang"}, "taken_over"),
    }
    for index, (name, (script, expected)) in enumerate(paths.items()):
        host = _ScriptedHost(**script)
        # Each path is its own task (no rate limit between them).
        worker = await _worker(daemon, tmp_path, "example")
        ctx = _ctx(daemon, worker, f"c{index}")
        if expected is RuntimeError:
            with pytest.raises(RuntimeError):
                await vault_login.browser_login(ctx, {"credential": "example"})
        else:
            result = await asyncio.wait_for(
                vault_login.browser_login(ctx, {"credential": "example"}), TIMEOUT)
            code = result.meta.get("outcome") if result.ok else result.meta.get("code")
            assert code == expected, (name, result)
        assert host.checks_after_last_write(), (name, host.calls)
        _forget_attempts(v)

    # Cancelled while the host holds the fill: the closing check still goes out.
    host = _ScriptedHost(**{"host.credential.fill": "hang"})
    _forget_attempts(v)
    worker = await _worker(daemon, tmp_path, "example")
    task = asyncio.ensure_future(
        vault_login.browser_login(_ctx(daemon, worker, "cx"), {"credential": "example"}))
    for _ in range(200):
        if "host.credential.fill" in host.calls:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert host.checks_after_last_write(), host.calls


async def test_the_browser_team_s_refusals_map_to_retry_or_the_person(
        daemon: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    host: _ScriptedHost

    async def driver(_ctx: Any) -> Any:
        return vault_login.HostDriver(host, "sess")

    monkeypatch.setattr(vault_login, "driver_for", driver)
    # not_submit_control once: the page is read again and submitted once more.
    host = _ScriptedHost(**{"host.credential.submit": lambda n: (
        {"submitted": False, "refused": "not_submit_control"} if n == 1 else None)})
    worker = await _worker(daemon, tmp_path, "example")
    result = await vault_login.browser_login(_ctx(daemon, worker), {"credential": "example"})
    assert result.ok, result.error
    assert host.calls.count("host.credential.submit") == 2
    # origin_changed on a fill: read again, filled once more.
    host = _ScriptedHost(**{"host.credential.fill": lambda n: (
        {"filled": False, "refused": "origin_changed"} if n == 1 else None)})
    _forget_attempts(v)
    worker = await _worker(daemon, tmp_path, "example")
    result = await vault_login.browser_login(_ctx(daemon, worker, "c2"),
                                             {"credential": "example"})
    assert result.ok, result.error
    assert host.calls.count("host.loginForm.inspect") == 2
    # submit_failed: its own code, no retry.
    host = _ScriptedHost(**{"host.credential.submit": {"submitted": False,
                                                       "refused": "submit_failed"}})
    _forget_attempts(v)
    worker = await _worker(daemon, tmp_path, "example")
    result = await vault_login.browser_login(_ctx(daemon, worker, "c3"),
                                             {"credential": "example"})
    assert not result.ok and result.meta["code"] == "submit_failed"
    assert host.calls.count("host.credential.submit") == 1


async def test_a_step_answer_on_another_document_waits_for_the_fresh_step(steps: Any) -> None:
    class _MovedHost(_StepHost):
        async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                       ) -> dict[str, Any]:
            self.calls.append((method, params))
            if method == "host.human.answer" and params["answer"].get("type") == "otp":
                raise RuntimeError("FieldNotFound: the page changed")
            return {"state": "resolved"}

    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    host = _MovedHost()
    host.surface_id = "s-p3sec-moved"
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    try:
        raw = {"stepId": "m1", "sessionId": "sess-1", "targetId": "t", "origin": ORIGIN,
               "need": {"kind": "otp"}, "canView": False}
        step = await steps.store.needed(host, raw)
        with pytest.raises(login_handoff.StepError) as info:
            await steps.store.answer_code(step.id, "123456")
        assert info.value.reason == "FieldNotFound"
        # The person's step stays open (no code kept), and the host's fresh
        # host.human.needed for the new document opens the next one.
        assert steps.store.get(step.id) is step
        fresh = await steps.store.needed(host, {**raw, "stepId": "m2"})
        assert fresh.id != step.id and fresh.need["kind"] == "otp"
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)
