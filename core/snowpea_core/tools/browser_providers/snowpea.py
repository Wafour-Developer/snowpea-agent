"""``snowpea`` browser provider: the default browser of every agent (M90 §7.8, WP28).

It is not a browser itself.  For a session's built-in ``browser_*`` call it
resolves, in this order (§7.8.2):

1. **The session's own browser host** (a browser-opened session, or
   ``hostToolsFrom``): ``resolve_for_session`` answers ``host`` before this
   provider is asked, as before.
2. **The headless module** (``browser_agents``): the ``agents`` process of the
   session's profile key (its root session id, or ``job-<id>`` for a routine),
   or the ``jarvis`` instance for Jarvis's own workers.  The call is forwarded
   to that host's tool of the same name, with the built-in's arguments
   (``host.py`` does the same for a session's own host).  Only
   :data:`browser_agents.FORWARDED_TOOLS` are ever forwarded.
3. **``local_chromium``** (Playwright), with one notice for the session.

The choice is sticky for the session (``Session.agent_browser``): once on
Chromium, a session stays there, so its pages and refs stay valid.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from snowpea_core.tools.browser_providers.base import BrowserProviderMeta, PageState

META = BrowserProviderMeta(
    id="snowpea",
    label="Snowpea browser",
    tier="free",
    key="no key",
    default=True,
)

#: The notice of a session that falls back to Chromium, by reason (§7.8.2 step 3).
NOTICE_NOT_INSTALLED = (
    "The snowpea browser module is not installed, so this session uses Playwright Chromium. "
    "Install it: `snowpea install browser` (or Settings › Browser)."
)
NOTICE_BUSY = (
    "{cap} sessions already use the snowpea browser (browser.agents.maxSessions), so this "
    "session uses Playwright Chromium."
)
NOTICE_JARVIS_CHROMIUM = (
    "Jarvis's browser work uses Playwright Chromium with its own profile "
    "(jarvis.browser.provider: chromium)."
)
NOTICE_OTHER = (
    "The snowpea browser could not be used ({reason}), so this session uses Playwright "
    "Chromium."
)


@dataclass
class Route:
    """Where one call goes: a host's surface id, or a fallback provider."""

    surface: str | None = None
    role: str | None = None
    key: str | None = None
    fallback: Any = None
    notice: str | None = None
    #: The call fails with this (no fallback): Jarvis's browser is off, or a
    #: session already on the module lost it (its pages must not move).
    error: str | None = None


def _chromium_sessions(core: Any, session: Any) -> int:
    """Open sessions (other than ``session``) browsing on the Chromium fallback."""
    sessions = getattr(core, "sessions", None)
    if sessions is None:
        return 0
    return sum(1 for s in sessions.all()
               if s is not session and getattr(s, "agent_browser", None) == "chromium"
               and getattr(s, "closed_at", None) is None)


def _jarvis_browser_off(core: Any) -> bool:
    browser = getattr(getattr(core.settings, "jarvis", None), "browser", None)
    return getattr(browser, "provider", "auto") == "off"


def notice_for(exc: Any, cap: int) -> str:
    code = getattr(exc, "code", "")
    if code in ("not_installed", "incompatible", "no_agents_role"):
        if code == "not_installed":
            return NOTICE_NOT_INSTALLED
        return NOTICE_OTHER.format(reason=str(exc))
    if code == "agents_busy":
        return NOTICE_BUSY.format(cap=cap)
    if code == "chromium":
        return NOTICE_JARVIS_CHROMIUM
    return NOTICE_OTHER.format(reason=str(exc) or code or "unavailable")


class SnowpeaBrowserProvider:
    """Routes a session's built-in ``browser_*`` calls (see the module doc)."""

    meta = META

    def __init__(self) -> None:
        self._core: Any = None

    def bind(self, core: Any) -> SnowpeaBrowserProvider:
        self._core = core
        return self

    def available(self, settings: Any = None) -> bool:
        return True

    @staticmethod
    def _chromium() -> Any:
        from snowpea_core.tools import browser_providers

        return browser_providers.get("local_chromium")

    async def route(self, ctx: Any) -> Route:
        """Step 2 or 3 for ``ctx.session`` (step 1 never reaches this provider)."""
        from snowpea_core import browser_agents

        session = getattr(ctx, "session", None)
        core = getattr(ctx, "core", None)
        if session is None or core is None or getattr(core, "paths", None) is None:
            return Route(fallback=self._chromium(), role="agents")
        if browser_agents.jarvis_worker(core, session):
            role, key = "jarvis", None
        else:
            role, key = "agents", await browser_agents.profile_key_for(core, session)
        if role == "jarvis" and _jarvis_browser_off(core):
            # Review #1: off means no browser for Jarvis's work, not Chromium.
            return Route(role=role, error="the Jarvis browser is off (jarvis.browser.provider)")
        if getattr(session, "agent_browser", None) == "chromium":
            return Route(fallback=self._chromium(), role=role)
        service = browser_agents.service_of(core)
        try:
            surface = await service.ensure(role, key, session_id=session.id)
        except browser_agents.BrowserUnavailable as exc:
            if getattr(session, "agent_browser", None) == "module":
                # Review #9: sticky; its tabs and refs live in that browser.
                return Route(role=role, error=(
                    f"the snowpea browser of this session is not available now ({exc}); "
                    "try again shortly"))
            cap = int(getattr(getattr(core.settings.browser, "agents", None), "maxSessions", 8))
            if _chromium_sessions(core, session) >= cap:
                # P3 review (Medium): the fallback is bounded too, by the same cap.
                return Route(role=role, error=(
                    f"{cap} sessions already browse on Playwright Chromium "
                    "(browser.agents.maxSessions); close one, or install the snowpea browser"))
            session.agent_browser = "chromium"
            return Route(fallback=self._chromium(), notice=notice_for(exc, cap), role=role)
        session.agent_browser = "module"
        return Route(surface=surface, role=role, key=key)

    async def forward(self, ctx: Any, route: Route, name: str, args: dict[str, Any]) -> Any:
        """Run ``name`` on the routed host with the built-in's arguments."""
        from snowpea_core import browser_agents
        from snowpea_core.tools.host_tools import HOST_TOOLS
        from snowpea_core.tools.registry import ToolResult

        if name not in browser_agents.FORWARDED_TOOLS:
            return ToolResult(ok=False, error=f"{name} is not a snowpea browser tool")
        tool = HOST_TOOLS.tool_on(route.surface, name)
        if tool is None:
            return ToolResult(
                ok=False, error=f"{name}: the snowpea browser does not provide it in this build"
            )
        service = browser_agents.service_of(ctx.core)
        # Review #9: a lease for the whole call, approvals it waits on included.
        with service.lease(str(route.role), route.key):
            return await tool.run(ctx, dict(args))

    # The provider interface without a session context (nothing in core calls
    # these for ``snowpea``: ``tools/browser`` routes first).  Core's own
    # Chromium answers, as the old default did.
    async def navigate(self, session_id: str, url: str) -> PageState:
        return await self._chromium().navigate(session_id, url)

    async def click(self, session_id: str, selector: str) -> PageState:
        return await self._chromium().click(session_id, selector)

    async def type_text(
        self, session_id: str, selector: str, text: str, *, submit: bool = False
    ) -> PageState:
        return await self._chromium().type_text(session_id, selector, text, submit=submit)

    async def scroll(self, session_id: str, delta_y: int) -> PageState:
        return await self._chromium().scroll(session_id, delta_y)

    async def snapshot(self, session_id: str) -> PageState:
        return await self._chromium().snapshot(session_id)

    async def screenshot(
        self, session_id: str, *, full_page: bool = False, selector: str | None = None
    ) -> PageState:
        return await self._chromium().screenshot(
            session_id, full_page=full_page, selector=selector)

    async def console(self, session_id: str) -> PageState:
        return await self._chromium().console(session_id)

    async def press(self, session_id: str, key: str, *, hold_ms: int = 0) -> PageState:
        return await self._chromium().press(session_id, key, hold_ms=hold_ms)

    async def close_session(self, session_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


SNOWPEA_BROWSER = SnowpeaBrowserProvider()

__all__ = ["META", "NOTICE_NOT_INSTALLED", "SNOWPEA_BROWSER", "Route", "SnowpeaBrowserProvider"]
