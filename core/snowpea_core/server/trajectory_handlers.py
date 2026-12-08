"""``session.trajectory`` (1.45.0, capability ``trajectory``; M17 2b)."""

from __future__ import annotations

import asyncio
import threading
from collections import OrderedDict
from typing import TYPE_CHECKING

from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    SessionTrajectoryParams,
    SessionTrajectoryResult,
    TrajectoryRow,
)
from snowpea_core.session import trajectory

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

HANDLED_METHODS: tuple[str, ...] = ("session.trajectory",)

#: Builders kept for the sessions read most recently; each folds only what was
#: appended since its last read.
CACHE_SIZE = 32
_BUILDERS: OrderedDict[str, trajectory.TrajectoryBuilder] = OrderedDict()
#: One lock per cached builder: it is fed on a worker thread, and two reads of
#: one session must not fold into it at the same time.
_LOCKS: dict[str, threading.Lock] = {}


def _builder(session_id: str) -> trajectory.TrajectoryBuilder:
    builder = _BUILDERS.pop(session_id, None) or trajectory.TrajectoryBuilder()
    _BUILDERS[session_id] = builder
    _LOCKS.setdefault(session_id, threading.Lock())
    while len(_BUILDERS) > CACHE_SIZE:
        gone, _ = _BUILDERS.popitem(last=False)
        _LOCKS.pop(gone, None)
    return builder


def _fold(
    store: object,
    session_id: str,
    builder: trajectory.TrajectoryBuilder,
    lock: threading.Lock,
    after: int,
    limit: int,
) -> tuple[list[dict[str, object]], int, bool]:
    """Feed ``builder`` what was stored since its last read; the rows to answer with.

    On a worker thread, a batch at a time: the first read of a long session
    decodes hundreds of thousands of tool rows, which held the event loop for
    most of a second and sat in memory whole (scale audit 2026-12-08).  The
    rows are copied under the lock, so a concurrent read never sees one
    half-folded.  Returns ``(wire rows, last seq, more)``.
    """
    with lock:
        store.fold_events_sync(  # type: ignore[attr-defined]
            session_id, builder.last_seq, builder.apply_all, kinds=trajectory.KINDS
        )
        rows = [
            row
            for row in builder.rows
            if row.seq > after or (row.endSeq is not None and row.endSeq > after)
        ]
        return [row.wire() for row in rows[-limit:]], builder.last_seq, len(rows) > limit


async def session_trajectory_handler(
    _conn: RpcConnection | None, params: SessionTrajectoryParams, core: Core
) -> SessionTrajectoryResult:
    from snowpea_core.server.person_gate import hide_task_worker

    await hide_task_worker(_conn, core, params.sessionId)
    store = getattr(core, "store", None)
    if store is None:
        raise RpcError(errors.INTERNAL, "no session store")
    known = core.sessions.get(params.sessionId) is not None
    if not known and await store.session(params.sessionId) is None:
        raise RpcError(errors.NOT_FOUND, f"no such session: {params.sessionId}")
    builder = _builder(params.sessionId)
    lock = _LOCKS.setdefault(params.sessionId, threading.Lock())
    after = max(0, int(params.afterSeq or 0))
    limit = max(1, int(params.limit or 2000))
    wires, last_seq, more = await asyncio.to_thread(
        _fold, store, params.sessionId, builder, lock, after, limit
    )
    return SessionTrajectoryResult(
        rows=[TrajectoryRow(**wire) for wire in wires],  # type: ignore[arg-type]
        lastSeq=last_seq,
        more=more,
    )


def register_trajectory_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("session.trajectory", session_trajectory_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_trajectory_handlers", "session_trajectory_handler"]
