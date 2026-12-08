"""The ``browser_*`` tools, delegated to the configured browser provider.

Each session gets its own browser context, keyed by session id, and
``SessionManager`` closes it when the session ends.
"""

from __future__ import annotations

import asyncio
import base64
import os
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from snowpea_core.tools import browser_providers, http_util
from snowpea_core.tools.browser_providers import action_policy, url_policy
from snowpea_core.tools.browser_providers.base import (
    ActionRefused,
    BrowserNotInstalled,
    BrowserProviderUnavailable,
    LoginHandoffNeeded,
    PageState,
)
from snowpea_core.tools.browser_providers.local_chromium import MAX_HOLD_MS
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult
from snowpea_core.tools.web import max_output_chars

BROWSER_NOT_INSTALLED = "browser_not_installed"
BROWSER_UNAVAILABLE = "browser_provider_unavailable"

DEFAULT_SCROLL = 600


def _policed(provider: Any) -> bool:
    """Core's own Chromium applies the url policy; a connected browser has its own."""
    return getattr(getattr(provider, "meta", None), "id", None) == "local_chromium"


async def _url_refusal(ctx: ToolContext, url: str, role: str | None = None) -> str | None:
    session, core = getattr(ctx, "session", None), getattr(ctx, "core", None)
    if role is not None:
        # The snowpea provider's fallback: the agent browser's policy (review #1).
        return await asyncio.to_thread(url_policy.agent_refusal, url, session, core, role)
    return await asyncio.to_thread(url_policy.refusal, url, session, core)


def _can_see_images(ctx: ToolContext) -> bool:
    from snowpea_core.tools.view_image import session_can_use_images

    try:
        return session_can_use_images(ctx)
    except Exception:  # noqa: BLE001 - a core without a provider registry: let it through
        return True


def _result(ctx: ToolContext, state: PageState) -> ToolResult:
    output = http_util.truncate(state.render(), max_output_chars(ctx))
    if state.image is None:
        return ToolResult(ok=True, output=output, path=state.url or None)
    from snowpea_core.tools.view_image import image_dimensions

    width, height = image_dimensions(state.image, state.image_mime)
    size = f"{width}×{height}" if width and height else "unknown size"
    extension = state.image_mime.rsplit("/", 1)[-1]
    head = f"screenshot attached: {size} {state.image_mime} ({max(1, len(state.image) // 1024)} KB)"
    return ToolResult(
        ok=True,
        output=f"{head}\n{output}".strip(),
        path=state.url or None,
        meta={
            "image": {
                "bytes_b64": base64.b64encode(state.image).decode("ascii"),
                "mime": state.image_mime,
                "name": f"browser-screenshot.{extension}",
                "width": width,
                "height": height,
            }
        },
    )


async def _act(
    ctx: ToolContext,
    action: Callable[[Any], Awaitable[PageState]],
    *,
    url: str | None = None,
    render: Callable[[PageState], ToolResult] | None = None,
    forward: tuple[str, dict[str, Any]] | None = None,
    gated: Gated | None = None,
) -> ToolResult:
    """Run one provider action and turn its failures into tool errors.

    On core's own Chromium the url policy (``url_policy``) is checked before a
    navigation to ``url`` and again on the page every action lands on, so a
    redirect or a clicked link into a refused address returns no page content.

    ``gated``: the same action with an action-policy gate, used instead of
    ``action`` when Chromium stands in for the snowpea browser (M90 §7.6).
    """
    settings = getattr(ctx.core, "settings", None)
    session = getattr(ctx, "session", None)
    if browser_providers.browser_locked(session) and not browser_providers.host_browser_attached(
        session
    ):
        # Never fall back to core's own headless browser: the user would see
        # nothing while the agent says it opened the page (addendum 9).
        return ToolResult(
            ok=False,
            error=f"{browser_providers.HOST_UNAVAILABLE}: "
            f"{browser_providers.HOST_UNAVAILABLE_MESSAGE}",
            meta={"code": browser_providers.HOST_UNAVAILABLE},
        )
    provider = browser_providers.resolve_for_session(settings, session)
    notice: str | None = None
    role: str | None = None
    if provider.meta.id == "snowpea" and forward is not None:
        # M90 §7.8: the session's headless snowpea browser, else Chromium.
        route = await provider.route(ctx)
        if route.error:
            return ToolResult(ok=False, error=f"{BROWSER_UNAVAILABLE}: {route.error}")
        if route.surface is not None:
            if url:
                # Review #11: core's own floor before the call leaves core.
                refused = await asyncio.to_thread(
                    url_policy.agent_refusal, url, session, ctx.core, "jarvis"
                    if route.role == "jarvis" else "module")
                if refused and (route.role == "jarvis" or "private" not in refused):
                    return ToolResult(ok=False, error=refused,
                                      meta={"code": url_policy.URL_BLOCKED})
            return await provider.forward(ctx, route, forward[0], forward[1])
        provider, notice, role = route.fallback, route.notice, route.role or "agents"
        checked = _checks_actions(provider) and gated is not None
        if role == "jarvis" and forward[0] in MUTATING_TOOLS and not checked:
            # Without the action policy nothing tells a submit from a click, and
            # every send-like step of Jarvis's is the person's (§7.4, Q8).
            return with_notice(ToolResult(ok=False, error=(
                f"{forward[0]} is not available to Jarvis's work on this browser (no action "
                "check there); read the page, and ask the person to act")), notice)
        refused = await _guard_fallback(ctx, provider, role)
        if refused:
            return with_notice(ToolResult(ok=False, error=refused), notice)
        if checked and gated is not None:  # (``gated`` repeated for the type checker)
            # M90 §7.6 (WP7): the element the action lands on is judged first
            # (send asks, payment is denied, no typing into secret fields).
            gate = _action_gate(ctx, role, forward[0])
            action = lambda p: gated(p, gate)  # noqa: E731
    elif provider.meta.id == "local_chromium":
        notice = switch_notice(ctx)
    result = await _act_on(ctx, provider, action, url=url, render=render, role=role)
    return with_notice(result, notice)


#: Built-ins that change a page (no fallback for Jarvis's work without an action check).
MUTATING_TOOLS = frozenset({"browser_click", "browser_type", "browser_press"})

#: A gated provider action: ``gated(provider, gate)``.
Gated = Callable[[Any, Any], Awaitable[PageState]]


def _checks_actions(provider: Any) -> bool:
    """The provider reads the element under an action for :func:`_action_gate`
    (core's own Chromium does; a fake or another provider may not)."""
    return callable(getattr(provider, "watch_login_walls", None))


#: The approval card's note on a page action the policy classed ``send``.
SEND_NOTE = ("This page action may submit, send, post, publish or delete something on the "
             "site: {reason}.")


def _action_gate(ctx: ToolContext, role: str, tool_name: str) -> Any:
    """The gate (``local_chromium.Gate``) of one ``browser_*`` call in a session
    on the Chromium fallback (M90 §7.4, §7.6, §7.8.4):

    * typing into a password or one-time-code field: refused,
      ``LoginHandoffNeeded`` with ``meta.loginWall`` (the browser's B2);
      a payment-card field: refused (card details are never typed by the agent);
    * ``pay``: denied, nobody is asked;
    * ``send``: an approval in the session.  Jarvis's work: the person's alone
      (``person_only``), whatever the mode or a delegation grant says (Q8).
      Other sessions: the session's normal routing (mode, allowlist, approver);
    * ``none``: runs.
    """

    async def gate(kind: str, facts: Any, detail: dict[str, Any]) -> bool:
        target = action_policy.facts_of(facts)
        if kind == "click":
            verdict = action_policy.judge_click(target)
        elif kind == "type":
            verdict = action_policy.judge_type(target, submit=bool(detail.get("submit")))
        else:
            verdict = action_policy.judge_press(target, str(detail.get("key") or ""))
        origin = target.origin if isinstance(target, action_policy.ElementFacts) else ""
        if verdict.cls == "secret" and verdict.secret == "card":
            raise ActionRefused(
                f"SensitiveActionDenied: {verdict.reason}: card details are never typed by the "
                "agent; stop and ask the person", code="payment_denied")
        if verdict.cls == "secret":
            login = ("give Jarvis a saved login for this site, or log in through the hand-off"
                     if role == "jarvis" else "log in themselves")
            raise LoginHandoffNeeded(
                f"LoginHandoffNeeded: {verdict.reason}{' on ' + origin if origin else ''} is "
                "refused: the agent never types a password or a one-time code. Stop and ask "
                f"the person to {login}.", origin=origin, kind=verdict.secret or "password")
        if verdict.cls == "none":
            return False
        if verdict.cls == "pay":
            raise ActionRefused(
                f"SensitiveActionDenied: {verdict.reason} looks like a purchase or payment, "
                "which the agent browser never does; stop at the review page and tell the "
                "person", code="payment_denied")
        return await _ask_send(ctx, role, tool_name, verdict.reason, origin)

    return gate


async def _ask_send(ctx: ToolContext, role: str, tool_name: str, reason: str, origin: str
                    ) -> bool:
    """Ask for one send-class page action; raise when it is not allowed.
    ``True`` when someone was asked (the element is then read again)."""
    from snowpea_core.permissions.policy import MODE_MATRIX
    from snowpea_core.security import enforce

    session, core = ctx.session, ctx.core
    denied = f"SensitiveActionDenied: {reason} needs approval and was not allowed"
    if getattr(session, "read_only", False):
        raise ActionRefused(f"{denied} (a read-only delegation sends nothing)",
                            code="send_denied")
    args: dict[str, Any] = {"action": reason, **({"site": origin} if origin else {})}
    matrix = MODE_MATRIX.get(getattr(session, "mode", ""), {}).get("send", "ask")
    common: dict[str, Any] = {
        "risk": "high", "unattended": getattr(session, "origin_conn", None) is None,
        "cancel_event": getattr(session, "interrupt", None),
        "note": SEND_NOTE.format(reason=reason), "site": origin or None, "tags": ("send",),
    }
    if role == "jarvis":
        # §7.4 / Q8: every send of Jarvis's browser work is the person's; the
        # mode may only deny, and nothing is remembered.
        if matrix == "deny":
            raise ActionRefused(f"{denied} (the session's mode)", code="send_denied")
        decision = await core.approvals.request(session, tool_name, args, cacheable=False,
                                                person_only=True, scope_hint="once", **common)
    else:
        tool = core.tools.get(tool_name, session)
        verdict = core.policy.decide(session.mode, "send", tool, args, session,
                                     checks_off=not enforce.enabled(core.settings))
        if verdict == "deny":
            raise ActionRefused(f"{denied} (the session's mode)", code="send_denied")
        if verdict == "allow":
            return False
        if origin and core.allowlist.matches(tool, args, workdir=session.workdir, site=origin):
            return False
        decision = await core.approvals.request(
            session, tool_name, args, scope_hint="site" if origin else "once", **common)
    if not decision.allowed:
        raise ActionRefused(f"{denied}: declined", code="send_denied")
    return True


async def _guard_fallback(ctx: ToolContext, provider: Any, role: str) -> str | None:
    """Review #1: Chromium as the snowpea provider's fallback follows the agent
    browser's url policy on EVERY request of the session's context."""
    session = ctx.session
    core = ctx.core
    set_guard = getattr(provider, "set_guard", None)
    if set_guard is None:
        return None
    folder = None
    if role == "jarvis" and callable(getattr(provider, "use_profile", None)):
        # §7.6: Jarvis's work keeps its logins in a persistent profile of its
        # own (never the person's, never a project session's).
        from snowpea_core import browser_agents

        try:
            folder = await asyncio.to_thread(
                browser_agents.ensure_chromium_profile, Path(core.paths.home))
        except (browser_agents.BrowserUnavailable, OSError) as exc:
            return f"{BROWSER_UNAVAILABLE}: Jarvis's Chromium profile cannot be used ({exc})"
    stale = getattr(provider, "unguarded_page", lambda _sid: False)(session.id)
    if folder is not None and provider.profile_of(session.id) != folder:
        # A page made outside the profile (never expected) is not carried over.
        stale = stale or provider.has_page(session.id)
    if stale:
        await provider.close_session(session.id)

    def guard(url: str) -> str | None:
        return url_policy.agent_refusal(url, session, core, role)

    set_guard(session.id, guard)
    if folder is not None:
        provider.use_profile(session.id, folder)
        openers = getattr(provider, "profile_openers", None)
        if isinstance(openers, dict):
            # A revoked vault login's cookies are cleared when the profile opens.
            from snowpea_core.jarvis import vault_cleanup

            openers[str(folder)] = vault_cleanup.chromium_opener(core)
    if _checks_actions(provider):
        provider.watch_login_walls(session.id)
    return None


async def _act_on(
    ctx: ToolContext,
    provider: Any,
    action: Callable[[Any], Awaitable[PageState]],
    *,
    url: str | None,
    render: Callable[[PageState], ToolResult] | None,
    role: str | None = None,
) -> ToolResult:
    """``role``: Chromium as the snowpea provider's fallback for that role's
    session (the agent browser's policy, review #1); ``None``: the old rules."""
    settings = getattr(ctx.core, "settings", None)
    if not provider.available(settings):
        return ToolResult(
            ok=False,
            error=f"{BROWSER_UNAVAILABLE}: {provider.meta.label} is not usable in this install",
        )
    policed = _policed(provider)
    if policed and url:
        refused = await _url_refusal(ctx, url, role)
        if refused:
            return ToolResult(ok=False, error=refused, meta={"code": url_policy.URL_BLOCKED})
    try:
        state = await action(provider)
    except BrowserNotInstalled as exc:
        return ToolResult(
            ok=False,
            error=(
                f"{BROWSER_NOT_INSTALLED}: chromium is not downloaded. "
                f"Run `{BrowserNotInstalled.hint}`. ({exc})"
            ),
        )
    except BrowserProviderUnavailable as exc:
        return ToolResult(ok=False, error=f"{BROWSER_UNAVAILABLE}: {exc}")
    except ActionRefused as exc:
        return ToolResult(ok=False, error=str(exc), meta={"code": exc.code, **exc.meta})
    except Exception as exc:  # noqa: BLE001 - playwright raises its own Error type
        return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
    if policed and state.url and state.url != url:
        refused = await _url_refusal(ctx, state.url, role)
        if refused:
            return ToolResult(
                ok=False,
                error=f"the page moved to {state.url}, which is refused — {refused}",
                meta={"code": url_policy.URL_BLOCKED},
            )
    return with_login_wall((render or (lambda s: _result(ctx, s)))(state), state.login_wall)


#: The line a result carries while its page shows a login wall (§9.1 source 3).
LOGIN_WALL_LINE = ("[login wall] This page asks to sign in ({kind} field on {origin}). Do not "
                   "type a password or code: use a saved login if one was given, or stop and "
                   "ask the person to log in.")


def with_login_wall(result: ToolResult, wall: dict[str, Any] | None) -> ToolResult:
    """``result`` with ``meta.loginWall`` (the browser host's shape) and a line
    for the model, when the page shows a password or one-time-code field."""
    if not wall or not result.ok:
        return result
    line = LOGIN_WALL_LINE.format(kind=wall.get("kind", "password"),
                                  origin=wall.get("origin") or "this site")
    return replace(result, output="\n\n".join(p for p in (result.output, line) if p),
                   meta={**(result.meta or {}), "loginWall": dict(wall)})


def with_notice(result: ToolResult, notice: str | None) -> ToolResult:
    """``result`` with a one-time notice in front (M90 §7.8.2 step 3, §7.8.6)."""
    if not notice:
        return result
    meta = {**(result.meta or {}), "notice": notice}
    if result.ok:
        text = "\n\n".join(part for part in (f"[notice] {notice}", result.output) if part)
        return replace(result, output=text, meta=meta)
    error = "\n".join(part for part in (result.error, f"[notice] {notice}") if part)
    return replace(result, error=error, meta=meta)


#: The one-time offer to an install whose setup stored ``local_chromium`` (§7.8.6, A3).
SWITCH_NOTICE = (
    "Agents can now use the snowpea browser instead of Playwright Chromium. To switch, set "
    "Settings › Browser › provider to Snowpea browser (browser.provider: snowpea)."
)
SWITCH_NOTICE_FILE = "switch-offered.json"


def switch_notice(ctx: ToolContext) -> str | None:
    """:data:`SWITCH_NOTICE`, once per home, when a stored ``local_chromium`` was
    not the person's own choice (``browser.providerChosenBy`` is not ``person``)."""
    import json

    core = getattr(ctx, "core", None)
    paths = getattr(core, "paths", None)
    browser_settings = getattr(getattr(core, "settings", None), "browser", None)
    if paths is None or browser_settings is None:
        return None
    if getattr(browser_settings, "provider", None) != "local_chromium":
        return None
    if getattr(browser_settings, "providerChosenBy", None) == "person":
        return None
    session = getattr(ctx, "session", None)
    if browser_providers.is_browser_session(session):
        return None
    # Review #12: only where a person reads it (not a routine, a worker or a
    # session nobody is attached to), so the one offer is not used up unseen.
    from snowpea_core.server.person_gate import is_person

    conn = getattr(session, "origin_conn", None)
    if getattr(session, "unattended", False) or conn is None or not is_person(conn):
        return None
    folder = Path(paths.home) / "browser"
    marker = folder / SWITCH_NOTICE_FILE
    try:
        if marker.exists() or marker.is_symlink():
            return None
        if folder.is_symlink():
            return None
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"offered": True}, handle)
    except OSError:
        return None
    return SWITCH_NOTICE


async def browser_navigate(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    url = str(args.get("url", "")).strip()
    if not url:
        return ToolResult(ok=False, error="url is required")
    if not url.lower().startswith(("http://", "https://", "file://", "about:")):
        url = f"https://{url}"
    return await _act(ctx, lambda p: p.navigate(ctx.session.id, url), url=url,
                      forward=("browser_navigate", {**args, "url": url}))


async def browser_click(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    selector = str(args.get("selector", "")).strip()
    if not selector:
        return ToolResult(ok=False, error="selector is required")
    return await _act(ctx, lambda p: p.click(ctx.session.id, selector),
                      forward=("browser_click", {**args, "selector": selector}),
                      gated=lambda p, g: p.click(ctx.session.id, selector, gate=g))


async def browser_type(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    selector = str(args.get("selector", "")).strip()
    if not selector:
        return ToolResult(ok=False, error="selector is required")
    text = str(args.get("text", ""))
    submit = bool(args.get("submit", False))
    return await _act(ctx, lambda p: p.type_text(ctx.session.id, selector, text, submit=submit),
                      forward=("browser_type", {**args, "selector": selector, "text": text,
                                                "submit": submit}),
                      gated=lambda p, g: p.type_text(ctx.session.id, selector, text,
                                                     submit=submit, gate=g))


async def browser_scroll(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        delta = int(args.get("deltaY", DEFAULT_SCROLL))
    except (TypeError, ValueError):
        delta = DEFAULT_SCROLL
    return await _act(ctx, lambda p: p.scroll(ctx.session.id, delta),
                      forward=("browser_scroll", {**args, "deltaY": delta}))


async def browser_snapshot(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return await _act(ctx, lambda p: p.snapshot(ctx.session.id),
                      forward=("browser_snapshot", dict(args)))


async def browser_screenshot(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    if not _can_see_images(ctx):
        return ToolResult(
            ok=False,
            error=(
                "this model cannot see images; use browser_snapshot for the page text and "
                "browser_console for its errors, or switch to a vision-capable model with /model"
            ),
        )
    full_page = bool(args.get("full_page", False))
    selector = str(args.get("selector") or "").strip() or None
    return await _act(
        ctx,
        lambda p: p.screenshot(ctx.session.id, full_page=full_page, selector=selector),
        forward=("browser_screenshot", {**args, "full_page": full_page,
                                         **({"selector": selector} if selector else {})}),
    )


def _render_console(ctx: ToolContext, state: PageState) -> ToolResult:
    head = f"{state.title}\n{state.url}".strip()
    if state.console:
        body = "\n".join(f"- {line}" for line in state.console)
        text = f"{head}\n\nConsole errors and warnings since the last report:\n{body}"
    else:
        text = f"{head}\n\nNo console errors or warnings since the last report."
    return ToolResult(
        ok=True, output=http_util.truncate(text.strip(), max_output_chars(ctx)), path=state.url
    )


async def browser_console(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return await _act(
        ctx, lambda p: p.console(ctx.session.id), render=lambda s: _render_console(ctx, s),
        forward=("browser_console", dict(args)),
    )


async def browser_press(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    raw = str(args.get("key", ""))
    key = "Space" if raw == " " or raw.strip().lower() == "space" else raw.strip()
    if not key:
        return ToolResult(ok=False, error="key is required")
    try:
        hold_ms = int(args.get("hold_ms") or 0)
    except (TypeError, ValueError):
        return ToolResult(ok=False, error="hold_ms must be a whole number of milliseconds")
    hold_ms = max(0, min(hold_ms, MAX_HOLD_MS))
    return await _act(ctx, lambda p: p.press(ctx.session.id, key, hold_ms=hold_ms),
                      forward=("browser_press", {**args, "key": key, "hold_ms": hold_ms}),
                      gated=lambda p, g: p.press(ctx.session.id, key, hold_ms=hold_ms, gate=g))


_SELECTOR = {"type": "string", "description": "CSS selector for the target element."}


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="browser_navigate",
        category="browser",
        description="Open a url in this session's browser and return the page text.",
        input_schema={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Page to open."}},
            "required": ["url"],
        },
        permission="network",
        run=browser_navigate,
    ),
    Tool(
        name="browser_click",
        category="browser",
        description="Click the first element matching a CSS selector.",
        input_schema={
            "type": "object",
            "properties": {"selector": _SELECTOR},
            "required": ["selector"],
        },
        permission="network",
        run=browser_click,
    ),
    Tool(
        name="browser_type",
        category="browser",
        description="Fill a form field, optionally pressing Enter afterwards.",
        input_schema={
            "type": "object",
            "properties": {
                "selector": _SELECTOR,
                "text": {"type": "string", "description": "Text to type."},
                "submit": {"type": "boolean", "description": "Press Enter after typing."},
            },
            "required": ["selector", "text"],
        },
        permission="network",
        run=browser_type,
    ),
    Tool(
        name="browser_scroll",
        category="browser",
        description="Scroll the page vertically; a negative deltaY scrolls up.",
        input_schema={
            "type": "object",
            "properties": {
                "deltaY": {
                    "type": "integer",
                    "description": f"Pixels to scroll (default {DEFAULT_SCROLL}).",
                }
            },
        },
        permission="network",
        run=browser_scroll,
    ),
    Tool(
        name="browser_snapshot",
        category="browser",
        description="Return the current page's url, title and visible text.",
        input_schema={"type": "object", "properties": {}},
        permission="network",
        run=browser_snapshot,
    ),
    Tool(
        name="browser_screenshot",
        category="browser",
        description=(
            "Capture the current page (the 1280x800 viewport, the full page, or one "
            "element) and attach it as an image you can see. Use it to check a UI, "
            "canvas or WebGL game you built; console errors are listed with it."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "full_page": {
                    "type": "boolean",
                    "description": "Capture the whole scrollable page, not just the viewport.",
                },
                "selector": {
                    "type": "string",
                    "description": "CSS selector of one element to capture instead.",
                },
            },
        },
        permission="network",
        run=browser_screenshot,
    ),
    Tool(
        name="browser_console",
        category="browser",
        description=(
            "Return the page's console errors, warnings and uncaught exceptions "
            "since the last report (each is reported once)."
        ),
        input_schema={"type": "object", "properties": {}},
        permission="network",
        run=browser_console,
    ),
    Tool(
        name="browser_press",
        category="browser",
        description=(
            'Press a key or key combo on the page, no selector needed ("w", '
            '"ArrowUp", "Space", "Enter", "Control+a"). hold_ms keeps it held '
            "down, e.g. to move a game character."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "Playwright key name or combo, e.g. w, ArrowUp, Control+a.",
                },
                "hold_ms": {
                    "type": "integer",
                    "description": f"Hold the key down this long (0-{MAX_HOLD_MS} ms).",
                },
            },
            "required": ["key"],
        },
        permission="network",
        run=browser_press,
    ),
)


__all__ = [
    "BROWSER_NOT_INSTALLED",
    "BROWSER_UNAVAILABLE",
    "DEFAULT_SCROLL",
    "TOOLS",
    "browser_click",
    "browser_console",
    "browser_navigate",
    "browser_press",
    "browser_screenshot",
    "browser_scroll",
    "browser_snapshot",
    "browser_type",
]
