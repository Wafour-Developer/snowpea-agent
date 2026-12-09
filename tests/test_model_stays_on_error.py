"""A failing model stops the turn; the session never moves to another model.

Owner report (2026-12-09): "while using GLM, an error switches the session to
the top model in the list".  The rule: when the model the session chose fails
(after the same-model retries for a transient error, a timeout included), the
turn stops with an error that names the model, and the session keeps its
model.  The person decides what happens next.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from _support import Recorder, make_daemon

from snowpea_core.agent import loop as agent_loop
from snowpea_core.agent.subagent import SubagentResult, get_manager, is_incomplete
from snowpea_core.providers.base import ChatMessage, ProviderError, StreamEvent, ToolCall

TIMEOUT = 20.0

SETTINGS: dict[str, Any] = {
    "providers": {
        # The "top" model: listed first and the configured default.
        "default": "local",
        "local": {"base_url": "http://127.0.0.1:9/v1", "model": "top-model"},
        "glm53": {"base_url": "http://127.0.0.1:9/v1", "model": "glm-5.3-flash"},
    },
}


class _Scripted:
    """One provider per (vendor, model); fails while ``failures`` has entries.

    ``tool_first``: the first call answers with one ``glob`` tool call, so the
    turn has used a round before its model fails.
    """

    def __init__(
        self, vendor: str, model: str, failures: list[str], *, tool_first: bool = False
    ) -> None:
        self.vendor = vendor
        self.model = model
        self.failures = failures
        self.tool_first = tool_first
        self.calls = 0

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        self.calls += 1
        if self.tool_first:
            self.tool_first = False
            yield StreamEvent(
                kind="tool_call",
                tool_call=ToolCall(
                    id=f"call-{self.calls}", name="glob", arguments={"pattern": "*"}
                ),
            )
            yield StreamEvent(kind="done", stop_reason="tool_use")
            return
        if self.failures:
            raise ProviderError("internal", f"{self.vendor} ({self.model}): {self.failures.pop(0)}")
        yield StreamEvent(kind="text_delta", text=f"answered by {self.vendor}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


async def _setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failures: list[str],
    *,
    tool_first: bool = False,
) -> Any:
    monkeypatch.setattr(agent_loop, "PROVIDER_RETRY_BASE_SEC", 0.001)
    daemon = await make_daemon(tmp_path / "home", SETTINGS)
    core = daemon.core
    assert core is not None
    built: list[tuple[str | None, str | None]] = []
    providers: dict[tuple[str, str], _Scripted] = {}

    def get(vendor: str | None = None, model: str | None = None) -> _Scripted:
        built.append((vendor, model))
        name = vendor or core.providers.default_vendor()
        resolved = core.providers.model_for(name, model)
        key = (name, resolved)
        if key not in providers:
            glm = name == "glm53"
            providers[key] = _Scripted(
                name, resolved, failures if glm else [], tool_first=tool_first and glm
            )
        elif tool_first and name == "glm53":
            # Every child session builds its own provider: each one runs a round first.
            providers[key].tool_first = True
        return providers[key]

    core.providers.get = get  # type: ignore[assignment]
    workdir = tmp_path / "w"
    workdir.mkdir()
    session = await core.sessions.create(workdir, mode="auto")
    await core.sessions.set_model(session, "glm53:glm-5.3-flash")
    recorder = Recorder()
    core.hub.subscribe(recorder, session.id)
    return daemon, core, session, recorder, built, providers


async def _turn(core: Any, session: Any, text: str) -> None:
    agent_loop.start_turn(core, session, text)
    assert session.turn_task is not None
    await asyncio.wait_for(session.turn_task, timeout=TIMEOUT)


@pytest.mark.parametrize(
    "failures",
    [
        ["HTTP 503: busy"] * 8,  # a 5xx after every retry
        ["ReadTimeout: "] * 8,  # a timeout (silent server)
        ["HTTP 400: bad request"],  # a refusal
        ["HTTP 429: rate limit reached"] * 8,
    ],
    ids=["5xx", "timeout", "400", "429"],
)
async def test_a_failing_model_stops_the_turn_and_keeps_the_session_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failures: list[str]
) -> None:
    daemon, core, session, recorder, built, providers = await _setup(
        tmp_path, monkeypatch, list(failures)
    )
    try:
        await _turn(core, session, "hello")
        assert recorder.of_kind("turn.done")[-1]["payload"]["reason"] == "error"
        message = recorder.of_kind("error")[-1]["payload"]["message"]
        assert "glm-5.3-flash" in message
        # Nothing but the chosen model was ever asked.
        assert all(vendor == "glm53" for (vendor, _m) in providers), providers
        assert providers[("glm53", "glm-5.3-flash")].calls >= 1
        assert (session.provider, session.model) == ("glm53", "glm-5.3-flash")
        assert not recorder.of_kind("model.changed")
        # The next turn goes to the same model again.
        failures_left = providers[("glm53", "glm-5.3-flash")].failures
        failures_left.clear()
        await _turn(core, session, "again")
        assert recorder.of_kind("turn.done")[-1]["payload"]["reason"] == "complete"
        assert set(providers) == {("glm53", "glm-5.3-flash")}
        assert (session.provider, session.model) == ("glm53", "glm-5.3-flash")
    finally:
        await daemon.stop()


async def test_a_turn_whose_model_failed_is_marked_and_the_next_turn_clears_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    daemon, core, session, _recorder, _built, providers = await _setup(
        tmp_path, monkeypatch, ["ReadTimeout: "] * 8
    )
    try:
        await _turn(core, session, "hello")
        assert session.provider_failure and "glm-5.3-flash" in session.provider_failure
        providers[("glm53", "glm-5.3-flash")].failures.clear()
        await _turn(core, session, "again")
        assert session.provider_failure is None
    finally:
        await daemon.stop()


def test_a_child_whose_model_failed_is_not_incomplete() -> None:
    ran = {
        "agent_id": "a-1",
        "ok": False,
        "summary": "",
        "reason": "error",
        "error": "glm53 (glm-5.3-flash): HTTP 503: busy",
        "rounds_used": 2,
        "last_calls": ['glob {"pattern": "*"}'],
    }
    # A child that ran and failed for another reason is still re-issued …
    assert is_incomplete(SubagentResult(**ran)) is True
    # … but one whose model failed stops: no second round of retries.
    assert is_incomplete(SubagentResult(**ran, model_failed=True)) is False


@pytest.mark.parametrize(
    "failures",
    [["HTTP 503: busy"] * 20, ["ReadTimeout: "] * 20],
    ids=["5xx", "timeout"],
)
async def test_a_delegation_whose_model_fails_stops_on_that_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failures: list[str]
) -> None:
    """The child inherits glm53, runs a round, then its model fails: one attempt only."""
    daemon, core, parent, _recorder, _built, providers = await _setup(
        tmp_path, monkeypatch, list(failures), tool_first=True
    )
    try:
        core.settings.agents.incompleteRetries = 2
        everything = Recorder()
        core.hub.subscribe(everything, None)
        result = await asyncio.wait_for(
            get_manager(core).run(parent, "survey the folder"), timeout=TIMEOUT
        )
        spawns = [e for e in everything.events if e["kind"] == "subagent.spawn"]
        assert len(spawns) == 1, "a child whose model failed must not be re-issued"
        assert result.reason == "error"
        assert result.model_failed is True
        assert result.error and "glm-5.3-flash" in result.error
        # Only the chosen model was ever asked; nothing moved to the default one.
        assert set(providers) == {("glm53", "glm-5.3-flash")}
        assert (parent.provider, parent.model) == ("glm53", "glm-5.3-flash")
    finally:
        await daemon.stop()


async def test_jarvis_keeps_the_persons_model_until_jarvis_model_changes(
    tmp_path: Path,
) -> None:
    """A jarvis.* edit other than jarvis.model, or a restart, keeps the person's pin."""
    home = tmp_path / "home"
    settings = {
        **SETTINGS,
        "models": {"profiles": {"fast": {"provider": "local", "model": "fast-model"}}},
        "jarvis": {"enabled": True, "folder": str(tmp_path / "JarvisFolder")},
    }
    daemon = await make_daemon(home, settings)
    try:
        core = daemon.core
        jarvis = core.jarvis.session()
        assert jarvis is not None
        await core.sessions.set_model(jarvis, "glm53:glm-5.3-flash")
        # An unrelated Jarvis setting changes.
        core.settings.jarvis.stallMinutes = 30
        await core.jarvis.apply_settings()
        assert (jarvis.provider, jarvis.model) == ("glm53", "glm-5.3-flash")
        # jarvis.model itself changes: that one is applied.
        core.settings.jarvis.model = "fast"
        await core.jarvis.apply_settings()
        assert (jarvis.provider, jarvis.model) == ("local", "fast-model")
        # The person's later pick holds again across unrelated edits.
        await core.sessions.set_model(jarvis, "glm53:glm-5.3-flash")
        core.settings.jarvis.stallMinutes = 31
        await core.jarvis.apply_settings()
        assert (jarvis.provider, jarvis.model) == ("glm53", "glm-5.3-flash")
        session_id = jarvis.id
        core.settings.jarvis.model = None
        core.settings.save(core.paths)
    finally:
        await daemon.stop()
    # A restart with jarvis.model unset does not clear the stored pin either.
    daemon = await make_daemon(home)
    try:
        core = daemon.core
        jarvis = core.jarvis.session()
        assert jarvis is not None and jarvis.id == session_id
        assert (jarvis.provider, jarvis.model) == ("glm53", "glm-5.3-flash")
    finally:
        await daemon.stop()
