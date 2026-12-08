"""``session.events {beforeSeq, coalesce}`` (capability eventsBefore).

A client that opened a long session with ``session.resume {limit}`` pages
backwards from the replay's ``firstSeq``.  Before this, ``session.events`` read
forward from ``afterSeq`` only, so older history could be had only by reading
the log from seq 0 (the 94 MB reply the bounded resume avoids).

Each test here failed on the code before: the ``beforeSeq`` / ``coalesce``
params did not exist (the daemon refuses unknown params), nor did the
capability.
"""

# ruff: noqa: F811  (fixtures imported from the sibling suites are used by name)
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from _support import connect, make_daemon

# Fixtures and helpers of the sibling suites, imported rather than copied.
from test_scale_db import TIMEOUT, _plan, _seed_long, http, query_log  # noqa: F401
from test_security_review2_rpc import KINDS, _client, _code, daemon  # noqa: F401

from snowpea_core.server import protocol
from snowpea_core.session.replay import coalesce_events
from snowpea_core.session.store import Store

pytestmark = pytest.mark.asyncio


def _bare(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in e.items() if v is not None} for e in events]


async def test_the_capability_and_the_wire_are_declared() -> None:
    assert "eventsBefore" in protocol.CAPABILITIES
    assert {"beforeSeq", "coalesce"} <= set(protocol.SessionEventsParams.model_fields)
    assert "firstSeq" in protocol.SessionEventsResult.model_fields


async def test_paging_back_from_first_seq_rebuilds_the_whole_folded_log(
    tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    home = tmp_path / "home"
    _seed_long(home, turns=12)
    store = Store(home / "state.db")
    whole = await store.events_after("s-long", 0)
    store.close()
    full = coalesce_events(whole)
    daemon = await make_daemon(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        tail = await client.ok(
            "session.resume", {"sessionId": "s-long", "afterSeq": 0, "coalesce": True, "limit": 40}
        )
        assert tail["more"] is True
        pages: list[list[dict[str, Any]]] = [tail["events"]]
        before = tail["firstSeq"]
        while True:
            page = await client.ok(
                "session.events",
                {"sessionId": "s-long", "beforeSeq": before, "limit": 25, "coalesce": True},
            )
            assert len(page["events"]) <= 25
            # Strictly older than the page asked below, and in seq order.
            seqs = [e["seq"] for e in page["events"]]
            assert seqs == sorted(seqs) and all(s < before for s in seqs)
            pages.insert(0, page["events"])
            if not page["more"]:
                break
            before = page["firstSeq"]
            assert before is not None
        paged = [event for page in pages for event in page]
        # No run of fragments is cut at a page edge: the pages are the folded log.
        assert _bare(paged) == _bare(full)

        # Without coalesce the pages are the stored events themselves.
        raw = await client.ok(
            "session.events", {"sessionId": "s-long", "beforeSeq": 31, "limit": 5}
        )
        assert [e["seq"] for e in raw["events"]] == [26, 27, 28, 29, 30]
        assert raw["more"] is True and raw["firstSeq"] == 26
        # afterSeq bounds the window from below.
        low = await client.ok(
            "session.events",
            {"sessionId": "s-long", "afterSeq": 27, "beforeSeq": 31, "limit": 5},
        )
        assert [e["seq"] for e in low["events"]] == [28, 29, 30] and low["more"] is False
        # Nothing below the first event.
        none = await client.ok("session.events", {"sessionId": "s-long", "beforeSeq": 1})
        assert none["events"] == [] and none["more"] is False and none["firstSeq"] is None
        # Forward reads are unchanged.
        fwd = await client.ok("session.events", {"sessionId": "s-long", "limit": 3})
        assert [e["seq"] for e in fwd["events"]] == [1, 2, 3] and fwd["firstSeq"] is None
    finally:
        await daemon.stop()


async def test_a_page_reads_only_as_far_back_as_it_reaches(
    tmp_path: Path, http: aiohttp.ClientSession, query_log: list[tuple[str, int, int]]
) -> None:
    home = tmp_path / "home"
    _seed_long(home, turns=40)  # 5 160 stored events
    daemon = await make_daemon(home)
    try:
        client = await connect(http, daemon, timeout=TIMEOUT)
        loop_thread = threading.get_ident()
        query_log.clear()
        page = await client.ok(
            "session.events",
            {"sessionId": "s-long", "beforeSeq": 5000, "limit": 30, "coalesce": True},
        )
        assert len(page["events"]) == 30 and page["more"] is True
        reads = [(sql, thread, rows) for sql, thread, rows in query_log if "FROM events" in sql
                 and "ORDER BY seq DESC LIMIT" in sql]
        assert reads, query_log
        # A few hundred rows of a 5 160-row log, never the whole of it ...
        assert sum(rows for _, _, rows in reads) < 1100, reads
        # ... read on a worker thread, not on the event loop ...
        assert all(thread != loop_thread for _, thread, _ in reads)
        # ... through the (session, seq) index, in descending order.
        plan = _plan(
            home / "state.db",
            "SELECT * FROM events WHERE session_id = ? AND seq > ? AND seq < ? "
            "ORDER BY seq DESC LIMIT ?",
            ("s-long", 0, 5000, 256),
        )
        assert "SEARCH" in plan and "SCAN" not in plan and "TEMP B-TREE" not in plan, plan
    finally:
        await daemon.stop()


async def test_a_task_worker_is_the_persons_only_here_too(
    daemon: Any, http: aiohttp.ClientSession, tmp_path: Path
) -> None:
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE

    folder = tmp_path / "w"
    folder.mkdir()
    worker = await daemon.core.sessions.create(
        workdir=folder, origin_surface=TASK_WORKER_SURFACE, origin_conn=None, kind="scheduled"
    )
    clients = {kind: await _client(http, daemon, kind) for kind in KINDS}
    try:
        params = {"sessionId": worker.id, "beforeSeq": 10_000, "limit": 5}
        for kind in ("browser", "connector"):
            frame = await clients[kind].call("session.events", params)
            assert _code(frame) == "not_found", (kind, frame)
        assert _code(await clients["person"].call("session.events", params)) is None
        # An unknown session is not_found for everyone.
        for kind in KINDS:
            frame = await clients[kind].call(
                "session.events", {"sessionId": "nope", "beforeSeq": 5}
            )
            assert _code(frame) == "not_found", (kind, frame)
    finally:
        for client in clients.values():
            await client.stop()


async def test_the_store_refuses_a_window_without_a_limit(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.db")
    try:
        with pytest.raises(ValueError):
            store.replay_sync("s", 0, before_seq=5)
    finally:
        store.close()

