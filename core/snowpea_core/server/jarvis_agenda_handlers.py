"""The local person's agenda RPCs. Jarvis writes through its session tools."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from snowpea_core.jarvis.agenda import AgendaError, AgendaNotFound
from snowpea_core.jarvis.service import service_of
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    AgendaItem,
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisAgendaGetParams,
    JarvisAgendaListParams,
    JarvisAgendaListResult,
    JarvisAgendaUpdateParams,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:
    from snowpea_core.server.app_server import Core


@contextmanager
def _agenda_errors() -> Iterator[None]:
    try:
        yield
    except AgendaNotFound as exc:
        raise RpcError(errors.NOT_FOUND, str(exc)) from exc
    except AgendaError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc


async def agenda_list_handler(
    _conn: RpcConnection, params: JarvisAgendaListParams, core: Core,
) -> JarvisAgendaListResult:
    with _agenda_errors():
        return JarvisAgendaListResult(items=service_of(core).agenda.list(params, actor="person"))


async def agenda_get_handler(
    _conn: RpcConnection, params: JarvisAgendaGetParams, core: Core,
) -> AgendaItem:
    with _agenda_errors():
        return service_of(core).agenda.get(params.id, actor="person")


async def agenda_create_handler(
    _conn: RpcConnection, params: JarvisAgendaCreateParams, core: Core,
) -> AgendaItem:
    service = service_of(core)
    with _agenda_errors():
        item = service.agenda.create(params, actor="person")
    await service.agenda_changed(item)
    return item


async def agenda_update_handler(
    _conn: RpcConnection, params: JarvisAgendaUpdateParams, core: Core,
) -> AgendaItem:
    service = service_of(core)
    with _agenda_errors():
        item = service.agenda.update(params, actor="person")
    await service.agenda_changed(item)
    return item


async def agenda_close_handler(
    _conn: RpcConnection, params: JarvisAgendaCloseParams, core: Core,
) -> AgendaItem:
    service = service_of(core)
    with _agenda_errors():
        item = service.agenda.close(params, actor="person")
    await service.agenda_changed(item)
    return item


def register_jarvis_agenda_handlers(dispatcher: RpcDispatcher) -> None:
    dispatcher.register("jarvis.agenda.list", agenda_list_handler)
    dispatcher.register("jarvis.agenda.get", agenda_get_handler)
    dispatcher.register("jarvis.agenda.create", agenda_create_handler)
    dispatcher.register("jarvis.agenda.update", agenda_update_handler)
    dispatcher.register("jarvis.agenda.close", agenda_close_handler)
