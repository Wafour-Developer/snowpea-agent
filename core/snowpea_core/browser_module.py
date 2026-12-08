"""The headless snowpea browser module core installs itself (M90 §16, WP14).

``snowpea install|update|uninstall browser`` and the ``browser.module.*`` RPCs
all end here, in the daemon, under one lock.  The layout (§16.3)::

    $SNOWPEA_HOME/browser/
      current.json     the module in use: {version, path (exe), dir, sha256, coreRange, ...}
      previous.json    the one before, kept for one rollback
      pending.json     a staged switch: waits until no module process runs, or
                       for the next daemon start (``snowpea update`` stages the
                       module for the core it just installed)
      versions.json    every version folder THIS code created; only these are ever deleted
      rejected.json    versions rolled back after failed first starts; not offered again
      versions/<v>/    extracted archives (0700)
      staging/<job>/   download + extraction in progress, removed when the job ends
      install.lock     one install/update/uninstall at a time

Profiles (``$SNOWPEA_HOME/jarvis/browser/profile``, ``browser/sessions/<key>``)
are never touched here.

Trust: the feed (``latest.json``) and the module history are verified with
the ed25519 key pinned below (copied from the browser's
``update_signing_key.h``), an expired feed is refused, and every archive's
size and SHA-256 must match the signed entry before anything is extracted.

Deletes (owner's standing rule): only folders this code recorded, each by an
exact path built from a validated version or job id, never through a symbolic
link, never by glob, never with ``..``.  See :func:`_guarded_rmtree`.
"""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import hashlib
import json
import logging
import os
import platform as platform_mod
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import uuid
import zipfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from snowpea_core import __version__ as CORE_VERSION

log = logging.getLogger("snowpea.browser_module")

#: The browser team's signed release feed (browser reply §5).
FEED_URL = "https://browser.snowpea.ai/releases/latest.json"
#: ed25519 public keys the feed may be signed with, pinned from the browser's
#: ``chromium/src/snowpea/browser/update/update_signing_key.h`` (SHA-256 of the
#: raw key: 7ceb89aac03f6ed5207ad57ec27bb83d86c10b0690e761a3cf4ecfb3443fb6e7).
#: A rotation ships with a core release that adds the new key here.
PINNED_KEYS: tuple[bytes, ...] = (
    bytes.fromhex("b74892dd6cdf6599fbfdaf151eeed31f27664d8a603f671796aa0f98ead7f040"),
)

MAX_FEED_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
#: Extracted size cap (the module is about 0.5 GB extracted).
MAX_EXTRACTED_BYTES = 3 * 1024 * 1024 * 1024
MAX_ENTRIES = 200_000
MAX_VERSION_JSON_BYTES = 64 * 1024
VERSION_JSON_TIMEOUT_SEC = 20.0
HTTP_TIMEOUT_SEC = 30.0
#: Launch failures right after a switch that roll back to previous.json (§16.5 step 7).
ROLLBACK_AFTER_FAILURES = 2

#: ``154.0.8037.57-39``: the only shape a version folder name may have.
VERSION_RE = re.compile(r"^\d{1,6}\.\d{1,6}\.\d{1,6}\.\d{1,6}-\d{1,6}$")
JOB_RE = re.compile(r"^[0-9a-f]{32}$")
SEMVER_RE = re.compile(r"^(\d{1,6})\.(\d{1,6})\.(\d{1,6})$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")

#: Feed module key -> the executable inside the archive (browser team, 2026-12-08).
TARGET_EXE: dict[str, str] = {
    "linux_x64": "chrome",
    "linux_arm64": "chrome",
    "mac_arm64": "Snowpea.app/Contents/MacOS/Snowpea",
    "mac_x64": "Snowpea.app/Contents/MacOS/Snowpea",
    "win_x64": "chrome.exe",
}
#: Where the module's marker file sits (mac: inside the .app's Resources).
TARGET_MARKER: dict[str, str] = {
    "linux_x64": "snowpea-module.json",
    "linux_arm64": "snowpea-module.json",
    "mac_arm64": "Snowpea.app/Contents/Resources/snowpea-module.json",
    "mac_x64": "Snowpea.app/Contents/Resources/snowpea-module.json",
    "win_x64": "snowpea-module.json",
}
ENTRY_FIELDS = ("name", "url", "size", "sha256", "core_min", "core_max", "protocol_min", "exe")

APPARMOR_TEMPLATE = "snowpea-module-apparmor.template"
APPARMOR_PLACEHOLDER = "@@VERSIONS_DIR@@"
APPARMOR_TARGET = "/etc/apparmor.d/snowpea-browser-module"
#: Characters a versions folder may not contain to be put into the profile:
#: quoting, AppArmor globbing and variables would change what the rule matches.
APPARMOR_UNSAFE_CHARS = frozenset('"\\*?[]{}^@,#\n\r\t\0')

Progress = Callable[[str, int, int], None]


class ModuleError(RuntimeError):
    """An install, update or uninstall that did not happen; ``code`` says why."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.details = details


# ---------------------------------------------------------------------------
# versions
# ---------------------------------------------------------------------------


def semver(text: Any) -> tuple[int, int, int] | None:
    """``"0.2.111"`` -> ``(0, 2, 111)``; a pre-release or build suffix is ignored."""
    if not isinstance(text, str):
        return None
    match = re.match(r"^v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", text.strip())
    return tuple(int(g) for g in match.groups()) if match else None  # type: ignore[return-value]


def module_version_key(text: str) -> tuple[int, ...]:
    """``"154.0.8037.57-39"`` -> ``(154, 0, 8037, 57, 39)`` for ordering."""
    if not VERSION_RE.match(text):
        raise ModuleError("feed_invalid", f"not a module version: {text!r}")
    main, build = text.split("-")
    return (*(int(p) for p in main.split(".")), int(build))


def range_holds(core_min: str, core_max: str, core: str) -> bool:
    low, high, here = semver(core_min), semver(core_max), semver(core)
    return low is not None and high is not None and here is not None and low <= here <= high


def check_compatible(entry: Mapping[str, Any], core_version: str,
                     protocol_version: str) -> tuple[bool, str | None]:
    """Does a module entry (feed or record) fit this core?  ``(ok, reason)``."""
    span = entry.get("coreRange")
    span = span if isinstance(span, list) and len(span) == 2 else [None, None]
    core_min = str(entry.get("core_min") or span[0] or "")
    core_max = str(entry.get("core_max") or span[1] or "")
    if not range_holds(core_min, core_max, core_version):
        return False, "core_range"
    need = semver(str(entry.get("protocol_min") or entry.get("protocolMin") or ""))
    have = semver(protocol_version)
    if need is None or have is None or need > have:
        return False, "protocol"
    return True, None


def protocol_version() -> str:
    from snowpea_core.server.protocol_version import PROTOCOL_VERSION

    return PROTOCOL_VERSION


# ---------------------------------------------------------------------------
# where things are
# ---------------------------------------------------------------------------


def detect_target() -> str:
    """The feed's module key for this machine (``linux_x64``, ``mac_arm64`` ...)."""
    machine = platform_mod.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64" if machine in {
        "x86_64", "amd64"} else machine
    if sys.platform.startswith("linux"):
        osname = "linux"
    elif sys.platform == "darwin":
        osname = "mac"
        if arch == "x64":
            with contextlib.suppress(OSError):
                probe = subprocess.run(["sysctl", "-n", "hw.optional.arm64"],
                                       capture_output=True, text=True, check=False, timeout=5)
                if probe.stdout.strip() == "1":
                    arch = "arm64"
    elif sys.platform == "win32":
        osname = "win"
    else:
        osname = sys.platform
    return f"{osname}_{arch}"


@dataclass(frozen=True)
class Layout:
    """Every path the module code uses, from one ``$SNOWPEA_HOME``."""

    home: Path

    @property
    def root(self) -> Path:
        return self.home / "browser"

    @property
    def versions(self) -> Path:
        return self.root / "versions"

    @property
    def staging(self) -> Path:
        return self.root / "staging"

    @property
    def current(self) -> Path:
        return self.root / "current.json"

    @property
    def previous(self) -> Path:
        return self.root / "previous.json"

    @property
    def pending(self) -> Path:
        return self.root / "pending.json"

    @property
    def created(self) -> Path:
        return self.root / "versions.json"

    @property
    def rejected(self) -> Path:
        return self.root / "rejected.json"

    @property
    def feed_cache(self) -> Path:
        return self.root / "feed-cache.json"

    @property
    def lock(self) -> Path:
        return self.root / "install.lock"

    @property
    def log(self) -> Path:
        return self.home / "logs" / "browser-module.jsonl"

    def version_dir(self, version: str) -> Path:
        if not isinstance(version, str) or not VERSION_RE.match(version):
            raise ModuleError("unsafe_path", f"not a module version: {version!r}")
        return self.versions / version

    def job_dir(self, job_id: str) -> Path:
        if not isinstance(job_id, str) or not JOB_RE.match(job_id):
            raise ModuleError("unsafe_path", f"not a job id: {job_id!r}")
        return self.staging / job_id


def _not_a_link(path: Path) -> None:
    """``path`` (when it exists) is a real directory, not a symbolic link."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ModuleError("unsafe_path", f"{path} is a symbolic link or not a folder")


def _ensure_dirs(layout: Layout) -> None:
    for index, folder in enumerate((layout.root, layout.versions, layout.staging)):
        _not_a_link(folder)
        folder.mkdir(mode=0o700, parents=index == 0, exist_ok=True)
        _not_a_link(folder)


def _guarded_rmtree(parent: Path, name: str, pattern: re.Pattern[str]) -> bool:
    """Delete exactly ``parent/name``: a folder this code made.  Returns whether it existed.

    ``name`` must match ``pattern`` (a version or a job id: no separators, no
    ``..``).  Neither ``parent`` nor the folder may be a symbolic link, and the
    folder's real path must be the direct child of the parent's real path.
    ``shutil.rmtree`` does not follow links inside the folder.
    """
    if (not isinstance(name, str) or not pattern.fullmatch(name) or "/" in name
            or "\\" in name or name in (".", "..") or ".." in name.split(".")):
        raise ModuleError("unsafe_path", f"refusing to delete {name!r}")
    _not_a_link(parent.parent)
    _not_a_link(parent)
    target = parent / name
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode):
        raise ModuleError("unsafe_path", f"{target} is a symbolic link; not deleting it")
    if not stat.S_ISDIR(info.st_mode):
        raise ModuleError("unsafe_path", f"{target} is not a folder; not deleting it")
    real_parent = os.path.realpath(parent)
    real_target = os.path.realpath(target)
    if os.path.dirname(real_target) != real_parent or os.path.basename(real_target) != name:
        raise ModuleError("unsafe_path", f"{target} is not directly inside {parent}")
    shutil.rmtree(target)
    return True


def remove_version_dir(layout: Layout, version: str) -> bool:
    """Delete ``$SNOWPEA_HOME/browser/versions/<version>`` (exact path, guarded)."""
    layout.version_dir(version)  # validates
    return _guarded_rmtree(layout.versions, version, VERSION_RE)


def remove_job_dir(layout: Layout, job_id: str) -> bool:
    """Delete ``$SNOWPEA_HOME/browser/staging/<jobId>`` (exact path, guarded)."""
    layout.job_dir(job_id)  # validates
    return _guarded_rmtree(layout.staging, job_id, JOB_RE)


# ---------------------------------------------------------------------------
# small JSON records
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> Any:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FEED_BYTES:
        log.warning("ignoring %s: not a regular file or too large", path)
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("ignoring unreadable %s", path)
        return None


def _write_json(path: Path, payload: Any) -> None:
    _not_a_link(path.parent)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, path)


def _unlink_record(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        info = os.lstat(path)
        if stat.S_ISDIR(info.st_mode):
            raise ModuleError("unsafe_path", f"{path} is a folder")
        path.unlink()


def read_record(path: Path) -> dict[str, Any] | None:
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("version"), str) \
            or not VERSION_RE.match(data["version"]):
        return None
    return data


def created_versions(layout: Layout) -> list[str]:
    data = _read_json(layout.created)
    found = data.get("created") if isinstance(data, dict) else None
    return [v for v in (found or []) if isinstance(v, str) and VERSION_RE.match(v)]


def _record_created(layout: Layout, version: str) -> None:
    known = created_versions(layout)
    if version not in known:
        known.append(version)
    _write_json(layout.created, {"created": known})


def _forget_created(layout: Layout, version: str) -> None:
    known = [v for v in created_versions(layout) if v != version]
    _write_json(layout.created, {"created": known})


def rejected_versions(layout: Layout) -> list[str]:
    data = _read_json(layout.rejected)
    found = data.get("versions") if isinstance(data, dict) else None
    return [v for v in (found or []) if isinstance(v, str) and VERSION_RE.match(v)]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _iso(when: dt.datetime | None = None) -> str:
    return (when or _now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_log(layout: Layout, action: str, **fields: Any) -> None:
    """One line per install, update, switch, rollback and uninstall."""
    line = {"at": _iso(), "action": action, **fields}
    try:
        layout.log.parent.mkdir(parents=True, exist_ok=True)
        with layout.log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, sort_keys=True) + "\n")
    except OSError:
        log.warning("could not write %s", layout.log, exc_info=True)


@contextlib.contextmanager
def install_lock(layout: Layout) -> Iterator[None]:
    """``install.lock``: one install, update or uninstall at a time (non-blocking)."""
    _ensure_dirs(layout)
    fd = os.open(layout.lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            if os.name == "nt":  # pragma: no cover - Windows
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ModuleError("busy", "another browser module install is running") from exc
        yield
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# the feed
# ---------------------------------------------------------------------------


def _loopback(host: str | None) -> bool:
    return host in {"localhost", "127.0.0.1", "::1"}


def secure_url(url: str) -> bool:
    parsed = urlparse(url)
    return bool(parsed.netloc) and (
        parsed.scheme == "https" or (parsed.scheme == "http" and _loopback(parsed.hostname))
    )


def feed_url(settings: Any) -> str:
    """``browser.module.feed`` (https, or http on loopback; tests) or the real feed."""
    override = getattr(getattr(getattr(settings, "browser", None), "module", None), "feed", None)
    url = str(override).strip() if override else FEED_URL
    if not secure_url(url):
        raise ModuleError("feed_invalid",
                          "browser.module.feed must use https (http only for localhost)")
    return url


def _get_bytes(url: str, cap: int) -> bytes:
    if not secure_url(url):
        raise ModuleError("feed_invalid", f"refusing an insecure URL: {url}")
    chunks: list[bytes] = []
    total = 0
    try:
        with httpx.stream("GET", url, timeout=HTTP_TIMEOUT_SEC, follow_redirects=True,
                          headers={"User-Agent": f"snowpea-agent/{CORE_VERSION}"}) as response:
            _check_redirects(response)
            response.raise_for_status()
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > cap:
                    raise ModuleError("feed_invalid", f"{url} is larger than {cap} bytes")
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise ModuleError("feed_unreachable", f"could not fetch {url}: {exc}") from exc
    return b"".join(chunks)


def _check_redirects(response: httpx.Response) -> None:
    for hop in response.history:
        location = hop.headers.get("location")
        if location and not secure_url(urljoin(str(hop.url), location)):
            raise ModuleError("feed_invalid", "a request was redirected to an insecure URL")
    if not secure_url(str(response.url)):
        raise ModuleError("feed_invalid", "a request was redirected to an insecure URL")


def verify_signature(data: bytes, sig_text: bytes, keys: tuple[bytes, ...] | None = None) -> None:
    """``sig_text`` is base64 of a 64-byte ed25519 signature over exactly ``data``."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        signature = base64.b64decode(sig_text.strip(), validate=True)
    except (ValueError, TypeError) as exc:
        raise ModuleError("bad_signature", "the feed signature is not base64") from exc
    if len(signature) != 64:
        raise ModuleError("bad_signature", "the feed signature is not an ed25519 signature")
    for raw in keys if keys is not None else PINNED_KEYS:
        try:
            Ed25519PublicKey.from_public_bytes(raw).verify(signature, data)
            return
        except InvalidSignature:
            continue
    raise ModuleError("bad_signature", "the feed signature does not verify with core's pinned key")


def _parse_time(value: Any) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)


def fetch_signed(url: str, *, now: dt.datetime | None = None,
                 require_expires: bool = True) -> dict[str, Any]:
    """Fetch ``url`` and ``url.sig``, verify, refuse an expired document."""
    data = _get_bytes(url, MAX_FEED_BYTES)
    sig = _get_bytes(url + ".sig", 4096)
    verify_signature(data, sig)
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ModuleError("feed_invalid", f"{url} is not JSON") from exc
    if not isinstance(doc, dict):
        raise ModuleError("feed_invalid", f"{url} is not a JSON object")
    expires = _parse_time(doc.get("expires"))
    if doc.get("expires") is not None and expires is None:
        raise ModuleError("feed_invalid", f"{url} has an unreadable expires")
    if expires is None and require_expires:
        raise ModuleError("feed_invalid", f"{url} has no expires")
    if expires is not None and (now or _now()) >= expires:
        raise ModuleError("feed_expired", f"the browser feed expired at {doc.get('expires')}",
                          expires=doc.get("expires"))
    return doc


def validate_entry(target: str, entry: Any) -> dict[str, Any]:
    """A feed module entry, checked field by field (B8)."""
    if not isinstance(entry, dict):
        raise ModuleError("feed_invalid", f"module {target} is not an object")
    for name in ENTRY_FIELDS:
        if name not in entry:
            raise ModuleError("feed_invalid", f"module {target} has no {name}")
    size = entry["size"]
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_ARCHIVE_BYTES:
        raise ModuleError("feed_invalid", f"module {target} has an invalid size")
    if not isinstance(entry["sha256"], str) or not SHA_RE.match(entry["sha256"]):
        raise ModuleError("feed_invalid", f"module {target} has an invalid sha256")
    for name in ("core_min", "core_max", "protocol_min"):
        if not isinstance(entry[name], str) or not SEMVER_RE.match(entry[name]):
            raise ModuleError("feed_invalid", f"module {target} has an invalid {name}")
    if entry["exe"] != TARGET_EXE.get(target):
        raise ModuleError("feed_invalid", f"module {target} names exe {entry['exe']!r}")
    if not isinstance(entry["url"], str) or not secure_url(entry["url"]):
        raise ModuleError("feed_invalid", f"module {target} has an insecure url")
    name = entry["name"]
    if not isinstance(name, str) or "/" in name or "\\" in name or name in {"", ".", ".."}:
        raise ModuleError("feed_invalid", f"module {target} has an invalid name")
    return dict(entry)


@dataclass
class Candidate:
    version: str
    target: str
    entry: dict[str, Any]
    compatible: bool
    reason: str | None


def _releases(feed: Mapping[str, Any]) -> list[tuple[str, Any]]:
    version = feed.get("version")
    modules = feed.get("modules")
    if isinstance(version, str) and VERSION_RE.match(version) and isinstance(modules, dict):
        return [(version, modules)]
    return []


def load_history(feed: Mapping[str, Any], *, now: dt.datetime | None = None
                 ) -> list[tuple[str, Any]]:
    url = feed.get("modules_history")
    if not isinstance(url, str) or not url:
        return []
    doc = fetch_signed(url, now=now, require_expires=False)
    if doc.get("schema") != 1 or not isinstance(doc.get("releases"), list):
        raise ModuleError("feed_invalid", "modules-history.json has an unknown shape")
    found: list[tuple[str, Any]] = []
    for item in doc["releases"]:
        if isinstance(item, dict) and isinstance(item.get("version"), str) \
                and VERSION_RE.match(item["version"]) and isinstance(item.get("modules"), dict):
            found.append((item["version"], item["modules"]))
    return found


def choose(feed: Mapping[str, Any], *, target: str, core_version: str, proto: str,
           want: str | None = None, skip: tuple[str, ...] = (),
           history: Callable[[], list[tuple[str, Any]]] | None = None) -> Candidate:
    """The newest module for ``target`` that fits this core (or exactly ``want``).

    The newest release comes from ``latest.json``; when it does not fit (or
    ``want`` names an older one) the signed history is read (B8).
    """
    def from_releases(releases: list[tuple[str, Any]]) -> list[Candidate]:
        out: list[Candidate] = []
        for version, modules in releases:
            if target not in modules:
                continue
            entry = validate_entry(target, modules[target])
            ok, reason = check_compatible(entry, core_version, proto)
            out.append(Candidate(version, target, entry, ok, reason))
        return out

    newest = from_releases(_releases(feed))
    pool = list(newest)
    need_history = (want is not None and not any(c.version == want for c in pool)) or (
        want is None and not any(c.compatible and c.version not in skip for c in pool))
    if need_history and history is not None:
        seen = {c.version for c in pool}
        pool += [c for c in from_releases(history()) if c.version not in seen]
    pool.sort(key=lambda c: module_version_key(c.version), reverse=True)
    if want is not None:
        for cand in pool:
            if cand.version == want:
                if not cand.compatible:
                    raise ModuleError("incompatible",
                                      f"module {want} does not fit core {core_version}",
                                      version=want, reason=cand.reason)
                return cand
        raise ModuleError("no_module", f"no module {want} for {target} in the feed")
    for cand in pool:
        if cand.compatible and cand.version not in skip:
            return cand
    if not pool:
        raise ModuleError("no_module", f"the browser feed has no module for {target}")
    raise ModuleError("incompatible", f"no browser module fits core {core_version} yet",
                      version=pool[0].version, reason=pool[0].reason)


# ---------------------------------------------------------------------------
# download and extraction
# ---------------------------------------------------------------------------


def download(entry: Mapping[str, Any], dest: Path, progress: Progress | None = None) -> str:
    """Stream the archive into ``dest`` (exclusive create), checking size and SHA-256."""
    size = int(entry["size"])
    expected = str(entry["sha256"])
    url = str(entry["url"])
    if not secure_url(url):
        raise ModuleError("feed_invalid", "module download URL must use https")
    digest = hashlib.sha256()
    received = 0
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle, httpx.stream(
            "GET", url, timeout=HTTP_TIMEOUT_SEC, follow_redirects=True,
            headers={"User-Agent": f"snowpea-agent/{CORE_VERSION}"},
        ) as response:
            _check_redirects(response)
            response.raise_for_status()
            for chunk in response.iter_bytes():
                received += len(chunk)
                if received > size or received > MAX_ARCHIVE_BYTES:
                    raise ModuleError("size_mismatch",
                                      "the module download is larger than the feed says")
                digest.update(chunk)
                handle.write(chunk)
                if progress is not None:
                    progress("download", received, size)
    except httpx.HTTPError as exc:
        raise ModuleError("download_failed", f"module download failed: {exc}") from exc
    if received != size:
        raise ModuleError("size_mismatch", f"module download size {received}, feed says {size}")
    actual = digest.hexdigest()
    if actual != expected:
        raise ModuleError("sha_mismatch", "module download SHA-256 does not match the feed",
                          expected=expected, actual=actual)
    return actual


def _safe_member_path(name: str) -> PurePosixPath:
    """An archive entry name as a relative path, or :class:`ModuleError` (zip-slip)."""
    if not name or "\0" in name or "\\" in name:
        raise ModuleError("unsafe_archive", f"archive entry {name!r} has an unsafe name")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ModuleError("unsafe_archive", f"archive entry {name!r} is an absolute path")
    path = PurePosixPath(name)
    parts = [p for p in path.parts if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ModuleError("unsafe_archive", f"archive entry {name!r} leaves the folder")
    if not parts:
        return PurePosixPath(".")
    return PurePosixPath(*parts)


def _inside(base: PurePosixPath, link: str) -> bool:
    """A symlink at ``base`` pointing to ``link`` stays inside the archive root."""
    if not link or link.startswith("/") or "\\" in link or re.match(r"^[A-Za-z]:", link):
        return False
    depth = 0
    for part in (*base.parent.parts, *PurePosixPath(link).parts):
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                return False
        else:
            depth += 1
    return True


def _zstd_reader(path: Path) -> Iterator[bytes]:
    """Decompressed chunks of a ``.tar.zst`` (Python 3.14, ``zstandard`` or ``zstd``)."""
    try:
        from compression import zstd as std_zstd  # type: ignore[import-not-found]

        with std_zstd.open(path, "rb") as handle:  # pragma: no cover - Python 3.14+
            while chunk := handle.read(1 << 20):
                yield chunk
        return
    except ImportError:
        pass
    try:
        import zstandard  # type: ignore[import-not-found]

        with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as handle:
            while chunk := handle.read(1 << 20):
                yield chunk
        return
    except ImportError:
        pass
    binary = shutil.which("zstd")
    if binary is None:
        raise ModuleError("unsupported_archive",
                          "this Python cannot read .tar.zst and no zstd program was found")
    proc = subprocess.Popen([binary, "-d", "-c", "-q", "--", str(path)],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL)
    assert proc.stdout is not None
    try:
        while chunk := proc.stdout.read(1 << 20):
            yield chunk
    finally:
        proc.stdout.close()
        code = proc.wait()
    if code != 0:
        raise ModuleError("unsafe_archive", f"zstd could not decompress the module ({code})")


def _as_tar(archive: Path, work: Path) -> Path:
    """The archive as a plain tar file (a zstd one is decompressed, capped)."""
    with archive.open("rb") as handle:
        magic = handle.read(4)
    if magic != b"\x28\xb5\x2f\xfd":
        return archive
    out = work / "archive.tar"
    total = 0
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        for chunk in _zstd_reader(archive):
            total += len(chunk)
            if total > MAX_EXTRACTED_BYTES + (1 << 24):
                raise ModuleError("unsafe_archive", "the module decompresses to too much data")
            handle.write(chunk)
    return out


def module_exe(layout: Layout, record: Mapping[str, Any]) -> Path:
    """The executable of a record, rebuilt from its version and target.

    The record's own ``path`` is not trusted: what core runs is always
    ``versions/<version>/<exe of the target>``.
    """
    target = str(record.get("target") or detect_target())
    exe = TARGET_EXE.get(target)
    if exe is None:
        raise ModuleError("bad_module", f"unknown module target {target!r}")
    return layout.version_dir(str(record.get("version"))).joinpath(*PurePosixPath(exe).parts)


def extract(archive: Path, dest: Path, work: Path) -> None:
    """Extract ``archive`` into the new folder ``dest``, refusing unsafe entries.

    Refused (the whole archive): absolute paths and drive letters, ``..``,
    device files and FIFOs, symlinks or hard links that point outside the
    archive, too many entries or too many bytes.  Exec bits are kept on POSIX;
    setuid/setgid/sticky and group/other write bits are dropped.
    """
    with archive.open("rb") as handle:
        magic = handle.read(4)
    dest.mkdir(mode=0o700)
    try:
        if magic[:2] == b"PK":
            _extract_zip(archive, dest)
        else:
            _extract_tar(_as_tar(archive, work), dest)
    except OSError as exc:  # a duplicate entry, a full disk, a name the OS refuses
        raise ModuleError("unsafe_archive", f"the module could not be extracted: {exc}") from exc


def _check_tar(members: list[tarfile.TarInfo]) -> None:
    if len(members) > MAX_ENTRIES:
        raise ModuleError("unsafe_archive", "the module archive has too many entries")
    total = 0
    for member in members:
        path = _safe_member_path(member.name)
        if member.isdev() or member.isfifo() or not (
                member.isfile() or member.isdir() or member.issym() or member.islnk()):
            raise ModuleError("unsafe_archive", f"archive entry {member.name!r} is a device")
        if member.issym() and not _inside(path, member.linkname):
            raise ModuleError("unsafe_archive",
                              f"archive link {member.name!r} points outside the module")
        if member.islnk():
            _safe_member_path(member.linkname)
        total += max(0, member.size)
        if total > MAX_EXTRACTED_BYTES:
            raise ModuleError("unsafe_archive", "the module extracts to too much data")


def _extract_tar(tar_path: Path, dest: Path) -> None:
    try:
        with tarfile.open(tar_path, "r:*") as tar:
            members = tar.getmembers()
            _check_tar(members)
            for member in members:
                member.mode = (member.mode or 0o644) & 0o755
                if member.isdir():
                    member.mode |= 0o700
            if hasattr(tarfile, "data_filter"):
                tar.extractall(dest, members=members, filter="data")
            else:  # pragma: no cover - Python without PEP 706
                tar.extractall(dest, members=members)
    except tarfile.TarError as exc:
        raise ModuleError("unsafe_archive", f"not a valid tar archive: {exc}") from exc


def _extract_zip(zip_path: Path, dest: Path) -> None:
    try:
        with zipfile.ZipFile(zip_path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ENTRIES:
                raise ModuleError("unsafe_archive", "the module archive has too many entries")
            total = 0
            for info in infos:
                _safe_member_path(info.filename)
                kind = (info.external_attr >> 16) & 0o170000
                if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise ModuleError("unsafe_archive",
                                      f"archive entry {info.filename!r} is a link or device")
                total += info.file_size
                if total > MAX_EXTRACTED_BYTES:
                    raise ModuleError("unsafe_archive", "the module extracts to too much data")
            root = os.path.realpath(dest)
            for info in infos:
                rel = _safe_member_path(info.filename)
                target = Path(dest, *rel.parts)
                if not os.path.realpath(target).startswith(root + os.sep) and rel.parts:
                    raise ModuleError("unsafe_archive", f"archive entry {info.filename!r} escapes")
                if info.is_dir():
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                mode = (info.external_attr >> 16) & 0o755 or 0o644
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode | 0o600)
                with os.fdopen(fd, "wb") as out, archive.open(info) as src:
                    shutil.copyfileobj(src, out, 1 << 20)
    except zipfile.BadZipFile as exc:
        raise ModuleError("unsafe_archive", f"not a valid zip archive: {exc}") from exc


# ---------------------------------------------------------------------------
# checks on the extracted module
# ---------------------------------------------------------------------------


def _regular_inside(root: Path, rel: str) -> Path:
    """``root/rel`` as a regular file whose real path stays inside ``root``."""
    path = root.joinpath(*PurePosixPath(rel).parts)
    real_root = os.path.realpath(root)
    real = os.path.realpath(path)
    if not real.startswith(real_root + os.sep):
        raise ModuleError("bad_module", f"{rel} points outside the module")
    try:
        info = os.stat(real)
    except OSError as exc:
        raise ModuleError("bad_module", f"the module has no {rel}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ModuleError("bad_module", f"{rel} is not a regular file")
    if info.st_mode & stat.S_IWOTH:
        raise ModuleError("bad_module", f"{rel} is world-writable")
    return path


def check_marker(root: Path, target: str, version: str) -> dict[str, Any]:
    marker = _regular_inside(root, TARGET_MARKER[target])
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModuleError("bad_module", "the module marker is not JSON") from exc
    if not isinstance(data, dict) or data.get("kind") != "snowpea-browser-module":
        raise ModuleError("bad_module", "the module marker is not a snowpea module's")
    if data.get("version") != version or data.get("target") != target:
        raise ModuleError("bad_module", "the module marker names another version or target",
                          marker={"version": data.get("version"), "target": data.get("target")})
    if data.get("exe") not in (None, TARGET_EXE[target]):
        raise ModuleError("bad_module", "the module marker names another executable")
    return data


def check_os_signature(root: Path, target: str) -> None:  # pragma: no cover - mac/Windows
    """mac: codesign + spctl on the .app; Windows: Authenticode of chrome.exe."""
    if target.startswith("mac_") and sys.platform == "darwin":
        app = str(root / "Snowpea.app")
        for argv in (["codesign", "--verify", "--deep", "--strict", app],
                     ["spctl", "-a", "-t", "exec", app]):
            done = subprocess.run(argv, capture_output=True, text=True, timeout=120, check=False)
            if done.returncode != 0:
                raise ModuleError("bad_signature_os", f"{argv[0]} refused the module",
                                  output=(done.stderr or done.stdout)[-400:])
    elif target.startswith("win_") and sys.platform == "win32":
        env = dict(os.environ, SNOWPEA_SIG_PATH=str(root / "chrome.exe"))
        script = "(Get-AuthenticodeSignature -LiteralPath $env:SNOWPEA_SIG_PATH).Status.ToString()"
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=120, check=False, env=env)
        if done.stdout.strip() != "Valid":
            raise ModuleError("bad_signature_os", "chrome.exe has no valid Authenticode signature",
                              status=done.stdout.strip()[:80])


def version_json_argv(exe: Path, scratch: Path) -> list[str]:
    """The probe's argument list: ALWAYS with a scratch ``--user-data-dir``.

    Without one, Chromium hands the call to the person's running browser
    (browser team, 2026-12-08).
    """
    return [str(exe), "--snowpea-headless-agent", "--version-json",
            f"--user-data-dir={scratch}"]


def probe_version_json(exe: Path, scratch: Path,
                       timeout: float = VERSION_JSON_TIMEOUT_SEC) -> dict[str, Any]:
    """Run ``--version-json`` with a new, empty scratch profile under the job folder."""
    scratch.mkdir(mode=0o700)
    env = {k: v for k, v in os.environ.items()
           if k not in ("SNOWPEA_CORE_TOKEN", "SNOWPEA_LAUNCH_NONCE")}
    kwargs: dict[str, Any] = {}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    try:
        done = subprocess.run(version_json_argv(exe, scratch), capture_output=True,
                              timeout=timeout, check=False, env=env,
                              stdin=subprocess.DEVNULL, cwd=str(scratch), **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise ModuleError("smoke_failed", "--version-json did not answer in time") from exc
    except OSError as exc:
        raise ModuleError("smoke_failed", f"could not run the module: {exc}") from exc
    out = done.stdout[:MAX_VERSION_JSON_BYTES].decode("utf-8", "replace")
    found: dict[str, Any] | None = None
    for line in reversed(out.strip().splitlines()):
        with contextlib.suppress(ValueError):
            candidate = json.loads(line)
            if isinstance(candidate, dict):
                found = candidate
                break
    if done.returncode != 0 or found is None:
        raise ModuleError("smoke_failed", "--version-json failed",
                          exitCode=done.returncode,
                          stderr=done.stderr[-400:].decode("utf-8", "replace"))
    return found


def check_version_json(info: Mapping[str, Any], version: str, target: str) -> dict[str, Any]:
    if info.get("version") != version or info.get("target") != target:
        raise ModuleError("smoke_failed", "--version-json names another version or target",
                          got={"version": info.get("version"), "target": info.get("target")})
    sandbox = info.get("sandbox")
    if sandbox not in ("setuid", "userns", "native", "none"):
        raise ModuleError("smoke_failed", f"--version-json reports sandbox {sandbox!r}")
    roles = info.get("roles")
    roles = [r for r in roles if isinstance(r, str)] if isinstance(roles, list) else ["jarvis"]
    return {"sandbox": sandbox, "roles": roles,
            "protocolMin": info.get("protocolMin") if isinstance(info.get("protocolMin"), str)
            else None,
            "chromium": info.get("chromium") if isinstance(info.get("chromium"), str) else None}


# ---------------------------------------------------------------------------
# AppArmor (§16.7): a one-time root step the PERSON runs
# ---------------------------------------------------------------------------


def apparmor_restricts() -> bool:
    """Ubuntu 23.10+: unprivileged user namespaces need an AppArmor profile."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        restrict = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text()
        enabled = Path("/sys/module/apparmor/parameters/enabled").read_text()
    except OSError:
        return False
    return restrict.strip() == "1" and enabled.strip().upper().startswith("Y")


def versions_dir_for_profile(layout: Layout) -> str:
    """The absolute, resolved versions folder for the profile; refuses a link.

    The profile grants a user namespace to ``<dir>/*/chrome``: a symbolic
    link or a relative path here could point it at a folder someone else
    controls, so both are refused, as is any character that would change
    what the AppArmor rule matches.
    """
    versions = layout.versions
    if not versions.is_absolute():
        raise ModuleError("unsafe_path", "the browser versions folder is not an absolute path")
    for folder in (layout.root, versions):
        try:
            info = os.lstat(folder)
        except FileNotFoundError as exc:
            raise ModuleError("not_installed", f"{folder} does not exist") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise ModuleError("unsafe_path", f"{folder} is a symbolic link or not a folder")
    resolved = os.path.realpath(versions)
    if not os.path.isabs(resolved) or any(ch in APPARMOR_UNSAFE_CHARS for ch in resolved):
        raise ModuleError("unsafe_path", "the browser versions folder has characters "
                          "AppArmor would read as a pattern")
    return resolved.rstrip("/") or "/"


def apparmor_profile(layout: Layout, record: Mapping[str, Any]) -> dict[str, Any]:
    """The filled profile text and the exact commands the person runs (never core)."""
    version = str(record.get("version") or "")
    versions_dir = versions_dir_for_profile(layout)  # refuses a link before any read
    template = layout.version_dir(version) / APPARMOR_TEMPLATE
    try:
        info = os.lstat(template)
    except FileNotFoundError as exc:
        raise ModuleError("no_template", "this module has no AppArmor template") from exc
    if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024:
        raise ModuleError("unsafe_path", "the AppArmor template is not a small regular file")
    text = template.read_text(encoding="utf-8")
    if APPARMOR_PLACEHOLDER not in text:
        raise ModuleError("bad_module", "the AppArmor template has no @@VERSIONS_DIR@@")
    filled = text.replace(APPARMOR_PLACEHOLDER, versions_dir)
    if "@@" in filled:
        raise ModuleError("bad_module", "the AppArmor template has another placeholder")
    return {
        "text": filled,
        "sha256": hashlib.sha256(filled.encode("utf-8")).hexdigest(),
        "target": APPARMOR_TARGET,
        "commands": root_step_commands(),
    }


def root_step_commands() -> list[list[str]]:
    """What the person runs (the CLI runs them with ``sudo`` only after a yes)."""
    return [
        ["sudo", "tee", APPARMOR_TARGET],
        ["sudo", "chmod", "0644", APPARMOR_TARGET],
        ["sudo", "apparmor_parser", "-r", APPARMOR_TARGET],
    ]


# ---------------------------------------------------------------------------
# the installer
# ---------------------------------------------------------------------------


@dataclass
class Context:
    """What one install needs from the daemon (tests build one directly)."""

    layout: Layout
    settings: Any
    core_version: str = CORE_VERSION
    proto: str = ""
    target: str = ""
    #: True while any module process runs (the launcher sets it, WP6).
    busy: Callable[[], bool] = lambda: False
    now: Callable[[], dt.datetime] = _now
    #: mac/Windows signature check; replaceable in tests.
    os_signature: Callable[[Path, str], None] = check_os_signature
    probe: Callable[[Path, Path], dict[str, Any]] = probe_version_json

    def __post_init__(self) -> None:
        if not self.proto:
            self.proto = protocol_version()
        if not self.target:
            self.target = detect_target()


def load_feed(ctx: Context) -> dict[str, Any]:
    feed = fetch_signed(feed_url(ctx.settings), now=ctx.now())
    with contextlib.suppress(OSError, ModuleError):
        _ensure_dirs(ctx.layout)
        _write_json(ctx.layout.feed_cache, {"checkedAt": _iso(ctx.now()), "feed": feed})
    return feed


def find_candidate(ctx: Context, *, want: str | None = None,
                   for_core: str | None = None) -> Candidate:
    feed = load_feed(ctx)
    return choose(
        feed, target=ctx.target, core_version=for_core or ctx.core_version, proto=ctx.proto,
        want=want, skip=tuple(rejected_versions(ctx.layout)),
        history=lambda: load_history(feed, now=ctx.now()),
    )


def _referenced(layout: Layout) -> set[str]:
    return {r["version"] for r in (read_record(layout.current), read_record(layout.previous),
                                   read_record(layout.pending)) if r}


def cleanup(layout: Layout) -> list[str]:
    """Delete recorded version folders no record names, each by its exact path."""
    keep = _referenced(layout)
    removed: list[str] = []
    for version in created_versions(layout):
        if version in keep:
            continue
        remove_version_dir(layout, version)
        _forget_created(layout, version)
        removed.append(version)
    return removed


def switch(layout: Layout, record: dict[str, Any]) -> None:
    """``previous.json`` <- ``current.json``; ``current.json`` <- ``record`` (atomic)."""
    old = read_record(layout.current)
    if old is not None and old.get("version") != record.get("version"):
        _write_json(layout.previous, old)
    record = {**record, "switchedAt": _iso(), "firstLaunch": True, "launchFailures": 0}
    _write_json(layout.current, record)
    _unlink_record(layout.pending)


def install(ctx: Context, *, want: str | None = None, job_id: str | None = None,
            progress: Progress | None = None, for_core: str | None = None,
            update_only: bool = False) -> dict[str, Any]:
    """Install (or update to) a module; see the module docstring for the steps.

    ``for_core`` stages a module for a core that is not running yet (plain
    ``snowpea update``): it never switches, it writes ``pending.json``.
    """
    layout = ctx.layout
    job_id = job_id or uuid.uuid4().hex
    report: Progress = progress or (lambda _phase, _done, _total: None)
    with install_lock(layout):
        current = read_record(layout.current)
        if update_only and current is None:
            raise ModuleError("not_installed", "no browser module is installed")
        cand = find_candidate(ctx, want=want, for_core=for_core)
        if current is not None and current["version"] == cand.version and for_core is None:
            return _recheck(ctx, current)
        staged = read_record(layout.pending)
        if cand.version in {r["version"] for r in (current, staged) if r}:
            # Already in place (current, or staged and waiting for its switch).
            return {"result": "current", "version": cand.version}
        if update_only and current is not None and want is None and module_version_key(
                cand.version) <= module_version_key(current["version"]):
            return {"result": "current", "version": current["version"]}
        work = layout.job_dir(job_id)
        _ensure_dirs(layout)
        work.mkdir(mode=0o700)
        try:
            return _install_into(ctx, cand, work, job_id, report, for_core=for_core)
        finally:
            remove_job_dir(layout, job_id)


def _recheck(ctx: Context, current: dict[str, Any]) -> dict[str, Any]:
    """Already installed: probe the sandbox again (after the AppArmor step)."""
    layout = ctx.layout
    exe = module_exe(layout, current)
    job = uuid.uuid4().hex
    work = layout.job_dir(job)
    _ensure_dirs(layout)
    work.mkdir(mode=0o700)
    try:
        info = check_version_json(ctx.probe(exe, work / "version-json-profile"),
                                  current["version"], ctx.target)
    except ModuleError as exc:
        return {"result": "already", "version": current["version"], "recheck": exc.code}
    finally:
        remove_job_dir(layout, job)
    if info["sandbox"] != current.get("sandbox"):
        _write_json(layout.current, {**current, **info})
    return {"result": "already", "version": current["version"], "sandbox": info["sandbox"]}


def _install_into(ctx: Context, cand: Candidate, work: Path, job_id: str, report: Progress,
                  *, for_core: str | None) -> dict[str, Any]:
    layout = ctx.layout
    archive = work / "archive"
    sha = download(cand.entry, archive, report)
    report("verify", 1, 1)
    extracted = work / "module"
    report("extract", 0, 1)
    extract(archive, extracted, work)
    archive.unlink()
    report("extract", 1, 1)
    check_marker(extracted, cand.target, cand.version)
    exe = _regular_inside(extracted, TARGET_EXE[cand.target])
    if os.name != "nt" and not os.access(exe, os.X_OK):
        raise ModuleError("bad_module", "the module executable is not executable")
    ctx.os_signature(extracted, cand.target)
    info = check_version_json(ctx.probe(exe, work / "version-json-profile"),
                              cand.version, cand.target)
    report("switch", 0, 1)
    dest = layout.version_dir(cand.version)
    if os.path.lexists(dest):
        if cand.version not in created_versions(layout) or cand.version in _referenced(layout):
            raise ModuleError("exists", f"{dest} already exists and is not a leftover of an "
                              "install; remove it or pick another version")
        remove_version_dir(layout, cand.version)
    _record_created(layout, cand.version)
    os.replace(extracted, dest)
    record = {
        "version": cand.version,
        "target": cand.target,
        "dir": str(dest),
        "path": str(dest.joinpath(*PurePosixPath(TARGET_EXE[cand.target]).parts)),
        "sha256": sha,
        "installedAt": _iso(ctx.now()),
        "coreRange": [cand.entry["core_min"], cand.entry["core_max"]],
        "protocolMin": cand.entry["protocol_min"],
        **{k: v for k, v in info.items() if k != "protocolMin" or v},
    }
    if info.get("protocolMin") is None:
        record["protocolMin"] = cand.entry["protocol_min"]
    if for_core is not None:
        _write_json(layout.pending, {**record, "forCore": for_core})
        result = "staged"
    elif ctx.busy():
        _write_json(layout.pending, record)
        result = "pending_restart_of_browser"
    else:
        switch(layout, record)
        result = "installed"
    removed = cleanup(layout)
    report("done", 1, 1)
    write_log(layout, result, version=cand.version, sha256=sha, removed=removed, job=job_id)
    return {"result": result, "version": cand.version, "sandbox": info["sandbox"],
            "removed": removed}


def apply_pending(ctx: Context) -> str | None:
    """Switch to ``pending.json`` when it fits the running core and nothing runs.

    Called at daemon start (before any module process launches) and when the
    last module process stops.  Returns the version switched to, if any.
    """
    layout = ctx.layout
    pending = read_record(layout.pending)
    if pending is None or ctx.busy():
        return None
    ok, _reason = check_compatible(pending, ctx.core_version, ctx.proto)
    if not ok:
        return None
    try:
        layout.version_dir(pending["version"])
    except ModuleError:
        _unlink_record(layout.pending)
        return None
    if not module_exe(layout, pending).is_file():
        _unlink_record(layout.pending)
        return None
    with install_lock(layout):
        record = {k: v for k, v in pending.items() if k != "forCore"}
        switch(layout, record)
        cleanup(layout)
    write_log(layout, "switched", version=record["version"])
    return str(record["version"])


def report_launch(ctx: Context, *, ok: bool) -> str | None:
    """The launcher's word on a start of the current module (§16.5 step 7).

    A success ends the first-launch window.  The second failure inside it
    switches back to ``previous.json`` and returns ``"rolled_back"``.
    """
    layout = ctx.layout
    with install_lock(layout):
        current = read_record(layout.current)
        if current is None:
            return None
        if ok:
            if current.get("firstLaunch") or current.get("launchFailures"):
                _write_json(layout.current, {**current, "firstLaunch": False, "launchFailures": 0})
            return None
        failures = int(current.get("launchFailures") or 0) + 1
        previous = read_record(layout.previous)
        if not current.get("firstLaunch") or failures < ROLLBACK_AFTER_FAILURES \
                or previous is None:
            _write_json(layout.current, {**current, "launchFailures": failures})
            return None
        bad = current["version"]
        rejected = rejected_versions(layout)
        if bad not in rejected:
            rejected.append(bad)
        _write_json(layout.rejected, {"versions": rejected})
        _write_json(layout.current, {**previous, "firstLaunch": False, "launchFailures": 0,
                                     "rolledBackFrom": bad, "switchedAt": _iso()})
        _unlink_record(layout.previous)
        removed = cleanup(layout)
    write_log(layout, "rolled_back", version=previous["version"], failed=bad, removed=removed)
    return "rolled_back"


def uninstall(ctx: Context) -> dict[str, Any]:
    """Remove every recorded version folder and the records; never a profile."""
    layout = ctx.layout
    if ctx.busy():
        raise ModuleError("busy", "a browser module process is running; stop it first")
    if not layout.root.exists():
        return {"removed": []}
    with install_lock(layout):
        removed: list[str] = []
        for version in created_versions(layout):
            if remove_version_dir(layout, version):
                removed.append(version)
            _forget_created(layout, version)
        for record in (layout.current, layout.previous, layout.pending, layout.created,
                       layout.rejected, layout.feed_cache):
            _unlink_record(record)
        for folder in (layout.versions, layout.staging):
            with contextlib.suppress(OSError):
                _not_a_link(folder)
                folder.rmdir()  # only when empty
    write_log(layout, "uninstalled", removed=removed)
    return {"removed": removed}


def status(ctx: Context) -> dict[str, Any]:
    """``browser.module.status`` without touching the network."""
    layout = ctx.layout
    current = read_record(layout.current)
    previous = read_record(layout.previous)
    pending = read_record(layout.pending)
    out: dict[str, Any] = {"target": ctx.target, "compatible": False, "instances": []}
    if current is None:
        out["reason"] = "not_installed"
    else:
        out["installed"] = {
            "version": current["version"], "path": current.get("path"),
            "sha256": current.get("sha256"), "installedAt": current.get("installedAt"),
            "sandbox": current.get("sandbox"), "roles": current.get("roles") or ["jarvis"],
            "coreRange": current.get("coreRange"),
        }
        ok, reason = check_compatible(current, ctx.core_version, ctx.proto)
        if ok and not _exe_present(layout, current):
            ok, reason = False, "missing"
        if ok and current.get("sandbox") == "none" and not _allow_no_sandbox(ctx.settings):
            ok, reason = False, "sandbox_none"
        out["compatible"] = ok
        if reason:
            out["reason"] = reason
        if reason == "sandbox_none" and apparmor_restricts():
            out["apparmorNeeded"] = True
    if previous is not None:
        out["previous"] = previous["version"]
    if pending is not None:
        out["pending"] = pending["version"]
    cache = _read_json(layout.feed_cache)
    feed = cache.get("feed") if isinstance(cache, dict) else None
    if isinstance(feed, dict):
        for version, modules in _releases(feed):
            entry = modules.get(ctx.target) if isinstance(modules, dict) else None
            if isinstance(entry, dict):
                ok, _ = check_compatible(entry, ctx.core_version, ctx.proto)
                out["latest"] = {"version": version, "compatible": ok,
                                 "size": entry.get("size"), "checkedAt": cache.get("checkedAt")}
    return out


def _allow_no_sandbox(settings: Any) -> bool:
    module = getattr(getattr(settings, "browser", None), "module", None)
    return bool(getattr(module, "allowNoSandbox", False))


def _exe_present(layout: Layout, record: Mapping[str, Any]) -> bool:
    try:
        return module_exe(layout, record).is_file()
    except ModuleError:
        return False


def usable_record(ctx: Context) -> dict[str, Any] | None:
    """``current.json`` when the launcher may use it (§16.3), else ``None``."""
    found = status(ctx)
    record = read_record(ctx.layout.current) if found.get("compatible") else None
    if record is None:
        return None
    return {**record, "path": str(module_exe(ctx.layout, record))}


# ---------------------------------------------------------------------------
# the daemon's service: jobs, progress, the launcher's hooks
# ---------------------------------------------------------------------------


class BrowserModuleService:
    """One per daemon (``core.browser_module``): jobs and the launcher's hooks."""

    def __init__(self, core: Any) -> None:
        self.core = core
        #: Set by the launcher (WP6/WP28): True while any module process runs.
        self.busy_probe: Callable[[], bool] | None = None
        self.jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.startup: dict[str, Any] | None = None

    def context(self) -> Context:
        core = self.core
        return Context(layout=Layout(Path(core.paths.home)), settings=core.settings,
                       busy=lambda: bool(self.busy_probe and self.busy_probe()))

    def at_start(self) -> dict[str, Any]:
        """Compatibility check at daemon start; applies a staged switch first."""
        ctx = self.context()
        switched = None
        try:
            switched = apply_pending(ctx)
        except ModuleError as exc:
            log.warning("browser module: staged switch not applied: %s", exc)
        found = status(ctx)
        self.startup = {"switched": switched, **{k: found.get(k) for k in (
            "compatible", "reason")}}
        if found.get("installed") and not found.get("compatible"):
            log.warning("browser module %s is not usable with core %s: %s",
                        found["installed"]["version"], ctx.core_version, found.get("reason"))
            write_log(ctx.layout, "incompatible", version=found["installed"]["version"],
                      core=ctx.core_version, reason=found.get("reason"))
        return self.startup

    def processes_stopped(self) -> str | None:
        """The launcher calls this when the last module process exits."""
        return apply_pending(self.context())

    def report_launch(self, *, ok: bool) -> str | None:
        return report_launch(self.context(), ok=ok)


def service_of(core: Any) -> BrowserModuleService:
    found = getattr(core, "browser_module", None)
    if not isinstance(found, BrowserModuleService):
        found = BrowserModuleService(core)
        core.browser_module = found
    return found


__all__ = [
    "FEED_URL",
    "PINNED_KEYS",
    "BrowserModuleService",
    "Context",
    "Layout",
    "ModuleError",
    "apparmor_profile",
    "apply_pending",
    "choose",
    "cleanup",
    "extract",
    "install",
    "probe_version_json",
    "remove_version_dir",
    "report_launch",
    "service_of",
    "status",
    "uninstall",
    "verify_signature",
    "version_json_argv",
]
