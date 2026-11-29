"""Recover structured tool calls from Qwen/Hermes markup the model wrote as text.

Some OpenAI-compatible servers (llama.cpp, vLLM on Qwen3-coder) intermittently
return ``finish_reason: stop`` with no ``tool_calls``, while the assistant
``content`` is raw ``<tool_call>…</tool_call>`` markup.  This module parses that
markup when it is the *tail* of the visible answer and turns it into
:class:`~snowpea_core.providers.base.ToolCall` objects the agent loop can run.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
from typing import Any

from snowpea_core.providers.base import ToolCall, ToolSpec

log = logging.getLogger("snowpea.providers.text_tool_calls")

_BLOCK = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.IGNORECASE | re.DOTALL)
_OPEN = re.compile(r"<tool_call>", re.IGNORECASE)
_CLOSE = re.compile(r"</tool_call>", re.IGNORECASE)
_QWEN_FN = re.compile(
    r"<function=([^>\s]+)\s*>(.*?)</function>", re.IGNORECASE | re.DOTALL
)
_PARAM = re.compile(r"<parameter=([^>\s]+)\s*>(.*?)</parameter>", re.IGNORECASE | re.DOTALL)
_FENCE = re.compile(r"^```[^\n]*\n(.*)\n```\s*$", re.DOTALL)
_PARTIAL = "<tool_call>"


def _unwrap_fence(text: str) -> str:
    match = _FENCE.match(text.strip())
    return match.group(1).strip() if match else text.strip()


def _tail_is_only_markup(tail: str) -> bool:
    inner = _unwrap_fence(tail)
    rest = inner
    while rest:
        match = _BLOCK.match(rest)
        if not match:
            return False
        rest = rest[match.end() :].lstrip()
    return bool(inner)


_FENCED_TAIL = re.compile(
    r"(```[^\n]*\n(?:\s*<tool_call>.*?</tool_call>\s*)+\n```)\s*$",
    re.DOTALL | re.IGNORECASE,
)


def _split_prose_tail(text: str) -> tuple[str, str] | None:
    """``(prose, markup_tail)`` when markup sits at the end only, else ``None``."""
    stripped = text.rstrip()
    if not stripped:
        return None
    fence = _FENCED_TAIL.search(stripped)
    if fence:
        return stripped[: fence.start()].rstrip(), stripped[fence.start() :]
    for match in _OPEN.finditer(stripped):
        pos = match.start()
        tail = stripped[pos:]
        if _tail_is_only_markup(tail):
            return stripped[:pos].rstrip(), tail
    return None


def _qwen_param_value(raw: str) -> str:
    """Drop the one newline Qwen puts after/before each parameter tag, only."""
    if raw.startswith("\n"):
        raw = raw[1:]
    if raw.endswith("\n"):
        raw = raw[:-1]
    return raw


def _parse_qwen_block(body: str) -> tuple[str, dict[str, str]] | None:
    fn = _QWEN_FN.search(body)
    if not fn:
        return None
    name = fn.group(1).strip()
    args: dict[str, str] = {}
    for param in _PARAM.finditer(fn.group(2)):
        args[param.group(1).strip()] = _qwen_param_value(param.group(2))
    return name, args


def _parse_hermes_block(body: str) -> tuple[str, dict[str, Any]] | None:
    text = body.strip()
    if not text.startswith("{"):
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    if not isinstance(name, str) or not name:
        return None
    arguments = value.get("arguments")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return None
    return name, arguments


def _parse_block(body: str) -> tuple[str, dict[str, Any]] | None:
    qwen = _parse_qwen_block(body)
    if qwen is not None:
        return qwen[0], dict(qwen[1])
    return _parse_hermes_block(body)


def _parse_tail_markup(tail: str) -> list[tuple[str, dict[str, Any]]]:
    inner = _unwrap_fence(tail)
    calls: list[tuple[str, dict[str, Any]]] = []
    rest = inner
    while rest:
        match = _BLOCK.match(rest)
        if not match:
            break
        parsed = _parse_block(match.group(1))
        if parsed is None:
            return []
        calls.append(parsed)
        rest = rest[match.end() :].lstrip()
    return calls


def _validate(arguments: dict[str, Any], schema: dict[str, Any]) -> bool:
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError

    try:
        validator = Draft202012Validator(schema)
    except SchemaError:
        return False
    return not any(validator.iter_errors(arguments))


def recover_from_text(
    text: str, tools: list[ToolSpec]
) -> tuple[str, list[ToolCall]] | None:
    """Turn trailing markup into tool calls, or ``None`` when it must not run."""
    from snowpea_core.agent import call_fixups

    if not text or not tools:
        return None
    split = _split_prose_tail(text)
    if split is None:
        return None
    prose, tail = split
    raw_calls = _parse_tail_markup(tail)
    if not raw_calls:
        return None
    by_name = {tool.name: tool for tool in tools}
    out: list[ToolCall] = []
    for name, arguments in raw_calls:
        spec = by_name.get(name)
        if spec is None:
            return None
        coerced = call_fixups.coerce_arguments(dict(arguments), spec.input_schema)
        schema = spec.input_schema or {"type": "object", "properties": {}}
        if not _validate(coerced, schema):
            return None
        out.append(
            ToolCall(
                id=f"call_txt_{secrets.token_hex(8)}",
                name=name,
                arguments=coerced,
                meta={"recovered_from_text": True},
            )
        )
    log.debug("recovered %d tool call(s) from text markup", len(out))
    return prose, out


def _remainder_after_close(block_end: int, text: str) -> str:
    """Text after a closed ``</tool_call>``, skipping an optional closing fence."""
    rest = text[block_end:]
    stripped = rest.lstrip()
    if stripped.startswith("```"):
        line_end = stripped.find("\n")
        if line_end >= 0:
            stripped = stripped[line_end + 1 :].lstrip()
        else:
            stripped = ""
    return stripped


def _quoted_markup_then_prose(text: str, open_pos: int) -> bool:
    """True when a closed block at ``open_pos`` is followed by real prose (not tail markup)."""
    lowered = text.lower()
    close = lowered.find("</tool_call>", open_pos)
    if close < 0:
        return False
    after = _remainder_after_close(close + len("</tool_call>"), text)
    if not after or not after.strip():
        return False
    # Still might be only markup from the first tag in the remainder.
    return _split_prose_tail(after) is None


def safe_emit_end(text: str) -> int:
    """How much of ``text`` may be streamed before a possible markup tail."""
    safe = len(text)
    search_from = 0
    while search_from < len(text):
        match = _OPEN.search(text, search_from)
        if match is None:
            break
        open_pos = match.start()
        tail = text[open_pos:]
        if _tail_is_only_markup(tail):
            return min(safe, open_pos)
        if _quoted_markup_then_prose(text, open_pos):
            search_from = open_pos + len(_PARTIAL)
            safe = len(text)
            continue
        return min(safe, open_pos)
    for length in range(len(_PARTIAL) - 1, 0, -1):
        prefix = _PARTIAL[:length].lower()
        if text.lower().endswith(prefix):
            return len(text) - length
    return safe


__all__ = ["recover_from_text", "safe_emit_end"]