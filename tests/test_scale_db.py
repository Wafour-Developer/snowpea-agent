"""A large state.db and many session folders stay fast (scale audit 2026-12-08).

Field case: a 2.18 GB state.db with 3 M events and 1,444 sessions, one of them
409,875 events, and 1,497 folders under sessions/.  These tests pin what the
audit fixed, with query plans and statement counts rather than wall time:

- usage.summary and the scheduler's job_runs lookups use an index instead of
  scanning (partial indexes, built after the daemon listens);
- session.trajectory folds a long log a batch at a time on a worker thread;
- session.resume folds and reads the log a batch at a time, and with
  ``limit`` (capability resumeLimit) reads only as far back as it needs;
- deleting sessions finds each workspace folder by name, never by listing
  sessions/.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, make_daemon

from snowpea_core.scheduler.jobs import JobStore
from snowpea_core.server import protocol
from snowpea_core.session import trajectory
from snowpea_core.session.replay import coalesce_events
from snowpea_core.session.store import Store

pytestmark = pytest.mark.asyncio

TIMEOUT = 30.0


@pytest_asyncio.fixture
async def http() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


@pytest.fixture
def query_log(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, int, int]]]:
    """Every ``Store._query``: its SQL, the thread it ran on and how many rows it returned."""
    calls: list[tuple[str, int, int]] = []
    original = Store._query

    def counting(self: Store, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        rows = original(self, sql, params)
        calls.append((sql, threading.get_ident(), len(rows)))
        return rows

    monkeypatch.setattr(Store, "_query", counting)
    yield calls


def _plan(db: Path, sql: str, params: tuple[Any, ...] = ()) -> str:
    conn = sqlite3.connect(str(db))
    try:
        return " | ".join(str(r[3]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, params))
    finally:
        conn.close()


def _seed_long(home: Path, sid: str = "s-long", *, turns: int = 6, fragments: int = 30) -> None:
    """One closed chat session: per turn a prompt, runs of reasoning and text, a tool, done."""
    home.mkdir(parents=True, exist_ok=True)
    Store(home / "state.db").close()
    conn = sqlite3.connect(str(home / "state.db"))
    conn.execute(
        "INSERT INTO sessions (id, workdir, mode, created_at, closed_at, kind)"
        " VALUES (?,?,?,?,?,?)",
        (sid, str(home / "work"), "auto", "2026-11-03T10:00:00Z", "2026-11-03T11:00:00Z", "chat"),
    )
    seq = 0
    rows = []
    turn = 0

    def add(kind: str, payload: dict[str, Any], step: int | None = None) -> None:
        nonlocal seq
        seq += 1
        tid = f"t{turn}"
        rows.append((sid, seq, kind, json.dumps({"turnId": tid, **payload}),
                     f"2026-11-03T10:{turn:02d}:{seq % 60:02d}Z", tid, step))

    for turn in range(turns):  # noqa: B007 - read by add()
        add("turn.started", {"prompt": f"task {turn}"})
        add("message.user", {"text": f"task {turn}", "origin": {"kind": "human"}})
        for step in (1, 2):
            for i in range(fragments):
                add("message.reasoning", {"text": f"r{turn}.{step}.{i} ", "chars": i}, step)
            for i in range(fragments):
                add("message.delta", {"text": f"d{turn}.{step}.{i} "}, step)
            add("tool.call", {"callId": f"c{turn}.{step}", "name": "read", "args": {}}, step)
            add("tool.result", {"callId": f"c{turn}.{step}", "ok": True, "content": "x"}, step)
        add("message.done", {"text": "done"})
        add("usage", {"provider": "p", "model": "m", "inputTokens": 10, "outputTokens": 2})
        add("turn.done", {})
    conn.executemany(
        "INSERT INTO events (session_id, seq, kind, payload_json, ts, turn_id, step)"
        " VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# indexes
# ---------------------------------------------------------------------------

NEW_INDEXES = {"events_usage_ts", "job_runs_job_started", "job_runs_unfinished",
               "job_runs_waiting", "sessions_parent"}


def _index_names(db: Path) -> set[str]:
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        return {str(r[0]) for r in rows}
    finally:
        conn.close()


async def test_the_new_indexes_are_built_once_and_only_after_open_on_a_full_db(
    tmp_path: Path,
) -> None:
    db = tmp_path / "state.db"
    store = Store(db)
    JobStore(db).close()
    # job_runs did not exist when the store opened: built by ensure_indexes.
    built = await store.ensure_indexes()
    assert NEW_INDEXES <= _index_names(db)
    assert set(built) == {"job_runs_job_started", "job_runs_unfinished", "job_runs_waiting"}
    assert await store.ensure_indexes() == []
    store.close()

    # An old db with events in it: opening builds nothing, ensure_indexes does.
    conn = sqlite3.connect(str(db))
    for name in NEW_INDEXES:
        conn.execute(f"DROP INDEX {name}")
    conn.execute("INSERT INTO events (session_id, seq, kind, payload_json, ts)"
                 " VALUES ('s', 1, 'usage', '{}', 't')")
    conn.commit()
    conn.close()
    store = Store(db)
    try:
        assert not NEW_INDEXES & _index_names(db)
        assert set(await store.ensure_indexes()) == NEW_INDEXES
    finally:
        store.close()
    # An old core (its own schema script) still opens the db with them in it.
    conn = sqlite3.connect(str(db))
    from snowpea_core.session.store import SCHEMA

    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO events (session_id, seq, kind, payload_json, ts)"
                 " VALUES ('s', 2, 'usage', '{}', 'u')")
    conn.commit()
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()


async def test_usage_summary_reads_the_usage_index_not_the_whole_log(
    tmp_path: Path, query_log: list[tuple[str, int, int]]
) -> None:
    db = tmp_path / "state.db"
    store = Store(db)
    try:
        await store.usage_events("2026-11-01T00:00:00Z", "2026-12-01T00:00:00Z")
        await store.usage_events()
    finally:
        store.close()
    sqls = [sql for sql, _, _ in query_log if "kind = 'usage'" in sql]
    assert len(sqls) == 2
    with_range = _plan(db, sqls[0], ("a", "b"))
    whole = _plan(db, sqls[1])
    for plan in (with_range, whole):
        # A walk of the partial index (usage rows only), never of the table.
        assert "USING INDEX events_usage_ts" in plan, plan
        assert "SCAN e |" not in plan and not plan.endswith("SCAN e"), plan


async def test_job_runs_lookups_use_an_index(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    store = Store(db)
    JobStore(db).close()
    await store.ensure_indexes()
    store.close()
    cases = [
        ("SELECT * FROM job_runs WHERE finished_at IS NULL"
         " AND (status IS NULL OR status = 'running') ORDER BY scheduled_ts", ()),
        ("SELECT * FROM job_runs WHERE status = 'waiting_for_host' ORDER BY scheduled_ts", ()),
        ("SELECT * FROM job_runs WHERE job_id = ? ORDER BY started_at DESC, scheduled_ts DESC"
         " LIMIT ?", ("j", 5)),
    ]
    # The statements JobStore runs (unfinished_runs, waiting_runs, runs(limit)).
    for sql, params in cases:
        plan = _plan(db, sql, params)
        # A seek, or a walk of a partial index that holds only those runs.
        assert "USING INDEX job_runs_" in plan or "USING COVERING INDEX" in plan, plan
    # newest runs first without sorting all of a job's runs
    assert "TEMP B-TREE" not in _plan(db, cases[2][0].replace(", scheduled_ts DESC", ""), ("j", 5))


# ---------------------------------------------------------------------------
# session.trajectory
# ---------------------------------------------------------------------------


async def test_trajectory_folds_a_batch_at_a_time_off_the_event_loop(
    tmp_path: Path, http: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch,
    query_log: list[tuple[str, int, int]],
) -> None:
    home = tmp_path / "home"
    _seed_long(home)
    import snowpea_core.session.store as store_module

    monkeypatch.setattr(store_module, "EVENT_BATCH", 25)
    threads: list[int] = []
    original = trajectory.TrajectoryBuilder.apply

    def recording(self: trajectory.TrajectoryBuilder, event: dict[str, Any]) -> None:
        threads.append(threading.get_ident())
        original(self, event)

    monkeypatch.setattr(trajectory.TrajectoryBuilder, "apply", recording)
    daemon = await make_daemon(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        loop_thread = threading.get_ident()
        query_log.clear()
        result = await client.ok("session.trajectory", {"sessionId": "s-long"})
        assert result["rows"] and result["lastSeq"] > 0
        assert threads and loop_thread not in threads
        reads = [rows for sql, _, rows in query_log if "FROM events" in sql and "kind IN" in sql]
        # 6 turns x 8 trajectory events = 48 rows, 25 per statement.
        assert reads == [25, 23], reads
        # Incremental: the next read starts after the last seq.
        query_log.clear()
        again = await client.ok("session.trajectory", {"sessionId": "s-long"})
        assert again["rows"] == result["rows"]
        reads = [rows for sql, _, rows in query_log if "FROM events" in sql and "kind IN" in sql]
        assert reads == [0], reads
    finally:
        await daemon.stop()


# ---------------------------------------------------------------------------
# session.resume
# ---------------------------------------------------------------------------


async def test_replay_streams_the_same_events_as_the_whole_log_folded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, query_log: list[tuple[str, int, int]]
) -> None:
    home = tmp_path / "home"
    _seed_long(home)
    import snowpea_core.session.store as store_module

    monkeypatch.setattr(store_module, "EVENT_BATCH", 40)
    store = Store(home / "state.db")
    try:
        whole = await store.events_after("s-long", 0)
        for after in (0, 17, 200):
            for coalesce in (False, True):
                for open_turn in (None, "t5"):
                    raw = [e for e in whole if e["seq"] > after]
                    want = coalesce_events(raw, open_turn=open_turn) if coalesce else raw
                    query_log.clear()
                    got, more, first = store.replay_sync(
                        "s-long", after, coalesce=coalesce, open_turn=open_turn)
                    assert got == want
                    assert more is False
                    assert first == (raw[0]["seq"] if raw else None)
                    # never more than one batch of stored rows per statement
                    assert all(rows <= 40 for _, _, rows in query_log), query_log
    finally:
        store.close()


async def test_resume_with_limit_replays_the_newest_events_and_reads_only_those(
    tmp_path: Path, http: aiohttp.ClientSession, query_log: list[tuple[str, int, int]]
) -> None:
    home = tmp_path / "home"
    _seed_long(home, turns=40)
    store = Store(home / "state.db")
    whole = await store.events_after("s-long", 0)
    store.close()
    full = coalesce_events(whole)
    assert len(whole) == 40 * 129 and len(full) == 40 * 13
    daemon = await make_daemon(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        query_log.clear()
        tail = await client.ok(
            "session.resume", {"sessionId": "s-long", "afterSeq": 0, "coalesce": True, "limit": 30})
        assert [e["seq"] for e in tail["events"]] == [e["seq"] for e in full[-30:]]
        assert [e["payload"] for e in tail["events"]] == [e["payload"] for e in full[-30:]]
        assert tail["more"] is True
        # The first replayed event folds a run; firstSeq is where the run starts.
        first = tail["firstSeq"]
        assert first < tail["events"][0]["seq"] or tail["events"][0]["kind"] not in (
            "message.delta", "message.reasoning")
        # Read only a few turns of a 5,240-event log.
        read = sum(rows for sql, _, rows in query_log if "FROM events" in sql
                   and "ORDER BY seq DESC LIMIT" in sql)
        assert read < 1100, read  # 256 then 512 rows, not all 5,160
        # What was left out is exactly what session.events gives below firstSeq.
        older: list[dict[str, Any]] = []
        after = 0
        while True:
            page = await client.ok("session.events",
                                   {"sessionId": "s-long", "afterSeq": after, "limit": 5000})
            older += [e for e in page["events"] if e["seq"] < first]
            if not page["more"]:
                break
            after = page["events"][-1]["seq"]
        def bare(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [{k: v for k, v in e.items() if v is not None} for e in events]

        assert bare(coalesce_events(older) + tail["events"]) == bare(full)

        everything = await client.ok(
            "session.resume", {"sessionId": "s-long", "afterSeq": 0, "coalesce": True,
                               "limit": 100000})
        assert everything["more"] is False and len(everything["events"]) == len(full)
        plain = await client.ok("session.resume", {"sessionId": "s-long", "afterSeq": 0})
        assert plain["more"] is False and len(plain["events"]) == len(whole)
    finally:
        await daemon.stop()


async def test_resume_limit_is_advertised() -> None:
    assert "resumeLimit" in protocol.CAPABILITIES
    assert "limit" in protocol.SessionResumeParams.model_fields
    assert {"more", "firstSeq"} <= set(protocol.SessionResumeResult.model_fields)


# ---------------------------------------------------------------------------
# session folders
# ---------------------------------------------------------------------------


async def test_delete_finds_each_workspace_by_name_without_listing_sessions(
    tmp_path: Path, http: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    _seed_long(home, "s-gone", turns=1)
    _seed_extra = sqlite3.connect(str(home / "state.db"))
    _seed_extra.execute(
        "INSERT INTO sessions (id, workdir, mode, created_at, closed_at, kind)"
        " VALUES ('s-kept', '/w', 'auto', '2026-11-04T00:00:00Z', '2026-11-04T00:00:00Z', 'chat')")
    _seed_extra.commit()
    _seed_extra.close()
    root = home / "sessions"
    gone = root / "2026-11-03_s-gone"
    kept = root / "2026-11-04_s-kept"
    for folder in (gone, kept, *(root / f"2026-10-01_s-other{i}" for i in range(50))):
        (folder / "artifacts").mkdir(parents=True)
    (gone / "artifacts" / "page.txt").write_text("private", encoding="utf-8")
    listed: list[str] = []
    original_glob = Path.glob

    def watching(self: Path, pattern: str, *args: Any, **kwargs: Any) -> Any:
        if self == root:
            listed.append(pattern)
        return original_glob(self, pattern, *args, **kwargs)

    daemon = await make_daemon(home)
    monkeypatch.setattr(Path, "glob", watching)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        result = await client.ok("session.deleteSaved", {"sessionId": "s-gone"})
        assert result["deleted"] == 1
        assert not gone.exists()
        assert kept.is_dir()
        assert listed == [], listed
    finally:
        await daemon.stop()


async def test_bulk_delete_of_job_runs_finds_folders_by_name(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    store = Store(db)
    try:
        await store.insert_session("s-a", "/w", "auto", None, None, None, "2026-11-05T01:02:03Z")
        await store.insert_session("s-b", "/w", "auto", None, None, None, "2026-11-06T01:02:03Z")
        assert await store.created_times(["s-a", "s-b", "s-missing"]) == {
            "s-a": "2026-11-05T01:02:03Z", "s-b": "2026-11-06T01:02:03Z"}
        assert await store.created_times([]) == {}
    finally:
        store.close()


async def test_purge_runs_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from snowpea_core.server import session_handlers

    threads: list[int] = []

    def recording(core: Any, session_id: str, **kwargs: Any) -> None:
        threads.append(threading.get_ident())

    monkeypatch.setattr(session_handlers, "_purge_session_files", recording)
    await session_handlers.purge_sessions_files(object(), {"s-1": "2026-11-01T00:00:00Z"})  # type: ignore[arg-type]
    assert threads and threads[0] != threading.get_ident()
    await asyncio.sleep(0)
