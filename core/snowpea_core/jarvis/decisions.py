"""Decision records — the person's precedents (M90 §18.6).

``$SNOWPEA_HOME/jarvis/decisions.db`` (SQLite) holds what the person already
decided, so that Jarvis may answer the same request again by **citing** a
record.  It sits under the tamper guard like ``delegation.db``
(:class:`~snowpea_core.security.tamper.SqliteGuard`): a record widens what
Jarvis may answer, so the daemon's in-memory copy is the only one a decision
ever reads, and a change made to the file behind its back is put back.

Rules held here:

* **Only a person creates a record** (:meth:`DecisionStore.create` takes the
  :class:`~snowpea_core.jarvis.delegation.Caller` and refuses anyone else).
  The two ways in are a person's answer with "remember" and a person's
  confirmation of a ``decision_record`` proposal (:mod:`.answering`).  Jarvis can
  neither write, widen nor extend one; a person may narrow or revoke it.
* **Matching is structural** (:func:`question_matches`, :func:`approval_matches`):
  a question's normalised texts and option sets (or a re-worded question with the
  identical options and token Jaccard >= 0.7), and the exact recorded answer; an
  approval's tool, the engine's verdict class (``risky`` only), the decision and
  an exact command, a confirmed plain prefix, or a path inside the project.
* **Expiry**: 30 days by default, at most 180; never only when the person
  chooses it.  Two corrections disable a record.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.server.protocol import (
    JarvisDecisionRecord,
    JarvisPrecedentMatch,
    JarvisPrecedentSource,
)

log = logging.getLogger("snowpea.jarvis.decisions")

FILE_NAME = "decisions.db"
#: Default and longest life of a record (§18.6).
DEFAULT_TTL = timedelta(days=30)
MAX_TTL = timedelta(days=180)
#: Corrections that disable a record (§18.7).
DISABLE_AFTER = 2
#: Token Jaccard a re-worded question needs (with identical options).
SIMILAR_THRESHOLD = 0.7
#: Longest statement kept (the person's own words).
STATEMENT_MAX = 1000
#: Most active records (a person's list, not a rule base).
MAX_ACTIVE = 500
#: Characters after which a command prefix never matches: a plain line only.
_SHELL_META = re.compile(r"[;&|`$<>\n\r\\(){}]")

SCOPES = ("session", "project", "global")
_SCOPE_RANK = {"global": 0, "project": 1, "session": 2}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL,
    target TEXT,
    statement TEXT NOT NULL,
    source TEXT NOT NULL,
    match TEXT NOT NULL,
    fingerprint TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT,
    uses INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT,
    corrections INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'active',
    state_at TEXT,
    state_by TEXT
);
CREATE INDEX IF NOT EXISTS records_kind ON records (kind, state);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    statement TEXT NOT NULL,
    source TEXT NOT NULL,
    server TEXT NOT NULL,
    tools TEXT NOT NULL,
    constraints TEXT NOT NULL,
    item_id TEXT,
    job_id TEXT,
    daily_cap INTEGER NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0,
    uses_day TEXT,
    uses_today INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'active',
    state_at TEXT,
    state_by TEXT
);
"""
SCHEMA_VERSION = "1"


class DecisionError(ValueError):
    """A record that may not be made or changed; the message says why."""


class DecisionNotFound(DecisionError):
    """No record with that id."""


class NotAPerson(PermissionError):
    """Only a person may create, narrow or revoke a record."""


# ---------------------------------------------------------------------------
# normalising and matching (pure)
# ---------------------------------------------------------------------------


def normalise(text: Any) -> str:
    """Case, width and spacing folded; punctuation at the ends dropped."""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    value = " ".join(value.split())
    return value.strip(" \t.,;:!?'\"`()[]{}")


def tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", normalise(text)))


def jaccard(first: str, second: str) -> float:
    a, b = tokens(first), tokens(second)
    if not a and not b:
        return 1.0
    return len(a & b) / max(1, len(a | b))


def _get(item: Any, key: str) -> Any:
    return item.get(key) if isinstance(item, dict) else getattr(item, key, None)


def question_shape(questions: Sequence[Any]) -> tuple[list[str], list[list[str]]]:
    """The normalised texts (header and question) and option label sets of a batch."""
    texts: list[str] = []
    options: list[list[str]] = []
    for item in questions or ():
        head = normalise(_get(item, "header"))
        body = normalise(_get(item, "question"))
        texts.append(f"{head} | {body}" if head else body)
        labels = sorted({normalise(_get(opt, "label")) for opt in (_get(item, "options") or [])
                         if normalise(_get(opt, "label"))})
        options.append(labels)
    return texts, options


def fingerprint(texts: Sequence[str], options: Sequence[Sequence[str]],
                detail: str | None = None) -> str:
    """Hash of a batch's shape; ``detail`` (:func:`options_digest`) adds what each
    option does.  Records and requests use :func:`question_fingerprint`."""
    shape: list[Any] = [list(texts), [list(o) for o in options]]
    if detail is not None:
        shape.append(detail)
    raw = json.dumps(shape, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _exact(value: Any) -> str:
    """The text as the agent sent it: no case, spacing or Unicode folding (M90 round 2)."""
    return "" if value is None else str(value)


def options_digest(questions: Sequence[Any]) -> str:
    """Hash of every option exactly as sent: label, description and preview, with the
    question's multi / allowOther / secret switches.  Nothing is folded, so a label or
    description that differs in case, spacing or width is another option."""
    rows: list[Any] = []
    for item in questions or ():
        options = sorted(
            [_exact(_get(opt, "label")), _exact(_get(opt, "description")),
             _exact(_get(opt, "preview"))]
            for opt in (_get(item, "options") or []))
        allow_other = _get(item, "allowOther")
        rows.append({"options": options, "multi": bool(_get(item, "multi")),
                     "allowOther": True if allow_other is None else bool(allow_other),
                     "secret": bool(_get(item, "secret"))})
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def question_fingerprint(questions: Sequence[Any]) -> str:
    """The fingerprint an exact record stores and a request is matched by: every
    header and question text exactly as sent (M90 round 2: no folding of case,
    spacing or Unicode width), and :func:`options_digest`.  Folding stays only on the
    "similar" path (:func:`question_matches`)."""
    texts = [[_exact(_get(item, "header")), _exact(_get(item, "question"))]
             for item in questions or ()]
    raw = json.dumps(["exact-v2", texts, options_digest(questions)], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def answer_shape(answers: Sequence[Any]) -> list[dict[str, Any]]:
    """Answers as compared: normalised labels (as a set) and normalised text."""
    shaped: list[dict[str, Any]] = []
    for item in answers or ():
        selected = sorted({normalise(s) for s in (_get(item, "selected") or []) if normalise(s)})
        shaped.append({"selected": selected, "text": normalise(_get(item, "text"))})
    return shaped


def question_matches(match: JarvisPrecedentMatch, questions: Sequence[Any]) -> bool:
    """The record's question shape fits this batch (exactly, or similar when allowed)."""
    texts, options = question_shape(questions)
    if match.fingerprint and match.fingerprint == question_fingerprint(questions):
        return True
    if not match.similar or not match.questions or match.options is None:
        return False
    # A re-worded question still needs options that do exactly the same.
    if not match.optionsDigest or match.optionsDigest != options_digest(questions):
        return False
    if len(match.questions) != len(texts) or [list(o) for o in match.options] != options:
        return False
    return all(jaccard(old, new) >= SIMILAR_THRESHOLD
               for old, new in zip(match.questions, texts, strict=True))


def answer_equals(match: JarvisPrecedentMatch, answers: Sequence[Any]) -> bool:
    """Jarvis's answer is the recorded one (labels as sets, text after normalising)."""
    if match.answers is None:
        return False
    return answer_shape(match.answers) == answer_shape(answers)


def approval_subject(tool: str, args: Any) -> tuple[str | None, str | None]:
    """The command line and the path an approval is about (either may be ``None``)."""
    if not isinstance(args, dict):
        return None, None
    command = args.get("command")
    path = None
    for key in ("path", "file_path", "filePath", "file"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            path = value.strip()
            break
    return (str(command).strip() if isinstance(command, str) and command.strip() else None,
            path)


def prefix_covers(prefix: str, command: str) -> bool:
    """``command`` is ``prefix`` or ``prefix`` plus plain words (no shell syntax at all).

    The prefix is compared as written: spacing inside it is part of the command
    (a quoted argument with two spaces is another argument)."""
    prefix = prefix.strip()
    line = command.strip()
    if not prefix or _SHELL_META.search(line) or _SHELL_META.search(prefix):
        return False
    return line == prefix or (line.startswith(prefix) and line[len(prefix)] in " \t")


def same_command(recorded: str, command: str) -> bool:
    """An exact command record matches only the same command line (ends trimmed)."""
    return recorded.strip() == command.strip()


def _inside(path: str, root: str) -> bool:
    try:
        child = Path(os.path.normpath(path))
        base = Path(os.path.normpath(root))
    except (TypeError, ValueError):
        return False
    if not child.is_absolute() or not base.is_absolute():
        return False
    return child == base or base in child.parents


def resolve_path(path: str | None, workdir: str | None) -> str | None:
    """An approval's path made absolute against the session's folder (no symlink walk)."""
    if not path:
        return None
    candidate = Path(os.path.expanduser(path))
    if not candidate.is_absolute():
        if not workdir:
            return None
        candidate = Path(workdir) / candidate
    return os.path.normpath(str(candidate))


def approval_matches(
    match: JarvisPrecedentMatch,
    *,
    tool: str,
    classification: str,
    decision: str,
    args: Any,
    workdir: str | None,
    project: str | None,
) -> bool:
    """The approval fits the record: tool, ``risky`` verdict, decision and command or path."""
    if match.tool != tool or classification != "risky" or match.classification != "risky":
        return False
    if match.decision != decision:
        return False
    command, path = approval_subject(tool, args)
    if match.command is not None:
        return command is not None and same_command(match.command, command)
    if match.commandPrefix is not None:
        return command is not None and prefix_covers(match.commandPrefix, command)
    if match.path is not None:
        resolved = resolve_path(path, workdir)
        if resolved is None or command is not None:
            return False
        if project and not _inside(resolved, project):
            return False  # §18.6: paths inside the scope's project only
        return _inside(resolved, match.path)
    return False


def always_ask_hit(patterns: Iterable[str], text: str) -> str | None:
    """The first of the person's ``alwaysAsk`` patterns that ``text`` matches."""
    haystack = normalise(text)
    for raw in patterns or ():
        pattern = normalise(raw)
        if not pattern:
            continue
        if any(ch in pattern for ch in "*?["):
            if fnmatch.fnmatchcase(haystack, pattern if pattern.startswith("*")
                                   else f"*{pattern}*"):
                return str(raw)
        elif pattern in haystack:
            return str(raw)
    return None


def scope_covers(scope: str, target: str | None, *, session_id: str | None,
                 project: str | None) -> bool:
    """A record of ``scope``/``target`` applies to a request in this session and project."""
    if scope == "global":
        return True
    if scope == "session":
        return bool(target) and target == session_id
    if scope == "project":
        return bool(target) and bool(project) and _inside(str(project), str(target))
    return False


def narrower(old_scope: str, old_target: str | None, new_scope: str,
             new_target: str | None) -> bool:
    """``new`` is inside ``old`` (a project needs its root inside the old project)."""
    if _SCOPE_RANK.get(new_scope, -1) < _SCOPE_RANK.get(old_scope, 99):
        return False
    if new_scope == old_scope:
        if new_scope == "global":
            return True
        if new_scope == "session":
            return new_target == old_target
        return bool(new_target) and bool(old_target) and _inside(str(new_target),
                                                                 str(old_target))
    return bool(new_target)


# ---------------------------------------------------------------------------
# the store
# ---------------------------------------------------------------------------


class _GuardedLock:
    """Re-entrant; entering from outside runs the tamper check, leaving it writes
    the daemon's copy out (as the delegation engine's lock)."""

    def __init__(self, store: DecisionStore) -> None:
        self._store = store
        self._lock = threading.RLock()
        self._depth = 0

    def __enter__(self) -> _GuardedLock:
        self._lock.acquire()
        self._depth += 1
        if self._depth == 1:
            try:
                self._store._guard_check()
            except Exception:  # noqa: BLE001 - a guard bug never blocks a decision
                log.warning("the decision records' tamper check failed", exc_info=True)
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            if self._depth == 1:
                self._store._guard_wrote()
        finally:
            self._depth -= 1
            self._lock.release()


#: ``(operation, record id, by)`` after every change.
Listener = Callable[[str, str, str], None]


class DecisionStore:
    """The person's decision records; every method is synchronous and thread-safe."""

    def __init__(self, home: Path | str, *, now: Callable[[], datetime]) -> None:
        self.home = Path(home)
        self.dir = self.home / "jarvis"
        self.path = self.dir / FILE_NAME
        self._now = now
        self._lock = _GuardedLock(self)
        self._db: sqlite3.Connection | None = None
        from snowpea_core.security.tamper import SqliteGuard

        self._guard = SqliteGuard(self.path, home=self.home,
                                  what="Jarvis's decision records (precedents)")
        self.tamper_listeners = self._guard.listeners
        self.listeners: list[Listener] = []
        #: Set by the service (P4 review): records and orders are used only while the
        #: tamper guard holds the store; a bare store (a unit test's) needs none.
        self.require_guard = False
        #: Why the guard could not start, and when to try again (monotonic seconds).
        self.guard_error: str | None = None
        self.guard_retry_at = 0.0
        #: ``session id -> canonical project`` (or ``None``): narrowing a record to a
        #: session checks where that session really is (P4 review).
        self.session_project: Callable[[str], str | None] | None = None

    def unavailable(self) -> str | None:
        """Why no record or order may be made or used now (the guard is down), or ``None``."""
        if self.require_guard and not self._guard.armed:
            return ("Jarvis's decision records and standing orders are off: their tamper "
                    f"guard could not start ({self.guard_error or 'unknown error'}); nothing "
                    "is answered or run from them until it does")
        return None

    def _require_available(self) -> None:
        why = self.unavailable()
        if why is not None:
            raise DecisionError(why)

    # -- plumbing ------------------------------------------------------------
    @staticmethod
    def _prepare(db: sqlite3.Connection) -> None:
        db.row_factory = sqlite3.Row
        db.executescript(_SCHEMA)
        db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema', ?)",
                   (SCHEMA_VERSION,))
        # P4 review: an order keeps the connector each tool was confirmed for and
        # the person's addresses its card showed (older rows have neither).
        columns = {row[1] for row in db.execute("PRAGMA table_info(orders)")}
        for column in ("bindings", "addresses"):
            if column not in columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {column} TEXT")

    def _open(self) -> sqlite3.Connection:
        from snowpea_core.security.tamper import drop_sidecars

        self.dir.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self.dir, 0o700)
        drop_sidecars(self.path)
        db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        db.execute("PRAGMA journal_mode=MEMORY")
        self._prepare(db)
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o600)
        return db

    def _conn(self) -> sqlite3.Connection:
        if self._db is None:
            self._db = self._open()
        return self._db

    def guard(self) -> None:
        """Load the file into memory once; from then on the daemon's copy is the store."""
        with self._lock:
            if self._db is not None and not self._guard.armed:
                self._db.close()
                self._db = None
            if not self._guard.armed:
                self.dir.mkdir(parents=True, exist_ok=True)
                with contextlib.suppress(OSError):
                    os.chmod(self.dir, 0o700)
                self._db = self._guard.load(self._prepare)

    @property
    def guarded(self) -> bool:
        return self._guard.armed

    def _guard_check(self) -> None:
        if self._db is not None and self._guard.armed:
            self._guard.check()

    def _guard_wrote(self) -> None:
        if self._db is not None and self._guard.armed:
            with contextlib.suppress(sqlite3.Error):
                self._guard.wrote(self._db)

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                if self._guard.armed:
                    with contextlib.suppress(sqlite3.Error):
                        self._guard.wrote(self._db)
                    self._guard.disarm()
                self._db.close()
                self._db = None

    def now(self) -> datetime:
        return self._now()

    def _emit(self, operation: str, record_id: str, by: str) -> None:
        for listener in list(self.listeners):
            try:
                listener(operation, record_id, by)
            except Exception:  # noqa: BLE001
                log.warning("decision listener failed", exc_info=True)

    # -- rows ----------------------------------------------------------------
    def _record(self, row: sqlite3.Row) -> JarvisDecisionRecord:
        expires = row["expires_at"]
        moment = parse_iso(expires) if expires else None
        return JarvisDecisionRecord(
            id=row["id"], kind=row["kind"], scope=row["scope"], target=row["target"],
            statement=row["statement"],
            source=JarvisPrecedentSource.model_validate(json.loads(row["source"])),
            match=JarvisPrecedentMatch.model_validate(json.loads(row["match"])),
            createdAt=row["created_at"], expiresAt=expires,
            expired=moment is not None and moment <= self.now(),
            uses=int(row["uses"]), lastUsedAt=row["last_used_at"],
            corrections=int(row["corrections"]), state=row["state"],
            stateAt=row["state_at"], stateBy=row["state_by"],
        )

    def get(self, record_id: str) -> JarvisDecisionRecord | None:
        with self._lock:
            row = self._conn().execute("SELECT * FROM records WHERE id = ?",
                                       (str(record_id),)).fetchone()
        return self._record(row) if row is not None else None

    def require(self, record_id: str) -> JarvisDecisionRecord:
        record = self.get(record_id)
        if record is None:
            raise DecisionNotFound(f"no decision record {record_id}")
        return record

    def list(self, *, state: str | None = None, scope: str | None = None,
             kind: str | None = None) -> list[JarvisDecisionRecord]:
        sql = "SELECT * FROM records WHERE 1=1"
        args: list[Any] = []
        for column, value in (("state", state), ("scope", scope), ("kind", kind)):
            if value is not None:
                sql += f" AND {column} = ?"
                args.append(value)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._lock:
            rows = self._conn().execute(sql, args).fetchall()
        return [self._record(row) for row in rows]

    def live(self, kind: str, *, session_id: str | None,
             project: str | None) -> list[JarvisDecisionRecord]:
        """Active, unexpired records of ``kind`` whose scope covers this session."""
        if self.unavailable() is not None:
            return []
        return [record for record in self.list(state="active", kind=kind)
                if not record.expired and scope_covers(record.scope, record.target,
                                                       session_id=session_id,
                                                       project=project)]

    # -- a person's acts ----------------------------------------------------------
    def create(
        self,
        *,
        kind: str,
        scope: str,
        target: str | None,
        statement: str,
        source: dict[str, Any],
        match: JarvisPrecedentMatch,
        expires_at: str | None,
        never: bool = False,
        caller: Any,
        settings: Any = None,
    ) -> JarvisDecisionRecord:
        """A new record, made by a person (``caller``); refuses anyone else."""
        _require_person(caller, settings, scope=scope)
        self._require_available()
        if kind not in ("question", "approval"):
            raise DecisionError("kind is question or approval")
        if scope not in SCOPES:
            raise DecisionError("scope is session, project or global")
        if scope != "global" and not target:
            raise DecisionError(f"a {scope} record needs its target")
        text = " ".join(str(statement or "").split())
        if not text:
            raise DecisionError("a record keeps the person's words; the statement is empty")
        if len(text) > STATEMENT_MAX:
            text = text[: STATEMENT_MAX - 1] + "…"
        if kind == "approval":
            if match.classification != "risky" or not match.tool or match.decision is None:
                raise DecisionError("an approval record covers one tool's 'risky' calls only")
            if sum(x is not None for x in (match.command, match.commandPrefix, match.path)) != 1:
                raise DecisionError("an approval record names one command, prefix or path")
        else:
            if not match.fingerprint or match.answers is None:
                raise DecisionError("a question record needs the question and its answer")
        now = self.now()
        expiry = self._expiry(expires_at, never, now)
        record_id = f"dr-{uuid.uuid4().hex[:12]}"
        source_full = JarvisPrecedentSource.model_validate(
            {**source, "by": source.get("by") or _label(caller), "at": iso(now)})
        with self._lock:
            db = self._conn()
            active = db.execute("SELECT count(*) FROM records WHERE state = 'active'").fetchone()
            if int(active[0]) >= MAX_ACTIVE:
                raise DecisionError(f"{MAX_ACTIVE} active records already; revoke some first")
            db.execute(
                "INSERT INTO records (id, kind, scope, target, statement, source, match, "
                "fingerprint, created_at, expires_at, state, state_at, state_by) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                (record_id, kind, scope, target if scope != "global" else None, text,
                 source_full.model_dump_json(exclude_none=True),
                 match.model_dump_json(exclude_none=True), match.fingerprint, iso(now),
                 iso(expiry) if expiry is not None else None, iso(now), _label(caller)),
            )
        self._emit("created", record_id, "person")
        return self.require(record_id)

    def _expiry(self, expires_at: str | None, never: bool,
                now: datetime) -> datetime | None:
        if never:
            if expires_at:
                raise DecisionError("give either never or expiresAt, not both")
            return None
        if not expires_at:
            return now + DEFAULT_TTL
        moment = parse_iso(expires_at)
        if moment is None:
            raise DecisionError(f"expiresAt is not a time: {expires_at!r}")
        if moment <= now:
            raise DecisionError("expiresAt is in the past")
        if moment > now + MAX_TTL:
            raise DecisionError("a record lasts at most 180 days (or never, chosen explicitly)")
        return moment

    def revoke(self, record_id: str, *, caller: Any, settings: Any = None
               ) -> JarvisDecisionRecord:
        record = self.require(record_id)
        _require_person(caller, settings, scope="session")  # revoking narrows: any person
        if record.state == "active":
            self._set_state(record_id, "revoked", _label(caller))
            self._emit("revoked", record_id, "person")
        return self.require(record_id)

    def update(
        self,
        record_id: str,
        *,
        caller: Any,
        settings: Any = None,
        scope: str | None = None,
        target: str | None = None,
        expires_at: str | None = None,
        match: JarvisPrecedentMatch | None = None,
        session_project: Callable[[str], str | None] | None = None,
    ) -> JarvisDecisionRecord:
        """Narrow a record; anything that would widen it is refused.

        The checks and the write run under one hold of the store's lock, so they
        are against the same version of the record.  A session target is resolved
        here (``session_project``, else :attr:`session_project`): the session must
        exist and its canonical project must already be inside the record's scope.
        """
        with self._lock:
            return self._update_locked(record_id, caller=caller, settings=settings,
                                       scope=scope, target=target, expires_at=expires_at,
                                       match=match,
                                       session_project=session_project or self.session_project)

    def _update_locked(
        self,
        record_id: str,
        *,
        caller: Any,
        settings: Any,
        scope: str | None,
        target: str | None,
        expires_at: str | None,
        match: JarvisPrecedentMatch | None,
        session_project: Callable[[str], str | None] | None,
    ) -> JarvisDecisionRecord:
        record = self.require(record_id)
        _require_person(caller, settings, scope=record.scope)
        self._require_available()
        if record.state != "active":
            raise DecisionError(f"record {record_id} is {record.state}")
        new_scope, new_target = record.scope, record.target
        if scope is not None:
            if scope not in SCOPES:
                raise DecisionError("scope is session, project or global")
            if not narrower(record.scope, record.target, scope, target):
                raise DecisionError("a record can only be narrowed; widening is a new record")
            if scope == "session" and target != record.target:
                where = session_project(str(target)) if session_project and target else None
                if where is None:
                    raise DecisionError(f"no session {target!r} to narrow the record to")
                if not scope_covers(record.scope, record.target, session_id=str(target),
                                    project=where):
                    raise DecisionError(
                        "that session is outside the record's scope; a record can only be "
                        "narrowed, never moved to another project")
            new_scope, new_target = scope, (target if scope != "global" else None)
        new_expiry = record.expiresAt
        if expires_at is not None:
            moment = parse_iso(expires_at)
            if moment is None:
                raise DecisionError(f"expiresAt is not a time: {expires_at!r}")
            current = parse_iso(record.expiresAt) if record.expiresAt else None
            if current is not None and moment > current:
                raise DecisionError("an expiry can only be brought forward")
            new_expiry = iso(moment)
        new_match = record.match
        if match is not None:
            new_match = _narrow_match(record, match)
        cursor = self._conn().execute(
            "UPDATE records SET scope = ?, target = ?, expires_at = ?, match = ?, "
            "fingerprint = ?, state_at = ?, state_by = ? WHERE id = ? AND state = 'active'",
            (new_scope, new_target, new_expiry, new_match.model_dump_json(exclude_none=True),
             new_match.fingerprint, iso(self.now()), _label(caller), record_id),
        )
        if cursor.rowcount != 1:
            raise DecisionError(f"record {record_id} changed meanwhile; nothing was narrowed")
        self._emit("updated", record_id, "person")
        return self.require(record_id)

    # -- the server's bookkeeping ------------------------------------------------
    def note_use(self, record_id: str) -> None:
        with self._lock:
            self._conn().execute(
                "UPDATE records SET uses = uses + 1, last_used_at = ? WHERE id = ?",
                (iso(self.now()), record_id))
        self._emit("used", record_id, "jarvis")

    def note_correction(self, record_id: str) -> JarvisDecisionRecord:
        """One more correction; the second disables the record."""
        with self._lock:
            db = self._conn()
            db.execute("UPDATE records SET corrections = corrections + 1 WHERE id = ?",
                       (record_id,))
            row = db.execute("SELECT corrections, state FROM records WHERE id = ?",
                             (record_id,)).fetchone()
            disabled = (row is not None and int(row["corrections"]) >= DISABLE_AFTER
                        and row["state"] == "active")
            if disabled:
                self._set_state(record_id, "disabled", "system")
        self._emit("corrected", record_id, "person")
        if disabled:
            self._emit("disabled", record_id, "system")
        return self.require(record_id)

    def _set_state(self, record_id: str, state: str, by: str) -> None:
        with self._lock:
            self._conn().execute(
                "UPDATE records SET state = ?, state_at = ?, state_by = ? WHERE id = ?",
                (state, iso(self.now()), by, record_id))


def _narrow_match(record: JarvisDecisionRecord, wanted: JarvisPrecedentMatch
                  ) -> JarvisPrecedentMatch:
    """``wanted`` applied to the record's match, refused when it would widen it."""
    old = record.match
    fields = old.model_dump()
    given = wanted.model_dump(exclude_unset=True)
    if record.kind == "question":
        allowed = {"similar"}
        if set(given) - allowed:
            raise DecisionError("a question record narrows only by turning similar off")
        if given.get("similar") and not old.similar:
            raise DecisionError("turning similar on widens the record; make a new one")
        fields["similar"] = bool(given.get("similar", old.similar))
        return JarvisPrecedentMatch.model_validate(fields)
    allowed = {"command", "commandPrefix", "path"}
    if set(given) - allowed:
        raise DecisionError("an approval record narrows only its command, prefix or path")
    if "command" in given and given["command"]:
        command = str(given["command"])
        ok = (old.command is not None and same_command(old.command, command)) or (
            old.commandPrefix is not None and prefix_covers(old.commandPrefix, command))
        if not ok:
            raise DecisionError("that command is not covered by the record")
        fields.update(command=command, commandPrefix=None, path=None)
    elif "commandPrefix" in given and given["commandPrefix"]:
        prefix = str(given["commandPrefix"])
        if old.commandPrefix is None or not prefix_covers(old.commandPrefix, prefix):
            raise DecisionError("that prefix is not inside the record's prefix")
        fields.update(commandPrefix=prefix)
    elif "path" in given and given["path"]:
        path = os.path.normpath(str(given["path"]))
        if old.path is None or not _inside(path, old.path):
            raise DecisionError("that path is not under the record's path")
        fields.update(path=path)
    else:
        raise DecisionError("nothing to narrow")
    return JarvisPrecedentMatch.model_validate(fields)


def _label(caller: Any) -> str:
    label = getattr(caller, "label", None)
    return str(label) if label else "person"


def _require_person(caller: Any, settings: Any, *, scope: str) -> None:
    """Only a person; a 'global' record only from a local connection (§18.9 L)."""
    from snowpea_core.jarvis.delegation import person_refusal

    kind = getattr(caller, "kind", None)
    if kind not in ("connection", "messenger"):
        raise NotAPerson(
            "only a person makes, narrows or revokes a decision record; Jarvis may only "
            "cite one" if kind == "jarvis" else "only a person may change decision records")
    reason = person_refusal(caller, settings, guarded=False, grant=False)
    if reason is not None:
        raise NotAPerson(reason)
    if scope == "global" and (kind != "connection" or getattr(caller, "remote", False)):
        raise NotAPerson("a record for every project needs a local connection (IDE, TUI or "
                         "the local web page)")


__all__ = [
    "DEFAULT_TTL",
    "DISABLE_AFTER",
    "MAX_TTL",
    "SIMILAR_THRESHOLD",
    "DecisionError",
    "DecisionNotFound",
    "DecisionStore",
    "NotAPerson",
    "always_ask_hit",
    "answer_equals",
    "answer_shape",
    "approval_matches",
    "approval_subject",
    "fingerprint",
    "jaccard",
    "normalise",
    "options_digest",
    "prefix_covers",
    "question_fingerprint",
    "question_matches",
    "question_shape",
    "same_command",
    "scope_covers",
]
