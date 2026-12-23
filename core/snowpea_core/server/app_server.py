"""Daemon assembly: core singletons, handler registration, process lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiohttp import web
from pydantic import Field

from snowpea_core import __version__
from snowpea_core import update as update_mod
from snowpea_core.agent.named import NamedAgentRegistry
from snowpea_core.commands.registry import CommandRegistry
from snowpea_core.config import hot_reload
from snowpea_core.config.patch import reject_masked_secrets
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.gateway.router import GatewayRouter
from snowpea_core.machine import machine_info
from snowpea_core.permissions.allowlist import SHELL_TARGET, Allowlist
from snowpea_core.permissions.allowlist import Scope as AllowlistStore
from snowpea_core.permissions.approval_queue import ApprovalQueue
from snowpea_core.permissions.policy import PermissionPolicy
from snowpea_core.providers import auth_web
from snowpea_core.providers.base import ProviderError
from snowpea_core.providers.registry import ProviderRegistry
from snowpea_core.scheduler import start_scheduler, stop_scheduler
from snowpea_core.server import errors
from snowpea_core.server.advert import write_advert
from snowpea_core.server.agent_handlers import register_agent_handlers
from snowpea_core.server.audio_handlers import register_audio_handlers
from snowpea_core.server.auth import ensure_token, write_token
from snowpea_core.server.checkpoint_handlers import register_checkpoint_handlers
from snowpea_core.server.errors import RpcError
from snowpea_core.server.gateway_handlers import register_gateway_handlers
from snowpea_core.server.home_lock import (
    HOME_LOCKED_EXIT,
    HomeLocked,
    acquire_home_lock,
    lock_lost,
    release_home_lock,
)
from snowpea_core.server.job_handlers import register_job_handlers
from snowpea_core.server.keep_awake import KeepAwake
from snowpea_core.server.keep_awake import running_turns as keep_awake_running_turns
from snowpea_core.server.lifecycle import Lifecycle
from snowpea_core.server.lsp_handlers import register_lsp_handlers
from snowpea_core.server.mcp_handlers import register_mcp_handlers
from snowpea_core.server.protocol import (
    METHODS as PROTOCOL_METHODS,
)
from snowpea_core.server.protocol import (
    PROTOCOL_VERSION,
    SERVER_VERSION,
    AllowlistAddParams,
    AllowlistAddResult,
    AllowlistListParams,
    AllowlistListResult,
    AllowlistPattern,
    AllowlistRemoveParams,
    ApprovalRequest,
    ConnectedClient,
    Empty,
    HealthResult,
    InfoResult,
    LifecycleStatus,
    Ok,
    Payload,
    ProviderConfigureParams,
    ProviderConfigureResult,
    ProviderLoginWebParams,
    ProviderLoginWebResult,
    ProviderRemoveParams,
    ProviderVerify,
    SecuritySwitchState,
    SettingsAcceptDiskChangeParams,
    SettingsAcceptDiskChangeResult,
    SettingsChangedNotification,
    SettingsReloadResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher
from snowpea_core.server.session_handlers import (
    register_session_handlers,
    wire_core,
)
from snowpea_core.server.settings_handlers import register_settings_handlers
from snowpea_core.server.skill_handlers import register_skill_handlers
from snowpea_core.server.team_handlers import register_team_handlers
from snowpea_core.server.transport_http import (
    CONNECTIONS_KEY,
    SOCKETS_KEY,
    create_app,
)
from snowpea_core.server.transport_ws import hello_handler
from snowpea_core.server.update_handlers import register_update_handlers
from snowpea_core.session.checkpoints import CheckpointStore
from snowpea_core.session.manager import EventHub, SessionManager
from snowpea_core.session.questions import QuestionQueue
from snowpea_core.tools.registry import ToolRegistry

log = logging.getLogger("snowpea.server")

HOST = "127.0.0.1"
#: Addresses that cannot be reached from another machine.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class Core:
    """The daemon's singletons. Later stories replace the stub collaborators."""

    settings: Settings
    paths: Paths
    token: str
    store: Any = None
    checkpoints: Any = None
    #: Chat gateway router (US-016); ``Daemon.start`` builds and wires it.
    gateway: Any = None
    #: Long-term memory services (US-014); ``wire_core`` builds them.
    memory: Any = None
    #: Scheduled jobs (US-015); ``wire_core`` builds it, ``Daemon.start`` ticks it.
    scheduler: Any = None
    #: Plugins, skills, agent definitions and hooks (US-017); ``wire_core``
    #: builds it and ``Daemon.start`` does the first full reload.
    skills: Any = None
    #: extensions (M16 Phase 3, ``extensions.manager.ExtensionManager``).
    extensions: Any = None
    #: Language servers (M13); ``wire_core`` builds the manager, and
    #: ``Daemon.stop`` shuts every server down.
    lsp: Any = None
    #: Named persistent agents (US-021); ``Daemon.start`` builds it and
    #: restores its sessions before the gateway re-attaches its bindings.
    named_agents: Any = None
    #: Jarvis mode (M19, ``jarvis.service.JarvisService``); ``Daemon.start`` builds it.
    jarvis: Any = None
    #: The external web listener (``web_remote.RemoteListener``, 1.54.0); the daemon sets it.
    web_remote: Any = None
    #: The web tunnel (``server/tunnel.TunnelService``, M37); the daemon sets it.
    tunnel: Any = None
    sessions: SessionManager = field(default_factory=SessionManager)
    tools: ToolRegistry = field(default_factory=ToolRegistry)
    commands: CommandRegistry = field(default_factory=CommandRegistry)
    providers: ProviderRegistry = field(default_factory=ProviderRegistry)
    approvals: ApprovalQueue = field(default_factory=ApprovalQueue)
    #: Questions the ``ask_user`` tool is waiting on (see session/questions.py).
    questions: QuestionQueue = field(default_factory=QuestionQueue)
    allowlist: Allowlist = field(default_factory=Allowlist)
    policy: PermissionPolicy = field(default_factory=PermissionPolicy)
    hub: EventHub = field(default_factory=EventHub)
    lifecycle: Lifecycle = field(default_factory=Lifecycle)
    #: Idle-sleep inhibitor held while a turn runs; ``Daemon.start`` builds it.
    keep_awake: Any = None
    pid: int = field(default_factory=os.getpid)
    port: int = 0
    started_at: str = field(default_factory=_utc_now)
    request_shutdown: Any = None
    #: Where this daemon runs (1.40.0): ``system.hello`` and ``session.list`` report it.
    machine: Any = None
    #: Set once ``system.update`` finished successfully; ``system.info``
    #: reports it so a surface can tell the user to restart (CORE-update).
    restart_required: bool = False
    #: The task watching a running upgrade, kept so it is not garbage collected.
    update_task: Any = None
    #: The daily background update check; separate from the upgrade watcher so
    #: one never replaces the other.
    update_check_task: Any = None
    #: 1.75.0: the boot-time check of stored provider keys (never awaited).
    key_check_task: Any = None
    #: state.db growth control (storage.*): the periodic pass, idle unless set.
    storage_task: Any = None
    #: ``(mtime_ns, size)`` of ``settings.json`` as of the last load or save;
    #: :meth:`settings_file_changed` compares against it (CORE-settings-reload).
    settings_stamp: tuple[int, ...] = hot_reload.MISSING
    #: ``{section: value on disk}`` of the security-relevant sections that were
    #: edited in ``settings.json`` while the daemon runs and wait for a local
    #: person (security review 7, P2; :meth:`reload_settings`).
    settings_waiting: dict[str, Any] = field(default_factory=dict)
    #: Set at the start of ``Daemon.stop`` so in-flight background work (e.g.
    #: the memory nudge) can decline to start once shutdown has begun, instead
    #: of racing the services it depends on being closed (CORE-memory-race).
    stopping: bool = False
    #: Set once ``Daemon.start`` has restored the sessions it reopens at boot,
    #: so ``session.list`` can say an empty answer is a real one (1.27.0).
    sessions_loaded: bool = False
    #: Signed read-only site-memory packs from the loaded plugins (C5);
    #: built on first use by :func:`snowpea_core.session.site_packs.packs_for`.
    site_packs: Any = None
    #: External CLI sessions (M19 WP5, ``external.manager.ExternalManager``);
    #: built by ``server.external_handlers.ensure_manager``.
    external: Any = None
    #: This daemon's start migrated ``security.unknownCode`` from ``ask`` to
    #: ``auto`` (once per home, 0.2.90): ``security.get`` says so while it holds.
    unknown_code_migrated: bool = False
    #: Terminal sessions (M37, ``terminal.manager.TerminalManager``); built by
    #: ``server.terminal_handlers.ensure_manager``, restored in ``Daemon.start``.
    terminals: Any = None
    #: Where CLI hooks report (``SNOWPEA_TERMINAL_REPORT``); the report socket sets it.
    terminal_report_address: Any = None
    #: The hook report socket (``terminal.report.ReportServer``), when available.
    terminal_report_server: Any = None

    def __post_init__(self) -> None:
        # Security review 7, H-2: this daemon's home is never a project folder
        # (``config/project.py``): no project file is read from or written to it.
        from snowpea_core.config.project import register_home

        register_home(self.paths.home)
        # 0.2.90: the projects a person registered inside the home.
        from snowpea_core.security.control_plane import load_person_projects

        load_person_projects(self.paths.home)

    # -- settings hot reload (CORE-settings-reload) ---------------------

    def mark_settings_saved(self) -> None:
        """Record the file as it now is, after the daemon itself wrote it.

        Without this an in-daemon write (``settings.set``, ``provider.configure``,
        ``/model``) would look like an outside edit on the next prompt and cost
        a pointless re-read.  The daemon writes what it holds, so nothing edited
        on disk waits any more.
        """
        self.settings_stamp = hot_reload.stamp(self.paths.settings_json)
        self.settings_waiting = {}

    def settings_file_changed(self) -> bool:
        """True when ``settings.json`` differs from what was last loaded or saved."""
        return hot_reload.stamp(self.paths.settings_json) != self.settings_stamp

    async def reload_settings(self, *, force: bool = False) -> tuple[bool, list[str]]:
        """Re-read ``settings.json`` and rebind everything that captured it.

        Returns ``(reloaded, changed_keys)``.  An unchanged file (or one whose
        content is identical to what is already held) reloads nothing and
        notifies nobody, so this is safe to call on every prompt.

        Security review 7, P2: the ``security``, ``jarvis`` and ``web.remote``
        sections are NOT taken from an edit of the file while the daemon runs.
        The daemon keeps what it holds for them, remembers what the file says
        (:attr:`settings_waiting`) and tells the person; a local person applies
        or discards it with ``settings.acceptDiskChange``.
        """
        current = hot_reload.stamp(self.paths.settings_json)
        if not force and current == self.settings_stamp:
            return False, []
        loaded = Settings.load(self.paths)
        fresh, waiting = hot_reload.hold_back(self.settings, loaded)
        if fresh is not loaded:
            # Security review 8, Low: what did not validate is still reported
            # (the held-back sections keep the daemon's last valid values), and
            # its raw value is still what a save writes back.
            fresh.carry_degraded(loaded)
        keys = hot_reload.changed_keys(
            self.settings.model_dump(mode="json"), fresh.model_dump(mode="json")
        )
        self.settings_stamp = current
        told = waiting != self.settings_waiting
        self.settings_waiting = waiting
        if told and waiting:
            log.warning(
                "settings.json changed on disk while the daemon runs: %s not applied; "
                "waiting for a local person (settings.acceptDiskChange)",
                ", ".join(sorted(waiting)))
            from snowpea_core.security.tamper import audit

            audit(self.paths.home, {"kind": "settings-waiting", "path": "settings.json",
                                    "sections": sorted(waiting)})
        if not keys:
            # Security review 9, F3: a file fixed back to what is held (or broken
            # into it) still clears (or records) the degraded state, and the raw
            # value of a section broken on disk is what a later save keeps.
            before = self.settings.degraded_sections()
            self.settings.carry_degraded(fresh)
            # Clients show the degraded state: tell them when only it changed.
            if told or before != self.settings.degraded_sections():
                await self.notify_settings_changed([])
            return False, []
        hot_reload.rebind(self, fresh)
        log.info("settings.json reloaded; changed: %s", ", ".join(keys))
        await self._announce_settings(keys)
        return True, keys

    async def accept_disk_settings(self, accept: bool) -> tuple[list[str], list[str]]:
        """A local person's answer about the sections that wait: ``(applied, discarded)``.

        Accepting installs what the file says for them; discarding writes the
        daemon's own values back to the file.  Either way the file and the
        daemon agree afterwards and nothing waits.
        """
        waiting = dict(self.settings_waiting)
        if not waiting:
            return [], []
        if accept:
            updated = hot_reload.with_sections(self.settings, waiting)
            updated.save(self.paths)
            await self.adopt_settings(updated, sorted({key.split(".")[0] for key in waiting}))
            return sorted(waiting), []
        # Discarding is a person setting those sections to the daemon's values.
        self.settings.carry_degraded(self.settings, waiting).save(self.paths)
        self.mark_settings_saved()
        await self.notify_settings_changed([])
        return [], sorted(waiting)

    async def adopt_settings(self, settings: Settings, keys: list[str]) -> None:
        """Install a document the daemon itself just wrote, and announce it.

        ``settings.set`` and the setup wizard's RPC equivalents persist first
        and then call this, so the in-memory state matches the file without a
        round trip back through disk.
        """
        hot_reload.rebind(self, settings)
        self.mark_settings_saved()
        if keys:
            await self.notify_settings_changed(keys)

    async def _announce_settings(self, keys: list[str]) -> None:
        """Re-sync the gateway and tell every client what changed."""
        if "gateway" in keys and self.gateway is not None:
            try:
                await self.gateway.sync_from_settings(self.settings)
            except Exception as exc:  # noqa: BLE001 - a dead platform is not fatal
                log.warning("could not apply the reloaded messenger settings: %s", exc)
        await self.notify_settings_changed(keys)

    async def notify_settings_changed(self, keys: list[str]) -> None:
        """Broadcast ``settings.changed`` to every authenticated connection."""
        if self.lsp is not None and any(k == "lsp" or k.startswith("lsp.") for k in keys):
            # A server that was missing or broken may start now.
            self.lsp.invalidate()
        if any(k == "skills" or k.startswith("skills.") for k in keys):
            # settings.skills.disabled (1.34.0) moves the index and the commands.
            apply_enabled = getattr(self.skills, "apply_enabled", None)
            if apply_enabled is not None:
                try:
                    await apply_enabled()
                except Exception:  # noqa: BLE001 - a broken loader must not stop the event
                    log.warning("could not apply the skills settings", exc_info=True)
        if self.jarvis is not None and any(k == "jarvis" or k.startswith("jarvis.") for k in keys):
            # jarvis.enabled / model / folder edited outside jarvis.enable (M19).
            try:
                await self.jarvis.apply_settings()
            except Exception:  # noqa: BLE001 - Jarvis must not stop the event
                log.warning("could not apply the Jarvis settings", exc_info=True)
        if "extensions" in keys and self.extensions is not None:
            # settings.extensions.<name>.{enabled,config} edited: follow it.
            try:
                await self.extensions.apply_settings()
            except Exception:  # noqa: BLE001 - a broken extension must not stop the event
                log.warning("could not apply the extension settings", exc_info=True)
        hub = getattr(self, "hub", None)
        if hub is None:  # pragma: no cover - a core without a hub is a test double
            return
        switch: SecuritySwitchState | None = None
        if any(k == "security" or k.startswith("security.") for k in keys):
            # 1.58.0: every surface shows the master switch and who turned it off.
            from snowpea_core.security import enforce

            switch = SecuritySwitchState.model_validate(
                enforce.switch_state(self.settings, getattr(self.paths, "home", None)))
        params = SettingsChangedNotification(scope="global", keys=list(keys),
                                             waitingKeys=sorted(self.settings_waiting),
                                             security=switch)
        try:
            payload = params.model_dump(mode="json")
            if payload.get("security") is None:
                payload.pop("security", None)  # only sent with a security change
            await hub.notify("settings.changed", payload)
        except Exception:  # noqa: BLE001 - a dead socket must not break the reload
            log.debug("could not broadcast settings.changed", exc_info=True)


class EchoRequestParams(Payload):
    """Test-only params for ``system.echoRequest`` (``SNOWPEA_TEST=1``)."""

    sessionId: str = "test-session"
    tool: str = "shell"
    args: dict[str, Any] = Field(default_factory=dict)
    risk: str = "low"
    timeoutSec: int = 10
    scopeHint: str = "once"


# ---------------------------------------------------------------------------
# handlers
# ---------------------------------------------------------------------------


async def info_handler(conn: RpcConnection, _params: Empty, core: Core) -> InfoResult:
    """``system.info``."""
    status = core.lifecycle.status()
    clients = [
        ConnectedClient(
            clientKind=getattr(client, "client_kind", None),
            clientId=getattr(client, "client_id", None) if client is conn else None,
            clientVersion=getattr(client, "client_version", None),
            you=client is conn,
        )
        for client in core.hub.clients()
        if not getattr(client, "closed", False)
    ]
    return InfoResult(
        version=SERVER_VERSION,
        protocolVersion=PROTOCOL_VERSION,
        pid=core.pid,
        port=core.port,
        startedAt=core.started_at,
        home=str(core.paths.home),
        counters=dict(status["counters"]),
        lifecycle=LifecycleStatus(
            willExit=bool(status["willExit"]),
            reason=str(status["reason"]),
            secondsUntilExit=status["secondsUntilExit"],
            reasons=list(status.get("reasons") or []),
            summary=status.get("summary"),
        ),
        restartRequired=core.restart_required,
        platform=sys.platform,
        clients=clients,
        settingsDegraded=getattr(core.settings, "degraded_sections", list)(),
        browserModule=_browser_module_info(core),
    )


def _browser_module_info(core: Core) -> Any:
    """``system.info.browserModule`` (M90 §16.4): never fails system.info."""
    from snowpea_core import browser_module
    from snowpea_core.server.protocol import BrowserModuleInfo

    try:
        found = browser_module.status(browser_module.service_of(core).context())
    except Exception:  # noqa: BLE001 - a broken record must not break system.info
        log.debug("browser module status failed", exc_info=True)
        return None
    installed = found.get("installed")
    if not installed:
        return None
    return BrowserModuleInfo(version=installed["version"], compatible=bool(found.get("compatible")))


async def health_handler(_conn: RpcConnection, _params: Empty, _core: Core) -> HealthResult:
    """``system.health``."""
    return HealthResult()


async def reload_settings_handler(
    _conn: RpcConnection, _params: Empty, core: Core
) -> SettingsReloadResult:
    """``system.reloadSettings`` — pick up an outside edit to ``settings.json``.

    ``snowpea setup`` writes the file from its own process, so a daemon that is
    already running would otherwise keep serving the previous provider, model
    and tool configuration until it was restarted (CORE-settings-reload).
    """
    reloaded, keys = await core.reload_settings()
    return SettingsReloadResult(reloaded=reloaded, changedKeys=keys,
                                waitingKeys=sorted(core.settings_waiting))


async def accept_disk_change_handler(
    conn: RpcConnection, params: SettingsAcceptDiskChangeParams, core: Core
) -> SettingsAcceptDiskChangeResult:
    """``settings.acceptDiskChange`` (security review 7, P2) — a LOCAL person applies
    or discards the security, jarvis and web.remote settings that were edited in
    ``settings.json`` on disk while the daemon ran."""
    from snowpea_core.server.person_gate import require_person

    require_person(conn, "apply settings that were edited on disk", local=True)
    # The file may have moved again since the notice: judge what it says now.
    await core.reload_settings()
    from snowpea_core.security import enforce

    was = enforce.enabled(core.settings)
    applied, discarded = await core.accept_disk_settings(bool(params.accept))
    now = enforce.enabled(core.settings)
    if was != now:
        # 1.58.0: a hand edit of security.enabled the person accepted here.
        enforce.note_switch(getattr(core.paths, "home", None), was, now,
                            by="settings.json (accepted by "
                               f"{getattr(conn, 'client_kind', None) or 'person'})",
                            method="settings.acceptDiskChange")
        await core.notify_settings_changed(["security"])
    return SettingsAcceptDiskChangeResult(applied=applied, discarded=discarded)


async def shutdown_handler(_conn: RpcConnection, _params: Empty, core: Core) -> Ok:
    """``system.shutdown`` — answer first, then tear the daemon down."""
    if core.request_shutdown is not None:
        core.request_shutdown("rpc")
    return Ok(ok=True)


def _not_implemented(name: str) -> Any:
    async def handler(_conn: RpcConnection, _params: Any, _core: Core) -> dict[str, Any]:
        raise RpcError(errors.NOT_IMPLEMENTED, f"{name} is not implemented yet")

    return handler


async def echo_request_handler(
    conn: RpcConnection, params: EchoRequestParams, _core: Core
) -> dict[str, Any]:
    """Test-only: make a server->client ``approval.request`` and return the answer."""
    request = ApprovalRequest(
        requestId=f"req-{int(time.time() * 1000)}",
        sessionId=params.sessionId,
        tool=params.tool,
        args=params.args,
        risk=params.risk,
        timeoutSec=params.timeoutSec,
        scopeHint="once",
    )
    return await conn.call(
        "approval.request", request.model_dump(mode="json"), timeout=float(params.timeoutSec)
    )


# ---------------------------------------------------------------------------
# permission.allowlist.* (contract §7)
# ---------------------------------------------------------------------------

#: The wire spells the global store ``always``; ``session`` has no persistent
#: home, so it is stored per project like a normal project entry.
WIRE_SCOPE: dict[str, AllowlistStore] = {
    "project": "project",
    "session": "project",
    "always": "global",
}
#: Inverse of :data:`WIRE_SCOPE` for reporting stored entries back.
STORE_SCOPE: dict[str, str] = {"project": "project", "global": "always"}


def _workdir_for(core: Core, conn: RpcConnection, explicit: str | None = None) -> Path | None:
    """Project directory the caller means.

    ``workdir`` in the params wins (1.7.0): an absolute path to an existing
    folder, used as the project as-is, the way ``file.complete`` takes it.
    Otherwise the session this connection started; failing that, the only
    open session.
    """
    if explicit:
        folder = Path(explicit).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            raise RpcError(errors.INVALID_PARAMS, f"workdir must be an existing folder: {explicit}")
        return folder.resolve()
    sessions = [
        session
        for session in (core.sessions.get(row.sessionId) for row in core.sessions.list())
        if session is not None
    ]
    mine = [session for session in sessions if session.origin_conn is conn]
    if mine:
        return Path(mine[-1].workdir)
    if len(sessions) == 1:
        return Path(sessions[0].workdir)
    return None


async def allowlist_add_handler(
    conn: RpcConnection, params: AllowlistAddParams, core: Core
) -> AllowlistAddResult:
    """``permission.allowlist.add`` — store a pattern, return its id."""
    store = WIRE_SCOPE.get(params.scope, "project")
    workdir = _workdir_for(core, conn, params.workdir)
    if store == "project" and workdir is None:
        raise RpcError(
            errors.INVALID_PARAMS,
            "a project allowlist entry needs an open session to locate the project",
        )
    if store == "project":
        # Security review 7, H-2: the "project" rules of snowpea's own home
        # would be written into the global settings.json.
        from snowpea_core.server.project_gate import require_project

        require_project(core, workdir)
    from snowpea_core.permissions.allowlist import catch_all_problem

    # A rule pre-approves before any routing: one that matches everything (".*")
    # would silence every ask (security review 4, H1).
    problem = catch_all_problem(params.pattern)
    if problem is not None:
        raise RpcError(errors.INVALID_PARAMS, f"bad allowlist pattern: {problem}",
                       {"reason": "catch_all"})
    from snowpea_core.config.project import ProjectSettingsUnsafe

    try:
        pattern_id = core.allowlist.add(params.pattern, store, SHELL_TARGET, workdir=workdir)
    except ProjectSettingsUnsafe as exc:
        from snowpea_core.server.project_gate import unsafe_write

        raise unsafe_write(exc) from exc
    except (ValueError, re.error) as exc:
        raise RpcError(errors.INVALID_PARAMS, f"bad allowlist pattern: {exc}") from exc
    return AllowlistAddResult(patternId=pattern_id)


async def allowlist_list_handler(
    conn: RpcConnection, params: AllowlistListParams, core: Core
) -> AllowlistListResult:
    """``permission.allowlist.list`` — stored patterns, optionally by scope."""
    store = WIRE_SCOPE.get(params.scope, "project") if params.scope else None
    workdir = _workdir_for(core, conn, params.workdir)
    items = core.allowlist.list(
        store,
        workdir=workdir,
        host=params.hostToolsFrom,
        any_host=params.hostToolsFrom is None,
    )
    return AllowlistListResult(
        patterns=[
            AllowlistPattern(
                patternId=item.id,
                pattern=item.pattern,
                scope=STORE_SCOPE[item.scope],  # type: ignore[arg-type]
                tool=item.tool,
                origin=item.origin,
                createdAt=item.created_at,
                hostToolsFrom=item.host,
                reasonCode=item.reason_code,
                **item.wire_extra(),
            )
            for item in items
        ]
    )


async def allowlist_remove_handler(
    conn: RpcConnection, params: AllowlistRemoveParams, core: Core
) -> Ok:
    """``permission.allowlist.remove`` — delete a pattern by id."""
    removed = core.allowlist.remove(
        params.patternId,
        workdir=_workdir_for(core, conn, params.workdir),
        host=params.hostToolsFrom,
        any_host=params.hostToolsFrom is None,
    )
    if not removed:
        raise RpcError(errors.NOT_FOUND, f"no allowlist pattern {params.patternId}")
    return Ok(ok=True)


def register_permission_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    """Register the three ``permission.allowlist.*`` methods."""
    dispatcher.register("permission.allowlist.add", allowlist_add_handler)
    dispatcher.register("permission.allowlist.list", allowlist_list_handler)
    dispatcher.register("permission.allowlist.remove", allowlist_remove_handler)
    return dispatcher


# ---------------------------------------------------------------------------
# provider.* (M3 contract §1–§3)
# ---------------------------------------------------------------------------


def _settings_write_failed(exc: OSError) -> RpcError:
    """``settings.json`` could not be written: an id for the caller, the text
    (a path, the OS's words) in the log only (security review 8, Low)."""
    error_id = errors.new_error_id()
    log.error("could not write settings.json (error id %s): %s", error_id, exc)
    return RpcError(errors.INTERNAL, f"could not write settings.json (id {error_id})",
                    {"errorId": error_id})


#: ``provider.configure`` keys that only tune a vendor that is already set up.
_TUNING_KEYS = frozenset({"context_window", "context_windows"})


async def _persist_provider(core: Core, vendor: str, config: dict[str, Any]) -> None:
    """Merge ``config`` into the vendor's settings, write ``settings.json``, announce it.

    ``settings.changed`` ``["providers"]`` goes out after the write, so an open
    picker learns of the new key or model without waiting for a focus event.
    """
    try:
        core.providers.configure(vendor, config)
    except ProviderError as exc:
        raise RpcError(exc.code, str(exc)) from exc
    # A real provider setup (a key, a URL, a model) makes this the default
    # vendor when none is; pinning a context window for some model, say the one
    # a category slot points at on another vendor, must not.
    if any(key not in _TUNING_KEYS for key in config):
        core.settings.providers.setdefault("default", vendor)
    core.settings.set_section("providers")
    try:
        core.settings.save(core.paths)
    except OSError as exc:  # pragma: no cover - disk failure
        raise _settings_write_failed(exc) from exc
    core.mark_settings_saved()
    await core.notify_settings_changed(["providers"])


#: ``provider.configure`` keys whose change is checked with the vendor (1.75.0).
_VERIFIED_KEYS = ("api_key", "token", "base_url")


async def _verify_draft(core: Core, vendor: str, config: dict[str, Any]) -> Any:
    """:meth:`ProviderRegistry.verify_draft` when the change touches the key."""
    if not any(config.get(key) is not None for key in _VERIFIED_KEYS):
        return None
    verify_draft = getattr(core.providers, "verify_draft", None)
    return await verify_draft(vendor, config) if verify_draft is not None else None


def _invalid_key(core: Core, vendor: str, result: Any) -> RpcError:
    preset = core.providers.preset_or_none(vendor)
    label = preset.label if preset is not None else vendor
    said = f": {result.message}" if result.message else ""
    return RpcError(
        errors.INVALID_PARAMS,
        f"The API key for {label} was rejected by the vendor{said}. Nothing was saved; "
        "check the key, or save it anyway (force).",
        {"reason": "invalid_key", "vendor": vendor, "verify": result.wire()},
    )


async def provider_configure_handler(
    _conn: RpcConnection, params: ProviderConfigureParams, core: Core
) -> ProviderConfigureResult:
    """``provider.configure`` — store a vendor's key, base URL and model."""
    from snowpea_core.server.settings_gate import guard_call

    guard_call(_conn, params.actor, core, method="provider.configure",
               key=("providers", params.vendor))
    config = {
        key: value
        for key, value in (params.config or {}).items()
        if key
        in (
            "api_key",
            "base_url",
            "model",
            "models",
            "variant",
            # A named OpenAI-compatible server is described by its own block:
            # ``preset`` is what declares it one, ``label`` is what pickers
            # show, and ``context_window`` pins a window no table knows.
            "preset",
            "label",
            "context_window",
            # Per-model windows, ``{"<model>": tokens}``; they win over
            # ``context_window`` and a model set to null drops its entry.
            "context_windows",
            # Whether this server's model may be sent images, and the opt-in
            # for a reasoning-effort field (CORE-vision, CORE-effort).
            "vision",
            "effort_param",
            "parallelToolCalls",
            "supportsParallelTools",
            "max_tokens",
            "thinking",
            "token",
            "oauth_token",
            "refresh_token",
            "auth_method",
            # The OAuth session record a browser login produces: a client must
            # be able to write it, and to clear it by sending ``None``.
            "access_token",
            "id_token",
            "expires_at",
            "account_id",
            "plan_type",
            "project_id",
        )
    }
    # A client that reads back a masked credential (e.g. from ``settings.get``
    # or a UI that echoes the vendor's current config) and sends it straight
    # into ``provider.configure`` must not be able to persist the literal
    # "***" mask as the real api_key / refresh_token / etc.
    try:
        reject_masked_secrets(config)
    except ValueError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc
    from snowpea_core.server import settings_gate
    from snowpea_core.server.person_gate import connection_kind

    if connection_kind(_conn) == "remote_login":
        if "base_url" in config:
            # Security review 6, M-4: the endpoint decides where every prompt and
            # credential of this vendor goes (the same rule as settings.set).
            settings_gate.refuse_local_only(
                _conn, core, f"change the base URL of provider {params.vendor}",
                method="provider.configure", detail="base_url")
        if any(config.get(name) is not None
               for name in settings_gate.PROVIDER_CREDENTIAL_FIELDS):
            # Security review 8, M-1: a key or a sign-in is the account the
            # owner's traffic and billing go to (clearing one stays open).
            settings_gate.refuse_local_only(
                _conn, core, f"set the key or sign-in of provider {params.vendor}",
                method="provider.configure", detail="credential")

    if config and all(value is None for value in config.values()):
        # A patch of nothing but ``None`` is a deliberate "forget this vendor",
        # not the empty call the guard below refuses.
        await _persist_provider(core, params.vendor, config)
        return ProviderConfigureResult(ok=True)
    if not config:
        raise RpcError(
            errors.INVALID_PARAMS,
            "provider.configure needs credentials, base_url, or model",
        )
    # 1.75.0: a key the vendor refuses is not stored unless the person insists.
    # An unreachable vendor never blocks the save.
    checked = await _verify_draft(core, params.vendor, config)
    if checked is not None and checked.state == "invalid" and not params.force:
        raise _invalid_key(core, params.vendor, checked)
    await _persist_provider(core, params.vendor, config)
    verify = ProviderVerify.model_validate(checked.wire()) if checked is not None else None
    return ProviderConfigureResult(ok=True, verify=verify)


async def provider_remove_handler(
    _conn: RpcConnection, params: ProviderRemoveParams, core: Core
) -> Ok:
    """``provider.remove`` — forget a provider, usually a named local server."""
    vendor = (params.vendor or "").strip()
    if not vendor or vendor == "default":
        raise RpcError(errors.INVALID_PARAMS, "provider.remove needs a vendor")
    if not core.providers.remove(vendor):
        raise RpcError(errors.NOT_FOUND, f"no configured provider {vendor!r}")
    try:
        core.settings.save(core.paths)
    except OSError as exc:  # pragma: no cover - disk failure
        raise _settings_write_failed(exc) from exc
    core.mark_settings_saved()
    await core.notify_settings_changed(["providers"])
    return Ok(ok=True)


async def provider_login_web_handler(
    conn: RpcConnection, params: ProviderLoginWebParams, core: Core
) -> ProviderLoginWebResult:
    """``provider.loginWeb`` — start the interactive login a vendor supports.

    ``method`` selects the flow (``browser_pkce`` / ``google_oauth`` for a
    browser, ``device_code`` / ``google_adc`` for a headless machine,
    ``oauth_pkce`` for OpenRouter); omitting it, or passing ``web``, picks the
    best one this machine can actually complete.

    Answers as soon as the consent URL / device code is known, then finishes in
    a background task that reports each phase via ``provider.loginProgress``
    and persists the credentials when they land.  Persisting goes through
    ``ProviderRegistry.configure``, so the ``None`` fields a login result
    carries **remove** the credentials of whatever auth method it replaced.
    """

    async def broadcast(fields: dict[str, Any]) -> None:
        hub = getattr(core, "hub", None)
        if hub is None:  # pragma: no cover - a core without a hub is a test double
            return
        try:
            await hub.notify("provider.loginProgress", fields)
        except Exception:  # noqa: BLE001 - a dead socket must not break the login
            log.debug("could not broadcast loginProgress", exc_info=True)

    # 1.71.0: every flow reports 'done' from its finish(), before the credential
    # is saved; a client that refreshes provider.list on 'done' would still see
    # the provider unconnected.  Hold 'done' back and send it once the save
    # succeeded (or 'failed' in its place when the save fails).
    held_done: list[dict[str, Any]] = []

    async def on_progress(fields: dict[str, Any]) -> None:
        if fields.get("phase") == "done":
            held_done.append(dict(fields))
            return
        await broadcast(fields)

    method = params.method or None
    if params.openBrowser is False:
        # 1.71.0: google_adc runs `gcloud auth application-default login`, which
        # opens the system browser itself and has no address to hand the client.
        resolved = auth_web.method_for(params.vendor, method)
        if resolved == "google_adc":
            if method in (None, "web", "browser", "auto") and (
                "google_oauth" in auth_web.methods_for(params.vendor)
            ):
                # An automatic pick fell back to the headless flow because this
                # machine has no browser; the client opens the page instead.
                method = "google_oauth"
            else:
                raise RpcError(
                    errors.LOGIN_UNSUPPORTED,
                    f"{params.vendor}: this sign-in method opens the system browser; "
                    "use Google sign-in (google_oauth) instead",
                    data={"vendor": params.vendor, "method": "google_adc"},
                )

    started = await auth_web.login_started(
        params.vendor,
        method,
        on_prompt=lambda message: log.info("provider login: %s", message),
        # Security review 6, H-1: a remote login starts no program here; its page
        # opens the consent address from the result (verificationUri) itself.
        # 1.71.0: openBrowser false asks the same for a local client (the Snowpea
        # browser opens the consent page in its own tab).
        open_browser=os.environ.get("SNOWPEA_TEST") != "1"
        and not bool(getattr(conn, "remote_login", False))
        and params.openBrowser is not False,
        on_progress=on_progress,
    )

    async def finish_and_persist() -> None:
        try:
            result = await started.finish()
        except Exception:  # noqa: BLE001 - already reported via loginProgress(failed)
            log.warning("provider login for %s failed", params.vendor, exc_info=True)
            return
        try:
            await _persist_provider(core, result.vendor, result.credentials)
        except Exception as exc:  # noqa: BLE001 - reported as loginProgress(failed)
            log.warning(
                "could not persist credentials for %s", params.vendor, exc_info=True
            )
            await broadcast(
                {
                    "vendor": result.vendor,
                    "method": result.method,
                    "phase": "failed",
                    "message": f"{result.vendor}: could not save the sign-in: {exc}",
                }
            )
            return
        for fields in held_done or [
            {
                "vendor": result.vendor,
                "method": result.method,
                "phase": "done",
                **({"message": result.message} if result.message else {}),
            }
        ]:
            await broadcast(fields)

    conn.spawn(finish_and_persist())
    return ProviderLoginWebResult(
        ok=True,
        status="await_user",
        userCode=started.user_code,
        verificationUri=started.verification_uri,
        verificationUriComplete=started.verification_uri_complete,
        expiresInSec=started.expires_in_sec,
    )


def build_dispatcher(core: Core) -> RpcDispatcher:
    """Register ``system.*`` plus a ``not_implemented`` stub for every other method."""
    dispatcher = RpcDispatcher(core)
    dispatcher.register("system.hello", hello_handler)
    dispatcher.register("system.info", info_handler)
    dispatcher.register("system.health", health_handler)
    dispatcher.register("system.shutdown", shutdown_handler)
    dispatcher.register("system.reloadSettings", reload_settings_handler)
    dispatcher.register("settings.acceptDiskChange", accept_disk_change_handler)
    register_session_handlers(dispatcher)
    from snowpea_core.server.file_handlers import register_file_handlers

    register_file_handlers(dispatcher)
    register_audio_handlers(dispatcher)
    register_skill_handlers(dispatcher)
    register_job_handlers(dispatcher)
    register_permission_handlers(dispatcher)
    register_agent_handlers(dispatcher)
    register_gateway_handlers(dispatcher)
    register_team_handlers(dispatcher)
    register_settings_handlers(dispatcher)
    register_lsp_handlers(dispatcher)
    register_mcp_handlers(dispatcher)
    register_update_handlers(dispatcher)
    register_checkpoint_handlers(dispatcher)
    from snowpea_core.server.goal_handlers import register_goal_handlers

    register_goal_handlers(dispatcher)
    from snowpea_core.server.trajectory_handlers import register_trajectory_handlers

    register_trajectory_handlers(dispatcher)
    from snowpea_core.server.fork_handlers import register_fork_handlers

    register_fork_handlers(dispatcher)
    from snowpea_core.server.workspace_handlers import register_workspace_handlers

    register_workspace_handlers(dispatcher)
    from snowpea_core.server.lineage_handlers import register_lineage_handlers

    register_lineage_handlers(dispatcher)
    from snowpea_core.server.extension_handlers import register_extension_handlers

    register_extension_handlers(dispatcher)
    from snowpea_core.server.host_handlers import register_host_handlers

    register_host_handlers(dispatcher)
    from snowpea_core.server.site_handlers import register_site_handlers

    register_site_handlers(dispatcher)
    from snowpea_core.server.web_handlers import register_web_handlers

    register_web_handlers(dispatcher)
    from snowpea_core.server.search_handlers import register_search_handlers

    register_search_handlers(dispatcher)
    from snowpea_core.server.llm_handlers import register_llm_handlers

    register_llm_handlers(dispatcher)
    from snowpea_core.server.jarvis_delegation_handlers import register_jarvis_delegation_handlers

    register_jarvis_delegation_handlers(dispatcher)
    from snowpea_core.server.jarvis_handlers import register_jarvis_handlers

    register_jarvis_handlers(dispatcher)
    from snowpea_core.server.external_handlers import register_external_handlers

    register_external_handlers(dispatcher)

    from snowpea_core.server.jarvis_assist_handlers import register_jarvis_assist_handlers

    register_jarvis_assist_handlers(dispatcher)

    from snowpea_core.server.jarvis_agenda_handlers import register_jarvis_agenda_handlers

    register_jarvis_agenda_handlers(dispatcher)

    from snowpea_core.server.jarvis_loop_handlers import register_jarvis_loop_handlers

    register_jarvis_loop_handlers(dispatcher)

    from snowpea_core.server.jarvis_decision_handlers import register_jarvis_decision_handlers

    register_jarvis_decision_handlers(dispatcher)

    from snowpea_core.server.security_handlers import register_security_handlers

    register_security_handlers(dispatcher)

    from snowpea_core.server.web_remote_handlers import register_web_remote_handlers

    register_web_remote_handlers(dispatcher)
    from snowpea_core.server.integration_handlers import register_integration_handlers
    from snowpea_core.server.terminal_handlers import register_terminal_handlers
    from snowpea_core.server.tunnel_handlers import register_tunnel_handlers

    register_terminal_handlers(dispatcher)
    register_integration_handlers(dispatcher)
    register_tunnel_handlers(dispatcher)
    from snowpea_core.server.machine_handlers import register_machine_handlers

    register_machine_handlers(dispatcher)
    from snowpea_core.server.trust_handlers import register_trust_handlers

    register_trust_handlers(dispatcher)
    from snowpea_core.server.feedback_handlers import register_feedback_handlers

    register_feedback_handlers(dispatcher)
    from snowpea_core.server.guidelines_handlers import register_guidelines_handlers

    register_guidelines_handlers(dispatcher)
    from snowpea_core.server.storage_handlers import register_storage_handlers

    register_storage_handlers(dispatcher)
    from snowpea_core.server.jarvis_proposal_handlers import register_jarvis_proposal_handlers

    register_jarvis_proposal_handlers(dispatcher)
    from snowpea_core.server.jarvis_onboarding_handlers import (
        register_jarvis_onboarding_handlers,
    )

    register_jarvis_onboarding_handlers(dispatcher)
    from snowpea_core.server.browser_module_handlers import register_browser_module_handlers

    register_browser_module_handlers(dispatcher)
    from snowpea_core.server.jarvis_browser_handlers import register_jarvis_browser_handlers

    register_jarvis_browser_handlers(dispatcher)
    from snowpea_core.server.login_handoff_handlers import register_login_handoff_handlers

    register_login_handoff_handlers(dispatcher)
    from snowpea_core.server.jarvis_vault_handlers import register_jarvis_vault_handlers

    register_jarvis_vault_handlers(dispatcher)
    dispatcher.register("provider.configure", provider_configure_handler)
    dispatcher.register("provider.remove", provider_remove_handler)
    dispatcher.register("provider.loginWeb", provider_login_web_handler)
    for name, method in PROTOCOL_METHODS.items():
        if method.direction != "c2s" or dispatcher.has(name):
            continue
        dispatcher.register(name, _not_implemented(name))
    if os.environ.get("SNOWPEA_TEST") == "1":
        dispatcher.register("system.echoRequest", echo_request_handler, EchoRequestParams)
    return dispatcher


# ---------------------------------------------------------------------------
# daemon
# ---------------------------------------------------------------------------


class Daemon:
    """Owns the listening socket, ``daemon.json`` and the shutdown signal."""

    def __init__(
        self,
        port: int = 0,
        home: Path | str | None = None,
        token: str | None = None,
        host: str = HOST,
    ) -> None:
        self._requested_port = port
        self._host = host or HOST
        self._home = home
        self._preissued_token = token
        self._runner: web.AppRunner | None = None
        #: The external web listener (``web_remote.RemoteListener``), opened at
        #: start from settings or at runtime with ``web.remote.listen``.
        self.remote_listener: Any = None
        #: The web tunnel service (M37), built with the remote listener.
        self.tunnel_service: Any = None
        self._advert_task: asyncio.Future[None] | None = None
        self._closed = asyncio.Event()
        self.core: Core | None = None
        self.app: web.Application | None = None
        self.shutdown_reason: str | None = None

    @property
    def port(self) -> int:
        return self.core.port if self.core else 0

    @property
    def token(self) -> str:
        return self.core.token if self.core else ""

    @property
    def paths(self) -> Paths:
        if self.core is None:
            raise RuntimeError("daemon not started")
        return self.core.paths

    async def start(self) -> Core:
        """Bind the socket, publish ``daemon.json`` and start the idle timer."""
        paths = Paths.create(self._home)
        # One daemon per home. Two used to run side by side — a CLI that
        # found the first slow to answer started a second and forgot the
        # first — and both polled the same Telegram bot (409 Conflict), ran
        # the same schedules and wrote the same state.db.
        self._lock = acquire_home_lock(paths.home)
        # Taken out of the environment: a core this daemon's update helper or
        # shell starts later is not that launch.
        raw_launch = os.environ.pop("SNOWPEA_LAUNCH_ID", "").strip()
        self._launch_id = raw_launch if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", raw_launch) else None
        _configure_logging(paths)
        settings = Settings.load(paths)
        degraded = settings.degraded_sections()
        if degraded:
            # Security review 9, F3: one line a person sees at start.
            every = "*" in degraded
            notes = [text for wanted, text in (
                ("security", "the default security lists apply and unknown code asks"),
                ("web", "remote access stays off"),
            ) if every or wanted in degraded]
            line = (f"snowpea: {paths.settings_json} "
                    + ("could not be read: every section is at its defaults and snowpea "
                       "does not write over the file until you fix it" if every else
                       f"is not valid in {', '.join(degraded)}: those sections are at their "
                       "defaults")
                    + "".join(f"; {note}" for note in notes))
            log.error("%s", line)
            print(line, file=sys.stderr, flush=True)
        # Once per home (0.2.90): a stored "ask" — the old default, written out —
        # becomes "auto".  Saved before the file's stamp is taken below, so it is
        # the daemon's own write and nothing waits for a person.
        from snowpea_core.security.enforce import (
            migrate_default_off,
            migrate_unknown_code,
            reconcile_switch,
        )

        unknown_code_migrated = migrate_unknown_code(settings, paths)
        # Once per home (1.66.0): a stored "true" nobody chose — the old default,
        # written out — becomes the new default, off.
        migrate_default_off(settings, paths)
        # 1.58.0: settings.json edited while no daemon ran — the who/when record
        # and the audit log follow what the file says.
        reconcile_switch(settings, paths.home)
        if self._preissued_token:
            write_token(paths, self._preissued_token)
        token = ensure_token(paths)
        core = Core(settings=settings, paths=paths, token=token)
        core.checkpoints = CheckpointStore(paths, settings)
        core.unknown_code_migrated = unknown_code_migrated
        core.settings_stamp = hot_reload.stamp(paths.settings_json)
        core.allowlist.bind(paths, settings)
        core.policy.bind(core.allowlist)
        core.policy.sessions = core.sessions
        core.approvals.allowlist = core.allowlist
        wire_core(core)
        core.lifecycle = Lifecycle(
            idle_timeout_sec=settings.daemon.idleTimeoutSec,
            on_idle=self._on_idle,
        )
        core.request_shutdown = self.request_shutdown
        core.machine = machine_info(paths.home)
        core.gateway = GatewayRouter()
        core.gateway.bind_core(core)
        core.named_agents = NamedAgentRegistry(core)
        self.core = core
        # Before anything can start an external CLI: stop the ones a daemon
        # that died left running (pid files under $SNOWPEA_HOME/external/).
        from snowpea_core.server.external_handlers import ensure_manager

        try:
            await ensure_manager(core).start()
        except Exception:  # noqa: BLE001 - external sessions must not stop the daemon
            log.warning("could not start the external CLI manager", exc_info=True)
        # Terminals (M37): reconnect to the holders a previous daemon left running.
        from snowpea_core.server.terminal_handlers import start_terminals

        try:
            await start_terminals(core)
        except Exception:  # noqa: BLE001 - terminals must not stop the daemon
            log.warning("could not restore terminals", exc_info=True)

        dispatcher = build_dispatcher(core)
        self.app = create_app(dispatcher, daemon=self, core=core, bind_host=self._host)
        # No access log: the local web page's address carries ``?token=`` (security review 5, M4).
        runner = web.AppRunner(self.app, access_log=None)
        await runner.setup()
        if self._host not in LOOPBACK_HOSTS:
            # Anyone who can reach the port and holds the token drives this
            # machine's shell and files: reach it through an ssh tunnel or a
            # private network, never a public address.
            log.warning(
                "listening on %s, not loopback: the token is the only protection and "
                "the connection is not encrypted; use an ssh tunnel or a private network",
                self._host,
            )
        site = web.TCPSite(runner, self._host, self._requested_port)
        await site.start()
        self._runner = runner
        core.port = _resolve_port(runner, self._requested_port)
        await self._start_remote_web(dispatcher, settings, paths)
        # Published at once so a client finds the port, but marked not ready:
        # skills and MCP servers below can take seconds, and a client must be
        # able to tell a booting daemon from a hung one (addendum 26).
        self._write_daemon_json(ready=False)
        # Before anything reads the event log: a daemon that was killed
        # mid-turn left ``turn.started`` with no ``turn.done``, and every
        # client that replays that history would show a turn running forever
        # (CORE-dangling-turns).
        if core.store is not None:
            # Once per state.db, after the listener is up (a 3 M-event log
            # takes seconds): what keeps session.list off a full scan.
            try:
                await core.store.ensure_indexes()
            except Exception:  # noqa: BLE001 - lists are slower without it, not wrong
                log.warning("could not index the event log", exc_info=True)
            # No subagent outlives the daemon that ran it: one a restart or a
            # crash cut off is closed now, before any session is live.
            try:
                stale = await core.store.close_stale_subagents(_utc_now())
            except Exception:  # noqa: BLE001 - a bad row must not stop the daemon
                log.warning("could not close subagent sessions left open", exc_info=True)
            else:
                if stale:
                    log.info("closed %d subagent session(s) a previous run left open", stale)
            try:
                repaired = await core.store.repair_dangling_turns()
            except Exception:  # noqa: BLE001 - a bad row must not stop the daemon
                log.warning("could not repair unfinished turns", exc_info=True)
            else:
                if repaired:
                    log.info("closed %d turn(s) a previous run left open", len(repaired))
            try:
                stored_sessions = await core.store.list_sessions(include_closed=True)
                core.checkpoints.cleanup_orphans({str(row["id"]) for row in stored_sessions})
            except Exception:  # noqa: BLE001 - cleanup must not stop startup
                log.warning("could not clean orphaned checkpoints", exc_info=True)
            # Once per home (0.2.90): the projects people used inside the home
            # before 0.2.88 made them unusable are registered again.
            try:
                from snowpea_core.server.project_gate import migrate_home_projects

                await migrate_home_projects(core)
            except Exception:  # noqa: BLE001 - a failed migration must not stop startup
                log.warning("could not register the projects inside the home", exc_info=True)
        # Before the gateway: a binding that targets a named agent's session
        # needs that session to exist again (M7 contract §6).
        await core.named_agents.restore()
        # Jarvis mode's reserved agent is not in that restore: its service
        # brings it back only while jarvis.enabled is on (M19).
        from snowpea_core.jarvis.service import start_jarvis

        await start_jarvis(core)
        await core.gateway.restore()
        core.sessions_loaded = True
        # A messenger the setup wizard enabled goes live here, without anyone
        # having to call ``gateway.bind`` by hand (CORE-gateway-autostart).
        await core.gateway.sync_from_settings(core.settings)
        await core.skills.reload()
        # Extensions after the skills: a name an extension asks for that a
        # built-in or a skill already holds is refused with a clear error.
        from snowpea_core.extensions.manager import enabled_by_env

        if core.extensions is not None and enabled_by_env():
            try:
                await core.extensions.load_all()
            except Exception:  # noqa: BLE001 - extensions must not stop the daemon
                log.warning("could not load extensions", exc_info=True)
        # Global ``$SNOWPEA_HOME/.mcp.json`` servers start at boot, so their
        # tools are in ``tool.list`` before anyone opens a session; a project's
        # own ``.mcp.json`` still starts at ``session.create`` (M15 §B5e).
        from snowpea_core.tools import mcp_client

        # Bounded: a server that will not come up must not hold the daemon's
        # start — or a `daemon stop` sent meanwhile — for its whole start
        # timeout. The sync carries on in the background.
        try:
            await mcp_client.sync_tools_bounded(core, None)
        except Exception:  # noqa: BLE001 - one bad server must not stop the daemon
            log.warning("could not start global MCP servers", exc_info=True)
        core.lifecycle.start()
        # One watcher over every session's ``current_turn`` covers every kind
        # of turn — typed, queued, delegated, scheduled, a goal round.
        # ``SNOWPEA_KEEP_AWAKE=0`` overrides the setting (the test suite).
        def keep_awake_enabled() -> bool:
            return bool(core.settings.daemon.keepAwake) and (
                os.environ.get("SNOWPEA_KEEP_AWAKE") != "0"
            )

        core.keep_awake = KeepAwake(enabled=keep_awake_enabled(), pid=core.pid)
        core.keep_awake.start(
            lambda: keep_awake_running_turns(core), enabled=keep_awake_enabled
        )
        await start_scheduler(core)
        self._advert_task = asyncio.ensure_future(self._keep_advert())
        # Not over an update hand-off made during boot: that advert names the
        # helper and must stay until the new core replaces it.
        if not self._advert_restarting():
            try:
                self._write_daemon_json(ready=True)
            except OSError:
                log.warning("could not mark daemon.json ready", exc_info=True)
        # Lazy and non-blocking: the answer is cached for 24h, so a daemon that
        # is restarted often still asks the network at most once a day.
        if update_mod.check_enabled(settings):
            core.update_check_task = asyncio.ensure_future(update_mod.background_check(core))
        # M90 §16: a module staged by snowpea update switches now, before any
        # module process can launch; then the installed one is checked against
        # this core (an incompatible module is never launched).
        try:
            from snowpea_core import browser_module

            browser_module.service_of(core).at_start()
            from snowpea_core import browser_nonce

            browser_nonce.prune(core.paths.home)  # records of processes that are gone
            from snowpea_core import browser_agents

            # M90 §7.2 / §7.8: the launcher of the jarvis and agents processes.
            browser_agents.service_of(core).attach()
            from snowpea_core.jarvis import login_handoff

            # M90 §9 (WP8): human steps end with their host, session or deadline.
            login_handoff.store_of(core).attach()
            # M90 §9.6: browser_login for projects a vault login allows; vault events.
            from snowpea_core.jarvis import vault_login
            from snowpea_core.server import jarvis_vault_handlers

            vault_login.attach(core)
            jarvis_vault_handlers.hook_events(core)
        except Exception:  # noqa: BLE001 - the module never keeps the daemon from starting
            log.warning("browser module start check failed", exc_info=True)
        # 1.75.0: ask the vendors about stored keys nobody has checked, in the
        # background; answers reach clients as provider.verified.
        from snowpea_core.server.key_checks import start_key_checks

        core.key_check_task = asyncio.ensure_future(start_key_checks(core, wait=None))
        # storage.fragmentRetentionDays / subagentCompactionDays: a pass now
        # and then while nothing runs; it does nothing while both are off.
        from snowpea_core.session.growth import maintenance_loop

        core.storage_task = asyncio.ensure_future(maintenance_loop(core))
        log.info(
            "snowpea daemon listening on http://%s:%s (ws ws://%s:%s/ws)",
            HOST,
            core.port,
            HOST,
            core.port,
        )
        return core

    def _write_daemon_json(self, *, ready: bool = True) -> None:
        assert self.core is not None
        payload = {
            "port": self.core.port,
            "pid": self.core.pid,
            "token": self.core.token,
            "startedAt": self.core.started_at,
            "protocolVersion": PROTOCOL_VERSION,
            "version": __version__,
            "ready": ready,
        }
        # Which app started this daemon (the IDE and the browser set it), so
        # one never restarts a shared daemon the other started (addendum 26).
        spawned_by = os.environ.get("SNOWPEA_SPAWNED_BY", "").strip()
        if spawned_by:
            payload["spawnedBy"] = spawned_by[:32]
        # The launching app's id for this one start, so it can tell its own
        # daemon from one another client won the home with (additive).
        launch_id = getattr(self, "_launch_id", None)
        if launch_id:
            payload["launchId"] = launch_id
        write_advert(self.core.paths.daemon_json, payload)

    async def _keep_advert(self) -> None:
        """Write ``daemon.json`` again if it disappears while this daemon runs.

        A client that gave up on a slow daemon used to delete the advert of a
        daemon that was still alive and holding the home lock: every client
        after it spawned a core that exited 73, and nobody could find this one.
        An advert naming another pid (an update helper, a successor) is left
        alone.
        """
        assert self.core is not None
        path = self.core.paths.daemon_json
        while not self._closed.is_set():
            await asyncio.sleep(ADVERT_CHECK_SEC)
            if self._closed.is_set() or self.core.stopping:
                return
            if lock_lost(self.core.paths.home, getattr(self, "_lock", None)):
                # The home was deleted (and maybe made again) under this daemon:
                # its lock no longer guards anything, so it must not advertise
                # itself in a home another daemon may now own.
                log.warning("the home this daemon locked is gone; shutting down")
                self.request_shutdown("home gone")
                return
            # M90 §17.3: an edit of $SNOWPEA_HOME/AGENTS.md outside snowpea is
            # announced (guidelines.changed {by: "outside"}) within seconds.
            from snowpea_core import guidelines

            await guidelines.observe(self.core)
            try:
                json.loads(path.read_text(encoding="utf-8"))
                continue
            except (OSError, ValueError):
                pass
            try:
                self._write_daemon_json(ready=True)
                log.warning("daemon.json was gone; wrote it again")
            except OSError:
                log.warning("could not write daemon.json again", exc_info=True)

    def _advert_restarting(self) -> bool:
        assert self.core is not None
        try:
            payload = json.loads(self.core.paths.daemon_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return payload.get("restarting") is True

    def _remove_daemon_json(self) -> None:
        if self.core is None:
            return
        path = self.core.paths.daemon_json
        # Only our own advert: a daemon that is shutting down must not take
        # the address of the one that already replaced it off the map.
        with contextlib.suppress(OSError, ValueError):
            if json.loads(path.read_text(encoding="utf-8")).get("pid") != self.core.pid:
                return
        with contextlib.suppress(OSError):
            path.unlink()

    async def _on_idle(self) -> None:
        self.request_shutdown("idle")

    async def _start_remote_web(
        self, dispatcher: RpcDispatcher, settings: Settings, paths: Paths
    ) -> None:
        """Bind ``web.remote.host:port`` when remote web access is enabled.

        A misconfiguration or a busy port is logged and leaves the daemon up on
        loopback only; ``snowpea web status`` shows why.
        """
        from snowpea_core.server import web_remote

        assert self.app is not None
        listener = web_remote.RemoteListener(
            dispatcher, paths, connections=self.app[CONNECTIONS_KEY],
            sockets=self.app[SOCKETS_KEY],
        )
        self.remote_listener = listener
        if self.core is not None:
            # web.remote.listen / stop / status reach it through the core.
            self.core.web_remote = listener
        from snowpea_core.server import tunnel as tunnel_module

        core = self.core

        async def notify(method: str, params: dict[str, Any]) -> None:
            hub = getattr(core, "hub", None)
            if hub is not None:
                await hub.notify(method, params)

        service = tunnel_module.TunnelService(
            paths, settings=lambda: core.settings.web.remote if core is not None
            else settings.web.remote,
            listener=lambda: listener, notify=notify)
        listener.tunnel = service
        self.tunnel_service = service
        if core is not None:
            core.tunnel = service
        remote = settings.web.remote
        if not remote.enabled:
            return
        try:
            await listener.start(
                host=remote.host, port=remote.port, username=remote.username,
                session_hours=remote.sessionHours, trust_proxy=remote.trustProxy,
                allowed_origins=remote.allowedOrigins,
            )
        except (OSError, ValueError) as exc:
            log.error("remote web access is enabled but not started: %s", exc)
            return
        # M37: the tunnel, when its provider is set and the preconditions hold.
        with contextlib.suppress(Exception):
            await service.autostart()

    @property
    def remote_auth(self) -> Any:
        """The remote listener's sessions, when it runs."""
        listener = getattr(self, "remote_listener", None)
        return listener.auth if listener is not None else None

    @property
    def remote_status(self) -> dict[str, Any]:
        """What ``GET /web/remote/status`` (older CLIs) reports about the remote listener."""
        listener = getattr(self, "remote_listener", None)
        settings = self.core.settings.web.remote if self.core is not None else None
        status: dict[str, Any] = {
            "enabled": bool(listener is not None and listener.listening) or bool(
                settings is not None and settings.enabled),
            "host": listener.host if listener is not None and listener.listening else (
                settings.host if settings is not None else ""),
            "port": listener.port if listener is not None and listener.listening else (
                settings.port if settings is not None else 0),
            "username": listener.username if listener is not None and listener.listening
            else (settings.username if settings is not None else ""),
        }
        if listener is not None and listener.listening:
            status["listening"] = True
        if listener is not None and listener.error:
            status["error"] = listener.error
        return status

    def request_shutdown(self, reason: str = "requested") -> None:
        """Ask the daemon to stop; safe to call from a handler."""
        if self.shutdown_reason is None:
            self.shutdown_reason = reason
        self._closed.set()

    async def wait_closed(self) -> None:
        """Block until :meth:`request_shutdown` is called."""
        await self._closed.wait()

    async def stop(self) -> None:
        """Close sockets, drop ``daemon.json``, release the port and the home lock."""
        try:
            await self._stop_inner()
        finally:
            release_home_lock(getattr(self, "_lock", None))
            self._lock = None

    async def _stop_inner(self) -> None:
        """Close sockets, drop ``daemon.json`` and release the port."""
        self.request_shutdown(self.shutdown_reason or "requested")
        if self._advert_task is not None:
            self._advert_task.cancel()
            await asyncio.gather(self._advert_task, return_exceptions=True)
            self._advert_task = None
        if self.core is not None:
            # Flip this first: any turn still in flight (and anything it
            # schedules, like the memory nudge) must see shutdown has begun
            # before we start tearing down the services it depends on
            # (CORE-memory-race).
            self.core.stopping = True
            if self.core.jarvis is not None:
                # Stop watching before the sessions close under the intake.
                with contextlib.suppress(Exception):
                    await self.core.jarvis.stop()
            # Close every turn still in flight while the hub and the store are
            # both still up.  ``close_all`` below cancels the turn tasks, and a
            # turn cancelled during shutdown skips its own final write
            # (CORE-session-race) — without this the thread would replay as
            # permanently running (CORE-dangling-turns).
            with contextlib.suppress(Exception):
                await self.core.sessions.finish_open_turns()
            # Cancel and close every live session's turn *before* the session
            # store, memory and gateway are torn down below: a turn task left
            # running past that point can still land its final ``turn.done``
            # write on an already-closed store (CORE-session-race, the
            # session-store analogue of CORE-memory-race).
            await self.core.sessions.close_all()
            if self.core.external is not None:
                # External CLI children are ours: stop them as a tree.
                with contextlib.suppress(Exception):
                    await self.core.external.shutdown()
            if self.core.terminals is not None or self.core.terminal_report_server is not None:
                # Terminals outlive the daemon: drop the links, the holders keep running.
                with contextlib.suppress(Exception):
                    from snowpea_core.server.terminal_handlers import stop_terminals

                    await stop_terminals(self.core)
            # The update watcher polls rather than blocking a thread, so
            # cancelling it returns straight away (CORE-update).
            for attribute in ("update_task", "update_check_task", "key_check_task",
                              "storage_task"):
                task = getattr(self.core, attribute)
                if task is None:
                    continue
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                setattr(self.core, attribute, None)
            from snowpea_core.providers import key_verify

            key_verify.cancel_inflight()
            await self.core.lifecycle.stop()
            if self.core.keep_awake is not None:
                await self.core.keep_awake.stop()
            await stop_scheduler(self.core)
            # M90 §7.2: the browser processes this daemon launched (by their handles).
            agents = getattr(self.core, "browser_agents", None)
            if agents is not None:
                with contextlib.suppress(Exception):
                    await agents.shutdown()
            handoffs = getattr(self.core, "login_handoffs", None)
            if handoffs is not None:
                with contextlib.suppress(Exception):
                    handoffs.detach()
            if self.core.extensions is not None:
                # Their on_dispose hooks close what they opened (M16 Phase 3).
                with contextlib.suppress(Exception):
                    await self.core.extensions.unload_all()
            if self.core.lsp is not None:
                # Language servers are children of this process; leaving them
                # running would leak a gopls per daemon restart.
                await self.core.lsp.shutdown()
            if self.core.gateway is not None:
                await self.core.gateway.stop()
            if self.core.named_agents is not None:
                self.core.named_agents.close()
        if self.app is not None:
            sockets: set[web.WebSocketResponse] = self.app[SOCKETS_KEY]
            connections: set[RpcConnection] = self.app[CONNECTIONS_KEY]
            for ws in list(sockets):
                with contextlib.suppress(Exception):
                    await ws.close()
            for conn in list(connections):
                await conn.close()
        service = getattr(self, "tunnel_service", None)
        if service is not None:
            with contextlib.suppress(Exception):
                await service.stop()
        if self.remote_listener is not None:
            with contextlib.suppress(Exception):
                await self.remote_listener.stop()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        if self.core is not None and self.core.store is not None:
            with contextlib.suppress(Exception):
                self.core.store.close()
        if self.core is not None and self.core.memory is not None:
            with contextlib.suppress(Exception):
                await self.core.memory.close()
        await _close_tool_subprocesses()
        self._remove_daemon_json()
        log.info("snowpea daemon stopped (%s)", self.shutdown_reason)


async def _close_tool_subprocesses() -> None:
    """Stop the browsers and MCP servers the tool layer started (M2 §4, §6).

    Both hold real child processes, so leaving them behind would outlive the
    daemon that spawned them.
    """
    from snowpea_core.tools import browser_providers, mcp_client

    for provider in browser_providers.all_providers():
        with contextlib.suppress(Exception):
            await provider.close()
    with contextlib.suppress(Exception):
        await mcp_client.MANAGER.close_all()
    # An mcp.authorize still waiting holds a loopback listener (1.34.0).
    from snowpea_core.server import mcp_handlers

    with contextlib.suppress(Exception):
        await mcp_handlers.close_pending()


def _resolve_port(runner: web.AppRunner, requested: int) -> int:
    for address in runner.addresses:
        if isinstance(address, tuple) and len(address) >= 2:
            return int(address[1])
    return requested


def _configure_logging(paths: Paths) -> None:
    logger = logging.getLogger("snowpea")
    target = str(paths.daemon_log)
    for handler in logger.handlers:
        if getattr(handler, "baseFilename", None) == target:
            return
    handler = logging.FileHandler(target, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


#: Seconds between checks that ``daemon.json`` still exists.
ADVERT_CHECK_SEC = 5.0


def _install_signal_handlers(daemon: Daemon) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError, ValueError):
            loop.add_signal_handler(sig, daemon.request_shutdown, f"signal:{sig.name}")


async def run_daemon(
    port: int = 0,
    home: Path | str | None = None,
    token: str | None = None,
    host: str = HOST,
) -> None:
    """Run the daemon until a signal, ``system.shutdown`` or the idle timeout."""
    from snowpea_core.util.no_window import hide_child_consoles

    hide_child_consoles()
    # A daemon started some other way still never hands the remote-access
    # password variable to the commands its tools run (security review 5).
    os.environ.pop("SNOWPEA_WEB_PASSWORD", None)
    daemon = Daemon(port=port, home=home, token=token, host=host)
    await daemon.start()
    _install_signal_handlers(daemon)
    try:
        await daemon.wait_closed()
    finally:
        await daemon.stop()


__all__ = [
    "HOME_LOCKED_EXIT",
    "HOST",
    "LOOPBACK_HOSTS",
    "Core",
    "HomeLocked",
    "Daemon",
    "build_dispatcher",
    "register_gateway_handlers",
    "register_permission_handlers",
    "run_daemon",
]
