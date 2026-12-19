"""The ``delegate_task`` tool (M7 contract §3).

Hand a self-contained task to a child agent and get its final answer back as
the tool result.  Everything else — the concurrency limit, the child session,
the ``subagent.*`` events — is :mod:`snowpea_core.agent.subagent`'s job.

This replaces the inactive M1 stub of the same name; the name, category and
permission tag are unchanged, so a client that read ``tool.list`` before M7
sees the same tool simply become ``active``.
"""

from __future__ import annotations

import asyncio
import math
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from snowpea_core.agent import host_context
from snowpea_core.agent.agent import session_reply_language
from snowpea_core.agent.definition import builtin_agent_definitions
from snowpea_core.agent.role_pick import PARENT
from snowpea_core.agent.subagent import (
    BUDGET,
    COMPLETE,
    BackgroundRun,
    SubagentResult,
    drop_live_evidence,
    get_manager,
)
from snowpea_core.prompts import tool_descriptions as descriptions
from snowpea_core.prompts.compose import language_name
from snowpea_core.session.history import is_synthetic, message_text
from snowpea_core.tools.output_spill import spill, spill_chars
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult
from snowpea_core.util.lang import DEFAULT_LANGUAGE, detect_language

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.session.session import Session

#: Upper bound on a wait or an explicit execution limit.
MAX_TIMEOUT = 3600.0
#: Grace for a cancelled foreground delegation to publish its terminal child event.
DELEGATE_CANCEL_CLEANUP_TIMEOUT = 5.0


def _drain_cancelled_delegate(task: asyncio.Future[Any]) -> None:
    """Retrieve a late cleanup failure after the parent has already stopped."""
    if task.cancelled():
        return
    try:
        task.exception()
    except asyncio.CancelledError:
        pass
    except Exception:
        pass


def _builtin_agent_names() -> str:
    return ", ".join(defn.name for defn in builtin_agent_definitions())


BUILTIN_AGENT_NAMES = _builtin_agent_names()
BUILTIN_AGENT_HINT = (
    f" Built-in agents available by name: {BUILTIN_AGENT_NAMES}." if BUILTIN_AGENT_NAMES else ""
)


def _tool_list(value: Any) -> list[str] | None:
    if isinstance(value, str):
        names = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple)):
        names = [str(part).strip() for part in value]
    else:
        return None
    filtered = [name for name in names if name]
    return filtered or None


def _timeout(value: Any) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return min(MAX_TIMEOUT, seconds)


def last_user_text(session: Session) -> str:
    """The most recent thing the user themselves wrote, or ``""``."""
    for message in reversed(session.history.snapshot()):
        # A daemon note, a budget notice or a picture a tool showed is not the
        # person's request, whatever role carries it.
        if message.role == "user" and not is_synthetic(message):
            text = host_context.user_words(message_text(message))
            # Notices travel as user messages for provider compatibility, but
            # they are evidence, not a replacement for the human's request.
            if text.startswith(("[system]", "(images from ", "(image from ")):
                continue
            return text
    return ""


def detected_language(session: Session) -> str:
    """Language of the session's last user message, cached on the session.

    The cache key is the text itself, so a new user message refreshes it
    without a hook in the turn path: the agent loop is owned elsewhere, and a
    lazy read here costs one history scan per delegation.
    """
    text = last_user_text(session)
    if not text:
        return session.detected_language or DEFAULT_LANGUAGE
    if session.detected_language and session.detected_language_source == text:
        return session.detected_language
    tag = detect_language(text)
    session.detected_language = tag
    session.detected_language_source = text
    return tag


def delegation_language(ctx: ToolContext) -> str:
    """What the child should answer in: the setting, the UI locale, or what the user wrote."""
    configured = session_reply_language(ctx.core, ctx.session)
    if configured and configured.lower() != "auto":
        return configured
    return detected_language(ctx.session)


def language_line(tag: str) -> str:
    """The short English instruction appended to every brief.

    English on purpose: it is read by the child *model*, and a technical brief
    is more precisely understood in English than the user's reply has to be.
    """
    return f"Answer in {language_name(tag)} ({tag}). Keep code, paths and commands as they are."


#: Lines of a child's report kept inline before the rest is spilled to disk
#: (M15 §C5).  A report is meant to be a dozen lines; one that runs to hundreds
#: is a transcript, and pasting it into the parent is exactly the context flood
#: delegation exists to avoid.
REPORT_HEAD_LINES = 120
REPORT_TAIL_LINES = 40
#: And at most this many characters, however few the lines: the parent gets
#: the child's final message up to here, with a read_file pointer to the rest.
REPORT_MAX_CHARS = 16_000
REPORT_HEAD_CHARS = 12_000

#: One line of "what to do with this", keyed on why the child stopped.  The
#: parent reads the reason before the report, so the instruction belongs next
#: to it rather than in the tool description it read three turns ago.
NEXT_STEPS: dict[str, str] = {
    COMPLETE: (
        "Next: check anything with an external effect yourself — this is the child's "
        "own account of what it did — then answer the user in your own words."
    ),
    BUDGET: (
        "This task is unfinished: the child used its whole tool-round budget "
        "(the runtime already re-issued once with a continuation brief when "
        "agents.incompleteRetries > 0). Next: take what is done from the report "
        "and delegate only what is left, with a narrower brief. Do not re-send "
        "this exact task unchanged."
    ),
    "timeout": (
        "The child reached its execution limit, so the report is partial. "
        "Next: work out from the last calls below how far "
        "it got, and either finish that part here or delegate a smaller slice."
    ),
    "error": (
        "The child failed. Next: read the error, fix what caused it (a missing path, a "
        "bad agent name, a tool it was not given) and try once — do not re-delegate the "
        "same brief unchanged. Empty failures may already have been re-issued once."
    ),
    "interrupted": (
        "The child was interrupted, so nothing here is final. Next: say so plainly, and "
        "do not report its partial work as done."
    ),
    "denied": (
        "The child was denied a permission it needed. Next: tell the user what was "
        "blocked and what you need from them; do not retry it silently."
    ),
    PARENT: (
        "No suitable team agent was available. Next: do this task yourself in this "
        "session. Do not re-delegate the same brief unchanged."
    ),
}


#: Reasons whose report the parent has to read as partial: the child stopped
#: for a reason of its own, not because the work was finished.
PARTIAL_REASONS = frozenset({BUDGET, "timeout", "error", "interrupted", "denied", PARENT})

#: What is said when the child never wrote a final answer — it was cut off
#: between tool calls.  A delegation never comes back as an empty string, and
#: never as the prose the child happened to write before its last tool call:
#: an empty (or misleading) tool result is what made the parent re-delegate
#: the same task three times (CORE-subagent-budget).
NO_REPORT = "(the sub-agent ended without a final report; see the steps below)"


def _denied_note(result: SubagentResult) -> str:
    denied = [name for name in result.denied_tools if name]
    if not denied:
        return ""
    names = ", ".join(dict.fromkeys(denied))
    count = len(denied)
    noun = "call" if count == 1 else "calls"
    verb = "was" if count == 1 else "were"
    return f"{count} tool {noun} {verb} denied: {names}"


def render_report(result: SubagentResult) -> str:
    """The text the parent model reads: the header, the report, the last calls.

    The header is three plain lines rather than JSON so a small model reads it
    as surely as a frontier one.  A long report is head/tail trimmed through
    the shared spill helper, with a ``read_file`` pointer to the whole thing on
    disk, and one "next step" line closes it so the parent knows what this
    reason asks of it.
    """
    head = [
        f"status: {result.status}",
        f"reason: {result.reason}",
        f"roundsUsed: {result.rounds_used}",
    ]
    summary = (result.summary or "").strip()
    if summary:
        summary = spill(
            summary,
            head_lines=REPORT_HEAD_LINES,
            tail_lines=REPORT_TAIL_LINES,
            kind="report",
        ).text
        summary = spill_chars(
            summary, max_chars=REPORT_MAX_CHARS, head_chars=REPORT_HEAD_CHARS, kind="report"
        ).text
    parts = ["\n".join(head), summary or NO_REPORT]
    denied_note = _denied_note(result)
    if denied_note:
        parts.append(denied_note)
    if result.error and result.error not in (result.summary or ""):
        parts.append(f"error: {result.error}")
    if result.last_calls and (not summary or result.reason in PARTIAL_REASONS):
        calls = "\n".join(f"- {call}" for call in result.last_calls)
        parts.append(f"The last tool calls it made:\n{calls}")
    hint = NEXT_STEPS.get(result.reason)
    if hint:
        parts.append(hint)
    return "\n\n".join(parts)


#: ``delegate_task(profile=…)`` values.
PROFILES = ("default", "fork_self")

#: ``delegate_task(model_category=…)`` values, resolved via ``models.categories``.
MODEL_CATEGORIES = ("standard", "fast")

#: Default collection wait, in seconds.
DEFAULT_WAIT = 1800.0


def _category_model(ctx: ToolContext, category: str) -> str | None:
    """The model reference ``models.categories[category]`` names, if any."""
    models = getattr(getattr(ctx.core, "settings", None), "models", None)
    categories = getattr(models, "categories", None) or {}
    value = categories.get(category) if isinstance(categories, dict) else None
    return str(value).strip() or None if value else None


#: ``delegate_task {model: "fast"}``: ``browser.fastModel`` (addendum 23).
FAST_MODEL = "fast"

#: ``delegate_task {model: "deep"}``: ``models.categories.deep``, then
#: ``.standard`` (1.33.0).  Accepted, not advertised: the tool's schema text
#: stays byte-identical, so no session's prompt prefix moves for it.
DEEP_MODEL = "deep"


def fast_model_reference(ctx: ToolContext, slot: str = FAST_MODEL) -> str | None:
    """``vendor:model`` for "fast" (or "deep"): the setting, else the parent's own model."""
    from snowpea_core.config.model_routing import ModelRoute, deep_route, fast_route

    session = ctx.session
    parent = ModelRoute(getattr(session, "provider", None), getattr(session, "model", None))
    pick = deep_route if slot == DEEP_MODEL else fast_route
    route = pick(ctx.core.settings, parent, workdir=getattr(session, "workdir", None))
    if route.provider and route.model:
        return f"{route.provider}:{route.model}"
    return route.provider or None


async def delegate_task(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Run one subagent and report what it answered, or start it in the background."""
    task = str(args.get("task", "") or "").strip()
    if not task:
        return ToolResult(ok=False, error="task is required")
    agent = str(args.get("agent", "") or "").strip() or None
    profile = str(args.get("profile", "") or "default").strip() or "default"
    if profile not in PROFILES:
        return ToolResult(ok=False, error=f"profile must be one of {', '.join(PROFILES)}")
    model = str(args.get("model", "") or "").strip() or None
    if model in (FAST_MODEL, DEEP_MODEL):
        model = fast_model_reference(ctx, model)
    category = str(args.get("model_category", "") or "").strip()
    if category and model is None:
        if category not in MODEL_CATEGORIES:
            return ToolResult(
                ok=False, error=f"model_category must be one of {', '.join(MODEL_CATEGORIES)}"
            )
        model = _category_model(ctx, category)
    # The model is told to write briefs in whatever language suits it; the
    # output language is not left to chance, because the parent has to relay
    # the report to a user who may read neither.
    task = f"{task}\n\n{language_line(delegation_language(ctx))}"
    title = str(args.get("title", "") or "").strip()
    manager = get_manager(ctx.core)
    background = bool(args.get("run_in_background", False))
    task_id = f"bg-{uuid.uuid4().hex[:10]}"
    # A foreground delegation can outlive its caller's wait; its
    # progress must then stop landing on a tool call that has already returned.
    progress = None if background or ctx.progress is None else _Detachable(ctx.progress)
    coro = manager.run(
        ctx.session,
        task,
        agent=agent,
        title=title,
        tools=_tool_list(args.get("tools")),
        timeout=_timeout(args.get("execution_timeout")),
        model=model,
        force=bool(args.get("force", False)),
        # A delegation can run for minutes with nothing to show; the child's
        # own progress is republished on this call (IDE-PROGRESS D2).
        progress=progress,
        fork=profile == "fork_self",
        run_id=task_id,
        read_only=bool(args.get("readOnly", False)),
    )
    if background:
        _track(ctx, manager, task_id, title, asyncio.ensure_future(coro))
        return ToolResult(
            ok=True,
            output=(
                f"started in the background as task_id {task_id}"
                + (f" ({title})" if title else "")
                + ". Keep working; call subagent_wait with this task_id to collect "
                "its report."
            ),
            meta={"task_id": task_id},
        )
    running = asyncio.ensure_future(coro)
    waiting = asyncio.ensure_future(ctx.session.user_waiting.wait())
    try:
        await asyncio.wait(
            {running, waiting},
            timeout=_timeout(args.get("timeout")),
            return_when=asyncio.FIRST_COMPLETED,
        )
    except asyncio.CancelledError:
        # Parent Stop cancels this tool task first.  The child manager owns the
        # terminal subagent.done event, so give its cancellation cleanup a short
        # window before letting the parent turn finish.
        running.cancel()
        done, _ = await asyncio.wait({running}, timeout=DELEGATE_CANCEL_CLEANUP_TIMEOUT)
        if done:
            _drain_cancelled_delegate(running)
        else:
            running.add_done_callback(_drain_cancelled_delegate)
        raise
    finally:
        waiting.cancel()
    if not running.done():
        # End the wait without cancelling or reissuing the live child.
        if progress is not None:
            progress.detach()
        _track(ctx, manager, task_id, title, running)
        user_spoke = ctx.session.user_waiting.is_set()
        reason = "user_message" if user_spoke else "wait_timeout"
        why = (
            "The user sent a message while this delegation was running."
            if user_spoke
            else "The wait expired before this delegation finished."
        )
        next_step = (
            " Read the user's message and answer it now."
            if user_spoke
            else " Keep working or await its completion notice. Do not start a duplicate."
        )
        return ToolResult(
            ok=True,
            output=(
                f"{why} It keeps running in the background as task_id {task_id}"
                + (f" ({title})" if title else "")
                + f".{next_step} To pass instructions "
                "on to the child, call subagent_message with this task_id; to get its "
                "report, call subagent_wait with this task_id."
            ),
            meta={"task_id": task_id, "detached": True, "reason": reason},
        )
    result = running.result()
    report = render_report(result)
    if not result.ok and result.reason != BUDGET:
        return ToolResult(
            ok=False,
            output=report,
            error=result.error or "the subagent did not finish",
        )
    return ToolResult(ok=True, output=report)


async def subagent_wait(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Wait for background delegations and return their reports."""
    raw = args.get("task_ids") or []
    ids = [str(item) for item in raw] if isinstance(raw, list) else [str(raw)]
    if not ids:
        return ToolResult(ok=False, error="task_ids is required")
    manager = get_manager(ctx.core)
    runs = []
    for task_id in ids:
        run = manager.background.get(task_id)
        if run is None or run.parent_session_id != ctx.session.id:
            return ToolResult(ok=False, error=f"no background task {task_id} in this session")
        runs.append(run)
    timeout = _timeout(args.get("timeout")) or DEFAULT_WAIT
    pending = [run.task for run in runs if not run.task.done()]
    woken = False
    if pending:
        interrupt = asyncio.ensure_future(ctx.session.interrupt.wait())
        user = asyncio.ensure_future(ctx.session.user_waiting.wait())
        try:
            await asyncio.wait(
                [asyncio.gather(*pending, return_exceptions=True), interrupt, user],
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            interrupt.cancel()
            user.cancel()
        woken = ctx.session.user_waiting.is_set()
    sections: list[str] = []
    if woken and any(not run.task.done() for run in runs):
        sections.append(
            "The user sent a message while you waited. Answer it now; the tasks "
            "below keep running. Use subagent_message to pass instructions on, and "
            "call subagent_wait again for their reports."
        )
    for run in runs:
        head = f"## {run.task_id}" + (f" — {run.title}" if run.title else "")
        if not run.task.done():
            sections.append(f"{head}\nstill running; call subagent_wait again later.")
            continue
        run.collected = True
        error = run.task.exception() if not run.task.cancelled() else None
        if run.task.cancelled() or error is not None:
            sections.append(f"{head}\nfailed: {error or 'cancelled'}")
            continue
        result = run.task.result()
        drop_live_evidence(ctx.session, result.agent_id, result.session_id)
        from snowpea_core.session.notices import schedule_persist

        schedule_persist(ctx.core, ctx.session)
        sections.append(f"{head}\n{render_report(result)}")
    return ToolResult(ok=True, output="\n\n".join(sections))


async def subagent_message(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Pass a message to a running delegation; it reads it at its next round."""
    task_id = str(args.get("task_id", "") or "").strip()
    message = str(args.get("message", "") or "").strip()
    if not task_id or not message:
        return ToolResult(ok=False, error="task_id and message are required")
    manager = get_manager(ctx.core)
    run = manager.background.get(task_id)
    if run is None or run.parent_session_id != ctx.session.id:
        return ToolResult(ok=False, error=f"no background task {task_id} in this session")
    if run.task.done():
        return ToolResult(
            ok=False, error=f"{task_id} has already finished; collect it with subagent_wait"
        )
    reached = manager.message_run(ctx.session.id, task_id, message)
    if reached == 0:
        return ToolResult(ok=False, error=f"{task_id} has no running child to receive it")
    return ToolResult(ok=True, output=f"delivered to {task_id}; it sees it at its next step.")


class _Detachable:
    """A ``tool.progress`` sink that can be cut off once its call has returned."""

    def __init__(self, inner: Any) -> None:
        self._inner: Any = inner

    def detach(self) -> None:
        self._inner = None

    async def emit(self, stream: str, chunk: str, *, truncated: bool = False) -> None:
        if self._inner is not None:
            await self._inner.emit(stream, chunk, truncated=truncated)


#: Grace before an unclaimed finished delegation is announced: a lead already
#: inside ``subagent_wait`` for it collects it first.
ANNOUNCE_GRACE = 0.2


def _track(
    ctx: ToolContext, manager: Any, task_id: str, title: str, task: asyncio.Future[Any]
) -> None:
    """Register a background run, and make sure its report is not lost.

    A lead may end its turn before collecting a run (it answered the user and
    stopped).  When the run finishes unclaimed, the lead is told: with a notice
    in its running turn, or with a new turn when it is idle — the way a
    background task's completion wakes Claude Code's main agent.
    """
    session = ctx.session
    core = ctx.core
    # The lead must collect (and may message) this run, so the two tools that
    # take its task_id come with it: a deferred subagent_wait was once called
    # with no arguments before its schema loaded ("task_ids is required").
    from snowpea_core.tools import deferred

    deferred.load(session, ("subagent_wait", "subagent_message"))
    manager.background[task_id] = BackgroundRun(
        task_id=task_id, parent_session_id=session.id, title=title, task=task
    )

    def announce() -> None:
        run = manager.background.get(task_id)
        if run is None or run.collected or session.interrupt.is_set() or session.closed_at:
            return
        label = f"{task_id}" + (f" ({title})" if title else "")
        note = (
            f"Background delegation {label} has finished. Call subagent_wait with "
            f"task_ids [\"{task_id}\"] to collect its report, then carry on."
        )
        turn = getattr(session, "turn_task", None)
        if turn is not None and not turn.done():
            session.pending_notices.append(note)
            from snowpea_core.session.notices import schedule_persist

            schedule_persist(core, session)
            return
        from snowpea_core.agent import loop as agent_loop

        agent_loop.start_turn(
            core,
            session,
            f"⟲ {title or task_id} finished",
            unattended=True,
            model_text=f"[system] {note}",
            origin="agent",
            origin_kind="subagent",
        )

    def done(_task: asyncio.Future[Any]) -> None:
        if hasattr(core, "sessions"):
            asyncio.get_running_loop().call_later(ANNOUNCE_GRACE, announce)

    task.add_done_callback(done)


def get_time(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    """The current date and time, local and UTC."""
    now = datetime.now().astimezone()
    utc = now.astimezone(UTC)
    return ToolResult(
        ok=True,
        output=(
            f"local: {now.isoformat(timespec='seconds')} ({now.strftime('%A')}, "
            f"{now.tzname()})\nutc: {utc.isoformat(timespec='seconds')}"
        ),
    )


async def _get_time(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return get_time(ctx, args)


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="delegate_task",
        category="delegate",
        description=descriptions.DELEGATE_TASK + BUILTIN_AGENT_HINT,
        input_schema={
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": (
                        "What the sub-agent should do, written so it needs no "
                        "other context than the project itself."
                    ),
                },
                "title": {
                    "type": "string",
                    "description": (
                        "A one-line title for this delegation in the user's "
                        "language, shown in the UI."
                    ),
                },
                "agent": {
                    "type": "string",
                    "description": (
                        "Name of an agent definition to run it as."
                        + BUILTIN_AGENT_HINT
                        + " Project, global, and plugin custom agent names also resolve "
                        "when present."
                    ),
                },
                "tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Restrict the sub-agent to these tool names.",
                },
                "force": {
                    "type": "boolean",
                    "description": (
                        "Run this even though an identical task is already in flight. "
                        "Only for a deliberate best-of-N comparison; the default refuses "
                        "a duplicate so two children never own the same work."
                    ),
                },
                "timeout": {
                    "type": "number",
                    "description": (
                        "Seconds to wait in the foreground (up to 3600). After this the child "
                        "keeps running and the call returns its task_id. Omit to wait for the "
                        "report. Has no effect with run_in_background."
                    ),
                },
                "execution_timeout": {
                    "type": "number",
                    "description": (
                        "Optional hard limit in seconds (up to 3600) per execution attempt, "
                        "after it starts. Stops the child and returns a partial result. "
                        "Omit unless the work itself must stop by this time."
                    ),
                },
                "model": {
                    "type": "string",
                    "description": (
                        "Run this one delegation on a specific model: a configured "
                        "profile id, a 'vendor:model' pair, or a bare vendor name. "
                        "'fast' is the user's fast model (browser.fastModel), or this "
                        "session's model when none is set. Outranks the agent's own "
                        "assignment; omit it to use that."
                    ),
                },
                "model_category": {
                    "type": "string",
                    "enum": list(MODEL_CATEGORIES),
                    "description": (
                        "'fast' for mechanical work, 'standard' otherwise; mapped to a "
                        "model by the user's settings. Ignored when model is given."
                    ),
                },
                "profile": {
                    "type": "string",
                    "enum": list(PROFILES),
                    "description": (
                        "'fork_self' starts the child from a copy of this conversation, "
                        "so the brief can be short; 'default' gives it only the brief."
                    ),
                },
                "readOnly": {
                    "type": "boolean",
                    "description": (
                        "Run the child read-only: plan mode, every change refused, and "
                        "anything that would need approval refused instead of asked. "
                        "For looking things up, e.g. reading pages in another tab."
                    ),
                },
                "run_in_background": {
                    "type": "boolean",
                    "description": (
                        "Return a task_id at once and keep working; collect the report "
                        "later with subagent_wait. Use it for independent work that can "
                        "run while you do something else."
                    ),
                },
            },
            "required": ["task"],
        },
        permission="delegate",
        run=delegate_task,
    ),
    Tool(
        name="subagent_wait",
        category="delegate",
        description=(
            "Wait for background delegations and return their reports. A wait timeout "
            "or user message can end the wait while the child keeps running."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "task_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "task_id values delegate_task returned.",
                },
                "timeout": {
                    "type": "number",
                    "description": "Seconds to wait (default 1800, maximum 3600).",
                },
            },
            "required": ["task_ids"],
        },
        permission="delegate",
        run=subagent_wait,
    ),
    Tool(
        name="subagent_message",
        category="delegate",
        description=(
            "Pass a message to a running delegation (a task_id from delegate_task or "
            "subagent_wait). The child reads it at its next step. Use it to relay what "
            "the user asked for mid-task to the one child it concerns."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "The delegation's task_id."},
                "message": {
                    "type": "string",
                    "description": "What the child should know or change, self-contained.",
                },
            },
            "required": ["task_id", "message"],
        },
        permission="delegate",
        run=subagent_message,
    ),
    Tool(
        name="get_time",
        category="interaction",
        description="The current date and time, in local time and UTC.",
        input_schema={"type": "object", "properties": {}},
        permission="read",
        run=_get_time,
    ),
)


__all__ = [
    "BUILTIN_AGENT_HINT",
    "NEXT_STEPS",
    "REPORT_HEAD_LINES",
    "REPORT_TAIL_LINES",
    "BUILTIN_AGENT_NAMES",
    "MAX_TIMEOUT",
    "NO_REPORT",
    "PARTIAL_REASONS",
    "TOOLS",
    "delegate_task",
    "get_time",
    "subagent_message",
    "subagent_wait",
    "delegation_language",
    "detected_language",
    "language_line",
    "last_user_text",
    "render_report",
]
