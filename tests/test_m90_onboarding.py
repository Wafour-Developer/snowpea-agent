"""M90 WP2: Jarvis's setup conversation (§2): the store, the conditions, the wake
on enable, the context line, the onboarding_* tools, Jarvis's private ask_user,
the jarvis.onboarding.* RPCs and ``/jarvis setup``.

A real in-process daemon on a throwaway home, the fake chat platform
(``SNOWPEA_GATEWAY_FAKE=1``) and a provider that echoes; no model and no real
messenger is contacted.  The bound person is ``u1`` (their private chat is
``u1``); ``u2`` is another member of the chat.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from _support import env_vars
from _support import make_shared_daemon as make_daemon

from snowpea_core.gateway.fake import FakeAdapter
from snowpea_core.jarvis import onboarding
from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.server import errors, protocol
from snowpea_core.server.errors import RpcError
from snowpea_core.session.history import message_text
from snowpea_core.tools.registry import ToolContext

TIMEOUT = 10.0
PERSON = "u1"
MEMBER = "u2"


class _Echo:
    vendor = "fake"
    model = "fake-1"

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        last = (message_text(messages[-1]).splitlines() or [""])[0]
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text=f"echo {last}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


class _Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)

    def monotonic(self) -> float:
        return 0.0

    def now(self) -> datetime:
        return self.at


def _person(kind: str = "tui", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0",
                           client_id=f"{kind}-1", surface_id=f"{kind}-s", locale=None)


@pytest_asyncio.fixture(autouse=True)
async def fake_chat() -> AsyncIterator[None]:
    with env_vars(SNOWPEA_GATEWAY_FAKE="1"):
        FakeAdapter.instances.clear()
        try:
            yield None
        finally:
            FakeAdapter.instances.clear()


class Rig:
    def __init__(self, daemon: Any, tmp: Path, adapter: FakeAdapter) -> None:
        self.daemon = daemon
        self.core = daemon.core
        self.tmp = tmp
        self.adapter = adapter
        self.woken: list[str] = []
        self.events: list[dict[str, Any]] = []
        self.clock = _Clock()
        service = self.core.jarvis
        service.clock = self.clock
        #: What a wake returns: True (a new turn), None (no Jarvis session to tell).
        self.deliver: bool | None = True
        self.last_private: bool | None = None

        async def tell(text: str, **_: Any) -> bool | None:
            if self.deliver is None:
                return None
            self.woken.append(text)
            return self.deliver

        service.deliver_wake = tell
        notify = self.core.hub.notify

        async def spy(method: str, params: Any = None, **kwargs: Any) -> Any:
            if method == "jarvis.onboarding.changed":
                self.events.append(params)
            return await notify(method, params, **kwargs)

        self.core.hub.notify = spy

    @property
    def service(self) -> Any:
        return self.core.jarvis

    @property
    def steps(self) -> onboarding.Onboarding:
        return onboarding.onboarding_of(self.service)

    @property
    def path(self) -> Path:
        return Path(self.core.paths.home) / "jarvis" / "onboarding.json"

    def stored(self) -> dict[str, Any]:
        return json.loads(self.path.read_text())  # type: ignore[no-any-return]

    async def jarvis_on(self) -> Any:
        await self.service.enable()
        session = self.service.session()
        assert session is not None
        return session

    def turn(self, origin: str, caller: str | None = None) -> Any:
        """A Jarvis turn of ``origin``; a ``human`` one is a local person's by default."""
        from snowpea_core.server.person_gate import CallerSnapshot

        jarvis = self.service.session()
        turn = f"t-{origin}-{len(jarvis.turn_origins)}"
        jarvis.current_turn = turn
        jarvis.turn_origins[turn] = origin
        kind = caller or ("person" if origin == "human" else None)
        if kind is not None:
            jarvis.turn_callers[turn] = CallerSnapshot(kind=kind)  # type: ignore[arg-type]
        return jarvis

    async def tool(self, name: str, args: dict[str, Any], *, origin: str | None = "human",
                   caller: str | None = None, keep_turn: bool = False) -> Any:
        jarvis = self.service.session() if keep_turn else self.turn(str(origin), caller)
        ctx = ToolContext(session=jarvis, core=self.core, backend=None)  # type: ignore[arg-type]
        return await jarvis.session_tools[name].run(ctx, args)

    async def pending_question(self) -> Any:
        for _ in range(int(TIMEOUT / 0.02)):
            listed = self.core.questions.list(self.service.session_id)
            if listed:
                return listed[0]
            await asyncio.sleep(0.02)
        raise AssertionError("Jarvis's question never arrived")

    async def answered(self, name: str, args: dict[str, Any], answer: list[dict[str, Any]],
                       *, origin: str = "human", keep_turn: bool = False,
                       **respond: Any) -> tuple[Any, Any]:
        """Run a tool that asks the person; answer its question; ``(request, result)``."""
        if not respond:
            respond = {"by": "tui-s", "conn": _person()}
        run = asyncio.ensure_future(self.tool(name, args, origin=origin, keep_turn=keep_turn))
        request = await self.pending_question()
        self.last_private = self.core.questions.is_private(request.requestId)
        await self.core.questions.respond(request.requestId, answer, **respond)
        return request, await asyncio.wait_for(run, TIMEOUT)


async def _rig(tmp_path: Path, seed: bytes | None = None) -> Rig:
    settings = {"jarvis": {"folder": str(tmp_path / "JarvisFolder")}}
    if seed is not None:
        # Test data written from a Python literal: the record as a daemon finds it.
        (tmp_path / "home" / "jarvis").mkdir(parents=True, exist_ok=True)
        (tmp_path / "home" / "jarvis" / "onboarding.json").write_bytes(seed)
    daemon = await make_daemon(tmp_path / "home", settings, onboarding=True)
    daemon.core.providers.get = lambda _p, _m: _Echo()
    core = daemon.core
    await core.gateway.bind(
        "telegram", "tg_j", {"new_session": {"workdir": str(tmp_path), "mode": "auto"}},
        user_id=PERSON,
    )
    return Rig(daemon, tmp_path, FakeAdapter.instances["tg_j"])


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    made = await _rig(tmp_path)
    try:
        yield made
    finally:
        await made.daemon.stop()


# -- the wire ------------------------------------------------------------------------------


def test_the_wire_is_additive_and_the_capability_is_advertised() -> None:
    assert "jarvisOnboarding" in protocol.CAPABILITIES
    assert "jarvisOnboarding" not in protocol.PENDING_CAPABILITIES
    for method in ("jarvis.onboarding.get", "jarvis.onboarding.restart",
                   "jarvis.onboarding.set"):
        assert method in protocol.METHODS and method in protocol.IMPLEMENTED_METHODS
    assert "jarvis.onboarding.changed" in protocol.EVENTS
    from snowpea_core.server.person_gate import PERSON_METHODS
    from snowpea_core.server.settings_gate import REMOTE_LOGIN_ALLOWED
    from snowpea_core.session.manager import person_only_event

    for method in ("jarvis.onboarding.get", "jarvis.onboarding.restart",
                   "jarvis.onboarding.set"):
        assert PERSON_METHODS[method] is False and method in REMOTE_LOGIN_ALLOWED
    assert person_only_event("jarvis.onboarding.changed")
    from snowpea_core.config.settings import Settings

    assert Settings().jarvis.onboarding.remindDays == 3


# -- the wake on enable ---------------------------------------------------------------------


async def test_turning_jarvis_on_wakes_it_once_with_the_pending_steps(rig: Rig) -> None:
    assert not rig.path.exists()
    await rig.jarvis_on()
    [wake] = rig.woken
    assert wake.startswith(onboarding.WAKE_MARK)
    assert "first time" in wake and "only greet and ask" in wake
    # The bound messenger chat is already set up: never asked about.
    assert "Pending setup steps: projects, google, briefing, browser, notify." in wake
    assert "ask about the first step, projects" in wake and 'setup_step: "projects"' in wake
    data = rig.stored()
    assert data["steps"]["messenger"]["state"] == "done"
    assert data["steps"]["messenger"]["auto"] is True
    assert data["steps"]["projects"] == {"state": "pending"}
    assert data["startedAt"] and data["wokeAt"] and data["finishedAt"] is None
    # 0600 in a 0700 folder.
    assert stat.S_IMODE(os.stat(rig.path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(rig.path.parent).st_mode) == 0o700
    # Off and on again the same day: no second wake.
    await rig.service.disable()
    await rig.jarvis_on()
    assert len(rig.woken) == 1
    # Untouched for a day: it comes up once more.
    await rig.service.disable()
    rig.clock.at += onboarding.STALE_AFTER + timedelta(minutes=1)
    await rig.jarvis_on()
    assert len(rig.woken) == 2 and "turned on again and setup is unfinished" in rig.woken[1]


async def test_finished_setup_never_wakes_jarvis_again(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("onboarding_mark", {"step": "all", "state": "skipped"})
    assert result.ok, result.error
    assert rig.stored()["finishedAt"]
    await rig.service.disable()
    rig.clock.at += timedelta(days=30)
    await rig.jarvis_on()
    assert len(rig.woken) == 1


# -- the tools --------------------------------------------------------------------------------


async def test_a_wake_may_only_ask_and_the_person_answer_unlocks_marking(rig: Rig) -> None:
    await rig.jarvis_on()
    refused = await rig.tool("onboarding_mark", {"step": "projects", "state": "done"},
                             origin="system")
    assert not refused.ok and "only greet and ask" in (refused.error or "")
    member = await rig.tool("onboarding_mark", {"step": "projects", "state": "done"},
                            origin="member")
    assert not member.ok
    # A 'human' turn a browser host started is not the person's request (WP1 review #8).
    browser = await rig.tool("onboarding_mark", {"step": "projects", "state": "done"},
                             origin="human", caller="browser")
    assert not browser.ok
    restart = await rig.tool("onboarding_restart", {}, origin="human", caller="browser")
    assert not restart.ok
    assert rig.stored()["steps"]["projects"]["state"] == "pending"

    # The same system turn: Jarvis asks a setup question and the person answers.
    jarvis = rig.turn("system")
    request, answered = await rig.answered(
        "ask_user", {"question": "Which projects should I see?", "setup_step": "projects",
                     "options": [{"label": "Everything, mark it all done"}]},
        [{"selected": ["Yes"]}], keep_turn=True)
    assert rig.last_private is True
    [item] = request.questions
    # The server's answers, not Jarvis's; nothing typed in.
    assert [o.label for o in item.options] == [
        "Yes", "Later", "Skip", "Not now (all setup)", "Don't ask me again"]
    assert item.allowOther is False and not item.multi
    assert answered.ok and "Yes" in answered.output
    assert jarvis.current_turn == rig.service.session().current_turn
    marked = await rig.tool("onboarding_mark", {"step": "projects", "state": "done"},
                            keep_turn=True)
    assert marked.ok, marked.error
    assert rig.stored()["steps"]["projects"]["state"] == "done"
    # The answer is used up, and it never covered another step (review #10).
    again = await rig.tool("onboarding_mark", {"step": "projects", "state": "skipped"},
                           keep_turn=True)
    other = await rig.tool("onboarding_mark", {"step": "notify", "state": "skipped"},
                           keep_turn=True)
    everything = await rig.tool("onboarding_mark", {"step": "all", "state": "skipped"},
                                keep_turn=True)
    assert not again.ok and not other.ok and not everything.ok
    assert rig.stored()["steps"]["notify"]["state"] == "pending"
    # The next turn (another wake) starts locked again.
    nxt = await rig.tool("onboarding_mark", {"step": "notify", "state": "skipped"},
                         origin="system")
    assert not nxt.ok


async def test_the_answer_decides_which_state_may_be_marked(rig: Rig) -> None:
    await rig.jarvis_on()
    rig.turn("system")
    await rig.answered("ask_user", {"question": "Gmail?", "setup_step": "google"},
                       [{"selected": ["Later"]}], keep_turn=True)
    for state in ("done", "skipped"):
        refused = await rig.tool("onboarding_mark", {"step": "google", "state": state},
                                 keep_turn=True)
        assert not refused.ok, state
    assert (await rig.tool("onboarding_mark", {"step": "google", "state": "later"},
                           keep_turn=True)).ok
    # 'Not now' covers every pending step, as later only.
    rig.turn("system")
    await rig.answered("ask_user", {"question": "Shall we set up?", "setup_step": "all"},
                       [{"selected": ["Not now (all setup)"]}], keep_turn=True)
    refused = await rig.tool("onboarding_mark", {"step": "all", "state": "skipped"},
                             keep_turn=True)
    assert not refused.ok
    assert (await rig.tool("onboarding_mark", {"step": "all", "state": "later"},
                           keep_turn=True)).ok
    assert rig.stored()["finishedAt"]


async def _ask_and_answer(rig: Rig, *, answer: list[dict[str, Any]], private: bool = True,
                          **respond: Any) -> Any:
    rig.turn("system")
    args: dict[str, Any] = {"question": "Set up Gmail?"}
    if private:
        args["setup_step"] = "google"
    else:
        args.update(options=[{"label": "Later"}, {"label": "Yes"}], private=False)
    _request, result = await rig.answered("ask_user", args, answer, keep_turn=True, **respond)
    return result


async def test_only_a_checked_person_answering_a_setup_question_unlocks_marking(
        rig: Rig) -> None:
    await rig.jarvis_on()
    later = [{"selected": ["Later"]}]
    for private, answer, respond in (
        (False, later, {"by": "tui-s", "conn": _person()}),      # not a setup question
        (True, [{"selected": []}], {"by": "tui-s", "conn": _person()}),  # not answered
        (True, later, {"by": "client"}),                          # no connection behind it
        # A browser host, even one claiming a person's click (review #10).
        (True, later, {"by": "browser-s", "conn": _person("browser"), "actor": "person"}),
        (True, later, {"by": "connector-s", "conn": _person("connector")}),
        (True, later, {"by": f"gateway:telegram:{MEMBER}"}),     # a chat member
    ):
        await _ask_and_answer(rig, private=private, answer=answer, **respond)
        refused = await rig.tool("onboarding_mark", {"step": "google", "state": "later"},
                                 keep_turn=True)
        assert not refused.ok, (private, answer, respond)
    assert rig.stored()["steps"]["google"]["state"] == "pending"
    # The messenger's bound person (the gateway checks the user) unlocks it.
    await _ask_and_answer(rig, answer=later, by=f"gateway:telegram:{PERSON}",
                          bound_person=True)
    marked = await rig.tool("onboarding_mark", {"step": "google", "state": "later"},
                            keep_turn=True)
    assert marked.ok, marked.error


async def test_done_needs_the_condition_and_later_comes_back(rig: Rig) -> None:
    await rig.jarvis_on()
    refused = await rig.tool("onboarding_mark", {"step": "google", "state": "done"})
    assert not refused.ok and "not set up yet" in (refused.error or "")
    refused = await rig.tool("onboarding_mark", {"step": "briefing", "state": "done"})
    assert not refused.ok
    later = await rig.tool("onboarding_mark", {"step": "google", "state": "later"})
    assert later.ok, later.error
    step = rig.stored()["steps"]["google"]
    assert step["state"] == "later"
    assert step["remindAfter"] == "2026-12-11T09:00:00.000Z"  # remindDays 3
    assert later.meta["next"] == "projects"
    # The briefing comes on: the step is done by itself, never asked.
    rig.core.settings.jarvis.briefing.enabled = True
    state = await rig.tool("onboarding_state", {})
    assert state.ok and "briefing: done (set up already)" in state.output
    assert rig.stored()["steps"]["briefing"]["auto"] is True
    # Pending steps carry what to ask; the tools named exist in the session.
    assert "projects: pending" in state.output and "Use: notify_propose." in state.output
    # The reminder: due after three days, in the context line too.
    line = rig.steps.context_line()
    assert line.startswith("onboarding: next=projects") and "due" not in line
    rig.clock.at += timedelta(days=3)
    line = rig.steps.context_line()
    assert "due (put off, may be raised again)=[google]" in line
    assert (await rig.steps.refresh()).due == ["google"]


async def test_not_now_and_dont_ask_me_cover_every_pending_step(rig: Rig) -> None:
    await rig.jarvis_on()
    refused = await rig.tool("onboarding_mark", {"step": "all", "state": "done"})
    assert not refused.ok
    result = await rig.tool("onboarding_mark", {"step": "all", "state": "later"})
    assert result.ok, result.error
    steps = rig.stored()["steps"]
    assert steps["messenger"]["state"] == "done"  # done stays done
    assert {n: steps[n]["state"] for n in ("projects", "google", "briefing", "browser",
                                           "notify")} == dict.fromkeys(
        ("projects", "google", "briefing", "browser", "notify"), "later")
    assert rig.stored()["finishedAt"] and rig.steps.context_line() == ""


async def test_restart_reopens_put_off_steps_and_review_all_reopens_everything(
        rig: Rig) -> None:
    await rig.jarvis_on()
    assert (await rig.tool("onboarding_mark", {"step": "projects", "state": "done"})).ok
    assert (await rig.tool("onboarding_mark", {"step": "notify", "state": "skipped"})).ok
    assert (await rig.tool("onboarding_mark", {"step": "all", "state": "later"})).ok
    refused = await rig.tool("onboarding_restart", {}, origin="system")
    assert not refused.ok
    # The person's own turn is not enough: they confirm on a server-written
    # question, and "Cancel" (or someone else's answer) changes nothing (review #10).
    for answer, respond in (([{"selected": ["Cancel"]}], {}),
                            ([{"selected": ["Run setup again"]}],
                             {"by": "connector-s", "conn": _person("connector")})):
        request, result = await rig.answered("onboarding_restart", {}, answer, **respond)
        assert result.ok and "nothing changed" in result.output
        assert rig.stored()["steps"]["google"]["state"] == "later"
    assert [o.label for o in request.questions[0].options] == ["Run setup again", "Cancel"]
    assert rig.last_private is True
    _request, result = await rig.answered("onboarding_restart", {},
                                          [{"selected": ["Run setup again"]}])
    assert result.ok, result.error
    steps = rig.stored()["steps"]
    assert steps["projects"]["state"] == "done"
    assert steps["messenger"]["state"] == "done"  # its condition holds
    for name in ("google", "briefing", "browser", "notify"):
        assert steps[name]["state"] == "pending", name
    assert rig.stored()["finishedAt"] is None
    # Review everything: done steps return and are asked, conditions or not.
    await rig.answered("onboarding_restart", {"review_all": True},
                       [{"selected": ["Run setup again"]}])
    steps = rig.stored()["steps"]
    assert all(steps[name]["state"] == "pending" for name in onboarding.STEPS)
    state = await rig.tool("onboarding_state", {})
    assert "messenger: pending" in state.output
    assert rig.events and rig.events[-1]["onboarding"]["next"] == "projects"


# -- context line -------------------------------------------------------------------------------


async def test_the_context_line_reaches_the_jarvis_session_only(rig: Rig) -> None:
    from snowpea_core.agent import runtime_context

    jarvis = await rig.jarvis_on()
    provider = next(p for p in runtime_context.REGISTRY.providers()
                    if p.name == onboarding.CONTEXT_NAME)
    line = provider.render(rig.core, jarvis)
    assert line.startswith("onboarding: next=projects, pending=[projects, google")
    other = await rig.core.sessions.create(workdir=str(rig.tmp))
    assert provider.render(rig.core, other) == ""
    from snowpea_core.jarvis.tools import JARVIS_PROMPT

    assert "onboarding_mark" in JARVIS_PROMPT and "setup_step" in JARVIS_PROMPT


# -- RPCs ---------------------------------------------------------------------------------------


async def test_the_rpcs_read_set_and_restart(rig: Rig) -> None:
    from snowpea_core.server import jarvis_onboarding_handlers as handlers

    view = await handlers.onboarding_get_handler(
        None, protocol.JarvisOnboardingGetParams(), rig.core)
    assert view.next == "projects" and view.steps["messenger"].satisfied is True
    # M90 WP4: the projects step reads the exposure record (no project exposed yet).
    assert view.steps["projects"].satisfied is False
    with pytest.raises(RpcError) as caught:
        await handlers.onboarding_set_handler(
            None, protocol.JarvisOnboardingSetParams(step="google", state="done"), rig.core)
    assert caught.value.code == errors.INVALID_PARAMS
    view = await handlers.onboarding_set_handler(
        None, protocol.JarvisOnboardingSetParams(step="google", state="skipped"), rig.core)
    assert view.steps["google"].state == "skipped"
    assert rig.events[-1]["onboarding"]["steps"]["google"]["state"] == "skipped"
    await rig.jarvis_on()
    woken = len(rig.woken)
    view = await handlers.onboarding_restart_handler(
        None, protocol.JarvisOnboardingRestartParams(), rig.core)
    assert view.steps["google"].state == "pending"
    assert len(rig.woken) == woken + 1 and "asked to run setup again" in rig.woken[-1]


# -- /jarvis setup -------------------------------------------------------------------------------


async def _says(rig: Rig, text: str, *, user: str = PERSON) -> str:
    before = len(rig.adapter.sent)
    await rig.adapter.push(text, channel_id=PERSON if user == PERSON else "grp", user_id=user)
    return (await rig.adapter.wait_for_send(TIMEOUT, count=before + 1)).text


async def test_jarvis_setup_in_a_chat_reopens_setup_and_wakes_jarvis(rig: Rig) -> None:
    await rig.jarvis_on()
    assert (await rig.tool("onboarding_mark", {"step": "all", "state": "skipped"})).ok
    woken = len(rig.woken)
    reply = await _says(rig, "/jarvis setup")
    assert "Jarvis is running setup again" in reply
    assert len(rig.woken) == woken + 1 and rig.woken[-1].startswith(onboarding.WAKE_MARK)
    assert rig.stored()["steps"]["projects"]["state"] == "pending"
    # Anyone else in a chat is refused; setup does not restart for them.
    woken = len(rig.woken)
    refused = await _says(rig, "/jarvis setup", user=MEMBER)
    assert "running setup again" not in refused and len(rig.woken) == woken


# -- the record itself (review #11) ---------------------------------------------------------------


async def test_an_outside_edit_of_the_record_is_put_back_and_not_used(rig: Rig) -> None:
    await rig.jarvis_on()
    mine = rig.path.read_bytes()
    assert rig.stored()["finishedAt"] is None
    # Something outside snowpea marks setup finished and pushes every reminder away.
    forged = {"version": 1, "startedAt": "2026-01-01T00:00:00.000Z",
              "finishedAt": "2026-01-01T00:00:00.000Z",
              "steps": {name: {"state": "skipped", "at": "2026-01-01T00:00:00.000Z"}
                        for name in onboarding.STEPS}}
    rig.path.write_text(json.dumps(forged), encoding="utf-8")
    view = await rig.steps.refresh()
    assert view.finishedAt is None and view.next == "projects"
    assert rig.steps.context_line().startswith("onboarding: next=projects")
    assert rig.path.read_bytes() == mine  # put back
    # Removed from outside: put back too, and setup still knows it was started.
    rig.path.unlink()
    assert rig.steps.exists() and rig.path.read_bytes() == mine


async def test_a_link_at_a_temporary_name_is_never_written_through(rig: Rig) -> None:
    await rig.jarvis_on()
    outside = rig.tmp / "outside.txt"
    outside.write_text("keep me", encoding="utf-8")
    # The old writer's predictable temporary name, planted as a link (test data).
    planted = rig.path.with_name(f".{onboarding.FILE_NAME}.{os.getpid()}.tmp")
    planted.symlink_to(outside)
    assert (await rig.tool("onboarding_mark", {"step": "notify", "state": "skipped"})).ok
    assert outside.read_text(encoding="utf-8") == "keep me"
    assert rig.stored()["steps"]["notify"]["state"] == "skipped"
    assert not rig.path.is_symlink()


@pytest_asyncio.fixture
async def unreadable(tmp_path: Path) -> AsyncIterator[Rig]:
    made = await _rig(tmp_path, seed=b"\xff\xfe{\"version\": 1}\x80")
    try:
        yield made
    finally:
        await made.daemon.stop()


async def test_an_unreadable_record_starts_setup_afresh(unreadable: Rig) -> None:
    rig = unreadable
    assert rig.steps.read()["steps"]["projects"] == {"state": "pending"}
    await rig.jarvis_on()
    [wake] = rig.woken
    assert wake.startswith(onboarding.WAKE_MARK)
    assert rig.stored()["steps"]["projects"]["state"] == "pending"


async def test_a_wake_that_reached_nobody_is_not_counted(rig: Rig) -> None:
    rig.deliver = None  # no Jarvis session took it
    await rig.jarvis_on()
    assert not rig.woken and "wokeAt" not in (rig.stored() if rig.path.exists() else {})
    await rig.service.disable()
    rig.deliver = True
    await rig.jarvis_on()  # the same day: still the first wake
    assert len(rig.woken) == 1 and "first time" in rig.woken[0]
    assert rig.stored()["wokeAt"]


async def test_turning_jarvis_on_through_settings_wakes_it_for_setup(rig: Rig) -> None:
    rig.core.settings.jarvis.enabled = True
    await rig.service.apply_settings()
    assert rig.service.running
    [wake] = rig.woken
    assert wake.startswith(onboarding.WAKE_MARK)
    assert rig.stored()["wokeAt"]
