"""``jarvis.proposal.list`` (M90 §3, capability ``jarvisProposals``).

An open proposal is answered through its approval (``approval.respond`` on
``requestId``, with ``choices`` / ``action``); this method reads the history
``$SNOWPEA_HOME/jarvis/proposals.jsonl`` keeps (:mod:`snowpea_core.jarvis.proposals`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from snowpea_core.jarvis import proposals
from snowpea_core.jarvis.service import service_of
from snowpea_core.server.protocol import JarvisProposalListParams, JarvisProposalListResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

HANDLED_METHODS: tuple[str, ...] = ("jarvis.proposal.list",)


async def proposal_list_handler(
    _conn: RpcConnection | None, params: JarvisProposalListParams, core: Core
) -> JarvisProposalListResult:
    desk = proposals.desk_of(service_of(core))
    return JarvisProposalListResult(proposals=desk.list(params.state, params.limit))


def register_jarvis_proposal_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("jarvis.proposal.list", proposal_list_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_jarvis_proposal_handlers"]
