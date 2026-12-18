"""The ``shell`` tool: run a command on the session's execution backend."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from typing import Any

from snowpea_core.exec import winproc
from snowpea_core.exec.backend import DEFAULT_TIMEOUT, ExecResult, StreamingBackend
from snowpea_core.prompts import tool_descriptions as descriptions
from snowpea_core.tools import process as process_tools
from snowpea_core.tools.output_spill import Spilled, spill_chars
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult
from snowpea_core.vendor.hermes.tools.ansi_strip import strip_ansi

MAX_TIMEOUT = 3600.0
SPILL_THRESHOLD_CHARS = 8192
PREVIEW_HEAD_CHARS = 4096
PREVIEW_TAIL_CHARS = 1024

#: Ceiling on what one command may stream as ``tool.progress``, in bytes.
#: A live tail is a courtesy, not a transport: past this the surface is told
#: once that the tail stopped and reads the rest from ``tool.result``.
MAX_STREAMED_BYTES = 256 * 1024


def _format(exit_code: int, stdout: str, stderr: str) -> str:
    parts: list[str] = []
    if stdout:
        parts.append(stdout.rstrip("\n"))
    if stderr:
        parts.append(f"[stderr]\n{stderr.rstrip(chr(10))}")
    parts.append(f"[exit {exit_code}]")
    return "\n".join(parts)


async def _preview(ctx: ToolContext, output: str) -> Spilled:
    # The streaming backend runs on the daemon's filesystem, so the same
    # session can fetch its cached output with grep or read_file.
    if len(output) <= SPILL_THRESHOLD_CHARS or not isinstance(ctx.backend, StreamingBackend):
        return Spilled(output)
    preview = await asyncio.to_thread(
        spill_chars,
        output,
        max_chars=PREVIEW_HEAD_CHARS + PREVIEW_TAIL_CHARS,
        head_chars=PREVIEW_HEAD_CHARS,
        kind="shell",
        home=ctx.core.paths.home,
    )
    if preview.trimmed:
        return preview
    return Spilled(
        output[:PREVIEW_HEAD_CHARS]
        + "\n[… output omitted; could not save the complete log]\n"
        + output[-PREVIEW_TAIL_CHARS:]
    )


#: A command at least this old moves to the background when the user speaks.
YIELD_AFTER_SEC = 1.0


def _user_spoke(ctx: ToolContext) -> Callable[[], bool]:
    """True once the user has sent something while this command runs.

    Like Codex's exec yield: the turn stops waiting for a long command, so a
    message typed meanwhile is answered now rather than after the build.
    """
    started = time.monotonic()
    waiting = getattr(ctx.session, "user_waiting", None)

    def spoke() -> bool:
        if waiting is None or not waiting.is_set():
            return False
        return time.monotonic() - started >= YIELD_AFTER_SEC

    return spoke


async def _run(ctx: ToolContext, command: str, *, cwd: str | None, timeout: float) -> ExecResult:
    """Run the command, tailing its output as ``tool.progress`` when we can.

    Streaming is best-effort: it needs a listener (``ctx.progress``) and a
    backend that can stream (only ``local`` today).  Everything else falls
    back to the one-shot ``run``, and either way the returned result — not the
    chunks — is what the model and ``tool.result`` see (IDE-PROGRESS D2).
    """
    sink = ctx.progress
    backend = ctx.backend
    if not isinstance(backend, StreamingBackend):
        return await backend.run(command, cwd=cwd, timeout=timeout)
    if sink is None:
        return await backend.run_stream(
            command, cwd=cwd, timeout=timeout, yield_when=_user_spoke(ctx), full_output=True
        )

    streamed = 0
    stopped = False

    async def on_chunk(stream: str, chunk: str) -> None:
        nonlocal streamed, stopped
        if stopped:
            return
        size = len(chunk.encode("utf-8", "replace"))
        if streamed + size > MAX_STREAMED_BYTES:
            stopped = True
            await sink.emit(stream, "", truncated=True)
            return
        streamed += size
        await sink.emit(stream, chunk)

    return await backend.run_stream(
        command, cwd=cwd, timeout=timeout, on_chunk=on_chunk, yield_when=_user_spoke(ctx),
        full_output=True,
    )


#: Where a command word may start in a cmd.exe/PowerShell line: the start,
#: after ``&``, ``|``, ``;`` or ``(``, or after ``cmd /c`` (optionally quoted).
_AT_COMMAND = r'(?:^|[&|;(]|\bcmd(?:\.exe)?\s+/[ck]\s+"?)\s*@?'

_CONSOLE_OPENERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # ``start`` opens a new console for a console program; ``start /b`` does not.
    ("start", re.compile(_AT_COMMAND + r'start(?:\.exe)?(?=\s|$)(?![^&|;]*\s/b\b)', re.I)),
    ("cmd /k", re.compile(r"\bcmd(?:\.exe)?\s+(?:/\w+\s+)*/k\b", re.I)),
    ("-NoExit", re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b[^&|;]*\s-noe\w*", re.I)),
    ("wt", re.compile(_AT_COMMAND + r"wt(?:\.exe)?(?=\s|$)", re.I)),
    ("conhost", re.compile(_AT_COMMAND + r"conhost(?:\.exe)?(?=\s|$)", re.I)),
)

_START_PROCESS = re.compile(r"\b(?:start-process|saps)\b([^;|&]*)", re.I)
_HIDDEN = re.compile(r"\s-(?:nonew\w*|win\w*(?:\s+|:)['\"]?hidden)\b", re.I)


def opens_console_window(command: str) -> str | None:
    """The construct in ``command`` that opens a new console window on Windows.

    ``start`` (not ``start /b``), ``cmd /k``, ``powershell``/``pwsh -NoExit``,
    ``Start-Process``/``saps`` without ``-NoNewWindow`` or ``-WindowStyle
    Hidden``, ``wt`` and ``conhost`` — each as a command, not inside another
    word: ``npm start``, ``git start``, ``start.sh`` and ``./start`` are not.
    ``None`` when there is none.
    """
    for name, pattern in _CONSOLE_OPENERS:
        if pattern.search(command):
            return name
    for match in _START_PROCESS.finditer(command):
        if not _HIDDEN.search(match.group(1)):
            return "Start-Process"
    return None


#: Added to the result of a command :func:`opens_console_window` flagged.
WINDOW_NOTE = (
    "[note: `{what}` opened a separate window that keeps running; it is stopped when "
    "this session closes. Use background: true for servers and long-running "
    "commands instead (process_output / process_kill manage it).]"
)


def _window_note(ctx: ToolContext, command: str) -> str:
    if not winproc.enabled() or not isinstance(ctx.backend, StreamingBackend):
        return ""
    what = opens_console_window(command)
    return WINDOW_NOTE.format(what=what) if what else ""


_SLEEP = re.compile(r"(?:^|[;&|\s(])sleep\s+(\d+(?:\.\d+)?)(s|m)?\b")


def _fit_sleeps(command: str, timeout: float) -> float:
    """A timeout long enough for the command's own ``sleep``s, when none was given.

    "sleep 240; ssh host 'tail log'" ran into the 120 s default and was killed
    mid-wait: the model meant to wait, so the wait gets its time plus the
    default for whatever follows. An explicit ``timeout`` is never changed.
    """
    total = 0.0
    for amount, unit in _SLEEP.findall(command):
        total += float(amount) * (60 if unit == "m" else 1)
    if total <= 0 or total + 10 < timeout:
        return timeout
    return min(MAX_TIMEOUT, total + DEFAULT_TIMEOUT)


async def shell(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    command = str(args.get("command", "")).strip()
    if not command:
        return ToolResult(ok=False, error="command is required")
    if bool(args.get("background", False)):
        return await process_tools.launch(ctx, command)
    cwd = args.get("cwd")
    raw_timeout = args.get("timeout", DEFAULT_TIMEOUT)
    try:
        timeout = min(MAX_TIMEOUT, max(1.0, float(raw_timeout)))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    if "timeout" not in args:
        timeout = _fit_sleeps(command, timeout)
    try:
        result = await _run(ctx, command, cwd=str(cwd) if cwd else None, timeout=timeout)
    except OSError as exc:
        return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
    if result.yielded:
        entry = process_tools.adopt(ctx, command, result.detached)
        stderr = f"\n[stderr]\n{result.stderr}" if result.stderr else ""
        preview = await _preview(ctx, strip_ansi(result.stdout + stderr))
        return ToolResult(
            ok=True,
            output=(
                f"{preview.text.rstrip()}\n[still running: moved to the background as {entry.id} "
                f"(pid {entry.pid}) because the user sent a message. Answer them first; "
                f"read the rest with process_output {entry.id}, stop it with process_kill.]"
            ).lstrip(),
            meta={"outputPath": str(preview.path)} if preview.path else None,
        )
    output = _format(result.exit_code, strip_ansi(result.stdout), strip_ansi(result.stderr))
    preview = await _preview(ctx, output)
    output = preview.text
    note = _window_note(ctx, command)
    if note:
        output = f"{output}\n{note}"
    error = None
    if result.timed_out:
        error = f"command timed out after {timeout:g}s"
    elif result.exit_code != 0:
        error = f"command exited with {result.exit_code}"
    return ToolResult(
        ok=error is None, output=output, error=error,
        meta={"outputPath": str(preview.path)} if preview.path else None,
    )


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="shell",
        category="terminal",
        description=descriptions.shell_description(),
        input_schema={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command line to run."},
                "cwd": {
                    "type": "string",
                    "description": "Directory to run in, relative to the workdir.",
                },
                "background": {
                    "type": "boolean",
                    "description": (
                        "Detach the command and return immediately; track it with "
                        "process_list and stop it with process_kill."
                    ),
                },
                "timeout": {
                    "type": "number",
                    "description": (
                        f"Seconds before the command is killed (default {DEFAULT_TIMEOUT:g})."
                    ),
                },
            },
            "required": ["command"],
        },
        permission="exec",
        run=shell,
    ),
)


__all__ = ["MAX_STREAMED_BYTES", "MAX_TIMEOUT", "TOOLS", "opens_console_window", "shell"]
