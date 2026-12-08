"""``jarvis.onboarding.*`` (M90 §2, capability ``jarvisOnboarding``).

The person's view of Jarvis's setup steps (:mod:`snowpea_core.jarvis.onboarding`):
read them, run setup again, or set one step from Settings.  None of these
applies a setting; a step's change is made through its proposal.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from snowpea_core.jarvis.onboarding import OnboardingError, onboarding_of
from snowpea_core.jarvis.service import service_of
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    JarvisOnboardingGetParams,
    JarvisOnboardingRestartParams,
    JarvisOnboardingSetParams,
    JarvisOnboardingState,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

HANDLED_METHODS: tuple[str, ...] = (
    "jarvis.onboarding.get",
    "jarvis.onboarding.restart",
    "jarvis.onboarding.set",
)


async def onboarding_get_handler(
    _conn: RpcConnection | None, _params: JarvisOnboardingGetParams, core: Core
) -> JarvisOnboardingState:
    return await onboarding_of(service_of(core)).refresh()


async def onboarding_restart_handler(
    _conn: RpcConnection | None, params: JarvisOnboardingRestartParams, core: Core
) -> JarvisOnboardingState:
    steps = onboarding_of(service_of(core))
    view = await steps.restart(params.reviewAll)
    # A running Jarvis picks setup up again on its own (a wake), on any surface.
    await steps.wake_for_restart()
    return view


async def onboarding_set_handler(
    _conn: RpcConnection | None, params: JarvisOnboardingSetParams, core: Core
) -> JarvisOnboardingState:
    try:
        return await onboarding_of(service_of(core)).mark(params.step, params.state)
    except OnboardingError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc


def register_jarvis_onboarding_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("jarvis.onboarding.get", onboarding_get_handler)
    dispatcher.register("jarvis.onboarding.restart", onboarding_restart_handler)
    dispatcher.register("jarvis.onboarding.set", onboarding_set_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_jarvis_onboarding_handlers"]
