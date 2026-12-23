"""``search.testModel`` — can this provider model be the search engine (1.88.0).

The desktop IDE and web settings screen ask this before they offer a model
as the ``provider_model`` engine.  It runs the same probe as ``snowpea
search model`` and ``/search model`` and saves nothing: the client writes
``search.model.*`` and the slot with ``settings.set`` when the person keeps it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from snowpea_core.server.protocol import SearchTestModelParams, SearchTestModelResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

#: Methods this module implements.
HANDLED_METHODS: tuple[str, ...] = ("search.testModel",)


async def search_test_model_handler(
    conn: RpcConnection, params: SearchTestModelParams, core: Core
) -> SearchTestModelResult:
    from snowpea_core.tools.search_providers import model_search

    result = await model_search.probe(
        getattr(core, "settings", None),
        params.provider.strip(),
        params.model.strip(),
        check_extract=params.checkExtract,
    )
    return SearchTestModelResult(
        provider=result.provider,
        model=result.model,
        search=result.search,
        extract=result.extract,
        results=result.hits,
        detail=result.detail or None,
        checkedAt=result.checked_at,
    )


def register_search_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    """Register every method in :data:`HANDLED_METHODS`."""
    dispatcher.register("search.testModel", search_test_model_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_search_handlers", "search_test_model_handler"]
