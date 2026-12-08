"""Jarvis's setup conversation (M90 §2): onboarding steps, their store and tools.

When the person turns Jarvis on, Jarvis leads a short setup: which projects it
sees, a messenger, Gmail and Calendar, briefings, its browser, and how
talkative to be.  Each step can be skipped or put off, setup can be resumed on
any surface and run again at any time.

The state lives in ``$SNOWPEA_HOME/jarvis/onboarding.json`` (0600, the folder
0700; outside ``settings.json`` so no worker session edits it with a settings
write)::

    {"version": 1, "startedAt": "…", "finishedAt": null, "wokeAt": "…",
     "steps": {"projects": {"state": "done", "at": "…"}, …}}

Rules held here:

* A step is ``pending | done | skipped | later``.  ``later`` carries
  ``remindAfter`` (``jarvis.onboarding.remindDays``, default 3 days); once it
  passes, the step is *due* and the context line says so.
* A step whose condition already holds (a messenger bound, Google applied and
  signed in, a briefing on, a browser available) becomes ``done`` by itself
  (:meth:`Onboarding.refresh`), so Jarvis never asks about what is set up.
  ``done`` for such a step is refused while its condition does not hold.
* Turning Jarvis on wakes it once with a fixed message listing the pending
  steps (:meth:`Onboarding.on_enable`): when the file is missing, or setup is
  unfinished and nothing was touched for :data:`STALE_AFTER`.
* The wake is a ``system`` turn: Jarvis may only greet and ask there.  It may
  mark a step only in a turn that is verifiably the person's own request, or
  with the person's answer to a *setup question* about that step
  (``ask_user`` with ``setup_step``): the server writes its answers, asks it
  privately (a messenger asks only in the bound person's private chat), and
  the pick of a checked person — their own app, TUI or web login, or the
  bound person in a chat; never a browser host, a connector or another chat
  member — allows exactly one matching mark in that turn (Later: later, Skip:
  skipped, Yes: done, Not now / Don't ask me again: every pending step).
* ``onboarding_restart`` needs the person's own request *and* their press on
  a server-written confirmation.
* The store is under the tamper guard and written atomically (:class:`Onboarding`).
* Every change emits ``jarvis.onboarding.changed`` (a person-only event).
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from snowpea_core.agent import runtime_context
from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis.clock import iso, parse_iso
from snowpea_core.security.tamper import FileGuard
from snowpea_core.server.protocol import JarvisOnboardingState, JarvisOnboardingStep
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult
from snowpea_core.util.atomic import write_atomic

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

log = logging.getLogger("snowpea.jarvis.onboarding")

#: File name under ``$SNOWPEA_HOME/jarvis``.
FILE_NAME = "onboarding.json"
VERSION = 1
#: The steps, in the order Jarvis asks them (§2.2).
STEPS: tuple[str, ...] = ("projects", "messenger", "google", "briefing", "browser", "notify")
STATES: tuple[str, ...] = ("pending", "done", "skipped", "later")
#: Steps with a condition the server checks; ``done`` needs it to hold.
CONDITION_STEPS: frozenset[str] = frozenset({"messenger", "google", "briefing", "browser"})
#: Unfinished setup untouched this long is raised again when Jarvis is turned on.
STALE_AFTER = timedelta(hours=24)
#: The wake's marker; clients show it as any other Jarvis wake.
WAKE_MARK = "[onboarding]"
#: Runtime-context provider name and its place (right after the overview table).
CONTEXT_NAME = "jarvis-onboarding"
CONTEXT_ORDER = 205

#: What Jarvis asks or does at each step (§2.2), and the tools it ends with.
STEP_GUIDE: dict[str, tuple[str, tuple[str, ...]]] = {
    "projects": (
        "List the projects you see (project_list) and, by name, the ones hidden from you. Ask "
        "which ones you should see; the person confirms exposure on a card. Done when they "
        "confirmed the card or said it is fine as is.",
        ("project_expose_request",),
    ),
    "messenger": (
        "Ask whether they want to reach you on Telegram or Discord. If yes, point them to "
        "Settings > Messengers in the app; binding a chat is the person's own step there. "
        "Done by itself once a chat is bound.",
        (),
    ),
    "google": (
        "Ask whether you should read their Gmail and Calendar. If yes, walk them through the "
        "guided connect one step at a time; the client ID and secret go only into the app's "
        "settings window on the PC, never into chat. Done by itself once Google is signed in.",
        ("connect_propose", "connect_status"),
    ),
    "briefing": (
        "Propose a daily briefing (time, days, sections) and ask which projects get their own "
        "briefing. Done by itself once a briefing is on.",
        ("briefing_propose",),
    ),
    "browser": (
        "Explain that you do web work through a browser worker session with its own profile, "
        "and ask which sites it should be logged into. Done by itself once a browser is "
        "available to you; logins are optional.",
        ("browser_login_request",),
    ),
    "notify": (
        "Propose how you keep them informed (the proactive and notify switches), showing "
        "today's values. Done when they confirmed or skipped.",
        ("notify_propose",),
    ),
}

#: What onboarding_mark tells Jarvis when it may not mark a step now.
_NOT_PERSON = (
    "mark a setup step only after the person answered it: in a turn they started, or with "
    "their answer to your ask_user with setup_step for this step in this turn, and only the "
    "state their answer chose (each answer once). In a wake, only greet and ask"
)


class OnboardingError(ValueError):
    """A step change that is not allowed; the message says why."""


def _fresh() -> dict[str, Any]:
    return {
        "version": VERSION,
        "startedAt": None,
        "finishedAt": None,
        "steps": {name: {"state": "pending"} for name in STEPS},
    }


def _clean(raw: Any) -> dict[str, Any]:
    """The store as read, with every step present and unknown values dropped."""
    data = _fresh()
    if not isinstance(raw, dict):
        return data
    for key in ("startedAt", "finishedAt", "wokeAt"):
        value = raw.get(key)
        if isinstance(value, str) and parse_iso(value) is not None:
            data[key] = value
    if raw.get("review") is True:
        data["review"] = True
    steps = raw.get("steps") if isinstance(raw.get("steps"), dict) else {}
    for name in STEPS:
        step = steps.get(name)
        if not isinstance(step, dict) or step.get("state") not in STATES:
            continue
        kept: dict[str, Any] = {"state": step["state"]}
        for key in ("at", "remindAfter"):
            value = step.get(key)
            if isinstance(value, str) and parse_iso(value) is not None:
                kept[key] = value
        if step.get("auto") is True and step["state"] == "done":
            kept["auto"] = True
        data["steps"][name] = kept
    return data


class Onboarding:
    """The setup steps of one Jarvis service: store, conditions, wake, context line.

    The file is under the tamper guard (:class:`~snowpea_core.security.tamper.FileGuard`)
    from the first use on (the service makes it at daemon start): the daemon is
    its only writer, every decision reads the daemon's own copy, and a change
    from outside — a setup marked finished, a reminder pushed away, the file
    removed or replaced by a link — is put back and reported.  Writes go
    through :func:`~snowpea_core.util.atomic.write_atomic` (a random temporary
    name, opened exclusively and never through a link).
    """

    def __init__(self, service: JarvisService) -> None:
        self.service = service
        self.path = Path(service.home) / FILE_NAME
        self._lock = threading.Lock()
        home = getattr(getattr(getattr(service, "core", None), "paths", None), "home", None)
        self.guard = FileGuard(self.path, home=home, what="Jarvis's setup record")
        #: ``(path, what happened, note)`` when the file was changed from outside.
        self.tamper_listeners: list[Any] = []
        self.guard.listeners = self.tamper_listeners

    # -- the store -------------------------------------------------------------
    def _now(self) -> datetime:
        return self.service.clock.now()  # type: ignore[no-any-return]

    def arm(self) -> None:
        """Take the file as it is now; from here on only this store writes it."""
        with self._lock:
            self.guard.arm()

    def _bytes(self) -> bytes | None:
        try:
            return self.guard.verified()
        except OSError:
            log.warning("could not read %s", self.path, exc_info=True)
            return None

    def exists(self) -> bool:
        return self._bytes() is not None

    def read(self) -> dict[str, Any]:
        data = self._bytes()
        if data is None:
            return _fresh()
        try:
            return _clean(json.loads(data.decode("utf-8")))
        except (UnicodeDecodeError, ValueError):
            log.warning("%s is unreadable; starting setup afresh", self.path)
            return _fresh()

    def _write(self, data: dict[str, Any]) -> None:
        folder = self.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(folder, 0o700)
        payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        # A guarded file is replaced even when a link was planted in its place.
        write_atomic(self.path, payload, replace_link=self.guard.armed)
        self.guard.wrote(payload)

    def _finish(self, data: dict[str, Any]) -> None:
        pending = [n for n in STEPS if data["steps"][n]["state"] == "pending"]
        if pending:
            data["finishedAt"] = None
        else:
            data.pop("review", None)
            if not data.get("finishedAt"):
                data["finishedAt"] = iso(self._now())

    # -- the view ---------------------------------------------------------------
    def due(self, data: dict[str, Any]) -> list[str]:
        """``later`` steps whose reminder time has passed."""
        now = self._now()
        out: list[str] = []
        for name in STEPS:
            step = data["steps"][name]
            when = parse_iso(step.get("remindAfter"))
            if step["state"] == "later" and when is not None and when <= now:
                out.append(name)
        return out

    def view(self, data: dict[str, Any] | None = None,
             satisfied: dict[str, bool | None] | None = None) -> JarvisOnboardingState:
        data = data if data is not None else self.read()
        pending = [n for n in STEPS if data["steps"][n]["state"] == "pending"]
        return JarvisOnboardingState(
            steps={
                name: JarvisOnboardingStep(
                    **data["steps"][name],
                    satisfied=(satisfied or {}).get(name),
                )
                for name in STEPS
            },
            startedAt=data.get("startedAt"),
            finishedAt=data.get("finishedAt"),
            next=pending[0] if pending else None,  # type: ignore[arg-type]
            due=self.due(data),  # type: ignore[arg-type]
        )

    def context_line(self) -> str:
        """One line for each Jarvis turn while setup is open or a step is due."""
        if not self.exists():
            return ""
        data = self.read()
        pending = [n for n in STEPS if data["steps"][n]["state"] == "pending"]
        due = self.due(data)
        if not pending and not due:
            return ""
        parts = []
        if pending:
            parts.append(f"next={pending[0]}, pending=[{', '.join(pending)}]")
        if due:
            parts.append(f"due (put off, may be raised again)=[{', '.join(due)}]")
        return ("onboarding: " + "; ".join(parts)
                + " (onboarding_state says what each step asks)")

    # -- conditions ---------------------------------------------------------------
    async def conditions(self) -> dict[str, bool | None]:
        """Each step's condition now; ``None`` for a step that is the person's call only."""
        out: dict[str, bool | None] = {name: None for name in STEPS}
        # CONDITION_STEPS gate "done"; "projects" is only checked (done by itself
        # once it holds, and the person may still call it done as it is).
        for name in _CHECKS:
            try:
                out[name] = await _CHECKS[name](self.service)
            except Exception:  # noqa: BLE001 - a broken check is "not yet"
                log.debug("onboarding check %s failed", name, exc_info=True)
                out[name] = False
        return out

    async def refresh(self) -> JarvisOnboardingState:
        """Check the conditions; a step that already holds becomes ``done`` by itself."""
        satisfied = await self.conditions()
        changed = False
        with self._lock:
            data = self.read()
            # While the person reviews everything (restart with reviewAll), a step
            # that is set up is still asked about, not ticked off by itself.
            if self.exists() and not data.get("review"):
                now = iso(self._now())
                for name in STEPS:
                    step = data["steps"][name]
                    if satisfied.get(name) and step["state"] != "done":
                        data["steps"][name] = {"state": "done", "at": now, "auto": True}
                        changed = True
                before = data.get("finishedAt")
                self._finish(data)
                changed = changed or data.get("finishedAt") != before
                if changed:
                    self._write(data)
        view = self.view(data, satisfied)
        if changed:
            await self._announce(view)
        return view

    # -- changes ------------------------------------------------------------------
    async def mark(self, step: str, state: str) -> JarvisOnboardingState:
        """Set ``step`` (``"all"``: every pending step) to ``state``.

        Raises :class:`OnboardingError` for a change that is not allowed.
        """
        if state not in STATES:
            raise OnboardingError(f"state is one of {', '.join(STATES)}")
        if step != "all" and step not in STEPS:
            raise OnboardingError(f"step is one of {', '.join(STEPS)} (or 'all')")
        if step == "all" and state not in ("skipped", "later"):
            raise OnboardingError("step 'all' takes 'later' (not now) or 'skipped' (don't ask)")
        satisfied = await self.conditions()
        if state == "done" and step in CONDITION_STEPS and not satisfied.get(step):
            raise OnboardingError(
                f"{step} is not set up yet, so it cannot be done; mark it later or skipped, or "
                "wait until the person finished it")
        now = self._now()
        remind = timedelta(days=int(self.service.core.settings.jarvis.onboarding.remindDays))
        with self._lock:
            data = self.read()
            data["startedAt"] = data.get("startedAt") or iso(now)
            names = [n for n in STEPS if data["steps"][n]["state"] == "pending"] \
                if step == "all" else [step]
            for name in names:
                entry: dict[str, Any] = {"state": state, "at": iso(now)}
                if state == "later":
                    entry["remindAfter"] = iso(now + remind)
                data["steps"][name] = entry
            self._finish(data)
            self._write(data)
        view = self.view(data, satisfied)
        await self._announce(view)
        return view

    async def restart(self, review_all: bool = False) -> JarvisOnboardingState:
        """Run setup again: ``skipped`` and ``later`` (and with ``review_all`` ``done``) return."""
        back = ("skipped", "later", "done") if review_all else ("skipped", "later")
        now = iso(self._now())
        with self._lock:
            data = self.read()
            data["startedAt"] = data.get("startedAt") or now
            for name in STEPS:
                if data["steps"][name]["state"] in back:
                    data["steps"][name] = {"state": "pending", "at": now}
            data["finishedAt"] = None
            if review_all:
                data["review"] = True
            else:
                data.pop("review", None)
            self._finish(data)
            self._write(data)
        view = self.view(data)
        await self._announce(view)
        return await self.refresh()

    async def _announce(self, view: JarvisOnboardingState) -> None:
        with contextlib.suppress(Exception):
            await self.service.core.hub.notify(
                "jarvis.onboarding.changed", {"onboarding": view.model_dump(mode="json")})

    # -- waking Jarvis ---------------------------------------------------------------
    async def on_enable(self) -> bool:
        """Jarvis was just turned on: wake it once for setup when that is due (§2.3).

        Every way of turning Jarvis on comes here (``jarvis.enable``, a
        ``settings.set`` of ``jarvis.enabled``, an outside settings edit).  The
        wake counts only once it reached Jarvis (a new turn, or a notice to a
        running one): ``wokeAt`` is recorded after that, so a wake that found
        no session is tried again the next time Jarvis comes on.
        """
        existed = self.exists()
        data = self.read()
        if existed:
            if data.get("finishedAt"):
                return False
            if data.get("wokeAt"):
                touched = [parse_iso(data.get("startedAt")), parse_iso(data.get("wokeAt"))]
                touched += [parse_iso(s.get("at")) for s in data["steps"].values()]
                latest = max((t for t in touched if t is not None), default=None)
                if latest is not None and self._now() - latest < STALE_AFTER:
                    return False
        satisfied = await self.conditions()
        pending = [n for n in STEPS if data["steps"][n]["state"] == "pending"
                   and not (satisfied.get(n) and not data.get("review"))]
        if not pending:
            await self._start()
            await self.refresh()
            return False
        delivered = await self.service.deliver_wake(
            wake_text(pending, first=not existed))
        if delivered is None:
            return False
        await self._start(woke=True)
        await self.refresh()
        return True

    async def _start(self, *, woke: bool = False) -> None:
        """Record that setup started (and, with ``woke``, that Jarvis was told)."""
        now = iso(self._now())
        with self._lock:
            data = self.read()
            data["startedAt"] = data.get("startedAt") or now
            if woke:
                data["wokeAt"] = now
            self._write(data)

    async def wake_for_restart(self) -> bool | None:
        """The person ran setup again from a surface: Jarvis continues it."""
        view = self.view()
        if view.next is None or not self.service.running:
            return None
        pending = [n for n, s in view.steps.items() if s.state == "pending"]
        return await self.service.deliver_wake(wake_text(pending, restart=True))


def wake_text(pending: list[str], *, first: bool = False, restart: bool = False) -> str:
    """The fixed onboarding wake (§2.3): what is pending and how to start."""
    if restart:
        why = "The person asked to run setup again."
    elif first:
        why = "Jarvis mode was just turned on for the first time."
    else:
        why = "Jarvis mode was turned on again and setup is unfinished."
    return (
        f"{WAKE_MARK} {why} Pending setup steps: {', '.join(pending)}. Greet the person in one "
        f"or two sentences and ask about the first step, {pending[0]}, with ask_user and "
        f"setup_step: \"{pending[0]}\" (the server adds the answers: Yes / Later / Skip, and "
        "'Not now' / 'Don't ask me again' for the whole setup). This is a system wake: only "
        "greet and ask here. Mark steps and make proposals after the person answers; one step "
        "per message. Call onboarding_state for what each step asks."
    )


# -- conditions ------------------------------------------------------------------------


async def _projects_settled(service: Any) -> bool:
    """M90 §5: the person exposed a project themselves (a confirmed project_expose
    card or jarvis.project.expose).  Not a gate on ``done``: the person may also
    say the projects are fine as they are."""
    from snowpea_core.jarvis import exposure

    return any(entry.get("exposed") and entry.get("by") == "person"
               for entry in exposure.store_for(service.core).records().values())


async def _messenger_bound(service: Any) -> bool:
    router = getattr(service.core, "gateway", None)
    bindings = getattr(router, "_bindings", None) or {}
    return any(getattr(b, "state", None) == "active" and getattr(b, "user_id", None)
               for b in bindings.values())


async def _google_signed_in(service: Any) -> bool:
    from snowpea_core.jarvis import connect

    return await connect.signed_in(service.core, "google")


async def _briefing_on(service: Any) -> bool:
    settings = service.core.settings.jarvis
    if bool(getattr(settings.briefing, "enabled", False)):
        return True
    briefings = getattr(settings, "briefings", None)
    projects = getattr(briefings, "projects", None) or []
    return any(bool(getattr(p, "enabled", True)) for p in projects)


async def _browser_available(service: Any) -> bool:
    from snowpea_core.tools.host_tools import HOST_TOOLS

    if not bool(getattr(service.core.settings.jarvis, "exposeBrowser", True)):
        return False
    if HOST_TOOLS.browser_hosts():
        return True
    # M90 §7.2: Jarvis's own headless browser counts once it can be launched.
    from snowpea_core import browser_agents

    try:
        browser_agents.discover(service.core, "jarvis")
    except Exception:  # noqa: BLE001 - not installed, incompatible, a bad path
        return False
    return True


_CHECKS: dict[str, Any] = {
    "projects": _projects_settled,
    "messenger": _messenger_bound,
    "google": _google_signed_in,
    "briefing": _briefing_on,
    "browser": _browser_available,
}


# -- the service's onboarding -------------------------------------------------------------


def onboarding_of(service: Any) -> Onboarding:
    """The service's :class:`Onboarding`, made on first use."""
    found = getattr(service, "onboarding", None)
    if not isinstance(found, Onboarding):
        found = Onboarding(service)
        service.onboarding = found
        try:
            found.arm()
        except Exception:  # noqa: BLE001 - the store works without its guard
            log.warning("could not start the setup record's tamper guard", exc_info=True)
        found.tamper_listeners.append(_tamper_listener(service))
    return found


def _tamper_listener(service: Any) -> Any:
    def on_tamper(path: str, happened: str, note: dict[str, Any] | None = None) -> None:
        count = int((note or {}).get("count") or 1)
        restored = bool((note or {}).get("restored", True))
        again = f" ({count} times since the last notice)" if count > 1 else ""
        back = "the file was put back" if restored else "putting the file back on disk failed"
        summary = (f"Something outside snowpea changed Jarvis's setup record{again}; snowpea "
                   f"did not use the change; {back}.")
        with contextlib.suppress(Exception):
            service.engine.ledger.record_decision(
                kind="escalate", decided_by="auto", summary=summary[:160], decision="deny",
                reason=f"tamper:{happened}", importance="high")

    return on_tamper


def _render_context(core: Any, session: Any) -> str:
    """Runtime-context provider: the onboarding line, for the Jarvis session only."""
    service = getattr(core, "jarvis", None) if core is not None else None
    if service is None or not service.running or session is None:
        return ""
    if getattr(session, "id", None) != service.session_id:
        return ""
    try:
        return onboarding_of(service).context_line()
    except Exception:  # noqa: BLE001 - the line is a hint, never a failure
        log.debug("onboarding context line failed", exc_info=True)
        return ""


def register_context_provider() -> None:
    """Install the provider in the daemon's runtime-context registry (idempotent)."""
    runtime_context.REGISTRY.register(
        runtime_context.ContextProvider(
            CONTEXT_NAME, CONTEXT_ORDER, _render_context, source="jarvis"
        )
    )


# -- the tools ------------------------------------------------------------------------------

#: ``session.<attr>``: ``(turn, {(step, state), …})`` — what the person's answers
#: to Jarvis's setup questions in that turn let it mark, each once.
GRANTS_ATTR = "onboarding_grants"

#: The answers the server puts on a setup question (``ask_user`` with
#: ``setup_step``): key -> (English, Korean) label.  Jarvis writes only the
#: question; the options and what each one lets it mark are the server's.
SETUP_ANSWERS: dict[str, tuple[str, str]] = {
    "yes": ("Yes", "네"),
    "later": ("Later", "나중에"),
    "skip": ("Skip", "건너뛰기"),
    "not_now": ("Not now (all setup)", "지금은 안 함 (설정 전체)"),
    "never": ("Don't ask me again", "다시 묻지 않기"),
}
#: The answers a question about one step offers; a question about the whole setup
#: (``setup_step: "all"``, the greeting) offers yes / not now / don't ask.
STEP_ANSWERS: tuple[str, ...] = ("yes", "later", "skip", "not_now", "never")
ALL_ANSWERS: tuple[str, ...] = ("yes", "not_now", "never")
#: The server-owned confirmation ``onboarding_restart`` asks.
RESTART_ANSWERS: dict[str, tuple[str, str]] = {
    "run": ("Run setup again", "설정 다시 하기"),
    "cancel": ("Cancel", "취소"),
}


def _label(pair: tuple[str, str], locale: str) -> str:
    return pair[1] if locale == "ko" else pair[0]


def _answer_key(labels: dict[str, tuple[str, str]], selected: str) -> str | None:
    for key, pair in labels.items():
        if selected in pair:
            return key
    return None


def grants_for(step: str, key: str) -> set[tuple[str, str]]:
    """What one answer to a setup question about ``step`` lets Jarvis mark."""
    if key == "not_now":
        return {("all", "later")}
    if key == "never":
        return {("all", "skipped")}
    if step == "all":
        return set()  # "yes, let's set up": nothing to mark yet
    return {"yes": {(step, "done")}, "later": {(step, "later")},
            "skip": {(step, "skipped")}}.get(key, set())


def _grants(session: Any) -> set[tuple[str, str]]:
    """The marks the person's answers allow in the turn running now."""
    turn = getattr(session, "current_turn", None)
    held = getattr(session, GRANTS_ATTR, None)
    if not turn or not held or held[0] != turn:
        return set()
    return held[1]  # type: ignore[no-any-return]


def _grant(session: Any, allowed: set[tuple[str, str]]) -> None:
    turn = getattr(session, "current_turn", None)
    if not turn:
        return
    held = _grants(session)
    setattr(session, GRANTS_ATTR, (turn, held | allowed))


def _person_turn(ctx: ToolContext) -> bool:
    """The turn is verifiably the person's own request (``proposal_tools.person_request``)."""
    from snowpea_core.jarvis.proposal_tools import person_request

    return person_request(ctx) is not None


def _may_mark(ctx: ToolContext, step: str, state: str) -> None:
    """The person's own request, or their answer to a setup question about this
    step allowing this state; such an answer allows one mark (it is used up)."""
    if _person_turn(ctx):
        return
    held = _grants(ctx.session)
    if (step, state) not in held:
        raise jt.Refused(_NOT_PERSON)
    held.discard((step, state))


def _person_answer(result: ToolResult) -> str | None:
    """The one option a checked person picked on a private question, or ``None``."""
    rows = (result.meta or {}).get("answers") or []
    if len(rows) != 1:
        return None
    row = rows[0]
    selected = row.get("selected") or []
    if (row.get("timed_out") or row.get("declined") or row.get("answeredBy") == "jarvis"
            # Checked as the person by the queue: a person's own connection, or
            # the messenger's bound person (a browser host or a connector is not).
            or row.get("person") is not True or len(selected) != 1):
        return None
    return str(selected[0])


async def _ask_person(ctx: ToolContext, question: str, header: str,
                      labels: list[str]) -> str | None:
    """Put a server-owned, private, single-choice question; the checked person's pick."""
    from snowpea_core.tools import ask_user as ask_module

    result = await ask_module.ask_user(ctx, {
        "question": question, "header": header,
        "options": [{"label": label} for label in labels],
        "allowOther": False, "multi": False,
    }, private=True)
    return _person_answer(result) if result.ok else None


def _state_text(service: Any, view: JarvisOnboardingState) -> str:
    session = service.session()
    have = set(getattr(session, "session_tools", None) or {})
    lines = []
    for name in STEPS:
        step = view.steps[name]
        guide, tools = STEP_GUIDE[name]
        bits = [f"{name}: {step.state}"]
        if step.auto:
            bits.append("(set up already)")
        if step.state == "later" and step.remindAfter:
            bits.append(f"(remind after {step.remindAfter})")
        if step.satisfied is not None:
            bits.append(f"condition {'holds' if step.satisfied else 'not met'}")
        line = " ".join(bits)
        if step.state == "pending":
            usable = [t for t in tools if t in have]
            line += f"\n  {guide}"
            if usable:
                line += f" Use: {', '.join(usable)}."
            elif tools:
                line += (" (No tool for this yet: tell the person where in the app's settings "
                         "to do it, then mark the step.)")
        lines.append(line)
    head = ("setup finished" if view.finishedAt and not view.due
            else f"next step: {view.next}" if view.next else "nothing pending")
    if view.due:
        head += f"; put off and due again: {', '.join(view.due)}"
    return head + "\n" + "\n".join(lines)


async def onboarding_state(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    del args
    service = jt._service(ctx)
    view = await onboarding_of(service).refresh()
    return jt._result(_state_text(service, view), next=view.next,
                      finished=view.finishedAt is not None)


async def onboarding_mark(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    step = str(args.get("step") or "").strip()
    state = str(args.get("state") or "").strip()
    if state == "pending":
        raise jt.Refused("mark a step done, skipped or later; onboarding_restart reopens steps")
    _may_mark(ctx, step, state)
    try:
        view = await onboarding_of(service).mark(step, state)
    except OnboardingError as exc:
        raise jt.Refused(str(exc)) from exc
    tail = f"next step: {view.next}" if view.next else "setup has nothing pending now"
    return jt._result(f"{step}: {state}. {tail}.", next=view.next)


async def onboarding_restart(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    service = jt._service(ctx)
    if not _person_turn(ctx):
        raise jt.Refused("run setup again only when the person asks for it in their own message")
    from snowpea_core.util import i18n

    locale = "ko" if str(i18n.current_locale() or "").lower().startswith("ko") else "en"
    review = bool(args.get("review_all"))
    if locale == "ko":
        question = ("자비스 설정을 다시 할까요?" + (" 이미 마친 단계도 모두 다시 봅니다." if review
                                              else " 미루거나 건너뛴 단계를 다시 묻습니다."))
    else:
        question = "Run Jarvis setup again?" + (
            " Every step, done ones too, is asked again." if review
            else " Steps you put off or skipped are asked again.")
    picked = await _ask_person(ctx, question, "자비스 설정" if locale == "ko" else "Jarvis setup",
                               [_label(pair, locale) for pair in RESTART_ANSWERS.values()])
    if _answer_key(RESTART_ANSWERS, picked or "") != "run":
        return jt._result("the person did not confirm running setup again; nothing changed")
    view = await onboarding_of(service).restart(review)
    return jt._result(_state_text(service, view), next=view.next)


def _private_ask_user(service: Any) -> Tool | None:
    """Jarvis's ``ask_user`` with ``private`` and ``setup_step``.

    ``setup_step`` makes it a setup question: private, one question, and the
    answers are the server's (:data:`SETUP_ANSWERS`).  The checked person's pick
    allows exactly the marks :func:`grants_for` gives, each once, in this turn.
    """
    from snowpea_core.tools import ask_user as ask_module

    base = service.core.tools.get("ask_user")
    if base is None:
        return None
    schema = json.loads(json.dumps(base.input_schema or {"type": "object", "properties": {}}))
    props = schema.setdefault("properties", {})
    props["private"] = {
        "type": "boolean",
        "description": (
            "Ask only in the person's private chat, never in a group routed to you. Use it for "
            "anything about their accounts or settings."
        ),
    }
    props["setup_step"] = {
        "type": "string",
        "enum": [*STEPS, "all"],
        "description": (
            "A setup question about this step ('all': the whole setup, e.g. your greeting). "
            "Write only 'question'; the server adds the answers (Yes / Later / Skip / Not now / "
            "Don't ask me again) and asks it privately. The person's answer is what lets you "
            "mark that step with onboarding_mark."
        ),
    }

    async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        args = dict(args or {})
        private = bool(args.pop("private", False))
        step = args.pop("setup_step", None)
        if step is None:
            return await ask_module.ask_user(ctx, args, private=private)
        if step not in (*STEPS, "all"):
            return ToolResult(ok=False, error=f"setup_step is one of {', '.join(STEPS)} or all")
        question = str(args.get("question") or "").strip()
        if not question or args.get("questions"):
            return ToolResult(ok=False, error=(
                "a setup question is one 'question' (no 'questions' list); the server adds "
                "the answers"))
        from snowpea_core.util import i18n

        locale = "ko" if str(i18n.current_locale() or "").lower().startswith("ko") else "en"
        keys = ALL_ANSWERS if step == "all" else STEP_ANSWERS
        header = str(args.get("header") or "").strip()[:40] or (
            "자비스 설정" if locale == "ko" else "Jarvis setup")
        result = await ask_module.ask_user(ctx, {
            "question": question[:500], "header": header,
            "options": [{"label": _label(SETUP_ANSWERS[k], locale)} for k in keys],
            "allowOther": False, "multi": False,
        }, private=True)
        picked = _person_answer(result) if result.ok else None
        key = _answer_key({k: SETUP_ANSWERS[k] for k in keys}, picked or "")
        if key is not None:
            _grant(ctx.session, grants_for(str(step), key))
        return result

    return dataclasses.replace(base, input_schema=schema, run=run)


def factory(service: JarvisService) -> list[Tool]:
    tools = [
        jt._tool(
            "onboarding_state",
            "The setup steps (projects, messenger, google, briefing, browser, notify): each "
            "one's state, whether it is set up already, and what to ask for the next one.",
            {},
            [],
            onboarding_state,
        ),
        jt._tool(
            "onboarding_mark",
            "Record the person's answer to a setup step: done (google, messenger, briefing and "
            "browser only once they are really set up), skipped (do not raise it again) or later "
            "(it may come back in a few days). step 'all' with later ('not now') or skipped "
            "('don't ask me') covers every pending step. Only after the person answered: in "
            "their own turn, or as their answer to your ask_user with setup_step for this step "
            "in this turn chose.",
            {
                "step": {"type": "string", "enum": [*STEPS, "all"]},
                "state": {"type": "string", "enum": ["done", "skipped", "later"]},
            },
            ["step", "state"],
            onboarding_mark,
            tag="write",
        ),
        jt._tool(
            "onboarding_restart",
            "Run setup again when the person asks for it: skipped and later steps return "
            "(review_all: done ones too). Only in the person's own turn; the server then asks "
            "them to confirm with one press.",
            {"review_all": {"type": "boolean"}},
            [],
            onboarding_restart,
            tag="write",
        ),
    ]
    ask = _private_ask_user(service)
    if ask is not None:
        tools.append(ask)
    return tools


__all__ = [
    "CONDITION_STEPS",
    "FILE_NAME",
    "STALE_AFTER",
    "STEPS",
    "STEP_GUIDE",
    "WAKE_MARK",
    "Onboarding",
    "OnboardingError",
    "factory",
    "SETUP_ANSWERS",
    "grants_for",
    "onboarding_of",
    "register_context_provider",
    "wake_text",
]
