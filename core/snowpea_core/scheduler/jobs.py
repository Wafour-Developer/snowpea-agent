"""The :class:`Job` record and its SQLite home (M5 contract §2).

Jobs live in the same ``$SNOWPEA_HOME/state.db`` as sessions and memories, in
two tables:

``jobs``
    one row per registered job, including the next firing time so a restarted
    daemon picks up where it left off.
``job_runs``
    one row per *occurrence*, keyed ``(job_id, scheduled_ts)``.  The primary
    key is the double-fire guard: two ticks that resolve to the same scheduled
    instant can both try to claim it, and exactly one insert wins.

Like :class:`snowpea_core.session.store.Store`, every public method is
``async`` and pushes the blocking ``sqlite3`` call onto a worker thread.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from snowpea_core.config.paths import Paths
from snowpea_core.scheduler.nl_parse import Kind, Spec
from snowpea_core.server.protocol import JobGrant, JobInfo, Mode

JobStatus = Literal["ok", "error", "denied_by_timeout"]
JobState = Literal["scheduled", "running", "cancelled"]
CreatedVia = Literal["rpc", "tool"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    spec         TEXT NOT NULL,
    kind         TEXT NOT NULL,
    cron         TEXT,
    interval_sec INTEGER,
    next_run     TEXT,
    task         TEXT NOT NULL,
    mode         TEXT NOT NULL DEFAULT 'accept',
    channel      TEXT,
    origin_session_id TEXT,
    agent        TEXT,
    workdir      TEXT,
    enabled      INTEGER NOT NULL DEFAULT 1,
    state        TEXT NOT NULL DEFAULT 'scheduled',
    last_run     TEXT,
    last_status  TEXT,
    created_at   TEXT NOT NULL,
    options      TEXT,
    title        TEXT
);
CREATE INDEX IF NOT EXISTS jobs_next_run ON jobs (enabled, next_run);
CREATE TABLE IF NOT EXISTS job_runs (
    job_id       TEXT NOT NULL,
    scheduled_ts TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT,
    session_id   TEXT,
    run_trigger  TEXT,
    error        TEXT,
    PRIMARY KEY (job_id, scheduled_ts)
);
"""


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_job_id() -> str:
    return f"j-{uuid.uuid4().hex[:12]}"


def iso(moment: datetime | None) -> str | None:
    """Timezone-aware datetime -> ``2026-09-11T00:00:00Z``."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class Job(BaseModel):
    """One scheduled prompt."""

    id: str = Field(default_factory=new_job_id)
    spec: str
    kind: Kind = "once"
    cron: str | None = None
    interval_sec: int | None = None
    next_run: datetime | None = None
    task: str = ""
    #: A short name a client gave the job (1.33.0); the task is the fallback.
    title: str | None = None
    mode: Mode = "accept"
    channel: str | None = None
    origin_session_id: str | None = None
    agent: str | None = None
    workdir: str | None = None
    enabled: bool = True
    state: JobState = "scheduled"
    last_run: datetime | None = None
    last_status: JobStatus | None = None
    created_at: datetime = Field(default_factory=utc_now)
    #: Run with this client's host tools (a clientKind such as "browser", a
    #: clientId or a surface id), waiting up to ``host_wait_sec`` for it to
    #: connect before failing with ``host_unavailable`` (1.7.0).
    host_tools_from: str | None = None
    host_wait_sec: int = 300
    #: How long a firing may wait for its host before it is recorded as missed
    #: (addendum 11): the run is held as ``waiting_for_host`` meanwhile.
    catch_up_window_min: int = 60
    #: How the job was made: ``rpc`` is a client holding the daemon token,
    #: ``tool`` an agent's ``schedule_create`` or a ``/schedule`` command.  A
    #: hint for the host, not proof that a person made it (1.23.0).
    created_via: CreatedVia = "tool"
    #: The connection kind that made the job over RPC (``person``, ``browser``,
    #: ``remote_login``, ``connector``; security review 6, M-4); ``None`` for a
    #: tool's or an older job, which count as a local person's or a browser's as
    #: before.  ``remote_login`` is shown in ``job.list`` and counted in
    #: ``web.remote.status`` so the owner sees what a remote login left behind.
    created_by: str | None = None
    #: Opaque data a browser host attached (a standing order's id).  A job
    #: with meta is *owned*: only ``owner_client_id`` may change or run it.
    meta: dict[str, Any] | None = None
    owner_client_id: str | None = None
    #: What runs the job instead of an ordinary scheduled session: ``jarvis-task``
    #: is an assistant task of Jarvis mode (its own isolated worker session,
    #: result handed to Jarvis fenced; M19 WP8).  ``target_data`` is that
    #: runner's own description of the task (kind, tools, preset).
    target: str | None = None
    target_data: dict[str, Any] | None = None
    #: IANA zone the job's cron clock times are read in; ``None`` = daemon-local.
    timezone: str | None = None
    #: What its runs may do without asking (1.68.0, ``scheduler/grants.py``):
    #: answered "task" on a run's card, or given with job.schedule / job.update.
    grants: list[dict[str, Any]] = Field(default_factory=list)
    #: How long a run's approval waits; ``None`` = scheduler.approvalTimeoutSec.
    approval_timeout_sec: int | None = None

    @property
    def owned(self) -> bool:
        return self.meta is not None

    def fingerprint(self) -> str:
        """``sha256:`` over what a run does, so a host notices any retarget."""
        body = {
            "task": self.task,
            "spec": self.spec,
            "agent": self.agent,
            "mode": self.mode,
            "workdir": self.workdir,
            "hostToolsFrom": self.host_tools_from,
            "hostWaitSec": self.host_wait_sec,
            "catchUpWindowMinutes": self.catch_up_window_min,
            "channel": self.channel,
            "meta": self.meta,
        }
        if self.target:
            body.update(target=self.target, targetData=self.target_data, timezone=self.timezone)
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def from_spec(
        cls,
        parsed: Spec,
        task: str,
        *,
        mode: Mode = "accept",
        channel: str | None = None,
        origin_session_id: str | None = None,
        agent: str | None = None,
        workdir: str | None = None,
        next_run: datetime | None = None,
    ) -> Job:
        """Build a job from a parsed :class:`~snowpea_core.scheduler.nl_parse.Spec`."""
        return cls(
            spec=parsed.display,
            kind=parsed.kind,
            cron=parsed.cron,
            interval_sec=parsed.interval_sec,
            next_run=next_run,
            task=task,
            mode=mode,
            channel=channel,
            origin_session_id=origin_session_id,
            agent=agent,
            workdir=workdir,
        )

    def to_spec(self) -> Spec:
        """The :class:`Spec` this job was built from, rebuilt from its columns."""
        return Spec(
            kind=self.kind,
            display=self.spec,
            cron=self.cron,
            interval_sec=self.interval_sec,
            at=self.next_run,
            tz=self.timezone,
        )

    def info(self, *, owner: bool = False) -> JobInfo:
        """Protocol view (``job.list``); ``owner`` adds what only its owner sees."""
        return JobInfo(
            jobId=self.id,
            spec=self.spec,
            kind=self.kind,
            task=self.task,
            title=self.title,
            mode=self.mode,
            channel=self.channel,
            originSessionId=self.origin_session_id,
            nextRunAt=iso(self.next_run),
            state=self.state,
            enabled=self.enabled,
            lastRunAt=iso(self.last_run),
            lastStatus=self.last_status,
            catchUpWindowMinutes=self.catch_up_window_min,
            createdVia=self.created_via,
            createdBy="remote_login" if self.created_by == "remote_login" else None,
            owned=self.owned,
            target=self.target,
            timezone=self.timezone,
            meta=self.meta if owner else None,
            ownerClientId=self.owner_client_id if owner else None,
            fingerprint=self.fingerprint() if owner else None,
            grants=[JobGrant.model_validate(_wire_grant(g)) for g in self.grants],
            approvalTimeoutSec=self.approval_timeout_sec,
        )

    def row(self) -> tuple[Any, ...]:
        return (
            self.id,
            self.spec,
            self.kind,
            self.cron,
            self.interval_sec,
            iso(self.next_run),
            self.task,
            self.mode,
            self.channel,
            self.origin_session_id,
            self.agent,
            self.workdir,
            1 if self.enabled else 0,
            self.state,
            iso(self.last_run),
            self.last_status,
            iso(self.created_at),
            self._options(),
            self.title,
        )

    def _options(self) -> str | None:
        data: dict[str, Any] = {"catchUpWindowMinutes": self.catch_up_window_min}
        if self.host_tools_from:
            data.update(hostToolsFrom=self.host_tools_from, hostWaitSec=self.host_wait_sec)
        if self.created_via != "tool":
            data["createdVia"] = self.created_via
        if self.created_by:
            data["createdBy"] = self.created_by
        if self.meta is not None:
            data.update(meta=self.meta, ownerClientId=self.owner_client_id)
        if self.target:
            data.update(target=self.target, targetData=self.target_data)
        if self.timezone:
            data["timezone"] = self.timezone
        if self.grants:
            data["grants"] = self.grants
        if self.approval_timeout_sec:
            data["approvalTimeoutSec"] = self.approval_timeout_sec
        if data == {"catchUpWindowMinutes": 60}:
            return None
        return json.dumps(data)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Job:
        return cls(
            id=row["id"],
            spec=row["spec"],
            kind=row["kind"],
            cron=row["cron"],
            interval_sec=row["interval_sec"],
            next_run=parse_iso(row["next_run"]),
            task=row["task"],
            mode=row["mode"],
            channel=row["channel"],
            origin_session_id=row["origin_session_id"],
            agent=row["agent"],
            workdir=row["workdir"],
            enabled=bool(row["enabled"]),
            state=row["state"],
            last_run=parse_iso(row["last_run"]),
            last_status=row["last_status"],
            created_at=parse_iso(row["created_at"]) or utc_now(),
            title=row["title"] if "title" in row.keys() else None,
            **_options_of(row),
        )


def _options_of(row: sqlite3.Row) -> dict[str, Any]:
    raw = row["options"] if "options" in row.keys() else None
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    options: dict[str, Any] = {}
    if data.get("catchUpWindowMinutes") is not None:
        options["catch_up_window_min"] = int(data["catchUpWindowMinutes"])
    if data.get("hostToolsFrom"):
        options["host_tools_from"] = str(data["hostToolsFrom"])
        wait = data.get("hostWaitSec")
        options["host_wait_sec"] = int(wait) if wait is not None else 300
    if data.get("createdVia") == "rpc":
        options["created_via"] = "rpc"
    if data.get("createdBy") in ("person", "browser", "remote_login", "connector"):
        options["created_by"] = str(data["createdBy"])
    if isinstance(data.get("meta"), dict):
        options["meta"] = data["meta"]
        options["owner_client_id"] = data.get("ownerClientId")
    if data.get("target"):
        options["target"] = str(data["target"])
        if isinstance(data.get("targetData"), dict):
            options["target_data"] = data["targetData"]
    if data.get("timezone"):
        options["timezone"] = str(data["timezone"])
    if isinstance(data.get("grants"), list):
        options["grants"] = [g for g in data["grants"] if isinstance(g, dict) and g.get("id")]
    if isinstance(data.get("approvalTimeoutSec"), int) and data["approvalTimeoutSec"] > 0:
        options["approval_timeout_sec"] = int(data["approvalTimeoutSec"])
    return options


def _wire_grant(grant: dict[str, Any]) -> dict[str, Any]:
    """A stored grant as ``JobGrant`` (its folder stays in the store)."""
    keys = ("id", "tool", "kind", "pattern", "line", "display", "by", "createdAt")
    out = {k: grant.get(k) for k in keys if grant.get(k) is not None}
    out.setdefault("display", str(grant.get("line") or grant.get("pattern") or grant.get("tool")))
    out.setdefault("by", "approval")
    return out


#: Aliases so the annotations below still mean the builtin ``list`` even
#: though :class:`JobStore` defines a method called ``list``.
Jobs = list[Job]
Rows = list[dict[str, Any]]

_COLUMNS = (
    "id, spec, kind, cron, interval_sec, next_run, task, mode, channel, origin_session_id, agent,"
    " workdir, enabled, state, last_run, last_status, created_at, options, title"
)
_PLACEHOLDERS = ", ".join("?" * 19)


class JobStore:
    """Async facade over the ``jobs`` and ``job_runs`` tables."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            columns = {
                str(row[1]) for row in self._conn.execute("PRAGMA table_info(jobs)").fetchall()
            }
            if "origin_session_id" not in columns:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN origin_session_id TEXT")
            if "options" not in columns:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN options TEXT")
            if "title" not in columns:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN title TEXT")
            run_columns = {
                str(row[1])
                for row in self._conn.execute("PRAGMA table_info(job_runs)").fetchall()
            }
            if "run_trigger" not in run_columns:
                self._conn.execute("ALTER TABLE job_runs ADD COLUMN run_trigger TEXT")
            if "error" not in run_columns:
                self._conn.execute("ALTER TABLE job_runs ADD COLUMN error TEXT")
            self._conn.commit()

    @classmethod
    def open(cls, paths: Paths) -> JobStore:
        paths.ensure()
        return cls(paths.state_db)

    # -- plumbing ------------------------------------------------------
    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self._lock:
            cursor = self._conn.execute(sql, params)
            self._conn.commit()
            return cursor.rowcount

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params))

    # -- jobs ----------------------------------------------------------
    async def insert(self, job: Job) -> Job:
        await asyncio.to_thread(
            self._execute,
            f"INSERT OR REPLACE INTO jobs ({_COLUMNS}) VALUES ({_PLACEHOLDERS})",
            job.row(),
        )
        return job

    async def update(self, job: Job) -> Job:
        return await self.insert(job)

    async def get(self, job_id: str) -> Job | None:
        rows = await asyncio.to_thread(self._query, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        return Job.from_row(rows[0]) if rows else None

    async def list(self, *, include_cancelled: bool = True) -> Jobs:
        sql = "SELECT * FROM jobs"
        if not include_cancelled:
            sql += " WHERE state != 'cancelled'"
        sql += " ORDER BY created_at"
        rows = await asyncio.to_thread(self._query, sql)
        return [Job.from_row(row) for row in rows]

    async def due(self, moment: datetime) -> Jobs:
        """Enabled jobs whose ``next_run`` has arrived."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT * FROM jobs WHERE enabled = 1 AND next_run IS NOT NULL"
            " AND next_run <= ? ORDER BY next_run",
            (iso(moment),),
        )
        return [Job.from_row(row) for row in rows]

    async def delete(self, job_id: str) -> bool:
        removed = await asyncio.to_thread(self._execute, "DELETE FROM jobs WHERE id = ?", (job_id,))
        return bool(removed)

    async def delete_runs(self, job_id: str) -> int:
        """Drop a job's run history (``job.delete``)."""
        removed = await asyncio.to_thread(
            self._execute, "DELETE FROM job_runs WHERE job_id = ?", (job_id,)
        )
        return int(removed or 0)

    async def enabled_count(self) -> int:
        rows = await asyncio.to_thread(
            self._query, "SELECT COUNT(*) AS n FROM jobs WHERE enabled = 1"
        )
        return int(rows[0]["n"]) if rows else 0

    # -- runs ----------------------------------------------------------
    async def claim(
        self,
        job_id: str,
        scheduled_ts: datetime,
        session_id: str | None = None,
        *,
        trigger: str = "schedule",
    ) -> bool:
        """Reserve one occurrence; ``False`` when it already ran (double fire)."""
        claimed = await asyncio.to_thread(
            self._execute,
            "INSERT OR IGNORE INTO job_runs"
            " (job_id, scheduled_ts, started_at, session_id, run_trigger) VALUES (?, ?, ?, ?, ?)",
            (job_id, iso(scheduled_ts), iso(utc_now()), session_id, trigger),
        )
        return bool(claimed)

    async def finish(
        self,
        job_id: str,
        scheduled_ts: datetime,
        status: str,
        session_id: str | None = None,
        error: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._execute,
            "UPDATE job_runs SET finished_at = ?, status = ?, session_id = COALESCE(?, session_id),"
            " error = ? WHERE job_id = ? AND scheduled_ts = ?",
            (iso(utc_now()), status, session_id, error, job_id, iso(scheduled_ts)),
        )

    async def set_run_status(self, job_id: str, scheduled_ts: datetime, status: str) -> None:
        """Mark a claimed occurrence (``waiting_for_host`` while its host is away)."""
        await asyncio.to_thread(
            self._execute,
            "UPDATE job_runs SET status = ? WHERE job_id = ? AND scheduled_ts = ?",
            (status, job_id, iso(scheduled_ts)),
        )

    async def run(self, job_id: str, scheduled_ts: datetime) -> dict[str, Any] | None:
        """One occurrence's row, or ``None``."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT * FROM job_runs WHERE job_id = ? AND scheduled_ts = ?",
            (job_id, iso(scheduled_ts)),
        )
        return dict(rows[0]) if rows else None

    async def unfinished_runs(self) -> Rows:
        """Occurrences claimed to run (not held for a host) that never finished.

        Runs happen inside the daemon, so at start every one of these belongs
        to a daemon that stopped mid-run (an update, a crash, a restart).
        """
        rows = await asyncio.to_thread(
            self._query,
            "SELECT * FROM job_runs WHERE finished_at IS NULL"
            " AND (status IS NULL OR status = 'running') ORDER BY scheduled_ts",
        )
        return [dict(row) for row in rows]

    async def held_run(self, job_id: str) -> dict[str, Any] | None:
        """The job's newest occurrence, when it is held or was missed (``job.list``)."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT * FROM job_runs WHERE job_id = ? ORDER BY scheduled_ts DESC LIMIT 1",
            (job_id,),
        )
        if not rows or rows[0]["status"] not in ("waiting_for_host", "missed"):
            return None
        return dict(rows[0])

    async def waiting_runs(self) -> Rows:
        """Occurrences held for a host that was not connected when they came due."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT * FROM job_runs WHERE status = 'waiting_for_host' ORDER BY scheduled_ts",
        )
        return [dict(row) for row in rows]

    async def runs(self, job_id: str, *, limit: int | None = None) -> Rows:
        """Every occurrence of ``job_id``, oldest first; with ``limit``, the newest
        ``limit`` of them, newest first (``job.runs``, 1.33.0)."""
        sql = "SELECT * FROM job_runs WHERE job_id = ?"
        args: tuple[Any, ...] = (job_id,)
        if limit is None:
            sql += " ORDER BY scheduled_ts"
        else:
            sql += " ORDER BY started_at DESC, scheduled_ts DESC LIMIT ?"
            args = (job_id, int(limit))
        rows = await asyncio.to_thread(self._query, sql, args)
        return [dict(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


__all__ = [
    "SCHEMA",
    "Job",
    "JobState",
    "JobStatus",
    "JobStore",
    "Jobs",
    "Rows",
    "iso",
    "new_job_id",
    "parse_iso",
    "utc_now",
]
