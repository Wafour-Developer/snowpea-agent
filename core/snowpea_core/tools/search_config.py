"""Choosing the search engines: primary, secondary and the provider model.

Shared by ``snowpea search set|model`` (CLI, against settings.json) and the
``/search`` slash command (daemon, against the live settings), so every
surface — TUI, desktop IDE, web — changes the same keys the same way.
Callers save the settings themselves.
"""

from __future__ import annotations

from typing import Any

from snowpea_core.tools import search_providers, web
from snowpea_core.tools.search_providers import model_search

#: Values that clear the secondary engine.
NO_SECONDARY = ("", "none", "off", "clear")
SLOTS = ("primary", "secondary")


def set_order(settings: Any, *, primary: str | None = None, secondary: str | None = None) -> str:
    """Apply ``primary``/``secondary``; return an error sentence, or ``""``."""
    if primary is not None:
        value = primary.strip()
        if search_providers.get(value) is None:
            return f"unknown search provider: {value}"
        settings.search.provider = value
    if secondary is not None:
        value = secondary.strip()
        if value.lower() in NO_SECONDARY:
            settings.search.secondary = None
        elif search_providers.get(value) is None:
            return f"unknown search provider: {value}"
        else:
            settings.search.secondary = value
    return ""


def split_target(target: str) -> tuple[str, str] | None:
    """``alibaba/deepseek-v4.1-flash-1214`` -> ``("alibaba", "deepseek-…")``."""
    provider, sep, model = (target or "").strip().partition("/")
    if not sep or not provider.strip() or not model.strip():
        return None
    return provider.strip(), model.strip()


async def probe_and_apply(
    settings: Any,
    provider: str,
    model: str,
    *,
    slot: str | None = None,
    check_extract: bool = True,
) -> model_search.ProbeResult:
    """Probe ``provider``/``model``, record it as ``search.model``, and take
    ``slot`` only when the search check passed."""
    from snowpea_core.config.settings import SearchModelSettings

    result = await model_search.probe(settings, provider, model, check_extract=check_extract)
    settings.search.model = SearchModelSettings(**result.as_settings())
    if result.search and slot == "primary":
        settings.search.provider = model_search.PROVIDER_ID
    elif result.search and slot == "secondary":
        settings.search.secondary = model_search.PROVIDER_ID
    return result


def order_payload(settings: Any) -> dict[str, Any]:
    chosen = settings.search.model
    return {
        "primary": web.configured_provider(settings),
        "secondary": web.secondary_provider(settings) or None,
        "model": chosen.model_dump() if chosen is not None else None,
    }


def describe(settings: Any) -> list[str]:
    """The order in force, one line each, for the CLI and ``/search``."""
    payload = order_payload(settings)
    lines = [
        f"primary:   {payload['primary']}",
        f"secondary: {payload['secondary'] or '(none)'}",
    ]
    chosen = payload.get("model")
    if chosen and chosen.get("provider"):
        search = "yes" if chosen.get("search") else "no"
        extract = "yes" if chosen.get("extract") else "no"
        lines.append(
            f"model:     {chosen.get('provider')}/{chosen.get('model')}"
            f"  (web search: {search}, page extract: {extract}, checked {chosen.get('checkedAt')})"
        )
        if chosen.get("detail"):
            lines.append(f"           {chosen['detail']}")
    lines.append("then the built-in fallback chain (ddgs, exa_free, …)")
    return lines


def describe_probe(result: model_search.ProbeResult, slot: str | None) -> list[str]:
    """What one probe found, before the order lines."""
    name = f"{result.provider}/{result.model}"
    if not result.search:
        lines = [f"{name}: web search not supported — {result.detail}"]
        if slot:
            lines.append(f"not set as {slot}")
        return lines
    lines = [
        f"{name}: web search ok ({result.hits} result(s))",
        f"page extract: {'ok' if result.extract else 'no — pages are fetched directly'}",
    ]
    if result.detail:
        lines.append(f"note: {result.detail}")
    if slot:
        lines.append(f"set as {slot} ({model_search.PROVIDER_ID})")
    return lines


def engine_ids() -> list[str]:
    """Every id ``primary``/``secondary`` accept, catalog order, provider_model last."""
    ids = [meta.id for meta in search_providers.metas()]
    if model_search.PROVIDER_ID not in ids:
        ids.append(model_search.PROVIDER_ID)
    return ids


__all__ = [
    "NO_SECONDARY",
    "SLOTS",
    "describe",
    "describe_probe",
    "engine_ids",
    "order_payload",
    "probe_and_apply",
    "set_order",
    "split_target",
]
