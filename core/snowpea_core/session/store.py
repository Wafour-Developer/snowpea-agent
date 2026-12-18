"""SQLite persistence for sessions, their event log and their message history.

One file, ``$SNOWPEA_HOME/state.db``.  ``sqlite3`` is synchronous, so every
public method here is ``async`` and pushes the actual work onto a worker thread
with :func:`asyncio.to_thread`; a :class:`threading.Lock` serialises access to
the single shared connection.  See ``docs/design/m1-core-contract.md`` §4.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from snowpea_core.config.paths import Paths

log = logging.getLogger("snowpea.session.store")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id             TEXT PRIMARY KEY,
    workdir        TEXT NOT NULL,
    mode           TEXT NOT NULL,
    provider       TEXT,
    model          TEXT,
    origin_surface TEXT,
    created_at     TEXT NOT NULL,
    closed_at      TEXT,
    parent_session_id TEXT,
    kind           TEXT NOT NULL DEFAULT 'chat',
    job_id         TEXT,
    effort         TEXT,
    delegation     INTEGER
);
CREATE TABLE IF NOT EXISTS events (
    session_id   TEXT NOT NULL,
    seq          INTEGER NOT NULL,
    kind         TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    ts           TEXT NOT NULL,
    turn_id      TEXT,
    step         INTEGER,
    PRIMARY KEY (session_id, seq)
);
CREATE TABLE IF NOT EXISTS messages (
    session_id   TEXT NOT NULL,
    idx          INTEGER NOT NULL,
    role         TEXT NOT NULL,
    content_json TEXT NOT NULL,
    PRIMARY KEY (session_id, idx)
);
CREATE INDEX IF NOT EXISTS events_session_seq ON events (session_id, seq);
CREATE TABLE IF NOT EXISTS site_entries (
    entry_id      TEXT PRIMARY KEY,
    profile       TEXT NOT NULL,
    origin        TEXT NOT NULL,
    page_type     TEXT NOT NULL,
    entry_json    TEXT NOT NULL,
    last_verified TEXT NOT NULL,
    last_success  TEXT NOT NULL,
    failure_count INTEGER NOT NULL DEFAULT 0,
    stale         INTEGER NOT NULL DEFAULT 0,
    UNIQUE (profile, origin, page_type)
);
CREATE INDEX IF NOT EXISTS site_entries_profile_origin ON site_entries (profile, origin);
CREATE TABLE IF NOT EXISTS site_playbooks (
    playbook_id   TEXT PRIMARY KEY,
    profile       TEXT NOT NULL,
    origin        TEXT NOT NULL,
    name          TEXT NOT NULL,
    playbook_json TEXT NOT NULL,
    last_verified TEXT NOT NULL,
    UNIQUE (profile, origin, name)
);
CREATE INDEX IF NOT EXISTS site_playbooks_profile_origin ON site_playbooks (profile, origin);
CREATE TABLE IF NOT EXISTS site_counts (
    profile  TEXT NOT NULL,
    origin   TEXT NOT NULL,
    day      TEXT NOT NULL,
    metric   TEXT NOT NULL,
    n        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (profile, origin, day, metric)
);
CREATE TABLE IF NOT EXISTS daemon_meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""

#: Columns added to ``sessions`` after the first release.  Applied on every
#: open with ``ALTER TABLE ... ADD COLUMN`` when they are missing, so a state.db
#: written by an older build keeps working and its rows read back as ordinary
#: chat threads (CORE-session-kind).
SESSION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("parent_session_id", "TEXT"),
    ("kind", "TEXT NOT NULL DEFAULT 'chat'"),
    ("job_id", "TEXT"),
    ("effort", "TEXT"),
    ("delegation", "INTEGER"),
    ("title", "TEXT"),
    ("host_tools_from", "TEXT"),
    ("browser_provider", "TEXT"),
    ("agent", "TEXT"),
    ("memory_override", "INTEGER"),
    ("site_memory_override", "INTEGER"),
    ("auto_after_plan", "INTEGER"),
    ("goal", "TEXT"),
    ("forked_from", "TEXT"),
    ("forked_at_turn_id", "TEXT"),
    # The clientId of the connection that created the session, recorded by the
    # server (security review 7, Low 6): whose session it is, for a browser.
    ("origin_client_id", "TEXT"),
    # session.create {noProject} (1.71.0): results go to the workspace.
    ("no_project", "INTEGER"),
    # Queued session.notice lines waiting for the next model call (0.2.106).
    ("pending_notices_json", "TEXT"),
    # Open to-dos held after Stop until the person or write_todos resumes.
    ("todos_held_since", "TEXT"),
)

#: Columns added to ``events`` after 1.43 (M17 2a).
EVENT_COLUMNS: tuple[tuple[str, str], ...] = (("turn_id", "TEXT"), ("step", "INTEGER"))

#: Indexes added after the first release, ``(name, table and columns)``.
#: ``events (session_id, kind, seq)``: the newest ``message.user`` or
#: ``turn.started`` of one session is a seek, not a scan of all its events.
#: Without it ``session.list`` read every stored event to find them (44 s on a
#: 2 GB state.db with 3 M events, field report 2026-12-08).  Built at once on a
#: new or empty database; an existing one builds it in
#: :meth:`Store.ensure_indexes` after the daemon listens, since it can take
#: seconds on a large one.
EVENT_INDEXES: tuple[tuple[str, str], ...] = (
    ("events_session_kind_seq", "events (session_id, kind, seq)"),
    # usage.summary: only the usage rows (about one per turn), by time.  A
    # partial index, so it costs a few hundred KB where an index on
    # (kind, ts) would hold every event; without it the summary read the
    # whole log (scale audit 2026-12-08).
    ("events_usage_ts", "events (ts) WHERE kind = 'usage'"),
    # Scheduler (job_runs lives in this file too, written by JobStore):
    # job.runs newest first, and the start/tick lookups of unfinished and
    # held runs, which scanned every run of every job.
    ("job_runs_job_started", "job_runs (job_id, started_at)"),
    ("job_runs_unfinished", "job_runs (scheduled_ts) WHERE finished_at IS NULL"),
    ("job_runs_waiting", "job_runs (scheduled_ts) WHERE status = 'waiting_for_host'"),
    # A parent's subagents (session close, delete cascade, lineage).
    ("sessions_parent", "sessions (parent_session_id)"),
)

#: Session ids per statement in :meth:`Store.session_digests`.
DIGEST_CHUNK = 200
#: Stored rows read per step when looking back for a typed prompt.
FALLBACK_BATCH = 64
#: Events read and decoded per step by :meth:`Store.fold_events_sync`.
EVENT_BATCH = 5000

SQLITE_RETRY_ATTEMPTS = 5
SQLITE_RETRY_INITIAL_DELAY = 0.05
SQLITE_RETRY_MAX_DELAY = 0.8
SQLITE_BUSY_TIMEOUT_MS = 5000


def _turn_fields(row: Any) -> dict[str, Any]:
    """``turnId``/``step`` of a stored event row; nothing for a row from before 1.44."""
    keys = row.keys()
    out: dict[str, Any] = {}
    if "turn_id" in keys and row["turn_id"] is not None:
        out["turnId"] = row["turn_id"]
    if "step" in keys and row["step"] is not None:
        out["step"] = row["step"]
    return out


def _event_dict(row: Any) -> dict[str, Any]:
    """One stored event row as the wire dict (payload decoded)."""
    return {
        "sessionId": row["session_id"],
        "seq": row["seq"],
        "kind": row["kind"],
        "payload": json.loads(row["payload_json"]),
        "ts": row["ts"],
        **_turn_fields(row),
    }


#: SQL true for a ``message.user`` row a person typed (1.53.0): origin kind
#: ``human``, or no origin at all (stored before 1.53.0).
_HUMAN_ORIGIN_SQL = "COALESCE(json_extract(payload_json, '$.origin.kind'), 'human') = 'human'"

class StoreClosed(RuntimeError):
    """A :class:`Store` operation was attempted after :meth:`Store.close`.

    Raised instead of letting the underlying ``sqlite3.ProgrammingError`` leak
    out of a session turn task that outlived the daemon that scheduled it
    (CORE-session-race, the same shape as ``MemoryClosed`` in
    ``memory/store.py`` for CORE-memory-race).
    """


class Store:
    """Async facade over one SQLite connection."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._closed = False
        self._conn = self._connect()
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.commit()

    def _connect(self) -> sqlite3.Connection:
        """Open a configured connection for this store."""
        conn = sqlite3.connect(str(self.path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def _reconnect_locked(self) -> None:
        """Replace the connection after SQLite leaves it in an uncertain state."""
        try:
            self._conn.close()
        except sqlite3.Error:
            pass
        self._conn = self._connect()

    def _migrate(self) -> None:
        """Add columns a newer build needs to an older ``sessions`` table.

        Idempotent: existing columns are skipped, so opening a fresh database
        (where ``SCHEMA`` already declares them) does nothing.  Called with
        :attr:`_lock` held.
        """
        existing = {str(row["name"]) for row in self._conn.execute("PRAGMA table_info(sessions)")}
        for name, decl in SESSION_COLUMNS:
            if name in existing:
                continue
            self._conn.execute(f"ALTER TABLE sessions ADD COLUMN {name} {decl}")
        # Turn and step on every event (M17 2a).
        event_columns = {
            str(row["name"]) for row in self._conn.execute("PRAGMA table_info(events)")
        }
        for name, decl in EVENT_COLUMNS:
            if name not in event_columns:
                self._conn.execute(f"ALTER TABLE events ADD COLUMN {name} {decl}")
        # Cheap on an empty log: built now.  A full one waits for ensure_indexes.
        if self._conn.execute("SELECT 1 FROM events LIMIT 1").fetchone() is None:
            self._create_indexes_locked()

    def _missing_indexes_locked(self) -> list[tuple[str, str]]:
        """Indexes of :data:`EVENT_INDEXES` not built yet, on tables that exist.

        ``job_runs`` is created by :class:`JobStore`, after this store opens; its
        indexes wait until the table is there.
        """
        rows = list(self._conn.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('index', 'table')"))
        present = {str(row["name"]) for row in rows if row["type"] == "index"}
        tables = {str(row["name"]) for row in rows if row["type"] == "table"}
        return [
            (name, spec)
            for name, spec in EVENT_INDEXES
            if name not in present and spec.split(" ", 1)[0] in tables
        ]

    def _create_indexes_locked(self) -> list[str]:
        built = []
        for name, spec in self._missing_indexes_locked():
            try:
                self._conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {spec}")
            except sqlite3.OperationalError:
                # Only an optimisation: a table it cannot cover is still read.
                log.warning("could not build index %s", name, exc_info=True)
                continue
            built.append(name)
        return built

    def ensure_indexes_sync(self) -> list[str]:
        """Build the indexes in :data:`EVENT_INDEXES` that are missing; their names."""
        with self._lock:
            if self._closed:
                raise StoreClosed("session store is closed")
            if not self._missing_indexes_locked():
                return []
            started = time.monotonic()
            log.info("indexing the event log (once; a large state.db takes a while)")
            built = self._create_indexes_locked()
            self._conn.commit()
        log.info("built %s in %.1f s", ", ".join(built), time.monotonic() - started)
        return built

    async def ensure_indexes(self) -> list[str]:
        """:meth:`ensure_indexes_sync` on a worker thread (daemon start, after it listens)."""
        return await asyncio.to_thread(self.ensure_indexes_sync)

    @classmethod
    def open(cls, paths: Paths) -> Store:
        """Open (creating if needed) the store under ``$SNOWPEA_HOME``."""
        paths.ensure()
        return cls(paths.state_db)

    # -- plumbing ------------------------------------------------------
    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self._lock:
            if self._closed:
                raise StoreClosed("session store is closed")
            delay = SQLITE_RETRY_INITIAL_DELAY
            for attempt in range(1, SQLITE_RETRY_ATTEMPTS + 1):
                try:
                    self._conn.execute(sql, params)
                    try:
                        self._conn.commit()
                    except sqlite3.OperationalError:
                        self._reconnect_locked()
                        raise
                    return
                except sqlite3.OperationalError:
                    if attempt >= SQLITE_RETRY_ATTEMPTS:
                        raise
                    time.sleep(delay)
                    delay = min(delay * 2, SQLITE_RETRY_MAX_DELAY)

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            if self._closed:
                raise StoreClosed("session store is closed")
            return list(self._conn.execute(sql, params))

    # -- facts the daemon records about itself ----------------------------
    def meta_get(self, key: str) -> str | None:
        """One fact the daemon recorded (``trust.migrated``: when the project-trust
        migration ran; security review 7, M7-8).  Synchronous: read before the
        event loop owns the daemon.  ``None`` when absent or unreadable."""
        try:
            rows = self._query("SELECT value FROM daemon_meta WHERE key = ?", (str(key),))
        except (StoreClosed, sqlite3.Error):
            return None
        return str(rows[0]["value"]) if rows else None

    def meta_set(self, key: str, value: str, *, replace: bool = False) -> None:
        """Record a fact, keeping an existing value by default; never raises."""
        try:
            statement = (
                "INSERT OR REPLACE INTO daemon_meta (key, value) VALUES (?, ?)"
                if replace
                else "INSERT OR IGNORE INTO daemon_meta (key, value) VALUES (?, ?)"
            )
            self._execute(statement, (str(key), str(value)))
        except (StoreClosed, sqlite3.Error):
            log.warning("could not record %s in the session store", key, exc_info=True)

    # -- sessions ------------------------------------------------------
    async def insert_session(
        self,
        session_id: str,
        workdir: str,
        mode: str,
        provider: str | None,
        model: str | None,
        origin_surface: str | None,
        created_at: str,
        parent_session_id: str | None = None,
        kind: str = "chat",
        job_id: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._execute,
            "INSERT OR REPLACE INTO sessions"
            " (id, workdir, mode, provider, model, origin_surface, created_at, closed_at,"
            "  parent_session_id, kind, job_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
            (
                session_id,
                workdir,
                mode,
                provider,
                model,
                origin_surface,
                created_at,
                parent_session_id,
                kind or "chat",
                job_id,
            ),
        )

    async def update_model(
        self, session_id: str, provider: str | None, model: str | None
    ) -> None:
        """Persist a session's pinned route so it survives a restart.

        ``/model`` used to write only ``settings.providers.<vendor>.model`` and
        mutate the live session, so the choice was lost the moment the session
        was restored from the store (CORE-model-assignment B-P2-3).
        """
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET provider = ?, model = ? WHERE id = ?",
            (provider, model, session_id),
        )

    async def update_effort(self, session_id: str, effort: str | None) -> None:
        """Persist the session's effort pin so it survives a resume.

        A pin that vanished on restore would be worse than no pin at all: the
        session would quietly go back to the configured tier while the surface
        still showed the one the user chose (CORE-effort).
        """
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET effort = ? WHERE id = ?",
            (effort, session_id),
        )

    async def update_title(self, session_id: str, title: str | None) -> None:
        """Persist the session's title (auto or ``session.rename``, 1.7.0)."""
        await asyncio.to_thread(
            self._execute, "UPDATE sessions SET title = ? WHERE id = ?", (title, session_id)
        )

    async def update_origin_client_id(self, session_id: str, value: str | None) -> None:
        """Persist the creating connection's clientId (security review 7, Low 6)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET origin_client_id = ? WHERE id = ?",
            (value, session_id),
        )

    async def update_no_project(self, session_id: str, value: bool) -> None:
        """Persist ``session.create {noProject}`` so a resume keeps it (1.71.0)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET no_project = ? WHERE id = ?",
            (int(bool(value)), session_id),
        )

    async def update_host_tools_from(self, session_id: str, value: str | None) -> None:
        """Persist whose host tools the session uses (``hostToolsFrom``, addendum 7)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET host_tools_from = ? WHERE id = ?",
            (value, session_id),
        )

    async def update_agent(self, session_id: str, agent: str | None) -> None:
        """Persist the agent a human session runs as (addendum 17)."""
        await asyncio.to_thread(
            self._execute, "UPDATE sessions SET agent = ? WHERE id = ?", (agent, session_id)
        )

    async def update_browser_provider(self, session_id: str, value: str | None) -> None:
        """Persist a browser session's opt-in to core's own browser (addendum 9)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET browser_provider = ? WHERE id = ?",
            (value, session_id),
        )

    async def update_overrides(
        self, session_id: str, memory: bool | None, site_memory: bool | None
    ) -> None:
        """Persist ``session.create {memory, siteMemory}`` so a resume keeps them (addendum 30)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET memory_override = ?, site_memory_override = ? WHERE id = ?",
            (
                None if memory is None else int(memory),
                None if site_memory is None else int(site_memory),
                session_id,
            ),
        )

    async def update_delegation(self, session_id: str, delegation: bool | None) -> None:
        """Persist the session's delegation pin so it survives a resume."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET delegation = ? WHERE id = ?",
            (None if delegation is None else int(delegation), session_id),
        )

    async def update_mode(
        self, session_id: str, mode: str, auto_after_plan: bool = False
    ) -> None:
        """Persist the mode and its plan-then-auto flag together (1.32.0).

        Written in one statement so a resume never sees a non-plan mode with
        the flag still set.
        """
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET mode = ?, auto_after_plan = ? WHERE id = ?",
            (mode, int(auto_after_plan), session_id),
        )

    async def update_fork(
        self, session_id: str, forked_from: str | None, at_turn_id: str | None
    ) -> None:
        """The session this one was forked from, and at which turn (1.50.0)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET forked_from = ?, forked_at_turn_id = ? WHERE id = ?",
            (forked_from, at_turn_id, session_id),
        )

    async def last_user_times(self, session_ids: list[str]) -> dict[str, str]:
        """``{sessionId: ts}`` of each session's latest human ``message.user`` event.

        1.50.0; since 1.53.0 only an event whose ``origin.kind`` is ``human``
        (or that has no origin, from before 1.53.0) counts.

        The newest by seq (events are appended in time order): one seek
        backwards on ``(session_id, kind, seq)`` per session, where ``MAX(ts)``
        read every ``message.user`` row of every session asked about.
        """
        ids = [str(item) for item in dict.fromkeys(session_ids)]
        if not ids:
            return {}

        def read() -> dict[str, str]:
            out: dict[str, str] = {}
            for start in range(0, len(ids), DIGEST_CHUNK):
                chunk = ids[start : start + DIGEST_CHUNK]
                values = ",".join("(?)" for _ in chunk)
                rows = self._query(
                    f"WITH ids(sid) AS (VALUES {values}) SELECT sid,"
                    " (SELECT ts FROM events WHERE session_id = sid AND kind = 'message.user'"
                    f"  AND {_HUMAN_ORIGIN_SQL} ORDER BY seq DESC LIMIT 1) AS last FROM ids",
                    tuple(chunk),
                )
                out.update({str(row["sid"]): str(row["last"]) for row in rows if row["last"]})
            return out

        return await asyncio.to_thread(read)

    async def session_digests(
        self,
        session_ids: list[str],
        typed_prompt: Callable[[dict[str, Any]], str | None],
    ) -> dict[str, dict[str, Any]]:
        """What ``session.list`` shows of each session's log, for all of them at once.

        ``{sessionId: {seq, ts, lastUserAt, userText, hasUser, fallbackPrompt}}``:
        the last event's seq and time; the latest human ``message.user`` time
        and its text; whether any ``message.user`` exists; and, only for a
        session with none (from before 1.53.0), the prompt found by looking
        back through its stored user messages (``typed_prompt`` turns one
        message's content into the person's words, or ``None`` to skip it)
        and then its ``turn.started`` lines.

        One statement per :data:`DIGEST_CHUNK` ids, each answered from the
        ``(session_id, seq)`` key and the ``(session_id, kind, seq)`` index, so
        no session's events are scanned; and everything, decoding included,
        runs on a worker thread, never on the event loop.  Field report
        2026-12-08: 1,444 sessions and 3 M events took 44 s as one query per
        row plus a scan of every event.
        """
        ids = [str(item) for item in dict.fromkeys(session_ids)]
        return await asyncio.to_thread(self._session_digests, ids, typed_prompt)

    def _session_digests(
        self, ids: list[str], typed_prompt: Callable[[dict[str, Any]], str | None]
    ) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), DIGEST_CHUNK):
            chunk = ids[start : start + DIGEST_CHUNK]
            values = ",".join("(?)" for _ in chunk)
            rows = self._query(
                f"WITH ids(sid) AS (VALUES {values}) SELECT sid,"
                " (SELECT seq FROM events WHERE session_id = sid ORDER BY seq DESC LIMIT 1)"
                "  AS seq,"
                " (SELECT ts FROM events WHERE session_id = sid ORDER BY seq DESC LIMIT 1)"
                "  AS ts,"
                # The newest by seq, as lastPrompt: events are appended in time
                # order, and MAX(ts) read every message.user of the session.
                " (SELECT ts FROM events WHERE session_id = sid AND kind = 'message.user'"
                f"  AND {_HUMAN_ORIGIN_SQL} ORDER BY seq DESC LIMIT 1) AS last_user,"
                " (SELECT payload_json FROM events WHERE session_id = sid"
                f"  AND kind = 'message.user' AND {_HUMAN_ORIGIN_SQL}"
                "  ORDER BY seq DESC LIMIT 1) AS user_json,"
                " EXISTS (SELECT 1 FROM events WHERE session_id = sid"
                "  AND kind = 'message.user') AS has_user"
                " FROM ids",
                tuple(chunk),
            )
            for row in rows:
                text = None
                if row["user_json"] is not None:
                    try:
                        payload = json.loads(row["user_json"])
                    except (TypeError, ValueError):
                        payload = None
                    value = payload.get("text") if isinstance(payload, dict) else None
                    text = value if isinstance(value, str) else None
                out[str(row["sid"])] = {
                    "seq": int(row["seq"]) if row["seq"] is not None else 0,
                    "ts": str(row["ts"]) if row["ts"] is not None else None,
                    "lastUserAt": str(row["last_user"]) if row["last_user"] else None,
                    "userText": text,
                    "hasUser": bool(row["has_user"]),
                    "fallbackPrompt": None,
                }
        for session_id, digest in out.items():
            if not digest["hasUser"]:
                digest["fallbackPrompt"] = self._fallback_prompt(session_id, typed_prompt)
        return out

    def _fallback_prompt(
        self, session_id: str, typed_prompt: Callable[[dict[str, Any]], str | None]
    ) -> str | None:
        """The newest typed user message, else the newest ``turn.started`` prompt.

        Read newest first in small steps, so a long history is not loaded whole
        and the store lock is let go between steps.
        """
        before: int | None = None
        while True:
            rows = self._query(
                "SELECT idx, content_json FROM messages WHERE session_id = ? AND role = 'user'"
                + (" AND idx < ?" if before is not None else "")
                + " ORDER BY idx DESC LIMIT ?",
                (session_id, *((before,) if before is not None else ()), FALLBACK_BATCH),
            )
            for row in rows:
                try:
                    content = json.loads(row["content_json"])
                except (TypeError, ValueError):
                    continue
                if not isinstance(content, dict):
                    continue
                found = typed_prompt(content)
                if found is not None:
                    return found
            if len(rows) < FALLBACK_BATCH:
                break
            before = int(rows[-1]["idx"])
        before = None
        while True:
            rows = self._query(
                "SELECT seq, payload_json FROM events WHERE session_id = ?"
                " AND kind = 'turn.started'"
                + (" AND seq < ?" if before is not None else "")
                + " ORDER BY seq DESC LIMIT ?",
                (session_id, *((before,) if before is not None else ()), FALLBACK_BATCH),
            )
            for row in rows:
                try:
                    payload = json.loads(row["payload_json"])
                except (TypeError, ValueError):
                    continue
                prompt = payload.get("prompt") if isinstance(payload, dict) else None
                if isinstance(prompt, str) and prompt.strip():
                    return prompt
            if len(rows) < FALLBACK_BATCH:
                return None
            before = int(rows[-1]["seq"])

    async def close_stale_subagents(self, closed_at: str) -> int:
        """Mark every subagent session still open as closed; how many (daemon start).

        A subagent runs inside its parent's turn and never outlives the daemon
        that ran it, but one cut off by a restart or a crash (or closed while
        the store was already shut) kept ``closed_at`` NULL and read as open
        forever (field report 2026-12-08: 48 such rows, some weeks old).
        Called before any session is live, so nothing running is touched.
        """

        def close() -> int:
            with self._lock:
                if self._closed:
                    raise StoreClosed("session store is closed")
                cursor = self._conn.execute(
                    "UPDATE sessions SET closed_at = ? WHERE kind = 'subagent'"
                    " AND closed_at IS NULL",
                    (closed_at,),
                )
                self._conn.commit()
                return max(cursor.rowcount, 0)

        return await asyncio.to_thread(close)

    async def close_subagent_children(
        self, parent_id: str, closed_at: str, *, keep: Iterable[str] = ()
    ) -> int:
        """Close the stored subagent sessions of ``parent_id`` left open; how many.

        ``keep``: ids that are live and close themselves.
        """
        kept = [str(item) for item in keep]

        def close() -> int:
            with self._lock:
                if self._closed:
                    raise StoreClosed("session store is closed")
                sql = (
                    "UPDATE sessions SET closed_at = ? WHERE parent_session_id = ?"
                    " AND kind = 'subagent' AND closed_at IS NULL"
                )
                if kept:
                    sql += f" AND id NOT IN ({','.join('?' for _ in kept)})"
                cursor = self._conn.execute(sql, (closed_at, parent_id, *kept))
                self._conn.commit()
                return max(cursor.rowcount, 0)

        return await asyncio.to_thread(close)

    async def read_pending_notices(self, session_id: str) -> str | None:
        """JSON list of ``{text, queuedAt}`` rows for queued session notices."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT pending_notices_json FROM sessions WHERE id = ?",
            (session_id,),
        )
        if not rows:
            return None
        value = rows[0]["pending_notices_json"]
        return None if value is None else str(value)

    async def write_pending_notices(self, session_id: str, payload: str | None) -> None:
        """Persist or clear the queued notice list for one session."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET pending_notices_json = ? WHERE id = ?",
            (payload, session_id),
        )

    async def last_user_prompt(self, session_id: str) -> tuple[str | None, bool]:
        """The newest human ``message.user`` text, and whether any ``message.user`` exists.

        ``session.list`` lastPrompt (1.53.0): goal rounds, hand-backs, scheduled
        and delegation prompts never replace the person's.  The flag lets a
        caller tell a session from before ``message.user`` existed.
        """
        rows = await asyncio.to_thread(
            self._query,
            "SELECT payload_json FROM events WHERE session_id = ? AND kind = 'message.user' "
            f"AND {_HUMAN_ORIGIN_SQL} ORDER BY seq DESC LIMIT 1",
            (session_id,),
        )
        if rows:
            try:
                payload = json.loads(rows[0]["payload_json"])
            except (TypeError, ValueError):
                payload = None
            text = payload.get("text") if isinstance(payload, dict) else None
            return (text if isinstance(text, str) else None), True
        any_rows = await asyncio.to_thread(
            self._query,
            "SELECT 1 FROM events WHERE session_id = ? AND kind = 'message.user' LIMIT 1",
            (session_id,),
        )
        return None, bool(any_rows)

    async def update_goal(self, session_id: str, goal_json: str | None) -> None:
        """Persist the session's goal (M16 P1.6); ``None`` clears it."""
        await asyncio.to_thread(
            self._execute, "UPDATE sessions SET goal = ? WHERE id = ?", (goal_json, session_id)
        )

    async def update_todos_held(self, session_id: str, turn_id: str | None) -> None:
        """Persist hold state after Stop; ``None`` clears it."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET todos_held_since = ? WHERE id = ?",
            (turn_id, session_id),
        )

    async def close_session(self, session_id: str, closed_at: str) -> None:
        await asyncio.to_thread(
            self._execute,
            "UPDATE sessions SET closed_at = ? WHERE id = ?",
            (closed_at, session_id),
        )

    async def usage_events(
        self, since: str | None = None, until: str | None = None
    ) -> list[dict[str, Any]]:
        """Stored ``usage`` events with their session's provider/model (1.7.0)."""
        sql = (
            "SELECT e.session_id, e.ts, e.payload_json, s.provider, s.model"
            " FROM events e LEFT JOIN sessions s ON s.id = e.session_id"
            " WHERE e.kind = 'usage'"
        )
        params: list[Any] = []
        if since:
            sql += " AND e.ts >= ?"
            params.append(since)
        if until:
            sql += " AND e.ts < ?"
            params.append(until)
        rows = await asyncio.to_thread(self._query, sql, tuple(params))
        return [dict(row) for row in rows]

    async def list_sessions(self, *, include_closed: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM sessions"
        if not include_closed:
            sql += " WHERE closed_at IS NULL"
        sql += " ORDER BY created_at"
        rows = await asyncio.to_thread(self._query, sql)
        return [dict(row) for row in rows]

    def session_workdirs(self, *, limit: int = 50, before: str | None = None) -> list[str]:
        """Distinct workdirs of stored sessions, newest first (M15 §B5a).

        Synchronous on purpose: :meth:`SkillLoader.workdirs` is called from the
        synchronous scan that ``wire_core`` runs before the event loop owns the
        daemon, and one indexed ``SELECT`` is cheaper than making the whole
        scan path async.  ``before``: only projects with a session created
        before that timestamp (the project-trust migration, review 6 M-4).
        """
        try:
            if before is not None:
                rows = self._query(
                    "SELECT workdir, MAX(created_at) AS last FROM sessions "
                    "WHERE created_at < ? GROUP BY workdir ORDER BY last DESC LIMIT ?",
                    (str(before), int(limit)),
                )
            else:
                rows = self._query(
                    "SELECT workdir, MAX(created_at) AS last FROM sessions "
                    "GROUP BY workdir ORDER BY last DESC LIMIT ?",
                    (int(limit),),
                )
        except (StoreClosed, sqlite3.Error):
            return []
        return [str(row["workdir"]) for row in rows if row["workdir"]]

    def all_session_workdirs(self) -> list[str]:
        """Every distinct workdir of a stored session (M90 §5.1b migration: all of them).

        Raises on a store error, so a migration never marks itself complete
        after a partial listing.
        """
        rows = self._query("SELECT DISTINCT workdir FROM sessions", ())
        return [str(row["workdir"]) for row in rows if row["workdir"]]

    def workdir_times(self, *, limit: int = 500) -> dict[str, str]:
        """``workdir -> newest session start`` (M90 §5: a project card's last activity)."""
        try:
            rows = self._query(
                "SELECT workdir, MAX(created_at) AS last FROM sessions "
                "GROUP BY workdir ORDER BY last DESC LIMIT ?",
                (int(limit),),
            )
        except (StoreClosed, sqlite3.Error):
            return {}
        return {str(row["workdir"]): str(row["last"]) for row in rows if row["workdir"]}

    async def session(self, session_id: str) -> dict[str, Any] | None:
        """Return one persisted session, including a cleanly closed one."""
        rows = await asyncio.to_thread(
            self._query, "SELECT * FROM sessions WHERE id = ?", (session_id,)
        )
        return dict(rows[0]) if rows else None

    async def created_times(self, session_ids: list[str]) -> dict[str, str]:
        """``{sessionId: created_at}`` of the stored ones (their workspace folder's date)."""
        ids = [str(item) for item in dict.fromkeys(session_ids)]

        def read() -> dict[str, str]:
            out: dict[str, str] = {}
            for start in range(0, len(ids), DIGEST_CHUNK):
                chunk = ids[start : start + DIGEST_CHUNK]
                marks = ",".join("?" * len(chunk))
                rows = self._query(
                    f"SELECT id, created_at FROM sessions WHERE id IN ({marks})", tuple(chunk)
                )
                out.update({str(row["id"]): str(row["created_at"]) for row in rows})
            return out

        return await asyncio.to_thread(read) if ids else {}

    async def reopen_session(self, session_id: str) -> None:
        """Mark a persisted session live again without replacing its metadata."""
        await asyncio.to_thread(
            self._execute, "UPDATE sessions SET closed_at = NULL WHERE id = ?", (session_id,)
        )

    async def delete_sessions(self, session_ids: list[str]) -> int:
        """Delete saved session rows and their conversation data atomically."""
        ids = list(dict.fromkeys(session_ids))
        if not ids:
            return 0

        def delete() -> int:
            with self._lock:
                if self._closed:
                    raise StoreClosed("session store is closed")
                marks = ",".join("?" for _ in ids)
                self._conn.execute(f"DELETE FROM messages WHERE session_id IN ({marks})", ids)
                self._conn.execute(f"DELETE FROM events WHERE session_id IN ({marks})", ids)
                cursor = self._conn.execute(f"DELETE FROM sessions WHERE id IN ({marks})", ids)
                # Rows actually removed, not ids asked for: an id that was
                # never stored must not be counted (CORE-fixes-v017 R6).
                deleted = max(cursor.rowcount, 0)
                self._conn.commit()
                return deleted

        return await asyncio.to_thread(delete)

    # -- events --------------------------------------------------------
    async def append_event(
        self,
        session_id: str,
        seq: int,
        kind: str,
        payload: dict[str, Any],
        ts: str,
        turn_id: str | None = None,
        step: int | None = None,
    ) -> None:
        try:
            await asyncio.to_thread(
                self._execute,
                "INSERT OR REPLACE INTO events "
                "(session_id, seq, kind, payload_json, ts, turn_id, step)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, seq, kind, json.dumps(payload), ts, turn_id, step),
            )
        except sqlite3.OperationalError:
            # Logged here, where the session id is known; the caller decides
            # whether the turn survives it (:meth:`EventHub.emit` does).
            log.error(
                "could not persist event for session %s after %d attempts",
                session_id,
                SQLITE_RETRY_ATTEMPTS,
                exc_info=True,
            )
            raise

    async def events_after(self, session_id: str, after_seq: int = 0) -> list[dict[str, Any]]:
        """Stored events with ``seq`` strictly greater than ``after_seq``.

        Decoded in the worker thread too: a long session's 200 000 payloads
        took the event loop for most of a second.
        """

        def read() -> list[dict[str, Any]]:
            rows = self._query(
                "SELECT * FROM events WHERE session_id = ? AND seq > ? ORDER BY seq",
                (session_id, after_seq),
            )
            return [
                {
                    "sessionId": row["session_id"],
                    "seq": row["seq"],
                    "kind": row["kind"],
                    "payload": json.loads(row["payload_json"]),
                    "ts": row["ts"],
                    **_turn_fields(row),
                }
                for row in rows
            ]

        return await asyncio.to_thread(read)

    async def events_of_kinds(
        self, session_id: str, kinds: Iterable[str], after_seq: int = 0
    ) -> list[dict[str, Any]]:
        """Stored events of the given kinds after ``after_seq`` (M17 2b).

        The Trajectory reads a few thousand rows of a session whose log may hold
        hundreds of thousands of streaming deltas; filtering here keeps them
        out of Python entirely.
        """
        wanted = sorted(set(kinds))
        marks = ",".join("?" for _ in wanted)

        def read() -> list[dict[str, Any]]:
            # Decoded here, on the worker thread: a long session's tool rows
            # took the event loop for most of a second (scale audit 2026-12-08).
            rows = self._query(
                f"SELECT * FROM events WHERE session_id = ? AND seq > ? AND kind IN ({marks}) "
                "ORDER BY seq",
                (session_id, after_seq, *wanted),
            )
            return [_event_dict(row) for row in rows]

        return await asyncio.to_thread(read)

    def fold_events_sync(
        self,
        session_id: str,
        after_seq: int,
        apply: Callable[[list[dict[str, Any]]], None],
        *,
        kinds: Iterable[str] | None = None,
        batch: int | None = None,
    ) -> int:
        """Hand stored events after ``after_seq`` to ``apply``, :data:`EVENT_BATCH` at a time.

        In seq order, optionally only ``kinds``; returns how many.  Only one
        batch is decoded at once and the store lock is let go between batches,
        so a session of 400 000 events neither sits in memory whole nor holds
        other readers off.  Synchronous: call it on a worker thread.
        """
        batch = int(batch or EVENT_BATCH)
        wanted = sorted(set(kinds)) if kinds is not None else None
        kind_sql = f" AND kind IN ({','.join('?' for _ in wanted)})" if wanted else ""
        seen = 0
        after = int(after_seq)
        while True:
            rows = self._query(
                f"SELECT * FROM events WHERE session_id = ? AND seq > ?{kind_sql}"
                " ORDER BY seq LIMIT ?",
                (session_id, after, *(wanted or ()), int(batch)),
            )
            if not rows:
                return seen
            apply([_event_dict(row) for row in rows])
            seen += len(rows)
            after = int(rows[-1]["seq"])
            if len(rows) < batch:
                return seen

    def replay_sync(
        self,
        session_id: str,
        after_seq: int,
        *,
        coalesce: bool = False,
        open_turn: str | None = None,
        limit: int | None = None,
        before_seq: int | None = None,
    ) -> tuple[list[dict[str, Any]], bool, int | None]:
        """What ``session.resume`` replays: the events after ``after_seq``.

        ``coalesce`` folds runs of fragments (:mod:`snowpea_core.session.replay`)
        while the log is read a batch at a time, so only the folded result is
        held.  ``limit`` keeps the newest ``limit`` events (counted after
        folding) and reads the log backwards only as far as they reach, so a
        400 000-event session costs what its last few thousand cost.

        Returns ``(events, more, first_seq)``: ``more`` is true when events
        after ``after_seq`` older than the replay were left out, and
        ``first_seq`` is the lowest stored seq the replay covers (``None`` when
        it is empty).  Synchronous: call it on a worker thread.

        ``before_seq`` (needs ``limit``) ends the window below that seq: the
        newest ``limit`` events with ``after_seq < seq < before_seq``, which is
        how ``session.events {beforeSeq}`` pages back from a replay's
        ``first_seq`` without reading anything newer.
        """
        from snowpea_core.session.replay import Coalescer

        if before_seq is not None and limit is None:
            raise ValueError("before_seq needs a limit")
        if limit is None:
            folder = Coalescer(open_turn=open_turn, fold=coalesce)
            folded: list[tuple[dict[str, Any], int]] = []
            self.fold_events_sync(
                session_id, after_seq, lambda batch: folded.extend(folder.feed(batch))
            )
            folded.extend(folder.finish())
            return [event for event, _ in folded], False, (folded[0][1] if folded else None)
        limit = max(1, int(limit))
        collected: list[dict[str, Any]] = []
        before: int | None = None if before_seq is None else int(before_seq)
        step = max(2 * limit, 256)
        while True:
            rows = self._query(
                "SELECT * FROM events WHERE session_id = ? AND seq > ?"
                + (" AND seq < ?" if before is not None else "")
                + " ORDER BY seq DESC LIMIT ?",
                (session_id, int(after_seq), *((before,) if before is not None else ()), step),
            )
            collected = [_event_dict(row) for row in reversed(rows)] + collected
            reached_start = len(rows) < step
            folder = Coalescer(open_turn=open_turn, fold=coalesce)
            folded = folder.feed(collected)
            # A window that ends below ``before_seq`` ends between runs, not in
            # the middle of one that may still be growing.
            folded.extend(folder.finish(closed=before_seq is not None))
            # Only the oldest folded event can be part of a run that reaches
            # further back; with more than ``limit`` of them it is never kept.
            if len(folded) > limit or reached_start:
                kept = folded[-limit:]
                return (
                    [event for event, _ in kept],
                    len(folded) > limit,
                    kept[0][1] if kept else None,
                )
            before = int(rows[-1]["seq"])
            step *= 2

    async def copy_events(self, source_id: str, target_id: str, up_to_seq: int) -> int:
        """Copy ``source_id``'s events up to ``up_to_seq`` into ``target_id`` (M17 2c).

        Same seq numbers: the target is new and empty.  Returns the highest seq copied.
        """

        await asyncio.to_thread(
            self._execute,
            "INSERT OR REPLACE INTO events "
            "(session_id, seq, kind, payload_json, ts, turn_id, step) "
            "SELECT ?, seq, kind, payload_json, ts, turn_id, step FROM events "
            "WHERE session_id = ? AND seq <= ?",
            (target_id, source_id, up_to_seq),
        )
        rows = await asyncio.to_thread(
            self._query, "SELECT MAX(seq) AS top FROM events WHERE session_id = ?", (target_id,)
        )
        return int(rows[0]["top"] or 0) if rows else 0

    async def events_page(
        self, session_id: str, after_seq: int, limit: int, *, up_to: int
    ) -> tuple[list[dict[str, Any]], bool]:
        """Up to ``limit`` events in ``(after_seq, up_to]``, and whether more follow."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT * FROM events WHERE session_id = ? AND seq > ? AND seq <= ? "
            "ORDER BY seq LIMIT ?",
            (session_id, after_seq, up_to, limit + 1),
        )
        events = [
            {
                "sessionId": row["session_id"],
                "seq": row["seq"],
                "kind": row["kind"],
                "payload": json.loads(row["payload_json"]),
                "ts": row["ts"],
                **_turn_fields(row),
            }
            for row in rows[:limit]
        ]
        return events, len(rows) > limit

    #: Event kinds that open and close a turn.  Only these are read back when
    #: looking for a turn a crash left open (CORE-dangling-turns).
    TURN_MARKERS = ("turn.started", "turn.done")

    def _open_turns(self, session_id: str | None) -> dict[str, list[str]]:
        """Turn ids that were started and never finished, per session.

        A crash or a ``kill -9`` leaves ``turn.started`` in the log with no
        ``turn.done`` after it, so every client that replays the history sees a
        turn that runs forever.  Matching is by turn id rather than by "what
        was the last marker": ``flush_queued_turns`` writes ``turn.done`` for
        dropped prompts *while* the real turn is still running, so the last
        marker in the log is not always the running turn's.

        Called with :attr:`_lock` held.  For every session at once (daemon
        start) with the ``(session_id, kind, seq)`` index in place, it reads
        each stored session's markers through the index; without it, one scan
        of the whole log (a 2 GB read on a long-used home).
        """
        kind_index = EVENT_INDEXES[0][0]
        if session_id is None and all(
            name != kind_index for name, _ in self._missing_indexes_locked()
        ):
            found: dict[str, list[str]] = {}
            ids = [str(row["id"]) for row in self._conn.execute("SELECT id FROM sessions")]
            for sid in ids:
                found.update(self._open_turns(sid))
            return found
        sql = (
            "SELECT session_id, seq, kind, payload_json FROM events"
            " WHERE kind IN (?, ?)"
        )
        params: tuple[Any, ...] = self.TURN_MARKERS
        if session_id is not None:
            sql += " AND session_id = ?"
            params = (*params, session_id)
        # ``+seq``: sorted after the read, so SQLite seeks the two kinds on the
        # (session_id, kind, seq) index instead of walking the session's whole
        # log in seq order.
        sql += " ORDER BY session_id, +seq"
        open_turns: dict[str, list[str]] = {}
        for row in self._conn.execute(sql, params):
            try:
                payload = json.loads(row["payload_json"])
            except (TypeError, ValueError):  # pragma: no cover - a corrupt row
                continue
            turn_id = str(payload.get("turnId") or "")
            if not turn_id:
                continue
            pending = open_turns.setdefault(str(row["session_id"]), [])
            if row["kind"] == "turn.started":
                if turn_id not in pending:
                    pending.append(turn_id)
            elif turn_id in pending:
                pending.remove(turn_id)
        return {key: value for key, value in open_turns.items() if value}

    def _repair(self, session_id: str | None, ts: str) -> list[dict[str, Any]]:
        """Append a synthetic ``turn.done`` for every turn left open."""
        written: list[dict[str, Any]] = []
        with self._lock:
            if self._closed:
                raise StoreClosed("session store is closed")
            for sid, turn_ids in self._open_turns(session_id).items():
                row = self._conn.execute(
                    "SELECT MAX(seq) AS m FROM events WHERE session_id = ?", (sid,)
                ).fetchone()
                seq = int(row["m"] or 0)
                for turn_id in turn_ids:
                    seq += 1
                    payload = {
                        "turnId": turn_id,
                        "reason": "interrupted",
                        "synthetic": True,
                    }
                    self._conn.execute(
                        "INSERT OR REPLACE INTO events"
                        " (session_id, seq, kind, payload_json, ts) VALUES (?, ?, ?, ?, ?)",
                        (sid, seq, "turn.done", json.dumps(payload), ts),
                    )
                    written.append(
                        {
                            "sessionId": sid,
                            "seq": seq,
                            "kind": "turn.done",
                            "payload": payload,
                            "ts": ts,
                        }
                    )
            self._conn.commit()
        return written

    async def repair_dangling_turns(
        self, session_id: str | None = None, *, ts: str | None = None
    ) -> list[dict[str, Any]]:
        """Close turns a crash left open; returns the events it wrote.

        Called once when the daemon starts (so every stored thread is
        consistent before any client connects) and again for one session in
        :meth:`SessionManager.restore`, for a thread whose row was written
        after that scan.  Idempotent: a repaired turn has a ``turn.done`` and
        is no longer open (CORE-dangling-turns).
        """
        from snowpea_core.config.paths import utc_now

        return await asyncio.to_thread(self._repair, session_id, ts or utc_now())

    async def max_seq(self, session_id: str) -> int:
        rows = await asyncio.to_thread(
            self._query, "SELECT MAX(seq) AS m FROM events WHERE session_id = ?", (session_id,)
        )
        value = rows[0]["m"] if rows else None
        return int(value) if value is not None else 0

    async def last_events(self, session_ids: list[str]) -> dict[str, tuple[int, str]]:
        """``{sessionId: (last seq, its ts)}`` for many sessions at once (1.55.0).

        One statement per 500 ids; each session's newest event is one seek
        backwards on the ``(session_id, seq)`` key.  A ``GROUP BY session_id``
        here walked every key of every session (10.7 s on a 3 M-event log,
        field report 2026-12-08).
        """
        out: dict[str, tuple[int, str]] = {}
        ids = [str(item) for item in dict.fromkeys(session_ids)]
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            values = ",".join("(?)" for _ in chunk)
            rows = await asyncio.to_thread(
                self._query,
                f"WITH ids(sid) AS (VALUES {values}) SELECT ids.sid AS sid, e.seq AS seq,"
                " e.ts AS ts FROM ids JOIN events e ON e.session_id = ids.sid AND e.seq ="
                " (SELECT seq FROM events WHERE session_id = ids.sid ORDER BY seq DESC LIMIT 1)",
                tuple(chunk),
            )
            for row in rows:
                out[str(row["sid"])] = (int(row["seq"]), str(row["ts"]))
        return out

    # -- messages ------------------------------------------------------
    async def append_message(self, session_id: str, idx: int, role: str, content: Any) -> None:
        await asyncio.to_thread(
            self._execute,
            "INSERT OR REPLACE INTO messages (session_id, idx, role, content_json)"
            " VALUES (?, ?, ?, ?)",
            (session_id, idx, role, json.dumps(content)),
        )

    async def append_messages(
        self, session_id: str, start_idx: int, messages: list[dict[str, Any]]
    ) -> None:
        """Atomically append new provider-history rows for one session."""

        if not messages:
            return

        def append() -> None:
            with self._lock:
                if self._closed:
                    raise StoreClosed("session store is closed")
                self._conn.executemany(
                    "INSERT OR REPLACE INTO messages (session_id, idx, role, content_json)"
                    " VALUES (?, ?, ?, ?)",
                    [
                        (session_id, start_idx + offset, item["role"], json.dumps(item["content"]))
                        for offset, item in enumerate(messages)
                    ],
                )
                self._conn.commit()

        await asyncio.to_thread(append)

    async def replace_messages(self, session_id: str, messages: list[dict[str, Any]]) -> None:
        """Atomically replace the resumable provider history for one session."""

        def replace() -> None:
            with self._lock:
                if self._closed:
                    raise StoreClosed("session store is closed")
                self._conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
                self._conn.executemany(
                    "INSERT INTO messages (session_id, idx, role, content_json)"
                    " VALUES (?, ?, ?, ?)",
                    [
                        (session_id, index, item["role"], json.dumps(item["content"]))
                        for index, item in enumerate(messages)
                    ],
                )
                self._conn.commit()

        await asyncio.to_thread(replace)

    async def messages(self, session_id: str) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._query,
            "SELECT role, content_json FROM messages WHERE session_id = ? ORDER BY idx",
            (session_id,),
        )
        return [{"role": row["role"], "content": json.loads(row["content_json"])} for row in rows]

    # -- site memory (protocol 1.9.0) ----------------------------------
    # One row per (browser profile, origin, page type).  ``entry_json`` is the
    # whole wire entry; the other columns repeat what retention, eviction and
    # listing filter on, and every write rewrites both together.

    def _locked(self, work: Callable[[sqlite3.Connection], Any]) -> Any:
        with self._lock:
            if self._closed:
                raise StoreClosed("session store is closed")
            try:
                result = work(self._conn)
            except BaseException:
                self._conn.rollback()
                raise
            self._conn.commit()
            return result

    @staticmethod
    def _write_site_row(conn: sqlite3.Connection, profile: str, entry: dict[str, Any]) -> None:
        # ``_lastSuccess`` is a column only; it never reaches the wire entry.
        last_success = entry.pop("_lastSuccess")
        conn.execute(
            "INSERT OR REPLACE INTO site_entries (entry_id, profile, origin, page_type,"
            " entry_json, last_verified, last_success, failure_count, stale)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry["entryId"],
                profile,
                entry["origin"],
                entry["pageType"],
                json.dumps(entry),
                entry["lastVerified"],
                last_success,
                int(entry["failureCount"]),
                int(bool(entry["stale"])),
            ),
        )

    async def site_sweep(
        self, profile: str, unverified_before: str, no_success_before: str, failures: int
    ) -> int:
        """Drop a profile's expired entries: unverified too long, or stale and failing."""
        return int(
            await asyncio.to_thread(
                self._locked,
                lambda conn: conn.execute(
                    "DELETE FROM site_entries WHERE profile = ? AND (last_verified < ?"
                    " OR (stale = 1 AND failure_count >= ? AND last_success < ?))",
                    (profile, unverified_before, failures, no_success_before),
                ).rowcount,
            )
        )

    async def site_entries(self, profile: str, origin: str) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._query,
            "SELECT entry_json FROM site_entries WHERE profile = ? AND origin = ?",
            (profile, origin),
        )
        return [json.loads(row["entry_json"]) for row in rows]

    async def site_put(
        self,
        profile: str,
        origin: str,
        page_type: str,
        build: Callable[[dict[str, Any] | None], dict[str, Any]],
        *,
        max_per_origin: int,
        max_origins: int,
    ) -> tuple[dict[str, Any], bool, list[str]]:
        """Upsert by (profile, origin, page type) in one transaction.

        ``build(existing)`` returns the entry to store, with a private
        ``_lastSuccess``; it may raise to refuse.  A new page type on a full
        origin raises :class:`OverflowError`; a new origin past
        ``max_origins`` evicts the least recently verified origins first.
        Returns ``(entry, created, evicted_origins)``.
        """

        def work(conn: sqlite3.Connection) -> tuple[dict[str, Any], bool, list[str]]:
            row = conn.execute(
                "SELECT entry_json FROM site_entries"
                " WHERE profile = ? AND origin = ? AND page_type = ?",
                (profile, origin, page_type),
            ).fetchone()
            existing = json.loads(row["entry_json"]) if row is not None else None
            evicted: list[str] = []
            if existing is None:
                count = conn.execute(
                    "SELECT COUNT(*) AS n FROM site_entries WHERE profile = ? AND origin = ?",
                    (profile, origin),
                ).fetchone()["n"]
                if count >= max_per_origin:
                    raise OverflowError(f"{origin} already has {count} entries")
                if count == 0:
                    others = conn.execute(
                        "SELECT origin, MAX(last_verified) AS lv FROM site_entries"
                        " WHERE profile = ? GROUP BY origin ORDER BY lv ASC, origin ASC",
                        (profile,),
                    ).fetchall()
                    excess = len(others) + 1 - max_origins
                    evicted = [str(r["origin"]) for r in others[: max(excess, 0)]]
                    for gone in evicted:
                        conn.execute(
                            "DELETE FROM site_entries WHERE profile = ? AND origin = ?",
                            (profile, gone),
                        )
                        conn.execute(
                            "DELETE FROM site_playbooks WHERE profile = ? AND origin = ?",
                            (profile, gone),
                        )
            entry = build(existing)
            self._write_site_row(conn, profile, entry)
            return entry, existing is None, evicted

        return await asyncio.to_thread(self._locked, work)

    async def site_update(
        self,
        profile: str,
        origin: str,
        entry_id: str,
        change: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Rewrite one entry through ``change`` (which sets ``_lastSuccess``)."""

        def work(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT entry_json, last_success FROM site_entries"
                " WHERE profile = ? AND origin = ? AND entry_id = ?",
                (profile, origin, entry_id),
            ).fetchone()
            if row is None:
                return None
            entry = json.loads(row["entry_json"])
            entry["_lastSuccess"] = row["last_success"]
            entry = change(entry)
            self._write_site_row(conn, profile, entry)
            return entry

        return await asyncio.to_thread(self._locked, work)

    async def site_list(
        self, profile: str, origin: str | None, after: str | None, limit: int
    ) -> list[dict[str, Any]]:
        """Per-origin counts for one profile, by origin, after ``after``."""
        sql = (
            "SELECT origin, COUNT(*) AS entries, MAX(last_verified) AS last_verified,"
            " SUM(stale) AS stale, SUM(failure_count) AS failure_count,"
            " SUM(json_extract(entry_json, '$.successCount')) AS success_count,"
            # Page types match [a-z0-9-], so a comma cannot occur inside one.
            " GROUP_CONCAT(page_type, ',') AS page_types"
            " FROM site_entries WHERE profile = ?"
        )
        params: list[Any] = [profile]
        if origin is not None:
            sql += " AND origin = ?"
            params.append(origin)
        if after is not None:
            sql += " AND origin > ?"
            params.append(after)
        sql += " GROUP BY origin ORDER BY origin LIMIT ?"
        params.append(int(limit))
        rows = await asyncio.to_thread(self._query, sql, tuple(params))
        return [dict(row) for row in rows]

    async def site_delete(self, profile: str, origin: str, entry_id: str | None) -> int:
        sql = "DELETE FROM site_entries WHERE profile = ? AND origin = ?"
        params: tuple[Any, ...] = (profile, origin)
        if entry_id is not None:
            sql += " AND entry_id = ?"
            params = (*params, entry_id)

        def work(conn: sqlite3.Connection) -> int:
            removed = max(conn.execute(sql, params).rowcount, 0)
            if entry_id is None:
                # Forgetting a site forgets that it was visited, counts and
                # playbooks included.
                conn.execute(
                    "DELETE FROM site_counts WHERE profile = ? AND origin = ?", (profile, origin)
                )
                conn.execute(
                    "DELETE FROM site_playbooks WHERE profile = ? AND origin = ?",
                    (profile, origin),
                )
            return removed

        return int(await asyncio.to_thread(self._locked, work))

    # -- typed playbooks (1.38.0) ----------------------------------------
    async def playbook_sweep(self, profile: str, unverified_before: str) -> int:
        """Drop a profile's playbooks nobody verified or changed for too long."""
        return int(
            await asyncio.to_thread(
                self._locked,
                lambda conn: conn.execute(
                    "DELETE FROM site_playbooks WHERE profile = ? AND last_verified < ?",
                    (profile, unverified_before),
                ).rowcount,
            )
        )

    async def playbooks(
        self, profile: str, origin: str, name: str | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT playbook_json FROM site_playbooks WHERE profile = ? AND origin = ?"
        params: tuple[Any, ...] = (profile, origin)
        if name is not None:
            sql += " AND name = ?"
            params = (*params, name)
        rows = await asyncio.to_thread(self._query, sql + " ORDER BY name", params)
        return [json.loads(row["playbook_json"]) for row in rows]

    async def playbook_counts(self, profile: str) -> dict[str, int]:
        rows = await asyncio.to_thread(
            self._query,
            "SELECT origin, COUNT(*) AS n FROM site_playbooks WHERE profile = ? GROUP BY origin",
            (profile,),
        )
        return {str(row["origin"]): int(row["n"]) for row in rows}

    @staticmethod
    def _write_playbook(conn: sqlite3.Connection, profile: str, playbook: dict[str, Any]) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO site_playbooks (playbook_id, profile, origin, name,"
            " playbook_json, last_verified) VALUES (?, ?, ?, ?, ?, ?)",
            (
                playbook["id"],
                profile,
                playbook["origin"],
                playbook["name"],
                json.dumps(playbook, ensure_ascii=False),
                playbook["updatedAt"],
            ),
        )

    async def playbook_put(
        self,
        profile: str,
        origin: str,
        name: str,
        build: Callable[[dict[str, Any] | None], dict[str, Any]],
        *,
        max_per_origin: int,
        max_origins: int,
    ) -> tuple[dict[str, Any], bool]:
        """Upsert by (profile, origin, name) in one transaction.

        ``build(existing)`` returns the playbook to store and may raise to
        refuse.  A new name on a full origin raises :class:`OverflowError`
        ("playbooks"), and so does a first playbook for an origin past
        ``max_origins`` ("origins").
        """

        def work(conn: sqlite3.Connection) -> tuple[dict[str, Any], bool]:
            row = conn.execute(
                "SELECT playbook_json FROM site_playbooks"
                " WHERE profile = ? AND origin = ? AND name = ?",
                (profile, origin, name),
            ).fetchone()
            existing = json.loads(row["playbook_json"]) if row is not None else None
            if existing is None:
                count = conn.execute(
                    "SELECT COUNT(*) AS n FROM site_playbooks WHERE profile = ? AND origin = ?",
                    (profile, origin),
                ).fetchone()["n"]
                if count >= max_per_origin:
                    raise OverflowError("playbooks")
                if count == 0:
                    origins = conn.execute(
                        "SELECT COUNT(DISTINCT origin) AS n FROM site_playbooks WHERE profile = ?",
                        (profile,),
                    ).fetchone()["n"]
                    if origins >= max_origins:
                        raise OverflowError("origins")
            playbook = build(existing)
            self._write_playbook(conn, profile, playbook)
            return playbook, existing is None

        return await asyncio.to_thread(self._locked, work)

    async def playbook_update(
        self,
        profile: str,
        origin: str,
        playbook_id: str,
        change: Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Rewrite one playbook through ``change(playbook, siblings)``; ``None`` when absent."""

        def work(conn: sqlite3.Connection) -> dict[str, Any] | None:
            rows = conn.execute(
                "SELECT playbook_json FROM site_playbooks WHERE profile = ? AND origin = ?",
                (profile, origin),
            ).fetchall()
            everyone = [json.loads(row["playbook_json"]) for row in rows]
            current = next((p for p in everyone if p["id"] == playbook_id), None)
            if current is None:
                return None
            siblings = [p for p in everyone if p["id"] != playbook_id]
            before = current["name"]
            changed = change(current, siblings)
            if changed["name"] != before:
                conn.execute(
                    "DELETE FROM site_playbooks WHERE playbook_id = ?", (playbook_id,)
                )
            self._write_playbook(conn, profile, changed)
            return changed

        return await asyncio.to_thread(self._locked, work)

    async def playbook_delete(self, profile: str, origin: str, playbook_id: str | None) -> int:
        sql = "DELETE FROM site_playbooks WHERE profile = ? AND origin = ?"
        params: tuple[Any, ...] = (profile, origin)
        if playbook_id is not None:
            sql += " AND playbook_id = ?"
            params = (*params, playbook_id)
        return int(
            await asyncio.to_thread(
                self._locked, lambda conn: max(conn.execute(sql, params).rowcount, 0)
            )
        )

    async def site_count(self, profile: str, origin: str, day: str, *metrics: str) -> None:
        """Add one to each of ``metrics`` for (profile, origin, day) (1.27.0)."""

        def work(conn: sqlite3.Connection) -> None:
            for metric in metrics:
                conn.execute(
                    "INSERT INTO site_counts (profile, origin, day, metric, n)"
                    " VALUES (?, ?, ?, ?, 1)"
                    " ON CONFLICT (profile, origin, day, metric) DO UPDATE SET n = n + 1",
                    (profile, origin, day, metric),
                )

        await asyncio.to_thread(self._locked, work)

    async def site_counts(
        self, profile: str, origin: str | None, since_day: str, *, keep_after: str
    ) -> list[sqlite3.Row]:
        """Counts per (origin, metric) from ``since_day`` on; drops days before ``keep_after``."""
        sql = (
            "SELECT origin, metric, SUM(n) AS n FROM site_counts"
            " WHERE profile = ? AND day >= ?"
        )
        params: tuple[Any, ...] = (profile, since_day)
        if origin is not None:
            sql += " AND origin = ?"
            params = (*params, origin)
        sql += " GROUP BY origin, metric ORDER BY origin"

        def work(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            conn.execute("DELETE FROM site_counts WHERE day < ?", (keep_after,))
            return list(conn.execute(sql, params).fetchall())

        return list(await asyncio.to_thread(self._locked, work))

    def close(self) -> None:
        """Idempotent: a second call (e.g. from a double ``Daemon.stop``) is a no-op."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()


__all__ = ["SCHEMA", "SESSION_COLUMNS", "Store", "StoreClosed"]
