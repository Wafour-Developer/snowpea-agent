"""Agenda tools bound to Jarvis's own session."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis import watch_spec, watches
from snowpea_core.jarvis.agenda import AgendaError
from snowpea_core.server.protocol import (
    AgendaItem,
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisAgendaListParams,
    JarvisAgendaUpdateParams,
    Payload,
)
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

if TYPE_CHECKING:
    from snowpea_core.jarvis.service import JarvisService


class _AddParams(JarvisAgendaCreateParams):
    source: Literal["jarvis", "loop", "request"] = "jarvis"


class _ListParams(JarvisAgendaListParams):
    id: str | None = None


def _item_result(item: AgendaItem) -> ToolResult:
    return jt._result(
        jt.fence("agenda", item.model_dump_json(exclude_none=True)),
        item=item.model_dump(mode="json"),
    )


async def agenda_list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    params = _ListParams.model_validate(args)
    if params.id is not None:
        return _item_result(service.agenda.get(params.id, actor="jarvis"))
    filters = JarvisAgendaListParams.model_validate(params.model_dump(exclude={"id"}))
    items = service.agenda.list(filters, actor="jarvis")
    fields = {"id", "title", "kind", "action", "project", "status", "dueAt", "nextCheckAt"}
    summary = [item.model_dump(mode="json", include=fields) for item in items]
    return jt._result(jt.fence("agenda", json.dumps(summary, ensure_ascii=False)),
                      items=summary)


async def agenda_add(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    params = _AddParams.model_validate(args)
    probe = _probe_of(params.watch)
    if probe is not None and not watches.is_read_tool(service.core, probe.server, probe.tool):
        raise jt.Refused(
            f"{probe.server}/{probe.tool} is not tagged read in mcp.permissions; only read "
            "tools can be probed, and only the person tags a tool read")
    item = service.agenda.create(params, actor="jarvis", source=params.source)
    await service.agenda_changed(item)
    result = _item_result(item)
    if probe is None or probe.server in watches.confirmed_servers(service):
        return result
    # The first probe of a server needs the person's one press (L14, §18.11.5).
    from snowpea_core.jarvis import proposal_tools

    try:
        await proposal_tools._propose(ctx, "mcp_probe", {
            "server": probe.server, "tool": probe.tool, "args": probe.args,
            "path": probe.path, "title": item.title,
        })
        said = (f"The probe waits until the person confirms reading {probe.server} (a card was "
                "put to them); it does not run before.")
    except jt.Refused as exc:
        said = (f"The probe does not run until the person confirms reading {probe.server}; "
                f"no card could be raised now ({exc}). The loop asks again later.")
    return jt._result(f"{result.output}\n{said}", **(result.meta or {}))


def _probe_of(watch: dict[str, Any] | None) -> watch_spec.ProbeWatch | None:
    try:
        cond = watch_spec.parse(watch)
    except watch_spec.WatchError as exc:
        raise jt.Refused(str(exc)) from exc
    return cond if isinstance(cond, watch_spec.ProbeWatch) else None


async def agenda_update(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    item = service.agenda.update(JarvisAgendaUpdateParams.model_validate(args), actor="jarvis")
    await service.agenda_changed(item)
    return _item_result(item)


async def agenda_close(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    item = service.agenda.close(JarvisAgendaCloseParams.model_validate(args), actor="jarvis")
    await service.agenda_changed(item)
    return _item_result(item)


def _tool(
    description: str, model: type[Payload], run: Any, *,
    write: bool = False, include: frozenset[str] | None = None,
) -> Tool:
    schema = model.model_json_schema()
    properties = schema["properties"]
    if include is not None:
        properties = {name: field for name, field in properties.items() if name in include}

    async def guarded(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            return await run(ctx, args)
        except AgendaError as exc:
            raise jt.Refused(str(exc)) from exc
        except ValidationError as exc:
            raise jt.Refused("invalid agenda tool arguments") from exc

    return jt._tool(run.__name__, description, properties, schema.get("required", []), guarded,
                    tag="write" if write else "read")


def factory(_service: JarvisService) -> list[Tool]:
    return [
        _tool(
            "List visible open agenda items. Filter by status, project or kind, or give an id "
            "to read that item's details and history.", _ListParams, agenda_list,
        ),
        _tool(
            "Add to your agenda with UTC ISO timestamps. A request item needs a sessionId. A "
            "watch makes the server check a condition every tick without a model and wake you "
            "only when it changed: {\"session\": id, \"until\": idle|error|stalled|waiting|"
            "closed}, {\"item\": agenda id} (true once it is closed), or a read probe "
            "{\"probe\": {\"server\", \"tool\", \"args\", \"path\"?}} of a read-tagged MCP "
            "tool (kind mcp; the person confirms each server once).",
            _AddParams, agenda_add, write=True,
        ),
        _tool(
            "Record a check or update status, dueAt or nextCheckAt. For a person's item, only "
            "add a note or change nextCheckAt.", JarvisAgendaUpdateParams, agenda_update,
            write=True,
            include=frozenset({"id", "status", "dueAt", "nextCheckAt", "note", "ledgerIds"}),
        ),
        _tool(
            "Mark an agenda item done and record the outcome.", JarvisAgendaCloseParams,
            agenda_close, write=True,
        ),
    ]
