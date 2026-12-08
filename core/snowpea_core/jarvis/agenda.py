"""Jarvis's agenda and append-only item history in the daemon's private home."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from snowpea_core.jarvis import tool_profiles, watch_spec
from snowpea_core.jarvis.clock import Clock, iso, parse_iso
from snowpea_core.server.protocol import (
    AgendaActor,
    AgendaHistoryEntry,
    AgendaItem,
    AgendaOperation,
    AgendaSource,
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisAgendaListParams,
    JarvisAgendaUpdateParams,
)

OPEN_LIMIT = 50
DAILY_LIMIT = 20
REQUEST_LIMIT = 5
MIN_CHECK_DELAY = timedelta(minutes=10)
ID_LIMIT = 200
WATCH_LIMIT = 4000
CLOSED = ("done", "dropped")
JARVIS_SOURCES = ("jarvis", "loop", "request")
JARVIS_UPDATES = frozenset({"status", "dueAt", "nextCheckAt"})
#: Kept for older callers; :func:`snowpea_core.jarvis.tool_profiles.choose` decides
#: from the kind and the action (M90 §18.11.2).
TOOL_PROFILES = {"calendar": "read:calendar", "mail": "read:mail", "news": "search"}
#: Sources only Jarvis itself may use through its tools (§18.3).
JARVIS_OWN_SOURCES = "('jarvis', 'loop', 'request')"
#: Sources the server writes by deterministic sync and mirrors (§18.11): they do not
#: count toward Jarvis's caps and have their own (``OPEN_SOURCE_CAPS``).
SERVER_SOURCES = ("schedule", "briefing", "calendar", "mail", "news")
#: Sources whose items come from content other people wrote (§18.11.3): never actionable.
DERIVED_SOURCES = ("calendar", "mail", "news", "mcp")
DERIVED_ACTIONS = frozenset({"remind", "report", "follow_up", "ask_person", "digest", "prepare"})
OPEN_SOURCE_CAPS = {"calendar": 50, "mail": 30}
#: What a person-edited mirror still takes from the server.
MIRROR_SOURCES = ("schedule", "briefing")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agenda_items (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    kind TEXT NOT NULL,
    action TEXT NOT NULL,
    source TEXT NOT NULL,
    project TEXT,
    sessionId TEXT,
    status TEXT NOT NULL,
    dueAt TEXT,
    nextCheckAt TEXT,
    jobId TEXT,
    watch TEXT,
    tools TEXT NOT NULL,
    actionable INTEGER NOT NULL,
    createdAt TEXT NOT NULL,
    createdBy TEXT NOT NULL,
    editedAt TEXT NOT NULL,
    editedBy TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agenda_actor_created ON agenda_items(createdBy, createdAt);
CREATE TABLE IF NOT EXISTS agenda_history (
    seq INTEGER PRIMARY KEY,
    itemId TEXT NOT NULL REFERENCES agenda_items(id),
    entry TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agenda_history_item ON agenda_history(itemId, seq);
CREATE TABLE IF NOT EXISTS agenda_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def watch_key(watch: dict[str, Any] | None) -> str:
    """A watch's condition without what checking it learned (``state``)."""
    spec = {k: v for k, v in (watch or {}).items() if k != "state"}
    return json.dumps(spec, sort_keys=True, ensure_ascii=False)


def probe_refusal(watch: dict[str, Any] | None, actionable: bool, profile: str) -> str | None:
    """Why Jarvis's item may not carry this read probe (M90 review §6), or ``None``.

    A probe is an authenticated call out of the daemon: it needs an item that may
    act (never one made after reading untrusted content) and a tool profile that
    reads exactly that server (``read:<server>``, the profile of an ``mcp`` item).
    """
    try:
        cond = watch_spec.parse(watch)
    except watch_spec.WatchError:
        return None  # _normalize reports a malformed watch
    if not isinstance(cond, watch_spec.ProbeWatch):
        return None
    if not actionable:
        return ("an item made after reading untrusted content cannot call out: no read "
                "probe on it (ask the person to set one up)")
    try:
        kind, names = tool_profiles.parse(profile)
    except tool_profiles.ProfileError:
        kind, names = "none", []
    if kind != "read" or cond.server not in names:
        return (f"a read probe of {cond.server} needs an item whose tools read that server "
                f"(kind mcp gives read:{cond.server}); this one has {profile}")
    return None


@dataclass
class SyncOutcome:
    """What a server write to the agenda did (§18.11)."""

    item: AgendaItem | None
    what: Literal["created", "updated", "unchanged", "closed", "person_owned", "capped"]


class AgendaError(ValueError):
    """An agenda change was refused."""


class AgendaNotFound(AgendaError):
    """The item is missing or hidden from the caller."""


class AgendaStore:
    def __init__(
        self,
        path: Path,
        clock: Clock,
        *,
        resolve_project: Callable[[str], str | None],
        exposed: Callable[[str | None], bool],
    ) -> None:
        self.path = path
        self.clock = clock
        self._resolve_project = resolve_project
        self._exposed = exposed

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Set the permissions before SQLite can write data or create a journal.
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript(_SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(agenda_items)")}
            if "ref" not in columns:
                # An older store: the server's dedupe key for derived and mirrored items.
                db.execute("ALTER TABLE agenda_items ADD COLUMN ref TEXT")
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS agenda_ref ON agenda_items(ref) "
                "WHERE ref IS NOT NULL"
            )
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def _project(self, value: str) -> str:
        project = self._resolve_project(value)
        if project is None:
            raise AgendaError("unknown or ambiguous agenda project")
        return project

    def _item(self, db: sqlite3.Connection, row: sqlite3.Row) -> AgendaItem:
        values = dict(row)
        values.pop("ref", None)
        values["watch"] = json.loads(values["watch"]) if values["watch"] is not None else None
        history = db.execute(
            "SELECT entry FROM agenda_history WHERE itemId = ? ORDER BY seq", (row["id"],)
        )
        return AgendaItem.model_validate({
            **values,
            "paused": not self._exposed(row["project"]),
            "history": [AgendaHistoryEntry.model_validate_json(entry[0]) for entry in history],
        })

    def _get(self, db: sqlite3.Connection, item_id: str, actor: AgendaActor) -> AgendaItem:
        row = db.execute("SELECT * FROM agenda_items WHERE id = ?", (item_id,)).fetchone()
        if row is None or (actor == "jarvis" and not self._exposed(row["project"])):
            raise AgendaNotFound("agenda item not found")
        return self._item(db, row)

    def get(self, item_id: str, *, actor: AgendaActor) -> AgendaItem:
        with self._transaction() as db:
            return self._get(db, item_id, actor)

    def list(self, params: JarvisAgendaListParams, *, actor: AgendaActor) -> list[AgendaItem]:
        filters = params.model_dump(exclude_none=True)
        if params.project is not None:
            filters["project"] = self._project(params.project)
        clauses = [f"{field} = ?" for field in filters]
        if actor == "jarvis" and params.status is None:
            clauses.append("status NOT IN ('done', 'dropped')")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM agenda_items" + where + " ORDER BY createdAt DESC, id",
                tuple(filters.values()),
            )
            return [
                self._item(db, row) for row in rows
                if actor == "person" or self._exposed(row["project"])
            ]

    def counts(self) -> tuple[int, int]:
        """Visible open and due counts for Jarvis, without reading item text or history."""
        if not self.path.exists():
            return (0, 0)
        now = iso(self.clock.now())
        with self._transaction() as db:
            rows = db.execute(
                """SELECT project, ((dueAt IS NOT NULL AND dueAt <= :now)
                                   OR (nextCheckAt IS NOT NULL AND nextCheckAt <= :now)) AS due
                   FROM agenda_items WHERE status NOT IN ('done', 'dropped')""",
                {"now": now},
            )
            due_flags = [row["due"] for row in rows if self._exposed(row["project"])]
        return len(due_flags), sum(due_flags)

    def _normalize(self, fields: dict[str, Any], now: datetime, actor: AgendaActor) -> None:
        if "title" in fields:
            if not fields["title"] or not fields["title"].strip():
                raise AgendaError("title is required")
            fields["title"] = fields["title"].strip()[:160]
        if fields.get("detail") is not None:
            fields["detail"] = fields["detail"][:2000]
        if fields.get("project") is not None:
            fields["project"] = self._project(fields["project"])
        for key in ("jobId", "sessionId"):
            if fields.get(key) is not None and len(fields[key]) > ID_LIMIT:
                raise AgendaError(f"{key} is longer than {ID_LIMIT} characters")
        if fields.get("watch") is not None and len(
                json.dumps(fields["watch"], ensure_ascii=False)) > WATCH_LIMIT:
            raise AgendaError(f"watch is longer than {WATCH_LIMIT} characters")
        if fields.get("watch") is not None:
            try:
                watch_spec.check(fields["watch"])
            except watch_spec.WatchError as exc:
                raise AgendaError(str(exc)) from exc
        for key in ("dueAt", "nextCheckAt"):
            if fields.get(key) is None:
                continue
            try:
                moment = parse_iso(fields[key])
            except OverflowError:
                moment = None
            if moment is None:
                raise AgendaError(f"{key} must be an ISO timestamp")
            # A Jarvis limit (§18.3): the person may ask for a check at any time.
            if key == "nextCheckAt" and actor == "jarvis" and moment < now + MIN_CHECK_DELAY:
                raise AgendaError("nextCheckAt must be at least 10 minutes from now")
            fields[key] = iso(moment)

    @staticmethod
    def _check_open_caps(db: sqlite3.Connection, item: AgendaItem) -> None:
        active = (
            "status NOT IN ('done', 'dropped') AND createdBy = 'jarvis' "
            f"AND source IN {JARVIS_OWN_SOURCES}"
        )
        opened = db.execute(f"SELECT count(*) FROM agenda_items WHERE {active}").fetchone()[0]
        if opened >= OPEN_LIMIT:
            raise AgendaError(f"Jarvis may have at most {OPEN_LIMIT} open agenda items")
        if item.source == "request" and db.execute(
            f"SELECT count(*) FROM agenda_items WHERE {active} AND source = 'request' "
            "AND sessionId = ?", (item.sessionId,),
        ).fetchone()[0] >= REQUEST_LIMIT:
            raise AgendaError(f"Jarvis may have at most {REQUEST_LIMIT} open requests per session")

    @staticmethod
    def _save(
        db: sqlite3.Connection, item: AgendaItem, operation: AgendaOperation,
        note: str | None, ledger_ids: list[str], untrusted: bool = False,
    ) -> None:
        entry = AgendaHistoryEntry(
            at=item.editedAt, by=item.editedBy, operation=operation, status=item.status,
            note=note[:2000] if note is not None else None, ledgerIds=ledger_ids,
            # M90 review H3: a note written in a turn that read untrusted content keeps
            # that provenance; the item is shown as untrusted content from then on.
            untrusted=True if untrusted and note else None,
        )
        columns = item.model_dump(exclude={"paused", "history"})
        if item.watch is not None:
            columns["watch"] = json.dumps(item.watch, ensure_ascii=False)
        if operation == "create":
            db.execute(
                f"INSERT INTO agenda_items ({', '.join(columns)}) "
                f"VALUES ({', '.join(':' + name for name in columns)})", columns,
            )
        else:
            assignments = ", ".join(
                f"{name} = :{name}" for name in columns
                if name not in {"id", "source", "createdAt", "createdBy"}
            )
            db.execute(f"UPDATE agenda_items SET {assignments} WHERE id = :id", columns)
        db.execute(
            "INSERT INTO agenda_history (itemId, entry) VALUES (?, ?)",
            (item.id, entry.model_dump_json()),
        )
        item.history.append(entry)

    def create(
        self, params: JarvisAgendaCreateParams, *, actor: AgendaActor,
        source: AgendaSource | None = None, ref: str | None = None,
        tainted: bool = False, tools: str | None = None,
    ) -> AgendaItem:
        """``ref`` is the server's own dedupe key (the todo import); never on the wire.

        ``tainted`` (M90 §18.11.3): Jarvis creates it in a turn that read untrusted
        content, so it is ``actionable: false``.  ``tools``: a narrower profile
        than the one the server chooses (§18.11.2; never a wider one).
        """
        source = actor if source is None else source
        if actor == "jarvis" and source not in JARVIS_SOURCES:
            raise AgendaError("Jarvis cannot create agenda items with that source")
        if source == "request" and not (params.sessionId or "").strip():
            raise AgendaError("request items require a sessionId")
        fields = params.model_dump(exclude={"note", "ledgerIds", "source"})
        if actor == "jarvis" and tainted:
            if fields["action"] not in DERIVED_ACTIONS:
                raise AgendaError(
                    "this turn read untrusted content (mail, calendar, news, MCP results, "
                    "worker reports or agent output), so an item made now cannot act: it "
                    "may only be remind, report, follow_up, ask_person, digest or prepare")
            fields["actionable"] = False
        if not fields["actionable"] and fields["action"] not in DERIVED_ACTIONS:
            raise AgendaError("an item that cannot act cannot be ask_agent, run, propose, "
                              "watch or person_task")
        profile = tool_profiles.choose(fields["kind"], fields["action"], fields.get("watch"))
        if tools is not None:
            try:
                profile = tool_profiles.narrow(profile, tools)
            except tool_profiles.ProfileError as exc:
                raise AgendaError(str(exc)) from exc
        if actor == "jarvis":
            # M90 review §6: Jarvis's probe needs an item that may act and a profile
            # that reads that very server.
            why = probe_refusal(fields.get("watch"), bool(fields["actionable"]), profile)
            if why is not None:
                raise AgendaError(why)
        with self._transaction(write=True) as db:
            now = self.clock.now()
            self._normalize(fields, now, actor)
            paused = not self._exposed(fields["project"])
            if actor == "jarvis" and paused:
                # The same words as an unknown project: a hidden one does not exist for Jarvis.
                raise AgendaError("unknown or ambiguous agenda project")
            item = AgendaItem(
                **fields, id=f"ag-{uuid.uuid4().hex}", source=source, paused=paused,
                tools=profile,
                createdAt=iso(now), editedAt=iso(now), createdBy=actor, editedBy=actor,
            )
            if actor == "jarvis":
                self._check_open_caps(db, item)
                day = item.createdAt[:10]
                tomorrow = iso(now + timedelta(days=1))[:10]
                created = db.execute(
                    "SELECT count(*) FROM agenda_items WHERE createdBy = 'jarvis' "
                    f"AND source IN {JARVIS_OWN_SOURCES} "
                    "AND createdAt >= ? AND createdAt < ?", (day, tomorrow),
                ).fetchone()[0]
                if created >= DAILY_LIMIT:
                    raise AgendaError(
                        f"Jarvis may create at most {DAILY_LIMIT} agenda items per UTC day"
                    )
            self._save(db, item, "create", params.note, params.ledgerIds,
                       untrusted=actor == "jarvis" and tainted)
            if ref is not None:
                db.execute("UPDATE agenda_items SET ref = ? WHERE id = ?", (ref, item.id))
            if item.watch is not None:
                self._bump_watch(db, item.id)
            if actor == "person" and item.watch is not None:
                self._consent(db, item.id, item.watch)
            return item

    # -- watch generations (M90 round 2) ----------------------------------------------

    @staticmethod
    def _watch_gen(db: sqlite3.Connection, item_id: str) -> int:
        row = db.execute("SELECT value FROM agenda_state WHERE key = ?",
                         (f"watch.gen.{item_id}",)).fetchone()
        try:
            return int(json.loads(row[0])) if row is not None else 0
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _bump_watch(cls, db: sqlite3.Connection, item_id: str) -> int:
        """Every edit that sets, replaces or removes a watch makes a new generation: a
        result or a consent card of an earlier one never lands on it, even when the
        new watch has the same condition."""
        gen = cls._watch_gen(db, item_id) + 1
        db.execute(
            "INSERT INTO agenda_state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (f"watch.gen.{item_id}", json.dumps(gen)),
        )
        return gen

    def watch_generation(self, item_id: str) -> int:
        """The generation of ``item_id``'s watch now (0: never set)."""
        with self._transaction() as db:
            return self._watch_gen(db, item_id)

    # -- probe consent (M90 review §6) -------------------------------------------------

    @classmethod
    def _consent(cls, db: sqlite3.Connection, item_id: str, watch: dict[str, Any]) -> None:
        """The person set this watch themselves: their consent to exactly this probe,
        in this generation of the watch."""
        db.execute(
            "INSERT INTO agenda_state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (f"watch.person.{item_id}",
             json.dumps({"key": watch_key(watch), "gen": cls._watch_gen(db, item_id)})),
        )

    def person_set_watch(self, item: AgendaItem) -> bool:
        """The item's current watch is one the person set (not one Jarvis made)."""
        if item.watch is None:
            return False
        stored = self.state_get(f"watch.person.{item.id}")
        return stored == {"key": watch_key(item.watch),
                          "gen": self.watch_generation(item.id)}

    # -- server writes: derived items, mirrors, the todo import (§18.11) ---------

    # -- watches (§18.11.5) ---------------------------------------------------------

    def watched(self) -> Sequence[AgendaItem]:
        """Open items Jarvis may see that carry a condition to evaluate (no model)."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM agenda_items WHERE watch IS NOT NULL "
                "AND (watch LIKE '%\"session\"%' OR watch LIKE '%\"item\"%' "
                "OR watch LIKE '%\"probe\"%') "
                "AND status NOT IN ('done', 'dropped') ORDER BY createdAt, id"
            ).fetchall()
            return [self._item(db, row) for row in rows if self._exposed(row["project"])]

    def watch_touch(
        self, item_id: str, *, watch: dict[str, Any], note: str | None = None, due: bool = False,
        expect: dict[str, Any] | None = None, expect_generation: int | None = None,
    ) -> AgendaItem | None:
        """Record what a watch learned; with ``due`` the item is due now.

        Only the ``watch`` column and ``nextCheckAt`` change.  ``editedAt`` and
        ``editedBy`` stay, so a person's edit is still the latest edit and still wins.
        The history gets a line only when there is a ``note``.  ``expect`` (M90
        review §6): the watch the result was learned for; when the stored condition
        is no longer that one (the person replaced or removed it meanwhile), nothing
        is written.
        """
        if len(json.dumps(watch, ensure_ascii=False)) > WATCH_LIMIT:
            raise AgendaError(f"watch is longer than {WATCH_LIMIT} characters")
        with self._transaction(write=True) as db:
            row = db.execute("SELECT * FROM agenda_items WHERE id = ?", (item_id,)).fetchone()
            if row is None or row["status"] in CLOSED:
                return None
            if expect is not None:
                stored = json.loads(row["watch"]) if row["watch"] is not None else None
                if stored is None or watch_key(stored) != watch_key(expect):
                    return None
            # M90 round 2: the same condition set again is a new watch.
            if expect_generation is not None and \
                    self._watch_gen(db, item_id) != expect_generation:
                return None
            now = iso(self.clock.now())
            db.execute(
                "UPDATE agenda_items SET watch = ?, nextCheckAt = ? WHERE id = ?",
                (json.dumps(watch, ensure_ascii=False), now if due else row["nextCheckAt"],
                 item_id),
            )
            if note is not None:
                entry = AgendaHistoryEntry(
                    at=now, by="jarvis", operation="update", status=row["status"],
                    note=note[:2000], ledgerIds=[],
                )
                db.execute("INSERT INTO agenda_history (itemId, entry) VALUES (?, ?)",
                           (item_id, entry.model_dump_json()))
            return self._item(
                db, db.execute("SELECT * FROM agenda_items WHERE id = ?", (item_id,)).fetchone())

    def note_open(self, sources: tuple[str, ...], note: str, *, once_key: str) -> int:
        """Add ``note`` to the history of every open item of ``sources``, once per ``once_key``.

        The sync that fills them is paused (the loop's token share is spent): the
        items say so.  ``once_key`` (a day, say) keeps one line per pause.
        """
        key = f"noted.{once_key}"
        if self.state_get(key):
            return 0
        placeholders = ", ".join("?" for _ in sources)
        with self._transaction(write=True) as db:
            rows = db.execute(
                f"SELECT id, status FROM agenda_items WHERE source IN ({placeholders}) "
                "AND status NOT IN ('done', 'dropped')", sources,
            ).fetchall()
            now = iso(self.clock.now())
            for row in rows:
                entry = AgendaHistoryEntry(
                    at=now, by="jarvis", operation="update", status=row["status"],
                    note=note[:2000], ledgerIds=[],
                )
                db.execute("INSERT INTO agenda_history (itemId, entry) VALUES (?, ?)",
                           (row["id"], entry.model_dump_json()))
        self.state_set(key, True)
        return len(rows)

    def by_ref(self, ref: str) -> AgendaItem | None:
        with self._transaction() as db:
            row = db.execute("SELECT * FROM agenda_items WHERE ref = ?", (ref,)).fetchone()
            return self._item(db, row) if row is not None else None

    def refs(self, prefix: str, *, open_only: bool = True) -> dict[str, AgendaItem]:
        """Items whose server key starts with ``prefix``, by key."""
        clause = " AND status NOT IN ('done', 'dropped')" if open_only else ""
        like = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        with self._transaction() as db:
            rows = db.execute(
                f"SELECT * FROM agenda_items WHERE ref LIKE ? ESCAPE '\\'{clause}", (like,)
            ).fetchall()
            return {row["ref"]: self._item(db, row) for row in rows}

    def state_get(self, key: str) -> Any:
        with self._transaction() as db:
            row = db.execute("SELECT value FROM agenda_state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row is not None else None

    def state_set(self, key: str, value: Any) -> None:
        with self._transaction(write=True) as db:
            db.execute(
                "INSERT INTO agenda_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def sync_item(
        self, ref: str, *, source: AgendaSource, kind: str, action: str, title: str,
        detail: str = "", project: str | None = None, dueAt: str | None = None,
        nextCheckAt: str | None = None, jobId: str | None = None,
        watch: dict[str, Any] | None = None, note: str | None = None,
    ) -> SyncOutcome:
        """Create or bring in line the one item the server keeps for ``ref``.

        The server's deterministic sync and the scheduler mirrors write here, not
        Jarvis (so they do not count toward its caps, §18.3).  Items from other
        people's content (``DERIVED_SOURCES``) are always ``actionable: false`` and
        may only be ``DERIVED_ACTIONS``.  A closed item stays closed, and an item the
        person edited is left alone (a mirror still takes a new ``nextCheckAt``).
        """
        if source not in SERVER_SOURCES:
            raise AgendaError("not a server agenda source")
        derived = source in DERIVED_SOURCES
        if derived and action not in DERIVED_ACTIONS:
            raise AgendaError("an item from mail, calendar or news cannot be that action")
        fields: dict[str, Any] = {
            "title": title, "detail": detail, "project": project, "dueAt": dueAt,
            "nextCheckAt": nextCheckAt, "jobId": jobId, "watch": watch,
        }
        with self._transaction(write=True) as db:
            now = self.clock.now()
            # The 10-minute floor binds Jarvis's own checks, not the server's.
            self._normalize(fields, now, "person")
            row = db.execute("SELECT * FROM agenda_items WHERE ref = ?", (ref,)).fetchone()
            if row is None:
                cap = OPEN_SOURCE_CAPS.get(source)
                if cap is not None and db.execute(
                    "SELECT count(*) FROM agenda_items WHERE source = ? "
                    "AND status NOT IN ('done', 'dropped')", (source,),
                ).fetchone()[0] >= cap:
                    return SyncOutcome(None, "capped")
                item = AgendaItem(
                    **fields, id=f"ag-{uuid.uuid4().hex}", kind=kind, action=action,
                    source=source, paused=not self._exposed(fields["project"]),
                    tools=tool_profiles.choose(kind, action, watch), actionable=not derived,
                    createdAt=iso(now), editedAt=iso(now), createdBy="jarvis", editedBy="jarvis",
                )
                self._save(db, item, "create", note, [])
                db.execute("UPDATE agenda_items SET ref = ? WHERE id = ?", (ref, item.id))
                if item.watch is not None:
                    self._bump_watch(db, item.id)
                return SyncOutcome(item, "created")
            before = self._item(db, row)
            if before.status in CLOSED:
                return SyncOutcome(before, "closed")
            changes = {name: value for name, value in fields.items()
                       if getattr(before, name) != value}
            if any(entry.by == "person" for entry in before.history):
                if source not in MIRROR_SOURCES:
                    return SyncOutcome(before, "person_owned")
                changes = {name: value for name, value in changes.items()
                           if name == "nextCheckAt"}
            if not changes and note is None:
                return SyncOutcome(before, "unchanged")
            values = before.model_dump()
            values.update(changes, editedAt=iso(now), editedBy="jarvis")
            after = AgendaItem.model_validate(values)
            self._save(db, after, "update", note, [])
            if "watch" in changes:
                self._bump_watch(db, after.id)
            return SyncOutcome(after, "updated")

    def step_task(
        self, item_id: str, *, actor: AgendaActor, note: str, next_due: str | None = None,
    ) -> AgendaItem:
        """Check off a person's to-do (``todo_done``): closed, or due again on ``next_due``.

        The to-do tools always let Jarvis check off the person's own to-do, which
        :meth:`update` would refuse for a person-owned item, so this is its own
        door: it touches only a ``person_task`` and only its status and due day,
        with the honest ``editedBy``.
        """
        with self._transaction(write=True) as db:
            before = self._get(db, item_id, actor)
            if before.action != "person_task":
                raise AgendaError("not a to-do")
            now = self.clock.now()
            values = before.model_dump()
            values.update(editedAt=iso(now), editedBy=actor)
            if next_due is None:
                values["status"] = "done"
            else:
                values["dueAt"] = next_due
            after = AgendaItem.model_validate(values)
            self._save(db, after, "close" if next_due is None else "update", note, [])
            return after

    def finish_ref(
        self, ref: str, *, status: Literal["done", "dropped"], note: str,
        even_if_person_edited: bool = False,
    ) -> AgendaItem | None:
        """Close the server-kept item for ``ref`` (an event that is gone, a removed job)."""
        with self._transaction(write=True) as db:
            row = db.execute("SELECT * FROM agenda_items WHERE ref = ?", (ref,)).fetchone()
            if row is None:
                return None
            before = self._item(db, row)
            if before.status in CLOSED:
                return None
            if not even_if_person_edited and any(e.by == "person" for e in before.history):
                return None
            now = self.clock.now()
            values = before.model_dump()
            values.update(status=status, editedAt=iso(now), editedBy="jarvis")
            after = AgendaItem.model_validate(values)
            self._save(db, after, "close", note, [])
            return after

    def update(self, params: JarvisAgendaUpdateParams, *, actor: AgendaActor,
               untrusted: bool = False) -> AgendaItem:
        return self._edit(params, actor, "update", untrusted=untrusted)

    def narrow_tools(self, item_id: str, tools: str, *, actor: AgendaActor) -> AgendaItem:
        """M90 §18.11.2: a narrower tool profile for an item (never a wider one)."""
        with self._transaction(write=True) as db:
            before = self._get(db, item_id, actor)
            try:
                profile = tool_profiles.narrow(before.tools, tools)
            except tool_profiles.ProfileError as exc:
                raise AgendaError(str(exc)) from exc
            if profile == before.tools:
                return before
            now = self.clock.now()
            values = before.model_dump()
            values.update(tools=profile, editedAt=iso(now), editedBy=actor)
            after = AgendaItem.model_validate(values)
            self._save(db, after, "update", f"tools narrowed to {profile}", [])
            return after

    def close(self, params: JarvisAgendaCloseParams, *, actor: AgendaActor,
              untrusted: bool = False) -> AgendaItem:
        patch = JarvisAgendaUpdateParams(id=params.id, status="done", note=params.outcome)
        return self._edit(patch, actor, "close", untrusted=untrusted)

    def _edit(
        self, params: JarvisAgendaUpdateParams, actor: AgendaActor, operation: AgendaOperation,
        *, untrusted: bool = False,
    ) -> AgendaItem:
        changes = params.model_dump(exclude_unset=True, exclude={"id", "note", "ledgerIds"})
        if not changes and params.note is None and not params.ledgerIds:
            raise AgendaError("provide a change or a history note")
        with self._transaction(write=True) as db:
            before = self._get(db, params.id, actor)
            if actor == "jarvis":
                if changes.keys() - JARVIS_UPDATES:
                    raise AgendaError("Jarvis can only change status, dueAt and nextCheckAt")
                # A permitted Jarvis follow-up must never erase the person's ownership.
                person_edited = any(entry.by == "person" for entry in before.history)
                if person_edited and changes.keys() - {"nextCheckAt"}:
                    raise AgendaError("Jarvis may only add notes or reschedule checks here")
            now = self.clock.now()
            self._normalize(changes, now, actor)
            values = before.model_dump()
            values.update(changes, editedAt=iso(now), editedBy=actor)
            if "project" in changes:
                values["paused"] = not self._exposed(values["project"])
            if actor == "person" and not values.get("actionable", True) \
                    and values["action"] not in DERIVED_ACTIONS and "actionable" not in changes:
                # §18.11.3: the person (and only the person) turns a non-acting
                # item into one that acts.
                values["actionable"] = True
            if not values.get("actionable", True) and values["action"] not in DERIVED_ACTIONS:
                raise AgendaError("an item that cannot act cannot be ask_agent, run, propose, "
                                  "watch or person_task")
            if {"kind", "action", "watch"} & changes.keys():
                values["tools"] = tool_profiles.choose(values["kind"], values["action"],
                                                       values.get("watch"))
            try:
                after = AgendaItem.model_validate(values)
            except ValidationError as exc:
                raise AgendaError("invalid agenda item fields") from exc
            reopening = before.status in CLOSED and after.status not in CLOSED
            # The caps bound Jarvis; a person reopening an item wins over them.
            if actor == "jarvis" and before.createdBy == "jarvis" and reopening:
                self._check_open_caps(db, after)
            self._save(db, after, operation, params.note, params.ledgerIds,
                       untrusted=actor == "jarvis" and untrusted)
            if "watch" in changes:
                self._bump_watch(db, after.id)
            if actor == "person" and "watch" in changes:
                if after.watch is None:
                    db.execute("DELETE FROM agenda_state WHERE key = ?",
                               (f"watch.person.{after.id}",))
                else:
                    self._consent(db, after.id, after.watch)
            return after
