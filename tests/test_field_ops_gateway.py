"""Telegram noise from a field report (2026-12-08).

A catch-all Telegram binding (channel_id NULL) whose bound user had never
opened the bot got "chat not found" 1,700 times in a day, and polling logged
126 Bad Gateway failures, each 3 s apart.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest

from snowpea_core.gateway import telegram as telegram_mod
from snowpea_core.gateway.base import InboundMessage
from snowpea_core.gateway.router import GatewayRouter
from snowpea_core.gateway.telegram import MAX_RETRY_DELAY_SEC, TelegramAdapter


def _chat_not_found_router(monkeypatch: pytest.MonkeyPatch, sent: list[str]) -> GatewayRouter:
    async def no_poll(self: TelegramAdapter, on_message: Any) -> None:
        return None

    monkeypatch.setattr(TelegramAdapter, "start", no_poll)
    state = {"found": False}

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "sendMessage":
            sent.append(json.loads(request.content)["chat_id"])
            if not state["found"]:
                return httpx.Response(
                    400, json={"ok": False, "error_code": 400,
                               "description": "Bad Request: chat not found"})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})
        return httpx.Response(200, json={"ok": True, "result": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    def factory(platform: str, ref: str) -> TelegramAdapter:
        return TelegramAdapter("123:ABC", client=client)

    router = GatewayRouter(factory=factory)
    router._test_state = state  # type: ignore[attr-defined]
    return router


async def test_chat_not_found_stops_sending_there_until_the_chat_writes_in(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sent: list[str] = []
    router = _chat_not_found_router(monkeypatch, sent)
    binding = await router.bind(
        "telegram", "telegram", {"new_session": {}}, user_id="4242", persist=False)
    caplog.set_level(logging.INFO, logger="snowpea.gateway")
    chat = router.owner_chat(binding)
    assert chat == "4242"

    for _ in range(6):
        await router.send(binding, chat, "approval needed")

    assert sent == ["4242"], "one try, then nothing more to a chat that does not exist"
    assert router.problem(binding) and "chat not found" in str(router.problem(binding))
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1

    # The person opens the bot and writes: the chat is served again at once.
    router._test_state["found"] = True  # type: ignore[attr-defined]
    await router.handle(binding, InboundMessage(
        platform="telegram", channel_id="4242", user_id="4242", text="",
        callback_data="noop:x", metadata={"chat_type": "private"}))
    assert router.problem(binding) is None
    await router.send(binding, chat, "approval needed")
    assert sent[-1] == "4242" and len(sent) >= 2
    await router.stop()


async def test_bad_gateway_polling_backs_off_and_logs_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html>Bad Gateway</html>")

    adapter = TelegramAdapter(
        "123:ABC", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) >= 10:
            adapter._stopping = True

    monkeypatch.setattr(telegram_mod.asyncio, "sleep", fake_sleep)
    caplog.set_level(logging.DEBUG, logger="snowpea.gateway.telegram")

    async def on_message(message: InboundMessage) -> None:
        return None

    await adapter._poll(on_message)
    await adapter.stop()

    assert waits[:4] == [3.0, 6.0, 12.0, 24.0]
    assert max(waits) == MAX_RETRY_DELAY_SEC
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert "123:ABC" not in caplog.text
