"""state.db growth control (scale audit 2026-12-08): opt-in, dry-run first, nothing visible lost.

- fragment retention folds each run of streaming fragments of an old finished
  turn into the one event a coalesced replay shows for it;
- subagent compaction does that for old closed subagent sessions and drops
  their provider history (not a legacy one's only typed prompt);
- VACUUM gives free pages back, only with room for its copy and never under a
  running turn;
- all of it is off by default and a local person's.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, make_daemon

from snowpea_core.config.settings import Settings
from snowpea_core.session import growth, trajectory
from snowpea_core.session.store import Store

pytestmark = pytest.mark.asyncio

TIMEOUT = 30.0
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def http() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


def _session(conn: sqlite3.Connection, sid: str, *, kind: str = "chat", closed: str | None,
             created: str = "2026-10-01T00:00:00Z", parent: str | None = None) -> None:
    conn.execute(
        "INSERT INTO sessions (id, workdir, mode, created_at, closed_at, kind, parent_session_id)"
        " VALUES (?,?,?,?,?,?,?)", (sid, "/w", "auto", created, closed, kind, parent))


def _turns(conn: sqlite3.Connection, sid: str, days: list[str | None], *, start: int = 0,
           user: bool = True, fragments: int = 6) -> int:
    """One turn per entry of ``days`` (its date; ``None``: still open), seq from ``start``."""
    seq = start
    for n, day in enumerate(days):
        tid = f"t{n}"
        ts = f"{day or '2026-12-08'}T10:00:{n % 60:02d}Z"

        def add(kind: str, payload: dict[str, Any], step: int | None = None,
                tid: str = tid, ts: str = ts) -> None:
            nonlocal seq
            seq += 1
            conn.execute(
                "INSERT INTO events (session_id, seq, kind, payload_json, ts, turn_id, step)"
                " VALUES (?,?,?,?,?,?,?)",
                (sid, seq, kind, json.dumps({"turnId": tid, **payload}), ts, tid, step))

        add("turn.started", {"prompt": f"p{n}"})
        if user:
            add("message.user", {"text": f"typed {n}", "origin": {"kind": "human"}})
        for step in (1, 2):
            for i in range(fragments):
                add("message.reasoning", {"text": f"r{n}{step}{i}.", "chars": i + 1}, step)
            for i in range(fragments):
                add("message.delta", {"text": f"d{n}{step}{i}."}, step)
            add("tool.call", {"callId": f"c{n}{step}", "name": "read", "args": {}}, step)
            add("tool.result", {"callId": f"c{n}{step}", "ok": True}, step)
            # a lone fragment between tool rows: nothing to fold
            add("message.delta", {"text": "lone."}, step)
        add("message.done", {"text": "done"})
        if day is not None:
            add("turn.done", {})
    return seq


def _views(store: Store, sid: str) -> dict[str, Any]:
    """Everything a person sees of a session: the coalesced replay, the trajectory,
    the joined text per (turn, step, kind) of a plain replay, and its list digest."""
    coalesced, _, _ = store.replay_sync(sid, 0, coalesce=True)
    plain, _, _ = store.replay_sync(sid, 0)
    joined: dict[tuple[Any, ...], str] = {}
    for event in plain:
        if event["kind"] in growth.FRAGMENTS:
            key = (event.get("turnId"), event.get("step"), event["kind"])
            joined[key] = joined.get(key, "") + str(event["payload"].get("text") or "")
    builder = trajectory.TrajectoryBuilder()
    store.fold_events_sync(sid, 0, builder.apply_all, kinds=trajectory.KINDS)
    digest = store._session_digests([sid], lambda content: None)[sid]  # noqa: SLF001
    return {
        "coalesced": coalesced,
        "joined": joined,
        "trajectory": [row.wire() for row in builder.rows],
        "digest": {k: v for k, v in digest.items() if k not in ("seq", "ts")},
        "last_seq": digest["seq"],
    }


def _count(db: Path, sql: str, params: tuple[Any, ...] = ()) -> int:
    conn = sqlite3.connect(str(db))
    try:
        return int(conn.execute(sql, params).fetchone()[0])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# fragment retention
# ---------------------------------------------------------------------------


async def test_fragment_retention_folds_old_turns_and_nothing_visible_changes(
    tmp_path: Path,
) -> None:
    db = tmp_path / "state.db"
    Store(db).close()
    conn = sqlite3.connect(str(db))
    _session(conn, "s-1", closed="2026-11-01T00:00:00Z")
    # two turns finished in October, one last week, one still open
    _turns(conn, "s-1", ["2026-10-02", "2026-10-03", "2026-12-01", None])
    conn.commit()
    conn.close()
    store = Store(db)
    try:
        before = _views(store, "s-1")
        events_before = _count(db, "SELECT COUNT(*) FROM events")
        dry = growth.compact_sync(store, fragment_days=30, dry_run=True, now=NOW)
        assert dry.dryRun and dry.sessions == 1
        # 2 old turns x 2 steps x (reasoning run + delta run) of 6 -> 5 removed each
        assert dry.runs == 8 and dry.eventsRemoved == 40 and dry.bytesFreed > 0
        assert _count(db, "SELECT COUNT(*) FROM events") == events_before  # dry: unchanged

        done = growth.compact_sync(store, fragment_days=30, dry_run=False, now=NOW)
        assert (done.runs, done.eventsRemoved) == (8, 40)
        assert _count(db, "SELECT COUNT(*) FROM events") == events_before - 40
        after = _views(store, "s-1")
        assert after == before
        # The recent and the open turn keep every fragment as stored.
        for turn in ("t2", "t3"):
            assert _count(db, "SELECT COUNT(*) FROM events WHERE turn_id = ? AND kind ="
                              " 'message.delta'", (turn,)) == 2 * 7
        # Idempotent.
        again = growth.compact_sync(store, fragment_days=30, dry_run=False, now=NOW)
        assert again.runs == 0 and again.eventsRemoved == 0
    finally:
        store.close()


async def test_open_sessions_are_left_alone(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    Store(db).close()
    conn = sqlite3.connect(str(db))
    _session(conn, "s-live", closed=None)
    _turns(conn, "s-live", ["2026-10-02"])
    conn.commit()
    conn.close()
    store = Store(db)
    try:
        report = growth.compact_sync(store, fragment_days=30, dry_run=False, now=NOW,
                                     skip={"s-live"})
        assert report.skippedLive == 1 and report.eventsRemoved == 0
    finally:
        store.close()


# ---------------------------------------------------------------------------
# subagent compaction
# ---------------------------------------------------------------------------


async def test_subagent_compaction_keeps_transcripts_and_a_legacy_prompt(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    Store(db).close()
    conn = sqlite3.connect(str(db))
    _session(conn, "s-parent", closed="2026-10-01T00:00:00Z")
    _session(conn, "s-old", kind="subagent", parent="s-parent", closed="2026-10-05T00:00:00Z")
    _session(conn, "s-legacy", kind="subagent", parent="s-parent",
             closed="2026-10-05T00:00:00Z")
    _session(conn, "s-new", kind="subagent", parent="s-parent", closed="2026-12-07T00:00:00Z")
    # Finished yesterday: a subagent closed long ago is folded whatever its turns' age.
    _turns(conn, "s-old", ["2026-12-07"])
    _turns(conn, "s-legacy", ["2026-10-04"], user=False)
    _turns(conn, "s-new", ["2026-12-07"])
    for sid in ("s-old", "s-legacy", "s-new"):
        conn.executemany("INSERT INTO messages VALUES (?,?,?,?)", [
            (sid, 0, "user", json.dumps({"content": f"old typed {sid}"})),
            (sid, 1, "assistant", json.dumps({"content": "answer"})),
        ])
    conn.commit()
    conn.close()
    store = Store(db)
    try:
        views = {sid: _views(store, sid) for sid in ("s-old", "s-legacy", "s-new")}
        typed = lambda content: content.get("content")  # noqa: E731
        legacy_prompt = store._session_digests(["s-legacy"], typed)["s-legacy"]  # noqa: SLF001
        dry = growth.compact_sync(store, subagent_days=30, dry_run=True, now=NOW)
        assert dry.sessions == 2 and dry.messagesRemoved == 2 and dry.messageBytesFreed > 0
        done = growth.compact_sync(store, subagent_days=30, dry_run=False, now=NOW)
        assert done.eventsRemoved == 2 * 20 and done.messagesRemoved == 2
        for sid, view in views.items():
            assert _views(store, sid) == view, sid
        assert _count(db, "SELECT COUNT(*) FROM messages WHERE session_id = 's-old'") == 0
        # Its only typed prompt is in that history: kept.
        assert _count(db, "SELECT COUNT(*) FROM messages WHERE session_id = 's-legacy'") == 2
        assert store._session_digests(["s-legacy"], typed)["s-legacy"] == legacy_prompt  # noqa: SLF001
        assert _count(db, "SELECT COUNT(*) FROM messages WHERE session_id = 's-new'") == 2
        assert _count(db, "SELECT COUNT(*) FROM events WHERE session_id = 's-new' AND kind ="
                          " 'message.delta'") == 2 * 7
    finally:
        store.close()


# ---------------------------------------------------------------------------
# off by default, the periodic pass
# ---------------------------------------------------------------------------


async def test_everything_is_off_by_default() -> None:
    settings = Settings()
    assert settings.storage.fragmentRetentionDays is None
    assert settings.storage.subagentCompactionDays is None
    assert growth.configured(settings)[:2] == (None, None)


class _Sessions:
    def __init__(self, running: bool = False) -> None:
        self.running = running

    def all(self) -> list[Any]:
        class S:
            id = "s-live"
            current_turn = "t" if self.running else None

        return [S()]


class _Core:
    def __init__(self, store: Store, settings: Settings, running: bool = False) -> None:
        self.store = store
        self.settings = settings
        self.sessions = _Sessions(running)


async def test_the_periodic_pass_runs_only_when_set_and_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "state.db"
    Store(db).close()
    conn = sqlite3.connect(str(db))
    _session(conn, "s-1", closed="2026-10-01T00:00:00Z")
    _turns(conn, "s-1", ["2026-10-02"])
    conn.commit()
    conn.close()
    total = _count(db, "SELECT COUNT(*) FROM events")
    store = Store(db)
    calls: list[dict[str, Any]] = []
    original = growth.compact_sync

    def recording(*args: Any, **kwargs: Any) -> growth.CompactReport:
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(growth, "compact_sync", recording)
    try:
        async def one_pass(core: _Core) -> None:
            task = asyncio.create_task(growth.maintenance_loop(core, first_delay=0))
            await asyncio.sleep(0.3)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        await one_pass(_Core(store, Settings()))  # off
        assert calls == []
        on = Settings.model_validate({"storage": {"fragmentRetentionDays": 30}})
        await one_pass(_Core(store, on, running=True))  # busy
        assert calls == []
        await one_pass(_Core(store, on))
        assert len(calls) == 1 and calls[0]["dry_run"] is False
        assert calls[0]["skip"] == {"s-live"}
        assert _count(db, "SELECT COUNT(*) FROM events") == total - 20
    finally:
        store.close()


# ---------------------------------------------------------------------------
# VACUUM
# ---------------------------------------------------------------------------


async def test_vacuum_reports_then_gives_free_pages_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "state.db"
    store = Store(db)
    try:
        await store.insert_session("s-big", "/w", "auto", None, None, None,
                                   "2026-10-01T00:00:00Z")
        for seq in range(1, 3001):
            await store.append_event("s-big", seq, "message.delta", {"text": "x" * 500},
                                     "2026-10-01T00:00:00Z")
        await store.delete_sessions(["s-big"])
        report = growth.vacuum_sync(store, dry_run=True)
        assert report["ran"] is False and report["freeBytes"] > 1_000_000
        size = report["dbBytes"]
        done = growth.vacuum_sync(store, dry_run=False)
        assert done["ran"] is True and done["afterBytes"] < size
        assert growth.stats_sync(store)["freeBytes"] == 0

        class Tight:
            free = 1024
            total = used = 0

        monkeypatch.setattr(growth.shutil, "disk_usage", lambda _path: Tight())
        refused = growth.vacuum_sync(store, dry_run=False)
        assert refused["ran"] is False and refused["reason"] == "not_enough_disk"
    finally:
        store.close()


# ---------------------------------------------------------------------------
# RPC
# ---------------------------------------------------------------------------


async def test_storage_rpcs_report_first_and_refuse_nothing_to_do(
    tmp_path: Path, http: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    Store(home / "state.db").close()
    conn = sqlite3.connect(str(home / "state.db"))
    _session(conn, "s-1", closed="2026-10-01T00:00:00Z")
    _turns(conn, "s-1", ["2026-10-02"])
    conn.commit()
    conn.close()
    daemon = await make_daemon(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        stats = await client.ok("storage.stats", {})
        assert stats["sessions"] == 1 and stats["events"] > 0
        assert stats["fragmentRetentionDays"] is None
        error = await client.call("storage.compact", {})
        assert error.get("error", {}).get("data", {}).get("code") == "invalid_params" or (
            "invalid_params" in json.dumps(error))
        dry = await client.ok("storage.compact", {"fragmentDays": 30})
        assert dry["dryRun"] is True and dry["eventsRemoved"] == 20
        assert (await client.ok("storage.stats", {}))["events"] == stats["events"]
        done = await client.ok("storage.compact", {"fragmentDays": 30, "dryRun": False})
        assert done["eventsRemoved"] == 20
        vac = await client.ok("storage.vacuum", {})
        assert vac["dryRun"] is True and vac["ran"] is False
        monkeypatch.setattr(growth, "busy", lambda _core: True)
        busy = await client.call("storage.vacuum", {"dryRun": False})
        assert "session_busy" in json.dumps(busy)
    finally:
        await daemon.stop()
