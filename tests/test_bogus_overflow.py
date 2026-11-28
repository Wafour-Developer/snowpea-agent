"""A server reporting context (0) must not compact away the conversation."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from _support import env_vars

from snowpea_core.agent import loop as agent_loop
from snowpea_core.providers.base import ChatMessage, ProviderError, StreamEvent, Usage
from snowpea_core.server.app_server import Daemon
from snowpea_core.session import compaction
from snowpea_core.session.session import Session

CONTEXT_ZERO = (
    "HTTP 400: prompt (39057 tokens) + max tokens (16384) exceeds the context (0); "
    "requests are never truncated"
)
OVERFLOW_32K = (
    "HTTP 400: prompt (40000 tokens) + max tokens (16384) exceeds the context (32768)"
)


def test_implausible_when_the_window_is_zero(tmp_path: Path) -> None:
    session = Session(id="s0", workdir=tmp_path)
    exc = ProviderError("provider_error", CONTEXT_ZERO)
    assert agent_loop.implausible_overflow_window(session, exc)


def test_plausible_overflow_still_compacts(tmp_path: Path) -> None:
    session = Session(id="s1", workdir=tmp_path)
    exc = ProviderError("provider_error", OVERFLOW_32K)
    assert not agent_loop.implausible_overflow_window(session, exc)


@pytest_asyncio.fixture
async def daemon(tmp_path: Path) -> AsyncIterator[Daemon]:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    with env_vars(SNOWPEA_PROVIDER=None):
        instance = Daemon(port=0, home=home)
        await instance.start()
        try:
            yield instance
        finally:
            await instance.stop()


class _Events:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if method == "session.event":
            self.events.append((params["kind"], params["payload"]))

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [payload for k, payload in self.events if k == kind]


class _BogusOnce:
    vendor = "local"
    model = "deep"
    supports_thinking_option = True
    preset = None

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, messages: list[Any], tools: list[Any], **_: Any) -> Any:
        self.calls += 1
        if self.calls == 1:
            raise ProviderError("provider_error", CONTEXT_ZERO)
        yield StreamEvent(kind="text_delta", text="recovered")
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=100, output_tokens=3))
        yield StreamEvent(kind="done", stop_reason="end_turn")


class _BogusAlways:
    vendor = "local"
    model = "deep"
    supports_thinking_option = True
    preset = None

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, messages: list[Any], tools: list[Any], **_: Any) -> Any:
        self.calls += 1
        raise ProviderError("provider_error", CONTEXT_ZERO)
        yield  # pragma: no cover


class _Overflow32K:
    vendor = "local"
    model = "big"
    supports_thinking_option = True
    preset = None

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, messages: list[Any], tools: list[Any], **_: Any) -> Any:
        self.calls += 1
        if self.calls == 1:
            raise ProviderError("provider_error", OVERFLOW_32K)
        yield StreamEvent(kind="text_delta", text=f"ok after compact {self.calls}")
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=500, output_tokens=4))
        yield StreamEvent(kind="done", stop_reason="end_turn")


async def test_context_zero_once_then_success(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _BogusOnce()
    core = daemon.core
    assert core is not None
    monkeypatch.setattr(core.providers, "get", lambda *a, **k: provider)
    monkeypatch.setattr(agent_loop, "BOGUS_OVERFLOW_BACKOFF_SEC", (0.0,))
    work = tmp_path / "w"
    work.mkdir()
    session = await core.sessions.create(work, mode="auto", provider="local")
    for n in range(20):
        session.history.append(ChatMessage(role="user", content=f"u{n}"))
        session.history.append(ChatMessage(role="assistant", content=f"a{n}"))
    before = len(session.history.messages)
    sink = _Events()
    core.hub.subscribe(sink, session.id)

    await agent_loop.run_turn(core, session, "continue")

    assert len(session.history.messages) >= before
    assert not sink.of("compaction")
    assert sink.of("provider.retry")
    assert [p["reason"] for p in sink.of("turn.done")] == ["complete"]
    assert provider.calls == 2


async def test_context_zero_persists(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _BogusAlways()
    core = daemon.core
    assert core is not None
    monkeypatch.setattr(core.providers, "get", lambda *a, **k: provider)
    monkeypatch.setattr(agent_loop, "BOGUS_OVERFLOW_BACKOFF_SEC", (0.0, 0.0))
    work = tmp_path / "w"
    work.mkdir()
    session = await core.sessions.create(work, mode="auto", provider="local")
    for n in range(10):
        session.history.append(ChatMessage(role="user", content=f"u{n}"))
    before = len(session.history.messages)
    sink = _Events()
    core.hub.subscribe(sink, session.id)

    await agent_loop.run_turn(core, session, "go")

    kept = [m.content for m in session.history.messages[:before]]
    assert kept == [f"u{n}" for n in range(before)]
    assert not sink.of("compaction")
    assert [p["code"] for p in sink.of("error")] == [agent_loop.MODEL_SERVER_UNAVAILABLE]
    assert [p["reason"] for p in sink.of("turn.done")] == ["error"]


async def test_a_plausible_overflow_still_compacts(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _Overflow32K()
    core = daemon.core
    assert core is not None
    monkeypatch.setattr(core.providers, "get", lambda *a, **k: provider)

    async def fake_summary(*_: Any, **__: Any) -> str:
        return "earlier work summary"

    monkeypatch.setattr(compaction, "summarise", fake_summary)
    work = tmp_path / "w"
    work.mkdir()
    session = await core.sessions.create(work, mode="auto", provider="local")
    for n in range(30):
        session.history.append(ChatMessage(role="user", content=f"question {n} " * 30))
        session.history.append(ChatMessage(role="assistant", content=f"reply {n}"))
    sink = _Events()
    core.hub.subscribe(sink, session.id)

    await agent_loop.run_turn(core, session, "one more")

    assert sink.of("compaction")
    assert [p["reason"] for p in sink.of("turn.done")] == ["complete"]
    assert provider.calls >= 2


async def test_auto_overflow_compaction_aborts_when_summary_fails(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _Overflow32K()
    core = daemon.core
    assert core is not None
    monkeypatch.setattr(core.providers, "get", lambda *a, **k: provider)

    async def broken_summary(*_: Any, **__: Any) -> str:
        raise ProviderError("provider_error", "server down")

    monkeypatch.setattr(compaction, "summarise", broken_summary)
    work = tmp_path / "w"
    work.mkdir()
    session = await core.sessions.create(work, mode="auto", provider="local")
    for n in range(30):
        session.history.append(ChatMessage(role="user", content=f"q {n} " * 40))
        session.history.append(ChatMessage(role="assistant", content=f"a {n}"))
    before = list(session.history.messages)
    sink = _Events()
    core.hub.subscribe(sink, session.id)

    await agent_loop.run_turn(core, session, "continue")

    assert [m.content for m in session.history.messages[: len(before)]] == [
        m.content for m in before
    ]
    shrunk = [
        p for k, p in sink.events if k == "compaction" and p.get("after", 0) < p.get("before", 1)
    ]
    assert not shrunk
    assert [p["reason"] for p in sink.of("turn.done")] == ["error"]


async def test_threshold_auto_compaction_leaves_history_when_summary_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from snowpea_core.config.settings import Settings
    from snowpea_core.session.session import Session

    settings = Settings()
    async def _emit(*_a: Any, **_k: Any) -> None:
        return None

    core = SimpleNamespace(
        settings=settings,
        providers=SimpleNamespace(
            default_vendor=lambda: "local",
            max_tokens_for=lambda *a, **k: 1024,
        ),
        hub=SimpleNamespace(emit_event=_emit),
        tools=SimpleNamespace(specs=lambda *a, **k: []),
    )
    session = Session(id="s-th", workdir=tmp_path)
    session.provider = "local"
    session.context_window = 10_000
    for n in range(40):
        session.history.append(ChatMessage(role="user", content=f"msg {n} " * 50))
        session.history.append(ChatMessage(role="assistant", content=f"ok {n}"))
    before_len = len(session.history.messages)

    async def broken_summary(*_: Any, **__: Any) -> str:
        raise ProviderError("provider_error", "down")

    monkeypatch.setattr(compaction, "summarise", broken_summary)
    state = compaction.ContextState(used=9000, window=10_000, estimated=False)
    assert compaction.should_auto_compact(core, session, state)  # type: ignore[arg-type]

    result = await compaction.compact_session(core, session, auto=True)  # type: ignore[arg-type]
    assert not result.compacted
    assert len(session.history.messages) == before_len