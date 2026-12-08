"""RPC handlers for ``storage.*`` — state.db growth control (capability storageMaintenance).

``storage.stats`` reports sizes; ``storage.compact`` folds old streaming
fragments and compacts old subagent sessions; ``storage.vacuum`` gives free
pages back to the disk.  Both writers default to a dry run, and all three are
a local person's only (``person_gate.PERSON_METHODS``): they rewrite stored
history.  The work is in ``session/growth.py`` and runs on a worker thread.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    StorageCompactParams,
    StorageCompactResult,
    StorageStatsResult,
    StorageVacuumParams,
    StorageVacuumResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher
from snowpea_core.session import growth

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

HANDLED_METHODS: tuple[str, ...] = ("storage.stats", "storage.compact", "storage.vacuum")

#: One storage.compact or storage.vacuum at a time.
_RUNNING = asyncio.Lock()


def _store(core: Core) -> Any:
    store = getattr(core, "store", None)
    if store is None:
        raise RpcError(errors.UNAVAILABLE, "no session store")
    return store


async def storage_stats_handler(
    _conn: RpcConnection, _params: Any, core: Core
) -> StorageStatsResult:
    stats = await asyncio.to_thread(growth.stats_sync, _store(core))
    fragment_days, subagent_days, _ = growth.configured(getattr(core, "settings", None))
    return StorageStatsResult(
        **stats, fragmentRetentionDays=fragment_days, subagentCompactionDays=subagent_days
    )


async def storage_compact_handler(
    _conn: RpcConnection, params: StorageCompactParams, core: Core
) -> StorageCompactResult:
    store = _store(core)
    fragment_days, subagent_days, _ = growth.configured(getattr(core, "settings", None))
    if params.fragmentDays is not None:
        fragment_days = params.fragmentDays or None
    if params.subagentDays is not None:
        subagent_days = params.subagentDays or None
    if not fragment_days and not subagent_days:
        raise RpcError(
            errors.INVALID_PARAMS,
            "nothing to compact: give fragmentDays or subagentDays, or set "
            "storage.fragmentRetentionDays / storage.subagentCompactionDays",
        )
    async with _RUNNING:
        report = await asyncio.to_thread(
            growth.compact_sync,
            store,
            fragment_days=fragment_days,
            subagent_days=subagent_days,
            dry_run=params.dryRun,
            skip=growth.live_ids(core),
        )
    return StorageCompactResult(**report.wire())


async def storage_vacuum_handler(
    _conn: RpcConnection, params: StorageVacuumParams, core: Core
) -> StorageVacuumResult:
    store = _store(core)
    if not params.dryRun and growth.busy(core):
        raise RpcError(errors.SESSION_BUSY, "a turn is running; vacuum when nothing runs")
    async with _RUNNING:
        out = await asyncio.to_thread(growth.vacuum_sync, store, dry_run=params.dryRun)
    return StorageVacuumResult(**out)


def register_storage_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("storage.stats", storage_stats_handler)
    dispatcher.register("storage.compact", storage_compact_handler)
    dispatcher.register("storage.vacuum", storage_vacuum_handler)
    return dispatcher


__all__ = [
    "HANDLED_METHODS",
    "register_storage_handlers",
    "storage_compact_handler",
    "storage_stats_handler",
    "storage_vacuum_handler",
]
