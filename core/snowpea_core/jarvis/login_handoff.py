"""Human steps of core-launched browsers and the view relay (M90 §9, WP8).

A core-launched browser (``hostRole`` jarvis or agents) that cannot finish a
login by itself opens a **step** (browser reply §6) and tells core with
``host.human.needed {step}``.  Core keeps one :class:`Step` per host step and
shows it to the person as a hand-off (``browser.login.*``, events
``browser.login.pending`` / ``browser.login.resolved``).  The person answers:

* a one-time code typed into core's secure code field (``browser.login.code``;
  owner decision V5: no seeds, a code each time) -> ``host.human.answer
  {type: "otp", code}``;
* "done" after acting on their device or in the view -> ``{type: "done"}``;
* cancel -> ``{type: "cancel"}`` (the view stops, the agent is told);
* anything that needs the page (CAPTCHA, an unknown wall): the **view**
  (``browser.view.*`` <-> ``host.view.*``), a screencast of the step's tab with
  the person's input relayed back.

Rules this module keeps:

* Only the core-launched host that serves the step's session may open or
  change a step; only that host may send frames for its views.
* A code or a credential value is passed through once and never kept, logged,
  put in an event, a session or the ledger.  Frames and input are relayed in
  memory only and go to the one connection that opened the view.
* A view is opened by a person: a local person directly, a remote web login
  only with the step's single-use 15-minute ticket and, through the tunnel,
  the terminal unlock.  Input is taken only from that connection.
* A step lives at most ``jarvis.browser.loginTimeoutMinutes`` (default 20);
  core expires it itself too.  Cancelling or ending a step stops its view.
* When the agent's call came back ``HumanStepPending`` before the person
  finished, the session is resumed (``session.continue`` semantics) once the
  step ends.
* Messenger notices go to the bound person's private chat only, and only for
  Jarvis's own browser (a project session's step shows on the person's apps).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("snowpea.jarvis.login_handoff")

#: Steps a session may have open (the browser keeps one per tab and per session).
MAX_STEPS = 64
#: Remote view tickets (§9.4).
TICKET_TTL_SEC = 15 * 60
#: Frame caps (B6): at most this many frames per second, this many bytes each.
MAX_FPS = 5
MAX_FRAME_BYTES = 200 * 1024
#: Frames forwarded and not yet acknowledged by the viewer (browser reply §6).
MAX_UNACKED = 2
#: Input calls per view per second (a flood is dropped, not queued).
MAX_INPUT_PER_SEC = 40
#: Wait for the browser's answer to one step answer (it has 15 s).
ANSWER_TIMEOUT_SEC = 20.0
#: The best-effort host.loginWall.check after every answer (the browser's window).
ANSWER_CHECK_TIMEOUT = 5.0
VIEW_START_TIMEOUT_SEC = 10.0
#: The host's view defaults (browser team, final B6): fps, JPEG quality, width.
VIEW_DEFAULTS = {"maxFps": 5, "quality": 60, "maxWidth": 1024}
#: ``host.view.ended`` reasons core passes on to the viewer (anything else: stopped).
#: ``navigation_refused`` keeps the step open; ``pay_quiet``: a payment page.
VIEW_END_REASONS = frozenset({"stopped", "idle", "step_closed", "tab_closed",
                              "navigation_refused", "pay_quiet", "replaced", "host_gone",
                              "closed", "answered"})
#: CDP modifier bits the host drops (Alt 1, Ctrl 2, Meta 4; Shift 8 stays).
DROPPED_MODIFIERS = 1 | 2 | 4
#: The longest code core passes on (digits or letters; spaces and dashes dropped).
CODE_RE = re.compile(r"^[0-9A-Za-z]{4,10}$")
EMAIL_CODE_RE = re.compile(r"^[0-9]{4,8}$")
HINT_CHARS = 200
#: Outcomes the browser reports for host.human.ended.
OUTCOMES = frozenset({"resolved", "cancelled", "expired", "tab_closed", "session_ended",
                      "navigated_away"})
OPEN_STATES = frozenset({"waiting", "viewing", "filling", "verifying"})

#: R4 (§19): ``policy(core, step) -> set of sender domains`` the person opted into
#: for this step's credential, or ``None`` when automatic email codes are off.
#: WP25 wires the per-credential ``emailCodeFrom`` / ``autoEmailCode``; until
#: then nothing is answered from mail.
EMAIL_CODE_POLICY: Callable[[Any, Step], set[str] | None] | None = None


class StepError(Exception):
    """A refused step operation: ``code`` is the RPC error code, ``reason`` the detail."""

    def __init__(self, code: str, message: str, reason: str) -> None:
        super().__init__(message)
        self.code = code
        self.reason = reason


def _now() -> float:
    return time.time()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(raw: Any) -> float | None:
    """The browser's time: ISO text, epoch seconds or epoch milliseconds."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        value = float(raw)
        return value / 1000.0 if value > 1e11 else value
    if isinstance(raw, str) and raw.strip():
        text = raw.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.timestamp()
    return None


def clean_origin(raw: str) -> str:
    """``scheme://host[:port]`` of what the browser reported, or ``""``."""
    from urllib.parse import urlsplit

    text = str(raw or "").strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        return ""
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def clean_hint(raw: Any) -> str | None:
    """Page text for the card: printable, one line, clipped (it stays untrusted)."""
    if not isinstance(raw, str):
        return None
    text = " ".join("".join(ch for ch in raw if ch.isprintable()).split())
    return text[:HINT_CHARS] or None


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------


@dataclass
class View:
    view_id: str
    step_id: str
    conn: Any
    width: int = 0
    height: int = 0
    max_fps: int = MAX_FPS
    quality: int = 60
    max_width: int = 1024
    #: Frames sent to the viewer and not acknowledged (seq numbers).
    unacked: set[int] = field(default_factory=set)
    last_frame: float = 0.0
    input_window: float = 0.0
    input_count: int = 0
    started: bool = False
    #: The newest frame that came before the start's answer (the host may send
    #: right after it answers): relayed once the view is registered.
    early: dict[str, Any] | None = None


@dataclass
class Ticket:
    step_id: str
    expires: float
    used: bool = False


@dataclass
class Step:
    """One open human step, keyed by core's own id."""

    id: str
    host_step: str
    surface: str
    role: str
    session_id: str
    target_id: str
    origin: str
    state: str
    need: dict[str, Any]
    wall_kind: str | None
    attempt: int
    opened_at: float
    expires_at: float
    can_view: bool
    #: The agent's call came back ``HumanStepPending``: resume the session on end.
    resume: bool = False
    view: View | None = None
    timer: asyncio.TimerHandle | None = None
    ended: bool = False

    def wire(self) -> dict[str, Any]:
        need = {k: v for k, v in self.need.items() if v is not None}
        modes: list[str] = ["done", "cancel"]
        if self.need.get("kind") == "otp":
            modes.insert(0, "code")
        if self.can_view:
            modes[-1:-1] = ["view", "remote"]
        return {
            "id": self.id,
            "sessionId": self.session_id,
            "role": self.role,
            "origin": self.origin,
            "state": self.state,
            "need": need,
            "wallKind": self.wall_kind,
            "attempt": self.attempt,
            "openedAt": iso(self.opened_at),
            "expiresAt": iso(self.expires_at),
            "canView": self.can_view,
            "viewing": self.view is not None,
            "modes": modes,
        }


# ---------------------------------------------------------------------------
# the store
# ---------------------------------------------------------------------------


class HandoffStore:
    """The daemon's open steps, views and tickets (memory only)."""

    def __init__(self, core: Any) -> None:
        self.core = core
        self.steps: dict[str, Step] = {}
        self._by_host: dict[tuple[str, str], str] = {}
        self.views: dict[str, View] = {}
        self._tickets: dict[str, Ticket] = {}
        self._view_locks: dict[str, asyncio.Lock] = {}
        #: ``(session id, origin) -> credential id`` a login of that session used
        #: there (``browser_login``, ``jarvis.vault.fillStep``): the R4 email-code
        #: policy reads only that credential's opt-in and senders.
        self.step_credentials: dict[tuple[str, str], str] = {}
        self._attached = False
        self.clock: Callable[[], float] = _now
        #: Hooks for tests and other work packages: ``listener(step, outcome)``.
        self.on_end: list[Callable[[Step, str], Any]] = []
        self._tasks: set[asyncio.Task[Any]] = set()

    # -- wiring ----------------------------------------------------------------
    def attach(self) -> None:
        if self._attached:
            return
        self._attached = True
        from snowpea_core.tools.host_tools import HOST_TOOLS

        HOST_TOOLS.drop_listeners.append(self._host_dropped)
        sessions = getattr(self.core, "sessions", None)
        if sessions is not None and hasattr(sessions, "on_close"):
            sessions.on_close.append(self._session_closed)

    def detach(self) -> None:
        from snowpea_core.tools.host_tools import HOST_TOOLS

        with contextlib.suppress(ValueError):
            HOST_TOOLS.drop_listeners.remove(self._host_dropped)
        sessions = getattr(self.core, "sessions", None)
        if sessions is not None and hasattr(sessions, "on_close"):
            with contextlib.suppress(ValueError):
                sessions.on_close.remove(self._session_closed)
        for step in list(self.steps.values()):
            if step.timer is not None:
                step.timer.cancel()
        self.steps.clear()
        self._by_host.clear()
        self.views.clear()
        self._tickets.clear()
        self._view_locks.clear()
        self.step_credentials.clear()
        self._attached = False

    def _spawn(self, coro: Any) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- settings ----------------------------------------------------------------
    def ttl_sec(self) -> float:
        try:
            return float(self.core.settings.jarvis.browser.loginTimeoutMinutes) * 60.0
        except Exception:  # noqa: BLE001 - the default
            return 20 * 60.0

    # -- reads -----------------------------------------------------------------
    def get(self, step_id: str) -> Step:
        step = self.steps.get(step_id)
        if step is None or step.ended:
            raise StepError("not_found", f"no open login step {step_id}", "step_unknown")
        return step

    def list(self, session_id: str | None = None) -> list[Step]:
        return [s for s in self.steps.values()
                if not s.ended and (session_id is None or s.session_id == session_id)]

    def open_for(self, session_id: str) -> bool:
        """The session's browser waits on the person (a host call deadline pauses)."""
        return any(s.session_id == session_id and not s.ended for s in self.steps.values())

    # -- from the browser ------------------------------------------------------------
    def _host_conn(self, surface: str) -> Any:
        from snowpea_core.tools.host_tools import HOST_TOOLS

        return HOST_TOOLS.connection(surface)

    def check_host(self, conn: Any, session_id: str) -> str:
        """The role of ``conn`` when it may open a step for ``session_id``."""
        from snowpea_core.tools.host_tools import HOST_TOOLS, core_role

        role = core_role(conn)
        surface = str(getattr(conn, "surface_id", "") or "")
        if role is None or not surface or not HOST_TOOLS.current(conn):
            raise StepError("unauthorized", "only a browser core launched may open a step",
                            "not_core_host")
        sessions = getattr(self.core, "sessions", None)
        session = sessions.get(session_id) if sessions is not None else None
        if session is None:
            raise StepError("not_found", f"no such session: {session_id}", "session_unknown")
        if HOST_TOOLS.owner_of(session) == surface or HOST_TOOLS.serves(session, surface):
            return role
        from snowpea_core import browser_agents

        agents = getattr(self.core, "browser_agents", None)
        if isinstance(agents, browser_agents.AgentBrowserService):
            if agents.serving_surface(session) == surface:
                return role
        raise StepError("unauthorized", "this browser does not serve that session",
                        "not_serving")

    async def needed(self, conn: Any, raw: dict[str, Any]) -> Step:
        """``host.human.needed {step}``: open or update a step."""
        surface = str(getattr(conn, "surface_id", "") or "")
        host_step = str(raw.get("stepId") or "")
        known_id = self._by_host.get((surface, host_step))
        known = self.steps.get(known_id) if known_id else None
        if known is not None and not known.ended:
            if known.session_id != str(raw.get("sessionId") or ""):
                raise StepError("invalid_params", "a step cannot move to another session",
                                "session_changed")
            self._update(known, raw)
            await self._announce(known)
            return known
        session_id = str(raw.get("sessionId") or "")
        role = self.check_host(conn, session_id)
        origin = clean_origin(str(raw.get("origin") or "") or str(raw.get("url") or ""))
        if not origin:
            raise StepError("invalid_params", "the step has no http(s) origin", "bad_origin")
        if len(self.list(session_id)) >= MAX_STEPS:
            raise StepError("unavailable", "too many open steps", "too_many_steps")
        now = self.clock()
        opened = _parse_time(raw.get("openedAt")) or now
        deadline = now + self.ttl_sec()
        host_expiry = _parse_time(raw.get("expiresAt"))
        if host_expiry is not None:
            deadline = min(deadline, max(host_expiry, now + 1.0))
        step = Step(
            id=f"hs_{secrets.token_hex(8)}",
            host_step=host_step,
            surface=surface,
            role=role,
            session_id=session_id,
            target_id=str(raw.get("targetId") or ""),
            origin=origin,
            state="waiting",
            need={},
            wall_kind=None,
            attempt=1,
            opened_at=min(opened, now),
            expires_at=deadline,
            can_view=False,
        )
        self._update(step, raw)
        self.steps[step.id] = step
        self._by_host[(surface, host_step)] = step.id
        self._arm(step)
        self._watch_host(conn)
        self._ledger(step, "opened")
        await self._announce(step)
        await self._tell_messenger(step)
        return step

    def _update(self, step: Step, raw: dict[str, Any]) -> None:
        state = str(raw.get("state") or "waiting")
        step.state = state if state in OPEN_STATES else "waiting"
        need = raw.get("need") if isinstance(raw.get("need"), dict) else {}
        kind = str(need.get("kind") or "unknown")
        step.need = {
            "kind": kind,
            "fields": [f for f in (need.get("fields") or [])
                       if f in ("username", "password")] or None,
            "otpChannel": need.get("otpChannel"),
            "otpLength": need.get("otpLength"),
            "hint": clean_hint(need.get("hint")),
        }
        wall = raw.get("wallKind")
        step.wall_kind = str(wall)[:64] if wall else None
        with contextlib.suppress(TypeError, ValueError):
            step.attempt = max(1, int(raw.get("attempt") or 1))
        step.can_view = bool(raw.get("canView"))

    async def ended_by_host(self, conn: Any, host_step: str, outcome: str) -> Step | None:
        """``host.human.ended``: only the step's own host may end it."""
        surface = str(getattr(conn, "surface_id", "") or "")
        step_id = self._by_host.get((surface, host_step))
        step = self.steps.get(step_id) if step_id else None
        if step is None or step.ended:
            return None
        await self.finish(step, outcome if outcome in OUTCOMES else "failed", tell_host=False)
        return step

    def note_pending(self, surface: str, session_id: str, host_step: str | None) -> None:
        """The agent's call came back ``HumanStepPending``: resume when the step ends."""
        for step in self.list(session_id):
            if step.surface != surface:
                continue
            if host_step and step.host_step != host_step:
                continue
            step.resume = True

    # -- from the person -------------------------------------------------------------
    async def _answer(self, step: Step, answer: dict[str, Any]) -> dict[str, Any]:
        conn = self._host_conn(step.surface)
        if conn is None or getattr(conn, "closed", False):
            await self.finish(step, "host_gone", tell_host=False)
            raise StepError("unavailable", "the browser that opened this step is gone",
                            "host_gone")
        checked: dict[str, Any] = {}
        try:
            result = await conn.call("host.human.answer",
                                     {"stepId": step.host_step, "answer": answer},
                                     timeout=ANSWER_TIMEOUT_SEC)
            checked = await self._close_window(conn, step)
        except TimeoutError as exc:
            await self._close_window(conn, step)
            raise StepError("unavailable", "the browser did not answer in time",
                            "host_timeout") from exc
        except asyncio.CancelledError:
            await self._close_window(conn, step)
            raise
        except Exception as exc:  # noqa: BLE001 - its error text names the reason only
            await self._close_window(conn, step)
            text = str(exc)
            if getattr(exc, "code", None) in ("method_not_found", "not_implemented") or (
                    "method not found" in text.lower() or "unknown method" in text.lower()):
                raise StepError("unavailable", "this browser does not answer human steps",
                                "unsupported") from None
            reason = next((name for name in ("StepUnknown", "StepClosed", "OriginMismatch",
                                             "FieldNotFound", "FillFailed", "StepBusy")
                           if name in text), "host_error")
            if reason in ("StepUnknown", "StepClosed"):
                await self.finish(step, "expired", tell_host=False)
            raise StepError("unavailable", f"the browser refused the answer ({reason})",
                            reason) from None
        if step.view is not None and answer.get("type") != "cancel":
            # The host ends an open view when it takes an answer (final B6); a
            # cancel closes the step, which stops the view itself.
            await self.stop_view(step.view, "answered", tell_host=False)
        out = dict(result) if isinstance(result, dict) else {}
        if "wall" not in out and isinstance(checked.get("wall"), bool):
            # The browser's answer said nothing of the wall: the check's does.
            out["wall"] = checked["wall"]
        return out

    async def _close_window(self, conn: Any, step: Step) -> dict[str, Any]:
        """The browser keeps the tab from model-visible reads from a
        host.human.answer until the next host.loginWall.check (B9 window): one
        follows every answer, success or not.  Best effort, at most
        :data:`ANSWER_CHECK_TIMEOUT`; errors ignored."""
        params: dict[str, Any] = {"sessionId": step.session_id}
        if step.target_id:
            params["targetId"] = step.target_id
        try:
            found = await asyncio.wait_for(
                conn.call("host.loginWall.check", params, timeout=ANSWER_CHECK_TIMEOUT),
                ANSWER_CHECK_TIMEOUT)
        except Exception:  # noqa: BLE001 - best effort (a timeout too)
            log.debug("the loginWall.check after a step answer was not answered")
            return {}
        return found if isinstance(found, dict) else {}

    def _after_answer(self, step: Step, result: dict[str, Any]) -> dict[str, Any]:
        state = str(result.get("state") or "waiting")
        wall_raw = result.get("wall")
        wall = None
        if isinstance(wall_raw, dict):
            wall = bool(wall_raw.get("present"))
        elif isinstance(wall_raw, bool):
            wall = wall_raw
        filled = [f for f in (result.get("filled") or []) if isinstance(f, str)][:4] or None
        if state in OPEN_STATES:
            step.state = state
        out: dict[str, Any] = {"id": step.id, "state": state if state in OPEN_STATES or state in (
            "resolved", "failed", "cancelled", "expired") else "waiting"}
        if wall is not None:
            out["wall"] = wall
        if filled:
            out["filled"] = filled
        return out

    async def answer_code(self, step_id: str, code: str, *, source: str = "person"
                          ) -> dict[str, Any]:
        """A one-time code (V5): the person typed it into core's secure field, or
        the R4 server path read it from mail.  Passed on once, never kept."""
        step = self.get(step_id)
        if step.need.get("kind") != "otp":
            raise StepError("invalid_params", "this step does not ask for a code", "not_otp")
        _require_https(step)
        cleaned = re.sub(r"[\s-]", "", str(code or ""))
        if not CODE_RE.match(cleaned):
            raise StepError("invalid_params", "a code is 4 to 10 letters or digits",
                            "bad_code")
        result = await self._answer(step, {"type": "otp", "code": cleaned})
        del cleaned, code
        self._ledger(step, "code", detail=source)
        out = self._after_answer(step, result)
        await self._announce(step)
        return out

    async def answer_credential(self, step_id: str, values: dict[str, str], *,
                                ref: str | None = None) -> dict[str, Any]:
        """``{type: "credential"}`` for WP25/WP26's secure form only (never chat text)."""
        step = self.get(step_id)
        if step.need.get("kind") != "credential":
            raise StepError("invalid_params", "this step does not ask for a login",
                            "not_credential")
        _require_https(step)
        clean = {k: str(v) for k, v in (values or {}).items()
                 if k in ("username", "password") and isinstance(v, str) and v}
        if not clean and not ref:
            raise StepError("invalid_params", "no login values", "empty")
        answer: dict[str, Any] = {"type": "credential", "values": clean}
        if ref:
            answer["ref"] = ref
        result = await self._answer(step, answer)
        clean.clear()
        answer.clear()
        self._ledger(step, "credential")
        out = self._after_answer(step, result)
        await self._announce(step)
        return out

    async def answer_email_code(self, step_id: str, code: str, sender: str,
                                received_at: float) -> dict[str, Any]:
        """R4 (§19): an email code from the isolated mail worker, server-checked.

        Only for an 'otp' step whose channel is email (or unknown), only when the
        person opted in for this step's credential (:data:`EMAIL_CODE_POLICY`),
        only from a sender domain they listed, received after the step opened,
        4-8 digits.  No model decides any of it.
        """
        step = self.get(step_id)
        policy = EMAIL_CODE_POLICY
        domains = policy(self.core, step) if policy is not None else None
        if not domains:
            raise StepError("unavailable", "automatic email codes are off for this login",
                            "email_codes_off")
        if step.need.get("kind") != "otp" or step.need.get("otpChannel") not in (
                None, "email", "unknown"):
            raise StepError("invalid_params", "this step does not ask for an email code",
                            "not_email_otp")
        domain = str(sender or "").rsplit("@", 1)[-1].strip().lower().rstrip(".")
        wanted = {d.strip().lower().rstrip(".") for d in domains}
        if not domain or not any(domain == d or domain.endswith("." + d) for d in wanted):
            raise StepError("unauthorized", "the mail is not from a sender you listed",
                            "sender")
        if float(received_at) < step.opened_at:
            raise StepError("invalid_params", "the mail is older than the step", "stale")
        if not EMAIL_CODE_RE.match(str(code or "")):
            raise StepError("invalid_params", "not a 4-8 digit code", "bad_code")
        return await self.answer_code(step_id, code, source="email")

    async def done(self, step_id: str) -> dict[str, Any]:
        step = self.get(step_id)
        result = await self._answer(step, {"type": "done"})
        out = self._after_answer(step, result)
        await self._announce(step)
        return out

    async def cancel(self, step_id: str, reason: str | None = None) -> dict[str, Any]:
        step = self.get(step_id)
        answer: dict[str, Any] = {"type": "cancel"}
        if reason:
            answer["reason"] = reason[:200]
        with contextlib.suppress(StepError):
            await self._answer(step, answer)
        await self.finish(step, "cancelled", tell_host=False)
        return {"id": step.id, "state": "cancelled"}

    # -- ending ------------------------------------------------------------------------
    def _arm(self, step: Step) -> None:
        loop = asyncio.get_running_loop()
        delay = max(0.0, step.expires_at - self.clock())
        step.timer = loop.call_later(delay, lambda: self._spawn(self._expire(step)))

    async def _expire(self, step: Step) -> None:
        if step.ended:
            return
        await self.finish(step, "expired", tell_host=True)

    async def finish(self, step: Step, outcome: str, *, tell_host: bool) -> None:
        """End ``step``: stop its view, tell the host (when asked), announce, resume."""
        if step.ended:
            return
        step.ended = True
        if step.timer is not None:
            step.timer.cancel()
            step.timer = None
        if step.view is not None:
            # Before the step leaves the store: stop_view finds its host through it.
            await self.stop_view(step.view, "step_closed", tell_host=True)
        self.steps.pop(step.id, None)
        self._view_locks.pop(step.id, None)
        self._by_host.pop((step.surface, step.host_step), None)
        for token, ticket in list(self._tickets.items()):
            if ticket.step_id == step.id:
                self._tickets.pop(token, None)
        if tell_host:
            conn = self._host_conn(step.surface)
            if conn is not None and not getattr(conn, "closed", False):
                with contextlib.suppress(Exception):
                    await conn.call("host.human.answer",
                                    {"stepId": step.host_step,
                                     "answer": {"type": "cancel", "reason": outcome}},
                                    timeout=ANSWER_TIMEOUT_SEC)
                await self._close_window(conn, step)
        state = {"resolved": "resolved", "cancelled": "cancelled",
                 "expired": "expired"}.get(outcome, "failed")
        step.state = state
        self._ledger(step, "ended", detail=outcome)
        if outcome == "resolved" and step.role == "jarvis":
            with contextlib.suppress(Exception):
                record_login(self.core, step.origin, self.clock())
        hub = getattr(self.core, "hub", None)
        if hub is not None:
            with contextlib.suppress(Exception):
                await hub.notify("browser.login.resolved", {
                    "id": step.id, "sessionId": step.session_id, "origin": step.origin,
                    "outcome": outcome})
        for listener in list(self.on_end):
            with contextlib.suppress(Exception):
                found = listener(step, outcome)
                if asyncio.iscoroutine(found):
                    await found
        if step.resume:
            await self._resume(step, outcome)

    async def _resume(self, step: Step, outcome: str) -> None:
        """``session.continue`` semantics (browser reply §6, HumanStepPending)."""
        sessions = getattr(self.core, "sessions", None)
        session = sessions.get(step.session_id) if sessions is not None else None
        if session is None:
            return
        if outcome == "resolved":
            note = (f"The person finished the login step on {step.origin}. Continue the "
                    "task where it stopped.")
        else:
            note = (f"The login step on {step.origin} ended without a login ({outcome}). "
                    "Do not retry it; stop that task and report that the login was not "
                    "completed.")
        from snowpea_core.agent import loop as agent_loop

        reason = "login"
        task = getattr(session, "turn_task", None)
        running = session.current_turn is not None or (task is not None and not task.done())
        if running:
            session.pending_notices.append(f"({reason}) {note}")
            return
        try:
            session.last_system_start = time.monotonic()
            agent_loop.start_turn(self.core, session, "", model_text=f"[system] ({reason}) {note}",
                                  initiator="system", reason=reason)
        except Exception:  # noqa: BLE001 - a session that cannot run keeps the note
            log.warning("could not resume %s after a login step", step.session_id,
                        exc_info=True)

    def _host_dropped(self, conn: Any) -> None:
        surface = str(getattr(conn, "surface_id", "") or "")
        for step in [s for s in self.steps.values() if s.surface == surface]:
            self._spawn(self.finish(step, "host_gone", tell_host=False))

    def _watch_host(self, conn: Any) -> None:
        hooks = getattr(conn, "on_close", None)
        if isinstance(hooks, list) and self._host_dropped not in hooks:
            hooks.append(self._host_dropped)

    def bind_credential(self, session_id: str, origin: str, credential_id: str) -> None:
        """The login ``credential_id`` was used by ``session_id`` on ``origin``."""
        key = (str(session_id), str(origin))
        self.step_credentials.pop(key, None)
        self.step_credentials[key] = str(credential_id)
        while len(self.step_credentials) > 512:
            self.step_credentials.pop(next(iter(self.step_credentials)))

    def credential_of(self, step: Step) -> str | None:
        """The credential the step's session used on the step's origin, if any."""
        return self.step_credentials.get((step.session_id, step.origin))

    async def _session_closed(self, session_id: str, *_: Any) -> None:
        for key in [k for k in self.step_credentials if k[0] == str(session_id)]:
            self.step_credentials.pop(key, None)
        for step in self.list(str(session_id)):
            await self.finish(step, "session_ended", tell_host=True)

    # -- tickets -----------------------------------------------------------------------
    def issue_ticket(self, step: Step) -> tuple[str, float]:
        now = self.clock()
        for token, ticket in list(self._tickets.items()):
            if ticket.expires <= now or ticket.used:
                self._tickets.pop(token, None)
        token = secrets.token_urlsafe(24)
        expires = min(now + TICKET_TTL_SEC, step.expires_at)
        self._tickets[_digest(token)] = Ticket(step.id, expires)
        return token, expires

    def use_ticket(self, step: Step, token: str | None) -> bool:
        if not token:
            return False
        ticket = self._tickets.get(_digest(token))
        if ticket is None or ticket.used or ticket.step_id != step.id:
            return False
        if ticket.expires <= self.clock():
            self._tickets.pop(_digest(token), None)
            return False
        ticket.used = True
        return True

    # -- the view ----------------------------------------------------------------------
    async def open_view(self, step: Step, viewer: Any, max_width: int | None) -> View:
        """Open the step's view for ``viewer``, replacing the one before.

        Serialised per step (review: two concurrent opens both became active,
        and the replaced viewer kept frames and input): the second open waits
        for the first, then replaces it; frames and input are taken only for
        the step's current view (:meth:`frame`, :meth:`input`)."""
        lock = self._view_locks.setdefault(step.id, asyncio.Lock())
        async with lock:
            return await self._open_view(step, viewer, max_width)

    async def _open_view(self, step: Step, viewer: Any, max_width: int | None) -> View:
        if step.ended:
            raise StepError("not_found", "the step ended", "step_unknown")
        if not step.can_view:
            raise StepError("unavailable", "this browser cannot show the page (no view)",
                            "no_view")
        conn = self._host_conn(step.surface)
        if conn is None or getattr(conn, "closed", False):
            raise StepError("unavailable", "the browser that opened this step is gone",
                            "host_gone")
        if step.view is not None:
            await self.stop_view(step.view, "replaced", tell_host=True)
        view = View(view_id=f"hv_{secrets.token_hex(8)}", step_id=step.id, conn=viewer)
        params: dict[str, Any] = {"viewId": view.view_id, "stepId": step.host_step,
                                  "maxFps": MAX_FPS, "quality": VIEW_DEFAULTS["quality"],
                                  "maxWidth": int(max_width or VIEW_DEFAULTS["maxWidth"])}
        # Known before the call: a frame the host sends right after its answer
        # may be read before the answer itself.
        self.views[view.view_id] = view
        try:
            result = await conn.call("host.view.start", params, timeout=VIEW_START_TIMEOUT_SEC)
        except Exception as exc:  # noqa: BLE001 - the reason only
            self.views.pop(view.view_id, None)
            raise StepError("unavailable", "the browser could not start the view",
                            "view_failed") from exc
        try:
            view.width = max(1, min(8192, int(result.get("width") or 0)))
            view.height = max(1, min(8192, int(result.get("height") or 0)))
            # What the host settled on (it may lower what core asked for).
            view.max_fps = max(1, min(MAX_FPS, int(result.get("maxFps")
                                                   or VIEW_DEFAULTS["maxFps"])))
            view.quality = max(1, min(100, int(result.get("quality")
                                               or VIEW_DEFAULTS["quality"])))
            view.max_width = max(1, min(8192, int(result.get("maxWidth")
                                                  or VIEW_DEFAULTS["maxWidth"])))
        except (TypeError, ValueError, AttributeError) as exc:
            self.views.pop(view.view_id, None)
            raise StepError("unavailable", "the browser could not start the view",
                            "view_failed") from exc
        view.started = True
        if step.ended:
            self.views.pop(view.view_id, None)
            with contextlib.suppress(Exception):
                await conn.notify("host.view.stop", {"viewId": view.view_id})
            raise StepError("not_found", "the step ended", "step_unknown")
        step.view = view
        early, view.early = view.early, None
        if early is not None:
            # Relayed before anything else can yield, so it keeps its fps slot.
            await self.frame(conn, early)
        hooks = getattr(viewer, "on_close", None)
        if isinstance(hooks, list):
            hooks.append(self._viewer_closed)
        if step.state == "waiting":
            step.state = "viewing"
        await self._announce(step)
        return view

    def _viewer_closed(self, conn: Any) -> None:
        for view in [v for v in self.views.values() if v.conn is conn]:
            self._spawn(self.stop_view(view, "closed", tell_host=True, tell_viewer=False))

    def view_of(self, view_id: str, conn: Any) -> View:
        """The view ``conn`` opened (anyone else: not found, never another's view)."""
        view = self.views.get(view_id)
        if view is None or view.conn is not conn:
            raise StepError("not_found", f"no such view: {view_id}", "view_unknown")
        return view

    async def stop_view(self, view: View, reason: str, *, tell_host: bool,
                        tell_viewer: bool = True) -> None:
        if self.views.pop(view.view_id, None) is None:
            return
        step = self.steps.get(view.step_id)
        if step is not None and step.view is view:
            step.view = None
            if step.state == "viewing":
                step.state = "waiting"
        hooks = getattr(view.conn, "on_close", None)
        if isinstance(hooks, list) and not any(v.conn is view.conn for v in self.views.values()):
            with contextlib.suppress(ValueError):
                hooks.remove(self._viewer_closed)
        if tell_host and step is not None:
            conn = self._host_conn(step.surface)
            if conn is not None and not getattr(conn, "closed", False):
                with contextlib.suppress(Exception):
                    await conn.notify("host.view.stop", {"viewId": view.view_id})
        if tell_viewer and not getattr(view.conn, "closed", False):
            with contextlib.suppress(Exception):
                await view.conn.notify("browser.view.ended",
                                       {"viewId": view.view_id, "reason": reason})
        if step is not None and not step.ended:
            await self._announce(step)

    async def frame(self, conn: Any, raw: dict[str, Any]) -> bool:
        """``host.view.frame``: relay to the viewer, within the caps; else drop and ack."""
        view = self.views.get(str(raw.get("viewId") or ""))
        step = self.steps.get(view.step_id) if view is not None else None
        surface = str(getattr(conn, "surface_id", "") or "")
        if view is None or step is None or step.surface != surface:
            return False  # not this host's view: dropped, never relayed
        if not view.started:
            # Before the start's answer was read: keep the first one (its fps
            # slot); later ones are dropped and acked, as a too-soon frame is.
            if view.early is None and _jpeg_within(str(raw.get("data") or "")):
                view.early = dict(raw)
            else:
                with contextlib.suppress(Exception):
                    await conn.notify("host.view.ack", {"viewId": view.view_id,
                                                         "seq": int(raw.get("seq") or 0)})
            return False
        seq = int(raw.get("seq") or 0)
        if step.view is not view:
            # Not the step's current view (a replaced one): dropped and acked.
            with contextlib.suppress(Exception):
                await conn.notify("host.view.ack", {"viewId": view.view_id, "seq": seq})
            return False
        data = str(raw.get("data") or "")
        ok = _jpeg_within(data)
        now = time.monotonic()
        min_gap = 1.0 / max(1, min(view.max_fps, MAX_FPS))
        too_soon = view.last_frame and now - view.last_frame < min_gap * 0.9
        if not ok or too_soon or len(view.unacked) >= MAX_UNACKED or getattr(
                view.conn, "closed", False):
            with contextlib.suppress(Exception):
                await conn.notify("host.view.ack", {"viewId": view.view_id, "seq": seq})
            return False
        view.last_frame = now
        view.unacked.add(seq)
        try:
            await view.conn.notify("browser.view.frame", {
                "viewId": view.view_id, "seq": seq, "data": data,
                "width": int(raw.get("width") or view.width),
                "height": int(raw.get("height") or view.height)})
        except Exception:  # noqa: BLE001 - a dead viewer stops the view
            view.unacked.discard(seq)
            await self.stop_view(view, "closed", tell_host=True, tell_viewer=False)
            return False
        return True

    async def ack(self, view: View, seq: int) -> None:
        if seq not in view.unacked:
            return
        view.unacked.discard(seq)
        step = self.steps.get(view.step_id)
        conn = self._host_conn(step.surface) if step is not None else None
        if conn is not None:
            with contextlib.suppress(Exception):
                await conn.notify("host.view.ack", {"viewId": view.view_id, "seq": seq})

    async def input(self, view: View, events: list[dict[str, Any]]) -> bool:
        """The viewer's input, relayed as the person's; never logged or kept.

        Only the step's current view sends input (a replaced view: ``False``)."""
        current = self.steps.get(view.step_id)
        if current is None or current.view is not view or view.view_id not in self.views:
            return False
        now = time.monotonic()
        if now - view.input_window >= 1.0:
            view.input_window, view.input_count = now, 0
        view.input_count += 1
        if view.input_count > MAX_INPUT_PER_SEC:
            return False
        for event in events:
            for axis, limit in (("x", view.width), ("y", view.height)):
                value = event.get(axis)
                if value is not None and limit and value > limit:
                    raise StepError("invalid_params", "input outside the frame", "bad_input")
        # The host drops Ctrl/Alt/Meta combinations and middle clicks: core does
        # not send them (no shortcut reaches the page through the view).
        events = [e for e in events
                  if not (int(e.get("modifiers") or 0) & DROPPED_MODIFIERS)
                  and e.get("button") != "middle"]
        if not events:
            return True
        step = self.steps.get(view.step_id)
        conn = self._host_conn(step.surface) if step is not None else None
        if conn is None or getattr(conn, "closed", False):
            raise StepError("unavailable", "the browser is gone", "host_gone")
        await conn.notify("host.view.input", {"viewId": view.view_id, "events": events})
        return True

    async def view_ended_by_host(self, conn: Any, view_id: str, reason: str) -> None:
        view = self.views.get(view_id)
        step = self.steps.get(view.step_id) if view is not None else None
        if view is None or step is None or step.surface != str(
                getattr(conn, "surface_id", "") or ""):
            return
        # navigation_refused and pay_quiet end the view only; the step stays open.
        await self.stop_view(view, reason if reason in VIEW_END_REASONS else "stopped",
                             tell_host=False)

    # -- surfaces ----------------------------------------------------------------------
    async def _announce(self, step: Step) -> None:
        hub = getattr(self.core, "hub", None)
        if hub is None or step.ended:
            return
        with contextlib.suppress(Exception):
            await hub.notify("browser.login.pending", {"handoff": step.wire()})

    async def _tell_messenger(self, step: Step) -> None:
        """One notice to the bound person's private chat (§9.5); Jarvis's browser only."""
        if step.role != "jarvis":
            return
        jarvis = getattr(self.core, "jarvis", None)
        if jarvis is None or not getattr(jarvis, "hooks", None):
            return
        run = getattr(jarvis, "_run_hooks", None)
        if run is None:
            return
        with contextlib.suppress(Exception):
            await run("login_step", {"id": step.id, "origin": step.origin,
                                     "kind": step.need.get("kind") or "unknown",
                                     "link": remote_link(self.core, step.id, None)})

    def _ledger(self, step: Step, action: str, detail: str | None = None) -> None:
        """Jarvis's ledger, for Jarvis's browser only (never a code or a value)."""
        if step.role != "jarvis":
            return
        try:
            from snowpea_core.jarvis.delegation import engine_for

            engine_for(self.core).ledger.record_handoff(
                action, handoff=step.id, origin=step.origin, session=step.session_id,
                need=str(step.need.get("kind") or "unknown"), detail=detail)
        except Exception:  # noqa: BLE001 - the ledger never blocks a step
            log.debug("jarvis ledger handoff line failed", exc_info=True)


def looks_like_code(text: str) -> bool:
    """A chat reply that carries a one-time code (the secure field takes 4-10
    letters or digits, :data:`CODE_RE`): a short message (at most 40 characters,
    four words) with a token of 4-10 ``[A-Za-z0-9]`` that has a digit (``482913``,
    ``K7QX9P``, ``AB-12-CD`` with its dashes or spaces taken out), or is all
    capitals (``QXWPRT``), or is the whole message and not an ordinary word
    (``kQxwpr``; ``thanks`` / ``Done`` are words, not codes)."""
    body = str(text or "").strip()
    if not body or len(body) > 40 or len(body.split()) > 4:
        return False
    texts = [body]
    if re.fullmatch(r"[0-9A-Za-z]+(?:[\s-][0-9A-Za-z]+)*", body):
        texts.append(re.sub(r"[\s-]", "", body))  # "123 456", "AB-12-CD"
    for candidate in texts:
        for token in re.findall(r"(?<![0-9A-Za-z])[0-9A-Za-z]{4,10}(?![0-9A-Za-z])",
                                candidate):
            if any(ch.isdigit() for ch in token):
                return True
            if token.isupper() and len(token) >= 5:
                return True
            if token == body and not re.fullmatch(r"[A-Z]?[a-z]+", token):
                return True
    return False


def _require_https(step: Step) -> None:
    """A secret (a password, a code) is answered only to an https step (review:
    core relied on the host alone to refuse a plain-http target).  The host
    still re-checks the live frame and form at the moment it fills."""
    if not str(step.origin or "").startswith("https://"):
        raise StepError("invalid_params", (
            f"{step.origin} is not https: no password or code is sent to it"), "insecure")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _jpeg_within(data: str) -> bool:
    """Base64 JPEG of at most :data:`MAX_FRAME_BYTES`."""
    if not data or len(data) > (MAX_FRAME_BYTES * 4) // 3 + 8:
        return False
    try:
        head = base64.b64decode(data[:8] + "=" * (-len(data[:8]) % 4), validate=False)
    except (binascii.Error, ValueError):
        return False
    return head[:2] == b"\xff\xd8"


# ---------------------------------------------------------------------------
# remote link, logins record
# ---------------------------------------------------------------------------


def web_path(handoff_id: str, ticket: str | None) -> str:
    path = f"/web/#/jarvis/login/{handoff_id}"
    return f"{path}?ticket={ticket}" if ticket else path


def remote_problem(core: Any) -> str | None:
    """Why the phone view cannot be offered now, or ``None``."""
    try:
        if not core.settings.jarvis.browser.remoteView:
            return "remote_view_off"
        if not core.settings.web.remote.enabled:
            return "remote_off"
    except Exception:  # noqa: BLE001
        return "remote_off"
    listener = getattr(core, "web_remote", None)
    if listener is None or not getattr(listener, "listening", False):
        return "remote_not_running"
    return None


def remote_link(core: Any, handoff_id: str, ticket: str | None) -> str | None:
    """The full link through the tunnel, when it runs (else ``None``)."""
    tunnel = getattr(core, "tunnel", None)
    origin = getattr(tunnel, "origin", None) if getattr(tunnel, "active", False) else None
    if not origin or remote_problem(core) is not None:
        return None
    return f"{str(origin).rstrip('/')}{web_path(handoff_id, ticket)}"


def logins_path(home: Path) -> Path:
    return Path(home) / "jarvis" / "browser" / "logins.json"


def read_logins(home: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(logins_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("logins") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict) and isinstance(r.get("origin"), str)]


def record_login(core: Any, origin: str, at: float) -> None:
    """``{origin, at}`` of a finished Jarvis login (§9.2 Record): no account or value."""
    from snowpea_core.util.atomic import write_atomic

    home = Path(core.paths.home)
    rows = [r for r in read_logins(home) if r.get("origin") != origin]
    rows.append({"origin": origin, "at": iso(at)})
    path = logins_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps({"logins": rows[-200:]}, indent=2))
    with contextlib.suppress(OSError):
        path.chmod(0o600)


def store_of(core: Any) -> HandoffStore:
    found = getattr(core, "login_handoffs", None)
    if not isinstance(found, HandoffStore):
        found = HandoffStore(core)
        core.login_handoffs = found
    return found


# ---------------------------------------------------------------------------
# entries for other work packages (WP25 / WP26 / the mail worker)
# ---------------------------------------------------------------------------


async def answer_code(core: Any, step_id: str, code: str) -> dict[str, Any]:
    return await store_of(core).answer_code(step_id, code)


async def answer_credential(core: Any, step_id: str, values: dict[str, str], *,
                            ref: str | None = None) -> dict[str, Any]:
    return await store_of(core).answer_credential(step_id, values, ref=ref)


async def answer_email_code(core: Any, step_id: str, code: str, sender: str,
                            received_at: float) -> dict[str, Any]:
    return await store_of(core).answer_email_code(step_id, code, sender, received_at)


def note_call_result(core: Any, surface: str, session_id: str, answer: dict[str, Any]) -> None:
    """``tool.invoke`` came back: ``HumanStepPending`` marks the step for a resume."""
    if not isinstance(answer, dict):
        return
    meta = answer.get("meta") if isinstance(answer.get("meta"), dict) else {}
    pending = meta.get("humanStepPending")
    error = str(answer.get("error") or "")
    if not pending and "HumanStepPending" not in error:
        return
    host_step = None
    if isinstance(pending, dict) and pending.get("stepId"):
        host_step = str(pending["stepId"])
    store = getattr(core, "login_handoffs", None)
    if isinstance(store, HandoffStore):
        store.note_pending(surface, session_id, host_step)


def waiting(core: Any, session_id: str) -> bool:
    store = getattr(core, "login_handoffs", None)
    return isinstance(store, HandoffStore) and store.open_for(session_id)


__all__ = [
    "EMAIL_CODE_POLICY",
    "HandoffStore",
    "Step",
    "StepError",
    "View",
    "answer_code",
    "answer_credential",
    "answer_email_code",
    "note_call_result",
    "read_logins",
    "remote_link",
    "remote_problem",
    "store_of",
    "waiting",
    "web_path",
]
