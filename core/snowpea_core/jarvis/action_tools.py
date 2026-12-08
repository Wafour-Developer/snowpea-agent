"""Writes through MCP (M90 §18.11.2): ``mcp_action`` proposals and standing orders.

Jarvis holds no MCP, mail or write tools.  A write happens in exactly two ways:

1. **An ``mcp_action`` proposal** (:func:`mcp_action_propose`): the card shows
   the exact call — server, tool and every argument in full.  The person
   confirms with one press and the **server** makes exactly that call
   (:func:`_apply_action`): the arguments are the proposal's frozen snapshot
   (``proposals._Live.snapshot``), no model runs in between, nothing Jarvis
   sends afterwards is read.  It is the one proposal a tainted turn may still
   raise (a reply drafted from a mail is the point of it); the card then says
   so.  Mail is drafted this way and every send confirmed (L10).
2. **A standing order** (:mod:`snowpea_core.jarvis.orders`), proposed with
   :func:`standing_order_propose` quoting the person's own message.

The call's result reaches Jarvis inside an ``<untrusted source="mcp:…">``
fence, so the turn that reads it is tainted (§18.11.3).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import unicodedata
from typing import Any

from snowpea_core.jarvis import orders, proposals
from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis.orders import payment_refusal
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

#: Longest argument object a card shows (and the server sends), as JSON text.
ARGS_MAX = 40_000
#: Longest result text handed back to Jarvis.
RESULT_MAX = 4_000


def _schema_check(tool: Any, args: dict[str, Any]) -> None:
    schema = getattr(tool, "input_schema", None)
    if not isinstance(schema, dict) or not schema:
        return
    try:
        import jsonschema
    except ImportError:  # pragma: no cover - a declared dependency
        return
    try:
        jsonschema.validate(args, schema)
    except jsonschema.ValidationError as exc:
        raise ProposalRefused(f"the arguments do not fit {tool.name}: {exc.message[:200]}") \
            from exc
    except jsonschema.SchemaError:
        return


def _prepare_action(service: Any, args: dict[str, Any]) -> Draft:
    from snowpea_core.tools import mcp_client

    server = str(args.get("server") or "").strip()
    tool = str(args.get("tool") or "").strip()
    call = args.get("args")
    if not server or not tool:
        raise ProposalRefused("name the MCP server and the tool (without the mcp__ prefix)")
    if call is None:
        call = {}
    if not isinstance(call, dict):
        raise ProposalRefused("args is the call's argument object")
    registered = orders._registered(service.core, server, tool)
    if registered is None:
        raise ProposalRefused(f"{server} has no tool {tool!r}, or it is not connected")
    paying = payment_refusal(tool, registered.input_schema, call)
    if paying is not None:
        raise ProposalRefused(paying)
    try:
        text = json.dumps(call, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ProposalRefused(f"args must be plain JSON: {exc}") from exc
    if len(text) > ARGS_MAX:
        raise ProposalRefused(f"the arguments are longer than {ARGS_MAX} characters")
    _schema_check(registered, call)
    change: dict[str, Any] = {
        "server": server, "tool": tool, "args": call,
        "tag": mcp_client.permission_for(service.core, server, tool),
        # P4 review: the confirmation is for this connector and this tool as they are now.
        "binding": orders.binding_of(service.core, server, tool),
    }
    if args.get("itemId"):
        change["itemId"] = str(args["itemId"])[:80]
    if args.get("_tainted"):
        change["tainted"] = str(args["_tainted"])[:200]
    digest = hashlib.sha256(f"{server}|{tool}|{text}".encode()).hexdigest()[:16]
    return Draft(target=f"mcp:{server}/{tool}:{digest}", change=change)


def _visible(text: str) -> str:
    """``text`` with every invisible or control character written as an escape."""
    out: list[str] = []
    for ch in text:
        if unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"):
            code = ord(ch)
            out.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
        else:
            out.append(ch)
    return "".join(out)


def _value(value: Any) -> str:
    """One argument as typed JSON (P4 review): a list stays a list, every string keeps
    its quotes and boundaries, and control or invisible characters are escaped."""
    return _visible(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _render_action(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    server, tool = change.get("server"), change.get("tool")
    call = change.get("args") or {}
    lines = [f"서버: {server}" if ko else f"Server: {server}",
             f"도구: {tool}" if ko else f"Tool: {tool}"]
    if call:
        lines += [f"{_value(str(key))}: {_value(value)}" for key, value in call.items()]
    else:
        lines.append("인자 없음" if ko else "No arguments")
    lines.append("확인하면 서버가 정확히 이 인자로 한 번 호출합니다. "
                 "그 뒤 아무것도 바꿀 수 없습니다." if ko else
                 "On confirm the server makes exactly this one call with these arguments; "
                 "nothing can change them afterwards.")
    if change.get("tainted"):
        lines.append(f"자비스가 외부 내용({change['tainted']})을 읽은 뒤 작성한 초안입니다."
                     if ko else f"Jarvis drafted this after reading outside content "
                     f"({change['tainted']}); check every value.")
    title = (f"자비스가 {server} / {tool} 호출을 제안합니다" if ko
             else f"Jarvis proposes a call: {server} / {tool}")
    return Rendered(title=title, lines=lines)


async def _apply_action(service: Any, change: dict[str, Any], _choices: list[int] | None,
                        _action: str | None, caller: Any) -> str:
    """The confirmed call, exactly: ``change`` is the proposal's frozen snapshot."""
    core = service.core
    server, tool = str(change["server"]), str(change["tool"])
    call = dict(change.get("args") or {})
    registered = orders._registered(core, server, tool)
    if registered is None:
        raise RuntimeError(f"{server}/{tool} is not connected any more; nothing was called")
    if not orders.same_binding(change.get("binding"), orders.binding_of(core, server, tool)):
        raise RuntimeError(f"{server} or its tool {tool} changed since the card was shown "
                           "(connector, configuration or schema); nothing was called. Ask again")
    paying = payment_refusal(tool, registered.input_schema, call)
    if paying is not None:
        raise RuntimeError(f"{paying}; nothing was called")
    session = service.session()
    ctx = ToolContext(session=session, core=core, backend=None)  # type: ignore[arg-type]
    # No await between the checks above and this call: the runner looks up the
    # connector just verified.
    result = await registered.run(ctx, call)
    ok = bool(getattr(result, "ok", False))
    output = str(getattr(result, "output", "") or getattr(result, "error", "") or "")
    with contextlib.suppress(Exception):
        service.engine.ledger.append({
            "type": "access", "action": "mcp_call", "server": server, "tool": tool,
            "by": orders._label(caller),
            "summary": f"{server}/{tool} called as the person confirmed"
                       + ("" if ok else " (it failed)"),
        })
    clipped = output if len(output) <= RESULT_MAX else output[: RESULT_MAX - 1] + "…"
    # The result is the server's words, not Jarvis's: fenced, and it taints the
    # turn that reads it (jarvis/taint.py).
    if not ok:
        # The failure text is the server's; it stays out of the record and the ledger.
        raise RuntimeError(f"{server}/{tool} was called and failed")
    fenced = jt.fence(f"mcp:{server}", clipped or "(no output)")
    return f"{server}/{tool} was called; its result:\n{fenced}"


ACTION_KIND = proposals.register(ProposalKindSpec(
    name="mcp_action", prepare=_prepare_action, render=_render_action, apply=_apply_action))


# ---------------------------------------------------------------------------
# Jarvis's tools
# ---------------------------------------------------------------------------


async def mcp_action_propose(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from snowpea_core.jarvis import taint
    from snowpea_core.jarvis.proposal_tools import _propose

    built: dict[str, Any] = {"server": args.get("server"), "tool": args.get("tool"),
                             "args": args.get("args"), "itemId": args.get("itemId"),
                             "note": args.get("note")}
    now = taint.of_turn(ctx.session)
    if now:
        built["_tainted"] = now.describe()
    return await _propose(ctx, "mcp_action", built)


async def standing_order_propose(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from snowpea_core.jarvis.answering import verify_person_message
    from snowpea_core.jarvis.proposal_tools import _propose

    quote = str(args.get("quote") or "")
    message_ref = str(args.get("messageRef") or "")
    try:
        words = await verify_person_message(ctx, message_ref, quote)
    except ProposalRefused as exc:
        raise jt.Refused(str(exc)) from exc
    built = {
        "statement": " ".join(words.split()), "messageRef": message_ref,
        "server": args.get("server"), "tools": args.get("tools"),
        "constraints": args.get("constraints"), "itemId": args.get("itemId"),
        "jobId": args.get("jobId"), "dailyCap": args.get("dailyCap"),
        "expiresDays": args.get("expiresDays"), "note": args.get("note"),
    }
    return await _propose(ctx, "standing_order", built)


async def order_list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    rows = orders.book_of(service).list(state="active")
    if not rows:
        return jt._result("no standing orders")
    lines = [f"{o.id} · {o.server}: {', '.join(o.tools)} · serves "
             f"{o.itemId or o.jobId} · {o.usesToday}/{o.dailyCap} today · expires {o.expiresAt}"
             f" · the person said: {o.statement[:160]!r}" for o in rows if not o.expired]
    return jt._result("\n".join(lines) or "no standing orders")


async def order_run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Run the worker of a standing order now, for the agenda item it serves."""
    service = jt._service(ctx)
    order_id = str(args.get("orderId") or "").strip()
    task = jt._text(args, "task", limit=4000)
    order = orders.book_of(service).get(order_id)
    if order is None or order.state != "active" or order.expired:
        raise jt.Refused(f"no active standing order {order_id}")
    if not order.itemId:
        raise jt.Refused("that order serves a scheduled job; it runs on its schedule")
    # P4 review: the order serves its item only while that item is open, visible to
    # Jarvis and actionable; closing or hiding it ends what the order may run for.
    try:
        item = service.agenda.get(order.itemId, actor="jarvis")
    except Exception as exc:  # noqa: BLE001 - missing or hidden: the same to Jarvis
        raise jt.Refused(f"the agenda item {order.itemId} this order serves is gone or "
                         "hidden; the order does not run") from exc
    if item.status in ("done", "dropped"):
        raise jt.Refused(f"the agenda item {order.itemId} is {item.status}, no longer open; "
                         "the order does not run for it")
    if not item.actionable or item.paused:
        raise jt.Refused(f"the agenda item {order.itemId} is not open for action (paused or "
                         "not actionable); the order does not run for it")
    result = await orders.run_order_worker(service.core, service, order_id, prompt=task,
                                           title=f"order {order_id}")
    if result.status != "ok":
        raise jt.Refused(f"the order's worker ended {result.status}: {result.text[:300]}")
    from snowpea_core.jarvis import tasks

    body = tasks._clip(result.text) or "(the worker produced no text)"
    return jt._result("The order's worker finished. Its report (other people's content may "
                      "be quoted in it):\n" + jt.fence(f"order {order_id}", body))


_NOTE = {"type": "string",
         "description": "Why, in one or two sentences for the person (shown quoted as yours)."}
_CONSTRAINT = {
    "type": "object",
    "properties": {
        "personAddresses": {"type": "boolean"},
        "equals": {},
        "oneOf": {"type": "array"},
        "prefix": {"type": "string"},
        "maxLength": {"type": "integer"},
    },
    "additionalProperties": False,
}


def tools() -> list[Tool]:
    return [
        jt._tool(
            "mcp_action_propose",
            "Propose ONE call of a connected MCP server's tool that writes or sends (a mail "
            "draft or send, a calendar event, a ticket comment). The person sees the server, "
            "the tool and every argument in full and confirms with one press; the server then "
            "makes exactly that call, and you are told the result. You never call such tools "
            "yourself. Mail to anyone is always proposed this way.",
            {
                "server": {"type": "string", "description": "The MCP server name."},
                "tool": {"type": "string", "description": "The tool name, without mcp__."},
                "args": {"type": "object", "description": "The call's exact arguments."},
                "itemId": {"type": "string", "description": "The agenda item it is for."},
                "note": _NOTE,
            },
            ["server", "tool", "args"],
            mcp_action_propose,
            tag="write",
        ),
        jt._tool(
            "standing_order_propose",
            "When the person told you in their own message to do something regularly that "
            "writes only to themselves (\"every morning mail me the digest\"), propose a "
            "standing order quoting their exact words (quote + messageRef). It names one MCP "
            "server, its tools, a constraint for EVERY argument (recipients must be "
            "personAddresses), the agenda item or job it serves, a daily cap and an expiry. "
            "The person confirms it; then the order's worker may make those calls within the "
            "limits, and anything outside asks the person.",
            {
                "quote": {"type": "string", "description": "The person's exact words."},
                "messageRef": {"type": "string", "description": "The person's message id."},
                "server": {"type": "string"},
                "tools": {"type": "array", "items": {"type": "string"}},
                "constraints": {"type": "object", "additionalProperties": _CONSTRAINT},
                "itemId": {"type": "string"},
                "jobId": {"type": "string"},
                "dailyCap": {"type": "integer", "minimum": 1, "maximum": orders.MAX_DAILY_CAP},
                "expiresDays": {"type": "integer", "minimum": 1,
                                "maximum": orders.MAX_TTL.days},
                "note": _NOTE,
            },
            ["quote", "messageRef", "server", "tools", "constraints"],
            standing_order_propose,
            tag="write",
        ),
        jt._tool(
            "order_list",
            "The person's active standing orders: what each lets a worker do, and its uses.",
            {},
            [],
            order_list,
        ),
        jt._tool(
            "order_run",
            "Run a standing order's worker now for the agenda item it serves, with a task "
            "text. Its writes stay inside the order; anything else waits for the person.",
            {"orderId": {"type": "string"},
             "task": {"type": "string", "description": "What the worker should do."}},
            ["orderId", "task"],
            order_run,
            tag="write",
        ),
    ]


__all__ = ["ACTION_KIND", "mcp_action_propose", "order_list", "order_run",
           "payment_refusal", "standing_order_propose", "tools"]
