"""Launch nonces for the browser processes core starts (M90 §7.3, browser B2).

Core starts a browser process (the ``jarvis`` instance, or one ``agents``
process per profile key) with a fresh random nonce in its environment
(``SNOWPEA_LAUNCH_NONCE``, never on the command line).  Its host echoes the
nonce in ``system.hello {hostRole, launchNonce}`` on every connect: after a
reconnect, after a host restart inside the same browser process, and after a
core restart.  So a nonce is valid for the whole life of that one process, not
once:

- It is 256 random bits (:func:`new_nonce`).
- Core records it in ``$SNOWPEA_HOME/browser/launch-nonces.json`` (0600; a
  control file agents may neither read nor write, ``security/control_plane``)
  as its SHA-256 only, with the role, the profile key, the client id and the
  launched process's pid and start time.  The record survives a core restart.
- It is valid only while that exact process (pid AND start time) lives.  Core
  revokes it when it stops the process (:func:`revoke`); a record whose
  process is gone (or whose pid now belongs to another process) is dropped
  when it is next looked at.
- Comparison is in constant time (:func:`hmac.compare_digest` over digests,
  every record compared).
- The nonce is never logged and never put in an event or a result.
- A hello with a valid nonce gets exactly the recorded role (and profile key);
  anything else gets no role: the connection stays a plain person browser.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("snowpea.browser_nonce")

FILE_NAME = "launch-nonces.json"
ROLES = ("jarvis", "agents")
MAX_RECORDS = 64
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")

_LOCK = threading.Lock()


def nonce_file(home: Path) -> Path:
    return Path(home) / "browser" / FILE_NAME


def new_host_token() -> str:
    """A launch's scoped transport token: 32 random bytes, url-safe."""
    return secrets.token_urlsafe(32)


def new_nonce() -> str:
    """32 random bytes, url-safe (43 characters; fits ``HelloParams.launchNonce``)."""
    return secrets.token_urlsafe(32)


def _digest(nonce: str) -> str:
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# process identity: pid + start time
# ---------------------------------------------------------------------------


def _linux_start(pid: int) -> str | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    # The command name is in parentheses and may hold spaces: split after it.
    tail = raw[raw.rfind(")") + 2:].split()
    # Field 22 (starttime) is index 19 after the state field (field 3).
    return tail[19] if len(tail) > 19 else None


def _mac_start(pid: int) -> str | None:  # pragma: no cover - macOS
    try:
        done = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True,
                              text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = done.stdout.strip()
    return text or None


def _windows_start(pid: int) -> str | None:  # pragma: no cover - Windows
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        code = wintypes.DWORD()
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:
            return None  # exited (259 = STILL_ACTIVE)
        created = times[0]
        return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def process_start(pid: int) -> str | None:
    """An opaque start-time token of a live ``pid`` (``None``: not running).

    pid + start time names one process: a pid reused by another process has
    another start time.
    """
    if not isinstance(pid, int) or pid <= 0:
        return None
    if sys.platform.startswith("linux"):
        return _linux_start(pid)
    if sys.platform == "darwin":
        return _mac_start(pid)
    if sys.platform == "win32":
        return _windows_start(pid)
    return None


# ---------------------------------------------------------------------------
# the record file
# ---------------------------------------------------------------------------


def _read(home: Path) -> dict[str, dict[str, Any]]:
    path = nonce_file(home)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(info.st_mode) or info.st_size > 256 * 1024:
        log.warning("ignoring %s: not a regular file or too large", path)
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("ignoring an unreadable %s", path)
        return {}
    found = data.get("nonces") if isinstance(data, dict) else None
    if not isinstance(found, dict):
        return {}
    return {k: v for k, v in found.items()
            if isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k) and isinstance(v, dict)}


def _write(home: Path, records: dict[str, dict[str, Any]]) -> None:
    path = nonce_file(home)
    folder = path.parent
    with contextlib.suppress(FileNotFoundError):
        if stat.S_ISLNK(os.lstat(folder).st_mode):
            raise OSError(f"{folder} is a symbolic link")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = folder / f".{FILE_NAME}.{uuid.uuid4().hex}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"nonces": records}, handle, indent=2, sort_keys=True)
    os.replace(tmp, path)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


@dataclass(frozen=True)
class LaunchRecord:
    """What a valid nonce grants: exactly this, nothing more."""

    role: str
    profile_key: str | None
    client_id: str | None
    pid: int
    #: A launch nonce whose rotated successor was used (P3 review): grant it only
    #: while no connection of this launch is live (a host restart).
    superseded: bool = False
    #: SHA-256 of the launch's scoped transport token (``None``: none was given).
    token_sha: str | None = None

    def token_matches(self, token: str | None) -> bool:
        """``token`` is this launch's scoped transport token (constant time)."""
        if not self.token_sha or not isinstance(token, str) or not token:
            return False
        return hmac.compare_digest(self.token_sha, _digest(token))


def record(home: Path, nonce: str, *, role: str, pid: int, client_id: str | None = None,
           profile_key: str | None = None, previous: str | None = None,
           host_token: str | None = None,
           start_of: Callable[[int], str | None] = process_start) -> None:
    """Remember ``nonce`` for the process ``pid`` core just launched with it.

    ``previous`` (P3 review, rotation): ``nonce`` succeeds that one, which stops
    working once ``nonce`` is used; an earlier unused successor of the same
    nonce is replaced (one at a time, so the file stays bounded).

    ``host_token``: the launch's scoped transport token (``SNOWPEA_HOST_TOKEN``),
    kept as its SHA-256 only; a successor carries its launch's token.
    """
    if role not in ROLES:
        raise ValueError(f"unknown host role {role!r}")
    if not NONCE_RE.match(nonce or ""):
        raise ValueError("not a launch nonce")
    started = start_of(pid)
    if started is None:
        raise ValueError(f"process {pid} is not running")
    with _LOCK:
        records = _prune(_read(home), start_of)
        entry: dict[str, Any] = {
            "role": role, "profileKey": profile_key, "clientId": client_id,
            "pid": pid, "start": started, "at": int(time.time()),
        }
        if not previous:
            entry["launch"] = True
        if host_token:
            entry["tokenSha"] = _digest(host_token)
        if previous:
            prev = _digest(previous)
            entry["prev"] = prev
            parent = records.get(prev)
            if parent is not None:
                root = _root_of(prev, parent, records)
                if root:
                    entry["root"] = root
                if parent.get("tokenSha") and "tokenSha" not in entry:
                    entry["tokenSha"] = parent["tokenSha"]
            for key in [k for k, v in records.items() if v.get("prev") == prev]:
                records.pop(key, None)
        records[_digest(nonce)] = entry
        _cap(records)
        _write(home, records)


def _cap(records: dict[str, dict[str, Any]]) -> None:
    """At most :data:`MAX_RECORDS`, the oldest dropped first."""
    if len(records) > MAX_RECORDS:
        for key in sorted(records, key=lambda k: records[k].get("at", 0))[:-MAX_RECORDS]:
            records.pop(key, None)


def _root_of(key: str, rec: dict[str, Any], records: dict[str, dict[str, Any]]) -> str | None:
    """The immutable id (digest) of the launch nonce ``rec`` descends from.

    A launch record is its own root.  A successor carries ``root`` from the
    moment it is recorded (round 2); a record written before that has none and
    is matched to the launch record of the same process (pid + start time).
    """
    if rec.get("launch"):
        return key
    root = rec.get("root")
    if isinstance(root, str) and root:
        return root
    for other, cand in records.items():
        if (cand.get("launch") and cand.get("pid") == rec.get("pid")
                and cand.get("start") == rec.get("start")):
            return other
    return None


def _same_launch(rec: dict[str, Any], root: str | None, launch: dict[str, Any] | None,
                 key: str, records: dict[str, dict[str, Any]]) -> bool:
    """``rec`` (stored under ``key``) belongs to the launch whose root is ``root``."""
    if root is not None and _root_of(key, rec, records) == root:
        return True
    return (launch is not None and rec.get("pid") == launch.get("pid")
            and rec.get("start") == launch.get("start"))


def _prune(records: dict[str, dict[str, Any]],
           start_of: Callable[[int], str | None]) -> dict[str, dict[str, Any]]:
    """Only the records whose exact process (pid + start time) still runs."""
    alive: dict[str, dict[str, Any]] = {}
    for key, rec in records.items():
        pid = rec.get("pid")
        if isinstance(pid, int) and start_of(pid) == rec.get("start") and rec.get("start"):
            alive[key] = rec
    return alive


def verify(home: Path, nonce: str | None, *, client_id: str | None = None,
           start_of: Callable[[int], str | None] = process_start) -> LaunchRecord | None:
    """The role a hello's nonce grants, or ``None`` (a plain host).

    Valid while the launched process lives, for any number of connects.  Every
    record is compared (constant time per comparison, no early exit).

    Read-only (round 2, Medium): checking a nonce never changes the chain, so
    a hello refused by a later check (client id, peer, live connection, scoped
    token) cannot disturb the genuine host's next reconnect.  The rotation is
    :func:`commit`, called once every check passed.  The one write here drops
    a record whose process is gone, which nobody can use any more.
    """
    found = _lookup(home, nonce, start_of, drop_dead=True)
    if found is None:
        return None
    _key, rec = found
    return _grant(rec, client_id)


def _lookup(home: Path, nonce: str | None, start_of: Callable[[int], str | None], *,
            drop_dead: bool = False, records: dict[str, dict[str, Any]] | None = None
            ) -> tuple[str, dict[str, Any]] | None:
    """The live record of ``nonce`` (constant-time over every record)."""
    if not nonce or not isinstance(nonce, str) or not NONCE_RE.match(nonce):
        return None
    digest = _digest(nonce)
    locked = records is None
    if locked:
        _LOCK.acquire()
    try:
        if records is None:
            records = _read(home)
        match: tuple[str, dict[str, Any]] | None = None
        for key, rec in records.items():
            if hmac.compare_digest(key, digest):
                match = (key, rec)
        if match is None:
            return None
        key, rec = match
        pid = rec.get("pid")
        if not isinstance(pid, int) or not rec.get("start") or start_of(pid) != rec["start"]:
            if drop_dead:
                records.pop(key, None)
                with contextlib.suppress(OSError):
                    _write(home, _prune(records, start_of))
            return None
        return key, rec
    finally:
        if locked:
            _LOCK.release()


def _grant(rec: dict[str, Any], client_id: str | None) -> LaunchRecord | None:
    if rec.get("role") not in ROLES:
        return None
    expected = rec.get("clientId")
    if expected and client_id != expected:
        return None
    return LaunchRecord(role=str(rec["role"]), profile_key=rec.get("profileKey"),
                        client_id=expected, pid=int(rec["pid"]),
                        superseded=bool(rec.get("superseded")),
                        token_sha=rec.get("tokenSha") if isinstance(rec.get("tokenSha"), str)
                        else None)


def commit(home: Path, nonce: str, successor: str, *, client_id: str | None = None,
           start_of: Callable[[int], str | None] = process_start) -> LaunchRecord | None:
    """Rotate after a hello passed every check: ``nonce`` is in use, ``successor``
    (handed to that connection only) is its reconnect credential.

    Atomic (one locked read-modify-write).  ``nonce`` is looked up again and
    must still grant the same thing (``None`` otherwise: nothing changed and
    the hello gets no role).  Then, for that launch (round 2, Medium):

    - the launch nonce (root) keeps its immutable id; used again (a host
      restart) it drops every other record of the launch;
    - a successor in use deletes every other non-root record of the launch
      (each one is consumed or an unused sibling) and marks the root
      "superseded" (granted again only while no connection of the launch is
      live: :func:`snowpea_core.server.host_handlers.role_grant`);
    - ``successor`` is recorded with the launch's root, role, client id,
      profile and scoped token.

    So a launch holds at most three records (root, the nonce in use, its
    successor) and never pushes another launch out of :data:`MAX_RECORDS`.
    """
    if not NONCE_RE.match(successor or ""):
        raise ValueError("not a launch nonce")
    with _LOCK:
        records = _prune(_read(home), start_of)
        found = _lookup(home, nonce, start_of, records=records)
        if found is None:
            return None
        key, rec = found
        granted = _grant(rec, client_id)
        if granted is None:
            return None
        root = _root_of(key, rec, records)
        launch = records.get(root) if root else None
        if launch is None and rec.get("launch"):
            launch = rec
        for other in list(records):
            if other in (key, root):
                continue
            if _same_launch(records[other], root, launch or rec, other, records):
                records.pop(other, None)
        if not rec.get("launch"):
            if root and root in records:
                records[root] = {**records[root], "superseded": True}
            records[key] = {k: v for k, v in rec.items() if k != "prev"}
        entry: dict[str, Any] = {
            "role": rec["role"], "profileKey": rec.get("profileKey"),
            "clientId": rec.get("clientId"), "pid": rec["pid"], "start": rec["start"],
            "at": int(time.time()), "prev": key,
        }
        if root:
            entry["root"] = root
        if isinstance(rec.get("tokenSha"), str):
            entry["tokenSha"] = rec["tokenSha"]
        records[_digest(successor)] = entry
        _cap(records)
        _write(home, records)
        return granted


# ---------------------------------------------------------------------------
# which process holds a socket (review #3)
# ---------------------------------------------------------------------------


def _addr_port(text: str) -> int | None:
    try:
        return int(text.rsplit(":", 1)[1], 16)
    except (IndexError, ValueError):
        return None


def _socket_inodes(client_port: int, server_port: int) -> set[str]:
    """Inodes of established TCP sockets from ``client_port`` to ``server_port``."""
    found: set[str] = set()
    for name in ("tcp", "tcp6"):
        try:
            lines = Path(f"/proc/net/{name}").read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 10 or parts[3] != "01":  # 01 = ESTABLISHED
                continue
            if _addr_port(parts[1]) == client_port and _addr_port(parts[2]) == server_port:
                found.add(parts[9])
    return found


def _tree(root: int) -> set[int]:
    """``root`` and every process below it (``/proc/*/stat`` parent links)."""
    children: dict[int, list[int]] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "stat").read_text()
        except OSError:
            continue
        tail = raw[raw.rfind(")") + 2:].split()
        if len(tail) > 1 and tail[1].isdigit():
            children.setdefault(int(tail[1]), []).append(int(entry.name))
    seen = {root}
    todo = [root]
    while todo:
        for child in children.get(todo.pop(), []):
            if child not in seen:
                seen.add(child)
                todo.append(child)
    return seen


def peer_in_tree(root_pid: int, peer: Any, sock: Any) -> bool | None:
    """Whether the TCP connection ``peer`` -> ``sock`` (as the server sees it)
    is held by ``root_pid`` or a process below it.

    ``None`` when this cannot be told: not Linux (macOS and Windows are a
    documented limit: there the nonce alone binds the role), or an
    in-process connection with no socket.  Linux: ``/proc/net/tcp*`` gives
    the socket's inode, ``/proc/<pid>/fd`` who holds it.  Only reads.
    """
    if not sys.platform.startswith("linux") or not Path("/proc/net").is_dir():
        return None
    if not (isinstance(peer, tuple | list) and isinstance(sock, tuple | list)):
        return None
    try:
        client_port, server_port = int(peer[1]), int(sock[1])
    except (IndexError, TypeError, ValueError):
        return None
    inodes = _socket_inodes(client_port, server_port)
    if not inodes:
        return False
    wanted = {f"socket:[{inode}]" for inode in inodes}
    for pid in _tree(root_pid):
        fd_dir = Path(f"/proc/{pid}/fd")
        try:
            names = os.listdir(fd_dir)
        except OSError:
            continue
        for name in names:
            with contextlib.suppress(OSError):
                if os.readlink(fd_dir / name) in wanted:
                    return True
    return False


def revoke(home: Path, *, nonce: str | None = None, pid: int | None = None) -> int:
    """Forget a nonce (or every nonce of ``pid``): core stopped that process."""
    with _LOCK:
        records = _read(home)
        digest = _digest(nonce) if nonce else None
        kept = {k: v for k, v in records.items()
                if not ((digest is not None and hmac.compare_digest(k, digest))
                        or (pid is not None and v.get("pid") == pid))}
        removed = len(records) - len(kept)
        if removed:
            _write(home, kept)
    return removed


def prune(home: Path, start_of: Callable[[int], str | None] = process_start) -> int:
    """Drop the records of processes that are gone (daemon start, periodic)."""
    with _LOCK:
        records = _read(home)
        kept = _prune(records, start_of)
        if len(kept) != len(records):
            _write(home, kept)
        return len(records) - len(kept)


__all__ = [
    "LaunchRecord",
    "new_nonce",
    "nonce_file",
    "peer_in_tree",
    "process_start",
    "prune",
    "record",
    "revoke",
    "verify",
]
