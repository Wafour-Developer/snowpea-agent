"""A routine whose run died with the daemon recovers (field report 2026-12-08).

On a user's PC a daily routine's run was cut off by a core auto-update. The
job stayed ``state='running'`` with ``next_run`` on that occurrence, every
tick lost the occurrence's claim and logged "already ran; skipping" (460
times a day), and the next day's run never came.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from _support import make_daemon

from snowpea_core.scheduler.jobs import Job, utc_now
from snowpea_core.scheduler.scheduler import INTERRUPTED


def _daily(next_at: Any) -> Job:
    return Job(
        spec="every day at 09:00", kind="cron", cron="0 9 * * *", task="run the fraud report",
        next_run=next_at,
    )


async def _orphan(scheduler: Any, minutes_ago: int = 10) -> Job:
    """A daily job claimed and marked running, as a daemon killed mid-run leaves it."""
    scheduled = (utc_now() - timedelta(minutes=minutes_ago)).replace(microsecond=0)
    job = await scheduler.store.insert(_daily(scheduled))
    assert await scheduler.store.claim(job.id, scheduled, "s-dead")
    job.state = "running"
    await scheduler.store.update(job)
    return job


async def test_a_run_cut_off_by_a_restart_is_closed_and_the_next_run_still_happens(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    first = await make_daemon(home)
    try:
        job = await _orphan(first.core.scheduler)
        scheduled = job.next_run
    finally:
        await first.stop()

    second = await make_daemon(home)
    try:
        scheduler = second.core.scheduler
        fresh = await scheduler.store.get(job.id)
        assert fresh is not None
        assert fresh.state == "scheduled"
        assert fresh.next_run is not None and fresh.next_run > utc_now()
        assert fresh.last_status == "error"
        row = await scheduler.store.run(job.id, scheduled)
        assert row is not None and row["finished_at"] and row["status"] == "error"
        assert row["error"] == INTERRUPTED

        ran: list[str] = []

        async def execute(job: Job, context: Any = None) -> tuple[str, str, None]:
            ran.append(job.id)
            return "ok", "done", None

        scheduler._execute = execute  # type: ignore[method-assign]
        assert await scheduler.tick(fresh.next_run) == 1
        assert ran == [job.id]
        nxt = await scheduler.store.run(job.id, fresh.next_run)
        assert nxt is not None and nxt["status"] == "ok"
    finally:
        await second.stop()


async def test_a_tick_that_finds_an_orphaned_run_settles_it_instead_of_skipping_forever(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        scheduler = daemon.core.scheduler
        job = await _orphan(scheduler)
        caplog.set_level(logging.INFO, logger="snowpea.scheduler")
        for _ in range(3):
            await scheduler.tick()
        fresh = await scheduler.store.get(job.id)
        assert fresh is not None and fresh.next_run is not None and fresh.next_run > utc_now()
        assert fresh.state == "scheduled"
        assert "already ran; skipping" not in caplog.text
    finally:
        await daemon.stop()


async def test_a_lost_claim_is_logged_once_not_every_tick(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        scheduler = daemon.core.scheduler
        scheduled = (utc_now() - timedelta(minutes=5)).replace(microsecond=0)
        # Already moved on to tomorrow: the occurrence ran and finished.
        job = await scheduler.store.insert(_daily(scheduled + timedelta(days=1)))
        await scheduler.store.claim(job.id, scheduled)
        await scheduler.store.finish(job.id, scheduled, "ok")
        caplog.set_level(logging.INFO, logger="snowpea.scheduler")
        for _ in range(5):
            await scheduler._fire(job, scheduled)
        assert caplog.text.count("already ran; skipping") == 1
    finally:
        await daemon.stop()
