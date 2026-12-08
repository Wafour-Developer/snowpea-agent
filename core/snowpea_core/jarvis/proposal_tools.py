"""Jarvis's proposal tools (M90 §3.2) and the kinds WP1 ships.

Attached to the Jarvis session through ``service.hooks.tools`` like the
assistant tools.  Every tool that changes something here *proposes*: it puts a
card to the person (:mod:`snowpea_core.jarvis.proposals`) and returns at once;
the server applies the change only when a person confirms it.

WP1 ships one kind end to end, ``onboarding_notify`` (``notify_propose``): the
proactivity switches ``jarvis.proactive.*`` and ``jarvis.notify.*``, one picker
row per switch that would change.  The other kinds of §3.2 (onboarding steps,
Google connect, exposure, briefings, browser logins and private hosts) register
their own :class:`~snowpea_core.jarvis.proposals.ProposalKindSpec` in their
work packages and add their tools to :func:`factory`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis import action_tools, briefing_proposals, connect, proposals
from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis import watches as _watches  # noqa: F401 - registers mcp_probe
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.server.protocol import ProposalOption
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService


# -- onboarding_notify: jarvis.proactive.* / jarvis.notify.* ------------------------

#: The switches ``notify_propose`` may change, with what each means (en, ko).
NOTIFY_SWITCHES: dict[str, tuple[str, str]] = {
    "proactive.finished": ("Tell you when a session finishes", "세션이 끝나면 알림"),
    "proactive.error": ("Tell you when a session fails", "세션이 실패하면 알림"),
    "proactive.needsYou": ("Tell you when a session needs you", "세션에 내가 필요하면 알림"),
    "proactive.decided": ("Tell you what Jarvis decided", "자비스가 결정한 것을 알림"),
    "notify.inApp": ("Badge and list in the app", "앱 안의 배지와 목록"),
    "notify.os": ("System notifications", "시스템 알림"),
    "notify.messenger": ("Forward to your messenger", "메신저로 전달"),
}


def _switch_value(settings: Any, key: str) -> bool:
    section, name = key.split(".")
    return bool(getattr(getattr(settings.jarvis, section), name))


def _prepare_notify(service: JarvisService, args: dict[str, Any]) -> Draft:
    switches = args.get("switches")
    if not isinstance(switches, dict) or not switches:
        raise ProposalRefused(
            "switches maps setting names to true/false, e.g. {\"notify.os\": false}; names: "
            + ", ".join(NOTIFY_SWITCHES))
    wanted: dict[str, bool] = {}
    for raw, value in switches.items():
        key = str(raw).removeprefix("jarvis.")
        if key not in NOTIFY_SWITCHES:
            raise ProposalRefused(f"unknown switch {raw!r}; known: {', '.join(NOTIFY_SWITCHES)}")
        if not isinstance(value, bool):
            raise ProposalRefused(f"{raw} must be true or false")
        wanted[key] = value
    settings = service.core.settings
    change = {key: wanted[key] for key in NOTIFY_SWITCHES
              if key in wanted and _switch_value(settings, key) != wanted[key]}
    if not change:
        raise ProposalRefused("those switches are already set that way; nothing to propose")
    return Draft(target="notify", change={"set": change})


def _on_off(value: bool, locale: str) -> str:
    if locale == "ko":
        return "켜기" if value else "끄기"
    return "on" if value else "off"


def _render_notify(change: dict[str, Any], locale: str) -> Rendered:
    items = list((change.get("set") or {}).items())
    ko = locale == "ko"
    options = [
        ProposalOption(
            label=f"{NOTIFY_SWITCHES[key][1 if ko else 0]}: {_on_off(bool(value), locale)}",
            detail=f"jarvis.{key}",
            picked=True,
        )
        for key, value in items
        if key in NOTIFY_SWITCHES
    ]
    if ko:
        title = "자비스가 알림 방식을 바꾸자고 제안합니다"
        lines = [f"전역 설정 jarvis.proactive / jarvis.notify 중 {len(options)}개를 바꿉니다.",
                 "적용할 항목을 고른 뒤 확인하세요."]
    else:
        title = "Jarvis suggests how it keeps you informed"
        lines = [f"Changes {len(options)} global setting(s) under jarvis.proactive / "
                 "jarvis.notify.", "Pick the rows to apply, then confirm."]
    return Rendered(title=title, lines=lines, options=options)


async def _apply_notify(service: JarvisService, change: dict[str, Any],
                        choices: list[int] | None, _action: str | None, _caller: Any) -> str:
    items = [(key, bool(value)) for key, value in (change.get("set") or {}).items()
             if key in NOTIFY_SWITCHES]
    picked = [items[i] for i in (choices if choices is not None else range(len(items)))
              if 0 <= i < len(items)]
    if not picked:
        return "nothing picked; nothing changed"
    settings = service.core.settings
    before = {key: _switch_value(settings, key) for key, _value in picked}

    def put(values: dict[str, bool]) -> None:
        for key, value in values.items():
            section, name = key.split(".")
            setattr(getattr(settings.jarvis, section), name, value)

    # Review #9: written to settings.json before anyone acts on the new values.
    # Nothing yields between setting them and the (synchronous) save, so no
    # other task sees them unsaved; a failed save puts the old values back.
    put(dict(picked))
    try:
        await service._save_settings()
    except BaseException:
        put(before)
        raise
    await service._announce_settings()
    return ", ".join(f"jarvis.{key}={'on' if value else 'off'}" for key, value in picked)


def _notify_in_place(service: JarvisService, change: dict[str, Any],
                     choices: list[int] | None) -> bool:
    """At start: every confirmed switch already has its confirmed value (review #9)."""
    items = [(key, bool(value)) for key, value in (change.get("set") or {}).items()
             if key in NOTIFY_SWITCHES]
    picked = [items[i] for i in (choices if choices is not None else range(len(items)))
              if 0 <= i < len(items)]
    settings = service.core.settings
    return bool(picked) and all(_switch_value(settings, key) == value for key, value in picked)


NOTIFY_KIND = proposals.register(ProposalKindSpec(
    name="onboarding_notify",
    prepare=_prepare_notify,
    render=_render_notify,
    apply=_apply_notify,
    reconcile=_notify_in_place,
))


# -- the tools ------------------------------------------------------------------------


#: Caller kinds that are a person (``person_gate.connection_kind``).
_PERSON_KINDS = frozenset({"person", "remote_login"})


def person_request(ctx: ToolContext) -> str | None:
    """The id of the Jarvis turn running now when it is verifiably the person's
    own request (review #8); ``None`` otherwise.

    The turn's origin label alone is not enough (a browser host's prompt may
    carry ``human``).  It must also have a recorded person behind it: the
    caller snapshot of a person's connection (an app, the TUI, the local or
    remote web page), or a messenger turn the bridge saw the bound person
    start.  A turn that background notices joined (a wake's text, a worker's
    report) is not the person's alone, so it gets no exemption either.
    """
    session = ctx.session
    if not jt.human_turn(session):
        return None
    turn = getattr(session, "current_turn", None)
    if not turn or turn in (getattr(session, "noticed_turns", None) or ()):
        return None
    who = jt.cause(ctx)
    if getattr(who, "kind", None) in _PERSON_KINDS:
        return str(turn)
    if getattr(who, "kind", None) == "none":
        bridge = getattr(getattr(ctx.core, "gateway", None), "jarvis", None)
        person_turn = getattr(bridge, "person_turn", None)
        if callable(person_turn) and person_turn(str(turn)):
            return str(turn)
    return None


async def _propose(ctx: ToolContext, kind: str, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    from snowpea_core.util import i18n

    note = args.pop("note", None)
    desk = proposals.desk_of(service)
    try:
        record = await desk.propose(
            ctx.session, kind, args, note=note, person_turn=person_request(ctx),
            locale=i18n.current_locale())
    except ProposalRefused as exc:
        raise jt.Refused(str(exc)) from exc
    return jt._result(
        f"proposal {record.id} is waiting for the person: \"{record.title}\". Nothing changes "
        "until they confirm it on one of their surfaces; you will be told how it ends. Do not "
        "ask them to confirm it in words, and never answer it yourself.",
        proposalId=record.id, state=record.state,
    )


async def notify_propose(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return await _propose(ctx, "onboarding_notify", args)


async def proposal_list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    state = args.get("state")
    if state is not None and state not in (
            "open", "confirmed", "declined", "later", "expired", "cancelled", "failed"):
        raise jt.Refused("state is open, confirmed, declined, later, expired, cancelled or failed")
    rows = proposals.desk_of(service).list(state, limit=20)
    if not rows:
        return jt._result("no proposals")
    lines = [f"{r.id} · {r.kind} · {r.state} · {r.title} · made {r.createdAt}"
             + (f" · by {r.by}" if r.by else "") for r in rows]
    return jt._result("\n".join(lines))


_NOTE = {"type": "string",
         "description": "Why, in one or two sentences for the person (shown quoted as yours)."}


def factory(service: JarvisService) -> list[Tool]:
    del service
    return [
        *briefing_proposals.tools(),
        *connect.tools(),
        jt._tool(
            "notify_propose",
            "Propose how you keep the person informed: switches proactive.finished, "
            "proactive.error, proactive.needsYou, proactive.decided, notify.inApp, notify.os, "
            "notify.messenger (true/false). The person confirms on a card and picks which "
            "rows apply; the server changes the settings. Outside the person's own request "
            "at most one a day, and never again for 14 days after they decline.",
            {
                "switches": {"type": "object", "additionalProperties": {"type": "boolean"},
                             "description": "Setting name -> wanted value."},
                "note": _NOTE,
            },
            ["switches"],
            notify_propose,
            tag="write",
        ),
        jt._tool(
            "proposal_list",
            "Your proposals and how the person answered them, newest first.",
            {"state": {"type": "string",
                       "enum": ["open", "confirmed", "declined", "later", "expired",
                                "cancelled", "failed"]}},
            [],
            proposal_list,
        ),
        # M90 WP4: project_expose_request (jarvis/exposure.py).
        *_exposure_tools(),
        # M90 WP23: mcp_action proposals and standing orders (jarvis/action_tools.py).
        *action_tools.tools(),
    ]


def _exposure_tools() -> list[Tool]:
    from snowpea_core.jarvis import exposure

    return exposure.tools()


__all__ = ["NOTIFY_KIND", "NOTIFY_SWITCHES", "factory", "notify_propose", "proposal_list"]
