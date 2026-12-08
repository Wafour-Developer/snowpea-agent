"""Jarvis's proposals (M90 §3): one mechanism for every change Jarvis asks for.

Jarvis never changes a setting on its own when the person has not just asked
for it.  It *proposes*: the server checks the arguments, writes the card's
title, lines and picker rows itself (:class:`ProposalKindSpec.render`), and
puts the card to the person as a **person-only approval** through the existing
:class:`~snowpea_core.permissions.approval_queue.ApprovalQueue`
(``ApprovalRequest.proposal``).  Only a person confirms it — Jarvis, a worker
session, a browser host, a connector and in-process callers are refused there
(``_person_answer``), and a messenger press counts only from the bound person.
On a confirm the **server** applies exactly what the card showed (the stored
change, narrowed to the rows the person picked), never anything Jarvis sends
afterwards.

Rules held here:

* Rate limits (§2.4): at most :data:`MAX_OPEN` open proposals and one open per
  kind and target, always.  A *proactive* proposal (made outside the person's
  own turn, e.g. in a wake) also needs ``jarvis.proposals.proactive``, is at
  most one per kind per :data:`KIND_GAP`, and is refused for
  :data:`DECLINE_COOLDOWN` after the person declined the same kind and target.
* Expiry (§3.1): a proposal lapses after :data:`PROPOSAL_TTL`.  An expired
  proposal is neither declined nor confirmed; Jarvis is told.
* Record (§3.1): ``$SNOWPEA_HOME/jarvis/proposals.jsonl`` (append-only, 0600)
  gets one line per change of state; the ledger one ``proposal`` line per
  settled proposal; ``jarvis.proposal.changed`` tells the person's surfaces.

A proposal does not hold Jarvis's turn: the tool returns at once, the card
waits in the background, and Jarvis hears how it ended as a wake.

Kinds register a :class:`ProposalKindSpec` with :func:`register`.  WP1 ships
``onboarding_notify`` (:mod:`snowpea_core.jarvis.proposal_tools`); onboarding,
exposure, briefings and the browser add theirs the same way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.server import errors
from snowpea_core.server.protocol import (
    ApprovalProposal,
    JarvisProposal,
    ProposalAction,
    ProposalOption,
    SecureLink,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

log = logging.getLogger("snowpea.jarvis.proposals")

#: ``ApprovalRequest.tool`` of every proposal card (an older client shows it).
TOOL = "proposal"
#: A proposal lapses unanswered after this long (§3.1).
PROPOSAL_TTL = timedelta(hours=24)
#: Open proposals at once (§2.4).
MAX_OPEN = 3
#: A proactive proposal of one kind at most this often (§2.4).
KIND_GAP = timedelta(hours=24)
#: After a decline, no proactive proposal of that kind and target for this long (§2.4).
DECLINE_COOLDOWN = timedelta(days=14)
#: Longest ``note`` (Jarvis's own words) kept on a card.
NOTE_MAX = 300
#: Proposal file name under ``$SNOWPEA_HOME/jarvis``.
FILE_NAME = "proposals.jsonl"

#: Languages the server writes cards in; anything else falls back to English.
LOCALES = ("en", "ko")

#: Button labels, per action and language.
ACTION_LABELS: dict[str, dict[str, str]] = {
    "confirm": {"en": "Confirm", "ko": "확인"},
    "decline": {"en": "Decline", "ko": "거절"},
    "later": {"en": "Later", "ko": "나중에"},
    "open_window": {"en": "Open on this PC", "ko": "PC에서 열기"},
    "open_remote": {"en": "Open on my phone", "ko": "폰에서 열기"},
}
#: Actions only a person may press (an allow); the rest anyone who sees the card may.
PERSON_ACTIONS = frozenset({"confirm", "open_window", "open_remote"})
#: The buttons a card has unless its kind says otherwise.
DEFAULT_ACTIONS = ("confirm", "later", "decline")


class ProposalRefused(Exception):
    """A proposal Jarvis may not make; the message is what the model reads."""


@dataclass
class Draft:
    """What a kind's :meth:`ProposalKindSpec.prepare` makes of Jarvis's arguments.

    ``change`` is everything a confirm applies, already validated; it is
    kept by the server and never comes back from a client.  It must be plain
    JSON, since the card is rendered from it alone.
    """

    target: str
    change: dict[str, Any]
    actions: tuple[str, ...] = DEFAULT_ACTIONS
    secure_link: SecureLink | None = None
    local_only: bool = False


@dataclass
class Rendered:
    """A card's server-written text in one language."""

    title: str
    lines: list[str]
    #: Picker rows (``None``: no picker); confirm applies the picked ones.
    options: list[ProposalOption] | None = None


@dataclass
class Settled:
    """How a proposal ended, as a kind's :attr:`ProposalKindSpec.on_settled` sees it."""

    record: JarvisProposal
    change: dict[str, Any]
    caller: Any = None
    #: A "later" pressed by the person themselves (:func:`person_pressed`): anyone
    #: who sees a card may press later, so a kind acts on it only when this is set.
    person_later: bool = False


#: ``apply(service, change, choices, action, caller) -> summary``: do what was confirmed.
Apply = Callable[[Any, dict[str, Any], list[int] | None, str | None, Any], Awaitable[str]]


@dataclass(frozen=True)
class ProposalKindSpec:
    """One proposal kind: how its arguments are checked, shown and applied."""

    name: str
    #: ``prepare(service, args) -> Draft``; raises :class:`ProposalRefused`.
    prepare: Callable[[Any, dict[str, Any]], Draft]
    #: ``render(change, locale) -> Rendered``: from the stored change alone.
    render: Callable[[dict[str, Any], str], Rendered]
    apply: Apply
    #: Called after every settle (later, declined, expired …) with the outcome.
    on_settled: Callable[[Any, Settled], Awaitable[None]] | None = None
    #: ``reconcile(service, change, choices) -> bool``: at start, for a proposal
    #: whose apply an earlier daemon never finished, is the change in place?
    reconcile: Callable[[Any, dict[str, Any], list[int] | None], bool] | None = None
    #: ``public(change) -> dict``: what the approval's generic arguments show (the
    #: approval log and timeline keep them); the whole change when left out.
    public: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    #: ``narrow(change, choices) -> (change, choices)``: what the confirmation
    #: record keeps for :attr:`reconcile` (only the picked rows, say).
    narrow: Callable[[dict[str, Any], list[int] | None],
                     tuple[dict[str, Any], list[int] | None]] | None = None


#: Every kind the server knows, by name.
KINDS: dict[str, ProposalKindSpec] = {}


def register(spec: ProposalKindSpec) -> ProposalKindSpec:
    """Add (or replace) a kind; returns it."""
    KINDS[spec.name] = spec
    return spec


def pick_locale(locale: str | None) -> str:
    """``ko`` for any Korean tag, else ``en``."""
    text = str(locale or "").lower()
    return "ko" if text.startswith("ko") else "en"


def clip_note(note: Any) -> str | None:
    """Jarvis's own words for a card: one paragraph, at most :data:`NOTE_MAX` chars."""
    text = " ".join(str(note or "").split())
    if not text:
        return None
    return text if len(text) <= NOTE_MAX else text[: NOTE_MAX - 1] + "…"


def card(spec: ProposalKindSpec, record: JarvisProposal, draft: Draft, note: str | None,
         locale: str) -> ApprovalProposal:
    """The card for ``record``: server-written text from the stored change."""
    rendered = spec.render(draft.change, locale)
    actions = [
        ProposalAction(id=action,  # type: ignore[arg-type]
                       label=ACTION_LABELS[action][locale],
                       personOnly=action in PERSON_ACTIONS)
        for action in draft.actions
    ]
    return ApprovalProposal(
        id=record.id,
        kind=record.kind,
        title=rendered.title,
        lines=list(rendered.lines),
        note=note,
        options=rendered.options,
        actions=actions,
        secureLink=draft.secure_link,
        localOnly=draft.local_only,
        locale=locale,
        expiresAt=record.expiresAt,
    )


class ProposalBook:
    """``proposals.jsonl``: every state change of every proposal, newest last.

    The file is read once; each change is appended (0600) and folded into the
    in-memory view (last line of an id wins).  A proposal still ``open`` in the
    file when the book is loaded was asked by an earlier daemon: its approval
    is gone, so it is closed as ``cancelled`` at once — unless its last line
    is an apply intent (:meth:`put_intent`, review #9): the person confirmed it
    and the daemon stopped while applying, so it waits for
    :meth:`ProposalDesk.reconcile` (:meth:`take_interrupted`).
    """

    #: The key of an apply intent in a line (never part of the wire record).
    INTENT = "_intent"

    def __init__(self, path: Path, *, now: Callable[[], datetime]) -> None:
        self.path = path
        self._now = now
        self._lock = threading.Lock()
        self._records: dict[str, JarvisProposal] = {}
        self._intents: dict[str, dict[str, Any]] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError:
            log.warning("could not read %s", self.path, exc_info=True)
            return
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                intent = raw.pop(self.INTENT, None) if isinstance(raw, dict) else None
                record = JarvisProposal.model_validate(raw)
            except Exception:  # noqa: BLE001 - one bad line never hides the rest
                log.debug("skipping an unreadable proposal line")
                continue
            self._records.pop(record.id, None)
            self._records[record.id] = record
            if isinstance(intent, dict) and record.state == "open":
                self._intents[record.id] = intent
            else:
                self._intents.pop(record.id, None)
        stale = [r for r in self._records.values()
                 if r.state == "open" and r.id not in self._intents]
        for record in stale:
            self._write(record.model_copy(update={
                "state": "cancelled", "by": "system", "at": iso(self._now()),
                "requestId": None}))

    def _write(self, record: JarvisProposal, intent: dict[str, Any] | None = None) -> None:
        data = record.model_dump(mode="json", exclude_none=True)
        if intent is not None:
            data[self.INTENT] = intent
        line = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self.path.parent, 0o700)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            with contextlib.suppress(OSError, AttributeError):
                os.fchmod(fd, 0o600)
            os.write(fd, line.encode("utf-8"))
            if intent is not None:
                os.fsync(fd)  # the intent must be on disk before anything is applied
        finally:
            os.close(fd)
        self._records.pop(record.id, None)
        self._records[record.id] = record
        if intent is None:
            self._intents.pop(record.id, None)
        else:
            self._intents[record.id] = intent

    def put_intent(self, record: JarvisProposal, intent: dict[str, Any]) -> None:
        """Record, durably, that ``record`` was confirmed and is being applied."""
        with self._lock:
            self._load()
            self._write(record, intent)

    def take_interrupted(self) -> list[tuple[JarvisProposal, dict[str, Any]]]:
        """Proposals whose apply an earlier daemon never finished, with their intent."""
        with self._lock:
            self._load()
            return [(self._records[pid], dict(intent))
                    for pid, intent in self._intents.items() if pid in self._records]

    def put(self, record: JarvisProposal) -> JarvisProposal:
        with self._lock:
            self._load()
            self._write(record)
        return record

    def get(self, proposal_id: str) -> JarvisProposal | None:
        with self._lock:
            self._load()
            return self._records.get(proposal_id)

    def all(self) -> list[JarvisProposal]:
        """Every proposal, newest first."""
        with self._lock:
            self._load()
            return sorted(self._records.values(), key=lambda r: (r.createdAt, r.id),
                          reverse=True)

    def open(self) -> list[JarvisProposal]:
        return [r for r in self.all() if r.state == "open"]

    def made_since(self, kind: str, since: datetime) -> JarvisProposal | None:
        """The newest proposal of ``kind`` made at or after ``since``."""
        for record in self.all():
            made = parse_iso(record.createdAt)
            if record.kind == kind and made is not None and made >= since:
                return record
        return None

    def declined_since(self, kind: str, target: str, since: datetime) -> JarvisProposal | None:
        """The newest decline of ``kind`` on ``target`` at or after ``since``."""
        for record in self.all():
            at = parse_iso(record.at)
            if (record.kind == kind and record.target == target and record.state == "declined"
                    and at is not None and at >= since):
                return record
        return None


@dataclass
class _Live:
    """An open proposal's in-memory part: what a confirm applies, and its waiter.

    ``snapshot`` is the change as JSON text, taken once before the card is
    rendered (review #3): every reader — the card, the request's args, apply,
    ``live_change`` — gets its own fresh copy, so nothing anyone holds can
    alter what a confirm applies.
    """

    record: JarvisProposal
    draft: Draft
    snapshot: str
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None

    def change(self) -> dict[str, Any]:
        return json.loads(self.snapshot)  # type: ignore[no-any-return]


def _freeze(change: Any) -> str:
    """The change as canonical JSON text (insertion order kept: rows follow it)."""
    if not isinstance(change, dict):
        raise ProposalRefused("a proposal's change must be an object")
    try:
        return json.dumps(change, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ProposalRefused(f"a proposal's change must be plain JSON: {exc}") from exc


class ProposalDesk:
    """The proposals of one Jarvis service: making, waiting, settling."""

    def __init__(self, service: JarvisService) -> None:
        self.service = service
        self.book = ProposalBook(Path(service.home) / FILE_NAME, now=self._now)
        self._live: dict[str, _Live] = {}
        self._lock = asyncio.Lock()
        #: Turns that already used the person's-request exemption (review #8).
        self._exempted: set[str] = set()
        self.reconcile()

    def reconcile(self) -> list[JarvisProposal]:
        """Close proposals an earlier daemon stopped in the middle of applying
        (review #9): ``confirmed`` when the kind can tell the change is in
        place, ``failed`` otherwise.  Returns the records written."""
        written: list[JarvisProposal] = []
        for record, intent in self.book.take_interrupted():
            spec = KINDS.get(record.kind)
            check = getattr(spec, "reconcile", None) if spec is not None else None
            applied: bool | None = None
            if check is not None:
                try:
                    applied = bool(check(self.service, dict(intent.get("change") or {}),
                                         intent.get("choices")))
                except Exception:  # noqa: BLE001 - unknown is "not known to be applied"
                    log.warning("could not reconcile proposal %s", record.id, exc_info=True)
            state = "confirmed" if applied else "failed"
            error = None if applied else (
                "the daemon stopped while applying it; nothing is known to have changed"
                if applied is False else
                "the daemon stopped while applying it; check whether it took effect")
            final = record.model_copy(update={
                "state": state, "at": iso(self._now()), "requestId": None,
                "choices": intent.get("choices") if applied else None,
                "action": intent.get("action"), "error": error,
                "by": record.by or intent.get("by") or "system"})
            self.book.put(final)
            with contextlib.suppress(Exception):
                self.service.engine.ledger.append({
                    "type": "proposal", "proposalId": final.id, "kind": final.kind,
                    "target": ledger_target(final.target), "state": state, "by": final.by,
                    "proactive": final.proactive, "reconciled": True,
                    **({"error": error} if error else {}),
                })
            written.append(final)
        return written

    def _now(self) -> datetime:
        return self.service.clock.now()

    @property
    def _settings(self) -> Any:
        return self.service.core.settings

    def live_change(self, proposal_id: str) -> dict[str, Any] | None:
        """A detached copy of what an open proposal's confirm would apply."""
        live = self._live.get(proposal_id)
        return live.change() if live is not None else None

    # -- making one ----------------------------------------------------------
    async def propose(
        self,
        session: Any,
        kind: str,
        args: dict[str, Any],
        *,
        note: Any = None,
        person_turn: str | None = None,
        locale: str | None = None,
    ) -> JarvisProposal:
        """Check, record and put a proposal to the person; returns it open.

        ``person_turn``: the id of a Jarvis turn verified as the person's own
        request (:func:`snowpea_core.jarvis.proposal_tools.person_request`).
        It exempts ONE proposal of that turn from the proactive limits (review
        #8); every other proposal — a second one in that turn, or any made in
        a wake — is proactive.  Raises :class:`ProposalRefused`.
        """
        spec = KINDS.get(kind)
        if spec is None:
            raise ProposalRefused(f"no proposal kind {kind!r}")
        from snowpea_core.jarvis import taint

        # M90 §18.11.3 (L13): after reading untrusted content, only a draft whose
        # exact call the person sees (mcp_action) may still be proposed.
        tainted_why = taint.refusal(session, f"proposal:{kind}")
        if tainted_why is not None:
            raise ProposalRefused(tainted_why)
        human = bool(person_turn) and person_turn not in self._exempted
        if not human and not bool(getattr(getattr(self._settings.jarvis, "proposals", None),
                                          "proactive", True)):
            raise ProposalRefused(
                "the person turned proactive proposals off (jarvis.proposals.proactive); "
                "propose only what the person asked for, once per request")
        draft = spec.prepare(self.service, dict(args or {}))
        snapshot = _freeze(draft.change)
        view = Draft(target=draft.target, change=json.loads(snapshot), actions=draft.actions,
                     secure_link=draft.secure_link, local_only=draft.local_only)
        now = self._now()
        async with self._lock:
            open_now = self.book.open()
            if len(open_now) >= MAX_OPEN:
                raise ProposalRefused(
                    f"{len(open_now)} proposals are already waiting for the person (at most "
                    f"{MAX_OPEN}); wait until they answer: "
                    + ", ".join(f"{r.id} ({r.kind})" for r in open_now))
            for record in open_now:
                if record.kind == kind and record.target == draft.target:
                    raise ProposalRefused(
                        f"the same proposal is already waiting for the person: {record.id}")
            if not human:
                recent = self.book.made_since(kind, now - KIND_GAP)
                if recent is not None:
                    raise ProposalRefused(
                        f"you already proposed a {kind} change in the last 24 hours "
                        f"({recent.id}); one proactive proposal per kind a day")
                declined = self.book.declined_since(kind, draft.target, now - DECLINE_COOLDOWN)
                if declined is not None:
                    raise ProposalRefused(
                        f"the person declined this ({declined.id}, {declined.at}); do not "
                        "propose it again for 14 days unless they ask")
            proposal_id = f"pp-{uuid.uuid4().hex[:12]}"
            request_id = f"ap-{uuid.uuid4().hex[:12]}"
            lang = pick_locale(locale)
            title = spec.render(json.loads(snapshot), lang).title
            record = JarvisProposal(
                id=proposal_id, kind=kind, target=draft.target,  # type: ignore[arg-type]
                state="open", title=title, requestId=request_id,
                createdAt=iso(now), expiresAt=iso(now + PROPOSAL_TTL), at=iso(now),
                proactive=not human,
            )
            self.book.put(record)
            live = _Live(record=record, draft=view, snapshot=snapshot)
            self._live[proposal_id] = live
            if human and person_turn:
                self._exempted.add(person_turn)
                while len(self._exempted) > 256:
                    self._exempted.pop()
        shown = card(spec, record, view, clip_note(note), lang)
        live.task = asyncio.ensure_future(self._wait(live, spec, session, shown))
        # Let the card reach the queue (and every surface) before Jarvis hears back.
        for _ in range(20):
            if live.task.done() or self.service.core.approvals.get(record.requestId):
                break
            await asyncio.sleep(0)
        await self._announce(record)
        return record

    # -- the answer -----------------------------------------------------------
    async def _wait(self, live: _Live, spec: ProposalKindSpec, session: Any,
                    shown: ApprovalProposal) -> None:
        record = live.record
        remaining = (parse_iso(record.expiresAt) or self._now()) - self._now()
        change = live.change()
        args = {"kind": record.kind, "proposalId": record.id,
                "target": ledger_target(record.target),
                "change": spec.public(change) if spec.public is not None else change}
        try:
            decision = await self.service.core.approvals.request(
                session,
                TOOL,
                args,
                risk="medium",
                unattended=True,
                timeout_sec=max(1, int(remaining.total_seconds())),
                cancel_event=live.cancel,
                note=shown.title,
                cacheable=False,
                person_only=True,
                proposal=shown,
                announce_status=False,
                request_id=record.requestId,
            )
        except asyncio.CancelledError:
            await self._settle(live, spec, "cancelled", by="system", tell=False)
            raise
        except Exception as exc:  # noqa: BLE001 - a broken queue fails the proposal
            log.warning("proposal %s could not be asked", record.id, exc_info=True)
            await self._settle(live, spec, "failed", by="system", error=str(exc)[:300])
            return
        await self._decided(live, spec, decision)

    async def _decided(self, live: _Live, spec: ProposalKindSpec, decision: Any) -> None:
        caller = getattr(decision, "person", None)
        by = _by(decision, caller)
        if decision.allowed and caller is not None:
            # Durable intent first (review #9): a daemon that stops mid-apply
            # leaves a record that the next start reconciles, not "cancelled".
            kept, kept_choices = live.change(), decision.choices
            if spec.narrow is not None:
                kept, kept_choices = spec.narrow(kept, kept_choices)
            try:
                self.book.put_intent(live.record, {
                    "change": kept, "choices": kept_choices,
                    "action": decision.action, "by": by})
            except OSError as exc:
                await self._settle(live, spec, "failed", by=by,
                                   error=f"could not record the confirmation: {exc}"[:300])
                return
            try:
                summary = await spec.apply(self.service, live.change(),
                                           decision.choices, decision.action, caller)
            except Exception as exc:  # noqa: BLE001 - a failed apply is reported, not raised
                log.warning("proposal %s could not be applied", live.record.id, exc_info=True)
                await self._settle(live, spec, "failed", by=by, choices=decision.choices,
                                   action=decision.action, error=str(exc)[:300],
                                   caller=caller)
                return
            await self._settle(live, spec, "confirmed", by=by, choices=decision.choices,
                               action=decision.action, summary=summary, caller=caller)
            return
        if decision.allowed:
            # personOnly requests are refused to anyone else; never apply one regardless.
            await self._settle(live, spec, "failed", by=by,
                               error="not confirmed by a person; nothing changed")
            return
        if decision.action == "later":
            await self._settle(live, spec, "later", by=by, action="later",
                               person_later=person_pressed(self.service, decision))
        elif decision.code == errors.APPROVAL_TIMEOUT:
            await self._settle(live, spec, "expired", by="system")
        elif decision.by == "interrupted":
            await self._settle(live, spec, "cancelled", by="system",
                               tell=self.service.running)
        else:
            await self._settle(live, spec, "declined", by=by)

    async def _settle(
        self, live: _Live, spec: ProposalKindSpec, state: str, *, by: str,
        choices: list[int] | None = None, action: str | None = None,
        error: str | None = None, summary: str | None = None, caller: Any = None,
        tell: bool = True, person_later: bool = False,
    ) -> None:
        self._live.pop(live.record.id, None)
        record = live.record.model_copy(update={
            "state": state, "by": by, "at": iso(self._now()), "requestId": None,
            "choices": choices if state == "confirmed" else None,
            "action": action, "error": error})
        live.record = record
        try:
            self.book.put(record)
        except OSError:
            log.warning("could not record proposal %s", record.id, exc_info=True)
        with contextlib.suppress(Exception):
            self.service.engine.ledger.append({
                "type": "proposal", "proposalId": record.id, "kind": record.kind,
                "target": ledger_target(record.target), "state": state, "by": by,
                "proactive": record.proactive,
                **({"choices": choices} if state == "confirmed" and choices else {}),
                **({"action": action} if action else {}),
                **({"error": error} if error else {}),
            })
        if spec.on_settled is not None:
            try:
                await spec.on_settled(self.service, Settled(
                    record, live.change(), caller, person_later=person_later))
            except Exception:  # noqa: BLE001 - a kind's follow-up never breaks the settle
                log.warning("proposal %s follow-up failed", record.id, exc_info=True)
        await self._announce(record)
        if tell:
            await self._tell_jarvis(record, summary)

    async def _announce(self, record: JarvisProposal) -> None:
        with contextlib.suppress(Exception):
            await self.service.core.hub.notify(
                "jarvis.proposal.changed", {"proposal": record.model_dump(mode="json")})

    async def _tell_jarvis(self, record: JarvisProposal, summary: str | None) -> None:
        """Jarvis hears how its proposal ended (a wake, or a notice in a running turn)."""
        what = {
            "confirmed": "the person confirmed it; the server applied it"
                         + (f": {summary}" if summary else ""),
            "declined": "the person declined it; nothing changed. Do not propose it again "
                        "unless they ask",
            "later": "the person said later; nothing changed. It may come up again another day",
            "expired": "it expired unanswered after 24 hours (not declined); nothing changed",
            "cancelled": "it was withdrawn (Jarvis mode went off or the daemon restarted); "
                         "nothing changed",
            "failed": f"it was not applied: {record.error or 'unknown error'}",
        }.get(record.state, record.state)
        text = f"[proposal {record.id} · {record.kind}] {record.title}: {what}."
        if not self.service.running:
            return
        with contextlib.suppress(Exception):
            await self.service.deliver_wake(text)

    # -- withdrawal --------------------------------------------------------------
    async def cancel_all(self) -> None:
        """Withdraw every open proposal (Jarvis mode going off): the cards close."""
        lives = list(self._live.values())
        for live in lives:
            live.cancel.set()
        tasks = [live.task for live in lives if live.task is not None]
        if tasks:
            with contextlib.suppress(Exception):
                await asyncio.wait(tasks, timeout=5)

    def list(self, state: str | None = None, limit: int = 100) -> list[JarvisProposal]:
        rows = self.book.all()
        if state is not None:
            rows = [r for r in rows if r.state == state]
        return rows[: max(1, int(limit))]


def ledger_target(target: str) -> str:
    """A proposal target as the ledger and approval arguments keep it: a path becomes
    ``project:<id>`` (P2 review #9: no project path where Jarvis reads)."""
    text = str(target or "")
    if os.path.isabs(text):
        import hashlib

        return "project:" + hashlib.sha256(
            text.encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return text


def _by(decision: Any, caller: Any) -> str:
    """Who settled it, for the record: the person's surface, or the answering surface."""
    label = getattr(caller, "label", None) if caller is not None else None
    if label:
        return str(label)
    by = str(getattr(decision, "by", "") or "")
    if by.startswith("gateway:"):
        return by.split(":")[1] or "messenger"
    return by or "unknown"


def person_pressed(service: Any, decision: Any) -> bool:
    """The card's answer came from the person: a person's own connection (the
    app, the TUI, a web login), or the messenger chat's bound person.  A browser
    host, a connector, another member of a chat and in-process callers are not."""
    audit = getattr(decision, "audit", None) or {}
    kind = audit.get("connection")
    if kind in ("person", "remote_login"):
        return True
    by = str(getattr(decision, "by", "") or "")
    if kind != "messenger" or not by.startswith("gateway:"):
        return False
    _gateway, platform, user = (by.split(":", 2) + ["", ""])[:3]
    router = getattr(service.core, "gateway", None)
    bindings = getattr(router, "_bindings", None) or {}
    return bool(user) and any(
        getattr(b, "platform", None) == platform and str(getattr(b, "user_id", "") or "") == user
        and getattr(b, "state", None) == "active"
        for b in bindings.values())


def desk_of(service: Any) -> ProposalDesk:
    """The service's :class:`ProposalDesk`, made on first use."""
    desk = getattr(service, "proposals", None)
    if not isinstance(desk, ProposalDesk):
        desk = ProposalDesk(service)
        service.proposals = desk
    return desk


__all__ = [
    "ACTION_LABELS",
    "DECLINE_COOLDOWN",
    "DEFAULT_ACTIONS",
    "KINDS",
    "KIND_GAP",
    "MAX_OPEN",
    "NOTE_MAX",
    "PROPOSAL_TTL",
    "TOOL",
    "Draft",
    "ProposalBook",
    "ProposalDesk",
    "ProposalKindSpec",
    "ProposalRefused",
    "Rendered",
    "Settled",
    "card",
    "clip_note",
    "desk_of",
    "pick_locale",
    "register",
]
