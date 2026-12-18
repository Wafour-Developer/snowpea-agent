"""Shell logs stay readable after the model receives a bounded preview."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from snowpea_core.agent.loop import _run_one_call
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.exec.local import LocalBackend
from snowpea_core.permissions.policy import PermissionPolicy
from snowpea_core.providers.base import ToolCall
from snowpea_core.server.app_server import Core
from snowpea_core.session.session import Session
from snowpea_core.tools import output_spill
from snowpea_core.tools.registry import ToolContext
from snowpea_core.tools.shell import TOOLS, shell

LONG_LOG = "HEAD\n" + "x" * 35_000 + "MIDDLE" + "x" * 35_000 + "\nTAIL"


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    core = Core(settings=Settings(), paths=Paths.create(tmp_path / "home"), token="test-token")
    session = Session(id="s-shell-output", workdir=tmp_path)
    return ToolContext(session=session, core=core, backend=LocalBackend(tmp_path))


def _command(source: str) -> str:
    argv = [sys.executable, "-u", "-c", source]
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def _print_long_log() -> str:
    return "print('HEAD\\n' + 'x' * 35000 + 'MIDDLE' + 'x' * 35000 + '\\nTAIL')"


async def test_short_output_is_unchanged(ctx: ToolContext) -> None:
    result = await shell(ctx, {"command": _command("print('short')")})
    assert result.output == "short\n[exit 0]"
    assert not output_spill.spill_dir(ctx.core.paths.home).exists()


async def test_long_output_has_a_preview_and_untruncated_log(ctx: ToolContext) -> None:
    result = await shell(ctx, {"command": _command(_print_long_log())})
    assert result.ok
    assert len(result.output) < 6000
    assert result.output.startswith("HEAD\n")
    assert "MIDDLE" not in result.output
    assert result.output.endswith("TAIL\n[exit 0]")
    assert result.meta is not None
    path = result.meta["outputPath"]
    assert path in result.output
    assert await ctx.backend.read_file(path) == f"{LONG_LOG}\n[exit 0]"


async def test_model_receives_error_tail_and_log_reference(ctx: ToolContext) -> None:
    ctx.core.tools.register(TOOLS[0])
    ctx.session.mode = "auto"
    command = _command(
        "import sys; " + _print_long_log() + "; print('reason for failure', file=sys.stderr); "
        "sys.exit(7)"
    )
    await _run_one_call(
        ctx.core, ctx.session, ctx.backend, PermissionPolicy(),
        ToolCall(id="failed-shell", name="shell", arguments={"command": command}),
        "turn-shell-output", False,
    )
    message = ctx.session.history.messages[-1]
    assert message.name == "shell"
    assert "reason for failure" in message.content
    assert "[exit 7]" in message.content
    assert "MIDDLE" not in message.content
    [path] = output_spill.spill_dir(ctx.core.paths.home).glob("shell-*.txt")
    assert str(path) in message.content
    assert "MIDDLE" in path.read_text()


async def test_timeout_preserves_captured_output(ctx: ToolContext) -> None:
    result = await shell(
        ctx, {"command": _command("import time; " + _print_long_log() + "; time.sleep(30)"),
              "timeout": 1},
    )
    assert not result.ok
    assert result.error == "command timed out after 1s"
    assert "TAIL" in result.output and "[exit 124]" in result.output
    assert result.meta is not None
    assert LONG_LOG in await ctx.backend.read_file(result.meta["outputPath"])


async def test_log_write_failure_keeps_the_tail(ctx: ToolContext, monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(output_spill, "write_atomic", fail)
    result = await shell(ctx, {"command": _command(_print_long_log())})
    assert result.ok and len(result.output) < 6000
    assert "could not save the complete log" in result.output
    assert result.output.endswith("TAIL\n[exit 0]")
