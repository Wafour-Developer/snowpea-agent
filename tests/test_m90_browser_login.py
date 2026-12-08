"""M90 WP26: ``browser_login`` — a vault login filled after core's checks (§9.6.4-§9.6.6).

The browser is the FAKE module of ``test_m90_agent_browser`` (written from a
Python literal, launched and stopped by core), which answers the B9 calls
``host.loginForm.inspect`` / ``host.credential.fill`` / ``host.credential.submit``
/ ``host.loginWall.check`` from its ``mode.json`` and logs a filled value only
as its sha256.  Test passwords and hostile pages are Python literals here.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, make_daemon
from test_m90_agent_browser import fake_log, set_mode, write_fake, write_locator

from snowpea_core import browser_agents
from snowpea_core.jarvis import login_handoff, vault, vault_login
from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE
from snowpea_core.jarvis.vault_login import LoginRefused, pick_field
from snowpea_core.server.errors import RpcError
from snowpea_core.tools.registry import ToolContext

SENTINEL = "Lgn-Sntl-91c2e8?Z"
USER = "kimdev@example.test"
ORIGIN = "https://example.test"
TIMEOUT = 10.0


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def facts(top: str = ORIGIN, frame: str | None = None, *, kind: str = "password",
          type_: str = "password", visible: bool = True, cert: bool = False,
          action: str | None = None, username: bool = True) -> dict[str, Any]:
    """A login form's facts as the browser reports them (B9)."""
    frames = [{"frameId": "main", "origin": top, "secure": top.startswith("https:"),
               "certError": cert}]
    field_frame = "main"
    if frame is not None:
        frames.append({"frameId": "f1", "origin": frame, "secure": frame.startswith("https:"),
                       "certError": False})
        field_frame = "f1"
    fields = []
    if username:
        fields.append({"fieldRef": "u1", "frameId": field_frame, "kind": "email",
                       "type": "email", "visible": True, "enabled": True,
                       **({"formActionOrigin": action} if action else {})})
    fields.append({"fieldRef": "p1", "frameId": field_frame, "kind": kind, "type": type_,
                   "visible": visible, "enabled": True,
                   **({"formActionOrigin": action} if action else {})})
    return {"targetId": "t-1", "topOrigin": top, "frames": frames, "fields": fields,
            "submitRef": "s1"}


# ---------------------------------------------------------------------------
# the checks (pure)
# ---------------------------------------------------------------------------


def test_the_exact_origin_checks() -> None:
    target = pick_field(facts(), [ORIGIN], "password")
    assert (target.field_ref, target.origin, target.frame_id) == ("p1", ORIGIN, "main")
    assert pick_field(facts(), [ORIGIN], "username").field_ref == "u1"
    assert pick_field(facts("https://example.test:443"), [ORIGIN], "password").origin == ORIGIN
    refused = {
        "http": (facts("http://example.test"), "insecure"),
        "lookalike digit": (facts("https://examp1e.test"), "credential_origin_mismatch"),
        "suffix": (facts("https://example.test.evil.test"), "credential_origin_mismatch"),
        "homograph": (facts("https://еxample.test"), "credential_origin_mismatch"),
        "punycode": (facts("https://xn--xample-2of.test"), "credential_origin_mismatch"),
        "port": (facts("https://example.test:8443"), "credential_origin_mismatch"),
        "cross-origin iframe": (facts(frame="https://evil.test"),
                                "credential_origin_mismatch"),
        "data frame": (facts(frame="data:text/html,x"), "credential_origin_mismatch"),
        "labelled text field": (facts(type_="text"), "not_password_field"),
        "hidden": (facts(visible=False), "no_field"),
        "cert error": (facts(cert=True), "insecure"),
        "form posts elsewhere": (facts(action="https://evil.test"),
                                 "credential_origin_mismatch"),
    }
    for name, (page, code) in refused.items():
        with pytest.raises(LoginRefused) as info:
            pick_field(page, [ORIGIN], "password")
        assert info.value.code == code, name


# ---------------------------------------------------------------------------
# with the fake browser
# ---------------------------------------------------------------------------


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


@pytest.fixture
def records() -> Iterator[_Records]:
    handler = _Records()
    root = logging.getLogger()
    old = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(old)


@pytest_asyncio.fixture
async def daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    started = await make_daemon(tmp_path / "home", {"memory": {"enabled": False}})
    service = browser_agents.service_of(started.core)
    service.ready_timeout = 20.0
    service.stop_grace = 2.0
    try:
        yield started
    finally:
        await started.stop()


def _login_mode(bin_dir: Path, page: dict[str, Any] | None = None, **login: Any) -> None:
    set_mode(bin_dir, {"login": {"inspect": page or facts(), **login}})


async def _worker(daemon: Any, tmp_path: Path, *handles: str) -> Any:
    workdir = tmp_path / "jw"
    workdir.mkdir(exist_ok=True)
    worker = await daemon.core.sessions.create(workdir=workdir,
                                               origin_surface=TASK_WORKER_SURFACE)
    v = vault.vault_of(daemon.core)
    # As session_create does it: bound to this task and the person's request.
    vault_login.bind_grant(worker, frozenset(v.find(h)["id"] for h in handles),
                           person_turn="t-person", message_id="m-person")
    vault_login.install(worker)
    return worker


def _ctx(daemon: Any, session: Any, call: str = "c1") -> ToolContext:
    return ToolContext(session=session, core=daemon.core, backend=None,  # type: ignore[arg-type]
                       call_id=call)


def _host_calls(daemon: Any) -> list[dict[str, Any]]:
    profile = daemon.core.paths.home / "jarvis" / "browser" / "profile"
    return [e for e in fake_log(profile) if e["event"] == "host"]


def _ledger(daemon: Any) -> list[dict[str, Any]]:
    path = daemon.core.paths.home / "jarvis" / "ledger.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()
            if json.loads(line).get("type") == "credential_use"]


def _setup(daemon: Any, tmp_path: Path, **vault_fields: Any) -> tuple[Path, dict[str, Any]]:
    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir))
    _login_mode(bin_dir)
    for key, value in vault_fields.items():
        setattr(daemon.core.settings.jarvis.vault, key, value)
    row = vault.vault_of(daemon.core).add(origins=[ORIGIN], username=USER, password=SENTINEL,
                                          handle="example")
    return bin_dir, row


def _sentinel_files(root: Path) -> list[str]:
    hits = []
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            try:
                if SENTINEL.encode() in path.read_bytes():
                    hits.append(str(path))
            except OSError:
                continue
    return hits


async def test_auto_login_fills_by_reference_after_the_checks(
        daemon: Any, tmp_path: Path, records: _Records, http: aiohttp.ClientSession) -> None:
    _bin, row = _setup(daemon, tmp_path)
    client = await connect(http, daemon)
    worker = await _worker(daemon, tmp_path, "example")
    assert "browser_login" in worker.session_tools
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker), {"credential": "example"})
    assert result.ok, result.error
    assert "logged in to https://example.test as example" in result.output
    assert SENTINEL not in result.output and USER not in result.output
    calls = _host_calls(daemon)
    assert [c["method"] for c in calls] == [
        "host.loginForm.inspect", "host.credential.fill", "host.credential.fill",
        "host.credential.submit", "host.loginWall.check"]
    user_fill, pw_fill = calls[1]["params"], calls[2]["params"]
    assert user_fill["kind"] == "username" and user_fill["valueSha"] == sha(USER)
    assert pw_fill["kind"] == "password" and pw_fill["valueSha"] == sha(SENTINEL)
    assert pw_fill["expectOrigin"] == ORIGIN and pw_fill["fieldRef"] == "p1"
    assert pw_fill["frameId"] == "main" and pw_fill["sessionId"] == worker.id
    assert [(e["step"], e["result"]) for e in _ledger(daemon)] == [
        ("username", "filled"), ("password", "filled"), ("submit", "submitted"),
        ("outcome", "ok")]
    assert all(e["handle"] == "example" and e["origin"] == ORIGIN for e in _ledger(daemon))
    await asyncio.sleep(0.1)
    used = [n["params"] for n in client.notifications
            if n.get("method") == "jarvis.credential.used"]
    assert [u["result"] for u in used] == ["filled", "filled", "submitted", "ok"]
    assert vault.vault_of(daemon.core).find("example")["lastUsedAt"]
    await client.stop()
    # The sentinel: nowhere in the home (ledger, state.db, events, the fake's own log),
    # no log record, no event, no tool result.
    assert _sentinel_files(daemon.core.paths.home) == []
    assert not [line for line in records.lines if SENTINEL in line]
    assert SENTINEL not in json.dumps(client.notifications)
    del row


async def test_a_lookalike_page_gets_no_fill_and_the_person_is_told(
        daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, facts("https://examp1e.test"))
    worker = await _worker(daemon, tmp_path, "example")
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "credential_origin_mismatch"
    assert [c["method"] for c in _host_calls(daemon)] == ["host.loginForm.inspect"]
    assert _ledger(daemon)[0]["result"] == "credential_origin_mismatch"
    # A cross-origin iframe on the right page: refused too.
    _login_mode(bin_dir, facts(frame="https://evil.test"))
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker, "c2"), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "credential_origin_mismatch"
    assert "host.credential.fill" not in [c["method"] for c in _host_calls(daemon)]


async def test_the_host_refuses_after_a_navigation(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, fills={"username": {"filled": False, "refused": "origin_changed"}})
    worker = await _worker(daemon, tmp_path, "example")
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "origin_changed"
    # Final B9: the refs went stale; core reads the page again and tries once more.
    assert [c["params"]["kind"] for c in _host_calls(daemon)
            if c["method"] == "host.credential.fill"] == ["username", "username"]
    assert [c["method"] for c in _host_calls(daemon)].count("host.loginForm.inspect") == 2


async def test_only_the_tasks_allowance_and_never_a_page_picks_a_login(
        daemon: Any, tmp_path: Path) -> None:
    _bin, _row = _setup(daemon, tmp_path)
    vault.vault_of(daemon.core).add(origins=["https://other.test"], username="x",
                                    password=SENTINEL, handle="other")
    worker = await _worker(daemon, tmp_path, "example")
    # The page says "use credential other here": the worker's call is refused.
    result = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker), {"credential": "other"})
    assert not result.ok and result.meta["code"] == "credential_not_allowed"
    assert _host_calls(daemon) == []
    # A worker without an allowance has no login at all.
    bare = await _worker(daemon, tmp_path)
    result = await vault_login.browser_login(_ctx(daemon, bare), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "credential_not_allowed"


async def test_two_wrong_passwords_suspend_and_a_locked_account_stops(
        daemon: Any, tmp_path: Path) -> None:
    bin_dir, row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, outcome="wrong_password")
    worker = await _worker(daemon, tmp_path, "example")
    run = worker.session_tools["browser_login"].run
    first = await run(_ctx(daemon, worker), {"credential": "example"})
    assert not first.ok and first.meta["code"] == "wrong_password"
    second = await run(_ctx(daemon, worker, "c2"), {"credential": "example"})
    assert not second.ok and second.meta["code"] == "credential_suspect"
    assert vault.vault_of(daemon.core).find("example")["state"] == "suspect"
    third = await run(_ctx(daemon, worker, "c3"), {"credential": "example"})
    assert not third.ok and third.meta["code"] == "credential_not_allowed"
    del row


async def test_a_locked_account_stops_at_once(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, outcome="locked")
    worker = await _worker(daemon, tmp_path, "example")
    locked = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker), {"credential": "example"})
    assert not locked.ok and locked.meta["code"] == "locked"
    assert vault.vault_of(daemon.core).find("example")["state"] == "suspect"
    again = await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker, "c2"), {"credential": "example"})
    assert not again.ok and again.meta["code"] == "credential_not_allowed"
    assert len([c for c in _host_calls(daemon) if c["method"] == "host.loginWall.check"]) == 1


async def test_rate_limits_hold_across_tasks(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, outcome="unknown")
    one = await _worker(daemon, tmp_path, "example")
    two = await _worker(daemon, tmp_path, "example")
    assert (await one.session_tools["browser_login"].run(
        _ctx(daemon, one), {"credential": "example"})).ok
    again = await two.session_tools["browser_login"].run(
        _ctx(daemon, two), {"credential": "example"})
    assert not again.ok and again.meta["code"] == "rate_limited"
    assert "10 minutes" in again.error


async def test_a_code_wall_is_the_person_s_step_not_a_core_code_request(
        daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, outcome="otp_required")
    worker = await _worker(daemon, tmp_path, "example")
    run = worker.session_tools["browser_login"].run
    first = await run(_ctx(daemon, worker), {"credential": "example"})
    assert first.ok and "person's step" in first.output and "never ask" in first.output
    bad = await run(_ctx(daemon, worker, "c2"), {"credential": "example", "step": "otp"})
    assert not bad.ok and bad.meta["code"] == "bad_step"
    assert not hasattr(vault_login, "codes_of")  # one code path: WP8's browser.login.code


# -- the seam with WP8: credential steps and R4 email codes ---------------------------


class _StepHost:
    """A core-launched host connection for WP8's step store (in process)."""

    def __init__(self) -> None:
        self.surface_id = "s-vault-step-host"
        self.client_kind = "browser"
        self.host_role = "jarvis"
        self.closed = False
        self.on_close: list[Any] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                   ) -> dict[str, Any]:
        import copy

        self.calls.append((method, copy.deepcopy(params)))  # WP8 clears its dicts after
        return {"state": "resolved", "wall": {"present": False}}

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        return None


class _Hub:
    async def notify(self, method: str, params: dict[str, Any]) -> None:
        return None


@pytest_asyncio.fixture
async def steps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    from snowpea_core.config.settings import Settings
    from snowpea_core.jarvis.login_handoff import HandoffStore
    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    monkeypatch.setattr(vault, "_keyring", lambda: None)
    monkeypatch.setattr(login_handoff, "EMAIL_CODE_POLICY", None)
    settings = Settings()
    sessions = SimpleNamespace(get=lambda sid: SimpleNamespace(id=sid), on_close=[])
    core = SimpleNamespace(settings=settings, hub=_Hub(), sessions=sessions,
                           paths=SimpleNamespace(home=tmp_path / "home"),
                           web_remote=SimpleNamespace(listening=False), tunnel=None)
    store = HandoffStore(core)
    core.login_handoffs = store
    host = _StepHost()
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    store.check_host = lambda conn, session_id: "jarvis"  # type: ignore[method-assign]
    try:
        yield SimpleNamespace(core=core, store=store, host=host)
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)
        store.detach()


async def _step(steps: Any, **extra: Any) -> Any:
    raw = {"stepId": "h1", "sessionId": "sess-1", "targetId": "t", "origin": ORIGIN,
           "need": {"kind": "credential"}, "canView": False, **extra}
    return await steps.store.needed(steps.host, raw)


def _answers(steps: Any) -> list[dict[str, Any]]:
    return [p["answer"] for m, p in steps.host.calls if m == "host.human.answer"]


async def test_a_saved_login_answers_a_credential_step_for_its_exact_origin(steps: Any) -> None:
    v = vault.vault_of(steps.core)
    # The step's session is a plain session here: the login must allow it.
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example",
          allow_sessions="all")
    v.add(origins=["https://other.test"], username="x", password=SENTINEL, handle="other")
    step = await _step(steps)
    with pytest.raises(vault.VaultError) as info:
        await vault_login.fill_step(steps.core, step.id, ref="other")
    assert info.value.code == "credential_origin_mismatch" and _answers(steps) == []
    out = await vault_login.fill_step(steps.core, step.id, ref="example")
    assert out["step"]["state"] == "resolved"
    assert _answers(steps) == [{"type": "credential",
                                "values": {"username": USER, "password": SENTINEL}}]
    assert SENTINEL not in str(out)


async def test_a_typed_login_answers_a_step_and_is_saved_only_when_asked(steps: Any) -> None:
    from snowpea_core.server import jarvis_vault_handlers as h
    from snowpea_core.server.protocol import JarvisVaultFillStepParams

    person = SimpleNamespace(authenticated=True, closed=False, client_kind="tui",
                             remote_login=False, client_version="0.3.0", client_id="tui-1",
                             surface_id="tui-s", locale=None)
    step = await _step(steps)
    out = await h.vault_fill_step_handler(person, JarvisVaultFillStepParams(
        stepId=step.id, username=USER, password=SENTINEL), steps.core)
    assert out.credential is None and vault.vault_of(steps.core).list() == []
    step = await _step(steps, stepId="h2")
    out = await h.vault_fill_step_handler(person, JarvisVaultFillStepParams(
        stepId=step.id, username=USER, password=SENTINEL, save=True), steps.core)
    assert out.credential is not None and out.credential.origins == [ORIGIN]
    assert vault.vault_of(steps.core).reveal(out.credential.id) == (USER, SENTINEL)
    assert SENTINEL not in out.model_dump_json()
    assert [a["values"]["password"] for a in _answers(steps)] == [SENTINEL, SENTINEL]
    # A remote web login: reauth first (V3); nothing reaches the browser without it.
    remote = SimpleNamespace(**{**vars(person), "client_kind": "web", "remote_login": True})
    step = await _step(steps, stepId="h3")
    with pytest.raises(RpcError):
        await h.vault_fill_step_handler(remote, JarvisVaultFillStepParams(
            stepId=step.id, username=USER, password=SENTINEL), steps.core)
    assert len(_answers(steps)) == 2
    # A code step is not a credential step: WP8 refuses, nothing is sent.
    step = await _step(steps, stepId="h4", need={"kind": "otp"})
    with pytest.raises(RpcError) as info:
        await h.vault_fill_step_handler(person, JarvisVaultFillStepParams(
            stepId=step.id, password=SENTINEL), steps.core)
    assert info.value.data["reason"] == "not_credential"


async def test_r4_email_codes_follow_the_credential_s_opt_in(steps: Any) -> None:
    v = vault.vault_of(steps.core)
    row = v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example",
                email_code_from=["mail.example.test", "@Example.test"])
    assert row["emailCodeFrom"] == ["mail.example.test", "example.test"]
    assert row["autoEmailCode"] is False
    vault_login.attach(SimpleNamespace(sessions=None))
    assert login_handoff.EMAIL_CODE_POLICY is vault_login.email_code_policy
    step = await _step(steps, need={"kind": "otp", "otpChannel": "email"})
    # The session logged in with this credential there (browser_login / fillStep).
    vault_login.bind_step_credential(steps.core, "sess-1", ORIGIN, row["id"])
    with pytest.raises(login_handoff.StepError) as info:
        await steps.store.answer_email_code(step.id, "123456", "no-reply@example.test", 9e12)
    assert info.value.reason == "email_codes_off"  # not opted in
    # A remote web login cannot turn it on; a local person can.
    with pytest.raises(vault.VaultError):
        v.update("example", auto_email_code=True, narrowing_only=True)
    with pytest.raises(vault.VaultError):
        v.update("example", email_code_from=["evil.test"], narrowing_only=True)
    v.update("example", auto_email_code=True)
    assert vault_login.email_code_policy(steps.core, step) == {"mail.example.test",
                                                              "example.test"}
    with pytest.raises(login_handoff.StepError) as info:
        await steps.store.answer_email_code(step.id, "123456", "x@evil.test", 9e12)
    assert info.value.reason == "sender"
    out = await steps.store.answer_email_code(step.id, "123456", "no-reply@example.test",
                                              step.opened_at + 1)
    assert out["state"] == "resolved"
    # Another origin's step gets nothing from this login; a suspect login neither.
    other = await _step(steps, stepId="h9", origin="https://other.test",
                        need={"kind": "otp", "otpChannel": "email"})
    assert vault_login.email_code_policy(steps.core, other) is None
    v.record_outcome("example", "locked")
    assert vault_login.email_code_policy(steps.core, step) is None
    with pytest.raises(vault.VaultError):
        v.add(origins=[ORIGIN], username=USER, password=SENTINEL, auto_email_code=True)


async def test_a_project_session_needs_allow_sessions_and_a_person_s_confirmation(
        daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.tools.host_tools import HOST_TOOLS

    bin_dir = tmp_path / "bin"
    write_locator(daemon.core.paths.home, write_fake(bin_dir))
    _login_mode(bin_dir)
    project = tmp_path / "proj"
    project.mkdir()
    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    plain = await daemon.core.sessions.create(workdir=project)
    assert "browser_login" not in plain.session_tools  # not allowed: no tool
    refused = await vault_login.browser_login(_ctx(daemon, plain), {"credential": "example"})
    assert not refused.ok and refused.meta["code"] == "credential_not_allowed"
    v.update("example", allow_sessions=[str(project)])
    session = await daemon.core.sessions.create(workdir=project)
    assert "browser_login" in session.session_tools
    task = asyncio.ensure_future(session.session_tools["browser_login"].run(
        _ctx(daemon, session), {"credential": "example"}))
    request = None
    for _ in range(int(TIMEOUT / 0.02)):
        found = [r for r in daemon.core.approvals.list() if r.tool == "browser_login"]
        if found:
            request = found[0]
            break
        await asyncio.sleep(0.02)
    assert request is not None and request.personOnly is True
    person = SimpleNamespace(authenticated=True, closed=False, client_kind="tui",
                             remote_login=False, client_version="0.3.0", client_id="tui-1",
                             surface_id="tui-s", locale=None)
    await daemon.core.approvals.respond(request.requestId, "allow", by="tui-s", conn=person)
    result = await asyncio.wait_for(task, TIMEOUT)
    assert result.ok, result.error
    # It ran in the session's own agents process, not Jarvis's.
    inst = browser_agents.service_of(daemon.core).instance("agents", session.id)
    assert inst is not None and HOST_TOOLS.connection(inst.surface).host_role == "agents"
    assert row_confirmed(session)


def row_confirmed(session: Any) -> bool:
    return bool(session.credentials_confirmed)


async def test_the_person_s_own_browser_is_never_filled(daemon: Any, tmp_path: Path,
                                                         monkeypatch: pytest.MonkeyPatch
                                                         ) -> None:
    from snowpea_core.tools import host_tools

    _setup(daemon, tmp_path)
    worker = await _worker(daemon, tmp_path, "example")
    person_browser = SimpleNamespace(closed=False, host_role=None, client_kind="browser")
    monkeypatch.setattr(host_tools.HOST_TOOLS, "owner_of", lambda _s: "person-s")
    monkeypatch.setattr(host_tools.HOST_TOOLS, "connection", lambda _s: person_browser)
    result = await vault_login.browser_login(_ctx(daemon, worker), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "not_core_browser"


async def test_revoke_with_logout_forgets_the_sites(daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.server import jarvis_vault_handlers as h
    from snowpea_core.server.protocol import JarvisVaultRevokeParams

    _bin, row = _setup(daemon, tmp_path)
    await browser_agents.service_of(daemon.core).ensure("jarvis")
    person = SimpleNamespace(authenticated=True, closed=False, client_kind="tui",
                             remote_login=False, client_version="0.3.0", client_id="tui-1",
                             surface_id="tui-s", locale=None)
    await h.vault_revoke_handler(person, JarvisVaultRevokeParams(id=row["id"], logout=True),
                           daemon.core)
    forgets = [c for c in _host_calls(daemon) if c["method"] == "host.site.forget"]
    assert forgets and forgets[0]["params"]["origins"] == [ORIGIN]
    assert vault.vault_of(daemon.core).find("example") is None


# ---------------------------------------------------------------------------
# allowances are fixed by the person's own request
# ---------------------------------------------------------------------------


async def test_only_the_person_s_own_request_gives_a_task_a_login(
        daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.jarvis import tools as jt
    from snowpea_core.server.person_gate import CallerSnapshot

    _setup(daemon, tmp_path)
    session = SimpleNamespace(current_turn="t1", turn_origins={"t1": "system"},
                              turn_callers={}, noticed_turns=set(), role="jarvis",
                              id="j-1", tainted_turns=set())
    service = SimpleNamespace(core=daemon.core)
    ctx = ToolContext(session=session, core=daemon.core, backend=None)  # type: ignore[arg-type]
    with pytest.raises(jt.Refused):
        jt.credential_allowance(ctx, service, {"credentials": ["example"]})  # a wake
    session.turn_origins["t1"] = "human"
    session.turn_callers["t1"] = CallerSnapshot(kind="person")
    allowed = jt.credential_allowance(ctx, service, {"credentials": ["example"]})
    assert allowed == {vault.vault_of(daemon.core).find("example")["id"]}
    session.tainted_turns = {"t1"}  # it read web, mail or worker output (§18.11.3)
    with pytest.raises(jt.Refused):
        jt.credential_allowance(ctx, service, {"credentials": ["example"]})
    session.tainted_turns = set()
    session.noticed_turns = {"t1"}  # a worker's report joined the turn
    with pytest.raises(jt.Refused):
        jt.credential_allowance(ctx, service, {"credentials": ["example"]})
    session.noticed_turns = set()
    with pytest.raises(jt.Refused):
        jt.credential_allowance(ctx, service, {"credentials": ["nope"]})


class _Echo:
    vendor = "fake"
    model = "fake-1"

    async def stream(self, messages: list[Any], tools: list[Any], **_: Any) -> Any:
        from snowpea_core.providers.base import StreamEvent, Usage

        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text="ok")
        yield StreamEvent(kind="done", stop_reason="end_turn")


async def test_session_create_gives_the_browser_task_its_logins(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.server.person_gate import CallerSnapshot

    monkeypatch.setattr(vault, "_keyring", lambda: None)
    daemon = await make_daemon(tmp_path / "home", {
        "memory": {"enabled": False}, "jarvis": {"folder": str(tmp_path / "JF")}})
    try:
        daemon.core.providers.get = lambda _p, _m: _Echo()
        _bin, row = _setup(daemon, tmp_path)
        await daemon.core.jarvis.enable()
        jarvis = daemon.core.jarvis.session()
        ctx = ToolContext(session=jarvis, core=daemon.core, backend=None)  # type: ignore[arg-type]
        create = jarvis.session_tools["session_create"].run
        args = {"browser": True, "prompt": "log in to example", "credentials": ["example"]}
        # A wake (no person behind the turn) cannot give a login.
        jarvis.current_turn = "t-w"
        jarvis.turn_origins["t-w"] = "system"
        refused = await create(ctx, dict(args))
        assert not refused.ok and "person's own request" in refused.error
        # The person's own request can.
        jarvis.current_turn = "t-h"
        jarvis.turn_origins["t-h"] = "human"
        jarvis.turn_callers["t-h"] = CallerSnapshot(kind="person")
        # The person's own words name the site (p3sec-vault: else a card asks).
        jarvis.user_turn = {"messageId": "m-h", "text": "log in to example", "steers": []}
        made = await create(ctx, dict(args))
        assert made.ok, made.error
        worker = daemon.core.sessions.get(made.meta["sessionId"])
        assert worker.credential_allowance == {row["id"]}
        # Bound to this task and the person's turn that asked (p3sec-vault).
        assert worker.credential_grant[row["id"]]["task"] == worker.id
        assert worker.credential_grant[row["id"]]["personTurn"] == "t-h"
        assert "browser_login" in worker.session_tools
        # credentials are for browser tasks only.
        plain = await create(ctx, {"project": "x", "credentials": ["example"]})
        assert not plain.ok and "browser" in plain.error
    finally:
        await daemon.stop()


# ---------------------------------------------------------------------------
# the Chromium fallback
# ---------------------------------------------------------------------------


class _Handle:
    def __init__(self, kind: str, name: str) -> None:
        self.facts = {"type": kind, "name": name, "ac": "", "visible": True, "enabled": True,
                      "action": None}
        self.filled: list[str] = []

    async def evaluate(self, _script: str) -> dict[str, Any]:
        return dict(self.facts)

    async def fill(self, value: str) -> None:
        self.filled.append(value)

    async def press(self, _key: str) -> None:
        return None


class _Frame:
    def __init__(self, url: str, handles: list[_Handle]) -> None:
        self.url = url
        self.handles = handles

    async def query_selector_all(self, _selector: str) -> list[_Handle]:
        return list(self.handles)


class _Page:
    def __init__(self, url: str, frames: list[_Frame]) -> None:
        self.url = url
        self.frames = frames


async def test_the_chromium_fallback_runs_the_same_checks() -> None:
    user, password = _Handle("email", "email"), _Handle("password", "pw")
    page = _Page(ORIGIN + "/login", [_Frame(ORIGIN + "/login", [user, password])])

    class Provider:
        async def _page(self, _sid: str) -> _Page:
            return page

    driver = vault_login.ChromiumDriver(Provider(), "s1")
    found = await driver.inspect(None)
    target = pick_field(found, [ORIGIN], "password")
    assert (await driver.fill("f", target, SENTINEL)) == {"filled": True}
    assert password.filled == [SENTINEL] and user.filled == []
    # A navigation after the inspect: refused.
    page.url = "https://evil.test/"
    assert (await driver.fill("f", target, SENTINEL))["refused"] == "origin_changed"
    # An evil iframe on the right page is not one of the origins.
    page.url = ORIGIN + "/login"
    page.frames = [_Frame(ORIGIN + "/", []), _Frame("https://evil.test/", [_Handle("password",
                                                                                   "pw")])]
    with pytest.raises(LoginRefused) as info:
        pick_field(await driver.inspect(None), [ORIGIN], "password")
    assert info.value.code == "credential_origin_mismatch"
