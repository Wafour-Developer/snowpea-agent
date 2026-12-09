"""1.83.0 / CORE-context-window: repair bogus bounds, RPC control, model-change refresh."""

from __future__ import annotations

import copy
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, make_daemon

from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.providers import context_windows
from snowpea_core.providers.registry import ProviderRegistry
from snowpea_core.server.app_server import Daemon
from snowpea_core.server.errors import RpcError
from snowpea_core.server.person_gate import method_refusal
from snowpea_core.server.protocol import CAPABILITIES, PROTOCOL_VERSION

LOCAL = {"providers": {"local": {"base_url": "http://gw.example/v1", "model": "deepseek-chat"}}}


@pytest_asyncio.fixture
async def daemon(tmp_path: Path) -> AsyncIterator[Daemon]:
    instance = await make_daemon(tmp_path / "home-daemon")
    try:
        yield instance
    finally:
        await instance.stop()


@pytest.fixture
def registry(tmp_path: Path) -> ProviderRegistry:
    context_windows.cache_clear()
    paths = Paths.create(tmp_path / "home")
    reg = ProviderRegistry(Settings.model_validate(copy.deepcopy(LOCAL)), paths)
    yield reg
    context_windows.cache_clear()
    context_windows.bind_store(None)


def test_protocol_bump_and_capability() -> None:
    assert PROTOCOL_VERSION == "1.86.0"
    assert "contextWindowControl" in CAPABILITIES


def test_bogus_upper_bound_is_dropped_on_load(tmp_path: Path) -> None:
    context_windows.cache_clear()
    context_windows._ERROR_WINDOWS.clear()
    context_windows._BOUNDS.clear()
    context_windows._STORE["loaded"] = False
    paths = Paths.create(tmp_path / "home")
    cache = paths.cache_dir / "context-bounds.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    key = json.dumps(["local", "http://gw.example/v1", "deepseek-chat"])
    cache.write_text(
        json.dumps(
            {
                "models": {
                    key: {"error": None, "lower": 40_000, "upper": 13_269},
                }
            }
        ),
        encoding="utf-8",
    )
    reg = ProviderRegistry(Settings.model_validate(copy.deepcopy(LOCAL)), paths)
    assert reg.window_info("local", "deepseek-chat").upper is None
    on_disk = json.loads(cache.read_text(encoding="utf-8"))
    assert on_disk["models"][key]["upper"] is None
    context_windows.bind_store(None)


def test_bogus_error_window_is_dropped_on_load(tmp_path: Path) -> None:
    context_windows.cache_clear()
    paths = Paths.create(tmp_path / "home")
    cache = paths.cache_dir / "context-bounds.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    key = json.dumps(["local", "http://gw.example/v1", "deepseek-chat"])
    cache.write_text(
        json.dumps({"models": {key: {"error": 0, "lower": None, "upper": None}}}),
        encoding="utf-8",
    )
    ProviderRegistry(Settings.model_validate(copy.deepcopy(LOCAL)), paths)
    assert context_windows.error_window("local", "http://gw.example/v1", "deepseek-chat") is None
    context_windows.bind_store(None)


def test_reset_clears_bounds_and_error_window(registry: ProviderRegistry) -> None:
    registry.learn_context_window("local", "deepseek-chat", 90_000)
    context_windows.remember_discovered(
        "local", "http://gw.example/v1", "deepseek-chat", 262144
    )
    assert registry.window_info("local", "deepseek-chat").source == "error"

    async def run() -> tuple[Any, bool]:
        return await registry.reset_context_window("local", "deepseek-chat")

    import asyncio

    info, cleared = asyncio.run(run())
    assert cleared is True
    assert info.upper is None
    assert context_windows.error_window("local", "http://gw.example/v1", "deepseek-chat") is None


def test_provider_context_window_rpc_shape(registry: ProviderRegistry) -> None:
    from snowpea_core.server.protocol import ProviderContextWindowParams
    from snowpea_core.server.session_handlers import provider_context_window_handler

    registry.note_prompt_accepted("local", "deepseek-chat", 150_000)
    core = type("C", (), {"providers": registry})()

    async def read():
        return await provider_context_window_handler(
            None, ProviderContextWindowParams(vendor="local", model="deepseek-chat"), core
        )

    import asyncio

    result = asyncio.run(read())
    assert result.contextWindow == 150_000
    assert result.contextWindowSource == "learned"
    assert result.contextWindowBounds is not None
    assert result.contextWindowBounds.lower == 150_000


def test_per_model_override_wins_over_cap_and_learned_bounds(registry: ProviderRegistry) -> None:
    registry.note_prompt_refused("local", "deepseek-chat", 12_000)
    registry.configure("local", {"context_windows": {"deepseek-chat": 262144}})
    info = registry.window_info("local", "deepseek-chat")
    assert (info.window, info.source, info.scope) == (262144, "settings", "model")


@pytest.mark.asyncio
async def test_model_change_emits_context_before_turn(daemon: Daemon, tmp_path: Path) -> None:
    workdir = tmp_path / "project"
    workdir.mkdir()
    async with aiohttp.ClientSession() as http:
        client = await connect(http, daemon)
        try:
            await client.ok(
                "settings.set",
                {
                    "scope": "global",
                    "patch": {
                        "models": {
                            "default": "fast",
                            "profiles": {
                                "fast": {"provider": "anthropic", "model": "claude-sonnet-4-5"},
                                "deep": {"provider": "openai", "model": "gpt-4"},
                            },
                        }
                    },
                },
            )
            created = await client.ok("session.create", {"workdir": str(workdir)})
            session_id = str(created["sessionId"])
            client.events.clear()

            await client.ok("session.setModel", {"sessionId": session_id, "model": "deep"})
            kinds = [event["kind"] for event in client.events]
            assert "model.changed" in kinds and "context" in kinds
            assert kinds.index("context") > kinds.index("model.changed")
            ctx = next(e for e in client.events if e["kind"] == "context")
            assert ctx["payload"]["window"] == 8192
            assert ctx["payload"]["model"] == "gpt-4"
        finally:
            await client.stop()


def test_settings_set_accepts_local_per_model_override(tmp_path: Path) -> None:
    from snowpea_core.server.app_server import _persist_provider

    context_windows.cache_clear()
    paths = Paths.create(tmp_path / "home")
    settings = Settings.model_validate(copy.deepcopy(LOCAL))

    async def noop(*_args: object, **_kwargs: object) -> None:
        return None

    core: Any = type(
        "C",
        (),
        {
            "settings": settings,
            "paths": paths,
            "providers": ProviderRegistry(settings, paths),
            "mark_settings_saved": lambda *_a, **_k: None,
            "notify_settings_changed": noop,
        },
    )()

    async def set_window() -> None:
        await _persist_provider(core, "local", {"context_windows": {"deepseek-chat": 262144}})

    import asyncio

    asyncio.run(set_window())
    info = core.providers.window_info("local", "deepseek-chat")
    assert (info.window, info.source) == (262144, "settings")
    context_windows.bind_store(None)


def test_context_window_methods_are_local_person_only() -> None:
    from snowpea_core.server import settings_gate

    assert "provider.contextWindow" in settings_gate.REMOTE_LOGIN_LOCAL_ONLY
    assert "provider.resetContextWindow" in settings_gate.REMOTE_LOGIN_LOCAL_ONLY
    remote = type(
        "C",
        (),
        {"client_kind": "web", "remote_login": True, "authenticated": True, "closed": False},
    )()
    with pytest.raises(RpcError):
        method_refusal("provider.resetContextWindow", remote)


def _browser_conn(*, version: str = "0.3.0", actor: str | None = None) -> Any:
    return type(
        "C",
        (),
        {
            "client_kind": "browser",
            "remote_login": False,
            "authenticated": True,
            "closed": False,
            "client_version": version,
            "client_id": "browser-1",
        },
    )()


def _gates_pass(method: str, conn: Any, params: dict[str, Any] | None = None) -> None:
    from snowpea_core.server import settings_gate

    params = params or {}
    method_refusal(method, conn)
    settings_gate.browser_method_refusal(method, params, conn, None)
    settings_gate.kind_method_refusal(method, params, conn, None)


def test_browser_may_read_provider_context_window() -> None:
    from snowpea_core.server.person_gate import BROWSER_READABLE

    assert "provider.contextWindow" in BROWSER_READABLE
    for conn in (_browser_conn(), _browser_conn(version="0.2.0")):
        _gates_pass("provider.contextWindow", conn)


def test_browser_reset_context_window_needs_actor_person() -> None:
    from snowpea_core.server import settings_gate
    from snowpea_core.server.person_gate import BROWSER_JUDGED

    assert "provider.resetContextWindow" in BROWSER_JUDGED
    assert "provider.resetContextWindow" in settings_gate.BROWSER_PERSON_METHODS
    _gates_pass("provider.resetContextWindow", _browser_conn(version="0.2.0"))
    _gates_pass(
        "provider.resetContextWindow",
        _browser_conn(),
        {"actor": "person", "vendor": "local", "model": "m"},
    )
    with pytest.raises(RpcError):
        _gates_pass("provider.resetContextWindow", _browser_conn())


@pytest.mark.parametrize(
    ("kind", "remote"),
    [
        ("web", True),
        ("connector", False),
    ],
    ids=["remote_login", "connector"],
)
def test_context_window_control_stays_off_remote_and_connector(kind: str, remote: bool) -> None:
    from snowpea_core.server import settings_gate

    conn = type(
        "C",
        (),
        {
            "client_kind": kind,
            "remote_login": remote,
            "authenticated": True,
            "closed": False,
            "client_version": "0.3.0",
        },
    )()
    for method in ("provider.contextWindow", "provider.resetContextWindow"):
        with pytest.raises(RpcError):
            method_refusal(method, conn)
        with pytest.raises(RpcError):
            settings_gate.kind_method_refusal(method, {}, conn, None)