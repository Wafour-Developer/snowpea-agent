"""Context accounting and conversation compaction (CORE-context).

Two jobs live here.

**Accounting.**  :func:`measure` estimates what the next prompt costs — system
prompt, history and tool results — and :func:`emit_context` publishes that as
a ``context`` event.  After a provider call the turn hands the vendor-reported
``input_tokens`` to :func:`record_provider_usage`, which is authoritative for
that turn: an estimate is a fallback, never a correction of the real number.

**Compaction.**  :func:`compact_session` asks the session's own provider for a
summary of the conversation, then replaces the history with that summary plus
the last few messages verbatim.  The swap is one call to
:meth:`~snowpea_core.session.history.History.replace`, so no turn ever sees a
half-replaced history.  :func:`maybe_auto_compact` runs the same thing between
turns once the prompt passes ``context.autoCompactPercent`` of the window —
between turns only, because dropping the message a pending tool result refers
to would leave the model answering a call it can no longer see.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from snowpea_core.agent import host_context
from snowpea_core.agent.agent import build_messages
from snowpea_core.prompts.loader import load
from snowpea_core.providers import content
from snowpea_core.providers.base import REDACTED, ChatMessage, ProviderError
from snowpea_core.session import events
from snowpea_core.session.history import estimate_messages, is_synthetic, message_text

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.session.session import Session

log = logging.getLogger("snowpea.context")

#: Messages kept verbatim after the summary when settings say nothing.
DEFAULT_KEEP_LAST = 4

#: Ceiling on the summary itself, in tokens.
SUMMARY_MAX_TOKENS = 2048

#: Marker that opens the summary message, so a resumed session can recognise it.
SUMMARY_HEADING = "Session summary"

SUMMARY_SYSTEM_PROMPT = load("workflows/compaction")

#: The one canonical prune signal.  Emit sites and presence checks share it, so
#: a re-injection can never fire on a marker that actually survived (M15 §B3,
#: ported from hermes ``context_compressor.SKILL_PRUNED_MARKER_PREFIX``).
SKILL_PRUNED_PREFIX = "[SKILL_PRUNED:"

#: A skill body under this many characters is cheap enough to summarise
#: normally; only the big ones are worth replacing with a pointer.
SKILL_VIEW_PRUNE_MIN_CHARS = 5000

#: Turns whose ``skill_view`` results survive a compaction intact when settings
#: say nothing — a skill loaded moments ago is what the model is acting on.
DEFAULT_PROTECT_RECENT_VIEWS = 2


def skill_pruned_marker(name: str) -> str:
    """What replaces a pruned ``skill_view`` body, verbatim everywhere."""
    return (
        f"{SKILL_PRUNED_PREFIX} content lost in compaction; "
        f'reload with skill_view(name="{name}")]'
    )


def _protect_recent_views(core: Core) -> int:
    skills = getattr(core.settings, "skills", None)
    value = getattr(skills, "protectRecentViews", DEFAULT_PROTECT_RECENT_VIEWS)
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return DEFAULT_PROTECT_RECENT_VIEWS


def turn_start_index(messages: list[ChatMessage], turns: int) -> int:
    """Index at which the last ``turns`` turns begin; ``len`` when there are none.

    A turn starts at a user message, so counting user messages back from the
    end is the cheapest honest answer — history carries no turn ids.
    """
    if turns <= 0:
        return len(messages)
    seen = 0
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].role == "user":
            seen += 1
            if seen >= turns:
                return index
    return 0


def _skill_names_by_call(messages: list[ChatMessage]) -> dict[str, str]:
    """``tool_call_id -> skill name`` for every ``skill_view`` call in ``messages``."""
    found: dict[str, str] = {}
    for message in messages:
        for call in message.tool_calls or []:
            if call.name != "skill_view":
                continue
            name = str((call.arguments or {}).get("name") or "").strip()
            if name:
                found[call.id] = name
    return found


def prune_skill_views(
    messages: list[ChatMessage], protect_from: int
) -> tuple[list[ChatMessage], list[str]]:
    """Replace big ``skill_view`` bodies with the prune marker (M15 §B3).

    Returns the rewritten messages and the marker text for each skill pruned,
    in order.  A summariser that paraphrases a marker away has it re-appended
    by the caller: a skill the model believes is loaded but is not is worse
    than a summary with a pointer it did not write.
    """
    names = _skill_names_by_call(messages)
    out = list(messages)
    markers: list[str] = []
    for index, message in enumerate(out):
        if index >= protect_from or message.role != "tool":
            continue
        name = names.get(message.tool_call_id or "")
        if not name or not isinstance(message.content, str):
            continue
        if len(message.content) < SKILL_VIEW_PRUNE_MIN_CHARS:
            continue
        marker = skill_pruned_marker(name)
        out[index] = replace(message, content=marker)
        if marker not in markers:
            markers.append(marker)
    return out, markers


def skills_in_use(messages: list[ChatMessage]) -> list[str]:
    """Skills ``skill_view`` loaded in ``messages``, the one used last at the end.

    A skill the conversation was following when it was cut is what the model
    must be able to find again (R9, 1.37.0), whatever the size of its body.
    """
    order: dict[str, int] = {}
    for index, name in enumerate(_skill_names_by_call(messages).values()):
        order.pop(name, None)
        order[name] = index
    return list(order)


def reinject_skill_pointers(summary: str, names: list[str]) -> str:
    """Append a reload pointer for any skill in use that the summary never names."""
    missing = [name for name in names if name not in summary]
    if not missing:
        return summary
    pointers = [f'- {name}: skill_view(name="{name}")' for name in missing]
    return "\n".join([summary, "", "Skills in use when the conversation was cut:", *pointers])


def reinject_markers(summary: str, markers: list[str]) -> str:
    """Append any prune marker the summariser dropped, so none is lost."""
    missing = [marker for marker in markers if marker not in summary]
    if not missing:
        return summary
    return "\n".join([summary, "", "Skills pruned from this context:", *missing])


@dataclass
class ContextState:
    """What a surface needs to draw ``used / window``."""

    used: int = 0
    window: int | None = None
    estimated: bool = True
    #: Where ``window`` came from (``settings``/``server``/``error``/``catalog``/
    #: ``learned``/``assumed``); None only for a state built by hand.
    source: str | None = None

    @property
    def percent(self) -> float | None:
        if not self.window:
            return None
        return round(self.used * 100.0 / self.window, 1)


# ---------------------------------------------------------------------------
# accounting
# ---------------------------------------------------------------------------


def _keep_last(core: Core) -> int:
    value = getattr(core.settings.context, "keepLastMessages", DEFAULT_KEEP_LAST)
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return DEFAULT_KEEP_LAST


def prompt_messages(core: Core, session: Session) -> list[ChatMessage]:
    """The messages a turn would send right now, system prompt included."""
    try:
        specs = core.tools.specs(session)
    except Exception:  # noqa: BLE001 - accounting must not break on a bad tool
        log.debug("could not list tool specs for context accounting", exc_info=True)
        specs = []
    return build_messages(session, specs, core=core)


def resolved_identity(core: Core, session: Session) -> tuple[str | None, str | None]:
    """``(vendor, model)`` the session would actually use, not what it pinned.

    A session that never chose either still runs against something, and that
    is what the HUD has to name next to the window.
    """
    try:
        vendor = session.provider or core.providers.default_vendor()
    except Exception:  # noqa: BLE001 - naming is cosmetic, never fatal
        return session.provider, session.model
    try:
        model = core.providers.model_for(vendor, session.model) or session.model
    except Exception:  # noqa: BLE001
        model = session.model
    return vendor, model


def window_info_for(core: Core, session: Session):  # type: ignore[no-untyped-def]
    """The session model's window and its source; never unknown (1.42.0)."""
    from snowpea_core.providers import context_windows
    from snowpea_core.providers.registry import WindowInfo

    vendor = session.provider or core.providers.default_vendor()
    try:
        return core.providers.window_info(vendor, session.model)
    except Exception:  # noqa: BLE001 - an unreadable config still gets a window
        log.debug("no context window for %s/%s", vendor, session.model, exc_info=True)
        return WindowInfo(context_windows.ASSUMED_WINDOW, "assumed")


def window_for(core: Core, session: Session) -> int:
    """Context window of the session's model, from cache and the static table."""
    return window_info_for(core, session).window


def window_is_cold(core: Core, session: Session) -> bool:
    """True when a ``local`` server has not been asked about this model yet.

    The static table has an answer for most model families (``qwen`` →
    131k), which used to stop discovery from ever running; a vLLM node
    serving the same family at 256k was reported at half its size for the
    whole session.  Only a cache entry (a real answer, or a remembered
    negative one) counts as knowing.
    """
    from snowpea_core.providers import context_windows
    from snowpea_core.providers import models as model_discovery

    vendor = session.provider or core.providers.default_vendor()
    try:
        if not core.providers.is_local_style(vendor):
            return False
        config = core.providers.vendor_config(vendor)
        if config.get("context_window"):
            return False
        per_model = config.get("context_windows")
        resolved = core.providers.model_for(vendor, session.model)
        if isinstance(per_model, dict):
            override = per_model.get(resolved)
            if isinstance(override, int) and not isinstance(override, bool) and override > 0:
                return False
        base_url = (core.providers.base_url_for(vendor) or "").rstrip("/")
        model = resolved
        if not base_url or model_discovery.is_placeholder(model):
            return False
        hit, _cached = context_windows.cache_get(vendor, base_url, model)
        return not hit
    except Exception:  # noqa: BLE001 - an unknown vendor is simply not local
        return False


async def resolve_window(core: Core, session: Session) -> int | None:
    """Like :func:`window_for`, but lets a ``local`` server be asked once."""
    vendor = session.provider or core.providers.default_vendor()
    try:
        return await core.providers.resolve_context_window(vendor, session.model)
    except Exception:  # noqa: BLE001 - discovery failures degrade to unknown
        log.debug("context window discovery failed for %s", vendor, exc_info=True)
        return None


def measure(core: Core, session: Session) -> ContextState:
    """Estimate the current prompt size against the model's window."""
    used = estimate_messages(prompt_messages(core, session))
    info = window_info_for(core, session)
    return ContextState(used=used, window=info.window, estimated=True, source=info.source)


def record_provider_usage(session: Session, input_tokens: int, sent_estimate: int = 0) -> None:
    """Adopt the vendor's own prompt-token count for this turn.

    The provider knows exactly what it billed; once it has said so, the local
    estimate is not used again until the history changes.
    """
    if input_tokens <= 0:
        return
    session.context_used = int(input_tokens)
    session.context_estimated = False
    history = getattr(session, "history", None)
    session.context_used_len = len(history) if history is not None else -1
    if sent_estimate > 0:
        # Remember how far our guess ran low so what is added before the next
        # report is counted at the same rate.
        session.context_ratio = min(2.0, max(1.0, input_tokens / sent_estimate))


def learn_from_overflow(session: Session, prompt_tokens: int, sent_estimate: int) -> None:
    """The server said how long the refused prompt really was: keep the ratio."""
    if prompt_tokens > 0 and sent_estimate > 0:
        session.context_ratio = min(2.0, max(1.0, prompt_tokens / sent_estimate))


def state_for(core: Core, session: Session) -> ContextState:
    """Current accounting for ``session``, provider-reported where possible."""
    info = window_info_for(core, session)
    window = info.window
    if session.context_used and not session.context_estimated:
        used = session.context_used
        sent = session.context_used_len
        messages = session.history.messages
        if 0 <= sent <= len(messages):
            # Tool results and the reply added since the last report are not
            # in that count; add them at the rate our estimate has run low.
            added = estimate_messages(list(messages[sent:])) if sent < len(messages) else 0
            used += int(added * max(1.0, session.context_ratio))
            return ContextState(used=used, window=window, estimated=False, source=info.source)
        if sent < 0:
            return ContextState(used=used, window=window, estimated=False, source=info.source)
    used = estimate_messages(prompt_messages(core, session))
    return ContextState(used=used, window=window, estimated=True, source=info.source)


async def emit_context(
    core: Core,
    session: Session,
    state: ContextState | None = None,
    *,
    discover: bool = True,
) -> ContextState:
    """Publish one ``context`` event and remember what it said.

    ``discover=False`` keeps the call to a single await (the emit itself) by
    using only the cached and static windows. The turn-ending path passes it:
    that path also runs while a turn is being cancelled, and an extra await
    there could take the cancellation before ``turn.done`` is sent.
    :func:`maybe_auto_compact` has already warmed the cache at the top of the
    turn, so nothing is lost.
    """
    resolved = state or state_for(core, session)
    if discover and (resolved.window is None or window_is_cold(core, session)):
        live = await resolve_window(core, session)
        if live is not None:
            resolved.window = live
            resolved.source = window_info_for(core, session).source
    session.context_used = resolved.used
    session.context_estimated = resolved.estimated
    if not resolved.estimated and getattr(session, "history", None) is not None:
        session.context_used_len = len(session.history)
    session.context_window = resolved.window
    session.context_window_source = resolved.source
    vendor, model = resolved_identity(core, session)
    await core.hub.emit_event(
        session.id,
        events.context(
            resolved.used,
            resolved.window,
            estimated=resolved.estimated,
            model=model,
            provider=vendor,
            window_source=resolved.source,
            auto_compact_at=_auto_compact_at_or_none(core, session, resolved.window),
        ),
    )
    return resolved


def _auto_compact_at_or_none(core: Core, session: Session, window: int | None) -> int | None:
    try:
        return auto_compact_at(core, session, window)
    except Exception:  # noqa: BLE001 - a partial Core in a test: the field is a bonus
        return None


# ---------------------------------------------------------------------------
# compaction
# ---------------------------------------------------------------------------


def split_index(messages: list[ChatMessage], keep_last: int) -> int:
    """Index at which the verbatim tail may start without orphaning a call.

    A tool result whose assistant message has been summarised away confuses
    every vendor, so the boundary is walked forward past any leading ``tool``
    message.  Returns ``len(messages)`` when nothing can be kept.
    """
    if keep_last <= 0:
        return len(messages)
    index = max(0, len(messages) - keep_last)
    while index < len(messages) and messages[index].role == "tool":
        index += 1
    return index


#: Characters of one tool result the summariser reads: what a tool returned
#: matters less to the summary than that it ran and what came of it.
SUMMARY_TOOL_CHARS = 2_000
#: Characters per token assumed when fitting the transcript to the window;
#: low on purpose (code and Korean run denser than English prose).
SUMMARY_CHARS_PER_TOKEN = 2.5
#: Transcript cap when the window is unknown.
SUMMARY_DEFAULT_CHARS = 300_000


def render_conversation(messages: list[ChatMessage], *, budget: int | None = None) -> str:
    """The conversation as plain text for the summariser to read.

    Tool results are clipped, and with ``budget`` (characters) the oldest
    part gives way first, so the summary request itself fits the window it
    is summarising for — a 245k-token history no longer overflows it too.
    """

    lines: list[str] = []
    for message in messages:
        body = REDACTED if message.sensitive else message_text(message).strip()
        if message.role == "user" and not message.sensitive:
            # The summariser reads what the user said, not the host's note.
            body = host_context.user_words(body)
        if not body:
            continue
        label = message.role.upper()
        if message.role == "tool" and message.name:
            label = f"TOOL({message.name})"
        if message.role == "tool" and len(body) > SUMMARY_TOOL_CHARS:
            body = body[:SUMMARY_TOOL_CHARS] + f"\n… [{len(body) - SUMMARY_TOOL_CHARS} chars cut]"
        lines.append(f"{label}: {body}")
    text = "\n\n".join(lines)
    if budget is not None and len(text) > budget:
        # Keep the opening (what was asked) and the latest part (where it got to).
        head = budget // 5
        tail = budget - head
        cut = len(text) - head - tail
        text = f"{text[:head]}\n\n[… {cut} characters of the middle omitted …]\n\n{text[-tail:]}"
    return text


def summary_budget(session: Session) -> int:
    """Characters of transcript the summary request may carry."""
    window = getattr(session, "context_window", None)
    if not window:
        return SUMMARY_DEFAULT_CHARS
    room = int(window) - SUMMARY_MAX_TOKENS - 4_096
    # The provider counted more tokens than we estimated (Korean and code run
    # denser than the 2.5 characters a token assumed here): fit the transcript
    # at the rate this conversation actually costs, or a small window gets a
    # summary request that is itself too long.
    ratio = max(1.0, float(getattr(session, "context_ratio", 1.0) or 1.0))
    floor = 8_000 if ratio > 1.0 else 20_000
    return max(floor, int(room * SUMMARY_CHARS_PER_TOKEN / ratio))


async def summarise(
    core: Core, session: Session, messages: list[ChatMessage], instructions: str | None
) -> str:
    """Ask the session's provider for the summary text.

    A provider failure is not fatal: the caller falls back to a mechanical
    summary rather than leaving the user with an over-full window.
    """
    budget = summary_budget(session)
    for attempt in range(SUMMARY_LENGTH_RETRIES + 1):
        try:
            return await _summarise_once(core, session, messages, instructions, budget)
        except ProviderError as exc:
            # The summary request itself can be the one that is too long (the
            # window was overestimated, or a bare 400 hides the reason): cut
            # the transcript in half and ask again before the mechanical
            # fallback throws the history away.
            if attempt >= SUMMARY_LENGTH_RETRIES or not _looks_like_length(exc):
                raise
            budget = max(4_000, budget // 2)
            log.info("the summary request was too long (%s); retrying with %d chars", exc, budget)
    return ""


#: Times a summary request that was refused for its length is retried, halved.
SUMMARY_LENGTH_RETRIES = 1


def _looks_like_length(exc: BaseException) -> bool:
    """True for a refusal that is, or may be, about the request being too long."""
    from snowpea_core.agent.loop import context_overflow, is_opaque_rejection

    return context_overflow(exc) or is_opaque_rejection(exc)


async def _summarise_once(
    core: Core,
    session: Session,
    messages: list[ChatMessage],
    instructions: str | None,
    budget: int,
) -> str:
    transcript = render_conversation(messages, budget=budget)
    if not transcript:
        return ""
    in_use = skills_in_use(messages)
    if in_use:
        transcript = (
            f"Skills the agent loaded in this conversation, oldest first: {', '.join(in_use)}.\n\n"
            + transcript
        )
    ask = "Summarise the conversation below.\n\n" + transcript
    if instructions:
        ask = (
            f"Summarise the conversation below. Extra instructions: {instructions}"
            f"\n\n{transcript}"
        )
    provider = core.providers.get(session.provider, session.model)
    chunks: list[str] = []
    stream = provider.stream(
        [
            ChatMessage(role="system", content=SUMMARY_SYSTEM_PROMPT),
            ChatMessage(role="user", content=ask),
        ],
        [],
        max_tokens=SUMMARY_MAX_TOKENS,
    )
    async for event in stream:
        if event.kind == "text_delta" and event.text:
            chunks.append(event.text)
    return "".join(chunks).strip()


def fallback_summary(messages: list[ChatMessage]) -> str:
    """What to keep when the provider could not summarise: the bare facts."""
    roles: dict[str, int] = {}
    tools: list[str] = []
    for message in messages:
        roles[message.role] = roles.get(message.role, 0) + 1
        for call in message.tool_calls or []:
            if call.name not in tools:
                tools.append(call.name)
    counted = ", ".join(f"{count} {role}" for role, count in sorted(roles.items()))
    lines = [f"{len(messages)} earlier messages were dropped ({counted})."]
    if tools:
        lines.append("Tools used: " + ", ".join(tools) + ".")
    lines.append("The summary itself could not be generated; ask the user if context is missing.")
    return "\n".join(lines)


#: Heading of the summary's verbatim block (Hermes ports this as "User
#: Messages (verbatim, newest first)"): a model summary paraphrases, and a
#: paraphrase is how an agent came to ask a user the same questions twice.
VERBATIM_HEADING = "## The user's own words (verbatim, newest first)"
VERBATIM_NOTE = "These override any paraphrase of them above."
#: Budget for the whole block and for one entry, in characters.
VERBATIM_BUDGET = 24_000
VERBATIM_ENTRY_MAX = 4_000
_ENTRY = "\n» "
#: Labels of the pictures a tool showed (``view_image``, a browser snapshot),
#: as ``tools/view_image.py`` writes them.  Newer ones carry a ``source`` too;
#: these catch the ones stored before it (feedback e7d5155b: the note after a
#: compaction quoted "(images from view_image: …)" as the person's message).
TOOL_IMAGE_PREFIXES = ("(images from ", "(image from ")
_SYNTHETIC_PREFIXES = (
    "[system]",
    "[from the agent that delegated",
    SUMMARY_HEADING,
    "<system-reminder>",
    *TOOL_IMAGE_PREFIXES,
)
_STEER_PREFIX = "[from the user, mid-task] "


def _verbatim_entries(messages: list[ChatMessage]) -> list[str]:
    """The user's words in ``messages``, oldest first, carried-over ones included."""
    out: list[str] = []
    for message in messages:
        text = message_text(message).strip() if not message.sensitive else ""
        if not text:
            continue
        if is_synthetic(message) and not (
            message.role == "system" and VERBATIM_HEADING in text
        ):
            # Written by the daemon, not typed (M16 P1.3); a summary still
            # carries the verbatim block of the words before it.
            continue
        if message.role == "system" and VERBATIM_HEADING in text:
            block = text.split(VERBATIM_HEADING, 1)[1]
            # Stored newest first; this list is oldest first.
            out.extend(
                reversed(
                    [
                        e.strip()
                        for e in block.split(_ENTRY)[1:]
                        if e.strip() and not e.strip().startswith(TOOL_IMAGE_PREFIXES)
                    ]
                )
            )
        elif message.role == "user":
            if text.startswith(_SYNTHETIC_PREFIXES):
                continue
            # A browser host's note is data it sent, never the user's words.
            text = host_context.user_words(text)
            if text:
                out.append(text.removeprefix(_STEER_PREFIX))
        elif message.role == "tool" and message.name == "ask_user":
            out.append(f"(answers to the agent's questions) {text}")
    return out


def verbatim_section(messages: list[ChatMessage], budget: int = VERBATIM_BUDGET) -> str:
    """The block appended to a summary; empty when the user said nothing."""
    entries: list[str] = []
    used = 0
    seen: set[str] = set()
    for entry in reversed(_verbatim_entries(messages)):
        if entry in seen:
            continue
        seen.add(entry)
        if len(entry) > VERBATIM_ENTRY_MAX:
            entry = entry[: VERBATIM_ENTRY_MAX - 1] + "…"
        # The newest words always stay, clipped to the budget if they must be
        # (a compaction still has to shrink): a summary written mid-turn must
        # not lose the question the person is waiting on.
        if not entries and len(entry) > budget > 1:
            entry = entry[: budget - 1] + "…"
        if entries and used + len(entry) > budget:
            break
        used += len(entry)
        entries.append(entry.replace("\n", "\n  "))
    if not entries:
        return ""
    return f"{VERBATIM_HEADING}\n{VERBATIM_NOTE}" + "".join(_ENTRY + e for e in entries)


def latest_user_words(messages: list[ChatMessage]) -> str:
    """The person's newest words in ``messages`` (a summary's verbatim block counts)."""
    entries = _verbatim_entries(messages)
    return entries[-1] if entries else ""


def summary_message(text: str) -> ChatMessage:
    """Wrap summary text in the system message that replaces the history."""
    return ChatMessage(
        role="system",
        content=f"{SUMMARY_HEADING}\n\n{text}",
        source={"producer": "compaction", "form": "summary"},
    )


async def _attach_host_note(
    core: Core, session: Session, summary: ChatMessage, messages: list[ChatMessage]
) -> None:
    """Ask the browser host again, and keep its answer beside the summary (R1, 1.37.0).

    The summary drops the notes the earlier turns carried, and the host's
    record of having shown them stays.  The answer is kept as the summary's
    ``turn_context``: it rides to the model, the next summary does not read
    it, and a host that declared no compaction capability is not asked.
    """
    last = next(
        (
            words
            for message in reversed(messages)
            if message.role == "user"
            and not message.sensitive
            and not (text := message_text(message).strip()).startswith(_SYNTHETIC_PREFIXES)
            and (words := host_context.user_words(text.removeprefix(_STEER_PREFIX)))
        ),
        "",
    )
    if not last:
        return
    note = await host_context.fetch_note(
        core, session, getattr(session, "current_turn", None) or "", last, reason="compaction"
    )
    if note.text:
        summary.turn_context = host_context.render(note.text)
    if note.text or note.covers:
        session.host_covered_skills = note.covers


@dataclass
class CompactionResult:
    """What one compaction did, in estimated tokens."""

    before: int = 0
    after: int = 0
    summary_chars: int = 0
    kept: int = 0
    compacted: bool = False


async def compact_session(
    core: Core,
    session: Session,
    instructions: str | None = None,
    *,
    auto: bool = False,
    reason: str | None = None,
) -> CompactionResult:
    """Summarise the conversation and replace the history with it.

    Emits ``compaction``, a ``message.done`` carrying the summary as a system
    message, and a fresh ``context``.  A history too short to be worth
    summarising is left alone and reported as ``compacted=False``.
    ``reason`` (1.55.0) is ``overflow`` (the server refused the request for
    its length), ``auto`` or ``manual``; unset, ``auto`` decides.
    """
    reason = reason or ("auto" if auto else "manual")
    keep_last = _keep_last(core)
    if getattr(session, "role", None) == "jarvis":
        # M90 review H2: the running turn's untrusted messages are tagged first, so
        # the summary below is made from placeholders for them, never their text.
        from snowpea_core.jarvis import taint

        taint.seal(session)
    messages = session.history.snapshot()
    before = estimate_messages(messages)
    boundary = split_index(messages, keep_last)
    head, tail = messages[:boundary], messages[boundary:]
    if not head:
        return CompactionResult(before=before, after=before, kept=len(tail))
    if any(getattr(m, "untrusted", None) for m in head):
        from snowpea_core.jarvis import taint

        head = taint.redact_all(head)
    # A skill_view body the model is still acting on stays whole; an older one
    # becomes a pointer, so the model knows to reload rather than believing it
    # still has instructions it cannot see (M15 §B3).
    head, markers = prune_skill_views(head, turn_start_index(messages, _protect_recent_views(core)))

    # Summarising takes a provider round-trip.  ``compaction`` reports the
    # outcome, which is too late to say "Compacting…" — and left an automatic
    # compaction invisible until its divider landed (IDE-PROGRESS D3).
    await core.hub.emit_event(
        session.id, events.compaction_started(before, auto=auto, reason=reason)
    )

    try:
        text = await summarise(core, session, head, instructions)
    except ProviderError as exc:
        if auto:
            log.warning("auto compaction summary failed (%s); leaving history intact", exc)
            return CompactionResult(before=before, after=before, kept=len(tail))
        log.warning("compaction summary failed (%s); using the mechanical fallback", exc)
        text = ""
    except Exception:  # noqa: BLE001 - a broken provider must not lose history
        if auto:
            log.exception("auto compaction summary raised; leaving history intact")
            return CompactionResult(before=before, after=before, kept=len(tail))
        log.exception("compaction summary raised; using the mechanical fallback")
        text = ""
    if not text:
        text = fallback_summary(head)
    text = reinject_markers(text, markers)
    text = reinject_skill_pointers(text, skills_in_use(head))
    if VERBATIM_HEADING in text:  # a model copying the old block would duplicate it
        text = text.split(VERBATIM_HEADING, 1)[0].rstrip()
    # Never more than half of what is being replaced: a compaction must shrink.
    head_chars = sum(len(message_text(m)) for m in head)
    # Words in the kept tail stay there verbatim; listing them again would
    # undo the shrink.  The newest words of the head always make the list.
    verbatim = verbatim_section(head, min(VERBATIM_BUDGET, head_chars // 2))
    if verbatim:
        text = f"{text}\n\n{verbatim}"

    # What requests no longer shrink on the fly is shrunk here, once, in the
    # stored tail: older snapshots of a tab, then tool output past the kept
    # rounds. The prefix is being rewritten anyway.
    on, keep, max_chars = tool_prune_settings(core)
    if on:
        pruned: list[str] = []
        tail = supersede_snapshots(tail, pruned, batch=1)
        tail = prune_old_tool_outputs(tail, keep, max_chars, pruned)
        if pruned:
            from snowpea_core.tools import repeat_guard

            repeat_guard.forget_pruned(session, messages, pruned)
    summary = summary_message(text)
    await _attach_host_note(core, session, summary, messages)
    replacement = [summary, *tail]
    session.history.replace(replacement)
    after = estimate_messages(replacement)
    # The prompt is a different size now, so the provider's old count no longer
    # describes it; go back to estimating until the next call reports again.
    session.context_estimated = True

    result = CompactionResult(
        before=before,
        after=after,
        summary_chars=len(text),
        kept=len(tail),
        compacted=True,
    )
    await core.hub.emit_event(
        session.id,
        events.compaction(before, after, len(text), auto=auto, kept=len(tail), reason=reason),
    )
    await core.hub.emit_event(
        session.id, events.message_done(f"{SUMMARY_HEADING}\n\n{text}", role="system")
    )
    await emit_context(core, session)
    log.info(
        "session %s compacted: ~%d -> ~%d tokens (%s)",
        session.id,
        before,
        after,
        "auto" if auto else "manual",
    )
    return result


def over_compact_threshold(core: Core | None, session: Session, history: list[Any]) -> bool:
    """True when ``history`` alone is past the auto-compact threshold.

    Only then does a request shrink old output on the fly: a long turn cannot
    be compacted until it ends, and it must not overflow the window first.
    """
    window = getattr(session, "context_window", None)
    if not window or core is None:
        return False
    settings: Any = getattr(getattr(core, "settings", None), "context", None)
    try:
        percent = float(getattr(settings, "autoCompactPercent", 85))
    except (TypeError, ValueError):
        percent = 85.0
    if percent <= 0 or percent >= 100:
        percent = 85.0
    return estimate_messages(history) >= window * percent / 100


def should_auto_compact(core: Core, session: Session, state: ContextState) -> bool:
    """True when ``state`` has passed the configured threshold."""
    settings: Any = core.settings.context
    if not getattr(settings, "autoCompact", True):
        return False
    if session.history.over_cap and len(session.history) > _keep_last(core):
        # Many short messages can pass the message cap long before the token
        # threshold; summarise them once rather than cut them a round at a time.
        return True
    if state.window is None or state.used <= 0:
        return False
    if len(session.history) <= _keep_last(core):
        return False
    at = auto_compact_at(core, session, state.window)
    return at is not None and state.used >= at


def auto_compact_at(core: Core, session: Session, window: int | None) -> int | None:
    """The ``used`` token count at which the next turn auto-compacts first (1.55.0).

    ``None`` when auto-compaction is off, the window is unknown or the
    threshold setting is out of range.  :func:`should_auto_compact` compares
    against exactly this number (besides its message-count rules).
    """
    settings: Any = core.settings.context
    if not getattr(settings, "autoCompact", True) or not window:
        return None
    try:
        threshold = float(getattr(settings, "autoCompactPercent", 85))
    except (TypeError, ValueError):
        threshold = 85.0
    if threshold <= 0 or threshold >= 100:
        return None
    # The server refuses a prompt plus the output it is asked to leave room for:
    # (used + reserve) * 100 / window >= threshold.
    reserve = _output_reserve(core, session, window)
    # Rounded before the ceiling so float noise (849.9999999) cannot move it.
    return max(1, math.ceil(round(threshold * window / 100.0 - reserve, 6)))


def _output_reserve(core: Core, session: Session, window: int) -> int:
    """Tokens the next reply may take, capped so a small window still works."""
    try:
        vendor = session.provider or core.providers.default_vendor()
        reserve = int(core.providers.max_tokens_for(vendor, session.model))
    except Exception:  # noqa: BLE001 - accounting must not break the turn
        return 0
    return max(0, min(reserve, window // 4))


async def maybe_auto_compact(core: Core, session: Session) -> CompactionResult | None:
    """Compact before a turn starts when the window is nearly full.

    Called from the top of the agent loop, before the user's new message is
    appended, so the summary never has to describe a message the model has not
    answered yet.
    """
    state = state_for(core, session)
    if state.window is None or window_is_cold(core, session):
        live = await resolve_window(core, session)
        if live is not None:
            state.window = live
    if not should_auto_compact(core, session, state):
        return None
    return await compact_session(core, session, auto=True)


#: Tool rounds whose results reach the provider verbatim when settings say
#: nothing (Hermes' lean tail keeps six).
DEFAULT_KEEP_TOOL_ROUNDS = 6

#: Characters of a kept tool result that survive; past this the middle goes
#: (opencode's ``TOOL_OUTPUT_MAX_CHARS``).
#: Head/tail cap on tool results still inside the kept window.  Off: a result
#: the model is still working from must reach it whole — a read_file cut to
#: 2 000 chars made the model believe the file was truncated and reach for
#: write_file over patch.  Old results are stubbed, not trimmed, and the
#: read tool has its own line and spill limits for the genuinely huge.
DEFAULT_TOOL_OUTPUT_MAX_CHARS = 0

#: Marker left where the middle of a trimmed tool result used to be.
TRIM_MARKER = "\n…[trimmed]…\n"


#: A single tool result may take this fraction of the window (as characters
#: at ~3 per token, so ~40%) in an outgoing request before head/tail trimming.
SINGLE_RESULT_WINDOW_SHARE = 0.4
SINGLE_RESULT_FLOOR_CHARS = 20_000


def cap_single_results(history: list[ChatMessage], window: int | None) -> list[ChatMessage]:
    """Trim any one tool result that alone would take too much of the window.

    Outgoing copy only; the stored transcript keeps the whole result.  With
    no tool-output cap by default, a 200 000-character log read went in whole.
    """
    if not window or window <= 0:
        return history
    limit = max(SINGLE_RESULT_FLOOR_CHARS, int(window * SINGLE_RESULT_WINDOW_SHARE))
    out: list[ChatMessage] | None = None
    for index, message in enumerate(history):
        if message.role != "tool" or not isinstance(message.content, str):
            continue
        if len(message.content) <= limit or message.name in KEPT_RESULT_TOOLS:
            continue
        if out is None:
            out = list(history)
        out[index] = replace(message, content=_trim_tool_output(message.content, limit))
    return out if out is not None else history


def _tool_output_stub(name: str, chars: int) -> str:
    """What an old tool result becomes in the outgoing request."""
    if name == "tool_search":
        # The tools it loaded did not go anywhere; "re-run" sent models
        # searching for them again every few rounds (1.55.0).
        return (
            f"[earlier tool_search output pruned — {chars} chars; the tools it loaded are "
            "still yours: call them by name]"
        )
    return (
        f"[earlier {name or 'tool'} output pruned — {chars} chars; "
        "re-run the tool if you need it again]"
    )


def _trim_tool_output(text: str, max_chars: int) -> str:
    """Head/tail ``text`` to ``max_chars``, marking where the middle went."""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    budget = max(0, max_chars - len(TRIM_MARKER))
    head = budget * 3 // 4
    tail = budget - head
    return text[:head] + TRIM_MARKER + (text[len(text) - tail :] if tail else "")


def _tool_round_starts(messages: list[ChatMessage]) -> list[int]:
    """Index at which each run of consecutive ``tool`` messages begins.

    A round is one assistant turn's worth of results, and the history writes
    them contiguously, so a run *is* a round without needing a round id.
    """
    starts: list[int] = []
    previous = ""
    for index, message in enumerate(messages):
        if message.role == "tool" and previous != "tool":
            starts.append(index)
        previous = message.role
    return starts


#: Many local VLMs (Qwen, etc.) hard-fail above two images per request.
DEFAULT_MAX_REQUEST_IMAGES = 2


def _image_block_marker(block: dict[str, object]) -> str:
    name = block.get("name") or "image"
    return str(block.get("text") or f"[image: {name}]")


def request_image_cap(core: Core | None, session: Session) -> int:
    """Images per request this session's model can take; 0 means no cap.

    The server is local-style and its model can (or may) see images: many such
    VLMs hard-fail above two (:data:`DEFAULT_MAX_REQUEST_IMAGES`).
    """
    if core is None or not session.provider or not core.providers.is_local_style(session.provider):
        return 0
    if core.providers.vision_for(session.provider, session.model) is False:
        return 0
    return DEFAULT_MAX_REQUEST_IMAGES


def image_settings(core: Core | None) -> Any:
    """``agent.images`` (defaults when the settings are not loaded)."""
    from snowpea_core.config.settings import AgentImagesSettings

    agent = getattr(getattr(core, "settings", None), "agent", None)
    images = getattr(agent, "images", None)
    return images if isinstance(images, AgentImagesSettings) else AgentImagesSettings()


def history_image_policy(core: Core | None, session: Session) -> tuple[int, int]:
    """``(max_kept, batch)`` for :func:`persist_image_stubs`; ``(0, 0)`` keeps all.

    A local-style server that may see images keeps its hard two-image cap, one
    image at a time.  A hosted model that can see keeps ``agent.images.maxKept``
    full images, stubbed in batches of ``stubBatch`` so the cached prefix breaks
    once per batch.  A model that cannot see is sent text markers anyway.
    """
    if core is None or not session.provider:
        return 0, 0
    local_cap = request_image_cap(core, session)
    if local_cap:
        return local_cap, 0
    if core.providers.is_local_style(session.provider):
        return 0, 0
    if core.providers.vision_for(session.provider, session.model) is False:
        return 0, 0
    images = image_settings(core)
    return int(images.maxKept), int(images.stubBatch)


def _image_stub(block: dict[str, object], note: str) -> dict[str, object]:
    return {"type": "text", "text": f"{_image_block_marker(block)} ({note})"}


def persist_image_stubs(
    session: Session, max_images: int, seen_len: int, batch: int = 0
) -> bool:
    """Turn the images the next request would drop into text, in the stored history.

    ``prune_request_images`` alone rewrites the older images of every
    request again, so the request after it was never a continuation of the
    last one.  Writing the stub into the history once makes it part of the
    prefix every later request shares (what turn N sent is what N+1 replays).

    Two kinds go: images past the newest ``max_images`` (a server cap), and
    ``ephemeral`` ones (a screenshot taken only to look) in messages the last
    request already carried — ``seen_len`` messages — so the model sees each
    once.  Returns whether anything changed.

    ``batch`` (hosted models, ``agent.images.stubBatch``): the cap is enforced
    only once there are more than ``max_images + batch`` images, and then down
    to ``max_images`` in one rewrite — each rewrite of an old message costs the
    cached prefix after it, so it should not happen on every new screenshot.
    """
    messages = session.history.messages
    positions: list[tuple[int, int]] = []
    for message_index, message in enumerate(messages):
        if message.role != "user" or not content.has_blocks(message.content):
            continue
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            if isinstance(block, dict) and block.get("type") == "image":
                positions.append((message_index, block_index))
    over: set[tuple[int, int]] = set()
    if max_images > 0 and len(positions) > max_images + max(0, batch):
        over = set(positions[: len(positions) - max_images])
    note_over = (
        f"not kept — only the newest {max_images} images are"
        if batch > 0
        else f"not sent — at most {max_images} images per request"
    )
    changed = False
    for message_index in sorted({slot[0] for slot in positions}):
        message = messages[message_index]
        blocks: list[dict[str, object]] = []
        touched = False
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            if not isinstance(block, dict) or block.get("type") != "image":
                blocks.append(block)  # type: ignore[arg-type]
                continue
            if (message_index, block_index) in over:
                blocks.append(_image_stub(block, note_over))
                touched = True
            elif block.get("ephemeral") and message_index < seen_len:
                blocks.append(_image_stub(block, "shown once; not kept"))
                touched = True
            else:
                blocks.append(block)
        if touched:
            messages[message_index] = replace(message, content=blocks)
            changed = True
    if changed:
        session.history.mark_rewritten()
    return changed


def stub_unreadable_images(session: Session) -> int:
    """Replace the images the model server cannot decode with text, in the stored history.

    Called when the server answered a request with "failed to load image":
    a picture that is still in the history would make every later request fail
    the same way.  Every image block is checked (a full decode when Pillow is
    there); when none can be identified as broken, the newest one goes, since
    that is the one most likely to be the new one.  Returns how many were
    replaced.
    """
    from snowpea_core.attachments.model import broken_image_note, validate_image

    messages = session.history.messages
    slots: list[tuple[int, int]] = []
    broken: dict[tuple[int, int], str] = {}
    for message_index, message in enumerate(messages):
        if message.role != "user" or not content.has_blocks(message.content):
            continue
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            if not isinstance(block, dict) or block.get("type") != "image":
                continue
            slots.append((message_index, block_index))
            raw = content._read_block(block)
            if raw is None:
                broken[(message_index, block_index)] = "no longer on disk"
                continue
            problem = validate_image(raw, str(block.get("mime") or ""), decode=True)
            if problem:
                broken[(message_index, block_index)] = problem
    if not broken and slots:
        broken[slots[-1]] = "the model server could not read it"
    changed = 0
    for message_index in sorted({slot[0] for slot in broken}):
        message = messages[message_index]
        blocks: list[dict[str, object]] = []
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            reason = broken.get((message_index, block_index))
            if reason is None:
                blocks.append(block)  # type: ignore[arg-type]
                continue
            size = int(block.get("size") or 0)  # type: ignore[union-attr]
            name = str(block.get("name") or "image")  # type: ignore[union-attr]
            blocks.append({"type": "text", "text": broken_image_note(name, size, reason)})
            changed += 1
        messages[message_index] = replace(message, content=blocks)
    if changed:
        session.history.mark_rewritten()
    return changed


def prune_request_images(
    history: list[ChatMessage],
    max_images: int = DEFAULT_MAX_REQUEST_IMAGES,
) -> list[ChatMessage]:
    """Keep only the newest image blocks in an outgoing provider request.

    Older images become their text marker so the model still knows they were
    shown, without sending bytes the server would reject.  The stored transcript
    is never mutated.
    """
    if max_images <= 0 or not history:
        return history
    positions: list[tuple[int, int]] = []
    for message_index, message in enumerate(history):
        if message.role != "user" or not content.has_blocks(message.content):
            continue
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            if isinstance(block, dict) and block.get("type") == "image":
                positions.append((message_index, block_index))
    if len(positions) <= max_images:
        return history
    drop = set(positions[: len(positions) - max_images])
    out = list(history)
    for message_index, message in enumerate(out):
        if message_index not in {slot[0] for slot in drop}:
            continue
        if not content.has_blocks(message.content):
            continue
        blocks: list[dict[str, object]] = []
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            if not isinstance(block, dict):
                blocks.append(block)
                continue
            if (message_index, block_index) in drop:
                marker = _image_block_marker(block)
                blocks.append(
                    {
                        "type": "text",
                        "text": f"{marker} (not sent — at most {max_images} images per request)",
                    }
                )
            else:
                blocks.append(block)
        out[message_index] = replace(message, content=blocks)
    return out


#: What stands in for a tool result the history never got.
MISSING_RESULT = "(no result was recorded for this call; it did not finish)"


def pair_tool_results(history: list[ChatMessage]) -> list[ChatMessage]:
    """Every tool call answered, every tool result asked for — for the request only.

    OpenAI-style APIs refuse a request whose assistant tool calls are not all
    followed by their results ("Missing tool response for tool_call_id"), or
    whose tool result answers no call. A broken pairing is a bug elsewhere,
    but it must not wedge the thread: a missing result gets a stub right after
    the call's other results, and an orphan result is left out. The stored
    transcript is untouched.
    """
    out: list[ChatMessage] = []
    open_ids: list[str] = []
    answered: set[str] = set()

    def close_open() -> None:
        for call_id in open_ids:
            if call_id not in answered:
                out.append(
                    ChatMessage(role="tool", content=MISSING_RESULT, tool_call_id=call_id)
                )
        open_ids.clear()
        answered.clear()

    for message in history:
        if message.role == "tool":
            call_id = message.tool_call_id or ""
            if call_id in open_ids and call_id not in answered:
                answered.add(call_id)
                out.append(message)
            continue  # an orphan or a duplicate result
        close_open()
        out.append(message)
        if message.role == "assistant" and message.tool_calls:
            open_ids.extend(call.id for call in message.tool_calls if call.id)
    close_open()
    return out


#: Results never stubbed, however old: a subagent's report is the only copy of
#: work another session did, already capped in size (``delegate.render_report``),
#: and "re-run the tool if you need it again" made a parent redo both of its
#: children's page reads itself.  ``ask_user`` holds the user's own answers,
#: which no tool can produce again: stubbing them left an agent unable to say
#: what the user had chosen, and it asked the same questions twice.
KEPT_RESULT_TOOLS: frozenset[str] = frozenset({"delegate_task", "subagent_wait", "ask_user"})

#: Name on flushed ``session.notice`` / child-evidence bundles.  They are user
#: messages on purpose, but old ones should shrink with old tool output.
NOTICE_MESSAGE_NAME = "session_notice"


def prune_old_tool_outputs(
    history: list[ChatMessage],
    keep_rounds: int = DEFAULT_KEEP_TOOL_ROUNDS,
    max_chars: int = DEFAULT_TOOL_OUTPUT_MAX_CHARS,
    pruned: list[str] | None = None,
) -> list[ChatMessage]:
    """Shrink old tool results for the *outgoing request only* (CORE-repeat-guard).

    Results older than the kept window (``keep_rounds`` to twice that, moved
    ``keep_rounds`` rounds at a time so the request prefix stays stable in
    between) become a one-line stub naming the tool and what it cost;
    results inside the kept window that run past ``max_chars`` keep a head
    and a tail.  ``skill_view`` bodies are
    left alone: :func:`prune_skill_views` already has a marker for them and a
    second one would tell the model to reload something it cannot.

    The argument list is never mutated and the stored transcript never sees
    any of this — the caller hands the result straight to the provider.
    """
    if not history:
        return history
    starts = _tool_round_starts(history)
    if keep_rounds <= 0:
        cutoff: int | None = len(history)
    elif len(starts) >= 2 * keep_rounds:
        # The boundary moves ``keep_rounds`` rounds at a time, not one: moved
        # every round, it changed an earlier message in every request and a
        # server's prefix cache never got past it.  Between steps the request
        # only grows, and the window holds ``keep_rounds`` to twice that.
        stubbed = ((len(starts) - keep_rounds) // keep_rounds) * keep_rounds
        cutoff = starts[stubbed]
    else:
        cutoff = None
    if cutoff is None and max_chars <= 0:
        return history
    skills = set(_skill_names_by_call(history))
    out = list(history)
    for index, message in enumerate(out):
        if _is_notice_message(message):
            if cutoff is not None and index < cutoff:
                out[index] = replace(
                    message, content=_notice_stub(len(str(message.content or "")))
                )
                continue
            trimmed = _trim_tool_output(str(message.content or ""), max_chars)
            if trimmed != message.content:
                out[index] = replace(message, content=trimmed)
            continue
        if message.role != "tool" or not isinstance(message.content, str):
            continue
        if message.name == "skill_view" or (message.tool_call_id or "") in skills:
            continue
        if message.content.startswith(SKILL_PRUNED_PREFIX):
            continue
        if message.name in KEPT_RESULT_TOOLS:
            continue
        if cutoff is not None and index < cutoff:
            out[index] = replace(
                message, content=_tool_output_stub(message.name or "", len(message.content))
            )
            # The caller may need to know which results the model can no
            # longer see: the repeat guard must let those be asked for again.
            if pruned is not None and message.tool_call_id:
                pruned.append(message.tool_call_id)
            continue
        trimmed = _trim_tool_output(message.content, max_chars)
        if trimmed != message.content:
            out[index] = replace(message, content=trimmed)
    return out


def _superseded_stub(tab: str) -> str:
    return f"[superseded by a newer snapshot of {tab}]"


#: Older snapshots of a tab are stubbed this many at a time.
SUPERSEDE_BATCH = 4


def supersede_snapshots(
    history: list[ChatMessage],
    pruned: list[str] | None = None,
    batch: int = SUPERSEDE_BATCH,
) -> list[ChatMessage]:
    """Stub tab snapshots that newer snapshots of the same tab replace (addendum 23).

    A browser session snapshots the same tab every few calls, and only the
    newest one describes the page the next action lands on; the older ones
    were dominating the input until round-based pruning reached them.  The
    call that took a snapshot keeps its arguments; only the result shrinks.
    Like :func:`prune_old_tool_outputs` this works on the outgoing request,
    never on the stored transcript.

    They go ``batch`` at a time: of a tab's ``n`` snapshots the first
    ``⌊(n-1)/batch⌋·batch`` are stubbed.  Stubbing the previous one on every
    new snapshot changed an earlier message in nearly every browser round, and
    the server's prefix cache recomputed everything after it (~20 s a round).
    A stubbed snapshot stays stubbed; the set only grows every ``batch``-th.
    """
    order: dict[str, list[int]] = {}
    #: Image views a host result marked as a tab's snapshot (1.55.0), kept
    #: apart from the text snapshots: ``(message, block)`` per tab, in order.
    views: dict[str, list[tuple[int, int]]] = {}
    for index, message in enumerate(history):
        if message.role == "tool" and message.snapshot_tab:
            order.setdefault(message.snapshot_tab, []).append(index)
        elif message.role == "user" and content.has_blocks(message.content):
            for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
                if block.get("type") == "image" and block.get("snapshotTab"):
                    views.setdefault(str(block["snapshotTab"]), []).append((index, block_index))
    if not order and not views:
        return history
    step = max(1, batch)
    stale = {
        index
        for indexes in order.values()
        for index in indexes[: ((len(indexes) - 1) // step) * step]
    }
    stale_views = {
        slot
        for slots in views.values()
        for slot in slots[: ((len(slots) - 1) // step) * step]
    }
    if not stale and not stale_views:
        return history
    out = list(history)
    for message_index in sorted({slot[0] for slot in stale_views}):
        message = history[message_index]
        blocks = []
        for block_index, block in enumerate(message.content):  # type: ignore[union-attr]
            if (message_index, block_index) in stale_views:
                tab = block["snapshotTab"]
                blocks.append({"type": "text", "text": f"[superseded by a newer view of {tab}]"})
            else:
                blocks.append(block)
        out[message_index] = replace(message, content=blocks)
    for index in sorted(stale):
        message = history[index]
        tab = message.snapshot_tab
        if not tab or not isinstance(message.content, str):
            continue
        out[index] = replace(message, content=_superseded_stub(tab))
        if pruned is not None and message.tool_call_id:
            pruned.append(message.tool_call_id)
    return out


def _is_notice_message(message: ChatMessage) -> bool:
    return message.role == "user" and message.name == NOTICE_MESSAGE_NAME


def _notice_stub(chars: int) -> str:
    return f"[earlier session notices pruned — {chars} chars]"


def tool_prune_settings(core: Core | None) -> tuple[bool, int, int]:
    """``(on, keep_rounds, max_chars)`` from ``agent.*``; defaults when unset."""
    agent = getattr(getattr(core, "settings", None), "agent", None)
    if agent is None:
        return True, DEFAULT_KEEP_TOOL_ROUNDS, DEFAULT_TOOL_OUTPUT_MAX_CHARS
    try:
        keep = max(0, int(getattr(agent, "keepToolRounds", DEFAULT_KEEP_TOOL_ROUNDS)))
    except (TypeError, ValueError):
        keep = DEFAULT_KEEP_TOOL_ROUNDS
    on = bool(getattr(agent, "pruneToolOutputs", True))
    return on, keep, DEFAULT_TOOL_OUTPUT_MAX_CHARS


def format_tokens(count: int) -> str:
    """``12345`` -> ``12.3k``; what the compaction divider shows."""
    if count < 1000:
        return str(count)
    return f"{count / 1000:.1f}k"


__all__ = [
    "DEFAULT_KEEP_LAST",
    "DEFAULT_KEEP_TOOL_ROUNDS",
    "DEFAULT_PROTECT_RECENT_VIEWS",
    "DEFAULT_TOOL_OUTPUT_MAX_CHARS",
    "SKILL_PRUNED_PREFIX",
    "SKILL_VIEW_PRUNE_MIN_CHARS",
    "SUMMARY_HEADING",
    "SUMMARY_SYSTEM_PROMPT",
    "CompactionResult",
    "ContextState",
    "compact_session",
    "emit_context",
    "fallback_summary",
    "format_tokens",
    "cap_single_results",
    "learn_from_overflow",
    "maybe_auto_compact",
    "measure",
    "prompt_messages",
    "DEFAULT_MAX_REQUEST_IMAGES",
    "prune_old_tool_outputs",
    "supersede_snapshots",
    "history_image_policy",
    "image_settings",
    "persist_image_stubs",
    "prune_request_images",
    "request_image_cap",
    "prune_skill_views",
    "reinject_markers",
    "record_provider_usage",
    "render_conversation",
    "resolved_identity",
    "resolve_window",
    "window_is_cold",
    "should_auto_compact",
    "split_index",
    "state_for",
    "summarise",
    "summary_message",
    "tool_prune_settings",
    "skill_pruned_marker",
    "turn_start_index",
    "window_for",
]
