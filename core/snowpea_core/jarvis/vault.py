"""The Jarvis vault (M90 §9.6.2, WP25): logins Jarvis may use, never shown to a model.

Layout (``$SNOWPEA_HOME/jarvis/vault/``, 0700; every file 0600, written
atomically and never through a link):

``vault.enc``
    ``{"version": 1, "records": {<id>: {"n": <nonce>, "c": <ciphertext>}}}``.
    Each record is AES-256-GCM over ``{"u": username, "p": password}``, with
    associated data = a fixed label, a hash of the snowpea home, the credential
    id and its bound origins (sorted).  A record moved to another credential,
    another origin or another home does not decrypt.
``index.json``
    The non-secret rows ``jarvis.vault.list`` shows: id, handle, label, origins,
    a masked username (``ab***@gmail.com``), purpose, ``confirmEachUse``,
    ``expiresAt``, ``allowSessions``, state, created / last used, and the recent
    failures and attempts the lockout rules count.  The username itself is
    only in the encrypted record.  Each row carries ``mac``: an HMAC over the
    whole row and the home, keyed from the master key, so a policy edited
    without the key (``allowSessions`` widened, ``confirmEachUse`` or
    ``suspect`` cleared) is read as suspect (:meth:`Vault._rows`).  ``rev``
    names the record revision the row uses (``replace``, crash-safe).
``key`` (only without an OS keychain, owner decision V1)
    The 32-byte master key, base64.  The vault is then only as safe as the
    home folder; :meth:`Vault.status` carries the warning Settings shows.

The master key lives in the OS keychain through the optional ``keyring``
package (service ``snowpea``, account ``jarvis-vault:<hash of the home>``).

**No read path.**  Nothing here returns a value to a caller outside core:
:meth:`Vault.reveal` is used by the fill path only (``vault_login``), right
before the value goes to the browser host in one ``host.credential.fill``.
Errors never carry a value; this module never logs one.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from snowpea_core.util.atomic import UnsafePath, read_owned, write_atomic

log = logging.getLogger("snowpea.jarvis.vault")

#: The keychain service and the account prefix of the master key.
KEYRING_SERVICE = "snowpea"
KEYRING_ACCOUNT = "jarvis-vault:{home}"
#: Associated-data label of every record (format version 1).
AAD_LABEL = "snowpea-jarvis-vault/v1"
#: At most this many origins per credential (§9.6.4).
MAX_ORIGINS = 5
#: Longest username / password accepted.
MAX_VALUE = 1024
#: ``purpose`` is ``login`` only in M90.
PURPOSES = ("login",)
STATES = ("active", "suspect", "revoked")
#: Two wrong passwords within this window make a credential ``suspect`` (§9.6.5).
FAILURE_WINDOW = timedelta(hours=24)
FAILURES_TO_SUSPECT = 2
#: One login attempt per origin per this long, from one task (§9.6.5).
ORIGIN_GAP = timedelta(minutes=10)
#: Attempts a task may make with one credential: the first and one retry.
ATTEMPTS_PER_TASK = 2

#: What Settings shows when the vault key is a file (V1).
KEY_FILE_WARNING = (
    "No OS keychain is reachable, so the vault key is a file in the snowpea home "
    "(jarvis/vault/key, owner-only). The vault is only as safe as that folder."
)

_HANDLE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


class VaultError(Exception):
    """A vault operation refused; ``code`` for the wire, the text for a person.

    The message never contains a username or a password.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# origins
# ---------------------------------------------------------------------------


def _idna(host: str) -> str | None:
    """``host`` as a browser puts it on the wire: IDNA 2008 with UTS 46 mapping,
    non-transitional (``faß.de`` stays ``xn--fa-hia.de``, as in Chromium; Python's
    own ``idna`` codec is IDNA 2003 and would make it ``fass.de``).  ``None``
    when it is not a valid host name, or when the ``idna`` package is missing
    and the host is not plain ASCII (fail closed)."""
    try:
        import idna
    except ImportError:  # pragma: no cover - idna ships with httpx / aiohttp
        return host if host.isascii() else None
    try:
        return idna.encode(host, uts46=True, transitional=False).decode("ascii")
    except (idna.IDNAError, UnicodeError, ValueError):
        return None


def _ascii_host(host: str) -> str | None:
    """The canonical ASCII host, keeping a trailing dot: ``example.test.`` is
    another origin than ``example.test`` in a browser, so it is one here too."""
    host = host.strip() if host else ""
    if not host or any(c in host for c in "/\\@ \t\r\n"):
        return None
    if ":" in host:  # an IPv6 literal (urlsplit took the brackets off)
        return f"[{host.lower()}]"
    dot = host.endswith(".")
    ascii_host = _idna(host[:-1] if dot else host)
    if ascii_host is None:
        return None
    ascii_host = ascii_host.lower()
    if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", ascii_host) or ".." in ascii_host:
        return None  # no wildcard, no empty label, nothing but a host name
    return ascii_host + ("." if dot else "")


def normalize_origin(text: Any, *, stored: bool = False) -> str | None:
    """``https://host[:port]`` for ``text``, or ``None`` when it is not one.

    The host is encoded as a browser does it (IDNA 2008 / UTS 46,
    non-transitional: a Unicode or mixed-script host becomes its punycode,
    which then only equals a credential origin listed literally that way); a
    trailing dot is kept (another origin); the default port 443 is dropped;
    ``http``, a user part, and a bad port are ``None``.  ``stored``: a credential
    origin, which also must not carry a path, query or fragment.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > 2048:
        return None
    try:
        parts = urlsplit(text.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or parts.username is not None \
            or parts.password is not None:
        return None
    if stored and (parts.path not in ("", "/") or parts.query or parts.fragment):
        return None
    host = _ascii_host(parts.hostname or "")
    if host is None:
        return None
    if port == 443:
        port = None
    return f"https://{host}" + (f":{port}" if port is not None else "")


def origin_host(origin: str) -> str:
    return urlsplit(origin).hostname or origin


def mask_user(username: str) -> str:
    """``ab***@gmail.com`` / ``ki***``: enough to tell two logins apart."""
    name = str(username or "")
    local, at, domain = name.partition("@")
    head = local[:2] if len(local) > 3 else local[:1]
    return f"{head}***" + (f"@{domain}" if at else "")


def home_hash(home: Path) -> str:
    try:
        resolved = str(Path(home).expanduser().resolve())
    except OSError:
        resolved = str(home)
    return hashlib.sha256(resolved.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _mac_ok(found: Any, wanted: str) -> bool:
    """``found`` is exactly the 64-hex-digit MAC ``wanted``.  Anything else (another
    type, non-ASCII, another length) is a mismatch of that row, never an error
    (review round 2: a non-ASCII MAC raised and made the whole vault unreadable)."""
    if not isinstance(found, str) or len(found) != 64 or not found.isascii():
        return False
    return hmac.compare_digest(found.encode("ascii"), wanted.encode("ascii"))


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(when: datetime) -> str:
    return when.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse(text: Any) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# the master key
# ---------------------------------------------------------------------------


def _keyring() -> Any:
    """The ``keyring`` module, or ``None`` (an optional dependency)."""
    try:
        import keyring  # type: ignore[import-not-found,import-untyped,unused-ignore]
    except Exception:  # noqa: BLE001 - not installed / broken backend import
        return None
    return keyring


@dataclass
class KeyStatus:
    source: str | None  # "keyring" | "file" | None
    warning: str | None = None


# ---------------------------------------------------------------------------
# the vault
# ---------------------------------------------------------------------------


class Vault:
    """See the module doc.  Thread-safe; every method is short and blocking."""

    def __init__(self, home: Path, *, settings: Callable[[], Any] | None = None,
                 now: Callable[[], datetime] = _now) -> None:
        self.home = Path(home)
        self.dir = self.home / "jarvis" / "vault"
        self.index_path = self.dir / "index.json"
        self.data_path = self.dir / "vault.enc"
        self.key_path = self.dir / "key"
        self._settings = settings or (lambda: None)
        self._now = now
        self._lock = threading.RLock()
        self._key: bytes | None = None
        self.key_status = KeyStatus(None)
        #: ``listener(action, row)`` after every change (no values).
        self.listeners: list[Callable[[str, dict[str, Any]], None]] = []

    # -- settings -----------------------------------------------------------
    def _vault_settings(self) -> Any:
        settings = self._settings()
        return getattr(getattr(settings, "jarvis", None), "vault", None)

    def enabled(self) -> bool:
        return bool(getattr(self._vault_settings(), "enabled", True))

    def _key_file_allowed(self) -> bool:
        return bool(getattr(self._vault_settings(), "keyFileFallback", True))

    def max_attempts_per_day(self) -> int:
        return int(getattr(self._vault_settings(), "maxAttemptsPerDay", 5) or 5)

    # -- files --------------------------------------------------------------
    def _ensure_dir(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        for folder in (self.dir.parent, self.dir):
            with contextlib.suppress(OSError):
                os.chmod(folder, 0o700)

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            raw = json.loads(read_owned(path, limit=8 * 1024 * 1024).decode("utf-8"))
        except FileNotFoundError:
            return {}
        except UnsafePath as exc:
            raise VaultError("vault_unsafe", f"{exc}; the vault is not used until it is a "
                             "plain file of yours") from None
        except (OSError, ValueError):
            raise VaultError("vault_corrupt", f"could not read {path.name}") from None
        return raw if isinstance(raw, dict) else {}

    def _write_json(self, path: Path, data: dict[str, Any]) -> None:
        self._ensure_dir()
        write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n", mode=0o600,
                     durable=True)

    def _rows(self) -> list[dict[str, Any]]:
        """The index rows, each checked against its policy MAC (see :meth:`_mac`).

        A row whose MAC is missing or wrong (``index.json`` edited or swapped
        without the key), or that cannot be checked because the key is not
        reachable, is read with the narrowest policy: ``suspect`` (the person
        re-confirms it), no project sessions, ask before each use, no
        automatic email codes.  Saved again, it stays that way, signed.
        """
        raw = self._read_json(self.index_path).get("credentials")
        rows = [dict(r) for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
        if not rows:
            return rows
        try:
            key = self._policy_key(create=False)
        except VaultError:
            key = None
        out = []
        for row in rows:
            mac = row.pop("mac", None)
            if key is None or not _mac_ok(mac, self._mac(key, row)):
                if key is not None:
                    log.warning("Jarvis vault: the policy of credential %s does not match its "
                                "MAC; it is suspect until the person re-confirms it",
                                str(row.get("handle"))[:40])
                row.update(state="suspect", allowSessions=False, confirmEachUse=True,
                           autoEmailCode=False, emailCodeFrom=[])
            out.append(row)
        return out

    def _save_rows(self, rows: list[dict[str, Any]]) -> None:
        key = self._policy_key(create=True)
        signed = []
        for row in rows:
            clean = {k: v for k, v in row.items() if k != "mac"}
            signed.append({**clean, "mac": self._mac(key, clean)})
        self._write_json(self.index_path, {"version": 1, "credentials": signed})

    def _records(self) -> dict[str, Any]:
        records = self._read_json(self.data_path).get("records")
        return dict(records) if isinstance(records, dict) else {}

    def _save_records(self, records: dict[str, Any], rows: list[dict[str, Any]],
                      *, keep: tuple[str, ...] = ()) -> None:
        """Write the records of ``rows`` (and ``keep``) only.

        Crash safety (no journal: the order of the two writes is the
        transaction).  ``add`` writes the record first, then the row; ``revoke``
        the row first, then the record; a crash between leaves a record no row
        names, dropped here at the next write.  ``replace`` writes the new
        value as the next revision beside the current one, then the row that
        names the new revision: until the row is written, :meth:`_open` keeps
        using the old value with the old state.  The previous revision is
        dropped here once the row names the new one.
        """
        revs = {str(r.get("id")): int(r.get("rev") or 0) for r in rows}
        out: dict[str, Any] = {}
        for cred_id, record in records.items():
            if cred_id not in revs and cred_id not in keep:
                continue
            if isinstance(record, dict) and "prev" in record and cred_id in revs \
                    and int(record.get("rev") or 0) == revs[cred_id]:
                record = {k: v for k, v in record.items() if k != "prev"}
            out[cred_id] = record
        self._write_json(self.data_path, {"version": 1, "records": out})

    # -- policy MAC -----------------------------------------------------------
    def _policy_key(self, *, create: bool) -> bytes:
        master = self._master_key(create=create)
        return hashlib.sha256(b"snowpea-jarvis-vault-policy/v1\n" + master).digest()

    def _mac(self, key: bytes, row: dict[str, Any]) -> str:
        """HMAC-SHA256 of the whole row (every policy field: origins,
        ``allowSessions``, ``confirmEachUse``, ``expiresAt``, state, failures,
        attempts, email-code fields, the value's revision) and the home."""
        body = json.dumps({k: v for k, v in row.items() if k != "mac"}, sort_keys=True,
                          ensure_ascii=True, separators=(",", ":"))
        message = f"{home_hash(self.home)}\n{body}".encode()
        return hmac.new(key, message, hashlib.sha256).hexdigest()

    # -- key ----------------------------------------------------------------
    def _account(self) -> str:
        return KEYRING_ACCOUNT.format(home=home_hash(self.home))

    def _master_key(self, *, create: bool) -> bytes:
        if self._key is not None:
            if self.key_status.source != "file" or self._key_file_allowed():
                return self._key
            # The key-file fallback was turned off: the file key cached from
            # before is not used any more (review: a cached key outlived it).
            self._key = None
            self.key_status = KeyStatus(None)
        found = self._keyring_key(create=create)
        if found is not None:
            self._key = found
            self.key_status = KeyStatus("keyring")
            return found
        if not self._key_file_allowed():
            raise VaultError("vault_no_keychain", (
                "no OS keychain is reachable and the key-file fallback is off "
                "(jarvis.vault.keyFileFallback)"))
        found = self._file_key(create=create)
        if found is None:
            raise VaultError("vault_empty", "the vault has no key yet")
        self._key = found
        self.key_status = KeyStatus("file", KEY_FILE_WARNING)
        return found

    def _keyring_key(self, *, create: bool) -> bytes | None:
        keyring = _keyring()
        if keyring is None:
            return None
        account = self._account()
        try:
            stored = keyring.get_password(KEYRING_SERVICE, account)
            if stored:
                key = base64.b64decode(stored)
                return key if len(key) == 32 else None
            if not create or self.key_path.exists():
                # An existing file key is kept (a keychain that appeared later
                # must not orphan the records).
                return None
            key = secrets.token_bytes(32)
            keyring.set_password(KEYRING_SERVICE, account,
                                 base64.b64encode(key).decode("ascii"))
            again = keyring.get_password(KEYRING_SERVICE, account)
            if not again or base64.b64decode(again) != key:
                return None
            return key
        except Exception:  # noqa: BLE001 - no backend (headless Linux), locked, refused
            log.info("no OS keychain for the Jarvis vault; using the key-file fallback")
            return None

    def _check_key_place(self) -> None:
        """The key file and the folders above it are the user's own and closed to
        others: the file no more than 0600 and the user's (``read_owned``),
        ``jarvis/vault`` the user's and not writable by a group or others,
        ``jarvis`` the user's (a restored or copied key with loose modes is
        refused).  ``jarvis`` and the home may be group-writable under a umask
        of 002; a folder put in their place by someone else is not the user's."""
        try:
            info = os.lstat(self.key_path)
        except FileNotFoundError:
            return
        if info.st_mode & 0o077:
            raise VaultError("vault_unsafe", (
                "the vault key file is readable or writable by others (it must be 0600); "
                "the vault is not used until it is"))
        uid = getattr(os, "getuid", lambda: None)()
        for folder in (self.dir, self.dir.parent):
            try:
                found = os.lstat(folder)
            except OSError:
                continue
            if uid is not None and found.st_uid != uid:
                raise VaultError("vault_unsafe", f"{folder.name} is not owned by you")
            if folder == self.dir and found.st_mode & 0o022:
                raise VaultError("vault_unsafe", (
                    f"the folder {folder.name} above the vault key is writable by others; "
                    "the vault is not used until it is not"))

    def _file_key(self, *, create: bool) -> bytes | None:
        if os.name != "nt":
            self._check_key_place()
        try:
            raw = read_owned(self.key_path, limit=1024).decode("ascii").strip()
            key = base64.b64decode(raw)
            if len(key) != 32:
                raise VaultError("vault_corrupt", "the vault key file is damaged")
            return key
        except FileNotFoundError:
            pass
        except UnsafePath as exc:
            raise VaultError("vault_unsafe", str(exc)) from None
        except (OSError, ValueError):
            raise VaultError("vault_corrupt", "the vault key file is damaged") from None
        if not create:
            return None
        key = secrets.token_bytes(32)
        self._ensure_dir()
        write_atomic(self.key_path, base64.b64encode(key).decode("ascii") + "\n", mode=0o600,
                     durable=True)
        log.warning("Jarvis vault: %s", KEY_FILE_WARNING)
        return key

    def status(self) -> KeyStatus:
        """Where the key is (``None`` before the first add)."""
        with self._lock:
            if self._key is None and (self.data_path.exists() or self.key_path.exists()):
                with contextlib.suppress(VaultError):
                    self._master_key(create=False)
            return self.key_status

    # -- crypto -------------------------------------------------------------
    def _aad(self, cred_id: str, origins: list[str], rev: int = 0) -> bytes:
        parts = [AAD_LABEL, home_hash(self.home), cred_id, *sorted(origins)]
        if rev:
            parts.append(f"rev:{rev}")  # a replaced value is bound to its revision
        return "\n".join(parts).encode()

    def _seal(self, cred_id: str, origins: list[str], username: str, password: str,
              rev: int = 0) -> dict:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        nonce = secrets.token_bytes(12)
        plain = json.dumps({"u": username, "p": password}).encode("utf-8")
        sealed = AESGCM(self._master_key(create=True)).encrypt(
            nonce, plain, self._aad(cred_id, origins, rev))
        out = {"n": base64.b64encode(nonce).decode("ascii"),
               "c": base64.b64encode(sealed).decode("ascii")}
        if rev:
            out["rev"] = rev
        return out

    @staticmethod
    def _revision(record: Any, rev: int) -> Any:
        """The sealed value of revision ``rev`` in ``record`` (current or previous)."""
        if not isinstance(record, dict):
            return None
        if int(record.get("rev") or 0) == rev:
            return record
        prev = record.get("prev")
        if isinstance(prev, dict) and int(prev.get("rev") or 0) == rev:
            return prev
        return None

    def _open(self, cred_id: str, origins: list[str], record: Any, rev: int = 0
              ) -> tuple[str, str]:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        record = self._revision(record, rev)
        if not isinstance(record, dict):
            raise VaultError("vault_corrupt", "the credential's record is missing")
        try:
            nonce = base64.b64decode(record["n"])
            sealed = base64.b64decode(record["c"])
            plain = AESGCM(self._master_key(create=False)).decrypt(
                nonce, sealed, self._aad(cred_id, origins, rev))
            data = json.loads(plain.decode("utf-8"))
            return str(data["u"]), str(data["p"])
        except VaultError:
            raise
        except (InvalidTag, KeyError, ValueError, TypeError):
            raise VaultError("vault_decrypt_failed", (
                "the credential's record does not decrypt here (moved, edited, or another "
                "home's key); replace it")) from None

    # -- rows ---------------------------------------------------------------
    @staticmethod
    def public(row: dict[str, Any]) -> dict[str, Any]:
        """The wire row (``JarvisCredential``): no value, no full username."""
        return {
            "id": row["id"], "handle": row["handle"], "label": row.get("label"),
            "origins": list(row.get("origins") or []), "userHint": row.get("userHint") or "",
            "purpose": row.get("purpose") or "login",
            "confirmEachUse": bool(row.get("confirmEachUse")),
            "expiresAt": row.get("expiresAt"), "state": row.get("state") or "active",
            "allowSessions": row.get("allowSessions", False),
            "emailCodeFrom": list(row.get("emailCodeFrom") or []),
            "autoEmailCode": bool(row.get("autoEmailCode")),
            "createdAt": row.get("createdAt"), "lastUsedAt": row.get("lastUsedAt"),
            "failures": len(row.get("failures") or []),
        }

    def _notify(self, action: str, row: dict[str, Any]) -> None:
        for listener in list(self.listeners):
            try:
                listener(action, self.public(row))
            except Exception:  # noqa: BLE001 - a listener never breaks the vault
                log.warning("vault listener failed", exc_info=True)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self.public(r) for r in self._rows()]

    def find(self, ref: str) -> dict[str, Any] | None:
        """The row whose id or handle is ``ref`` (a copy), or ``None``."""
        ref = str(ref or "").strip()
        with self._lock:
            for row in self._rows():
                if ref and ref in (row.get("id"), row.get("handle")):
                    return row
        return None

    def _require(self, rows: list[dict[str, Any]], ref: str) -> dict[str, Any]:
        for row in rows:
            if ref and ref in (row.get("id"), row.get("handle")):
                return row
        raise VaultError("vault_not_found", f"no credential {ref!r}")

    @staticmethod
    def check_origins(origins: Any) -> list[str]:
        if isinstance(origins, str):
            origins = [origins]
        if not isinstance(origins, list) or not origins:
            raise VaultError("vault_bad_origin", "origins: at least one https origin")
        out: list[str] = []
        for item in origins:
            origin = normalize_origin(item, stored=True)
            if origin is None:
                raise VaultError("vault_bad_origin", (
                    f"{str(item)[:200]!r} is not an exact https origin (https://host[:port], "
                    "no path, no wildcard)"))
            if origin not in out:
                out.append(origin)
        if len(out) > MAX_ORIGINS:
            raise VaultError("vault_bad_origin", f"at most {MAX_ORIGINS} origins")
        return out

    @staticmethod
    def _check_value(name: str, value: Any, *, required: bool = True) -> str:
        if not isinstance(value, str) or (required and not value):
            raise VaultError("vault_bad_value", f"{name} is required")
        if len(value) > MAX_VALUE or "\x00" in value:
            raise VaultError("vault_bad_value", f"{name} is too long or not text")
        return value

    @staticmethod
    def _check_expiry(value: Any) -> str | None:
        if value in (None, ""):
            return None
        when = _parse(value)
        if when is None:
            raise VaultError("vault_bad_value", "expiresAt must be an ISO time")
        return _iso(when)

    @staticmethod
    def check_allow_sessions(value: Any) -> Any:
        """``false | "all" | [project roots]`` (§7.8.5)."""
        if value in (None, False):
            return False
        if value == "all":
            return "all"
        if isinstance(value, list) and all(isinstance(v, str) and v for v in value) \
                and len(value) <= 50:
            return sorted({str(Path(v).expanduser()) for v in value})
        raise VaultError("vault_bad_value", 'allowSessions is false, "all" or project roots')

    @staticmethod
    def check_email_domains(value: Any) -> list[str]:
        """R4: sender domains whose mail may answer a code step (exact host names)."""
        if value in (None, ""):
            return []
        if not isinstance(value, list) or len(value) > 10:
            raise VaultError("vault_bad_value", "emailCodeFrom: at most 10 sender domains")
        out: list[str] = []
        for item in value:
            host = _ascii_host(str(item or "").strip().lstrip("@").rstrip("."))
            if host is None or "." not in host or host.startswith("["):
                raise VaultError("vault_bad_value", (
                    f"{str(item)[:80]!r} is not a sender domain (like github.com)"))
            if host not in out:
                out.append(host)
        return out

    def _new_handle(self, rows: list[dict[str, Any]], origins: list[str],
                    wanted: Any) -> str:
        taken = {r.get("handle") for r in rows}
        if wanted:
            handle = str(wanted).strip().lower()
            if not _HANDLE.match(handle):
                raise VaultError("vault_bad_value",
                                 "handle: lowercase letters, digits and '-', at most 40")
            if handle in taken:
                raise VaultError("vault_exists", f"a credential {handle!r} exists already")
            return handle
        base = re.sub(r"[^a-z0-9]+", "-", origin_host(origins[0]).lower()).strip("-")[:32] \
            or "login"
        handle, n = base, 2
        while handle in taken:
            handle, n = f"{base}-{n}", n + 1
        return handle

    def add(self, *, origins: Any, username: Any, password: Any, handle: Any = None,
            label: Any = None, confirm_each_use: bool = False, expires_at: Any = None,
            allow_sessions: Any = False, email_code_from: Any = None,
            auto_email_code: bool = False, by: str = "person") -> dict[str, Any]:
        if not self.enabled():
            raise VaultError("vault_off", "the Jarvis vault is off (jarvis.vault.enabled)")
        bound = self.check_origins(origins)
        user = self._check_value("username", username)
        secret = self._check_value("password", password)
        expiry = self._check_expiry(expires_at)
        allow = self.check_allow_sessions(allow_sessions)
        senders = self.check_email_domains(email_code_from)
        if auto_email_code and not senders:
            raise VaultError("vault_bad_value", "autoEmailCode needs emailCodeFrom domains")
        with self._lock:
            rows = self._rows()
            records = self._records()
            cred_id = f"cred-{uuid.uuid4().hex[:12]}"
            name = self._new_handle(rows, bound, handle)
            records[cred_id] = self._seal(cred_id, bound, user, secret)
            now = _iso(self._now())
            row = {
                "id": cred_id, "handle": name,
                "label": (str(label).strip()[:120] or None) if label else None,
                "origins": bound, "userHint": mask_user(user), "purpose": "login",
                "confirmEachUse": bool(confirm_each_use), "expiresAt": expiry,
                "allowSessions": allow, "emailCodeFrom": senders,
                "autoEmailCode": bool(auto_email_code), "state": "active", "createdAt": now,
                "lastUsedAt": None, "failures": [], "attempts": [], "by": by,
            }
            # The record first, then the row (see _save_records).
            self._save_records(records, rows, keep=(cred_id,))
            rows.append(row)
            self._save_rows(rows)
        self._notify("added", row)
        return self.public(row)

    def replace(self, ref: str, *, password: Any, username: Any = None) -> dict[str, Any]:
        """A new value (the only edit of a value); clears ``suspect`` and failures."""
        secret = self._check_value("password", password)
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            records = self._records()
            rev = int(row.get("rev") or 0)
            current = self._revision(records.get(row["id"]), rev)
            if username in (None, ""):
                user, _old = self._open(row["id"], row["origins"], current, rev)
            else:
                user = self._check_value("username", username)
            # The new value as the next revision beside the current one, then
            # the row that names it (see _save_records): a crash in between
            # keeps the old value with its old state.
            sealed = self._seal(row["id"], row["origins"], user, secret, rev + 1)
            if isinstance(current, dict):
                sealed["prev"] = {**{k: v for k, v in current.items() if k != "prev"},
                                  "rev": rev}
            records[row["id"]] = sealed
            self._save_records(records, rows)
            row.update(userHint=mask_user(user), state="active", failures=[], attempts=[],
                       rev=rev + 1)
            self._save_rows(rows)
        self._notify("replaced", row)
        return self.public(row)

    def update(self, ref: str, *, label: Any = None, confirm_each_use: Any = None,
               expires_at: Any = ..., allow_sessions: Any = ...,
               email_code_from: Any = ..., auto_email_code: Any = None,
               narrowing_only: bool = False) -> dict[str, Any]:
        """Label, ``confirmEachUse``, ``expiresAt``, ``allowSessions`` (never origins).

        ``narrowing_only`` (a remote web login, V3): only changes that reduce
        what the credential may do are accepted.
        """
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            if label is not None:
                row["label"] = str(label).strip()[:120] or None
            if confirm_each_use is not None:
                if narrowing_only and not confirm_each_use and row.get("confirmEachUse"):
                    raise VaultError("vault_remote_narrowing", (
                        "turning off 'ask me before each use' needs a local connection"))
                row["confirmEachUse"] = bool(confirm_each_use)
            if expires_at is not ...:
                expiry = self._check_expiry(expires_at)
                if narrowing_only:
                    old = _parse(row.get("expiresAt"))
                    new = _parse(expiry)
                    if new is None or (old is not None and new > old):
                        raise VaultError("vault_remote_narrowing", (
                            "a later or no expiry needs a local connection"))
                row["expiresAt"] = expiry
            if allow_sessions is not ...:
                allow = self.check_allow_sessions(allow_sessions)
                if narrowing_only and allow != False:  # noqa: E712 - False is a value here
                    raise VaultError("vault_remote_narrowing", (
                        "letting project sessions use a login needs a local connection"))
                row["allowSessions"] = allow
            if email_code_from is not ...:
                senders = self.check_email_domains(email_code_from)
                old = set(row.get("emailCodeFrom") or [])
                if narrowing_only and not set(senders) <= old:
                    raise VaultError("vault_remote_narrowing", (
                        "adding email senders needs a local connection"))
                row["emailCodeFrom"] = senders
            if auto_email_code is not None:
                if narrowing_only and auto_email_code and not row.get("autoEmailCode"):
                    raise VaultError("vault_remote_narrowing", (
                        "turning on automatic email codes needs a local connection"))
                row["autoEmailCode"] = bool(auto_email_code)
            if row.get("autoEmailCode") and not row.get("emailCodeFrom"):
                row["autoEmailCode"] = False  # no sender, no automatic code
            self._save_rows(rows)
        self._notify("updated", row)
        return self.public(row)

    def revoke(self, ref: str) -> dict[str, Any]:
        """Delete the record and its row (the value is gone for good)."""
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            # The row first, then the record (see _save_records): a crash in
            # between never leaves a visible login without its value.
            rows = [r for r in rows if r.get("id") != row["id"]]
            self._save_rows(rows)
            records = self._records()
            records.pop(row["id"], None)
            self._save_records(records, rows)
        row = {**row, "state": "revoked"}
        self._notify("revoked", row)
        return self.public(row)

    # -- the fill path only ---------------------------------------------------
    def reveal(self, ref: str, *, expect_rev: int | None = None) -> tuple[str, str]:
        """``(username, password)`` for the fill path (``vault_login``) only.

        ``expect_rev``: the value revision the caller authorised; a value replaced
        since (another revision) is refused, never revealed."""
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            if expect_rev is not None and int(row.get("rev") or 0) != expect_rev:
                raise VaultError("credential_changed", (
                    f"the login {row.get('handle')} was replaced since it was allowed; "
                    "nothing was revealed"))
            return self._open(row["id"], list(row.get("origins") or []),
                              self._records().get(row["id"]), int(row.get("rev") or 0))

    # -- state the lockout rules keep -----------------------------------------
    def usable(self, row: dict[str, Any]) -> str | None:
        """Why ``row`` may not be used now (``None``: it may)."""
        if not self.enabled():
            return "the Jarvis vault is off (jarvis.vault.enabled)"
        state = row.get("state") or "active"
        if state != "active":
            return (f"credential {row.get('handle')} is {state}: the person must re-enter or "
                    "re-confirm it in Settings › Jarvis › Logins")
        expiry = _parse(row.get("expiresAt"))
        if expiry is not None and expiry <= self._now():
            return f"credential {row.get('handle')} expired at {row.get('expiresAt')}"
        return None

    def check_attempt(self, ref: str, origin: str, task: str) -> str | None:
        """Why a new login attempt may not start now (``None``: it may), §9.6.5."""
        with self._lock:
            row = self._require(self._rows(), ref)
            now = self._now()
            day = [a for a in row.get("attempts") or []
                   if (_parse(a.get("at")) or now) > now - timedelta(days=1)]
            if len(day) >= self.max_attempts_per_day():
                return (f"{len(day)} login attempts with {row['handle']} in the last 24 h "
                        f"(at most {self.max_attempts_per_day()}); try tomorrow or ask the "
                        "person")
            mine = [a for a in day if a.get("task") == task]
            if len(mine) >= ATTEMPTS_PER_TASK:
                return ("this task already tried this login and retried once; ask the person "
                        "to check the password")
            for attempt in day:
                at = _parse(attempt.get("at")) or now
                if attempt.get("origin") == origin and attempt.get("task") != task \
                        and at > now - ORIGIN_GAP:
                    return (f"another task tried to log in to {origin} less than 10 minutes "
                            "ago; wait, or ask the person")
            return None

    def record_attempt(self, ref: str, origin: str, task: str) -> None:
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            now = self._now()
            kept = [a for a in row.get("attempts") or []
                    if (_parse(a.get("at")) or now) > now - timedelta(days=1)]
            kept.append({"at": _iso(now), "origin": origin, "task": task})
            row["attempts"] = kept[-50:]
            row["lastUsedAt"] = _iso(now)
            self._save_rows(rows)

    def record_outcome(self, ref: str, outcome: str) -> dict[str, Any]:
        """After a submit: ``wrong_password`` counts, ``locked`` suspends at once."""
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            now = self._now()
            changed = False
            if outcome == "ok":
                if row.get("failures"):
                    row["failures"], changed = [], True
            elif outcome == "wrong_password":
                failures = [f for f in row.get("failures") or []
                            if (_parse(f) or now) > now - FAILURE_WINDOW]
                failures.append(_iso(now))
                row["failures"], changed = failures, True
                if len(failures) >= FAILURES_TO_SUSPECT:
                    row["state"] = "suspect"
            elif outcome == "locked":
                row["state"], changed = "suspect", True
            if changed:
                self._save_rows(rows)
        if changed:
            self._notify("state", row)
        return self.public(row)

    def touch(self, ref: str) -> None:
        with self._lock:
            rows = self._rows()
            row = self._require(rows, ref)
            row["lastUsedAt"] = _iso(self._now())
            self._save_rows(rows)


def vault_of(core: Any) -> Vault:
    """The daemon's vault (one per core)."""
    found = getattr(core, "jarvis_vault", None)
    if not isinstance(found, Vault):
        found = Vault(core.paths.home, settings=lambda: getattr(core, "settings", None))
        core.jarvis_vault = found
    return found


def allows_project(row: dict[str, Any], root: str | None) -> bool:
    """``allowSessions`` covers the project ``root`` (§7.8.5)."""
    allow = row.get("allowSessions", False)
    if allow == "all":
        return True
    if not root or not isinstance(allow, list):
        return False
    try:
        wanted = str(Path(root).expanduser().resolve())
    except OSError:
        return False
    for item in allow:
        with contextlib.suppress(OSError):
            if str(Path(item).expanduser().resolve()) == wanted:
                return True
    return False


__all__ = [
    "KEY_FILE_WARNING",
    "Vault",
    "VaultError",
    "allows_project",
    "mask_user",
    "normalize_origin",
    "vault_of",
]
