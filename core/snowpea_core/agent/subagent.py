"""Subagents: one delegated task, one child session (M7 contract §3).

A subagent is an ordinary agent turn that runs in its own :class:`Session`.
The child inherits the parent's workdir, mode, provider, execution backend and
origin surface; an :class:`~snowpea_core.agent.definition.AgentDefinition` may
override the model, the tool set, the permission mode and the system prompt.

Concurrency is a semaphore per parent session sized from the resolved
``agents.max_concurrent`` (global settings < project settings <
``session.create(maxConcurrent)``), so a parent that delegates four tasks with
a limit of two never has more than two running at once.

Three events land on the **parent** session, which is what a TUI renders::

    subagent.spawn  {agentId, name, task, status}
    subagent.update {agentId, status, lastText, usage}
    subagent.done   {agentId, status, summary, usage}

The child's own ``message.delta``, ``tool.call`` and ``turn.done`` events keep
flowing on the child session id, so a client that subscribes to everything sees
the whole tree.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from snowpea_core.agent.definition import AgentDefinition
from snowpea_core.agent.role_pick import PARENT, missing_role_policy, pick_agent
from snowpea_core.config.model_routing import (
    DEEP_ROLES,
    ModelRoute,
    deep_if_set,
    model_config_for,
    resolve_reference,
)
from snowpea_core.config.settings import THINKING_CHOICES
from snowpea_core.prompts.loader import PromptNotFound, load
from snowpea_core.providers.base import REDACTED, ChatMessage
from snowpea_core.server.protocol import AgentInfo
from snowpea_core.session import events
from snowpea_core.session.mode_guard import ModeCaller
from snowpea_core.tools.deferred import TOOL_SEARCH
from snowpea_core.tools.registry import ProgressEmitter
from snowpea_core.tools.renames import canonical_names

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.session.session import Session

log = logging.getLogger("snowpea.agent.subagent")


def role_file(name: str | None) -> str | None:
    """``name`` when ``prompts/roles/<name>.md`` exists, else ``None``.

    A project may ship its own role file and shadow the built-in one; a
    definition whose name matches no role simply composes without one.
    """
    if not name:
        return None
    try:
        load(f"roles/{name}")
    except PromptNotFound:
        return None
    return name


#: Statuses a record moves through, in order.
QUEUED = "queued"
RUNNING = "running"
DONE = "done"
ERROR = "error"
INTERRUPTED = "interrupted"

#: Kind reported by ``agent.list`` for a delegated child.
SUBAGENT_KIND = "subagent"

#: Records kept per parent session so ``agent.list`` stays bounded.
MAX_RECORDS = 200

#: Appended to a summary the child could not finish inside the output budget.
#: A caller reading a review has to be told it is incomplete, or it reads as a
#: short review rather than a cut-off one (CORE-reasoning-budget).
TRUNCATED_MARK = "[truncated at max_tokens after {count} continuations]"

#: Attribute the manager is cached under on :class:`Core`.
CORE_ATTR = "_subagents"

#: Tool calls kept from the end of a child's run.  A parent deciding what to do
#: with a child that ran out of budget (or time) needs to see where it was, not
#: a transcript (CORE-subagent-budget).
LAST_CALLS = 3

#: Characters of one remembered call's arguments.
CALL_ARG_CHARS = 120

#: Roles that are read-only by default unless a definition explicitly lists
#: a broader tool set.
READONLY_DEFAULT_AGENTS: frozenset[str] = frozenset({"explore", "explorer", "reviewer", "critic"})

#: Default tools for the read-only roles above.
READONLY_DEFAULT_TOOLS: frozenset[str] = frozenset({"read_file", "grep", "glob"})

#: Why the child's turn ended, as reported to the caller.  Mirrors
#: ``turn.done.reason`` with ``"complete"`` as the default.
COMPLETE = "complete"
BUDGET = "budget"
TIMEOUT = "timeout"

#: Appended to every brief so the child knows what it has to spend.
BUDGET_LINE = (
    "You have {n} tool rounds for this task. Leave enough of them to write your "
    "report: if you run out, the report is written for you and the work stops."
)

#: Reasons that mean the work did not finish and may be worth an automatic
#: re-issue (Hermes ``truncated`` / OMC "generate missing" — a new child turn,
#: not an extended budget on the same session).  ``timeout`` is deliberately
#: excluded: a caller's explicit timeout is a hard stop.
RETRYABLE_REASONS: frozenset[str] = frozenset({BUDGET, ERROR})

#: Caps how much of a prior report is pasted into a continuation brief.
CONTINUATION_SUMMARY_CHARS = 4000
CONTINUATION_CALLS = 8

#: Caps the structured checkpoint copied from the previous child session.  This
#: is intentionally larger than the report cap because tool outputs are often
#: where the useful state lives when a budget stop happens before a final
#: answer (CORE-subagent-budget-continuation).
CONTINUATION_CHECKPOINT_CHARS = 6000
CONTINUATION_MESSAGE_CHARS = 1200
CONTINUATION_TOOL_RESULT_CHARS = 1000
CONTINUATION_TRANSCRIPT_MESSAGES = 18

#: Live child tool snippets are only a bridge until the child report arrives.
LIVE_EVIDENCE_PER_CHILD = 6
LIVE_EVIDENCE_MARKER = "snowpea-child-live"
ATTEMPT_EVIDENCE_MARKER = "snowpea-child-attempt"
REPORTED_ATTEMPT_MARKERS = 200


def incomplete_retries_for(core: Any) -> int:
    """``agents.incompleteRetries``, floored at 0."""
    agents = getattr(getattr(core, "settings", None), "agents", None)
    raw = getattr(agents, "incompleteRetries", 3)
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 3


def is_incomplete(result: SubagentResult) -> bool:
    """True when the child stopped before finishing and a re-issue may help."""
    reason = (result.reason or "").lower()
    if reason in ("interrupted", "denied", PARENT):
        return False
    if reason == BUDGET:
        return True
    if reason == TIMEOUT:
        # A caller-provided timeout is a hard stop, not extra budget.  Retrying
        # it makes the manager appear to ignore the timeout and can repeat the
        # exact same long-running action.
        return False
    if reason == ERROR:
        if result.model_failed:
            # The child's model failed after its own same-model retries: the
            # delegation stops and says so; the lead or the person decides.
            return False
        # Validation refusals (empty task, unknown agent, duplicate) never
        # started a turn — re-issuing them would invent a new brief and hide
        # the refusal.  Only retry errors from a child that actually ran.
        return bool(result.last_calls) or int(result.rounds_used or 0) > 0
    return False


def continuation_brief(original: str, result: SubagentResult) -> str:
    """Brief for an automatic incomplete re-issue."""
    reason = (result.reason or "incomplete").strip() or "incomplete"
    summary = (result.summary or "").strip()
    if len(summary) > CONTINUATION_SUMMARY_CHARS:
        summary = summary[: CONTINUATION_SUMMARY_CHARS - 20].rstrip() + "\n…[truncated]"
    calls = list(result.last_calls or [])[-CONTINUATION_CALLS:]
    parts = [
        "Your previous attempt on this task did not finish "
        f"(reason: {reason}, roundsUsed: {result.rounds_used}"
        + (f"/{result.budget}" if result.budget else "")
        + "). Continue from that checkpoint and finish the work.",
        "",
        "Original task:",
        original.strip(),
    ]
    if summary:
        parts.extend(["", "Prior report / findings:", summary])
    checkpoint = (getattr(result, "checkpoint", "") or "").strip()
    if checkpoint:
        parts.extend(
            ["", "Prior session checkpoint (recent tool outputs and work state):", checkpoint]
        )
    if calls:
        parts.extend(
            ["", "Last tool calls from the prior attempt:"] + [f"- {call}" for call in calls]
        )
    parts.extend(
        [
            "",
            "Do not restart from scratch unless the prior findings are wrong. "
            "Finish what remains, then write your final report.",
        ]
    )
    return "\n".join(parts)


#: Characters of the normalised task text a fingerprint is taken over.  Two
#: briefs that agree on their first paragraphs are the same delegation however
#: they end (M15 §C2).
FINGERPRINT_CHARS = 400

#: Error a second, identical delegation gets while the first is still running.
DUPLICATE_CODE = "duplicate_task"


def new_agent_id() -> str:
    return f"a-{uuid.uuid4().hex[:12]}"


def fingerprint(agent: str | None, task: str) -> str:
    """The key two delegations are the same under: agent name + normalised task.

    Whitespace is collapsed and case dropped so a re-issued brief that differs
    only in wrapping still matches, and only the first
    :data:`FINGERPRINT_CHARS` characters count: the head of a brief is what
    says which job it is.
    """
    text = " ".join((task or "").split()).lower()[:FINGERPRINT_CHARS]
    return f"{(agent or '').strip().lower()}\x00{text}"


# ---------------------------------------------------------------------------
# backend sharing
# ---------------------------------------------------------------------------


def agent_guarded(core: Any, session: Any) -> bool:
    """True while ``session`` or a session it was delegated from is guarded.

    Read from the parent chain at each call, so a child started late (a
    background delegation, a team worker) is covered for as long as the
    guard lasts, and released with it (addendum 25).
    """
    seen: set[str] = set()
    current = session
    sessions = getattr(core, "sessions", None)
    while current is not None:
        if getattr(current, "agent_guard", False):
            return True
        parent_id = getattr(current, "parent_session_id", None)
        if not parent_id or parent_id in seen or sessions is None:
            return False
        seen.add(str(parent_id))
        current = sessions.get(str(parent_id))
    return False


def inherit_host(child: Any, parent: Any) -> None:
    """Give ``child`` its parent's browser host, workspace and client identity.

    A browser session's children (subagents, team workers and reviewers, a
    named agent it creates) run the browser's host tools too, re-bind with it
    when the browser reconnects (1.6.0), keep its per-session browser choice
    (addendum 9) and save into the same workspace.
    """
    child.host_tools_from = getattr(parent, "host_tools_from", None)
    child.workspace_dir = getattr(parent, "workspace_dir", None)
    child.origin_client_id = getattr(parent, "origin_client_id", None)
    child.browser_provider = getattr(parent, "browser_provider", None)
    # Results go where the parent's go (session/paths, 1.71.0).
    child.no_project = bool(getattr(parent, "no_project", False))
    # A session made from a guarded one keeps the guard for good (addendum 25).
    child.agent_guard = bool(getattr(child, "agent_guard", False)) or bool(
        getattr(parent, "agent_guard", False)
    )
    child.owned_by = getattr(parent, "owned_by", None)
    if getattr(parent, "origin_surface", None) == "browser":
        child.origin_surface = "browser"


class SharedBackend:
    """The parent's backend, minus the right to close it.

    A child session must run where its parent runs (``/backend docker`` has to
    move the whole tree, AC-18), but closing the child must not tear down a
    container the parent is still using.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    @property
    def kind(self) -> str:
        return str(self._inner.kind)

    @property
    def cwd(self) -> Any:
        return self._inner.cwd

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def close(self) -> None:
        """No-op: the parent owns the real backend."""
        return None


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------


@dataclass
class BackgroundRun:
    """One delegation running in the background; ``subagent_wait`` collects it."""

    task_id: str
    parent_session_id: str
    title: str
    task: asyncio.Task[SubagentResult]
    collected: bool = False


def fork_history(parent: Session) -> list[ChatMessage]:
    """The parent's conversation as a ``fork_self`` child starts from it.

    The trailing assistant message whose tool calls are still unanswered (the
    ``delegate_task`` call that is spawning this child, and any sibling calls)
    is left out with everything after it, so the copy ends on a state a
    provider accepts.  Sensitive tool output is not copied.
    """
    messages = list(parent.history.messages)
    answered: set[str] = {
        str(message.tool_call_id) for message in messages if message.role == "tool"
    }
    cut = len(messages)
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.role == "assistant" and message.tool_calls:
            if any(call.id not in answered for call in message.tool_calls):
                cut = index
            break
    copied: list[ChatMessage] = []
    for message in messages[:cut]:
        clone = replace(message)
        if clone.sensitive:
            clone.content = REDACTED
        copied.append(clone)
    return copied


@dataclass
class SubagentRecord:
    """One delegated run, from ``queued`` to ``done``/``error``."""

    agent_id: str
    name: str
    task: str
    parent_session_id: str
    #: Accepted while its parent was agent-switch guarded (addendum 25): the
    #: child stays guarded after the parent's guard is lifted, since its brief
    #: was written under it.
    guarded: bool = False
    #: One-line, user-language label the caller wrote for this delegation
    #: (``delegate_task(title=…)``); ``""`` when it did not write one, and the
    #: surface falls back to its own wording.
    title: str = ""
    status: str = QUEUED
    session_id: str | None = None
    #: ``fork_self``: the child starts from a copy of the parent's
    #: conversation instead of only the brief (1.7.0).
    fork: bool = False
    #: ``delegate_task {readOnly: true}``: plan mode, mutations and asks refused.
    read_only: bool = False
    summary: str = ""
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    #: Why the child's turn ended: ``complete`` | ``budget`` | ``error`` |
    #: ``timeout`` | ``interrupted`` | ``denied`` (CORE-subagent-budget).
    reason: str = ""
    #: Tool rounds the child's turn used, as the loop counted them.
    rounds_used: int = 0
    #: The round budget cap resolved for this turn.
    budget: int = 0
    #: The last :data:`LAST_CALLS` tool calls the child made, newest last.
    last_calls: list[str] = field(default_factory=list)
    #: True when the child's turn ended because its model failed (after the
    #: loop's same-model retries); such a child is never re-issued.
    model_failed: bool = False
    #: True when the child's last answer still ended at the output limit.
    truncated: bool = False
    #: How many times that answer was resumed before it was given up on.
    continuations: int = 0
    #: Tool names whose calls were denied while this child still ran on.
    denied_tools: list[str] = field(default_factory=list)
    #: Caller's explicit model override for this one delegation, resolved from
    #: ``delegate_task(model=…)`` / ``agent.spawn(model=…)``.  Highest rung of
    #: the precedence chain (CORE-model-assignment).
    provider_override: str | None = None
    model_override: str | None = None
    #: Key this delegation is deduplicated under while it runs (M15 §C2).
    task_fingerprint: str = ""
    #: Where this child's progress is republished as ``tool.progress`` on the
    #: delegating tool call; set by ``delegate_task`` when a surface is
    #: listening, ``None`` otherwise (IDE-PROGRESS D2).
    progress: ProgressEmitter | None = field(default=None, repr=False, compare=False)
    #: Steer prompts to inject when the child session starts or reaches its
    #: next model round.
    pending_steers: list[tuple[str, str]] = field(default_factory=list)
    #: The ``delegate_task`` call this record works for (its ``bg-…`` task id),
    #: shared by the continuation re-issues, so ``subagent_message`` can reach
    #: whichever attempt is running.
    run_id: str = ""
    #: Tools the child may never exceed: the session's root agent's, when that
    #: agent is narrower than what the child would get (host-security-review).
    tool_ceiling: set[str] | None = None
    #: Bounded recent transcript/tool-output checkpoint captured before the
    #: child session is closed.  This is what lets an automatic continuation
    #: resume from facts the prior child learned even when it hit the tool-round
    #: budget before writing a final report.
    checkpoint: str = ""

    @property
    def ok(self) -> bool:
        return self.status == DONE

    def usage(self) -> dict[str, int]:
        return {"inputTokens": self.input_tokens, "outputTokens": self.output_tokens}

    def info(self) -> AgentInfo:
        return AgentInfo(
            name=self.name or self.agent_id,
            description=self.task,
            kind=SUBAGENT_KIND,
            source="subagent",
            status=self.status,
            task=self.task,
            agentId=self.agent_id,
            sessionId=self.session_id,
            parentSessionId=self.parent_session_id,
        )


@dataclass
class SubagentResult:
    """What :meth:`SubagentManager.run` hands back to its caller."""

    agent_id: str
    ok: bool
    summary: str
    status: str = DONE
    error: str | None = None
    session_id: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    #: ``complete`` | ``budget`` | ``error`` | ``timeout`` | ``interrupted`` | ``parent``.
    reason: str = COMPLETE
    #: Role / definition name the child ran as, or ``""`` when anonymous.
    name: str = ""
    #: Tool rounds the child used, and the last few calls it made.
    rounds_used: int = 0
    budget: int = 0
    last_calls: list[str] = field(default_factory=list)
    #: Tool names whose calls were denied while this child still reported.
    denied_tools: list[str] = field(default_factory=list)
    #: The child's model failed; :func:`is_incomplete` does not re-issue it.
    model_failed: bool = False
    #: Bounded recent transcript/tool-output checkpoint for automatic
    #: continuations.  Not shown directly in the normal parent report; it is
    #: fed into the next child brief when incompleteRetries allows a retry.
    checkpoint: str = ""


# ---------------------------------------------------------------------------
# the child's event watcher
# ---------------------------------------------------------------------------


class _ChildWatcher:
    """A pseudo-connection subscribed to the child session.

    It exists so the parent learns what the child is doing without the agent
    loop knowing anything about subagents: it counts usage, keeps the last text
    and republishes progress as ``subagent.update`` on the parent.
    """

    closed = False

    def __init__(self, manager: SubagentManager, record: SubagentRecord) -> None:
        self._manager = manager
        self._record = record

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if method != "session.event":
            return
        kind = params.get("kind")
        payload = params.get("payload") or {}
        record = self._record
        if kind == "usage":
            record.input_tokens += int(payload.get("inputTokens") or 0)
            record.output_tokens += int(payload.get("outputTokens") or 0)
            # A child that has been running for minutes with nothing said is
            # indistinguishable from a stuck one unless its meter moves; one
            # update per model round is what lets a surface show it.
            await self._manager.emit_update(record)
            return
        if kind == "message.done":
            text = str(payload.get("text") or "")
            record.truncated = bool(payload.get("truncated"))
            record.continuations = int(payload.get("continuations") or 0)
            if not text:
                return
            record.summary = text
            await self._manager.emit_update(record, last_text=text)
            return
        if kind == "turn.done":
            record.reason = str(payload.get("reason") or COMPLETE)
            return
        if kind == "error":
            # The child's own failure ("unknown provider vendor: hon2") is the
            # only explanation the parent will get; without it an errored turn
            # read as an empty success and the lead re-delegated blind.
            message = str(payload.get("message") or "").strip()
            if message:
                record.error = message
            return
        if kind == "tool.result":
            if _is_denied_tool_result(payload):
                record.denied_tools.append(str(payload.get("name") or "tool"))
            self._queue_tool_evidence(payload)
            return
        if kind == "tool.call":
            # Whatever the child said before reaching for a tool was not its
            # answer — the turn went on after it.  Anything kept from an
            # earlier ``message.done`` is dropped here, so the summary can
            # only ever be text that nothing followed (CORE-subagent-budget).
            record.summary = ""
            record.last_calls.append(_call_summary(payload))
            del record.last_calls[:-LAST_CALLS]
            await self._manager.emit_update(
                record, last_text=f"calling {payload.get('name') or 'a tool'}"
            )

    def _queue_tool_evidence(self, payload: dict[str, Any]) -> None:
        """Let a lead's next round see live results, even from background children."""
        from snowpea_core.commands.registry import _redact_command_text

        record = self._record
        parent = self._manager.core.sessions.get(record.parent_session_id)
        if parent is None:
            return
        meta = payload.get("meta")
        sensitive = isinstance(meta, dict) and bool(meta.get("sensitive"))
        output = REDACTED if sensitive else str(payload.get("output") or payload.get("error") or "")
        marker = _child_live_marker(record.agent_id, record.session_id)
        note = (
            _redact_command_text(
                f"{marker}\n"
                f"Child tool evidence (not a completion verdict): agentId={record.agent_id}; "
                f"sessionId={record.session_id}; callId={payload.get('callId')}; "
                f"tool={payload.get('name')}; ok={payload.get('ok')}; "
                f"result: {_clip_middle(output, 1200)}"
            )
        )
        _append_bounded_child_notice(parent, marker, note, LIVE_EVIDENCE_PER_CHILD)
        from snowpea_core.session.notices import schedule_persist

        schedule_persist(self._manager.core, parent)


# ---------------------------------------------------------------------------
# the manager
# ---------------------------------------------------------------------------


class SubagentManager:
    """Spawns child agent runs under a per-parent concurrency limit."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self._records: dict[str, SubagentRecord] = {}
        self._order: list[str] = []
        self._semaphores: dict[str, tuple[int, asyncio.Semaphore]] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        #: ``delegate_task(run_in_background=true)`` runs, by task id (1.7.0).
        self.background: dict[str, BackgroundRun] = {}

    # -- concurrency ---------------------------------------------------
    def limit_for(self, parent: Session) -> int:
        """Resolved ``agents.max_concurrent`` for this parent session."""
        configured = getattr(parent, "max_concurrent", None)
        if configured:
            return max(1, int(configured))
        return max(1, self.core.sessions.max_concurrent(parent.workdir))

    def semaphore_for(self, parent: Session) -> asyncio.Semaphore:
        """One semaphore per parent, rebuilt if the limit changed."""
        limit = self.limit_for(parent)
        current = self._semaphores.get(parent.id)
        if current is None or current[0] != limit:
            current = (limit, asyncio.Semaphore(limit))
            self._semaphores[parent.id] = current
        return current[1]

    # -- records -------------------------------------------------------
    def _remember(self, record: SubagentRecord) -> None:
        self._records[record.agent_id] = record
        self._order.append(record.agent_id)
        while len(self._order) > MAX_RECORDS:
            self._records.pop(self._order.pop(0), None)

    def records(self) -> list[SubagentRecord]:
        return [self._records[key] for key in self._order if key in self._records]

    def active(self) -> list[SubagentRecord]:
        """Queued and running children — what ``agent.list`` reports."""
        return [record for record in self.records() if record.status in (QUEUED, RUNNING)]

    def descendants(self, parent_session_id: str) -> list[SubagentRecord]:
        """Live children below ``parent_session_id``, recursively."""
        out: list[SubagentRecord] = []
        frontier = [parent_session_id]
        seen: set[str] = set()
        while frontier:
            parent_id = frontier.pop()
            if parent_id in seen:
                continue
            seen.add(parent_id)
            for record in self.records():
                if record.parent_session_id != parent_id:
                    continue
                if record.status not in (QUEUED, RUNNING):
                    continue
                out.append(record)
                if record.session_id:
                    frontier.append(record.session_id)
        return out

    def queue_steer(self, record: SubagentRecord, source_turn_id: str, text: str) -> None:
        if any(turn_id == source_turn_id for turn_id, _ in record.pending_steers):
            return
        record.pending_steers.append((source_turn_id, text))

    def message_run(self, parent_session_id: str, run_id: str, text: str) -> int:
        """Hand ``text`` to the live child(ren) working for ``run_id``; how many.

        A started child gets it at its next model round; one still queued gets
        it when it starts.
        """
        reached = 0
        for record in self.records():
            if record.run_id != run_id or record.parent_session_id != parent_session_id:
                continue
            if record.status not in (QUEUED, RUNNING):
                continue
            child = self.core.sessions.get(record.session_id) if record.session_id else None
            if child is None:
                self.queue_steer(record, f"lead:{uuid.uuid4().hex}", text)
            else:
                child.lead_messages.append(text)
            reached += 1
        return reached

    def take_pending_steers(self, session_id: str) -> list[tuple[str, str]]:
        for record in self.records():
            if record.session_id == session_id:
                pending = list(record.pending_steers)
                record.pending_steers.clear()
                return pending
        return []

    async def interrupt_descendants(self, parent_session_id: str) -> None:
        """Set interrupt on every live child below ``parent_session_id``."""
        for record in self.descendants(parent_session_id):
            if record.session_id:
                child = self.core.sessions.get(record.session_id)
                if child is not None:
                    child.interrupt.set()
                    from snowpea_core.agent import loop as agent_loop

                    await agent_loop.flush_queued_turns(self.core, child)
            elif record.status == QUEUED:
                record.status = INTERRUPTED
                record.reason = INTERRUPTED
                record.error = "interrupted"
                task = self._tasks.get(record.agent_id)
                if task is not None and not task.done():
                    task.cancel()

    def infos(self, *, include_finished: bool = False) -> list[AgentInfo]:
        source = self.records() if include_finished else self.active()
        return [record.info() for record in source]

    def get(self, agent_id: str) -> SubagentRecord | None:
        return self._records.get(agent_id)

    # -- events --------------------------------------------------------
    async def _emit(self, parent_id: str, event: events.Event) -> None:
        try:
            await self.core.hub.emit_event(parent_id, event)
        except Exception:  # noqa: BLE001 - a dead parent must not kill the child
            log.debug("could not emit %s on %s", event[0], parent_id, exc_info=True)

    async def emit_spawn(self, record: SubagentRecord) -> None:
        await self._emit(
            record.parent_session_id,
            (
                "subagent.spawn",
                {
                    "agentId": record.agent_id,
                    "name": record.name,
                    "task": record.task,
                    "title": record.title,
                    "status": record.status,
                    "sessionId": record.session_id,
                },
            ),
        )

    async def emit_update(self, record: SubagentRecord, *, last_text: str = "") -> None:
        # A delegation is a tool call that can run for minutes; the child's own
        # last line is the only progress it has (IDE-PROGRESS D2).  Advisory,
        # like every ``tool.progress``: the delegation's ``tool.result`` still
        # carries the answer.
        if record.progress is not None and last_text:
            await record.progress.emit("stdout", last_text)
        await self._emit(
            record.parent_session_id,
            (
                "subagent.update",
                {
                    "agentId": record.agent_id,
                    "status": record.status,
                    "title": record.title,
                    "text": last_text,
                    "lastText": last_text,
                    "name": record.name,
                    "sessionId": record.session_id,
                    "usage": record.usage(),
                },
            ),
        )

    async def emit_done(self, record: SubagentRecord) -> None:
        await self._emit(
            record.parent_session_id,
            (
                "subagent.done",
                {
                    "agentId": record.agent_id,
                    "ok": record.ok,
                    "title": record.title,
                    "result": record.summary,
                    "status": record.status,
                    "summary": record.summary or (record.error or ""),
                    "usage": record.usage(),
                    "name": record.name,
                    "sessionId": record.session_id,
                    "reason": record.reason or COMPLETE,
                    "rounds": record.rounds_used,
                    "budget": record.budget,
                    "deniedCalls": len(record.denied_tools),
                    "deniedTools": list(dict.fromkeys(record.denied_tools)),
                },
            ),
        )

    # -- definitions ---------------------------------------------------
    def _is_named(self, name: str | None) -> bool:
        registry = getattr(self.core, "named_agents", None)
        if not name or registry is None:
            return False
        try:
            return registry.get(name) is not None
        except Exception:  # noqa: BLE001 - a registry that is not up yet
            return False

    def definition(self, parent: Session, name: str | None) -> AgentDefinition | None:
        """Look up ``name`` among the definitions visible from the parent."""
        if not name:
            return None
        from snowpea_core.commands.agent_cmd import definitions_for

        for defn in definitions_for(self.core, parent.workdir):
            if defn.name == name:
                return defn
        return None

    # -- the run --------------------------------------------------------
    def new_record(
        self, parent: Session, task: str, agent: str | None, title: str = ""
    ) -> SubagentRecord:
        """Register a queued record; its id is what ``agent.spawn`` answers."""
        brief = (task or "").strip()
        record = SubagentRecord(
            agent_id=new_agent_id(),
            name=agent or "",
            task=brief,
            parent_session_id=parent.id,
            title=(title or "").strip(),
            task_fingerprint=fingerprint(agent, brief),
            guarded=agent_guarded(self.core, parent),
        )
        self._remember(record)
        return record

    def duplicate_of(self, record: SubagentRecord) -> SubagentRecord | None:
        """A sibling already running this very task, or ``None``.

        One task, one agent: while a child is working, a second delegation of
        the same brief under the same parent is refused rather than spawned,
        because two children editing the same files is how a parent gets two
        half-finished versions of one change (M15 §C2).
        """
        if not record.task_fingerprint:
            return None
        for other in self.records():
            if other.agent_id == record.agent_id:
                continue
            if other.parent_session_id != record.parent_session_id:
                continue
            if other.status not in (QUEUED, RUNNING):
                continue
            if other.task_fingerprint == record.task_fingerprint:
                return other
        return None

    def spawn(
        self,
        parent: Session,
        task: str,
        *,
        agent: str | None = None,
        tools: list[str] | None = None,
        timeout: float | None = None,
        model: str | None = None,
        title: str = "",
        force: bool = False,
    ) -> tuple[str, asyncio.Task[SubagentResult]]:
        """Start a subagent in the background; returns its id and its task.

        ``agent.spawn`` answers the moment the id exists, because a client wants
        the correlation id now and the events later.
        """
        record = self.new_record(parent, task, agent, title)
        runner = asyncio.ensure_future(
            self.run(
                parent,
                task,
                agent=agent,
                tools=tools,
                timeout=timeout,
                record=record,
                model=model,
                title=title,
                force=force,
            )
        )
        return record.agent_id, runner

    async def run(
        self,
        parent: Session,
        task: str,
        *,
        agent: str | None = None,
        tools: list[str] | None = None,
        timeout: float | None = None,
        record: SubagentRecord | None = None,
        model: str | None = None,
        title: str = "",
        progress: ProgressEmitter | None = None,
        force: bool = False,
        prefer: tuple[str, ...] | list[str] | None = None,
        fork: bool = False,
        run_id: str = "",
        explicit_agent: bool | None = None,
        read_only: bool = False,
        _allow_incomplete_retry: bool = True,
    ) -> SubagentResult:
        """Delegate ``task`` to a child session and return its final answer.

        ``model`` is a one-shot override — a profile id, ``vendor:model`` or a
        bare vendor — and outranks everything else for this delegation only
        (CORE-model-assignment).  An unresolvable reference is refused rather
        than silently ignored: the caller asked for a specific model.

        When ``agent`` is omitted, ``prefer`` names specialised roles to try
        first (team roster / builtins); then ``agents.generalAgent``; then
        ``agents.missingRole`` decides among generalist, anonymous child, or
        asking the parent to do the work (``reason: parent``).

        When the child stops incomplete (budget / timeout / empty error), the
        manager re-issues the work up to ``agents.incompleteRetries`` times
        with a continuation brief (Hermes/OMC: re-issue, do not extend the
        same turn).  Pass ``_allow_incomplete_retry=False`` for the inner
        attempts themselves.

        ``explicit_agent`` (default: whether ``agent`` is given) says the
        caller's user named ``agent``; a code default such as ``/team``'s
        ``executor`` passes ``False`` so a root narrower than it caps the child
        instead of refusing it (see :meth:`_narrowing`).
        """
        brief = (task or "").strip()
        if explicit_agent is None:
            explicit_agent = bool(agent)
        prefer_roles = tuple(str(name).strip() for name in (prefer or ()) if str(name).strip())
        result = await self._run_once(
            parent,
            brief,
            agent=agent,
            tools=tools,
            timeout=timeout,
            record=record,
            model=model,
            title=title,
            progress=progress,
            force=force,
            prefer=prefer_roles,
            fork=fork,
            run_id=run_id,
            explicit_agent=explicit_agent,
            read_only=read_only,
        )
        self._report_attempt(parent, result)
        if not _allow_incomplete_retry:
            return result
        if result.reason == PARENT:
            return result
        retries = incomplete_retries_for(self.core)
        attempt = 0
        while attempt < retries and is_incomplete(result):
            if parent.interrupt.is_set():
                break
            attempt += 1
            cont_title = f"{title} (continue {attempt})" if title else f"continue {attempt}"
            log.info(
                "subagent incomplete (reason=%s); re-issuing %d/%d for parent %s",
                result.reason,
                attempt,
                retries,
                parent.id,
            )
            nxt = await self._run_once(
                parent,
                continuation_brief(brief, result),
                agent=agent or (result.name or None),
                explicit_agent=explicit_agent,
                tools=tools,
                timeout=timeout,
                record=None,
                model=model,
                title=cont_title,
                progress=progress,
                force=True,
                prefer=prefer_roles,
                run_id=run_id,
                read_only=read_only,
            )
            self._report_attempt(parent, nxt)
            # Prefer the continuation's answer; keep prior findings if the
            # retry came back emptier than the first attempt.
            if not (nxt.summary or "").strip() and (result.summary or "").strip():
                nxt.summary = (
                    f"{result.summary.rstrip()}\n\n"
                    f"(continue {attempt} added no further report; "
                    f"reason: {nxt.reason})"
                )
            result = nxt
        return result

    def _report_attempt(self, parent: Session, result: SubagentResult) -> None:
        """Carry every child attempt, not just the last retry, to the next model call.

        Queue rather than inserting inside an outstanding parent tool batch.
        Full child tool evidence is persisted under the referenced child session.
        """
        from snowpea_core.commands.registry import _redact_command_text

        _drop_child_live_evidence(parent, result.agent_id, result.session_id)
        marker = _attempt_marker(result)
        if marker in parent.reported_child_attempts:
            return
        note = (
            _redact_command_text(
                "\n".join(
                    [
                        marker,
                        "Delegation evidence (do not treat a partial report as completion):",
                        f"agentId: {result.agent_id}; sessionId: {result.session_id or 'none'}",
                        f"role: {result.name}; status: {result.status}; reason: {result.reason}",
                        f"roundsUsed: {result.rounds_used}; budget: {result.budget}",
                        f"report: {_clip_middle(result.summary or '', 1000)}",
                        f"error: {_clip_middle(result.error or '', 300)}",
                        f"deniedTools: {', '.join(result.denied_tools)}",
                        f"recent evidence: {_clip_middle(result.checkpoint, 1000)}",
                    ]
                )
            )
        )
        # Replayed identical terminal events should not queue the same failed
        # attempt report forever.
        parent.pending_notices = [
            notice for notice in parent.pending_notices if not notice.startswith(marker)
        ]
        parent.pending_notices.append(note)
        parent.reported_child_attempts.append(marker)
        del parent.reported_child_attempts[:-REPORTED_ATTEMPT_MARKERS]
        from snowpea_core.session.notices import schedule_persist

        schedule_persist(self.core, parent)

    async def _run_once(
        self,
        parent: Session,
        task: str,
        *,
        agent: str | None = None,
        tools: list[str] | None = None,
        timeout: float | None = None,
        record: SubagentRecord | None = None,
        model: str | None = None,
        title: str = "",
        progress: ProgressEmitter | None = None,
        force: bool = False,
        prefer: tuple[str, ...] = (),
        fork: bool = False,
        run_id: str = "",
        explicit_agent: bool | None = None,
        read_only: bool = False,
    ) -> SubagentResult:
        """One child turn with no incomplete re-issue.

        ``explicit_agent`` says the caller named ``agent`` (default: whether
        ``agent`` is given); only an agent the caller named is refused for
        being broader than the root, an auto-picked one is narrowed instead.
        """
        brief = (task or "").strip()
        if explicit_agent is None:
            explicit_agent = bool(agent)
        # Resolve role: explicit → prefer → general → missingRole policy.
        if not agent:
            agent = pick_agent(parent, self, prefer, core=self.core, allow_general=True)
        if not agent and missing_role_policy(self.core) == "parent":
            if record is None:
                record = self.new_record(parent, task, None, title)
            record.status = DONE
            record.reason = PARENT
            record.summary = (
                "No suitable team agent for this task. Do it yourself "
                "in this session — do not re-delegate unchanged.\n\n"
                f"Task:\n{brief}"
            )
            await self.emit_spawn(record)
            await self.emit_done(record)
            return self._result(record)
        # else: anonymous child when agent is still None (missingRole=anonymous
        # or general with no matching definition).

        if record is None:
            record = self.new_record(parent, task, agent, title)
        elif agent and not record.name:
            record.name = agent
        record.fork = record.fork or fork
        record.read_only = record.read_only or read_only
        if run_id:
            record.run_id = run_id
        if not record.task_fingerprint:
            record.task_fingerprint = fingerprint(agent, brief)
        if progress is not None:
            record.progress = progress
        if not force:
            running = self.duplicate_of(record)
            if running is not None:
                await self.emit_spawn(record)
                return await self._refuse(
                    record,
                    f"{DUPLICATE_CODE}: {running.agent_id} is already working on this; "
                    "wait for its report or change the task",
                )
        if model:
            route = resolve_reference(
                self.core.settings,
                model,
                config=model_config_for(self.core.settings, parent.workdir),
            )
            if not route.resolved():
                record.status = ERROR
                record.error = (
                    f"unknown model {model!r}: not a profile id, a 'vendor:model' pair "
                    "or a known vendor"
                )
                record.reason = ERROR
                await self.emit_spawn(record)
                await self.emit_done(record)
                return self._result(record)
            unusable = self._unusable_vendor(route.provider, route.model)
            if unusable:
                # A well-formed 'vendor:model' for a vendor this machine has no
                # credential for used to reach the child and fail there with no
                # message; the parent then re-delegated blind.
                record.status = ERROR
                record.error = unusable
                record.reason = ERROR
                await self.emit_spawn(record)
                await self.emit_done(record)
                return self._result(record)
            record.provider_override, record.model_override = route.provider, route.model
        if agent:
            record.name = agent
        await self.emit_spawn(record)
        if not brief:
            record.status = ERROR
            record.error = "delegate_task needs a non-empty task"
            record.reason = ERROR
            await self.emit_done(record)
            return self._result(record)

        if parent.team_agents and agent:
            # A persistent named agent is one the user invented; a team
            # roster never hides it.
            if agent not in parent.team_agents and not self._is_named(agent):
                return await self._refuse(
                    record,
                    f"agent '{agent}' is not in active team '{parent.team}'; choose one of: "
                    + ", ".join(parent.team_agents),
                )
        defn = self.definition(parent, agent)
        if agent and defn is None:
            return await self._refuse(record, f"unknown agent '{agent}'")
        refusal = self._narrowing(parent, record, defn, tools, explicit=explicit_agent)
        if refusal:
            return await self._refuse(record, refusal)

        semaphore = self.semaphore_for(parent)
        current = asyncio.current_task()
        if current is not None:
            self._tasks[record.agent_id] = current
        try:
            async with semaphore:
                if parent.interrupt.is_set() or record.status == INTERRUPTED:
                    record.status = INTERRUPTED
                    record.reason = INTERRUPTED
                    record.error = "interrupted"
                    await self.emit_done(record)
                    return self._result(record)
                record.status = RUNNING
                await self.emit_update(record, last_text="started")
                await self._execute(parent, record, brief, defn, tools, timeout)
        except asyncio.CancelledError:
            record.status = INTERRUPTED
            record.error = "interrupted"
            record.reason = INTERRUPTED
            await self.emit_done(record)
            return self._result(record)
        except Exception as exc:  # noqa: BLE001 - a broken child is a failed task
            log.exception("subagent %s failed", record.agent_id)
            record.status = ERROR
            record.error = f"{type(exc).__name__}: {exc}"
            record.reason = ERROR
        finally:
            self._tasks.pop(record.agent_id, None)

        if record.status == RUNNING:
            record.status = DONE
        await self.emit_done(record)
        return self._result(record)

    def _unusable_vendor(self, vendor: str | None, model: str | None = None) -> str | None:
        """Why ``vendor`` cannot run a delegation here, or ``None`` when it can."""
        registry = getattr(self.core, "providers", None)
        if not vendor or registry is None:
            return None
        try:
            # Building the provider is the real test: it honours a forced
            # provider (tests, SNOWPEA_PROVIDER) and fails exactly when the
            # child would.
            registry.get(vendor, model)
            return None
        except Exception:
            pass
        profiles = sorted(self.core.settings.models.profiles)
        choices = ", ".join(profiles) if profiles else "(no model profiles)"
        return (
            f"model vendor {vendor!r} is not configured on this machine; "
            f"use one of: {choices}, or omit model to use the agent's own assignment"
        )

    def _result(self, record: SubagentRecord) -> SubagentResult:
        """One place that turns a record into what the caller reads."""
        reason = record.reason or (COMPLETE if record.ok else ERROR)
        failed = reason == ERROR and not record.summary.strip()
        return SubagentResult(
            agent_id=record.agent_id,
            ok=False if failed else (record.ok if reason != PARENT else True),
            summary=record.summary,
            status=record.status,
            error=record.error or ("the sub-agent's turn ended in an error" if failed else None),
            session_id=record.session_id,
            usage=record.usage(),
            reason=reason,
            name=record.name or "",
            rounds_used=record.rounds_used,
            budget=record.budget,
            last_calls=list(record.last_calls),
            denied_tools=list(record.denied_tools),
            model_failed=record.model_failed,
            checkpoint=record.checkpoint,
        )

    def _root_of(self, parent: Session) -> Session:
        """The human session a chain of delegations started from.

        ``/team`` hands the manager a stand-in parent that only borrows the
        lead's id (its workdir a worktree, its agent and tools not copied); the
        registered session under that id is the one measured, so a team worker
        is held to the same root as a ``delegate_task`` child.
        """
        root = self.core.sessions.get(parent.id) or parent
        for _ in range(16):
            parent_id = getattr(root, "parent_session_id", None)
            if getattr(root, "kind", "chat") != "subagent" or not parent_id:
                break
            above = self.core.sessions.get(parent_id)
            if above is None:
                break
            root = above
        return root

    def _root_tools(self, root: Session) -> set[str] | None:
        """The root agent's tools; ``None`` when it may use every tool."""
        name = getattr(root, "agent", None)
        defn = self.definition(root, name) if name else None
        if defn is not None:
            listed = defn.tool_list()
            return set(listed) if listed is not None else None
        allowed = getattr(root, "allowed_tools", None)
        return set(allowed) if allowed is not None else None

    def _narrowing(
        self,
        parent: Session,
        record: SubagentRecord,
        defn: AgentDefinition | None,
        tools: list[str] | None,
        *,
        explicit: bool,
    ) -> str | None:
        """Refuse a child broader than the root agent, or cap it to the root's tools.

        A delegation may narrow the session's root agent, never widen it: a
        ``browser`` root must not reach ``shell`` through ``browser-code``
        (host-security-review). A child the caller named is refused with the
        reason; an auto-picked or unnamed one is capped at the root's tools.
        ``agents.allowBroaderChildren`` turns the check off.
        """
        if getattr(self.core.settings.agents, "allowBroaderChildren", False):
            return None
        root = self._root_of(parent)
        ceiling = self._root_tools(root)
        if ceiling is None:
            return None
        child = _child_tools(defn, tools)
        extra = None if child is None else sorted(child - ceiling - {TOOL_SEARCH})
        if extra == []:
            return None
        if explicit and record.name:
            reach = "every tool" if extra is None else ", ".join(extra)
            root_name = getattr(root, "agent", None) or "the session's agent"
            return (
                f"agent '{record.name}' refused: it may use tools the session's root agent "
                f"'{root_name}' does not have ({reach}). A delegated agent may only narrow "
                "the root agent's tools. Pick an agent within those tools, or the user can "
                "allow broader children with the setting agents.allowBroaderChildren."
            )
        record.tool_ceiling = ceiling
        return None

    async def _refuse(self, record: SubagentRecord, message: str) -> SubagentResult:
        record.status = ERROR
        record.error = message
        record.reason = ERROR
        await self.emit_done(record)
        return self._result(record)

    async def _execute(
        self,
        parent: Session,
        record: SubagentRecord,
        task: str,
        defn: AgentDefinition | None,
        tools: list[str] | None,
        timeout: float | None,
    ) -> None:
        """Create the child session, run one turn, collect the answer."""
        from snowpea_core.agent import loop as agent_loop

        child = await self._child_session(parent, record, defn)
        record.session_id = child.id
        child.lead_messages.extend(text for _source, text in record.pending_steers)
        record.pending_steers.clear()
        watcher = _ChildWatcher(self, record)
        self.core.hub.subscribe(watcher, child.id)
        try:
            self._apply_definition(child, defn, tools)
            if record.tool_ceiling is not None:
                current = child.allowed_tools
                child.allowed_tools = (
                    set(record.tool_ceiling) if current is None else current & record.tool_ceiling
                )
            if record.fork:
                child.history.extend(fork_history(parent))
            # The child is told its own budget, because it is the one that has
            # to spend it: a worker that knows it has N rounds reads what it
            # needs and reports, instead of being cut off mid-survey
            # (CORE-subagent-budget).
            rounds = agent_loop.tool_rounds_for(self.core, child)
            record.budget = rounds
            brief = f"{task}\n\n{BUDGET_LINE.format(n=rounds)}"
            coro = agent_loop.run_turn(self.core, child, brief, unattended=child.unattended)
            if timeout and timeout > 0:
                await asyncio.wait_for(coro, timeout=timeout)
            else:
                await coro
            record.rounds_used = int(getattr(child, "rounds_used", 0) or 0)
            record.model_failed = bool(getattr(child, "provider_failure", None))
            if not record.summary:
                record.summary = _last_assistant_text(child)
            if (record.reason or "").lower() == ERROR:
                record.status = ERROR
            if record.truncated:
                record.summary = (
                    f"{record.summary}\n\n{TRUNCATED_MARK.format(count=record.continuations)}"
                ).strip()
            if (record.reason or "").lower() == "denied" and not record.summary.strip():
                record.status = ERROR
                denied = ", ".join(dict.fromkeys(record.denied_tools)) or "a tool call"
                record.error = f"the subagent stopped after a denied call ({denied})"
            if (record.reason or "").lower() == INTERRUPTED:
                record.status = INTERRUPTED
                record.error = "interrupted"
        except TimeoutError:
            child.interrupt.set()
            record.status = ERROR
            record.reason = TIMEOUT
            record.rounds_used = int(getattr(child, "rounds_used", 0) or 0)
            record.error = f"the subagent did not finish within {timeout:g}s"
        finally:
            if not record.checkpoint:
                record.checkpoint = _conversation_checkpoint(child)
            self.core.hub.unsubscribe(watcher)
            try:
                await self.core.sessions.close(child.id)
            except Exception:  # noqa: BLE001 - closing is best effort
                log.debug("could not close child session %s", child.id, exc_info=True)

    async def _child_session(
        self, parent: Session, record: SubagentRecord, defn: AgentDefinition | None
    ) -> Session:
        """A fresh session that inherits the parent and obeys the definition."""
        mode = parent.mode
        read_only = record.read_only or bool(getattr(parent, "read_only", False))
        if read_only:
            mode = "plan"
        elif defn is not None and defn.permission not in ("", "inherit", None):
            # A definition may narrow its child's mode, never widen the
            # parent's: a plan-mode parent cannot spawn an accept-mode child
            # (addendum 18).
            from snowpea_core.permissions.policy import MODE_STRICTNESS, stricter_mode

            if defn.permission in MODE_STRICTNESS:
                mode = stricter_mode(parent.mode, str(defn.permission))  # type: ignore[assignment]
        definition_model = (
            defn.model if defn is not None and defn.model and defn.model != "inherit" else None
        )
        # ``route_for`` owns the whole precedence chain — there is no second
        # copy of it here any more.  The old bypass resolved a definition's
        # ``model:`` through ``_split_model``, which never consulted
        # ``models.profiles``, so a *valid profile id* in an agent .md was read
        # as a vendor name and the child died at its first turn with
        # "unknown provider vendor: fast" (CORE-model-assignment B-P1-1).
        #
        # The parent's own route is passed as the session pin: it is what the
        # child inherits when neither an explicit override, an assignment, a
        # definition nor a default has anything to say.
        provider, model = (record.provider_override, record.model_override)
        # A planner, architect or critic thinks on ``models.categories.deep``
        # when that is set and nothing assigns it a model (1.33.0).
        role_default = (
            deep_if_set(self.core.settings, workdir=parent.workdir)
            if (record.name or "") in DEEP_ROLES
            else None
        )
        child = await self.core.sessions.create(
            parent.workdir,
            mode=mode,
            provider=provider,
            model=model,
            agent=record.name or None,
            definition_model=definition_model,
            max_concurrent=self.limit_for(parent),
            origin_surface=parent.origin_surface,
            origin_conn=parent.origin_conn,
            session_pin=ModelRoute(parent.provider, parent.model),
            parent_session_id=parent.id,
            kind="subagent",
            role_default=role_default,
            # Never wider than the parent's own mode (stricter_mode above).
            caller=ModeCaller.internal("subagent-inherits-parent"),
        )
        child.unattended = parent.unattended
        child.read_only = read_only
        # "Allow Everything" while planning travels with the mode, as the mode
        # itself does; a read-only child never approves anything, flag or not.
        # The policy follows the parent's flag live (plan_auto_approves); this
        # copy, stored with the child's row, is what counts if the parent is gone.
        if mode == "plan" and not read_only and getattr(parent, "auto_after_plan", False):
            await self.core.sessions.set_mode(child, "plan", True)
        child.memory_namespace = parent.memory_namespace
        child.locale = getattr(parent, "locale", None)
        inherit_host(child, parent)
        child.agent_guard = child.agent_guard or record.guarded
        child.backend = SharedBackend(parent.backend)  # type: ignore[assignment]
        return child

    def _apply_definition(
        self, child: Session, defn: AgentDefinition | None, tools: list[str] | None
    ) -> None:
        """Narrow the child's tools and give it its role and persona.

        Every child is marked a subagent, definition or not, so it always gets
        the subagent preamble — before CORE-prompts, ``/ralph``, ``/ultrawork``
        and ``/team`` workers ran on the bare base prompt with no report
        contract at all.  A definition's own prompt is composed *after* the role
        rather than replacing the rules.
        """
        child.is_subagent = True
        allowed: set[str] | None = None
        from_defn: list[str] | None = None
        if defn is not None:
            child.prompt_role = role_file(defn.name)
            # ``max_tool_rounds:`` / ``tool_rounds:`` in the definition outranks
            # ``agents.toolRounds`` for this child only (CORE-subagent-budget).
            rounds_val = defn.max_tool_rounds or defn.tool_rounds
            if rounds_val:
                child.tool_rounds = rounds_val
                child.max_tool_rounds = rounds_val
            # A delegated turn does not think by default — its report is the
            # whole output — unless the definition asks for it by name.
            if defn.thinking in THINKING_CHOICES:
                child.thinking = defn.thinking
            if defn.child_context is not None:
                child.child_context = defn.child_context
            from_defn = defn.tool_list()
            if from_defn is not None:
                allowed = set(from_defn)
            if defn.prompt.strip():
                child.system_prompt = defn.prompt.strip()
            from snowpea_core.agent.session_agent import apply_prompt_shape

            apply_prompt_shape(child, defn)
        if tools:
            explicit = set(canonical_names(str(name) for name in tools if str(name).strip()))
            allowed = explicit if allowed is None else (allowed & explicit)
        if allowed is None and defn is not None and defn.name in READONLY_DEFAULT_AGENTS:
            # Built-in read-only roles are intentionally sparse by default:
            # they can still load or allow more tools only when explicitly listed.
            allowed = set(READONLY_DEFAULT_TOOLS)
        child.allowed_tools = allowed
        # Tools a project or user definition names, or the caller lists, are
        # the ones this child was made for: their schemas go out from the first
        # round rather than behind ``tool_search``.  The built-in read-only
        # roles keep their sparse eager set (CORE-round-cost).
        named = defn is not None and defn.source != "builtin" and from_defn is not None
        if allowed and (named or tools):
            from snowpea_core.tools import deferred

            deferred.load(child, allowed)


def _child_tools(defn: AgentDefinition | None, tools: list[str] | None) -> set[str] | None:
    """The tool set :meth:`SubagentManager._apply_definition` will give a child."""
    allowed: set[str] | None = None
    listed = defn.tool_list() if defn is not None else None
    if listed is not None:
        allowed = set(listed)
    if tools:
        explicit = {str(name) for name in tools if str(name).strip()}
        allowed = explicit if allowed is None else (allowed & explicit)
    if allowed is None and defn is not None and defn.name in READONLY_DEFAULT_AGENTS:
        allowed = set(READONLY_DEFAULT_TOOLS)
    return allowed


def _call_summary(payload: dict[str, Any]) -> str:
    """``"read_file {\"path\": \"x\"}"`` — one short line per remembered call."""
    name = str(payload.get("name") or "a tool")
    args = payload.get("args") or payload.get("arguments") or {}
    try:
        rendered = json.dumps(args, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        rendered = str(args)
    if len(rendered) > CALL_ARG_CHARS:
        rendered = rendered[:CALL_ARG_CHARS] + "…"
    return f"{name} {rendered}".strip()


def _conversation_checkpoint(session: Session) -> str:
    """A bounded, redacted checkpoint from the child's recent work.

    The parent report should stay concise, but an automatic continuation needs
    more than a final summary when the child spent its last round inside a tool
    call.  This deliberately keeps the last assistant/tool-result exchanges and
    redacts sensitive tool outputs.
    """
    from snowpea_core.util.redaction import redact_text

    lines: list[str] = []
    messages = session.history.snapshot()[-CONTINUATION_TRANSCRIPT_MESSAGES:]
    for message in messages:
        if message.role == "assistant":
            text = _message_content_text(message)
            if text:
                lines.append(f"assistant: {_clip(text, CONTINUATION_MESSAGE_CHARS)}")
            for call in message.tool_calls or []:
                if message.sensitive:
                    args = REDACTED
                else:
                    try:
                        args = json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)
                    except (TypeError, ValueError):
                        args = str(call.arguments)
                    args = redact_text(args)
                lines.append(
                    "assistant called "
                    f"{call.name}: {_clip_middle(args, CONTINUATION_MESSAGE_CHARS)}"
                )
            continue
        if message.role == "tool":
            text = REDACTED if message.sensitive else redact_text(_message_content_text(message))
            name = message.name or "tool"
            lines.append(
                f"tool {name} result: {_clip_middle(text, CONTINUATION_TOOL_RESULT_CHARS)}"
            )
    return _clip_tail(
        "\n".join(line for line in lines if line.strip()), CONTINUATION_CHECKPOINT_CHARS
    )


def _message_content_text(message: ChatMessage) -> str:
    content = REDACTED if message.sensitive else message.content
    if isinstance(content, str):
        return content.strip()
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict):
            if "text" in block:
                parts.append(str(block.get("text") or ""))
            else:
                # Binary image/audio blocks are not useful textual handoffs and
                # their data URLs would crowd out the actual work checkpoint.
                parts.append(f"[{block.get('type') or 'non-text'} content omitted]")
        else:
            parts.append(str(block))
    return "\n".join(part for part in parts if part).strip()


def _clip(text: str, limit: int) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 14)].rstrip() + "\n…[truncated]"


def _clip_tail(text: str, limit: int) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return "[truncated older checkpoint]\n" + text[-max(0, limit - 31) :].lstrip()


def _clip_middle(text: str, limit: int) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    head = max(1, (limit - 18) // 2)
    tail = max(1, limit - 18 - head)
    return f"{text[:head].rstrip()}\n…[truncated]…\n{text[-tail:].lstrip()}"


def _child_live_marker(agent_id: str, session_id: str) -> str:
    return f"[{LIVE_EVIDENCE_MARKER} agentId={agent_id}; sessionId={session_id}]"


def _attempt_marker(result: SubagentResult) -> str:
    return (
        f"[{ATTEMPT_EVIDENCE_MARKER} agentId={result.agent_id}; "
        f"sessionId={result.session_id or 'none'}; status={result.status}; "
        f"reason={result.reason}; roundsUsed={result.rounds_used}]"
    )


def _append_bounded_child_notice(
    parent: Session, marker: str, note: str, limit: int = LIVE_EVIDENCE_PER_CHILD
) -> None:
    parent.pending_notices.append(note)
    positions = [
        index for index, notice in enumerate(parent.pending_notices) if notice.startswith(marker)
    ]
    for index in reversed(positions[: max(0, len(positions) - limit)]):
        del parent.pending_notices[index]


def _drop_child_live_evidence(parent: Session, agent_id: str, session_id: str | None) -> None:
    markers = {_child_live_marker(agent_id, session_id or "")}
    if session_id:
        markers.add(_child_live_marker(agent_id, session_id))
    parent.pending_notices = [
        notice
        for notice in parent.pending_notices
        if not any(notice.startswith(marker) for marker in markers)
    ]


def drop_live_evidence(parent: Session, agent_id: str, session_id: str | None = None) -> None:
    """Remove queued live evidence once a durable child report is delivered."""
    _drop_child_live_evidence(parent, agent_id, session_id)


def _last_assistant_text(session: Session) -> str:
    """The child's final answer, or ``""`` when it never wrote one.

    An assistant message that carries ``tool_calls`` is the prose the model
    wrote *on its way* to a tool — "let me check the tests first" — and the
    turn continued after it.  Returning that as the delegation's summary is
    what made a parent read "That grep swept node_modules…" as a report
    (CORE-subagent-budget).  The scan therefore stops at the first assistant
    message from the end: if it reached for a tool, there is no final answer
    and the caller must say so rather than quote the muttering.
    """
    for message in reversed(session.history.snapshot()):
        if message.role != "assistant":
            continue
        if getattr(message, "tool_calls", None):
            return ""
        if isinstance(message.content, str) and message.content.strip():
            return message.content
        return ""
    return ""


def _is_denied_tool_result(payload: dict[str, Any]) -> bool:
    if payload.get("ok", True):
        return False
    text = str(payload.get("error") or payload.get("output") or "")
    return text.startswith("Denied:")


def get_manager(core: Core) -> SubagentManager:
    """The daemon's one :class:`SubagentManager`, created on first use."""
    manager = getattr(core, CORE_ATTR, None)
    if manager is None:
        manager = SubagentManager(core)
        setattr(core, CORE_ATTR, manager)
    return manager


__all__ = [
    "BUDGET",
    "DUPLICATE_CODE",
    "FINGERPRINT_CHARS",
    "BUDGET_LINE",
    "COMPLETE",
    "DONE",
    "ERROR",
    "INTERRUPTED",
    "TIMEOUT",
    "QUEUED",
    "RUNNING",
    "SUBAGENT_KIND",
    "TRUNCATED_MARK",
    "RETRYABLE_REASONS",
    "SharedBackend",
    "SubagentManager",
    "SubagentRecord",
    "SubagentResult",
    "continuation_brief",
    "fingerprint",
    "get_manager",
    "incomplete_retries_for",
    "is_incomplete",
    "new_agent_id",
]
