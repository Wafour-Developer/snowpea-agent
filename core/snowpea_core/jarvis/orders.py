"""Standing orders (M90 §18.11.2, owner decisions L10/L11).

A standing order lets a worker make calls of one MCP server's write tools
without asking the person each time — inside **argument constraints**, at most
``dailyCap`` calls a UTC day, until it expires (default 90 days).  It lives in
``$SNOWPEA_HOME/jarvis/decisions.db`` next to the precedents, under the same
tamper guard (:class:`~snowpea_core.jarvis.decisions.DecisionStore`): an order
widens what runs unasked, so the daemon's in-memory copy is the only one read.

Rules held here:

* **Only a person makes one**, by confirming a ``standing_order`` proposal whose
  statement quotes their own human-turn message (the §18.6 provenance check,
  :func:`snowpea_core.jarvis.answering.verify_person_message`).  Jarvis cannot
  write, widen or extend one; any person may revoke it.
* **Only the person themselves (L11).**  Every argument that names recipients,
  attendees or people it is shared with must be constrained to
  ``jarvis.person.addresses``; a tool that sends, shares, posts or invites
  needs at least one such argument.  Writes that reach others always use a
  per-action ``mcp_action`` proposal.
* **Every call is checked** by :func:`check` (the constraint guard): every
  argument the call carries needs a constraint, and each must hold.  A call
  outside the order becomes a normal person-only approval; every call is
  ledgered.  Payments are never covered.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.server.protocol import (
    JarvisOrderConstraint,
    JarvisPrecedentSource,
    JarvisStandingOrder,
)
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.decisions import DecisionStore

log = logging.getLogger("snowpea.jarvis.orders")

#: Default and longest life of an order (§18.11.2).
DEFAULT_TTL = timedelta(days=90)
MAX_TTL = timedelta(days=180)
#: Calls per day: default and most.
DEFAULT_DAILY_CAP = 5
MAX_DAILY_CAP = 50
#: Most tools one order names, most active orders.
MAX_TOOLS = 5
MAX_ACTIVE = 50
#: Longest statement kept.
STATEMENT_MAX = 1000
#: How long an out-of-bounds call waits for the person.
OUTSIDE_WAIT_SEC = 3600

#: Arguments that name who a call reaches (L11: only the person's own addresses).
RECIPIENT_ARG = re.compile(
    r"(?i)^(to|cc|bcc|from_?alias|reply_?to|recipients?|attendees?|guests?|emails?|"
    r"invitees?|participants?|members?|people|addresses?|users?)$"
    r"|recipient|attendee|invite|share|assignee|mention|forward"
)
#: Tools that reach people: such an order needs at least one recipient argument.
REACHING_TOOL = re.compile(
    r"(?i)(send|share|invite|forward|reply|post|publish|message|mail|email|comment|"
    r"notify|tweet|dm\b|chat)"
)
#: Never covered by an order (§18.5 never-list: payments are denied).
PAYMENT_TOOL = re.compile(r"(?i)(payment|purchase|checkout|\bbuy|\bpay\b|_pay|pay_|"
                          r"transfer_funds|wire_transfer|refund|charge)")
_ADDRESS = re.compile(r"[^\s<>,;\"']+@[^\s<>,;\"']+")
_ID = re.compile(r"^so-[0-9a-f]{12}$")


class OrderError(ValueError):
    """An order that may not be made, or a call outside it; the message says why."""


# ---------------------------------------------------------------------------
# the guard (pure)
# ---------------------------------------------------------------------------


def addresses_in(value: Any) -> list[str] | None:
    """The mail addresses a value names (lower case), or ``None`` when it names
    something that is not an address (which never passes the guard)."""
    found: list[str] = []
    items: list[Any] = value if isinstance(value, list) else [value]
    for item in items:
        if isinstance(item, dict):
            item = item.get("email") or item.get("address")
        if item is None:
            continue
        if not isinstance(item, str):
            return None
        text = item.strip()
        if not text:
            continue
        parts = [p for p in re.split(r"[,;]", text) if p.strip()]
        for part in parts:
            inner = re.search(r"<([^<>]+)>", part)
            candidate = (inner.group(1) if inner else part).strip().lower()
            if not _ADDRESS.fullmatch(candidate):
                return None
            found.append(candidate)
    return found


def _holds(rule: JarvisOrderConstraint, value: Any, addresses: set[str]) -> str | None:
    if rule.personAddresses:
        named = addresses_in(value)
        if named is None:
            return "not a list of mail addresses"
        if not addresses:
            return "jarvis.person.addresses is empty"
        outside = [a for a in named if a not in addresses]
        if outside:
            return f"{', '.join(outside[:3])} is not one of the person's own addresses"
    if rule.equals is not None and value != rule.equals:
        return f"must be {json.dumps(rule.equals, ensure_ascii=False)[:80]}"
    if rule.oneOf is not None and value not in rule.oneOf:
        return "is not one of the allowed values"
    if rule.prefix is not None and not (isinstance(value, str) and value.startswith(rule.prefix)):
        return f"must start with {rule.prefix!r}"
    if rule.maxLength is not None:
        if not isinstance(value, str):
            return "must be text"
        if len(value) > rule.maxLength:
            return f"is longer than {rule.maxLength} characters"
    return None


def check(order: JarvisStandingOrder, tool: str, args: Any, *, addresses: list[str],
          now: datetime) -> str | None:
    """Why ``tool(args)`` is outside ``order``, or ``None`` when the order covers it."""
    if order.state != "active":
        return f"standing order {order.id} is {order.state}"
    expiry = parse_iso(order.expiresAt)
    if expiry is None or expiry <= now:
        return f"standing order {order.id} has expired"
    if tool not in order.tools:
        return f"{tool} is not one of the order's tools"
    if PAYMENT_TOOL.search(tool):
        return "payments are never covered"
    if order.usesToday >= order.dailyCap:
        return f"the order's {order.dailyCap} calls for today are used up"
    if not isinstance(args, dict):
        return "the call's arguments are not an object"
    own = {a.strip().lower() for a in addresses if a and a.strip()}
    for key, value in args.items():
        rule = order.constraints.get(str(key))
        if rule is None:
            return f"argument {key!r} is not covered by the order"
        why = _holds(rule, value, own)
        if why is not None:
            return f"argument {key!r} {why}"
    return None


def validate_spec(tools: list[str], constraints: dict[str, JarvisOrderConstraint]) -> None:
    """L11 and the never-list for an order's shape; raises :class:`OrderError`."""
    if not tools or len(tools) > MAX_TOOLS:
        raise OrderError(f"an order names 1-{MAX_TOOLS} tools")
    for tool in tools:
        if PAYMENT_TOOL.search(tool):
            raise OrderError(f"{tool}: payments are never covered by a standing order")
    for key, rule in constraints.items():
        if not any(v is not None for v in (rule.personAddresses or None, rule.equals,
                                            rule.oneOf, rule.prefix, rule.maxLength)):
            raise OrderError(f"argument {key!r} needs a constraint")
        if RECIPIENT_ARG.search(key) and not rule.personAddresses:
            raise OrderError(
                f"argument {key!r} names who the call reaches; in this release a standing order "
                "may only reach the person themselves (personAddresses). Writes to other "
                "people need a proposal each time")
    if any(REACHING_TOOL.search(t) for t in tools) and not any(
            rule.personAddresses for rule in constraints.values()):
        raise OrderError(
            "this tool reaches people; the order must limit its recipients to the person's "
            "own addresses (personAddresses on the recipient argument)")


# ---------------------------------------------------------------------------
# the store (inside decisions.db)
# ---------------------------------------------------------------------------


def _label(caller: Any) -> str:
    label = getattr(caller, "label", None)
    return str(label) if label else "person"


def _require_person(caller: Any, settings: Any) -> None:
    from snowpea_core.jarvis.decisions import _require_person as require

    require(caller, settings, scope="session")


class OrderBook:
    """Standing orders, in the decision store's guarded database."""

    def __init__(self, store: DecisionStore) -> None:
        self.store = store
        self.listeners: list[Any] = []

    def now(self) -> datetime:
        return self.store.now()

    def _emit(self, operation: str, order_id: str, by: str) -> None:
        for listener in list(self.listeners):
            try:
                listener(operation, order_id, by)
            except Exception:  # noqa: BLE001
                log.warning("order listener failed", exc_info=True)

    def _order(self, row: Any) -> JarvisStandingOrder:
        now = self.now()
        expiry = parse_iso(row["expires_at"])
        today = now.date().isoformat()
        return JarvisStandingOrder(
            id=row["id"], statement=row["statement"],
            source=JarvisPrecedentSource.model_validate(json.loads(row["source"])),
            server=row["server"], tools=json.loads(row["tools"]),
            constraints={k: JarvisOrderConstraint.model_validate(v)
                         for k, v in json.loads(row["constraints"]).items()},
            itemId=row["item_id"], jobId=row["job_id"], dailyCap=int(row["daily_cap"]),
            usesToday=int(row["uses_today"]) if row["uses_day"] == today else 0,
            uses=int(row["uses"]), lastUsedAt=row["last_used_at"], createdAt=row["created_at"],
            expiresAt=row["expires_at"], expired=expiry is None or expiry <= now,
            state=row["state"], stateAt=row["state_at"], stateBy=row["state_by"],
        )

    def get(self, order_id: str) -> JarvisStandingOrder | None:
        with self.store._lock:
            row = self.store._conn().execute("SELECT * FROM orders WHERE id = ?",
                                             (str(order_id),)).fetchone()
        return self._order(row) if row is not None else None

    def list(self, *, state: str | None = None) -> list[JarvisStandingOrder]:
        sql = "SELECT * FROM orders"
        args: list[Any] = []
        if state is not None:
            sql += " WHERE state = ?"
            args.append(state)
        sql += " ORDER BY created_at DESC, id DESC"
        with self.store._lock:
            rows = self.store._conn().execute(sql, args).fetchall()
        return [self._order(row) for row in rows]

    def create(
        self, *, statement: str, source: dict[str, Any], server: str, tools: list[str],
        constraints: dict[str, Any], item_id: str | None, job_id: str | None,
        daily_cap: int, expires_days: int, caller: Any, settings: Any = None,
    ) -> JarvisStandingOrder:
        """A new order, made by a person (``caller``); refuses anyone else."""
        _require_person(caller, settings)
        rules = {str(k): JarvisOrderConstraint.model_validate(v) for k, v in constraints.items()}
        validate_spec(list(tools), rules)
        text = " ".join(str(statement or "").split())
        if not text:
            raise OrderError("an order keeps the person's words; the statement is empty")
        text = text if len(text) <= STATEMENT_MAX else text[: STATEMENT_MAX - 1] + "…"
        if not 1 <= int(daily_cap) <= MAX_DAILY_CAP:
            raise OrderError(f"dailyCap is 1-{MAX_DAILY_CAP}")
        if not 1 <= int(expires_days) <= MAX_TTL.days:
            raise OrderError(f"an order lasts 1-{MAX_TTL.days} days")
        if not (item_id or job_id):
            raise OrderError("an order serves one agenda item or one job")
        now = self.now()
        order_id = f"so-{uuid.uuid4().hex[:12]}"
        source_full = JarvisPrecedentSource.model_validate(
            {**source, "by": source.get("by") or _label(caller), "at": iso(now)})
        with self.store._lock:
            db = self.store._conn()
            active = db.execute("SELECT count(*) FROM orders WHERE state = 'active'").fetchone()
            if int(active[0]) >= MAX_ACTIVE:
                raise OrderError(f"{MAX_ACTIVE} active standing orders already; revoke some")
            db.execute(
                "INSERT INTO orders (id, statement, source, server, tools, constraints, item_id, "
                "job_id, daily_cap, created_at, expires_at, state, state_at, state_by) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                (order_id, text, source_full.model_dump_json(exclude_none=True), server,
                 json.dumps(list(tools)),
                 json.dumps({k: r.model_dump(mode="json", exclude_none=True)
                             for k, r in rules.items()}, ensure_ascii=False),
                 item_id, job_id, int(daily_cap), iso(now),
                 iso(now + timedelta(days=int(expires_days))), iso(now), _label(caller)))
        self._emit("created", order_id, "person")
        made = self.get(order_id)
        assert made is not None
        return made

    def revoke(self, order_id: str, *, caller: Any, settings: Any = None) -> JarvisStandingOrder:
        order = self.get(order_id)
        if order is None:
            from snowpea_core.jarvis.decisions import DecisionNotFound

            raise DecisionNotFound(f"no standing order {order_id}")
        _require_person(caller, settings)
        if order.state == "active":
            with self.store._lock:
                self.store._conn().execute(
                    "UPDATE orders SET state = 'revoked', state_at = ?, state_by = ? "
                    "WHERE id = ?", (iso(self.now()), _label(caller), order_id))
            self._emit("revoked", order_id, "person")
        made = self.get(order_id)
        assert made is not None
        return made

    def take_use(self, order_id: str, tool: str, args: Any, *, addresses: list[str]
                 ) -> tuple[JarvisStandingOrder | None, str | None]:
        """Check one call and, when the order covers it, count it — atomically."""
        with self.store._lock:
            order = self.get(order_id)
            if order is None:
                return None, f"no standing order {order_id}"
            now = self.now()
            why = check(order, tool, args, addresses=addresses, now=now)
            if why is not None:
                return order, why
            today = now.date().isoformat()
            self.store._conn().execute(
                "UPDATE orders SET uses = uses + 1, uses_today = CASE WHEN uses_day = ? "
                "THEN uses_today + 1 ELSE 1 END, uses_day = ?, last_used_at = ? WHERE id = ?",
                (today, today, iso(now), order_id))
        self._emit("used", order_id, "worker")
        return self.get(order_id), None


def book_of(service: Any) -> OrderBook:
    """The service's standing orders (in its decision store), made on first use."""
    book = getattr(service, "orders", None)
    if isinstance(book, OrderBook):
        return book
    from snowpea_core.jarvis.answering import _soon, decisions_of

    book = OrderBook(decisions_of(service))
    service.orders = book

    def changed(operation: str, order_id: str, by: str) -> None:
        _soon(service, service.core.hub.notify(
            "jarvis.orders.changed", {"id": order_id, "operation": operation, "by": by}))

    book.listeners.append(changed)
    return book


# ---------------------------------------------------------------------------
# the proposal (a person confirms the quoted order)
# ---------------------------------------------------------------------------


def _registered(core: Any, server: str, tool: str) -> Any:
    from snowpea_core.tools import mcp_client

    found = core.tools.get(mcp_client.tool_name(server, tool))
    if found is None or getattr(found, "source", None) != f"mcp:{server}":
        return None
    return found


def _prepare(service: Any, args: dict[str, Any]) -> Draft:
    core = service.core
    server = str(args.get("server") or "").strip()
    tools = [str(t).strip() for t in (args.get("tools") or []) if str(t).strip()]
    if not server or not tools:
        raise ProposalRefused("name the MCP server and its tools (without the mcp__ prefix)")
    from snowpea_core.tools import mcp_client

    for tool in tools:
        if _registered(core, server, tool) is None:
            raise ProposalRefused(f"{server} has no tool {tool!r} (see your tool list)")
        if mcp_client.permission_for(core, server, tool) == "read":
            raise ProposalRefused(f"{tool} is a read tool; reading needs no standing order")
    raw = args.get("constraints") or {}
    if not isinstance(raw, dict):
        raise ProposalRefused("constraints maps each argument to {personAddresses?, equals?, "
                              "oneOf?, prefix?, maxLength?}")
    try:
        rules = {str(k): JarvisOrderConstraint.model_validate(v) for k, v in raw.items()}
        validate_spec(tools, rules)
    except OrderError as exc:
        raise ProposalRefused(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a malformed constraint
        raise ProposalRefused(f"bad constraint: {str(exc)[:200]}") from exc
    if any(r.personAddresses for r in rules.values()) and not list(
            core.settings.jarvis.person.addresses):
        raise ProposalRefused(
            "jarvis.person.addresses is empty: the person sets their own addresses in "
            "Settings first (a local person's setting)")
    item_id = str(args.get("itemId") or "").strip() or None
    job_id = str(args.get("jobId") or "").strip() or None
    if not (item_id or job_id):
        raise ProposalRefused("an order serves one agenda item (itemId) or one job (jobId)")
    if item_id is not None:
        try:
            service.agenda.get(item_id, actor="jarvis")
        except Exception as exc:  # noqa: BLE001 - missing or hidden
            raise ProposalRefused(f"no agenda item {item_id}") from exc
    try:
        cap = int(args.get("dailyCap") or DEFAULT_DAILY_CAP)
        days = int(args.get("expiresDays") or DEFAULT_TTL.days)
    except (TypeError, ValueError) as exc:
        raise ProposalRefused("dailyCap and expiresDays are whole numbers") from exc
    if not 1 <= cap <= MAX_DAILY_CAP:
        raise ProposalRefused(f"dailyCap is 1-{MAX_DAILY_CAP}")
    if not 1 <= days <= MAX_TTL.days:
        raise ProposalRefused(f"expiresDays is 1-{MAX_TTL.days}")
    change = {
        "statement": str(args.get("statement") or ""),
        "messageRef": str(args.get("messageRef") or ""),
        "server": server, "tools": tools,
        "constraints": {k: r.model_dump(mode="json", exclude_none=True) for k, r in rules.items()},
        "addresses": list(core.settings.jarvis.person.addresses),
        "itemId": item_id, "jobId": job_id, "dailyCap": cap, "expiresDays": days,
    }
    import hashlib

    digest = hashlib.sha256(json.dumps([server, tools, change["constraints"], item_id, job_id],
                                       sort_keys=True).encode()).hexdigest()[:16]
    return Draft(target=f"order:{digest}", change=change)


def _describe_rule(key: str, rule: dict[str, Any], addresses: list[str], ko: bool) -> str:
    parts: list[str] = []
    if rule.get("personAddresses"):
        own = ", ".join(addresses) or "-"
        parts.append(f"내 주소만 ({own})" if ko else f"only your own addresses ({own})")
    if "equals" in rule:
        parts.append(f"= {json.dumps(rule['equals'], ensure_ascii=False)}")
    if rule.get("oneOf") is not None:
        values = ", ".join(json.dumps(v, ensure_ascii=False) for v in rule["oneOf"])
        parts.append(f"다음 중 하나: {values}" if ko else f"one of {values}")
    if rule.get("prefix") is not None:
        parts.append(f"\"{rule['prefix']}\"로 시작" if ko else f"starts with \"{rule['prefix']}\"")
    if rule.get("maxLength") is not None:
        parts.append(f"최대 {rule['maxLength']}자" if ko else f"at most {rule['maxLength']} chars")
    return f"{key}: " + "; ".join(parts)


def _render(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    addresses = list(change.get("addresses") or [])
    rules = [_describe_rule(k, v, addresses, ko)
             for k, v in (change.get("constraints") or {}).items()]
    tools = ", ".join(change.get("tools") or [])
    serves = (f"agenda {change['itemId']}" if change.get("itemId")
              else f"job {change.get('jobId')}")
    if ko:
        return Rendered(
            title="상시 지시를 만들까요? (매번 묻지 않고 이 범위 안에서만 실행)",
            lines=[f"당신의 말: \"{change.get('statement')}\"",
                   f"서버 {change.get('server')}, 도구 {tools}", *rules,
                   "그 밖의 인자나 범위를 벗어난 값은 매번 당신에게 묻습니다.",
                   f"하루 최대 {change.get('dailyCap')}회, {change.get('expiresDays')}일 후 만료",
                   f"대상: {serves}", "자비스는 이 지시를 바꾸거나 넓힐 수 없습니다."])
    return Rendered(
        title="Make this a standing order? (runs without asking, only within these limits)",
        lines=[f"Your words: \"{change.get('statement')}\"",
               f"Server {change.get('server')}, tools {tools}", *rules,
               "Any other argument, or a value outside these, asks you each time.",
               f"At most {change.get('dailyCap')} calls a day; expires in "
               f"{change.get('expiresDays')} days",
               f"Serves: {serves}", "Jarvis cannot change or widen it."])


async def _apply(service: Any, change: dict[str, Any], _choices: list[int] | None,
                 _action: str | None, caller: Any) -> str:
    from snowpea_core.jarvis import proposals
    from snowpea_core.jarvis.decisions import NotAPerson

    proposal_id = None
    with contextlib.suppress(Exception):
        desk = proposals.desk_of(service)
        for record in desk.book.open():
            if record.kind == "standing_order" and desk.live_change(record.id) == change:
                proposal_id = record.id
                break
    try:
        made = book_of(service).create(
            statement=str(change.get("statement") or ""),
            source={"type": "proposal", "proposalId": proposal_id,
                    "messageRef": change.get("messageRef")},
            server=str(change["server"]), tools=list(change["tools"]),
            constraints=dict(change.get("constraints") or {}), item_id=change.get("itemId"),
            job_id=change.get("jobId"), daily_cap=int(change["dailyCap"]),
            expires_days=int(change["expiresDays"]), caller=caller,
            settings=service.core.settings)
    except (OrderError, NotAPerson) as exc:
        raise RuntimeError(str(exc)) from exc
    # The proposal's own ledger line records the confirmation (proposals.py).
    return f"standing order {made.id} made"


ORDER_KIND = None


def _register() -> None:
    global ORDER_KIND
    from snowpea_core.jarvis import proposals

    ORDER_KIND = proposals.register(ProposalKindSpec(
        name="standing_order", prepare=_prepare, render=_render, apply=_apply))


_register()


# ---------------------------------------------------------------------------
# the worker's guarded tools
# ---------------------------------------------------------------------------


def guarded_tool(core: Any, order_id: str, server: str, tool: str) -> Tool | None:
    """The order's ``tool`` as a worker sees it: every call checked by the guard; a
    call outside the order is a person-only approval; every call ledgered."""
    from snowpea_core.jarvis.service import service_of
    from snowpea_core.tools import mcp_client

    inner = _registered(core, server, tool)
    if inner is None:
        return None
    name = mcp_client.tool_name(server, tool)

    async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        service = service_of(core)
        book = book_of(service)
        call_args = dict(args or {})
        order, why = book.take_use(order_id, tool, call_args,
                                   addresses=list(core.settings.jarvis.person.addresses))
        by = "order"
        if why is not None:
            with contextlib.suppress(Exception):
                book._emit("refused", order_id, "worker")
            decision = await core.approvals.request(
                ctx.session, name, call_args, risk="high", unattended=True,
                timeout_sec=OUTSIDE_WAIT_SEC, cacheable=False, person_only=True,
                note=f"Outside standing order {order_id}: {why}", tags=("send",))
            if not (decision.allowed and getattr(decision, "person", None) is not None):
                _ledger(service, order_id, server, tool, "refused", why)
                return ToolResult(ok=False, error=f"outside standing order {order_id} ({why}); "
                                  "the person did not allow this call")
            by = "person"
        current = _registered(core, server, tool)
        if current is None:
            return ToolResult(ok=False, error=f"{server}/{tool} is gone")
        result = await current.run(ctx, call_args)
        _ledger(service, order_id, server, tool, "called" if by == "order" else "allowed",
                None if by == "order" else why)
        return result  # type: ignore[no-any-return]

    return Tool(name=name, category="mcp", description=inner.description,
                input_schema=dict(inner.input_schema or {"type": "object"}),
                # The guard above is this call's permission check (constraints, cap,
                # expiry; anything outside asks the person), so the loop does not ask.
                permission="read", run=run, source=f"order:{order_id}")


def _ledger(service: Any, order_id: str, server: str, tool: str, outcome: str,
            why: str | None) -> None:
    with contextlib.suppress(Exception):
        service.engine.ledger.append({
            "type": "access", "action": "order_call", "orderId": order_id,
            "summary": f"standing order {order_id}: {server}/{tool} {outcome}"
                       + (f" ({why})" if why else ""),
        })


def profile_tools(core: Any, order_id: str) -> list[str]:
    """The tools an ``order:<id>`` worker holds: the server's read tools plus the
    order's own (guarded) tools."""
    from snowpea_core.jarvis import tool_profiles
    from snowpea_core.jarvis.service import service_of
    from snowpea_core.tools import mcp_client

    order = book_of(service_of(core)).get(order_id)
    if order is None or order.state != "active" or order.expired:
        return []
    names = tool_profiles.read_tools_of(core, order.server)
    names += [mcp_client.tool_name(order.server, t) for t in order.tools
              if _registered(core, order.server, t) is not None]
    return sorted(dict.fromkeys(names))


async def run_order_worker(core: Any, service: Any, order_id: str, *, prompt: str,
                           title: str, job_id: str | None = None) -> Any:
    """One worker under the ``order:<id>`` profile; its result goes to Jarvis fenced."""
    from snowpea_core.jarvis import tasks

    order = book_of(service).get(order_id)
    if order is None or order.state != "active" or order.expired:
        return tasks.WorkerResult("error", f"standing order {order_id} is not active", None)
    names = profile_tools(core, order_id)
    session_tools = {}
    for tool in order.tools:
        wrapped = guarded_tool(core, order_id, order.server, tool)
        if wrapped is not None:
            session_tools[wrapped.name] = wrapped
    if not session_tools:
        return tasks.WorkerResult("error", f"{order.server} is not connected", None)
    work = tasks.scratch(service, job_id or order_id)
    import shutil

    try:
        full = (f"{prompt.strip()}\n\nYou may call only these tools: {', '.join(names)}. "
                f"Calls of {', '.join(order.tools)} are limited by the person's standing order "
                f"{order_id}; a call outside it waits for the person.")
        return await tasks.run_worker(
            core, job_id=job_id or order_id, prompt=full, workdir=work, tools=names,
            session_tools=session_tools)
    finally:
        shutil.rmtree(work, ignore_errors=True)


__all__ = [
    "DEFAULT_DAILY_CAP",
    "DEFAULT_TTL",
    "MAX_DAILY_CAP",
    "MAX_TTL",
    "OrderBook",
    "OrderError",
    "addresses_in",
    "book_of",
    "check",
    "guarded_tool",
    "profile_tools",
    "run_order_worker",
    "validate_spec",
]
