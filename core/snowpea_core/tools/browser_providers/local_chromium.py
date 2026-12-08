"""Headless Chromium through Playwright — the default browser provider.

One browser process per daemon, one browser context and page per session, so
cookies and logins from one session never leak into another.  The context is
torn down by ``SessionManager`` when the session closes.

M90 §7.6 (WP7): as the fallback for Jarvis's work, a session may instead be
given a **persistent** profile folder (:meth:`LocalChromiumProvider.use_profile`):
its page then lives in one ``launch_persistent_context`` per folder, shared by
the sessions given the same folder (Jarvis's workers) and kept on disk between
launches.  ``click``, ``type_text`` and ``press`` take an optional ``gate``
(:data:`Gate`) that judges the element the action really lands on before it
runs (``action_policy``).
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from snowpea_core.tools.browser_providers import action_policy
from snowpea_core.tools.browser_providers.base import (
    CONSOLE_BUFFER,
    CONSOLE_LINE_CHARS,
    ActionRefused,
    BrowserNotInstalled,
    BrowserProviderMeta,
    BrowserProviderUnavailable,
    PageState,
)

#: ``gate(action, facts, detail) -> asked``: judges one page action (``"click"``,
#: ``"type"`` with ``detail.submit``, ``"press"`` with ``detail.key``) on the
#: facts :data:`action_policy.FACTS_JS` read; raises :class:`ActionRefused` to
#: stop it, and answers ``True`` when a person was asked (the element is then
#: read again before the action runs).
Gate = Callable[[str, Any, dict[str, Any]], Awaitable[bool]]

#: The facts compared before and after an approval: the control must be the same.
_SAME_CONTROL = ("role", "name", "tag", "isSubmit", "formAction", "inputType", "origin")

#: Characters of page text a snapshot returns before the tool truncates it.
SNAPSHOT_CHARS = 20_000

NAV_TIMEOUT_MS = 30_000

#: The page size a session's context opens with, and so a screenshot's size.
VIEWPORT = {"width": 1280, "height": 800}

#: A screenshot past this many bytes is retaken as a JPEG.
SCREENSHOT_MAX_BYTES = 3 * 1024 * 1024

#: JPEG quality of that retake.
SCREENSHOT_JPEG_QUALITY = 70

#: Longest a key may be held down for ``press``.
MAX_HOLD_MS = 10_000

#: Console message types worth reporting (``log``/``info`` are noise).
CONSOLE_TYPES = frozenset({"error", "warning"})


def _console_line(kind: str, text: str) -> str:
    line = " ".join(str(text or "").split())
    if len(line) > CONSOLE_LINE_CHARS:
        line = line[:CONSOLE_LINE_CHARS] + "…"
    return f"[{kind}] {line}"


def _guarded_route(guard: Any) -> Any:
    """A Playwright route handler that aborts what ``guard(url)`` refuses."""

    async def handle(route: Any) -> None:
        url = str(route.request.url)
        try:
            refused = await asyncio.to_thread(guard, url)
        except Exception:  # noqa: BLE001 - an unjudgeable request is not made
            refused = "the address could not be checked"
        if refused:
            await route.abort("blockedbyclient")
        else:
            await route.continue_()

    return handle


def _same_control(before: Any, after: Any) -> bool:
    if not isinstance(before, dict) or not isinstance(after, dict):
        return before is None and after is None
    if before.get("unknown") or after.get("unknown"):
        return False
    return all(before.get(k) == after.get(k) for k in _SAME_CONTROL)


def _changed(what: str) -> ActionRefused:
    return ActionRefused(
        f"SensitiveActionDenied: the {what} changed while the person was asked, so nothing was "
        "done; read the page again and retry", code="control_changed")


class LocalChromiumProvider:
    """Navigate, click, type, press, scroll, snapshot and screenshot a real headless Chromium."""

    meta = BrowserProviderMeta(
        id="local_chromium",
        label="Local Chromium (Playwright)",
        tier="free",
        key="no key",
        # M90 §7.8: the snowpea provider is the default; this is its fallback.
        default=False,
    )

    def __init__(self, headless: bool = True) -> None:
        self._headless = headless
        self._lock = asyncio.Lock()
        self._playwright: Any = None
        self._browser: Any = None
        #: session id -> (context, page)
        self._pages: dict[str, tuple[Any, Any]] = {}
        #: session id -> console errors/warnings not yet reported
        self._console: dict[str, deque[str]] = {}
        #: M90 review (p3sec-vault): session id -> (depth, console lines from
        #: before) while a vault login fills and submits on its page: the page
        #: is kept from every model-visible read, and what it logged meanwhile
        #: is dropped when the login ends.
        self._entry: dict[str, tuple[int, list[str]]] = {}
        #: Persistent profile folder -> ``async opener(context)`` run once when
        #: its context opens (the vault's pending logout clean-up).
        self.profile_openers: dict[str, Any] = {}
        #: M90 review #1: session id -> ``guard(url) -> refusal | None``, checked on
        #: every request of that session's context (navigations, frames,
        #: subresources, fetches), so a refused address is never connected to.
        self._guards: dict[str, Any] = {}
        #: M90 §7.6: session id -> the persistent profile folder its page lives in.
        self._profiles: dict[str, Path] = {}
        #: profile folder -> its persistent context (one per folder; Chromium
        #: allows one process per profile).
        self._persistent: dict[str, Any] = {}
        #: Sessions whose pages are checked for a login wall (§9.1 source 3).
        self._walls: set[str] = set()

    # -- availability --------------------------------------------------
    def available(self, settings: Any = None) -> bool:
        if settings is not None:
            self._headless = bool(getattr(getattr(settings, "browser", None), "headless", True))
        try:
            import playwright.async_api  # noqa: F401
        except ImportError:
            return False
        return True

    # -- lifecycle -----------------------------------------------------
    async def _ensure_playwright(self) -> Any:
        if self._playwright is not None:
            return self._playwright
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserProviderUnavailable(
                "the playwright package is not installed"
            ) from exc
        self._playwright = await async_playwright().start()
        return self._playwright

    async def _launch_failed(self, exc: Exception) -> Exception:
        if not self._persistent and self._browser is None:
            await self._shutdown_playwright()
        if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
            return BrowserNotInstalled(str(exc))
        return BrowserProviderUnavailable(f"could not start chromium: {exc}")

    async def _ensure_browser(self) -> Any:
        if self._browser is not None:
            return self._browser
        playwright = await self._ensure_playwright()
        try:
            self._browser = await playwright.chromium.launch(headless=self._headless)
        except Exception as exc:  # noqa: BLE001 - playwright raises its own Error type
            raise await self._launch_failed(exc) from exc
        return self._browser

    async def _persistent_context(self, folder: Path) -> Any:
        """The one persistent context of ``folder`` (launched on first use).

        Every request of it passes the guard of the session whose page made it,
        and a request no session's page owns (a popup, a service worker) the
        guard of any session on this folder; with none, it is not made."""
        key = str(folder)
        context = self._persistent.get(key)
        if context is not None:
            return context
        playwright = await self._ensure_playwright()
        try:
            context = await playwright.chromium.launch_persistent_context(
                key, headless=self._headless, viewport=dict(VIEWPORT))
        except Exception as exc:  # noqa: BLE001 - playwright raises its own Error type
            raise await self._launch_failed(exc) from exc
        self._persistent[key] = context

        def guard(url: str, page: Any = None) -> str | None:
            owners = [sid for sid, f in self._profiles.items() if str(f) == key]
            owner = next((sid for sid in owners
                          if page is not None and self._pages.get(sid, (None, None))[1] is page),
                         None)
            chosen = self._guards.get(owner) if owner else None
            if chosen is None:
                chosen = next((self._guards[s] for s in owners if s in self._guards), None)
            if chosen is None:
                return "no address policy for this profile"
            return chosen(url)

        async def handle(route: Any) -> None:
            try:
                page = route.request.frame.page
            except Exception:  # noqa: BLE001 - a service worker's request has no frame
                page = None
            await _guarded_route(lambda url: guard(url, page))(route)

        await context.route("**/*", handle)
        opener = self.profile_openers.get(key)
        if opener is not None:
            try:
                await opener(context)
            except Exception as exc:  # noqa: BLE001 - an owed clean-up not done
                # The profile is not used until its clean-up works (review round 2).
                self._persistent.pop(key, None)
                try:
                    await context.close()
                except Exception:  # noqa: BLE001 - already gone
                    pass
                raise ActionRefused(
                    "this browser profile still has to forget a revoked login's sites and "
                    f"could not ({exc}); it is not used until that works",
                    code="logout_pending") from None
        return context

    async def _page(self, session_id: str) -> Any:
        async with self._lock:
            existing = self._pages.get(session_id)
            if existing is not None:
                return existing[1]
            folder = self._profiles.get(session_id)
            if folder is not None:
                context = await self._persistent_context(folder)
                blank = [p for p in context.pages
                         if p not in [entry[1] for entry in self._pages.values()]]
                page = await context.new_page()
                for extra in blank:  # the launch's own empty first page
                    try:
                        await extra.close()
                    except Exception:  # noqa: BLE001 - already gone
                        pass
            else:
                browser = await self._ensure_browser()
                context = await browser.new_context(viewport=dict(VIEWPORT))
                guard = self._guards.get(session_id)
                if guard is not None:
                    await context.route("**/*", _guarded_route(guard))
                page = await context.new_page()
            page.set_default_timeout(NAV_TIMEOUT_MS)
            self._watch_console(session_id, page)
            self._pages[session_id] = (context, page)
            return page

    def set_guard(self, session_id: str, guard: Any) -> None:
        """Every request of this session's context passes ``guard`` (set before its
        first page; a context made without one is closed by the caller)."""
        self._guards[session_id] = guard

    def unguarded_page(self, session_id: str) -> bool:
        """This session has a context that was made without a guard."""
        return session_id in self._pages and session_id not in self._guards

    def use_profile(self, session_id: str, folder: Path) -> None:
        """M90 §7.6: this session's page lives in the persistent profile ``folder``
        (set before its first page, with :meth:`set_guard`)."""
        self._profiles[session_id] = Path(folder)

    def profile_of(self, session_id: str) -> Path | None:
        return self._profiles.get(session_id)

    def has_page(self, session_id: str) -> bool:
        return session_id in self._pages

    def watch_login_walls(self, session_id: str) -> None:
        """Report a visible password or one-time-code field on this session's
        pages as ``PageState.login_wall`` (§9.1 source 3)."""
        self._walls.add(session_id)

    def _watch_console(self, session_id: str, page: Any) -> None:
        """Buffer the page's console errors/warnings and uncaught exceptions."""
        buffer: deque[str] = deque(maxlen=CONSOLE_BUFFER)
        self._console[session_id] = buffer

        def on_console(message: Any) -> None:
            kind = str(getattr(message, "type", "") or "")
            if kind in CONSOLE_TYPES:
                buffer.append(_console_line(kind, getattr(message, "text", "")))

        def on_pageerror(error: Any) -> None:
            buffer.append(_console_line("pageerror", str(error)))

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)

    def begin_credential_entry(self, session_id: str) -> None:
        """A vault login fills this session's page now (``vault_login``)."""
        depth, before = self._entry.get(session_id, (0, []))
        if not depth:
            before = list(self._console.get(session_id) or ())
        self._entry[session_id] = (depth + 1, before)

    def end_credential_entry(self, session_id: str) -> None:
        """The login ended (any way): drop what the page logged during it."""
        depth, before = self._entry.get(session_id, (0, []))
        if depth > 1:
            self._entry[session_id] = (depth - 1, before)
            return
        self._entry.pop(session_id, None)
        buffer = self._console.get(session_id)
        if buffer is not None:
            buffer.clear()
            buffer.extend(before)

    def _check_entry(self, session_id: str) -> None:
        if session_id in self._entry:
            raise ActionRefused(
                "the page is being logged in to with a saved login; it is not shown, read or "
                "used until browser_login has finished (call it again later)",
                code="login_in_progress")

    def _drain_console(self, session_id: str) -> tuple[str, ...]:
        """The buffered console lines, cleared so each is reported once."""
        buffer = self._console.get(session_id)
        if not buffer:
            return ()
        lines = tuple(buffer)
        buffer.clear()
        return lines

    async def close_session(self, session_id: str) -> None:
        """Drop this session's context; the browser stays up for the others."""
        async with self._lock:
            entry = self._pages.pop(session_id, None)
            self._console.pop(session_id, None)
            self._guards.pop(session_id, None)
            self._walls.discard(session_id)
            folder = self._profiles.pop(session_id, None)
            last = folder is not None and str(folder) not in {
                str(f) for f in self._profiles.values()}
            persistent = self._persistent.pop(str(folder), None) if last else None
        if folder is not None:
            # A persistent profile: close this session's page; the context (and
            # its process) when no other session uses the folder.
            if entry is not None:
                try:
                    await entry[1].close()
                except Exception:  # noqa: BLE001 - a dead page is already closed
                    pass
            if persistent is not None:
                try:
                    await persistent.close()
                except Exception:  # noqa: BLE001 - a dead context is already closed
                    pass
            return
        if entry is None:
            return
        context, _page = entry
        try:
            await context.close()
        except Exception:  # noqa: BLE001 - a dead context is already closed
            pass

    async def close_profile(self, folder: Any) -> None:
        """Close every page on the persistent profile ``folder`` and its context
        (before the folder is deleted: M90 ``jarvis.browser.clearProfile``)."""
        key = str(folder)
        for session_id in [s for s, f in list(self._profiles.items()) if str(f) == key]:
            await self.close_session(session_id)
        async with self._lock:
            context = self._persistent.pop(key, None)
        if context is not None:
            try:
                await context.close()
            except Exception:  # noqa: BLE001 - a dead context is already closed
                pass

    async def close(self) -> None:
        """Close every context and the browser itself."""
        for session_id in list(self._pages) + list(self._profiles):
            await self.close_session(session_id)
        for key in list(self._persistent):
            context = self._persistent.pop(key)
            try:
                await context.close()
            except Exception:  # noqa: BLE001
                pass
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:  # noqa: BLE001
                pass
            self._browser = None
        await self._shutdown_playwright()

    async def _shutdown_playwright(self) -> None:
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:  # noqa: BLE001
                pass
            self._playwright = None

    # -- actions -------------------------------------------------------
    async def _state(
        self, page: Any, session_id: str = "", *, with_text: bool = True
    ) -> PageState:
        if session_id:
            self._check_entry(session_id)
        text = ""
        if with_text:
            try:
                text = await page.inner_text("body")
            except Exception:  # noqa: BLE001 - a page with no body still has a url
                text = ""
        return PageState(
            url=str(page.url or ""),
            title=str(await page.title() or ""),
            text=text[:SNAPSHOT_CHARS],
            console=self._drain_console(session_id),
            login_wall=await self._login_wall(page) if session_id in self._walls else None,
        )

    @staticmethod
    async def _login_wall(page: Any) -> dict[str, Any] | None:
        """A visible password or one-time-code field in the main frame or a frame
        of the same origin (§9.1 source 3), as the host's ``meta.loginWall``."""
        from urllib.parse import urlsplit

        def origin(url: str) -> str:
            parts = urlsplit(url or "")
            return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""

        main = origin(str(page.url or ""))
        for frame in page.frames:
            if frame is not page.main_frame and origin(str(frame.url or "")) != main:
                continue
            try:
                kind = await frame.evaluate(action_policy.LOGIN_WALL_JS)
            except Exception:  # noqa: BLE001 - a frame that went away has no wall
                continue
            if kind in ("password", "otp"):
                return {"origin": main, "tabId": None, "kind": kind}
        return None

    @staticmethod
    async def _facts(handle: Any) -> Any:
        try:
            return await handle.evaluate(action_policy.FACTS_JS)
        except Exception:  # noqa: BLE001 - unreadable: the policy fails closed
            return {"unknown": True}

    @staticmethod
    async def _focused(page: Any) -> Any:
        """The facts of the focused element across the page's frames: ``None``
        when nothing is focused, ``{"unknown": True}`` when the focus is in a
        frame that could not be read."""
        try:
            top = await page.main_frame.evaluate(action_policy.FOCUSED_JS)
        except Exception:  # noqa: BLE001
            return {"unknown": True}
        if not (isinstance(top, dict) and top.get("frame")):
            return top
        for frame in page.frames:
            if frame is page.main_frame:
                continue
            try:
                value = await frame.evaluate(action_policy.FOCUSED_JS)
            except Exception:  # noqa: BLE001 - try the others; unknown at the end
                continue
            if isinstance(value, dict) and not value.get("frame"):
                return value
        return {"unknown": True}

    async def _element(self, page: Any, selector: str) -> Any:
        """The element ``selector`` resolves to, held, so the action lands on
        exactly the node the gate judged."""
        handle = await page.locator(selector).first.element_handle()
        if handle is None:
            raise ActionRefused(f"no element matches {selector!r}", code="no_element")
        return handle

    async def navigate(self, session_id: str, url: str) -> PageState:
        self._check_entry(session_id)
        page = await self._page(session_id)
        await page.goto(url, wait_until="domcontentloaded")
        return await self._state(page, session_id)

    async def click(self, session_id: str, selector: str, *, gate: Gate | None = None
                    ) -> PageState:
        self._check_entry(session_id)
        page = await self._page(session_id)
        if gate is None:
            await page.click(selector)
            return await self._state(page, session_id)
        handle = await self._element(page, selector)
        try:
            facts = await self._facts(handle)
            if await gate("click", facts, {}) and not _same_control(
                    facts, await self._facts(handle)):
                raise _changed("control")
            await handle.click()
        finally:
            await _dispose(handle)
        return await self._state(page, session_id)

    async def type_text(
        self, session_id: str, selector: str, text: str, *, submit: bool = False,
        gate: Gate | None = None,
    ) -> PageState:
        self._check_entry(session_id)
        page = await self._page(session_id)
        if gate is None:
            await page.fill(selector, text)
            if submit:
                await page.press(selector, "Enter")
            return await self._state(page, session_id)
        handle = await self._element(page, selector)
        try:
            facts = await self._facts(handle)
            if await gate("type", facts, {"submit": submit}) and not _same_control(
                    facts, await self._facts(handle)):
                raise _changed("field")
            await handle.fill(text)
            if submit:
                await handle.press("Enter")
        finally:
            await _dispose(handle)
        return await self._state(page, session_id)

    async def scroll(self, session_id: str, delta_y: int) -> PageState:
        self._check_entry(session_id)
        page = await self._page(session_id)
        await page.mouse.wheel(0, delta_y)
        return await self._state(page, session_id)

    async def snapshot(self, session_id: str) -> PageState:
        self._check_entry(session_id)
        page = await self._page(session_id)
        return await self._state(page, session_id)

    async def press(self, session_id: str, key: str, *, hold_ms: int = 0,
                    gate: Gate | None = None) -> PageState:
        """Press ``key`` (``"w"``, ``"ArrowUp"``, ``"Control+a"``) on the focused page.

        With ``hold_ms`` the key is held down that long, so a game loop that
        polls key state (WASD movement) sees it pressed across frames.
        """
        self._check_entry(session_id)
        page = await self._page(session_id)
        if gate is not None:
            facts = await self._focused(page)
            if await gate("press", facts, {"key": key}) and not _same_control(
                    facts, await self._focused(page)):
                raise _changed("focused element")
        hold = max(0, min(int(hold_ms or 0), MAX_HOLD_MS))
        if hold:
            parts = key.split("+")
            modifiers, main = parts[:-1], parts[-1] or "+"
            for modifier in modifiers:
                await page.keyboard.down(modifier)
            await page.keyboard.down(main)
            await asyncio.sleep(hold / 1000)
            await page.keyboard.up(main)
            for modifier in reversed(modifiers):
                await page.keyboard.up(modifier)
        else:
            await page.keyboard.press(key)
        return await self._state(page, session_id)

    async def screenshot(
        self, session_id: str, *, full_page: bool = False, selector: str | None = None
    ) -> PageState:
        """A PNG of the viewport, the whole page, or one element.

        A screenshot too large for a model is downscaled (when Pillow is
        installed) and, failing that, retaken as a JPEG.
        """
        self._check_entry(session_id)
        from snowpea_core.attachments.model import downscale_image

        page = await self._page(session_id)

        async def take(**options: Any) -> bytes:
            if selector:
                return await page.locator(selector).first.screenshot(**options)
            return await page.screenshot(full_page=full_page, **options)

        data, mime = downscale_image(await take(type="png"), "image/png")
        if len(data) > SCREENSHOT_MAX_BYTES:
            data = await take(type="jpeg", quality=SCREENSHOT_JPEG_QUALITY)
            data, mime = downscale_image(data, "image/jpeg")
        state = await self._state(page, session_id, with_text=False)
        return PageState(
            url=state.url, title=state.title, console=state.console, image=data, image_mime=mime
        )

    async def console(self, session_id: str) -> PageState:
        """The console errors/warnings buffered since the last report."""
        self._check_entry(session_id)
        page = await self._page(session_id)
        return await self._state(page, session_id, with_text=False)


async def _dispose(handle: Any) -> None:
    try:
        await handle.dispose()
    except Exception:  # noqa: BLE001 - a handle of a closed page is gone already
        pass


__all__ = [
    "Gate",
    "MAX_HOLD_MS",
    "NAV_TIMEOUT_MS",
    "SCREENSHOT_MAX_BYTES",
    "SNAPSHOT_CHARS",
    "VIEWPORT",
    "LocalChromiumProvider",
]
