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
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest_asyncio
from _support import env_vars
from _support import make_shared_daemon as make_daemon

from snowpea_core.gateway.base import parse_question_callback, question_callback
from snowpea_core.gateway.fake import FakeAdapter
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
