"""M85: a viewer of a flooding terminal froze for good in the desktop app.

Measured on core 1e44f580: ``yes | head -c 5000000; echo DONE-42`` in a core
terminal.  The core's own screen showed DONE-42 within a second; the app's
xterm stopped changing after ~0.5 s and never showed it.

The desktop's websocket client (Node ``ws``) negotiates permessage-deflate.
aiohttp then compresses a frame over 16 KiB in a task of its own and writes a
smaller one at once, so a small ``terminal.data`` (the end of a coalesced
send) overtook the big chunks spawned just before it.  The viewer
(``terminalCore.ts``) drops a chunk whose ``seq`` is not past the one it drew
— so the overtaken chunks were never drawn and never acked, the viewer's
credit ran out, and nothing (not even the repaint it was owed) was sent again.

The client here speaks that protocol over the real wire, with compression.
"""

from __future__ import annotations

import asyncio
import base64
import sys
import time
from pathlib import Path

import aiohttp
import pytest
from _support import RpcClient, env_vars, make_daemon

from snowpea_core.server.protocol import PROTOCOL_VERSION

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX PTY")

ACK_EVERY = 64 * 1024


async def _connect_deflate(http: aiohttp.ClientSession, daemon) -> RpcClient:  # noqa: ANN001
    # compress=15: permessage-deflate, as the desktop's Node ``ws`` client asks for.
    ws = await http.ws_connect(f"http://127.0.0.1:{daemon.port}/ws", compress=15,
                               max_msg_size=64 * 1024 * 1024)
    client = RpcClient(ws)
    client.start()
    await client.ok("system.hello", {"token": daemon.token, "clientVersion": "test",
                                     "protocolVersion": PROTOCOL_VERSION})
    return client


@pytest.mark.parametrize("size", [1_000_000, 5_000_000])
async def test_a_deflate_viewer_gets_a_flood_in_order_and_sees_its_end(
    tmp_path: Path, http: aiohttp.ClientSession, size: int
) -> None:
    with env_vars(SHELL="/bin/sh"):
        daemon = await make_daemon(tmp_path / "home")
        client = None
        try:
            client = await _connect_deflate(http, daemon)
            created = await client.ok("terminal.create", {"profile": "shell", "noProject": True})
            tid = created["terminal"]["terminalId"]
            attached = await client.ok("terminal.attach", {"terminalId": tid, "cols": 120,
                                                           "rows": 40})
            seq = attached["seq"]
            line = b"yes | head -c %d; echo DONE-$((40+2))\r" % size
            await client.ok("terminal.write", {"terminalId": tid,
                                               "data": base64.b64encode(line).decode()})
            # The desktop viewer: draw what is newer than the last seq, ack every 64 KiB.
            drawn = bytearray()
            unacked = 0
            dropped = 0
            handled = 0
            deadline = time.monotonic() + 60
            while b"DONE-42" not in drawn[-16384:]:
                if time.monotonic() > deadline:
                    core = daemon.core.terminals.read(tid)["text"]
                    raise AssertionError(
                        f"viewer froze at seq {seq}: drew {len(drawn)} bytes, dropped "
                        f"{dropped} chunks that came out of order; core shows DONE-42: "
                        f"{'DONE-42' in core}")
                frames = client.notifications
                while handled < len(frames):
                    frame = frames[handled]
                    handled += 1
                    if frame["method"] != "terminal.data" or frame["params"]["terminalId"] != tid:
                        continue
                    params = frame["params"]
                    data = base64.b64decode(params["data"])
                    if params.get("repaint"):
                        seq, unacked = params["seq"], 0
                        drawn += data
                        continue
                    if params["seq"] <= seq:
                        dropped += 1
                        continue
                    seq = params["seq"]
                    drawn += data
                    unacked += len(data)
                    if unacked >= ACK_EVERY:
                        await client.call("terminal.ack", {"terminalId": tid, "bytes": unacked})
                        unacked = 0
                await asyncio.sleep(0.005)
            assert dropped == 0
            await client.ok("terminal.close", {"terminalId": tid})
        finally:
            if client is not None:
                await client.stop()
            await daemon.stop()

