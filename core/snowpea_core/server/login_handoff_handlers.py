"""RPC handlers for human steps and the view (M90 §9, WP8).

* ``browser.login.*`` and ``browser.view.*`` are a person's (``person_gate``):
  a local person, or a remote web login (which needs the step's ticket for a
  view and, through the tunnel, the terminal unlock).
* ``host.human.needed/ended`` and ``host.view.frame/ended`` come only from a
  core-launched browser (``settings_gate.CORE_HOST_ALLOWED`` lets ``host.*``
  through for those; everyone else is refused here as well).

Nothing here logs a code, a frame or an input event.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis import login_handoff
from snowpea_core.jarvis.login_handoff import StepError
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    BrowserLoginCancelParams,
    BrowserLoginCodeParams,
    BrowserLoginIdParams,
    BrowserLoginListParams,
    BrowserLoginListResult,
    BrowserLoginOpenParams,
    BrowserLoginOpenResult,
    BrowserLoginStateResult,
    BrowserViewAckParams,
    BrowserViewCloseParams,
    BrowserViewInputParams,
    BrowserViewOpenParams,
    BrowserViewOpenResult,
    HostHumanEndedParams,
    HostHumanNeededParams,
    HostViewEndedParams,
    HostViewFrameParams,
    Ok,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

_CODES = {
    "not_found": errors.NOT_FOUND,
    "invalid_params": errors.INVALID_PARAMS,
    "unauthorized": errors.UNAUTHORIZED,
    "unavailable": errors.UNAVAILABLE,
}


def _rpc(exc: StepError) -> RpcError:
    return RpcError(_CODES.get(exc.code, errors.UNAVAILABLE), str(exc), {"reason": exc.reason})


def _store(core: Core) -> login_handoff.HandoffStore:
    store = login_handoff.store_of(core)
    store.attach()
    return store


def _host_only(conn: RpcConnection) -> None:
    from snowpea_core.tools.host_tools import core_role

    if core_role(conn) is None:
        raise RpcError(errors.UNAUTHORIZED, "only a browser core launched may call this",
                       {"reason": "not_core_host"})


# -- the person ------------------------------------------------------------------


async def login_list_handler(_conn: RpcConnection, params: BrowserLoginListParams,
                             core: Core) -> BrowserLoginListResult:
    steps = _store(core).list(params.sessionId)
    return BrowserLoginListResult.model_validate({"handoffs": [s.wire() for s in steps]})


async def login_open_handler(conn: RpcConnection, params: BrowserLoginOpenParams,
                             core: Core) -> BrowserLoginOpenResult:
    store = _store(core)
    try:
        step = store.get(params.id)
    except StepError as exc:
        raise _rpc(exc) from None
    if not step.can_view:
        raise RpcError(errors.UNAVAILABLE, "this browser cannot show the page (no view)",
                       {"reason": "no_view"})
    if params.mode in ("view", "window"):
        return BrowserLoginOpenResult(mode="view")
    problem = login_handoff.remote_problem(core)
    if problem is not None:
        raise RpcError(errors.UNAVAILABLE,
                       "the phone view needs remote web access running (Settings › Remote "
                       "access) and jarvis.browser.remoteView on", {"reason": problem})
    _tunnel_gate(conn)
    ticket, expires = store.issue_ticket(step)
    return BrowserLoginOpenResult(
        mode="remote", ticket=ticket, expiresAt=login_handoff.iso(expires),
        webPath=login_handoff.web_path(step.id, ticket),
        link=login_handoff.remote_link(core, step.id, ticket))


async def login_code_handler(conn: RpcConnection, params: BrowserLoginCodeParams,
                             core: Core) -> BrowserLoginStateResult:
    # A code completes a login: through the tunnel it needs the terminal unlock too.
    _tunnel_gate(conn)
    try:
        out = await _store(core).answer_code(params.id, params.code)
    except StepError as exc:
        raise _rpc(exc) from None
    return BrowserLoginStateResult.model_validate(out)


async def login_done_handler(_conn: RpcConnection, params: BrowserLoginIdParams,
                             core: Core) -> BrowserLoginStateResult:
    try:
        out = await _store(core).done(params.id)
    except StepError as exc:
        raise _rpc(exc) from None
    return BrowserLoginStateResult.model_validate(out)


async def login_cancel_handler(_conn: RpcConnection, params: BrowserLoginCancelParams,
                               core: Core) -> BrowserLoginStateResult:
    try:
        out = await _store(core).cancel(params.id, params.reason)
    except StepError as exc:
        raise _rpc(exc) from None
    return BrowserLoginStateResult.model_validate(out)


def _tunnel_gate(conn: RpcConnection) -> None:
    """Through the tunnel, a logged-in tab is as sensitive as a terminal (§9.4)."""
    from snowpea_core.server.tunnel import require_terminal_unlock

    require_terminal_unlock(conn)


async def view_open_handler(conn: RpcConnection, params: BrowserViewOpenParams,
                            core: Core) -> BrowserViewOpenResult:
    from snowpea_core.server.person_gate import connection_kind

    store = _store(core)
    try:
        step = store.get(params.handoffId)
    except StepError as exc:
        raise _rpc(exc) from None
    if connection_kind(conn) == "remote_login":
        if login_handoff.remote_problem(core) == "remote_view_off":
            raise RpcError(errors.UNAVAILABLE, "the phone view is off (jarvis.browser.remoteView)",
                           {"reason": "remote_view_off"})
        _tunnel_gate(conn)
        if not store.use_ticket(step, params.ticket):
            raise RpcError(errors.UNAUTHORIZED,
                           "this view link is used, expired or for another step; open it "
                           "again from the login card", {"reason": "bad_ticket"})
    try:
        view = await store.open_view(step, conn, params.maxWidth)
    except StepError as exc:
        raise _rpc(exc) from None
    return BrowserViewOpenResult(viewId=view.view_id, width=view.width, height=view.height,
                                 maxFps=view.max_fps)


def _view(core: Core, conn: RpcConnection, view_id: str) -> login_handoff.View:
    try:
        return _store(core).view_of(view_id, conn)
    except StepError as exc:
        raise _rpc(exc) from None


async def view_input_handler(conn: RpcConnection, params: BrowserViewInputParams,
                             core: Core) -> Ok:
    view = _view(core, conn, params.viewId)
    events = [e.model_dump(mode="json", exclude_none=True) for e in params.events]
    try:
        sent = await _store(core).input(view, events)
    except StepError as exc:
        raise _rpc(exc) from None
    finally:
        events.clear()
    return Ok(ok=sent)


async def view_ack_handler(conn: RpcConnection, params: BrowserViewAckParams, core: Core) -> Ok:
    await _store(core).ack(_view(core, conn, params.viewId), params.seq)
    return Ok()


async def view_close_handler(conn: RpcConnection, params: BrowserViewCloseParams,
                             core: Core) -> Ok:
    view = _view(core, conn, params.viewId)
    await _store(core).stop_view(view, "stopped", tell_host=True)
    return Ok()


# -- the browser -----------------------------------------------------------------


async def human_needed_handler(conn: RpcConnection, params: HostHumanNeededParams,
                               core: Core) -> Ok:
    _host_only(conn)
    try:
        await _store(core).needed(conn, params.step.model_dump(mode="json"))
    except StepError as exc:
        raise _rpc(exc) from None
    return Ok()


async def human_ended_handler(conn: RpcConnection, params: HostHumanEndedParams,
                              core: Core) -> Ok:
    _host_only(conn)
    found = await _store(core).ended_by_host(conn, params.stepId, params.outcome)
    return Ok(ok=found is not None)


async def view_frame_handler(conn: RpcConnection, params: HostViewFrameParams,
                             core: Core) -> Ok:
    _host_only(conn)
    raw: dict[str, Any] = {"viewId": params.viewId, "seq": params.seq, "data": params.data,
                           "width": params.width, "height": params.height}
    return Ok(ok=await _store(core).frame(conn, raw))


async def view_ended_handler(conn: RpcConnection, params: HostViewEndedParams,
                             core: Core) -> Ok:
    _host_only(conn)
    await _store(core).view_ended_by_host(conn, params.viewId, params.reason)
    return Ok()


HANDLERS: dict[str, Any] = {
    "browser.login.list": login_list_handler,
    "browser.login.open": login_open_handler,
    "browser.login.code": login_code_handler,
    "browser.login.done": login_done_handler,
    "browser.login.cancel": login_cancel_handler,
    "browser.view.open": view_open_handler,
    "browser.view.input": view_input_handler,
    "browser.view.ack": view_ack_handler,
    "browser.view.close": view_close_handler,
    "host.human.needed": human_needed_handler,
    "host.human.ended": human_ended_handler,
    "host.view.frame": view_frame_handler,
    "host.view.ended": view_ended_handler,
}


def register_login_handoff_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    for name, handler in HANDLERS.items():
        dispatcher.register(name, handler)
    return dispatcher


__all__ = ["HANDLERS", "register_login_handoff_handlers"]
