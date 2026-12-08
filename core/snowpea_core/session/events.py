"""Builders for ``session.event`` payloads.

Every event that leaves the daemon is constructed here so the shape is checked
against the pydantic model in ``server/protocol.py`` exactly once.  Callers get
back a ``(kind, payload_dict)`` pair ready for :meth:`EventHub.emit`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from snowpea_core.server.protocol import (
    SESSION_EVENT_MODELS,
    AgentChanged,
    ApprovalAnswered,
    ApprovalAsked,
    AudioSpoken,
    CheckpointInfo,
    CheckpointRestored,
    CheckpointRestoreSkipped,
    CheckpointUpdated,
    CommandProgress,
    CommandResultEvent,
    CompactionEvent,
    CompactionStarted,
    ContextEvent,
    ContextHostEvent,
    DiffEvent,
    ErrorEvent,
    HookContinue,
    JobDone,
    JobFailed,
    LoopSuspected,
    LspDiagnostics,
    MemoryCandidateEvent,
    MessageDelta,
    MessageDone,
    MessageReasoning,
    MessageUser,
    ModeChanged,
    ModelChanged,
    PlanUpdated,
    ProviderRetry,
    ProviderWaiting,
    QuestionAnswered,
    QuestionAnsweredItem,
    QuestionAsked,
    QuestionAskedItem,
    TodoItem,
    TodosUpdated,
    ToolCallEvent,
    ToolContentBlock,
    ToolProgress,
    ToolResultEvent,
    TurnDequeued,
    TurnDone,
    TurnQueued,
    TurnStarted,
    UsageEvent,
    VisionUnavailable,
)

Event = tuple[str, dict[str, Any]]


def _pack(model: Any) -> Event:
    data = model.model_dump(mode="json")
    kind = data.pop("kind")
    return kind, data


def message_user(
    text: str,
    attachments: Sequence[Any] | None = None,
    *,
    steered: bool = False,
    refs: Sequence[dict[str, Any]] | None = None,
    expansion: dict[str, Any] | None = None,
    origin: dict[str, Any] | None = None,
) -> Event:
    """The prompt that opened this turn, as it entered the history.

    ``origin`` (1.53.0) is ``{"kind", "surface"}``: whose words these are
    (``agent.loop.message_origin``).

    Emitted once per prompt, where the user message is appended — so a
    ``session.resume`` replays the question alongside the answer it produced.
    Each attachment contributes only its flavour and display name; the bytes
    live in the attachment store, not in the event log.
    """
    files = [
        {"kind": getattr(item, "kind", "file") or "file", "name": getattr(item, "name", "") or ""}
        for item in (attachments or [])
    ]
    # Page attachments travel with the refs (they are not stored files) and
    # are listed as attachments, not refs (1.7.0).
    plain_refs = [ref for ref in (refs or ()) if ref.get("kind") != "page"]
    files.extend(
        {"kind": "page", "name": ref.get("name") or "", "url": ref.get("url"),
         "title": ref.get("title")}
        for ref in (refs or ())
        if ref.get("kind") == "page"
    )
    return _pack(
        MessageUser(
            text=text,
            attachments=files,  # type: ignore[arg-type]
            steered=steered,
            refs=plain_refs,
            expansion=expansion,  # type: ignore[arg-type]
            origin=origin,  # type: ignore[arg-type]
        )
    )


def message_delta(text: str) -> Event:
    return _pack(MessageDelta(text=text))


def message_reasoning(text: str, chars: int) -> Event:
    """The model is thinking; ``chars`` is the running total for the turn."""
    return _pack(MessageReasoning(text=text, chars=chars))


def message_done(
    text: str,
    role: str = "assistant",
    *,
    kind: Literal["", "interrupted", "plan"] = "",
    truncated: bool = False,
    continuations: int = 0,
    reasoning_fallback: bool = False,
    job_id: str | None = None,
) -> Event:
    event_kind, payload = _pack(
        MessageDone(  # type: ignore[arg-type]
            text=text,
            role=role,
            messageKind=kind,
            truncated=truncated,
            continuations=continuations,
            reasoningFallback=True if reasoning_fallback else None,
            jobId=job_id or None,
        )
    )
    payload.pop("messageKind", None)
    if not reasoning_fallback:
        # Additive (1.70.0): every other message.done keeps its old shape.
        payload.pop("reasoningFallback", None)
    if not job_id:
        # Additive (M90): only a scheduled reminder names its job.
        payload.pop("jobId", None)
    if kind:
        payload["kind"] = kind
    return event_kind, payload


def tool_call(call_id: str, name: str, args: dict[str, Any]) -> Event:
    return _pack(ToolCallEvent(callId=call_id, name=name, args=args))


def tool_result(
    call_id: str,
    name: str,
    ok: bool,
    output: str = "",
    error: str | None = None,
    content: Sequence[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
) -> Event:
    return _pack(
        ToolResultEvent(
            callId=call_id,
            name=name,
            ok=ok,
            output=output,
            error=error,
            content=[ToolContentBlock(**block) for block in content] if content else None,
            meta=meta or None,
        )
    )


def tool_progress(
    call_id: str,
    name: str,
    *,
    stream: str = "stdout",
    chunk: str = "",
    seq: int = 0,
    truncated: bool = False,
    state: str | None = None,
    note: str | None = None,
) -> Event:
    """Output a still-running tool has produced so far (IDE-PROGRESS D2).

    Advisory: ``tool.result`` stays the authoritative record of the call.
    ``state``/``note`` (1.55.0) appear only when a host reported a state.
    """
    kind, data = _pack(
        ToolProgress(  # type: ignore[arg-type]
            callId=call_id,
            name=name,
            stream=stream,
            chunk=chunk,
            seq=seq,
            truncated=truncated,
            state=state if state in ("running", "waiting") else None,
            note=(note or None) if state in ("running", "waiting") else None,
        )
    )
    for key in ("state", "note"):
        if data.get(key) is None:
            data.pop(key, None)
    return kind, data


def diff(path: str, patch: str, *, call_id: str | None = None) -> Event:
    return _pack(DiffEvent(path=path, patch=patch, callId=call_id or None))


def todos_updated(todos: Sequence[dict[str, Any]]) -> Event:
    return _pack(TodosUpdated(todos=[TodoItem(**todo) for todo in todos]))


def plan_updated(
    title: str, status: str, done: int, total: int, next_step: str | None, path: str
) -> Event:
    """The current plan was saved or a step of it changed (CORE-plan-continuity)."""
    return _pack(
        PlanUpdated(
            title=title,
            status=status,  # type: ignore[arg-type]
            done=done,
            total=total,
            next=next_step,
            path=path,
        )
    )


def command_progress(
    command: str,
    iteration: int,
    stories: Sequence[dict[str, Any]],
    outcome: str | None = None,
) -> Event:
    """``/ralph`` or ``/ultrawork`` plan and progress, as data."""
    return _pack(
        CommandProgress(
            command=command,  # type: ignore[arg-type]
            iteration=iteration,
            stories=list(stories),  # type: ignore[arg-type]
            outcome=outcome,
        )
    )


def checkpoint_updated(checkpoint: CheckpointInfo | dict[str, Any]) -> Event:
    return _pack(CheckpointUpdated(checkpoint=checkpoint))  # type: ignore[arg-type]


def checkpoint_restored(
    checkpoint_id: str | None,
    restored: Sequence[str],
    skipped: Sequence[CheckpointRestoreSkipped | dict[str, Any]],
) -> Event:
    return _pack(
        CheckpointRestored(
            checkpointId=checkpoint_id,
            restored=list(restored),
            skipped=list(skipped),  # type: ignore[arg-type]
        )
    )


def hook_continue(
    reason: str,
    count: int | None,
    kind: str = "other",
    limit: int | None = None,
) -> Event:
    """Something kept the turn going; ``kind`` says who (1.51.0)."""
    event_kind, payload = _pack(
        HookContinue(reason=reason, count=count, hookKind=kind, limit=limit)  # type: ignore[arg-type]
    )
    payload["kind"] = payload.pop("hookKind")
    return event_kind, payload


def provider_waiting(since_sec: int, phase: str) -> Event:
    return _pack(ProviderWaiting(sinceSec=since_sec, phase=phase))  # type: ignore[arg-type]


def provider_retry(
    attempt: int,
    max_retries: int | None,
    delay_sec: float,
    error: str,
    reason: str = "transient",
    wait_left_sec: int | None = None,
) -> Event:
    return _pack(
        ProviderRetry(
            attempt=attempt,
            max=max_retries,
            delaySec=delay_sec,
            error=error,
            reason=reason,  # type: ignore[arg-type]
            waitLeftSec=wait_left_sec,
        )
    )


def step_started(turn_id: str | None, step: int, provider: str | None, model: str | None) -> Event:
    from snowpea_core.server.protocol import StepStarted

    return _pack(StepStarted(turnId=turn_id, step=step, provider=provider, model=model))


def step_done(turn_id: str | None, step: int, outcome: str, **numbers: Any) -> Event:
    from snowpea_core.server.protocol import StepDone

    return _pack(StepDone(turnId=turn_id, step=step, outcome=outcome, **numbers))


def goal_changed(view: dict[str, Any] | None) -> Event:
    """The session's goal changed (1.43.0)."""
    from snowpea_core.server.protocol import GoalChanged, GoalView

    return _pack(GoalChanged(goal=GoalView(**view) if view else None))


def vision_unavailable(
    reason: str,
    source: str,
    provider: str | None,
    model: str | None,
    vision_model: str | None,
    count: int = 1,
    error: str | None = None,
) -> Event:
    return _pack(
        VisionUnavailable(
            reason=reason,  # type: ignore[arg-type]
            source=source,  # type: ignore[arg-type]
            provider=provider,
            model=model,
            visionModel=vision_model,
            count=count,
            error=error,
        )
    )


def agent_changed(agent: str | None) -> Event:
    return _pack(AgentChanged(agent=agent))


def mode_changed(
    mode: str, delegation: bool | None = None, auto_after_plan: bool | None = None
) -> Event:
    return _pack(
        ModeChanged(mode=mode, delegation=delegation, autoAfterPlan=auto_after_plan)  # type: ignore[arg-type]
    )


def model_changed(
    provider: str | None,
    model: str | None,
    effort: str | None = None,
    effort_source: str | None = None,
    efforts: Sequence[str] | None = None,
) -> Event:
    """This session is now talking to ``provider``/``model``.

    ``effort``/``effort_source`` ride along so a HUD showing "⚙ high" learns
    about a pin, a vendor rule, or a model change that altered the effective
    tier, without a second round trip (CORE-effort).
    """
    return _pack(
        ModelChanged(
            provider=provider,
            model=model,
            effort=effort,  # type: ignore[arg-type]
            effortSource=effort_source,  # type: ignore[arg-type]
            efforts=list(efforts) if efforts is not None else None,  # type: ignore[arg-type]
        )
    )


def usage(
    input_tokens: int,
    output_tokens: int,
    *,
    provider: str | None = None,
    model: str | None = None,
    cached_input_tokens: int | None = None,
    timings: dict[str, float] | None = None,
) -> Event:
    return _pack(
        UsageEvent(
            inputTokens=input_tokens,
            outputTokens=output_tokens,
            provider=provider,
            model=model,
            cachedInputTokens=cached_input_tokens or None,
            timings=timings or None,
        )
    )


def context(
    used: int,
    window: int | None,
    *,
    estimated: bool = True,
    model: str | None = None,
    provider: str | None = None,
    window_source: str | None = None,
    auto_compact_at: int | None = None,
) -> Event:
    """How full the context window is; ``percent`` is derived here (CORE-context)."""
    percent = round(used * 100.0 / window, 1) if window else None
    return _pack(
        ContextEvent(
            used=used,
            window=window,
            percent=percent,
            estimated=estimated,
            model=model,
            provider=provider,
            contextWindowSource=window_source,  # type: ignore[arg-type]
            autoCompactAt=auto_compact_at,
        )
    )


def compaction(
    before: int,
    after: int,
    summary_chars: int,
    *,
    auto: bool = False,
    kept: int = 0,
    reason: str | None = None,
) -> Event:
    """The conversation was summarised and replaced (CORE-context)."""
    return _pack(
        CompactionEvent(
            before=before,
            after=after,
            summaryChars=summary_chars,
            auto=auto,
            kept=kept,
            reason=reason or ("auto" if auto else "manual"),  # type: ignore[arg-type]
        )
    )


def compaction_started(before: int, *, auto: bool = False, reason: str | None = None) -> Event:
    """Compaction is about to run; ``compaction`` reports how it went."""
    return _pack(
        CompactionStarted(
            reason=reason or ("auto" if auto else "manual"),  # type: ignore[arg-type]
            before=before,
        )
    )


def memory_candidate(candidate_id: str, text: str, category: str) -> Event:
    return _pack(MemoryCandidateEvent(candidateId=candidate_id, text=text, category=category))


def context_host(turn_id: str, chars: int) -> Event:
    return _pack(ContextHostEvent(turnId=turn_id, chars=chars))


def command_result(
    command_id: str,
    command: str,
    ok: bool,
    text: str = "",
    *,
    applies_from: str | None = None,
    running_turn_id: str | None = None,
) -> Event:
    """An instant command that ran beside a running turn (1.55.0)."""
    return _pack(
        CommandResultEvent(
            commandId=command_id,
            command=command,
            ok=ok,
            text=text,
            appliesFrom=applies_from,  # type: ignore[arg-type]
            runningTurnId=running_turn_id,
        )
    )


def error(code: str, message: str, details: dict[str, Any] | None = None) -> Event:
    """A turn-level error; ``details`` (1.55.0) is left off the wire when empty."""
    kind, data = _pack(ErrorEvent(code=code, message=message, details=details or None))
    if data.get("details") is None:
        data.pop("details", None)
    return kind, data


def audio_spoken(
    path: str,
    mime: str = "audio/mpeg",
    provider: str = "",
    played: bool = False,
    voice: str | None = None,
    utterance: str = "reply",
) -> Event:
    return _pack(
        AudioSpoken(
            path=path,
            mime=mime,
            provider=provider,
            played=played,
            voice=voice,
            utterance=utterance,
        )
    )


def turn_started(
    turn_id: str,
    prompt: str | None = None,
    *,
    queued: bool = False,
    initiator: str = "user",
    reason: str | None = None,
    goal_round: int | None = None,
    goal_id: str | None = None,
    no_tools: bool = False,
) -> Event:
    """A turn began running, after any wait in the prompt queue."""
    return _pack(
        TurnStarted(
            turnId=turn_id,
            prompt=prompt,
            queued=queued,
            initiator=initiator,  # type: ignore[arg-type]
            reason=reason,
            goalRound=goal_round,
            goalId=goal_id,
            noTools=True if no_tools else None,
        )
    )


def turn_queued(
    turn_id: str, position: int, queued: int, text: str | None = None, attachments: int = 0
) -> Event:
    """A prompt was accepted but parked behind the running turn."""
    clipped = text[:300] if text else None
    return _pack(
        TurnQueued(
            turnId=turn_id,
            position=position,
            queued=queued,
            text=clipped,
            attachments=attachments or None,
        )
    )


def turn_dequeued(turn_id: str, reason: str = "started", queued: int = 0) -> Event:
    """A queued prompt started, was dropped, or was steered into the running turn."""
    return _pack(TurnDequeued(turnId=turn_id, reason=reason, queued=queued))  # type: ignore[arg-type]


def lsp_diagnostics(
    path: str, *, count: int, errors: int, warnings: int, call_id: str | None = None
) -> Event:
    """One language server's verdict on one file (M13 contract §4)."""
    return _pack(
        LspDiagnostics(
            path=path, count=count, errors=errors, warnings=warnings, callId=call_id or None
        )
    )


def loop_suspected(tool: str, count: int) -> Event:
    """One tool call keeps repeating with the same arguments (CORE-repeat-guard)."""
    return _pack(LoopSuspected(tool=tool, count=count))


def turn_done(
    turn_id: str,
    reason: str = "complete",
    *,
    synthetic: bool = False,
    history_len: int | None = None,
    compactions: int | None = None,
) -> Event:
    """A turn ended.

    ``synthetic`` marks an event the daemon wrote on the turn's behalf to close
    one a crash or a restart left open (CORE-dangling-turns).  ``history_len``
    and ``compactions`` say where the stored history stood, so a fork can cut
    there (M17 2c).
    """
    return _pack(
        TurnDone(  # type: ignore[arg-type]
            turnId=turn_id,
            reason=reason,
            synthetic=synthetic,
            historyLen=history_len,
            compactions=compactions,
        )
    )


def session_forked(from_session_id: str, at_turn_id: str | None, history_len: int) -> Event:
    from snowpea_core.server.protocol import SessionForked

    return _pack(
        SessionForked(
            fromSessionId=from_session_id, atTurnId=at_turn_id, historyLen=history_len
        )
    )


def job_done(job_id: str, session_id: str | None, status: str = "ok", text: str = "") -> Event:
    """A scheduled job the *originating* thread created finished (CORE-session-kind)."""
    return _pack(JobDone(jobId=job_id, sessionId=session_id, status=status, text=text))


def job_failed(job_id: str, session_id: str | None, status: str = "error", text: str = "") -> Event:
    """A scheduled job the originating thread created ended without an answer."""
    return _pack(JobFailed(jobId=job_id, sessionId=session_id, status=status, text=text))


#: Permission tags whose arguments never reach the stored record (0.2.91).
WITHHELD_TAGS = frozenset({"secret", "config"})
WITHHELD = "arguments withheld"
_SUMMARY_KEYS = ("path", "file", "url", "target", "folder", "query", "pattern")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def asked_conn(conn: Any) -> str:
    """``approval.asked.askedConn``: where a request was asked (never an id)."""
    from snowpea_core.server.person_gate import connection_kind

    kind = connection_kind(conn)
    if kind in ("none", "closed"):
        return "none"
    if kind == "remote_login":
        return "remote"
    if kind == "person":
        return str(getattr(conn, "client_kind", None) or "person")
    return kind


def call_summary(args: Any) -> str:
    """What an approval card shows of a call, clipped to 240 characters."""
    import json

    if not isinstance(args, dict):
        return ""
    command = args.get("command")
    if isinstance(command, str) and command.strip():
        return _clip(command.strip(), 240)
    for key in _SUMMARY_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(value.strip(), 240)
    try:
        text = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = str(args)
    return _clip(text, 240)


def approval_asked(request: Any, conn: Any, tags: Sequence[str] | None = None) -> Event:
    """``approval.asked`` for ``request`` (an ``ApprovalRequest``) sent to ``conn``."""
    withheld = bool(WITHHELD_TAGS.intersection(tags or ()))
    return _pack(ApprovalAsked(
        requestId=request.requestId,
        tool=request.tool,
        risk=request.risk,
        summary=WITHHELD if withheld else call_summary(request.args),
        argsWithheld=withheld,
        reasonCode=request.reasonCode,
        unchecked=bool(request.reason or request.uncheckedWhy),
        personOnly=bool(request.personOnly),
        route=request.route,
        askedConn=asked_conn(conn),
    ))


def approval_answered(request: Any, decision: Any, waited_ms: int) -> Event:
    """``approval.answered``: how ``request`` ended (``decision``: the queue's Decision)."""
    allowed = decision.decision == "allow"
    return _pack(ApprovalAnswered(
        requestId=request.requestId,
        tool=request.tool,
        decision="allow" if allowed else "deny",
        scope=decision.scope if allowed else None,
        by=str(decision.by),
        reason=_clip(str(decision.reason), 300) if decision.reason else None,
        waitedMs=max(0, int(waited_ms)),
    ))


def question_asked(request: Any, conn: Any) -> Event:
    """``question.asked`` for ``request`` (a ``QuestionRequest``) sent to ``conn``."""
    items = [
        QuestionAskedItem(
            header=item.header or None,
            question=item.question,
            options=[str(getattr(option, "label", option)) for option in item.options or ()],
            secret=bool(getattr(item, "secret", False)),
        )
        for item in request.questions
    ]
    return _pack(QuestionAsked(
        requestId=request.requestId,
        questions=items,
        personOnly=bool(request.personOnly),
        questionKind=request.kind,
        route=request.route,
        askedConn=asked_conn(conn),
    ))


def question_answered(request: Any, answers: Sequence[Any], waited_ms: int) -> Event:
    """``question.answered``: the answers, a secret question's kept out."""
    items = []
    for item, answer in zip(request.questions, answers, strict=False):
        secret = bool(getattr(item, "secret", False))
        items.append(QuestionAnsweredItem(
            selected=[] if secret else list(answer.selected),
            text=None if secret else answer.text,
            withheld=secret,
            declined=bool(answer.declined),
            timedOut=bool(answer.timed_out),
        ))
    return _pack(QuestionAnswered(
        requestId=request.requestId,
        by=str(answers[0].by) if answers else "unknown",
        answers=items,
        waitedMs=max(0, int(waited_ms)),
    ))


def validate(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Round-trip ``payload`` through the model registered for ``kind``."""
    model = SESSION_EVENT_MODELS.get(kind)
    if model is None:
        return payload
    data_in = {**payload, "kind": kind}
    message_kind = ""
    if kind == "message.done" and "kind" in payload:
        message_kind = str(payload["kind"])
        data_in["messageKind"] = message_kind
    if kind == "hook.continue":
        # Its own "kind" is who kept the turn going (1.51.0); older events have none.
        data_in["hookKind"] = str(payload.get("kind") or "other")
    data = model.model_validate(data_in).model_dump(mode="json")
    data.pop("kind", None)
    data.pop("messageKind", None)
    if kind == "hook.continue":
        data["kind"] = data.pop("hookKind")
    if kind == "turn.started":
        # Only a goal round carries these (1.50.0); other turns omit them.
        for key in ("goalRound", "goalId"):
            if data.get(key) is None:
                data.pop(key, None)
    # Additive optional fields stay absent unless set, so the wire shape older
    # clients know is unchanged: message.done reasoningFallback (1.70.0) and
    # jobId (M90), turn.queued text/attachments.
    optional = {
        "message.done": ("reasoningFallback", "jobId"),
        "turn.queued": ("text", "attachments"),
    }
    for key in optional.get(kind, ()):
        if data.get(key) is None:
            data.pop(key, None)
    if message_kind:
        data["kind"] = message_kind
    return data


__all__ = [
    "Event",
    "command_progress",
    "compaction",
    "compaction_started",
    "context",
    "diff",
    "error",
    "job_done",
    "job_failed",
    "loop_suspected",
    "message_delta",
    "message_done",
    "message_reasoning",
    "message_user",
    "mode_changed",
    "model_changed",
    "plan_updated",
    "tool_call",
    "tool_progress",
    "tool_result",
    "turn_dequeued",
    "turn_done",
    "turn_queued",
    "turn_started",
    "usage",
    "validate",
]
