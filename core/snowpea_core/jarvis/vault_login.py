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
SUBMIT_REFUSALS = FILL_REFUSALS | frozenset({"no_fill", "not_submit_control"})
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
                          origin=origin, kind=kind, target_id=facts.get("targetId"))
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
        return await self._call("host.credential.fill", {
            "fillId": fill_id, "targetId": target.target_id, "frameId": target.frame_id,
            "fieldRef": target.field_ref, "kind": target.kind, "value": value,
            "expectOrigin": target.origin})

    async def submit(self, fill_id: str, target_id: str | None, submit_ref: str | None
                     ) -> dict[str, Any]:
        return await self._call("host.credential.submit", {
            "fillId": fill_id, "targetId": target_id, "submitRef": submit_ref})

    async def check(self, target_id: str | None) -> dict[str, Any]:
        return await self._call("host.loginWall.check",
                                {"targetId": target_id} if target_id else {})


_FIELD_FACTS = """e => {
  const t = (e.getAttribute('type') || 'text').toLowerCase();
  const r = e.getClientRects();
  return {type: t, name: (e.name || '') + ' ' + (e.id || ''),
          ac: (e.autocomplete || '').toLowerCase(),
          visible: !!(r && r.length) && getComputedStyle(e).visibility !== 'hidden',
          enabled: !e.disabled && !e.readOnly,
          action: e.form ? e.form.action : null};
}"""


class ChromiumDriver:
    """The same calls on core's own Playwright page (the fallback provider).

    Field handles stay in core's memory (never a page-visible marker); a fill
    re-reads the frame's live URL and the element's type first, and refuses
    when the page navigated since the inspect.
    """

    def __init__(self, provider: Any, session_id: str) -> None:
        self.provider = provider
        self.session_id = session_id
        self._handles: dict[str, tuple[Any, Any]] = {}
        self._page_url: str | None = None

    async def _page(self) -> Any:
        return await self.provider._page(self.session_id)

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

    async def fill(self, fill_id: str, target: Target, value: str) -> dict[str, Any]:
        del fill_id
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
        await handle.fill(value)
        return {"filled": True}

    async def submit(self, fill_id: str, target_id: str | None, submit_ref: str | None
                     ) -> dict[str, Any]:
        del fill_id, target_id, submit_ref
        for _frame_obj, handle in self._handles.values():
            facts = await handle.evaluate(_FIELD_FACTS)
            if facts.get("type") == "password":
                await handle.press("Enter")
                return {"submitted": True}
        return {"submitted": False, "refused": "field_gone"}

    async def check(self, target_id: str | None) -> dict[str, Any]:
        del target_id
        page = await self._page()
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("load", timeout=10000)
        for frame in page.frames:
            for handle in await frame.query_selector_all("input[type=password]"):
                facts = await handle.evaluate(_FIELD_FACTS)
                if facts.get("visible"):
                    return {"outcome": "unknown"}
        return {"outcome": "ok"}


def scrub(answer: Any) -> dict[str, Any]:
    """Only the keys core reads from a host answer (``meta`` and the rest dropped)."""
    if not isinstance(answer, dict):
        return {}
    return {k: v for k, v in answer.items() if k in _ANSWER_KEYS}


def refusal_code(answer: dict[str, Any], known: frozenset[str]) -> str:
    """The host's refusal code when it is one the browser names, else ``fill_failed``."""
    code = answer.get("refused") or answer.get("code")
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


def email_code_policy(core: Any, step: Any) -> set[str] | None:
    """``login_handoff.EMAIL_CODE_POLICY`` (R4): sender domains, or ``None`` (off)."""
    origin = normalize_origin(str(getattr(step, "origin", "") or ""))
    if origin is None:
        return None
    vault = vault_of(core)
    if not vault.enabled() or not vault.index_path.exists():
        return None
    domains: set[str] = set()
    for row in vault.list():
        if row.get("state") != "active" or origin not in (row.get("origins") or []):
            continue
        if vault.usable(row) is not None or not row.get("autoEmailCode"):
            continue
        domains.update(str(d) for d in row.get("emailCodeFrom") or [])
    return domains or None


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
        why = vault.usable(row)
        if why:
            raise VaultError("credential_not_allowed", why)
        user, secret = vault.reveal(row["id"])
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


def allowance_refusal(core: Any, session: Any, row: dict[str, Any]) -> str | None:
    """Why ``session`` may not use ``row`` at all (``None``: it may, maybe after a confirm)."""
    root = _root(core, session)
    if getattr(session, "role", None) == "jarvis" or getattr(root, "role", None) == "jarvis":
        return ("Jarvis itself does not log in: create a browser task with session_create "
                "{browser: true, credentials: [handle]} at the person's request")
    if jarvis_task(core, root):
        allowed = set(getattr(session, "credential_allowance", ()) or ()) | \
            set(getattr(root, "credential_allowance", ()) or ())
        if row["id"] in allowed:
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


def _fail(code: str, message: str) -> ToolResult:
    return ToolResult(ok=False, error=f"{code}: {message}", meta={"code": code})


async def _fill(run: _Run, facts: dict[str, Any], kind: str, value: str | None = None
                ) -> tuple[Target, str]:
    core, session = run.ctx.core, run.ctx.session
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
            if value is None:
                try:
                    username, password = run.vault.reveal(run.row["id"])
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
    try:
        driver = await driver_for(ctx)
        task = str(_root(core, session).id)
        run = _Run(ctx, vault, row, driver, task)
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
        if not jarvis_task(core, root) and row["id"] not in root.credentials_confirmed:
            # §7.8.5: once per project session, a person's one-press confirmation.
            title = getattr(root, "title", None) or "this"
            if not await _person_confirms(core, session, row, origin, (
                    f"{title} session wants to log in to {origin} as {row.get('userHint')} "
                    "with Jarvis's saved login")):
                return _fail("declined", "the person did not allow this login here")
            root.credentials_confirmed.add(row["id"])
        if row.get("confirmEachUse") and not await _person_confirms(
                core, session, row, origin,
                f"Jarvis wants to log in to {origin} as {row.get('userHint')}"):
            return _fail("declined", "the person did not allow this use of the login")
        if step == "submit":
            pick_field(facts, list(row.get("origins") or []), "password")
            return await _submit_and_check(run, facts, origin, f"fill-{uuid.uuid4().hex[:8]}")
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
                answer = scrub(await driver.submit(fill_id, facts.get("targetId"),
                                                   facts.get("submitRef")))
                await _used(core, row, origin, "submit", session.id,
                            "submitted" if not (answer or {}).get("refused") else "refused")
                return ToolResult(ok=True, output=(
                    f"{'; '.join(run.lines)} and went on; this site asks for the password on "
                    f'the next page: call browser_login {{credential: "{row["handle"]}", '
                    'step: "password"} once it shows'))
            if step == "auto":
                return await _submit_and_check(run, facts, target.origin, fill_id)
        return ToolResult(ok=True, output="; ".join(run.lines) or "nothing to fill")
    except LoginRefused as exc:
        return _fail(exc.code, str(exc))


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
    "allowance_refusal",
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
