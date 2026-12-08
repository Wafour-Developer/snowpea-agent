"""M90 P1 fixes, messenger lane (cross-review H4, M11, M12, M13, L14).

Same rig as ``test_m90_messenger_gaps``: a real in-process daemon on a
throwaway home, the fake chat platform and a provider that echoes.  The bound
person is ``u1`` (Telegram private chat ``u1``); ``u2`` is another member of
group ``grp``; ``u9`` is a second bound person on another binding.
"""

from __future__ import annotations

import asyncio
from typing import Any

from test_m90_messenger_gaps import (  # noqa: F401 - fixtures are used by name
    GROUP,
    PERSON,
    TIMEOUT,
    Rig,
    _group_on_jarvis,
    _idle,
    _items,
    _job,
    _request_id,
    fake_chat,
    rig,
)

from snowpea_core.gateway.base import (
    QUESTION_DONE,
    parse_question_callback,
    parse_question_callback_at,
    question_buttons,
    question_callback,
)
from snowpea_core.gateway.discord import DiscordAdapter, action_row
from snowpea_core.gateway.fake import FakeAdapter, SentMessage
from snowpea_core.gateway.slack import SlackAdapter
from snowpea_core.gateway.telegram import TelegramAdapter
from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.scheduler.jobs import Job
from snowpea_core.server.protocol import QuestionItem, QuestionOption
from snowpea_core.session.history import message_text

OTHER_PERSON = "u9"


async def _second_binding(rig: Rig, platform: str, ref: str) -> tuple[Any, FakeAdapter]:  # noqa: F811
    binding = await rig.core.gateway.bind(
        platform,
        ref,
        {"new_session": {"workdir": str(rig.tmp), "mode": "auto"}},
        user_id=OTHER_PERSON,
    )
    return binding, FakeAdapter.instances[ref]


def _routine_lines(adapter: FakeAdapter) -> list[str]:
    return [m.text for m in adapter.sent if "[routine:" in m.text]


# -- H4: a routine notice reaches only its own audience -------------------------------


async def test_h4_routed_routine_output_reaches_only_the_binding_that_serves_its_channel(
    rig: Rig,  # noqa: F811
) -> None:
    _other, other_adapter = await _second_binding(rig, "telegram", "tg_other")
    await rig.jarvis_on()
    # The job's channel is served by the first binding (u1's): without Jarvis
    # the output would have gone there and nowhere else.
    await rig.core.scheduler.deliver(_job("Nightly report"), "payroll numbers")
    notice = await rig.wait_to(PERSON, "[routine: Nightly report]")
    assert "payroll numbers" in notice
    await asyncio.sleep(0.3)
    assert _routine_lines(other_adapter) == []  # never to another bound person


async def test_h4_notices_are_batched_per_recipient(rig: Rig) -> None:  # noqa: F811
    other, other_adapter = await _second_binding(rig, "discord", "dc_other")
    rig.core.gateway._remember_private_chat(other, "dm9")
    await rig.jarvis_on()
    rig.bridge.window_sec = 0.2
    await rig.core.scheduler.deliver(_job("For u1"), "first output")
    await rig.core.scheduler.deliver(
        Job(spec="every day at 9am", task="r", title="For u9", channel="discord:dm9"),
        "second output",
    )
    mine = await rig.wait_to(PERSON, "[routine: For u1]")
    assert "For u9" not in mine and "second output" not in mine
    for _ in range(int(TIMEOUT / 0.02)):
        if _routine_lines(other_adapter):
            break
        await asyncio.sleep(0.02)
    [theirs] = _routine_lines(other_adapter)
    assert "[routine: For u9]" in theirs and "For u1" not in theirs
    assert [m.channel_id for m in other_adapter.sent if "[routine:" in m.text] == ["dm9"]


async def test_h4_routed_missed_run_notice_keeps_the_share_active_filter(rig: Rig) -> None:  # noqa: F811
    other, other_adapter = await _second_binding(rig, "discord", "dc_other")
    rig.core.gateway._remember_private_chat(other, "dm9")
    rig.core.settings.gateway = {**rig.core.settings.gateway, "discord": {"shareActive": False}}
    await rig.jarvis_on()
    assert await rig.core.gateway.share_routine_notice("weekly report", "did not run") == 1
    await rig.wait_to(PERSON, "did not run")
    await asyncio.sleep(0.3)
    assert _routine_lines(other_adapter) == []  # u9 opted out of shared asks


# -- M11: a scheduler reminder is not a reply of the running turn ---------------------


class _Gated:
    """Echoes like ``_Echo`` but only once ``gate`` is set."""

    vendor = "fake"
    model = "fake-1"

    def __init__(self) -> None:
        self.gate = asyncio.Event()

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        await self.gate.wait()
        last = (message_text(messages[-1]).splitlines() or [""])[0]
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text=f"echo {last}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


async def test_m11_a_reminder_during_a_human_turn_is_not_relayed_to_the_routed_group(
    rig: Rig,  # noqa: F811
) -> None:
    jarvis = await _group_on_jarvis(rig)
    gated = _Gated()
    rig.core.providers.get = lambda _p, _m: gated
    in_group = len(rig.to(GROUP))
    await rig.adapter.push("slow one", channel_id=GROUP, user_id=PERSON)
    for _ in range(int(TIMEOUT / 0.02)):
        if jarvis.turn_task is not None and not jarvis.turn_task.done():
            break
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.1)  # turn.started reached the chat
    job = Job(spec="every day at 9am", task="r", title="pills", origin_session_id=jarvis.id)
    assert await rig.core.scheduler._deliver_to_session(job, "take the pills")
    await asyncio.sleep(0.3)
    assert not [t for t in rig.to(GROUP)[in_group:] if "take the pills" in t]
    gated.gate.set()
    await rig.wait_to(GROUP, "echo")
    await _idle(jarvis)
    assert not [t for t in rig.to(GROUP) if "take the pills" in t]


async def test_m11_a_routed_chat_relays_only_the_turns_it_started(rig: Rig) -> None:  # noqa: F811
    jarvis = await _group_on_jarvis(rig)
    in_group = len(rig.to(GROUP))
    in_dm = len(rig.to(PERSON))
    await rig.adapter.push("only in my dm", channel_id=PERSON, user_id=PERSON)
    for _ in range(int(TIMEOUT / 0.02)):
        if len(rig.to(PERSON)) > in_dm:
            break
        await asyncio.sleep(0.02)
    await _idle(jarvis)
    assert any(t.startswith("echo") for t in rig.to(PERSON)[in_dm:])
    await asyncio.sleep(0.2)
    assert rig.to(GROUP)[in_group:] == []  # the group did not start it


def test_m11_message_done_names_the_job_only_for_a_reminder() -> None:
    from snowpea_core.session import events

    _kind, plain = events.message_done("hi")
    assert "jobId" not in plain
    _kind, reminder = events.message_done("hi", job_id="job-1")
    assert reminder["jobId"] == "job-1"
    # Through the wire validation too: absent unless set (the old shape).
    assert "jobId" not in events.validate("message.done", plain)
    assert events.validate("message.done", reminder)["jobId"] == "job-1"


# -- M12: stale question buttons ------------------------------------------------------


def _two_items() -> list[QuestionItem]:
    return [
        QuestionItem(
            question=f"{name}?",
            header=name,
            options=[QuestionOption(label="yes"), QuestionOption(label="no")],
        )
        for name in ("first", "second")
    ]


def _with_buttons(rig: Rig, needle: str) -> SentMessage:  # noqa: F811
    [found] = [m for m in rig.adapter.sent if m.buttons and needle in m.text]
    return found


async def _dm_session(rig: Rig) -> Any:  # noqa: F811
    before = len(rig.adapter.sent)
    await rig.adapter.push("hello", channel_id=PERSON, user_id=PERSON)
    await rig.adapter.wait_for_send(TIMEOUT, count=before + 1)
    conn = rig.core.gateway.connection(rig.core.gateway.list()[0].id, PERSON)
    assert conn is not None
    session = rig.core.sessions.get(conn.session_id)
    await _idle(session)
    return session


async def test_m12_a_button_of_an_earlier_question_does_not_answer_the_next(rig: Rig) -> None:  # noqa: F811
    session = await _dm_session(rig)
    task = asyncio.ensure_future(rig.core.questions.ask(session, _two_items()))
    await rig.wait_to(PERSON, "first?")
    first = _with_buttons(rig, "first?")
    request_id = _request_id(first)
    stale = first.button_data()[1]  # "no" on the first question

    await rig.adapter.press(
        first.button_data()[0], channel_id=PERSON, user_id=PERSON, message_id=first.message_id
    )
    await rig.wait_to(PERSON, "second?")
    second = _with_buttons(rig, "second?")
    retired = first.buttons == []  # the answered question's buttons are gone
    sent = len(rig.adapter.sent)

    # The first question's button (its message still on screen) ...
    await rig.adapter.press(
        stale, channel_id=PERSON, user_id=PERSON, message_id=first.message_id
    )
    # ... a button drawn before buttons named their question ...
    await rig.adapter.press(
        question_callback(request_id, "2"),
        channel_id=PERSON, user_id=PERSON, message_id=second.message_id,
    )
    # ... and the right question's data on another message: all stale.
    await rig.adapter.press(
        question_callback(request_id, "2", 1),
        channel_id=PERSON, user_id=PERSON, message_id=first.message_id,
    )
    await asyncio.sleep(0.2)
    assert not task.done()
    assert len(rig.adapter.sent) == sent  # nothing redrawn or posted
    assert [b.text for b in second.buttons][:2] == ["1. yes", "2. no"]

    answer_no = second.button_data()[1]
    await rig.adapter.press(
        answer_no, channel_id=PERSON, user_id=PERSON, message_id=second.message_id
    )
    answers = await asyncio.wait_for(task, TIMEOUT)
    assert [a.selected for a in answers] == [["yes"], ["no"]]
    assert parse_question_callback_at(stale) == (request_id, "2", 0)
    assert parse_question_callback_at(answer_no) == (request_id, "2", 1)
    assert retired


async def test_m12_a_stale_toggle_does_not_redraw_the_next_multi_question(rig: Rig) -> None:  # noqa: F811
    session = await _dm_session(rig)
    items = [
        QuestionItem(question="colours?", header="c", multi=True,
                     options=[QuestionOption(label="red"), QuestionOption(label="blue")]),
        QuestionItem(question="sizes?", header="s", multi=True,
                     options=[QuestionOption(label="S"), QuestionOption(label="M")]),
    ]
    task = asyncio.ensure_future(rig.core.questions.ask(session, items))
    await rig.wait_to(PERSON, "colours?")
    first = _with_buttons(rig, "colours?")
    red, blue, done = first.button_data()[:3]
    assert parse_question_callback(done) == (_request_id(first), QUESTION_DONE)
    for data in (red, done):
        await rig.adapter.press(
            data, channel_id=PERSON, user_id=PERSON, message_id=first.message_id
        )
    await rig.wait_to(PERSON, "sizes?")
    second = _with_buttons(rig, "sizes?")
    updates = len(rig.adapter.button_updates)
    await rig.adapter.press(blue, channel_id=PERSON, user_id=PERSON, message_id=first.message_id)
    await asyncio.sleep(0.2)
    assert [b.text for b in second.buttons][:2] == ["1. S", "2. M"]  # nothing toggled
    # The old card is not redrawn with the second question's options either.
    assert not [b for b in first.buttons if b.text.endswith((". S", ". M"))]
    assert not [u for u in rig.adapter.button_updates[updates:] if u[1] == second.message_id]
    assert not task.done()
    small, _medium, finish = second.button_data()[:3]
    for data in (small, finish):
        await rig.adapter.press(
            data, channel_id=PERSON, user_id=PERSON, message_id=second.message_id
        )
    answers = await asyncio.wait_for(task, TIMEOUT)
    assert [a.selected for a in answers] == [["red"], ["S"]]  # "M" was never picked


# -- M13: a private question needs a verified DM, routed or not -----------------------


async def _group_session(rig: Rig) -> Any:  # noqa: F811
    before = len(rig.adapter.sent)
    await rig.adapter.push("hello", channel_id=GROUP, user_id=PERSON)
    await rig.adapter.wait_for_send(TIMEOUT, count=before + 1)
    conn = rig.core.gateway.connection(rig.core.gateway.list()[0].id, GROUP)
    assert conn is not None and not conn.routed
    session = rig.core.sessions.get(conn.session_id)
    await _idle(session)
    return session


async def test_m13_without_jarvis_a_private_question_is_never_asked_in_a_group(rig: Rig) -> None:  # noqa: F811
    session = await _group_session(rig)
    in_group = len(rig.to(GROUP))
    task = asyncio.ensure_future(
        rig.core.questions.ask(session, _items("yes", "no"), private=True)
    )
    await asyncio.sleep(0.4)
    assert not [t for t in rig.to(GROUP)[in_group:] if "which one?" in t]
    task.cancel()


async def test_m13_without_jarvis_a_shared_private_question_goes_to_the_dm(rig: Rig) -> None:  # noqa: F811
    session = await _group_session(rig)
    rig.core.sessions.active_id = session.id  # shared with the owner's chat
    in_group = len(rig.to(GROUP))
    task = asyncio.ensure_future(
        rig.core.questions.ask(session, _items("yes", "no"), private=True)
    )
    await rig.wait_to(PERSON, "which one?")
    await asyncio.sleep(0.2)
    assert not [t for t in rig.to(GROUP)[in_group:] if "which one?" in t]
    posted = [m for m in rig.adapter.sent if m.channel_id == PERSON and m.buttons][-1]
    await rig.adapter.press(
        posted.button_data()[1], channel_id=PERSON, user_id=PERSON, message_id=posted.message_id
    )
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["no"]


# -- L14: Done and Other always fit the platform's button cap -------------------------


def _many(count: int) -> list[dict[str, Any]]:
    return [{"label": f"o{n}"} for n in range(1, count + 1)]


def test_l14_done_and_other_survive_discords_25_button_cap() -> None:
    buttons = question_buttons("qu-1", _many(25), True, multi=True, question=0,
                               max_buttons=DiscordAdapter.max_buttons)
    assert len(buttons) == 25
    rows = action_row(buttons)
    ids = [c["custom_id"] for row in rows for c in row["components"]]
    assert ids[-2:] == ["qst:qu-1:done:0", "qst:qu-1:other:0"]
    assert ids[-3] == "qst:qu-1:23:0"


def test_l14_platform_caps() -> None:
    assert DiscordAdapter.max_buttons == 25
    assert SlackAdapter.max_buttons == 25  # one actions block takes 25 elements
    assert TelegramAdapter.max_buttons == 100
    assert len(question_buttons("qu-1", _many(5), True, max_buttons=25)) == 6  # unchanged


def test_l14_callback_data_stays_within_telegrams_64_bytes() -> None:
    data = question_callback("qu-0123456789ab", "other", 99)
    assert len(data.encode()) <= 64
    assert parse_question_callback(data) == ("qu-0123456789ab", "other")


async def test_l14_a_question_with_more_options_than_buttons_says_so(rig: Rig) -> None:  # noqa: F811
    rig.adapter.max_buttons = 25  # type: ignore[attr-defined]
    session = await _dm_session(rig)
    labels = [f"o{n}" for n in range(1, 26)]
    task = asyncio.ensure_future(
        rig.core.questions.ask(session, _items(*labels, multi=True))
    )
    await rig.wait_to(PERSON, "which one?")
    posted = _with_buttons(rig, "which one?")
    assert len(posted.buttons) == 25
    assert [b.text for b in posted.buttons][-2:] == ["✅ 완료 / Done", "✏️ 기타 / Other"]
    assert "1-23 of 25" in posted.text
    await rig.adapter.push("24,25", channel_id=PERSON, user_id=PERSON)
    [answer] = await asyncio.wait_for(task, TIMEOUT)
    assert answer.selected == ["o24", "o25"]
