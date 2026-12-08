"""``jarvis.loop.*``: a person's view of and controls over Jarvis's periodic review (M90 §18.9)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from snowpea_core.jarvis.service import service_of
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    Empty,
    JarvisLoopPauseParams,
    JarvisLoopReportsParams,
    JarvisLoopReportsResult,
    JarvisLoopResumeParams,
    JarvisLoopRunParams,
    JarvisLoopRunResult,
    JarvisLoopStatusResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:
    from snowpea_core.server.app_server import Core


async def loop_status_handler(
    _conn: RpcConnection, _params: Empty, core: Core,
) -> JarvisLoopStatusResult:
    return service_of(core).loop.status()


async def loop_run_handler(
    conn: RpcConnection, _params: JarvisLoopRunParams, core: Core,
) -> JarvisLoopRunResult:
    from snowpea_core.server import person_gate

    # M90 review §9: the review runs for the person who asked, under their ceiling.
    started, reason = service_of(core).loop.request_run(who=person_gate.snapshot(conn))
    return JarvisLoopRunResult(started=started, reason=reason)


async def loop_pause_handler(
    _conn: RpcConnection, params: JarvisLoopPauseParams, core: Core,
) -> JarvisLoopStatusResult:
    loop = service_of(core).loop
    try:
        loop.pause(params.until)
    except ValueError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc
    return loop.status()


async def loop_resume_handler(
    _conn: RpcConnection, _params: JarvisLoopResumeParams, core: Core,
) -> JarvisLoopStatusResult:
    loop = service_of(core).loop
    loop.resume()
    service_of(core).poke()
    return loop.status()


async def loop_reports_handler(
    _conn: RpcConnection, params: JarvisLoopReportsParams, core: Core,
) -> JarvisLoopReportsResult:
    return service_of(core).loop.reports(params.before, params.limit)


def register_jarvis_loop_handlers(dispatcher: RpcDispatcher) -> None:
    dispatcher.register("jarvis.loop.status", loop_status_handler)
    dispatcher.register("jarvis.loop.run", loop_run_handler)
    dispatcher.register("jarvis.loop.pause", loop_pause_handler)
    dispatcher.register("jarvis.loop.resume", loop_resume_handler)
    dispatcher.register("jarvis.loop.reports", loop_reports_handler)
