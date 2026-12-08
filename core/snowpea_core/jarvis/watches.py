"""The loop's deterministic watches and MCP read probes (M90 §18.11.5, WP24).

The hourly tick looks at every open agenda item's ``watch`` **without a model**, in
this order, and wakes Jarvis only for what is due or changed:

1. time: ``dueAt`` / ``nextCheckAt`` passed (the loop's own :func:`agenda_due`);
2. data the server already holds: the intake's session digests and other agenda
   items (:meth:`Watches.events`; no call leaves the daemon);
3. read probes (:meth:`Watches.probes`, L14): one ``read``-tagged tool of a
   connected MCP server, called with the item's stored arguments, its result hashed
   and compared with the last hash.  At most ``jarvis.agenda.mcp.probesPerTick`` per
   tick, :data:`PARALLEL` at a time, each stopped after :data:`TIMEOUT_SEC`.

A watch that changed (or whose condition just became true) makes its item due now
(``nextCheckAt``) and adds one history line; the review then lists it like any
other due item.  Nothing a probe returned is stored or shown, only its hash, so a
hostile server cannot put words into Jarvis's wake.

A probe Jarvis created is not run until the person confirmed that server once (an
``mcp_probe`` proposal, §3); a probe the person created is theirs already.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis import proposals, watch_spec
from snowpea_core.jarvis.agenda import AgendaNotFound
from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.server.protocol import AgendaItem

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

log = logging.getLogger("snowpea.jarvis.watches")

#: Probes in flight at once, and the time one gets (L14).
PARALLEL = 3
TIMEOUT_SEC = 20.0
#: One probe is not repeated sooner than this, however often the loop ticks.
MIN_GAP = timedelta(minutes=10)
#: The confirmation card for one server is not raised again sooner than this.
ASK_GAP_SEC = 6 * 3600.0
#: ``agenda_state`` key: the servers the person confirmed for Jarvis-made probes.
SERVERS_KEY = "mcp.probe.servers"
RESULT_LIMIT = 1_000_000


@dataclass
class WatchReport:
    """What one evaluation did (the loop records the counts in its tick record)."""

    #: Items made due now.
    changed: list[str] = field(default_factory=list)
    probed: int = 0
    failed: int = 0
    #: Probe items waiting for the person's confirmation of their server.
    unconfirmed: int = 0


# ---------------------------------------------------------------------------
# MCP access (one place, so a test can stand a fake server in)
# ---------------------------------------------------------------------------


def server_known(core: Any, server: str) -> bool:
    from snowpea_core.tools import mcp_client

    return mcp_client.MANAGER.get(server) is not None


def is_read_tool(core: Any, server: str, tool: str) -> bool:
    """The tool is tagged ``read`` in ``mcp.permissions`` (the server's own tag or its own)."""
    from snowpea_core.tools import mcp_client

    return mcp_client.permission_for(core, server, tool) == "read"


async def call_tool(core: Any, server: str, tool: str, args: dict[str, Any]) -> str:
    """The text one ``server``/``tool`` call returns; raises on any failure."""
    from snowpea_core.tools import mcp_client

    handle = mcp_client.MANAGER.get(server)
    if handle is None:
        raise LookupError("server not connected")
    rendered = mcp_client.as_rendered(await handle.call(tool, args))
    return str(rendered.text)[:RESULT_LIMIT]


# ---------------------------------------------------------------------------
# the confirmation (a proposal kind)
# ---------------------------------------------------------------------------


def confirmed_servers(service: Any) -> set[str]:
    value = service.agenda.state_get(SERVERS_KEY)
    return {str(name) for name in value} if isinstance(value, list) else set()


def needs_confirmation(item: AgendaItem, store: Any = None) -> bool:
    """The probe is not the person's own: it needs the server's one-press confirmation.

    M90 review §6: consent is explicit — the person set this very watch (made the
    item with it, or put it there in an edit; ``AgendaStore.person_set_watch``).
    An unrelated person edit of a Jarvis item (a note, a new due time) is not.
    """
    if store is not None and getattr(store, "person_set_watch", None) is not None:
        return not store.person_set_watch(item)
    return item.createdBy != "person"


def probe_eligible(item: AgendaItem) -> str | None:
    """Why ``item``'s probe may not run (or be proposed), or ``None`` (§6).

    Checked when the probe is about to be proposed and again right before every
    call: the item may act, and its effective tool profile reads that server — a
    person's own watch excepted, since the person set it.
    """
    from snowpea_core.jarvis.agenda import probe_refusal

    if item.status in ("done", "dropped") or item.paused:
        return "the item is closed or hidden"
    if item.createdBy == "person":
        return None if item.actionable else "the item cannot act"
    return probe_refusal(item.watch, item.actionable, item.tools)


def _prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    try:
        probe = watch_spec.parse({"probe": {
            "server": args.get("server"), "tool": args.get("tool"),
            "args": args.get("args") or {}, "path": args.get("path"),
        }})
    except watch_spec.WatchError as exc:
        raise ProposalRefused(str(exc)) from exc
    assert isinstance(probe, watch_spec.ProbeWatch)
    core = service.core
    if not server_known(core, probe.server):
        raise ProposalRefused(f"no connected MCP server {probe.server!r}")
    if not is_read_tool(core, probe.server, probe.tool):
        raise ProposalRefused(
            f"{probe.server}/{probe.tool} is not tagged read in mcp.permissions; only the person "
            "tags a tool read, and only read tools can be probed")
    if probe.server in confirmed_servers(service):
        raise ProposalRefused(f"the person already confirmed probes of {probe.server}")
    title = " ".join(str(args.get("title") or "").split())[:160]
    change: dict[str, Any] = {
        "server": probe.server, "tool": probe.tool,
        "args": json.loads(json.dumps(probe.args)), "title": title,
    }
    if args.get("itemId"):
        try:
            generation = int(args.get("generation") or 0)
        except (TypeError, ValueError) as exc:
            raise ProposalRefused("generation is the watch's generation number") from exc
        change["itemId"] = str(args["itemId"])[:80]
        change["generation"] = generation
    return Draft(target=probe.server, change=change)


def _card_refusal(service: JarvisService, change: dict[str, Any]) -> str | None:
    """Why a consent card no longer describes its item's watch (M90 round 2), or ``None``.

    The card was raised for one watch generation of one item: the same probe (server,
    tool, arguments) on an item that may still act.  Any edit of the watch since (even
    back to the same condition) makes it another watch, and the card confirms nothing."""
    item_id = change.get("itemId")
    if not item_id:
        return None
    store = service.agenda
    try:
        item = store.get(str(item_id), actor="jarvis")
    except AgendaNotFound:
        return "the item the card was raised for is gone or hidden"
    if store.watch_generation(item.id) != int(change.get("generation") or -1):
        return "the item's watch changed since the card was raised"
    try:
        cond = watch_spec.parse(item.watch)
    except watch_spec.WatchError:
        return "the item's watch is no longer a probe"
    if not isinstance(cond, watch_spec.ProbeWatch) or (cond.server, cond.tool, cond.args) != (
            change.get("server"), change.get("tool"), change.get("args") or {}):
        return "the item's watch is no longer the probe the card showed"
    return probe_eligible(item)


def _render(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    server, tool = str(change.get("server")), str(change.get("tool"))
    shown = json.dumps(change.get("args") or {}, ensure_ascii=False)
    shown = shown if len(shown) <= 300 else shown[:299] + "…"
    title = str(change.get("title") or "")
    if ko:
        lines = [
            f"{server} 서버의 읽기 도구 {tool} 을(를) 정기 점검 때마다 호출해 "
            "결과가 바뀌었는지 봅니다.",
            "모델은 쓰지 않고, 점검 한 번에 최대 5번만 부르며, 읽기로 표시한 도구만 부릅니다.",
            f"인자: {shown}",
        ]
        if title:
            lines.append(f"자비스가 붙인 이름: “{title}”")
        lines.append("이 서버에 대한 첫 확인입니다. 이후 이 서버의 읽기 점검은 다시 묻지 않습니다.")
        return Rendered(title=f"자비스가 {server} 서버를 지켜보자고 제안합니다", lines=lines)
    lines = [
        f"Calls the read tool {tool} of {server} on each review tick and checks whether its "
        "result changed.",
        "No model runs; at most 5 calls per tick, and only tools you tagged read.",
        f"Arguments: {shown}",
    ]
    if title:
        lines.append(f"Jarvis calls it: “{title}”")
    lines.append("This is the first time for this server; later read probes of it do not ask "
                 "again.")
    return Rendered(title=f"Jarvis wants to watch {server}", lines=lines)


async def _apply(service: JarvisService, change: dict[str, Any], _choices: list[int] | None,
                 _action: str | None, _caller: Any) -> str:
    server = str(change["server"])
    stale = _card_refusal(service, change)
    if stale is not None:
        raise RuntimeError(f"{stale}; nothing was allowed")
    known = confirmed_servers(service) | {server}
    service.agenda.state_set(SERVERS_KEY, sorted(known))
    return f"read probes of {server} are allowed"


def _in_place(service: JarvisService, change: dict[str, Any], _choices: list[int] | None) -> bool:
    return str(change.get("server")) in confirmed_servers(service)


KIND = proposals.register(ProposalKindSpec(
    name="mcp_probe", prepare=_prepare, render=_render, apply=_apply, reconcile=_in_place))


# ---------------------------------------------------------------------------
# the evaluation
# ---------------------------------------------------------------------------


def _digest_met(service: JarvisService, cond: watch_spec.SessionWatch) -> bool:
    intake = service.intake
    digest = intake.digests.get(cond.session) if intake is not None else None
    if digest is None:
        return False
    if not service.projects.exposed(digest.project) or not service.sees_digest(digest):
        return False  # a session Jarvis may not see does not exist for a watch either
    if cond.until == "closed":
        return bool(digest.closed)
    if digest.closed:
        return False
    if cond.until == "error":
        return digest.status == "error"
    if cond.until == "stalled":
        return bool(digest.stall_reported)
    if cond.until == "waiting":
        return bool(digest.pending)
    return digest.status == "idle" and not digest.pending


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False)
                          .encode("utf-8", "replace")).hexdigest()[:16]


class Watches:
    """Evaluates the watches of the agenda for one :class:`JarvisService`."""

    def __init__(self, service: JarvisService) -> None:
        self.service = service
        self._asked: dict[str, float] = {}

    # -- 2. data the server already holds ------------------------------------------
    def events(self, now: datetime) -> WatchReport:
        """Session and item conditions; no model and no call out of the daemon."""
        report = WatchReport()
        store = self.service.agenda
        for item in store.watched():
            watch = item.watch or {}
            try:
                cond = watch_spec.parse(watch)
            except watch_spec.WatchError:
                continue
            if isinstance(cond, watch_spec.SessionWatch):
                met = _digest_met(self.service, cond)
                what = f"watch: session {cond.session} is {cond.until}"
            elif isinstance(cond, watch_spec.ItemWatch):
                met = self._item_closed(cond.item)
                what = f"watch: agenda item {cond.item} is closed"
            else:
                continue
            state = watch_spec.state_of(watch)
            before = state.get("met") is True
            if met == before:
                continue
            state["met"] = met
            state["checkedAt"] = iso(now)
            store.watch_touch(item.id, watch={**watch, "state": state},
                              note=what if met else None, due=met, expect=watch)
            if met:
                report.changed.append(item.id)
        return report

    def _item_closed(self, item_id: str) -> bool:
        try:
            other = self.service.agenda.get(item_id, actor="jarvis")
        except AgendaNotFound:
            return True  # gone: whoever waited for it should look
        return other.status in ("done", "dropped")

    # -- 3. read probes ----------------------------------------------------------------
    async def probes(self, now: datetime) -> WatchReport:
        """Run the due read probes (at most ``probesPerTick``) and record what changed."""
        report = WatchReport()
        service = self.service
        limit = int(service.core.settings.jarvis.agenda.mcp.probesPerTick)
        if limit <= 0:
            return report
        confirmed = confirmed_servers(service)
        waiting: dict[str, tuple[AgendaItem, watch_spec.ProbeWatch]] = {}
        ready: list[tuple[AgendaItem, watch_spec.ProbeWatch]] = []
        #: M90 round 2: the generation of each watch as collected; a result is written,
        #: and a call made, only while it is still that generation.
        gens: dict[str, int] = {}
        for item in service.agenda.watched():
            try:
                cond = watch_spec.parse(item.watch)
            except watch_spec.WatchError:
                continue
            if not isinstance(cond, watch_spec.ProbeWatch):
                continue
            gens[item.id] = service.agenda.watch_generation(item.id)
            if probe_eligible(item) is not None:
                continue  # never called, never proposed (§6)
            if needs_confirmation(item, service.agenda) and cond.server not in confirmed:
                report.unconfirmed += 1
                waiting.setdefault(cond.server, (item, cond))
                continue
            last = parse_iso(str(watch_spec.state_of(item.watch or {}).get("checkedAt") or ""))
            if last is not None and now - last < MIN_GAP:
                continue
            ready.append((item, cond))
        for server, (item, cond) in waiting.items():
            await self._ask(server, item, cond, gens[item.id])
        ready.sort(key=lambda pair: (
            str(watch_spec.state_of(pair[0].watch or {}).get("checkedAt") or ""), pair[0].id))
        batch = ready[:limit]
        if not batch:
            return report
        gate = asyncio.Semaphore(PARALLEL)

        async def run(pair: tuple[AgendaItem, watch_spec.ProbeWatch]) -> tuple[str, str | None]:
            async with gate:
                # Re-read right before the call: the person may have changed or
                # removed the watch, or closed the item, while others ran (§6).
                if not self._still_eligible(pair[0], gens[pair[0].id]):
                    return ("skipped", None)
                return await self._probe(pair[1])

        results = await asyncio.gather(*(run(pair) for pair in batch), return_exceptions=True)
        for (item, _cond), result in zip(batch, results, strict=True):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                result = ("failed", "error")
            if result[0] == "skipped":
                continue
            report.probed += 1
            self._record(item, result, now, report, gens[item.id])
        return report

    def _still_eligible(self, item: AgendaItem, generation: int) -> bool:
        from snowpea_core.jarvis.agenda import watch_key

        try:
            fresh = self.service.agenda.get(item.id, actor="jarvis")
        except AgendaNotFound:
            return False
        if watch_key(fresh.watch) != watch_key(item.watch) or probe_eligible(fresh) is not None:
            return False
        if self.service.agenda.watch_generation(item.id) != generation:
            return False
        try:
            cond = watch_spec.parse(fresh.watch)
        except watch_spec.WatchError:
            return False
        if not isinstance(cond, watch_spec.ProbeWatch):
            return False
        return not needs_confirmation(fresh, self.service.agenda) or (
            cond.server in confirmed_servers(self.service))

    async def _probe(self, cond: watch_spec.ProbeWatch) -> tuple[str, str | None]:
        """``("ok", hash)`` or ``("failed", why)`` where why is one of a few fixed words."""
        core = self.service.core
        if not is_read_tool(core, cond.server, cond.tool):
            return ("failed", "not tagged read")
        try:
            text = await asyncio.wait_for(
                call_tool(core, cond.server, cond.tool, dict(cond.args)), TIMEOUT_SEC)
        except TimeoutError:
            return ("failed", "timeout")
        except LookupError:
            return ("failed", "server not connected")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a server can raise anything; the item hears "error"
            return ("failed", "error")
        if cond.path:
            try:
                value = watch_spec.pick(json.loads(text), cond.path)
            except ValueError:
                return ("failed", "result is not JSON")
            return ("ok", _hash(value))
        return ("ok", _hash(text))

    def _record(self, item: AgendaItem, result: tuple[str, str | None], now: datetime,
                report: WatchReport, generation: int) -> None:
        store = self.service.agenda
        watch = item.watch or {}
        state = watch_spec.state_of(watch)
        state["checkedAt"] = iso(now)
        note: str | None = None
        due = False
        if result[0] == "ok":
            digest = result[1]
            if state.get("hash") not in (None, digest):
                note, due = "watch: the probe's result changed", True
            state["hash"] = digest
            state["failed"] = False
        else:
            report.failed += 1
            if state.get("failed") is not True:
                note, due = f"watch: the probe failed ({result[1]})", True
            state["failed"] = True
        # Written back only onto the same watch: one the person replaced or removed
        # during the call stays as the person left it (§6), and a watch removed and set
        # again (a new generation, M90 round 2) never takes an older call's result.
        if store.watch_touch(item.id, watch={**watch, "state": state}, note=note, due=due,
                             expect=watch, expect_generation=generation) is None:
            return
        if due:
            report.changed.append(item.id)

    async def _ask(self, server: str, item: AgendaItem, cond: watch_spec.ProbeWatch,
                   generation: int) -> None:
        """Put the one-press confirmation of ``server`` to the person (at most every 6 h)."""
        service = self.service
        mono = service.clock.monotonic()
        before = self._asked.get(server)
        if before is not None and mono - before < ASK_GAP_SEC:
            return
        session = service.session()
        if session is None or probe_eligible(item) is not None:
            return  # a tainted or narrowed item never raises the consent card (§6)
        if service.agenda.watch_generation(item.id) != generation:
            return  # the watch changed since it was read: ask on the next tick
        self._asked[server] = mono
        desk = proposals.desk_of(service)
        with contextlib.suppress(ProposalRefused):
            await desk.propose(session, "mcp_probe", {
                "server": cond.server, "tool": cond.tool, "args": cond.args,
                "path": cond.path, "title": item.title,
                "itemId": item.id, "generation": generation,
            })


__all__ = [
    "KIND", "PARALLEL", "SERVERS_KEY", "TIMEOUT_SEC", "WatchReport", "Watches",
    "call_tool", "confirmed_servers", "is_read_tool", "needs_confirmation", "server_known",
]
