"""M88: ``terminal.interrupt`` must stop a flooding command in a shell terminal.

A shell terminal gets Ctrl-C (its profile's interrupt key), with a viewer that
draws slowly or one that stopped acking; the shell then takes the next line.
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


async def _connect(http: aiohttp.ClientSession, daemon) -> RpcClient:  # noqa: ANN001
    ws = await http.ws_connect(f"http://127.0.0.1:{daemon.port}/ws", compress=15,
                               max_msg_size=64 * 1024 * 1024)
    client = RpcClient(ws)
    client.start()
    await client.ok("system.hello", {"token": daemon.token, "clientVersion": "test",
                                     "protocolVersion": PROTOCOL_VERSION})
    return client


async def _write(client: RpcClient, tid: str, data: bytes) -> None:
    await client.ok("terminal.write", {"terminalId": tid,
                                       "data": base64.b64encode(data).decode()})


@pytest.mark.parametrize("viewer", ["slow", "stalled"])
async def test_interrupt_stops_a_flood_in_a_shell(
    tmp_path: Path, http: aiohttp.ClientSession, viewer: str
) -> None:
    with env_vars(SHELL="/bin/bash"):
        daemon = await make_daemon(tmp_path / "home")
        client = None
        try:
            client = await _connect(http, daemon)
            created = await client.ok("terminal.create", {"profile": "shell", "noProject": True})
            tid = created["terminal"]["terminalId"]
            if viewer != "none":
                await client.ok("terminal.attach", {"terminalId": tid, "cols": 100, "rows": 30})
            await asyncio.sleep(0.5)
            await _write(client, tid, b"yes\r")
            stop = asyncio.Event()

            async def ack_loop() -> None:
                handled = 0
                while not stop.is_set():
                    frames = client.notifications
                    unacked = 0
                    while handled < len(frames):
                        frame = frames[handled]
                        handled += 1
                        params = frame["params"]
                        if frame["method"] == "terminal.data" and not params.get("repaint"):
                            unacked += len(base64.b64decode(frame["params"]["data"]))
                    if unacked:
                        await client.call("terminal.ack", {"terminalId": tid, "bytes": unacked})
                    # slow: a renderer that draws about 1 MB/s
                    pause = max(0.01, unacked / 1_000_000) if viewer == "slow" else 0.01
                    await asyncio.sleep(pause)

            acker = asyncio.create_task(ack_loop()) if viewer in ("acking", "slow") else None
            await asyncio.sleep(1.5)
            await client.ok("terminal.interrupt", {"terminalId": tid})
            await asyncio.sleep(0.3)
            await _write(client, tid, b"echo AFTER-$((40+2))\r")
            deadline = time.monotonic() + 10
            text = ""
            while time.monotonic() < deadline:
                text = daemon.core.terminals.read(tid)["text"]
                if "AFTER-42" in text:
                    break
                await asyncio.sleep(0.1)
            stop.set()
            if acker is not None:
                await acker
            assert "AFTER-42" in text, f"yes still running after interrupt:\n{text[-400:]}"
            await client.ok("terminal.close", {"terminalId": tid})
        finally:
            if client is not None:
                await client.stop()
            await daemon.stop()
