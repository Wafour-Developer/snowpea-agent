"""The headless snowpea browser processes core launches (M90 §7.2, §7.8; WP6, WP28).

Two roles share one launcher, :class:`AgentBrowserService` (``core.browser_agents``):

``jarvis``
    One instance per daemon on Jarvis's persistent profile
    (``$SNOWPEA_HOME/jarvis/browser/profile``).  Started on demand by
    ``session_create {browser: true}`` (``hostToolsFrom: "jarvis-browser"``),
    kept while a Jarvis browser session is open, stopped
    ``jarvis.browser.idleMinutes`` after the last one closed.
``agents``
    One process per profile key (a root session id, or ``job-<id>`` for a
    routine; §7.8.9) on ``$SNOWPEA_HOME/browser/sessions/<key>/profile``.
    Started on a session's first built-in ``browser_*`` call (the ``snowpea``
    provider), stopped after ``browser.agents.sessionIdleMinutes`` without a
    call; at most ``browser.agents.maxSessions`` run (more: ``agents_busy``).

Discovery (§7.2, §16.3): ``jarvis.browser.path`` (a local person's setting) →
the module core installed (``browser_module.usable_record``) → the full
browser's locator file ``$SNOWPEA_HOME/browser-install.json`` with
``headlessAgent: true``.  The OS default paths of §7.2 are not probed: an
executable without the locator gives no sign that it knows the headless
agent mode, and an older browser would open a window on the person's desktop.
A build whose ``roles`` lack ``agents`` (no B10) serves Jarvis only.

Launch: an argument list, never a shell (B1 flags); the nonce, the home and
the token only in the environment, never on the command line; a new session
(process group) on POSIX.  The nonce's SHA-256 is recorded with the child's
pid and start time (``browser_nonce``), so only that process's host gets the
role in ``system.hello``.

Stop: only processes this service started, through their own handles: SIGTERM
to the group the child leads, SIGKILL to the group after
:data:`STOP_GRACE_SEC`, then the nonce is revoked.  No pid is ever read from a
file and signalled.

Profiles: created 0700, never through a link.  A clear (``host.profile.clear``,
a deleted session) stops the key's process first, then removes exactly
``$SNOWPEA_HOME/browser/sessions/<validated key>`` (the guarded delete of
``browser_module``).  A profile whose Chromium lock is held by another live
process is ``profile_busy``; the lock is never deleted.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import signal
import socket
import stat
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from snowpea_core import __version__ as CORE_VERSION
from snowpea_core import browser_module, browser_nonce

log = logging.getLogger("snowpea.browser_agents")

ROLES = ("jarvis", "agents")
JARVIS_CLIENT_ID = "snowpea-browser-jarvis"
AGENTS_CLIENT_PREFIX = "snowpea-browser-agents-"
#: A profile key: a session id or ``job-<id>`` (§7.8.9).
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
#: The locator file every full browser start writes (browser B1).
LOCATOR_FILE = "browser-install.json"
MAX_LOCATOR_BYTES = 64 * 1024

#: Seconds a launched process has to connect and register its tools (§7.2).
READY_TIMEOUT_SEC = 30.0
#: SIGTERM, then SIGKILL of the group after this many seconds (§7.2).
STOP_GRACE_SEC = 5.0
#: A second crash inside this window leaves the instance failed (§7.2).
CRASH_WINDOW_SEC = 600.0
#: How often idle instances are looked for.
REAP_INTERVAL_SEC = 30.0

#: The tool a role's host must have registered to count as ready.
READY_TOOL = {"jarvis": "repl", "agents": "browser_navigate"}
#: The built-in tools forwarded to an agents (or jarvis) host by the
#: ``snowpea`` provider: the eight ``browser_*`` plus ``browser_fill``
#: (§7.8.3, A6; R7).  ``repl`` and the tab tools never are.
FORWARDED_TOOLS: frozenset[str] = frozenset({
    "browser_navigate", "browser_click", "browser_type", "browser_press",
    "browser_scroll", "browser_snapshot", "browser_screenshot", "browser_console",
    # No built-in yet: reachable once WP26 adds core's browser_fill (§19 R7).
    "browser_fill",
})

#: Why a role cannot be used now; the ``snowpea`` provider falls back to
#: Chromium with a notice for each.
REASONS = (
    "not_installed", "incompatible", "no_agents_role", "agents_busy", "failed", "off",
    "chromium", "profile_busy", "not_ready", "launch_failed", "bad_path", "unavailable",
    "logout_pending",
)


class BrowserUnavailable(RuntimeError):
    """The role's browser cannot be used now (``code`` is one of :data:`REASONS`)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# keys and paths
# ---------------------------------------------------------------------------


def valid_key(key: Any) -> bool:
    return isinstance(key, str) and bool(KEY_RE.fullmatch(key)) and key not in (".", "..")


def key_of(text: str) -> str:
    """``text`` as a profile key: itself when it fits :data:`KEY_RE`, else a digest."""
    if valid_key(text):
        return text
    return "k-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:40]


def client_id_for(role: str, key: str | None) -> str:
    if role == "jarvis":
        return JARVIS_CLIENT_ID
    assert key is not None and valid_key(key)
    return AGENTS_CLIENT_PREFIX + key


def sessions_dir(home: Path) -> Path:
    return Path(home) / "browser" / "sessions"


def profile_dir(home: Path, role: str, key: str | None) -> Path:
    """Jarvis: ``jarvis/browser/profile``; agents: ``browser/sessions/<key>/profile``."""
    if role == "jarvis":
        return Path(home) / "jarvis" / "browser" / "profile"
    if not valid_key(key):
        raise BrowserUnavailable("bad_path", f"not a profile key: {key!r}")
    return sessions_dir(home) / str(key) / "profile"


def _make_private_dirs(base: Path, parts: tuple[str, ...]) -> Path:
    """``base/parts...`` made 0700, none of them a link (``base`` must exist)."""
    current = base
    for part in parts:
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            current.mkdir(mode=0o700)
            info = os.lstat(current)
        if browser_module._is_link(info, current) or not stat.S_ISDIR(info.st_mode):
            raise BrowserUnavailable("bad_path", f"{current} is a link or not a folder")
    return current


def ensure_profile(home: Path, role: str, key: str | None) -> Path:
    home = Path(home)
    if role == "jarvis":
        return _make_private_dirs(home, ("jarvis", "browser", "profile"))
    profile_dir(home, role, key)  # validates the key
    return _make_private_dirs(home, ("browser", "sessions", str(key), "profile"))


def chromium_profile_dir(home: Path) -> Path:
    """§7.6: the Playwright Chromium fallback's persistent profile for Jarvis's
    work, apart from the module's (the formats are not shared)."""
    return Path(home) / "jarvis" / "browser" / "chromium-profile"


def ensure_chromium_profile(home: Path) -> Path:
    """:func:`chromium_profile_dir`, made 0700 with no link on the way."""
    return _make_private_dirs(Path(home), ("jarvis", "browser", "chromium-profile"))


def profile_lock_holder(profile: Path) -> str | None:
    """Who holds Chromium's ``SingletonLock`` in ``profile``, or ``None`` when free.

    Read only (the link's text ``<host>-<pid>``); the lock is never removed,
    and nothing is signalled.  Free means no lock, or the lock of a local
    process that is gone (a crashed or killed browser).  A lock core cannot
    read, or one written on another host (a synced home), counts as held.
    """
    lock = profile / "SingletonLock"
    try:
        os.lstat(lock)
    except FileNotFoundError:
        return None
    except OSError:
        return "an unreadable profile lock"
    try:
        target = os.readlink(lock)
    except OSError:
        return "an unreadable profile lock"
    host, _, pid_text = target.rpartition("-")
    if not host or not pid_text.isdigit():
        return "an unreadable profile lock"
    if host != socket.gethostname():
        return f"a browser on another computer ({host})"
    pid = int(pid_text)
    return f"process {pid}" if browser_nonce.process_start(pid) is not None else None


def _size_mb(path: Path, cap_files: int = 200_000) -> float:
    total = 0
    count = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in files:
            count += 1
            if count > cap_files:
                return round(total / (1024 * 1024), 1)
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, name)).st_size
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
    return round(total / (1024 * 1024), 1)


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Executable:
    path: Path
    #: ``path`` (jarvis.browser.path), ``module`` or ``locator``.
    source: str
    version: str | None = None
    roles: tuple[str, ...] = ("jarvis",)


def _writable_by_others(info: os.stat_result) -> bool:
    """Another user could replace what is in (or at) this path."""
    if info.st_uid not in (0, os.getuid()):
        return True
    if info.st_mode & stat.S_IWOTH:
        # A sticky, root-owned folder (/tmp) lets nobody replace another's entry.
        return not (stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX
                    and info.st_uid == 0)
    # P3 review (Medium): a group-writable path is safe only when that group is
    # this user's alone (no other member, nobody else's primary group).
    return bool(info.st_mode & stat.S_IWGRP) and not (
        info.st_gid == os.getgid() and _private_group(info.st_gid))


def _private_group(gid: int) -> bool:
    """Whether group ``gid`` has no member but this user (POSIX user databases)."""
    try:
        import grp
        import pwd

        me = pwd.getpwuid(os.getuid()).pw_name
        members = set(grp.getgrgid(gid).gr_mem) - {me}
        if members:
            return False
        return not any(p.pw_gid == gid and p.pw_uid != os.getuid() for p in pwd.getpwall())
    except (ImportError, KeyError, OSError):
        return False


def check_executable(raw: str | Path) -> Path:
    """A launchable file: absolute, regular, executable, and neither it nor any
    folder above it writable by another user (review #10).  Its real path is
    returned.  Checked at discovery and again right before the launch; the gap
    between that check and the exec remains (POSIX has no exec-by-handle here).
    Windows: a regular file only (its ACLs are not read; documented limit)."""
    path = Path(str(raw)).expanduser()
    if not path.is_absolute():
        raise BrowserUnavailable("bad_path", f"{raw} is not an absolute path")
    real = Path(os.path.realpath(path))
    try:
        info = os.stat(real)
    except OSError as exc:
        raise BrowserUnavailable("bad_path", f"{raw} does not exist") from exc
    if not stat.S_ISREG(info.st_mode):
        raise BrowserUnavailable("bad_path", f"{raw} is not a regular file")
    if os.name != "nt":
        if _writable_by_others(info):
            raise BrowserUnavailable("bad_path", f"{raw} is writable by another user")
        if not os.access(real, os.X_OK):
            raise BrowserUnavailable("bad_path", f"{raw} is not executable")
        for folder in real.parents:
            try:
                above = os.stat(folder)
            except OSError as exc:
                raise BrowserUnavailable("bad_path", f"{folder} cannot be read") from exc
            if _writable_by_others(above):
                raise BrowserUnavailable(
                    "bad_path", f"{folder} (above {raw}) is writable by another user")
    return real


def _read_locator(home: Path) -> dict[str, Any] | None:
    path = Path(home) / LOCATOR_FILE
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_LOCATOR_BYTES:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _roles(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, list):
        found = tuple(r for r in raw if r in ROLES)
        if found:
            return found
    return ("jarvis",)


def discover(core: Any, role: str) -> Executable:
    """The executable for ``role``, or :class:`BrowserUnavailable` saying why not."""
    settings = core.settings
    override = getattr(getattr(settings.jarvis, "browser", None), "path", None)
    if override:
        return Executable(check_executable(override), "path", None, ROLES)
    reason = "not_installed"
    message = "the snowpea browser module is not installed (snowpea install browser)"
    try:
        ctx = browser_module.service_of(core).context()
        found = browser_module.status(ctx)
        record = browser_module.usable_record(ctx)
    except Exception:  # noqa: BLE001 - a broken module record is "not usable"
        log.debug("browser module status failed", exc_info=True)
        found, record = {}, None
    if record is not None:
        roles = _roles(record.get("roles"))
        if role in roles:
            # Install-time checks hold the files; the same launch-time check as
            # the other sources holds the path (review #10).
            exe = check_executable(record["path"])
            return Executable(exe, "module", str(record.get("version")), roles)
        reason, message = ("no_agents_role",
                           "the installed browser module serves Jarvis only (update it)")
    elif found.get("installed"):
        reason = "incompatible"
        message = (f"the installed browser module cannot be used with this core "
                   f"({found.get('reason') or 'incompatible'})")
    locator = _read_locator(core.paths.home)
    if locator is not None and locator.get("headlessAgent") is True and locator.get("path"):
        min_core = browser_module.semver(str(locator.get("minCore") or "0.0.0"))
        here = browser_module.semver(CORE_VERSION)
        roles = _roles(locator.get("roles"))
        if min_core is not None and here is not None and here >= min_core and role in roles:
            try:
                exe = check_executable(str(locator["path"]))
            except BrowserUnavailable as exc:
                log.info("browser locator ignored: %s", exc)
            else:
                return Executable(exe, "locator", str(locator.get("version") or "") or None, roles)
    raise BrowserUnavailable(reason, message)


def launch_argv(exe: Path, role: str, profile: Path, client_id: str,
                platform: str = sys.platform) -> list[str]:
    """B1 / B10 flags.  The nonce and the token are never here (environment only)."""
    argv = [str(exe), "--snowpea-headless-agent", f"--snowpea-host-role={role}",
            f"--user-data-dir={profile}", f"--snowpea-host-client-id={client_id}"]
    if platform != "darwin":
        # Linux and Windows run true headless; macOS a windowless process (§7.2).
        argv.append("--headless=new")
    return argv


def launch_env(home: Path, nonce: str, host_token: str | None = None) -> dict[str, str]:
    """What the browser starts with: a minimal environment, the home and the nonce.

    Review #3: the daemon token is not put in the environment (the host
    finds the daemon through ``$SNOWPEA_HOME/daemon.json``, as every local
    client does).  Limit, documented: a process of the same OS user can read
    that file, so the browser holds the same token as any local app; what it
    cannot get is a ROLE without being the process core launched (the nonce
    plus the peer check of ``browser_nonce.peer_in_tree``).  No desktop
    session variables: a headless (or windowless) process needs none.
    """
    env = browser_module.probe_env()
    env["SNOWPEA_HOME"] = str(home)
    env["SNOWPEA_LAUNCH_NONCE"] = nonce
    if host_token:
        # P3 (browser team): the launch's own transport token.  It authenticates
        # only this launch's role hello (hostRole + clientId + launchNonce), in
        # place of daemon.json's token, and dies with the launch.
        env["SNOWPEA_HOST_TOKEN"] = host_token
    return env


# ---------------------------------------------------------------------------
# the service
# ---------------------------------------------------------------------------


@dataclass
class Instance:
    role: str
    key: str | None
    client_id: str
    profile: Path
    exe: Executable
    proc: Any = None
    state: str = "starting"
    reason: str | None = None
    started_at: float = 0.0
    last_used: float = 0.0
    surface: str | None = None
    stop_requested: bool = False
    sessions: set[str] = field(default_factory=set)
    watcher: asyncio.Task[None] | None = None
    #: Calls forwarded to it that have not returned (one lease each, held
    #: through approvals): an instance with one is never idle (review #9).
    active: int = 0

    @property
    def pid(self) -> int | None:
        return getattr(self.proc, "pid", None)

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None


class AgentBrowserService:
    """One per daemon (:func:`service_of`)."""

    def __init__(self, core: Any) -> None:
        self.core = core
        self.instances: dict[tuple[str, str | None], Instance] = {}
        self._locks: dict[tuple[str, str | None], asyncio.Lock] = {}
        self._crashes: dict[tuple[str, str | None], list[float]] = {}
        #: Instances left failed after a second crash (until start or restart).
        self.failed: dict[tuple[str, str | None], str] = {}
        #: ``session id -> (role, key)`` of sessions an instance served.
        self._served: dict[str, tuple[str, str | None]] = {}
        self.clock: Callable[[], float] = time.monotonic
        self.ready_timeout = READY_TIMEOUT_SEC
        self.stop_grace = STOP_GRACE_SEC
        self.reap_interval = REAP_INTERVAL_SEC
        self._reaper: asyncio.Task[None] | None = None
        self._attached = False
        self._closing = False
        #: Agents launches in flight (counted against ``maxSessions``).
        self._reserved = 0

    # -- wiring ----------------------------------------------------------------
    def attach(self) -> None:
        """Daemon start: the module's busy probe, the approval hook, session ends."""
        if self._attached:
            return
        self._attached = True
        from snowpea_core.tools.host_tools import HOST_TOOLS

        browser_module.service_of(self.core).busy_probe = self.module_busy
        HOST_TOOLS.servers.append(self.serving_surface)
        HOST_TOOLS.role_checks.append(self.tracked_conn)
        self._retry_clears_soon()
        sessions = getattr(self.core, "sessions", None)
        if sessions is not None:
            sessions.on_close.append(self._session_closed)

    def _ensure_reaper(self) -> None:
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.ensure_future(self._reap_loop())

    async def shutdown(self) -> None:
        """Daemon stop: every process this service launched, by its own handle."""
        self._closing = True
        if self._reaper is not None:
            self._reaper.cancel()
            with contextlib.suppress(BaseException):
                await self._reaper
        await asyncio.gather(*(self.stop_instance(inst, reason="daemon_stop")
                               for inst in list(self.instances.values())),
                             return_exceptions=True)
        from snowpea_core.tools.host_tools import HOST_TOOLS

        with contextlib.suppress(ValueError):
            HOST_TOOLS.servers.remove(self.serving_surface)
        with contextlib.suppress(ValueError):
            HOST_TOOLS.role_checks.remove(self.tracked_conn)
        sessions = getattr(self.core, "sessions", None)
        if sessions is not None:
            with contextlib.suppress(ValueError):
                sessions.on_close.remove(self._session_closed)
        self._attached = False

    # -- what others ask -------------------------------------------------------
    def module_busy(self) -> bool:
        """``browser_module`` asks: does any module process run (an update waits)."""
        return any(inst.alive and inst.exe.source == "module"
                   for inst in self.instances.values())

    def running(self, role: str) -> list[Instance]:
        return [inst for inst in self.instances.values() if inst.role == role and inst.alive]

    def instance(self, role: str, key: str | None = None) -> Instance | None:
        return self.instances.get((role, key))

    def serving_surface(self, session: Any) -> str | None:
        """The surface of the core-launched host serving ``session`` (``HOST_TOOLS.servers``)."""
        sessions = getattr(self.core, "sessions", None)
        sid = getattr(session, "id", None)
        if sessions is None or sid is None or sessions.get(sid) is not session:
            return None
        slot = self._served.get(sid)
        inst = self.instances.get(slot) if slot is not None else None
        if inst is None or not inst.alive:
            return None
        return self._live_surface(inst)

    def tracked_conn(self, conn: Any) -> bool | None:
        """``HOST_TOOLS.role_checks``: is ``conn`` the host of a process this
        service launched and still runs (its launch generation, review #3/#9)?
        ``None``: not a connection of this daemon's (another core in a test)."""
        role = getattr(conn, "host_role", None)
        pid = getattr(conn, "launch_pid", None)
        for inst in self.instances.values():
            if inst.alive and inst.role == role and inst.pid == pid and pid is not None:
                return True
        return False

    def instances_info(self) -> list[dict[str, Any]]:
        """``browser.module.status.instances`` (§16.7)."""
        return [
            {"role": inst.role, "state": inst.state, "pid": inst.pid,
             "sessions": len(inst.sessions)}
            for inst in self.instances.values() if inst.alive
        ]

    # -- the host connection of an instance --------------------------------------
    def _live_surface(self, inst: Instance) -> str | None:
        from snowpea_core.tools.host_tools import HOST_TOOLS

        for surface_id, conn in HOST_TOOLS.role_hosts(inst.role, inst.client_id):
            if inst.role == "agents" and getattr(conn, "browser_profile_key", None) != inst.key:
                continue
            if inst.pid is None or getattr(conn, "launch_pid", None) != inst.pid:
                # Another launch's host (an older generation, an orphan): never.
                continue
            if HOST_TOOLS.tool_on(surface_id, READY_TOOL[inst.role]) is None:
                continue
            return surface_id
        return None

    # -- launch --------------------------------------------------------------------
    def _lock(self, slot: tuple[str, str | None]) -> asyncio.Lock:
        lock = self._locks.get(slot)
        if lock is None:
            lock = self._locks[slot] = asyncio.Lock()
        return lock

    def _check_role_enabled(self, role: str) -> None:
        if role != "jarvis":
            return
        provider = getattr(getattr(self.core.settings.jarvis, "browser", None), "provider",
                           "auto")
        if provider == "off":
            raise BrowserUnavailable("off", "the Jarvis browser is off (jarvis.browser.provider)")
        if provider == "chromium":
            # §7.6 (WP7): the person chose Playwright Chromium for Jarvis's work.
            raise BrowserUnavailable("chromium", "jarvis.browser.provider is chromium")

    async def ensure(self, role: str, key: str | None = None, *,
                     session_id: str | None = None) -> str:
        """The surface id of a ready host of ``role`` (and ``key``), launching it if needed."""
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r}")
        if role == "jarvis":
            key = None
        elif not valid_key(key):
            raise BrowserUnavailable("bad_path", f"not a profile key: {key!r}")
        if self._closing:
            raise BrowserUnavailable("unavailable", "the daemon is stopping")
        slot = (role, key)
        async with self._lock(slot):
            # Review #1: "off" holds for a running instance too.
            self._check_role_enabled(role)
            inst = self.instances.get(slot)
            if inst is not None and inst.alive and inst.state == "ready":
                surface = self._live_surface(inst) or await self._wait_ready(inst)
                if surface is not None:
                    inst.surface = surface
                    inst.last_used = self.clock()
                    if session_id:
                        inst.sessions.add(session_id)
                        self._served[session_id] = slot
                    return surface
                # The process lives but its host never came back: replace it.
                await self.stop_instance(inst, reason="host_lost")
            elif inst is not None and inst.alive:
                # Still starting or stopping (not through this lock): finish the stop.
                await self.stop_instance(inst, reason=inst.reason or "replaced")
            # Review #9: a process an earlier run of this daemon left behind is
            # never adopted (it is not counted, idled or stopped by this run);
            # its profile lock makes this launch profile_busy instead.
            if slot in self.failed:
                raise BrowserUnavailable("failed", self.failed[slot])
            reserved = False
            if role == "agents":
                cap = int(self.core.settings.browser.agents.maxSessions)
                # Launches of other keys in flight count too (no await in between).
                up = [i for i in self.running("agents") if i.state != "starting"]
                if len(up) + self._reserved >= cap:
                    raise BrowserUnavailable(
                        "agents_busy", f"{cap} sessions already use the snowpea browser "
                        "(browser.agents.maxSessions)")
                self._reserved += 1
                reserved = True
            try:
                exe = discover(self.core, role)
                inst = await self._launch(role, key, exe)
            finally:
                if reserved:
                    self._reserved -= 1
            if session_id:
                inst.sessions.add(session_id)
                self._served[session_id] = slot
            assert inst.surface is not None
            return inst.surface

    async def _launch(self, role: str, key: str | None, exe: Executable) -> Instance:
        home = Path(self.core.paths.home)
        profile = ensure_profile(home, role, key)
        holder = profile_lock_holder(profile)
        if holder is not None:
            raise BrowserUnavailable(
                "profile_busy", f"another process ({holder}) holds this browser profile")
        client_id = client_id_for(role, key)
        exe = Executable(check_executable(exe.path), exe.source, exe.version, exe.roles)
        nonce = browser_nonce.new_nonce()
        host_token = browser_nonce.new_host_token()
        argv = launch_argv(exe.path, role, profile, client_id)
        env = launch_env(home, nonce, host_token)
        kwargs: dict[str, Any] = {}
        if os.name != "nt":
            kwargs["start_new_session"] = True
        else:  # pragma: no cover - Windows
            import subprocess

            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        inst = Instance(role=role, key=key, client_id=client_id, profile=profile, exe=exe)
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL, env=env, cwd=str(profile.parent), **kwargs)
        except OSError as exc:
            self._report_launch(exe, ok=False)
            raise BrowserUnavailable("launch_failed", f"could not start the browser: {exc}") \
                from exc
        inst.proc = proc
        inst.started_at = inst.last_used = self.clock()
        try:
            browser_nonce.record(home, nonce, role=role, pid=proc.pid, client_id=client_id,
                                 profile_key=key, host_token=host_token)
        except Exception as exc:  # noqa: BLE001 - no record: the host could never be granted
            await self._kill(inst)
            self._report_launch(exe, ok=False)
            raise BrowserUnavailable("launch_failed", f"could not record the launch: {exc}") \
                from exc
        del nonce
        self.instances[(role, key)] = inst
        inst.watcher = asyncio.ensure_future(self._watch(inst))
        self._ensure_reaper()
        self._record(inst, "launched")
        await self._announce(inst)
        surface = await self._wait_ready(inst)
        if surface is None:
            gone = not inst.alive
            reason = "exited before it connected" if gone else "did not connect in time"
            inst.reason = reason
            if not gone:
                await self.stop_instance(inst, reason="not_ready")
            self._report_launch(exe, ok=False)
            self._record(inst, "failed", reason=reason)
            raise BrowserUnavailable("not_ready", f"the snowpea browser {reason}")
        inst.surface = surface
        # A revoked vault login's sites this profile still has to forget: done
        # before the browser is ready for anything; when it cannot be done, the
        # browser is not handed out (review round 2) and the next start retries.
        from snowpea_core.jarvis import vault_cleanup

        try:
            cleaned = await vault_cleanup.on_instance_ready(self.core, inst)
        except Exception:  # noqa: BLE001 - not done: kept owed
            log.warning("the pending logout of a revoked login failed", exc_info=True)
            cleaned = False
        if not cleaned:
            inst.reason = "logout_pending"
            await self.stop_instance(inst, reason="logout_pending")
            self._record(inst, "failed", reason="logout_pending")
            raise BrowserUnavailable(
                "logout_pending", "this browser profile still has to forget a revoked "
                "login's sites and could not; it is not used until that works")
        inst.state = "ready"
        inst.reason = None
        self._report_launch(exe, ok=True)
        self._record(inst, "ready")
        await self._announce(inst)
        return inst

    async def _wait_ready(self, inst: Instance) -> str | None:
        deadline = self.clock() + self.ready_timeout
        while True:
            surface = self._live_surface(inst)
            if surface is not None:
                return surface
            if not inst.alive or self.clock() >= deadline:
                return None
            await asyncio.sleep(0.05)

    def _report_launch(self, exe: Executable, *, ok: bool) -> None:
        if exe.source != "module":
            return
        try:
            browser_module.service_of(self.core).report_launch(ok=ok)
        except Exception:  # noqa: BLE001 - the module's record never fails a launch
            log.debug("browser module report_launch failed", exc_info=True)

    # -- watching and stopping -------------------------------------------------------
    async def _watch(self, inst: Instance) -> None:
        proc = inst.proc
        try:
            await proc.wait()
        except asyncio.CancelledError:
            return
        self._sweep_group(proc)
        with contextlib.suppress(Exception):
            browser_nonce.revoke(Path(self.core.paths.home), pid=proc.pid)
        self._revoke_connections(proc.pid)
        slot = (inst.role, inst.key)
        if self.instances.get(slot) is inst:
            del self.instances[slot]
        for sid in list(inst.sessions):
            if self._served.get(sid) == slot:
                self._served.pop(sid, None)
        if inst.stop_requested:
            inst.state = "stopped"
            self._record(inst, "stopped", reason=inst.reason)
        else:
            now = self.clock()
            crashes = [t for t in self._crashes.get(slot, []) if now - t < CRASH_WINDOW_SEC]
            crashes.append(now)
            self._crashes[slot] = crashes
            if len(crashes) >= 2:
                inst.state = "failed"
                inst.reason = "crashed twice in 10 minutes"
                self.failed[slot] = ("the snowpea browser crashed twice in 10 minutes; "
                                     "start it again from Settings or restart snowpea")
            else:
                inst.state = "crashed"
                inst.reason = f"exited with code {proc.returncode}"
            self._record(inst, inst.state, reason=inst.reason)
        await self._announce(inst)
        if inst.exe.source == "module" and not self.module_busy():
            await self._module_stopped()

    def _revoke_connections(self, pid: int) -> None:
        """The launch generation ended: its hosts lose the role and are closed."""
        from snowpea_core.tools.host_tools import HOST_TOOLS, REVOKED_ROLE

        conns = [c for role in ROLES for _s, c in HOST_TOOLS.role_hosts(role)]
        clients = getattr(getattr(self.core, "hub", None), "clients", None)
        with contextlib.suppress(Exception):
            conns += list(clients()) if callable(clients) else []
        for conn in conns:
            if getattr(conn, "launch_pid", None) != pid:
                continue
            if getattr(conn, "host_role", None) not in ROLES:
                continue
            conn.host_role = REVOKED_ROLE
            close = getattr(conn, "close", None)
            if close is not None and not getattr(conn, "closed", False):
                task = asyncio.ensure_future(close())
                task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

    async def _module_stopped(self) -> None:
        """The last module process is gone: a staged update may switch now (§16.5)."""
        try:
            await asyncio.to_thread(browser_module.service_of(self.core).processes_stopped)
        except Exception:  # noqa: BLE001 - the switch is retried at the next start
            log.debug("browser module processes_stopped failed", exc_info=True)

    @staticmethod
    def _sweep_group(proc: Any) -> None:
        """Nothing the stopped child started may outlive it (its own group).

        Review #8: after the leader was reaped its number may be reused, so
        the group is signalled only while a member of it is seen (Linux
        ``/proc``: a process group id is not handed out while a member
        lives).  Where that cannot be seen (macOS), nothing is sent after
        the leader's exit; the stop itself signals the group while the
        leader still runs.  Windows: ``taskkill /T`` while the leader runs.
        """
        if os.name == "nt" or proc is None:  # pragma: no cover - Windows: taskkill /T
            return
        if group_members(proc.pid):
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)

    async def _kill(self, inst: Instance) -> None:
        proc = inst.proc
        if proc is None:
            return
        inst.stop_requested = True
        if os.name == "nt":  # pragma: no cover - Windows
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    __import__("subprocess").run,
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True, timeout=10, check=False)
        else:
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=10)

    async def stop_instance(self, inst: Instance, *, reason: str = "stopped") -> None:
        """SIGTERM to the instance's group, SIGKILL after the grace (§7.2)."""
        proc = inst.proc
        if proc is None or proc.returncode is not None:
            if inst.watcher is not None:
                with contextlib.suppress(BaseException):
                    await inst.watcher
            return
        inst.stop_requested = True
        inst.reason = reason
        inst.state = "stopping"
        if os.name == "nt":  # pragma: no cover - Windows
            # Review #8: the whole tree while the leader still runs (taskkill
            # walks it by the leader's pid); no Job Object yet (documented).
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    __import__("subprocess").run,
                    ["taskkill", "/T", "/PID", str(proc.pid)],
                    capture_output=True, timeout=10, check=False)
        else:
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=self.stop_grace)
        except TimeoutError:
            await self._kill(inst)
        if inst.watcher is not None:
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(asyncio.shield(inst.watcher), timeout=10)
        await self._wait_group_gone(proc.pid)

    async def _wait_group_gone(self, pgid: int, timeout: float = 5.0) -> bool:
        """Review #8: success only once no member of the group is left (Linux)."""
        if os.name == "nt":  # pragma: no cover - Windows
            return True
        for _ in range(int(timeout / 0.05)):
            if not group_members(pgid):
                return True
            await asyncio.sleep(0.05)
        log.warning("browser process group %s still has members after the stop", pgid)
        return False

    async def stop(self, role: str, key: str | None = None, *, reason: str = "stopped") -> bool:
        inst = self.instances.get((role, None if role == "jarvis" else key))
        if inst is None:
            return False
        await self.stop_instance(inst, reason=reason)
        return True

    def reset_failed(self, role: str, key: str | None = None) -> None:
        slot = (role, None if role == "jarvis" else key)
        self.failed.pop(slot, None)
        self._crashes.pop(slot, None)

    # -- idle -------------------------------------------------------------------------
    def _jarvis_sessions_open(self) -> bool:
        from snowpea_core.tools.host_tools import JARVIS_BROWSER_ALIAS

        sessions = getattr(self.core, "sessions", None)
        if sessions is None:
            return False
        return any(
            getattr(s, "origin_surface", None) == "jarvis"
            and getattr(s, "host_tools_from", None) == JARVIS_BROWSER_ALIAS
            and getattr(s, "closed_at", None) is None
            for s in sessions.all()
        )

    async def reap_idle(self) -> list[Instance]:
        """Stop the instances idle past their limit; returns them."""
        now = self.clock()
        stopped: list[Instance] = []
        for inst in list(self.instances.values()):
            if not inst.alive or inst.state != "ready" or inst.active:
                continue
            if inst.role == "jarvis":
                if self._jarvis_sessions_open():
                    inst.last_used = now
                    continue
                limit = float(self.core.settings.jarvis.browser.idleMinutes) * 60
            else:
                limit = float(self.core.settings.browser.agents.sessionIdleMinutes) * 60
            if now - inst.last_used < limit:
                continue
            async with self._lock((inst.role, inst.key)):
                # A call may have used it while this waited for the lock.
                if inst.alive and not inst.active and self.clock() - inst.last_used >= limit:
                    await self.stop_instance(inst, reason="idle")
                    stopped.append(inst)
        return stopped

    async def _reap_loop(self) -> None:
        while not self._closing:
            await asyncio.sleep(self.reap_interval)
            try:
                await self.reap_idle()
                await self.retry_clears()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the reaper keeps going
                log.warning("browser idle check failed", exc_info=True)

    def touch(self, role: str, key: str | None) -> None:
        inst = self.instances.get((role, None if role == "jarvis" else key))
        if inst is not None:
            inst.last_used = self.clock()

    @contextlib.contextmanager
    def lease(self, role: str, key: str | None) -> Any:
        """Held through one forwarded call (and any approval it waits on)."""
        inst = self.instances.get((role, None if role == "jarvis" else key))
        if inst is not None:
            inst.active += 1
            inst.last_used = self.clock()
        try:
            yield inst
        finally:
            if inst is not None:
                inst.active = max(0, inst.active - 1)
                inst.last_used = self.clock()

    # -- sessions ---------------------------------------------------------------------
    async def _session_closed(self, session_id: str) -> None:
        """``host.session.end {sessionId}`` to the agents process that served it (B10)."""
        slot = self._served.pop(session_id, None)
        if slot is None or slot[0] != "agents":
            return
        inst = self.instances.get(slot)
        if inst is None:
            return
        inst.sessions.discard(session_id)
        surface = self._live_surface(inst) if inst.alive else None
        await self.end_session(surface, session_id)

    async def end_session(self, surface: str | None, session_id: str) -> None:
        from snowpea_core.tools.host_tools import HOST_TOOLS

        conn = HOST_TOOLS.connection(surface) if surface else None
        if conn is None:
            return
        try:
            await conn.notify("host.session.end", {"sessionId": session_id})
        except Exception:  # noqa: BLE001 - a dead host ends its children itself
            log.debug("host.session.end not delivered", exc_info=True)

    async def clear_profile(self, key: str) -> bool:
        """``host.profile.clear``: stop the key's process, then delete its folder.

        Exactly ``$SNOWPEA_HOME/browser/sessions/<key>`` (validated key, not a
        link, a direct child; ``browser_module._guarded_rmtree``).  Returns
        whether a folder was deleted.
        """
        if not valid_key(key):
            raise BrowserUnavailable("bad_path", f"not a profile key: {key!r}")
        home = Path(self.core.paths.home)
        async with self._lock(("agents", key)):
            inst = self.instances.get(("agents", key))
            if inst is not None:
                await self.stop_instance(inst, reason="profile_cleared")
                if inst.alive or (inst.pid is not None and group_members(inst.pid)):
                    _add_pending(home, key)
                    raise BrowserUnavailable(
                        "profile_busy", "the browser of this profile did not stop; "
                        "the profile is deleted once it has")
            # Review #7: a process this run does not track (an orphan of a
            # crashed run) may still hold it: never delete under it.
            holder = profile_lock_holder(sessions_dir(home) / key / "profile")
            if holder is not None:
                _add_pending(home, key)
                raise BrowserUnavailable(
                    "profile_busy", f"{holder} holds this browser profile; it is deleted "
                    "once that ends")
            parent = sessions_dir(home)
            try:
                done = await asyncio.to_thread(
                    browser_module._guarded_rmtree, parent, key, KEY_RE)
            except browser_module.ModuleError as exc:
                raise BrowserUnavailable("bad_path", str(exc)) from exc
            except OSError as exc:
                _add_pending(home, key)
                raise BrowserUnavailable("bad_path", f"could not delete the profile: {exc}") \
                    from exc
            _drop_pending(home, key)
            return done

    async def clear_outcome(self, key: str) -> tuple[str, str | None]:
        """``browser.profile.clear``: ``("cleared" | "busy" | "pending", reason)``.

        ``busy``: a browser still holds the profile (its process did not stop,
        or another process holds the lock); ``pending``: the delete failed for
        another reason.  Both are kept in ``browser/pending-clears.json`` and
        retried until they go.
        """
        try:
            await self.clear_profile(key)
        except BrowserUnavailable as exc:
            if exc.code == "profile_busy":
                return "busy", str(exc)
            if key in _pending(Path(self.core.paths.home)):
                return "pending", str(exc)
            raise
        return "cleared", None

    async def clear_jarvis_profile(self) -> tuple[str, str | None]:
        """``jarvis.browser.clearProfile`` (§7.5 "Reset Jarvis browser").

        Stops the Jarvis instance first (its browser sessions end), closes the
        Playwright fallback's persistent context, then deletes exactly
        ``jarvis/browser/profile`` and ``jarvis/browser/chromium-profile``
        (guarded, never through a link) and the record of its logins.  A
        browser still holding either profile makes it ``busy``: kept and retried.
        """
        home = Path(self.core.paths.home)
        parent = home / "jarvis" / "browser"
        async with self._lock(("jarvis", None)):
            inst = self.instances.get(("jarvis", None))
            if inst is not None:
                await self.stop_instance(inst, reason="profile_cleared")
                if inst.alive or (inst.pid is not None and group_members(inst.pid)):
                    _add_pending(home, JARVIS_PENDING)
                    return "busy", "Jarvis's browser did not stop"
            with contextlib.suppress(Exception):
                from snowpea_core.tools import browser_providers

                chromium = browser_providers.get("local_chromium")
                close = getattr(chromium, "close_profile", None)
                if close is not None:
                    await close(chromium_profile_dir(home))
            for name in JARVIS_PROFILE_NAMES:
                holder = profile_lock_holder(parent / name)
                if holder is not None:
                    _add_pending(home, JARVIS_PENDING)
                    return "busy", f"{holder} holds Jarvis's browser profile"
            try:
                for name in JARVIS_PROFILE_NAMES:
                    await asyncio.to_thread(
                        browser_module._guarded_rmtree, parent, name, JARVIS_PROFILE_RE)
                logins = parent / "logins.json"
                info = None
                with contextlib.suppress(FileNotFoundError):
                    info = os.lstat(logins)
                if info is not None and stat.S_ISREG(info.st_mode):
                    logins.unlink()
            except browser_module.ModuleError as exc:
                raise BrowserUnavailable("bad_path", str(exc)) from exc
            except OSError as exc:
                _add_pending(home, JARVIS_PENDING)
                return "pending", f"could not delete Jarvis's browser profile: {exc}"
            _drop_pending(home, JARVIS_PENDING)
            self.reset_failed("jarvis")
            return "cleared", None

    def _retry_clears_soon(self) -> None:
        with contextlib.suppress(RuntimeError):
            task = asyncio.get_running_loop().create_task(self.retry_clears())
            task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

    async def retry_clears(self) -> list[str]:
        """Clears that could not finish (``browser/pending-clears.json``): again."""
        done: list[str] = []
        for key in _pending(Path(self.core.paths.home)):
            if key == JARVIS_PENDING:
                try:
                    state, _reason = await self.clear_jarvis_profile()
                except BrowserUnavailable:
                    continue
                if state == "cleared":
                    done.append(key)
                continue
            try:
                await self.clear_profile(key)
            except BrowserUnavailable:
                continue
            done.append(key)
        return done

    # -- status, events, records ----------------------------------------------------------
    def jarvis_status(self, *, with_size: bool = True) -> dict[str, Any]:
        """``jarvis.browser.status`` (§11)."""
        home = Path(self.core.paths.home)
        inst = self.instances.get(("jarvis", None))
        profile = profile_dir(home, "jarvis", None)
        out: dict[str, Any] = {"provider": "none", "state": "stopped",
                               "profile": {"path": str(profile), "sizeMB": 0.0}, "logins": []}
        if with_size and profile.is_dir() and not profile.is_symlink():
            out["profile"]["sizeMB"] = _size_mb(profile)
        with contextlib.suppress(Exception):
            from snowpea_core.jarvis.login_handoff import read_logins

            # M90 §9.2 (WP8): the sites a finished hand-off logged in to.
            out["logins"] = [{"origin": r["origin"], "at": r.get("at")}
                             for r in read_logins(home)]
        if inst is not None:
            out.update(provider="snowpea", state=inst.state, pid=inst.pid if inst.alive else None,
                       version=inst.exe.version, source=inst.exe.source)
            if inst.reason:
                out["reason"] = inst.reason
            return out
        if ("jarvis", None) in self.failed:
            out.update(state="failed", reason=self.failed[("jarvis", None)])
            return out
        try:
            self._check_role_enabled("jarvis")
            exe = discover(self.core, "jarvis")
        except BrowserUnavailable as exc:
            out.update(state="unavailable", reason=exc.code)
        else:
            out.update(provider="snowpea", version=exe.version, source=exe.source)
        return out

    async def _announce(self, inst: Instance) -> None:
        hub = getattr(self.core, "hub", None)
        if hub is None:
            return
        payload: dict[str, Any] = {"state": inst.state}
        if inst.alive and inst.pid is not None:
            payload["pid"] = inst.pid
        if inst.reason:
            payload["reason"] = inst.reason
        if inst.role == "jarvis":
            method = "jarvis.browser.state"
            payload["provider"] = "snowpea"
        else:
            method = "browser.agents.state"
            payload["profileKey"] = inst.key
            payload["running"] = len(self.running("agents"))
        try:
            await hub.notify(method, payload)
        except Exception:  # noqa: BLE001 - a dead socket never fails a launch
            log.debug("%s not delivered", method, exc_info=True)

    def _record(self, inst: Instance, action: str, *, reason: str | None = None) -> None:
        """``logs/browser-module.jsonl`` for both roles; Jarvis's ledger for jarvis."""
        home = Path(self.core.paths.home)
        with contextlib.suppress(Exception):
            browser_module.write_log(
                browser_module.Layout(home), f"instance_{action}", role=inst.role,
                key=inst.key, pid=inst.pid, source=inst.exe.source, version=inst.exe.version,
                reason=reason)
        if inst.role != "jarvis":
            return
        try:
            from snowpea_core.jarvis.delegation import engine_for

            engine_for(self.core).ledger.record_browser(
                action, pid=inst.pid, reason=reason, version=inst.exe.version,
                source=inst.exe.source)
        except Exception:  # noqa: BLE001 - the ledger never fails a launch
            log.debug("jarvis ledger browser line failed", exc_info=True)


def service_of(core: Any) -> AgentBrowserService:
    found = getattr(core, "browser_agents", None)
    if not isinstance(found, AgentBrowserService):
        found = AgentBrowserService(core)
        core.browser_agents = found
    return found


# ---------------------------------------------------------------------------
# which instance a session uses
# ---------------------------------------------------------------------------


def jarvis_worker(core: Any, session: Any) -> bool:
    """A session whose browsing is Jarvis's (§7.8.9): a Jarvis task worker, or
    Jarvis's own session and the sub-agents below it."""
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE
    from snowpea_core.tools.host_tools import root_session

    root = root_session(core, session) or session
    if getattr(root, "origin_surface", None) == TASK_WORKER_SURFACE:
        return True
    jarvis = getattr(core, "jarvis", None)
    try:
        return bool(jarvis is not None and jarvis.in_jarvis_family(session))
    except Exception:  # noqa: BLE001 - unknown: not Jarvis's
        return False


def _turn_job(root: Any) -> str | None:
    """The job a scheduler turn of ``root`` runs now (a routine inside a named
    agent's live session, review #4)."""
    turn = getattr(root, "current_turn", None)
    jobs = getattr(root, "scheduler_job_ids", None) or {}
    return str(jobs[turn]) if turn and turn in jobs else None


async def profile_key_for(core: Any, session: Any) -> str:
    """The session's profile key (§7.8.9, review #4).

    A routine's run: ``job-<id>``, also when the routine runs inside a named
    agent's session (so it never shares the agent's interactive profile).
    Otherwise the ROOT session's id; a parent no longer in memory is read
    from the store, so a restored child keeps its root's key.
    """
    sessions = getattr(core, "sessions", None)
    store = getattr(core, "store", None)
    current: Any = session
    seen: set[str] = set()
    while True:
        job = _turn_job(current)
        if job:
            return key_of(f"job-{job}")
        kind = current.get("kind") if isinstance(current, dict) else getattr(current, "kind", None)
        job_id = (current.get("job_id") if isinstance(current, dict)
                  else getattr(current, "job_id", None))
        if kind == "scheduled" and job_id:
            return key_of(f"job-{job_id}")
        ident = str(current.get("id") if isinstance(current, dict) else getattr(current, "id", ""))
        parent = (current.get("parent_session_id") if isinstance(current, dict)
                  else getattr(current, "parent_session_id", None))
        if not parent or parent in seen or len(seen) > 32:
            return key_of(ident)
        seen.add(str(parent))
        found = sessions.get(str(parent)) if sessions is not None else None
        if found is None and store is not None:
            try:
                row = await store.session(str(parent))
            except Exception:  # noqa: BLE001 - an unreadable parent ends the walk
                row = None
            found = dict(row, id=str(parent)) if row else None
        if found is None:
            # The root is gone (deleted): the key stays the child's parent id,
            # never the child's own, so the child does not move to a new profile.
            return key_of(str(parent))
        current = found


# ---------------------------------------------------------------------------
# pending clears, process groups
# ---------------------------------------------------------------------------

PENDING_FILE = "pending-clears.json"
#: The pending-clear entry of Jarvis's profiles (not a profile key: it has an @).
JARVIS_PENDING = "@jarvis"
#: What ``jarvis.browser.clearProfile`` deletes under ``jarvis/browser``.
JARVIS_PROFILE_NAMES = ("profile", "chromium-profile")
JARVIS_PROFILE_RE = re.compile(r"^(profile|chromium-profile)$")


def _pending_path(home: Path) -> Path:
    return Path(home) / "browser" / PENDING_FILE


def _pending(home: Path) -> list[str]:
    path = _pending_path(home)
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 256 * 1024:
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, list):
        return []
    return [k for k in keys if valid_key(k) or k == JARVIS_PENDING]


def _write_pending(home: Path, keys: list[str]) -> None:
    path = _pending_path(home)
    folder = path.parent
    if folder.is_symlink():
        return
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = folder / f".{PENDING_FILE}.{os.getpid()}.tmp"
    with contextlib.suppress(FileNotFoundError):
        if os.path.islink(tmp):
            return
    tmp.write_text(json.dumps({"keys": sorted(set(keys))}), encoding="utf-8")
    os.replace(tmp, path)


def _add_pending(home: Path, key: str) -> None:
    with contextlib.suppress(OSError):
        _write_pending(home, [*_pending(home), key])


def _drop_pending(home: Path, key: str) -> None:
    keys = _pending(home)
    if key in keys:
        with contextlib.suppress(OSError):
            _write_pending(home, [k for k in keys if k != key])


def group_members(pgid: int) -> list[int]:
    """Live processes in process group ``pgid`` (Linux ``/proc``; elsewhere ``[]``)."""
    proc = Path("/proc")
    if not sys.platform.startswith("linux") or not proc.is_dir():
        return []
    found: list[int] = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "stat").read_text()
        except OSError:
            continue
        tail = raw[raw.rfind(")") + 2:].split()
        # state, ppid, pgrp: a zombie (Z) is gone already.
        if len(tail) > 2 and tail[2] == str(pgid) and tail[0] != "Z":
            found.append(int(entry.name))
    return found


__all__ = [
    "AGENTS_CLIENT_PREFIX",
    "FORWARDED_TOOLS",
    "JARVIS_CLIENT_ID",
    "KEY_RE",
    "AgentBrowserService",
    "BrowserUnavailable",
    "Executable",
    "Instance",
    "check_executable",
    "client_id_for",
    "discover",
    "ensure_profile",
    "jarvis_worker",
    "launch_argv",
    "group_members",
    "launch_env",
    "profile_dir",
    "profile_key_for",
    "profile_lock_holder",
    "service_of",
    "valid_key",
]
