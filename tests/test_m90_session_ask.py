"""M90 WP18 (§18.4): Jarvis asks project agents — ``session_ask``.

Every daemon runs on a throwaway home under ``tmp_path`` with a scripted
provider; nothing calls a real model.

* ``aside``: one tool-less call on the target's model over a snapshot of its
  prompt and history; the session's history, stored events, ``turn_origins``
  and ``current_turn`` are byte-identical before and after, also while busy.
* ``idle``/``queue``: a status turn with tools off (no tool offered, a tool call
  refused), never folded into a running turn, never started while one runs.
* Refusals: ``whenBusy: steer`` (L2), a paused session, a hidden project, the
  per-session and hourly limits, a member's turn, a spent loop share.
* External CLI sessions: no ``aside``; tmux and terminal sessions are read only.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from _support import make_shared_daemon as make_daemon

from snowpea_core.agent import loop as agent_loop
from snowpea_core.jarvis import session_ask as ask_mod
from snowpea_core.jarvis import tools as jarvis_tools
from snowpea_core.providers.base import ChatMessage, StreamEvent, ToolCall, Usage
from snowpea_core.session import events
from snowpea_core.session.history import message_text
from snowpea_core.tools.registry import ToolContext

QUESTION = "Are the tests green on the feature branch?"


def _settings(tmp_path: Path, **jarvis: Any) -> dict[str, Any]:
    # The intake's own "a turn finished" wakes are not what these tests drive.
    return {"jarvis": {"folder": str(tmp_path / "JarvisFolder"), "enabled": True,
                       "proactive": {"finished": False}, **jarvis}}


def _hide(project: Path) -> None:
    folder = project / ".snowpea"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(json.dumps({"jarvis": {"expose": False}}))


def _text_of(message: ChatMessage) -> str:
    return message_text(message)


class Scripted:
    """One provider for every session: worker turns, side questions, status turns."""

    vendor = "fake"
    model = "fake-1"

    def __init__(self) -> None:
        self.calls: list[tuple[list[ChatMessage], list[Any]]] = []
        self.gate: asyncio.Event | None = None
        self.worker_started = asyncio.Event()
        self.status_tool_call: dict[str, Any] | None = None

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        self.calls.append((list(messages), list(tools)))
        last = messages[-1]
        text = _text_of(last)
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=40, output_tokens=2))
        if ask_mod.ASIDE_PREFIX.strip()[:30] in text:
            yield StreamEvent(kind="text_delta", text="aside: tests are green, 3 left to fix")
        elif last.role == "tool":
            yield StreamEvent(kind="text_delta", text="status: answered without tools")
        elif ask_mod.STATUS_PREFIX.strip()[:30] in text:
            if self.status_tool_call is not None:
                call = self.status_tool_call
                self.status_tool_call = None
                yield StreamEvent(
                    kind="tool_call",
                    tool_call=ToolCall(id="call_status", name=call["name"],
                                       arguments=call["arguments"]),
                )
                yield StreamEvent(kind="done", stop_reason="tool_use")
                return
            yield StreamEvent(kind="text_delta", text="status: all good")
        elif "Jarvis" in text and "<untrusted" in text:
            yield StreamEvent(kind="text_delta", text="ok")
        else:
            self.worker_started.set()
            if self.gate is not None:
                await self.gate.wait()
            yield StreamEvent(kind="text_delta", text="worked on it")
        yield StreamEvent(kind="done", stop_reason="end_turn")


async def _daemon(tmp_path: Path, **jarvis: Any) -> tuple[Any, Scripted]:
    daemon = await make_daemon(tmp_path / "home", _settings(tmp_path, **jarvis))
    provider = Scripted()
    daemon.core.providers.get = lambda _p, _m: provider
    return daemon, provider


_TURNS = [0]


def _ctx(core: Any, *, origin: str = "system") -> ToolContext:
    jarvis = core.jarvis.session()
    assert jarvis is not None
    # Each call is its own turn: an answer read in one turn taints only that turn
    # (M90 WP23), and asking another session in the same turn would be refused.
    _TURNS[0] += 1
    turn = f"t-{origin}-{_TURNS[0]}"
    jarvis.current_turn = turn
    jarvis.turn_origins[turn] = origin
    return ToolContext(session=jarvis, core=core, backend=None)  # type: ignore[arg-type]


async def _ask(core: Any, args: dict[str, Any], *, origin: str = "system") -> Any:
    tool = core.jarvis.session().session_tools["session_ask"]
    return await tool.run(_ctx(core, origin=origin), args)


async def _wait(predicate: Any, timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached")


async def _idle(session: Any) -> None:
    await _wait(lambda: session.turn_task is None or session.turn_task.done(), 15)


class _Events:
    closed = False

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if method == "session.event":
            self.events.append(params)


def _access_lines(home: Path) -> list[dict[str, Any]]:
    path = home / "jarvis" / "ledger.jsonl"
    lines = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [line for line in lines if line.get("type") == "access"]


async def _state(core: Any, session: Any) -> str:
    """Everything a side question must leave alone, as one comparable string."""
    stored = await core.store.events_after(session.id, 0)
    return json.dumps(
        {
            "history": [repr(m) for m in session.history.snapshot()],
            "events": stored,
            "turn_origins": dict(session.turn_origins),
            "current_turn": session.current_turn,
            "queued": [q.turn_id for q in session.queued_turns],
            "no_tools": sorted(session.no_tools_turns),
        },
        sort_keys=True,
        default=str,
    )


def _work(core: Any, worker: Any, text: str) -> str:
    """A worker turn that is not the person's (so it does not pause Jarvis there)."""
    return agent_loop.start_turn(core, worker, text, origin="jarvis", surface="jarvis")


async def _worker(core: Any, project: Path, provider: Scripted) -> Any:
    worker = await core.sessions.create(project, mode="auto")
    _work(core, worker, "fix the failing tests")
    await _idle(worker)
    provider.calls.clear()
    return worker


# -- aside ----------------------------------------------------------------------------------


async def test_aside_writes_nothing_to_the_session_and_runs_without_tools(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        worker = await _worker(core, project, provider)
        await asyncio.sleep(0.2)  # let the store settle
        before = await _state(core, worker)
        result = await _ask(core, {"sessionId": worker.id, "question": QUESTION,
                                   "reason": "loop review"})
        assert result.ok, result.error
        await asyncio.sleep(0.2)
        assert await _state(core, worker) == before
        # One call, no tools, the session's own prompt and history plus the question.
        assert len(provider.calls) == 1
        messages, tools = provider.calls[0]
        assert tools == []
        assert messages[0].role == "system"
        assert any("fix the failing tests" in _text_of(m) for m in messages[1:-1])
        assert QUESTION in _text_of(messages[-1])
        assert "you cannot act" in _text_of(messages[-1])
        # The answer comes back fenced as untrusted.
        assert f'<untrusted source="agent:{worker.id}"' in result.output
        assert "tests are green" in result.output
        # A ledger access line, so the session's surfaces show "Jarvis asked: …".
        lines = [a for a in _access_lines(core.paths.home) if a["action"] == "ask"]
        assert lines and lines[-1]["sessionId"] == worker.id
        assert lines[-1]["summary"].startswith("Jarvis asked (aside):")
        # Charged to Jarvis's budget and the loop's share.
        assert core.jarvis.intake.budget.tokens_today() >= 42
        assert core.jarvis.loop.tokens_today() >= 42
    finally:
        await daemon.stop()


async def test_aside_while_the_agent_is_busy_does_not_disturb_it(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        worker = await _worker(core, project, provider)
        provider.gate = asyncio.Event()
        provider.worker_started.clear()
        _work(core, worker, "now refactor the parser")
        await asyncio.wait_for(provider.worker_started.wait(), 5)
        running = worker.current_turn
        assert running is not None
        before = await _state(core, worker)
        result = await _ask(core, {"sessionId": worker.id, "question": QUESTION})
        assert result.ok, result.error
        assert "tests are green" in result.output
        assert worker.current_turn == running
        assert await _state(core, worker) == before
        assert not worker.rpc_steers and not worker.queued_turns
        provider.gate.set()
        await _idle(worker)
    finally:
        if provider.gate is not None:
            provider.gate.set()
        await daemon.stop()


def test_aside_snapshot_fits_the_window(tmp_path: Path) -> None:
    """A long history is cut from the front to fit the target's window."""
    history = [ChatMessage(role="user" if i % 2 == 0 else "assistant", content="x" * 4000)
               for i in range(60)]
    session = SimpleNamespace(
        history=SimpleNamespace(snapshot=lambda: list(history)),
        context_window=8000,
    )
    core = SimpleNamespace(tools=None)
    import snowpea_core.agent.agent as agent_mod
    from snowpea_core.session import compaction

    original_prompt = agent_mod.build_system_prompt
    original_window = compaction.window_for
    agent_mod.build_system_prompt = lambda *_a, **_k: "system prompt"  # type: ignore[assignment]
    compaction.window_for = lambda *_a: 8000  # type: ignore[assignment]
    try:
        messages = ask_mod.aside_messages(core, session, QUESTION)
    finally:
        agent_mod.build_system_prompt = original_prompt  # type: ignore[assignment]
        compaction.window_for = original_window  # type: ignore[assignment]
    from snowpea_core.session.history import estimate_messages

    assert messages[0].role == "system" and QUESTION in _text_of(messages[-1])
    assert 1 < len(messages) < len(history) + 2
    assert estimate_messages(messages) <= 8000 - ask_mod.ASIDE_MAX_TOKENS
    assert len(history) == 60  # the session's own list untouched


# -- refusals -------------------------------------------------------------------------------


async def test_refusals_steer_pause_hidden_member_and_bad_mode(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    hidden = tmp_path / "secret"
    hidden.mkdir()
    _hide(hidden)
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        worker = await _worker(core, project, provider)
        steer = await _ask(core, {"sessionId": worker.id, "question": QUESTION,
                                  "askMode": "queue", "whenBusy": "steer"})
        assert not steer.ok and "never interrupted or steered" in steer.error
        bad = await _ask(core, {"sessionId": worker.id, "question": QUESTION, "askMode": "now"})
        assert not bad.ok and "askMode must be" in bad.error
        slash = await _ask(core, {"sessionId": worker.id, "question": "/mode auto"})
        assert not slash.ok and "plain text" in slash.error
        member = await _ask(core, {"sessionId": worker.id, "question": QUESTION},
                            origin="member")
        assert not member.ok and "someone other than the person" in member.error
        secret = await core.sessions.create(hidden, mode="auto")
        hide = await _ask(core, {"sessionId": secret.id, "question": QUESTION})
        assert not hide.ok and "no session" in hide.error
        own = await _ask(core, {"sessionId": core.jarvis.session_id, "question": QUESTION})
        assert not own.ok
        # The person works in it: theirs.
        await core.hub.emit_event(worker.id, events.message_user("mine", origin={"kind": "human"}))
        held = await _ask(core, {"sessionId": worker.id, "question": QUESTION})
        assert not held.ok and "working in that session" in held.error
        # Nothing reached a model and nothing was ledgered as an ask.
        assert provider.calls == []
        assert not [a for a in _access_lines(core.paths.home) if a["action"] == "ask"]
    finally:
        await daemon.stop()


async def test_limits_per_session_per_hour_and_loop_share(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path, loop={"asksPerHour": 2})
    try:
        core = daemon.core
        first = await _worker(core, project, provider)
        second = await _worker(core, project, provider)
        third = await _worker(core, project, provider)
        assert (await _ask(core, {"sessionId": first.id, "question": QUESTION})).ok
        again = await _ask(core, {"sessionId": first.id, "question": QUESTION})
        assert not again.ok and "less than 30 min ago" in again.error
        assert (await _ask(core, {"sessionId": second.id, "question": QUESTION})).ok
        over = await _ask(core, {"sessionId": third.id, "question": QUESTION})
        assert not over.ok and "in the last hour" in over.error
        # 31 minutes later the first session may be asked again; the hour still binds.
        core.jarvis.clock.monotonic = (lambda base=core.jarvis.clock.monotonic: base() + 31 * 60)
        still = await _ask(core, {"sessionId": first.id, "question": QUESTION})
        assert not still.ok and "in the last hour" in still.error
        core.jarvis.clock.monotonic = (lambda base=core.jarvis.clock.monotonic: base() + 3600)
        # The loop's share spent: no ask, aside included.
        core.settings.jarvis.budget.dailyTokens = 100
        core.jarvis.loop._add_tokens(100)
        spent = await _ask(core, {"sessionId": third.id, "question": QUESTION})
        assert not spent.ok and "share" in spent.error
    finally:
        await daemon.stop()


# -- status turns -----------------------------------------------------------------------------


async def test_idle_status_turn_runs_with_tools_off(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        worker = await _worker(core, project, provider)
        seen = _Events()
        core.hub.subscribe(seen, worker.id)
        # The model tries a tool anyway: refused, nothing written.
        target = project / "made-by-status-turn.txt"
        provider.status_tool_call = {
            "name": "write_file", "arguments": {"path": str(target), "content": "x"},
        }
        result = await _ask(core, {"sessionId": worker.id, "question": QUESTION, "askMode": "idle"})
        assert result.ok, result.error
        assert f'<untrusted source="agent:{worker.id}"' in result.output
        assert "answered without tools" in result.output
        assert not target.exists()
        # Every model call of the status turn was offered no tools.
        status_calls = [tools for messages, tools in provider.calls
                        if any(ask_mod.STATUS_PREFIX[:30] in _text_of(m) for m in messages[-3:])]
        assert status_calls and all(tools == [] for tools in status_calls)
        started = [e for e in seen.events if e["kind"] == "turn.started"]
        assert started and started[-1]["payload"]["noTools"] is True
        failed = [e for e in seen.events if e["kind"] == "tool.result"]
        assert failed and failed[-1]["payload"]["ok"] is False
        assert "tools are off" in json.dumps(failed[-1]["payload"])
        user = [e for e in seen.events if e["kind"] == "message.user"]
        assert user and user[-1]["payload"]["origin"]["kind"] == "jarvis"
        assert not worker.no_tools_turns  # dropped when the turn ended
        # Ordinary turns afterwards have their tools again.
        assert core.tools.specs(worker)
    finally:
        await daemon.stop()


async def test_queue_waits_behind_the_running_turn_and_is_never_folded_in(
    tmp_path: Path,
) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        core.settings.agent.busy = "steer"  # follow-ups would fold in: not this one
        worker = await _worker(core, project, provider)
        seen = _Events()
        core.hub.subscribe(seen, worker.id)
        provider.gate = asyncio.Event()
        provider.worker_started.clear()
        _work(core, worker, "long job")
        await asyncio.wait_for(provider.worker_started.wait(), 5)
        running = worker.current_turn
        result = await _ask(core, {"sessionId": worker.id, "question": QUESTION,
                                   "askMode": "queue"})
        assert result.ok, result.error
        assert "queued" in result.output
        queued_id = result.meta["turnId"]
        assert [q.turn_id for q in worker.queued_turns] == [queued_id]
        assert worker.current_turn == running
        provider.gate.set()
        await _wait(lambda: not worker.queued_turns and (
            worker.turn_task is None or worker.turn_task.done()), 15)
        started = [e for e in seen.events if e["kind"] == "turn.started"]
        assert [e["turnId"] for e in started] == [running, queued_id]
        assert started[-1]["payload"]["noTools"] is True
        assert started[0]["payload"].get("noTools") is None
        # The running turn never saw the status question.
        steered = [e for e in seen.events if e["kind"] == "message.user"
                   and e["payload"].get("steered")]
        assert not steered
    finally:
        if provider.gate is not None:
            provider.gate.set()
        await daemon.stop()


async def test_idle_on_a_busy_session_waits_for_idle(tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ask_mod, "IDLE_POLL_SEC", 0.05)
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        worker = await _worker(core, project, provider)
        seen = _Events()
        core.hub.subscribe(seen, worker.id)
        provider.gate = asyncio.Event()
        provider.worker_started.clear()
        _work(core, worker, "long job")
        await asyncio.wait_for(provider.worker_started.wait(), 5)
        result = await _ask(core, {"sessionId": worker.id, "question": QUESTION, "askMode": "idle"})
        assert result.ok and result.meta.get("waiting"), result
        await asyncio.sleep(0.3)
        # Nothing queued, nothing steered while it runs.
        assert not worker.queued_turns and not worker.rpc_steers
        assert len([e for e in seen.events if e["kind"] == "turn.started"]) == 1
        provider.gate.set()
        await _wait(lambda: len([e for e in seen.events if e["kind"] == "turn.started"]) == 2)
        await _idle(worker)
        started = [e for e in seen.events if e["kind"] == "turn.started"]
        assert started[-1]["payload"]["noTools"] is True
        # A second ask meanwhile is over the per-session limit anyway.
        again = await _ask(core, {"sessionId": worker.id, "question": QUESTION})
        assert not again.ok
    finally:
        if provider.gate is not None:
            provider.gate.set()
        await daemon.stop()


async def test_a_question_inside_a_status_turn_goes_to_the_person(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        worker = await _worker(core, project, provider)
        request = {"requestId": "q1", "sessionId": worker.id,
                   "questions": [{"question": "How do I run the tests?", "options": []}]}
        worker.current_turn = "t-status"
        worker.no_tools_turns.add("t-status")
        assert core.jarvis.route_question(request, worker) == "person"
        assert core.tools.active(worker) == []
        worker.no_tools_turns.discard("t-status")
        worker.current_turn = None
        assert core.tools.active(worker)  # tools back once the status turn is not running
    finally:
        await daemon.stop()


async def test_a_status_turn_ending_never_wakes_jarvis(tmp_path: Path) -> None:
    """In a fully delegated session a finished turn wakes Jarvis; a status turn does not."""
    from _support import delegate_everything

    project = tmp_path / "proj"
    project.mkdir()
    daemon, provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        delegate_everything(core)
        worker = await _worker(core, project, provider)
        intake = core.jarvis.intake
        intake._routed.clear()
        await core.hub.emit_event(worker.id, events.turn_started("t-status", no_tools=True))
        await core.hub.emit_event(worker.id, events.turn_done("t-status", "complete"))
        assert not [item for item in intake._routed if item.session_id == worker.id]
        await core.hub.emit_event(worker.id, events.turn_started("t-work"))
        await core.hub.emit_event(worker.id, events.turn_done("t-work", "complete"))
        assert [item for item in intake._routed if item.session_id == worker.id]
    finally:
        await daemon.stop()


# -- external CLI sessions ------------------------------------------------------------------


async def test_external_sessions_have_no_aside_and_tmux_is_read_only(tmp_path: Path) -> None:
    daemon, _provider = await _daemon(tmp_path)
    try:
        core = daemon.core
        service = core.jarvis
        ctx = _ctx(core, origin="human")
        found = SimpleNamespace(session_id="ext:claude:abc", project=str(tmp_path))
        with pytest.raises(jarvis_tools.Refused, match="no side question"):
            await ask_mod._external_ask(ctx, service, found, QUESTION, "aside", 60.0)
        for host in ("tmux", "terminal"):
            with pytest.raises(jarvis_tools.Refused, match="read only"):
                ask_mod._external_checks(service, ctx, found, {"host": host})
        with pytest.raises(jarvis_tools.Refused, match="unrestricted"):
            ask_mod._external_checks(
                service, ctx, found, {"host": "snowpea", "mode": "unrestricted"}
            )
        # Only where external_send is allowed: not in a woken turn without delegation.
        woken = _ctx(core, origin="system")
        with pytest.raises(jarvis_tools.Refused, match="person's own request"):
            ask_mod._external_checks(service, woken, found, {"host": "snowpea"})
    finally:
        await daemon.stop()


async def test_external_send_never_steers_a_status_question() -> None:
    """``ExternalManager.send(steer=False)``: a running turn answers session_busy."""
    from snowpea_core.external.manager import ExternalError, ExternalManager
    from snowpea_core.server import errors

    steered: list[str] = []

    class Channel:
        alive = True
        can_steer = True

    record = SimpleNamespace(
        cli="claude", lock=asyncio.Lock(), channel=Channel(), mode="readonly",
        turn_id="xt-running", adapter=SimpleNamespace(capabilities=SimpleNamespace(steer=True)),
    )
    manager = ExternalManager.__new__(ExternalManager)
    manager._row_of = lambda *_a: None  # type: ignore[method-assign]

    async def steer(*_a: Any, **_k: Any) -> dict[str, str]:
        steered.append("yes")
        return {"turnId": "xt-running"}

    manager._steer = steer  # type: ignore[method-assign]
    manager._subscribe = lambda *_a: None  # type: ignore[method-assign]
    with pytest.raises(ExternalError) as caught:
        await manager._send(record, None, "status?", conn=None, origin=None,  # type: ignore[arg-type]
                            steer=False)
    assert caught.value.code == errors.SESSION_BUSY and not steered
    await manager._send(record, None, "steer me", conn=None, origin=None)  # type: ignore[arg-type]
    assert steered == ["yes"]
