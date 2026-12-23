"""``provider_model`` — a configured provider's model as the web-search engine.

Some hosted models search the web themselves when a request turns on their
built-in tools (OpenAI-style Responses API, ``tools: [{"type": "web_search"}]``
and ``{"type": "web_extractor"}``; Alibaba Model Studio documents both for its
Qwen, DeepSeek, Kimi and GLM models).  This provider sends ``web_search`` and
``web_extract`` to such a model, through the key and base URL already saved
under ``settings.providers.<name>``, so a rate-limited free engine can have a
fallback that is billed to the user's own provider instead.

The model is only used once :func:`probe` has seen it really search
(``settings.search.model.search``): ``snowpea search model`` runs the probe
and saves the result.  ``extract`` is gated the same way, and a page the
model's extractor could not read returns ``None`` so ``web_extract`` fetches
it directly as before.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from snowpea_core.tools import http_util
from snowpea_core.tools.search_providers.base import (
    SearchHit,
    SearchProviderMeta,
    SearchProviderUnavailable,
)

log = logging.getLogger("snowpea.tools.search.model")

PROVIDER_ID = "provider_model"

#: One search call: a single built-in search plus a short JSON reply (~2–10 s
#: measured on Alibaba), with room for a slow region.
SEARCH_TIMEOUT = 60.0
#: Page extraction is slower (7–25 s measured); past this ``web_extract``
#: fetches the page itself rather than keep the turn waiting.
EXTRACT_TIMEOUT = 45.0
#: A failed read that came back faster than this is worth one retry; a slow
#: one is not, so the worst case stays near one timeout.
EXTRACT_RETRY_UNDER = 20.0

#: Words the extractor uses when it could not read the page.
_EXTRACT_FAILED = ("could not be accessed", "could not be processed")

_SEARCH_INSTRUCTIONS = (
    "You are a web search backend. Call web_search exactly once with the user's query. "
    "Then reply with only a JSON array of up to {limit} results taken from what the search "
    'returned, each {{"title": ..., "url": ..., "snippet": ...}}, the snippet one or two '
    "sentences of what that page says. No prose, no code fence. Never answer from memory."
)
_EXTRACT_INSTRUCTIONS = (
    "You are a page reader backend. Call web_extractor once on exactly the URL the user "
    "gives, with the goal of returning the page's main text as completely as possible. "
    "Do not search. Reply with one short line."
)


@dataclass(frozen=True)
class Target:
    """Where the model lives: resolved from ``settings.providers``."""

    provider: str
    model: str
    base_url: str
    api_key: str


def model_settings(settings: Any) -> Any:
    return getattr(getattr(settings, "search", None), "model", None)


def resolve_target(settings: Any, provider: str, model: str) -> Target:
    """The base URL and key for ``provider``, or :class:`SearchProviderUnavailable`."""
    from snowpea_core.providers.registry import ProviderRegistry

    if not provider or not model:
        raise SearchProviderUnavailable(
            "no search model is set (snowpea search model <provider>/<model>)"
        )
    registry = ProviderRegistry(settings)
    if provider not in (getattr(settings, "providers", None) or {}):
        raise SearchProviderUnavailable(f"provider {provider!r} is not configured")
    base_url = registry.base_url_for(provider)
    api_key = registry.api_key_for(provider)
    if not base_url:
        raise SearchProviderUnavailable(f"provider {provider!r} has no base URL")
    if not api_key:
        raise SearchProviderUnavailable(f"provider {provider!r} has no API key")
    return Target(provider=provider, model=model, base_url=base_url.rstrip("/"), api_key=api_key)


async def _responses(target: Target, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    payload = {"model": target.model, **body}
    try:
        async with http_util.new_client(timeout=timeout) as client:
            response = await client.post(
                f"{target.base_url}/responses",
                json=payload,
                headers={
                    "Authorization": f"Bearer {target.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=timeout,
            )
    except httpx.HTTPError as exc:
        raise SearchProviderUnavailable(
            f"{target.provider}/{target.model}: {type(exc).__name__}: {exc}"
        ) from exc
    if response.status_code >= 400:
        message = ""
        try:
            error = response.json().get("error")
            message = str(error.get("message") if isinstance(error, dict) else error or "")
        except (ValueError, AttributeError):
            message = ""
        suffix = f": {message[:200]}" if message else ""
        raise SearchProviderUnavailable(
            f"{target.provider}/{target.model} returned HTTP {response.status_code}{suffix}"
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise SearchProviderUnavailable(f"{target.provider}/{target.model}: not JSON") from exc
    return data if isinstance(data, dict) else {}


def _items(payload: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    output = payload.get("output")
    if not isinstance(output, list):
        return []
    return [item for item in output if isinstance(item, dict) and item.get("type") == kind]


def _message_text(payload: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in _items(payload, "message"):
        for content in item.get("content") or []:
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                parts.append(content["text"])
    return "\n".join(parts).strip()


def _source_urls(payload: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for item in _items(payload, "web_search_call"):
        action = item.get("action") if isinstance(item.get("action"), dict) else {}
        for source in action.get("sources") or []:
            url = source.get("url") if isinstance(source, dict) else source
            if isinstance(url, str) and url.strip() and url not in urls:
                urls.append(url.strip())
    return urls


def _json_rows(text: str) -> list[dict[str, Any]]:
    """The JSON array in the model's reply, tolerating a code fence or prose around it."""
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        rows = json.loads(text[start : end + 1])
    except ValueError:
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def hits_from(payload: dict[str, Any], limit: int) -> list[SearchHit]:
    """Rows from the model's JSON reply, else the bare source URLs it searched."""
    hits: list[SearchHit] = []
    for row in _json_rows(_message_text(payload)):
        url = str(row.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        title = str(row.get("title") or "").strip() or url
        hits.append(SearchHit(title=title, url=url, snippet=str(row.get("snippet") or "").strip()))
    if not hits:
        hits = [SearchHit(title=url, url=url) for url in _source_urls(payload)]
    return hits[:limit]


def searched(payload: dict[str, Any]) -> bool:
    """True when the response shows a real built-in web search."""
    if _items(payload, "web_search_call"):
        return True
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    tools = usage.get("x_tools") if isinstance(usage.get("x_tools"), dict) else {}
    count = (tools.get("web_search") or {}).get("count") if isinstance(tools, dict) else 0
    return bool(count)


def extracted_text(payload: dict[str, Any]) -> str:
    """The longest page text any ``web_extractor_call`` returned, or ``""``."""
    best = ""
    for item in _items(payload, "web_extractor_call"):
        output = item.get("output")
        if not isinstance(output, str):
            continue
        lowered = output.lower()
        if any(marker in lowered for marker in _EXTRACT_FAILED):
            continue
        if len(output) > len(best):
            best = output
    return best.strip()


async def search_with(
    target: Target, query: str, limit: int
) -> tuple[list[SearchHit], dict[str, Any]]:
    payload = await _responses(
        target,
        {
            "instructions": _SEARCH_INSTRUCTIONS.format(limit=limit),
            "input": query,
            "tools": [{"type": "web_search"}],
            "max_tool_calls": 1,
        },
        SEARCH_TIMEOUT,
    )
    return hits_from(payload, limit), payload


async def extract_with(target: Target, url: str) -> str:
    # Alibaba refuses web_extractor without web_search next to it.
    payload = await _responses(
        target,
        {
            "instructions": _EXTRACT_INSTRUCTIONS,
            "input": url,
            "tools": [{"type": "web_search"}, {"type": "web_extractor"}],
        },
        EXTRACT_TIMEOUT,
    )
    return extracted_text(payload)


class ModelSearchProvider:
    """``provider_model``: search and extract through a probed provider model."""

    meta = SearchProviderMeta(
        id=PROVIDER_ID,
        label="Provider model (built-in web search)",
        tier="paid",
        key="no key",
        endpoint="<provider base_url>/responses",
    )

    def __init__(self) -> None:
        self._settings: Any = None

    def bind(self, settings: Any) -> None:
        self._settings = settings

    def _target(self) -> Target:
        chosen = model_settings(self._settings)
        if chosen is None:
            raise SearchProviderUnavailable(
                "no search model is set (snowpea search model <provider>/<model>)"
            )
        return resolve_target(self._settings, chosen.provider, chosen.model)

    def unavailable_reason(self, settings: Any) -> str:
        chosen = model_settings(settings)
        if chosen is None or not chosen.provider or not chosen.model:
            return "no search model is set (snowpea search model <provider>/<model>)"
        if not chosen.search:
            why = f": {chosen.detail}" if chosen.detail else ""
            return f"{chosen.provider}/{chosen.model} did not pass the web search check{why}"
        try:
            resolve_target(settings, chosen.provider, chosen.model)
        except SearchProviderUnavailable as exc:
            return str(exc)
        return ""

    def available(self, settings: Any) -> bool:
        return not self.unavailable_reason(settings)

    def can_extract(self, settings: Any) -> bool:
        chosen = model_settings(settings)
        return bool(chosen is not None and chosen.extract and self.available(settings))

    async def search(self, query: str, *, limit: int) -> list[SearchHit]:
        hits, _payload = await search_with(self._target(), query, limit)
        return hits

    async def extract(self, url: str) -> str | None:
        if not self.can_extract(self._settings):
            return None
        target = self._target()
        started = time.monotonic()
        text = await extract_with(target, url)
        if not text and time.monotonic() - started < EXTRACT_RETRY_UNDER:
            # The extractor's fetch is flaky per page (the same URL failed and
            # then worked in testing), so one quick retry before falling back.
            text = await extract_with(target, url)
        return text or None


@dataclass
class ProbeResult:
    provider: str
    model: str
    search: bool = False
    extract: bool = False
    detail: str = ""
    hits: int = 0
    checked_at: str = ""

    def as_settings(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "search": self.search,
            "extract": self.extract,
            "checkedAt": self.checked_at,
            "detail": self.detail or None,
        }


PROBE_QUERY = "Python latest stable release"
PROBE_URL = "https://www.python.org/downloads/"


async def probe(
    settings: Any, provider: str, model: str, *, check_extract: bool = True
) -> ProbeResult:
    """Ask ``provider``/``model`` to search (and read one page) once, and say what it did."""
    result = ProbeResult(
        provider=provider, model=model, checked_at=datetime.now(UTC).isoformat(timespec="seconds")
    )
    try:
        target = resolve_target(settings, provider, model)
        hits, payload = await search_with(target, PROBE_QUERY, 5)
    except SearchProviderUnavailable as exc:
        result.detail = str(exc)
        return result
    result.hits = len(hits)
    if not searched(payload):
        result.detail = "the model answered without calling its built-in web search"
        return result
    if not hits:
        result.detail = "the model searched but returned no results"
        return result
    result.search = True
    if not check_extract:
        return result
    try:
        text = await extract_with(target, PROBE_URL) or await extract_with(target, PROBE_URL)
    except SearchProviderUnavailable as exc:
        result.detail = f"page extraction is not available: {exc}"
        return result
    if re.search(r"python", text, re.IGNORECASE):
        result.extract = True
    else:
        result.detail = "page extraction returned no page text; web_extract fetches pages directly"
    return result


__all__ = [
    "PROVIDER_ID",
    "ModelSearchProvider",
    "ProbeResult",
    "Target",
    "extracted_text",
    "hits_from",
    "probe",
    "resolve_target",
    "searched",
]
