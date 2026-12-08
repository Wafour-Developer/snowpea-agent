"""RPCs during a daemon stop (field report 2026-12-08).

During an auto-update restart a ``job.list`` reached the closed job store and
came back ``internal`` (``sqlite3.ProgrammingError: Cannot operate on a closed
database``).  A request that arrives once the stop began, or is caught by it,
is refused with the retryable ``daemon_shutting_down``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiohttp
from _support import connect, make_daemon

from snowpea_core.server import errors


def _code(frame: dict[str, Any]) -> str | None:
    error = frame.get("error") or {}
    return (error.get("data") or {}).get("code")


async def test_a_request_after_the_stop_began_is_refused_as_retryable(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        async with aiohttp.ClientSession() as http:
            client = await connect(http, daemon)
            await client.ok("job.list")
            daemon.core.stopping = True
            frame = await client.call("job.list")
            assert _code(frame) == errors.DAEMON_SHUTTING_DOWN
            assert frame["error"]["data"]["details"]["retryable"] is True
            daemon.core.stopping = False
    finally:
        await daemon.stop()


async def test_a_request_caught_by_a_closing_store_is_not_an_internal_error(
    tmp_path: Path,
) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        scheduler = daemon.core.scheduler
        original = scheduler.list

        async def list_while_stopping() -> Any:
            # The stop begins while the handler runs: the store closes under it.
            daemon.core.stopping = True
            scheduler.store.close()
            return await original()

        scheduler.list = list_while_stopping  # type: ignore[method-assign]
        async with aiohttp.ClientSession() as http:
            client = await connect(http, daemon)
            frame = await client.call("job.list")
            assert _code(frame) == errors.DAEMON_SHUTTING_DOWN, frame
    finally:
        daemon.core.stopping = False
        await daemon.stop()
