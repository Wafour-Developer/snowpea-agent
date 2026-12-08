"""M90 security round 2 (p34-verify.md, P4): watch generations.

A probe that started before the person removed and re-created the same watch must not
write its result into the new watch, and a probe's consent card must still be about the
watch it was raised for.  The MCP server is the scripted fake of ``test_m90_watches``.
"""

from __future__ import annotations

from typing import Any

from test_m90_proposals import Rig, _person, fake_chat, rig  # noqa: F401 - fixtures
from test_m90_watches import FakeMcp, mcp, probe  # noqa: F401 - the fixture

from snowpea_core.jarvis import watch_spec, watches
from snowpea_core.server.protocol import JarvisAgendaListParams, JarvisAgendaUpdateParams


async def test_a_stale_probe_never_writes_into_a_recreated_watch(
        rig: Rig, mcp: FakeMcp) -> None:  # noqa: F811
    await rig.jarvis_on()
    agenda = rig.service.agenda
    item = agenda.create(probe(), actor="person")
    watch = dict(item.watch or {})
    inner = mcp.call

    async def call(core: Any, server: str, tool: str, args: dict[str, Any]) -> str:
        # While the call runs, the person removes the watch and sets the same one again.
        agenda.update(JarvisAgendaUpdateParams(id=item.id, watch=None), actor="person")
        agenda.update(JarvisAgendaUpdateParams(id=item.id, watch=watch), actor="person")
        return await inner(core, server, tool, args)

    watches.call_tool = call  # undone by the mcp fixture's monkeypatch
    await rig.service.loop.watches.probes(rig.clock.now())
    assert len(mcp.calls) == 1
    state = watch_spec.state_of(agenda.get(item.id, actor="person").watch or {})
    assert "hash" not in state and "checkedAt" not in state


async def test_a_probe_consent_card_is_for_the_watch_it_was_raised_for(
        rig: Rig, mcp: FakeMcp) -> None:  # noqa: F811
    await rig.jarvis_on()
    result = await rig.tool("agenda_add", {
        "title": "Jira board", "kind": "mcp", "action": "watch",
        "watch": {"probe": {"server": "jira", "tool": "list", "args": {}}}})
    assert result.ok, result.error
    [request] = rig.pending()
    assert request.proposal is not None and request.proposal.kind == "mcp_probe"
    [item] = rig.service.agenda.list(JarvisAgendaListParams(), actor="person")
    # The watch changes while the card waits: the card no longer describes it.
    rig.service.agenda.update(JarvisAgendaUpdateParams(
        id=item.id, watch={"probe": {"server": "jira", "tool": "list",
                                     "args": {"board": "other"}}}), actor="person")
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"))
    await rig.settled(request.proposal.id, "failed")
    assert watches.confirmed_servers(rig.service) == set()
