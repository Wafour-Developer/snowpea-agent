"""Telegram Bot API adapter (M5 contract §3).

Long polling over ``httpx`` — ``getUpdates`` with a server-side timeout, so the
daemon holds one idle request instead of a busy loop, and no webhook (and no
public URL) is needed.  ``python-telegram-bot`` is deliberately not a
dependency: the three calls we make are plain JSON POSTs.

Approvals ride on an inline keyboard; the press comes back as a
``callback_query`` whose ``data`` is ``apr:<requestId>:allow|deny``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from typing import Any

import httpx

from snowpea_core.gateway.base import (
    Button,
    GatewayError,
    GatewayUnreachable,
    InboundMessage,
    OnMessage,
)
from snowpea_core.gateway.chat import MENU_COMMANDS

log = logging.getLogger("snowpea.gateway.telegram")

API_BASE = "https://api.telegram.org"
#: Seconds ``getUpdates`` is allowed to hold the connection open.
POLL_TIMEOUT_SEC = 25
#: Seconds to wait before retrying after a transport failure.
RETRY_DELAY_SEC = 3.0
#: Bot API limit on one ``setMyCommands`` description.
MENU_DESCRIPTION_CHARS = 256


#: Most seconds polling waits after failures in a row (Bad Gateway, no network).
MAX_RETRY_DELAY_SEC = 300.0
#: A failing poll is logged once per this many seconds, with a count of the rest.
POLL_LOG_WINDOW_SEC = 600.0

#: Bot API answers that mean the chat cannot be written to at all.
UNREACHABLE_PHRASES = (
    "chat not found",
    "bot was blocked by the user",
    "user is deactivated",
    "bot can't initiate conversation",
    "bot was kicked",
    "have no rights to send",
)


def _unreachable(detail: str) -> bool:
    lowered = detail.lower()
    return any(phrase in lowered for phrase in UNREACHABLE_PHRASES)


class TelegramRateLimit(GatewayError):
    """Telegram asked this call path to wait before retrying."""

    def __init__(self, method: str, retry_after: float) -> None:
        self.retry_after = retry_after
        super().__init__(f"telegram {method} rate limited: retry after {retry_after:g}s")


def parse_update(update: dict[str, Any]) -> InboundMessage | None:
    """Turn one ``getUpdates`` entry into an :class:`InboundMessage`.

    Returns ``None`` for updates we do not act on (edits, joins, channel posts
    without a sender), so the caller can simply skip them.
    """
    query = update.get("callback_query")
    if isinstance(query, dict):
        message = query.get("message") or {}
        chat = message.get("chat") or {}
        sender = query.get("from") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            return None
        return InboundMessage(
            platform="telegram",
            channel_id=str(chat_id),
            user_id=str(sender.get("id", "")),
            text="",
            message_id=str(message.get("message_id", "")) or None,
            callback_data=str(query.get("data", "")) or None,
            callback_id=str(query.get("id", "")) or None,
            metadata={"chat_type": str(chat.get("type") or "")},
        )
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id = chat.get("id")
    if chat_id is None:
        return None
    text = str(message.get("text") or message.get("caption") or "")
    attachments: list[dict[str, Any]] = []
    for key in ("photo", "document", "voice", "audio", "video"):
        value = message.get(key)
        if value:
            attachments.append({"kind": key, "payload": value})
    if not text and not attachments:
        return None
    reply = message.get("reply_to_message") or {}
    metadata: dict[str, Any] = {"chat_type": str(chat.get("type") or "")}
    if any(
        message.get(key)
        for key in ("forward_origin", "forward_from", "forward_from_chat", "forward_sender_name",
                    "forward_date")
    ):
        # The text is someone else's message the sender passed on (security
        # review H3): the router fences it as quoted, untrusted content.
        metadata["forwarded"] = True
    return InboundMessage(
        platform="telegram",
        channel_id=str(chat_id),
        user_id=str(sender.get("id", "")),
        text=text,
        attachments=attachments,
        message_id=str(message.get("message_id", "")) or None,
        reply_to=str(reply.get("message_id")) if reply.get("message_id") else None,
        metadata=metadata,
    )


def inline_keyboard(buttons: list[Button]) -> dict[str, Any]:
    """One row per button, which reads best on a phone."""
    return {"inline_keyboard": [[{"text": b.text, "callback_data": b.data}] for b in buttons]}


#: One backtick span on one line, not part of a fence (``` stays as typed).
_CODE_SPAN = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def literal_entities(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Backtick spans as Telegram ``code`` entities, the backticks removed (WP1 #10).

    Telegram detects no link, mention or command inside a code entity, so a
    span made by :func:`snowpea_core.jarvis.messenger.literal` (Jarvis's note
    on a card) shows exactly as written.  Offsets are in UTF-16 code units, as
    the Bot API counts them.
    """
    out: list[str] = []
    entities: list[dict[str, Any]] = []
    at = 0
    length = 0
    for match in _CODE_SPAN.finditer(text):
        before = text[at : match.start()]
        out.append(before)
        length += _utf16_len(before)
        body = match.group(1)
        entities.append({"type": "code", "offset": length, "length": _utf16_len(body)})
        out.append(body)
        length += _utf16_len(body)
        at = match.end()
    out.append(text[at:])
    return "".join(out), entities


class TelegramAdapter:
    """Bot API client: long-poll for updates, POST to reply."""

    #: Most buttons the platform takes on one message (M90 P1 L14): Discord five
    #: rows of five, Slack 25 per actions block, Telegram 100 in a keyboard.
    max_buttons = 100

    #: The platform's hard cap on one message; the router splits above it.
    max_message_chars = 4096

    platform = "telegram"

    def __init__(
        self,
        token: str,
        *,
        api_base: str = API_BASE,
        client: httpx.AsyncClient | None = None,
        poll_timeout_sec: int = POLL_TIMEOUT_SEC,
    ) -> None:
        if not token:
            raise GatewayError("telegram needs a bot token")
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._client = client
        self._owns_client = client is None
        self._poll_timeout = poll_timeout_sec
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._offset: int | None = None
        #: When a failing poll was last logged, and how many failed since.
        self._poll_log_at: float | None = None
        self._poll_quiet = 0

    # -- transport -----------------------------------------------------
    @property
    def _url_prefix(self) -> str:
        return f"{self._api_base}/bot{self._token}"

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._poll_timeout + 10)
        return self._client

    async def _api(self, method: str, payload: dict[str, Any]) -> Any:
        """One Bot API call; raises :class:`GatewayError` on a non-ok answer."""
        try:
            response = await self._http().post(f"{self._url_prefix}/{method}", json=payload)
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # httpx names the URL in its message, and the URL carries the
            # bot token; a log line must never.
            detail = str(exc).replace(self._token, "<token>") or type(exc).__name__
            raise GatewayError(f"telegram {method} failed: {detail}") from exc
        if response.status_code >= 400 and body.get("ok", False):
            try:
                response.raise_for_status()
            except httpx.HTTPError as exc:
                detail = str(exc).replace(self._token, "<token>") or type(exc).__name__
                raise GatewayError(f"telegram {method} failed: {detail}") from exc
        if not body.get("ok"):
            retry_after = (body.get("parameters") or {}).get("retry_after")
            if response.status_code == 429 and isinstance(retry_after, (int, float)):
                raise TelegramRateLimit(method, float(retry_after))
            detail = body.get("description") or str(response.url).replace(self._token, "<token>")
            if response.status_code in (400, 403) and _unreachable(str(detail)):
                raise GatewayUnreachable(f"telegram {method} rejected: {detail}")
            raise GatewayError(f"telegram {method} rejected: {detail}")
        return body.get("result")

    # -- PlatformAdapter -----------------------------------------------
    async def start(self, on_message: OnMessage) -> None:
        self._stopping = False
        await self.register_commands()
        self._task = asyncio.ensure_future(self._poll(on_message))

    async def register_commands(self) -> None:
        """Publish the chat command menu, so Telegram's ``/`` list is real.

        Never fatal: a bot whose menu could not be set still works, and a
        person who types the command out gets the same behaviour.
        """
        commands = [
            {"command": name, "description": description[:MENU_DESCRIPTION_CHARS]}
            for name, description in MENU_COMMANDS
        ]
        try:
            await self._api("setMyCommands", {"commands": commands})
        except GatewayError as exc:
            log.warning("could not publish the telegram command menu: %s", exc)

    async def send(self, channel_id: str, text: str, *, buttons: list[Button] | None = None) -> str:
        payload: dict[str, Any] = {"chat_id": channel_id, "text": text}
        if buttons:
            payload["reply_markup"] = inline_keyboard(buttons)
            # A card, question or approval (WP1 #10): quoted text is literal
            # code, and no link in it unfolds into a preview.
            payload["text"], entities = literal_entities(text)
            if entities:
                payload["entities"] = entities
            payload["link_preview_options"] = {"is_disabled": True}
        result = await self._api("sendMessage", payload)
        return str((result or {}).get("message_id", ""))

    async def stop(self) -> None:
        self._stopping = True
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    # -- extras the router uses ----------------------------------------
    async def typing(self, channel_id: str) -> None:
        """Show "…is typing" for about five seconds (the router re-sends it)."""
        with contextlib.suppress(GatewayError):
            await self._api("sendChatAction", {"chat_id": channel_id, "action": "typing"})

    async def delete_message(self, channel_id: str, message_id: str) -> bool:
        """Delete a message in a chat (M90 §9.6.3: a login a person typed).

        Bots may delete incoming messages in private chats within 48 hours; the
        result is checked, and the router warns when it did not work."""
        try:
            result = await self._api(
                "deleteMessage", {"chat_id": channel_id, "message_id": message_id})
        except GatewayError:
            return False
        return result is True or (isinstance(result, dict) and bool(result))

    async def edit(self, channel_id: str, message_id: str, text: str) -> None:
        """Rewrite one of our own messages, which is how progress stays to one."""
        try:
            await self._api(
                "editMessageText",
                {"chat_id": channel_id, "message_id": message_id, "text": text},
            )
        except TelegramRateLimit:
            raise
        except GatewayError:
            return

    async def update_buttons(
        self, press: InboundMessage, buttons: list[Button], note: str = ""
    ) -> bool:
        """``editMessageReplyMarkup`` on the pressed message, then answer the press (M90 G4)."""
        if not press.message_id:
            return False
        message_id: int | str = (
            int(press.message_id) if press.message_id.isdigit() else press.message_id
        )
        try:
            await self._api(
                "editMessageReplyMarkup",
                {
                    "chat_id": press.channel_id,
                    "message_id": message_id,
                    "reply_markup": inline_keyboard(buttons),
                },
            )
        except GatewayError as exc:
            log.info("telegram could not redraw the buttons: %s", exc)
            return False
        if press.callback_id:
            await self.acknowledge(press.callback_id, note)
        return True

    async def acknowledge(self, callback_id: str, text: str = "") -> None:
        """Clear the spinner on a pressed inline button."""
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text
        with contextlib.suppress(GatewayError):
            await self._api("answerCallbackQuery", payload)

    # -- polling -------------------------------------------------------
    async def poll_once(self, on_message: OnMessage) -> int:
        """Fetch one batch of updates and dispatch it; returns how many."""
        payload: dict[str, Any] = {"timeout": self._poll_timeout}
        if self._offset is not None:
            payload["offset"] = self._offset
        updates = await self._api("getUpdates", payload) or []
        for update in updates:
            if not isinstance(update, dict):
                continue
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                self._offset = update_id + 1
            message = parse_update(update)
            if message is None:
                continue
            try:
                await on_message(message)
            except Exception:  # noqa: BLE001 - one bad message must not end the poll
                log.warning("telegram message handler failed", exc_info=True)
        return len(updates)

    async def _poll(self, on_message: OnMessage) -> None:
        """Long-poll until stopped; failures back off exponentially.

        Field report 2026-12-08: Telegram answered Bad Gateway 126 times in a
        day and each got its own warning 3 s apart.  Now the wait doubles up to
        :data:`MAX_RETRY_DELAY_SEC` and a failing poll is logged once per
        :data:`POLL_LOG_WINDOW_SEC`, with how many more failed meanwhile.
        """
        failures = 0
        while not self._stopping:
            try:
                await self.poll_once(on_message)
            except asyncio.CancelledError:
                raise
            except GatewayError as exc:
                failures += 1
                self._note_poll_failure(exc)
                await asyncio.sleep(self.retry_delay(failures, exc))
                continue
            if failures:
                log.info("telegram polling recovered after %d failure(s)", failures)
                failures = 0
                self._poll_log_at = None
                self._poll_quiet = 0

    @staticmethod
    def retry_delay(failures: int, exc: Exception | None = None) -> float:
        """Seconds to wait after ``failures`` failed polls in a row."""
        if isinstance(exc, TelegramRateLimit):
            return max(RETRY_DELAY_SEC, float(exc.retry_after))
        exponent = max(0, min(failures - 1, 16))
        return float(min(MAX_RETRY_DELAY_SEC, RETRY_DELAY_SEC * (2**exponent)))

    def _note_poll_failure(self, exc: GatewayError) -> None:
        """One warning per window; the failures in between are counted."""
        now = time.monotonic()
        if self._poll_log_at is not None and now - self._poll_log_at < POLL_LOG_WINDOW_SEC:
            self._poll_quiet += 1
            log.debug("telegram polling failed again: %s", exc)
            return
        more = (
            f" ({self._poll_quiet} more failure(s) since the last warning)"
            if self._poll_quiet else ""
        )
        log.warning("telegram polling paused: %s%s", exc, more)
        self._poll_log_at = now
        self._poll_quiet = 0


__all__ = [
    "API_BASE",
    "MAX_RETRY_DELAY_SEC",
    "MENU_DESCRIPTION_CHARS",
    "POLL_TIMEOUT_SEC",
    "RETRY_DELAY_SEC",
    "TelegramAdapter",
    "TelegramRateLimit",
    "inline_keyboard",
    "parse_update",
]
