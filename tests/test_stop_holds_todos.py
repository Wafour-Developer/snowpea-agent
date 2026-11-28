"""Stop holds open to-dos until the person resumes (CORE stop-holds-todos)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from _support import Recorder, make_daemon

from snowpea_core.agent import loop as agent_loop
from snowpea_core.agent import todo_hold, verify_gate
from snowpea_core.agent import turn_stopping as ts
from snowpea_core.providers.base import ChatMessage, StreamEvent, ToolCall, Usage
from snowpea_core.session.session import Session
from snowpea_core.tools.registry import ToolResult


def _core(verify: str = "auto") -> SimpleNamespace:
    return SimpleNamespace(settings=SimpleNamespace(agent=SimpleNamespace(verifyOnStop=verify)))


def _session(tmp_path: Path, **kwargs: Any) -> Session:
    session = Session(id="s-hold", workdir=tmp_path, **kwargs)
    verify_gate.begin_turn(session)
    return session


def _todos(session: Session, *contents: str) -> None:
    session.todos = [
        {"id": str(i), "content": c, "status": "pending"} for i, c in enumerate(contents, start=1)
    ]


async def _stop(
    core: Any, session: Session, text: str = "네, 말씀해 주세요.", **kw: Any
) -> ts.StopDecision | None:
    return await ts.default_chain().run(core, session, ts.StopContext(text, **kw))


# ---------------------------------------------------------------------------
# resume phrase helper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["계속", "계속해", "이어서", "이어서 해", "재개", "continue", "go on", "resume", "keep going"],
)
def test_resume_phrases_match_whole_short_messages(text: str) -> None:
    assert todo_hold.resume_requested(text)


@pytest.mark.parametrize(
    "text",
    [
        "다른 일을 줄게.",
        "계속해서 파일을 만들어",
        "Please resume when you have time tomorrow.",
        "",
    ],
)
def test_resume_phrases_reject_long_or_unrelated_text(text: str) -> None:
    assert not todo_hold.resume_requested(text)


# ---------------------------------------------------------------------------
# unit-level stop chain
# ---------------------------------------------------------------------------


async def test_hold_after_interrupt_blocks_open_todo_nudge(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _todos(session, "a", "b", "c", "d", "e", "f")
    session.todos_held_since = "t-stopped"
    session.last_turn_reason = "interrupted"
    assert await _stop(_core(), session) is None


async def test_reply_only_after_interrupt_without_hold_flag_still_blocks(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _todos(session, "build feature")
    session.last_turn_reason = "interrupted"
    assert verify_gate.nudge(_core(), session) is None


async def test_resume_message_allows_open_todo_reminder_again(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _todos(session, "build feature")
    session.todos_held_since = "t-stopped"
    session.last_turn_reason = "interrupted"
    session.todos_resume_granted = True
    reminder = verify_gate.nudge(_core(), session)
    assert reminder and "build feature" in reminder


async def test_no_interrupt_means_open_todos_reminder_fires(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _todos(session, "add missions")
    session.last_turn_reason = "complete"
    reminder = verify_gate.nudge(_core(), session)
    assert reminder and "add missions" in reminder


async def test_tools_on_a_new_task_do_not_unblock_old_list_alone(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _todos(session, "old work")
    session.todos_held_since = "t-old"
    verify_gate.observe(session, "read_file", {"path": "x.txt"}, ToolResult(ok=True))
    assert await _stop(_core(), session, "새 작업을 시작했습니다.") is None


# ---------------------------------------------------------------------------
# finish_turn marks hold
# ---------------------------------------------------------------------------


async def test_interrupt_with_open_todos_sets_hold(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        core = daemon.core
        session = await core.sessions.create(tmp_path / "w", mode="auto")
        (session.workdir).mkdir(parents=True, exist_ok=True)
        _todos(session, "one", "two")
        await agent_loop.finish_turn(core, session, "t-stop", "interrupted")
        assert session.todos_held_since == "t-stop"
        row = await core.store.session(session.id)
        assert row and row.get("todos_held_since") == "t-stop"
    finally:
        await daemon.stop()


async def test_held_state_survives_session_reopen(tmp_path: Path) -> None:
    home = tmp_path / "home"
    daemon = await make_daemon(home)
    try:
        core = daemon.core
        session = await core.sessions.create(tmp_path / "w", mode="auto")
        session.todos = [{"id": "1", "content": "stay open", "status": "pending"}]
        session.todos_held_since = "t-held"
        await todo_hold.persist_held(core, session)
        session_id = session.id
    finally:
        await daemon.stop()

    daemon2 = await make_daemon(home)
    try:
        restored = await daemon2.core.sessions.restore(session_id)
        assert restored is not None
        assert restored.todos_held_since == "t-held"
        restored.todos = [{"id": "1", "content": "stay open", "status": "pending"}]
        verify_gate.begin_turn(restored)
        restored.last_turn_reason = "interrupted"
        assert verify_gate.nudge(_core(), restored) is None
    finally:
        await daemon2.stop()


# ---------------------------------------------------------------------------
# end-to-end: two turns through the loop
# ---------------------------------------------------------------------------


class _Scripted:
    vendor = "fake"

    def __init__(self, answers: list[str | ToolCall]) -> None:
        self.answers = answers
        self.n = 0

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        answer = self.answers[min(self.n, len(self.answers) - 1)]
        self.n += 1
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=10, output_tokens=3))
        if isinstance(answer, ToolCall):
            yield StreamEvent(kind="tool_call", tool_call=answer)
            yield StreamEvent(kind="done", stop_reason="tool_use")
            return
        yield StreamEvent(kind="text_delta", text=answer)
        yield StreamEvent(kind="done", stop_reason="end_turn")


async def test_interrupt_then_chat_turn_emits_no_hook_continue(tmp_path: Path) -> None:
    workdir = tmp_path / "w"
    workdir.mkdir()
    (workdir / "a.txt").write_text("x")
    daemon = await make_daemon(tmp_path / "home")
    try:
        core = daemon.core
        provider = _Scripted(["네, 말씀해 주세요."])
        core.providers.get = lambda _p, _m: provider
        session = await core.sessions.create(workdir, mode="auto")
        session.todos = [
            {"id": str(i), "content": f"item {i}", "status": "pending"}
            for i in range(6)
        ]
        verify_gate.observe(session, "read_file", {"path": "a.txt"}, ToolResult(ok=True))
        await agent_loop.finish_turn(core, session, "t-stopped", "interrupted")
        assert session.todos_held_since == "t-stopped"

        recorder = Recorder()
        core.hub.subscribe(recorder, session.id)
        agent_loop.start_turn(core, session, "다른 일을 줄게.")
        await asyncio.wait_for(session.turn_task, timeout=60)
        continues = recorder.of_kind("hook.continue")
        assert not any(
            "task list" in str(e["payload"].get("reason", "")).lower()
            or "open item" in str(e["payload"].get("reason", "")).lower()
            for e in continues
        )
    finally:
        await daemon.stop()


async def test_interrupt_then_resume_allows_todo_reminder(tmp_path: Path) -> None:
    workdir = tmp_path / "w"
    workdir.mkdir()
    daemon = await make_daemon(tmp_path / "home")
    try:
        core = daemon.core
        provider = _Scripted(["네, 이어갑니다."])
        core.providers.get = lambda _p, _m: provider
        session = await core.sessions.create(workdir, mode="auto")
        _todos(session, "finish the feature", "run tests")
        verify_gate.observe(session, "read_file", {"path": "a.txt"}, ToolResult(ok=True))
        await agent_loop.finish_turn(core, session, "t-stopped", "interrupted")

        recorder = Recorder()
        core.hub.subscribe(recorder, session.id)
        agent_loop.start_turn(core, session, "계속해")
        await asyncio.wait_for(session.turn_task, timeout=60)
        continues = recorder.of_kind("hook.continue")
        assert any(
            "open item" in str(e["payload"].get("reason", "")).lower()
            or e["payload"].get("kind") == "verify_gate"
            for e in continues
        )
    finally:
        await daemon.stop()


async def test_unrelated_task_with_tools_does_not_continue_old_todos(tmp_path: Path) -> None:
    workdir = tmp_path / "w"
    workdir.mkdir()
    daemon = await make_daemon(tmp_path / "home")
    try:
        core = daemon.core
        read = ToolCall(id="c1", name="read_file", arguments={"path": "a.txt"})
        provider = _Scripted([read, "new task started"])
        core.providers.get = lambda _p, _m: provider
        session = await core.sessions.create(workdir, mode="auto")
        _todos(session, "old work only")
        await agent_loop.finish_turn(core, session, "t-stopped", "interrupted")

        recorder = Recorder()
        core.hub.subscribe(recorder, session.id)
        agent_loop.start_turn(core, session, "대신 이걸 해줘")
        await asyncio.wait_for(session.turn_task, timeout=60)
        continues = recorder.of_kind("hook.continue")
        assert not any("old work" in str(e["payload"].get("reason", "")) for e in continues)
    finally:
        await daemon.stop()