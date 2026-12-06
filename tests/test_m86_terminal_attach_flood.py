"""M86: showing a flooding terminal again (the dock, at a new size) waited for the flood to end.

``terminal.attach`` at a new size schedules a reflow and waits for it
(``Terminal.settled``) so the repaint is drawn at that size.  During a flood
each reflow is outrun by the output (more arrived than the raw buffer keeps)
and schedules the next one; ``settled`` gave each new reflow a fresh 5 s, so
the attach answered only once the flood stopped (over 20 s measured in the
desktop app).  One deadline now covers the whole wait.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX PTY")


class _Conn:
    closed = False

    async def notify(self, method: str, params: dict) -> None:
        pass


async def test_an_attach_at_a_new_size_answers_while_the_terminal_floods(
    tmp_path: Path,
) -> None:
    from snowpea_core.terminal.manager import REFLOW_WAIT, TerminalManager, TerminalSpec

    async def send(conn: _Conn, method: str, params: dict) -> None:
        await conn.notify(method, params)

    home = tmp_path / "home"
    home.mkdir()
    manager = TerminalManager(home, emit=lambda m, p: None, send=send)
    await manager.start()
    holders: list[int] = []
    try:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
        info = await manager.create(TerminalSpec(argv=["sh"], env=env, cwd=str(tmp_path)))
        tid = info["terminalId"]
        holders = [t.holder_pid for t in manager.terminals() if t.holder_pid]
        first = _Conn()
        await manager.attach(tid, first, "interactive", 120, 40)
        await manager.write(tid, first, b"yes\r")
        await asyncio.sleep(2.0)
        manager.detach(tid, first)
        attach = asyncio.ensure_future(manager.attach(tid, _Conn(), "interactive", 90, 30))
        done, _ = await asyncio.wait({attach}, timeout=REFLOW_WAIT + 3)
        assert done, "the attach was still waiting for the flood to stop"
        assert attach.result()["cols"] == 90
    finally:
        await manager.close_all()
        await manager.shutdown()
        for pid in holders:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


async def test_a_reflow_outrun_by_a_flood_ends_instead_of_rebuilding_again(
    tmp_path: Path,
) -> None:
    """Each outrun reflow scheduled the next: a ~3 s pyte rebuild of the kept
    output on a worker thread, again and again for as long as the flood went on,
    and the event loop (every other terminal's echo) fought it for the GIL.
    Outrun means everything kept arrived after the resize, so the live screen
    already drew it at the new size: the rebuild stops there, part way."""
    from snowpea_core.terminal import manager as mgr
    from snowpea_core.terminal.manager import TerminalManager, TerminalSpec

    async def send(conn: _Conn, method: str, params: dict) -> None:
        await conn.notify(method, params)

    home = tmp_path / "home"
    home.mkdir()
    manager = TerminalManager(home, emit=lambda m, p: None, send=send)
    await manager.start()
    holders: list[int] = []
    rebuilds = 0
    results: list[object] = []
    rebuild = mgr._rebuild_screen

    def counting(*args):  # noqa: ANN002, ANN202
        nonlocal rebuilds
        rebuilds += 1
        results.append(rebuild(*args))
        return results[-1]

    mgr._rebuild_screen = counting
    try:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
        info = await manager.create(TerminalSpec(argv=["sh"], env=env, cwd=str(tmp_path)))
        tid = info["terminalId"]
        holders = [t.holder_pid for t in manager.terminals() if t.holder_pid]
        viewer = _Conn()
        await manager.attach(tid, viewer, "interactive", 120, 40)
        await manager.write(tid, viewer, b"yes\r")
        await asyncio.sleep(2.0)
        term = manager.get(tid)
        rebuilds = 0
        results.clear()
        manager.detach(tid, viewer)  # the headless size: a reflow while it floods
        deadline = time.monotonic() + 20
        while term._reflow_task is not None and not term._reflow_task.done():
            assert time.monotonic() < deadline, (
                f"still reflowing while the flood goes on ({rebuilds} rebuilds so far)")
            await asyncio.sleep(0.2)
        assert term.raw_total > 0
        assert rebuilds == 1
        assert results == [None], "the outrun rebuild ran to the end instead of stopping"
    finally:
        mgr._rebuild_screen = rebuild
        await manager.close_all()
        await manager.shutdown()
        for pid in holders:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
