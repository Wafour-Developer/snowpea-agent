"""Logouts of revoked vault logins that could not be done at once (M90 review, p3sec-vault).

``jarvis.vault.revoke {logout: true}`` forgets the login's sites (cookies,
storage) in every browser profile a vault login may have been used in:

* ``jarvis``: Jarvis's snowpea browser (``host.site.forget``);
* ``agents:<key>``: a project session's snowpea browser (a login allowed by
  ``allowSessions``), also ``host.site.forget``;
* ``chromium``: the Playwright fallback's persistent profile of Jarvis's work
  (``context.clear_cookies``).

A profile whose browser is not running now (or that refused) cannot be
cleaned at once.  The revoke then answers ``logoutComplete: false`` and the
origins are recorded here (``jarvis/vault/forget.json``, 0600, origins only)
with the profiles still to clean.  Each is cleaned the next time its browser
starts, before anything uses it (:func:`on_instance_ready`,
:func:`on_chromium_open`), and the record goes when no profile is left.
"""

from __future__ import annotations

import contextlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from snowpea_core.util.atomic import UnsafePath, read_owned, write_atomic

log = logging.getLogger("snowpea.jarvis.vault_cleanup")

#: Origins per ``host.site.forget`` call (the host's limit, final B3).
FORGET_CHUNK = 20
#: Records kept at most (the oldest go first).
MAX_ENTRIES = 200


def path(home: Path) -> Path:
    return Path(home) / "jarvis" / "vault" / "forget.json"


def _read(home: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(read_owned(path(home), limit=1024 * 1024).decode("utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, UnsafePath):
        log.warning("the vault's pending logouts could not be read")
        return []
    rows = data.get("pending") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict) and isinstance(r.get("origin"), str)
            and isinstance(r.get("todo"), list)]


def _write(home: Path, rows: list[dict[str, Any]]) -> None:
    target = path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(target, json.dumps({"version": 1, "pending": rows[-MAX_ENTRIES:]},
                                    indent=1) + "\n", mode=0o600, durable=True)


def pending(home: Path) -> list[str]:
    """The origins some profile still has to forget."""
    return list(dict.fromkeys(r["origin"] for r in _read(home) if r["todo"]))


def profiles(home: Path) -> list[str]:
    """Every browser profile a vault login may have been used in, as ids."""
    from snowpea_core import browser_agents

    home = Path(home)
    found: list[str] = []
    if browser_agents.profile_dir(home, "jarvis", None).exists():
        found.append("jarvis")
    if browser_agents.chromium_profile_dir(home).exists():
        found.append("chromium")
    sessions = browser_agents.sessions_dir(home)
    with contextlib.suppress(OSError):
        for item in sorted(sessions.iterdir()):
            if browser_agents.valid_key(item.name) and (item / "profile").exists():
                found.append(f"agents:{item.name}")
    return found


def record(home: Path, origins: list[str], todo: list[str]) -> None:
    """``origins`` still to be forgotten in the profiles ``todo``."""
    if not origins or not todo:
        return
    rows = _read(home)
    at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    for origin in origins:
        rows = [r for r in rows if r["origin"] != origin] + [
            {"origin": origin, "todo": sorted(set(todo) | {
                p for r in rows if r["origin"] == origin for p in r["todo"]}), "at": at}]
    _write(home, rows)


def done(home: Path, profile: str, origins: list[str]) -> None:
    """``profile`` forgot ``origins``."""
    rows = _read(home)
    if not rows:
        return
    wanted = set(origins)
    out = []
    for row in rows:
        if row["origin"] in wanted:
            row = {**row, "todo": [p for p in row["todo"] if p != profile]}
        if row["todo"]:
            out.append(row)
    if out != rows:
        _write(home, out)


def todo_for(home: Path, profile: str) -> list[str]:
    return [r["origin"] for r in _read(home) if profile in r["todo"]]


def profile_id(role: str, key: str | None) -> str:
    return "jarvis" if role == "jarvis" else f"agents:{key}"


async def forget_on_host(conn: Any, origins: list[str]) -> bool:
    """``host.site.forget`` in chunks; ``True`` when every chunk was done."""
    from snowpea_core.jarvis.vault import normalize_origin

    clean = list(dict.fromkeys(o for o in (normalize_origin(x) for x in origins) if o))
    ok = True
    for start in range(0, len(clean), FORGET_CHUNK):
        try:
            await conn.call("host.site.forget",
                            {"origins": clean[start:start + FORGET_CHUNK]}, timeout=15)
        except Exception:  # noqa: BLE001 - an older browser, a refusal: not done
            log.info("host.site.forget not done for a revoked login", exc_info=True)
            ok = False
    return ok


async def clear_chromium(context: Any, origins: list[str]) -> bool:
    """The fallback's cookies for ``origins`` (its host names) cleared."""
    clear = getattr(context, "clear_cookies", None)
    if not callable(clear):
        return False
    ok = True
    for origin in origins:
        host = urlsplit(origin).hostname
        if not host:
            continue
        try:
            await clear(domain=host)
        except Exception:  # noqa: BLE001 - an older Playwright: not done
            log.info("clearing the fallback's cookies was not done", exc_info=True)
            ok = False
    return ok


class CleanupOwed(Exception):
    """A profile still owes a revoked login's logout: it is not handed out."""


async def on_instance_ready(core: Any, inst: Any) -> bool:
    """A snowpea browser instance is up: forget what it still owes first.
    ``False`` when it owes a logout it could not do (the caller does not hand
    the browser out; the next start tries again)."""
    from snowpea_core.tools.host_tools import HOST_TOOLS

    home = Path(core.paths.home)
    profile = profile_id(inst.role, inst.key)
    origins = todo_for(home, profile)
    if not origins:
        return True
    conn = HOST_TOOLS.connection(inst.surface) if inst.surface else None
    if conn is None or getattr(conn, "closed", False):
        return False
    if await forget_on_host(conn, origins):
        done(home, profile, origins)
        return True
    return False


def chromium_opener(core: Any) -> Any:
    """The fallback's opener for Jarvis's persistent profile (see the module doc):
    raises :class:`CleanupOwed` when an owed logout could not be done, so the
    profile is not used."""

    async def opener(context: Any) -> None:
        home = Path(core.paths.home)
        origins = todo_for(home, "chromium")
        if not origins:
            return
        if not await clear_chromium(context, origins):
            raise CleanupOwed("a revoked login's cookies could not be cleared")
        done(home, "chromium", origins)

    return opener


def intend(core: Any, origins: list[str]) -> None:
    """Journal the logout of ``origins`` in every existing profile, durably, BEFORE
    the credential is revoked (review round 2: a crash between the two left
    signed-in profiles with no retry)."""
    home = Path(core.paths.home)
    record(home, origins, profiles(home))


def withdraw(core: Any, origins: list[str]) -> None:
    """The revoke did not happen: the journalled logout is not owed."""
    home = Path(core.paths.home)
    for profile in profiles(home):
        done(home, profile, origins)


async def logout(core: Any, origins: list[str]) -> bool:
    """Forget ``origins`` now in every profile that is running; the journal
    (:func:`intend`) keeps the rest for each profile's next start.
    ``True`` when nothing is owed any more."""
    from snowpea_core import browser_agents
    from snowpea_core.tools import browser_providers
    from snowpea_core.tools.host_tools import HOST_TOOLS

    home = Path(core.paths.home)
    record(home, origins, profiles(home))  # idempotent; for a caller without intend()
    service = browser_agents.service_of(core)
    for inst in list(service.instances.values()):
        if not inst.alive or inst.state != "ready" or not inst.surface:
            continue
        conn = HOST_TOOLS.connection(inst.surface)
        if conn is None or getattr(conn, "closed", False):
            continue
        if await forget_on_host(conn, origins):
            done(home, profile_id(inst.role, inst.key), origins)
    provider = browser_providers.get("local_chromium")
    live = getattr(provider, "_persistent", {}) or {}
    context = live.get(str(browser_agents.chromium_profile_dir(home)))
    if context is not None and await clear_chromium(context, origins):
        done(home, "chromium", origins)
    owed = set(pending(home))
    return not any(o in owed for o in origins)


__all__ = ["CleanupOwed", "chromium_opener", "intend", "logout", "on_instance_ready",
           "pending", "record", "withdraw"]
