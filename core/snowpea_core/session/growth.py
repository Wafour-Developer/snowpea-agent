"""Keeping ``state.db`` from growing without bound (opt-in; scale audit 2026-12-08).

A long-used home's event log is mostly streaming fragments: one
``message.delta`` or ``message.reasoning`` event per few characters the model
produced (a field PC held 3 M events in a 2.18 GB state.db, one session alone
409,875).  Three tools, each off unless the person turns it on:

* **Fragment retention** (``storage.fragmentRetentionDays``): in every turn
  that finished more than N days ago, each run of fragments (same kind, turn
  and step, nothing else between them) becomes the one event a
  ``session.resume {coalesce}`` replay would have sent for it: the run's text
  joined, stored at the run's last seq.  Nothing a person sees changes; a
  client that replays without coalescing gets the same text in fewer pieces.
* **Subagent compaction** (``storage.subagentCompactionDays``): a subagent
  session closed more than N days ago gets the same folding for all of its
  finished turns, and its provider history (``messages``, what the model would
  be sent if the subagent were ever continued) is dropped; its transcript
  stays.  A session whose only typed prompt lives in that history (one from
  before ``message.user``) keeps it.
* **VACUUM on demand**: deleted rows leave free pages inside the file;
  ``VACUUM`` gives them back to the disk.  Only when asked, only when no turn
  runs, and only with room for the copy SQLite writes.

Every operation has a dry run that reports what it would free.  All of the
work runs on a worker thread, a few hundred folds per transaction, so the
store lock is let go between them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from snowpea_core.session.store import Store, StoreClosed

log = logging.getLogger("snowpea.session.growth")

#: Kinds a run of which folds into one event (as in ``session/replay.py``).
FRAGMENTS = ("message.delta", "message.reasoning")
#: Folds written per transaction.
APPLY_CHUNK = 500
#: Room VACUUM needs beyond the database itself (its temporary copy and WAL).
VACUUM_MARGIN = 64 * 1024 * 1024
#: First maintenance pass after the daemon starts, and the retry while busy.
FIRST_PASS_DELAY_SEC = 600.0
BUSY_RETRY_SEC = 600.0


@dataclass
class Fold:
    """One run of fragments: kept at ``last_seq`` with ``payload``; ``first..last-1`` go."""

    first_seq: int
    last_seq: int
    payload_json: str
    removed: int
    freed_bytes: int


@dataclass
class CompactReport:
    """What a compaction did, or (``dryRun``) would do."""

    dryRun: bool = True
    sessions: int = 0
    runs: int = 0
    eventsRemoved: int = 0
    bytesFreed: int = 0
    messagesRemoved: int = 0
    messageBytesFreed: int = 0
    skippedLive: int = 0
    seconds: float = 0.0
    sessionIds: list[str] = field(default_factory=list)

    def wire(self) -> dict[str, Any]:
        out = dict(self.__dict__)
        out["seconds"] = round(self.seconds, 3)
        out["sessionIds"] = self.sessionIds[:50]
        return out


def cutoff(days: int, now: datetime | None = None) -> str:
    """The ISO time ``days`` before ``now``, in the store's ``...Z`` format."""
    moment = (now or datetime.now(UTC)) - timedelta(days=int(days))
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _turn_of(event: dict[str, Any]) -> str | None:
    turn = event.get("turnId")
    if turn is None:
        turn = (event.get("payload") or {}).get("turnId")
    return None if turn is None else str(turn)


def finished_turns(store: Store, session_id: str, before: str | None) -> set[str]:
    """Turn ids of ``session_id`` with a ``turn.done`` (before ``before`` when given)."""
    sql = "SELECT turn_id, payload_json, ts FROM events WHERE session_id = ? AND kind = 'turn.done'"
    params: tuple[Any, ...] = (session_id,)
    if before is not None:
        sql += " AND ts < ?"
        params = (*params, before)
    out: set[str] = set()
    for row in store._query(sql, params):  # noqa: SLF001 - the store's own reader
        turn = row["turn_id"]
        if turn is None:
            try:
                turn = (json.loads(row["payload_json"]) or {}).get("turnId")
            except (TypeError, ValueError, AttributeError):
                turn = None
        if turn:
            out.add(str(turn))
    return out


#: Rough per-row bytes besides the payload: record header, integers and
#: b-tree cell overhead (measured: 1.87 M folded rows freed about 210 bytes
#: each on the synthetic home, VACUUM included).
ROW_OVERHEAD = 48


def _row_bytes(session_id: str, event: dict[str, Any]) -> int:
    """About what one stored event costs besides its payload: the row and its
    three index entries (session id in each, kind in two)."""
    return (
        3 * len(session_id)
        + 2 * len(str(event.get("kind") or ""))
        + len(str(event.get("ts") or ""))
        + len(str(event.get("turnId") or ""))
        + ROW_OVERHEAD
    )


def plan_folds(store: Store, session_id: str, turns: set[str]) -> list[Fold]:
    """The runs of fragments in ``turns`` that would fold, in seq order.

    The same rule as :class:`snowpea_core.session.replay.Coalescer`: a run is
    consecutive events of one fragment kind with the same turn and step;
    any other event between them ends it.  Runs are consecutive in seq, so
    ``first_seq <= seq < last_seq`` names exactly the events that go.
    """
    if not turns:
        return []
    folds: list[Fold] = []
    run: list[dict[str, Any]] = []

    def close() -> None:
        if len(run) > 1:
            tail = run[-1]
            payload = dict(tail.get("payload") or {})
            payload["text"] = "".join(
                str((event.get("payload") or {}).get("text") or "") for event in run
            )
            merged = json.dumps(payload)
            # The text moves into the kept row; what goes is each other row's
            # JSON wrapping and its row and index entries.
            freed = sum(
                len(json.dumps(event.get("payload"))) + _row_bytes(session_id, event)
                for event in run[:-1]
            ) - (len(merged) - len(json.dumps(tail.get("payload"))))
            folds.append(Fold(int(run[0]["seq"]), int(tail["seq"]), merged, len(run) - 1,
                              max(freed, 0)))
        run.clear()

    def take(batch: list[dict[str, Any]]) -> None:
        for event in batch:
            kind = event.get("kind")
            foldable = kind in FRAGMENTS and _turn_of(event) in turns
            if run and not (
                foldable
                and kind == run[0].get("kind")
                and _turn_of(event) == _turn_of(run[0])
                and event.get("step") == run[0].get("step")
            ):
                close()
            if foldable:
                run.append(event)

    store.fold_events_sync(session_id, 0, take)
    close()
    return folds


def apply_folds(store: Store, session_id: str, folds: list[Fold]) -> int:
    """Write ``folds``; a few hundred per transaction.  Returns the events removed."""
    removed = 0
    for start in range(0, len(folds), APPLY_CHUNK):
        chunk = folds[start : start + APPLY_CHUNK]

        def work(conn: Any, chunk: list[Fold] = chunk) -> int:
            gone = 0
            for fold in chunk:
                # Only when the kept row is still the fragment it was planned
                # from: a session deleted or rewritten meanwhile is left alone.
                cursor = conn.execute(
                    "UPDATE events SET payload_json = ? WHERE session_id = ? AND seq = ?"
                    " AND kind IN (?, ?)",
                    (fold.payload_json, session_id, fold.last_seq, *FRAGMENTS),
                )
                if cursor.rowcount != 1:
                    continue
                gone += max(conn.execute(
                    "DELETE FROM events WHERE session_id = ? AND seq >= ? AND seq < ?"
                    " AND kind IN (?, ?)",
                    (session_id, fold.first_seq, fold.last_seq, *FRAGMENTS),
                ).rowcount, 0)
            return gone

        removed += int(store._locked(work))  # noqa: SLF001 - one transaction per chunk
    return removed


def _history_size(store: Store, session_id: str) -> tuple[int, int]:
    rows = store._query(  # noqa: SLF001
        "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(content_json)), 0) AS b FROM messages"
        " WHERE session_id = ?",
        (session_id,),
    )
    return (int(rows[0]["n"]), int(rows[0]["b"])) if rows else (0, 0)


def _has_user_event(store: Store, session_id: str) -> bool:
    return bool(store._query(  # noqa: SLF001
        "SELECT 1 FROM events WHERE session_id = ? AND kind = 'message.user' LIMIT 1",
        (session_id,),
    ))


def compact_sync(
    store: Store,
    *,
    fragment_days: int | None = None,
    subagent_days: int | None = None,
    dry_run: bool = True,
    skip: set[str] | frozenset[str] = frozenset(),
    now: datetime | None = None,
) -> CompactReport:
    """Fragment retention and/or subagent compaction over the whole store.

    ``skip``: live session ids, left alone (their log may still be growing).
    Synchronous: call it on a worker thread.
    """
    started = time.monotonic()
    report = CompactReport(dryRun=dry_run)
    if not fragment_days and not subagent_days:
        return report
    sessions = store._query(  # noqa: SLF001
        "SELECT id, kind, closed_at FROM sessions ORDER BY created_at", ()
    )
    fragment_before = cutoff(fragment_days, now) if fragment_days else None
    subagent_before = cutoff(subagent_days, now) if subagent_days else None
    for row in sessions:
        session_id = str(row["id"])
        old_subagent = (
            subagent_before is not None
            and (row["kind"] or "chat") == "subagent"
            and row["closed_at"] is not None
            and str(row["closed_at"]) < subagent_before
        )
        if not old_subagent and fragment_before is None:
            continue
        if session_id in skip:
            report.skippedLive += 1
            continue
        turns = finished_turns(store, session_id, None if old_subagent else fragment_before)
        folds = plan_folds(store, session_id, turns)
        history = (0, 0)
        if old_subagent and _has_user_event(store, session_id):
            history = _history_size(store, session_id)
        if not folds and not history[0]:
            continue
        report.sessions += 1
        if len(report.sessionIds) < 50:
            report.sessionIds.append(session_id)
        report.runs += len(folds)
        report.bytesFreed += sum(fold.freed_bytes for fold in folds)
        report.messagesRemoved += history[0]
        report.messageBytesFreed += history[1]
        if dry_run:
            report.eventsRemoved += sum(fold.removed for fold in folds)
            continue
        report.eventsRemoved += apply_folds(store, session_id, folds)
        if history[0]:
            store._locked(  # noqa: SLF001
                lambda conn, sid=session_id: conn.execute(
                    "DELETE FROM messages WHERE session_id = ?", (sid,)
                )
            )
    report.seconds = time.monotonic() - started
    if not dry_run and report.sessions:
        log.info(
            "compacted %d session(s): %d fragment runs folded, %d events and %d history rows"
            " removed (%.1f MB inside state.db; VACUUM returns it to the disk)",
            report.sessions, report.runs, report.eventsRemoved, report.messagesRemoved,
            (report.bytesFreed + report.messageBytesFreed) / 1e6,
        )
    return report


# ---------------------------------------------------------------------------
# size and VACUUM
# ---------------------------------------------------------------------------


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def stats_sync(store: Store) -> dict[str, Any]:
    """Sizes and counts of the store (``storage.stats``)."""
    db = store.path
    page_size = int(store._query("PRAGMA page_size", ())[0][0])  # noqa: SLF001
    free_pages = int(store._query("PRAGMA freelist_count", ())[0][0])  # noqa: SLF001
    counts = store._query(  # noqa: SLF001
        "SELECT (SELECT COUNT(*) FROM sessions) AS sessions,"
        " (SELECT COUNT(*) FROM sessions WHERE kind = 'subagent') AS subagents,"
        " (SELECT COUNT(*) FROM events) AS events,"
        " (SELECT COUNT(*) FROM messages) AS messages",
        (),
    )[0]
    return {
        "path": str(db),
        "dbBytes": _size(db),
        "walBytes": _size(db.with_name(db.name + "-wal")),
        "freeBytes": page_size * free_pages,
        "diskFreeBytes": shutil.disk_usage(db.parent).free,
        "sessions": int(counts["sessions"]),
        "subagentSessions": int(counts["subagents"]),
        "events": int(counts["events"]),
        "messages": int(counts["messages"]),
    }


def vacuum_room(store: Store) -> tuple[bool, int, int]:
    """``(enough, needed, available)`` bytes for a VACUUM of ``store``.

    SQLite writes a temporary copy of the database (in the temp folder) and,
    in WAL mode, the rebuilt pages through the WAL next to it.  When both
    are on one disk it must hold both.
    """
    db = _size(store.path) + _size(store.path.with_name(store.path.name + "-wal"))
    here = shutil.disk_usage(store.path.parent)
    temp_dir = Path(tempfile.gettempdir())
    try:
        temp = shutil.disk_usage(temp_dir)
        same = temp_dir.stat().st_dev == store.path.parent.stat().st_dev
    except OSError:
        temp, same = here, True
    if same:
        need = 2 * db + VACUUM_MARGIN
        return here.free >= need, need, here.free
    need = db + VACUUM_MARGIN
    available = min(here.free, temp.free)
    return here.free >= need and temp.free >= need, need, available


def vacuum_sync(store: Store, *, dry_run: bool = True) -> dict[str, Any]:
    """``VACUUM`` the store (``storage.vacuum``); the dry run only reports.

    Holds the store lock for the whole rebuild, so the caller runs it only
    while no turn is running.  Refused (``ran`` false, ``reason``) without the
    room :func:`vacuum_room` asks for.
    """
    before = stats_sync(store)
    enough, need, available = vacuum_room(store)
    out: dict[str, Any] = {
        "dryRun": dry_run,
        "ran": False,
        "dbBytes": before["dbBytes"],
        "walBytes": before["walBytes"],
        "freeBytes": before["freeBytes"],
        "neededBytes": need,
        "availableBytes": available,
        "reason": None,
    }
    if not enough:
        out["reason"] = "not_enough_disk"
        return out
    if dry_run:
        return out
    started = time.monotonic()
    with store._lock:  # noqa: SLF001 - nothing else may use the connection meanwhile
        if store._closed:  # noqa: SLF001
            raise StoreClosed("session store is closed")
        conn = store._conn  # noqa: SLF001
        conn.commit()
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    after = stats_sync(store)
    out.update(ran=True, afterBytes=after["dbBytes"], seconds=round(time.monotonic() - started, 3))
    log.info("state.db vacuumed: %.1f MB -> %.1f MB in %.1f s", before["dbBytes"] / 1e6,
             after["dbBytes"] / 1e6, out["seconds"])
    return out


# ---------------------------------------------------------------------------
# the daemon's periodic pass
# ---------------------------------------------------------------------------


def configured(settings: Any) -> tuple[int | None, int | None, float]:
    """``(fragmentRetentionDays, subagentCompactionDays, interval hours)`` from settings."""
    storage = getattr(settings, "storage", None)

    def days(name: str) -> int | None:
        value = getattr(storage, name, None)
        try:
            number = int(value) if value is not None else None
        except (TypeError, ValueError):
            return None
        return number if number and number > 0 else None

    try:
        hours = float(getattr(storage, "maintenanceIntervalHours", 24) or 24)
    except (TypeError, ValueError):
        hours = 24.0
    return days("fragmentRetentionDays"), days("subagentCompactionDays"), max(hours, 1.0)


def busy(core: Any) -> bool:
    """Whether any live session has a turn running."""
    sessions = getattr(core, "sessions", None)
    if sessions is None:
        return False
    try:
        return any(getattr(s, "current_turn", None) is not None for s in sessions.all())
    except Exception:  # noqa: BLE001 - unknown means busy
        return True


def live_ids(core: Any) -> set[str]:
    sessions = getattr(core, "sessions", None)
    try:
        return {str(s.id) for s in sessions.all()} if sessions is not None else set()
    except Exception:  # noqa: BLE001
        return set()


async def maintenance_loop(core: Any, *, first_delay: float = FIRST_PASS_DELAY_SEC) -> None:
    """Run the configured compaction now and then, only while idle (never VACUUM)."""
    delay = first_delay
    while True:
        await asyncio.sleep(delay)
        fragment_days, subagent_days, hours = configured(getattr(core, "settings", None))
        delay = hours * 3600.0
        store = getattr(core, "store", None)
        if store is None or (not fragment_days and not subagent_days):
            continue
        if busy(core):
            delay = BUSY_RETRY_SEC
            continue
        try:
            await asyncio.to_thread(
                compact_sync, store, fragment_days=fragment_days, subagent_days=subagent_days,
                dry_run=False, skip=live_ids(core),
            )
        except StoreClosed:
            return
        except Exception:  # noqa: BLE001 - maintenance must never stop the daemon
            log.warning("state.db maintenance failed", exc_info=True)


__all__ = [
    "CompactReport",
    "Fold",
    "apply_folds",
    "compact_sync",
    "configured",
    "cutoff",
    "finished_turns",
    "maintenance_loop",
    "plan_folds",
    "stats_sync",
    "vacuum_room",
    "vacuum_sync",
]
