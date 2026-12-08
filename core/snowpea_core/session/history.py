"""Conversation history for one session.

Holds :class:`~snowpea_core.providers.base.ChatMessage` objects in order and
mirrors them into the store.  Two kinds of compaction live here:

``compact()``
    the mechanical trim — drop the oldest quarter once one turn runs far past
    ``max_messages``, never splitting a tool call from its result (between
    turns the cap starts a summarising compaction instead).
``replace()``
    what the summarising compactor in :mod:`snowpea_core.session.compaction`
    calls when it has swapped the conversation for a summary (CORE-context).

The size estimate (:func:`estimate_tokens`) is deliberately tokenizer-free by
default: ``tiktoken`` is used when it happens to be installed, otherwise one
token per four characters, which is within a few percent for English and
generous for CJK.  Whatever it says is only used until the provider reports
the real ``input_tokens`` for the turn, which then becomes authoritative.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from snowpea_core.providers.base import REDACTED, ChatMessage, ToolCall

#: Messages past which the next turn starts with a summarising compaction,
#: whatever the token count (Hermes' ``hard_msg_limit`` is 5000).  A safety
#: net behind the token threshold, not a window: 600 here dropped the oldest
#: message on every round of a 144k-token session, so a server's prefix cache
#: never held past the system prompt.
DEFAULT_MAX_MESSAGES = 2000

#: Share of ``max_messages`` past it before :meth:`History.compact` cuts
#: mechanically in the middle of a turn, and the share that cut drops at
#: once: one cold prefill per batch, never one per round.
TRIM_FRACTION = 4

#: Characters per token when no tokenizer is available.
CHARS_PER_TOKEN = 4

#: Rough per-message overhead every wire format adds (role, delimiters).
MESSAGE_OVERHEAD_TOKENS = 4

#: Cached ``tiktoken`` encoder, or ``False`` once we know there is none.
_ENCODER: Any = None


def _encoder() -> Any:
    """The ``tiktoken`` encoder if it is installed, else ``None``.

    Resolved once.  ``tiktoken`` is not a dependency of this project; it is
    honoured when present because a user who has it gets an exact count for
    free.
    """
    global _ENCODER
    if _ENCODER is None:
        try:  # pragma: no cover - depends on the developer's environment
            import tiktoken

            _ENCODER = tiktoken.get_encoding("cl100k_base")
        except Exception:  # noqa: BLE001 - any failure means "no tokenizer"
            _ENCODER = False
    return _ENCODER or None


def estimate_tokens(text: str) -> int:
    """Token count of ``text``: ``tiktoken`` when available, else chars / 4."""
    if not text:
        return 0
    encoder = _encoder()
    if encoder is not None:  # pragma: no cover - environment dependent
        try:
            return len(encoder.encode(text))
        except Exception:  # noqa: BLE001 - a broken encoder falls back
            pass
    return -(-len(text) // CHARS_PER_TOKEN)


def message_text(message: ChatMessage) -> str:
    """Everything in ``message`` that costs tokens, flattened to one string."""
    parts: list[str] = []
    content = message.content
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                parts.append(str(text) if text is not None else json.dumps(block, default=str))
            else:  # pragma: no cover - providers only ever send dicts
                parts.append(str(block))
    if message.name:
        parts.append(message.name)
    for call in message.tool_calls or []:
        parts.append(call.name)
        parts.append(json.dumps(call.arguments, ensure_ascii=False, default=str))
    return "\n".join(part for part in parts if part)


def with_turn_context(message: ChatMessage) -> ChatMessage:
    """``message`` as the request sends it: the user's words, then the turn context.

    The one place the two halves are joined.  A message without a context is
    returned as it is.
    """
    context = message.turn_context
    if not context:
        return message
    content = message.content
    merged: str | list[dict[str, Any]]
    if isinstance(content, list):
        merged = [*content, {"type": "text", "text": context}]
    else:
        merged = f"{content}\n\n{context}" if content else context
    return replace(message, content=merged, turn_context=None)


def estimate_message(message: ChatMessage) -> int:
    """Estimated tokens one message costs, including wire overhead.

    Reasoning kept for the running turn counts: it goes out with the message.
    """
    reasoning = estimate_tokens(message.reasoning) if message.reasoning else 0
    context = estimate_tokens(message.turn_context) if message.turn_context else 0
    return estimate_tokens(message_text(message)) + context + reasoning + MESSAGE_OVERHEAD_TOKENS


def estimate_messages(messages: list[ChatMessage]) -> int:
    """Estimated tokens a whole prompt costs (system prompt included)."""
    return sum(estimate_message(message) for message in messages)


def message_to_json(message: ChatMessage) -> dict[str, Any]:
    """Serialisable form of a chat message (what goes into ``messages``)."""
    data: dict[str, Any] = {
        "content": REDACTED if message.sensitive else message.content,
        "tool_call_id": message.tool_call_id,
        "name": message.name,
        "tool_calls": [
            {"id": call.id, "name": call.name, "arguments": call.arguments}
            for call in (message.tool_calls or [])
        ]
        or None,
    }
    if message.snapshot_tab:
        data["snapshot_tab"] = message.snapshot_tab
    if message.turn_context:
        data["turn_context"] = message.turn_context
    if message.source:
        data["source"] = dict(message.source)
    if message.untrusted:
        data["untrusted"] = str(message.untrusted)
        if message.untrusted_turn:
            data["untrusted_turn"] = str(message.untrusted_turn)
    return data


def split_stored_turn_context(content: Any) -> tuple[Any, str | None]:
    """A user message stored before ``turn_context`` existed, split back in two.

    The recall block used to be appended to the user's words in ``content``.
    Cut where it starts and the two parts rebuild the same bytes on the wire
    (``words + "\n\n" + context``), so an upgrade does not touch a server's
    prefix cache.  Without a recall block (a plan line or host note alone)
    there is nothing to find, and the message stays as it was stored.
    """
    from snowpea_core.memory.retrieval import HEADER

    marker = HEADER[:60]
    if isinstance(content, str):
        cut = content.find("\n\n" + marker)
        if cut >= 0:
            return content[:cut], content[cut + 2 :]
    elif isinstance(content, list) and len(content) > 1:
        last = content[-1]
        if (
            isinstance(last, dict)
            and last.get("type") == "text"
            and set(last) == {"type", "text"}
            and str(last.get("text", "")).startswith(marker)
        ):
            return content[:-1], str(last["text"])
    return content, None


def message_from_json(role: str, data: dict[str, Any]) -> ChatMessage:
    """Inverse of :func:`message_to_json`."""
    raw_calls = data.get("tool_calls") or []
    calls = [
        ToolCall(id=str(c["id"]), name=str(c["name"]), arguments=dict(c.get("arguments") or {}))
        for c in raw_calls
    ]
    content = data.get("content", "")
    stored_context = data.get("turn_context")
    turn_context = stored_context if isinstance(stored_context, str) else None
    if role == "user" and turn_context is None:
        content, turn_context = split_stored_turn_context(content)
    return ChatMessage(
        role=role,  # type: ignore[arg-type]
        content=content,
        tool_call_id=data.get("tool_call_id"),
        name=data.get("name"),
        tool_calls=calls or None,
        snapshot_tab=str(data["snapshot_tab"]) if data.get("snapshot_tab") else None,
        turn_context=turn_context,
        source=_source_from(data.get("source")),
        untrusted=str(data["untrusted"])[:200] if data.get("untrusted") else None,
        untrusted_turn=(str(data["untrusted_turn"])[:80]
                        if data.get("untrusted") and data.get("untrusted_turn") else None),
    )


#: Message forms a ``source`` may name (M16 P1.3).
SOURCE_FORMS = frozenset(
    {"instructions", "snapshot", "notice", "relay", "recall", "steer", "summary"}
)


def source(producer: str, form: str) -> dict[str, str]:
    """A message ``source``; ``form`` must be one of :data:`SOURCE_FORMS`."""
    if form not in SOURCE_FORMS:
        raise ValueError(f"unknown message form: {form}")
    return {"producer": producer, "form": form}


def _source_from(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    producer, form = raw.get("producer"), raw.get("form")
    if isinstance(producer, str) and isinstance(form, str):
        return {"producer": producer, "form": form}
    return None


def is_synthetic(message: ChatMessage) -> bool:
    """True for a message the daemon wrote, not the user (a steer is the user's)."""
    src = message.source
    return bool(src) and src.get("form") != "steer"


@dataclass
class History:
    """Ordered message list with an append hook for persistence."""

    messages: list[ChatMessage] = field(default_factory=list)
    max_messages: int = DEFAULT_MAX_MESSAGES
    compactions: int = 0
    version: int = 0
    rewrite_version: int = 0

    def append(self, message: ChatMessage) -> int:
        """Append ``message`` and return its index."""
        self.messages.append(message)
        self.version += 1
        return len(self.messages) - 1

    def extend(self, messages: list[ChatMessage]) -> None:
        self.messages.extend(messages)
        if messages:
            self.version += 1

    def snapshot(self) -> list[ChatMessage]:
        """Copy of the current messages, safe to hand to a provider."""
        return list(self.messages)

    def forget_reasoning(self) -> None:
        """Drop the thinking kept on the messages: the conversation is rewritten.

        Only a rewrite does it — anything sooner would change a message a
        server has cached.  Reasoning is never persisted.
        """
        for message in self.messages:
            message.reasoning = None

    def estimate_tokens(self) -> int:
        """Estimated tokens the stored messages cost, without the system prompt."""
        return estimate_messages(self.messages)

    def replace(self, messages: list[ChatMessage]) -> None:
        """Swap the whole conversation, counting it as one compaction.

        Used by the summarising compactor, which builds the replacement list
        (summary plus the last few verbatim messages) and hands it over in one
        step so no turn ever sees a half-replaced history (CORE-context).
        """
        self.messages = list(messages)
        self.forget_reasoning()
        self.compactions += 1
        self.version += 1
        self.rewrite_version += 1

    def mark_rewritten(self) -> None:
        """Record an in-place edit to messages that are already in history."""
        self.version += 1
        self.rewrite_version += 1

    @property
    def over_cap(self) -> bool:
        """True past ``max_messages``: the next turn starts by compacting."""
        return len(self.messages) > self.max_messages

    def compact(self) -> bool:
        """Cut the oldest messages when a turn runs far past ``max_messages``.

        The cap itself is handled between turns by the summarising compaction
        (:func:`snowpea_core.session.compaction.should_auto_compact`).  This is
        what a single turn that keeps going gets: past the cap plus a quarter,
        drop the oldest down to the cap less a quarter, never splitting a tool
        call from its result, so the requests in between extend one another.
        """
        batch = max(1, self.max_messages // TRIM_FRACTION)
        if len(self.messages) <= self.max_messages + batch:
            return False
        # The first user message is the session's brief — the paths, the
        # constraints, what "done" means — and stays whatever is dropped
        # after it (Hermes protects the same head). The owner's opening line
        # naming an Android project was gone by the afternoon without this.
        head = next((m for m in self.messages if m.role == "user"), None)
        drop = len(self.messages) - (self.max_messages - batch)
        while drop < len(self.messages) and self.messages[drop].role == "tool":
            drop += 1
        kept = self.messages[drop:]
        if head is not None and head not in kept:
            kept = [head, *kept]
        self.messages = kept
        self.forget_reasoning()
        self.compactions += 1
        self.version += 1
        self.rewrite_version += 1
        return True

    def __len__(self) -> int:
        return len(self.messages)


__all__ = [
    "CHARS_PER_TOKEN",
    "DEFAULT_MAX_MESSAGES",
    "TRIM_FRACTION",
    "MESSAGE_OVERHEAD_TOKENS",
    "History",
    "estimate_message",
    "estimate_messages",
    "estimate_tokens",
    "message_from_json",
    "message_text",
    "message_to_json",
    "split_stored_turn_context",
    "with_turn_context",
]
