"""Remember explicit TUI model choices for future TUI chat sessions."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from snowpea_core.config.model_routing import ModelRoute
from snowpea_core.server.person_gate import is_person

if TYPE_CHECKING:
    from snowpea_core.server.app_server import Core

_KEY = "tui.last_model"


def is_tui_person(caller: Any) -> bool:
    return getattr(caller, "client_kind", None) == "tui" and is_person(caller, local=True)


async def load_model(core: Core) -> ModelRoute | None:
    if core.store is None:
        return None
    saved = await asyncio.to_thread(core.store.meta_get, _KEY)
    if saved is None:
        return None
    try:
        choice = json.loads(saved)
    except ValueError:
        return None
    if not isinstance(choice, dict):
        return None
    provider, model = choice.get("provider"), choice.get("model")
    if not isinstance(provider, str) or not provider or not core.providers.is_configured(provider):
        return None
    if model is not None and (not isinstance(model, str) or not model):
        return None
    return ModelRoute(provider, model)


async def remember_model(core: Core, caller: Any, route: ModelRoute | None) -> None:
    if not is_tui_person(caller) or core.store is None:
        return
    value = {"provider": route.provider, "model": route.model} if route is not None else None
    await asyncio.to_thread(core.store.meta_set, _KEY, json.dumps(value), replace=True)
