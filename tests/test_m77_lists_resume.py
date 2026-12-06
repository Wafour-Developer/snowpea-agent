"""M77: the sidebar's lists come quickly and always; a long session resumes quickly.

Each test here failed on the code before M77:

- concurrent ``external.list`` calls each ran their own CLI discovery
  (``--version``, ``auth status``, ``--help``): every open project after a
  reconnect, times four CLIs, on a loaded machine past the 8 s bound — and the
  answer was then an empty list the client took as final;
- an expired discovery (after 60 s) made the next listing wait for it again;
- a CLI left out for being slow was not named, so nothing asked again;
- every listed row's liveness check ran one after another;
- ``external.clis`` found the four CLIs one after another;
- ``session.resume`` replayed every streaming fragment (200 000+ events,
  tens of MB, for the longest sessions on a real machine).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiohttp
import pytest_asyncio
from _external_adapter import FakeClaudeAdapter
from _support import connect, env_vars, make_daemon
from test_external_manager import Env, _manager_with, until

from snowpea_core.external.base import SessionInfo
from snowpea_core.external.manager import ExternalManager
from snowpea_core.external.registry import AdapterRegistry
from snowpea_core.server.app_server import Daemon
from snowpea_core.server.protocol import CAPABILITIES, SessionResumeParams


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    setup = Env(tmp_path)
    with env_vars(FAKE_CLI_LOG=str(setup.log), FAKE_CLI_SCENARIO=None,
                  FAKE_CLI_SCENARIO_FILE=None):
        await setup.manager.start()
        try:
            yield setup
        finally:
            await setup.manager.shutdown()


class _Counting(FakeClaudeAdapter):
    """A CLI whose discovery is slow and counted, with ``rows`` stored sessions."""

    def __init__(self, found: Any, *, cli: str = "codex", discover_sec: float = 0.0,
                 liveness_sec: float = 0.0, rows: list[SessionInfo] | None = None) -> None:
        super().__init__()
        self.id = cli
        self.title = f"{cli} (counting fake)"
        self.found = found
        self.discover_sec = discover_sec
        self.liveness_sec = liveness_sec
        self.rows = rows or []
        self.discoveries = 0

    async def discover(self, path_override: str | None = None) -> Any:
        self.discoveries += 1
        await asyncio.sleep(self.discover_sec)
        return self.found

    async def list_sessions(self, roots: Any, *, limit: int, before: str | None = None) -> Any:
        return list(self.rows[:limit])

    async def liveness(self, info: Any, *, own_pids: set[int]) -> Any:
        await asyncio.sleep(self.liveness_sec)
        return await super().liveness(info, own_pids=own_pids)


def _rows(env: Env, count: int) -> list[SessionInfo]:
    return [
        SessionInfo(id=f"00000000-0000-4000-8000-{n:012d}", cwd=str(env.project),
                    title=f"row {n}", updated_at=f"2026-12-01T00:00:{n:02d}Z")
        for n in range(count)
    ]


async def test_concurrent_lists_share_one_discovery(env: Env) -> None:
    found = await env.manager.discover("claude")
    slow = _Counting(found, discover_sec=0.2)
    manager = _manager_with(env, slow)
    manager.list_cli_timeout = 5.0
    try:
        await asyncio.gather(*(manager.list_sessions(cwd=str(env.project)) for _ in range(6)))
        assert slow.discoveries == 1
    finally:
        await manager.shutdown()


async def test_an_expired_discovery_answers_now_and_refreshes_behind(env: Env) -> None:
    found = await env.manager.discover("claude")
    slow = _Counting(found, discover_sec=1.0, rows=_rows(env, 2))
    manager = _manager_with(env, slow)
    manager.list_cli_timeout = 5.0
    try:
        await manager.list_sessions(cwd=str(env.project))
        assert slow.discoveries == 1
        stamp, override, cached = manager._discovery["codex"]
        manager._discovery["codex"] = (stamp - 3600, override, cached)  # long expired
        started = time.monotonic()
        result = await manager.list_sessions(cwd=str(env.project))
        assert time.monotonic() - started < 0.5
        assert len(result["sessions"]) == 2
        await until(lambda: slow.discoveries == 2 and not manager._discoveries)
        assert time.monotonic() - manager._discovery["codex"][0] < 5
    finally:
        await manager.shutdown()


async def test_a_cli_left_out_for_being_slow_is_named_pending(env: Env) -> None:
    found = await env.manager.discover("claude")
    manager = _manager_with(env, FakeClaudeAdapter(), _Counting(found, discover_sec=30))
    try:
        result = await manager.list_sessions(cwd=str(env.project))
        assert result["pending"] == ["codex"]
        alone = await manager.list_sessions(cwd=str(env.project), clis=["codex"])
        assert alone["sessions"] == [] and alone["pending"] == ["codex"]
        settled = await manager.list_sessions(cwd=str(env.project), clis=["claude"])
        assert settled["pending"] == []
    finally:
        await manager.shutdown()


async def test_a_page_of_liveness_checks_shares_one_bound(env: Env) -> None:
    found = await env.manager.discover("claude")
    hanging = _Counting(found, liveness_sec=30, rows=_rows(env, 10))
    manager = _manager_with(env, hanging)
    manager.list_liveness_timeout = 0.3
    manager.list_liveness_budget = 0.5
    try:
        started = time.monotonic()
        result = await manager.list_sessions(cwd=str(env.project))
        took = time.monotonic() - started
        assert len(result["sessions"]) == 10
        assert all(row["host"] == "none" for row in result["sessions"])
        # Each row on its own bound this was 10 x 0.3 s.
        assert took < 1.5
    finally:
        await manager.shutdown()


async def test_clis_finds_the_four_side_by_side(env: Env) -> None:
    found = await env.manager.discover("claude")
    adapters = [_Counting(found, cli=cli, discover_sec=0.4) for cli in ("codex", "agy", "cursor")]
    manager = ExternalManager(
        home=env.home, settings=lambda: env.settings, hub=env.hub,
        approvals=env.approvals, registry=AdapterRegistry(list(adapters)),
        roots=env._roots, poll_interval=0.1, sweep_interval=3600,
    )
    try:
        started = time.monotonic()
        rows = await manager.clis(refresh=True)
        took = time.monotonic() - started
        assert [row["id"] for row in rows] == ["claude", "codex", "agy", "cursor"]
        assert took < 1.0  # one after another: 3 x 0.4 s
        assert [adapter.discoveries for adapter in adapters] == [1, 1, 1]
    finally:
        await manager.shutdown()


# -- session.resume {coalesce} ---------------------------------------------------------


def _ev(seq: int, kind: str, text: str | None = None, *, turn: str | None = "t1",
        step: int | None = 1, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = dict(extra)
    if text is not None:
        payload["text"] = text
    return {"sessionId": "s", "seq": seq, "kind": kind, "payload": payload,
            "ts": f"2026-12-01T00:00:{seq:02d}Z", "turnId": turn, "step": step}


def test_coalesce_folds_runs_and_keeps_everything_else() -> None:
    from snowpea_core.session.replay import coalesce_events

    events = [
        _ev(1, "turn.started", turn="t1", step=0),
        _ev(2, "message.reasoning", "th", chars=2),
        _ev(3, "message.reasoning", "ink", chars=5),
        _ev(4, "message.delta", "Hel"),
        _ev(5, "message.delta", "lo"),
        _ev(6, "tool.call", name="x"),
        _ev(7, "message.delta", " again"),
        _ev(8, "message.delta", "!", step=2),
        _ev(9, "step.done", "Hello again"),
        _ev(10, "turn.done"),
    ]
    out = coalesce_events(events)
    assert [(e["seq"], e["kind"]) for e in out] == [
        (1, "turn.started"), (3, "message.reasoning"), (5, "message.delta"), (6, "tool.call"),
        (7, "message.delta"), (8, "message.delta"), (9, "step.done"), (10, "turn.done"),
    ]
    assert out[1]["payload"] == {"text": "think", "chars": 5}
    assert out[2]["payload"] == {"text": "Hello"} and out[2]["ts"] == events[4]["ts"]
    # The input is left as it was.
    assert events[4]["payload"] == {"text": "lo"}
    # Joined text is the same as folding every fragment.
    assert "".join(e["payload"]["text"] for e in out if e["kind"] == "message.delta") == \
        "".join(e["payload"]["text"] for e in events if e["kind"] == "message.delta")


def test_coalesce_leaves_the_running_turn_and_a_trailing_run_alone() -> None:
    from snowpea_core.session.replay import coalesce_events

    events = [
        _ev(1, "message.delta", "a", turn="t1"), _ev(2, "message.delta", "b", turn="t1"),
        _ev(3, "turn.done", turn="t1"),
        _ev(4, "turn.started", turn="t2", step=0),
        _ev(5, "message.delta", "c", turn="t2"), _ev(6, "message.delta", "d", turn="t2"),
        _ev(7, "tool.call", turn="t2"),
    ]
    out = coalesce_events(events, open_turn="t2")
    assert [e["seq"] for e in out] == [2, 3, 4, 5, 6, 7]
    trailing = [_ev(1, "message.delta", "a"), _ev(2, "message.delta", "b")]
    assert [e["seq"] for e in coalesce_events(trailing)] == [1, 2]


def test_resume_coalesce_is_advertised_and_optional() -> None:
    assert "resumeCoalesce" in CAPABILITIES and "externalListPending" in CAPABILITIES
    assert SessionResumeParams.model_validate({"sessionId": "s"}).coalesce is False
    assert SessionResumeParams.model_validate({"sessionId": "s", "coalesce": True}).coalesce


@pytest_asyncio.fixture
async def daemon(tmp_path: Path) -> AsyncIterator[Daemon]:
    instance = await make_daemon(tmp_path / "home")
    try:
        yield instance
    finally:
        await instance.stop()


async def test_resume_with_coalesce_sends_one_event_per_run(
    daemon: Daemon, tmp_path: Path
) -> None:
    core = daemon.core
    assert core is not None
    workdir = tmp_path / "w"
    workdir.mkdir()
    session = await core.sessions.create(workdir, mode="accept")
    for n in range(300):
        await core.hub.emit(session.id, "message.delta", {"text": f"{n},"})
    await core.hub.emit(session.id, "message.done", {"text": "done"})
    async with aiohttp.ClientSession() as http:
        client = await connect(http, daemon)
        try:
            full = await client.ok("session.resume", {"sessionId": session.id})
            small = await client.ok("session.resume", {"sessionId": session.id, "coalesce": True})
        finally:
            await client.stop()

    def text(events: list[dict[str, Any]]) -> str:
        return "".join(e["payload"]["text"] for e in events if e["kind"] == "message.delta")

    assert len([e for e in full["events"] if e["kind"] == "message.delta"]) == 300
    deltas = [e for e in small["events"] if e["kind"] == "message.delta"]
    assert len(deltas) == 1
    assert text(small["events"]) == text(full["events"])
    assert small["events"][-1]["seq"] == full["events"][-1]["seq"]
