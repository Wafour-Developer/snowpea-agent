"""RPC handlers for ``guidelines.*`` — the person's global guidelines (M90 §17).

``guidelines.get`` is a person's read (a remote web login too); ``guidelines.set``
is a local person's only (``person_gate.PERSON_METHODS``), because the file
shapes every session, the same reasoning as ``permission.allowlist.add``.  No
agent, Jarvis included, has a tool or a method that writes it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from snowpea_core import guidelines
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    GuidelinesGetResult,
    GuidelinesSetParams,
    GuidelinesSetResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

HANDLED_METHODS: tuple[str, ...] = ("guidelines.get", "guidelines.set")


async def guidelines_get_handler(
    _conn: RpcConnection, _params: Any, core: Core
) -> GuidelinesGetResult:
    before = guidelines.check_outside(core.paths.home)
    if before is not None:
        await guidelines.notify(core, before)
    return GuidelinesGetResult.model_validate(guidelines.info(core))


async def guidelines_set_handler(
    _conn: RpcConnection, params: GuidelinesSetParams, core: Core
) -> GuidelinesSetResult:
    # An outside edit not yet announced is announced first, so a surface that
    # saves over it has been told (and the stale check below refuses it).
    before = guidelines.check_outside(core.paths.home)
    if before is not None:
        await guidelines.notify(core, before)
    try:
        sha = guidelines.save(core, params.text, params.baseSha256)
    except guidelines.GuidelinesError as exc:
        code = {
            "stale": errors.GUIDELINES_STALE,
            "over_cap": errors.TOO_LARGE,
            "unsafe": errors.PROTECTED,
        }.get(exc.code, errors.INVALID_PARAMS)
        raise RpcError(code, str(exc), exc.details) from exc
    except OSError as exc:
        raise RpcError(errors.INTERNAL, f"could not write the global guidelines: {exc}") from exc
    await guidelines.notify(core, {"by": "set", "sha256": sha})
    return GuidelinesSetResult(sha256=sha)


def register_guidelines_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("guidelines.get", guidelines_get_handler)
    dispatcher.register("guidelines.set", guidelines_set_handler)
    return dispatcher


__all__ = [
    "HANDLED_METHODS",
    "guidelines_get_handler",
    "guidelines_set_handler",
    "register_guidelines_handlers",
]
