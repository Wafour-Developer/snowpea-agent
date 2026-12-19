"""The agent turn (contract §8).

One turn is: prompt -> provider stream -> tool calls -> provider stream -> …
until the model answers without calling a tool.  Everything the turn learns is
published as a ``session.event``, so a client that only watches the event
stream sees the whole thing.

A turn never raises into its caller: policy denials, approval denials,
interrupts and bugs all end in ``turn.done`` with the matching reason.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any

from snowpea_core.agent import agent as agent_mod
from snowpea_core.agent import (
    answer_nudge,
    call_fixups,
    context_files,
    host_context,
    image_describe,
    person_intent,
    plan_store,
    shell_writes,
    turn_stopping,
    verify_gate,
)
from snowpea_core.agent.agent import AgentConfig, build_messages
from snowpea_core.agent.subagent import agent_guarded
from snowpea_core.agent.tool_batch import plan_tool_batch_segments
from snowpea_core.attachments import pending
from snowpea_core.config.model_routing import deep_if_set
from snowpea_core.config.settings import THINKING_CHOICES
from snowpea_core.exec.local import LocalBackend
from snowpea_core.memory import context_for_turn, extract_after_turn, nudge_after_turn
from snowpea_core.permissions import plan_paths
from snowpea_core.permissions.policy import (
    PLAN_WRITE_TOOLS,
    READ_ONLY_REFUSED,
    READ_ONLY_REFUSED_TOOLS,
    UNPROMOTABLE,
    PermissionPolicy,
    read_only_refusal,
)
from snowpea_core.prompts import environment as prompt_env
from snowpea_core.providers import content as content_parts
from snowpea_core.providers import context_windows, routing
from snowpea_core.providers import effort as effort_scale
from snowpea_core.providers.base import REDACTED, ChatMessage, ProviderError, ToolCall
from snowpea_core.providers.call_timing import CallTiming
from snowpea_core.server import errors
from snowpea_core.session import compaction, events
from snowpea_core.session import history as history_mod
from snowpea_core.session.history import CHARS_PER_TOKEN, estimate_messages
from snowpea_core.session.manager import persist_history
from snowpea_core.skills import hooks as plugin_hooks
from snowpea_core.tools import deferred as deferred_tools
from snowpea_core.tools import host_tools as host_tools_mod
from snowpea_core.tools import mcp_client, output_spill, repeat_guard, result_hooks, view_image
from snowpea_core.tools.call_paths import call_paths
from snowpea_core.tools.host_tools import HOST_TOOLS, drop_owned_context, runs_on_host
from snowpea_core.tools.registry import (
    ProgressEmitter,
    Tool,
    ToolContext,
    ToolResult,
    effective_permission,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.session.session import Session

log = logging.getLogger("snowpea.agent")


#: Refusals tolerated in one turn before it ends with reason ``"denied"``.
MAX_DENIALS_PER_TURN = 3

INTERRUPTED_INVITATION = (
    "Interrupted. Tell me what to change — your next message continues this session."
)

STEER_PREFIX = "[from the user, mid-task] "
#: How a ``subagent_message`` from the delegating agent reaches its child.
LEAD_PREFIX = "[from the agent that delegated this task, mid-task] "

#: ``session.notice`` and live child evidence are folded into one user message.
MAX_NOTICE_FLUSH_COUNT = 20
MAX_NOTICE_FLUSH_CHARS = 12_000

#: How many times one assistant turn may be resumed after the model stopped at
#: the output limit.  Two is enough for a long review and still bounded
#: (CORE-reasoning-budget).
MAX_CONTINUATIONS = 2
#: ``ApprovalRequest.guard`` and the note of a call a switch guard asks for.
AGENT_SWITCH_GUARD = "agent-switch"
GUARD_NOTE = (
    "Asked because the agent was switched during this turn: its context may hold page "
    "text that asked for the switch."
)
#: The note of a call that changes a file the person refused a change to this turn.
REFUSED_AGAIN_NOTE = (
    "Asked again: you declined a change to {path} earlier in this turn, and this call "
    "changes it too."
)
#: Tags of a call that changes files: a person's refusal of one is kept by path.
REFUSED_WRITE_TAGS = frozenset({"write", "outside", "config"})
#: An answer with no text and no tool call is asked again once with this
#: appended, never rewritten into the history before it (the prefix stays).
EMPTY_NUDGE = "Continue: call a tool or answer."
EMPTY_RETRIES = 1
EMPTY_RESPONSE_MESSAGE = (
    "The model ended its turn with no answer and no tool call, also after being asked "
    "to continue."
)
#: A reasoning model (DeepSeek / Qwen style) can write its whole answer into
#: the reasoning and nothing visible.  It is told so plainly, asked again with
#: thinking off where the provider can switch it, up to this many times.
REASONING_ONLY_NUDGE = (
    "Your last reply had reasoning but no visible answer. Write the answer to the person "
    "now as normal text (not in reasoning), or call a tool."
)
REASONING_ONLY_RETRIES = 2
#: Below this many characters a reasoning-only reply is a cut-off thought, not
#: an answer worth showing; above the cap only its end is shown (the answer
#: comes last in a model's reasoning).
REASONING_FALLBACK_MIN_CHARS = 80
REASONING_FALLBACK_MAX_CHARS = 4000
#: The line that marks an answer lifted out of the reasoning, per reply language.
REASONING_FALLBACK_MARKERS = {
    "ko": "(모델이 답을 생각 안에만 써서, 그 내용을 옮겨 보여 드립니다)",
    "en": "(The model wrote its answer only in its reasoning; it is shown here as written.)",
}
#: Appended right after a compaction in the middle of a turn: the summary
#: replaced the conversation, and a model reading it can believe the person's
#: question is already answered.
COMPACTED_NOTE = "Context was compacted. Continue the task."
COMPACTED_NOTE_WORDS = (
    "Context was compacted. Continue the task. The person's latest message is: «{words}». "
    "Answer it or call a tool."
)
COMPACTED_NOTE_WORDS_MAX = 2000

#: What the model is told when its answer was cut off mid-sentence.
CONTINUE_INSTRUCTION = "Continue exactly where you stopped, without repeating."

#: Hermes-compatible default for an independent delegated-child budget.
SUBAGENT_TOOL_ROUNDS = 50

#: What the model is asked for when the round budget runs out.  The call that
#: carries it is made with **no tools**, so the only thing it can produce is
#: the report (CORE-subagent-budget).
BUDGET_INSTRUCTION = (
    "You have used the tool budget for this turn. If the work is finished, give your "
    "final answer now, with no tool call. If it is not, do not call a tool either: report "
    "in plain prose what you did, what you found, what remains and which files you "
    "changed — a checkpoint follows. Do not promise further work in this turn."
)

#: The budget prompt a *delegated child* gets.  The first sentences are the
#: same; the last one asks for a machine-readable verdict, because a child that
#: used its last round on a finished review or check looks, from the outside,
#: exactly like one that was cut off — and the runtime re-issues the second kind
#: for a whole new budget (minutes on a slow model) while the parent waits.
BUDGET_STATUS_PREFIX = "BUDGET-STATUS:"
SUBAGENT_BUDGET_INSTRUCTION = (
    BUDGET_INSTRUCTION
    + " Finish with one last line, exactly `BUDGET-STATUS: DONE` when your report is the "
    "complete answer to the task (nothing left to check or do), or "
    "`BUDGET-STATUS: UNFINISHED` when work remains."
)
_BUDGET_STATUS_LINE = re.compile(
    r"^[ \t>*`_-]*BUDGET-STATUS:\s*(DONE|UNFINISHED)\b[ \t`*_.]*$",
    re.IGNORECASE | re.MULTILINE,
)


def split_budget_status(text: str) -> tuple[str, bool | None]:
    """``(report without the marker, True/False for DONE/UNFINISHED, None if absent)``.

    The last marker wins.  A report that names the marker in passing (inside a
    sentence) is not a verdict: only a line of its own counts.
    """
    matches = list(_BUDGET_STATUS_LINE.finditer(text))
    if not matches:
        return text, None
    finished = matches[-1].group(1).upper() == "DONE"
    cleaned = _BUDGET_STATUS_LINE.sub("", text).rstrip()
    return cleaned, finished


#: The main agent's budget probe asks for the same verdict line as a child's
#: report: :data:`BUDGET_INSTRUCTION` tells an unfinished model to write its
#: checkpoint with no tool call, so the absence of a call cannot say "done".
BUDGET_PROBE_INSTRUCTION = SUBAGENT_BUDGET_INSTRUCTION


def _probe_is_checkpoint(text: str, verdict: bool | None) -> bool:
    """True when a tool-less budget-probe reply is a checkpoint of unfinished work.

    The model's own ``BUDGET-STATUS`` line decides; without one, the reply's
    wording does (:func:`unfinished_work.remaining`).  A reply that waits on
    the person — a question, a credential, a decision — is never a checkpoint
    to run past: the turn ends there as before.
    """
    from snowpea_core.agent import unfinished_work

    if unfinished_work.waiting(text):
        return False
    if verdict is not None:
        return not verdict
    return unfinished_work.remaining(text) is not None


#: What is fed back after the person chose to keep going at the checkpoint, so
#: the model resumes the work instead of answering its own report.
BUDGET_CONTINUE_INSTRUCTION = (
    "You have another {n} tool rounds. Continue the work from where you stopped."
)

#: Used as the report when the model answered the budget prompt with nothing.
#: A delegation must never come back empty (CORE-subagent-budget).
BUDGET_EMPTY_REPORT = "Stopped after {n} tool rounds without writing a report."

#: Shortest gap between two ``message.reasoning`` events, in seconds.
#:
#: Reasoning arrives a fragment at a time and carries a running character
#: count, so publishing every fragment costs every attached surface a repaint
#: to move a number nobody reads that closely.  Fragments inside one window are
#: concatenated and sent as one event (CORE-reasoning-budget).
REASONING_EMIT_INTERVAL = 0.15


@dataclass(frozen=True)
class QueuedTurn:
    """Everything one prompt needs after it has left the RPC handler."""

    turn_id: str
    text: str
    unattended: bool
    attachments: list[Any]
    model_text: str | None = None
    refs: list[dict[str, Any]] | None = None
    expansion: dict[str, Any] | None = None
    #: ``session.prompt {whenBusy}``: ``queue``/``steer`` for this prompt only,
    #: ``None`` to follow ``agent.busy`` (1.7.0).
    when_busy: str | None = None
    #: ``"system"`` for a turn the core starts on the session's behalf
    #: (``session.continue``, 1.8.0): its input is a ``[system]`` note, not a
    #: user message, and surfaces render it as such.
    initiator: str = "user"
    #: Whose words the text is (:data:`ORIGINS`): only ``"human"`` becomes the
    #: session's ``user_turn``, whatever ``initiator`` shows.
    origin: str = "human"
    #: Why a system turn started (``"handback"``); ``None`` for user turns.
    reason: str | None = None
    #: Where the words were typed (a client kind, a messenger platform), for
    #: the ``message.user`` origin (1.53.0); ``None`` when not known.
    surface: str | None = None
    #: A system turn whose text clients should see (a Jarvis wake): published
    #: as ``message.user`` with its system origin, never as the person's words.
    show_prompt: bool = False
    #: A slash command of kind ``turn`` waiting its turn (1.55.0): run by the
    #: command registry instead of the model; never folded into a running turn.
    command: QueuedCommand | None = None
    #: Who sent the prompt, as it was when it was accepted (``person_gate.
    #: CallerSnapshot``, security review 7 H-1); ``None`` for an in-process start.
    who: Any = None
    #: M90 §18.4: a Jarvis status turn — no tools are offered or run, and it is
    #: never folded into a running turn (it waits for its own).
    no_tools: bool = False
    #: M90 review §7: ``async () -> reason | None``, asked when the queued turn
    #: is about to start; a reason drops it (what authorised it no longer holds).
    precheck: Any = None


@dataclass(frozen=True)
class QueuedCommand:
    """A slash command queued behind a running turn (``commands/kinds.py``).

    ``who`` is the caller snapshot taken when the command was accepted: the
    command is gated again by it when its turn comes and judges its caller by
    it — never by ``conn``, which may have closed since (security review 7, H-1).
    """

    name: str
    args: str
    conn: Any = None
    actor: str | None = None
    caller: str | None = None
    who: Any = None


def new_turn_id() -> str:
    return f"t-{uuid.uuid4().hex[:12]}"


#: Longest automatic session title.
TITLE_CHARS = 60


def auto_title(text: str) -> str | None:
    """A session title from its first prompt: the opening words of the first line."""
    line = next((part.strip() for part in (text or "").splitlines() if part.strip()), "")
    if line.startswith("/"):
        # A slash command titles the thread by what follows it ("/plan design
        # the game" -> "design the game"); a bare "/init" leaves the title to
        # the first real prompt.
        line = " ".join(token for token in line.split()[1:] if not token.startswith("-")).strip()
    if not line:
        return None
    if len(line) <= TITLE_CHARS:
        return line
    cut = line[:TITLE_CHARS].rsplit(" ", 1)[0] or line[:TITLE_CHARS]
    return cut.rstrip(" ,.;:") + "…"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


async def _mark_turn_started(core: Core, session: Session, text: str | None) -> None:
    """Task-list bookkeeping for a starting turn (1.7.0): times, title, status."""
    now = _utc_now()
    session.turn_started_at = now
    session.last_activity_at = now
    if session.title is None and not session.is_subagent:
        title = auto_title(text or "")
        if title:
            session.title = title
            store = getattr(core, "store", None)
            if store is not None and hasattr(store, "update_title"):
                with contextlib.suppress(Exception):
                    await store.update_title(session.id, title)
    sessions = getattr(core, "sessions", None)
    if sessions is not None and hasattr(sessions, "announce_sessions_changed"):
        await sessions.announce_sessions_changed("turn", session.id, status="running")


async def _mark_turn_finished(core: Core, session: Session, reason: str) -> None:
    session.turn_started_at = None
    session.last_turn_reason = reason
    session.last_activity_at = _utc_now()
    sessions = getattr(core, "sessions", None)
    if sessions is not None and hasattr(sessions, "announce_sessions_changed"):
        await sessions.announce_sessions_changed(
            "turn", session.id, status="error" if reason == "error" else "idle"
        )


def _source_note(tool: Any, note: str) -> str:
    """The approval note, naming the extension that asks (M16 Phase 3).

    A tool an extension registered says so in the prompt, so the person
    approving it knows the call runs third-party code.
    """
    source = str(getattr(tool, "source", "") or "")
    if not source.startswith("extension:"):
        return note
    origin = f"from extension {source.split(':', 1)[1]}"
    return f"{origin}; {note}" if note else origin


def _guarded_call(core: Core, session: Session, tool: Tool, tag: str) -> bool:
    """Whether this call falls under an agent-switch guard (addendum 25).

    Every call that is not a read, the read-only web tools included (a URL
    or a query can carry what was read), and every MCP call.
    """
    if not agent_guarded(core, session):
        return False
    return tool.name.startswith("mcp__") or tag != "read"


async def finish_turn(core: Core, session: Session, turn_id: str, reason: str) -> str:
    """Close one turn: the context reading first, then ``turn.done``.

    Order matters.  ``turn.done`` is what every surface treats as "the turn is
    over" — the headless CLI stops reading on it and closes the session — so an
    event emitted after it is one no consumer is guaranteed to see.  The
    ``context`` reading therefore goes out just before it (CORE-context).
    Accounting must never fail a turn, and it is skipped entirely once
    shutdown has begun, for the same reason the final write is skipped in
    :func:`run_turn` (CORE-session-race).
    """
    # Before the "sessions changed" announcement below: a client that re-reads
    # its list on that announcement must already see this turn as over.
    session.done_turn = turn_id
    await _mark_turn_finished(core, session, reason)
    await _flush_notices(session, core)
    if (
        reason in {"interrupted", "denied"}
        and not session.is_subagent
        and turn_id not in session.finished_turns
    ):
        session.history.append(
            ChatMessage(
                role="assistant",
                content=f"Turn {turn_id} stopped: {reason}. Work remains unverified; "
                "retain preceding tool results and failures before continuing.",
            )
        )
    # Sensitive host results served this turn; from here on (memory, the next
    # turn, compaction) they are only a marker.
    redacted_sensitive = False
    for message in session.history.messages:
        if message.sensitive and message.content != REDACTED:
            message.content = REDACTED
            redacted_sensitive = True
    if redacted_sensitive:
        session.history.mark_rewritten()
    if not getattr(core, "stopping", False):
        # Written whether or not the turn was already closed for us: the
        # prompt it began with must survive an interruption (CORE-dangling-turns).
        await persist_history(getattr(core, "store", None), session)
    if turn_id in session.finished_turns:
        # Already closed by ``SessionManager.finish_open_turns`` at shutdown;
        # the interrupt it then sets must not make this turn report itself done
        # a second time (CORE-dangling-turns).
        return reason
    if not getattr(core, "stopping", False):
        try:
            await compaction.emit_context(core, session, discover=False)
        except Exception:  # noqa: BLE001 - accounting must not fail a turn
            log.debug("could not emit the context event for %s", session.id, exc_info=True)
    checkpoints = getattr(core, "checkpoints", None)
    if checkpoints is not None:
        try:
            checkpoint = await checkpoints.finalize_turn(session, turn_id)
            if checkpoint is not None:
                await core.hub.emit_event(session.id, events.checkpoint_updated(checkpoint))
        except Exception:  # noqa: BLE001 - checkpoints must never fail a turn
            log.warning("could not finalize checkpoint for %s", turn_id, exc_info=True)
    history = getattr(session, "history", None)
    await core.hub.emit_event(
        session.id,
        events.turn_done(
            turn_id,
            reason,
            history_len=len(history) if history is not None else None,
            compactions=int(getattr(history, "compactions", 0) or 0)
            if history is not None
            else None,
        ),
    )
    if (
        reason == "interrupted"
        and getattr(session, "interrupt_user_requested", False)
        and not getattr(core, "stopping", False)
    ):
        await core.hub.emit_event(
            session.id,
            events.message_done(
                INTERRUPTED_INVITATION,
                role="system",
                kind="interrupted",
            ),
        )
        session.interrupt_user_requested = False
    if reason == "interrupted":
        from snowpea_core.agent import todo_hold

        await todo_hold.mark_held(core, session, turn_id)
    return reason


def backend_for(core: Core, session: Session) -> Any:
    """Execution backend for a session."""
    return session.backend or LocalBackend(session.workdir)


def tool_rounds_for(core: Core, session: Session | None = None) -> int:
    """How many tool rounds one turn of ``session`` may make.

    Highest rung first:

    1. ``agents.maxToolRoundsBy[<agent name>]``;
    2. the agent definition's ``max_tool_rounds`` / ``tool_rounds:``;
    3. ``agents.maxToolRounds`` as a number;
    4. ``agents.toolRounds[<agent name>]`` when the setting is a mapping;
    5. ``agents.toolRounds`` as a number, or its ``"default"`` / ``"*"`` key;
    6. ``agents.defaultToolRounds`` (50) for a delegated child;
    7. ``agent.max_turns`` / ``agent.max_tool_rounds`` (500) for a human session.
    """
    settings = core.settings
    name = (
        (getattr(session, "agent", None) or getattr(session, "prompt_role", None) or "")
        if session
        else ""
    )
    agents_settings = getattr(settings, "agents", None)

    # 1. agents.maxToolRoundsBy: {name: int}
    by_map = getattr(agents_settings, "maxToolRoundsBy", None) if agents_settings else None
    if isinstance(by_map, dict):
        for key in (name, "default", "*"):
            if key and key in by_map:
                try:
                    r = int(by_map[key])
                    if r >= 1:
                        return r
                except (TypeError, ValueError):
                    pass

    # 2. Frontmatter override on session
    override = getattr(session, "max_tool_rounds", None) if session else None
    if override is None and session:
        override = getattr(session, "tool_rounds", None)
    if override is not None:
        try:
            r = int(override)
            if r >= 1:
                return r
        except (TypeError, ValueError):
            pass

    # 3. agents.maxToolRounds (global int)
    global_max = getattr(agents_settings, "maxToolRounds", None) if agents_settings else None
    if global_max is not None:
        try:
            r = int(global_max)
            if r >= 1:
                return r
        except (TypeError, ValueError):
            pass

    # 4. legacy agents.toolRounds (mapping)
    legacy = getattr(agents_settings, "toolRounds", None) if agents_settings else None
    if isinstance(legacy, dict):
        for key in (name, "default", "*"):
            if key and key in legacy:
                try:
                    r = int(legacy[key])
                    if r >= 1:
                        return r
                except (TypeError, ValueError):
                    pass

    # 4b. legacy agents.toolRounds (int)
    if legacy is not None and not isinstance(legacy, dict):
        try:
            r = int(legacy)
            if r >= 1:
                return r
        except (TypeError, ValueError):
            pass

    # Independent child budgets do not inherit the parent's larger allowance.
    if session is not None and session.is_subagent:
        return max(1, int(getattr(agents_settings, "defaultToolRounds", SUBAGENT_TOOL_ROUNDS)))
    return max(1, int(settings.agent.max_tool_rounds))


def agent_config(core: Core, session: Session | None = None) -> AgentConfig:
    """Tool rounds, output budget and the thinking switch for one turn.

    The budget and the switch are per-vendor, so they are read off the
    provider registry (which owns ``settings.providers.<vendor>``) whenever a
    session says which vendor it talks to.  ``"auto"`` thinking resolves here
    and nowhere else: on for a session someone is watching, off for a
    delegated one, where the report *is* the output and hidden reasoning only
    eats the budget (CORE-reasoning-budget).
    """
    settings = core.settings
    max_tokens = settings.agent.max_tokens
    thinking = settings.agent.thinking
    effort, effort_source = effort_scale.resolve(
        settings, None, None, session_effort=getattr(session, "effort", None) if session else None
    )
    registry = getattr(core, "providers", None)
    if registry is not None:
        try:
            vendor = (session.provider if session else None) or registry.default_vendor()
            max_tokens = registry.max_tokens_for(vendor, session.model if session else None)
            thinking = registry.thinking_for(vendor)
            effort, effort_source = registry.effort_for(
                vendor,
                session.model if session else None,
                session_effort=getattr(session, "effort", None) if session else None,
            )
        except ProviderError:
            # An unknown or unconfigured vendor is the turn's problem to
            # report, not the budget's; the global settings still apply.
            log.debug("could not resolve the output budget", exc_info=True)
    definition_choice = getattr(session, "thinking", None) if session else None
    if definition_choice in THINKING_CHOICES:
        thinking = definition_choice
    if thinking not in ("on", "off"):
        thinking = "off" if session is not None and session.is_subagent else "on"
    return AgentConfig(
        max_tool_rounds=tool_rounds_for(core, session),
        max_tokens=max(1, int(max_tokens)),
        thinking=thinking,
        effort=effort,
        effort_source=effort_source,
    )


@dataclass
class _Attempt:
    """What one (possibly resumed) assistant turn produced."""

    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    #: Characters of hidden reasoning, published as they arrive.
    reasoning_chars: int = 0
    #: The reasoning itself: kept on the turn's tool-call messages for an
    #: adapter that sends it back, never persisted.
    reasoning: str = ""
    reasoning_tokens: int = 0
    cached_input_tokens: int = 0
    #: llama.cpp's server timings for the call, when it sent them.
    timings: dict[str, float] | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    #: How many times the answer was resumed after an output-limit stop.
    continuations: int = 0
    interrupted: bool = False

    @property
    def truncated(self) -> bool:
        """True when the answer still ends at the output limit."""
        return self.stop_reason == "max_tokens"


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _hash_text(value: Any) -> str:
    return hashlib.sha256(str(value).encode("utf-8", errors="replace")).hexdigest()


@dataclass
class _TurnProgress:
    """Progress detector for unattended auto-renewing turns."""

    no_progress_limit: int
    seen_calls: set[str] = field(default_factory=set)
    seen_outputs: set[str] = field(default_factory=set)
    history_index: int = 0
    stagnant_rounds: int = 0
    tokens: int = 0

    def add_usage(self, attempt: _Attempt) -> None:
        self.tokens += max(0, attempt.input_tokens) + max(0, attempt.output_tokens)

    def observe_history(self, history: list[ChatMessage]) -> bool:
        progressed = False
        if self.history_index > len(history):
            self.history_index = 0
        for message in history[self.history_index :]:
            if message.role == "assistant":
                for call in message.tool_calls or []:
                    signature = f"{call.name}:{_stable_json(call.arguments)}"
                    if signature not in self.seen_calls:
                        self.seen_calls.add(signature)
                        progressed = True
            elif message.role == "tool":
                digest = f"{message.name or ''}:{_hash_text(message.content)}"
                if digest not in self.seen_outputs:
                    self.seen_outputs.add(digest)
                    progressed = True
        self.history_index = len(history)
        return progressed

    def observe_round(self, history: list[ChatMessage]) -> bool:
        # Progress is read from the conversation only: an edit, a build or a
        # read of something new always leaves a new call or a new result. A
        # filesystem digest here walked and hashed the whole working directory
        # every round — the user's home, for a messenger session.
        progressed = self.observe_history(history)
        if progressed:
            self.stagnant_rounds = 0
        else:
            self.stagnant_rounds += 1
        return progressed

    def stalled(self) -> bool:
        return self.no_progress_limit > 0 and self.stagnant_rounds >= self.no_progress_limit


def _verify_continue_rounds(core: Core) -> int:
    try:
        return max(1, int(core.settings.agent.verify_continue_rounds))
    except (AttributeError, TypeError, ValueError):
        return 20


def _auto_continue_limit(core: Core, session: Session | None = None) -> int:
    """Automatic budget renewals one turn may make.

    A turn whose person asked to finish the work ("끝까지 진행해줘") gets
    ``agent.finish_request_continuations`` when that is larger; ``0`` in
    ``auto_budget_continuations`` still turns renewals off.
    """
    try:
        limit = max(0, int(core.settings.agent.auto_budget_continuations))
    except (AttributeError, TypeError, ValueError):
        limit = 10
    if limit and session is not None and person_intent.finish_requested(session):
        try:
            limit = max(limit, int(core.settings.agent.finish_request_continuations))
        except (AttributeError, TypeError, ValueError):
            pass
    return limit


def _guard_limits(core: Core) -> tuple[float, int, int]:
    agent = core.settings.agent
    try:
        wall_minutes = max(0.0, float(agent.turn_max_minutes))
    except (AttributeError, TypeError, ValueError):
        wall_minutes = 0.0
    try:
        token_limit = max(0, int(agent.turn_max_tokens))
    except (AttributeError, TypeError, ValueError):
        token_limit = 0
    try:
        no_progress = max(0, int(agent.no_progress_rounds))
    except (AttributeError, TypeError, ValueError):
        no_progress = 40
    return wall_minutes, token_limit, no_progress


def _budget_probe_continue_window(
    core: Core, used: int, session: Session | None = None
) -> tuple[int, int] | None:
    """Round grant for verify/Stop continuations after the budget probe."""

    if used >= _auto_continue_limit(core, session):
        return None
    return used + 1, _verify_continue_rounds(core)


#: Provider failures worth another try: the server or the network hiccuped, the
#: request itself was fine. A 30-minute turn used to die on one ReadTimeout
#: from a busy local vLLM ("internal: … ReadTimeout:") and the work stopped.
_TRANSIENT_PROVIDER = re.compile(
    r"timeout|timed out|connecterror|connect error|connection (?:reset|refused|aborted)|"
    r"remoteprotocolerror|readerror|networkerror|server disconnected|incomplete chunked|"
    r"http (?:408|409|425|429|500|502|503|504|529)|overloaded|rate limit|"
    r"temporarily unavailable|bad gateway|service unavailable",
    re.IGNORECASE,
)


#: A server refusing a request because prompt + output exceed its window
#: (vLLM, llama.cpp, OpenAI, Anthropic, Gemini wordings).
_CONTEXT_OVERFLOW = re.compile(
    r"maximum context length|context length|context window|context_length_exceeded|"
    r"prompt is too long|too many tokens|exceeds the (?:model'?s? )?(?:maximum|context)|"
    r"exceeds the available context|exceed_context_size_error|"
    r"input is too long|reduce the length",
    re.IGNORECASE,
)

#: Error code (``error`` event, turn ends with reason ``error``) for a model
#: whose context window cannot hold snowpea's fixed parts — the system prompt
#: and the tool schemas — so no request can ever fit.  Stable; clients may
#: localise it.  The message names both numbers ("…window of 4096 tokens…
#: needs about 9800…"); the raised error carries them as
#: ``details = {"windowTokens": …, "neededTokens": …}``, which the ``error``
#: event carries as its ``details`` (1.55.0).
CONTEXT_WINDOW_TOO_SMALL = errors.CONTEXT_WINDOW_TOO_SMALL
MODEL_SERVER_UNAVAILABLE = errors.MODEL_SERVER_UNAVAILABLE
OVERFLOW_NOTE = (
    "The conversation outgrew the model's context window; summarising earlier turns and "
    "trying again."
)

#: Backoff between retries when a server names an implausible context window
#: (reloading or misreporting); total is capped near 40 s.
BOGUS_OVERFLOW_BACKOFF_SEC: tuple[float, ...] = (2.0, 5.0, 10.0, 20.0)
MIN_PLAUSIBLE_OVERFLOW_WINDOW = 1024


def context_overflow(exc: BaseException) -> bool:
    """True when the provider refused the request for being longer than its window."""
    return isinstance(exc, ProviderError) and bool(_CONTEXT_OVERFLOW.search(str(exc)))


_OVERFLOW_NUMBERS = re.compile(
    # "prompt (246410 tokens) + …" (vLLM), "request (31724 tokens) exceeds …"
    # (llama.cpp), "prompt is too long: 9000" …
    r"(?:prompt|request)[^0-9]{0,20}\((\d+)(?: tokens)?\)"
    r"|exceeds the (?:available )?context[^0-9]{0,20}\((\d+)(?: tokens)?\)"
    r"|maximum context length is (\d+)",
    re.IGNORECASE,
)

#: llama.cpp's JSON body states both numbers as fields.
_N_CTX = re.compile(r'"n_ctx"\s*:\s*(\d+)')
_N_PROMPT = re.compile(r'"n_prompt_tokens"\s*:\s*(\d+)')


def overflow_numbers(text: str) -> tuple[int, int]:
    """``(prompt_tokens, window_tokens)`` an overflow error states; 0 for unknown."""
    prompt = window = 0
    for match in _OVERFLOW_NUMBERS.finditer(text):
        if match.group(1):
            prompt = int(match.group(1))
        if match.group(2):
            window = int(match.group(2))
        if match.group(3):
            window = int(match.group(3))
    if found := _N_PROMPT.search(text):
        prompt = int(found.group(1))
    if found := _N_CTX.search(text):
        window = int(found.group(1))
    return prompt, window


def fixed_tokens(messages: list[ChatMessage]) -> int:
    """Estimated tokens of the system messages in ``messages`` (the fixed prompt)."""
    return estimate_messages([m for m in messages if m.role == "system"])


def implausible_overflow_window(session: Session, exc: BaseException) -> bool:
    """True when an overflow error names a window the server could not really mean."""
    if not context_overflow(exc):
        return False
    _prompt, window = overflow_numbers(str(exc))
    if window <= 0 or window < MIN_PLAUSIBLE_OVERFLOW_WINDOW:
        return True
    if not getattr(session, "context_estimated", True):
        accepted = int(getattr(session, "context_used", 0) or 0)
        if accepted > 0 and window < accepted:
            return True
    return False


def bogus_overflow_error(exc: BaseException) -> ProviderError:
    """Plain error when bogus overflow retries are exhausted; history stays intact."""
    _prompt, window = overflow_numbers(str(exc))
    if window == 0:
        message = (
            "모델 서버가 컨텍스트 크기를 0으로 보고했습니다 — "
            "서버가 재시작 중일 수 있습니다. 잠시 후 다시 시도하세요."
        )
    else:
        message = (
            f"모델 서버가 비정상적인 컨텍스트 크기({window})를 보고했습니다 — "
            "서버가 재시작 중일 수 있습니다. 잠시 후 다시 시도하세요."
        )
    error = ProviderError(MODEL_SERVER_UNAVAILABLE, message)
    error.details = {"reportedWindow": window}  # type: ignore[attr-defined]
    return error


def window_too_small(window: int, needed: int) -> ProviderError | None:
    """The plain error for a window below what snowpea's fixed parts need, else ``None``."""
    if window <= 0 or needed <= 0 or window > needed:
        return None
    error = ProviderError(
        CONTEXT_WINDOW_TOO_SMALL,
        f"the model's context window is {window} tokens, but snowpea's system prompt "
        f"and tool definitions alone need about {needed}; use a model or server "
        "setting with a larger context window",
    )
    error.details = {"windowTokens": window, "neededTokens": needed}  # type: ignore[attr-defined]
    return error


def guidelines_too_large(core: Core | None, session: Session) -> ProviderError | None:
    """P1 review, M10: the person's global guidelines alone do not fit the model's
    window.  They are never cut, so the turn ends before anything is sent, with
    what to do about it; ``None`` when they fit (or are off, or the window is
    unknown)."""
    from snowpea_core import guidelines

    home, _key = guidelines.for_prompt(core)
    if home is None:
        return None
    window = int(compaction.window_for(core, session) or session.context_window or 0)  # type: ignore[arg-type]
    if window <= 0:
        return None
    text, _notice = guidelines.load_for_prompt(home)
    # A token is at least one byte: a file with fewer bytes than the window fits.
    if len(text.encode("utf-8")) < window:
        return None
    needed = history_mod.estimate_tokens(text)
    if needed < window:
        return None
    error = ProviderError(
        CONTEXT_WINDOW_TOO_SMALL,
        f"your global guidelines ({guidelines.shown_path(home)}) alone need about {needed} "
        f"tokens, but the model's context window is {window}; snowpea never cuts them, so "
        "nothing was sent. Shorten the file (/guidelines) or use a model with a larger "
        "context window",
    )
    error.details = {  # type: ignore[attr-defined]
        "windowTokens": window, "neededTokens": needed, "what": "globalGuidelines",
    }
    return error


def _learn_overflow(
    core: Core,
    session: Session,
    exc: BaseException,
    sent: list[ChatMessage],
    specs: list[Any] | None = None,
) -> ProviderError | None:
    """Keep what a context-overflow 400 says: the real window and the real prompt size.

    Returns the :data:`CONTEXT_WINDOW_TOO_SMALL` error when the window it
    names cannot even hold the system prompt and tool schemas — compacting
    the conversation cannot help then, so the turn should end with that.
    """
    prompt, window = overflow_numbers(str(exc))
    needed = fixed_tokens(sent) + _spec_tokens(specs)
    if prompt:
        compaction.learn_from_overflow(session, prompt, estimate_messages(sent))
        _note_prompt_refused(core, session, prompt)
    if window >= 1024:
        try:
            vendor = session.provider or core.providers.default_vendor()
            core.providers.learn_context_window(vendor, session.model, window)
            session.context_window = window
        except Exception:  # noqa: BLE001 - learning is a bonus
            log.debug("could not keep the window an overflow named", exc_info=True)
    return window_too_small(window, needed)


def _spec_tokens(specs: list[Any] | None) -> int:
    """Estimated tokens of the tool schemas sent with every request."""
    if not specs:
        return 0
    try:
        text = json.dumps([getattr(s, "__dict__", s) for s in specs], default=str)
    except (TypeError, ValueError):
        return 0
    return history_mod.estimate_tokens(text)


def _note_prompt_accepted(core: Core, session: Session, tokens: int) -> None:
    """A prompt this size went through: the model's window is at least that."""
    try:
        vendor = session.provider or core.providers.default_vendor()
        core.providers.note_prompt_accepted(vendor, session.model, tokens)
    except Exception:  # noqa: BLE001 - learning is a bonus
        log.debug("could not keep an accepted prompt size", exc_info=True)


def _note_prompt_refused(core: Core, session: Session, tokens: int) -> None:
    """A prompt this size was refused for its length: the window is below that."""
    try:
        vendor = session.provider or core.providers.default_vendor()
        core.providers.note_prompt_refused(vendor, session.model, tokens)
    except Exception:  # noqa: BLE001 - learning is a bonus
        log.debug("could not keep a refused prompt size", exc_info=True)


async def _retry_bogus_overflow(
    core: Core,
    session: Session,
    provider: Any,
    messages: list[ChatMessage],
    specs: list[Any],
    config: AgentConfig,
    exc: ProviderError,
) -> _Attempt:
    """Wait and retry when the server named an implausible window; never compacts."""
    last = exc
    delays = BOGUS_OVERFLOW_BACKOFF_SEC
    total = len(delays)
    for attempt_no, delay in enumerate(delays, start=1):
        notice = (
            "The model server reported an implausible context size; waiting "
            f"before retry {attempt_no}/{total} in {delay:.0f}s."
        )
        await core.hub.emit_event(
            session.id,
            events.provider_retry(
                attempt_no, total, delay, _error_class(exc), "transient", None
            ),
        )
        await core.hub.emit_event(
            session.id, events.hook_continue(notice, attempt_no, "provider_retry", total)
        )
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(session.interrupt.wait(), timeout=delay)
        if session.interrupt.is_set():
            raise last
        try:
            return await _model_turn(core, session, provider, messages, specs, config)
        except ProviderError as retry_exc:
            if context_overflow(retry_exc) and implausible_overflow_window(session, retry_exc):
                last = retry_exc
                exc = retry_exc
                continue
            raise
    raise bogus_overflow_error(last) from last


#: A request this big (tokens) is worth testing for length after a bare 400.
OPAQUE_LENGTH_MIN_TOKENS = 32_768
#: Messages at the end of the request that are left whole in the trial copy.
TRIAL_KEEP_TAIL = 4
#: Shorter texts are not worth cutting in the trial copy.
TRIAL_MIN_CHARS = 1_200
TRIAL_CUT_NOTE = "\n…[cut to test whether the request was too long]…\n"


def is_opaque_rejection(exc: BaseException) -> bool:
    """True for a bare 400 that names no reason ("invalid request to model")."""
    from snowpea_core.providers.openai_compat import _is_opaque_rejection

    return (
        isinstance(exc, ProviderError)
        and getattr(exc, "code", None) != errors.IMAGE_REJECTED
        and _is_opaque_rejection(str(exc))
    )


def _halved(text: str) -> str:
    if len(text) < TRIAL_MIN_CHARS:
        return text
    quarter = len(text) // 4
    return text[:quarter] + TRIAL_CUT_NOTE + text[-quarter:]


def shrunk_for_trial(messages: list[ChatMessage]) -> list[ChatMessage]:
    """A copy of the request with everything but its tail cut to about half.

    Old tool results and old turns go first in spirit — they are the bulk — but
    halving every older text keeps the copy simple and the size predictable.
    The stored history is never touched.
    """
    cutoff = max(0, len(messages) - TRIAL_KEEP_TAIL)
    out: list[ChatMessage] = []
    for index, message in enumerate(messages):
        if index >= cutoff or message.sensitive:
            out.append(message)
            continue
        content = message.content
        if isinstance(content, str):
            content = _halved(content)
        else:
            content = [
                {**part, "text": _halved(part["text"])}
                if part.get("type") == "text" and isinstance(part.get("text"), str)
                else part
                for part in content
            ]
        out.append(replace(message, content=content))
    return out


async def _length_trial(
    core: Core, session: Session, provider: Any, trial: list[ChatMessage], specs: list[Any]
) -> bool:
    """Send the shrunk copy once (one output token, nothing shown); True if it went through."""
    from snowpea_core.providers.openai_compat import OPAQUE_REPLAY_PAUSE_SEC

    # Gateways that allow one request a second answer the retry with a 429.
    await asyncio.sleep(OPAQUE_REPLAY_PAUSE_SEC)
    try:
        async for _event in provider.stream(trial, specs, max_tokens=1):
            if session.interrupt.is_set():
                return False
    except Exception:  # noqa: BLE001 - any failure means it was not (only) length
        log.debug("the length trial failed for %s", session.id, exc_info=True)
        return False
    return True


async def _opaque_was_length(
    core: Core,
    session: Session,
    provider: Any,
    messages: list[ChatMessage],
    specs: list[Any],
    exc: BaseException,
) -> bool:
    """After a bare 400: was the request too long? Tested once, on a shrunk copy.

    Only a big request is worth the extra call (over 32K tokens or half the
    window in force). A copy at about half the size that goes through means it
    was length: the refused size becomes the model's upper bound. One that
    fails too means it was not, and the original error stands.
    """
    estimate = int(estimate_messages(messages) * max(1.0, session.context_ratio))
    window = compaction.window_for(core, session)
    if estimate < OPAQUE_LENGTH_MIN_TOKENS and estimate < window // 2:
        return False
    if not await _length_trial(core, session, provider, shrunk_for_trial(messages), specs):
        return False
    log.info(
        "a bare 400 on ~%d tokens was length for %s/%s; compacting",
        estimate,
        session.provider,
        session.model,
    )
    _note_prompt_refused(core, session, estimate)
    return True


def transient_provider_error(exc: BaseException) -> bool:
    """True for a provider error a retry can fix (timeouts, resets, 429/5xx)."""
    return isinstance(exc, ProviderError) and bool(_TRANSIENT_PROVIDER.search(str(exc)))


#: Transport errors raised before a request reached the server: nothing was
#: sent, so trying again cannot repeat anything.
_CONNECT_ERROR_NAMES = frozenset({"ConnectError", "ConnectTimeout"})
#: The same failures as the adapters word them (the wrapped class name is kept
#: in the text) and as the operating system words a lookup or route failure.
_CONNECT_FAILURE = re.compile(
    r"\bConnectError\b|\bConnectTimeout\b|nodename nor servname|name or service not known|"
    r"temporary failure in name resolution|getaddrinfo failed|network is unreachable|"
    r"no route to host|connection refused",
    re.IGNORECASE,
)


def connection_failure(exc: BaseException) -> bool:
    """True when a provider call failed before it reached the server.

    DNS failure, connection refused or unreachable, connect timeout: what a
    machine that slept or lost its network sees.  The wrapped exception's type
    decides when there is one; the text is the fallback.
    """
    if not isinstance(exc, ProviderError):
        return False
    seen: set[int] = set()
    cause: BaseException | None = exc.__cause__ or exc.__context__
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if any(klass.__name__ in _CONNECT_ERROR_NAMES for klass in type(cause).__mro__):
            return True
        cause = cause.__cause__ or cause.__context__
    return bool(_CONNECT_FAILURE.search(str(exc)))


#: How often a wait on the model server wakes to look at the clock, and when
#: and how often it says so (``provider.waiting``, 1.37.0).
PROVIDER_WAIT_TICK = 5.0
PROVIDER_WAIT_NOTICE_AFTER = 15.0
PROVIDER_WAIT_NOTICE_EVERY = 10.0


def _silence_limits(core: Core) -> tuple[float, float]:
    """``(first_token, idle)`` seconds after which a silent call fails; 0 is no limit."""
    agent = getattr(core.settings, "agent", None)
    try:
        return (
            max(0.0, float(getattr(agent, "provider_first_token_sec", 0) or 0)),
            max(0.0, float(getattr(agent, "provider_idle_sec", 0) or 0)),
        )
    except (TypeError, ValueError):
        return 0.0, 0.0


#: First backoff before a provider retry, doubled each time (capped at 30 s).
PROVIDER_RETRY_BASE_SEC = 2.0


@dataclass
class _RoundModel:
    """What one model call runs on: the session's own model, or ``deep`` (1.33.0)."""

    provider: Any
    config: AgentConfig
    fixed_tool_list: bool
    #: True for a planning round on ``models.categories.deep``.
    deep: bool = False


class _RouteView:
    """``session`` as :func:`agent_config` should read it for another route."""

    def __init__(self, session: Session, provider: str | None, model: str | None) -> None:
        self._session = session
        self.provider = provider
        self.model = model

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


def _round_model(core: Core, session: Session, own: _RoundModel) -> _RoundModel:
    """``own``, unless a root session that plans has ``deep`` to think on.

    A root session in plan mode runs on ``models.categories.deep`` when that
    is set (1.33.0), checked every round so a turn that leaves plan mode goes
    back to its own model at the next call.  The round's output budget,
    thinking, effort and tool-list style are read for the deep model; the
    provider is built once per ``(vendor, model)``.  With ``deep`` unset this
    returns ``own`` itself, so nothing about the session's requests changes.
    """
    if session.is_subagent or session.mode != "plan":
        return own
    deep = deep_if_set(core.settings, workdir=session.workdir)
    if not deep.resolved():
        return own
    key = (deep.provider, deep.model)
    cached = session.deep_provider
    if cached is None or cached[0] != key:
        cached = (key, core.providers.get(deep.provider, deep.model))
        session.deep_provider = cached
    config = agent_config(core, _RouteView(session, deep.provider, deep.model))  # type: ignore[arg-type]
    vendor = deep.provider or core.providers.default_vendor()
    return _RoundModel(
        provider=cached[1],
        config=replace(config, max_tool_rounds=own.config.max_tool_rounds, model=deep.model),
        fixed_tool_list=core.providers.is_local_style(vendor),
        deep=True,
    )


def _round_messages(messages: list[ChatMessage], current: _RoundModel) -> list[ChatMessage]:
    """The request's messages; a deep round is sent no stored reasoning.

    That reasoning came from the session's own model, and one vendor's
    thinking replayed to another is at best noise.  Only this request is
    changed — the stored history keeps it for the session's own next call.
    """
    if not current.deep:
        return messages
    return [replace(m, reasoning=None) if m.reasoning else m for m in messages]


def _error_class(exc: BaseException) -> str:
    """A short name for a provider failure: ``ReadTimeout``, ``HTTP 503``, ….

    The adapters wrap the transport's error in a :class:`ProviderError`; the
    wrapped one's class is the useful name when there is one.
    """
    cause = exc.__cause__ or exc.__context__
    if cause is not None and not isinstance(cause, ProviderError):
        return type(cause).__name__
    text = str(exc)
    named = re.search(r"\b([A-Z][A-Za-z]*(?:Timeout|Error|Exception))\b", text)
    if named:
        return named.group(1)
    status = re.search(r"http (\d{3})", text, re.IGNORECASE)
    if status:
        return f"HTTP {status.group(1)}"
    return "timeout" if re.search(r"timed? ?out", text, re.IGNORECASE) else "error"


def _unknown_vision_with_images(core: Core, session: Session, messages: list[ChatMessage]) -> bool:
    """True when this request carries pictures to a model nobody has probed for vision."""
    from snowpea_core.providers import content as content_parts

    try:
        vendor = session.provider or core.providers.default_vendor()
        unknown = core.providers.vision_for(vendor, session.model) is None
        return unknown and content_parts.messages_have_images(messages)
    except Exception:  # noqa: BLE001 - this only decides whether to tell the surface
        return False


def _step_budget(core: Core) -> float:
    """Seconds one model step may spend across its retries; ``0`` is no cap."""
    try:
        return max(0.0, float(core.settings.agent.provider_step_budget_sec))
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _is_silence_timeout(exc: BaseException) -> bool:
    """True when the failure is the server saying nothing for the read timeout."""
    return bool(re.search(r"timeout|timed out", str(exc), re.IGNORECASE))


#: The failure :func:`_stream_once_raw` raises when a silence limit is reached.
_SILENCE_LIMIT = re.compile(r"the model server sent no (?:first token|idle) for \d+s")


def _retry_reason(exc: BaseException) -> str:
    """``provider.retry.reason`` for a retry that is not ``unreachable`` (1.51.0)."""
    if getattr(exc, "code", None) == "timeout" and _SILENCE_LIMIT.search(str(exc)):
        return "silent"
    return "transient"


def _provider_retries(core: Core) -> int:
    try:
        return max(0, int(core.settings.agent.provider_retries))
    except (AttributeError, TypeError, ValueError):
        return 3


def _connect_wait(core: Core) -> float:
    """Seconds connection failures are retried for; ``0`` counts them as retries."""
    try:
        return max(0.0, float(core.settings.agent.provider_connect_wait_sec))
    except (AttributeError, TypeError, ValueError):
        return 300.0


def _duration(seconds: float) -> str:
    """``45 s`` / ``5 min`` for a person to read."""
    if seconds < 120:
        return f"{seconds:.0f} s"
    return f"{seconds / 60:.0f} min"


async def _stream_once(
    core: Core,
    session: Session,
    provider: Any,
    messages: list[ChatMessage],
    specs: list[Any],
    *,
    max_tokens: int,
    thinking: str,
    effort: str | None = None,
    reasoning_base: int = 0,
) -> _Attempt:
    """One provider call, retried on a transient failure (``agent.provider_retries``).

    Backs off 2 s, 4 s, 8 s … (capped at 30 s), stops waiting when the user
    presses Stop, and says on the session that it is retrying. A request the
    server refused (a 400, a bad key) is not retried: it would fail the same way.

    A failure that never reached the server (DNS, refused, unreachable,
    connect timeout — a machine that slept or lost its network) has its own
    budget: it is retried with the same backoff until
    ``agent.provider_connect_wait_sec`` has passed since the first one, without
    using up ``provider_retries`` or the step budget.
    """
    probing = _unknown_vision_with_images(core, session, messages)
    retries = _provider_retries(core)
    connect_wait = _connect_wait(core)
    budget = _step_budget(core)
    started = monotonic()
    silent_failures = 0
    failures = 0  # retries charged to ``provider_retries``
    connect_retries = 0  # retries of an unreachable server
    backoff_no = 0
    connect_since: float | None = None
    #: Seconds spent on connection failures and their waits, which the step
    #: budget does not count: the server was never reached.
    connect_spent = 0.0
    while True:
        attempt_started = monotonic()
        try:
            done = await _stream_once_raw(
                core,
                session,
                provider,
                messages,
                specs,
                max_tokens=max_tokens,
                thinking=thinking,
                effort=effort,
                reasoning_base=reasoning_base,
            )
            if probing and image_describe.cannot_see(core, session):
                # The first picture taught the adapter this model is text-only.
                await image_describe.notify_unseen(core, session, "no_vision_model", "attachment")
            return done
        except ProviderError as exc:
            if session.interrupt.is_set():
                raise
            now = monotonic()
            unreachable = connect_wait > 0 and connection_failure(exc)
            if unreachable:
                connect_spent += now - attempt_started
                if connect_since is None:
                    connect_since = now
                waited = now - connect_since
                if waited >= connect_wait:
                    raise ProviderError(
                        "internal",
                        f"the network or the model server was unreachable for "
                        f"{_duration(waited)} ({exc})",
                    ) from exc
                delay = min(
                    30.0, PROVIDER_RETRY_BASE_SEC * (2**backoff_no), connect_wait - waited
                )
                backoff_no += 1
                connect_retries += 1
                # Its own count: these retries do not use up provider_retries (1.51.0).
                attempt = connect_retries
                notice = (
                    f"The network or the model server is unreachable ({exc}); retrying "
                    f"in {delay:.0f}s, for up to {_duration(connect_wait)} in all."
                )
                log.warning(
                    "provider unreachable (%s); retry in %.0fs, %.0fs of %.0fs waited",
                    exc,
                    delay,
                    waited,
                    connect_wait,
                )
                max_retries: int | None = None
                reason = "unreachable"
                wait_left: int | None = max(0, round(connect_wait - waited))
            else:
                if failures >= retries or not transient_provider_error(exc):
                    raise
                if _is_silence_timeout(exc):
                    # A server that sat silent for the whole read timeout is not
                    # likely to answer the next try: one more, not three.
                    silent_failures += 1
                spent = now - started - connect_spent
                if (silent_failures > 1) or (budget and spent >= budget):
                    raise ProviderError(
                        "internal",
                        f"model server too slow: no answer after "
                        f"{spent:.0f}s over {failures + 1} tries ({exc})",
                    ) from exc
                delay = min(30.0, PROVIDER_RETRY_BASE_SEC * (2**backoff_no))
                backoff_no += 1
                failures += 1
                attempt = failures
                max_retries = retries
                reason = _retry_reason(exc)
                wait_left = None
                notice = (
                    f"The model server did not answer ({exc}); retrying "
                    f"{attempt}/{retries} in {delay:.0f}s."
                )
                log.warning(
                    "provider call failed (%s); retry %d/%d in %.0fs",
                    exc,
                    attempt,
                    retries,
                    delay,
                )
            await core.hub.emit_event(
                session.id,
                events.provider_retry(
                    attempt, max_retries, delay, _error_class(exc), reason, wait_left
                ),
            )
            await core.hub.emit_event(
                session.id, events.hook_continue(notice, attempt, "provider_retry", max_retries)
            )
            waited_from = monotonic()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(session.interrupt.wait(), timeout=delay)
            if unreachable:
                connect_spent += monotonic() - waited_from
            if session.interrupt.is_set():
                raise


async def _stream_once_raw(
    core: Core,
    session: Session,
    provider: Any,
    messages: list[ChatMessage],
    specs: list[Any],
    *,
    max_tokens: int,
    thinking: str,
    effort: str | None = None,
    reasoning_base: int = 0,
) -> _Attempt:
    """One provider call, drained into an :class:`_Attempt`."""
    hub = core.hub
    attempt = _Attempt()
    chunks: list[str] = []
    sent_estimate = estimate_messages(messages)
    # ``thinking`` is offered only to an adapter that declares a switch, so a
    # provider written before the option existed (or a test double) keeps its
    # two-argument signature.
    extra: dict[str, Any] = (
        {"thinking": thinking} if getattr(provider, "supports_thinking_option", False) else {}
    )
    # Same contract for the effort tier: only an adapter that declares it is
    # sent one, so a provider written before the option existed (or a test
    # double) keeps its old signature (CORE-effort).
    if effort and getattr(provider, "supports_effort_option", False):
        extra["effort"] = effort

    # Thinking is streamed a fragment at a time, and every fragment published
    # is a repaint in every attached surface — for a minutes-long think, a
    # hundred a second, all to move one character count. They are batched into
    # ``REASONING_EMIT_INTERVAL`` windows instead: the first fragment goes out
    # at once so "Thinking…" appears immediately, the rest are concatenated,
    # and the count each window carries is the running total, so a surface that
    # only reads ``chars`` is never behind.
    pending_reasoning: list[str] = []
    thought: list[str] = []
    last_reasoning_at = 0.0

    async def flush_reasoning() -> None:
        nonlocal last_reasoning_at
        if not pending_reasoning:
            return
        text = "".join(pending_reasoning)
        pending_reasoning.clear()
        last_reasoning_at = monotonic()
        await hub.emit_event(
            session.id,
            events.message_reasoning(text, reasoning_base + attempt.reasoning_chars),
        )

    async def handle_event(event: Any) -> bool:
        """Drain one provider event; return True when the stream should stop."""
        if session.interrupt.is_set():
            attempt.interrupted = True
            return True
        if event.kind == "text_delta" and event.text:
            # The answer has started, so whatever thinking led to it is over.
            await flush_reasoning()
            chunks.append(event.text)
            await hub.emit_event(session.id, events.message_delta(event.text))
        elif event.kind == "reasoning_delta" and event.text:
            # Hidden thinking never joins the answer: it is published so a
            # surface can say the model is working, and how much of the budget
            # the working has already taken.
            attempt.reasoning_chars += len(event.text)
            pending_reasoning.append(event.text)
            thought.append(event.text)
            if monotonic() - last_reasoning_at >= REASONING_EMIT_INTERVAL:
                await flush_reasoning()
        elif event.kind == "tool_call" and event.tool_call is not None:
            await flush_reasoning()
            attempt.calls.append(event.tool_call)
        elif event.kind == "usage" and event.usage is not None:
            # The vendor's own prompt count beats any local estimate.
            attempt.input_tokens += event.usage.input_tokens
            attempt.output_tokens += event.usage.output_tokens
            attempt.reasoning_tokens += event.usage.reasoning_tokens
            attempt.cached_input_tokens += event.usage.cached_input_tokens
            if event.usage.timings:
                attempt.timings = event.usage.timings
            compaction.record_provider_usage(session, event.usage.input_tokens, sent_estimate)
            _note_prompt_accepted(core, session, event.usage.input_tokens)
            await hub.emit_event(
                session.id,
                events.usage(
                    event.usage.input_tokens,
                    event.usage.output_tokens,
                    provider=getattr(provider, "vendor", None) or session.provider,
                    model=getattr(provider, "model", None) or session.model,
                    cached_input_tokens=event.usage.cached_input_tokens,
                    timings=event.usage.timings,
                ),
            )
        elif event.kind == "done":
            if event.error:
                await hub.emit_event(session.id, events.error(errors.INTERNAL, event.error))
            attempt.stop_reason = event.stop_reason or "end_turn"
        return False

    # The interrupt flag is only visible between yielded events.  During a long
    # local prefill the HTTP stream can sit silent for tens of seconds, so Stop
    # used to look like a no-op until the first SSE line arrived.  Race each
    # ``__anext__`` against the session interrupt and close the generator on
    # Stop so the provider request is torn down immediately.
    timing = CallTiming(
        session.id,
        "turn",
        str(getattr(provider, "vendor", None) or session.provider or ""),
        str(getattr(provider, "model", None) or session.model or ""),
    )
    # One model call is one step of the turn (M17 2a).
    session.current_step = int(getattr(session, "current_step", 0) or 0) + 1
    step_no = session.current_step
    turn_of_step = getattr(session, "current_turn", None)
    await hub.emit_event(
        session.id, events.step_started(turn_of_step, step_no, timing.vendor, timing.model)
    )
    step_error: str | None = None
    step_error_code: str | None = None
    step_numbers: dict[str, int] = {}
    stream = provider.stream(messages, specs, max_tokens=max_tokens, **extra)
    interrupt_watcher = asyncio.ensure_future(session.interrupt.wait())
    next_event: asyncio.Task[Any] | None = None
    # Each ``__anext__`` task copies this context, so the adapter opening its
    # HTTP client inside one sees which session the call is for.
    routed = routing.for_session(session.id)
    routed.__enter__()
    first_limit, idle_limit = _silence_limits(core)
    got_event = False
    try:
        while True:
            next_event = asyncio.ensure_future(stream.__anext__())
            silent_from = monotonic()
            last_notice = 0.0
            try:
                while True:
                    done, _ = await asyncio.wait(
                        {next_event, interrupt_watcher},
                        timeout=PROVIDER_WAIT_TICK,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if done:
                        break
                    silent = monotonic() - silent_from
                    phase = "idle" if got_event else "first_token"
                    limit = idle_limit if got_event else first_limit
                    if limit and silent >= limit:
                        next_event.cancel()
                        with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                            await next_event
                        raise ProviderError(
                            "timeout",
                            f"the model server sent no {phase.replace('_', ' ')} for "
                            f"{silent:.0f}s (timed out)",
                        )
                    if silent >= PROVIDER_WAIT_NOTICE_AFTER and (
                        monotonic() - last_notice >= PROVIDER_WAIT_NOTICE_EVERY
                    ):
                        last_notice = monotonic()
                        await hub.emit_event(
                            session.id, events.provider_waiting(int(silent), phase)
                        )
            except asyncio.CancelledError:
                next_event.cancel()
                with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                    await next_event
                attempt.interrupted = True
                raise
            if interrupt_watcher in done and session.interrupt.is_set():
                next_event.cancel()
                with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                    await next_event
                attempt.interrupted = True
                break
            if next_event in done:
                try:
                    event = next_event.result()
                except StopAsyncIteration:
                    break
                timing.first()
                got_event = True
                if await handle_event(event):
                    break
    except Exception as exc:
        step_error = str(exc) or type(exc).__name__
        # The code the turn's ``error`` event will carry (1.51.0).
        step_error_code = (
            str(exc.code) if isinstance(exc, ProviderError) and exc.code else errors.INTERNAL
        )
        raise
    finally:
        if not interrupt_watcher.done():
            interrupt_watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await interrupt_watcher
        if next_event is not None and not next_event.done():
            next_event.cancel()
            with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                await next_event
        with contextlib.suppress(RuntimeError):
            await stream.aclose()
        routed.__exit__(None, None, None)
        step_numbers = timing.done(
            input_tokens=attempt.input_tokens,
            output_tokens=attempt.output_tokens,
            # vLLM does not split reasoning out of completion_tokens; estimate
            # it from what streamed rather than log reasoning=0.
            reasoning_tokens=attempt.reasoning_tokens
            or -(-attempt.reasoning_chars // CHARS_PER_TOKEN),
            cached_input_tokens=attempt.cached_input_tokens,
            outcome="interrupted" if attempt.interrupted else attempt.stop_reason,
            timings=attempt.timings,
        )
        if step_error is not None:
            with contextlib.suppress(Exception):
                await hub.emit_event(
                    session.id,
                    events.step_done(
                        turn_of_step,
                        step_no,
                        "error",
                        error=step_error[:500],
                        errorCode=step_error_code,
                        # What streamed before the failure (1.50.0).
                        text="".join(chunks),
                        reasoning="".join(thought),
                        **_step_usage(attempt),
                        **step_numbers,
                    ),
                )
    await flush_reasoning()
    outcome = "interrupted" if attempt.interrupted else (attempt.stop_reason or "end_turn")
    await hub.emit_event(
        session.id,
        events.step_done(
            turn_of_step,
            step_no,
            outcome,
            # A stream that ended in error is the ``internal`` error event above.
            errorCode={"interrupted": "interrupted", "error": errors.INTERNAL}.get(outcome),
            text="".join(chunks),
            reasoning="".join(thought),
            toolCalls=len(attempt.calls),
            **_step_usage(attempt),
            **step_numbers,
        ),
    )
    # Nothing thought is dropped, including by an interrupt: the last window is
    # always published, so the totals a surface shows match what was counted.
    await flush_reasoning()
    attempt.text = "".join(chunks)
    attempt.reasoning = "".join(thought)
    return attempt


async def _model_turn(
    core: Core,
    session: Session,
    provider: Any,
    messages: list[ChatMessage],
    specs: list[Any],
    config: AgentConfig,
) -> _Attempt:
    """One assistant turn, including the recovery from an output-limit stop.

    A reasoning model can spend the whole budget thinking and answer nothing,
    and a long review can stop mid-sentence.  Neither used to be visible: the
    turn simply ended with an empty or half-written message (CORE-reasoning-
    budget).  Two recoveries, in this order:

    * nothing visible and reasoning tokens burned -> ask again once with
      thinking off, or, when the provider has no such switch, with twice the
      budget;
    * something visible -> resume it, at most :data:`MAX_CONTINUATIONS` times,
      and join the pieces.
    """
    specs = core.tools.request_specs(specs, session)
    attempt = await _stream_once(
        core,
        session,
        provider,
        messages,
        specs,
        max_tokens=config.max_tokens,
        thinking=config.thinking,
        effort=config.effort,
    )
    if attempt.interrupted or not attempt.truncated or attempt.calls:
        return attempt

    if not attempt.text.strip() and attempt.reasoning_tokens > 0:
        spent = attempt.reasoning_tokens
        can_stop_thinking = (
            bool(getattr(provider, "supports_thinking_option", False)) and config.thinking != "off"
        )
        if can_stop_thinking:
            log.info(
                "turn spent its whole %d-token budget on reasoning (%d tokens); "
                "retrying with thinking off",
                config.max_tokens,
                spent,
            )
            budget, thinking = config.max_tokens, "off"
        else:
            budget = context_windows.clamp_output_tokens(
                config.model or session.model, config.max_tokens * 2
            )
            thinking = config.thinking
            log.info(
                "turn spent its whole %d-token budget on reasoning (%d tokens); retrying with %d",
                config.max_tokens,
                spent,
                budget,
            )
        retry = await _stream_once(
            core,
            session,
            provider,
            messages,
            specs,
            max_tokens=budget,
            thinking=thinking,
            # A turn that burned its budget on thinking is retried with *less*
            # of it, not the same tier again.
            effort="low" if thinking != "off" else config.effort,
            reasoning_base=attempt.reasoning_chars,
        )
        retry.reasoning_chars += attempt.reasoning_chars
        retry.reasoning_tokens += attempt.reasoning_tokens
        retry.input_tokens += attempt.input_tokens
        retry.output_tokens += attempt.output_tokens
        attempt = retry
        if attempt.interrupted or not attempt.truncated or attempt.calls:
            return attempt

    while (
        attempt.truncated
        and attempt.text.strip()
        and not attempt.calls
        and not attempt.interrupted
        and attempt.continuations < MAX_CONTINUATIONS
    ):
        log.info("answer hit the output limit; continuing (%d)", attempt.continuations + 1)
        # The partial answer is handed back as the assistant turn it was, with
        # the instruction as the next user message.  It is a local list: the
        # session history only ever sees the joined text, so an interrupted
        # continuation cannot leave half an answer behind.
        resumed = await _stream_once(
            core,
            session,
            provider,
            [
                *messages,
                ChatMessage(role="assistant", content=attempt.text),
                ChatMessage(role="user", content=CONTINUE_INSTRUCTION),
            ],
            specs,
            max_tokens=config.max_tokens,
            thinking=config.thinking,
            effort=config.effort,
            reasoning_base=attempt.reasoning_chars,
        )
        attempt = _Attempt(
            text=attempt.text + resumed.text,
            calls=resumed.calls,
            stop_reason=resumed.stop_reason,
            reasoning_chars=attempt.reasoning_chars + resumed.reasoning_chars,
            reasoning=attempt.reasoning + resumed.reasoning,
            reasoning_tokens=attempt.reasoning_tokens + resumed.reasoning_tokens,
            input_tokens=attempt.input_tokens + resumed.input_tokens,
            output_tokens=attempt.output_tokens + resumed.output_tokens,
            continuations=attempt.continuations + 1,
            interrupted=resumed.interrupted,
        )
    return attempt


#: Whose words start a turn.  ``human``: the session's own person (a surface,
#: the CLI, the bound gateway user).  ``agent``: text a model wrote
#: (``queue_command``, a delegation's announce turn, a queued ``/ralplan``).
#: ``member``: someone else in a gateway group chat.  ``schedule``: a job.
#: ``system``: a core-started ``[system]`` turn.
#: ``jarvis``: the Jarvis session's ``session_prompt`` / ``session_steer`` (M19).
ORIGINS = frozenset({"human", "agent", "member", "schedule", "system", "jarvis"})


def note_origin(session: Session, turn_id: str, origin: str) -> None:
    """Record whose words turn ``turn_id`` runs on, for every nested run of it."""
    origins = session.turn_origins
    origins[turn_id] = origin if origin in ORIGINS else "agent"
    while len(origins) > 64:
        origins.pop(next(iter(origins)))


def note_caller(session: Session, turn_id: str, who: Any) -> None:
    """Record who started turn ``turn_id`` (a ``person_gate.CallerSnapshot``).

    Security review 7, H-1/M-2: what the turn does later — a tool that
    schedules a job or adds an MCP server — is judged by this, not by whatever
    connection the session has by then.  Words another caller adds to the turn
    (a steer, a prompt folded in) make it theirs too: a caller that is not a
    local person replaces a local person's or an unknown one, never the reverse.
    """
    callers = getattr(session, "turn_callers", None)
    if who is None or callers is None or not turn_id:  # ("" is SPAWNER: note_spawner's)
        return
    if getattr(who, "origin", None) != "schedule":
        # Someone else's words joined a scheduler's turn: it no longer runs with
        # the job's grants or mode (security review of 1.68.0, L3).
        getattr(session, "scheduler_turns", set()).discard(turn_id)
    known = callers.get(turn_id)
    if known is not None and (
        getattr(known, "kind", "none") not in ("person", "none")
        or getattr(who, "kind", "none") in ("person", "none")
    ):
        return
    callers[turn_id] = who
    while len(callers) > 64:
        callers.pop(next(key for key in callers if key != SPAWNER))


def note_asker(core: Any, session: Session, who: Any, *, starts_turn: bool = False) -> None:
    """Make the person whose words start or steer the turn its asker (0.2.91).

    ``approval.request`` / ``question.request`` of the turn go to the surface
    the person is actually typing on (``person_gate.asker_for``), not to
    whichever client opened or last resumed the session.  A turn nobody typed
    (Jarvis, a schedule, a messenger, the agent's own) has no asker
    (``starts_turn``): its requests go to the origin, as before.  A steer from
    another surface moves the requests already waiting there (``follow_asker``).
    """
    from snowpea_core.server.person_gate import asker_for

    conn = asker_for(session, who)
    if conn is None:
        if starts_turn:
            session.asker_conn = None
        return
    if session.asker_conn is conn:
        return
    session.asker_conn = conn
    for queue in (getattr(core, "approvals", None), getattr(core, "questions", None)):
        follow = getattr(queue, "follow_asker", None)
        if follow is not None:
            asyncio.ensure_future(follow())


#: ``Session.turn_callers`` key for work started in an IDLE session's name by an
#: RPC (``agent.spawn``, ``team.start``): the children it runs have no turn of
#: the parent to answer for them.
SPAWNER = ""


def note_spawner(session: Session, who: Any) -> None:
    """Record who asked ``session`` to run children or workers (``agent.spawn``,
    ``team.start``): they answer with this caller while the session has no turn
    of its own running, and a running turn is that caller's too from now on."""
    callers = getattr(session, "turn_callers", None)
    if who is None or callers is None:
        return
    callers[SPAWNER] = who
    note_caller(session, getattr(session, "current_turn", None) or "", who)


def turn_caller(core: Any, session: Any) -> Any:
    """Who started the turn ``session`` is running (a ``CallerSnapshot``).

    A delegated child, a team worker or a fork answers with its parent's: the
    chain of ``parent_session_id`` is followed to the first session whose
    running turn has a recorded caller (for a parent with no turn running: who
    last asked it to run children, :func:`note_spawner`).  Nobody recorded (a
    messenger turn, an in-process start): ``person_gate.NOBODY``.
    """
    from snowpea_core.server.person_gate import NOBODY

    sessions = getattr(core, "sessions", None)
    current = session
    for depth in range(16):
        if current is None:
            break
        turn = getattr(current, "current_turn", None)
        callers = getattr(current, "turn_callers", {})
        who = callers.get(turn) if turn else (callers.get(SPAWNER) if depth else None)
        if who is not None:
            return who
        parent = getattr(current, "parent_session_id", None)
        current = sessions.get(parent) if parent and sessions is not None else None
    return NOBODY


#: :data:`ORIGINS` -> ``message.user`` ``origin.kind`` (1.53.0).  ``agent``
#: text (a queued command, ``/ralplan``) is ``system``: no person typed it.
#: ``jarvis`` is the Jarvis session's instructions to a worker (M19 WP4).
_MESSAGE_ORIGIN_KINDS = {
    "jarvis": "jarvis",
    "human": "human",
    "member": "gateway",
    "schedule": "schedule",
    "system": "system",
    "agent": "system",
}


def message_origin(
    session: Session, origin: str | None, surface: str | None = None, kind: str | None = None
) -> dict[str, Any]:
    """The ``message.user`` origin ``{"kind", "surface"}`` for whose words a prompt is.

    ``kind`` overrides the mapping from ``origin`` (``"subagent"`` for a
    delegation's hand-back announcement).  Inside a delegated child nobody
    types: what reads as the person's words there is the lead's brief.
    """
    wire = kind or _MESSAGE_ORIGIN_KINDS.get(origin or "human", "system")
    if wire == "human" and getattr(session, "is_subagent", False):
        wire = "subagent"
    return {"kind": wire, "surface": surface if wire in ("human", "gateway") else None}


def note_message_origin(
    session: Session,
    turn_id: str,
    origin: str,
    surface: str | None = None,
    kind: str | None = None,
) -> None:
    """Record the ``message.user`` origin turn ``turn_id``'s prompt is published with."""
    origins = session.turn_message_origins
    origins[turn_id] = message_origin(session, origin, surface, kind)
    while len(origins) > 64:
        origins.pop(next(iter(origins)))


def start_turn(
    core: Core,
    session: Session,
    text: str,
    *,
    unattended: bool = False,
    model_text: str | None = None,
    refs: list[dict[str, Any]] | None = None,
    expansion: dict[str, Any] | None = None,
    when_busy: str | None = None,
    initiator: str = "user",
    reason: str | None = None,
    origin: str | None = None,
    surface: str | None = None,
    origin_kind: str | None = None,
    show_prompt: bool = False,
    who: Any = None,
    no_tools: bool = False,
    precheck: Any = None,
) -> str:
    """Schedule a turn, or queue it behind the session's active turn.

    ``surface`` and ``origin_kind`` shape the prompt's ``message.user``
    origin (1.53.0, :func:`message_origin`).  ``show_prompt`` publishes a
    system turn's text as ``message.user`` too (see :func:`run_turn`).
    ``who`` is the caller snapshot of the RPC that sent the prompt
    (:func:`note_caller`); a turn the agent queues for itself inherits the
    running turn's.  ``no_tools`` (M90 §18.4, a Jarvis status turn): the turn
    is offered no tools and runs none, takes none of the person's staged
    attachments, and is never folded into a running turn.

    A user can keep typing while tools or subagents are running.  Those
    follow-ups must not start overlapping provider loops against the same
    history.  Capture attachments synchronously, enqueue the complete prompt,
    and let one task drain the session FIFO.
    """
    turn_id = new_turn_id()
    origin = origin or ("system" if initiator == "system" else "human")
    drop_owned_context(session, origin)
    note_origin(session, turn_id, origin)
    note_message_origin(session, turn_id, origin, surface, origin_kind)
    if who is None and origin in ("agent", "system"):
        # What the running turn queued for itself runs for whoever started it.
        who = getattr(session, "turn_callers", {}).get(session.current_turn or "")
    note_caller(session, turn_id, who)
    if no_tools:
        session.no_tools_turns.add(turn_id)
        when_busy = "queue"
    queued = QueuedTurn(
        turn_id=turn_id,
        text=text,
        unattended=unattended,
        attachments=[] if no_tools else pending.take(session.id),
        model_text=model_text,
        refs=refs,
        expansion=expansion,
        when_busy=when_busy if when_busy in ("queue", "steer") else None,
        initiator=initiator,
        reason=reason,
        origin=origin,
        surface=surface,
        show_prompt=show_prompt,
        who=who,
        no_tools=no_tools,
        precheck=precheck,
    )
    task = session.turn_task
    if task is not None and not task.done():
        session.queued_turns.append(queued)
        # The prompt was accepted but will not start yet; say so, or the user
        # has no way to tell it from a dropped keystroke (CORE-fixes-v017 R5).
        waiting = len(session.queued_turns)
        _emit_soon(
            core,
            session,
            events.turn_queued(turn_id, waiting, waiting, text, len(queued.attachments or [])),
        )
        if (queued.when_busy or _busy_policy(core)) == "steer":
            # Wake a lead that is waiting on a delegation; it decides what,
            # if anything, its children are told (``subagent_message``).
            session.user_waiting.set()
        return turn_id
    session.turn_task = asyncio.ensure_future(_drain_turns(core, session, queued))
    return turn_id


def _emit_soon(core: Core, session: Session, event: events.Event) -> None:
    """Emit from a synchronous caller, preserving submission order."""
    asyncio.ensure_future(core.hub.emit_event(session.id, event))


async def flush_queued_turns(core: Core, session: Session) -> list[str]:
    """Drop every queued prompt and tell the surfaces which ones went.

    ``session.interrupt`` means "stop what I asked for", and that has to
    include the follow-ups still waiting behind the running turn — otherwise
    Stop is followed by the queue draining anyway (CORE-fixes-v017 R3).  Each
    dropped prompt also gets its own ``turn.done`` so a client awaiting that
    turn id is not left hanging.

    The copy-and-clear is synchronous, before the first ``await``, so exactly
    the prompts that were waiting when Stop was pressed are dropped and one
    typed a moment later is not.
    """
    dropped = list(session.queued_turns)
    session.queued_turns.clear()
    for queued in dropped:
        session.no_tools_turns.discard(queued.turn_id)
    for index, queued in enumerate(dropped):
        remaining = len(dropped) - index - 1
        await core.hub.emit_event(
            session.id, events.turn_dequeued(queued.turn_id, "dropped", remaining)
        )
        await core.hub.emit_event(session.id, events.turn_done(queued.turn_id, "interrupted"))
    return [queued.turn_id for queued in dropped]


def _busy_policy(core: Core) -> str:
    """How an active turn handles follow-up prompts: ``steer`` or ``queue``."""
    agent = getattr(getattr(core, "settings", None), "agent", None)
    value = str(getattr(agent, "busy", "steer") or "steer").strip().lower()
    return value if value in {"steer", "queue"} else "steer"


async def _flush_notices(session: Session, core: Core | None = None) -> int:
    """Hand ``session.notice`` lines to the model before its next call (1.7.0)."""
    if not session.pending_notices:
        return 0
    lines = _bounded_notice_lines(session.pending_notices)
    current = getattr(session, "current_turn", None)
    if current and any("<untrusted" in str(n) for n in session.pending_notices):
        # M90 §18.11.3: a digest, a worker report or agent output folded into
        # this turn taints it (jarvis/taint.py reads the server's own fences).
        from snowpea_core.jarvis import taint

        taint.note_text(session, "\n".join(map(str, session.pending_notices)), current)
    session.pending_notices.clear()
    noticed = getattr(session, "noticed_turns", None)
    if noticed is not None and session.current_turn:
        # M90 review #8: this turn now carries words no person wrote.
        noticed.add(session.current_turn)
        while len(noticed) > 256:
            noticed.pop()
    store = getattr(core, "store", None)
    if store is not None:
        from snowpea_core.session import notices as session_notices

        await session_notices.clear_session_notices(store, session)
    session.history.append(
        ChatMessage(
            role="user",
            content="\n".join(lines),
            name=compaction.NOTICE_MESSAGE_NAME,
            source=history_mod.source("session-notice", "notice"),
        )
    )
    return len(lines)


def _step_usage(attempt: Any) -> dict[str, Any]:
    """The usage numbers of one model call, for ``step.done``."""
    reasoning = int(getattr(attempt, "reasoning_tokens", 0) or 0) or -(
        -int(getattr(attempt, "reasoning_chars", 0) or 0) // CHARS_PER_TOKEN
    )
    return {
        "inputTokens": int(getattr(attempt, "input_tokens", 0) or 0),
        "cachedInputTokens": getattr(attempt, "cached_input_tokens", None),
        "outputTokens": int(getattr(attempt, "output_tokens", 0) or 0),
        "reasoningTokens": reasoning,
    }


def _steer_after_stop(session: Session, decision: Any, core: Core | None = None) -> None:
    """Put a ``turn.stopping`` decision where the model reads it next (M16 P1.5).

    The decisions are English notes read after the person's words; each one
    restates the person's language, or a local model answers in English.
    """
    text = person_intent.with_language(core, session, decision.text)
    if decision.via == "notice":
        session.pending_notices.append(text)
        if core is not None:
            from snowpea_core.session.notices import schedule_persist

            schedule_persist(core, session)
        return
    session.history.append(
        ChatMessage(
            role="user",
            content=text,
            source=history_mod.source(decision.producer, "notice"),
        )
    )


def _flush_runtime_context(core: Core, session: Session) -> bool:
    """Send the runtime-context snapshot before the next call if it changed (M16 P1.2)."""
    from snowpea_core.agent import runtime_context

    text = runtime_context.take_due(core, session)
    if not text:
        return False
    session.history.append(
        ChatMessage(
            role="user",
            content=text,
            name=runtime_context.MESSAGE_NAME,
            source=history_mod.source("runtime-context", "snapshot"),
        )
    )
    return True


def _bounded_notice_lines(notices: list[str]) -> list[str]:
    """Newest notices that fit in one bounded model message."""
    selected: list[str] = []
    used = 0
    dropped = 0
    for text in reversed(notices):
        line = _clip_notice_line(f"[system] {text}")
        extra = len(line) + (1 if selected else 0)
        if len(selected) >= MAX_NOTICE_FLUSH_COUNT or used + extra > MAX_NOTICE_FLUSH_CHARS:
            dropped += 1
            continue
        selected.append(line)
        used += extra
    selected.reverse()
    if dropped:
        marker = f"[system] [earlier notices omitted: {dropped}]"
        while selected and (
            len(selected) >= MAX_NOTICE_FLUSH_COUNT
            or len("\n".join([marker, *selected])) > MAX_NOTICE_FLUSH_CHARS
        ):
            selected.pop(0)
        selected.insert(0, marker)
    return selected


def _clip_notice_line(text: str) -> str:
    if len(text) <= MAX_NOTICE_FLUSH_CHARS:
        return text
    marker = "\n...[notice truncated]...\n"
    head = max(1, (MAX_NOTICE_FLUSH_CHARS - len(marker)) // 2)
    tail = max(1, MAX_NOTICE_FLUSH_CHARS - len(marker) - head)
    return f"{text[:head].rstrip()}{marker}{text[-tail:].lstrip()}"


async def _steer_queued_turns(core: Core, session: Session) -> int:
    """Fold queued prompts into the running turn as fresh user messages."""
    session.user_waiting.clear()
    await _flush_notices(session, core)
    while session.lead_messages:
        body = f"{LEAD_PREFIX}{session.lead_messages.pop(0)}"
        session.history.append(
            ChatMessage(role="user", content=body, source=history_mod.source("lead", "relay"))
        )
        lead = message_origin(session, None, kind="subagent")
        await core.hub.emit_event(
            session.id, events.message_user(body, steered=True, origin=lead)
        )
    rpc_injected = 0
    while session.rpc_steers:
        # ``session.steer`` is an explicit request, so it ignores agent.busy.
        # Jarvis's ``session_steer`` queues ``(origin, text)`` (M19 WP4).
        item = session.rpc_steers.pop(0)
        steer_origin, text = (item[0], item[1]) if isinstance(item, tuple) else ("human", item)
        # Round 2: Jarvis's steer carries ``(origin, text, precheck, who)``; it is
        # rechecked here, right before it enters the running turn, and its caller
        # joins the turn only once the check passed.
        precheck = item[2] if isinstance(item, tuple) and len(item) > 2 else None
        who = item[3] if isinstance(item, tuple) and len(item) > 3 else None
        if precheck is not None and await _precheck_refusal(precheck) is not None:
            log.info("dropped a steer into %s at insertion: it no longer qualifies",
                     session.id)
            continue
        if who is not None and getattr(who, "kind", "none") != "none":
            note_caller(session, session.current_turn or "", who)
        if await _inject_external_steer(
            core, session, f"steer:{uuid.uuid4().hex}", text, origin=steer_origin
        ):
            rpc_injected += 1
    policy = _busy_policy(core)
    injected = rpc_injected
    if policy == "steer":
        for item in list(getattr(session, "steered_prompts", [])):
            if isinstance(item, tuple):
                source_turn_id, steer_text = item
            else:
                source_turn_id, steer_text = (
                    f"legacy:{len(session.propagated_steers)}",
                    str(item),
                )
            if await _inject_external_steer(core, session, str(source_turn_id), str(steer_text)):
                injected += 1
    session.steered_prompts.clear()
    if not session.queued_turns:
        return injected
    # Each queued prompt follows its own whenBusy, else agent.busy: "steer"
    # ones fold into this turn, "queue" ones wait for their own.
    # A queued command is never folded in: it runs as a turn of its own.
    steered = [
        q for q in session.queued_turns
        if q.command is None and not q.no_tools and (q.when_busy or policy) == "steer"
    ]
    if not steered:
        return injected
    session.queued_turns[:] = [q for q in session.queued_turns if q not in steered]
    for index, queued in enumerate(steered):
        remaining = len(steered) - index - 1
        if queued.precheck is not None:
            # Round 2: the same fail-closed recheck as a queued turn's start.
            why = await _precheck_refusal(queued.precheck)
            if why is not None:
                log.info("dropped steer %s at insertion: %s", queued.turn_id, why)
                await core.hub.emit_event(
                    session.id, events.turn_dequeued(queued.turn_id, "dropped", remaining))
                await core.hub.emit_event(session.id,
                                          events.turn_done(queued.turn_id, "interrupted"))
                continue
        # The running turn now carries this caller's words too (review 7, H-1).
        note_caller(session, session.current_turn or "", queued.who)
        if queued.origin != "schedule":
            session.scheduler_turns.discard(session.current_turn or "")
        note_asker(core, session, queued.who)
        if session.user_turn is not None and not session.is_subagent:
            if queued.origin == "human":
                session.user_turn["steers"].append(queued.text)
        session.history.append(
            ChatMessage(
                role="user",
                content=(
                    content_parts.history_blocks(
                        queued.model_text or queued.text, queued.attachments
                    )
                    if queued.attachments
                    else (queued.model_text or queued.text)
                ),
                source=history_mod.source(queued.origin or "user", "steer"),
            )
        )
        session.history.compact()
        await core.hub.emit_event(
            session.id,
            events.message_user(
                queued.text,
                queued.attachments,
                steered=True,
                refs=queued.refs,
                expansion=queued.expansion,
                origin=session.turn_message_origins.get(queued.turn_id)
                or message_origin(session, queued.origin, queued.surface),
            ),
        )
        await core.hub.emit_event(
            session.id, events.turn_dequeued(queued.turn_id, "steered", remaining)
        )
    return injected + len(steered)


async def _inject_external_steer(
    core: Core, session: Session, source_turn_id: str, text: str, origin: str = "human"
) -> bool:
    """Inject a steer prompt propagated from an ancestor session."""
    if source_turn_id in session.propagated_steers:
        return False
    session.propagated_steers.add(source_turn_id)
    body = f"{STEER_PREFIX}{text}"
    jarvis = origin == "jarvis"
    session.history.append(
        ChatMessage(
            role="user",
            content=f"{STEER_PREFIX}[From Jarvis, the supervising assistant] {text}"
            if jarvis
            else body,
            source=history_mod.source("jarvis" if jarvis else "user", "steer"),
        )
    )
    session.history.compact()
    # session.steer from a surface, or the person's steer relayed down from an
    # ancestor session: the person's words either way — unless Jarvis sent it.
    await core.hub.emit_event(
        session.id,
        events.message_user(body, steered=True, origin=message_origin(session, origin)),
    )
    return True


async def _drain_turns(core: Core, session: Session, first: QueuedTurn) -> None:
    """Run ``first`` and every follow-up received during it, in FIFO order."""
    queued = first
    waited = False
    try:
        while True:
            session.interrupt.clear()
            session.current_turn = queued.turn_id
            note_caller(session, queued.turn_id, queued.who)
            note_asker(core, session, queued.who, starts_turn=True)
            if queued.command is not None:
                # A slash command's turn (1.55.0): the registry runs it, with
                # its turn.started/turn.done, in this same FIFO.
                item = queued.command
                # Gated again as it starts, by the snapshot taken when it was
                # accepted (security review 7, H-1): never by the live connection.
                await core.commands.run(
                    core, session, item.name, item.args, item.conn, queued.turn_id,
                    actor=item.actor, caller=item.caller,
                    **({"who": item.who} if item.who is not None else {}),
                )
                next_turn = await _next_queued(core, session)
                if next_turn is None:
                    break
                queued = next_turn
                waited = True
                continue
            await run_turn(
                core,
                session,
                queued.text,
                turn_id=queued.turn_id,
                unattended=queued.unattended,
                attachments=queued.attachments,
                queued=waited,
                model_text=queued.model_text,
                refs=queued.refs,
                expansion=queued.expansion,
                # Only a system turn names its initiator, so a run_turn stand-in
                # written before 1.8.0 keeps working for ordinary prompts.
                **(
                    {"initiator": queued.initiator, "reason": queued.reason}
                    if queued.initiator != "user"
                    else {}
                ),
                **({"show_prompt": True} if queued.show_prompt else {}),
            )
            session.no_tools_turns.discard(queued.turn_id)
            # The queue is *not* re-flushed here.  ``session.interrupt`` already
            # emptied it synchronously, at the instant Stop was pressed; a
            # prompt that arrived after that is new user intent and must still
            # run, not be swallowed by the interrupt that preceded it.
            if not session.queued_turns and queued.no_tools:
                # A Jarvis status turn never continues a goal (M90 §18.4).
                break
            if not session.queued_turns:
                # An armed goal goes on to its next round (M16 P1.6).
                from snowpea_core.agent import goal_driver

                round_text = await goal_driver.after_turn(core, session)
                if not round_text:
                    break
                # The next round runs for whoever started the one that ended.
                earlier = getattr(session, "turn_callers", {}).get(queued.turn_id)
                queued = QueuedTurn(
                    who=earlier,
                    turn_id=new_turn_id(),
                    text=round_text,
                    unattended=False,
                    attachments=[],
                    initiator="system",
                    reason="goal",
                    origin="system",
                )
                waited = True
                continue
            next_turn = await _next_queued(core, session)
            if next_turn is None:
                break
            queued = next_turn
            waited = True
    finally:
        session.current_turn = None


def _jarvis_turn_hidden(core: Core, session: Session) -> bool:
    """The session's folder is hidden from Jarvis now (P2 review #5): a turn Jarvis
    queued before the person hid the project never starts after.  Fails closed."""
    service = getattr(core, "jarvis", None)
    if service is None:
        return False
    try:
        return bool(service.path_hidden(session.workdir))
    except Exception:  # noqa: BLE001 - fail closed
        return True


async def _precheck_refusal(precheck: Any) -> str | None:
    """A queued turn's or steer's recheck; any failure of the check itself refuses."""
    try:
        why = await precheck()
    except Exception as exc:  # noqa: BLE001 - fail closed
        return f"could not be rechecked ({type(exc).__name__})"
    return str(why) if why else None


def _jarvis_wake_over_budget(core: Core, session: Session, queued: QueuedTurn) -> bool:
    """An automatic Jarvis wake queued before Jarvis's budget ran out (P4 review §8):
    the allowance is checked again when it would start, only for wake turns (the
    person's turns never reach this check).  A check that raises drops the wake
    (round 2: fail closed)."""
    if queued.reason != "jarvis-intake" or queued.initiator != "system":
        return False
    service = getattr(core, "jarvis", None)
    if service is None or getattr(service, "session_id", None) != session.id:
        return False
    try:
        return bool(service.budget_exhausted())
    except Exception:  # noqa: BLE001 - round 2: an automatic wake fails closed
        log.warning("could not check Jarvis's budget for wake %s; dropped", queued.turn_id,
                    exc_info=True)
        return True


async def _next_queued(core: Core, session: Session) -> QueuedTurn | None:
    """Pop the next queued turn (announcing it started), dropping Jarvis's turns
    for a project hidden from Jarvis since they were queued, and Jarvis's
    automatic wakes once its budget is spent."""
    while session.queued_turns:
        queued = session.queued_turns.pop(0)
        if _jarvis_wake_over_budget(core, session, queued):
            log.info("dropped Jarvis's queued wake %s: its budget is spent", queued.turn_id)
            await core.hub.emit_event(
                session.id,
                events.turn_dequeued(queued.turn_id, "dropped", len(session.queued_turns)),
            )
            await core.hub.emit_event(session.id, events.turn_done(queued.turn_id, "interrupted"))
            continue
        if queued.origin == "jarvis" and _jarvis_turn_hidden(core, session):
            log.info("dropped Jarvis's queued turn %s: the project is hidden from Jarvis now",
                     queued.turn_id)
            await core.hub.emit_event(
                session.id,
                events.turn_dequeued(queued.turn_id, "dropped", len(session.queued_turns)),
            )
            continue
        if queued.precheck is not None:
            why = await _precheck_refusal(queued.precheck)
            if why:
                log.info("dropped queued turn %s at its start: %s", queued.turn_id, why)
                session.no_tools_turns.discard(queued.turn_id)
                await core.hub.emit_event(
                    session.id,
                    events.turn_dequeued(queued.turn_id, "dropped", len(session.queued_turns)),
                )
                await core.hub.emit_event(session.id,
                                          events.turn_done(queued.turn_id, "interrupted"))
                continue
        await core.hub.emit_event(
            session.id,
            events.turn_dequeued(queued.turn_id, "started", len(session.queued_turns)),
        )
        return queued
    return None


#: The session FIFO runner, for the command registry (1.55.0).
drain_turns = _drain_turns


#: The vendor tag every adapter puts first: ``qwen (qwen3.8-max): HTTP 401: …``.
_VENDOR_TAG = re.compile(r"^([A-Za-z0-9][\w.-]*)(?: \([^)]*\))?: ")


def _clear_auth_failure(core: Core, session: Session, exc: ProviderError) -> ProviderError:
    """A chat refused with a 401 becomes the one clear line (1.75.0).

    The refusal is remembered as the key's verify state, so the next turn is
    refused before it is sent and Settings shows the key as rejected.  An OAuth
    session's own wording (sign in again) is left alone.
    """
    registry = getattr(core, "providers", None)
    if registry is None or not hasattr(registry, "note_auth_failure"):
        return exc
    if getattr(exc, "details", None) or exc.code != "internal":
        return exc
    text = str(exc)
    from snowpea_core.providers.key_verify import is_auth_failure

    if not is_auth_failure(text):
        return exc
    tagged = _VENDOR_TAG.match(text)
    vendor = tagged.group(1) if tagged else ""
    if not vendor or registry.preset_or_none(vendor) is None:
        vendor = session.provider or registry.default_vendor()
    try:
        state = registry.note_auth_failure(vendor, text)
    except Exception:  # noqa: BLE001 - never hide the original failure
        log.debug("could not record the key refusal", exc_info=True)
        return exc
    if state is None:
        return exc
    return registry.invalid_key_error(vendor, state)


async def run_turn(
    core: Core,
    session: Session,
    text: str,
    *,
    turn_id: str | None = None,
    unattended: bool = False,
    attachments: list[Any] | None = None,
    queued: bool = False,
    model_text: str | None = None,
    refs: list[dict[str, Any]] | None = None,
    expansion: dict[str, Any] | None = None,
    initiator: str = "user",
    reason: str | None = None,
    origin: str | None = None,
    surface: str | None = None,
    show_prompt: bool = False,
) -> str:
    """Run one full turn; returns its turn id once ``turn.done`` was emitted.

    ``origin`` (:data:`ORIGINS`) defaults to what was recorded for ``turn_id``
    — a command's nested run inherits the turn that dispatched it — and then
    to ``human`` (``system`` for a system turn).  A system turn publishes no
    ``message.user`` unless ``show_prompt`` (a Jarvis wake): then its text is
    one, with the recorded non-human origin, so it never counts as the person's.
    """
    turn_id = turn_id or new_turn_id()
    recorded = origin or session.turn_origins.get(turn_id)
    origin = recorded or ("system" if initiator == "system" else "human")
    drop_owned_context(session, origin)
    note_origin(session, turn_id, origin)
    if surface is not None or turn_id not in session.turn_message_origins:
        # A turn start_turn queued keeps what it recorded; a command's nested
        # run of the same turn id inherits it.
        note_message_origin(session, turn_id, origin, surface)
    if recorded == "human":
        # The person's own next turn ends an agent-switch guard (addendum 25);
        # what the agent queued for itself stays guarded, and so does a turn
        # whose origin nobody recorded (a command's nested run).
        session.agent_guard = False
    session.current_turn = turn_id
    session.provider_failure = None
    if getattr(session, "role", None) == "jarvis":
        # M90 review H2: what this turn adds to the history is told apart from before.
        from snowpea_core.jarvis import taint

        taint.begin_turn(session, turn_id)
    hub = core.hub
    from snowpea_core.agent.session_agent import ensure_applied

    ensure_applied(core, session)
    system = initiator == "system"
    goal = getattr(session, "goal", None) if reason == "goal" else None
    await _mark_turn_started(core, session, None if system else text)
    if not session.is_subagent:
        # Once per session, before its first ``turn.started``: what the project
        # brings that is not active until the person trusts it (security review
        # 5, C1).  Sent here — not at session.create — so every client that
        # subscribed after creating the session sees it, and a session the
        # scheduler or Jarvis started gets it too.
        from snowpea_core.server.trust_handlers import session_notice

        await session_notice(core, session.id, session.workdir)
    # The turn is running *now* — after whatever wait it did in the FIFO, and
    # before anything it produces.  Without this a surface has to start its
    # clock on the first delta it happens to overhear (IDE-PROGRESS D1).
    await hub.emit_event(
        session.id,
        events.turn_started(
            turn_id,
            None if system else (text or None),
            queued=queued,
            initiator="system" if system else "user",
            reason=reason,
            goal_round=goal.rounds if goal is not None else None,
            goal_id=goal.id if goal is not None else None,
            no_tools=turn_id in session.no_tools_turns,
        ),
    )
    try:
        reason = await _drive(
            core,
            session,
            text,
            turn_id,
            unattended,
            attachments,
            model_text=model_text,
            refs=refs,
            expansion=expansion,
            system=system,
            show_prompt=show_prompt,
        )
    except asyncio.CancelledError:
        # A shutdown in progress (``Daemon.stop`` -> ``SessionManager.close_all``,
        # CORE-session-race) cancels every in-flight turn task; by the time that
        # happens the session store is about to close (or already has), so the
        # final event write is skipped rather than raced against it. A normal
        # cancellation (e.g. ``session.close`` mid-turn) still emits it.
        if not getattr(core, "stopping", False):
            await finish_turn(core, session, turn_id, "interrupted")
        raise
    except ProviderError as exc:
        from snowpea_core.commands.registry import _redact_command_text

        exc = _clear_auth_failure(core, session, exc)
        # The session's own model failed: the turn stops here, on that model.
        # Nothing re-routes it, and a delegation does not re-issue it.
        session.provider_failure = str(exc) or exc.code
        session.history.append(
            ChatMessage(
                role="assistant",
                content=_redact_command_text(f"Turn failed ({exc.code}): {exc}"),
            )
        )
        details = getattr(exc, "details", None)
        await hub.emit_event(
            session.id,
            events.error(exc.code, str(exc), details if isinstance(details, dict) else None),
        )
        reason = "error"
        await finish_turn(core, session, turn_id, reason)
    except Exception as exc:  # noqa: BLE001 - a bug ends the turn, never the daemon
        from snowpea_core.commands.registry import _redact_command_text

        session.history.append(
            ChatMessage(
                role="assistant",
                content=_redact_command_text(f"Turn failed ({type(exc).__name__}): {exc}"),
            )
        )
        log.exception("turn %s failed", turn_id)
        await hub.emit_event(
            session.id, events.error(errors.INTERNAL, f"{type(exc).__name__}: {exc}")
        )
        reason = "error"
        await finish_turn(core, session, turn_id, reason)
    finally:
        # The queue runner owns the transition between adjacent turns.  A
        # direct ``run_turn`` caller still gets the traditional cleanup.
        if session.turn_task is not asyncio.current_task():
            session.current_turn = None
    return turn_id


#: The acknowledgement is spoken at most this long: it is "yes, I am on it",
#: not a summary, and a paragraph read aloud while the work has already started
#: is worse than silence.
ACK_MAX_CHARS = 240
ACK_MAX_SENTENCES = 2

#: What ``audio.spoken`` calls each kind of utterance.
UTTERANCE_REPLY = "reply"
UTTERANCE_ACK = "ack"

_SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+|(?<=[다요][.!?])\s*")


def opening_ack(text: str) -> str:
    """The first sentence or two of an opening line, trimmed for speaking.

    The model's prose before its first tool call is already an acknowledgement
    — "네, 알겠습니다. 파일을 읽어서 …하겠습니다" — so the useful part is the
    front of it. Anything past two sentences is the plan, which the user will
    see written down anyway.
    """
    body = " ".join((text or "").split())
    if not body:
        return ""
    parts = [part for part in _SENTENCE_END.split(body) if part]
    spoken = " ".join(parts[:ACK_MAX_SENTENCES]) if parts else body
    if len(spoken) > ACK_MAX_CHARS:
        spoken = spoken[:ACK_MAX_CHARS].rstrip() + "…"
    return spoken


async def speak_ack(core: Core, session: Session, text: str) -> None:
    """Say the turn's opening acknowledgement, once, before the work starts.

    A spoken request answered by a silent minute feels dead, and the agent has
    already written what it is about to do. Only the **first** such line of a
    turn is spoken: the ones between later tool calls are thinking aloud, and
    narrating a whole turn is not what anyone asked for.

    Off with ``audio.tts.speakAck``. Never in a delegated or unattended turn,
    which has nobody in the room to hear it.
    """
    if session.is_subagent or getattr(session, "unattended", False):
        return
    if getattr(session, "ack_spoken", False):
        return
    session.ack_spoken = True  # type: ignore[attr-defined]
    from snowpea_core.server.audio_handlers import audio_config

    try:
        if not bool(_tts_setting(core, "speakAck", True)):
            return
        if not audio_config(core).auto_speak:
            return
    except Exception:  # noqa: BLE001 - reading a setting must not fail a turn
        return
    await speak_reply(core, session, opening_ack(text), utterance=UTTERANCE_ACK)


def _reply_language_of(core: Core, session: Session) -> str | None:
    """What language this session is answering in, for the voice and the engine."""
    from snowpea_core.tools.delegate import delegation_language
    from snowpea_core.tools.registry import ToolContext

    try:
        return delegation_language(
            ToolContext(session=session, core=core, backend=None)  # type: ignore[arg-type]
        )
    except Exception:  # noqa: BLE001 - a language guess never fails a turn
        return None


def _tts_setting(core: Core, name: str, default: Any) -> Any:
    """One ``audio.tts.<name>``, read the same lenient way the handlers read it."""
    from snowpea_core.server.audio_handlers import _block, _get

    return _get(_block(_block(core.settings, "audio"), "tts"), name, default)


async def speak_reply(
    core: Core, session: Session, text: str, *, utterance: str = UTTERANCE_REPLY
) -> None:
    """Say the reply out loud when ``audio.tts.autoSpeak`` is on.

    Never raises and never blocks the turn's outcome: a missing backend, a
    broken player or a synthesiser that times out all end as a log line and an
    unspoken reply.  The ``audio.spoken`` event carries the file either way, so
    a surface can play it when the daemon itself has no speakers.
    """
    body = (text or "").strip()
    if not body:
        return
    from snowpea_core.audio.player import AudioError
    from snowpea_core.audio.player import play as play_audio
    from snowpea_core.server.audio_handlers import audio_config, audio_dir_for, speech_caller

    try:
        config = audio_config(core)
        if not config.auto_speak:
            return
        caller = speech_caller(core)
        provider = config.tts(caller)
        if provider is None:
            log.debug("autoSpeak is on but no speech backend is available")
            return
        # The reply's own language picks the voice: one engine can sound like
        # a different person per language, which is the point of the mapping.
        from snowpea_core.audio.tts import speak_language

        language = speak_language(_reply_language_of(core, session), body)
        speech = await provider.synthesize(
            body,
            out_dir=audio_dir_for(core, session.id),
            voice=config.voice_for(language),
            language=language,
        )
        played = False
        try:
            await play_audio(speech.path, preferred=config.player)
            played = True
        except AudioError as exc:
            log.info("autoSpeak could not play locally: %s", exc)
        await core.hub.emit_event(
            session.id,
            events.audio_spoken(
                path=str(speech.path),
                mime=speech.mime,
                provider=speech.provider,
                played=played,
                voice=speech.voice,
                utterance=utterance,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - speaking must never fail a turn
        log.info("autoSpeak failed: %s", exc)


async def _drive(
    core: Core,
    session: Session,
    text: str,
    turn_id: str,
    unattended: bool,
    attachments: list[Any] | None = None,
    *,
    model_text: str | None = None,
    refs: list[dict[str, Any]] | None = None,
    expansion: dict[str, Any] | None = None,
    system: bool = False,
    show_prompt: bool = False,
) -> str:
    """The loop proper; emits ``turn.done`` itself and returns its reason."""
    hub = core.hub
    policy: PermissionPolicy = core.policy
    backend = backend_for(core, session)
    # 1.75.0: a key the vendor refused is not sent again for every turn; the
    # person gets the one line that says what to fix instead of an HTTP 401.
    refuse = getattr(core.providers, "refuse_rejected_key", None)
    if refuse is not None:
        refuse(session.provider or core.providers.default_vendor())
    own = _RoundModel(
        provider=core.providers.get(session.provider, session.model),
        config=agent_config(core, session),
        fixed_tool_list=core.providers.is_local_style(session.provider or ""),
    )
    current = _round_model(core, session, own)
    provider, config = current.provider, current.config
    session.fixed_tool_list = current.fixed_tool_list
    # Before the first tool split: the plan says which tools an agent defers.
    agent_mod.prompt_plan(session, core)

    # Auto-compaction happens here and nowhere else: between turns, before the
    # new user message joins the history, and never inside the tool loop
    # (CORE-context).
    await compaction.maybe_auto_compact(core, session)

    # Whatever ``session.prompt`` validated and stored for this turn; taking it
    # here (rather than passing it down) keeps an interrupted turn from leaking
    # its images into the next one (CORE-multimodal).
    attachments = pending.take(session.id) if attachments is None else attachments
    history_text = model_text if model_text is not None else text
    turn_message: ChatMessage | None = None
    if history_text or attachments:
        blocks = content_parts.history_blocks(history_text, attachments) if attachments else None
        turn_message = ChatMessage(
            role="user",
            content=blocks if blocks is not None else history_text,
            # A core-started turn's ``[system]`` note (goal round, hand-back,
            # session.continue) is the daemon's, not the person's (1.53.0).
            source=history_mod.source("system", "notice") if system else None,
        )
        session.history.append(turn_message)
        session.history.compact()
        # The prompt is published as well as stored: ``session.resume`` replays
        # the event log, so a transcript rebuilt without this shows every answer
        # and none of the questions.  Once per prompt, and never for the
        # continuation nudge the loop appends to itself further down. A
        # system-started turn has no user words to show: ``turn.started``
        # carries its initiator and reason instead.  A Jarvis wake
        # (``show_prompt``) is shown, with its system origin: the human-only
        # bookkeeping (lastUserAt, lastPrompt, takeover) filters on origin.
        if not system or show_prompt:
            await hub.emit_event(
                session.id,
                events.message_user(
                    text,
                    attachments,
                    refs=refs,
                    expansion=expansion,
                    origin=session.turn_message_origins.get(turn_id)
                    or message_origin(session, session.turn_origins.get(turn_id)),
                ),
            )
        if blocks is not None:
            # A blind model gets the vision model's description of each image,
            # stored with the turn before its first request (1.33.0).
            await image_describe.describe_blocks(core, session, blocks)
        if not session.is_subagent:
            # What a host may judge intent by (a payment card only for a
            # request that means to pay): the person's words, never a task an
            # agent wrote.  A turn the person did not start keeps the last
            # thing they did type; ``tool.invoke`` says it is not this turn's.
            origin = session.turn_origins.get(turn_id, "human")
            if origin == "human":
                session.user_turn = {"messageId": turn_id, "text": text, "steers": []}
    if session.is_subagent:
        from snowpea_core.agent.subagent import get_manager

        for _source, lead_text in get_manager(core).take_pending_steers(session.id):
            session.lead_messages.append(lead_text)

    # The browser host's site-memory note (addendum 30), asked for once per
    # turn and alongside the recall, so a host that answers within the
    # recall's time adds no latency; 300 ms at most, and nothing on failure.
    host_task = (
        asyncio.ensure_future(host_context.fetch_note(core, session, turn_id, text))
        if turn_message is not None and not system and text.strip()
        else None
    )
    recall_task = asyncio.ensure_future(context_for_turn(core, session, text))
    try:
        # The host's answer comes first: a skill it already covers is not
        # injected again (coversSkills, 1.37.0).  Recall runs meanwhile.
        host_note = await host_task if host_task is not None else host_context.HostNote()
        if host_task is not None:
            session.host_covered_skills = host_note.covers
        await _auto_inject_skills(core, session, text, skip=session.host_covered_skills)
        # Recall once per turn, on the user's own words (M5 contract §1).
        memory_block = await recall_task
        host_text = host_note.text
    finally:
        for task in (host_task, recall_task):
            if task is not None and not task.done():
                task.cancel()
    # The turn's recall, host note, plan line and context pressure join its
    # own message, stored, so the system prompt and every earlier message stay
    # byte-stable and a server's prefix cache covers the whole conversation.
    host_block = host_context.render(host_text)
    extra = agent_mod.turn_context(session, memory_block, core=core, host_block=host_block)
    if agent_mod.PLAN_AUTO_NOTE in extra:
        session.plan_auto_note_pending = False  # this turn's message carries it
    if extra and turn_message is not None:
        _append_turn_context(turn_message, extra)
        if host_block and host_block in extra:
            await hub.emit_event(session.id, events.context_host(turn_id, len(host_text)))
    denials = 0

    rounds_left = config.max_tool_rounds
    budget_continuations = 0
    session.rounds_used = 0
    session.conclude_turn = False
    session.current_step = 0
    turn_started_at = monotonic()
    wall_minutes, token_limit, no_progress_limit = _guard_limits(core)
    progress = _TurnProgress(no_progress_limit=no_progress_limit)
    # Times a Stop hook kept this turn going (capped per turn).
    stop_continuations = 0
    empty_retries = 0
    # A step this turn put its answer only in its reasoning: the retries ask
    # with thinking off, and the last such reasoning is the fallback answer.
    reasoning_only_seen = False
    answer_plainly = False
    last_reasoning = ""
    # The note appended after a mid-turn compaction, until a step answers.
    after_compaction = ""
    overflow_retried = False
    opaque_retried = False
    image_retried = False
    session.lead_direct_calls = 0
    verify_gate.begin_turn(session, text)
    if not system and not session.is_subagent and text.strip():
        from snowpea_core.agent import todo_hold

        if todo_hold.resume_requested(text):
            await todo_hold.release_hold(core, session)
            session.todos_resume_granted = True
        else:
            session.todos_resume_granted = False
    answer_nudge.begin_turn(core, session, turn_id, unattended=unattended, system=system)
    # One acknowledgement per turn, not per tool round.
    session.ack_spoken = False
    # A host that reconnected (or a core that restarted) may not have sent
    # tool.register yet: give it a moment, or the turn starts without repl.
    await host_tools_mod.wait_for_registration(core, session)
    while True:
        current = _round_model(core, session, own)
        provider, config = current.provider, current.config
        session.fixed_tool_list = current.fixed_tool_list
        # Persist each safe round boundary, including steering and child evidence.
        # No outstanding tool-call/result pair is split by these notices.
        await _flush_notices(session, core)
        _flush_runtime_context(core, session)
        await persist_history(getattr(core, "store", None), session)
        if wall_minutes and monotonic() - turn_started_at >= wall_minutes * 60:
            await _guard_report(
                core,
                session,
                provider,
                config,
                memory_block,
                reason="wall-clock",
                detail=f"elapsed time reached {wall_minutes:g} minutes",
            )
            await finish_turn(core, session, turn_id, "budget")
            return "budget"
        if token_limit and progress.tokens >= token_limit:
            await _guard_report(
                core,
                session,
                provider,
                config,
                memory_block,
                reason="token",
                detail=f"provider-reported usage reached {progress.tokens} tokens",
            )
            await finish_turn(core, session, turn_id, "budget")
            return "budget"
        if rounds_left <= 0:
            if session.is_subagent:
                # Hermes-style grace call: one tools-free model call to summarise what
                # it has and what remains.
                finished: list[bool] = []
                await _budget_report(
                    core,
                    session,
                    provider,
                    config,
                    memory_block,
                    probe_text="",
                    instruction=SUBAGENT_BUDGET_INSTRUCTION,
                    finished_out=finished,
                )
                if session.interrupt.is_set():
                    await finish_turn(core, session, turn_id, "interrupted")
                    return "interrupted"
                if finished:
                    # The last round went into the answer itself (a review or a
                    # check that found what it came for): that is a finished
                    # delegation, not one to re-issue for a whole new budget.
                    log.info("subagent %s used its rounds but reported DONE", session.id)
                    await finish_turn(core, session, turn_id, "complete")
                    return "complete"
                await finish_turn(core, session, turn_id, "budget")
                return "budget"

            # The budget is a checkpoint, not a wall: a long implementing turn
            # legitimately makes hundreds of calls.  Whatever happens next, the
            # turn first writes a report — it used to end on an ``error`` event
            # with no ``message.done`` at all, which left a delegating parent
            # holding an empty summary (CORE-subagent-budget).
            # First a probe with the tools still on the table: a model that is
            # simply done answers without calling anything, and that answer is
            # the turn — no checkpoint (the popup used to appear under a
            # finished reply).  Only a model that still reaches for a tool gets
            # the report-then-ask path.
            probe = await _budget_probe(core, session, provider, config, memory_block)
            if probe is not None:
                progress.add_usage(probe)
            probe_text, verdict = split_budget_status(probe.text) if probe else ("", None)
            # The probe's instruction tells an unfinished model to write its
            # checkpoint *without* a tool call, so "no tool call" alone is not
            # "done": a reply that says the work is unfinished, and waits on
            # nobody, goes the report-and-renew way below (feedback e7d5155b:
            # "The work is not finished. Here is an honest checkpoint." used
            # to end the turn ``complete``).
            if (
                probe is not None
                and not probe.calls
                and not probe.interrupted
                and not _probe_is_checkpoint(probe_text, verdict)
            ):
                assistant_text = probe_text or probe.text
                session.history.append(ChatMessage(role="assistant", content=assistant_text))
                await hub.emit_event(
                    session.id,
                    events.message_done(
                        assistant_text,
                        truncated=probe.truncated,
                        continuations=probe.continuations,
                    ),
                )
                decision = await turn_stopping.CHAIN.run(
                    core,
                    session,
                    turn_stopping.StopContext(
                        assistant_text, stop_continuations=stop_continuations, at_budget=True
                    ),
                )
                if decision is not None:
                    window = _budget_probe_continue_window(core, budget_continuations, session)
                    if window is None:
                        await finish_turn(core, session, turn_id, "budget")
                        return "budget"
                    budget_continuations, rounds_left = window
                    if decision.counts_as_stop_hook:
                        stop_continuations += 1
                    _steer_after_stop(session, decision, core)
                    await hub.emit_event(
                        session.id,
                        events.hook_continue(
                            decision.shown or decision.text,
                            budget_continuations,
                            "budget",
                            _auto_continue_limit(core, session),
                        ),
                    )
                    continue
                await speak_reply(core, session, assistant_text)
                await finish_turn(core, session, turn_id, "complete")
                nudged = await nudge_after_turn(core, session, text)
                extract_after_turn(core, session, turn_id, text, nudged=nudged is not None)
                return "complete"
            await _budget_report(
                core,
                session,
                provider,
                config,
                memory_block,
                probe_text=probe_text,
            )
            if session.interrupt.is_set():
                # Stop pressed while the report was being written: the report
                # was still published, but nobody is waiting for a question.
                await finish_turn(core, session, turn_id, "interrupted")
                return "interrupted"
            # Resume automatically while preserving the conversation. Only
            # after the bounded automatic window does an attended turn ask.
            auto_limit = _auto_continue_limit(core, session)
            automatic = budget_continuations < auto_limit
            asks = not unattended and not session.is_subagent
            if not automatic and (not asks or not await _ask_to_continue(core, session, config)):
                await finish_turn(core, session, turn_id, "budget")
                return "budget"
            budget_continuations += 1
            if automatic:
                await hub.emit_event(
                    session.id,
                    events.hook_continue(
                        BUDGET_CONTINUE_INSTRUCTION.format(n=config.max_tool_rounds),
                        budget_continuations,
                        "budget",
                        auto_limit,
                    ),
                )
            session.history.append(
                ChatMessage(
                    role="user",
                    content=person_intent.with_language(
                        core, session, BUDGET_CONTINUE_INSTRUCTION.format(n=config.max_tool_rounds)
                    ),
                    source=history_mod.source("budget", "notice"),
                )
            )
            rounds_left = config.max_tool_rounds
        rounds_left -= 1
        session.rounds_used += 1
        if session.interrupt.is_set():
            view_image.flush_tool_image_messages(core, session, append=False)
            await finish_turn(core, session, turn_id, "interrupted")
            return "interrupted"

        # Busy follow-ups become new user messages for the next model call.
        await _steer_queued_turns(core, session)
        await persist_history(getattr(core, "store", None), session)
        # A server added to ``.mcp.json`` during the turn is usable next round.
        await mcp_client.resync_if_changed(core, session.workdir)
        # A long turn (many tool rounds) can fill the window before it ends:
        # summarise at a round boundary, where every tool call has its result.
        if session.rounds_used > 1:
            # The first round was checked before the prompt joined history.
            compacted = await compaction.maybe_auto_compact(core, session)
            if compacted is not None and compacted.compacted:
                after_compaction = _compacted_note(session, core)
                session.history.append(
                    ChatMessage(
                        role="user",
                        content=after_compaction,
                        source=history_mod.source("compaction", "notice"),
                    )
                )
        if answer_plainly:
            # The last step answered only in its reasoning: this one is asked
            # with thinking off, or at the lowest effort when it has no switch.
            answer_plainly = False
            if getattr(provider, "supports_thinking_option", False):
                config = replace(config, thinking="off")
            elif getattr(provider, "supports_effort_option", False):
                config = replace(config, effort="low")
        specs = core.tools.specs(session)
        # Pictures that have been seen go to text in the history itself, so
        # this request continues the last one (R3, 1.37.0).
        # A hosted model keeps only the newest ``agent.images.maxKept``, stubbed
        # in batches so the cached prefix breaks rarely.
        kept, batch = compaction.history_image_policy(core, session)
        compaction.persist_image_stubs(session, kept, session.images_seen_len, batch)
        session.images_seen_len = len(session.history)
        oversized = guidelines_too_large(core, session)
        if oversized is not None:
            raise oversized
        messages = _round_messages(build_messages(session, specs, memory_block, core=core), current)
        try:
            attempt = await _model_turn(core, session, provider, messages, specs, config)
        except ProviderError as exc:
            if getattr(exc, "code", None) == errors.IMAGE_REJECTED and not image_retried:
                # A picture the server cannot decode sits in the history: it
                # becomes text there, once, and the request goes again.
                image_retried = True
                if not compaction.stub_unreadable_images(session):
                    raise
                await persist_history(getattr(core, "store", None), session)
                messages = _round_messages(
                    build_messages(session, specs, memory_block, core=core), current
                )
                attempt = await _model_turn(core, session, provider, messages, specs, config)
            elif (
                not context_overflow(exc)
                and not opaque_retried
                and is_opaque_rejection(exc)
                and await _opaque_was_length(core, session, provider, messages, specs, exc)
            ):
                # A bare 400 on a long request: the shrunk copy went through, so
                # it was length. Summarise for real and try the full request again.
                opaque_retried = True
                await hub.emit_event(
                    session.id, events.hook_continue(OVERFLOW_NOTE, 1, "overflow", 1)
                )
                compacted = await compaction.compact_session(
                    core, session, auto=True, reason="overflow"
                )
                if not compacted.compacted:
                    raise
                specs = core.tools.specs(session)
                messages = _round_messages(
                    build_messages(session, specs, memory_block, core=core), current
                )
                attempt = await _model_turn(core, session, provider, messages, specs, config)
            # The server's own count beat our estimate: learn its numbers,
            # summarise and try once more (once per model call, not per turn).
            elif not context_overflow(exc) or overflow_retried:
                raise
            else:
                if implausible_overflow_window(session, exc):
                    attempt = await _retry_bogus_overflow(
                        core, session, provider, messages, specs, config, exc
                    )
                else:
                    overflow_retried = True
                    too_small = _learn_overflow(core, session, exc, messages, specs)
                    if too_small is not None:
                        raise too_small from exc
                    await hub.emit_event(
                        session.id, events.hook_continue(OVERFLOW_NOTE, 1, "overflow", 1)
                    )
                    compacted = await compaction.compact_session(
                        core, session, auto=True, reason="overflow"
                    )
                    if not compacted.compacted:
                        raise
                    specs = core.tools.specs(session)
                    messages = _round_messages(
                        build_messages(session, specs, memory_block, core=core), current
                    )
                    attempt = await _model_turn(core, session, provider, messages, specs, config)
        overflow_retried = False
        opaque_retried = False
        progress.add_usage(attempt)
        calls = _repair_calls(core, session, attempt.calls)

        if attempt.interrupted:
            await finish_turn(core, session, turn_id, "interrupted")
            return "interrupted"

        assistant_text = attempt.text
        if not calls and not assistant_text.strip():
            # Reasoning cut short, an answer written only in the reasoning, or
            # nothing at all: not an answer.  The empty message is not kept;
            # the nudge is appended after what was sent.
            reasoning = attempt.reasoning.strip()
            if reasoning and not attempt.truncated:
                last_reasoning = reasoning
            if reasoning or attempt.reasoning_tokens > 0:
                reasoning_only_seen = True
            limit = REASONING_ONLY_RETRIES if reasoning_only_seen else EMPTY_RETRIES
            if empty_retries < limit:
                empty_retries += 1
                nudge = REASONING_ONLY_NUDGE if reasoning_only_seen else EMPTY_NUDGE
                if after_compaction:
                    nudge = f"{after_compaction}\n{nudge}"
                session.history.append(
                    ChatMessage(
                        role="user",
                        content=nudge,
                        source=history_mod.source("empty-nudge", "notice"),
                    )
                )
                await hub.emit_event(
                    session.id,
                    events.hook_continue(nudge, empty_retries, "other", limit),
                )
                answer_plainly = reasoning_only_seen
                continue
            if len(last_reasoning) >= REASONING_FALLBACK_MIN_CHARS:
                # Still nothing visible, but the reasoning held an answer: show
                # it, marked, rather than end the person's turn with nothing.
                fallback = _reasoning_fallback_text(core, session, last_reasoning)
                session.history.append(ChatMessage(role="assistant", content=fallback))
                await hub.emit_event(
                    session.id, events.message_done(fallback, reasoning_fallback=True)
                )
                await speak_reply(core, session, fallback)
                await finish_turn(core, session, turn_id, "complete")
                return "complete"
            await hub.emit_event(
                session.id, events.error(errors.EMPTY_RESPONSE, EMPTY_RESPONSE_MESSAGE)
            )
            await finish_turn(core, session, turn_id, "empty_response")
            return "empty_response"
        after_compaction = ""
        if not calls:
            session.history.append(ChatMessage(role="assistant", content=assistant_text))
            await hub.emit_event(
                session.id,
                events.message_done(
                    assistant_text,
                    truncated=attempt.truncated,
                    continuations=attempt.continuations,
                ),
            )
            # turn.stopping (M16 P1.5): verify-on-stop, open to-dos, Stop hooks
            # and plugin listeners may keep the turn going, first one wins.
            decision = await turn_stopping.CHAIN.run(
                core,
                session,
                turn_stopping.StopContext(assistant_text, stop_continuations=stop_continuations),
            )
            if decision is not None:
                if decision.counts_as_stop_hook:
                    stop_continuations += 1
                _steer_after_stop(session, decision, core)
                await hub.emit_event(
                    session.id,
                    events.hook_continue(
                        decision.shown or decision.text,
                        decision.count
                        if decision.count is not None
                        else (stop_continuations if decision.counts_as_stop_hook else 0),
                        decision.kind,
                        decision.limit,
                    ),
                )
                continue
            await speak_reply(core, session, assistant_text)
            await finish_turn(core, session, turn_id, "complete")
            nudged = await nudge_after_turn(core, session, text)
            extract_after_turn(core, session, turn_id, text, nudged=nudged is not None)
            return "complete"

        # The opening line is spoken here, before the tools run: a spoken
        # request answered by a silent minute feels dead, and the model has
        # just written what it is about to do (CORE-multimodal).
        await speak_ack(core, session, assistant_text)

        # No ``message.done`` here, tempting as it is.  The prose *is* finished
        # once the model reaches for a tool, but ``message.done`` is also what
        # the chat gateways forward to Telegram and friends, so one per tool
        # round would start sending a model's intermediate muttering to people's
        # phones.  A surface that needs to know the prose has settled can see it
        # for itself: a tool call after a message means that message will not
        # grow again (see ``tool.call`` in the TUI's store).
        # The thinking behind these calls goes back with them, to a vendor that
        # reads it, so the next round picks up where this one's reasoning left
        # off. It stays until a compaction rewrites the conversation: dropped
        # any sooner, the request changed mid-prefix and the cache was lost.
        session.history.append(
            ChatMessage(
                role="assistant",
                content=assistant_text,
                tool_calls=list(calls),
                reasoning=(
                    attempt.reasoning or None
                    # A deep round's thinking is never stored: the session's
                    # own model would be sent it back.
                    if getattr(provider, "replays_reasoning", False) and not current.deep
                    else None
                ),
            )
        )
        segments = plan_tool_batch_segments(
            calls,
            workdir=session.workdir,
            parallel_safe=lambda name: bool(
                getattr(core.tools.get(name, session), "parallel_safe", False)
            ),
        )
        for kind, batch in segments:
            if kind == "parallel" and len(batch) > 1:
                outcomes = await asyncio.gather(
                    *[
                        _run_one_call(core, session, backend, policy, call, turn_id, unattended)
                        for call in batch
                    ]
                )
            else:
                outcomes = [
                    await _run_one_call(core, session, backend, policy, call, turn_id, unattended)
                    for call in batch
                ]
            for outcome in outcomes:
                if outcome == "denied":
                    denials += 1
                    if denials >= MAX_DENIALS_PER_TURN:
                        view_image.flush_tool_image_messages(core, session)
                        await finish_turn(core, session, turn_id, "denied")
                        return "denied"
                    continue
                if outcome is not None:
                    if outcome == "interrupted":
                        view_image.flush_tool_image_messages(core, session, append=False)
                    else:
                        view_image.flush_tool_image_messages(core, session)
                    return outcome
        view_image.flush_tool_image_messages(core, session)
        if session.conclude_turn:
            # A tool said this batch finishes the turn (M16 P1.4).
            session.conclude_turn = False
            await _flush_notices(session, core)
            await finish_turn(core, session, turn_id, "complete")
            return "complete"
        progress.observe_round(session.history.snapshot())
        session.history.compact()
        if progress.stalled():
            await _guard_report(
                core,
                session,
                provider,
                config,
                memory_block,
                reason="stalled",
                detail=f"{progress.stagnant_rounds} consecutive rounds produced no new evidence",
            )
            await finish_turn(core, session, turn_id, "stalled")
            return "stalled"
        # A person's question that has only read for agent.answerNudgeRounds
        # rounds is told once to answer if it can (0.2.91); nothing is stopped.
        answer_note = answer_nudge.take_due(session)
        if answer_note is not None:
            session.history.append(
                ChatMessage(
                    role="user",
                    content=answer_note,
                    source=history_mod.source("answer-nudge", "notice"),
                )
            )
            await hub.emit_event(session.id, events.hook_continue(answer_note, 1, "other", 1))
        # A prompt typed during a long tool call is folded in before the next
        # model round starts.
        await _steer_queued_turns(core, session)


async def _budget_probe(
    core: Core,
    session: Session,
    provider: Any,
    config: AgentConfig,
    memory_block: str,
) -> _Attempt | None:
    """The model's own verdict at the budget: finished (no calls) or not.

    The instruction is local, like the report's; the tools stay available so
    a model that is done can simply answer.  Never raises.
    """
    try:
        specs = core.tools.specs(session)
        messages = [
            *build_messages(session, specs, memory_block, core=core),
            ChatMessage(
                role="user",
                content=person_intent.with_language(core, session, BUDGET_PROBE_INSTRUCTION),
            ),
        ]
        return await _model_turn(core, session, provider, messages, specs, config)
    except Exception:  # noqa: BLE001 - fall through to the tools-free report
        log.exception("the tool-budget probe failed for %s", session.id)
        return None


async def _budget_report(
    core: Core,
    session: Session,
    provider: Any,
    config: AgentConfig,
    memory_block: str,
    *,
    probe_text: str = "",
    instruction: str = BUDGET_INSTRUCTION,
    finished_out: list[bool] | None = None,
) -> str:
    """One last model call, with no tools, so the turn always says something.

    ``finished_out`` is for a delegated child: given the verdict-asking
    instruction, the marker line is stripped from the report and ``True`` is
    appended when the model said the report is the complete answer.

    Running out of rounds used to end the turn on an ``error`` event alone: no
    ``message.done``, so a delegating parent got an empty summary and a person
    watching got a red line instead of an account of the work
    (CORE-subagent-budget).  The instruction is a *local* message, the way the
    output-limit continuation is: only the report itself joins the history, so
    the turn's last user message stays the one the user actually wrote — the
    checkpoint question and the reply language are both read off it.

    Never raises: a provider that fails here still leaves a written report.
    """
    # The probe's prose is the report when it wrote one; a second, tools-free
    # call only when it reached for a tool without saying anything.
    text = probe_text.strip()
    truncated = False
    continuations = 0
    if not text:
        try:
            messages = [
                *build_messages(session, [], memory_block, core=core),
                ChatMessage(
                    role="user", content=person_intent.with_language(core, session, instruction)
                ),
            ]
            attempt = await _model_turn(core, session, provider, messages, [], config)
            text = attempt.text.strip()
            truncated = attempt.truncated
            continuations = attempt.continuations
        except Exception:  # noqa: BLE001 - the report is a courtesy, never a failure
            log.exception("the tool-budget report failed for %s", session.id)
    if finished_out is not None:
        text, verdict = split_budget_status(text)
        if verdict:
            finished_out.append(True)
    if not text:
        text = BUDGET_EMPTY_REPORT.format(n=config.max_tool_rounds)
    session.history.append(ChatMessage(role="assistant", content=text))
    await core.hub.emit_event(
        session.id,
        events.message_done(text, truncated=truncated, continuations=continuations),
    )
    await speak_reply(core, session, text)
    return text


async def _guard_report(
    core: Core,
    session: Session,
    provider: Any,
    config: AgentConfig,
    memory_block: str,
    *,
    reason: str,
    detail: str,
) -> str:
    """Write a partial report before a runaway guard ends the turn."""

    instruction = (
        f"Stop now and write a partial report because this turn hit the {reason} guard: "
        f"{detail}. Summarize what changed, what was verified, and what remains. "
        "Do not call tools."
    )
    text = ""
    truncated = False
    continuations = 0
    try:
        attempt = await _model_turn(
            core,
            session,
            provider,
            [
                *build_messages(session, [], memory_block, core=core),
                ChatMessage(
                    role="user", content=person_intent.with_language(core, session, instruction)
                ),
            ],
            [],
            config,
        )
        text = attempt.text.strip()
        truncated = attempt.truncated
        continuations = attempt.continuations
    except Exception:  # noqa: BLE001 - the guard must still end the turn
        log.exception("the %s guard report failed for %s", reason, session.id)
    if not text:
        text = f"Stopped by the {reason} guard. {detail}"
    session.history.append(ChatMessage(role="assistant", content=text))
    await core.hub.emit_event(
        session.id,
        events.message_done(text, truncated=truncated, continuations=continuations),
    )
    await speak_reply(core, session, text)
    return text


def _compacted_note(session: Session, core: Core | None = None) -> str:
    """The note after a mid-turn compaction, quoting the person's newest words.

    The words are the person's own (this turn's text and steers first); an
    image a tool showed is never quoted as their message.  The note restates
    their language: after it come the English summary and tool output.
    """
    own = person_intent.person_words(session)
    words = own[0] if own else compaction.latest_user_words(session.history.snapshot())
    if not words:
        return person_intent.with_language(core, session, COMPACTED_NOTE)
    if len(words) > COMPACTED_NOTE_WORDS_MAX:
        words = words[: COMPACTED_NOTE_WORDS_MAX - 1] + "…"
    return person_intent.with_language(core, session, COMPACTED_NOTE_WORDS.format(words=words))


def _reasoning_fallback_text(core: Core, session: Session, reasoning: str) -> str:
    """A marked answer built from reasoning that held one; the marker follows the reply language."""
    from snowpea_core.agent.agent import session_reply_language
    from snowpea_core.util.lang import detect_language

    configured = (session_reply_language(core, session) or "auto").strip().lower()
    if configured == "auto":
        # The person's own words, not the English nudges appended after them.
        lang = detect_language(compaction.latest_user_words(session.history.snapshot()))
    else:
        lang = "ko" if configured.startswith(("ko", "kor", "한국")) else "en"
    marker = REASONING_FALLBACK_MARKERS["ko" if lang == "ko" else "en"]
    if len(reasoning) > REASONING_FALLBACK_MAX_CHARS:
        reasoning = "…" + reasoning[-(REASONING_FALLBACK_MAX_CHARS - 1) :].lstrip()
    return f"{marker}\n\n{reasoning}"


#: The continue / stop rows of the tool-round checkpoint, per reply language.
_CONTINUE_ROWS: dict[str, tuple[str, str, str, str]] = {
    "ko": (
        "도구 호출 한도",
        "도구 호출 {n}회에 도달했습니다. 계속할까요?",
        "계속 (추천) — {n}회 더 진행합니다",
        "여기서 멈춤 — 지금까지의 작업만 남깁니다",
    ),
    "en": (
        "Tool-call budget",
        "The turn has made {n} tool calls. Keep going?",
        "Continue (recommended) — another {n} calls",
        "Stop here — keep what is done",
    ),
}


async def _ask_to_continue(core: Core, session: Session, config: AgentConfig) -> bool:
    """Put the round-budget checkpoint to the person; True means go on."""
    from snowpea_core.server.protocol import QuestionItem, QuestionOption
    from snowpea_core.tools.delegate import detected_language

    questions = getattr(core, "questions", None)
    if questions is None:
        return False
    lang = "ko" if detected_language(session) == "ko" else "en"
    header, question, go_on, stop = _CONTINUE_ROWS[lang]
    n = config.max_tool_rounds
    try:
        answers = await questions.ask(
            session,
            [
                QuestionItem(
                    header=header,
                    question=question.format(n=n),
                    options=[
                        QuestionOption(label=go_on.format(n=n)),
                        QuestionOption(label=stop),
                    ],
                    allowOther=False,
                )
            ],
        )
    except Exception:  # noqa: BLE001 - a surface that cannot ask means stop
        return False
    answer = answers[0] if answers else None
    return bool(
        answer
        and not answer.declined
        and not answer.timed_out
        and answer.selected
        and answer.selected[0] == go_on.format(n=n)
    )


#: A skill body longer than this is injected as a pointer to skill_view instead.
AUTO_INJECT_BODY_LIMIT = 8000
#: Skills auto-injected into one turn at most, and their bytes (1.55.0).
AUTO_INJECT_MAX_PER_TURN = 2
AUTO_INJECT_TURN_BYTES = 12_000
#: Bytes of auto-injected skills one session takes in at most (1.55.0).
AUTO_INJECT_SESSION_BYTES = 40_000


async def _auto_inject_skills(
    core: Core, session: Session, text: str, *, skip: frozenset[str] = frozenset()
) -> list[str]:
    """Bring in skills whose ``autoInject`` keywords appear in the user's words.

    Each skill comes in once per session, as a user-role note right after the
    prompt: its body when short, else a pointer to ``skill_view``
    (addendum 2 §P).  A keyword counts as a whole word or phrase, any case, a
    Korean one also with a particle after it (``skills/auto_inject.py``):
    "Google" and "구글에서" match, "글" inside "글로벌" does not.  At most
    :data:`AUTO_INJECT_MAX_PER_TURN` skills and :data:`AUTO_INJECT_TURN_BYTES`
    come in per turn, :data:`AUTO_INJECT_SESSION_BYTES` per session; a skill
    left out by a cap is not marked and may come in on a later turn.  A skill
    in ``skip`` (one the browser host's note covers, 1.37.0) waits too.
    """
    from snowpea_core.skills.auto_inject import first_match

    loader = getattr(core, "skills", None)
    skills = getattr(loader, "skills", None)
    if not text or not isinstance(skills, dict):
        return []
    injected: list[str] = []
    done = session.auto_injected_skills
    enabled = getattr(loader, "enabled", None)
    turn_bytes = 0
    for skill in skills.values():
        doc = skill.doc
        if not doc.auto_inject or doc.name in done or doc.name in skip:
            continue
        if callable(enabled) and not enabled(skill):
            continue
        # Security review 6, M-6: a project's skill comes in only for a session
        # working in that project, and only with the project's ``commands``
        # trust for the file as it was loaded.
        may_inject = getattr(loader, "may_inject", None)
        if getattr(skill, "project", None) is not None and not (
                callable(may_inject) and may_inject(skill, getattr(session, "workdir", None))):
            continue
        hit = first_match(list(doc.auto_inject), text)
        if hit is None:
            continue
        why = f"auto-injected: your message contains “{hit}”"
        if len(doc.body) <= AUTO_INJECT_BODY_LIMIT:
            note = f"[skill {doc.name} applies here ({why}); follow it]\n\n{doc.body}"
        else:
            note = (
                f"[skill {doc.name} applies here ({why}). Read it with "
                f'skill_view("{doc.name}") before you act.]'
            )
        size = len(note.encode("utf-8"))
        spent = getattr(session, "auto_injected_bytes", 0) or 0
        if len(injected) >= AUTO_INJECT_MAX_PER_TURN or turn_bytes + size > AUTO_INJECT_TURN_BYTES:
            log.debug("skill %s matched %r but the per-turn cap is reached", doc.name, hit)
            continue
        if spent + size > AUTO_INJECT_SESSION_BYTES:
            log.debug("skill %s matched %r but the session cap is reached", doc.name, hit)
            continue
        log.debug(
            "auto-injecting skill %s into %s: keyword %r matched, %d bytes (%s)",
            doc.name, getattr(session, "id", "?"), hit, size,
            "body" if len(doc.body) <= AUTO_INJECT_BODY_LIMIT else "pointer",
        )
        done.add(doc.name)
        turn_bytes += size
        session.auto_injected_bytes = spent + size
        session.history.append(
            ChatMessage(
                role="user", content=note, source=history_mod.source("skills", "instructions")
            )
        )
        injected.append(doc.name)
    return injected


def _repair_calls(core: Core, session: Session, calls: list[ToolCall]) -> list[ToolCall]:
    """Resolve aliased or mangled tool names and decode stringly-typed arguments.

    Done before the calls enter history, so the transcript the model reads
    next shows the call that actually ran.
    """
    # Every registered name, not only the active ones: a deferred tool called
    # by an alias (update_memory -> save_memory) is loaded on first use.
    known = list(core.tools.names())
    for call in calls:
        tool = core.tools.get(call.name, session)
        if tool is None:
            resolved = call_fixups.resolve_name(call.name, known)
            if resolved is not None:
                call.name = resolved
                tool = core.tools.get(resolved, session)
        if tool is not None:
            call.arguments = call_fixups.coerce_arguments(call.arguments, tool.input_schema)
    return calls


def _jarvis_refusal(
    core: Core, session: Session, name: str, tag: str, args: dict[str, Any]
) -> str | None:
    """The Jarvis session's (and its sub-agents') server-side tool limits (M19 WP4)."""
    if getattr(core, "jarvis", None) is None:
        return None
    from snowpea_core.jarvis.tools import guard_call

    return guard_call(core, session, name, tag, dict(args or {}))


async def _security_verdict(
    core: Core, session: Session, name: str, args: dict[str, Any], tag: str,
    *, host_tool: bool = False,
) -> Any:
    """The security lists' verdict on one call; a block is announced here.

    ``host_tool``: the call goes to the session's connected host
    (:func:`~snowpea_core.tools.host_tools.runs_on_host`).
    """
    from snowpea_core.security import enforce

    await enforce.refresh_projects(core)
    verdict = enforce.judge_for_core(core, session, name, dict(args or {}), (tag,),
                                     host_tool=host_tool)
    if verdict.blocked and not getattr(verdict, "person_may_allow", False):
        # (0.2.94: a block the person may allow is put to them by the approval
        # queue, which announces it if nobody is there to ask.)
        await enforce.announce(
            hub=core.hub, paths=getattr(core, "paths", None), session_id=session.id, tool=name,
            args=args, verdict=verdict, surface="agent", core=core,
        )
    return verdict


def _asks_unseen(security: Any, session: Session, mode: str | None = None) -> bool:
    """The verdict puts the call to the person in this session's mode (m21)."""
    asks_in = getattr(security, "asks_in", None)
    if callable(asks_in):
        return bool(asks_in(mode or getattr(session, "mode", None)))
    return bool(getattr(security, "opaque", False))


def turn_mode(core: Any, session: Any) -> str:
    """The mode the running turn's calls are judged in: ``session.mode``, except
    in a scheduled run's session (or its subagent) for a turn the scheduler did
    not start (security review of 1.68.0, L3).  The job's mode was a person's
    for the job's own turns; another client's prompt there (a browser may
    continue any session) gets no more than it could set on an ordinary
    session: the project's default unless that caller may raise to the mode."""
    from snowpea_core.scheduler.grants import run_session, scheduler_turn
    from snowpea_core.session import mode_guard

    mode = session.mode
    sessions = getattr(core, "sessions", None)
    lookup = getattr(sessions, "get", None)
    run = run_session(session, lookup if callable(lookup) else None)
    if run is None or scheduler_turn(run) or not mode_guard.raises("plan", mode):
        return mode
    default_mode = getattr(sessions, "default_mode", None)
    default = default_mode(run.workdir) if callable(default_mode) else "accept"
    caller = mode_guard.ModeCaller.from_conn(turn_caller(core, run))
    if mode_guard.refusal(caller, run, default, mode) is None:
        return mode
    return default


def skill_refuses(session: Session, name: str) -> bool:
    """True when the session's narrowed tool list excludes the tool ``name``.

    The list comes from ``delegate_task(tools=...)`` or an agent definition.
    Reading tools and tool_search are always let through
    (:data:`deferred.ALWAYS_ALLOWED`): refusing tool_search left a
    deep-research child spending five rounds failing to load web_search.
    """
    allowed = deferred_tools.narrowed(getattr(session, "allowed_tools", None), session)
    return allowed is not None and name not in allowed


def _narrowed_refusal(core: Core, session: Session, name: str) -> str:
    """The refusal a narrowed agent reads, naming what it can call instead.

    Only tools the session can call now: a definition's list also names host
    tools (``repl``, ``request_code_mode``) that a closed, older or other host
    does not provide, and naming those sent the model to ``unknown tool``.
    """
    allowed = sorted(
        tool
        for tool in deferred_tools.narrowed(getattr(session, "allowed_tools", None), session)
        or ()
        if core.tools.get(tool, session) is not None
    )
    message = f"{name} is not available to this agent; its tools are: {', '.join(allowed)}"
    from snowpea_core.tools import tool_hints

    hint = tool_hints.helper_note(session, name) or tool_hints.unavailable_note(session, name)
    return f"{message}. {hint}" if hint else message


async def _run_one_call(
    core: Core,
    session: Session,
    backend: Any,
    policy: PermissionPolicy,
    call: ToolCall,
    turn_id: str,
    unattended: bool,
) -> str | None:
    """Permission-check and run one tool call.

    Returns ``None`` to continue the turn, or the ``turn.done`` reason when the
    call ended it (a denial).
    """
    hub = core.hub
    from snowpea_core.tools.registry import tools_off

    if tools_off(session):
        # A Jarvis status turn (M90 §18.4): it answers, it never acts.
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
        await _fail_call(
            core, session, call,
            "tools are off for this status question; answer from what you know",
        )
        return None
    tool: Tool | None = core.tools.get(call.name, session)
    if tool is None and call.name.startswith(mcp_client.TOOL_PREFIX):
        # The server may have gained this tool since it was listed: list it
        # again (once a minute at most) before calling the name unknown.
        if await mcp_client.relist_for_tool(call.name):
            tool = core.tools.get(call.name, session)
    if tool is None:
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
        gone = HOST_TOOLS.gone_for(session, call.name)
        if gone is not None:
            # The host serving it closed (a browser crash): say so, rather than
            # "unknown tool", which sends the model hunting for substitutes.
            await _fail_call(core, session, call, gone.message(call.name))
            return None
        from snowpea_core.tools import tool_hints

        helper = tool_hints.helper_note(session, call.name)
        if helper is not None:
            await _fail_call(core, session, call, helper)
            return None
        close = call_fixups.suggestions(call.name, core.tools.names())
        hint = f"; did you mean {', '.join(close)}?" if close else ""
        unavailable = tool_hints.unavailable_note(session, call.name)
        if unavailable:
            hint = f"{hint}. {unavailable}"
        await _fail_call(core, session, call, f"unknown tool: {call.name}{hint}")
        return None
    unparsed = call_fixups.unparsed_message(call.name, call.arguments)
    if unparsed is not None:
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, {}))
        await _fail_call(core, session, call, unparsed)
        return None
    if tool.state != "active":
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
        await _fail_call(core, session, call, f"tool {call.name} is inactive")
        return None
    if skill_refuses(session, call.name):
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
        await _fail_call(core, session, call, _narrowed_refusal(core, session, call.name))
        return None

    # A write that lands on snowpea's own settings is judged as ``config``,
    # not ``write`` (CORE-search-fix): the tag, not the tool, decides.
    tag = effective_permission(tool, call.arguments, session, core)
    answer_nudge.observe_call(session, tool.name, tag, call.arguments, tool=tool)
    # The security lists come before everything else (1.54.0): no mode, rule,
    # cached answer or Jarvis decision runs a blocked command or changes a
    # protected path; a line they cannot see through always asks the person.
    # Whether the host runs it comes from how the call is dispatched (the tool
    # object the registry gave for this session), never from its name or args.
    # A host tool tagged ``exec`` keeps its code read like any other.
    on_host = runs_on_host(session, tool) and tool.permission != "exec"
    security = await _security_verdict(core, session, tool.name, call.arguments, tag,
                                       host_tool=on_host)
    if security.blocked and not getattr(security, "person_may_allow", False):
        # Reading one of snowpea's secrets (the daemon's token, saved logins): the
        # one block no person may allow (owner decision 2026-11-18).
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
        await _fail_call(
            core, session, call,
            f"{security.refusal}. This is the person's standing rule: do not try to reach the "
            "same result another way; tell them what you wanted to do if it matters.",
        )
        return None
    from snowpea_core import guidelines

    refusal = guidelines.refusal(tool, call.arguments, session, core)
    if refusal:
        # M90 §17.4: the person's global guidelines are never written by a
        # file tool — every mode, checks on or off, no rule or answer allows it.
        await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
        await _deny_call(core, session, call, refusal)
        return None
    refusal = _jarvis_refusal(core, session, tool.name, tag, call.arguments)
    if refusal:
        await _deny_call(core, session, call, refusal)
        return None
    refusal = _lead_direct_refusal(core, session, tool.name, tag)
    if refusal:
        await _deny_call(core, session, call, refusal)
        return None
    mode = turn_mode(core, session)
    from snowpea_core.security import enforce

    verdict = policy.decide(mode, tag, tool, call.arguments, session,
                            checks_off=not enforce.enabled(getattr(core, "settings", None)))
    # A command naming the global guidelines asks, checks off as well (§17.4),
    # and only the person answers it: never Jarvis, a grant or a rule.
    on_guidelines = tag == "config" and guidelines.touches(
        tool, tag, call.arguments, session, core)
    if verdict == "allow" and on_guidelines:
        verdict = "ask"
    guarded = _guarded_call(core, session, tool, tag)
    if guarded and verdict != "deny":
        # The rest of a turn the agent was switched in (addendum 25): its
        # context may hold the page text that asked for the switch, so every
        # change is put to the person — no mode, rule or cached answer skips it.
        verdict = "ask"
    # Part of the line cannot be checked against the lists: the person decides,
    # in every mode (the approval queue makes it person-only) — except what only
    # snowpea cannot tell ahead, in auto mode under security.unknownCode "auto"
    # (m21): that is an ordinary auto-mode call, judged by what was seen.
    unchecked = _asks_unseen(security, session, mode) or security.blocked
    # A block the person may allow (0.2.94) is asked in every mode the mode
    # matrix does not refuse: the approval queue makes it person-only, once.
    if unchecked and verdict != "deny":
        verdict = "ask"
    # A person refused a change to this file earlier in the turn: changing it
    # again, by any tool, is theirs to decide — no mode or cached answer skips it.
    refused_path = _touches_refused(core, session, turn_id, tool.name, tag, call.arguments)
    if refused_path and verdict != "deny":
        verdict = "ask"
    if getattr(session, "read_only", False) and (
        tag in READ_ONLY_REFUSED or verdict == "ask" or tool.name in READ_ONLY_REFUSED_TOOLS
    ):
        # A read-only delegation (addendum 23) mutates nothing — not even the
        # plan documents plan mode allows — and never stops to ask a person.
        await _deny_call(core, session, call, read_only_refusal(tool.name, tag))
        return None
    if verdict == "deny":
        message = f"{tool.name} ({tag}) is not allowed in {session.mode} mode"
        if session.mode == "plan" and tool.name in PLAN_WRITE_TOOLS and tag == "write":
            # The model has to know a *different path* would have worked, or
            # it retries the same write and reads the same refusal (M2 §9).
            message = f"{message}; {plan_paths.REFUSAL_NOTE}"
        await hub.emit_event(session.id, events.error(errors.MODE_DENIED, message))
        await _deny_call(core, session, call, message)
        return "denied"
    from snowpea_core.tools.browser_providers import browser_settings_refusal

    settings_refusal = browser_settings_refusal(session, tool.name, call.arguments)
    if settings_refusal:
        await _deny_call(core, session, call, settings_refusal)
        return None
    if getattr(session, "deny_exec", False) and tag == "exec":
        await _deny_call(
            core,
            session,
            call,
            "exec tools are disabled for this session; use read_file, glob, grep, or patch instead",
        )
        return None
    if verdict == "ask":
        from snowpea_core.tools.fs import preview_diff

        reason_code = policy.reason_code(tag)
        decision = await core.approvals.request(
            session,
            tool.name,
            call.arguments,
            diff=await preview_diff(backend, tool.name, dict(call.arguments)),
            reason_code=reason_code,
            paths=_reason_paths(core, session, tag, call.arguments) if reason_code else None,
            risk=policy.risk(tag),
            unattended=unattended,
            cancel_event=session.interrupt,
            note=_source_note(
                tool,
                GUARD_NOTE if guarded
                else REFUSED_AGAIN_NOTE.format(path=refused_path) if refused_path
                else guidelines.ask_note(tool, call.arguments, session, core) if on_guidelines
                else policy.note(tag),
            ),
            cacheable=(
                tag not in UNPROMOTABLE and not guarded and not unchecked and not refused_path
                and not on_guidelines
            ),
            guard=AGENT_SWITCH_GUARD if guarded else None,
            tags=(tag,),
            host_tool=on_host,
            person_only=on_guidelines,
        )
        if session.interrupt.is_set():
            view_image.flush_tool_image_messages(core, session, append=False)
            await finish_turn(core, session, turn_id, "interrupted")
            return "interrupted"
        if not decision.allowed and decision.by == "security":
            # Blocked by the lists inside the queue (they changed meanwhile).
            await _fail_call(core, session, call, decision.reason)
            return None
        if not decision.allowed:
            code = decision.code or errors.APPROVAL_DENIED
            unshown = decision.by in ("origin-unreachable", "origin-no-answer", "origin-timeout")
            await hub.emit_event(
                session.id,
                events.error(code, f"{tool.name} was not approved ({decision.by})"
                             + (f": {decision.reason}" if unshown and decision.reason else "")),
            )
            refusal = f"the user declined {tool.name}"
            if decision.by == "origin-timeout":
                # 0.2.91: the asking client's card timed out; nobody said no.
                refusal = f"{tool.name} was not run; nobody answered the approval"
            elif unshown:
                # 0.2.90: nobody saw the card; this is no person's "no".
                refusal = f"{tool.name} was not run and the user did not decline it"
            if code == errors.APPROVAL_TIMEOUT:
                # Silence is not a no: do not read it as a refusal, and do not
                # find another way to the same end.
                refusal = (
                    f"{tool.name} was not run: the user has not answered the approval "
                    "yet. This is not a refusal. Do not work around it with another "
                    "tool; continue with other work or ask again later"
                )
            if decision.reason:
                # The refusal the human typed is the whole point of "deny with
                # a reason": the model must read it, not guess at it.
                refusal = f"{refusal}: {decision.reason}"
            verify_gate.note_declined(session, tool.name, call.arguments, tag)
            said_no = not unshown and code != errors.APPROVAL_TIMEOUT and (
                decision.by != "origin-timeout"
            )
            if said_no:
                _note_refused_write(core, session, turn_id, tag, call.arguments)
            await _deny_call(core, session, call, refusal, person=said_no)
            return "denied"

    await hub.emit_event(session.id, events.tool_call(call.id, call.name, call.arguments))
    # From here on the card is "running" on every surface: whatever happens —
    # a cancelled task (daemon shutdown, a parallel sibling's interrupt), an
    # exception in a hook or in the cleanup — the call ends with a tool.result.
    settled = [False]
    # m26: a call allowed on a card the person saw (any "ask", person-only or
    # not) edits exactly what the card showed.  A session-cache or script-grant
    # answer showed no card for this call and, like auto mode, keeps fuzzy.
    exact = verdict == "ask" and decision.by not in ("cache", "script-grant")
    try:
        return await _run_started_call(
            core, session, backend, tool, call, tag, turn_id, settled, exact=exact
        )
    except asyncio.CancelledError:
        if not settled[0]:
            await _settle_started_call(core, session, call, "cancelled")
        raise
    except Exception as exc:  # noqa: BLE001 - a bug after tool.call is a failed call
        if settled[0]:
            raise
        log.exception("tool call %s (%s) failed outside the tool", call.id, call.name)
        await _settle_started_call(core, session, call, f"{type(exc).__name__}: {exc}")
        return None


async def _settle_started_call(
    core: Core, session: Session, call: ToolCall, error: str
) -> None:
    """The ``tool.result`` (and history entry) of a started call that did not finish."""
    try:
        await _fail_call(core, session, call, error)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - best effort while unwinding
        log.debug("could not settle tool call %s", call.id, exc_info=True)


async def _run_started_call(
    core: Core,
    session: Session,
    backend: Any,
    tool: Tool,
    call: ToolCall,
    tag: str,
    turn_id: str,
    settled: list[bool],
    *,
    exact: bool = False,
) -> str | None:
    """Run a call whose ``tool.call`` went out; ``settled[0]`` once its result did."""
    hub = core.hub
    # Plugin hooks (M6 contract §1): PreToolUse may refuse the call with exit 2.
    blocked = await plugin_hooks.pre_tool_use(core, session, call.name, dict(call.arguments))
    if blocked is not None:
        await _fail_call(core, session, call, f"{plugin_hooks.BLOCKED_PREFIX}: {blocked}")
        settled[0] = True
        return None
    ctx = ToolContext(
        session=session,
        core=core,
        backend=backend,
        call_id=call.id,
        progress=ProgressEmitter(core, session.id, call.id, call.name),
        exact=exact,
    )
    # A call this session has already paid for does not run again: the guard
    # answers with the stub (or the refusal) the model should read instead
    # (CORE-repeat-guard).  The result still travels the normal path below, so
    # every surface sees a ``tool.result`` either way.
    repeated = repeat_guard.check(core, session, call.name, dict(call.arguments))
    was_interrupted = False
    shell_scan = call.name in {"shell", "execute_code"} or call.name.startswith("process_")
    shell_baseline: dict[str, str] | None = None
    shell_started = time.time()
    try:
        if repeated is not None:
            result = repeated.as_result()
        else:
            if tag in {"write", "config"}:
                # Every file a batched patch touches is checkpointed, not only ``path``.
                for written in call_paths(dict(call.arguments)):
                    try:
                        checkpoint, first = await core.checkpoints.before_write(
                            session, turn_id, written, source="tool"
                        )
                        if first and checkpoint is not None:
                            await hub.emit_event(session.id, events.checkpoint_updated(checkpoint))
                    except Exception:  # noqa: BLE001 - checkpoints are best effort
                        log.warning("could not checkpoint %s", written, exc_info=True)
            if shell_scan:
                try:
                    shell_baseline = await core.checkpoints.begin_shell(session)
                except Exception:  # noqa: BLE001 - shell execution must proceed
                    log.debug("could not begin shell checkpoint scan", exc_info=True)
            tool_task: asyncio.Task[ToolResult] = asyncio.ensure_future(
                tool.run(ctx, dict(call.arguments))
            )
            interrupt_task: asyncio.Task[bool] = asyncio.ensure_future(session.interrupt.wait())
            done, pending = await asyncio.wait(
                {tool_task, interrupt_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if interrupt_task in done and session.interrupt.is_set():
                was_interrupted = True
                if not tool_task.done():
                    tool_task.cancel()
                try:
                    await tool_task
                except asyncio.CancelledError:
                    pass
                result = ToolResult(ok=False, error="interrupted")
            else:
                result = await tool_task
            for pending_task in pending:
                pending_task.cancel()
            for pending_task in pending:
                try:
                    await pending_task
                except asyncio.CancelledError:
                    pass
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken tool is a failed call
        log.exception("tool %s raised", tool.name)
        result = ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
    if call.name == "shell" and repeated is None and not was_interrupted:
        # A heredoc, tee or sed -i is an edit like patch: diagnostics, verify gate.
        result = await shell_writes.annotate(ctx, dict(call.arguments), result, shell_started)
    if getattr(session, "role", None) == "jarvis":
        # M90 §18.11.3: web results, and any fenced digest Jarvis reads back
        # (a report in its folder), taint the rest of this turn.
        from snowpea_core.jarvis import taint

        taint.after_call(session, turn_id, call.name, result)
    if repeated is None:
        try:
            if result.ok and result.path:
                await core.checkpoints.note_after(session, turn_id, result.path)
            # Security review 6, M-8: what this session wrote or changed stays "the
            # agent's own" for the security check — a tool's paths, and what the
            # shell scan found changed — for the whole session and across restarts.
            from snowpea_core.security import enforce as security_enforce

            if tag in {"write", "config", "outside"}:
                security_enforce.note_written(core, session, call_paths(dict(call.arguments)))
            if shell_scan:
                changed = await core.checkpoints.end_shell(session, turn_id, shell_baseline)
                security_enforce.note_written(
                    core, session,
                    [row["path"] for row in (changed or {}).get("files", [])
                     if isinstance(row, dict) and row.get("path")],
                )
        except Exception:  # noqa: BLE001 - checkpoints must never break a tool
            log.warning("could not finish checkpoint observation for %s", call.name, exc_info=True)
    await plugin_hooks.post_tool_use(core, session, call.name, dict(call.arguments))
    # Let listeners decide what reaches the model before applying general result limits.
    result = await result_hooks.POST_EXECUTE.run(ctx, call.name, dict(call.arguments), result)
    result = _spill_long_result(
        core, call.name, result, host=str(getattr(tool, "source", "")).startswith("host:")
    )
    if repeated is None and not was_interrupted:
        result = await repeat_guard.record(core, session, call.name, dict(call.arguments), result)
    # Next to the LSP ``Diagnostics`` block (tools/fs.py ``_with_diagnostics``):
    # a call that touches a directory with its own AGENTS.md gets that file
    # once, and a call that *writes* one drops the cached prompt that no longer
    # matches the tree (CORE-context-files).
    override, ignore_context = agent_mod.context_file_settings(core)
    context_files.note_write(session, call.name, dict(call.arguments))
    if result.ok:
        # A plan written as a file in PLAN mode becomes the current plan when
        # the session leaves the mode without plan_save (CORE-plan-continuity).
        plan_store.note_written(session, call.name, dict(call.arguments))
    if not ignore_context:
        result = context_files.attach_nested(
            session,
            call.name,
            dict(call.arguments),
            result,
            limit=prompt_env.context_file_max_chars(session.context_window, override),
        )

    view_image_route = None
    if result.ok and result.meta and (result.meta.get("image") or result.meta.get("images")):
        if call.name == "view_image" and not result.meta.get("sensitive"):
            view_image_route = image_describe.vision_assist(core, session, prefer_configured=True)
        result = await image_describe.describe_tool_images(
            core, session, result, route=view_image_route
        )
    sensitive = bool(result.meta and result.meta.get("sensitive"))
    raw_content = (result.meta or {}).get("content") if not sensitive else None
    event_content = (
        HOST_TOOLS.keep_content(
            session.id, call.id, raw_content, store=host_tools_mod.content_store(core)
        )
        if isinstance(raw_content, list) and raw_content
        else None
    )
    await hub.emit_event(
        session.id,
        events.tool_result(
            call.id,
            call.name,
            result.ok,
            REDACTED if sensitive else result.output,
            REDACTED if sensitive and result.error else result.error,
            content=event_content,
            meta=host_tools_mod.event_meta(result.meta, tool=call.name),
        ),
    )
    settled[0] = True
    if result.diff:
        await hub.emit_event(
            session.id, events.diff(result.path or "", result.diff, call_id=call.id)
        )
    verify_gate.observe(session, call.name, dict(call.arguments), result)
    model_output = result.output if result.ok else (result.error or "tool failed")
    if not result.ok and call.name == "shell" and result.output and (result.meta or {}).get(
        "outputPath"
    ):
        model_output = f"{model_output}\n{result.output}"
    session.history.append(
        ChatMessage(
            role="tool",
            content=_with_plan_auto_note(session, model_output),
            tool_call_id=call.id,
            name=call.name,
            sensitive=sensitive,
            snapshot_tab=host_tools_mod.snapshot_tab(result.meta),
        )
    )
    # Context a result carries goes out with the session notices, at the round
    # boundary: never between the results of one batch (M16 P1.4).
    added = [note for note in result.contexts if note and note.strip()]
    if added:
        session.pending_notices.extend(added)
        from snowpea_core.session.notices import schedule_persist

        schedule_persist(core, session)
    if result.concludes_turn:
        session.conclude_turn = True
    if (
        view_image_route is None
        and result.ok
        and result.meta
        and (result.meta.get("image") or result.meta.get("images"))
    ):
        session.pending_tool_images.append((call.name, result))
    if was_interrupted or session.interrupt.is_set():
        view_image.flush_tool_image_messages(core, session, append=False)
        await finish_turn(core, session, turn_id, "interrupted")
        return "interrupted"
    return None


def _spill_long_result(
    core: Core, name: str, result: ToolResult, *, host: bool = False
) -> ToolResult:
    """Head/tail trim a scanning tool's output past ``tools.maxResultLines``.

    The full text is written to ``$SNOWPEA_HOME/cache/tool-output`` and the
    result carries a ``read_file`` pointer to it (M15 §A4), so nothing is lost
    and the conversation stops paying for the middle on every later turn.
    """
    if name == "shell" and (result.meta or {}).get("outputPath"):
        return result  # The preview already points directly at the complete log.
    if name.startswith("mcp__") and result.ok and result.output:
        # An MCP server decides how much it returns, and some return 80 KB of
        # JSON: every later request would carry it, and a local model spends
        # minutes in prefill on a few of them.  Cap it once, on arrival.
        limit = output_spill.mcp_result_max_chars(core)
        if len(result.output) > limit:
            result.output = output_spill.spill_chars(
                result.output, max_chars=limit, head_chars=limit * 3 // 4, kind="mcp"
            ).text
        return result
    # A host tool's output is spilled too: a browser REPL can print a page.
    spilled_tool = name in output_spill.SPILLED_TOOLS or host
    if not result.ok or not result.output:
        return result
    if not spilled_tool:
        return _cap_chars(core, name, result)
    if host and host_tools_mod.snapshot_tab(result.meta):
        # A page snapshot is long lines, not many: cap it by size. Every later
        # request carries it unchanged, so this is the only trim it ever gets.
        limit = output_spill.snapshot_max_chars(core)
        if len(result.output) > limit:
            result.output = output_spill.spill_chars(
                result.output, max_chars=limit, head_chars=limit * 3 // 4, kind="snapshot"
            ).text
        return result
    budget = output_spill.max_result_lines(core)
    if result.output.count("\n") < budget:
        return _cap_chars(core, name, result)
    head = max(1, budget * 3 // 4)
    spilled = output_spill.spill(
        result.output, head_lines=head, tail_lines=budget - head, kind=name
    )
    if not spilled.trimmed:
        return result
    result.output = spilled.text
    return result


def _cap_chars(core: Core, name: str, result: ToolResult) -> ToolResult:
    """Any tool's result past ``tools.maxResultChars`` keeps a head and a tail (M16 P1.4).

    The whole text is on disk and the pointer says how to read it back.
    """
    limit = output_spill.max_result_chars(core)
    if len(result.output) <= limit:
        return result
    result.output = output_spill.spill_chars(
        result.output, max_chars=limit, head_chars=limit * 3 // 4, kind=name
    ).text
    return result


#: Tags that count as the lead doing the work itself in delegation mode.
LEAD_DIRECT_TAGS: frozenset[str] = frozenset({"write", "exec"})


def _lead_direct_refusal(core: Core, session: Session, name: str, tag: str) -> str | None:
    """Why the delegation-mode lead may not make this call itself, if it may not.

    The brief says: a trivial edit or one command yourself, everything else to
    a team agent. A model can ignore a brief, so past ``agents.leadDirectCalls``
    write/exec calls in one turn the rest are refused with the way forward.
    """
    if tag not in LEAD_DIRECT_TAGS or session.is_subagent or session.parent_session_id:
        return None
    from snowpea_core.agent.delegation import effective_delegation

    on, _source = effective_delegation(core, session)
    if not on:
        return None
    try:
        limit = max(0, int(core.settings.agents.leadDirectCalls))
    except (AttributeError, TypeError, ValueError):
        limit = 3
    if session.lead_direct_calls < limit:
        session.lead_direct_calls += 1
        return None
    return (
        f"delegation mode is on and you have already made {limit} write/exec calls "
        f"yourself this turn, so {name} was not run. Hand this step to a team agent with "
        "delegate_task (implementation to executor, tests to test-engineer), with a "
        "brief naming the files it owns and the command that proves it is done"
    )


def _reason_paths(core: Core, session: Session, tag: str, args: dict[str, Any]) -> list[str]:
    """The resolved paths an approval with a ``reasonCode`` is about (addendum 29, C4)."""
    from snowpea_core.tools.call_paths import call_paths
    from snowpea_core.tools.config_guard import home_of, outside_paths

    if tag == "outside":
        return outside_paths(args, session, home_of(core))
    workdir = Path(session.workdir) if getattr(session, "workdir", None) else None
    found: list[str] = []
    for raw in call_paths(args):
        try:
            candidate = Path(str(raw)).expanduser()
            if not candidate.is_absolute() and workdir is not None:
                candidate = workdir / candidate
            resolved = str(candidate.resolve())
        except (OSError, RuntimeError, ValueError):
            continue
        if resolved not in found:
            found.append(resolved)
    return found


def _note_refused_write(
    core: Core, session: Session, turn_id: str, tag: str, args: dict[str, Any]
) -> None:
    """Keep the files of a write the person refused, for the rest of this turn.

    A refused command that changes things (``sed -i … a.py``) keeps the
    existing files it names: the same change through ``patch`` is the same
    change.
    """
    if tag in REFUSED_WRITE_TAGS:
        paths = _reason_paths(core, session, "write", args)
    elif tag == "exec" and args.get("command"):
        from snowpea_core.permissions.safe_commands import is_read_only

        command = str(args["command"])
        paths = [] if is_read_only(command) else _command_files(session, command)
    else:
        return
    if not paths:
        return
    held = getattr(session, "refused_write_paths", None)
    if not held or held[0] != turn_id:
        held = (turn_id, set())
        session.refused_write_paths = held
    held[1].update(paths)


def _command_files(session: Session, command: str) -> list[str]:
    """The existing files a shell command names, resolved against the workdir."""
    import shlex

    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    workdir = Path(session.workdir) if getattr(session, "workdir", None) else None
    found: list[str] = []
    for word in words[1:]:
        if not word or word.startswith("-"):
            continue
        try:
            candidate = Path(word).expanduser()
            if not candidate.is_absolute():
                if workdir is None:
                    continue
                candidate = workdir / candidate
            if candidate.is_file():
                resolved = str(candidate.resolve())
                if resolved not in found:
                    found.append(resolved)
        except (OSError, RuntimeError, ValueError):
            continue
    return found


def _touches_refused(
    core: Core, session: Session, turn_id: str, name: str, tag: str, args: dict[str, Any]
) -> str | None:
    """The refused file this call would change again in the same turn, or ``None``.

    A write tool is matched by its resolved paths; a shell or code run that is
    not a plain inspection, by the path appearing in its text.
    """
    held = getattr(session, "refused_write_paths", None)
    if not held or held[0] != turn_id or not held[1]:
        return None
    refused: set[str] = held[1]
    if tag in REFUSED_WRITE_TAGS:
        return next((p for p in _reason_paths(core, session, "write", args) if p in refused),
                    None)
    if tag != "exec":
        return None
    text = str(args.get("command") or args.get("code") or "")
    if not text:
        return None
    if name == "shell":
        from snowpea_core.permissions.safe_commands import is_read_only

        if is_read_only(text):
            return None
    workdir = getattr(session, "workdir", None)
    for path in sorted(refused):
        forms = {path}
        if workdir:
            with contextlib.suppress(ValueError):
                relative = os.path.relpath(path, str(workdir))
                if not relative.startswith(".."):
                    forms.add(relative)
        if any(form in text for form in forms):
            return path
    return None


async def _deny_call(
    core: Core, session: Session, call: ToolCall, reason: str, *, person: bool = False
) -> None:
    """Tell the model a call was refused, so it can adapt inside the same turn.

    A refusal used to end the turn outright, which left the model unable to
    learn anything from it and made plan mode merely restrictive rather than
    usable (CORE-prompts, gap 3).  It now comes back as a tool result, the way
    any other failed call does.

    A person's "no" (``person``) is not a rule to route around: told "choose a
    different action", a model wrote the same change through another tool
    (feedback report).  It is told to ask or stop instead.
    """
    if person:
        message = (
            f"Denied: {reason}. The user said no to this: do not retry the same call, and "
            "do not reach the same result another way (another tool, a shell command, a "
            "script, a copy of the file). If it still matters, ask the user what they want; "
            "otherwise stop and say what was not done."
        )
    else:
        message = f"Denied: {reason}. Choose a different action; do not retry the same call."
    if session.mode == "plan" and not getattr(session, "read_only", False):
        message += (
            ' In plan mode, finish the plan and call set_mode("accept") so the user can'
            " choose to start implementing; never ask them in prose to switch modes."
        )
    await _fail_call(core, session, call, message)


def _with_plan_auto_note(session: Session, content: str) -> str:
    """``content``, plus the plan-then-auto note once if it was set mid-turn.

    "Allow Everything" is usually pressed on an approval inside a turn, after
    that turn's message went out without the note (``agent.PLAN_AUTO_NOTE``).
    The next tool result carries it instead: appended to history, so it is
    sent byte for byte from then on and the cached prefix is untouched.
    """
    # The runtime-context snapshot carries the note now (M16 P1.2): it goes out
    # before the next model call, so the tool result stays what the tool said.
    session.plan_auto_note_pending = False
    return content


def _append_turn_context(message: ChatMessage, extra: str) -> None:
    """Keep ``extra`` with ``message``, after the user's words, apart from them.

    ``content`` stays what the user said; the request joins the two
    (``history.with_turn_context``) into the bytes this turn sends.
    """
    if extra:
        kept = message.turn_context
        message.turn_context = f"{kept}\n\n{extra}" if kept else extra


async def _fail_call(core: Core, session: Session, call: ToolCall, message: str) -> None:
    """Report a call that never ran and feed the reason back to the model."""
    await core.hub.emit_event(
        session.id, events.tool_result(call.id, call.name, False, "", message)
    )
    session.history.append(
        ChatMessage(
            role="tool",
            content=_with_plan_auto_note(session, message),
            tool_call_id=call.id,
            name=call.name,
        )
    )


__all__ = [
    "agent_config",
    "backend_for",
    "new_turn_id",
    "run_turn",
    "speak_reply",
    "start_turn",
    "tool_rounds_for",
]
