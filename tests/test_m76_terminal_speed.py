"""M76: typing into a terminal session lagged and stuttered.

Measured on the old core (a throwaway daemon, the desktop's own wire): every
PTY read (~40 bytes while a program streams) went through pyte, the viewers
and the wire one at a time, before the echo went out.  ``yes`` streamed at
0.45 MB/s as 180 000 ``terminal.data`` events, a full-screen TUI's echo took
17 ms, and a key typed into one terminal while another streamed waited up to
2 s.  These tests pin the causes:

* the screen parses lazily, after the output went out, and a flood is drawn
  from its tail (``Screen.feed`` / ``parse_some`` / ``catch_up``);
* the holder link hands a block of DATA frames over as one chunk;
* output is coalesced into few large ``terminal.data`` events;
* a repaint resets the viewer's credit (the desktop never acknowledges a
  repaint: each one shrank the credit for good, until the output stopped).
"""

from __future__ import annotations

import asyncio
import base64
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from snowpea_core.terminal import screen as screen_module
from snowpea_core.terminal.holder import DATA, EXIT, TAIL, frame
from snowpea_core.terminal.link import HolderLink
from snowpea_core.terminal.screen import Screen
from snowpea_core.terminal.viewers import ViewerSet

# (Looked up softly so this file also runs, and fails test by test, on the old core.)
FLOOD_KEEP = getattr(screen_module, "FLOOD_KEEP", 64 * 1024)
FLOOD_OVER = getattr(screen_module, "FLOOD_OVER", 128 * 1024)

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX PTY")


# -- the screen ----------------------------------------------------------------


def test_feed_scans_now_and_draws_later() -> None:
    screen = Screen(40, 5)
    events = screen.feed(b"\x1b]2;the title\x07hello\r\nworld")
    assert [type(e).__name__ for e in events] == ["TitleChange"]
    assert screen.title == "the title"
    # Nothing is drawn yet: the bytes wait for pyte ...
    assert screen.pending == len(b"\x1b]2;the title\x07hello\r\nworld")
    # ... and anything that reads the screen catches up first.
    assert screen.text() == "hello\nworld"
    assert screen.pending == 0
    assert screen.cursor == (1, 5)


def test_parse_some_works_in_slices() -> None:
    screen = Screen(80, 24)
    screen.feed(b"line\r\n" * 20_000)
    left = screen.parse_some(budget=0.0)
    assert left and 0 < screen.pending < 120_000
    while screen.parse_some(budget=0.01):
        pass
    assert screen.pending == 0
    assert screen.text().splitlines()[-1] == "line"


def test_a_flood_is_drawn_from_its_tail_and_keeps_its_modes() -> None:
    screen = Screen(80, 24)
    body = b"".join(b"row %07d\r\n" % i for i in range(200_000))  # 2.4 MB
    data = b"\x1b[?2004h\x1b[?1h\x1b[31m" + body + b"\x1b[0mlast line"
    start = time.perf_counter()
    screen.feed(data)
    screen.catch_up()
    took = time.perf_counter() - start
    assert screen.skipped_bytes >= len(data) - FLOOD_KEEP - 64
    # pyte draws ~1 MB/s: all of it took ~2.5 s on the event loop before.
    assert took < 1.0
    assert screen.bracketed_paste and screen.app_cursor
    lines = screen.text().splitlines()
    assert lines[-1] == "last line"
    assert lines[-2] == "row 0199999"
    assert screen.history_size > 1000


def test_a_flood_inside_the_alternate_screen_stays_there() -> None:
    screen = Screen(80, 24)
    screen.feed(b"primary text\r\n")
    screen.parse_some()  # the terminal's parse pump, before the flood came
    screen.feed(b"\x1b[?1049h\x1b[H" + b"x" * 79 + b"\r\n" * 3 + b"y\r\n" * (FLOOD_OVER // 3 + 10))
    screen.feed(b"\x1b[Halt top")
    assert screen.alt_screen
    assert screen.text().startswith("alt top")
    screen.feed(b"\x1b[?1049l")
    assert not screen.alt_screen
    assert screen.text().startswith("primary text")


def test_repaint_of_a_long_sparse_history_is_quick() -> None:
    screen = Screen(200, 50)
    screen.feed(b"y\r\n" * 12_000)
    assert screen.history_size == 10_000
    start = time.perf_counter()
    repaint = screen.repaint()
    took = time.perf_counter() - start
    assert repaint.count(b"y") >= 10_000
    assert took < 0.15  # scanned every blank cell before: ~0.4 s at 200 columns


def test_reverse_video_lines_still_repaint_their_blank_cells() -> None:
    screen = Screen(10, 3)
    screen.feed(b"\x1b[7mab\x1b[0m")
    line = screen.repaint().split(b"\r\n")[0]
    assert b"ab" in line


# -- the viewers ---------------------------------------------------------------


def test_a_repaint_starts_the_viewer_credit_afresh() -> None:
    """The desktop/web viewer resets its count at a repaint and never acks one."""
    viewers = ViewerSet(lambda: b"R" * 40, credit=100, max_behind=300)
    conn = object()
    viewers.attach(conn, "interactive", 80, 24)
    for _ in range(3):
        drawn = 0
        for delivery in viewers.broadcast(b"x" * 100):
            drawn += len(delivery.data)
        for _ in range(4):
            viewers.broadcast(b"x" * 100)  # 400 behind: dropped, repaint owed
        assert viewers.get(conn).needs_repaint
        # The client acks what it drew; the repaint comes, which it does not ack.
        again = viewers.ack(conn, drawn)
        assert len(again) == 1 and again[0].repaint
    # Live output flows again: before, each repaint's 40 bytes stayed "unacked"
    # for good, and after a few the credit was gone and nothing was sent.
    sent = viewers.broadcast(b"y" * 90)
    assert b"".join(d.data for d in sent) == b"y" * 90


# -- the holder link ---------------------------------------------------------------


async def test_the_link_hands_a_block_of_frames_over_as_one_chunk() -> None:
    chunks: list[tuple[bytes, bool]] = []
    exits: list[int | None] = []
    link = HolderLink("unused", "00", on_data=lambda d, t: chunks.append((d, t)),
                      on_exit=exits.append)
    reader = asyncio.StreamReader()
    stream = b"".join(frame(DATA, b"y\r\n") for _ in range(2000))
    stream += frame(TAIL, b"TAIL") + frame(DATA, b"after") + frame(EXIT, b'{"code": 3}')
    reader.feed_data(stream)
    reader.feed_eof()
    link._reader = reader
    await link._read_loop()
    # Before: 2001 calls of 3 bytes, each through the screen and the wire.
    assert chunks[0] == (b"y\r\n" * 2000, False)
    assert chunks[1:] == [(b"TAIL", True), (b"after", False)]
    assert exits == [3]


async def test_the_link_keeps_a_frame_split_across_reads() -> None:
    chunks: list[bytes] = []
    link = HolderLink("unused", "00", on_data=lambda d, t: chunks.append(d),
                      on_exit=lambda code: None)
    reader = asyncio.StreamReader()
    whole = frame(DATA, b"0123456789")
    link._reader = reader
    task = asyncio.ensure_future(link._read_loop())
    reader.feed_data(whole[:7])
    await asyncio.sleep(0.01)
    reader.feed_data(whole[7:])
    await asyncio.sleep(0.01)
    reader.feed_eof()
    await task
    assert b"".join(chunks) == b"0123456789"


# -- end to end: a real holder and PTY ------------------------------------------------


class Conn:
    def __init__(self) -> None:
        self.closed = False
        self.events = 0
        self.data = bytearray()

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if method == "terminal.data":
            self.events += 1
            self.data += base64.b64decode(params["data"])


@pytest.fixture
async def manager(tmp_path: Path):
    from snowpea_core.terminal.manager import TerminalManager

    async def send(conn: Conn, method: str, params: dict[str, Any]) -> None:
        await conn.notify(method, params)

    home = tmp_path / "home"
    home.mkdir()
    made = TerminalManager(home, emit=lambda m, p: None, send=send)
    await made.start()
    try:
        yield made
    finally:
        holders = [t.holder_pid for t in made.terminals() if t.holder_pid]
        await made.close_all()
        await made.shutdown()
        for pid in holders:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


async def _acking(manager: Any, tid: str, conn: Conn, done: bytes, timeout: float) -> None:
    """Draw and ack like the desktop viewer (every 64 KiB) until ``done`` shows."""
    acked = 0
    deadline = time.monotonic() + timeout
    while done not in conn.data[-4096:]:
        if time.monotonic() > deadline:
            raise AssertionError(f"{len(conn.data)} bytes in {conn.events} events, no {done!r}")
        if len(conn.data) - acked >= 64 * 1024:
            manager.ack(tid, conn, len(conn.data) - acked)
            acked = len(conn.data)
        await asyncio.sleep(0.002)


@posix
async def test_streaming_output_reaches_the_viewer_as_few_events(manager, tmp_path) -> None:
    from snowpea_core.terminal.manager import TerminalSpec

    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
    info = await manager.create(TerminalSpec(argv=["sh"], env=env, cwd=str(tmp_path)))
    tid = info["terminalId"]
    conn = Conn()
    await manager.attach(tid, conn, "interactive", 120, 40)
    await asyncio.sleep(0.3)
    conn.events = 0
    conn.data.clear()
    await manager.write(tid, conn, b"yes | head -c 2000000; echo DONE''MARK\r")
    await _acking(manager, tid, conn, b"DONEMARK", 60.0)
    assert len(conn.data) > 2_000_000
    # Before: one event per PTY read, ~50 000 here (and 4.5 s of pyte on the loop).
    assert conn.events < 2_000, conn.events
    # The screen caught up with the flood: its end is drawn.
    assert "DONEMARK" in manager.read(tid)["text"]


@posix
async def test_the_echo_goes_out_before_the_screen_is_parsed(manager, tmp_path) -> None:
    from snowpea_core.terminal.manager import TerminalSpec

    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
    info = await manager.create(TerminalSpec(argv=["cat"], env=env, cwd=str(tmp_path)))
    tid = info["terminalId"]
    term = manager.get(tid)
    conn = Conn()
    await manager.attach(tid, conn, "interactive", 120, 40)
    parsed_when_sent: list[int] = []
    notify = conn.notify

    async def watch(method: str, params: dict[str, Any]) -> None:
        if method == "terminal.data":
            parsed_when_sent.append(term.screen.pending)
        await notify(method, params)

    conn.notify = watch  # type: ignore[method-assign]
    await manager.write(tid, conn, b"k" * 3000)
    for _ in range(200):
        if conn.data.count(b"k") >= 3000:
            break
        await asyncio.sleep(0.01)
    assert conn.data.count(b"k") >= 3000
    # The echo was sent while pyte still had the bytes queued: it did not wait
    # for the parse (before, pyte drew every chunk first).
    assert any(pending > 0 for pending in parsed_when_sent)
    assert manager.read(tid)["text"].count("k") >= 3000
