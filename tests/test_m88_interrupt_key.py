"""M88: ``TerminalManager.interrupt`` sends the profile's stop key.

Claude Code, Codex and agy stop on Esc (Ctrl-C at an idle Claude Code exits);
a shell and the Cursor agent stop on Ctrl-C.  The terminals here run a small
recorder (``m88_key_recorder.py``) instead of the real CLIs and the test reads
the exact bytes that reached the program.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

from snowpea_core.terminal.manager import TerminalManager, TerminalSpec

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX PTY")

RECORDER = Path(__file__).with_name("m88_key_recorder.py")


class _Conn:
    closed = False

    async def notify(self, method: str, params: dict) -> None:
        pass


async def _until(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)


async def _interrupt_bytes(tmp_path: Path, profile: str) -> bytes:
    async def send(conn: _Conn, method: str, params: dict) -> None:
        await conn.notify(method, params)

    home = tmp_path / "home"
    home.mkdir()
    out = tmp_path / f"{profile}.keys"
    manager = TerminalManager(home, emit=lambda m, p: None, send=send)
    await manager.start()
    try:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
        spec = TerminalSpec(argv=[sys.executable, str(RECORDER), str(out)], env=env,
                            cwd=str(tmp_path), profile=profile)
        info = await manager.create(spec)
        tid = info["terminalId"]
        await _until(lambda: Path(str(out) + ".ready").exists())
        await manager.interrupt(tid)
        await _until(lambda: out.exists() and out.read_text().strip() != "")
        await asyncio.sleep(0.2)
        return bytes.fromhex("".join(out.read_text().split()))
    finally:
        await manager.close_all()


@pytest.mark.parametrize(("profile", "expected"), [
    ("claude", b"\x1b"),
    ("codex", b"\x1b"),
    ("agy", b"\x1b"),
    ("shell", b"\x03"),
    ("cursor", b"\x03"),
])
async def test_manager_interrupt_sends_the_profile_key(
    tmp_path: Path, profile: str, expected: bytes
) -> None:
    assert await _interrupt_bytes(tmp_path, profile) == expected


def test_profile_keys_and_unknown_profile() -> None:
    from snowpea_core.terminal.manager import _interrupt_key

    assert _interrupt_key("claude") == "escape"
    assert _interrupt_key("snowpea") == "escape"
    assert _interrupt_key("shell") == "ctrl+c"
    assert _interrupt_key("cursor") == "ctrl+c"
    assert _interrupt_key("no-such-profile") == "ctrl+c"
