"""``web_search`` and ``web_extract``.

``web_search`` can reuse the session's headless browser for Google. Otherwise
it asks the configured provider first and then walks the fallback chain.
When the preferred search could not answer, the result says so in
three places rather than pretending the search went as asked:

* the text handed to the model starts with a concrete fallback reason, for
  example ``[search via ddgs — fallback from exa_free: Exa MCP rate limit …]``
  so the assistant can tell the user in its reply;
* :class:`~snowpea_core.tools.registry.ToolResult` carries ``meta`` with
  ``provider``, ``fallback_from`` and ``reason``;
* the session gets one non-fatal
  ``error{code:"search_provider_unavailable"}`` event, once per session, so the
  TUI shows it without a wall of repeats.

``web_extract`` fetches one page behind the vendored SSRF guard and returns
readable text, truncated to ``settings.tools.max_output_chars``.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from snowpea_core.session import events
from snowpea_core.tools import http_util, search_providers
from snowpea_core.tools.pdf_text import looks_like_pdf, pdf_to_text
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult
from snowpea_core.tools.search_providers.base import SearchHit, SearchProviderUnavailable

log = logging.getLogger("snowpea.tools.web")

DEFAULT_LIMIT = 5
MAX_LIMIT = 25
DEFAULT_MAX_OUTPUT_CHARS = 20_000
HEADLESS_GOOGLE = "snowpea_google"

#: Returned when no provider in the chain could answer.
SEARCH_UNAVAILABLE = "search_provider_unavailable"
#: Why the preferred provider dropped out when it answered with zero hits.
EMPTY_REASON = "it returned no results"
#: Returned when the SSRF guard or the scheme check rejects a url.
URL_BLOCKED = "url_blocked"
#: Tail of the direct fetch's answer for a page with no text (a script-only app).
NO_READABLE_TEXT = "returned no readable text"

#: Attribute set on a :class:`~snowpea_core.session.session.Session` once the
#: fallback warning has been emitted for it.
NOTIFIED_ATTR = "search_fallback_notified"


def max_output_chars(ctx: ToolContext) -> int:
    settings = getattr(ctx.core, "settings", None)
    value = getattr(getattr(settings, "tools", None), "max_output_chars", None)
    if not isinstance(value, int | str):
        return DEFAULT_MAX_OUTPUT_CHARS
    try:
        return max(1000, int(value))
    except ValueError:
        return DEFAULT_MAX_OUTPUT_CHARS


def configured_provider(settings: Any) -> str:
    """The provider id ``settings`` selects, defaulting to ``ddgs``."""
    value = getattr(getattr(settings, "search", None), "provider", None)
    return str(value) if value else "ddgs"


def secondary_provider(settings: Any) -> str:
    """The id asked when the primary cannot answer, or ``""``."""
    value = getattr(getattr(settings, "search", None), "secondary", None)
    return str(value) if value else ""


def unavailable_reason(provider: Any, settings: Any) -> str:
    """Why ``provider`` cannot run right now, in one user-facing sentence."""
    own = getattr(provider, "unavailable_reason", None)
    if callable(own):
        why = own(settings)
        if why:
            return str(why)
    meta = provider.meta
    if meta.key == "key required":
        env = search_providers.credential_env(meta.id)
        return f"{meta.id} needs an API key" + (f" (${env})" if env else "")
    if meta.key == "self-hosted":
        return f"{meta.id} needs its instance URL"
    return f"{meta.id} is not configured"


def search_header(
    provider_id: str, count: int, query: str, fallback_from: str = "", reason: str = ""
) -> str:
    """The first line of the tool output — the model reads this and repeats it."""
    if fallback_from and fallback_from != provider_id:
        prefix = f"[search via {provider_id} — fallback from {fallback_from}: {reason}]"
    else:
        prefix = f"[search via {provider_id}]"
    return f"{prefix} {count} result(s) for: {query}"


async def _warn_once(ctx: ToolContext, message: str) -> None:
    """Emit the non-fatal ``search_provider_unavailable`` event once a session."""
    session = ctx.session
    if getattr(session, NOTIFIED_ATTR, False):
        return
    try:
        setattr(session, NOTIFIED_ATTR, True)
    except AttributeError:  # pragma: no cover - a frozen session stub in a test
        return
    hub = getattr(ctx.core, "hub", None)
    if hub is None:
        return
    await hub.emit_event(session.id, events.error(SEARCH_UNAVAILABLE, message))


@dataclass
class SearchOutcome:
    """What one walk down the provider chain found."""

    #: The provider asked first: the forced one, else the configured one.
    preferred: str
    hits: list[SearchHit] = field(default_factory=list)
    #: The provider that answered, or ``""`` when none did.
    provider: str = ""
    #: Why the *preferred* provider dropped out, which is the one the user cares about.
    reason: str = ""
    #: ``"<id>: <why>"`` for each provider that could not answer.
    skipped: list[str] = field(default_factory=list)

    @property
    def fallback_from(self) -> str:
        return self.preferred if self.provider and self.provider != self.preferred else ""

    @property
    def detail(self) -> str:
        return "; ".join(self.skipped) or "no providers registered"


async def search_chain(settings: Any, query: str, limit: int, forced: str = "") -> SearchOutcome:
    """Ask ``forced`` or the configured provider, then the fallback chain, for ``query``.

    Shared by the ``web_search`` tool and the browser host's ``web.search`` RPC,
    so both use the same providers, settings, caps and timeouts.
    """
    outcome = SearchOutcome(preferred=forced or configured_provider(settings))
    preferred = outcome.preferred
    # A provider the caller forced is asked alone before the built-in chain;
    # the user's secondary only follows their own primary.
    secondary = "" if forced else secondary_provider(settings)
    for provider in search_providers.chain(preferred, secondary):
        pid = provider.meta.id
        bind = getattr(provider, "bind", None)
        if callable(bind):
            bind(settings)
        if not provider.available(settings):
            why = unavailable_reason(provider, settings)
            outcome.skipped.append(f"{pid}: {why}")
            if pid == preferred:
                outcome.reason = why
            continue
        try:
            hits = await provider.search(query, limit=limit)
        except SearchProviderUnavailable as exc:
            outcome.skipped.append(f"{pid}: {exc}")
            if pid == preferred:
                outcome.reason = str(exc)
            log.info("web_search provider %s unavailable: %s", pid, exc)
            continue
        except Exception as exc:  # noqa: BLE001 - a provider client can raise anything
            outcome.skipped.append(f"{pid}: {type(exc).__name__}: {exc}")
            if pid == preferred:
                outcome.reason = f"{type(exc).__name__}: {exc}"
            log.info("web_search provider %s failed: %s", pid, exc)
            continue
        if not hits:
            outcome.skipped.append(f"{pid}: no results")
            if pid == preferred:
                outcome.reason = EMPTY_REASON
            continue
        outcome.hits = list(hits)
        outcome.provider = pid
        return outcome
    return outcome


async def _headless_google(ctx: ToolContext, query: str, limit: int) -> ToolResult | None:
    """Use the current session's established agent profile when it has one."""
    from snowpea_core import browser_agents
    from snowpea_core.tools import browser_providers
    from snowpea_core.tools.host_tools import HOST_TOOLS

    core, session = ctx.core, ctx.session
    paths = getattr(core, "paths", None)
    if paths is None or session is None or browser_providers.browser_locked(session):
        return None
    if browser_providers.resolve_for_session(core.settings, session).meta.id != "snowpea":
        return None
    choice = getattr(session, "agent_browser", None)
    if browser_agents.jarvis_worker(core, session) or choice == "chromium":
        return None

    key = await browser_agents.profile_key_for(core, session)
    profile = browser_agents.profile_dir(paths.home, "agents", key)
    preferences = profile / "Default" / "Preferences"
    if choice != "module" and not await asyncio.to_thread(preferences.is_file):
        return None

    service = browser_agents.service_of(core)
    try:
        surface = await service.ensure("agents", key, session_id=session.id)
    except browser_agents.BrowserUnavailable as exc:
        log.info("web_search headless browser unavailable: %s", exc)
        return None
    tool = HOST_TOOLS.tool_on(surface, "google_search")
    if tool is None:
        return None
    with service.lease("agents", key):
        return await tool.run(ctx, {"query": query, "num": min(limit, 20)})


async def web_search(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query", "")).strip()
    if not query:
        return ToolResult(ok=False, error="query is required")
    try:
        limit = int(args.get("limit", DEFAULT_LIMIT))
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    limit = max(1, min(MAX_LIMIT, limit))

    settings = getattr(ctx.core, "settings", None)
    forced = str(args.get("provider") or "").strip()
    google = await _headless_google(ctx, query, limit) if not forced else None
    if google is not None and google.ok:
        return ToolResult(
            ok=True,
            output=http_util.truncate(
                f"[search via {HEADLESS_GOOGLE}]\n{google.output}", max_output_chars(ctx),
            ),
            meta={"provider": HEADLESS_GOOGLE, "fallback_from": None, "reason": None},
        )
    if google is not None and (google.error or "").startswith("SensitiveActionDenied:"):
        return google
    outcome = await search_chain(settings, query, limit, forced)
    reason = outcome.reason

    if outcome.provider:
        pid, hits, fallback_from = outcome.provider, outcome.hits, outcome.fallback_from
        if google is not None:
            fallback_from = HEADLESS_GOOGLE
            reason = google.error or "Google search could not return results"
        # A provider that simply found nothing for this query is not an outage:
        # the answer came from the next one and the result header says so, so
        # the session is not given a red "unavailable" line for it.
        if fallback_from and reason != EMPTY_REASON:
            await _warn_once(
                ctx,
                f"web_search fell back from {fallback_from} to {pid}: "
                f"{reason or 'it could not answer'}",
            )
        body = "\n\n".join(hit.render() for hit in hits)
        header = search_header(pid, len(hits), query, fallback_from, reason)
        return ToolResult(
            ok=True,
            output=http_util.truncate(f"{header}\n\n{body}", max_output_chars(ctx)),
            meta={
                "provider": pid,
                "fallback_from": fallback_from or None,
                "reason": reason or None,
            },
        )

    detail = outcome.detail
    if google is not None:
        detail = f"{HEADLESS_GOOGLE}: {google.error or 'no results'}; {detail}"
        reason = detail
    await _warn_once(ctx, f"web_search found no usable provider ({detail})")
    return ToolResult(
        ok=False,
        error=f"{SEARCH_UNAVAILABLE}: every provider in the chain declined ({detail})",
        meta={
            "provider": None,
            "fallback_from": HEADLESS_GOOGLE if google is not None else outcome.preferred,
            "reason": reason or detail,
        },
    )


async def web_extract(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    url = str(args.get("url", "")).strip()
    if not url:
        return ToolResult(ok=False, error="url is required")
    if not url.lower().startswith(("http://", "https://")):
        return ToolResult(ok=False, error=f"{URL_BLOCKED}: only http and https urls are fetched")
    if not http_util.is_safe_url(url):
        return ToolResult(
            ok=False,
            error=(
                f"{URL_BLOCKED}: {url} resolves to a private, loopback, link-local or "
                "cloud-metadata address"
            ),
        )

    settings = getattr(ctx.core, "settings", None)
    preferred = configured_provider(settings) if settings is not None else ""
    secondary = secondary_provider(settings)

    # Order: the primary engine's reader, a direct fetch, then the secondary
    # engine's reader.  The secondary goes after the direct fetch because a
    # model-backed reader (provider_model) takes 10–45 s and bills the user,
    # so it is kept for the pages a plain fetch could not get.
    text = await _extract_via(settings, preferred, url)
    if text:
        return ToolResult(ok=True, output=http_util.truncate(text, max_output_chars(ctx)), path=url)

    fetched = await _fetch_page(ctx, url)
    empty = fetched.ok and (fetched.output or "").endswith(NO_READABLE_TEXT)
    if (fetched.ok and not empty) or not secondary or secondary == preferred:
        return fetched
    if (fetched.error or "").startswith(URL_BLOCKED):
        return fetched
    text = await _extract_via(settings, secondary, url)
    if text:
        return ToolResult(ok=True, output=http_util.truncate(text, max_output_chars(ctx)), path=url)
    return fetched


async def _extract_via(settings: Any, pid: str | None, url: str) -> str | None:
    """``pid``'s own page reader, or ``None`` when it has none or it failed."""
    provider = search_providers.get(str(pid)) if pid else None
    if provider is None:
        return None
    bind = getattr(provider, "bind", None)
    if callable(bind):
        bind(settings)
    if not provider.available(settings):
        return None
    try:
        text = await provider.extract(url)
    except SearchProviderUnavailable as exc:
        log.info("web_extract provider %s unavailable: %s", pid, exc)
        return None
    except Exception as exc:  # noqa: BLE001 - a provider client can raise anything
        log.info("web_extract provider %s failed: %s", pid, exc)
        return None
    if not text or looks_like_pdf(text):  # raw PDF bytes: the direct fetch converts them
        return None
    return text


async def _fetch_page(ctx: ToolContext, url: str) -> ToolResult:
    """Fetch ``url`` behind the SSRF guard and return its readable text."""
    try:
        async with http_util.new_client(guard_ssrf=True) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        return ToolResult(ok=False, error=f"fetch failed: {type(exc).__name__}: {exc}")
    except ValueError as exc:  # the guard raises SSRFConnectionBlocked (a ValueError)
        return ToolResult(ok=False, error=f"{URL_BLOCKED}: {exc}")
    if response.status_code >= 400:
        return ToolResult(ok=False, error=f"fetch failed: HTTP {response.status_code}")

    content_type = response.headers.get("content-type", "")
    if "pdf" in content_type.lower() or looks_like_pdf(response.content):
        limit = max_output_chars(ctx)
        text = await asyncio.to_thread(pdf_to_text, response.content, source=url, max_chars=limit)
        return ToolResult(ok=True, output=text, path=url)
    body = response.text
    text = http_util.html_to_text(body) if "html" in content_type.lower() else body
    if not text.strip():
        return ToolResult(ok=True, output=f"{url} {NO_READABLE_TEXT}", path=url)
    header = f"{url} ({response.status_code}, {content_type or 'unknown type'})"
    return ToolResult(
        ok=True,
        output=http_util.truncate(f"{header}\n\n{text}", max_output_chars(ctx)),
        path=url,
    )


def annotate(infos: list[Any], settings: Any) -> list[Any]:
    """Fill ``ToolInfo.provider`` for the web tools (``tool.list``).

    The string is the configured id, or ``"exa_free → ddgs"`` when that id
    cannot run, so ``snowpea tools list`` shows the same truth the tool output
    does.
    """
    configured = configured_provider(settings)
    provider = search_providers.get(configured)
    label = configured
    if provider is None:
        label = f"{configured} (unknown)"
    elif not provider.available(settings):
        chain = [p for p in search_providers.chain(configured) if p.meta.id != configured]
        answering = next((p.meta.id for p in chain if p.available(settings)), "none")
        label = f"{configured} → {answering}"
    secondary = secondary_provider(settings)
    if secondary and secondary != configured:
        label = f"{label}, then {secondary}"
    for info in infos:
        if getattr(info, "name", "") in ("web_search", "web_extract"):
            info.provider = label
    return infos


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="web_search",
        category="web",
        description=(
            "Search the web and return titles, urls and snippets. Reuses the session's "
            "established Snowpea headless browser for Google search when available. "
            "Otherwise uses the configured search provider and reports who answered."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to search for."},
                "limit": {
                    "type": "integer",
                    "description": f"Results to return (default {DEFAULT_LIMIT}).",
                },
                "provider": {
                    "type": "string",
                    "description": "Choose a search provider directly, skipping headless Google.",
                },
            },
            "required": ["query"],
        },
        permission="network",
        run=web_search,
    ),
    Tool(
        name="web_extract",
        category="web",
        description="Fetch one http(s) page and return its readable text.",
        input_schema={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Page to fetch."}},
            "required": ["url"],
        },
        permission="network",
        run=web_extract,
    ),
)


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "NOTIFIED_ATTR",
    "SEARCH_UNAVAILABLE",
    "TOOLS",
    "URL_BLOCKED",
    "SearchOutcome",
    "annotate",
    "configured_provider",
    "max_output_chars",
    "search_chain",
    "search_header",
    "secondary_provider",
    "unavailable_reason",
    "web_extract",
    "web_search",
]
