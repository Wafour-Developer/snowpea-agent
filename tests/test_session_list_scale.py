"""``session.list`` on a long-used home (field report 2026-12-08).

A Windows PC with 1,444 stored sessions (1,328 subagents) and 3 M events took
44 s to answer ``session.list {includeClosed}``: per row it ran a query (and,
for a session from before ``message.user``, read its whole history and event
log), and the grouped queries for all rows scanned every stored event.  48
subagent sessions also stayed "open" for weeks.

These tests pin the fix: a bounded number of statements for any number of
rows, all decoding off the event loop, an index that turns the per-session
lookups into seeks, ``includeSubagents: false`` for a thread list, and
subagent sessions closed at start and with their parent.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, make_daemon

from snowpea_core.server import protocol, session_handlers
from snowpea_core.server.app_server import Daemon
from snowpea_core.session.store import Store

pytestmark = pytest.mark.asyncio

TIMEOUT = 30.0
INDEX = "events_session_kind_seq"


def _seed(
    home: Path,
    *,
    sessions: int,
    subagents: int = 0,
    open_rows: int = 0,
    turns: int = 2,
    legacy_every: int = 0,
) -> list[str]:
    """Write closed sessions with a short log each into ``home/state.db``.

    Every ``legacy_every``-th session predates ``message.user``: its prompt is
    in ``messages`` only.  The first ``open_rows`` rows keep ``closed_at`` NULL.
    """
    home.mkdir(parents=True, exist_ok=True)
    Store(home / "state.db").close()
    conn = sqlite3.connect(str(home / "state.db"))
    ids = []
    parent = None
    for n in range(sessions + subagents):
        sid = f"s-{n:012x}"
        ids.append(sid)
        kind = "chat" if n < sessions else "subagent"
        if n == 0:
            parent = sid
        conn.execute(
            "INSERT INTO sessions (id, workdir, mode, created_at, closed_at, kind,"
            " parent_session_id) VALUES (?,?,?,?,?,?,?)",
            (sid, "/work", "auto", f"2026-11-01T00:{n // 60 % 60:02d}:{n % 60:02d}Z",
             None if n < open_rows else "2026-11-02T00:00:00Z", kind,
             parent if kind == "subagent" else None),
        )
        legacy = bool(legacy_every) and n % legacy_every == 0
        seq = 0
        for turn in range(turns):
            for event_kind, payload in (
                ("turn.started", {"turnId": f"t{turn}", "prompt": f"prompt {n}.{turn}"}),
                ("message.user", {"text": f"typed {n}.{turn}", "origin": {"kind": "human"}}),
                ("message.delta", {"text": "x" * 40}),
                ("turn.done", {"turnId": f"t{turn}"}),
            ):
                if legacy and event_kind == "message.user":
                    continue
                seq += 1
                conn.execute(
                    "INSERT INTO events (session_id, seq, kind, payload_json, ts)"
                    " VALUES (?,?,?,?,?)",
                    (sid, seq, event_kind, json.dumps(payload),
                     f"2026-11-01T01:{turn:02d}:{seq % 60:02d}Z"),
                )
        if legacy:
            for idx, (role, content) in enumerate((
                ("user", {"content": f"old typed {n}"}),
                ("assistant", {"content": "answer"}),
                ("user", {"content": "a notice", "source": {"producer": "core",
                                                             "form": "notice"}}),
            )):
                conn.execute("INSERT INTO messages VALUES (?,?,?,?)",
                             (sid, idx, role, json.dumps(content)))
    conn.commit()
    conn.close()
    return ids


@pytest_asyncio.fixture
async def http() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


@pytest.fixture
def query_log(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, int]]]:
    """Every ``Store._query`` statement and the thread it ran on."""
    calls: list[tuple[str, int]] = []
    original = Store._query

    def counting(self: Store, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        calls.append((sql, threading.get_ident()))
        return original(self, sql, params)

    monkeypatch.setattr(Store, "_query", counting)
    yield calls


async def _started(home: Path) -> Daemon:
    return await make_daemon(home)


# ---------------------------------------------------------------------------
# the index
# ---------------------------------------------------------------------------


async def test_a_new_store_has_the_kind_index_and_an_old_one_gains_it(tmp_path: Path) -> None:
    fresh = Store(tmp_path / "fresh.db")
    try:
        names = {r["name"] for r in fresh._query("SELECT name FROM sqlite_master")}  # noqa: SLF001
        assert INDEX in names
    finally:
        fresh.close()

    # A state.db from before the index, with events in it: built on demand.
    old = tmp_path / "old.db"
    Store(old).close()
    conn = sqlite3.connect(str(old))
    conn.execute(f"DROP INDEX {INDEX}")
    conn.execute("INSERT INTO events (session_id, seq, kind, payload_json, ts)"
                 " VALUES ('s', 1, 'message.user', '{}', 't')")
    conn.commit()
    conn.close()
    store = Store(old)
    try:
        names = {r["name"] for r in store._query("SELECT name FROM sqlite_master")}  # noqa: SLF001
        assert INDEX not in names  # not built while opening a full log
        assert await store.ensure_indexes() == [INDEX]
        assert await store.ensure_indexes() == []
    finally:
        store.close()


# ---------------------------------------------------------------------------
# session.list cost
# ---------------------------------------------------------------------------


async def test_listing_many_stored_sessions_takes_a_bounded_number_of_statements(
    tmp_path: Path, http: aiohttp.ClientSession, query_log: list[tuple[str, int]]
) -> None:
    home = tmp_path / "home"
    _seed(home, sessions=120, subagents=180)
    daemon = await _started(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        query_log.clear()
        listing = await client.ok("session.list", {"includeClosed": True})
        assert len(listing["sessions"]) == 300
        # One per row before (and two for a row with no human prompt); now a
        # handful per 200 rows, however many rows there are.
        events_reads = [sql for sql, _ in query_log if "events" in sql]
        assert len(events_reads) <= 12, len(events_reads)
    finally:
        await daemon.stop()


async def test_a_slow_disk_still_answers_the_list_soon_and_the_heartbeat_at_once(
    tmp_path: Path, http: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every statement takes 20 ms, as on a busy disk: the list is not 300 x that,
    and ``system.info`` (the desktop's heartbeat) is answered while it runs."""
    home = tmp_path / "home"
    _seed(home, sessions=300)
    daemon = await _started(home)
    original = Store._query

    def slow(self: Store, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        time.sleep(0.02)
        return original(self, sql, params)

    try:
        lister = await connect(http, daemon, timeout=TIMEOUT)
        beat = await connect(http, daemon, timeout=TIMEOUT)
        monkeypatch.setattr(Store, "_query", slow)
        started = time.perf_counter()
        listing = asyncio.create_task(lister.ok("session.list", {"includeClosed": True}))
        beats = []
        while not listing.done():
            t = time.perf_counter()
            await beat.ok("system.info", {})
            beats.append(time.perf_counter() - t)
            await asyncio.sleep(0.05)
        result = await listing
        took = time.perf_counter() - started
        assert len(result["sessions"]) == 300
        assert took < 3.0, f"session.list took {took:.1f}s"
        assert beats and max(beats) < 0.5, beats
    finally:
        monkeypatch.setattr(Store, "_query", original)
        await daemon.stop()


async def test_last_prompt_of_old_sessions_is_read_off_the_event_loop(
    tmp_path: Path, http: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session from before ``message.user`` keeps its typed prompt (not the
    newer injected notice), decoded on a worker thread; one used only through
    slash commands shows its newest command line."""
    home = tmp_path / "home"
    ids = _seed(home, sessions=6, legacy_every=3)
    conn = sqlite3.connect(str(home / "state.db"))
    conn.execute("DELETE FROM messages WHERE session_id = ?", (ids[3],))
    conn.commit()
    conn.close()
    seen: list[int] = []
    original = session_handlers.message_from_json

    def recording(role: str, data: dict[str, Any]) -> Any:
        seen.append(threading.get_ident())
        return original(role, data)

    monkeypatch.setattr(session_handlers, "message_from_json", recording)
    daemon = await _started(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        listing = await client.ok("session.list", {"includeClosed": True})
        prompts = {row["sessionId"]: row.get("lastPrompt") for row in listing["sessions"]}
        assert prompts[ids[0]] == "old typed 0"  # legacy, from its history
        assert prompts[ids[3]] == "prompt 3.1"  # legacy, no history: turn.started
        assert prompts[ids[1]] == "typed 1.1"  # the newest human message.user
        assert seen, "the legacy history was never read"
        loop_thread = threading.get_ident()
        assert loop_thread not in seen, "stored messages were decoded on the event loop"
    finally:
        await daemon.stop()


# ---------------------------------------------------------------------------
# includeSubagents
# ---------------------------------------------------------------------------


async def test_include_subagents_false_leaves_them_out(
    tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    home = tmp_path / "home"
    ids = _seed(home, sessions=2, subagents=3)
    daemon = await _started(home)
    try:
        assert "sessionListSubagents" in protocol.CAPABILITIES
        client = await connect(http, daemon, timeout=TIMEOUT)
        assert daemon.core is not None
        live_child = await daemon.core.sessions.create(
            tmp_path, kind="subagent", parent_session_id=ids[0]
        )
        every = await client.ok("session.list", {"includeClosed": True})
        assert {row["sessionId"] for row in every["sessions"]} >= {*ids, live_child.id}
        threads = await client.ok("session.list", {"includeClosed": True,
                                                   "includeSubagents": False})
        assert {row["sessionId"] for row in threads["sessions"]} == set(ids[:2])
        live_only = await client.ok("session.list", {"includeSubagents": False})
        assert live_child.id not in {row["sessionId"] for row in live_only["sessions"]}
    finally:
        await daemon.stop()


# ---------------------------------------------------------------------------
# subagent sessions left open
# ---------------------------------------------------------------------------


def _closed_at(home: Path) -> dict[str, str | None]:
    conn = sqlite3.connect(str(home / "state.db"))
    try:
        return {sid: closed for sid, closed in conn.execute("SELECT id, closed_at FROM sessions")}
    finally:
        conn.close()


async def test_start_closes_subagent_sessions_a_previous_run_left_open(tmp_path: Path) -> None:
    home = tmp_path / "home"
    ids = _seed(home, sessions=2, subagents=3, open_rows=5)
    daemon = await _started(home)
    try:
        closed = _closed_at(home)
        assert all(closed[sid] for sid in ids[2:]), closed  # the subagents
        assert closed[ids[0]] is None and closed[ids[1]] is None  # chats untouched
    finally:
        await daemon.stop()


async def test_closing_a_session_closes_its_stored_subagents_left_open(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _seed(home, sessions=1)
    daemon = await _started(home)
    try:
        core = daemon.core
        assert core is not None and core.store is not None
        parent = await core.sessions.create(tmp_path)
        running = await core.sessions.create(
            tmp_path, kind="subagent", parent_session_id=parent.id
        )
        # A child whose own close never reached the store (closed while the
        # store was shut, in an earlier run): stored, not live, still open.
        await core.store.insert_session(
            "s-orphan00001", str(tmp_path), "auto", None, None, None,
            "2026-11-01T00:00:00Z", parent_session_id=parent.id, kind="subagent",
        )
        await core.sessions.close(parent.id)
        closed = _closed_at(home)
        assert closed["s-orphan00001"]
        assert closed[running.id] is None  # live: it closes itself when its task ends
        assert core.sessions.get(running.id) is not None
    finally:
        await daemon.stop()
