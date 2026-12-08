"""Session bookkeeping and the ``session.event`` broadcast hub (contract §4)."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import uuid
from pathlib import Path
from typing import Any, cast

from snowpea_core.agent.team_config import active_team
from snowpea_core.config.model_routing import (
    ModelRoute,
    model_config_for,
    resolve_reference,
    route_for,
)
from snowpea_core.config.paths import utc_now
from snowpea_core.config.project import ProjectSettings
from snowpea_core.config.settings import Settings
from snowpea_core.providers import effort as effort_scale
from snowpea_core.server.protocol import Mode, SessionEvent, SessionKind, SessionSummary
from snowpea_core.session import events as event_builders
from snowpea_core.session import mode_guard
from snowpea_core.session.history import History, message_from_json
from snowpea_core.session.mode_guard import ModeCaller
from snowpea_core.session.session import Session
from snowpea_core.session.store import Store, StoreClosed

log = logging.getLogger("snowpea.session")

DEFAULT_MODE: Mode = "accept"




def _reserved_agent(kind: str, agent: str) -> bool:
    """A daemon feature's own named agent (Jarvis): no agent definition file shapes it."""
    from snowpea_core.agent.named import RESERVED_NAMES

    return kind == "agent" and agent in RESERVED_NAMES


class ModePinned(ValueError):
    """A session whose mode cannot be switched (the Jarvis session, M19)."""

class SessionManager:
    """Creates, tracks and closes sessions; resolves per-project defaults."""

    def __init__(
        self,
        store: Store | None = None,
        settings: Settings | None = None,
        hub: EventHub | None = None,
    ) -> None:
        self._sessions: dict[str, Session] = {}
        #: Restores in flight, so two clients resuming the same thread at once
        #: share one Session object (see :meth:`restore`).
        self._restoring: dict[str, asyncio.Future[Session | None]] = {}
        self.store = store
        self.settings = settings or Settings()
        self.hub = hub
        #: Coroutines run with the session id when a session closes, so a tool
        #: that holds per-session state (a browser context, say) can release it.
        self.on_close: list[Any] = []
        #: ``(agent_name, workdir) -> the definition's ``model:`` field``.
        #: Injected by ``wire_core`` because resolving a definition needs the
        #: plugin loader, which lives on ``Core``.  Three of the five session
        #: creators used to forget to pass ``definition_model`` by hand; making
        #: it derived here is what stops that from happening again
        #: (CORE-model-assignment B-P2-1).
        self.definition_model_for: Any = None
        #: The session the owner most recently worked in from a human surface
        #: (``session.prompt`` / ``session.steer`` / ``session.setActive``),
        #: and when.  A messenger shares that session's questions and
        #: approvals with the owner's chat (``gateway.<platform>.shareActive``).
        self.active_id: str | None = None
        self.active_at: str | None = None
        #: ``session id -> extra sessions.changed fields`` (``role``,
        #: ``jarvis``; 1.53.0), installed by the Jarvis service.
        self.summary_extras: Any = None
        #: ``callback(session)`` for every new session, before it is announced
        #: (1.56.0): the Jarvis service stores its per-session switch.
        self.on_created: Any = None
        #: More ``callback(session)`` hooks, run after :attr:`on_created` (M90
        #: WP26: ``browser_login`` for a project a vault credential allows).
        self.created_hooks: list[Any] = []

    def mark_active(self, session: Session) -> bool:
        """Make ``session`` the active one; False for a subagent or job run.

        Only a thread a person is in counts: a subagent belongs to its parent's
        turn and a scheduled run to its job, so neither may take the place of
        the conversation the owner is looking at.
        """
        if session.kind not in ("chat", "agent") or session.parent_session_id:
            return False
        self.active_id = session.id
        self.active_at = utc_now()
        return True

    async def announce_sessions_changed(
        self,
        reason: str,
        session_id: str,
        *,
        status: str | None = None,
        closed: Session | None = None,
    ) -> None:
        """Tell every authenticated client the session list just moved.

        The IDE listens for ``sessions.changed`` and re-reads ``session.list``;
        without this, a TUI/CLI session only appeared after the IDE window
        regained focus.
        """
        if self.hub is None:
            return
        try:
            session = self._sessions.get(session_id)
            payload: dict[str, Any] = {"reason": reason, "sessionId": session_id}
            # kind / parentSessionId as session.list reports them, so a client
            # can tell a delegated child or a routine run from a new chat.
            origin = session if session is not None else closed
            if origin is not None:
                payload["kind"] = origin.kind
                payload["parentSessionId"] = origin.parent_session_id
            extras = self.summary_extras
            if extras is not None:
                # SessionSummary.role / .jarvis (1.53.0), from the Jarvis service.
                payload.update(extras(session_id))
            if status is not None:
                payload["status"] = status
            if session is not None and session.title:
                payload["title"] = session.title
            payload["hostToolsFrom"] = (
                getattr(session, "host_tools_from", None) if session is not None else None
            )
            if session is not None:
                from snowpea_core.tools.browser_providers import browser_provider_of

                payload["browserProvider"] = browser_provider_of(session)
                from snowpea_core.tools.browser_providers import (
                    agent_browser_of,
                    jarvis_browser_of,
                )

                payload["agentBrowser"] = agent_browser_of(session)
                payload["jarvisBrowser"] = jarvis_browser_of(session)
            await self.hub.notify("sessions.changed", payload)
        except Exception:  # noqa: BLE001 - a dead socket must not fail create/close
            log.debug("could not broadcast sessions.changed", exc_info=True)

    def bind(self, store: Store, settings: Settings, hub: EventHub) -> None:
        """Late wiring from ``app_server`` once ``Core`` exists."""
        self.store = store
        self.settings = settings
        self.hub = hub

    # -- defaults ------------------------------------------------------
    def default_mode(self, workdir: Path | str) -> Mode:
        """Project ``defaultMode`` if the workdir declares one, else ``accept``.

        Security review 5, H2: a project file may only narrow on its own; a
        wider ``defaultMode`` (``auto``) counts only while the person trusted
        the project for the ``mode`` scope with the file as it is now.
        """
        project = ProjectSettings.load(workdir)
        wanted = project.defaultMode
        if not wanted:
            return DEFAULT_MODE
        if mode_guard.raises(DEFAULT_MODE, wanted):
            from snowpea_core.trust.projects import mode_trusted

            try:
                trusted = mode_trusted(workdir)
            except Exception:  # noqa: BLE001 - trust fails closed
                trusted = False
            if not trusted:
                log.info("project %s asks for defaultMode %s; not trusted for it: %s",
                         workdir, wanted, DEFAULT_MODE)
                return DEFAULT_MODE
        return wanted

    def max_concurrent(self, workdir: Path | str, override: int | None = None) -> int:
        """``agents.max_concurrent``: request > project > global settings."""
        if override is not None:
            return max(1, override)
        project = ProjectSettings.load(workdir)
        if project.agents.max_concurrent is not None:
            return max(1, project.agents.max_concurrent)
        return max(1, self.settings.agents.max_concurrent)

    # -- lifecycle -----------------------------------------------------
    async def create(
        self,
        workdir: Path | str,
        mode: Mode | None = None,
        provider: str | None = None,
        model: str | None = None,
        agent: str | None = None,
        definition_model: str | None = None,
        max_concurrent: int | None = None,
        origin_surface: str | None = None,
        origin_conn: Any = None,
        session_id: str | None = None,
        session_pin: ModelRoute | None = None,
        parent_session_id: str | None = None,
        kind: SessionKind = "chat",
        role_default: ModelRoute | None = None,
        job_id: str | None = None,
        effort: str | None = None,
        deny_exec: bool = False,
        owned_by: str | None = None,
        caller: ModeCaller | None = None,
    ) -> Session:
        """Register a new session and persist its row.

        ``mode`` wider than the workdir's default needs ``caller`` to be a
        person or a named in-process path (``session/mode_guard.py``).

        ``session_id`` re-opens a session under an id that already exists on
        disk, which is how a named agent comes back after a restart with the
        same id its gateway bindings and job history refer to (M7 §6).

        ``kind``, ``parent_session_id`` and ``job_id`` say what opened the
        session so ``session.list`` can tell a human's thread from a scheduled
        run or a spawned child, and link the two (CORE-session-kind).
        """
        resolved_dir = Path(workdir).expanduser()
        if mode:
            # A mode wider than the default is a raise: a person's (mode_guard).
            mode_guard.check(caller, None, self.default_mode(resolved_dir), mode,
                             settings=self.settings)
        elif caller is not None:
            # web.remote.maxMode (security review 7): a remote login starts no
            # session above it, whatever the folder's default.
            mode_guard.check_remote_max(caller.kind, self.default_mode(resolved_dir),
                                        self.settings, "starting a session")
        selected_team = active_team(self.settings, resolved_dir)
        if definition_model is None and agent and not _reserved_agent(kind, agent):
            definition_model = self._definition_model(agent, resolved_dir)
        route = route_for(
            self.settings,
            provider=provider,
            model=model,
            agent=agent,
            definition_model=definition_model,
            workdir=resolved_dir,
            session_pin=session_pin,
            role_default=role_default,
        )
        session = Session(
            id=session_id or f"s-{uuid.uuid4().hex[:12]}",
            workdir=resolved_dir,
            mode=mode or self.default_mode(resolved_dir),
            provider=route.provider,
            model=route.model,
            agent=agent,
            team=selected_team.name if selected_team else None,
            team_agents=selected_team.agents if selected_team else (),
            origin_surface=origin_surface,
            created_at=utc_now(),
            max_concurrent=self.max_concurrent(resolved_dir, max_concurrent),
            origin_conn=origin_conn,
            parent_session_id=parent_session_id,
            kind=kind,
            job_id=job_id,
            effort=effort_scale.normalize(effort),
            deny_exec=deny_exec,
            owned_by=owned_by,
        )
        self._sessions[session.id] = session
        if self.store is not None:
            await self.store.insert_session(
                session.id,
                str(session.workdir),
                session.mode,
                session.provider,
                session.model,
                session.origin_surface,
                session.created_at,
                parent_session_id=session.parent_session_id,
                kind=session.kind,
                job_id=session.job_id,
            )
            if session.effort:
                await self.store.update_effort(session.id, session.effort)
            if not session.parent_session_id:
                # A conversation's folder gets its workspace row (once again after
                # a workspace.remove); listing never adds rows (1.50.0).
                from snowpea_core.session import workspaces

                try:
                    await workspaces.add(self.store, str(session.workdir))
                except Exception:  # noqa: BLE001 - the sidebar row is not worth a failed create
                    log.debug("could not add the workspace of %s", session.id, exc_info=True)
        log.info("session %s created (%s, mode=%s)", session.id, session.workdir, session.mode)
        created = self.on_created
        if created is not None:
            try:
                created(session)
            except Exception:  # noqa: BLE001 - a hook never fails a create
                log.warning("on_created hook failed for %s", session.id, exc_info=True)
        for hook in list(self.created_hooks):
            try:
                hook(session)
            except Exception:  # noqa: BLE001 - a hook never fails a create
                log.warning("created hook failed for %s", session.id, exc_info=True)
        await self.announce_sessions_changed("created", session.id)
        return session

    def _definition_model(self, agent: str, workdir: Path) -> str | None:
        """The agent definition's ``model:`` field, or ``None`` if unknown."""
        lookup = self.definition_model_for
        if lookup is None:
            return None
        try:
            return lookup(agent, workdir)
        except Exception:  # noqa: BLE001 - routing must not fail on a bad file
            log.debug("could not read the definition model for %s", agent, exc_info=True)
            return None

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def all(self) -> list[Session]:
        """Every open session object (``list`` returns summaries)."""
        return [s for s in self._sessions.values() if s.closed_at is None]

    async def restore(self, session_id: str, *, origin_conn: Any = None) -> Session | None:
        """Rehydrate a persisted conversation after a daemon restart.

        Concurrent calls for one id share a single restore. After a restart
        the IDE resumed a thread twice at once; both calls passed the "already
        live?" check before either finished reading the store, two Session
        objects existed for one thread, and two turns ran in it side by side —
        one of them sent the other's unanswered tool call and the provider
        refused the request ("Missing tool response for tool_call_id").
        """
        live = self.get(session_id)
        if live is not None:
            return live
        pending = self._restoring.get(session_id)
        if pending is not None:
            return await asyncio.shield(pending)
        future: asyncio.Future[Session | None] = asyncio.get_running_loop().create_future()
        self._restoring[session_id] = future
        try:
            session = await self._restore(session_id, origin_conn=origin_conn)
        except BaseException:
            future.set_result(None)
            raise
        finally:
            self._restoring.pop(session_id, None)
        if not future.done():
            future.set_result(session)
        return session

    async def _restore(self, session_id: str, *, origin_conn: Any = None) -> Session | None:
        if self.store is None:
            return None
        row = await self.store.session(session_id)
        if row is None:
            return None
        # A thread whose daemon was killed mid-turn has a ``turn.started`` with
        # no ``turn.done``, so every replay of it ends on a turn that never
        # finishes.  The startup scan fixes the rows that existed then; this
        # covers one restored afterwards (CORE-dangling-turns).
        try:
            await self.store.repair_dangling_turns(session_id)
        except StoreClosed:  # pragma: no cover - shutdown race
            log.debug("skipping the turn repair for %s: session store is closed", session_id)
        workdir = Path(str(row["workdir"])).expanduser()
        selected_team = active_team(self.settings, workdir)
        stored_messages = await self.store.messages(session_id)
        history = History(
            messages=[
                message_from_json(str(item["role"]), item["content"])
                for item in stored_messages
            ]
        )
        session = Session(
            id=session_id,
            workdir=workdir,
            mode=row["mode"],
            provider=row.get("provider"),
            model=row.get("model"),
            team=selected_team.name if selected_team else None,
            team_agents=selected_team.agents if selected_team else (),
            origin_surface=row.get("origin_surface"),
            created_at=str(row["created_at"]),
            parent_session_id=row.get("parent_session_id"),
            kind=cast(SessionKind, row.get("kind") or "chat"),
            job_id=row.get("job_id"),
            effort=effort_scale.normalize(row.get("effort")),
            delegation=None if row.get("delegation") is None else bool(row.get("delegation")),
            max_concurrent=self.max_concurrent(workdir),
            title=row.get("title"),
            history=history,
            seq=await self.store.max_seq(session_id),
            context_used=history.estimate_tokens(),
            origin_conn=origin_conn,
        )
        _mark_history_persisted(session, stored_messages)
        session.host_tools_from = row.get("host_tools_from")
        session.browser_provider = row.get("browser_provider")
        session.auto_after_plan = session.mode == "plan" and bool(row.get("auto_after_plan"))
        session.forked_from = row.get("forked_from")
        session.forked_at_turn_id = row.get("forked_at_turn_id")
        session.origin_client_id = row.get("origin_client_id")
        session.no_project = bool(row.get("no_project"))
        from snowpea_core.agent.goals import Goal

        # Shown, not armed: a resumed goal waits for a person (M16 P1.6).
        session.goal = Goal.from_json(row.get("goal"))
        session.goal_armed = False
        held = row.get("todos_held_since")
        session.todos_held_since = str(held) if held else None
        for attr in ("memory_override", "site_memory_override"):
            value = row.get(attr)
            setattr(session, attr, None if value is None else bool(value))
        if row.get("agent") and session.agent is None:
            # Re-applied (prompt, tools, rounds) at the next turn (addendum 17).
            session.agent = row.get("agent")
        # Live rows after boot: times come from the event log until something
        # moves them (same grouped queries as session.list closed rows, 1.55.0).
        last_events = await self.store.last_events([session_id])
        if session_id in last_events:
            session.last_activity_at = last_events[session_id][1]
        user_times = await self.store.last_user_times([session_id])
        session.last_user_at = user_times.get(session_id)
        from snowpea_core.session import notices as session_notices

        await session_notices.load_into_session(session, self.store)
        existing = self._sessions.get(session.id)
        if existing is not None:  # created meanwhile by session.create or another path
            return existing
        self._sessions[session.id] = session
        await self.store.reopen_session(session.id)
        log.info("session %s restored (%s, mode=%s)", session.id, session.workdir, session.mode)
        return session

    def list(self) -> list[SessionSummary]:
        return [s.summary() for s in self._sessions.values() if s.closed_at is None]

    def next_seq(self, session: Session) -> int:
        return session.next_seq()

    async def set_mode(
        self,
        session: Session,
        mode: Mode,
        auto_after_plan: bool | None = None,
        *,
        caller: ModeCaller | None = None,
    ) -> Mode:
        """Switch ``session``'s mode; raising it needs a person (``mode_guard``).

        ``caller`` says who asks: a connection (:meth:`ModeCaller.from_conn`),
        a verified person's answer, or a named in-process path.  Without one,
        only keeping or lowering the mode is accepted.
        """
        if getattr(session, "role", None) == "jarvis" and mode != session.mode:
            # Jarvis's own session is pinned (M19): its limits are server-side,
            # but nothing — Jarvis, a prompt, a client — switches its mode.
            raise ModePinned("Jarvis's session keeps its mode; it cannot be switched")
        # Plan with "approve everything, then auto" (autoAfterPlan) runs as auto.
        current = "auto" if session.mode == "plan" and session.auto_after_plan else session.mode
        keeps_flag = auto_after_plan is None and session.mode == "plan" == mode
        wanted = "auto" if mode == "plan" and (
            auto_after_plan or (keeps_flag and session.auto_after_plan)
        ) else mode
        mode_guard.check(caller, session, current, wanted, settings=self.settings)
        return await self._set_mode(session, mode, auto_after_plan)

    async def _set_mode(
        self, session: Session, mode: Mode, auto_after_plan: bool | None = None
    ) -> Mode:
        """Switch ``session`` to ``mode`` and persist it.

        ``auto_after_plan`` (1.32.0) only means something in PLAN mode: ``True``
        sets it, ``False`` clears it, ``None`` keeps it while staying in plan
        and clears it when a fresh planning pass starts.  Every switch to a
        non-plan mode clears it, so Shift+Tab or ``/mode`` never leave a stale
        "approve everything" behind for the next plan.
        """
        leaving_plan = session.mode == "plan" and mode != "plan"
        entering_plan = mode == "plan" and session.mode != "plan"
        if entering_plan:
            # A new planning pass: what an earlier pass wrote or saved is not
            # this pass's plan (CORE-plan-continuity).
            session.plan_saved = False
            session.plan_files.clear()
        was_flagged = session.auto_after_plan
        if mode != "plan":
            session.auto_after_plan = False
        elif auto_after_plan is not None:
            session.auto_after_plan = bool(auto_after_plan)
        elif entering_plan:
            session.auto_after_plan = False
        # Turned on now: the model learns of it with the next tool result
        # (agent.loop._with_plan_auto_note); turned off, there is nothing to say.
        session.plan_auto_note_pending = session.auto_after_plan and (
            session.plan_auto_note_pending or not was_flagged
        )
        session.mode = mode
        if self.store is not None:
            await self.store.update_mode(session.id, mode, session.auto_after_plan)
        if leaving_plan:
            # Every way out of PLAN mode (set_mode, /mode, session.setMode)
            # passes here: a plan written as a file but never plan_save'd still
            # becomes the plan /ralph runs (CORE-plan-continuity).
            from snowpea_core.agent import plan_store

            try:
                plan = plan_store.adopt_written_plan(session)
                if plan is not None and self.hub is not None:
                    await self.hub.emit_event(session.id, plan_store.event_for(plan))
            except Exception:  # noqa: BLE001 - a plan file must never block a mode switch
                log.warning("could not register the plan written in %s", session.id, exc_info=True)
        return mode

    async def set_model(self, session: Session, reference: str | None) -> ModelRoute:
        """Pin ``session`` to a model, or clear the pin, and persist it.

        Returns the route now in effect.  ``None``/``"inherit"`` clears the pin
        and re-runs the configured routing for this session's agent and
        workdir, so clearing goes back to what a fresh session would get
        rather than to nothing (CORE-model-assignment B-P2-3).

        Raises :class:`ValueError` when ``reference`` resolves to nothing — a
        pin the user asked for must not silently become something else.
        """
        text = str(reference or "").strip()
        if not text or text == "inherit":
            route = route_for(
                self.settings,
                agent=session.agent,
                definition_model=(
                    self._definition_model(session.agent, Path(session.workdir))
                    if session.agent and not _reserved_agent(session.kind, session.agent)
                    else None
                ),
                workdir=session.workdir,
            )
        else:
            route = resolve_reference(
                self.settings,
                text,
                config=model_config_for(self.settings, session.workdir),
            )
            if not route.resolved():
                raise ValueError(
                    f"unknown model {text!r}: not a profile id, a 'vendor:model' pair "
                    "or a known vendor"
                )
        session.provider = route.provider
        session.model = route.model
        if self.store is not None:
            await self.store.update_model(session.id, route.provider, route.model)
        return route

    async def set_effort(self, session: Session, effort: str | None) -> str | None:
        """Pin how hard ``session`` may think, or clear the pin.

        Returns the pin now stored (``None`` when it was cleared).  ``None``
        and ``"auto"`` both clear it, so the session goes back to what
        ``agent.effortBy`` / ``agent.effort`` would give a fresh one rather
        than to nothing.  Raises :class:`ValueError` for a tier that does not
        exist: a pin the user asked for must not silently become something
        else (CORE-effort).
        """
        text = str(effort or "").strip().lower()
        if text and text not in (effort_scale.AUTO, *effort_scale.EFFORTS):
            raise ValueError(
                f"unknown effort {text!r}: one of {', '.join(effort_scale.EFFORTS)} or auto"
            )
        session.effort = effort_scale.normalize(text)
        if self.store is not None:
            await self.store.update_effort(session.id, session.effort)
        return session.effort

    async def set_delegation(self, session: Session, value: str | bool | None) -> bool | None:
        """Pin whether ``session`` delegates by default, or clear the pin.

        ``on``/``off`` pin it; ``auto`` (or ``None``) goes back to
        ``agents.delegateByDefault``.  Returns the pin now stored.
        """
        if isinstance(value, bool) or value is None:
            pin = value
        else:
            text = value.strip().lower()
            if text in ("on", "true", "yes", "1"):
                pin = True
            elif text in ("off", "false", "no", "0"):
                pin = False
            elif text in ("auto", ""):
                pin = None
            else:
                raise ValueError(f"unknown delegation {text!r}: one of on, off, auto")
        session.delegation = pin
        if self.store is not None:
            await self.store.update_delegation(session.id, pin)
        return pin

    async def close(self, session_id: str) -> bool:
        """Close a session, cancelling any in-flight turn."""
        session = self._sessions.pop(session_id, None)
        if session is None:
            return False
        session.closed_at = utc_now()
        session.interrupt.set()
        task = session.turn_task
        if task is not None and not task.done():
            task.cancel()
        await self._stop_background(session)
        for hook in list(self.on_close):
            try:
                await hook(session_id)
            except Exception:  # noqa: BLE001 - one bad hook must not block close
                log.debug("session close hook failed for %s", session_id, exc_info=True)
        backend = getattr(session, "backend", None)
        if backend is not None:
            try:
                await backend.close()
            except Exception:  # noqa: BLE001 - a dead container must not block close
                log.debug("backend close failed for session %s", session_id, exc_info=True)
        if self.store is not None:
            try:
                await self.store.close_session(session_id, session.closed_at)
                # Its subagents end with it: one whose own close never reached
                # the store stayed "open" for good (field report 2026-12-08).
                # A live one still running closes itself when its task ends.
                live_children = [
                    s.id for s in self._sessions.values() if s.parent_session_id == session_id
                ]
                await self.store.close_subagent_children(
                    session_id, session.closed_at, keep=live_children
                )
            except StoreClosed:
                log.debug(
                    "skipping close_session write for %s: session store is closed", session_id
                )
        log.info("session %s closed", session_id)
        await self.announce_sessions_changed("closed", session_id, closed=session)
        return True

    async def finish_open_turns(self, reason: str = "interrupted") -> tuple[str, ...]:
        """Close every turn still in flight, before the store is torn down.

        ``Daemon.stop`` cancels the turn tasks, and a turn cancelled during
        shutdown deliberately skips its own final write so it cannot race the
        closing store (CORE-session-race in :func:`agent.loop.run_turn`).  The
        cost was a thread that replays forever as "still thinking": the event
        log kept ``turn.started`` with nothing after it.  Emitting here, while
        the hub and the store are both still up, is what closes it — exactly
        once, because the turn id is claimed off the session first
        (CORE-dangling-turns).

        Returns the turn ids it closed.  (A tuple, not a list: this class has a
        method called ``list``, which shadows the builtin in an annotation.)
        """
        if self.hub is None:
            return ()
        finished: list[str] = []
        for session in list(self._sessions.values()):
            turn_id = session.current_turn
            if not turn_id:
                continue
            session.current_turn = None
            session.finished_turns.add(turn_id)
            # The prompt this turn began with is in the history already; keep
            # it, or a resume would open on a conversation that never asked.
            await persist_history(self.store, session)
            try:
                await self.hub.emit_event(
                    session.id, event_builders.turn_done(turn_id, reason, synthetic=True)
                )
            except StoreClosed:  # pragma: no cover - the store went first
                log.debug("could not close turn %s: session store is closed", turn_id)
                continue
            except Exception:  # noqa: BLE001 - shutdown must finish regardless
                log.debug("could not close turn %s", turn_id, exc_info=True)
                continue
            finished.append(turn_id)
        if finished:
            log.info("closed %d turn(s) still in flight at shutdown", len(finished))
        return tuple(finished)

    async def close_all(self, *, timeout: float = 5.0) -> None:
        """Cancel and close every live session (CORE-session-race).

        ``Daemon.stop`` calls this before closing the session store, memory
        and gateway: a turn task cancelled only *after* those are torn down
        can still land its final ``turn.done`` write on an already-closed
        store. Every ``turn_task`` is cancelled up front, then all of them are
        awaited together under one bounded ``timeout`` so a task stuck outside
        any cancellable await (e.g. mid-``asyncio.to_thread``) cannot block
        shutdown forever. Each session is then closed the normal way (see
        :meth:`close`), which is safe here because the store is still open.
        """
        session_ids = list(self._sessions.keys())
        tasks: list[asyncio.Task[Any]] = []
        for session_id in session_ids:
            session = self._sessions.get(session_id)
            if session is None:
                continue
            session.interrupt.set()
            task = session.turn_task
            if task is not None and not task.done():
                task.cancel()
                tasks.append(task)
        if tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True), timeout=timeout
                )
            except TimeoutError:
                log.warning(
                    "close_all: %d turn task(s) did not finish within %ss", len(tasks), timeout
                )
        for session_id in session_ids:
            await self.close(session_id)
        # Daemon stop: whatever is left (a session closed before, a parked
        # Windows job of a finished command) ends with the daemon.
        from snowpea_core.exec import winproc
        from snowpea_core.tools import process as process_tools

        try:
            await process_tools.stop_owned(None)
            winproc.terminate_all()
        except Exception:  # noqa: BLE001 - shutdown must finish regardless
            log.warning("could not stop background processes at shutdown", exc_info=True)

    async def _stop_background(self, session: Session) -> None:
        """End the background commands ``session`` started (explicit close only).

        A subagent's commands go to its parent while the parent is open — a
        child asked to start a dev server returns, and the server must not die
        with it; they end when the parent closes.
        """
        from snowpea_core.tools import process as process_tools

        parent = getattr(session, "parent_session_id", None)
        if parent and parent in self._sessions:
            process_tools.REGISTRY.reassign(session.id, parent)
            return
        try:
            await process_tools.stop_owned(session.id)
        except Exception:  # noqa: BLE001 - close must finish regardless
            log.warning("could not stop background processes of %s", session.id, exc_info=True)

    def __len__(self) -> int:
        return len(self._sessions)


async def persist_history(store: Any, session: Any) -> bool:
    """Write ``session.history`` to the store as it stands; True when written.

    Called at the end of every turn *and* on every interruption, so the user
    message a turn began with survives even when the turn does not: a resumed
    session used to forget any prompt whose turn was stopped, because the
    snapshot was written only by the loop's own finish, which the synthetic
    close had already claimed (CORE-dangling-turns).
    """
    from snowpea_core.session.history import message_to_json

    if store is None:
        return False
    if getattr(session, "role", None) == "jarvis":
        # M90 review H2: a tainted turn's messages carry their provenance to disk.
        from snowpea_core.jarvis import taint

        taint.seal(session)
    try:
        async with session.history_persist_lock:
            current_len = len(session.history)
            version = getattr(session.history, "version", 0)
            rewrite_version = getattr(session.history, "rewrite_version", 0)
            if (
                session.history_persisted_len == current_len
                and session.history_persisted_version == version
                and session.history_persisted_rewrite_version == rewrite_version
            ):
                return False

            persisted_len = session.history_persisted_len
            if (
                session.history_persisted_rewrite_version == rewrite_version
                and 0 <= persisted_len <= current_len
            ):
                new_messages = [
                    {"role": message.role, "content": message_to_json(message)}
                    for message in session.history.messages[persisted_len:]
                ]
                if new_messages:
                    append_many = getattr(store, "append_messages", None)
                    if append_many is not None:
                        await append_many(session.id, persisted_len, new_messages)
                    else:  # pragma: no cover - compatibility with external test doubles
                        for offset, item in enumerate(new_messages):
                            await store.append_message(
                                session.id,
                                persisted_len + offset,
                                item["role"],
                                item["content"],
                            )
                else:
                    messages = [
                        {"role": message.role, "content": message_to_json(message)}
                        for message in session.history.snapshot()
                    ]
                    await store.replace_messages(session.id, messages)
            else:
                messages = [
                    {"role": message.role, "content": message_to_json(message)}
                    for message in session.history.snapshot()
                ]
                await store.replace_messages(session.id, messages)
            _mark_history_persisted(
                session,
                current_len,
                version=version,
                rewrite_version=rewrite_version,
            )
    except Exception:  # noqa: BLE001 - persistence must not fail a turn
        log.debug("could not persist history for %s", session.id, exc_info=True)
        return False
    return True


def _mark_history_persisted(
    session: Any,
    messages: list[dict[str, Any]] | int,
    *,
    version: int | None = None,
    rewrite_version: int | None = None,
) -> None:
    session.history_persisted_len = messages if isinstance(messages, int) else len(messages)
    session.history_persisted_version = (
        getattr(session.history, "version", 0) if version is None else version
    )
    session.history_persisted_rewrite_version = (
        getattr(session.history, "rewrite_version", 0)
        if rewrite_version is None
        else rewrite_version
    )


#: Events the connection that serves a session's host tools receives even when
#: it never subscribed to the session (1.37.1, capability ``hostToolsSessionEvents``):
#: a browser that lends its tools to a session another client owns still learns
#: when that session's turns start and end.  Read-only: nothing here attaches,
#: moves the session's origin, or lets that connection steer it.
HOST_LIFECYCLE_KINDS = frozenset({"turn.started", "turn.done", "error"})


def _human_origin(payload: dict[str, Any]) -> bool:
    """A ``message.user`` a person typed: origin kind ``human``, or none (before 1.53.0)."""
    origin = payload.get("origin")
    return not isinstance(origin, dict) or origin.get("kind", "human") == "human"


def _host_tools_connection(session: Any) -> Any:
    """The live connection serving ``session``'s host tools, if any."""
    from snowpea_core.tools.host_tools import HOST_TOOLS

    surface = HOST_TOOLS.owner_of(session)
    host = HOST_TOOLS._hosts.get(surface) if surface else None
    conn = getattr(host, "conn", None)
    if conn is None or getattr(conn, "closed", False):
        return None
    return conn


#: Daemon-wide events only people's connections receive (security review L6).
PERSON_ONLY_EVENTS: frozenset[str] = frozenset(
    {"external.state", "external.clis.changed", "project.trust.changed",
     # M90 §16: an install job's phases and errors are the person's.
     "browser.module.progress",
     # M90 §7.8 (WP28): the agents browser processes going up and down.
     "browser.agents.state",
     # M90 §9 (WP8): human steps of core-launched browsers.
     "browser.login.pending", "browser.login.resolved"})
#: Events about one pending approval or question: a browser or the connector
#: gets them only for requests it may see, and a browser never sees Jarvis's
#: routing (security review 3, ``settings_gate.request_event_for``).
REQUEST_EVENTS: frozenset[str] = frozenset({
    "approval.pending", "question.pending", "approval.resolved", "question.resolved",
    "approval.route.changed", "question.route.changed",
})


def person_only_event(method: str) -> bool:
    """``jarvis.*``, ``terminal.*`` (1.73.0), ``machine.*``, ``external.state``,
    ``external.clis.changed``."""
    return (method in PERSON_ONLY_EVENTS or method.startswith("jarvis.")
            or method.startswith("terminal.") or method.startswith("machine."))


class EventHub:
    """Assigns sequence numbers, persists events and fans them out."""

    def __init__(self, store: Store | None = None, sessions: SessionManager | None = None) -> None:
        self._subscribers: list[tuple[Any, str | None]] = []
        #: Authenticated connections that receive plain notifications even
        #: before they open a session — that is what "broadcast to every
        #: authenticated client" means for the shared approval queue (M5 §4).
        self._clients: list[Any] = []
        #: In-process listeners told about every question and approval, the
        #: interactive ones included (see :meth:`tell_observers`).
        self._observers: list[Any] = []
        self.store = store
        self.sessions = sessions

    def bind(self, store: Store, sessions: SessionManager) -> None:
        self.store = store
        self.sessions = sessions

    # -- subscriptions -------------------------------------------------
    def subscribe(self, conn: Any, session_id: str | None = None) -> None:
        """Subscribe ``conn``; ``session_id=None`` means every session."""
        if (conn, session_id) in self._subscribers:
            return
        self._subscribers.append((conn, session_id))

    def unsubscribe(self, conn: Any) -> None:
        self._subscribers = [entry for entry in self._subscribers if entry[0] is not conn]
        self._clients = [client for client in self._clients if client is not conn]

    def register_client(self, conn: Any) -> None:
        """Add an authenticated connection to the notification broadcast set."""
        if not any(client is conn for client in self._clients):
            self._clients.append(conn)

    def clients(self) -> list[Any]:
        return list(self._clients)

    def add_observer(self, observer: Any) -> None:
        """Register an in-process listener with an ``observe(method, params)``."""
        if not any(other is observer for other in self._observers):
            self._observers.append(observer)

    def remove_observer(self, observer: Any) -> None:
        self._observers = [other for other in self._observers if other is not observer]

    async def tell_observers(self, method: str, params: dict[str, Any]) -> None:
        """Hand ``params`` to the in-process observers only; nothing goes on the wire.

        The approval and question queues call this for every request they
        raise and settle, including an interactive approval that is asked of
        its origin alone and never broadcast.  The gateway uses it to share
        the active session's asks with the owner's chat.
        """
        for observer in list(self._observers):
            try:
                await observer.observe(method, params)
            except Exception:  # noqa: BLE001 - a listener must never fail the ask
                log.warning("observer failed on %s", method, exc_info=True)

    def subscribers_for(self, session_id: str) -> list[Any]:
        seen: list[Any] = []
        for conn, filter_id in self._subscribers:
            if filter_id is not None and filter_id != session_id:
                continue
            if getattr(conn, "closed", False):
                continue
            if conn not in seen:
                seen.append(conn)
        return seen

    # -- emit ----------------------------------------------------------
    async def emit(self, session_id: str, kind: str, payload: dict[str, Any]) -> SessionEvent:
        """Number, persist and broadcast one ``session.event``."""
        session = self.sessions.get(session_id) if self.sessions else None
        if session is None:
            return await self._emit(session_id, None, kind, payload)
        async with session.emit_lock:
            return await self._emit(session_id, session, kind, payload)

    async def _emit(
        self, session_id: str, session: Any, kind: str, payload: dict[str, Any]
    ) -> SessionEvent:
        seq = session.next_seq() if session is not None else 0
        body = event_builders.validate(kind, payload)
        ts = utc_now()
        if session is not None and getattr(session, "turn_started_at", None) is not None:
            # session.list lastActivityAt mid-turn: the latest event, in memory only
            # (the persisted value moves at turn end).
            session.last_activity_at = ts
        if session is not None and kind == "message.user" and _human_origin(body):
            session.last_user_at = ts  # session.list lastUserAt (1.50.0; human only, 1.53.0)
        turn_id = getattr(session, "current_turn", None) if session is not None else None
        step = int(getattr(session, "current_step", 0) or 0) if turn_id else None
        if self.store is not None:
            try:
                await self.store.append_event(session_id, seq, kind, body, ts, turn_id, step)
            except (StoreClosed, sqlite3.Error) as exc:
                if isinstance(exc, StoreClosed):
                    # The daemon closed the session store out from under a turn
                    # still winding down at shutdown (CORE-session-race); the
                    # event is dropped rather than raised into the turn task.
                    log.debug("dropping %s event for %s: session store is closed", kind, session_id)
                else:
                    # The store already retried and logged; a disk that will not
                    # take the row must not swallow the answer the model just
                    # produced, so the event is still broadcast below.
                    log.error(
                        "dropping %s event for %s: session store write failed",
                        kind,
                        session_id,
                        exc_info=True,
                    )
        event = SessionEvent(
            sessionId=session_id, seq=seq, kind=kind, payload=body, ts=ts, turnId=turn_id, step=step
        )
        params = event.model_dump(mode="json")
        # Outside a turn the envelope is what it was before 1.44 (M17 2a).
        for key in ("turnId", "step"):
            if params.get(key) is None:
                params.pop(key, None)
        owner = self.sessions.get(session_id) if self.sessions is not None else None
        params["hostToolsFrom"] = getattr(owner, "host_tools_from", None)
        targets = self.subscribers_for(session_id)
        if getattr(owner, "origin_surface", None) == "jarvis-task":
            # A jarvis-task worker reads mail: its events reach people only (M6).
            from snowpea_core.server.person_gate import is_person

            targets = [
                conn for conn in targets if is_person(conn) or not hasattr(conn, "client_kind")
            ]
        if kind in HOST_LIFECYCLE_KINDS and owner is not None:
            host_conn = _host_tools_connection(owner)
            if host_conn is not None and not any(host_conn is conn for conn in targets):
                targets.append(host_conn)
        for conn in targets:
            try:
                await conn.notify("session.event", params)
            except Exception:  # noqa: BLE001 - a dead socket must not stop the turn
                log.debug("dropping session.event for a closed connection", exc_info=True)
        return event

    async def emit_event(self, session_id: str, event: event_builders.Event) -> SessionEvent:
        """Emit a ``(kind, payload)`` pair built by :mod:`session.events`."""
        kind, payload = event
        return await self.emit(session_id, kind, payload)

    async def notify(self, method: str, params: dict[str, Any], *, exclude: Any = None) -> None:
        """Send a plain notification to every subscribed connection.

        Jarvis's and the external CLIs' daemon-wide events (:func:`person_only_event`)
        go to people's connections only: a browser host or the connector gets
        what concerns its own sessions from the code that owns them (security
        review L6).
        """
        seen: list[Any] = []
        targets = [conn for conn, _ in self._subscribers] + self._clients
        people_only = person_only_event(method)
        if people_only:
            from snowpea_core.server.person_gate import is_person
        request_event = method in REQUEST_EVENTS
        public = params
        if request_event and "_request" in params:
            public = {k: v for k, v in params.items() if k != "_request"}
        if method == "sessions.changed" and "kind" not in params and self.sessions is not None:
            # The approval / question queues announce without the session in
            # hand: add kind / parentSessionId here, as announce_sessions_changed does.
            live = self.sessions.get(str(params.get("sessionId")))
            if live is not None:
                public = {**public, "kind": live.kind, "parentSessionId": live.parent_session_id}
        for conn in targets:
            if conn is exclude or any(other is conn for other in seen):
                continue
            if getattr(conn, "closed", False):
                continue
            if people_only and hasattr(conn, "client_kind") and not is_person(conn):
                # A client connection that is not a person (in-process listeners,
                # which have no client kind, still hear everything).
                continue
            out_method, out_params = method, public
            if request_event and hasattr(conn, "client_kind"):
                from snowpea_core.server.settings_gate import request_event_for

                translated = request_event_for(conn, method, params, self.sessions)
                if translated is None:
                    continue
                out_method, out_params = translated
            if method == "sessions.changed" and out_params.get("hostToolsFrom"):
                # m27 fix, M-2: another client's clientId is not handed out.
                from snowpea_core.session.session import shown_host

                shown = shown_host(out_params["hostToolsFrom"], conn)
                if shown != out_params["hostToolsFrom"]:
                    out_params = {**out_params, "hostToolsFrom": shown}
            seen.append(conn)
            try:
                await conn.notify(out_method, out_params)
            except Exception:  # noqa: BLE001
                log.debug("dropping %s for a closed connection", method, exc_info=True)


__all__ = ["DEFAULT_MODE", "EventHub", "SessionManager", "utc_now"]
