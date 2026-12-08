"""M90 P4 security review (Codex, 7ee1a057) §8, lane ``p4sec-budget``: budget and scheduling.

Each test names its finding.  The loop runs on the harness of ``test_m90_loop``
(a real daemon core, a hand-moved clock); a worker's model turn is a stand-in
that only emits its usage and ``turn.done``.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import test_m90_loop as base
from test_m90_loop import Harness

from snowpea_core.agent import loop as agent_loop
from snowpea_core.agent.loop import QueuedTurn
from snowpea_core.jarvis import agenda_sync, taint, tasks
from snowpea_core.jarvis import loop as loop_mod
from snowpea_core.jarvis import tools as jarvis_tools
from snowpea_core.jarvis.service import WAKE_REASON, JarvisService
from snowpea_core.session import events

harness = base.harness


def _stand_in(calls: list[str], tokens: int = 300) -> Any:
    async def run_turn(core: Any, session: Any, prompt: str, *, turn_id: str, **_: Any) -> None:
        calls.append(turn_id)
        await core.hub.emit_event(session.id, events.usage(tokens, 0))
        await core.hub.emit_event(session.id, events.turn_done(turn_id, "complete"))

    return run_turn


async def _jarvis_session(harness: Harness, *, busy: bool) -> Any:
    session = await harness.core.sessions.create(harness.tmp / "jarvis-home", mode="auto")
    harness.service._session_id = session.id
    if busy:
        session.turn_task = asyncio.get_running_loop().create_future()
    return session


def _report_text(title: str) -> str:
    return tasks.WAKE_HEAD + "\n" + jarvis_tools.fence(f"scheduled task {title} (j1)",
                                                       f"result of {title}")


# -- M: workers and the main session spend one budget ---------------------------------------------


async def test_workers_draw_on_jarvis_daily_allowance(
        harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    await harness.start()
    harness.core.settings.jarvis.budget.dailyTokens = 1000
    calls: list[str] = []
    monkeypatch.setattr(agent_loop, "run_turn", _stand_in(calls, 300))
    done = await tasks.run_worker(harness.core, job_id="j1", prompt="x",
                                  workdir=harness.tmp / "w1", tools=[])
    assert done.status == "ok" and done.tokens == 300
    assert harness.intake.budget.tokens_today() == 300  # settled on the daily allowance
    assert harness.loop.tokens_today() == 0  # not a sync worker: not the loop's share
    shared = await tasks.run_worker(harness.core, job_id="j2", prompt="x",
                                    workdir=harness.tmp / "w2", tools=[], share=True)
    assert shared.status == "ok"
    assert harness.intake.budget.tokens_today() == 600 and harness.loop.tokens_today() == 300
    # The main session spends the rest: the next worker is refused before it starts.
    harness.intake.budget.add_tokens(400)
    refused = await tasks.run_worker(harness.core, job_id="j3", prompt="x",
                                     workdir=harness.tmp / "w3", tools=[])
    assert refused.status == "error" and "allowance" in refused.text
    assert len(calls) == 2


async def test_a_sync_pauses_when_the_daily_allowance_is_spent(harness: Harness) -> None:
    await harness.start()
    harness.core.settings.jarvis.budget.dailyTokens = 1000
    harness.intake.budget.add_tokens(1000)  # the main session spent it all
    assert not harness.loop.share_spent()
    paused = agenda_sync._budget_paused(harness.service, "mail_sync", "Mail")
    assert paused is not None and "paused: budget" in paused[1]


# -- M: a racing review becomes an unaccounted notice ---------------------------------------------


async def test_a_review_is_its_own_turn_while_jarvis_is_busy(harness: Harness) -> None:
    await harness.start()
    session = await _jarvis_session(harness, busy=True)
    turn = loop_mod._LoopTurn(harness.loop, 1000)
    started = await JarvisService.deliver_wake(
        harness.service, "Jarvis loop review: the table", listener=turn, own=True)
    assert started is True and turn.turn_id
    assert [q.turn_id for q in session.queued_turns] == [turn.turn_id]
    assert session.pending_notices == []
    harness.core.hub.unsubscribe(turn)


async def test_the_loop_asks_for_its_own_turn(harness: Harness) -> None:
    await harness.start()
    asked: list[bool] = []
    original = harness.service.deliver_wake

    async def deliver(text: str, listener: Any = None, who: Any = None,
                      own: bool = False) -> bool:
        asked.append(own)
        return await original(text, listener=listener, who=who)

    harness.service.deliver_wake = deliver  # type: ignore[method-assign]
    worker = await harness.session("a")
    await harness.activity(worker)
    await harness.regular()
    assert asked == [True]


# -- M: automatic wakes pile up; the budget at dequeue --------------------------------------------


async def test_automatic_wakes_behind_a_running_turn_are_folded(harness: Harness) -> None:
    await harness.start()
    session = await _jarvis_session(harness, busy=True)
    texts = [_report_text(f"task {n}") for n in range(10)]
    assert taint.text_taints(texts[0])  # a worker report: it may not join the running turn
    for text in texts:
        assert await JarvisService.deliver_wake(harness.service, text) is True
    wakes = [q for q in session.queued_turns if q.reason == WAKE_REASON]
    assert len(wakes) == 1
    assert all(f"result of task {n}" in wakes[0].text for n in range(10))
    assert taint.tainted(session, wakes[0].turn_id)


async def test_a_queued_wake_is_dropped_once_the_budget_is_spent(harness: Harness) -> None:
    await harness.start()
    session = await _jarvis_session(harness, busy=True)
    await JarvisService.deliver_wake(harness.service, _report_text("late"))
    person = QueuedTurn(turn_id="p-1", text="the person's own", unattended=False, attachments=[])
    session.queued_turns.append(person)
    harness.core.settings.jarvis.budget.dailyTokens = 100
    harness.intake.budget.add_tokens(100)
    following = await agent_loop._next_queued(harness.core, session)
    assert following is person  # the wake was dropped; the person's turn runs


# -- M: a review's token cap stops only the review ------------------------------------------------


async def test_the_token_cap_stops_only_the_review_turn(harness: Harness) -> None:
    await harness.start()
    session = await _jarvis_session(harness, busy=True)
    person = QueuedTurn(turn_id="p-1", text="the person's own", unattended=False, attachments=[])
    session.queued_turns.append(person)
    session.current_turn = "rv-1"
    turn = loop_mod._LoopTurn(harness.loop, 10)
    turn.turn_id = "rv-1"
    harness.loop._turn = turn
    await harness.loop.interrupt_review()
    assert session.interrupt.is_set()
    assert [q.turn_id for q in session.queued_turns] == ["p-1"]
    # A review still waiting in the queue leaves it; the rest stays.
    session.interrupt.clear()
    session.current_turn = "other"
    session.queued_turns.append(QueuedTurn(turn_id="rv-1", text="review", unattended=True,
                                           attachments=[], reason=WAKE_REASON,
                                           initiator="system", origin="system"))
    await harness.loop.interrupt_review()
    assert not session.interrupt.is_set()
    assert [q.turn_id for q in session.queued_turns] == ["p-1"]


# -- L: report pagination reads a bounded part ----------------------------------------------------


async def test_reports_page_from_the_end_without_reading_the_whole_file(
        harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    path = harness.service.home / loop_mod.REPORTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"id": f"lr-{n}", "at": f"2026-12-08T00:{n // 60:02d}:{n % 60:02d}Z",
                         "importance": "low", "text": f"report {n}"}) for n in range(3000)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    real = Path.read_text

    def guarded(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == path:
            raise OSError("the whole log is not read for a page")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded)
    page = harness.loop.reports(None, 3)
    assert [r.id for r in page.reports] == ["lr-2999", "lr-2998", "lr-2997"]
    assert page.more is True


async def test_loop_logs_keep_a_bounded_size(
        harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop_mod, "LOG_MAX_BYTES", 20_000, raising=False)
    for n in range(2000):
        harness.loop._append(loop_mod.REPORTS_FILE, {"id": f"lr-{n}", "text": "x" * 40})
    path = harness.service.home / loop_mod.REPORTS_FILE
    assert path.stat().st_size <= 20_000
    last = path.read_text(encoding="utf-8").splitlines()[-1]
    assert json.loads(last)["id"] == "lr-1999"
    first = path.read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(first)  # whole lines only
