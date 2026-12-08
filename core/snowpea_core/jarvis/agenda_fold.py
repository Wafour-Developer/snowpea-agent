"""Folding what exists into the agenda (M90 §18.11.4, WP22): no setting breaks.

* every scheduler ``jarvis-task`` job, the global briefing and the project
  briefings get one **mirror** item (``kind: recurring``).  The job (and the
  ``jarvis.briefing*`` settings behind it) stays the source of truth for timing and
  content; the mirror shows the next run, the last result and one history line per
  firing, and is due when a run failed or was missed;
* ``todo_*`` keep their tools and become ``person_task`` items.  The old
  ``todos.json`` is imported once (marker ``todos-migrated.json``) and kept as it is.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis.agenda import AgendaError, AgendaStore
from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.scheduler.jobs import Job

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

log = logging.getLogger("snowpea.jarvis.agenda_fold")

#: Jobs that are the server's own sync machinery, not something the person ordered.
HIDDEN_KINDS = ("calendar_sync", "mail_sync", "news_digest")
TODOS_MARKER = "todos-migrated.json"
FAILED = ("error", "denied_by_timeout")


def mirror_ref(job_id: str) -> str:
    return f"job:{job_id}"


def _title(service: Any, job: Job) -> str:
    data = job.target_data or {}
    if data.get("kind") == "briefing":
        project = data.get("project")
        return f"Briefing: {service.projects.name_of(str(project))}" if project else "Briefing"
    return " ".join(str(job.title or job.task or job.id).split())[:80]


def _project_of(service: Any, job: Job) -> str | None:
    """The project a job works in or briefs, if any (a hidden one pauses the mirror)."""
    data = job.target_data or {}
    if data.get("project"):
        return str(data["project"])
    if job.workdir and Path(job.workdir) != service.folder():
        return str(job.workdir)
    return None


def _detail(job: Job) -> str:
    where = f" ({job.timezone})" if job.timezone else ""
    parts = [f"{job.spec}{where}"]
    next_run = iso(job.next_run) if job.next_run else "-"
    parts.append("paused" if not job.enabled else f"next {next_run}")
    if job.last_status:
        parts.append(f"last {job.last_status} at {iso(job.last_run) if job.last_run else '-'}")
    return "; ".join(parts)


def mirror_job(
    service: JarvisService, job: Job, *, event: str | None = None,
) -> Any | None:
    """Bring the one mirror item of ``job`` in line with it; the changed item, or ``None``.

    ``event`` is the ``job.event`` kind that triggered this (``finished``, ``failed``,
    ``missed``), when one did.
    """
    data = job.target_data or {}
    if job.target != "jarvis-task" or data.get("kind") in HIDDEN_KINDS or job.state == "cancelled":
        return None
    store: AgendaStore = service.agenda
    ref = mirror_ref(job.id)
    existing = store.by_ref(ref)
    last = iso(job.last_run) if job.last_run else None
    previous = (existing.watch or {}).get("lastRun") if existing is not None else None
    failing = event == "failed" or job.last_status in FAILED
    now = iso(service.clock.now())
    due = existing.nextCheckAt if existing is not None else None
    note = None
    if event == "missed":
        due, note = now, "a scheduled run was missed"
    elif event in ("finished", "failed") or (last is not None and last != previous):
        if failing:
            due, note = now, f"the run failed ({job.last_status or 'error'})"
        else:
            due, note = None, f"the run finished ({job.last_status or 'ok'}) at {last or now}"
    briefing = data.get("kind") == "briefing"
    try:
        result = store.sync_item(
            ref, source="briefing" if briefing else "schedule", kind="recurring",
            action="report" if briefing else "run", title=_title(service, job),
            detail=_detail(job), project=_project_of(service, job), jobId=job.id,
            nextCheckAt=due, watch={"job": job.id, "lastRun": last}, note=note,
        )
    except AgendaError:
        # A project that cannot be named is not shown (fails closed).
        return None
    return result.item if result.what in ("created", "updated") else None


async def reconcile_mirrors(service: JarvisService) -> list[Any]:
    """Mirror every job, and close the mirror of a job that is gone."""
    scheduler = getattr(service.core, "scheduler", None)
    if scheduler is None:
        return []
    changed: list[Any] = []
    live: set[str] = set()
    for job in await scheduler.list():
        if job.target != "jarvis-task" or job.state == "cancelled":
            continue
        live.add(mirror_ref(job.id))
        item = mirror_job(service, job)
        if item is not None:
            changed.append(item)
    for ref in service.agenda.refs("job:"):
        if ref not in live:
            closed = service.agenda.finish_ref(
                ref, status="dropped", note="the job was removed", even_if_person_edited=True,
            )
            if closed is not None:
                changed.append(closed)
    for item in changed:
        await service.agenda_changed(item)
    return changed


class JobEvents:
    """Hears ``job.event`` and keeps the mirror of that job current."""

    def __init__(self, service: JarvisService) -> None:
        self.service = service

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if method != "job.event":
            return
        kind = str(params.get("kind") or "")
        if kind not in ("finished", "failed", "denied", "missed", "updated", "deleted"):
            return
        try:
            scheduler = getattr(self.service.core, "scheduler", None)
            job_id = str(params.get("jobId"))
            job = await scheduler.get(job_id) if scheduler else None
            if job is None or kind == "deleted" or job.state == "cancelled":
                item = self.service.agenda.finish_ref(
                    mirror_ref(job_id), status="dropped", note="the job was removed",
                    even_if_person_edited=True,
                )
                if item is not None:
                    await self.service.agenda_changed(item)
                return
            event = {"denied": "failed", "updated": None}.get(kind, kind)
            item = mirror_job(self.service, job, event=event)
            if item is not None:
                await self.service.agenda_changed(item)
        except Exception:  # noqa: BLE001 - the mirror must never break the scheduler's fan-out
            log.warning("could not update a job's agenda mirror", exc_info=True)

    async def call(self, method: str, params: Any = None, **_: Any) -> Any:
        raise RuntimeError(f"the agenda mirror does not answer {method}")


def attach(service: JarvisService) -> None:
    """Listen for job events (once)."""
    if getattr(service, "_job_events", None) is not None:
        return
    hub = getattr(service.core, "hub", None)
    if hub is None:
        return
    service._job_events = JobEvents(service)  # type: ignore[attr-defined]  # noqa: SLF001
    hub.subscribe(service._job_events, None)  # noqa: SLF001


def detach(service: JarvisService) -> None:
    listener = getattr(service, "_job_events", None)
    hub = getattr(service.core, "hub", None)
    if listener is not None and hub is not None:
        hub.unsubscribe(listener)
    service._job_events = None  # type: ignore[attr-defined]  # noqa: SLF001


# ---------------------------------------------------------------------------
# the to-do list
# ---------------------------------------------------------------------------


def due_at(day: str | None) -> str | None:
    """A to-do's ``YYYY-MM-DD`` as the start of that local day, in UTC."""
    try:
        moment = datetime.combine(date.fromisoformat(str(day)[:10]), datetime.min.time())
    except ValueError:
        return None
    return iso(moment.astimezone())


def due_day(item: Any) -> str | None:
    """The local ``YYYY-MM-DD`` of a to-do's ``dueAt``."""
    moment = parse_iso(item.dueAt)
    return moment.astimezone().date().isoformat() if moment is not None else None


def todo_items(service: JarvisService, *, include_done: bool = False) -> list[Any]:
    """The person's to-dos (``person_task`` items), oldest first."""
    from snowpea_core.server.protocol import JarvisAgendaListParams

    # As Jarvis sees them: a to-do of a project hidden from Jarvis is not shown.
    items = service.agenda.list(JarvisAgendaListParams(), actor="jarvis")
    if include_done:
        items += service.agenda.list(JarvisAgendaListParams(status="done"), actor="jarvis")
    mine = [i for i in items if i.action == "person_task"]
    return sorted(mine, key=lambda i: i.createdAt)


def find_todo(service: JarvisService, todo_id: str) -> Any | None:
    """A to-do by its agenda id or by the id it had in the old list."""
    try:
        item = service.agenda.get(todo_id, actor="jarvis")
    except AgendaError:
        item = service.agenda.by_ref(f"todo:{todo_id}")
        if item is not None and item.paused:
            item = None
    return item if item is not None and item.action == "person_task" else None


def todo_line(service: JarvisService, item: Any) -> str:
    repeat = (item.watch or {}).get("repeat")
    day = due_day(item)
    return (
        f"{'[x]' if item.status == 'done' else '[ ]'} {item.id} {item.title}"
        + (f" (due {day}" + (f", {repeat}" if repeat else "") + ")" if day else "")
        + (f" [{service.projects.name_of(item.project)}]" if item.project else "")
    )


def _marker(service: JarvisService) -> Path:
    return service.home / TODOS_MARKER


def import_todos(service: JarvisService) -> int | None:
    """Import ``todos.json`` once; the number imported, or ``None`` when already done.

    The file is only read.  The marker is written last, and each item carries its
    old id as ``ref``, so a run that stopped halfway finishes without duplicates.
    """
    from snowpea_core.jarvis import tools as jt
    from snowpea_core.server.protocol import JarvisAgendaCloseParams, JarvisAgendaCreateParams

    marker = _marker(service)
    if marker.exists():
        return None
    store: AgendaStore = service.agenda
    imported = 0
    for todo in jt.TodoBook(service.folder()).load():
        old_id = str(todo.get("id") or "")
        text = " ".join(str(todo.get("text") or "").split())
        if not old_id or not text or store.by_ref(f"todo:{old_id}") is not None:
            continue
        project = str(todo.get("project") or "").strip() or None
        params = JarvisAgendaCreateParams(
            title=text[:160], detail=text if len(text) > 160 else "",
            kind="project" if project else "other", action="person_task",
            project=project, dueAt=due_at(todo.get("due")),
            watch={"repeat": todo["repeat"]} if todo.get("repeat") else None,
        )
        try:
            item = store.create(params, actor="person", ref=f"todo:{old_id}")
        except AgendaError:
            # A project name that no longer resolves: keep the to-do, drop the link.
            detail = f"{params.detail}\n(project: {project})".strip()
            params = params.model_copy(update={"project": None, "kind": "other", "detail": detail})
            item = store.create(params, actor="person", ref=f"todo:{old_id}")
        if todo.get("done"):
            store.close(JarvisAgendaCloseParams(id=item.id, outcome="done before the import"),
                        actor="person")
        imported += 1
    marker.parent.mkdir(parents=True, exist_ok=True)
    tmp = marker.with_name(f".{TODOS_MARKER}.{os.getpid()}.tmp")
    tmp.write_text(
        json.dumps({"at": iso(datetime.now(UTC)), "imported": imported}), encoding="utf-8",
    )
    os.replace(tmp, marker)
    return imported


async def sync_agenda(service: JarvisService) -> None:
    """Everything §18.11 keeps in step: jobs, mirrors, news items, the to-do import."""
    from snowpea_core.jarvis import agenda_sync

    core = service.core
    attach(service)
    try:
        import_todos(service)
    except Exception:  # noqa: BLE001 - one broken old file must not stop the rest
        log.warning("could not import the to-do list", exc_info=True)
    for step in (agenda_sync.ensure_jobs(core), reconcile_mirrors(service)):
        try:
            await step
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("could not sync the agenda", exc_info=True)
    try:
        topics = list(core.settings.jarvis.agenda.news.topics)
        for item in agenda_sync.sync_news_items(service, topics):
            await service.agenda_changed(item)
    except Exception:  # noqa: BLE001
        log.warning("could not sync the news items", exc_info=True)
