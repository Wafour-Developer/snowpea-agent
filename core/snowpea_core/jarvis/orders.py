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

After the P4 security review:

* **Each tool is bound to a validator** (:func:`tool_spec`) when the order is
  proposed and again when it is confirmed: the person tagged it ``write`` or
  ``send``, its schema lists its arguments, a sending tool takes its recipients
  in arguments limited to the person's addresses and every call must carry them,
  a tool whose recipients come from a draft, thread or share list is never
  covered, and an owner argument (calendar, file …) is fixed and required.
* **The confirmation is bound to the connector** (:func:`binding_of`): its
  configuration, the tool's schema and its tag.  After any change every call
  asks the person again.  The person's addresses are frozen as the card showed
  them.
* **Payments are judged by metadata** (:func:`payment_refusal`): the tool's
  schema fields and the call's arguments, not its name alone, and hard-denied at
  dispatch.
* The store is used only while its tamper guard runs
  (:meth:`~snowpea_core.jarvis.decisions.DecisionStore.unavailable`).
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
#: Argument and schema field names that move money (P4 review: payments are judged by
#: the tool's schema and the call's arguments, not by the tool's name alone).
PAYMENT_FIELD = re.compile(
    r"(?i)(amount|price|currency|payment|payee|payer|card_?(number|no)\b|cvc|cvv|iban|"
    r"swift|routing_?number|account_?number|invoice|refund|charge|settle|purchase|checkout|"
    r"wallet|billing|transfer_?funds|wire_?transfer)")
#: Fields whose value names the operation; a payment word there is a payment.
STATUS_FIELD = re.compile(r"(?i)^(status|state|action|operation|op|type|kind|method|mode|"
                          r"stage)$")
PAYMENT_VALUE = re.compile(r"(?i)\b(paid|pay|payment|settled?|refund(ed)?|charged?|"
                           r"purchased?|checkout|transfer)\b")
#: Arguments that point at an existing draft, message or thread: who a send reaches is
#: then that object's business, which no constraint here can see.
REFERENCE_ARG = re.compile(r"(?i)((draft|message|thread|conversation|template|original|"
                           r"parent)[_-]?ids?$|^in[_-]?reply[_-]?to$|^ids?$)")
#: Sending tools whose recipients come from something that already exists (a draft,
#: the thread replied to, the mail forwarded, a share list): never in an order.
IMPLICIT_REACH = re.compile(r"(?i)(draft|reply|forward|resend|share|invite)")
#: Arguments that choose whose calendar, file or space a write lands in.
OWNER_ARG = re.compile(
    r"(?i)^(calendar|drive|folder|parent|owner|account|workspace|team|channel|repo|"
    r"repository|project|board|list|space|file|document|doc|sheet|spreadsheet|page|"
    r"database|mailbox|organization|org)[_-]?(id|ids|name|key)?$")
#: The parts of a tool binding that must stay as confirmed.
IDENTITY = ("config", "schema", "tag", "account")
_ADDRESS = re.compile(r"[^\s<>,;\"']+@[^\s<>,;\"']+")
_ADDRESS_KEYS = frozenset({"email", "address", "name", "displayName", "display_name"})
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
            if set(item) - _ADDRESS_KEYS:
                return None  # more than an address: nothing this guard can vouch for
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


def _schema_fields(schema: Any, depth: int = 0) -> list[tuple[str, str]]:
    """``(parent, name)`` of every property a JSON schema declares, nested ones too
    (``parent`` is the top-level argument it sits under; ``""`` at the top)."""
    found: list[tuple[str, str]] = []
    if not isinstance(schema, dict) or depth > 6:
        return found
    props = schema.get("properties")
    if isinstance(props, dict):
        for name, sub in props.items():
            found.append(("", str(name)))
            found += [(str(name), child) for _inner, child in _schema_fields(sub, depth + 1)]
    for key in ("items", "additionalProperties"):
        found += _schema_fields(schema.get(key), depth + 1)
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key) or []:
            found += _schema_fields(sub, depth + 1)
    return found


def _arg_pairs(value: Any, depth: int = 0) -> list[tuple[str, Any]]:
    """Every ``(key, value)`` in a call's arguments, nested objects and lists too."""
    pairs: list[tuple[str, Any]] = []
    if depth > 8:
        return pairs
    if isinstance(value, dict):
        for key, sub in value.items():
            pairs.append((str(key), sub))
            pairs += _arg_pairs(sub, depth + 1)
    elif isinstance(value, list):
        for sub in value:
            pairs += _arg_pairs(sub, depth + 1)
    return pairs


def payment_refusal(tool: str, schema: Any, args: Any) -> str | None:
    """Why calling ``tool`` with ``args`` would move money, or ``None`` (P4 review).

    Judged on the tool's name, the fields its schema declares, and the call's own
    arguments (a payment field, or a status-like field set to a payment word), so a
    generic "update record" tool cannot settle an invoice.  Payments are never made
    for the person, not even on an exact confirmation."""
    if PAYMENT_TOOL.search(tool):
        return f"{tool} makes payments; payments are never made for the person"
    for _parent, name in _schema_fields(schema):
        if PAYMENT_FIELD.search(name):
            return (f"{tool} takes {name!r}, a payment field; payments are never made for "
                    "the person")
    for key, value in _arg_pairs(args):
        if PAYMENT_FIELD.search(key):
            return f"the call sets {key!r}; payments are never made for the person"
        if STATUS_FIELD.match(key) and isinstance(value, str) and PAYMENT_VALUE.search(value):
            return (f"the call sets {key!r} to {value[:40]!r}; payments are never made for "
                    "the person")
    return None


def _digest(value: Any) -> str:
    import hashlib

    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def binding_of(core: Any, server: str, tool: str) -> dict[str, Any] | None:
    """What a confirmation is bound to (P4 review): the connector's configuration (its
    entry: command or URL, headers, env and origin), the tool's schema and description,
    and its permission tag.  Any change asks the person again.  ``None`` when the tool
    is not registered."""
    from snowpea_core.tools import mcp_client

    registered = _registered(core, server, tool)
    if registered is None:
        return None
    managed = mcp_client.MANAGER.get(server)
    config = None
    account = None
    if managed is not None:
        entry = managed.config
        config = _digest({"entry": entry.to_entry(), "source": entry.source,
                          "project": entry.project, "transport": entry.transport})
        account = _account(core, managed)
    return {
        "config": config,
        "account": account,
        "schema": _digest({"schema": registered.input_schema,
                           "description": registered.description}),
        "tag": mcp_client.permission_for(core, server, tool),
    }


def _account(core: Any, managed: Any) -> str | None:
    """The signed-in account an OAuth connector calls as (M90 round 2): the stored
    principal and authorisation generation, and the live connection's own pin when
    it differs (a sign-in it has not reconnected for).  None without OAuth."""
    from snowpea_core.tools import mcp_oauth

    entry = managed.config
    if not entry.url or any(k.lower() == "authorization" for k in entry.headers):
        return None
    home = getattr(managed, "home_dir", None) or getattr(getattr(core, "paths", None),
                                                          "home", None)
    if home is None:
        return None
    try:
        stored = mcp_oauth.identity(mcp_oauth.TokenStore(home).get(entry.name, entry.url))
    except OSError:
        return "unreadable"
    if stored is None:
        return None
    pinned = getattr(getattr(managed, "_auth", None), "pinned", None)
    if pinned is not None and tuple(pinned) != tuple(stored):
        return "reconnecting"
    return _digest(list(stored))


def same_binding(confirmed: Any, current: Any) -> bool:
    return (isinstance(confirmed, dict) and isinstance(current, dict)
            and all(confirmed.get(key) == current.get(key) for key in IDENTITY))


def tool_spec(core: Any, server: str, tool: str,
              rules: dict[str, JarvisOrderConstraint]) -> dict[str, Any]:
    """The validator an order binds ``tool`` to, or :class:`OrderError` when the tool's
    effects cannot be checked (P4 review).

    * payments are refused (:func:`payment_refusal`);
    * the person tagged the tool ``write`` or ``send`` (``mcp.permissions``), and its
      schema lists its arguments: an undescribed write is unclassifiable;
    * a tool that reaches people (tag ``send`` or a sending name) must take its
      recipients in arguments the order limits to the person's own addresses, and
      every call must carry them (no server default); one whose recipients come from
      a draft, a thread or a share list is never covered;
    * an argument that picks whose calendar, file or space is written must be fixed
      with ``equals``/``oneOf`` and is then required in every call.

    Returns ``{config, schema, tag, reach, require}``.
    """
    from snowpea_core.tools import mcp_client

    registered = _registered(core, server, tool)
    if registered is None:
        raise OrderError(f"{server} has no tool {tool!r}, or it is not connected")
    schema = registered.input_schema
    why = payment_refusal(tool, schema, None)
    if why is not None:
        raise OrderError(why)
    tag = mcp_client.permission_for(core, server, tool)
    if tag == "read":
        raise OrderError(f"{tool} is a read tool; reading needs no standing order")
    if tag not in ("write", "send"):
        raise OrderError(
            f"{tool} is tagged {tag!r}; a standing order covers only tools the person tagged "
            "write or send (mcp.permissions). Other calls need a proposal each time")
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or not props:
        raise OrderError(f"{tool} does not describe its arguments, so what it writes cannot be "
                         "checked; it needs a proposal each time")
    names = [str(name) for name in props]
    require: list[str] = []
    reach = tag == "send" or bool(REACHING_TOOL.search(tool))
    if reach:
        if IMPLICIT_REACH.search(tool):
            raise OrderError(
                f"{tool} reaches whoever an existing draft, thread or share list names, which "
                "an order cannot check; it needs a proposal each time")
        refs = [key for key in names if REFERENCE_ARG.search(key) and key in rules]
        if refs:
            raise OrderError(
                f"{refs[0]!r} points at an existing message or draft whose recipients an order "
                "cannot check; sending it needs a proposal each time")
        bound = [key for key in names if RECIPIENT_ARG.search(key)
                 and key in rules and rules[key].personAddresses]
        if not bound:
            raise OrderError(
                f"{tool} reaches people; the order must limit its recipient argument (to, "
                "recipients …) to the person's own addresses (personAddresses)")
        require += bound
        required = schema.get("required") if isinstance(schema.get("required"), list) else []
        needed_refs = [key for key in names if REFERENCE_ARG.search(key) and key in required]
        if needed_refs:
            raise OrderError(
                f"{tool} needs {needed_refs[0]!r}, an existing message or draft whose recipients "
                "an order cannot resolve; it needs a proposal each time")
    # M90 round 2: only shapes this guard can see through.  A recipient below the top
    # level cannot be held to the person's addresses (constraints are per top-level
    # argument), a combinator or reference hides what an argument may hold, and a
    # default on a recipient, owner or reference decides without the call saying so.
    why = _unsupported_shape(tool, props)
    if why is not None:
        raise OrderError(why)
    for parent, child in _schema_fields(schema):
        if parent and RECIPIENT_ARG.search(child):
            raise OrderError(
                f"{parent}.{child} names who the call reaches below the top level, where an "
                f"order cannot limit it to the person's addresses; {tool} needs a proposal "
                "each time")
    for key, rule in rules.items():
        for value in ([rule.equals] if rule.equals is not None else []) + list(rule.oneOf or []):
            hidden = [k for k, _v in _arg_pairs(value) if RECIPIENT_ARG.search(k)]
            if hidden:
                raise OrderError(
                    f"the fixed value of {key!r} names recipients ({hidden[0]!r}); an order "
                    "reaches only the person, through a personAddresses argument")
    for key in names:
        if not OWNER_ARG.match(key) or key not in rules or RECIPIENT_ARG.search(key):
            continue
        if rules[key].equals is None and rules[key].oneOf is None:
            raise OrderError(f"{key!r} decides whose calendar, file or space is written; fix it "
                             "with equals or oneOf")
        require.append(key)
    binding = binding_of(core, server, tool) or {}
    return {**binding, "reach": reach, "require": sorted(set(require))}


_COMBINATORS = ("$ref", "anyOf", "oneOf", "allOf", "not", "if", "then", "else",
                "patternProperties", "dependentSchemas", "$dynamicRef")


def _unsupported_shape(tool: str, props: dict[str, Any]) -> str | None:
    """Why ``tool``'s argument schema is beyond what an order can check, or ``None``."""

    def walk(name: str, sub: Any, depth: int) -> str | None:
        if not isinstance(sub, dict):
            return None
        if depth > 6:
            return f"{name!r} nests too deep for an order to check"
        hidden = [key for key in _COMBINATORS if key in sub]
        if hidden:
            return (f"{name!r} uses {hidden[0]}, so what it may hold cannot be checked; "
                    f"{tool} needs a proposal each time")
        leaf = name.rsplit(".", 1)[-1]
        if "default" in sub and (RECIPIENT_ARG.search(leaf) or OWNER_ARG.match(leaf)
                                 or REFERENCE_ARG.search(leaf)):
            return (f"{name!r} has a default the call does not show (who or what it reaches); "
                    f"{tool} needs a proposal each time")
        for child, inner in (sub.get("properties") or {}).items():
            found = walk(f"{name}.{child}", inner, depth + 1)
            if found:
                return found
        for key in ("items", "additionalProperties"):
            found = walk(name, sub.get(key), depth + 1)
            if found:
                return found
        return None

    for name, sub in props.items():
        found = walk(str(name), sub, 0)
        if found:
            return found
    return None


def item_refusal(service: Any, item_id: str | None) -> str | None:
    """Why an order may not act for agenda item ``item_id`` now, or ``None`` (M90 round 2:
    checked before the worker starts and again at every guarded write)."""
    if not item_id:
        return None
    try:
        item = service.agenda.get(item_id, actor="jarvis")
    except Exception:  # noqa: BLE001 - missing or hidden: the same to Jarvis
        return f"the agenda item {item_id} this order serves is gone or hidden"
    if item.status in ("done", "dropped"):
        return f"the agenda item {item_id} is {item.status}, no longer open"
    if not item.actionable or item.paused:
        return f"the agenda item {item_id} is not open for action (paused or not actionable)"
    return None


def check(order: JarvisStandingOrder, tool: str, args: Any, *, addresses: list[str],
          now: datetime, require: Any = ()) -> str | None:
    """Why ``tool(args)`` is outside ``order``, or ``None`` when the order covers it.

    ``require``: arguments every call must carry (the recipients of a sending tool,
    the owner of a write): left out, the server's default would decide."""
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
    for key in require or ():
        if args.get(key) in (None, "", [], {}):
            return f"argument {key!r} must be given (it decides who or what the call reaches)"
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
        if rule.personAddresses and not RECIPIENT_ARG.search(key):
            raise OrderError(
                f"personAddresses limits a recipient argument (to, cc, attendees …); {key!r} "
                "is not one, so it would not limit who the call reaches")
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
        bindings: dict[str, Any] | None = None, addresses: list[str] | None = None,
    ) -> JarvisStandingOrder:
        """A new order, made by a person (``caller``); refuses anyone else.

        ``bindings``: per tool, what the person confirmed (:func:`tool_spec`); a tool
        without one asks the person on every call.  ``addresses``: the person's own
        addresses as the card showed them; calls are held to them from then on."""
        _require_person(caller, settings)
        from snowpea_core.jarvis.decisions import DecisionError

        off = self.store.unavailable()
        if off is not None:
            raise DecisionError(off)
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
                "job_id, daily_cap, created_at, expires_at, state, state_at, state_by, "
                "bindings, addresses) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)",
                (order_id, text, source_full.model_dump_json(exclude_none=True), server,
                 json.dumps(list(tools)),
                 json.dumps({k: r.model_dump(mode="json", exclude_none=True)
                             for k, r in rules.items()}, ensure_ascii=False),
                 item_id, job_id, int(daily_cap), iso(now),
                 iso(now + timedelta(days=int(expires_days))), iso(now), _label(caller),
                 json.dumps(bindings or {}, sort_keys=True),
                 None if addresses is None else json.dumps(
                     sorted({a.strip().lower() for a in addresses if a and a.strip()}))))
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

    def take_use(self, order_id: str, tool: str, args: Any, *, addresses: list[str],
                 binding: dict[str, Any] | None = None,
                 ) -> tuple[JarvisStandingOrder | None, str | None]:
        """Check one call and, when the order covers it, count it — atomically.

        ``binding``: the tool as registered now (:func:`binding_of`); it must be the
        one the person confirmed.  ``addresses``: the person's addresses now; only
        those the order's card showed count."""
        with self.store._lock:
            row = self.store._conn().execute("SELECT * FROM orders WHERE id = ?",
                                             (str(order_id),)).fetchone()
            if row is None:
                return None, f"no standing order {order_id}"
            order = self._order(row)
            off = self.store.unavailable()
            if off is not None:
                return order, off
            confirmed = _json(row["bindings"], {}).get(tool)
            frozen = _json(row["addresses"], None)
            current = [a.strip().lower() for a in addresses if a and a.strip()]
            own = current if frozen is None else [a for a in current if a in set(frozen)]
            now = self.now()
            why = check(order, tool, args, addresses=own, now=now,
                        require=(confirmed or {}).get("require") or ())
            if why is None and not same_binding(confirmed, binding):
                why = (f"{tool}'s connector, its configuration or the tool itself changed since "
                       "the person confirmed the order (or it predates that check)")
            if why is not None:
                return order, why
            today = now.date().isoformat()
            self.store._conn().execute(
                "UPDATE orders SET uses = uses + 1, uses_today = CASE WHEN uses_day = ? "
                "THEN uses_today + 1 ELSE 1 END, uses_day = ?, last_used_at = ? WHERE id = ?",
                (today, today, iso(now), order_id))
        self._emit("used", order_id, "worker")
        return self.get(order_id), None


def _json(text: Any, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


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
    for tool in tools:
        if _registered(core, server, tool) is None:
            raise ProposalRefused(f"{server} has no tool {tool!r} (see your tool list)")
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
    try:
        bindings = {tool: tool_spec(core, server, tool, rules) for tool in tools}
    except OrderError as exc:
        raise ProposalRefused(str(exc)) from exc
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
        "bindings": bindings,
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
    from snowpea_core.jarvis.decisions import DecisionError, NotAPerson

    proposal_id = None
    with contextlib.suppress(Exception):
        desk = proposals.desk_of(service)
        for record in desk.book.open():
            if record.kind == "standing_order" and desk.live_change(record.id) == change:
                proposal_id = record.id
                break
    # The card was shown for these connectors and tools; a change since asks again.
    confirmed = dict(change.get("bindings") or {})
    try:
        rules = {str(k): JarvisOrderConstraint.model_validate(v)
                 for k, v in (change.get("constraints") or {}).items()}
        now = {tool: tool_spec(service.core, str(change["server"]), tool, rules)
               for tool in change["tools"]}
    except OrderError as exc:
        raise RuntimeError(str(exc)) from exc
    if set(now) != set(confirmed) or not all(
            same_binding(confirmed[t], now[t]) and confirmed[t].get("require")
            == now[t].get("require") for t in now):
        raise RuntimeError("the connector, its configuration or a tool changed since the card "
                           "was shown; nothing was made. Propose the order again")
    try:
        made = book_of(service).create(
            statement=str(change.get("statement") or ""),
            source={"type": "proposal", "proposalId": proposal_id,
                    "messageRef": change.get("messageRef")},
            server=str(change["server"]), tools=list(change["tools"]),
            constraints=dict(change.get("constraints") or {}), item_id=change.get("itemId"),
            job_id=change.get("jobId"), daily_cap=int(change["dailyCap"]),
            expires_days=int(change["expiresDays"]), caller=caller,
            settings=service.core.settings, bindings=confirmed,
            addresses=list(change.get("addresses") or []))
    except (OrderError, NotAPerson, DecisionError) as exc:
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
        current = _registered(core, server, tool)
        if current is None:
            return ToolResult(ok=False, error=f"{server}/{tool} is gone")
        paying = payment_refusal(tool, current.input_schema, call_args)
        if paying is not None:  # hard-denied: not even the person allows it here
            _ledger(service, order_id, server, tool, "refused", paying)
            return ToolResult(ok=False, error=paying)
        # M90 round 2: the item the order serves must still be open, visible and
        # actionable at every write, not only when the worker started.
        bound = book.get(order_id)
        gone = item_refusal(service, bound.itemId if bound is not None else None)
        if gone is not None:
            _ledger(service, order_id, server, tool, "refused", gone)
            return ToolResult(ok=False, error=f"{gone}; the order no longer writes for it")
        seen = binding_of(core, server, tool)
        order, why = book.take_use(order_id, tool, call_args,
                                   addresses=list(core.settings.jarvis.person.addresses),
                                   binding=seen)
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
            # The person allowed this call for the tool as it was: it must still be so.
            current = _registered(core, server, tool)
            gone = item_refusal(service, bound.itemId if bound is not None else None)
            if gone is not None:
                _ledger(service, order_id, server, tool, "refused", gone)
                return ToolResult(ok=False, error=f"{gone}; nothing was called")
            if current is None or binding_of(core, server, tool) != seen:
                _ledger(service, order_id, server, tool, "refused", "changed while waiting")
                return ToolResult(ok=False, error=f"{server}/{tool} changed while the person "
                                  "decided; nothing was called")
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
    "binding_of",
    "book_of",
    "check",
    "guarded_tool",
    "item_refusal",
    "payment_refusal",
    "profile_tools",
    "run_order_worker",
    "same_binding",
    "tool_spec",
    "validate_spec",
]
