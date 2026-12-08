"""RPC handlers for ``jarvis.browser.*`` — Jarvis's headless browser (M90 §7.2, WP6).

``status`` and ``stop`` are a person's (a remote web login too); ``start``
runs an executable, so it is a local person's only (``person_gate``).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from snowpea_core import browser_agents
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import JarvisBrowserStatusResult
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

HANDLED_METHODS: tuple[str, ...] = (
    "jarvis.browser.status",
    "jarvis.browser.start",
    "jarvis.browser.stop",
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


def register_jarvis_browser_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("jarvis.browser.status", status_handler)
    dispatcher.register("jarvis.browser.start", start_handler)
    dispatcher.register("jarvis.browser.stop", stop_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_jarvis_browser_handlers"]
