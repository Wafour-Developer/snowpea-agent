"""Provider abstraction shared by every LLM vendor adapter (contract §5)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolSpec:
    """Tool description handed to the model."""

    name: str
    description: str
    input_schema: dict[str, Any]
    #: Where the tool came from — ``builtin``, ``mcp:<server>``, ``lsp``.  No
    #: provider sends it; the prompt composer groups the tool list by it
    #: (M15 §E), which is why it lives on the spec rather than being re-derived
    #: from the tool name by every caller.
    source: str = "builtin"
    #: The tool's permission tag, shown once per MCP server heading.
    permission: str = ""
    #: True when this round names the tool but does not send its schema
    #: (CORE-round-cost).  Stamped by ``tools.deferred.split``; no provider
    #: sends it, and it is False whenever the scheme is switched off.
    deferred: bool = False
    #: The registry category (``file``, ``browser``, ``lsp``…).  Only the
    #: deferred-tool grouping reads it; no provider sends it.
    category: str = ""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    #: Adapter-local notes (e.g. markup recovered from assistant text).
    meta: dict[str, Any] | None = None


@dataclass
class ChatMessage:
    role: Role
    content: str | list[dict[str, Any]] = ""
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] | None = None
    name: str | None = None
    #: A host tool result marked ``meta.sensitive`` (1.6.0): the model reads it
    #: during its turn, but it is stored, summarised and remembered as
    #: :data:`REDACTED` only.
    sensitive: bool = False
    #: The tab a host tool result is a snapshot of (``meta.kind: "snapshot"``,
    #: ``meta.tab``; addendum 23).  A newer snapshot of the same tab makes this
    #: one a one-line stub in the outgoing request.
    snapshot_tab: str | None = None
    #: The hidden thinking that produced this assistant message.  Kept until a
    #: compaction rewrites the conversation, never persisted, and sent back
    #: only by an adapter whose vendor reads it
    #: (:attr:`ChatProvider.replays_reasoning`): a model that sees why it made
    #: its last tool call continues that line of thought instead of working it
    #: all out again every round.
    reasoning: str | None = None
    #: On a user message: what the turn added after the user's words (memory
    #: recall, the browser host's note, the plan line, the context notice).
    #: ``content`` stays what the user said, so everything that reads a message
    #: (compaction, the session list, delegation) sees only that.  The request
    #: sends ``content + "\n\n" + turn_context`` (``agent.build_messages``),
    #: byte for byte what the turn first sent, so a server's prefix cache holds.
    turn_context: str | None = None
    #: Who put a message the user did not type into the conversation, and what
    #: kind it is (M16 P1.3): ``{"producer": "runtime-context", "form":
    #: "snapshot"}``.  Forms: ``instructions``, ``snapshot``, ``notice``,
    #: ``relay``, ``recall``, ``steer``, ``summary``.  ``None`` is the user's
    #: own message (or one stored before sources existed).  Never sent on the
    #: wire; stored, and read by compaction and surfaces.
    source: dict[str, str] | None = None
    #: M90 review H2 (Jarvis's session): the message belongs to a turn that read
    #: untrusted content — what it read, as a short label.  Stored with the
    #: message; later turns and compaction see a placeholder, never its text
    #: (``jarvis/taint.py``).  Never sent on the wire.
    untrusted: str | None = None
    #: The turn ``untrusted`` was recorded in (round 2): only that very turn sees
    #: the text.  ``replace()`` in every history rewrite keeps both fields.
    untrusted_turn: str | None = None


#: What a sensitive message's content becomes outside the running turn.
REDACTED = "[redacted]"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    #: Hidden reasoning tokens, when the vendor reports them
    #: (``completion_tokens_details.reasoning_tokens``).  They are part of
    #: :attr:`output_tokens` and therefore of the output budget, which is why
    #: a reasoning model can spend a whole turn and answer nothing.
    reasoning_tokens: int = 0
    #: Prompt tokens the server answered from its prefix/prompt cache, when it
    #: says (``prompt_tokens_details.cached_tokens``, Anthropic
    #: ``cache_read_input_tokens``).  Part of :attr:`input_tokens`.
    cached_input_tokens: int = 0
    #: llama.cpp's own ``timings`` (``prompt_n``, ``prompt_ms``, ``cache_n``,
    #: ``predicted_n``, ``predicted_ms``), when the server sends them: they
    #: split a slow first token into prefill and the wait before it.
    timings: dict[str, float] | None = None


@dataclass
class StreamEvent:
    """One incremental event from a provider stream.

    kind:
      text_delta     -> ``text``
      reasoning_delta-> ``text`` (hidden thinking; never joins the transcript,
                        and returns to a vendor that reads it, on its message)
      tool_call      -> ``tool_call``
      usage          -> ``usage``
      done           -> ``stop_reason`` ("end_turn" | "tool_use" | "max_tokens" | "error")
    """

    kind: Literal["text_delta", "reasoning_delta", "tool_call", "usage", "done"]
    text: str = ""
    tool_call: ToolCall | None = None
    usage: Usage | None = None
    stop_reason: str | None = None
    error: str | None = None


@dataclass
class ProviderInfo:
    vendor: str
    model: str
    auth_methods: list[str] = field(default_factory=lambda: ["api_key"])
    configured: bool = False


@runtime_checkable
class ChatProvider(Protocol):
    vendor: str
    model: str

    #: True for an adapter that can be told not to think (``thinking="off"``).
    #: The agent loop reads it before retrying a turn that spent its whole
    #: budget on hidden reasoning.
    supports_thinking_option: bool

    #: True for an adapter that takes a reasoning-effort tier
    #: (``low|medium|high|max``) and maps it to its vendor's own field.  The
    #: loop reads it with ``getattr``, so an adapter written before the option
    #: existed keeps its old signature (CORE-effort).
    supports_effort_option: bool = False

    #: True for an adapter that sends :attr:`ChatMessage.reasoning` back to its
    #: vendor.  The loop keeps a turn's reasoning only for such an adapter.
    replays_reasoning: bool = False

    def stream(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        max_tokens: int = 4096,
        thinking: str | None = None,
        effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]: ...


class ProviderError(RuntimeError):
    """Raised for configuration or transport failures."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        #: Machine-readable details for the ``error`` event (1.75.0:
        #: ``{reason: "invalid_key", vendor, verify}``); ``None`` for most.
        self.details = details
