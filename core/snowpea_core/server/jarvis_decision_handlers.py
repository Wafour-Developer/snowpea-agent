"""The person's decision-record RPCs (M90 §18.6-18.7, capability jarvisPrecedents).

``jarvis.decisions.*`` list, revoke and narrow the person's precedents;
``jarvis.decision.correct`` is "Correct this" on one of Jarvis's direct answers.
Jarvis has no way in here: it only cites records through its own tools, and
creating one is a person's answer with ``remember`` or a confirmed proposal.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from snowpea_core.jarvis import answering
from snowpea_core.jarvis.decisions import DecisionError, DecisionNotFound, NotAPerson
from snowpea_core.jarvis.delegation import Caller
from snowpea_core.jarvis.service import service_of
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    JarvisDecisionCorrectParams,
    JarvisDecisionCorrectResult,
    JarvisDecisionRecord,
    JarvisDecisionsListParams,
    JarvisDecisionsListResult,
    JarvisDecisionsRevokeParams,
    JarvisDecisionsUpdateParams,
    JarvisOrdersListParams,
    JarvisOrdersListResult,
    JarvisOrdersRevokeParams,
    JarvisStandingOrder,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:
    from snowpea_core.server.app_server import Core


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except DecisionNotFound as exc:
        raise RpcError(errors.NOT_FOUND, str(exc)) from exc
    except DecisionError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc
    except NotAPerson as exc:
        raise RpcError(errors.JARVIS_PERSON_ONLY, str(exc), {"reason": "decision_record"}) \
            from exc


async def decisions_list_handler(
    _conn: RpcConnection, params: JarvisDecisionsListParams, core: Core,
) -> JarvisDecisionsListResult:
    service = service_of(core)
    records = answering.decisions_of(service).list(state=params.state, scope=params.scope)
    return JarvisDecisionsListResult(records=records, stats=answering.stats(service))


async def decisions_revoke_handler(
    conn: RpcConnection, params: JarvisDecisionsRevokeParams, core: Core,
) -> JarvisDecisionRecord:
    service = service_of(core)
    with _errors():
        return answering.decisions_of(service).revoke(
            params.id, caller=Caller.from_connection(conn), settings=core.settings)


async def decisions_update_handler(
    conn: RpcConnection, params: JarvisDecisionsUpdateParams, core: Core,
) -> JarvisDecisionRecord:
    service = service_of(core)
    with _errors():
        return answering.decisions_of(service).update(
            params.id, caller=Caller.from_connection(conn), settings=core.settings,
            scope=params.scope, target=params.target, expires_at=params.expiresAt,
            match=params.match)


async def decision_correct_handler(
    conn: RpcConnection, params: JarvisDecisionCorrectParams, core: Core,
) -> JarvisDecisionCorrectResult:
    result = await answering.correct(core, conn, params)
    return JarvisDecisionCorrectResult.model_validate(result)


async def orders_list_handler(
    _conn: RpcConnection, params: JarvisOrdersListParams, core: Core,
) -> JarvisOrdersListResult:
    """M90 §18.11.2: the person's standing orders (jarvisStandingOrders)."""
    from snowpea_core.jarvis import orders

    return JarvisOrdersListResult(
        orders=orders.book_of(service_of(core)).list(state=params.state))


async def orders_revoke_handler(
    conn: RpcConnection, params: JarvisOrdersRevokeParams, core: Core,
) -> JarvisStandingOrder:
    from snowpea_core.jarvis import orders

    with _errors():
        return orders.book_of(service_of(core)).revoke(
            params.id, caller=Caller.from_connection(conn), settings=core.settings)


def register_jarvis_decision_handlers(dispatcher: RpcDispatcher) -> None:
    dispatcher.register("jarvis.orders.list", orders_list_handler)
    dispatcher.register("jarvis.orders.revoke", orders_revoke_handler)
    dispatcher.register("jarvis.decisions.list", decisions_list_handler)
    dispatcher.register("jarvis.decisions.revoke", decisions_revoke_handler)
    dispatcher.register("jarvis.decisions.update", decisions_update_handler)
    dispatcher.register("jarvis.decision.correct", decision_correct_handler)
