"""``browser_login`` (M90 §9.6.4-§9.6.6, WP26): a vault login, filled by core's checks.

A worker names a credential by **handle**; it never sees a value.  For each
step the server:

1. checks the credential may be used here: it is in the task's allowance
   (``Session.credential_allowance``, fixed by ``session_create {browser: true,
   credentials}`` from the person's own request), or, in a project session, the
   person allowed that project (``allowSessions``) and confirmed this session
   once; it is ``active``, not expired, and ``confirmEachUse`` was answered;
2. reads the page's facts from the browser itself (``host.loginForm.inspect``:
   the tab's top origin, each frame's origin, the form fields), never from
   page text;
3. checks them (:func:`pick_field`): the top origin **and** the field's own
   frame origin are exactly one of the credential's origins (``https``, IDNA
   host, port), no certificate error, no ``data:``/``blob:``/``about:`` frame,
   a real visible enabled ``input[type=password]`` for a password (the
   username/email input for a username, a one-time-code input for a code), and
   a form action inside the origins;
4. holds the lockout rules (``Vault.check_attempt`` / ``record_outcome``);
5. sends the value in one ``host.credential.fill`` with ``expectOrigin``, which
   the host re-checks at the moment of the fill, and drops it;
6. ledgers ``credential_use {handle, origin, step, sessionId, result}`` and
   emits ``jarvis.credential.used`` — never the value or the username.

``host.credential.submit`` presses the form's own submit control (the login
purpose: no ``send`` ask) and ``host.loginWall.check`` classifies the outcome.
On Playwright Chromium (the fallback) the same checks run on core's own page
(:class:`ChromiumDriver`).

2FA (§9.6.6, the seam with WP8): a site that asks for a one-time code, a
CAPTCHA or a passkey is a **human step** the browser opens (``host.human.*``,
:mod:`snowpea_core.jarvis.login_handoff`).  The person answers it there:
``browser.login.code`` (WP8's secure field, never chat) or a saved / typed
login through ``jarvis.vault.fillStep`` (:func:`fill_step`, which calls
``login_handoff.answer_credential``).  Core keeps no code of its own.

R4 email codes: :func:`email_code_policy` is WP8's
``login_handoff.EMAIL_CODE_POLICY`` (wired by :func:`attach`): the sender
domains of the active credentials for the step's origin whose person turned
``autoEmailCode`` on, or ``None``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from snowpea_core.jarvis.vault import Vault, VaultError, allows_project, normalize_origin, vault_of
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

log = logging.getLogger("snowpea.jarvis.vault_login")

STEPS = ("auto", "username", "password", "submit")
#: The host's answer to one login call.
HOST_CALL_TIMEOUT = 30.0
OUTCOMES = ("ok", "wrong_password", "locked", "captcha", "otp_required", "unknown")
#: ``host.credential.fill`` refusals the browser names (browser team, final B9).
#: Any other code is a failure as ``fill_failed``: a host string never reaches
#: the ledger, an event or the model as it is.
FILL_REFUSALS = frozenset({
    "insecure", "origin_changed", "cross_origin_frame", "field_gone", "not_password_field",
    "not_username_field", "not_otp_field", "taken_over", "pay_quiet", "busy", "fill_failed",
    "not_agent_tab", "agent_scripted", "focus_moved",
})
#: ``host.credential.submit`` refusals ("and others": the fill ones too).
SUBMIT_REFUSALS = FILL_REFUSALS | frozenset({"no_fill", "not_submit_control",
                                             "submit_failed"})
#: The closing best-effort host.loginWall.check (:meth:`HostDriver.finish`).
FINISH_CHECK_TIMEOUT = 5.0
#: Refusals after which core reads the page again and tries once more: the
#: refs went stale (a navigation, a re-render), or the page's own script
#: touched the field (``agent_scripted``; a second one hands the login over).
RETRY_ONCE = frozenset({"field_gone", "origin_changed", "focus_moved", "agent_scripted",
                        "no_fill", "not_submit_control"})
#: ``host.loginWall.check`` ``kind`` -> outcome when the host gives no outcome
#: (``outcome`` is there only within 10 minutes of a host submit on that tab).
WALL_KIND_OUTCOME = {"captcha": "captcha", "otp": "otp_required", "totp": "otp_required",
                     "2fa": "otp_required", "email_code": "otp_required",
                     "sms_code": "otp_required", "locked": "locked"}
#: The keys core reads from a host answer; the rest (``meta``, anything a
#: ``sensitive`` answer carries) is dropped unread and never logged.
_ANSWER_KEYS = frozenset({
    "filled", "submitted", "refused", "code", "outcome", "wall", "kind", "origin",
    "targetId", "topOrigin", "frames", "fields", "submitRef", "certError", "forgotten",
})
_USER_TYPES = ("text", "email", "")
_OTP_TYPES = ("text", "tel", "number", "")


class LoginRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    field_ref: str
    frame_id: str
    origin: str
    kind: str
    target_id: str | None
    #: The login's origins: where its form may send (re-checked at the fill and
    #: the submit on Chromium).
    origins: tuple[str, ...] = ()


def page_origin(facts: dict[str, Any], origins: list[str]) -> str:
    """The tab's top origin when it is one of ``origins``; else a refusal."""
    raw = str(facts.get("topOrigin") or "")
    top = normalize_origin(raw)
    if top is None:
        if raw.lower().startswith("http:"):
            raise LoginRefused("insecure", f"the page is not https ({raw[:120]}); no fill")
        raise LoginRefused("credential_origin_mismatch",
                           f"the page's origin {raw[:120]!r} is not one this login is for")
    if top not in origins:
        raise LoginRefused("credential_origin_mismatch", (
            f"the page is {top}, and this login is only for {', '.join(origins)}; "
            "nothing was filled"))
    if facts.get("certError"):
        raise LoginRefused("insecure", "the page has a certificate error; no fill")
    return top


def _frame(facts: dict[str, Any], frame_id: str) -> dict[str, Any] | None:
    for frame in facts.get("frames") or []:
        if isinstance(frame, dict) and str(frame.get("frameId")) == str(frame_id):
            return frame
    return None


def _fits(item: dict[str, Any], kind: str) -> bool:
    found_kind = str(item.get("kind") or "")
    found_type = str(item.get("type") or "").lower()
    if kind == "password":
        return found_kind == "password" and found_type == "password"
    if kind == "username":
        return found_kind in ("username", "email") and found_type in _USER_TYPES
    if kind == "otp":
        return found_kind == "otp" and found_type in _OTP_TYPES
    return False


def pick_field(facts: dict[str, Any], origins: list[str], kind: str) -> Target:
    """The field to fill with ``kind`` after every check of §9.6.4 (or a refusal)."""
    page_origin(facts, origins)
    fields = [f for f in facts.get("fields") or [] if isinstance(f, dict)]
    candidates = [f for f in fields if _fits(f, kind)]
    if not candidates:
        if kind == "password" and any(f.get("kind") == "password" for f in fields):
            raise LoginRefused("not_password_field",
                               "the field that looks like a password is not a real password "
                               "input; no fill")
        raise LoginRefused("no_field", f"no {kind} field on this page")
    refusal: LoginRefused | None = None
    for item in candidates:
        try:
            if not item.get("visible", False) or not item.get("enabled", False):
                raise LoginRefused("no_field", f"the {kind} field is hidden or disabled")
            frame = _frame(facts, str(item.get("frameId")))
            if frame is None:
                raise LoginRefused("credential_origin_mismatch", "the field's frame is unknown")
            raw = str(frame.get("origin") or "")
            origin = normalize_origin(raw)
            if origin is None or origin not in origins:
                raise LoginRefused("credential_origin_mismatch", (
                    f"the field is in a frame of {raw[:120] or 'unknown origin'}, not "
                    f"{', '.join(origins)}; nothing was filled"))
            if frame.get("certError") or frame.get("secure") is False:
                raise LoginRefused("insecure", "the field's frame is not secure; no fill")
            action = item.get("formActionOrigin")
            if action:
                where = normalize_origin(str(action))
                if where is None or where not in origins:
                    raise LoginRefused("credential_origin_mismatch", (
                        f"the form sends to {str(action)[:120]}, outside this login's origins"))
            return Target(field_ref=str(item.get("fieldRef")), frame_id=str(item.get("frameId")),
                          origin=origin, kind=kind, target_id=facts.get("targetId"),
                          origins=tuple(origins))
        except LoginRefused as exc:
            refusal = refusal or exc
    assert refusal is not None
    raise refusal


# ---------------------------------------------------------------------------
# drivers: the browser host (B9), or core's own Chromium
# ---------------------------------------------------------------------------


class HostDriver:
    """The B9 calls to a browser host core launched (jarvis / agents role)."""

    def __init__(self, conn: Any, session_id: str) -> None:
        self.conn = conn
        self.session_id = session_id
        #: A fill or a submit was sent and no loginWall.check has answered since:
        #: the host keeps the tab from model-visible reads until the next check
        #: (browser team, B9 window), so :meth:`finish` always sends one.
        self._window = False
        self._target_id: str | None = None

    async def _call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        from snowpea_core.server.errors import RpcError

        try:
            answer = await self.conn.call(method, {"sessionId": self.session_id, **params},
                                          timeout=HOST_CALL_TIMEOUT)
        except RpcError as exc:
            text = str(exc).lower()
            if getattr(exc, "code", None) in ("method_not_found", "not_implemented") or (
                    "unknown method" in text or "method not found" in text
                    or "not found" in text):
                raise LoginRefused("unsupported", (
                    "this snowpea browser cannot fill logins yet (it needs B9); hand the login "
                    "to the person")) from None
            # Its text is not passed on: an answer may be marked sensitive.
            raise LoginRefused("host_error", "the browser refused the login call") from None
        except TimeoutError:
            raise LoginRefused("host_error", "the browser did not answer") from None
        return scrub(answer)

    async def inspect(self, target_id: str | None) -> dict[str, Any]:
        return await self._call("host.loginForm.inspect",
                                {"targetId": target_id} if target_id else {})

    async def fill(self, fill_id: str, target: Target, value: str) -> dict[str, Any]:
        self._window = True
        self._target_id = target.target_id or self._target_id
        return await self._call("host.credential.fill", {
            "fillId": fill_id, "targetId": target.target_id, "frameId": target.frame_id,
            "fieldRef": target.field_ref, "kind": target.kind, "value": value,
            "expectOrigin": target.origin})

    async def submit(self, fill_id: str, target_id: str | None, submit_ref: str | None
                     ) -> dict[str, Any]:
        self._window = True
        self._target_id = target_id or self._target_id
        return await self._call("host.credential.submit", {
            "fillId": fill_id, "targetId": target_id, "submitRef": submit_ref})

    async def check(self, target_id: str | None) -> dict[str, Any]:
        answer = await self._call("host.loginWall.check",
                                  {"targetId": target_id} if target_id else {})
        self._window = False
        return answer

    async def begin(self) -> None:
        """The host keeps the login tab from model-visible reads itself (B9)."""

    async def finish(self) -> None:
        """Every fill and submit is followed by a loginWall.check before the tool
        returns, on every path (refused, timed out, cancelled, an exception): a
        best-effort one here when the flow ended without it, bounded by
        :data:`FINISH_CHECK_TIMEOUT`, its answer and errors ignored."""
        if not self._window:
            return
        self._window = False
        params: dict[str, Any] = {"sessionId": self.session_id}
        if self._target_id:
            params["targetId"] = self._target_id
        try:
            await asyncio.wait_for(
                self.conn.call("host.loginWall.check", params, timeout=FINISH_CHECK_TIMEOUT),
                FINISH_CHECK_TIMEOUT)
        except Exception:  # noqa: BLE001 - best effort only (a timeout too)
            log.debug("the closing loginWall.check was not answered")


#: The form's default submit control (Enter submits through it).
_SUBMITTER_SELECTOR = (
    "button[type=submit], input[type=submit], input[type=image], button:not([type])")

#: ``submitAction``: where the form's default submit control sends it when it
#: overrides the form (``formaction``); ``hasForm`` / ``hasSubmitter`` say
#: whether :data:`_FORM_JS` / :data:`_SUBMITTER_JS` find one.
_FIELD_FACTS = """e => {
  const t = (e.getAttribute('type') || 'text').toLowerCase();
  const r = e.getClientRects();
  const s = e.form ? e.form.querySelector(
      'button[type=submit], input[type=submit], input[type=image], button:not([type])')
      : null;
  return {type: t, name: (e.name || '') + ' ' + (e.id || ''),
          ac: (e.autocomplete || '').toLowerCase(),
          visible: !!(r && r.length) && getComputedStyle(e).visibility !== 'hidden',
          enabled: !e.disabled && !e.readOnly,
          action: e.form ? e.form.action : null,
          submitAction: s && s.hasAttribute('formaction') ? s.formAction : null,
          hasForm: !!e.form, hasSubmitter: !!s};
}"""
#: The field's form element.
_FORM_JS = "e => e.form"
#: The form's default submit control.
_SUBMITTER_JS = ("e => e.form ? e.form.querySelector('" + _SUBMITTER_SELECTOR
                 + "') : null")
#: ``(field, [form, submitter])``: the field is still in that very form, and the
#: form's default submit control is still that very element.
_BOUND_JS = ("(e, [f, s]) => e.isConnected && e.form === f && "
             "(s === null ? !f.querySelector('" + _SUBMITTER_SELECTOR + "') : "
             "(s.isConnected && s.form === f && f.querySelector('" + _SUBMITTER_SELECTOR
             + "') === s))")
_REQUEST_SUBMIT_JS = "f => f.requestSubmit()"


class ChromiumDriver:
    """The same calls on core's own Playwright page (the fallback provider).

    Field handles stay in core's memory (never a page-visible marker); a fill
    re-reads the frame's live URL and the element's type first, and refuses
    when the page navigated since the inspect.

    The login window (review round 2): from right before the first value goes
    in until :meth:`finish`, every request of the page to an origin that is not
    one of the login's is aborted, whatever its method (a GET with the value in
    its URL too), and the page is kept from the model's browser tools.  The
    window ends only once the document that held a value is gone: after a
    login the check found complete the filled fields are cleared; after any
    other ending (a refusal, a failure, an unclear outcome, a split fill) the
    fields are cleared and the page is sent to ``about:blank`` (closed when that
    fails) before the tools are given back.  A submit presses the very submit
    control of the very form the password went into (handles kept from the fill).
    """

    #: ``browser_login`` finishes an identifier-first login in the same call
    #: (the page with the typed username is never handed back).
    continues_identifier_first = True

    def __init__(self, provider: Any, session_id: str) -> None:
        self.provider = provider
        self.session_id = session_id
        self._handles: dict[str, tuple[Any, Any]] = {}
        self._page_url: str | None = None
        #: ``fillId -> (frame, field, origins, kind, form, submitter)`` of a fill
        #: core made: a submit presses only that form's own submit control.
        self._fills: dict[str, tuple[Any, Any, tuple[str, ...], str, Any, Any]] = {}
        #: Every field a value went into (cleared at :meth:`finish`).
        self._filled: list[Any] = []
        self._route: tuple[Any, Any] | None = None
        self._entered = False
        self._outcome: str | None = None

    async def _page(self) -> Any:
        return await self.provider._page(self.session_id)

    async def begin(self) -> None:
        """Keep the login page from the model's browser tools until :meth:`finish`
        (snapshot, screenshot and console of this session are refused, and what
        the page logged in between is discarded)."""
        begin = getattr(self.provider, "begin_credential_entry", None)
        if callable(begin) and not self._entered:
            begin(self.session_id)
            self._entered = True

    async def finish(self) -> None:
        """End the window: clear the fields, retire the document unless the login
        was found complete, then lift the request guard and give the tools back."""
        page = None
        with contextlib.suppress(Exception):
            page = await self._page()
        for handle in self._filled:
            with contextlib.suppress(Exception):
                await handle.fill("")
        if self._filled and self._outcome != "ok" and page is not None:
            try:
                await page.goto("about:blank")
            except Exception:  # noqa: BLE001 - it could not leave: the page is closed
                close = getattr(self.provider, "close_session", None)
                if callable(close):
                    with contextlib.suppress(Exception):
                        await close(self.session_id)
        await self._unguard()
        self._fills.clear()
        self._filled.clear()
        self._handles.clear()
        end = getattr(self.provider, "end_credential_entry", None)
        if callable(end) and self._entered:
            end(self.session_id)
            self._entered = False

    @staticmethod
    def _within(url: Any, origins: tuple[str, ...]) -> bool:
        where = normalize_origin(_origin_of(str(url or "")))
        return where is not None and where in origins

    async def _guard(self, page: Any, origins: tuple[str, ...]) -> None:
        """Armed before the first value goes in: any request to an origin that is
        not one of the login's is aborted (any method: a GET can carry the value
        in its URL); the login's own origins fall through to the session's
        address guard."""
        if self._route is not None or not callable(getattr(page, "route", None)):
            return

        async def guard(route: Any) -> None:
            request = route.request
            url = str(getattr(request, "url", "") or "")
            if not url.startswith(("data:", "blob:", "about:")) and not self._within(
                    url, origins):
                log.info("vault login: a request to another site was blocked during the login")
                await route.abort("blockedbyclient")
                return
            await route.fallback()

        await page.route("**/*", guard)
        self._route = (page, guard)

    async def _unguard(self) -> None:
        route, self._route = self._route, None
        if route is not None:
            page, guard = route
            with contextlib.suppress(Exception):
                await page.unroute("**/*", guard)

    async def inspect(self, target_id: str | None) -> dict[str, Any]:
        page = await self._page()
        self._handles.clear()
        self._page_url = page.url
        frames, fields = [], []
        for index, frame in enumerate(page.frames):
            frame_id = f"f{index}"
            url = str(frame.url or "")
            frames.append({"frameId": frame_id, "origin": _origin_of(url),
                           "secure": url.startswith("https:"), "certError": False})
            for handle in await frame.query_selector_all("input"):
                facts = await handle.evaluate(_FIELD_FACTS)
                kind = _kind_of(facts)
                if kind is None:
                    continue
                ref = f"r{len(self._handles) + 1}"
                self._handles[ref] = (frame, handle)
                action = facts.get("action")
                fields.append({"fieldRef": ref, "frameId": frame_id, "kind": kind,
                               "type": facts.get("type"), "visible": facts.get("visible"),
                               "enabled": facts.get("enabled"),
                               "formActionOrigin": _origin_of(action) if action else None})
        return {"targetId": None, "topOrigin": _origin_of(page.url), "frames": frames,
                "fields": fields, "submitRef": None}

    def _sends_elsewhere(self, facts: dict[str, Any], origins: tuple[str, ...]) -> bool:
        """The field's form, or its submit control's ``formaction``, sends to an
        origin outside ``origins``."""
        for key in ("action", "submitAction"):
            where = facts.get(key)
            if where and not self._within(where, origins):
                return True
        return False

    async def _form_of(self, handle: Any, facts: dict[str, Any]) -> tuple[Any, Any]:
        """The field's form and that form's submit control, as handles (or ``None``)."""
        form = await handle.evaluate_handle(_FORM_JS) if facts.get("hasForm") else None
        submitter = await handle.evaluate_handle(_SUBMITTER_JS) \
            if facts.get("hasForm") and facts.get("hasSubmitter") else None
        return form, submitter

    async def fill(self, fill_id: str, target: Target, value: str) -> dict[str, Any]:
        page = await self._page()
        if page.url != self._page_url:
            return {"filled": False, "refused": "origin_changed"}
        frame, handle = self._handles.get(target.field_ref, (None, None))
        if handle is None:
            return {"filled": False, "refused": "field_gone"}
        if normalize_origin(_origin_of(str(frame.url or ""))) != target.origin:
            return {"filled": False, "refused": "origin_changed"}
        facts = await handle.evaluate(_FIELD_FACTS)
        if target.kind == "password" and facts.get("type") != "password":
            return {"filled": False, "refused": "not_password_field"}
        origins = target.origins or (target.origin,)
        if self._sends_elsewhere(facts, origins):
            # The form's destination changed since the inspect.
            return {"filled": False, "refused": "origin_changed"}
        form, submitter = await self._form_of(handle, facts)
        # The guard is up before the value is in the page.
        await self._guard(page, origins)
        self._filled.append(handle)
        await handle.fill(value)
        self._fills[fill_id] = (frame, handle, origins, target.kind, form, submitter)
        return {"filled": True}

    async def submit(self, fill_id: str, target_id: str | None, submit_ref: str | None
                     ) -> dict[str, Any]:
        """The submit control of the form core filled under ``fill_id`` (the very
        elements found at the fill), after the frame, the field, the form and its
        destination are checked again."""
        del target_id, submit_ref
        found = self._fills.get(fill_id)
        if found is None:
            return {"submitted": False, "refused": "no_fill"}
        frame, handle, origins, kind, form, submitter = found
        page = await self._page()
        if page.url != self._page_url or not self._within(frame.url, origins):
            return {"submitted": False, "refused": "origin_changed"}
        facts = await handle.evaluate(_FIELD_FACTS)
        if (kind == "password") != (facts.get("type") == "password"):
            return {"submitted": False, "refused": "field_gone"}
        if self._sends_elsewhere(facts, origins):
            return {"submitted": False, "refused": "origin_changed"}
        await self._guard(page, origins)
        if form is None:
            # No form: Enter on the field; the page's own script submits, inside
            # the request guard.
            await handle.press("Enter")
            return {"submitted": True}
        if not await handle.evaluate(_BOUND_JS, [form, submitter]):
            return {"submitted": False, "refused": "not_submit_control"}
        if submitter is not None:
            await submitter.click()
        else:
            await form.evaluate(_REQUEST_SUBMIT_JS)
        return {"submitted": True}

    async def adopt(self, fill_id: str, target: Target) -> bool:
        """``step: "submit"`` (a later call than the fill): submit the checked
        password field ``target`` of this page under ``fill_id``."""
        frame, handle = self._handles.get(target.field_ref, (None, None))
        if handle is None or target.kind != "password":
            return False
        facts = await handle.evaluate(_FIELD_FACTS)
        form, submitter = await self._form_of(handle, facts)
        self._fills[fill_id] = (frame, handle, target.origins or (target.origin,),
                                "password", form, submitter)
        return True

    async def check(self, target_id: str | None) -> dict[str, Any]:
        del target_id
        page = await self._page()
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("load", timeout=10000)
        for frame in page.frames:
            for handle in await frame.query_selector_all("input[type=password]"):
                facts = await handle.evaluate(_FIELD_FACTS)
                if facts.get("visible"):
                    self._outcome = "unknown"
                    return {"outcome": "unknown"}
        self._outcome = "ok"
        return {"outcome": "ok"}

    async def next_page(self) -> dict[str, Any]:
        """After an identifier-first submit: the next page's facts once it loaded."""
        page = await self._page()
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("load", timeout=10000)
        return await self.inspect(None)


def scrub(answer: Any) -> dict[str, Any]:
    """Only the keys core reads from a host answer (``meta`` and the rest dropped)."""
    if not isinstance(answer, dict):
        return {}
    return {k: v for k, v in answer.items() if k in _ANSWER_KEYS}


def refusal_code(answer: dict[str, Any], known: frozenset[str]) -> str:
    """The host's refusal code when it is one the browser names, else ``fill_failed``."""
    code = answer.get("refused") or answer.get("code")
    if not code and answer.get("submitted") is False and "submit_failed" in known:
        return "submit_failed"  # the browser's plain submitted: false
    return code if isinstance(code, str) and code in known else "fill_failed"


def wall_outcome(checked: dict[str, Any]) -> str:
    """``host.loginWall.check`` -> an outcome of :data:`OUTCOMES`.

    The host's ``outcome`` when it gives one (only shortly after its own
    submit); otherwise from ``wall`` / ``kind``: no wall left is ``ok``, a
    known wall kind its outcome, anything else ``unknown``.
    """
    outcome = checked.get("outcome")
    if isinstance(outcome, str) and outcome in OUTCOMES:
        return outcome
    wall = checked.get("wall")
    if wall is False:
        return "ok"
    if wall is True:
        return WALL_KIND_OUTCOME.get(str(checked.get("kind") or ""), "unknown")
    return "unknown"


def _origin_of(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme in ("http", "https") and parts.netloc:
        return f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}"
    return f"{parts.scheme}:" if parts.scheme else ""


def _kind_of(facts: dict[str, Any]) -> str | None:
    kind = str(facts.get("type") or "")
    names = str(facts.get("name") or "").lower()
    ac = str(facts.get("ac") or "")
    if kind == "password":
        return "password"
    if "one-time-code" in ac or any(w in names for w in ("otp", "totp", "2fa", "mfa")):
        return "otp"
    if kind == "email" or "email" in ac:
        return "email"
    if "username" in ac or any(w in names for w in ("user", "login", "email", "account")):
        return "username"
    return None


async def driver_for(ctx: ToolContext) -> HostDriver | ChromiumDriver:
    """Where this session's pages are: a browser host core launched, or Chromium."""
    from snowpea_core.tools import browser_providers
    from snowpea_core.tools.host_tools import HOST_TOOLS, core_role

    session, core = ctx.session, ctx.core
    surface = HOST_TOOLS.owner_of(session)
    conn = HOST_TOOLS.connection(surface) if surface else None
    if conn is not None and not getattr(conn, "closed", False):
        if core_role(conn) is not None:
            return HostDriver(conn, session.id)
        raise LoginRefused("not_core_browser", (
            "vault logins are filled only in the snowpea browser core runs for this task, "
            "never in the person's own browser"))
    provider = browser_providers.resolve_for_session(getattr(core, "settings", None), session)
    if provider.meta.id == "snowpea":
        route = await provider.route(ctx)
        if route.error:
            raise LoginRefused("no_browser", route.error)
        if route.surface is not None:
            conn = HOST_TOOLS.connection(route.surface)
            if conn is not None and core_role(conn) is not None:
                return HostDriver(conn, session.id)
            raise LoginRefused("no_browser", "the session's browser is not connected")
        provider = route.fallback
    if provider is not None and provider.meta.id == "local_chromium":
        return ChromiumDriver(provider, session.id)
    raise LoginRefused("no_browser", "this session's browser cannot take a vault login")


# ---------------------------------------------------------------------------
# the seam with WP8 (login_handoff)
# ---------------------------------------------------------------------------


def bind_step_credential(core: Any, session_id: str, origin: str | None,
                         credential_id: str) -> None:
    """``credential_id`` logged ``session_id`` in on ``origin``: a later code step
    of that session there takes the R4 email-code policy of that login only."""
    from snowpea_core.jarvis import login_handoff

    if origin:
        with contextlib.suppress(Exception):
            login_handoff.store_of(core).bind_credential(session_id, origin, credential_id)


def email_code_policy(core: Any, step: Any) -> set[str] | None:
    """``login_handoff.EMAIL_CODE_POLICY`` (R4): sender domains, or ``None`` (off).

    Only the credential the step's session used on the step's origin counts
    (review coverage note: the senders of every opted-in login there were
    pooled); no known credential, no email code."""
    from snowpea_core.jarvis import login_handoff

    origin = normalize_origin(str(getattr(step, "origin", "") or ""))
    if origin is None:
        return None
    vault = vault_of(core)
    if not vault.enabled() or not vault.index_path.exists():
        return None
    store = getattr(core, "login_handoffs", None)
    cred_id = store.credential_of(step) if isinstance(store, login_handoff.HandoffStore) \
        else None
    row = vault.find(cred_id) if cred_id else None
    if row is None or origin not in (row.get("origins") or []):
        return None
    if vault.usable(row) is not None or not row.get("autoEmailCode"):
        return None
    return {str(d) for d in row.get("emailCodeFrom") or []} or None


async def fill_step(core: Any, step_id: str, *, ref: str | None = None,
                    username: str | None = None, password: str | None = None,
                    save: bool = False, label: str | None = None,
                    by: str = "person") -> dict[str, Any]:
    """Answer a WP8 ``credential`` step from the person's secure form (§9.6.4 cond. 6).

    ``ref``: a saved login (id or handle) whose origins include the step's
    origin exactly; its values are revealed here and passed once.  Otherwise the
    typed ``username``/``password``; with ``save`` they are first stored in the
    vault for the step's exact origin.  Returns ``{"step": ..., "credential"?}``.
    """
    from snowpea_core.jarvis import login_handoff

    store = login_handoff.store_of(core)
    step = store.get(step_id)  # StepError when unknown
    origin = normalize_origin(str(step.origin or ""))
    vault = vault_of(core)
    saved: dict[str, Any] | None = None
    if ref:
        row = vault.find(ref)
        if row is None:
            raise VaultError("vault_not_found", f"no credential {ref!r}")
        if origin is None or origin not in (row.get("origins") or []):
            raise VaultError("credential_origin_mismatch", (
                f"{row['handle']} is for {', '.join(row.get('origins') or [])}, not "
                f"{step.origin}; nothing was filled"))
        # The same session authorisation as browser_login (review: a hand-off
        # filled a saved login into a project that allowSessions did not name):
        # the step's own session must be allowed to use this login.  The
        # person's choice in the secure form stands for the confirmations.
        sessions = getattr(core, "sessions", None)
        session = sessions.get(step.session_id) if sessions is not None else None
        if session is None:
            raise VaultError("credential_not_allowed", "the step's session is gone")
        why = allowance_refusal(core, session, row, person_choice=True) or vault.usable(row)
        if why:
            raise VaultError("credential_not_allowed", why)
        # Bound to this step as it is now (its session and page).
        current = store.get(step_id)
        if current is not step or normalize_origin(str(step.origin or "")) != origin:
            raise VaultError("credential_origin_mismatch", "the step changed; nothing was filled")
        user, secret = vault.reveal(row["id"], expect_rev=revision(row))
        values = {"username": user, "password": secret}
        del user, secret
        handle = row["handle"]
    else:
        if not password:
            raise VaultError("vault_bad_value", "password is required")
        values = {"password": str(password)}
        if username:
            values["username"] = str(username)
        if save:
            if origin is None:
                raise VaultError("vault_bad_origin", (
                    f"the step's page {step.origin} is not an https origin; not saved"))
            if not username:
                raise VaultError("vault_bad_value", "username is required to save")
            saved = vault.add(origins=[origin], username=username, password=password,
                              label=label, by=by)
        handle = saved["handle"] if saved else None
    try:
        answer = await login_handoff.answer_credential(core, step_id, values)
    finally:
        values.clear()
    if handle is not None:
        row = vault.find(handle)
        if row is not None:
            vault.touch(row["id"])
            bind_step_credential(core, step.session_id, origin, row["id"])
            await _used(core, row, origin, "step", step.session_id, "answered")
    return {"step": answer, **({"credential": saved} if saved else {})}


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------


def _ledger(core: Any, record: dict[str, Any]) -> None:
    from snowpea_core.jarvis.delegation import engine_for

    try:
        engine_for(core).ledger.append(record)
    except Exception:  # noqa: BLE001 - the audit line never breaks a login
        log.warning("could not write the vault ledger line", exc_info=True)


async def _used(core: Any, row: dict[str, Any], origin: str | None, step: str,
                session_id: str, result: str) -> None:
    entry = {"type": "credential_use", "handle": row["handle"], "credentialId": row["id"],
             "origin": origin, "step": step, "sessionId": session_id, "result": result}
    _ledger(core, entry)
    with contextlib.suppress(Exception):
        await core.hub.notify("jarvis.credential.used", {
            "id": row["id"], "handle": row["handle"], "origin": origin, "step": step,
            "sessionId": session_id, "result": result,
            "at": datetime.now(UTC).isoformat().replace("+00:00", "Z")})


async def tell_person(core: Any, text: str) -> None:
    """A short notice to the person's surfaces and messenger (no value ever)."""
    with contextlib.suppress(Exception):
        await core.hub.notify("jarvis.vault.changed", {"action": "notice", "message": text})
    bridge = getattr(getattr(core, "gateway", None), "jarvis", None)
    if bridge is not None:
        with contextlib.suppress(Exception):
            bridge._queue(f"vault-{uuid.uuid4().hex[:8]}", f"🔐 {text}")


# ---------------------------------------------------------------------------
# who may use which credential
# ---------------------------------------------------------------------------


def _root(core: Any, session: Any) -> Any:
    from snowpea_core.tools.host_tools import root_session

    return root_session(core, session) or session


def jarvis_task(core: Any, session: Any) -> bool:
    from snowpea_core import browser_agents

    return browser_agents.jarvis_worker(core, session) or \
        getattr(session, "origin_surface", None) == "jarvis"


def bind_grant(session: Any, ids: frozenset[str], *, person_turn: str | None,
               message_id: str | None) -> None:
    """Give the browser task ``session`` the logins ``ids``, bound to it and to the
    person's request that asked for them (M90 §9.6.4; review: a grant must name
    the task and the request).  :func:`allowance_refusal` honours an allowance
    only with a grant for that very task."""
    session.credential_allowance = frozenset(ids)
    session.credential_grant = {
        str(cred): {"task": str(session.id), "personTurn": person_turn,
                    "messageId": message_id}
        for cred in ids}


def add_grant(session: Any, ids: frozenset[str], *, person_turn: str | None,
              message_id: str | None) -> None:
    """:func:`bind_grant` for more logins, keeping the ones already granted."""
    kept = dict(getattr(session, "credential_grant", None) or {})
    bind_grant(session, frozenset(ids), person_turn=person_turn, message_id=message_id)
    session.credential_grant = {**kept, **session.credential_grant}
    session.credential_allowance = frozenset(session.credential_grant)


def person_words(session: Any) -> str:
    """The person's own words of ``session``'s current turn (the prompt and its
    steers), as ``agent.loop`` keeps them in ``session.user_turn``."""
    turn = getattr(session, "user_turn", None)
    if not isinstance(turn, dict):
        return ""
    parts = [str(turn.get("text") or "")]
    parts += [str(s) for s in turn.get("steers") or [] if isinstance(s, str)]
    return "\n".join(parts)


def _names(row: dict[str, Any]) -> set[str]:
    """What names a login: its handle, its label and the exact host of each of its
    origins (no guessed registrable domain, no bare site name: review round 2,
    "github" or "co.kr" named several accounts at once)."""
    from urllib.parse import urlsplit

    names = {str(row.get("handle") or "").strip().lower()}
    label = str(row.get("label") or "").strip().lower()
    if label:
        names.add(label)
    for origin in row.get("origins") or []:
        host = (urlsplit(str(origin)).hostname or "").lower()
        if host:
            names.add(host)
    names.discard("")
    return names


def _said(words: str, name: str) -> bool:
    import re

    # ASCII boundaries only: a Korean particle may follow ("example.test에").
    return bool(re.search(rf"(?<![a-z0-9.-]){re.escape(name)}(?![a-z0-9-]|\.[a-z0-9])",
                          words))


def named_unambiguously(words: str, row: dict[str, Any],
                        eligible: list[dict[str, Any]]) -> bool:
    """The person's words name exactly this login: one of its names (handle,
    label, exact host) is in the words and is the name of no other usable
    login.  Two saved accounts on the same site named by the site alone are
    ambiguous: neither is given without the person's confirmation."""
    text = words.lower()
    if not text.strip():
        return False
    others = [r for r in eligible if r.get("id") != row.get("id")]
    for name in _names(row):
        if _said(text, name) and not any(name in _names(other) for other in others):
            return True
    return False


def named_in_words(words: str, row: dict[str, Any]) -> bool:
    """One of the login's names (handle, label, exact host) is in ``words``."""
    text = words.lower()
    return bool(text.strip()) and any(_said(text, name) for name in _names(row))


def _granted(session: Any, root: Any, cred_id: str) -> bool:
    for holder in (session, root):
        allowed = getattr(holder, "credential_allowance", ()) or ()
        grant = (getattr(holder, "credential_grant", None) or {}).get(cred_id)
        if cred_id in allowed and isinstance(grant, dict) and grant.get("task") == str(
                getattr(holder, "id", "")) and grant.get("personTurn"):
            return True
    return False


def allowance_refusal(core: Any, session: Any, row: dict[str, Any], *,
                      person_choice: bool = False) -> str | None:
    """Why ``session`` may not use ``row`` at all (``None``: it may, maybe after a confirm).

    ``person_choice``: the person picked this login for a step of ``session``
    in the secure form (``jarvis.vault.fillStep``).  That is the person's own
    grant for a Jarvis task; a project session still needs ``allowSessions``.
    """
    root = _root(core, session)
    if getattr(session, "role", None) == "jarvis" or getattr(root, "role", None) == "jarvis":
        return ("Jarvis itself does not log in: create a browser task with session_create "
                "{browser: true, credentials: [handle]} at the person's request")
    if jarvis_task(core, root):
        if person_choice or _granted(session, root, row["id"]):
            return None
        return (f"credential {row['handle']} is not in this task's allowance; only the "
                "person's own request that creates a task can give it a login")
    if allows_project(row, str(getattr(root, "workdir", "") or "")):
        return None
    return (f"credential {row['handle']} is Jarvis's; the person has not allowed it for this "
            "project (Settings › Jarvis › Logins › allow sessions)")


async def _person_confirms(core: Any, session: Any, row: dict[str, Any], origin: str,
                           why: str) -> bool:
    decision = await core.approvals.request(
        session, "browser_login",
        {"credential": row["handle"], "origin": origin, "user": row.get("userHint")},
        risk="high", cacheable=False, person_only=True,
        note=why,
    )
    return bool(getattr(decision, "allowed", False))


# ---------------------------------------------------------------------------
# the tool
# ---------------------------------------------------------------------------


@dataclass
class _Run:
    ctx: ToolContext
    vault: Vault
    row: dict[str, Any]
    driver: Any
    task: str
    lines: list[str] = field(default_factory=list)
    #: The page facts after a re-read (stale refs): submit uses its submitRef.
    facts: dict[str, Any] | None = None
    #: The person answered "ask me before each use" for this run.
    confirmed_each: bool = False
    origin: str = ""
    #: The credential's value revision this run was authorised (and confirmed)
    #: for; a value replaced meanwhile is never revealed under it.
    rev: int = 0


def revision(row: dict[str, Any]) -> int:
    """The credential's value revision (``Vault.replace`` bumps it)."""
    try:
        return int(row.get("rev") or 0)
    except (TypeError, ValueError):
        return -1


def confirm_key(row: dict[str, Any]) -> str:
    """What a person's per-session confirmation is bound to: the credential and
    its value revision (review round 2: an id alone let a replaced value through)."""
    return f"{row['id']}#{revision(row)}"


def _fail(code: str, message: str) -> ToolResult:
    return ToolResult(ok=False, error=f"{code}: {message}", meta={"code": code})


async def _recheck(run: _Run) -> None:
    """The credential's policy as it is NOW, right before a fill or a submit.

    The checks at the start of ``browser_login`` may be minutes old (a person's
    confirmation, a slow page): the vault switched off, the login revoked,
    suspended or expired, the project removed from ``allowSessions`` or
    "ask me before each use" turned on in the meantime all hold here.
    """
    core, session = run.ctx.core, run.ctx.session
    row = run.vault.find(run.row["id"])
    if row is None:
        raise LoginRefused("credential_not_allowed", (
            f"credential {run.row['handle']} was removed; nothing was filled"))
    why = allowance_refusal(core, session, row) or run.vault.usable(row)
    if why:
        raise LoginRefused("credential_not_allowed", why)
    if revision(row) != run.rev:
        raise LoginRefused("credential_changed", (
            f"the login {row['handle']} was replaced while this login waited; nothing was "
            "filled (call browser_login again)"))
    root = _root(core, session)
    if not jarvis_task(core, root) and confirm_key(row) not in root.credentials_confirmed:
        raise LoginRefused("credential_not_allowed", "this session's use was not confirmed")
    if row.get("confirmEachUse") and not run.confirmed_each:
        if not await _person_confirms(
                core, session, row, run.origin,
                f"Jarvis wants to log in to {run.origin} as {row.get('userHint')}"):
            raise LoginRefused("declined", "the person did not allow this use of the login")
        run.confirmed_each = True
        await _recheck(run)
        return
    run.row = row


async def _fill(run: _Run, facts: dict[str, Any], kind: str, value: str | None = None
                ) -> tuple[Target, str]:
    core, session = run.ctx.core, run.ctx.session
    await _recheck(run)
    origins = list(run.row.get("origins") or [])
    try:
        target = pick_field(facts, origins, kind)
    except LoginRefused as exc:
        await _used(core, run.row, normalize_origin(str(facts.get("topOrigin") or "")), kind,
                    session.id, exc.code)
        if exc.code == "credential_origin_mismatch":
            await tell_person(core, (
                f"Jarvis's login {run.row['handle']} was refused on a page outside its sites "
                f"({str(facts.get('topOrigin') or '?')[:80]})."))
        raise
    if kind == "password":
        why = run.vault.check_attempt(run.row["id"], target.origin, run.task)
        if why:
            await _used(core, run.row, target.origin, kind, session.id, "rate_limited")
            raise LoginRefused("rate_limited", why)
        run.vault.record_attempt(run.row["id"], target.origin, run.task)
    fill_id = f"fill-{uuid.uuid4().hex[:12]}"
    given = value
    try:
        for attempt in (1, 2):
            await _recheck(run)
            if value is None:
                try:
                    username, password = run.vault.reveal(run.row["id"], expect_rev=run.rev)
                except VaultError as exc:
                    raise LoginRefused(exc.code, str(exc)) from None
                value = password if kind == "password" else username
                del username, password
            try:
                answer = scrub(await run.driver.fill(fill_id, target, value))
            finally:
                value = given if given is not None and attempt == 1 else None
            if answer.get("filled") is True:
                break
            code = refusal_code(answer, FILL_REFUSALS)
            await _used(core, run.row, target.origin, kind, session.id, code)
            if attempt == 2 or code not in RETRY_ONCE:
                if code == "agent_scripted":
                    raise LoginRefused(code, (
                        f"the page's own script keeps touching the {kind} field; hand the "
                        "login to the person (the login hand-off)"))
                raise LoginRefused(code, f"the browser refused the {kind} fill ({code})")
            # The refs went stale (a navigation, a re-render) or the page's script
            # touched the field: read the page again and try once more.
            facts = scrub(await run.driver.inspect(target.target_id))
            run.facts = facts
            target = pick_field(facts, origins, kind)
    finally:
        value = None
        given = None
    await _used(core, run.row, target.origin, kind, session.id, "filled")
    run.lines.append(f"filled the {kind} on {target.origin}")
    return target, fill_id


async def _submit_and_check(run: _Run, facts: dict[str, Any], origin: str, fill_id: str
                            ) -> ToolResult:
    core, session = run.ctx.core, run.ctx.session
    facts = run.facts or facts
    for attempt in (1, 2):
        try:
            await _recheck(run)
        except LoginRefused as exc:
            return _fail(exc.code, str(exc))
        answer = scrub(await run.driver.submit(fill_id, facts.get("targetId"),
                                               facts.get("submitRef")))
        if not (answer.get("refused") or answer.get("code")) and answer.get(
                "submitted", True) is not False:
            break
        code = refusal_code(answer, SUBMIT_REFUSALS)
        await _used(core, run.row, origin, "submit", session.id, code)
        if attempt == 2 or code not in RETRY_ONCE:
            if code == "agent_scripted":
                return _fail(code, (
                    "the page's own script keeps touching the login form; hand the login to "
                    "the person (the login hand-off)"))
            return _fail(code, f"the browser refused to submit the login form ({code})")
        # A stale submitRef (or a re-render): read the page again, once.
        facts = scrub(await run.driver.inspect(facts.get("targetId")))
    await _used(core, run.row, origin, "submit", session.id, "submitted")
    checked = scrub(await run.driver.check(facts.get("targetId")))
    outcome = wall_outcome(checked)
    row = run.vault.record_outcome(run.row["id"], outcome)
    await _used(core, run.row, origin, "outcome", session.id, outcome)
    handle = run.row["handle"]
    done = "; ".join(run.lines)
    if outcome == "ok":
        return ToolResult(ok=True, output=f"{done}; logged in to {origin} as {handle}",
                          meta={"outcome": outcome})
    if outcome == "wrong_password":
        if row.get("state") == "suspect":
            await tell_person(core, (
                f"The site said Jarvis's login {handle} is wrong twice; it is blocked until "
                "you re-enter it in Settings › Jarvis › Logins."))
            return _fail("credential_suspect", (
                f"{origin} rejected the password again; {handle} is now blocked and the person "
                "was told. Do not try again."))
        return _fail("wrong_password", (
            f"{origin} says the password is wrong. You may retry once (browser_login again); "
            "a second failure blocks the login"))
    if outcome == "locked":
        await tell_person(core, (
            f"{origin} reported Jarvis's login {handle} as locked or rate-limited; it is "
            "blocked until you re-confirm it."))
        return _fail("locked", (
            f"{origin} reports the account locked or too many attempts; stop. The login is "
            "blocked and the person was told; do not retry on any site"))
    if outcome == "otp_required":
        return ToolResult(ok=True, output=(
            f"{done}; {origin} asks for a one-time code. That is the person's step: the "
            "browser shows it to them (login hand-off) and fills the code they enter; wait "
            "for it, never ask for the code in chat"),
            meta={"outcome": outcome})
    if outcome == "captcha":
        return _fail("captcha", (
            f"{origin} shows a CAPTCHA; this needs the person: hand the login over "
            "(the login hand-off), do not try to solve it"))
    return ToolResult(ok=True, output=(
        f"{done}; the login form was submitted but the outcome is unclear: take a snapshot"),
        meta={"outcome": outcome})


async def browser_login(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    core, session = ctx.core, ctx.session
    vault = vault_of(core)
    handle = str(args.get("credential") or "").strip()
    step = str(args.get("step") or "auto")
    if step not in STEPS:
        return _fail("bad_step", f"step is one of {', '.join(STEPS)}")
    row = vault.find(handle) if handle else None
    if row is None:
        return _fail("no_credential", (
            f"no login {handle!r}; the person adds one in Settings › Jarvis › Logins (Jarvis "
            "can propose it with credential_request)"))
    why = allowance_refusal(core, session, row) or vault.usable(row)
    if why:
        return _fail("credential_not_allowed", why)
    driver: Any = None
    try:
        driver = await driver_for(ctx)
        # Until the login ends (any way), the page is kept from the model's
        # browser tools and what it logged meanwhile is dropped (review: an
        # echoed or logged value reached a snapshot or the console).
        await driver.begin()
        return await _login(ctx, vault, row, driver, step)
    except LoginRefused as exc:
        return _fail(exc.code, str(exc))
    finally:
        if driver is not None:
            with contextlib.suppress(Exception):
                await driver.finish()


async def _login(ctx: ToolContext, vault: Vault, row: dict[str, Any], driver: Any,
                 step: str) -> ToolResult:
    core, session = ctx.core, ctx.session
    task = str(_root(core, session).id)
    run = _Run(ctx, vault, row, driver, task, rev=revision(row))
    if getattr(driver, "continues_identifier_first", False) and step != "auto":
        # Chromium: one call does the whole login, and the page that held a value
        # is retired at its end, so the split steps are the same as auto.
        step = "auto"
    facts = scrub(await driver.inspect(None))
    if not facts:
        raise LoginRefused("host_error", "the browser gave no page facts")
    try:
        origin = page_origin(facts, list(row.get("origins") or []))
    except LoginRefused as exc:
        shown = str(facts.get("topOrigin") or "")[:120]
        await _used(core, row, normalize_origin(shown) or shown or None, "page",
                    session.id, exc.code)
        if exc.code == "credential_origin_mismatch":
            await tell_person(core, (
                f"Jarvis's login {row['handle']} was not used on {shown or 'a page'}: "
                "that is not one of its sites."))
        raise
    root = _root(core, session)
    if not jarvis_task(core, root) and confirm_key(row) not in root.credentials_confirmed:
        # §7.8.5: once per project session, a person's one-press confirmation,
        # for this credential's value as it is now (a replaced value asks again).
        title = getattr(root, "title", None) or "this"
        if not await _person_confirms(core, session, row, origin, (
                f"{title} session wants to log in to {origin} as {row.get('userHint')} "
                "with Jarvis's saved login")):
            return _fail("declined", "the person did not allow this login here")
        root.credentials_confirmed.add(confirm_key(row))
    run.origin = origin
    if row.get("confirmEachUse"):
        if not await _person_confirms(
                core, session, row, origin,
                f"Jarvis wants to log in to {origin} as {row.get('userHint')}"):
            return _fail("declined", "the person did not allow this use of the login")
        run.confirmed_each = True
    # A code step this session opens on this page takes this login's R4 policy.
    bind_step_credential(core, session.id, origin, row["id"])
    if step == "submit":
        target = pick_field(facts, list(row.get("origins") or []), "password")
        fill_id = f"fill-{uuid.uuid4().hex[:8]}"
        adopt = getattr(driver, "adopt", None)
        if callable(adopt):
            await adopt(fill_id, target)
        return await _submit_and_check(run, facts, origin, fill_id)
    fill_id = ""
    if step in ("auto", "username"):
        try:
            target, fill_id = await _fill(run, facts, "username")
        except LoginRefused as exc:
            if step == "username" or exc.code != "no_field":
                raise
    if step in ("auto", "password"):
        try:
            target, fill_id = await _fill(run, facts, "password")
        except LoginRefused as exc:
            if not (step == "auto" and exc.code == "no_field" and fill_id):
                raise
            # Identifier first: only the username was on this page.
            facts = run.facts or facts
            await _recheck(run)
            answer = scrub(await driver.submit(fill_id, facts.get("targetId"),
                                               facts.get("submitRef")))
            await _used(core, row, origin, "submit", session.id,
                        "submitted" if not (answer or {}).get("refused") else "refused")
            next_page = getattr(driver, "next_page", None)
            if getattr(driver, "continues_identifier_first", False) and callable(next_page):
                # Chromium: the password page in the same call (the page with
                # the username is never handed back to the model's tools).
                if (answer or {}).get("refused") or (answer or {}).get("submitted") is False:
                    raise LoginRefused(refusal_code(answer, SUBMIT_REFUSALS), (
                        "the browser refused to go on from the username page")) from None
                facts = scrub(await next_page())
                run.facts = None
                target, fill_id = await _fill(run, facts, "password")
                return await _submit_and_check(run, facts, target.origin, fill_id)
            return ToolResult(ok=True, output=(
                f"{'; '.join(run.lines)} and went on; this site asks for the password on "
                f'the next page: call browser_login {{credential: "{row["handle"]}", '
                'step: "password"} once it shows'))
        if step == "auto":
            return await _submit_and_check(run, facts, target.origin, fill_id)
    return ToolResult(ok=True, output="; ".join(run.lines) or "nothing to fill")


LOGIN_TOOL = Tool(
    name="browser_login",
    category="browser",
    description=(
        "Log in on the page open now with a login the person saved for you, named by its "
        "handle (you never see the password). The server checks the page is exactly that "
        "login's site and fills it in the browser; step 'auto' fills username and password "
        "and submits, or use 'username' / 'password' / 'submit' for multi-page logins. A "
        "one-time code, CAPTCHA or passkey is the person's step (the login hand-off). "
        "Never type a password or code yourself."),
    input_schema={
        "type": "object",
        "properties": {
            "credential": {"type": "string", "description": "The login's handle."},
            "step": {"type": "string", "enum": list(STEPS)},
        },
        "required": ["credential"],
    },
    permission="network",
    run=browser_login,
)


def install(session: Any) -> None:
    """Give ``session`` the ``browser_login`` tool (its own tools)."""
    tools = dict(getattr(session, "session_tools", None) or {})
    tools[LOGIN_TOOL.name] = LOGIN_TOOL
    session.session_tools = tools


def attach(core: Any) -> None:
    """Project sessions a credential allows get ``browser_login`` (§7.8.5); the
    R4 email-code policy hook of WP8 (``login_handoff.EMAIL_CODE_POLICY``)."""
    from snowpea_core.jarvis import login_handoff

    login_handoff.EMAIL_CODE_POLICY = email_code_policy
    sessions = getattr(core, "sessions", None)
    hooks = getattr(sessions, "created_hooks", None)
    if hooks is None or any(getattr(h, "_vault_hook", False) for h in hooks):
        return

    def created(session: Any) -> None:
        if getattr(session, "role", None) == "jarvis" or jarvis_task(core, session):
            return
        if getattr(session, "parent_session_id", None):
            return  # a sub-agent: its root's tools decide
        vault = vault_of(core)
        if not vault.enabled() or not vault.index_path.exists():
            return
        root = str(getattr(session, "workdir", "") or "")
        for row in vault.list():
            if row.get("state") == "active" and allows_project(row, root):
                install(session)
                return

    created._vault_hook = True  # type: ignore[attr-defined]
    hooks.append(created)


__all__ = [
    "LOGIN_TOOL",
    "ChromiumDriver",
    "HostDriver",
    "LoginRefused",
    "add_grant",
    "allowance_refusal",
    "bind_grant",
    "named_in_words",
    "named_unambiguously",
    "person_words",
    "bind_step_credential",
    "attach",
    "browser_login",
    "email_code_policy",
    "fill_step",
    "install",
    "pick_field",
    "refusal_code",
    "scrub",
    "wall_outcome",
]
