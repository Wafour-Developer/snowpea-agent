"""``snowpea-core --stop-unresponsive``: stop a daemon proven wedged, and nothing else.

A desktop app or the browser that finds the daemon of a home alive, holding
the home and silent asks the person whether to force a restart. On a yes it
runs this, which stops that very daemon or refuses:

1. The process is opened *first* (a Linux pidfd, a Windows process handle),
   so every later check and the signal itself concern one process: a pid that
   dies and is handed to another program in between cannot be hit.
2. ``daemon.json`` must still name the pid and port the person was shown,
   and must not be an update in progress (``restarting``).
3. The home lock must be held, and held by that process: on Linux the kernel's
   lock table (``/proc/locks``) is asked, not the pid text in ``daemon.lock``,
   which any process of the user could rewrite.
4. The process must be a snowpea core of this home (its command line or
   environment names the home) run by this user.
5. It must fail a fresh ``/health`` probe *and* an authenticated
   ``system.hello`` (a daemon that answers either is left alone).
6. SIGTERM, then SIGKILL, through the same handle.

Limits, stated rather than hidden:

* Windows has no lock table to ask: the holder is taken from ``daemon.lock``
  (whose lock is held, so its pid is the live holder) and the process is
  checked by image name and user through the handle; its command line is not
  read.
* macOS has no pidfd: the process is checked with ``ps`` (user, start time,
  command), and checked again right before each signal; a pid reused in the
  instant between that check and the signal is not excluded.

Exit codes: :data:`EXIT_STOPPED`, :data:`EXIT_ANSWERING`,
:data:`EXIT_NOT_PROVEN`, :data:`EXIT_FAILED`. One line on stdout says why.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: The daemon is gone (it was stopped, or exited by itself meanwhile).
EXIT_STOPPED = 0
#: It answered: nothing was done.
EXIT_ANSWERING = 10
#: Not proven to be that home's wedged daemon: nothing was done.
EXIT_NOT_PROVEN = 11
#: Proven, but it could not be stopped.
EXIT_FAILED = 12

#: Seconds the probes get before the daemon counts as not answering.
PROBE_TIMEOUT_SEC = 5.0
#: Seconds after SIGTERM, then after SIGKILL.
TERM_WAIT_SEC = 5.0
KILL_WAIT_SEC = 2.0

CORE_NAMES = ("snowpea_core", "snowpea-core")


@dataclass
class Outcome:
    code: int
    message: str


# ---------------------------------------------------------------------------
# process handles
# ---------------------------------------------------------------------------


class Handle:
    """One process, opened once. Subclasses bind every call to that process."""

    pid: int

    def alive(self) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def signal(self, sig: int) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def wait(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.alive():
                return True
            time.sleep(0.1)
        return not self.alive()

    def identity(self) -> tuple[list[str], dict[str, str], int | None] | None:
        """(argv, environment, uid) as far as the platform tells; None when unreadable."""
        return None

    def close(self) -> None:
        return None


class PidfdHandle(Handle):
    """Linux: a pidfd refers to one process for its whole life."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.fd = os.pidfd_open(pid)

    def alive(self) -> bool:
        # A pidfd turns readable when its process exits, reaped or not (a
        # zombie still takes signal 0, so that is not asked).
        return not self.wait(0)

    def wait(self, timeout: float) -> bool:
        import select

        poller = select.poll()
        poller.register(self.fd, select.POLLIN)
        return bool(poller.poll(max(0, int(timeout * 1000))))

    def signal(self, sig: int) -> None:
        with contextlib.suppress(ProcessLookupError):
            signal.pidfd_send_signal(self.fd, sig)

    def identity(self) -> tuple[list[str], dict[str, str], int | None] | None:
        proc = Path(f"/proc/{self.pid}")
        try:
            raw_argv = proc.joinpath("cmdline").read_bytes().decode(errors="replace")
            argv = [part for part in raw_argv.split("\0") if part]
            raw_env = proc.joinpath("environ").read_bytes().decode(errors="replace").split("\0")
            uid = proc.stat().st_uid
        except OSError:
            return None
        env = dict(item.split("=", 1) for item in raw_env if "=" in item)
        # Read through the pid: only meaningful if the pidfd's process is the
        # one that was there (a live process keeps its pid).
        if not self.alive():
            return None
        return argv, env, uid

    def close(self) -> None:
        with contextlib.suppress(OSError):
            os.close(self.fd)


class PsHandle(Handle):
    """macOS (and other POSIX without pidfd): ``ps`` checks, repeated before each signal."""

    def __init__(self, pid: int, run: Callable[[list[str]], str] | None = None) -> None:
        self.pid = pid
        self._run = run or _ps
        self._fingerprint = self._look()

    def _look(self) -> tuple[str, str, str] | None:
        out = self._run(
            ["ps", "-o", "uid=", "-o", "lstart=", "-o", "command=", "-p", str(self.pid)]
        )
        line = out.strip()
        if not line:
            return None
        uid, _, rest = line.partition(" ")
        # lstart is five fields ("Mon Dec  8 10:00:00 2026").
        fields = rest.split()
        return uid, " ".join(fields[:5]), " ".join(fields[5:])

    def alive(self) -> bool:
        return self._fingerprint is not None and self._look() == self._fingerprint

    def signal(self, sig: int) -> None:
        # Checked right before: the same user, start time and command line.
        if not self.alive():
            return
        with contextlib.suppress(ProcessLookupError):
            os.kill(self.pid, sig)

    def identity(self) -> tuple[list[str], dict[str, str], int | None] | None:
        if self._fingerprint is None:
            return None
        uid, _, command = self._fingerprint
        try:
            return command.split(), {}, int(uid)
        except ValueError:
            return None


def _ps(argv: list[str]) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class WindowsHandle(Handle):  # pragma: no cover - exercised on Windows only
    """Windows: one process handle for the checks and TerminateProcess."""

    PROCESS_TERMINATE = 0x0001
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    SYNCHRONIZE = 0x00100000
    WAIT_TIMEOUT = 258

    def __init__(self, pid: int) -> None:
        import ctypes
        import ctypes.wintypes

        self.pid = pid
        self._ctypes = ctypes
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        self._k32.OpenProcess.restype = ctypes.wintypes.HANDLE
        self.handle = self._k32.OpenProcess(
            self.PROCESS_TERMINATE | self.PROCESS_QUERY_LIMITED_INFORMATION | self.SYNCHRONIZE,
            False,
            pid,
        )
        if not self.handle:
            raise OSError(ctypes.get_last_error(), f"OpenProcess({pid}) failed")  # type: ignore[attr-defined]

    def alive(self) -> bool:
        return self._k32.WaitForSingleObject(self.handle, 0) == self.WAIT_TIMEOUT

    def signal(self, sig: int) -> None:
        # No signals: the process is ended outright, through this handle.
        self._k32.TerminateProcess(self.handle, 1)

    def wait(self, timeout: float) -> bool:
        return self._k32.WaitForSingleObject(self.handle, int(timeout * 1000)) != self.WAIT_TIMEOUT

    def image(self) -> str:
        ctypes = self._ctypes
        size = ctypes.wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if not self._k32.QueryFullProcessImageNameW(self.handle, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value

    def same_user(self) -> bool:
        """The process runs as this user (its token's SID equals ours)."""
        ctypes = self._ctypes
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        TOKEN_QUERY = 0x0008
        TOKEN_USER = 1

        def sid_of(process_handle: object) -> bytes | None:
            token = ctypes.wintypes.HANDLE()
            if not advapi.OpenProcessToken(process_handle, TOKEN_QUERY, ctypes.byref(token)):
                return None
            try:
                need = ctypes.wintypes.DWORD()
                advapi.GetTokenInformation(token, TOKEN_USER, None, 0, ctypes.byref(need))
                buf = ctypes.create_string_buffer(need.value)
                if not advapi.GetTokenInformation(token, TOKEN_USER, buf, need, ctypes.byref(need)):
                    return None
                psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
                length = advapi.GetLengthSid(ctypes.c_void_p(psid))
                return ctypes.string_at(psid, length)
            finally:
                self._k32.CloseHandle(token)

        self._k32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
        mine = sid_of(self._k32.GetCurrentProcess())
        theirs = sid_of(self.handle)
        return mine is not None and mine == theirs

    def identity(self) -> tuple[list[str], dict[str, str], int | None] | None:
        image = self.image()
        if not image or not self.same_user():
            return None
        return [image], {}, None

    def close(self) -> None:
        self._k32.CloseHandle(self.handle)


def open_handle(pid: int) -> Handle:
    if sys.platform == "win32":
        return WindowsHandle(pid)
    if hasattr(os, "pidfd_open") and sys.platform.startswith("linux"):
        return PidfdHandle(pid)
    return PsHandle(pid)


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


def lock_holders_linux(lock_path: Path, locks_text: str | None = None) -> set[int]:
    """Pids the kernel lists as holding a lock on ``lock_path`` (``/proc/locks``)."""
    try:
        st = lock_path.stat()
        text = locks_text if locks_text is not None else Path("/proc/locks").read_text()
    except OSError:
        return set()
    wanted = (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino)
    holders: set[int] = set()
    for line in text.splitlines():
        parts = line.split()
        # "1: FLOCK  ADVISORY  WRITE 1234 08:02:5678 0 EOF" (blocked waiters carry "->").
        if len(parts) < 6 or "->" in parts[1]:
            continue
        try:
            pid = int(parts[4])
            major, minor, inode = parts[5].split(":")
            key = (int(major, 16), int(minor, 16), int(inode))
        except ValueError:
            continue
        if key == wanted:
            holders.add(pid)
    return holders


def lock_text_pid(home: Path) -> int | None:
    try:
        raw = (home / "daemon.lock").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        return int(raw.strip("\0 \r\n")[:32].strip())
    except ValueError:
        return None


def is_core_of(argv: list[str], env: dict[str, str], home: Path) -> bool:
    """A snowpea core whose command line (or environment) names ``home``."""
    if sys.platform == "win32":
        name = Path(argv[0]).name.lower() if argv else ""
        return name in {"python.exe", "pythonw.exe", "snowpea-core.exe"}
    joined = " ".join(argv)
    if not any(name in joined for name in CORE_NAMES):
        return False
    resolved = _resolve(home)
    for flag in ("--home", "--state-dir"):
        for index, item in enumerate(argv):
            value = None
            if item == flag and index + 1 < len(argv):
                value = argv[index + 1]
            elif item.startswith(flag + "="):
                value = item.split("=", 1)[1]
            if value is not None and _resolve(Path(value)) == resolved:
                return True
    from_env = env.get("SNOWPEA_HOME")
    return from_env is not None and from_env != "" and _resolve(Path(from_env)) == resolved


def _resolve(path: Path) -> Path:
    try:
        return path.expanduser().resolve()
    except OSError:
        return path


async def _answers(port: int, token: str, timeout: float) -> bool:
    """True when ``/health`` *and* an authenticated ``system.hello`` succeed in time."""
    from snowpea_core.cli.daemon_client import DaemonClient, DaemonInfo, health_ok

    if not await health_ok(port, timeout=timeout):
        return False
    client = DaemonClient(
        DaemonInfo(port=port, pid=0, token=token), client_version="snowpea-core stop-unresponsive"
    )
    try:
        await asyncio.wait_for(client.connect(), timeout=timeout)
    except Exception:
        return False
    finally:
        with contextlib.suppress(Exception):
            await client.close()
    return True


# ---------------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------------


def stop_unresponsive(
    home: Path,
    pid: int,
    port: int,
    *,
    probe_timeout: float = PROBE_TIMEOUT_SEC,
    opener: Callable[[int], Handle] = open_handle,
    answers: Callable[[int, str, float], bool] | None = None,
    holders: Callable[[Path], set[int] | None] | None = None,
) -> Outcome:
    from snowpea_core.cli.daemon_client import read_daemon_json
    from snowpea_core.server.home_lock import home_is_locked

    home = _resolve(home)
    if pid <= 0 or port <= 0:
        return Outcome(EXIT_NOT_PROVEN, "a pid and a port are needed")
    try:
        handle = opener(pid)
    except (OSError, ValueError) as exc:
        code = EXIT_STOPPED if isinstance(exc, ProcessLookupError) else EXIT_NOT_PROVEN
        return Outcome(code, f"pid {pid}: {exc}")
    try:
        advert = read_daemon_json(home)
        if advert is None or advert.pid != pid or advert.port != port:
            return Outcome(EXIT_NOT_PROVEN, "daemon.json no longer names that daemon")
        if advert.restarting:
            return Outcome(EXIT_NOT_PROVEN, "an update is in progress (restarting)")
        if not home_is_locked(home):
            return Outcome(EXIT_NOT_PROVEN, "nothing holds the home")
        if holders is not None:
            held_by = holders(home)
        elif sys.platform.startswith("linux"):
            held_by = lock_holders_linux(home / "daemon.lock")
        else:
            text = lock_text_pid(home)
            held_by = {text} if text is not None else set()
        if pid not in (held_by or set()):
            return Outcome(EXIT_NOT_PROVEN, f"pid {pid} does not hold {home / 'daemon.lock'}")
        if not handle.alive():
            return Outcome(EXIT_STOPPED, f"pid {pid} is gone")
        identity = handle.identity()
        if identity is None:
            return Outcome(EXIT_NOT_PROVEN, f"pid {pid}: cannot tell what it is")
        argv, env, uid = identity
        if uid is not None and hasattr(os, "getuid") and uid != os.getuid():
            return Outcome(EXIT_NOT_PROVEN, f"pid {pid} belongs to another user")
        if not is_core_of(argv, env, home):
            return Outcome(EXIT_NOT_PROVEN, f"pid {pid} is not a snowpea core of {home}")
        probe = answers or (lambda p, t, s: asyncio.run(_answers(p, t, s)))
        if probe(port, advert.token, probe_timeout):
            return Outcome(EXIT_ANSWERING, f"the daemon (pid {pid}) answers; left alone")
        # Still the same process, still the holder, after the probe.
        if not handle.alive():
            return Outcome(EXIT_STOPPED, f"pid {pid} exited by itself")
        handle.signal(signal.SIGTERM)
        if handle.wait(TERM_WAIT_SEC):
            return Outcome(EXIT_STOPPED, f"stopped the daemon (pid {pid})")
        handle.signal(getattr(signal, "SIGKILL", signal.SIGTERM))
        if handle.wait(KILL_WAIT_SEC):
            return Outcome(EXIT_STOPPED, f"killed the daemon (pid {pid})")
        return Outcome(EXIT_FAILED, f"the daemon (pid {pid}) did not stop")
    finally:
        handle.close()


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="snowpea-core --stop-unresponsive")
    parser.add_argument("--home", required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args(argv)
    outcome = stop_unresponsive(Path(args.home), args.pid, args.port)
    print(f"snowpea-core: {outcome.message}", flush=True)
    return outcome.code
