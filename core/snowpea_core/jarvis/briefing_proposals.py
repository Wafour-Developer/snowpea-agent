"""The ``briefing`` proposal kind and the ``briefing_propose`` tool (M90 §3.2, §6.3).

``briefing_set`` is a direct action inside a turn the person started;
``briefing_propose`` is for wakes and onboarding, where they have not just
asked.  Jarvis names what it would like (the global briefing or one project's
own), the server validates it exactly like ``jarvis.briefing.set``, writes the
card text itself from the validated change, and applies the stored change only
when a person confirms.  A project must be one Jarvis can see: a hidden project
is "no such project" here, as everywhere else.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis import briefing, proposals
from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.jarvis.service import JarvisError
from snowpea_core.server.protocol import SecureLink
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

#: Longest "instructions" quoted on a card; the rest is saved as given.
INSTRUCTIONS_SHOWN = 600
#: A schedule the person gets when a project asks for its own and gives no time.
DEFAULT_TIME = "09:00"


def _visible_root(service: JarvisService, text: Any) -> str:
    """The project root Jarvis may name; a hidden or unknown one is the same refusal."""
    raw = str(text or "").strip()
    root = service.projects.resolve(raw) if raw else None
    if root is None or root not in service.projects.known_roots() or not service.projects.exposed(
        root
    ):
        raise ProposalRefused(f"no project {raw[:80]!r}; project_list names the ones you can see")
    return root


def _cron(args: dict[str, Any], current: str | None) -> str | None:
    """The schedule the arguments ask for, else ``None`` (keep it)."""
    if args.get("time") is None and args.get("days") is None:
        return None
    parts = (current or "").split()
    time = args.get("time")
    if time is None and len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit():
        time = f"{int(parts[1]):02d}:{int(parts[0]):02d}"
    try:
        return briefing.build_cron(
            time, args.get("days"), keep_days=parts[4] if len(parts) == 5 else None)
    except JarvisError as exc:
        raise ProposalRefused(str(exc)) from exc


def _clean_words(text: Any) -> str:
    words = str(text).strip()
    if len(words) > 4000:
        raise ProposalRefused("instructions are at most 4000 characters")
    return words


def _prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    scope = str(args.get("scope") or ("project" if args.get("project") else "global"))
    if scope not in ("global", "project"):
        raise ProposalRefused("scope is 'global' or 'project'")
    settings = service.core.settings.jarvis
    change: dict[str, Any] = {"scope": scope, "enabled": args.get("enabled") is not False}
    try:
        if scope == "global":
            if args.get("project") or args.get("merge"):
                raise ProposalRefused("project and merge belong to scope 'project'")
            current = settings.briefing
            schedule = _cron(args, current.schedule)
            if schedule is not None:
                change["schedule"] = briefing._check_schedule(schedule)
            elif not current.enabled and change["enabled"]:
                change["schedule"] = briefing._check_schedule(
                    briefing.build_cron(DEFAULT_TIME, None))
            if args.get("sections") is not None:
                sections = list(args["sections"])
                bad = [s for s in sections if s not in briefing.SECTIONS]
                if bad or not sections:
                    raise ProposalRefused(
                        f"sections are {', '.join(briefing.SECTIONS)}"
                        + (f"; not {bad[0]!r}" if bad else "; none given"))
                change["sections"] = list(dict.fromkeys(sections))
            target = "global"
            now: dict[str, Any] | None = {
                "enabled": current.enabled, "schedule": current.schedule,
                "sections": list(current.sections)}
        else:
            root = _visible_root(service, args.get("project"))
            entry = briefing.project_entry(service.core, root)
            change["project"] = root
            change["projectName"] = " ".join(str(service.projects.name_of(root)).split())[:80]
            if entry is None and not change["enabled"]:
                raise ProposalRefused("that project has no briefing to turn off")
            if args.get("merge"):
                change["schedule"] = ""
            else:
                schedule = _cron(args, entry.schedule if entry else None)
                if schedule is not None:
                    change["schedule"] = briefing._check_schedule(schedule)
                elif entry is None:
                    change["schedule"] = ""  # no time asked: a block inside the global one
            if args.get("sections") is not None:
                change["sections"] = briefing.check_project_sections(list(args["sections"]))
            target = root
            now = None if entry is None else {
                "enabled": entry.enabled, "schedule": entry.schedule or "",
                "sections": list(entry.sections)}
        if args.get("timezone") is not None:
            change["timezone"] = briefing._check_zone(str(args["timezone"])) or ""
        if args.get("instructions") is not None:
            change["instructions"] = _clean_words(args["instructions"])
    except JarvisError as exc:
        raise ProposalRefused(str(exc)) from exc
    if not change["enabled"]:
        # Turning it off is only that: a remote login may confirm exactly this (H8-2).
        for key in ("schedule", "sections", "timezone", "instructions"):
            change.pop(key, None)
    same = now is not None and all(change.get(k, v) == v for k, v in now.items())
    if same and not {"instructions", "timezone"} & set(change):
        raise ProposalRefused("the briefing is already set that way; nothing to propose")
    if not change["enabled"]:
        return Draft(target=target, change=change)
    # Anything but turning it off is finished at the PC: a remote web login and a chat are
    # shown "do this on your PC" instead of a confirm that would fail (H8-2 stays the gate).
    link = SecureLink(kind="settings", deepLink="snowpea://settings/jarvis",
                      webPath="/web/#/settings/jarvis", localOnly=True)
    return Draft(target=target, change=change, local_only=True, secure_link=link)


def _when(cron: str, ko: bool) -> str:
    """A cron expression the server wrote or checked, with the clock time when it is plain."""
    parts = cron.split()
    if len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit():
        clock = f"{int(parts[1]):02d}:{int(parts[0]):02d}"
        days = {"1-5": ("평일", "weekdays"), "*": ("매일", "every day"),
                "0,6": ("주말", "weekends")}.get(parts[4])
        if days and parts[2] == "*" and parts[3] == "*":
            return f"{days[0] if ko else days[1]} {clock} ({cron})"
    return cron


def _quoted(text: str) -> str:
    """The person's words as a quote: one paragraph, no markup characters."""
    flat = " ".join(text.replace("`", "'").split())
    return flat if len(flat) <= INSTRUCTIONS_SHOWN else flat[: INSTRUCTIONS_SHOWN - 1] + "…"


_SECTION_NAMES = {
    "sessions": ("세션", "sessions"), "waiting": ("기다리는 일", "waiting"),
    "todos": ("할 일", "to-dos"), "mail": ("메일", "mail"), "calendar": ("일정", "calendar"),
    "changes": ("변경", "changes"),
}


def _render(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    project = change.get("scope") == "project"
    name = str(change.get("projectName") or change.get("project") or "")
    lines: list[str] = []
    if project:
        lines.append(f"프로젝트: {name} ({change.get('project')})" if ko
                     else f"Project: {name} ({change.get('project')})")
    if not change.get("enabled", True):
        lines.append("브리핑을 끕니다." if ko else "Turns the briefing off.")
    else:
        if "schedule" in change:
            schedule = str(change["schedule"])
            if schedule:
                lines.append(("시각: " if ko else "When: ") + _when(schedule, ko))
            else:
                lines.append("전역 브리핑 안의 한 블록으로 보냅니다." if ko
                             else "Sent as a block inside the global briefing.")
        if "sections" in change:
            names = ", ".join(_SECTION_NAMES.get(s, (s, s))[0 if ko else 1]
                              for s in change["sections"])
            lines.append(("내용: " if ko else "Covers: ") + names)
    if change.get("timezone") is not None:
        zone = change["timezone"] or ("데몬 시간대" if ko else "the daemon's zone")
        lines.append(("시간대: " if ko else "Timezone: ") + str(zone))
    if change.get("instructions") is not None:
        words = str(change["instructions"])
        lines.append(
            ("요청 문구(자비스가 작성, 직접 확인하세요): " if ko
             else "Instructions (Jarvis wrote these; check them): ")
            + (f"“{_quoted(words)}”" if words else ("없음" if ko else "none")))
    if ko:
        title = (f"자비스가 '{name}' 프로젝트 브리핑을 제안합니다" if project
                 else "자비스가 브리핑 설정을 제안합니다")
    else:
        title = (f"Jarvis suggests a briefing for '{name}'" if project
                 else "Jarvis suggests a briefing")
    return Rendered(title=title, lines=lines)


def _who(caller: Any) -> Any:
    """The caller as the briefing's own gate reads it (H8-2): who confirmed the card.

    A remote web login stays one, so it may only confirm turning the briefing
    off; the bound person's chat is the daemon acting for them.  Jarvis and the
    system never confirm anything.
    """
    from snowpea_core.server.person_gate import CallerSnapshot

    kind = getattr(caller, "kind", None)
    if kind == "messenger":
        return CallerSnapshot(kind="none", caller="messenger")
    if kind == "connection":
        return CallerSnapshot(
            kind="remote_login" if getattr(caller, "remote", False) else "person",
            client_kind=getattr(caller, "surface", None),
        )
    raise JarvisError("jarvis_person_only", "only a person confirms a briefing")


async def _apply(service: JarvisService, change: dict[str, Any], _choices: list[int] | None,
                 _action: str | None, caller: Any) -> str:
    project = change.get("project") if change.get("scope") == "project" else None
    result = await briefing.set_briefing(
        service.core,
        enabled=bool(change.get("enabled", True)),
        schedule=change.get("schedule"),
        instructions=change.get("instructions"),
        timezone=change.get("timezone"),
        sections=list(change["sections"]) if change.get("sections") is not None else None,
        who=_who(caller),
        project=str(project) if project else None,
    )
    if project:
        mine = next((p for p in result.projects if p.project == project), None)
        if mine is None:
            return "briefing set"
        when = f"own schedule {mine.schedule}" if mine.schedule else "part of the global briefing"
        return f"project briefing {mine.name}: {when}" + ("" if mine.enabled else ", off")
    return f"briefing {'on: ' + result.schedule if result.enabled else 'off'}"


def _in_place(service: JarvisService, change: dict[str, Any], _choices: list[int] | None) -> bool:
    """After a restart in mid-apply: do the saved setting AND the scheduler job hold the change?"""
    core = service.core
    jobs = briefing.jobs_now(core)
    if jobs is None:
        return False
    root = str(change.get("project") or "")
    if change.get("scope") == "project":
        entry = briefing.project_entry(core, root)
        if entry is None:
            return False
        state: Any = entry
        schedule_now = entry.schedule or ""
        mine = [j for j in jobs if (j.target_data or {}).get("project") == root]
    else:
        state = core.settings.jarvis.briefing
        schedule_now = state.schedule
        mine = [j for j in jobs if not (j.target_data or {}).get("project")]
    if bool(state.enabled) != bool(change.get("enabled", True)):
        return False
    if not change.get("enabled", True):
        return not mine
    wanted = {"schedule": schedule_now, "sections": list(state.sections),
              "timezone": state.timezone or "", "instructions": state.instructions}
    if not all(wanted[k] == change[k] for k in wanted if k in change):
        return False
    if change.get("scope") == "project" and not schedule_now:
        return not mine  # merged into the global briefing: no job of its own
    return len(mine) == 1 and mine[0].enabled and mine[0].spec == schedule_now


KIND = proposals.register(ProposalKindSpec(
    name="briefing", prepare=_prepare, render=_render, apply=_apply, reconcile=_in_place))


async def briefing_propose(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from snowpea_core.jarvis import proposal_tools

    # prepare is synchronous: bring the project names up to date first.
    await jt._service(ctx).projects.roots()
    return await proposal_tools._propose(ctx, "briefing", args)


def tools() -> list[Tool]:
    return [
        jt._tool(
            "briefing_propose",
            "Propose the periodic briefing, or one project's own briefing, to the person. They "
            "confirm on a card; the server then writes the setting. scope 'global' or "
            "'project' (with project: a name or alias from project_list). time 'HH:MM' and "
            "days ('weekdays', 'daily', 'weekends' or ['mon','thu']) say when; for a project, "
            "merge=true (or no time) makes it a block inside the global briefing instead of "
            "its own message. sections: sessions, waiting, todos, mail, calendar (a project: "
            "sessions, waiting, changes, todos). instructions are their words for it. Use this "
            "in a wake or in onboarding; inside the person's own request use briefing_set.",
            {
                "scope": {"type": "string", "enum": ["global", "project"]},
                "project": {"type": "string", "description": "A project's name or alias."},
                "enabled": {"type": "boolean", "description": "false proposes turning it off."},
                "time": {"type": "string", "description": "HH:MM, 24-hour."},
                "days": {"anyOf": [{"type": "string"},
                                   {"type": "array", "items": {"type": "string"}}]},
                "timezone": {"type": "string", "description": "IANA, e.g. Asia/Seoul."},
                "sections": {"type": "array", "items": {"type": "string"}},
                "instructions": {"type": "string"},
                "merge": {"type": "boolean",
                          "description": "Project only: a block inside the global briefing."},
                "note": {"type": "string",
                         "description": "Why, in one or two sentences (shown quoted as yours)."},
            },
            [],
            briefing_propose,
            tag="write",
        ),
    ]


__all__ = ["KIND", "briefing_propose", "tools"]
