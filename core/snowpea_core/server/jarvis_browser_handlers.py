"""RPC handlers for ``jarvis.browser.*`` — Jarvis's headless browser (M90 §7.2, WP6) —
and ``browser.profile.clear`` (§7.8.9).

``status`` and ``stop`` are a person's (a remote web login too); ``start``
runs an executable, and ``clearProfile`` / ``browser.profile.clear`` log every
site out, so those are a local person's only (``person_gate``).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from snowpea_core import browser_agents
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    BrowserProfileClearParams,
    BrowserProfileClearResult,
    JarvisBrowserStatusResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

HANDLED_METHODS: tuple[str, ...] = (
    "jarvis.browser.status",
    "jarvis.browser.start",
    "jarvis.browser.stop",
    "jarvis.browser.clearProfile",
    "browser.profile.clear",
)


async def _status(core: Core) -> JarvisBrowserStatusResult:
    service = browser_agents.service_of(core)
    found = await asyncio.to_thread(service.jarvis_status)
    return JarvisBrowserStatusResult.model_validate(
        {k: v for k, v in found.items() if v is not None})


async def status_handler(_conn: RpcConnection, _params: Any, core: Core
                         ) -> JarvisBrowserStatusResult:
    return await _status(core)


async def start_handler(_conn: RpcConnection, _params: Any, core: Core
                        ) -> JarvisBrowserStatusResult:
    service = browser_agents.service_of(core)
    service.attach()
    service.reset_failed("jarvis")
    try:
        await service.ensure("jarvis")
    except browser_agents.BrowserUnavailable as exc:
        raise RpcError(errors.UNAVAILABLE, str(exc), {"reason": exc.code}) from exc
    return await _status(core)


async def stop_handler(_conn: RpcConnection, _params: Any, core: Core
                       ) -> JarvisBrowserStatusResult:
    await browser_agents.service_of(core).stop("jarvis", reason="stopped by the person")
    return await _status(core)


async def clear_jarvis_profile_handler(_conn: RpcConnection, _params: Any, core: Core
                                      ) -> BrowserProfileClearResult:
    service = browser_agents.service_of(core)
    try:
        state, reason = await service.clear_jarvis_profile()
    except browser_agents.BrowserUnavailable as exc:
        raise RpcError(errors.PROTECTED, str(exc), {"reason": exc.code}) from exc
    return BrowserProfileClearResult(key="jarvis", state=state, reason=reason)  # type: ignore[arg-type]


async def _session_for_key(core: Core, session_id: str) -> Any:
    """The live session, or its stored row (with ``id``) for the key walk."""
    sessions = getattr(core, "sessions", None)
    live = sessions.get(session_id) if sessions is not None else None
    if live is not None:
        return live
    store = getattr(core, "store", None)
    row = None
    if store is not None:
        try:
            row = await store.session(session_id)
        except Exception:  # noqa: BLE001 - unknown: not found
            row = None
    if not row:
        raise RpcError(errors.NOT_FOUND, f"no such session: {session_id}")
    return {**dict(row), "id": session_id}


async def clear_profile_handler(_conn: RpcConnection, params: BrowserProfileClearParams,
                                core: Core) -> BrowserProfileClearResult:
    target = await _session_for_key(core, params.sessionId)
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE

    origin = (target.get("origin_surface") if isinstance(target, dict)
              else getattr(target, "origin_surface", None))
    if origin == TASK_WORKER_SURFACE or (
        not isinstance(target, dict) and browser_agents.jarvis_worker(core, target)
    ):
        raise RpcError(errors.INVALID_PARAMS,
                       "this session browses on Jarvis's profile; clear that with "
                       "jarvis.browser.clearProfile", {"field": "sessionId"})
    key = await browser_agents.profile_key_for(core, target)
    service = browser_agents.service_of(core)
    try:
        state, reason = await service.clear_outcome(key)
    except browser_agents.BrowserUnavailable as exc:
        raise RpcError(errors.PROTECTED, str(exc), {"reason": exc.code}) from exc
    return BrowserProfileClearResult(key=key, state=state, reason=reason)  # type: ignore[arg-type]


def register_jarvis_browser_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("jarvis.browser.status", status_handler)
    dispatcher.register("jarvis.browser.start", start_handler)
    dispatcher.register("jarvis.browser.stop", stop_handler)
    dispatcher.register("jarvis.browser.clearProfile", clear_jarvis_profile_handler)
    dispatcher.register("browser.profile.clear", clear_profile_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_jarvis_browser_handlers"]
