"""RPC handlers added in protocol 1.6.0 for clients that host tools (snowpea-browser).

``tool.register`` / ``tool.unregister`` / ``tool.progress``, ``approval.ask``,
``session.attach`` / ``session.steer``, ``setup.status`` /
``setup.applyDefaults`` and ``provider.test``.  The design and the rules they
follow are in ``docs/design/m-browser-host-tools.md``; the host tool registry
itself is :mod:`snowpea_core.tools.host_tools`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from snowpea_core.permissions.allowlist import (
    LOCAL_DEV_REASON,
    local_dev_origin,
    once_only,
    site_of,
)
from snowpea_core.permissions.policy import MODE_MATRIX, READ_ONLY_REFUSED, RISK_BY_TAG
from snowpea_core.providers.base import ChatMessage
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    ApprovalAskParams,
    ApprovalAskResult,
    ApprovalEvaluateParams,
    ApprovalEvaluateResult,
    MemoryIngestParams,
    MemoryIngestResult,
    Ok,
    ProviderTestParams,
    ProviderTestResult,
    SessionArtifact,
    SessionArtifactsResult,
    SessionAttachmentsResult,
    SessionAttachParams,
    SessionAttachResult,
    SessionContinueParams,
    SessionContinueResult,
    SessionEvent,
    SessionEventsParams,
    SessionEventsResult,
    SessionIdParams,
    SessionNoticeParams,
    SessionPathsResult,
    SessionRenameParams,
    SessionSetAgentParams,
    SessionSetAgentResult,
    SessionSetBrowserProviderParams,
    SessionSetBrowserProviderResult,
    SessionSteerParams,
    SessionSteerResult,
    SessionToolContentParams,
    SessionToolContentResult,
    SettingsSetParams,
    SetupApplyDefaultsParams,
    SetupApplyDefaultsResult,
    SetupItem,
    SetupStatusParams,
    SetupStatusResult,
    ToolContentBlock,
    ToolProgressParams,
    ToolRegisterParams,
    ToolRegisterResult,
    ToolUnregisterParams,
    ToolUnregisterResult,
    TurnOutcomeParams,
    TurnOutcomeResult,
    UsageRow,
    UsageSummaryParams,
    UsageSummaryResult,
)
from snowpea_core.session.notices import (
    MAX_NOTICES,
    clip_notice_text,
    persist_session_notices,
)
from snowpea_core.session.workspace import MAX_ARTIFACTS, ensure_workspace, list_artifacts
from snowpea_core.tools.host_tools import (
    HOST_TOOLS,
    HostToolError,
    content_store,
    core_role,
    runs_on_host,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.server.rpc import RpcConnection, RpcDispatcher
    from snowpea_core.session.session import Session

log = logging.getLogger("snowpea.host")

#: Where a passed ``provider.test`` is remembered, under ``$SNOWPEA_HOME``.
SETUP_STATE_FILE = "setup-state.json"

#: Search providers that work without a key.
KEYLESS_SEARCH = frozenset({"ddgs"})


def _session(core: Core, session_id: str) -> Session:
    session = core.sessions.get(session_id)
    if session is None:
        raise RpcError(errors.NOT_FOUND, f"no such session: {session_id}")
    return session


# ---------------------------------------------------------------------------
# system.hello additions: identity, re-attach, keep-alive
# ---------------------------------------------------------------------------


#: Clients that use a daemon on purpose; their hello without ``holdSec`` lifts a hold.
ORDINARY_CLIENT_KINDS = frozenset({"tui", "desktop", "ide"})


def apply_hold(core: Core, params: Any) -> None:
    """``holdSec`` of a hello (1.40.0): see :mod:`snowpea_core.server.lifecycle`."""
    lifecycle = getattr(core, "lifecycle", None)
    if lifecycle is None:
        return
    hold = getattr(params, "holdSec", None)
    if hold is not None:
        lifecycle.running_turns = lambda: sum(
            1 for session in core.sessions.all() if session.current_turn is not None
        )
        lifecycle.set_hold(hold)
        log.info("idle timeout held to %ss by %s", lifecycle.hold_sec, params.clientKind)
    elif lifecycle.hold_sec is not None and params.clientKind in ORDINARY_CLIENT_KINDS:
        lifecycle.set_hold(None)
        log.info("idle timeout back to %ss: %s connected", lifecycle.idle_timeout_sec,
                 params.clientKind)


def _launch_live(core: Core, pid: int, role: str, me: Any) -> bool:
    """A connection other than ``me`` holds ``role`` for the launch ``pid`` now."""
    conns: list[Any] = [c for _s, c in HOST_TOOLS.role_hosts(role)]
    clients = getattr(getattr(core, "hub", None), "clients", None)
    with contextlib.suppress(Exception):
        conns += list(clients()) if callable(clients) else []
    return any(c is not me and not getattr(c, "closed", False)
               and getattr(c, "launch_pid", None) == pid
               and getattr(c, "host_role", None) == role for c in conns)


def role_grant(core: Core, conn: Any, params: Any) -> Any:
    """The launch record a browser hello's ``hostRole`` + ``launchNonce`` (+ clientId)
    is granted, after every check, or ``None`` (M90 §7.3, review #3, P3 review).

    Valid nonce of a live launch, for this clientId and exactly the claimed
    role; the socket held by that process (where the OS shows it); and a
    rotated-away launch nonce only while that launch has no live connection.
    """
    if getattr(params, "clientKind", None) != "browser":
        return None
    claimed = getattr(params, "hostRole", None) or "person"
    nonce = getattr(params, "launchNonce", None)
    if claimed == "person" or not nonce:
        return None
    from snowpea_core import browser_nonce

    try:
        granted = browser_nonce.verify(core.paths.home, nonce, client_id=params.clientId)
    except Exception:  # noqa: BLE001 - a broken record grants nothing
        log.warning("could not check a browser launch nonce", exc_info=True)
        return None
    if granted is None or granted.role != claimed:
        return None
    # Review #3: the socket must belong to that process (or a child of it)
    # where the OS lets core see it (Linux); a nonce read by another process
    # of the same user grants nothing there.
    peer = browser_nonce.peer_in_tree(
        granted.pid, getattr(conn, "peer_addr", None), getattr(conn, "sock_addr", None))
    if peer is False:
        log.warning("browser host %s: the launch nonce came from a process core did not "
                    "launch", params.clientId)
        return None
    if granted.superseded and _launch_live(core, granted.pid, granted.role, conn):
        # P3 review (Medium): the launch nonce was rotated away and that
        # launch's host is connected: a replay, not a host restart.
        log.warning("browser host %s: a rotated launch nonce was used again while its host "
                    "is connected", params.clientId)
        return None
    return granted


#: ``conn.__dict__`` key of the grant :func:`commit_grant` committed for the
#: hello being adopted: ``(LaunchRecord | None, next nonce | None)``.
_COMMITTED = "committed_grant"


def commit_grant(core: Core, conn: Any, params: Any) -> Any:
    """Grant a browser hello's role and rotate its nonce, as the LAST step of a
    hello every other check accepted (round 2, Medium).

    ``role_grant`` (and ``browser_nonce.verify`` under it) only read; this
    commits the rotation once (``browser_nonce.commit``, which looks the
    nonce up again under its lock).  A hello authenticated by the launch's
    scoped token whose grant does not hold any more is unauthorized: that
    token never makes a plain browser.
    """
    conn.__dict__.pop(_COMMITTED, None)
    pre = conn.__dict__.pop("pre_grant", None)
    if getattr(params, "clientKind", None) != "browser":
        return None
    claimed = getattr(params, "hostRole", None) or "person"
    nonce = getattr(params, "launchNonce", None)
    if claimed == "person" or not nonce:
        return None
    from snowpea_core import browser_nonce

    # The scoped-token hello already ran every check of role_grant (exactly once).
    granted = pre if pre is not None else role_grant(core, conn, params)
    following: str | None = None
    if granted is not None and granted.role == claimed:
        following = browser_nonce.new_nonce()
        try:
            committed = browser_nonce.commit(core.paths.home, nonce, following,
                                             client_id=params.clientId)
        except Exception:  # noqa: BLE001 - nothing was written: the old nonce keeps working
            log.warning("could not rotate a browser launch nonce", exc_info=True)
            committed, following = granted, None
        if committed is None or committed.role != claimed:
            granted, following = None, None
        else:
            granted = committed
    else:
        granted = None
    if granted is None and getattr(conn, "scoped_token", False):
        raise RpcError(errors.UNAUTHORIZED, "invalid token")
    conn.__dict__[_COMMITTED] = (granted, following)
    return granted


def adopt_hello(core: Core, conn: RpcConnection, params: Any) -> None:
    """Record a hello's client identity; re-bind that client's sessions; keep alive.

    A browser that restarts comes back on a new connection with the same
    ``clientId``: every session it started (and their subagents) makes the new
    connection its origin again, so approvals and ``tool.invoke`` reach it.
    """
    conn.client_kind = params.clientKind
    #: The client's own version (the browser gate's legacy cut-over, settings_gate).
    conn.client_version = getattr(params, "clientVersion", None)
    conn.client_id = params.clientId
    conn.instance_id = params.instanceId
    # M90 §7.3 (P3): a browser host's claimed role is granted only with the
    # launch nonce of a process core started and that still runs (pid + start
    # time; ``browser_nonce``), and only the role recorded for it.  Anything
    # else is a plain person browser.  The nonce is valid for that process's
    # whole life: every reconnect, host restart and core restart.
    conn.browser_profile_key = None
    conn.launch_pid = None
    conn.launch_nonce_next = None
    if params.clientKind == "browser":
        claimed = getattr(params, "hostRole", None) or "person"
        nonce = getattr(params, "launchNonce", None)
        conn.host_role_requested = claimed
        conn.launch_nonce = nonce
        conn.host_role = "person"
        if claimed != "person" and nonce:
            # Granted and rotated by commit_grant, after every hello check
            # (P3 review, round 2): the used nonce stops working once its
            # successor is used.
            if _COMMITTED not in conn.__dict__:
                commit_grant(core, conn, params)
            granted, following = conn.__dict__.pop(_COMMITTED, (None, None))
            if granted is not None and granted.role == claimed:
                conn.host_role = granted.role
                conn.browser_profile_key = granted.profile_key
                conn.launch_pid = granted.pid
                conn.launch_nonce_next = following
            else:
                log.info("browser host %s claimed role %s without a valid launch nonce",
                         params.clientId, claimed)
    else:
        conn.host_role_requested = None
        conn.launch_nonce = None
        conn.host_role = None
    if params.clientId:
        rebound = 0
        for session in core.sessions.all():
            if getattr(session, "origin_client_id", None) != params.clientId:
                continue
            origin = getattr(session, "origin_conn", None)
            if origin is None or origin is conn or getattr(origin, "closed", False):
                session.origin_conn = conn
                core.hub.subscribe(conn, session.id)
                rebound += 1
        if rebound:
            log.info("client %s re-attached to %d session(s)", params.clientId, rebound)
    apply_hold(core, params)
    if params.keepAlive and not conn.keep_alive:
        conn.keep_alive = True
        lifecycle = getattr(core, "lifecycle", None)
        if lifecycle is not None:
            lifecycle.increment("keepalive_clients")

            def _release(_conn: Any) -> None:
                lifecycle.increment("keepalive_clients", -1)

            conn.on_close.append(_release)


# ---------------------------------------------------------------------------
# tool.*
# ---------------------------------------------------------------------------


async def tool_register_handler(
    conn: RpcConnection, params: ToolRegisterParams, core: Core
) -> ToolRegisterResult:
    """``tool.register`` — add or replace this connection's host tools."""
    specs = [spec.model_dump(mode="json") for spec in params.tools]
    try:
        names = HOST_TOOLS.register(core, conn, specs, params.capabilities)
    except HostToolError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc
    # A routine held for this host starts now (addendum 11); in the
    # background, so registration answers at once.
    scheduler = getattr(core, "scheduler", None)
    if scheduler is not None:
        asyncio.ensure_future(scheduler.resume_waiting())
    return ToolRegisterResult(registered=names)


async def tool_unregister_handler(
    conn: RpcConnection, params: ToolUnregisterParams, core: Core
) -> ToolUnregisterResult:
    """``tool.unregister`` — remove some of this connection's host tools."""
    return ToolUnregisterResult(removed=HOST_TOOLS.unregister(conn, list(params.names)))


async def tool_progress_handler(
    conn: RpcConnection, params: ToolProgressParams, core: Core
) -> Ok:
    """``tool.progress`` (notification) — re-emit as ``session.event tool.progress``."""
    return Ok(
        ok=await HOST_TOOLS.progress(
            conn, params.callId, params.message, state=params.state, note=params.note
        )
    )


# ---------------------------------------------------------------------------
# approval.evaluate
# ---------------------------------------------------------------------------


async def approval_evaluate_handler(
    conn: RpcConnection, params: ApprovalEvaluateParams, core: Core
) -> ApprovalEvaluateResult:
    """``approval.evaluate`` — would the mode or a saved rule allow this? (1.40.0)

    For a host that asks the person itself (a browser driving a remote daemon)
    but wants to honour the "always allow" rules the person saved on *this*
    daemon.  The mode matrix may deny or allow outright; otherwise the caller's
    own profile's allowlist entries are consulted (global entries only cover
    their own ``clientId``, as for a session).  ``risk: "payment"`` and
    ``args.onceOnly`` skip the allowlist, as in ``approval.ask``.  Nothing is
    asked, stored or logged.
    """
    if not HOST_TOOLS.is_host(conn):
        raise RpcError(
            errors.UNAUTHORIZED, "only a host that registered tools may evaluate approvals"
        )
    if core_role(conn) is not None and (
        (params.risk or "").strip().lower() == PAYMENT_RISK or _MONEY_ASK.search(params.tool)
    ):
        # Review #6: payments are denied to a core-launched browser on both APIs.
        return ApprovalEvaluateResult(decision="deny", by="mode")
    matrix = MODE_MATRIX.get(params.mode, {}).get(params.permission, "ask")
    if matrix == "deny":
        return ApprovalEvaluateResult(decision="deny", by="mode")
    if matrix == "allow":
        return ApprovalEvaluateResult(decision="allow", by="mode")
    unremembered = (params.risk or "").strip().lower() == PAYMENT_RISK or once_only(params.args)
    if not unremembered and core.allowlist.matches(
        params.tool, params.args, site=params.site, host=conn.client_id
    ):
        return ApprovalEvaluateResult(decision="allow", by="allowlist")
    return ApprovalEvaluateResult(decision="ask", by="none")


# ---------------------------------------------------------------------------
# approval.ask
# ---------------------------------------------------------------------------


async def approval_ask_handler(
    conn: RpcConnection, params: ApprovalAskParams, core: Core
) -> ApprovalAskResult:
    """``approval.ask`` — a host escalates one action through the normal pipeline.

    Order: the mode matrix for the escalated tag (``deny`` stays deny), the
    allowlist for this tool on this site, then the session's approver. Only the
    connection whose host tools the session uses may ask.

    ``forceAsk`` (1.7.0): the mode matrix may only deny, never auto-allow, so a
    person is asked even in ``auto``. ``risk: "payment"`` skips the allowlist
    and is never remembered: the answer's scope is ``once`` whatever the
    approver picked, and no allowlist entry or session cache is written.
    ``args.onceOnly`` is never remembered by core either, but since 1.12.0
    the answer carries the scope the person picked, for the host to keep.
    """
    session = _session(core, params.sessionId)
    if not HOST_TOOLS.serves(session, conn.surface_id, params.tool):
        # M90 §7.8: the session's own host, or the core-launched browser that
        # serves its built-in browser_* calls.
        raise RpcError(
            errors.UNAUTHORIZED, "only the host whose tools this session uses may ask"
        )
    if core_role(conn) is not None and (
        (params.risk or "").strip().lower() == PAYMENT_RISK or _MONEY_ASK.search(params.tool)
    ):
        # M90 §7.4: purchases and payments are denied in a core-launched
        # browser (the host denies them too); nobody is asked.
        return ApprovalAskResult(decision="deny", by="mode")
    # A dotted action ("repl.upload") belongs to its tool ("repl"); the
    # allowlist is keyed by the full action, anchored to exactly that name.
    base = core.tools.get(params.tool, session) or core.tools.get(
        params.tool.split(".", 1)[0], session
    )
    if base is None:
        raise RpcError(errors.NOT_FOUND, f"{params.tool} is not a tool of this session")
    tool = replace(base, name=params.tool)
    detail = dict(params.detail or {})
    args = {**params.args, **({"detail": detail} if detail else {})}
    if params.reasonCode and not args.get("reasonCode"):
        # 1.56.0: a top-level reason code is shown and judged like args.reasonCode.
        args["reasonCode"] = params.reasonCode
    site = site_of(args, params.site or (str(detail["origin"]) if detail.get("origin") else None))
    payment = (params.risk or "").strip().lower() == PAYMENT_RISK
    # onceOnly (a host that cannot name the site): never matched against, or
    # stored as, a rule — the same as a payment, without forcing a person.
    unremembered = payment or once_only(args)
    from snowpea_core.agent.loop import AGENT_SWITCH_GUARD
    from snowpea_core.agent.subagent import agent_guarded

    guarded = agent_guarded(core, session)
    force = params.forceAsk or payment or guarded
    # A guarded turn's escalations are never remembered either (addendum 25).
    unremembered = unremembered or guarded
    read_only = bool(getattr(session, "read_only", False))
    if read_only and (params.permission in READ_ONLY_REFUSED or force):
        # A read-only delegation (addendum 23) changes nothing on the page and
        # never puts a question to the person: refused, not asked.
        return ApprovalAskResult(decision="deny", by="readOnly")
    matrix = MODE_MATRIX.get(session.mode, {}).get(params.permission, "ask")
    if force:
        # Only a deny may come from the mode; allow never does.
        if matrix == "deny":
            return ApprovalAskResult(decision="deny", by="mode")
    elif unremembered:
        # The mode matrix still speaks; the allowlist does not.
        if matrix == "deny":
            return ApprovalAskResult(decision="deny", by="mode")
        if matrix == "allow":
            return ApprovalAskResult(decision="allow", by="mode")
    else:
        from snowpea_core.security import enforce

        verdict = core.policy.decide(session.mode, params.permission, tool, args, session,
                                     checks_off=not enforce.enabled(core.settings))
        if verdict == "deny":
            return ApprovalAskResult(decision="deny", by="mode")
        if verdict == "allow":
            return ApprovalAskResult(
                decision="allow", by="mode" if matrix == "allow" else "allowlist"
            )
    # A local dev server navigation may be remembered for this project and
    # this origin; only such an ask is matched against those rules.
    local_dev = (
        local_dev_origin(params.tool, args, session.workdir) if not unremembered else None
    )
    if not unremembered and core.allowlist.matches(
        tool,
        args,
        workdir=session.workdir,
        site=site,
        host=session.host_tools_from,
        reason_code=LOCAL_DEV_REASON if local_dev else None,
    ):
        return ApprovalAskResult(decision="allow", by="allowlist")
    if read_only:
        return ApprovalAskResult(decision="deny", by="readOnly")
    decision = await core.approvals.request(
        session,
        params.tool,
        {**args, **({"site": site} if site else {})},
        risk=params.risk or RISK_BY_TAG.get(params.permission, "medium"),
        unattended=session.origin_conn is None,
        cancel_event=session.interrupt,
        note=params.reason,
        guard=AGENT_SWITCH_GUARD if guarded else None,
        scope_hint="project" if local_dev else ("site" if site and not unremembered else "once"),
        # A payment / onceOnly answer is never remembered: no cache, no entry.
        cacheable=not unremembered,
        site=site,
        tags=(params.permission,) if params.permission else None,
        # The action belongs to a tool this host registered and runs (resolved
        # from the session's registry above), so its code is the host's —
        # unless the tool itself is an ``exec`` tool.
        host_tool=runs_on_host(session, base) and base.permission != "exec",
    )
    scope = decision.scope if decision.scope in _SCOPES else "once"
    if payment or guarded:
        # A guarded turn's answer goes back as "once" too, so the host does
        # not keep it either (addendum 25).
        scope = "once"
    elif unremembered and decision.allowed:
        # onceOnly (1.12.0): the person's own choice goes back to the host,
        # which may keep it on its side (a local file it remembers by path).
        # Core stored nothing: no allowlist entry, no session cache.
        scope = decision.picked if decision.picked in _SCOPES else scope
    return ApprovalAskResult(
        decision="allow" if decision.allowed else "deny",
        scope=scope,  # type: ignore[arg-type]
        by=_decided_by(decision.by),
    )


#: ``approval.ask {risk}`` value whose answers are never remembered.
PAYMENT_RISK = "payment"
#: Money actions a core-launched browser never gets to ask for (M90 §7.4).
_MONEY_ASK = re.compile(
    r"(^|[._\-])(payments?|subscriptions?|subscribe|purchases?|recurring\w*|checkout)([._\-]|$)"
)
_SCOPES = ("once", "session", "project", "always", "site")

#: Host asks that are the person's whatever was delegated (1.56.0, owner's
#: exception table): money (``payment.confirm``, a recurring purchase or
#: subscription being created, changed or resumed — any action in a
#: ``payment.*`` / ``subscription.*`` / ``purchase.*`` / ``recurring*`` family),
#: ``use_tab`` (the person's own tabs) and ``repl.human`` (the host hands the
#: tab back to the person).  Matched on the action name.
_PERSON_ONLY_HOST_ASK = re.compile(
    r"(^|[._\-])(payments?|subscriptions?|subscribe|purchases?|recurring\w*|checkout)"
    r"([._\-]|$)|^use_tab([._\-]|$)|(^|\.)human$",
    re.IGNORECASE,
)


def person_only_host_ask(tool: str, risk: str | None, reason_code: str | None = None) -> bool:
    """A host ask only a person may answer: never Jarvis, never the engine alone.

    Also any ask whose reason code (``args.reasonCode`` or the ask's own) starts
    with ``payment`` (``payment.step``, ...)."""
    if (risk or "").strip().lower() == PAYMENT_RISK:
        return True
    if str(reason_code or "").strip().lower().startswith("payment"):
        return True
    return bool(_PERSON_ONLY_HOST_ASK.search(str(tool or "")))


def _decided_by(by: str) -> str:
    """``user`` for any person's answer (origin surface, a client, a chat)."""
    if by in ("timeout", "interrupted", "error", "origin-unreachable", "origin-no-answer",
              "origin-timeout"):
        return by
    return "user"


# ---------------------------------------------------------------------------
# session.attach / session.steer
# ---------------------------------------------------------------------------


async def session_attach_handler(
    conn: RpcConnection, params: SessionAttachParams, core: Core
) -> SessionAttachResult:
    """``session.attach`` — this connection becomes the session's origin.

    With ``hostToolsFrom`` the session's host tools are re-pointed to that
    browser connection too (addendum 7): a session created by an earlier
    browser launch gets its ``repl`` and ``browser_*`` back.  Any browser may
    attach to any session, a TUI, IDE, CLI or desktop one too (m31, the owner's
    decision of 2026-11-19, as before 0.2.97): it continues the conversation
    with its tools, and the session's approvals come to it.
    """
    session = _session(core, params.sessionId)
    target = params.hostToolsFrom
    if target and HOST_TOOLS.live_browser(target, [conn]) is None:
        raise RpcError(
            errors.INVALID_PARAMS,
            f"hostToolsFrom {target!r} is not an open connection of clientKind 'browser'",
        )
    from snowpea_core.server.settings_gate import host_choice_refusal

    host_choice_refusal(conn, target)  # security review 6, L-2
    # Only the live origin *connection* moves. ``origin_surface`` is what
    # opened the session ("browser", "tui", ...) and is never rewritten here,
    # in memory or in the store: a browser root must stay a browser root.
    session.origin_conn = conn
    if params.locale is not None:
        from snowpea_core.agent.agent import locale_tag

        session.locale = locale_tag(params.locale) or session.locale
    if getattr(conn, "client_id", None):
        session.origin_client_id = conn.client_id
    core.hub.subscribe(conn, session.id)
    if target and target != session.host_tools_from:
        session.host_tools_from = target
        if core.store is not None:
            await core.store.update_host_tools_from(session.id, target)
        await core.sessions.announce_sessions_changed("host", session.id)
    return SessionAttachResult(
        sessionId=session.id,
        hostTools=HOST_TOOLS.names_for(session),
        hostToolsFrom=session.host_tools_from,
    )


def _is_browser_session(session: Session) -> bool:
    return getattr(session, "origin_surface", None) == "browser" or bool(
        getattr(session, "host_tools_from", None)
    )


def _may_set_agent(conn: RpcConnection, session: Session) -> bool:
    """Whether ``conn`` may switch ``session``'s agent (host-security-review).

    Allowed: the session's origin connection; for a browser session, the
    connection that is its ``hostToolsFrom`` host; a non-browser surface
    (TUI, IDE, CLI) for a session it originated or that is not a browser
    session. Any other connection — another browser profile above all — may
    not widen a browser root to ``browser-code``.
    """
    if session.origin_conn is not None and session.origin_conn is conn:
        return True
    surface = getattr(conn, "surface_id", None)
    client_id = getattr(conn, "client_id", None)
    originated = (surface is not None and session.origin_surface == surface) or (
        client_id is not None and getattr(session, "origin_client_id", None) == client_id
    )
    if _is_browser_session(session):
        host = getattr(session, "host_tools_from", None)
        if host and host in (client_id, surface):
            return True
        if host and surface is not None and HOST_TOOLS.owner_of(session) == surface:
            return True
        return originated
    if getattr(conn, "client_kind", None) == "browser":
        return originated
    return True


async def session_set_agent_handler(
    conn: RpcConnection, params: SessionSetAgentParams, core: Core
) -> SessionSetAgentResult:
    """``session.setAgent`` — run as a definition (or none) from the next model call.

    Only the session's own surfaces may switch it (see :func:`_may_set_agent`);
    others get ``unauthorized``.
    """
    from snowpea_core.agent.session_agent import UnknownAgent, switch_agent

    session = _session(core, params.sessionId)
    if not _may_set_agent(conn, session):
        raise RpcError(
            errors.UNAUTHORIZED,
            "only the session's origin connection, its browser host or the owner's "
            "own surfaces may change its agent",
        )
    task = getattr(session, "turn_task", None)
    running = session.current_turn is not None or (task is not None and not task.done())
    # Addendum 25: set before the switch awaits anything, so no call of the
    # new agent slips in between; the person's next prompt lifts it.
    was_guarded = session.agent_guard
    guarded = bool(params.guardTurn and running)
    if guarded:
        session.agent_guard = True
    try:
        agent = await switch_agent(core, session, (params.agent or "").strip() or None)
    except UnknownAgent as exc:
        session.agent_guard = was_guarded
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc
    return SessionSetAgentResult(sessionId=session.id, agent=agent, guarded=guarded)


async def session_set_active_handler(
    conn: RpcConnection, params: SessionIdParams, core: Core
) -> Ok:
    """``session.setActive`` — the thread the user is looking at becomes the active one.

    The owner's messenger shares that session's questions and approvals
    (``gateway.<platform>.shareActive``).  The same surfaces that may switch a
    session's agent may mark it (see :func:`_may_set_agent`); a subagent or a
    scheduled run is not a conversation and is refused.
    """
    session = _session(core, params.sessionId)
    if str(getattr(conn, "surface_id", "") or "").startswith("gateway:") or not _may_set_agent(
        conn, session
    ):
        raise RpcError(
            errors.UNAUTHORIZED, "only the owner's own surfaces may mark a session active"
        )
    if not core.sessions.mark_active(session):
        raise RpcError(errors.INVALID_PARAMS, f"{session.id} is a {session.kind} session")
    return Ok(ok=True)


async def session_set_browser_provider_handler(
    _conn: RpcConnection, params: SessionSetBrowserProviderParams, core: Core
) -> SessionSetBrowserProviderResult:
    """``session.setBrowserProvider`` — the user's per-session browser choice.

    Only a client calls this, on the user's explicit word; no tool reaches it,
    so the model can never switch a browser session to core's own browser.
    """
    session = _session(core, params.sessionId)
    session.browser_provider = None if params.provider == "host" else "local"
    if core.store is not None:
        await core.store.update_browser_provider(session.id, session.browser_provider)
    await core.sessions.announce_sessions_changed("browserProvider", session.id)
    return SessionSetBrowserProviderResult(sessionId=session.id, browserProvider=params.provider)


async def usage_summary_handler(
    _conn: RpcConnection, params: UsageSummaryParams, core: Core
) -> UsageSummaryResult:
    """``usage.summary`` — token totals from stored usage events.

    Events stored before 1.7.0 carry no provider/model; they are counted under
    the session's current one.
    """
    if core.store is None:
        return UsageSummaryResult(groupBy=params.groupBy)
    stored = await core.store.usage_events(params.since, params.until)

    def add_up() -> dict[str, list[int]]:
        # On a worker thread: a long-used home holds one usage row per turn.
        totals: dict[str, list[int]] = {}
        for row in stored:
            try:
                payload = json.loads(row["payload_json"])
            except (TypeError, ValueError):
                continue
            provider = payload.get("provider") or row.get("provider") or "unknown"
            model = payload.get("model") or row.get("model") or "unknown"
            key = {
                "provider": provider,
                "model": f"{provider}:{model}",
                "session": str(row["session_id"]),
                "day": str(row["ts"])[:10],
            }[params.groupBy]
            bucket = totals.setdefault(key, [0, 0, 0])
            bucket[0] += int(payload.get("inputTokens") or 0)
            bucket[1] += int(payload.get("outputTokens") or 0)
            bucket[2] += 1
        return totals

    totals = await asyncio.to_thread(add_up)
    rows = sorted(
        (
            UsageRow(key=key, inputTokens=i, outputTokens=o, calls=c)
            for key, (i, o, c) in totals.items()
        ),
        key=lambda r: r.inputTokens + r.outputTokens,
        reverse=True,
    )
    return UsageSummaryResult(
        groupBy=params.groupBy,
        rows=rows,
        inputTokens=sum(r.inputTokens for r in rows),
        outputTokens=sum(r.outputTokens for r in rows),
    )


async def memory_ingest_handler(
    _conn: RpcConnection, params: MemoryIngestParams, core: Core
) -> MemoryIngestResult:
    """``memory.ingest`` — remember visited pages (browser namespace)."""
    from snowpea_core.memory import services as memory_services
    from snowpea_core.memory.browser import ingest

    counts = await ingest(
        memory_services(core).store,
        [item.model_dump() for item in params.items],
        params.sessionId,
    )
    return MemoryIngestResult(**counts)


async def session_notice_handler(
    _conn: RpcConnection, params: SessionNoticeParams, core: Core
) -> Ok:
    """``session.notice`` — queue a [system] line for the next model call."""
    session = _session(core, params.sessionId)
    text = clip_notice_text(params.text)
    if not text:
        raise RpcError(errors.INVALID_PARAMS, "text is empty")
    if len(session.pending_notices) < MAX_NOTICES:
        session.pending_notices.append(text)
        if core.store is not None:
            await persist_session_notices(core.store, session)
    return Ok(ok=True)


async def session_rename_handler(
    _conn: RpcConnection, params: SessionRenameParams, core: Core
) -> Ok:
    """``session.rename`` — set (or clear) the title, persist it, tell every client."""
    session = _session(core, params.sessionId)
    title = params.title.strip()[:200] or None
    session.title = title
    if core.store is not None:
        await core.store.update_title(session.id, title)
    await core.sessions.announce_sessions_changed("renamed", session.id)
    return Ok(ok=True)


async def session_attachments_handler(
    _conn: RpcConnection, params: SessionIdParams, core: Core
) -> SessionAttachmentsResult:
    """``session.attachments`` — what the user attached, as attached (1.23.0)."""
    from snowpea_core.tools.host_tools import root_attachments

    session = _session(core, params.sessionId)
    return SessionAttachmentsResult(attachments=root_attachments(core, session))


async def session_artifacts_handler(
    _conn: RpcConnection, params: SessionIdParams, core: Core
) -> SessionArtifactsResult:
    """``session.artifacts`` — what the session saved for the user."""
    from snowpea_core.session.paths import DOWNLOADS, GITIGNORE, resolve

    session = _session(core, params.sessionId)
    root = ensure_workspace(core.paths.home, session)
    rows = list_artifacts(root)
    folders = resolve(session, core)
    if folders.has_project:
        # A project's .snowpea-downloads/ (1.71.0), named .snowpea-downloads/<path>;
        # its .gitignore is core's, not a download.
        downloads = [
            row
            for row in list_artifacts(folders.workdir, sub=DOWNLOADS)
            if row["name"] != GITIGNORE
        ]
        for row in downloads:
            row["name"] = f"{DOWNLOADS}/{row['name']}"
        if downloads:
            rows = sorted(rows + downloads, key=lambda row: row["modifiedAt"], reverse=True)
            rows = rows[:MAX_ARTIFACTS]
    return SessionArtifactsResult(
        workspaceDir=str(root),
        artifacts=[SessionArtifact(**row) for row in rows],
    )


async def session_paths_handler(
    _conn: RpcConnection, params: SessionIdParams, core: Core
) -> SessionPathsResult:
    """``session.paths`` — where the session's results, downloads and scratch go (1.71.0)."""
    from snowpea_core.session.paths import resolve

    session = _session(core, params.sessionId)
    ensure_workspace(core.paths.home, session)
    return SessionPathsResult(**resolve(session, core).wire())


async def _stored(core: Core, session_id: str) -> bool:
    """Whether ``session_id`` is a saved session, open or not."""
    store = getattr(core, "store", None)
    if store is None:
        return False
    try:
        return await store.session(session_id) is not None
    except Exception:  # noqa: BLE001 - an unreadable store finds nothing
        return False


async def session_events_handler(
    _conn: RpcConnection, params: SessionEventsParams, core: Core
) -> SessionEventsResult:
    """``session.events`` — a session's saved events, without resuming it (1.27.0).

    Nothing changes: the caller is not subscribed, does not become the session's
    surface, and a closed session stays closed.
    """
    from snowpea_core.server.person_gate import hide_task_worker

    await hide_task_worker(_conn, core, params.sessionId)
    if core.sessions.get(params.sessionId) is None and not await _stored(core, params.sessionId):
        raise RpcError(errors.NOT_FOUND, f"no such session: {params.sessionId}")
    if core.store is None:
        return SessionEventsResult(sessionId=params.sessionId)
    # The newest seq first, and the page capped at it: an event written in
    # between is then "more", never a lastSeq the page claims to have reached.
    last_seq = await core.store.max_seq(params.sessionId)
    if params.beforeSeq is not None:
        # Backwards from beforeSeq, on a worker thread: the log is read only as
        # far as the newest `limit` (folded) events reach.
        store = core.store
        found, older, first_seq = await asyncio.to_thread(
            lambda: store.replay_sync(
                params.sessionId,
                params.afterSeq,
                coalesce=params.coalesce,
                limit=params.limit,
                before_seq=params.beforeSeq,
            )
        )
        return SessionEventsResult(
            sessionId=params.sessionId,
            events=[SessionEvent.model_validate(event) for event in found],
            more=older,
            lastSeq=last_seq,
            firstSeq=first_seq,
        )
    events, more = await core.store.events_page(
        params.sessionId, params.afterSeq, params.limit, up_to=last_seq
    )
    return SessionEventsResult(
        sessionId=params.sessionId,
        events=[SessionEvent.model_validate(event) for event in events],
        more=more,
        lastSeq=last_seq,
    )


async def turn_outcome_handler(
    conn: RpcConnection, params: TurnOutcomeParams, core: Core
) -> TurnOutcomeResult:
    """``turn.outcome`` — a browser client's verdict on one of its turns (1.27.0)."""
    from snowpea_core.config.paths import utc_now
    from snowpea_core.memory.safety import refusal, sensitive_kind
    from snowpea_core.session import events as event_builders

    client_id = getattr(conn, "client_id", None)
    if getattr(conn, "client_kind", None) != "browser" or not client_id:
        raise RpcError(errors.UNAUTHORIZED, "only a browser client may record a turn outcome")
    live = core.sessions.get(params.sessionId)
    if live is not None:
        owners = {live.host_tools_from, getattr(live, "origin_client_id", None)}
    else:
        row = await core.store.session(params.sessionId) if core.store is not None else None
        if row is None:
            raise RpcError(errors.NOT_FOUND, f"no such session: {params.sessionId}")
        owners = {row.get("host_tools_from")}
    if client_id not in owners:
        raise RpcError(errors.UNAUTHORIZED, "a browser client may judge only its own sessions")
    reason = (params.reason or "").strip() or None
    kind = sensitive_kind(reason) if reason else None
    if kind is not None:
        raise RpcError(errors.INVALID_PARAMS, refusal(kind), {"field": "reason"})
    payload: dict[str, Any] = {
        "turnId": params.turnId,
        "outcome": params.outcome,
        "by": params.by,
        "reason": reason,
    }
    if live is not None:
        event = await core.hub.emit(live.id, "turn.outcome", payload)
        return TurnOutcomeResult(seq=event.seq)
    # A closed session: appended after its last event, nobody to tell.
    assert core.store is not None
    seq = await core.store.max_seq(params.sessionId) + 1
    body = event_builders.validate("turn.outcome", payload)
    await core.store.append_event(params.sessionId, seq, "turn.outcome", body, utc_now())
    return TurnOutcomeResult(seq=seq)


async def session_tool_content_handler(
    _conn: RpcConnection, params: SessionToolContentParams, core: Core
) -> SessionToolContentResult:
    """``session.toolContent`` — a host result's blocks, images included.

    Recent results come from memory; older ones, and every one after a daemon
    restart, from the copy kept on disk. A saved thread need not be open.
    """
    if getattr(_conn, "host_role", None) not in (None, "person"):
        # P3 review (High): a browser core launched reads only the output of
        # calls it served itself (never another session's, nor older content).
        if HOST_TOOLS.call_owner(params.sessionId, params.callId) != _conn.surface_id:
            raise RpcError(errors.NOT_FOUND, f"no content kept for {params.callId}")
    if core.sessions.get(params.sessionId) is None and not await _stored(core, params.sessionId):
        raise RpcError(errors.NOT_FOUND, f"no such session: {params.sessionId}")
    blocks = await HOST_TOOLS.content_or_disk(
        params.sessionId, params.callId, content_store(core)
    )
    if blocks is None:
        raise RpcError(errors.NOT_FOUND, f"no content kept for {params.callId}")
    return SessionToolContentResult(
        callId=params.callId, content=[ToolContentBlock(**block) for block in blocks]
    )


async def session_steer_handler(
    conn: RpcConnection, params: SessionSteerParams, core: Core
) -> SessionSteerResult:
    """``session.steer`` — inject into the running turn, or start one."""
    session = _session(core, params.sessionId)
    text = params.text.strip()
    if not text:
        raise RpcError(errors.INVALID_PARAMS, "text is empty")
    if text.startswith("/"):
        # Refused whatever whitespace or control characters came first: an idle
        # steer becomes a prompt, and a trimmed "/..." would run as a command
        # (1.50.0, browser security review).
        raise RpcError(
            errors.STEER_SLASH_COMMAND,
            "a steer is plain text; send a slash command with session.prompt or command.run",
        )
    task = getattr(session, "turn_task", None)
    running = session.current_turn is not None or (task is not None and not task.done())
    if running:
        from snowpea_core.agent import loop as agent_loop
        from snowpea_core.server.person_gate import snapshot
        from snowpea_core.server.rpc import current_actor
        from snowpea_core.server.session_handlers import mark_active
        from snowpea_core.session import mode_guard

        who = snapshot(conn, current_actor(), origin="human")
        # web.remote.maxMode: a remote login adds no words to work above it.
        mode_guard.check_remote_max(who.kind, mode_guard.effective_mode(session),
                                    core.settings, "steering a session")
        mark_active(core, conn, session)
        # Security review 7, H-1: the running turn carries this caller's words now.
        agent_loop.note_caller(session, session.current_turn or "", who)
        # 0.2.91: the person typing here now is who the turn asks from now on.
        agent_loop.note_asker(core, session, who)
        from snowpea_core.jarvis import secret_scrub

        # M90 §4.1: a secret steered into Jarvis's running turn is removed before it is queued.
        text, removed = secret_scrub.scrub_text_for(session, text)
        if removed:
            text = f"{text}\n\n{secret_scrub.model_note(removed)}"
            secret_scrub.record(core, removed)
        # M90 §9.6.3 (b): a login steered into Jarvis's (or a Jarvis task's)
        # running turn is captured exactly as a prompt's is (review: the steer
        # path skipped it, so the pair reached the model and the event).
        from snowpea_core.agent.prompt_refs import capture_logins

        _clean, text = capture_logins(core, session, text, text)
        session.rpc_steers.append(text)
        session.user_waiting.set()
        return SessionSteerResult(ok=True, started=False)
    from snowpea_core.server.protocol import SessionPromptParams
    from snowpea_core.server.session_handlers import session_prompt_handler

    await session_prompt_handler(
        conn, SessionPromptParams(sessionId=session.id, text=text), core
    )
    return SessionSteerResult(ok=True, started=True)


#: Shortest gap between two system-initiated turns of one session.
CONTINUE_MIN_INTERVAL_SEC = 10.0
#: Keys remembered per session for ``session.continue`` idempotency.
CONTINUE_KEYS_MAX = 256


async def session_continue_handler(
    conn: RpcConnection, params: SessionContinueParams, core: Core
) -> SessionContinueResult:
    """``session.continue`` (1.8.0) — carry a session on without a user message.

    The browser host calls it when a tab handed to the user (``requestHuman``)
    comes back: a running turn gets the note at its next model call, and an
    idle session starts a turn whose input is the ``[system]`` note, marked
    ``initiator: "system"`` so no surface shows words the user never typed.
    """
    session = _session(core, params.sessionId)
    note = params.note.strip()
    if not note:
        raise RpcError(errors.INVALID_PARAMS, "note is empty")
    if str(getattr(conn, "surface_id", "") or "").startswith("gateway:") or not _may_set_agent(
        conn, session
    ):
        raise RpcError(errors.UNAUTHORIZED, "only the session's own surfaces may continue it")
    if session.is_subagent or getattr(session, "kind", "chat") != "chat":
        raise RpcError(errors.INVALID_PARAMS, f"{session.id} is not a chat session")
    from snowpea_core.agent import loop as agent_loop
    from snowpea_core.server.person_gate import accept_work

    # Security review 7, H-1: the note is this caller's words — the turn that
    # reads it is this caller's (and within web.remote.maxMode).
    who = accept_work(conn, core, session, "continuing a session")
    key = (params.idempotencyKey or "").strip()
    if key and key in session.continue_keys:
        return SessionContinueResult(started=False, duplicate=True)
    if key:
        if len(session.continue_keys) >= CONTINUE_KEYS_MAX:
            session.continue_keys.clear()
        session.continue_keys.add(key)
    reason = (params.reason or "handback").strip() or "handback"
    task = getattr(session, "turn_task", None)
    running = session.current_turn is not None or (task is not None and not task.done())
    if running:
        agent_loop.note_caller(session, session.current_turn or "", who)
        session.pending_notices.append(f"({reason}) {note}")
        if core.store is not None:
            await persist_session_notices(core.store, session)
        return SessionContinueResult(started=False, queued=True)
    now = time.monotonic()
    if now - session.last_system_start < CONTINUE_MIN_INTERVAL_SEC:
        # Too soon for another system turn; the note is not lost, it joins the
        # next model call like a session.notice.
        session.pending_notices.append(f"({reason}) {note}")
        if core.store is not None:
            await persist_session_notices(core.store, session)
        return SessionContinueResult(started=False, queued=True)
    session.last_system_start = now
    turn_id = agent_loop.start_turn(
        core,
        session,
        "",
        model_text=f"[system] ({reason}) {note}",
        initiator="system",
        reason=reason,
        who=who,
    )
    return SessionContinueResult(started=True, turnId=turn_id)


# ---------------------------------------------------------------------------
# setup.status / setup.applyDefaults / provider.test
# ---------------------------------------------------------------------------


def _setup_state(core: Core) -> dict[str, Any]:
    path = core.paths.home / SETUP_STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_setup_state(core: Core, state: dict[str, Any]) -> None:
    from snowpea_core.util.atomic import write_atomic

    write_atomic(core.paths.home / SETUP_STATE_FILE, json.dumps(state, indent=2))


def _configured_providers(core: Core) -> list[str]:
    return [info.vendor for info in core.providers.list() if info.configured]


def _search_keyless_ok(core: Core) -> bool:
    search = core.settings.search
    return search.provider in KEYLESS_SEARCH or bool(search.credentials.get(search.provider))


def _gateways_enabled(core: Core) -> list[str]:
    return [
        name
        for name, value in (core.settings.gateway or {}).items()
        if isinstance(value, dict) and value.get("enabled")
    ]


def setup_status(core: Core, profile: str) -> SetupStatusResult:
    """What setup still needs, for ``profile``."""
    configured = _configured_providers(core)
    tested = _setup_state(core).get("providerTested") or {}
    tested_ok = bool(tested.get("provider")) and tested.get("provider") in configured
    if profile == "browser":
        required = [
            SetupItem(
                id="provider",
                title="An LLM provider that answered a test call",
                done=tested_ok,
            )
        ]
    else:
        required = [
            SetupItem(id="provider", title="An LLM provider", done=bool(configured))
        ]
    settings = core.settings
    optional = [
        SetupItem(
            id="search",
            title="Web search (keyless default)",
            done=_search_keyless_ok(core),
            defaultApplied=settings.search.provider in KEYLESS_SEARCH,
        ),
        SetupItem(
            id="memory",
            title="Long-term memory",
            done=True,
            defaultApplied=bool(settings.memory.enabled),
        ),
        SetupItem(
            id="scheduler",
            title="Scheduled routines",
            done=True,
            defaultApplied=bool(settings.scheduler.enabled),
        ),
        SetupItem(
            id="gateways",
            title="Chat gateways (off by default)",
            done=True,
            defaultApplied=not _gateways_enabled(core),
        ),
        SetupItem(id="mode", title="Default mode: accept", done=True, defaultApplied=True),
    ]
    if profile == "browser":
        optional.append(
            SetupItem(
                id="browser",
                title="Browser actions run in the connected browser",
                done=True,
                defaultApplied=settings.browser.provider == "host",
            )
        )
    return SetupStatusResult(
        required=required,
        optional=optional,
        existingInstall=bool(configured) and bool(core.settings.providers),
        configuredProviders=configured,
    )


async def setup_status_handler(
    _conn: RpcConnection, params: SetupStatusParams, core: Core
) -> SetupStatusResult:
    return setup_status(core, params.profile)


#: What ``setup.applyDefaults`` fills in, per profile: dotted key -> value.
#: ``browser.provider`` is deliberately absent — "host" exists only while a
#: browser is attached, so it is never written globally; a session whose host
#: provides ``browser_*`` tools is routed to it per session instead
#: (``browser_providers.resolve_for_session``).
PROFILE_DEFAULTS: dict[str, dict[str, Any]] = {
    "default": {"search.provider": "ddgs", "memory.enabled": True, "scheduler.enabled": True},
    "browser": {"search.provider": "ddgs", "memory.enabled": True, "scheduler.enabled": True},
}


def _stored_settings(core: Core) -> dict[str, Any]:
    """The global ``settings.json`` as written, without model defaults filled in."""
    try:
        raw = json.loads(core.paths.settings_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def defaults_patch(
    stored: dict[str, Any], defaults: dict[str, Any]
) -> tuple[dict[str, Any], list[str], list[str]]:
    """``(patch, applied, skipped)``: only keys absent or null in ``stored`` are filled."""
    patch: dict[str, Any] = {}
    applied: list[str] = []
    skipped: list[str] = []
    for key, value in defaults.items():
        *parents, leaf = key.split(".")
        node: Any = stored
        for part in parents:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict) and node.get(leaf) is not None:
            skipped.append(key)
            continue
        target = patch
        for part in parents:
            target = target.setdefault(part, {})
        target[leaf] = value
        applied.append(key)
    return patch, applied, skipped


async def setup_apply_defaults_handler(
    conn: RpcConnection, params: SetupApplyDefaultsParams, core: Core
) -> SetupApplyDefaultsResult:
    """``setup.applyDefaults`` — fill in what is unset; never overwrite a user's value.

    A key counts as set when ``settings.json`` holds a non-null value for it,
    whatever that value is (addendum 6: a chosen ``exa_free`` search provider or
    ``local_chromium`` browser stays).  Gateways are never touched, and the
    default mode is already ``accept``.
    """
    patch, applied, skipped = defaults_patch(
        _stored_settings(core), PROFILE_DEFAULTS.get(params.profile, {})
    )
    if patch:
        from snowpea_core.server.settings_handlers import settings_set_handler

        await settings_set_handler(conn, SettingsSetParams(scope="global", patch=patch), core)
    return SetupApplyDefaultsResult(
        applied=applied, skipped=skipped, status=setup_status(core, params.profile)
    )


async def provider_test_handler(
    _conn: RpcConnection, params: ProviderTestParams, core: Core
) -> ProviderTestResult:
    """``provider.test`` — one short completion; remembered for ``setup.status``."""
    started = time.monotonic()
    model = params.model or ""
    try:
        provider = core.providers.get(params.provider, params.model)
        model = str(getattr(provider, "model", "") or model)
        chunks: list[str] = []
        echo: str | None = None
        stream = provider.stream(
            [ChatMessage(role="user", content="Reply with the single word: ok")],
            [],
            max_tokens=256,
        )
        async for event in stream:
            if event.kind == "text_delta" and event.text:
                chunks.append(event.text)
            reported = getattr(event, "model", None)
            if isinstance(reported, str) and reported:
                echo = reported
        reply = "".join(chunks).strip()
    except Exception as exc:  # noqa: BLE001 - the answer is the diagnosis
        return ProviderTestResult(
            ok=False,
            provider=params.provider,
            model=model,
            latencyMs=int((time.monotonic() - started) * 1000),
            error=f"{type(exc).__name__}: {exc}",
        )
    latency = int((time.monotonic() - started) * 1000)
    state = _setup_state(core)
    state["providerTested"] = {
        "provider": params.provider,
        "model": model,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        _save_setup_state(core, state)
    except OSError:  # pragma: no cover - a read-only home still answers the test
        log.warning("could not record the provider test", exc_info=True)
    return ProviderTestResult(
        ok=True,
        provider=params.provider,
        model=model,
        modelEcho=echo,
        latencyMs=latency,
        reply=reply[:200],
    )


def register_host_handlers(dispatcher: RpcDispatcher) -> None:
    from snowpea_core.tools.browser_providers.host import HOST_BROWSER

    HOST_BROWSER.bind(dispatcher.core)
    dispatcher.register("tool.register", tool_register_handler)
    dispatcher.register("tool.unregister", tool_unregister_handler)
    dispatcher.register("tool.progress", tool_progress_handler)
    dispatcher.register("approval.ask", approval_ask_handler)
    dispatcher.register("approval.evaluate", approval_evaluate_handler)
    dispatcher.register("session.attach", session_attach_handler)
    dispatcher.register("session.setBrowserProvider", session_set_browser_provider_handler)
    dispatcher.register("session.setAgent", session_set_agent_handler)
    dispatcher.register("session.steer", session_steer_handler)
    dispatcher.register("session.setActive", session_set_active_handler)
    dispatcher.register("session.continue", session_continue_handler)
    dispatcher.register("session.events", session_events_handler)
    dispatcher.register("turn.outcome", turn_outcome_handler)
    dispatcher.register("session.toolContent", session_tool_content_handler)
    from snowpea_core.server.fs_handlers import register_fs_handlers

    register_fs_handlers(dispatcher)
    dispatcher.register("session.artifacts", session_artifacts_handler)
    dispatcher.register("session.paths", session_paths_handler)
    dispatcher.register("session.attachments", session_attachments_handler)
    dispatcher.register("session.rename", session_rename_handler)
    dispatcher.register("session.notice", session_notice_handler)
    dispatcher.register("memory.ingest", memory_ingest_handler)
    dispatcher.register("usage.summary", usage_summary_handler)
    dispatcher.register("setup.status", setup_status_handler)
    dispatcher.register("setup.applyDefaults", setup_apply_defaults_handler)
    dispatcher.register("provider.test", provider_test_handler)


__all__ = ["adopt_hello", "register_host_handlers", "setup_status"]
