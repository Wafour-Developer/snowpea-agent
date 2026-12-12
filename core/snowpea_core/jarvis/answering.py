"""Answering project agents' questions and approvals (M90 §18.5-18.8, WP19).

What routes where stays the delegation engine's (§18.1).  On top of it a
request is answered in one of three ways:

1. **Jarvis may decide it under today's rules** (``question_answer`` /
   ``approval_decide`` as before).
2. **The person already decided it — a precedent.**  Jarvis cites a decision
   record (:mod:`snowpea_core.jarvis.decisions`) with ``precedentId``; the
   server checks the record and the match.  An approval the engine would give
   the person only because the delegation is ``staged`` (``risky:staged``) is
   routed to Jarvis when a live record matches it (route reason
   ``precedent:<id>``), and then only a citing answer is accepted.
3. **Otherwise the person, with Jarvis's help**: ``request_escalate`` puts
   Jarvis's summary and recommendation beside the agent's unchanged request;
   the person's answer goes straight to the agent and may be remembered
   (``remember`` on ``approval.respond`` / ``question.respond``).

**The never-list** is held here, in routing and in every re-check — never in
the prompt: guarded and never-delegable verdicts and person-only requests stay
the engine's (a precedent is not a grant); browser sessions, task workers,
Jarvis's own sessions, paused, switched-off and hidden ones and a spent budget
too; the person's ``jarvis.loop.alwaysAsk`` patterns; and the loop breakers
(§18.8): at most ``maxActionsPerSessionHour`` Jarvis actions per session per
hour, the same question again within 30 minutes of Jarvis answering it, and
any question raised in Jarvis's own status turn.

**Corrections** (§18.7): ``jarvis.decision.correct`` sends the person's words to
the agent, writes a ledger ``correction`` line, tells Jarvis, leaves it a memory
note, and revokes, narrows or keeps the cited record (two corrections disable
it).  The next time the same question comes, the wake line carries the
correction.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from snowpea_core.jarvis import decisions as dec
from snowpea_core.jarvis import proposals
from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.jarvis.decisions import DecisionError, DecisionStore, NotAPerson
from snowpea_core.jarvis.delegation import _GUARDED_QUESTION, Caller, DecisionRefused, RouteResult
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.server.protocol import (
    JarvisAnswerStats,
    JarvisDecisionRecord,
    JarvisDecisionStats,
    JarvisPrecedentMatch,
    JarvisRecommendation,
    JarvisRemember,
    QuestionAnswerItem,
)

log =logging.getLogger("snowpea.jarvis.answering")

#: §18.8: the same question again within this long after Jarvis answered it -> the person.
REPEAT_WINDOW_SEC = 30 * 60
#: §18.8: the window of ``maxActionsPerSessionHour``.
ACTION_WINDOW_SEC = 60 * 60
#: Lengths of Jarvis's words on an escalated card.
SUMMARY_MAX = 600
RECOMMENDATION_MAX = 300
WHY_MAX = 300
#: A quote shorter than this proves nothing about what the person decided.
QUOTE_MIN = 8
#: Accuracy window (§18.7).
STATS_DAYS = 30
#: Correction text kept in the ledger and the agent's message.
CORRECTION_MAX = 2000


# ---------------------------------------------------------------------------
# the store and its events
# ---------------------------------------------------------------------------


def decisions_of(service: Any) -> DecisionStore:
    """The service's decision records, made (and put under the tamper guard) on first use."""
    store = getattr(service, "decisions", None)
    if isinstance(store, DecisionStore):
        if store.require_guard and not store.guarded:
            _start_guard(service, store)
        return store
    store = DecisionStore(service.core.paths.home, now=service.clock.now)
    service.decisions = store
    # P4 review: records and orders widen what runs unasked, so they are used only
    # while the tamper guard holds the store (fail closed, retried below).
    store.require_guard = True
    store.session_project = lambda session_id: _session_project(service, session_id)
    _start_guard(service, store)

    def changed(operation: str, record_id: str, by: str) -> None:
        _soon(service, service.core.hub.notify(
            "jarvis.decisions.changed", {"id": record_id, "operation": operation, "by": by}))

    def tampered(path: str, happened: str, note: dict[str, Any] | None = None) -> None:
        summary = ("Something outside snowpea changed Jarvis's decision records; snowpea did "
                   "not use the change and kept its own.")
        with contextlib.suppress(Exception):
            service.engine.ledger.record_decision(
                kind="escalate", decided_by="auto", summary=summary, decision="deny",
                reason=f"tamper:{happened}", importance="high")
        _soon(service, service.escalate(reason="error", summary=summary, importance="high",
                                         kind="tamper"))

    store.listeners.append(changed)
    store.tamper_listeners.append(tampered)
    return store


#: How often a store whose guard did not start tries again (seconds).
GUARD_RETRY_SEC = 60.0


def _start_guard(service: Any, store: DecisionStore) -> None:
    """Put ``store`` under its tamper guard; on failure the records and orders stay off
    (:meth:`DecisionStore.unavailable`), the person is told once, and a later use
    tries again after :data:`GUARD_RETRY_SEC`."""
    import time

    if time.monotonic() < store.guard_retry_at:
        return
    try:
        store.guard()
    except Exception as exc:  # noqa: BLE001 - any failure leaves the records off
        first = store.guard_error is None
        store.guard_error = f"{type(exc).__name__}: {exc}"[:200]
        store.guard_retry_at = time.monotonic() + GUARD_RETRY_SEC
        log.error("the decision records' tamper guard could not start; records and "
                  "standing orders are off until it does", exc_info=True)
        if first:
            summary = ("Jarvis's decision records and standing orders are off: their tamper "
                       "guard could not start. Nothing is answered or run from them until it "
                       "does; check the log.")
            with contextlib.suppress(Exception):
                service.engine.ledger.record_decision(
                    kind="escalate", decided_by="auto", summary=summary, decision="deny",
                    reason="guard:unavailable", importance="high")
            _soon(service, service.escalate(reason="error", summary=summary,
                                             importance="high", kind="tamper"))
        return
    if store.guard_error is not None:
        log.warning("the decision records' tamper guard started; records are on again")
    store.guard_error = None
    store.guard_retry_at = 0.0


def _session_project(service: Any, session_id: str) -> str | None:
    """The canonical project of a session the daemon knows, or ``None``."""
    from snowpea_core.session.workspaces import canonical

    session = service.core.sessions.get(str(session_id or ""))
    workdir = getattr(session, "workdir", None) if session is not None else None
    return canonical(workdir) if workdir else None


def _soon(service: Any, coro: Any) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return
    soon = getattr(service, "_soon", None)
    if callable(soon):
        soon(coro)
    else:
        asyncio.ensure_future(coro)


def _loop_settings(service: Any) -> Any:
    return service.core.settings.jarvis.loop


# ---------------------------------------------------------------------------
# loop breakers (§18.8)
# ---------------------------------------------------------------------------


@dataclass
class Breakers:
    """Jarvis's actions per session, and the questions it answered lately."""

    actions: dict[str, deque[float]] = field(default_factory=dict)
    answered: dict[tuple[str, str], float] = field(default_factory=dict)
    told: dict[str, float] = field(default_factory=dict)
    #: Requests Jarvis escalated: request id -> (kind, session id).
    escalated: dict[str, tuple[str, str]] = field(default_factory=dict)


def breakers_of(service: Any) -> Breakers:
    found = getattr(service, "answer_breakers", None)
    if not isinstance(found, Breakers):
        found = Breakers()
        service.answer_breakers = found
    return found


def _mono(service: Any) -> float:
    clock = getattr(service, "clock", None)
    if clock is None:
        import time

        return time.monotonic()
    return float(clock.monotonic())


def actions_this_hour(service: Any, session_id: str) -> int:
    queue = breakers_of(service).actions.get(session_id)
    if not queue:
        return 0
    edge = _mono(service) - ACTION_WINDOW_SEC
    while queue and queue[0] <= edge:
        queue.popleft()
    return len(queue)


def over_cap(service: Any, session_id: str | None) -> bool:
    if not session_id:
        return False
    cap = int(getattr(_loop_settings(service), "maxActionsPerSessionHour", 10))
    return actions_this_hour(service, session_id) >= cap


def note_action(service: Any, session_id: str | None) -> None:
    """One Jarvis answer, prompt or ask in ``session_id`` (WP18's ``session_ask`` calls
    this too).  Crossing the cap tells the person once per hour."""
    if not session_id:
        return
    breakers = breakers_of(service)
    breakers.actions.setdefault(session_id, deque()).append(_mono(service))
    if over_cap(service, session_id):
        last = breakers.told.get(session_id)
        if last is None or _mono(service) - last >= ACTION_WINDOW_SEC:
            breakers.told[session_id] = _mono(service)
            cap = int(getattr(_loop_settings(service), "maxActionsPerSessionHour", 10))
            _soon(service, service.escalate(
                reason="jarvis", importance="normal", session_id=session_id,
                summary=(f"Jarvis acted {cap} times in one session this hour; everything "
                         "there is yours for the rest of the hour.")[:120]))


def breaker_refusal(service: Any, session_id: str | None) -> str | None:
    """Why Jarvis may not act in ``session_id`` now (the hourly cap), or ``None``."""
    if over_cap(service, session_id):
        return ("Jarvis reached jarvis.loop.maxActionsPerSessionHour in this session; it is "
                "the person's for the rest of the hour")
    return None


def repeated(service: Any, session_id: str | None, fp: str | None) -> bool:
    if not session_id or not fp:
        return False
    at = breakers_of(service).answered.get((session_id, fp))
    return at is not None and _mono(service) - at < REPEAT_WINDOW_SEC


def note_answered(service: Any, session_id: str | None, fp: str | None) -> None:
    if not session_id or not fp:
        return
    answered = breakers_of(service).answered
    answered[(session_id, fp)] = _mono(service)
    while len(answered) > 4096:
        answered.pop(next(iter(answered)))


# ---------------------------------------------------------------------------
# the never-list beyond the engine's own routing
# ---------------------------------------------------------------------------


def question_fp(request: Any) -> str:
    return dec.question_fingerprint(_questions(request))


def _questions(request: Any) -> list[Any]:
    if isinstance(request, dict):
        return list(request.get("questions") or [])
    return list(getattr(request, "questions", None) or [])


def approval_text(request: Any) -> str:
    """What the person's ``alwaysAsk`` patterns see of an approval: tool, command, path, args."""
    import json

    get = request.get if isinstance(request, dict) else (lambda k: getattr(request, k, None))
    tool = str(get("tool") or "")
    args = get("args") or {}
    command, path = dec.approval_subject(tool, args)
    rest = json.dumps(args, ensure_ascii=False, default=str) if isinstance(args, dict) else ""
    return "\n".join(part for part in (tool, command or "", path or "", rest) if part)


def always_ask(service: Any, text: str) -> str | None:
    patterns = list(getattr(_loop_settings(service), "alwaysAsk", None) or [])
    return dec.always_ask_hit(patterns, text)


_GUARDED_RECORD = ("a question about deploying, deleting, secrets or sending is always the "
                   "person's; a decision record cannot cover it")


def precedent_refusal(service: Any, kind: str, match: JarvisPrecedentMatch, *,
                      text: str | None = None) -> str | None:
    """Why a durable precedent of ``kind`` matching ``match`` may not exist or be used,
    or ``None``.  One check for proposal creation, "Remember", confirmation and
    application (P4 review): the person's ``alwaysAsk`` patterns and, for a question,
    the guarded classes.  ``text`` is the live request's own text when there is one."""
    if kind == "approval":
        subject = match.command or match.commandPrefix
        probe = approval_text({"tool": match.tool or "",
                               "args": {"command": subject} if subject else
                               {"path": match.path or ""}})
    else:
        probe = "\n".join([*(match.questions or []),
                           *(label for labels in (match.options or []) for label in labels)])
    for candidate in (text, probe):
        if not candidate:
            continue
        hit = always_ask(service, candidate)
        if hit is not None:
            return (f"alwaysAsk: the person always answers requests matching {hit!r}; such a "
                    "request is never remembered or answered for Jarvis")
    if kind == "question" and any(_GUARDED_QUESTION.search(c) for c in (text, probe) if c):
        return _GUARDED_RECORD
    return None


def status_turn(session: Any) -> bool:
    """The session is running one of Jarvis's own status turns (§18.4, origin ``jarvis``
    with tools off): nothing raised in it is Jarvis's to answer."""
    # WP18: ``agent.loop.start_turn(no_tools=True)`` marks the turn; any turn with
    # tools off counts (stricter than checking the ``jarvis`` origin as well).
    from snowpea_core.tools.registry import tools_off

    return bool(tools_off(session))


def precedent_excluded(service: Any, session: Any) -> str | None:
    """Sessions no precedent ever answers for (§18.5 never-list): browser sessions
    (Q8: their asks stay the person's whatever was delegated or decided before) and
    Jarvis's own.  Delegation still routes a shared browser session as before."""
    if session is None:
        return None
    if service.browser_host(session) or service.jarvis_browser_session(session):
        return "a browser session's asks are never answered from a precedent"
    if service.in_jarvis_family(session):
        return "Jarvis's own requests are never answered from a precedent"
    return None


def question_block(service: Any, request: Any, session: Any) -> str | None:
    """Why a question the engine gives Jarvis is still the person's, or ``None``."""
    from snowpea_core.jarvis.service import question_text

    session_id = (request.get("sessionId") if isinstance(request, dict)
                  else getattr(request, "sessionId", None))
    text, _secret = question_text(request)
    hit = always_ask(service, text)
    if hit is not None:
        return f"alwaysAsk: the person always answers requests matching {hit!r}"
    if status_turn(session):
        return "it was raised in Jarvis's own status turn"
    if over_cap(service, session_id):
        return "loop-breaker: Jarvis's hourly actions in this session are used up"
    if repeated(service, session_id, question_fp(request)):
        return "loop-breaker: the same question again within 30 minutes of Jarvis answering it"
    return None


def approval_block(service: Any, request: Any, session: Any) -> str | None:
    """Why an approval the engine gives Jarvis is still the person's, or ``None``."""
    get = request.get if isinstance(request, dict) else (lambda k: getattr(request, k, None))
    hit = always_ask(service, approval_text(request))
    if hit is not None:
        return f"alwaysAsk: the person always answers requests matching {hit!r}"
    if status_turn(session):
        return "it was raised in Jarvis's own status turn"
    if over_cap(service, get("sessionId")):
        return "loop-breaker: Jarvis's hourly actions in this session are used up"
    return None


# ---------------------------------------------------------------------------
# routing (called by the service)
# ---------------------------------------------------------------------------


def adjust_question_route(service: Any, request: Any, session: Any, route: str | None
                          ) -> str | None:
    """``route`` with the never-list applied: Jarvis's turns into the person's."""
    if route == "jarvis" and question_block(service, request, session) is not None:
        return "person"
    return route


def adjust_approval_route(service: Any, request: Any, session: Any, classify: Any,
                          project: str | None, result: RouteResult) -> RouteResult:
    """The engine's route, then: the never-list for Jarvis's (and alwaysAsk for the
    engine's own allow), and a matching precedent for a ``risky:staged`` one."""
    if result.route in ("jarvis", "auto"):
        hit = always_ask(service, approval_text(request))
        if hit is not None:
            return RouteResult("person", result.verdict, result.level, result.grant_id,
                               "alwaysAsk")
        if result.route == "jarvis":
            block = approval_block(service, request, session)
            if block is not None:
                return RouteResult("person", result.verdict, result.level, result.grant_id,
                                   "loop-breaker" if block.startswith("loop") else "never-list")
        return result
    if result.route != "person" or result.reason != "risky:staged":
        return result
    if not bool(getattr(_loop_settings(service), "precedents", True)):
        return result
    if (approval_block(service, request, session) is not None
            or precedent_excluded(service, session) is not None):
        return result
    record = find_approval_precedent(service, request, classify, project,
                                     classification=result.verdict.classification)
    if record is None:
        return result
    return RouteResult("jarvis", result.verdict, result.level, result.grant_id,
                       f"precedent:{record.id}")


def find_approval_precedent(service: Any, request: Any, classify: Any, project: str | None,
                            *, classification: str, decision: str | None = None
                            ) -> JarvisDecisionRecord | None:
    get = request.get if isinstance(request, dict) else (lambda k: getattr(request, k, None))
    store = decisions_of(service)
    for record in store.live("approval", session_id=get("sessionId"), project=project):
        wanted = decision or record.match.decision or ""
        if dec.approval_matches(record.match, tool=str(get("tool") or ""),
                                classification=classification, decision=wanted,
                                args=get("args") or {}, workdir=project, project=project):
            return record
    return None


def find_question_precedent(service: Any, request: Any, project: str | None
                            ) -> JarvisDecisionRecord | None:
    get = request.get if isinstance(request, dict) else (lambda k: getattr(request, k, None))
    store = decisions_of(service)
    for record in store.live("question", session_id=get("sessionId"), project=project):
        if dec.question_matches(record.match, _questions(request)):
            return record
    return None


# ---------------------------------------------------------------------------
# re-checking Jarvis's answers (called by its tools)
# ---------------------------------------------------------------------------


def _record_for(service: Any, precedent_id: str, kind: str, *, session_id: str | None,
                project: str | None) -> JarvisDecisionRecord:
    if not bool(getattr(_loop_settings(service), "precedents", True)):
        raise DecisionRefused("precedent answers are off (jarvis.loop.precedents)")
    store = decisions_of(service)
    off = store.unavailable()
    if off is not None:
        raise DecisionRefused(off)
    record = store.get(precedent_id)
    if record is None or record.kind != kind:
        raise DecisionRefused(f"no {kind} decision record {precedent_id}")
    if record.state != "active":
        raise DecisionRefused(f"decision record {precedent_id} is {record.state}")
    if record.expired:
        raise DecisionRefused(f"decision record {precedent_id} has expired")
    if not dec.scope_covers(record.scope, record.target, session_id=session_id,
                            project=project):
        raise DecisionRefused(f"decision record {precedent_id} does not cover this session")
    refusal = precedent_refusal(service, kind, record.match)
    if refusal is not None:
        raise DecisionRefused(refusal)
    return record


def check_question_answer(service: Any, request: Any, session: Any, project: str | None,
                          answers: list[dict[str, Any]], precedent_id: str | None
                          ) -> JarvisDecisionRecord | None:
    """Raise :class:`DecisionRefused` unless Jarvis may give ``answers`` now."""
    block = question_block(service, request, session)
    if block is not None:
        raise DecisionRefused(block)
    session_id = getattr(request, "sessionId", None)
    if precedent_id:
        excluded = precedent_excluded(service, session)
        if excluded is not None:
            raise DecisionRefused(excluded)
        record = _record_for(service, precedent_id, "question", session_id=session_id,
                             project=project)
        if not dec.question_matches(record.match, _questions(request)):
            raise DecisionRefused(f"decision record {precedent_id} is about another question")
        if not dec.answer_equals(record.match, answers):
            raise DecisionRefused(
                f"your answer is not the one the person recorded in {precedent_id}")
        return record
    earlier = find_question_precedent(service, request, project)
    if earlier is not None and not dec.answer_equals(earlier.match, answers):
        raise DecisionRefused(
            f"the person already decided this ({earlier.id}: {earlier.statement[:120]!r}); "
            "answer as recorded and cite it, or hand it to them with request_escalate")
    return None


def check_approval_answer(
    service: Any, request: Any, session: Any, classify: Any, project: str | None,
    decision: str, precedent_id: str | None,
) -> tuple[RouteResult | None, JarvisDecisionRecord | None]:
    """The never-list and the precedent rules for one ``approval_decide``.

    Returns ``(route, record)`` for a citing answer (the engine's own re-check is
    replaced by the precedent's), ``(None, None)`` when the engine's normal
    re-check applies.  Raises :class:`DecisionRefused`.
    """
    request_id = getattr(request, "requestId", None)
    engine = service.engine
    earlier = engine.routed(request_id) if request_id else None
    block = approval_block(service, request, session)
    if block is not None:
        raise DecisionRefused(block)
    hit = always_ask(service, approval_text(request))
    if hit is not None:
        raise DecisionRefused(f"alwaysAsk: the person always answers requests matching {hit!r}")
    if not precedent_id:
        if earlier is not None and earlier.reason.startswith("precedent:"):
            raise DecisionRefused(
                "this request is Jarvis's only through the person's decision record "
                f"{earlier.reason.split(':', 1)[1]}; cite it with precedentId", earlier)
        return None, None
    if earlier is None or earlier.route != "jarvis":
        raise DecisionRefused("this request was not routed to Jarvis", earlier)
    excluded = precedent_excluded(service, session)
    if excluded is not None:
        raise DecisionRefused(excluded)
    current = engine.current_route(
        classify, project=project, external=getattr(request, "external", None),
        exposed=service.projects.exposed(project), budget_exhausted=service.budget_exhausted())
    if not (current.route == "jarvis" or (current.route == "person"
                                          and current.reason == "risky:staged")):
        raise DecisionRefused(
            f"this request is now routed to {current.route} ({current.reason}); a decision "
            "record never covers that", current)
    if decision not in ("allow", "deny"):
        raise DecisionRefused(f"unknown decision {decision!r}")
    record = _record_for(service, precedent_id, "approval",
                         session_id=getattr(request, "sessionId", None), project=project)
    if not dec.approval_matches(record.match, tool=str(getattr(request, "tool", "") or ""),
                                classification=current.verdict.classification,
                                decision=decision, args=getattr(request, "args", None) or {},
                                workdir=project, project=project):
        raise DecisionRefused(
            f"decision record {precedent_id} does not match this request (tool, verdict, "
            "decision and command or path are checked)")
    return RouteResult("jarvis", current.verdict, current.level, current.grant_id,
                       f"precedent:{record.id}"), record


def after_answer(service: Any, session_id: str | None, *, fp: str | None = None,
                 record: JarvisDecisionRecord | None = None) -> None:
    """Jarvis answered in ``session_id``: count it, remember the question, use the record."""
    note_action(service, session_id)
    if fp:
        note_answered(service, session_id, fp)
    if record is not None:
        with contextlib.suppress(Exception):
            decisions_of(service).note_use(record.id)


# ---------------------------------------------------------------------------
# wake hints: the person's records and corrections, beside the request
# ---------------------------------------------------------------------------


def wake_hint(service: Any, kind: str, request: dict[str, Any], decision: Any,
              project: str | None) -> str:
    """A short note for the intake's wake line: the matching record, a past correction."""
    hints: list[str] = []
    try:
        if kind == "approval":
            reason = str(getattr(decision, "reason", "") or "")
            if reason.startswith("precedent:"):
                record = decisions_of(service).get(reason.split(":", 1)[1])
                if record is not None:
                    hints.append(f"[the person decided this before: {record.id} "
                                 f"({record.match.decision}); cite it with precedentId]")
            key = _approval_key(request)
        else:
            record = find_question_precedent(service, request, project)
            if record is not None:
                answer = "; ".join(
                    ", ".join(a.selected) + (f" {a.text}" if a.text else "")
                    for a in (record.match.answers or []))
                hints.append(f"[the person decided this before: {record.id}, answer "
                             f"{answer.strip()!r}; cite it with precedentId]")
            key = question_fp(request)
        correction = corrections_of(service).get(key)
        if correction:
            hints.append(f"[the person corrected an earlier answer here: {correction!r}]")
    except Exception:  # noqa: BLE001 - a hint never stops the wake
        log.debug("no wake hint", exc_info=True)
    return (" " + " ".join(hints)) if hints else ""


def _approval_key(request: Any) -> str:
    get = request.get if isinstance(request, dict) else (lambda k: getattr(request, k, None))
    command, path = dec.approval_subject(str(get("tool") or ""), get("args") or {})
    return "approval:" + str(get("tool") or "") + ":" + dec.normalise(command or path or "")


def corrections_of(service: Any) -> dict[str, str]:
    """Fingerprint (or approval key) -> the person's latest correction text, from the ledger."""
    found = getattr(service, "answer_corrections", None)
    if isinstance(found, dict):
        return found
    found = {}
    with contextlib.suppress(Exception):
        for line in service.engine.ledger.entries(("correction",)):
            key = str(line.get("key") or "")
            if key and key not in found:
                found[key] = str(line.get("text") or "")[:300]
            if len(found) >= 500:
                break
    service.answer_corrections = found
    return found


# ---------------------------------------------------------------------------
# request_escalate (§18.5, way 3)
# ---------------------------------------------------------------------------


def _clip(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


async def request_escalate(ctx: Any, args: dict[str, Any]) -> Any:
    from snowpea_core.jarvis import tools as jt

    service = jt._service(ctx)
    core = service.core
    request_id = jt._text(args, "requestId")
    summary = _clip(jt._text(args, "summary", limit=4000), SUMMARY_MAX)
    recommendation = _clip(jt._text(args, "recommendation", limit=2000), RECOMMENDATION_MAX)
    why = _clip(args.get("why") or "", WHY_MAX) or None
    kind = "approval"
    request = core.approvals.get(request_id)
    if request is None:
        request = core.questions.get(request_id)
        kind = "question"
    if request is None:
        raise jt.Refused(f"no pending request {request_id}")
    if getattr(request, "proposal", None) is not None or getattr(request, "tool", "") in (
            proposals.TOOL, "delegation_set"):
        raise jt.Refused("that is your own proposal; the person answers it on its card")
    target = await jt._target(service, request.sessionId, read=False)
    recommendation_model = JarvisRecommendation(
        summary=summary, recommendation=recommendation, why=why, at=service.now_iso())
    entry = service._entry(kind, request_id)
    if entry is None:
        raise jt.Refused("the request was already answered")
    entry.request = entry.request.model_copy(update={"jarvisRecommendation": recommendation_model})
    await service.change_route(kind, request_id, "person", "escalated", force=True,
                               extra={"jarvisRecommendation":
                                      recommendation_model.model_dump(mode="json")})
    breakers_of(service).escalated[request_id] = (kind, request.sessionId)
    title = target.title or target.session_id
    await service.escalate(
        reason="jarvis", importance="high", session_id=request.sessionId,
        project=target.project, title=target.title, request_kind=kind, request_id=request_id,
        summary=_clip(f"{title} needs you; Jarvis recommends: {recommendation}", 120))
    service.record_decision(
        kind="escalate", decided_by="jarvis", session_id=request.sessionId,
        project=target.project, request_id=request_id,
        summary=_clip(f"handed {kind} {request_id} to the person: {recommendation}", 160),
        importance="normal")
    note_action(service, request.sessionId)
    return jt._result(
        f"{kind} {request_id} is with the person, with your summary and recommendation. Their "
        "answer goes to the agent directly; you will be told the outcome.")


async def on_resolved(service: Any, method: str, params: dict[str, Any]) -> None:
    """An escalated request was answered: Jarvis hears the outcome (non-waking notice)."""
    request_id = str(params.get("requestId") or "")
    found = breakers_of(service).escalated.pop(request_id, None)
    if found is None or params.get("outcome") == "withdrawn":
        return
    kind, session_id = found
    intake = getattr(service, "intake", None)
    if intake is None:
        return
    from snowpea_core.jarvis.intake import WakeItem

    what = params.get("decision") or "answered"
    intake._queue_notice(WakeItem(
        f"the person answered the {kind} {request_id} you escalated ({what}, by "
        f"{params.get('by') or 'person'}); follow up on your agenda if needed",
        wakes=False, session_id=session_id))


# ---------------------------------------------------------------------------
# precedent_list (a read for Jarvis)
# ---------------------------------------------------------------------------


async def precedent_list(ctx: Any, args: dict[str, Any]) -> Any:
    from snowpea_core.jarvis import tools as jt

    service = jt._service(ctx)
    rows: list[str] = []
    for record in decisions_of(service).list(state="active"):
        if record.expired:
            continue
        if record.scope == "project" and not service.projects.exposed(record.target):
            continue
        if record.scope == "session":
            session = service.core.sessions.get(record.target or "")
            if session is not None and not service.sees(session):
                continue
        rows.append(_describe(record))
        if len(rows) >= 50:
            break
    if not rows:
        return jt._result("no decision records; only the person makes them")
    return jt._result("\n".join(rows))


def _describe(record: JarvisDecisionRecord) -> str:
    where = record.scope if record.scope == "global" else f"{record.scope}:{record.target}"
    match = record.match
    if record.kind == "approval":
        subject = (f"command {match.command!r}" if match.command else
                   f"commands starting {match.commandPrefix!r}" if match.commandPrefix else
                   f"path {match.path!r}")
        what = f"{match.decision} {match.tool} {subject}"
    else:
        what = "question " + " / ".join(match.questions or [])
    return (f"{record.id} · {where} · {what} · the person said: {record.statement!r} · "
            f"expires {record.expiresAt or 'never'}")


# ---------------------------------------------------------------------------
# the decision_record proposal (§18.6, "from now on, X")
# ---------------------------------------------------------------------------


def literal_slice(text: str, quote: str) -> str | None:
    """The part of ``text`` that ``quote`` is, character for character (case kept);
    only runs of whitespace may differ.  ``None`` when the quote is not in it."""
    wanted = str(quote or "").strip()
    if not wanted:
        return None
    at = text.find(wanted)
    if at >= 0:
        return text[at:at + len(wanted)]
    import re

    pattern = r"\s+".join(re.escape(word) for word in wanted.split())
    found = re.search(pattern, text)
    return found.group(0) if found else None


async def verify_person_message(ctx: Any, message_ref: str, quote: str) -> str:
    """The person's own words: the slice of message ``message_ref`` that ``quote`` is.

    The message must be a turn of the Jarvis session that the person started
    (origin ``human`` and a person's connection or the chat's bound person,
    with no notice folded in), and the quote must be a literal slice of its text
    (:func:`literal_slice`; P4 review: case and characters as the person typed
    them).  The returned slice, not the model's quote, is what a card shows and a
    record keeps.  Raises :class:`ProposalRefused`.
    """
    from snowpea_core.jarvis.proposal_tools import _PERSON_KINDS, person_request

    session = ctx.session
    ref = str(message_ref or "").strip()
    if not ref:
        raise ProposalRefused("messageRef is the id of the person's message (their turn)")
    normal_quote = dec.normalise(quote)
    if len(normal_quote) < QUOTE_MIN:
        raise ProposalRefused("quote the person's own sentence (at least 8 characters)")
    if "<untrusted" in quote.lower():
        raise ProposalRefused("the quote must be the person's words, not quoted material")
    text: str | None = None
    if ref == str(getattr(session, "current_turn", "") or ""):
        if person_request(ctx) != ref:
            raise ProposalRefused("this turn is not verifiably the person's own message")
        user_turn = getattr(session, "user_turn", None) or {}
        if user_turn.get("messageId") == ref:
            text = str(user_turn.get("text") or "")
    else:
        if (getattr(session, "turn_origins", None) or {}).get(ref) != "human":
            raise ProposalRefused(f"{ref} is not a message the person typed")
        if ref in (getattr(session, "noticed_turns", None) or ()):
            raise ProposalRefused(f"{ref} mixes the person's words with background notices")
        who = (getattr(session, "turn_callers", None) or {}).get(ref)
        person = getattr(who, "kind", None) in _PERSON_KINDS
        if not person and getattr(who, "kind", "none") in (None, "none"):
            bridge = getattr(getattr(ctx.core, "gateway", None), "jarvis", None)
            check = getattr(bridge, "person_turn", None)
            person = bool(callable(check) and check(ref))
        if not person:
            raise ProposalRefused(f"{ref} is not verifiably the person's own message")
        text = await _message_text(ctx.core, session.id, ref)
    if text is None:
        raise ProposalRefused(f"could not find the text of message {ref}")
    words = literal_slice(text, quote)
    if words is None or len(dec.normalise(words)) < QUOTE_MIN:
        raise ProposalRefused("the quote is not in that message; quote the person exactly")
    return words


async def _message_text(core: Any, session_id: str, turn_id: str) -> str | None:
    store = getattr(core, "store", None)
    if store is None:
        return None
    rows = await store.events_of_kinds(session_id, ["message.user"], 0)
    for row in reversed(rows):
        if row.get("turnId") != turn_id:
            continue
        payload = row.get("payload") or {}
        origin = (payload.get("origin") or {}).get("kind")
        if origin != "human" or payload.get("steered"):
            return None
        return str(payload.get("text") or "")
    return None


def _scope_target(service: Any, args: dict[str, Any]) -> tuple[str, str | None]:
    scope = str(args.get("scope") or "project")
    if scope not in dec.SCOPES:
        raise ProposalRefused("scope is session, project or global")
    if scope == "global":
        return scope, None
    if scope == "session":
        session_id = str(args.get("sessionId") or "").strip()
        session = service.core.sessions.get(session_id)
        if session is None or not service.sees(session) or service.in_jarvis_family(session):
            raise ProposalRefused(f"no session {session_id!r} that Jarvis supervises")
        from snowpea_core.session.workspaces import canonical

        if not service.projects.exposed(canonical(session.workdir)):
            raise ProposalRefused(f"no session {session_id!r} that Jarvis supervises")
        return scope, session_id
    name = str(args.get("project") or "").strip()
    root = service.projects.resolve(name) if name else None
    if not root or not service.projects.exposed(root):
        raise ProposalRefused(f"no exposed project {name!r}; use a name from project_list")
    return scope, str(root)


def _prepare_record(service: Any, args: dict[str, Any]) -> Draft:
    """Arguments the tool built after verifying the person's message (never Jarvis's raw)."""
    kind = str(args.get("kind") or "")
    scope, target = _scope_target(service, args)
    statement = str(args.get("statement") or "")
    if kind == "question":
        q = args.get("question") or {}
        if not isinstance(q, dict) or not str(q.get("question") or "").strip():
            raise ProposalRefused("question needs {question, options?, answer, similar?}")
        items = [{"question": str(q.get("question")),
                  "options": [{"label": str(o)} for o in (q.get("options") or [])][:20]}]
        from snowpea_core.jarvis.service import question_text

        text, _secret = question_text({"questions": items})
        if _GUARDED_QUESTION.search(text):
            raise ProposalRefused(_GUARDED_RECORD)
        answer = q.get("answer") or {}
        if not isinstance(answer, dict):
            raise ProposalRefused("answer is {selected?: [labels], text?}")
        selected = [str(s) for s in (answer.get("selected") or [])][:20]
        labels = {dec.normalise(o["label"]) for o in items[0]["options"]}
        if selected and not all(dec.normalise(s) in labels for s in selected):
            raise ProposalRefused("selected must be among the options")
        reply = str(answer.get("text") or "")[:2000]
        if not selected and not reply.strip():
            raise ProposalRefused("the record needs the answer to give")
        texts, options = dec.question_shape(items)
        match = JarvisPrecedentMatch(
            fingerprint=dec.question_fingerprint(items), questions=texts, options=options,
            optionsDigest=dec.options_digest(items),
            answers=[QuestionAnswerItem(selected=selected, text=reply or None)],
            similar=bool(q.get("similar", False)))
        subject = match.fingerprint or ""
    elif kind == "approval":
        a = args.get("approval") or {}
        if not isinstance(a, dict) or not str(a.get("tool") or "").strip():
            raise ProposalRefused("approval needs {tool, command | commandPrefix | path, decision}")
        tool = str(a.get("tool")).strip()
        decision = str(a.get("decision") or "")
        if decision not in ("allow", "deny"):
            raise ProposalRefused("decision is allow or deny")
        command = str(a.get("command") or "").strip() or None
        prefix = str(a.get("commandPrefix") or "").strip() or None
        path = str(a.get("path") or "").strip() or None
        if sum(x is not None for x in (command, prefix, path)) != 1:
            raise ProposalRefused("name exactly one of command, commandPrefix or path")
        project = target if scope == "project" else None
        if scope == "session":
            from snowpea_core.session.workspaces import canonical

            session = service.core.sessions.get(target or "")
            project = canonical(session.workdir) if session is not None else None
        if path is not None:
            if not project:
                raise ProposalRefused("a path record needs a session or project scope")
            path = dec.resolve_path(path, project)
            if path is None or not dec._inside(path, project):
                raise ProposalRefused("the path must be inside the project")
        if prefix is not None and dec._SHELL_META.search(prefix):
            raise ProposalRefused("a command prefix is plain words only")
        probe = command or prefix
        args_probe = {"command": probe} if probe else {"path": path}
        verdict = _classify(service, tool, args_probe, project)
        if verdict.classification != "risky":
            raise ProposalRefused(
                f"the engine judges that {verdict.classification}"
                + (f" ({', '.join(verdict.guarded)})" if verdict.guarded else "")
                + "; a decision record covers only 'risky' requests (guarded classes need a "
                "delegation grant, and never-delegable ones are always the person's)")
        match = JarvisPrecedentMatch(tool=tool, classification="risky", decision=decision,
                                     command=command, commandPrefix=prefix, path=path)
        subject = f"{tool}:{command or prefix or path}"
    else:
        raise ProposalRefused("kind is question or approval")
    refusal = precedent_refusal(service, kind, match)
    if refusal is not None:
        raise ProposalRefused(refusal)
    never = bool(args.get("never"))
    days = args.get("expiresDays")
    if never and days:
        raise ProposalRefused("give never or expiresDays, not both")
    if days is not None and not never:
        try:
            days = int(days)
        except (TypeError, ValueError) as exc:
            raise ProposalRefused("expiresDays is a whole number of days (1-180)") from exc
        if not 1 <= days <= 180:
            raise ProposalRefused("expiresDays is 1-180")
    change = {
        "kind": kind, "scope": scope, "target": target, "statement": statement,
        "messageRef": str(args.get("messageRef") or ""),
        "match": match.model_dump(mode="json", exclude_none=True),
        "expiresDays": None if never else (days or 30), "never": never,
    }
    import hashlib

    digest = hashlib.sha256(f"{kind}|{scope}|{target}|{subject}".encode()).hexdigest()[:16]
    return Draft(target=f"decision:{digest}", change=change, local_only=scope == "global")


def _classify(service: Any, tool: str, args: dict[str, Any], project: str | None) -> Any:
    from snowpea_core.jarvis.classify import ClassifyRequest, classify

    return classify(ClassifyRequest(tool=tool, args=args, tags=("exec",) if tool == "shell"
                                    else (), workdir=project, home=str(service.core.paths.home)))


def _render_record(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    match = JarvisPrecedentMatch.model_validate(change.get("match") or {})
    scope = str(change.get("scope") or "")
    target = change.get("target")
    statement = str(change.get("statement") or "")
    if change.get("kind") == "approval":
        subject = (f"`{match.command}`" if match.command else
                   f"`{match.commandPrefix} …`" if match.commandPrefix else f"{match.path}")
        what = (f"{match.tool} {subject}: {'허용' if match.decision == 'allow' else '거부'}"
                if ko else
                f"{match.tool} {subject}: {'allow' if match.decision == 'allow' else 'deny'}")
    else:
        answer = "; ".join(", ".join(a.selected) + (f" {a.text}" if a.text else "")
                           for a in (match.answers or []))
        question = " / ".join(match.questions or [])
        what = (f"질문 \"{question}\" → \"{answer.strip()}\"" if ko
                else f"question \"{question}\" → \"{answer.strip()}\"")
        if match.similar:
            what += " (비슷한 표현 포함)" if ko else " (re-worded ones too)"
    where = {"global": "모든 프로젝트" if ko else "every project",
             "project": (f"프로젝트 {target}" if ko else f"project {target}"),
             "session": (f"세션 {target}" if ko else f"session {target}")}.get(scope, scope)
    expiry = (("만료 없음" if ko else "never expires") if change.get("never") else
              (f"{change.get('expiresDays')}일 후 만료" if ko
               else f"expires in {change.get('expiresDays')} days"))
    if ko:
        return Rendered(
            title="이 결정을 기억해 둘까요? (자비스가 같은 요청에 이대로 답합니다)",
            lines=[f"당신의 말: \"{statement}\"", f"적용 범위: {where}", f"해당 요청: {what}",
                   expiry, "자비스는 이 기록을 인용만 할 수 있고 바꾸거나 넓힐 수 없습니다."])
    return Rendered(
        title="Remember this decision? (Jarvis answers the same request this way)",
        lines=[f"Your words: \"{statement}\"", f"Applies to: {where}", f"Matches: {what}",
               expiry.capitalize(), "Jarvis can only cite it; it cannot change or widen it."])


async def _apply_record(service: Any, change: dict[str, Any], _choices: list[int] | None,
                        _action: str | None, caller: Any) -> str:
    store = decisions_of(service)
    now = store.now()
    never = bool(change.get("never"))
    expires = None if never else iso(now + timedelta(days=int(change.get("expiresDays") or 30)))
    proposal_id = None
    with contextlib.suppress(Exception):
        desk = proposals.desk_of(service)
        for record in desk.book.open():
            if record.kind == "decision_record":
                live = desk.live_change(record.id)
                if live == change:
                    proposal_id = record.id
                    break
    match = JarvisPrecedentMatch.model_validate(change.get("match") or {})
    refusal = precedent_refusal(service, str(change.get("kind") or ""), match)
    if refusal is not None:
        raise RuntimeError(refusal)
    try:
        made = store.create(
            kind=str(change["kind"]), scope=str(change["scope"]), target=change.get("target"),
            statement=str(change.get("statement") or ""),
            source={"type": "proposal", "proposalId": proposal_id,
                    "messageRef": change.get("messageRef")},
            match=match, expires_at=expires, never=never, caller=caller,
            settings=service.core.settings)
    except (DecisionError, NotAPerson) as exc:
        raise RuntimeError(str(exc)) from exc
    return f"decision record {made.id} made"


RECORD_KIND = proposals.register(ProposalKindSpec(
    name="decision_record",
    prepare=_prepare_record,
    render=_render_record,
    apply=_apply_record,
))


async def decision_record_propose(ctx: Any, args: dict[str, Any]) -> Any:
    from snowpea_core.jarvis import tools as jt
    from snowpea_core.jarvis.proposal_tools import person_request
    from snowpea_core.util import i18n

    service = jt._service(ctx)
    quote = str(args.get("quote") or "")
    message_ref = str(args.get("messageRef") or "")
    try:
        words = await verify_person_message(ctx, message_ref, quote)
    except ProposalRefused as exc:
        raise jt.Refused(str(exc)) from exc
    built: dict[str, Any] = {
        "kind": args.get("kind"), "scope": args.get("scope"), "sessionId": args.get("sessionId"),
        "project": args.get("project"), "statement": " ".join(words.split()),
        "messageRef": message_ref, "expiresDays": args.get("expiresDays"),
        "never": bool(args.get("never")),
    }
    if args.get("kind") == "question":
        built["question"] = args.get("question")
    elif args.get("kind") == "approval":
        built["approval"] = args.get("approval")
    desk = proposals.desk_of(service)
    try:
        record = await desk.propose(ctx.session, "decision_record", built, note=args.get("note"),
                                    person_turn=person_request(ctx),
                                    locale=i18n.current_locale())
    except ProposalRefused as exc:
        raise jt.Refused(str(exc)) from exc
    return jt._result(
        f"proposal {record.id} is waiting for the person: \"{record.title}\". A decision record "
        "exists only after they confirm it; you may then cite it with precedentId.",
        proposalId=record.id, state=record.state)


# ---------------------------------------------------------------------------
# "remember" on a person's answer (§18.5)
# ---------------------------------------------------------------------------


@dataclass
class RememberPlan:
    """What a remembered answer will store, checked before the answer is sent."""

    kind: str
    scope: str
    target: str | None
    match: JarvisPrecedentMatch
    request_id: str
    project: str | None
    caller: Caller
    expires_at: str | None
    never: bool
    statement: str = ""


def _person_only(core: Any, conn: Any, message: str, reason: str) -> Exception:
    from snowpea_core.server import errors
    from snowpea_core.server.errors import RpcError

    return RpcError(errors.JARVIS_PERSON_ONLY, message, {"reason": reason})


def _invalid(message: str) -> Exception:
    from snowpea_core.server import errors
    from snowpea_core.server.errors import RpcError

    return RpcError(errors.INVALID_PARAMS, message)


class _NotRememberable(Exception):
    """Why this request's answer may never become a decision record.

    ``code`` is what ``rememberRefused.code`` says: ``jarvis_off`` (Jarvis mode is
    not running), ``not_shared`` (Jarvis does not see the session) or
    ``invalid_params`` (the request itself may never be remembered)."""

    def __init__(self, message: str, code: str = "invalid_params") -> None:
        super().__init__(message)
        self.code = code


#: ``rememberRefused.code`` values beyond the RPC error codes (owner rule, 0.2.113).
REMEMBER_JARVIS_OFF = "jarvis_off"
REMEMBER_NOT_SHARED = "not_shared"


def _remember_subject(core: Any, kind: str, request: Any, session: Any = None, *,
                      service: Any = None) -> tuple[JarvisPrecedentMatch, str | None]:
    """What a remembered answer to ``request`` would match, and its project; raise
    :class:`_NotRememberable` when no answer to it may be remembered.  The one
    eligibility check behind ``remember`` and ``rememberable`` (hotfix 0.2.113)."""
    from snowpea_core.jarvis.service import question_text, service_of
    from snowpea_core.session.workspaces import canonical

    if service is None:
        service = service_of(core)
    # Owner rule (0.2.113): a record is only worth keeping when Jarvis could use it —
    # Jarvis mode runs and sees this session (its switch is on, or a person's grant
    # turned it on). Otherwise no surface asks "remember this?" at all.
    if not getattr(service, "running", False):
        raise _NotRememberable("Jarvis mode is off, so nothing would use the answer",
                               REMEMBER_JARVIS_OFF)
    if getattr(request, "personOnly", None):
        raise _NotRememberable("a person-only request is never remembered for Jarvis")
    if session is None:
        session = core.sessions.get(request.sessionId)
    if session is not None and (service.browser_host(session)
                                or service.jarvis_browser_session(session)
                                or service.in_jarvis_family(session)):
        raise _NotRememberable(
            "a browser session's or Jarvis's own requests are never remembered")
    external = getattr(request, "external", None)
    shared = (service.sees(session, external=external) if session is not None
              else service.sees_ids(request.sessionId, external))
    if not shared:
        raise _NotRememberable("this session is not shared with Jarvis, so nothing would "
                               "use the answer", REMEMBER_NOT_SHARED)
    project = canonical(session.workdir) if session is not None else None
    if kind == "approval":
        classified = (service.classified(request.requestId)
                      or service.classify_request(request, session))
        classify, project = classified
        verdict = service.engine._verdict(classify)
        if verdict.classification != "risky":
            raise _NotRememberable(
                f"the engine judges this request {verdict.classification}; only a 'risky' one "
                "can be remembered (guarded classes need a delegation grant)")
        command, path = dec.approval_subject(request.tool, request.args)
        resolved = dec.resolve_path(path, project) if command is None else None
        if command is None and resolved is None:
            raise _NotRememberable("only a command or a path can be remembered")
        match = JarvisPrecedentMatch(tool=request.tool, classification="risky",
                                     command=command, path=resolved)
        live_text = approval_text(request)
    else:
        text, secret = question_text(request)
        if secret or _GUARDED_QUESTION.search(text):
            raise _NotRememberable(
                "a secret or guarded question is always the person's to answer")
        texts, options = dec.question_shape(request.questions)
        match = JarvisPrecedentMatch(fingerprint=dec.question_fingerprint(request.questions),
                                     optionsDigest=dec.options_digest(request.questions),
                                     questions=texts, options=options)
        live_text = text
    refusal = precedent_refusal(service, kind, match, text=live_text)
    if refusal is not None:
        raise _NotRememberable(refusal)
    return match, project


def remember_refusal(core: Any, kind: str, request: Any, session: Any = None, *,
                     service: Any = None) -> str | None:
    """Why no answer to ``request`` may be remembered, or ``None`` when one may.

    Sets ``ApprovalRequest.rememberable`` / ``QuestionRequest.rememberable`` when the
    request is made, so a client offers "Remember" only where the daemon would keep it.
    """
    try:
        _remember_subject(core, kind, request, session, service=service)
    except _NotRememberable as exc:
        return str(exc)
    return None


def rememberable(core: Any, kind: str, request: Any, session: Any = None, *,
                 service: Any = None) -> bool | None:
    """``rememberable`` for ``request`` now; ``None`` when it cannot be told."""
    try:
        return remember_refusal(core, kind, request, session, service=service) is None
    except Exception:  # noqa: BLE001 - unknown: the client uses its own rules
        log.debug("no rememberable for %s", getattr(request, "requestId", "?"), exc_info=True)
        return None


def with_rememberable(core: Any, kind: str, request: Any) -> Any:
    """``request`` with ``rememberable`` worked out now (listed lazily, never stale)."""
    if not hasattr(request, "rememberable"):
        return request
    value = rememberable(core, kind, request)
    if value is None or value == request.rememberable:
        return request
    return request.model_copy(update={"rememberable": value})


def refresh_rememberable(core: Any, *, session_id: str | None = None,
                         service: Any = None) -> None:
    """Jarvis started or stopped, or a session's switch changed: pending requests'
    ``rememberable`` follows (``session_id`` narrows it to one session)."""
    for kind, queue in (("approval", getattr(core, "approvals", None)),
                        ("question", getattr(core, "questions", None))):
        for entry in list((getattr(queue, "_pending", None) or {}).values()):
            request = getattr(entry, "request", None)
            if request is None or not hasattr(request, "rememberable"):
                continue
            if session_id is not None and request.sessionId != session_id:
                continue
            value = rememberable(core, kind, request, service=service)
            if value is not None and value != request.rememberable:
                entry.request = request.model_copy(update={"rememberable": value})


def remember_failure(exc: Exception) -> dict[str, str]:
    """``rememberRefused`` for a ``remember`` the daemon skipped: the answer still went out."""
    code = str(getattr(exc, "code", "") or "invalid_params")
    return {"code": code, "reason": str(getattr(exc, "message", "") or exc)}


def prepare_remember(core: Any, conn: Any, kind: str, request_id: str,
                     remember: JarvisRemember) -> RememberPlan:
    """Check a ``remember`` before the answer goes out; raise an RPC error if it may not be."""
    return prepare_remember_as(core, Caller.from_connection(conn), kind, request_id, remember)


def prepare_remember_as(core: Any, caller: Caller, kind: str, request_id: str,
                        remember: JarvisRemember) -> RememberPlan:
    """:func:`prepare_remember` for a caller already known: the messenger gateway passes
    ``Caller.messenger(platform, bound_person=…)`` for its "Remember" step (WP20)."""
    from snowpea_core.jarvis.service import service_of

    try:
        dec._require_person(caller, core.settings, scope=remember.scope)
    except NotAPerson as exc:
        raise _person_only(core, None, str(exc), "remember") from exc
    service = service_of(core)
    if kind == "approval":
        request = core.approvals.get(request_id)
    else:
        request = core.questions.get(request_id)
    if request is None:
        raise _invalid(f"no pending {kind} {request_id}")
    try:
        match, project = _remember_subject(core, kind, request, service=service)
    except _NotRememberable as exc:
        from snowpea_core.server.errors import RpcError

        raise RpcError(exc.code, str(exc)) from exc
    if remember.scope == "session":
        target: str | None = request.sessionId
    elif remember.scope == "project":
        if not project:
            raise _invalid("this request has no project; remember it for the session")
        target = project
    else:
        target = None
    expires = remember.expiresAt
    if not remember.never and expires is not None:
        moment = parse_iso(expires)
        now = service.clock.now()
        if moment is None or moment <= now or moment > now + dec.MAX_TTL:
            raise _invalid("expiresAt must be in the next 180 days")
    return RememberPlan(kind=kind, scope=remember.scope, target=target, match=match,
                        request_id=request_id, project=project, caller=caller,
                        expires_at=expires, never=remember.never)


def apply_remember(core: Any, plan: RememberPlan, *, decision: str | None = None,
                   answers: list[dict[str, Any]] | None = None, reason: str = ""
                   ) -> JarvisDecisionRecord | None:
    """The answer went out: store the record (never fails the answer itself)."""
    from snowpea_core.jarvis.service import service_of

    service = service_of(core)
    match = plan.match
    if plan.kind == "approval":
        match = match.model_copy(update={"decision": decision})
        subject = match.command or match.path or ""
        statement = reason.strip() or f"{decision} {match.tool} {subject}"
    else:
        items = [QuestionAnswerItem.model_validate(a) for a in (answers or [])]
        if not items or not any(a.selected or (a.text or "").strip() for a in items):
            return None
        match = match.model_copy(update={"answers": items})
        statement = "; ".join(", ".join(a.selected) + (f" {a.text}" if a.text else "")
                              for a in items).strip()
    refusal = precedent_refusal(service, plan.kind, match)
    if refusal is not None:
        log.warning("not remembering the answer to %s: %s", plan.request_id, refusal)
        return None
    try:
        return decisions_of(service).create(
            kind=plan.kind, scope=plan.scope, target=plan.target, statement=statement,
            source={"type": "answer", "requestId": plan.request_id}, match=match,
            expires_at=plan.expires_at, never=plan.never, caller=plan.caller,
            settings=core.settings)
    except (DecisionError, NotAPerson):
        log.warning("could not remember the answer to %s", plan.request_id, exc_info=True)
        return None


# ---------------------------------------------------------------------------
# correction (§18.7)
# ---------------------------------------------------------------------------


def _ledger_decision(service: Any, ledger_id: str) -> dict[str, Any] | None:
    for line in service.engine.ledger.entries(("decision",)):
        if line.get("id") == ledger_id:
            return line
    return None


async def correct(core: Any, conn: Any, params: Any) -> dict[str, Any]:
    """``jarvis.decision.correct``: see the module doc."""
    from snowpea_core.agent import loop as agent_loop
    from snowpea_core.jarvis.service import service_of
    from snowpea_core.server import person_gate

    service = service_of(core)
    person_gate.require_person(conn, "correct Jarvis's answer")
    text = " ".join(str(params.text or "").split())
    if not text:
        raise _invalid("the correction is empty")
    text = text[:CORRECTION_MAX]
    entry = _ledger_decision(service, params.ledgerId)
    if entry is None:
        from snowpea_core.server import errors
        from snowpea_core.server.errors import RpcError

        raise RpcError(errors.NOT_FOUND, f"no ledger decision {params.ledgerId}")
    if entry.get("decidedBy") != "jarvis" or entry.get("kind") not in ("approval", "question"):
        raise _invalid("only Jarvis's own answers to approvals and questions can be corrected")
    caller = Caller.from_connection(conn)
    kind = str(entry.get("kind"))
    session_id = entry.get("sessionId")
    audit = entry.get("audit") or {}
    key = str(audit.get("key") or "")
    if kind == "question":
        message = (f"Correction from the person (it replaces Jarvis's answer to your question "
                   f"\"{_clip(entry.get('summary'), 160)}\"): {text}")
    elif entry.get("decision") == "allow":
        message = (f"Correction from the person: Jarvis allowed {entry.get('tool')} for you, but "
                   f"the person did not want this: {text}. Undo it if you can, and tell the "
                   "person what ran and what you undid.")
    else:
        message = (f"Correction from the person: Jarvis denied {entry.get('tool')} for you; the "
                   f"person says: {text}. You may ask again.")
    delivered = "none"
    session = core.sessions.get(session_id) if session_id else None
    if session is not None and getattr(session, "closed_at", None) is None:
        who = person_gate.accept_work(conn, core, session, "correcting Jarvis's answer")
        task = getattr(session, "turn_task", None)
        running = session.current_turn is not None or (task is not None and not task.done())
        agent_loop.start_turn(core, session, message, when_busy="steer",
                              unattended=getattr(session, "origin_conn", None) is None,
                              surface=getattr(conn, "client_kind", None), who=who)
        delivered = "steered" if running else "started"
    precedent_id = entry.get("precedentId")
    store = decisions_of(service)
    record: JarvisDecisionRecord | None = None
    ask = False
    action = params.precedentAction
    if precedent_id:
        with contextlib.suppress(DecisionError):
            record = store.note_correction(str(precedent_id))
        if record is not None and record.state == "active":
            try:
                if action == "revoke":
                    record = store.revoke(record.id, caller=caller, settings=core.settings)
                elif action == "narrow":
                    record = _narrow_one_step(store, record, entry, caller, core.settings)
                elif action is None:
                    ask = True
            except NotAPerson as exc:
                raise _person_only(core, conn, str(exc), "remember") from exc
            except DecisionError as exc:
                raise _invalid(str(exc)) from exc
    line = service.engine.ledger.append({
        "type": "correction", "decisionId": params.ledgerId, "kind": kind,
        "sessionId": session_id, "project": entry.get("project"), "by": caller.label,
        "text": text[:500], "key": key or None, "precedentId": precedent_id,
        "precedentAction": action if precedent_id else None, "delivered": delivered,
    })
    if key:
        corrections_of(service)[key] = text[:300]
    await _memory_note(core, line, entry, text, precedent_id)
    with contextlib.suppress(Exception):
        await core.hub.notify("jarvis.decision.corrected", {
            "ledgerId": params.ledgerId, "correctionId": line["id"], "sessionId": session_id,
            "precedentId": precedent_id})
    if service.running:
        wake = (f"The person corrected your {kind} answer ({params.ledgerId}"
                + (f", record {precedent_id}" if precedent_id else "")
                + f"): \"{_clip(text, 400)}\". It was sent to the agent ({delivered}). Do not "
                "answer the same way again; the correction is in your memory.")
        _soon(service, service.deliver_wake(wake))
    return {"correctionId": line["id"], "delivered": delivered,
            "precedent": record.model_dump(mode="json") if record is not None else None,
            "askPrecedent": ask}


def _narrow_one_step(store: DecisionStore, record: JarvisDecisionRecord,
                     entry: dict[str, Any], caller: Any, settings: Any
                     ) -> JarvisDecisionRecord:
    if record.scope == "global" and entry.get("project"):
        return store.update(record.id, caller=caller, settings=settings, scope="project",
                            target=str(entry["project"]))
    if record.scope in ("global", "project") and entry.get("sessionId"):
        return store.update(record.id, caller=caller, settings=settings, scope="session",
                            target=str(entry["sessionId"]))
    raise DecisionError("a session record cannot be narrowed further; revoke or keep it")


async def _memory_note(core: Any, line: dict[str, Any], entry: dict[str, Any], text: str,
                       precedent_id: Any) -> None:
    memory = getattr(core, "memory", None)
    store = getattr(memory, "store", None)
    if store is None:
        return
    note = (f"Correction from the person (ledger {line['id']}, on my {entry.get('kind')} answer "
            f"{entry.get('id')}: {_clip(entry.get('summary'), 120)}): {_clip(text, 600)}"
            + (f" Decision record {precedent_id}." if precedent_id else ""))
    with contextlib.suppress(Exception):
        await store.write(note, tags=["source:correction", f"ledger:{line['id']}",
                                      f"decision:{entry.get('id')}"],
                          namespace="agent:jarvis", source_session=entry.get("sessionId"))


# ---------------------------------------------------------------------------
# stats (§18.7)
# ---------------------------------------------------------------------------


def stats(service: Any, *, days: int = STATS_DAYS) -> JarvisDecisionStats:
    since = service.clock.now() - timedelta(days=days)
    answers: dict[str, set[str]] = {"approval": set(), "question": set()}
    cited = 0
    corrected: set[str] = set()
    for line in service.engine.ledger.entries(("decision", "correction")):
        at = parse_iso(str(line.get("ts") or ""))
        if at is not None and at < since:
            continue
        if line.get("type") == "correction":
            corrected.add(str(line.get("decisionId") or ""))
            continue
        if line.get("decidedBy") == "jarvis" and line.get("kind") in answers:
            answers[str(line["kind"])].add(str(line.get("id")))
            if line.get("precedentId"):
                cited += 1
    by_kind = {kind: JarvisAnswerStats(answers=len(ids), corrected=len(ids & corrected))
               for kind, ids in answers.items()}
    total = sum(s.answers for s in by_kind.values())
    fixed = sum(s.corrected for s in by_kind.values())
    return JarvisDecisionStats(
        days=days, answers=total, corrected=fixed,
        accuracy=None if total == 0 else round((total - fixed) / total, 4),
        byKind=by_kind, precedentAnswers=cited)


# ---------------------------------------------------------------------------
# the tools
# ---------------------------------------------------------------------------


def tools(service: Any) -> list[Any]:
    from snowpea_core.jarvis import tools as jt

    del service
    return [
        jt._tool(
            "request_escalate",
            "Hand a waiting approval or question to the person with your one-paragraph "
            "summary and recommendation (shown labelled as yours beside the agent's unchanged "
            "request). Use it when the request is not yours to decide and no decision record "
            "of the person's covers it. The person's answer goes to the agent directly; you "
            "are told the outcome.",
            {
                "requestId": {"type": "string"},
                "summary": {"type": "string", "description": "What the agent asks and why."},
                "recommendation": {"type": "string", "description": "What you would answer."},
                "why": {"type": "string"},
            },
            ["requestId", "summary", "recommendation"],
            request_escalate,
            tag="delegate",
        ),
        jt._tool(
            "precedent_list",
            "The person's decision records you may cite (precedentId in question_answer / "
            "approval_decide). Only the person makes them; they match exactly what they say.",
            {},
            [],
            precedent_list,
        ),
        jt._tool(
            "decision_record_propose",
            "When the person told you a standing decision (\"from now on, X\"), propose a "
            "decision record quoting their exact words from that message (messageRef: the id "
            "of their turn; the current turn when they just said it). They confirm it with "
            "one press; until then nothing exists. kind question: {question, options?, answer "
            "{selected?, text?}, similar?}; kind approval: {tool, one of command / "
            "commandPrefix / path, decision}. Deploy, push, delete, secrets and sending can "
            "never be covered.",
            {
                "quote": {"type": "string", "description": "The person's exact words."},
                "messageRef": {"type": "string", "description": "The person's message (turn) id."},
                "kind": {"type": "string", "enum": ["question", "approval"]},
                "scope": {"type": "string", "enum": ["session", "project", "global"]},
                "sessionId": {"type": "string"},
                "project": {"type": "string", "description": "Name or alias from project_list."},
                "question": {"type": "object"},
                "approval": {"type": "object"},
                "expiresDays": {"type": "integer", "description": "1-180 (default 30)."},
                "never": {"type": "boolean", "description": "Only if the person said so."},
                "note": {"type": "string"},
            },
            ["quote", "messageRef", "kind"],
            decision_record_propose,
            tag="write",
        ),
    ]


__all__ = [
    "ACTION_WINDOW_SEC",
    "REPEAT_WINDOW_SEC",
    "Breakers",
    "RememberPlan",
    "adjust_approval_route",
    "adjust_question_route",
    "after_answer",
    "apply_remember",
    "breaker_refusal",
    "check_approval_answer",
    "check_question_answer",
    "correct",
    "decisions_of",
    "note_action",
    "prepare_remember",
    "prepare_remember_as",
    "question_fp",
    "REMEMBER_JARVIS_OFF",
    "REMEMBER_NOT_SHARED",
    "refresh_rememberable",
    "remember_failure",
    "remember_refusal",
    "rememberable",
    "with_rememberable",
    "stats",
    "tools",
    "literal_slice",
    "precedent_refusal",
    "verify_person_message",
    "wake_hint",
]
