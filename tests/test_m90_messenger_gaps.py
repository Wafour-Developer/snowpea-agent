"""M90 WP0: messenger gaps while Jarvis mode routes the chats (design §10.2).

The owner's intent: "텔레그램에서 자비스 모드 들어가면 다른 챗은 알림이 안오고 자비스랑만
대화" — while Jarvis routing is on nothing reaches a chat except through Jarvis.
Turning routing off restores the old delivery paths exactly.

A real in-process daemon on a throwaway home, the fake chat platform
(``SNOWPEA_GATEWAY_FAKE=1``) and a provider that echoes; no model and no real
messenger is ever contacted.  The bound person is ``u1`` (their Telegram
private chat id is ``u1`` too); ``u2`` is another member of group ``grp``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest_asyncio
from _support import env_vars
from _support import make_shared_daemon as make_daemon

from snowpea_core.gateway.base import (
    Button,
    InboundMessage,
    parse_question_callback,
    question_buttons,
    question_callback,
)
from snowpea_core.gateway.discord import DiscordAdapter, action_row
from snowpea_core.gateway.fake import FakeAdapter, SentMessage
from snowpea_core.gateway.slack import SlackAdapter, parse_envelope
from snowpea_core.gateway.telegram import TelegramAdapter, inline_keyboard
from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.scheduler.jobs import Job
from snowpea_core.server.protocol import QuestionItem, QuestionOption
from snowpea_core.session.history import message_text

TIMEOUT = 10.0
PERSON = "u1"
MEMBER = "u2"
GROUP = "grp"


class _Echo:
    vendor = "fake"
    model = "fake-1"

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        last = (message_text(messages[-1]).splitlines() or [""])[0]
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text=f"echo {last}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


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

    @property
    def bridge(self) -> Any:
        return self.core.gateway.jarvis

    async def jarvis_on(self) -> Any:
        await self.core.jarvis.enable()
        session = self.core.jarvis.session()
        assert session is not None
        bridge = self.bridge
        bridge.window_sec = 0.05  # notices flush fast in a test
        bridge.min_gap_sec = 0.0
        return session

    async def jarvis_off(self) -> None:
        await self.core.jarvis.disable()
        await self.bridge.sync()

    def to(self, channel: str) -> list[str]:
        return [m.text for m in self.adapter.sent if m.channel_id == channel]

    async def quiet(self, before: int, pause: float = 0.3) -> None:
        await asyncio.sleep(pause)
        assert len(self.adapter.sent) == before, self.adapter.texts()[before:]

    async def wait_to(self, channel: str, needle: str) -> str:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + TIMEOUT
        while loop.time() < deadline:
            for text in self.to(channel):
                if needle in text:
                    return text
            await asyncio.sleep(0.02)
        raise AssertionError(f"{needle!r} never reached {channel}: {self.adapter.texts()}")


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    settings = {"jarvis": {"folder": str(tmp_path / "JarvisFolder")}}
    daemon = await make_daemon(tmp_path / "home", settings)
    daemon.core.providers.get = lambda _p, _m: _Echo()
    await daemon.core.gateway.bind(
        "telegram",
        "tg_m90",
        {"new_session": {"workdir": str(tmp_path), "mode": "auto"}},
        user_id=PERSON,
    )
    made = Rig(daemon, tmp_path, FakeAdapter.instances["tg_m90"])
    try:
        yield made
    finally:
        await daemon.stop()


def _job(title: str, *, target: str | None = None) -> Job:
    channel = f"telegram:{GROUP}"
    return Job(spec="every day at 9am", task="report", title=title, channel=channel, target=target)


# -- G1: a routine's channel delivery ---------------------------------------------


async def test_g1_routine_output_to_a_chat_becomes_a_jarvis_notice_while_routing(
    rig: Rig,
) -> None:
    scheduler = rig.core.scheduler
    # Routing off: the old path, straight to the job's chat.
    await scheduler.deliver(_job("Nightly report"), "all green, 3 builds")
    assert rig.to(GROUP) == ["all green, 3 builds"]

    await rig.jarvis_on()
    before = len(rig.to(GROUP))
    await scheduler.deliver(_job("Nightly report"), "two builds failed\nsee the log")
    notice = await rig.wait_to(PERSON, "[routine: Nightly report]")
    assert "two builds failed see the log" in notice
    assert notice.startswith("Jarvis")  # one coalesced Jarvis notice, not the raw output
    assert len(rig.to(GROUP)) == before  # nothing reached the job's chat itself

    # Off again: exactly the old behaviour.
    await rig.jarvis_off()
    await scheduler.deliver(_job("Nightly report"), "back to normal")
    assert rig.to(GROUP)[-1] == "back to normal"


async def test_g1_jarvis_own_task_output_keeps_its_path(rig: Rig) -> None:
    await rig.jarvis_on()
    await rig.core.scheduler.deliver(_job("Inbox digest", target="jarvis-task"), "3 new mails")
    assert rig.to(GROUP) == ["3 new mails"]
    await asyncio.sleep(0.2)
    assert not [t for t in rig.to(PERSON) if "[routine:" in t]


async def test_g1_routine_notices_are_coalesced(rig: Rig) -> None:
    await rig.jarvis_on()
    rig.bridge.window_sec = 0.2
    for name in ("A", "B", "C"):
        await rig.core.scheduler.deliver(_job(f"Routine {name}"), f"output {name}")
    notice = await rig.wait_to(PERSON, "[routine: Routine A]")
    assert "[routine: Routine B]" in notice and "[routine: Routine C]" in notice
    assert len([t for t in rig.to(PERSON) if "[routine:" in t]) == 1


# -- G2: the missed-run notice ------------------------------------------------------


async def test_g2_missed_run_notice_is_a_jarvis_notice_while_routing(rig: Rig) -> None:
    gateway = rig.core.gateway
    # Routing off: the old path, a direct message to the private chat.
    assert await gateway.share_routine_notice("weekly report", "did not run at 09:00") == 1
    assert rig.to(PERSON) == ["[routine: weekly report]\ndid not run at 09:00"]

    await rig.jarvis_on()
    assert await gateway.share_routine_notice("weekly report", "did not run again") == 1
    notice = await rig.wait_to(PERSON, "did not run again")
    assert notice.startswith("Jarvis") and "[routine: weekly report]" in notice
    assert "[routine: weekly report]\ndid not run again" not in rig.to(PERSON)

    await rig.jarvis_off()
    await gateway.share_routine_notice("weekly report", "third miss")
    assert rig.to(PERSON)[-1] == "[routine: weekly report]\nthird miss"


async def test_g2_with_messenger_notices_off_nothing_reaches_the_chat(rig: Rig) -> None:
    await rig.jarvis_on()
    rig.core.settings.jarvis.notify.messenger = False
    before = len(rig.adapter.sent)
    await rig.core.gateway.share_routine_notice("weekly report", "did not run")
    await rig.core.scheduler.deliver(_job("Nightly report"), "output")
    await rig.quiet(before)


# -- G3: Jarvis's questions in a group ----------------------------------------------


def _items(*labels: str, multi: bool = False) -> list[QuestionItem]:
    return [
        QuestionItem(
            question="which one?",
            header="pick",
            options=[QuestionOption(label=label) for label in labels],
            multi=multi,
        )
    ]


async def _group_on_jarvis(rig: Rig) -> Any:
    """Jarvis on, and the bound person has talked to it in the group (a routed chat)."""
    jarvis = await rig.jarvis_on()
    before = len(rig.adapter.sent)
    await rig.adapter.push("hello", channel_id=GROUP, user_id=PERSON)
    await rig.adapter.wait_for_send(TIMEOUT, count=before + 1)
    await _idle(jarvis)
    conn = rig.core.gateway.connection(rig.core.gateway.list()[0].id, GROUP)
    assert conn is not None and conn.routed
    return jarvis


async def _idle(session: Any) -> None:
    for _ in range(int(TIMEOUT / 0.02)):
        if session.turn_task is None or session.turn_task.done():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("turn never ended")


def _request_id(message: Any) -> str:
    found = parse_question_callback(message.button_data()[0])
    assert found is not None
    return found[0]


async def test_g3_in_a_routed_group_only_the_bound_person_answers_jarvis(rig: Rig) -> None:
    jarvis = await _group_on_jarvis(rig)
    task = asyncio.ensure_future(rig.core.questions.ask(jarvis, _items("keep", "drop")))
    asked = await rig.wait_to(GROUP, "which one?")
    assert asked
    [posted] = [m for m in rig.adapter.sent if m.channel_id == GROUP and m.buttons]
    request_id = _request_id(posted)

    # Another member of the group presses a button: refused, nothing answered.
    await rig.adapter.press(question_callback(request_id, "2"), channel_id=GROUP, user_id=MEMBER)
    await asyncio.sleep(0.2)
    assert not task.done()
    # ... nor by typing (security review H3 already drops it before the router).
    await rig.adapter.push("2", channel_id=GROUP, user_id=MEMBER)
    await asyncio.sleep(0.2)
    assert not task.done()

    await rig.adapter.press(question_callback(request_id, "1"), channel_id=GROUP, user_id=PERSON)
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["keep"]
    assert answer.by == f"gateway:telegram:{PERSON}"


async def test_g3_a_private_jarvis_question_goes_to_the_private_chat_only(rig: Rig) -> None:
    jarvis = await _group_on_jarvis(rig)
    in_group = len(rig.to(GROUP))
    task = asyncio.ensure_future(
        rig.core.questions.ask(jarvis, _items("yes", "no"), private=True)
    )
    await rig.wait_to(PERSON, "which one?")
    await asyncio.sleep(0.2)
    assert len(rig.to(GROUP)) == in_group  # never asked in the group
    [posted] = [m for m in rig.adapter.sent if m.channel_id == PERSON and m.buttons]
    await rig.adapter.press(
        question_callback(_request_id(posted), "2"), channel_id=PERSON, user_id=PERSON
    )
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["no"]


async def test_g3_without_jarvis_a_group_member_may_still_answer(rig: Rig) -> None:
    # Routing off: the old rule, a question grants no permission.
    await rig.adapter.push("hello", channel_id=GROUP, user_id=PERSON)
    await rig.adapter.wait_for_send(TIMEOUT)
    conn = rig.core.gateway.connection(rig.core.gateway.list()[0].id, GROUP)
    assert conn is not None and not conn.routed
    session = rig.core.sessions.get(conn.session_id)
    await _idle(session)
    task = asyncio.ensure_future(rig.core.questions.ask(session, _items("a", "b")))
    await rig.wait_to(GROUP, "which one?")
    [posted] = [m for m in rig.adapter.sent if m.channel_id == GROUP and m.buttons]
    await rig.adapter.press(
        question_callback(_request_id(posted), "2"), channel_id=GROUP, user_id=MEMBER
    )
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["b"]


# -- G4: multi-select toggle buttons ---------------------------------------------------


async def _multi_question(rig: Rig, *, jarvis: bool = False) -> tuple[Any, SentMessage]:
    """A multi-select question asked in the person's chat: (answer task, its message)."""
    if jarvis:
        session = await rig.jarvis_on()
    before = len(rig.adapter.sent)
    await rig.adapter.push("hello", channel_id=PERSON, user_id=PERSON)
    await rig.adapter.wait_for_send(TIMEOUT, count=before + 1)
    conn = rig.core.gateway.connection(rig.core.gateway.list()[0].id, PERSON)
    assert conn is not None and conn.routed == jarvis
    if not jarvis:
        session = rig.core.sessions.get(conn.session_id)
    await _idle(session)
    task = asyncio.ensure_future(
        rig.core.questions.ask(session, _items("red", "green", "blue", multi=True))
    )
    await rig.wait_to(PERSON, "which one?")
    [posted] = [m for m in rig.adapter.sent if m.channel_id == PERSON and m.buttons]
    return task, posted


def _labels(message: SentMessage) -> list[str]:
    return [button.text for button in message.buttons]


async def _press(rig: Rig, posted: SentMessage, choice: str) -> None:
    await rig.adapter.press(
        question_callback(_request_id(posted), choice),
        channel_id=PERSON,
        user_id=PERSON,
        message_id=posted.message_id,
    )


async def test_g4_multi_select_buttons_toggle_with_a_mark_and_done_sends_them(rig: Rig) -> None:
    task, posted = await _multi_question(rig)
    assert _labels(posted) == [
        "1. red", "2. green", "3. blue", "✅ 완료 / Done", "✏️ 기타 / Other",
    ]
    assert posted.button_data()[3] == question_callback(_request_id(posted), "done", 0)
    sent = len(rig.adapter.sent)

    await _press(rig, posted, "3")
    await _press(rig, posted, "1")
    assert not task.done()  # a press toggles; it does not answer
    assert _labels(posted)[:4] == ["✓ 1. red", "2. green", "✓ 3. blue",
                                   "✅ 완료 / Done (2)"]
    await _press(rig, posted, "1")  # untoggle
    assert _labels(posted)[0] == "1. red"
    await _press(rig, posted, "2")
    assert len(rig.adapter.button_updates) == 4  # redrawn in place each time ...
    assert len(rig.adapter.sent) == sent  # ... and no new message

    await _press(rig, posted, "done")
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["green", "blue"]  # in option order
    assert answer.by == f"gateway:telegram:{PERSON}"


async def test_g4_done_with_nothing_picked_does_not_answer(rig: Rig) -> None:
    task, posted = await _multi_question(rig)
    await _press(rig, posted, "done")
    await asyncio.sleep(0.2)
    assert not task.done()
    await _press(rig, posted, "2")
    await _press(rig, posted, "done")
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["green"]


async def test_g4_typed_numbers_still_answer_a_multi_select_question(rig: Rig) -> None:
    task, _posted = await _multi_question(rig)
    await rig.adapter.push("1,3", channel_id=PERSON, user_id=PERSON)
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["red", "blue"]


async def test_g4_toggles_work_on_jarvis_questions_too(rig: Rig) -> None:
    task, posted = await _multi_question(rig, jarvis=True)
    await _press(rig, posted, "2")
    await _press(rig, posted, "done")
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["green"]


async def test_g4_a_platform_that_cannot_redraw_gets_the_buttons_again(rig: Rig) -> None:
    rig.adapter.can_update_buttons = False
    task, posted = await _multi_question(rig)
    sent = len(rig.adapter.sent)
    await _press(rig, posted, "2")
    redrawn = await rig.adapter.wait_for_send(TIMEOUT, count=sent + 1)
    assert "✓ green" in redrawn.text
    assert _labels(redrawn)[1] == "✓ 2. green"
    await _press(rig, redrawn, "done")
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["green"]


def test_g4_question_buttons_and_the_done_callback() -> None:
    options = [{"label": "a"}, {"label": "b"}]
    single = question_buttons("qu-1", options, False)
    assert [b.data for b in single] == ["qst:qu-1:1", "qst:qu-1:2"]  # unchanged
    multi = question_buttons("qu-1", options, False, multi=True, picked=[2])
    assert [b.text for b in multi] == ["1. a", "✓ 2. b", "✅ 완료 / Done (1)"]
    assert parse_question_callback("qst:qu-1:done") == ("qu-1", "done")
    assert parse_question_callback("qst:qu-1:nope") is None


# -- G4: the platform adapters ------------------------------------------------------------


def _recorder(reply: dict[str, Any]) -> tuple[list[httpx.Request], httpx.AsyncClient]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=reply)

    return seen, httpx.AsyncClient(transport=httpx.MockTransport(handler))


BUTTONS = [Button("✓ 1. red", "qst:qu-1:1"), Button("✅ Done (1)", "qst:qu-1:done")]


async def test_g4_telegram_redraws_with_edit_message_reply_markup() -> None:
    seen, client = _recorder({"ok": True, "result": True})
    adapter = TelegramAdapter("123:ABC", client=client)
    press = InboundMessage(platform="telegram", channel_id="-100", user_id="42",
                           message_id="77", callback_data="qst:qu-1:1", callback_id="cbq-1")
    assert await adapter.update_buttons(press, BUTTONS, "✓ red")
    await adapter.stop()
    assert [r.url.path for r in seen] == [
        "/bot123:ABC/editMessageReplyMarkup", "/bot123:ABC/answerCallbackQuery",
    ]
    body = json.loads(seen[0].content)
    assert body == {"chat_id": "-100", "message_id": 77, "reply_markup": inline_keyboard(BUTTONS)}
    assert json.loads(seen[1].content) == {"callback_query_id": "cbq-1", "text": "✓ red"}


async def test_g4_discord_redraws_by_answering_the_interaction_with_update_message() -> None:
    seen, client = _recorder({})
    adapter = DiscordAdapter("bot-token", client=client)
    press = InboundMessage(platform="discord", channel_id="chan-1", user_id="42",
                           callback_data="qst:qu-1:1", callback_id="int-9:tok-9")
    assert await adapter.update_buttons(press, BUTTONS)
    await adapter.stop()
    [request] = seen
    assert request.url.path == "/api/v10/interactions/int-9/tok-9/callback"
    assert json.loads(request.content) == {"type": 7, "data": {"components": action_row(BUTTONS)}}


def _slack_press(response_url: str) -> dict[str, Any]:
    return {
        "type": "interactive",
        "envelope_id": "env-1",
        "payload": {
            "channel": {"id": "D1", "name": "directmessage"},
            "user": {"id": "U1"},
            "actions": [{"value": "qst:qu-1:1"}],
            "response_url": response_url,
            "message": {
                "ts": "1700.01",
                "text": "which one?",
                "blocks": [
                    {"type": "section", "text": {"type": "mrkdwn", "text": "which one?"}},
                    {"type": "actions", "elements": []},
                ],
            },
        },
    }


async def test_g4_slack_redraws_through_the_response_url_replacing_the_original() -> None:
    seen, client = _recorder({"ok": True})
    adapter = SlackAdapter("xoxb-1", client=client)
    envelope = _slack_press("https://hooks.slack.test/actions/r1")
    press = parse_envelope(envelope)
    assert press is not None and press.message_id == "1700.01"
    adapter.remember_press(envelope)
    assert await adapter.update_buttons(press, BUTTONS)
    await adapter.stop()
    [request] = seen
    assert str(request.url) == "https://hooks.slack.test/actions/r1"
    body = json.loads(request.content)
    assert body["replace_original"] is True and body["text"] == "which one?"
    assert body["blocks"][0]["text"]["text"] == "which one?"
    assert [e["value"] for e in body["blocks"][1]["elements"]] == [b.data for b in BUTTONS]
    # One redraw per press: the same press is not replayed.
    assert not await adapter.update_buttons(press, BUTTONS)


async def test_g4_slack_without_a_response_url_uses_chat_update() -> None:
    seen, client = _recorder({"ok": True})
    adapter = SlackAdapter("xoxb-1", client=client)
    envelope = _slack_press("")
    press = parse_envelope(envelope)
    assert press is not None
    adapter.remember_press(envelope)
    assert await adapter.update_buttons(press, BUTTONS)
    await adapter.stop()
    [request] = seen
    assert request.url.path == "/api/chat.update"
    body = json.loads(request.content)
    assert body["channel"] == "D1" and body["ts"] == "1700.01"
    assert body["blocks"][1]["type"] == "actions"


# -- G7: /jarvis setup, browser, login ------------------------------------------------


async def _says(rig: Rig, text: str, *, user: str = PERSON) -> str:
    before = len(rig.adapter.sent)
    await rig.adapter.push(text, channel_id=PERSON if user == PERSON else GROUP, user_id=user)
    return (await rig.adapter.wait_for_send(TIMEOUT, count=before + 1)).text


async def test_g7_jarvis_setup_browser_and_login_answer_the_bound_person(rig: Rig) -> None:
    await rig.jarvis_on()
    # M90 WP2: /jarvis setup runs setup again (tests/test_m90_onboarding.py covers it).
    setup = await _says(rig, "/jarvis setup")
    assert "Jarvis is running setup again" in setup or "nothing left to ask" in setup
    assert "logged-in sites are coming in a later update" in await _says(rig, "/jarvis browser")
    reply = await _says(rig, "/jarvis login example.com")
    assert reply.startswith("example.com:") and "coming in a later update" in reply
    assert "usage: /jarvis login <site>" in await _says(rig, "/jarvis login")
    help_text = await _says(rig, "/jarvis help")
    for name in ("/jarvis setup", "/jarvis browser", "/jarvis login <site>"):
        assert name in help_text
    jarvis = rig.core.jarvis.session()
    await _idle(jarvis)
    # Commands, not prompts: none of them reached Jarvis as a message.
    assert not any("/jarvis" in message_text(m) for m in jarvis.history.snapshot())


async def test_g7_the_new_subcommands_are_the_bound_person_only(rig: Rig) -> None:
    for line in ("/jarvis setup", "/jarvis browser", "/jarvis login example.com"):
        assert "only the person bound to this chat" in await _says(rig, line, user=MEMBER)


async def test_g7_the_menu_names_the_new_subcommands() -> None:
    from snowpea_core.gateway.chat import MENU_COMMANDS

    description = dict(MENU_COMMANDS)["jarvis"]
    assert "setup" in description and "browser" in description and "login" in description
    assert len(description) <= 100  # Discord's cap on a command description


# -- G8: terminal sessions have no chat path ----------------------------------------------

#: What a path from a terminal session to a chat would have to name.
CHAT_PATH_MARKERS = (
    r"\bgateway\b",
    r"\brouter\b",
    r"api\.telegram\.org",
    r"discord(app)?\.com/api",
    r"slack\.com/api",
    r"hooks\.slack",
    r"share_routine_notice",
    r"routine_notice",
    r"MessengerBridge",
    r"jarvis\.messenger",
)


def _chat_paths(folder: Path) -> list[str]:
    import re

    pattern = re.compile("|".join(CHAT_PATH_MARKERS))
    found = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for number, line in enumerate(text.splitlines(), start=1):
            if pattern.search(line):
                found.append(f"{path.relative_to(folder)}:{number}: {line.strip()}")
    return found


def test_g8_terminal_sessions_have_no_chat_path(tmp_path: Path) -> None:
    import snowpea_core.terminal as terminal

    folder = Path(terminal.__file__).parent
    assert _chat_paths(folder) == []
    # The check bites: a planted chat call is found.
    (tmp_path / "hooks.py").write_text(
        "async def done(core):\n    await core.gateway.deliver('telegram:1', 'done')\n",
        encoding="utf-8",
    )
    assert _chat_paths(tmp_path) == [
        "hooks.py:2: await core.gateway.deliver('telegram:1', 'done')"
    ]
