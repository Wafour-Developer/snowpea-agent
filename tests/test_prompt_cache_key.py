"""OpenAI and the ChatGPT (Codex) backend get the session as ``prompt_cache_key``.

Owner logs (2026-11-24..26, ChatGPT sign-in, gpt-6.2-sol): 433 calls, 24.3 M
input tokens, 25 % of them cached, while the same daemon's local servers —
keyed by ``X-Session-ID`` — cached 87-98 %.  The backend picks a cache machine
by the prompt prefix and ``prompt_cache_key``; with no key one session's rounds
were spread over machines that had never seen their prefix.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from snowpea_core.providers import codex_transport, normalize, routing
from snowpea_core.providers.base import ChatMessage, ToolSpec
from snowpea_core.providers.openai_compat import OpenAICompatProvider
from snowpea_core.providers.presets import PRESETS

MESSAGES = [
    ChatMessage(role="system", content="You are Snowpea."),
    ChatMessage(role="user", content="hello"),
]
TOOL = ToolSpec(name="shell", description="Run.", input_schema={"type": "object"})


def _codex(**kwargs: Any) -> codex_transport.CodexProvider:
    return codex_transport.CodexProvider(
        {"auth_method": "chatgpt", "access_token": "opaque-token", "account_id": "acct_1"},
        model="gpt-5-codex",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200)),
        **kwargs,
    )


def test_codex_request_carries_the_session_as_prompt_cache_key() -> None:
    provider = _codex()
    with routing.for_session("s-abc"):
        body = provider.build_request(MESSAGES, [TOOL])
        headers = provider._headers()  # noqa: SLF001 - the header set is the contract
    assert body["prompt_cache_key"] == "s-abc"
    assert headers["session_id"] == "s-abc"


def test_codex_request_outside_a_session_has_no_key() -> None:
    body = _codex().build_request(MESSAGES, [TOOL])
    assert "prompt_cache_key" not in body
    assert "session_id" not in _codex()._headers()  # noqa: SLF001


def test_codex_explicit_session_id_wins() -> None:
    provider = _codex(session_id="sess-1")
    with routing.for_session("s-other"):
        assert provider.build_request(MESSAGES, [TOOL])["prompt_cache_key"] == "sess-1"


def test_openai_chat_request_carries_the_session_as_prompt_cache_key() -> None:
    with routing.for_session("s-abc"):
        body = normalize.build_openai_request(
            PRESETS["openai"], "gpt-5.6", MESSAGES, [TOOL], max_tokens=100
        )
    assert body["prompt_cache_key"] == "s-abc"


def test_other_vendors_never_get_the_key() -> None:
    with routing.for_session("s-abc"):
        for vendor in ("openrouter", "local", "deepseek", "xai"):
            if vendor not in PRESETS:
                continue
            body = normalize.build_openai_request(
                PRESETS[vendor], "m", MESSAGES, [TOOL], max_tokens=100
            )
            assert "prompt_cache_key" not in body, vendor


def test_openai_preset_behind_a_custom_base_url_sends_no_key() -> None:
    provider = OpenAICompatProvider(
        "openai", api_key="k", model="gpt-5.6", base_url="https://proxy.example/v1"
    )
    with routing.for_session("s-abc"):
        body = normalize.build_openai_request(
            provider.preset, "gpt-5.6", MESSAGES, [TOOL], max_tokens=100
        )
    assert "prompt_cache_key" not in body


async def test_openai_stream_sends_the_key_on_the_wire() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            content=b"data: [DONE]\n\n",
            headers={"content-type": "text/event-stream"},
        )

    provider = OpenAICompatProvider("openai", api_key="k", model="gpt-5.6", vision=False)
    original = provider._client  # noqa: SLF001

    def client() -> httpx.AsyncClient:
        made = original()
        made._transport = httpx.MockTransport(handler)  # noqa: SLF001
        return made

    provider._client = client  # type: ignore[method-assign]  # noqa: SLF001
    with routing.for_session("s-wire"):
        async for _event in provider.stream(MESSAGES, [TOOL], max_tokens=50):
            pass
    assert seen and seen[0]["prompt_cache_key"] == "s-wire"
