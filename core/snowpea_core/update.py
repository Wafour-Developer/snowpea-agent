"""Update checking and self-upgrade (CORE-update).

Two pieces, both driven from ``system.checkUpdate`` / ``system.update``:

* :func:`check_update` asks PyPI (or the repository's git tags) what the newest
  release is, caches the answer in ``$SNOWPEA_HOME/update-check.json`` for
  :data:`CACHE_TTL_SEC`, and **never raises** — a network failure comes back as
  ``available=False`` plus an ``error`` string.
* :func:`start_update` runs the upgrade in a detached subprocess whose output
  lands in ``$SNOWPEA_HOME/logs/update.log``.  ``uv tool install`` is the
  normal path; when ``uv`` is not on PATH the recorded install method in
  ``$SNOWPEA_HOME/install.json`` (written by the installers) decides what to
  run instead, and if nothing is known the caller is handed the command to run
  by hand rather than a guess.

The daemon never restarts itself in place: an upgrade rewrites the files on
disk while the old code keeps running, so ``system.info`` reports
``restartRequired`` and ``system.restart`` shuts the daemon down for the next
launch to pick the new version up.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from snowpea_core import __version__
from snowpea_core.config.paths import Paths, resolve_home
from snowpea_core.config.settings import Settings

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.update")

#: The repository releases are cut from.
REPO = "Wafour-Developer/snowpea-agent"
REPO_URL = f"https://github.com/{REPO}"
TAGS_URL = f"https://api.github.com/repos/{REPO}/tags"
COMMITS_URL = f"https://api.github.com/repos/{REPO}/commits"
#: Not subject to the REST API's 60-requests-per-hour limit.
TAGS_ATOM_URL = f"{REPO_URL}/tags.atom"
RAW_VERSION_URL = f"https://raw.githubusercontent.com/{REPO}"
#: Distribution name on PyPI; ``system.update`` hands this to the installer.
PACKAGE = "snowpea-agent"
PYPI_URL = f"https://pypi.org/pypi/{PACKAGE}/json"

#: Every outbound request in this module gets the same short budget.
HTTP_TIMEOUT_SEC = 5.0
#: How long a cached answer is reused before the network is asked again.
CACHE_TTL_SEC = 24 * 60 * 60
#: How long the upgrade subprocess may run before the watcher gives up on it.
#: The subprocess is detached, so giving up only stops the reporting.
UPDATE_TIMEOUT_SEC = 30 * 60
#: How often the watcher looks at the upgrade subprocess.
POLL_INTERVAL_SEC = 0.1

#: Set to ``0``/``false``/``no`` to keep the daemon from checking on its own.
CHECK_ENV = "SNOWPEA_UPDATE_CHECK"

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")
_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$", re.IGNORECASE)
_GIT_SOURCE_RE = re.compile(r"^(?:git\+)?(?P<url>[^@]+?)(?:@(?P<ref>[^#]+))?(?:#.*)?$")
_TRACKED_BRANCHES = {"main", "master"}


# ---------------------------------------------------------------------------
# install provenance
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GitInstall:
    """A git branch install we can compare against GitHub safely."""

    branch: str
    installed_revision: str | None


def _is_sha(text: str | None) -> bool:
    return bool(text and _SHA_RE.match(text.strip()))


def _same_revision(left: str | None, right: str | None) -> bool:
    """True when two git SHAs are certainly the same revision.

    Only a full 40-character match counts.  Prefix matching used to be enough,
    but a 7-character abbreviation — GitHub's own default — can collide, and a
    false match skipped the ancestry ``compare`` call entirely, reporting a
    genuinely newer commit as "already on this" (CORE-fixes-v017 R7).  Being
    unsure is cheap: the caller just runs the comparison, which answers
    ``identical`` for a revision that really is the same.
    """
    if not (_is_sha(left) and _is_sha(right)):
        return False
    a, b = str(left).strip().lower(), str(right).strip().lower()
    return len(a) == len(b) == 40 and a == b


def _clean_git_url(url: str) -> str:
    cleaned = url.strip()
    if cleaned.startswith("git+"):
        cleaned = cleaned[4:]
    cleaned = cleaned.removesuffix(".git").rstrip("/").lower()
    return cleaned


def _split_git_source(source: str) -> tuple[str, str | None] | None:
    match = _GIT_SOURCE_RE.match(source.split(" @ ", 1)[-1].strip())
    if match is None:
        return None
    url = _clean_git_url(match.group("url"))
    if url != REPO_URL.lower():
        return None
    ref = match.group("ref")
    return url, ref.strip() if ref else None


def _read_direct_url_json() -> dict[str, Any]:
    """PEP 610 provenance written by pip/uv for direct URL installs."""
    try:
        text = metadata.distribution(PACKAGE).read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return {}
    except Exception:  # noqa: BLE001 - broken metadata must not break startup
        log.debug("could not read direct_url.json", exc_info=True)
        return {}
    if not text:
        return {}
    try:
        payload = json.loads(text)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def git_install_provenance(paths: Paths) -> GitInstall | None:
    """Return the current same-repo branch install, if one is known.

    A branch name alone is not enough to announce an update; we also need the
    installed commit from direct_url.json before comparing it with GitHub.
    """
    install = read_install_json(paths)
    source = str(install.get("source") or "")
    direct = _read_direct_url_json()
    direct_ref: str | None = None
    direct_revision: str | None = None
    url = direct.get("url")
    if isinstance(url, str) and _clean_git_url(url) == REPO_URL.lower():
        vcs_info = direct.get("vcs_info")
        if isinstance(vcs_info, dict) and str(vcs_info.get("vcs", "")).lower() == "git":
            requested = vcs_info.get("requested_revision")
            commit = vcs_info.get("commit_id")
            if isinstance(requested, str):
                direct_ref = requested.strip() or None
            if isinstance(commit, str) and _is_sha(commit):
                direct_revision = commit.strip()

    # A no-ref git install follows the repository's default branch (main).
    split = _split_git_source(source) if source else None
    recorded_branch = (split[1] or "main") if split is not None else None
    branch: str | None
    if direct_revision is not None and direct_ref is None:
        branch = "main"
    elif direct_ref and _is_sha(direct_ref) and recorded_branch in _TRACKED_BRANCHES:
        branch = recorded_branch
    else:
        branch = direct_ref or recorded_branch
    if branch not in _TRACKED_BRANCHES:
        return None
    return GitInstall(branch=branch, installed_revision=direct_revision)


# ---------------------------------------------------------------------------
# versions
# ---------------------------------------------------------------------------


def parse_version(text: str) -> tuple[int, int, int] | None:
    """``"v1.2.3"`` → ``(1, 2, 3)``; anything else → ``None``."""
    match = _VERSION_RE.match(text.strip())
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def is_newer(latest: str, current: str) -> bool:
    """True when ``latest`` is a strictly higher release than ``current``."""
    left, right = parse_version(latest), parse_version(current)
    if left is None or right is None:
        return False
    return left > right


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _age_seconds(checked_at: str) -> float | None:
    """Seconds since ``checked_at``, or ``None`` when it cannot be read."""
    try:
        stamp = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return (datetime.now(UTC) - stamp).total_seconds()


# ---------------------------------------------------------------------------
# cache
# ---------------------------------------------------------------------------


def read_cache(paths: Paths, *, ttl: float = CACHE_TTL_SEC) -> dict[str, Any] | None:
    """The cached answer while it is younger than ``ttl``, else ``None``."""
    try:
        payload = json.loads(paths.update_check_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    age = _age_seconds(str(payload.get("checkedAt", "")))
    if age is None or age > ttl or age < -ttl:
        return None
    return payload


def read_cache_any(paths: Paths) -> dict[str, Any] | None:
    """The cached answer whatever its age; used by ``snowpea --version``."""
    try:
        payload = json.loads(paths.update_check_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def write_cache(paths: Paths, payload: dict[str, Any]) -> None:
    """Persist one answer; a write failure is never fatal."""
    try:
        paths.ensure()
        from snowpea_core.util.atomic import write_atomic

        write_atomic(paths.update_check_json, json.dumps(payload, indent=2) + "\n")
    except OSError:  # pragma: no cover - disk failure
        log.debug("could not write %s", paths.update_check_json, exc_info=True)


def version_suffix(home: Path | str | None = None) -> str:
    """``" (update available: v0.1.2)"`` for ``snowpea --version``, or ``""``.

    Reads only the cache, so it never touches the network and never blocks.
    """
    payload = read_cache_any(Paths(home=resolve_home(home)))
    if not payload or not payload.get("available"):
        return ""
    latest = str(payload.get("latest") or "")
    if payload.get("installKey"):
        install = git_install_provenance(Paths(home=resolve_home(home)))
        if (
            install
            and payload["installKey"]
            == f"git:{install.branch}:{install.installed_revision}:{__version__}"
        ):
            return f" (update available: v{latest.lstrip('v')})"
        return ""
    if not latest or not is_newer(latest, __version__):
        return ""
    return f" (update available: v{latest.lstrip('v')})"


# ---------------------------------------------------------------------------
# the check
# ---------------------------------------------------------------------------


def _new_client() -> httpx.AsyncClient:
    """The HTTP client both lookups use; patched wholesale in tests."""
    return httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SEC,
        follow_redirects=True,
        headers={"User-Agent": f"snowpea-agent/{__version__}"},
    )


async def _pypi_latest(client: httpx.AsyncClient) -> str | None:
    """Newest version on PyPI, or ``None`` when the project is not there."""
    response = await client.get(PYPI_URL)
    if response.status_code != 200:
        return None
    payload = response.json()
    version = (payload.get("info") or {}).get("version") if isinstance(payload, dict) else None
    return str(version) if version else None


class LookupFailed(Exception):
    """Every source for a lookup failed; ``str(exc)`` is a plain-words reason."""


#: ``git ls-remote`` gets this long; the HTTP sources get HTTP_TIMEOUT_SEC.
LS_REMOTE_TIMEOUT_SEC = 10.0
_TAG_NAME_RE = re.compile(r"v\d+\.\d+\.\d+[^\s<>\"/]*")


def _header(response: Any, name: str) -> str | None:
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    try:
        value = headers.get(name)
    except Exception:  # noqa: BLE001 - odd header containers
        return None
    return str(value) if value is not None else None


def _is_rate_limited(response: Any) -> bool:
    status = getattr(response, "status_code", 0)
    if status == 429:
        return True
    if status != 403:
        return False
    if _header(response, "X-RateLimit-Remaining") == "0" or _header(response, "Retry-After"):
        return True
    try:
        return "rate limit" in str(response.text).lower()
    except Exception:  # noqa: BLE001
        return False


def _reset_clock(response: Any) -> str | None:
    """Local ``HH:MM`` when GitHub says the limit lifts, if it says."""
    try:
        reset = _header(response, "X-RateLimit-Reset")
        if reset:
            return datetime.fromtimestamp(int(reset)).strftime("%H:%M")
        wait = _header(response, "Retry-After")
        if wait:
            return datetime.fromtimestamp(time.time() + int(wait)).strftime("%H:%M")
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _http_problem(response: Any) -> tuple[str, str]:
    """``(kind, words)`` for a non-200 answer; kind orders what we report."""
    if _is_rate_limited(response):
        clock = _reset_clock(response)
        tail = f"; try again after {clock}" if clock else "; try again later"
        return "rate", f"GitHub limited update checks from this network{tail}"
    return "http", f"GitHub answered {getattr(response, 'status_code', '?')}"


def _failure_words(problems: list[tuple[str, str]]) -> str:
    """The most useful reason out of every source's problem."""
    for kind in ("rate", "http", "net"):
        for found, words in problems:
            if found == kind:
                return words
    return "could not reach GitHub"


def _best_tag(names: list[str]) -> tuple[str | None, str | None]:
    best: tuple[tuple[int, int, int], str] | None = None
    for name in names:
        parsed = parse_version(name)
        if parsed is not None and (best is None or parsed > best[0]):
            best = (parsed, name)
    if best is None:
        return None, None
    return ".".join(str(part) for part in best[0]), best[1]


def _atom_tag_names(text: str) -> list[str]:
    """Tag names from GitHub's ``tags.atom`` (``<title>`` or the ``/tag/`` link)."""
    import xml.etree.ElementTree as ET  # noqa: N817, S405 - stdlib, GitHub feed only

    root = ET.fromstring(text)  # noqa: S314
    names: list[str] = []
    for entry in root.iter():
        if not entry.tag.endswith("}entry") and entry.tag != "entry":
            continue
        for child in entry:
            local = child.tag.rsplit("}", 1)[-1]
            if local == "title" and child.text:
                names.append(child.text.strip())
            elif local == "link":
                href = child.get("href") or ""
                if "/releases/tag/" in href:
                    names.append(href.rsplit("/releases/tag/", 1)[-1])
    return names


def _ls_remote_sync(*patterns: str) -> str:
    """``git ls-remote`` stdout; argv only, no prompts, no credential helper."""
    if not git_usable():
        raise OSError("git is not available")
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    env.pop("SSH_ASKPASS", None)
    argv = ["git", "-c", "credential.helper=", "ls-remote", f"{REPO_URL}.git", *patterns]
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        argv,
        capture_output=True,
        text=True,
        timeout=LS_REMOTE_TIMEOUT_SEC,
        check=False,
        env=env,
        stdin=subprocess.DEVNULL,
    )
    if done.returncode != 0:
        raise OSError(f"git ls-remote failed ({done.returncode})")
    return done.stdout


async def _ls_remote(*patterns: str) -> str:
    return await asyncio.to_thread(_ls_remote_sync, *patterns)


async def _git_latest(client: httpx.AsyncClient) -> tuple[str | None, str | None]:
    """``(version, tag)`` of the highest ``vX.Y.Z`` tag in the repository.

    The REST API is tried first, then the tags Atom feed and ``git ls-remote``
    (neither counts against the API's per-IP limit).  ``(None, None)`` means a
    source answered and listed no version tag; :class:`LookupFailed` means
    nothing answered at all.
    """
    problems: list[tuple[str, str]] = []

    try:
        response = await client.get(TAGS_URL, headers={"Accept": "application/vnd.github+json"})
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, list):
                return _best_tag(
                    [str(i.get("name", "")) for i in payload if isinstance(i, dict)]
                )
            problems.append(("http", "GitHub answered something unexpected"))
        else:
            problems.append(_http_problem(response))
    except Exception:  # noqa: BLE001 - fall through to the next source
        log.debug("tags API failed", exc_info=True)
        problems.append(("net", "could not reach GitHub"))

    try:
        response = await client.get(TAGS_ATOM_URL)
        if response.status_code == 200:
            return _best_tag(_atom_tag_names(response.text))
        problems.append(_http_problem(response))
    except Exception:  # noqa: BLE001 - includes XML parse errors
        log.debug("tags feed failed", exc_info=True)
        problems.append(("net", "could not reach GitHub"))

    try:
        out = await _ls_remote("--tags")
        names = []
        for line in out.splitlines():
            ref = line.split("\t", 1)[-1].strip()
            if ref.startswith("refs/tags/"):
                names.append(ref[len("refs/tags/") :].removesuffix("^{}"))
        return _best_tag(names)
    except Exception:  # noqa: BLE001 - git missing, offline, timeout
        log.debug("git ls-remote failed", exc_info=True)
        problems.append(("net", "could not reach GitHub"))

    raise LookupFailed(_failure_words(problems))


async def _branch_head(client: httpx.AsyncClient, branch: str) -> str:
    """Newest commit SHA on ``branch``; API first, ``git ls-remote`` second."""
    problem: tuple[str, str]
    try:
        response = await client.get(f"{COMMITS_URL}/{branch}")
        if response.status_code == 200:
            sha = response.json().get("sha")
            if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                return sha
            raise ValueError("GitHub returned an invalid commit")
        problem = _http_problem(response)
    except ValueError:
        raise
    except Exception:  # noqa: BLE001
        log.debug("commits API failed", exc_info=True)
        problem = ("net", "could not reach GitHub")
    try:
        out = await _ls_remote(f"refs/heads/{branch}")
        for line in out.splitlines():
            sha, _tab, ref = line.partition("\t")
            if ref.strip() == f"refs/heads/{branch}" and re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                return sha
    except Exception:  # noqa: BLE001
        log.debug("git ls-remote failed", exc_info=True)
    raise LookupFailed(problem[1] if problem[0] != "net" else "could not reach GitHub")


async def _git_version_at(client: httpx.AsyncClient, revision: str) -> str | None:
    """Package version declared by an exact repository revision."""
    response = await client.get(f"{RAW_VERSION_URL}/{revision}/core/snowpea_core/__init__.py")
    if response.status_code != 200:
        return None
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', response.text, re.MULTILINE)
    return match.group(1) if match and parse_version(match.group(1)) else None


def _answer(
    *,
    latest: str,
    channel: str,
    source: str,
    release_url: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    current = __version__
    return {
        "current": current,
        "latest": latest,
        "available": error is None and is_newer(latest, current),
        "channel": channel,
        "source": source,
        "releaseUrl": release_url,
        "checkedAt": _utc_now(),
        "cached": False,
        "error": error,
    }


async def _check_git_branch(paths: Paths, install: GitInstall, force: bool) -> dict[str, Any]:
    revision = install.installed_revision
    source = f"git+{REPO_URL}@{install.branch}"
    if not revision:
        return _answer(
            latest=__version__,
            channel="git",
            source=source,
            error="cannot determine the installed git revision; reinstall from main",
        )
    key = f"git:{install.branch}:{revision}:{__version__}"
    cached = None if force else read_cache(paths)
    # A *negative* answer is safe to cache: nothing will be installed from it.
    # A positive one is not — a force-push inside the 24h window would have it
    # offering a commit whose ancestry was never re-checked (R8).
    if (
        cached
        and cached.get("installKey") == key
        and not cached.get("error")
        and not cached.get("available")
    ):
        return {**cached, "cached": True}
    try:
        async with _new_client() as client:
            latest = await _branch_head(client, install.branch)
            available = False
            if not _same_revision(revision, latest):
                try:
                    compared = await client.get(
                        f"https://api.github.com/repos/{REPO}/compare/{revision}...{latest}"
                    )
                except Exception as exc:  # noqa: BLE001
                    raise LookupFailed("could not reach GitHub") from exc
                if compared.status_code != 200:
                    # Ancestry cannot be verified without the API; never offer
                    # an unverified commit, and say why in plain words.
                    raise LookupFailed(_http_problem(compared)[1])
                status = compared.json().get("status")
                if status not in ("ahead", "behind", "identical"):
                    raise ValueError("branch history diverged; refusing an automatic replacement")
                available = status == "ahead"
            # A branch install tracks commits, but the prompt should still name
            # a newer release version when the branch contains one.  Otherwise
            # an old daemon misleadingly offers "v0.1.2+newsha from
            # v0.1.2+oldsha" even when that new commit is the v0.1.3 release.
            # This runs inside the ``async with``: a closed client refuses the
            # request, and the failure below would hide it.  Tag discovery is
            # presentation-only: a failure must not invalidate the ancestry check.
            display_version = __version__
            try:
                commit_version = await _git_version_at(client, latest)
                if commit_version and is_newer(commit_version, display_version):
                    display_version = commit_version
            except Exception:  # noqa: BLE001 - commit updates work without tags
                log.debug("could not read the version at the update commit", exc_info=True)
        answer = _answer(
            latest=f"{display_version}+{latest[:8]}",
            channel="git",
            source=f"git+{REPO_URL}@{latest}",
            release_url=f"{REPO_URL}/commit/{latest}",
        )
        answer.update(
            current=f"{__version__}+{revision[:8]}",
            available=available,
            installKey=key,
            trackingSource=source,
        )
        write_cache(paths, answer)
        return answer
    except Exception as exc:  # noqa: BLE001 - never break startup on a network error
        return _answer(latest=__version__, channel="git", source=source, error=str(exc))


async def check_update(paths: Paths, settings: Settings, *, force: bool = False) -> dict[str, Any]:
    """Answer ``system.checkUpdate``. Never raises.

    ``force`` skips the cache.  The configured channel (``updates.channel``)
    pins the source; ``"auto"`` prefers PyPI and uses the repository's git tags
    when the package is not published there.
    """
    current = __version__
    configured = str(getattr(settings.updates, "channel", "auto") or "auto").lower()

    install = git_install_provenance(paths) if configured != "pypi" else None
    if install is not None:
        return await _check_git_branch(paths, install, force)

    if not force:
        cached = read_cache(paths)
        # An error answer is retried on the next check, never served from cache.
        if (
            cached is not None
            and not cached.get("error")
            and not cached.get("installKey")
            and cached.get("configured", "auto") == configured
        ):
            answer = dict(cached)
            answer["current"] = current
            answer["cached"] = True
            answer["available"] = not answer.get("error") and is_newer(
                str(answer.get("latest") or current), current
            )
            return answer

    try:
        async with _new_client() as client:
            latest: str | None = None
            tag: str | None = None
            channel = "git"
            if configured != "git":
                latest = await _pypi_latest(client)
                if latest is not None:
                    channel = "pypi"
            if latest is None:
                channel = "git"
                latest, tag = await _git_latest(client)
    except Exception as exc:  # noqa: BLE001 - a check must never break a caller
        log.debug("update check failed", exc_info=True)
        return _answer(
            latest=current,
            channel="pypi" if configured == "pypi" else "git",
            source=PACKAGE if configured == "pypi" else f"git+{REPO_URL}",
            error=str(exc) if isinstance(exc, LookupFailed) else f"{type(exc).__name__}: {exc}",
        )

    if latest is None:
        return _answer(
            latest=current,
            channel="git",
            source=f"git+{REPO_URL}",
            error="no published release could be found",
        )

    if channel == "pypi":
        answer = _answer(
            latest=latest,
            channel="pypi",
            source=PACKAGE,
            release_url=f"https://pypi.org/project/{PACKAGE}/{latest}/",
        )
    else:
        ref = tag or f"v{latest}"
        answer = _answer(
            latest=latest,
            channel="git",
            source=f"git+{REPO_URL}@{ref}",
            release_url=f"{REPO_URL}/releases/tag/{ref}",
        )
    answer["configured"] = configured
    write_cache(paths, answer)
    return answer


def check_enabled(settings: Settings) -> bool:
    """Whether the daemon may check on its own; the env var wins."""
    override = os.environ.get(CHECK_ENV)
    if override is not None:
        return override.strip().lower() not in ("0", "false", "no", "off")
    return bool(getattr(settings.updates, "check", True))


# ---------------------------------------------------------------------------
# the upgrade
# ---------------------------------------------------------------------------


def read_install_json(paths: Paths) -> dict[str, Any]:
    """``$SNOWPEA_HOME/install.json``, or ``{}`` when it is absent or corrupt.

    ``utf-8-sig``: Windows PowerShell's ``Set-Content -Encoding utf8`` (what
    ``install.ps1`` uses) writes a byte-order mark, which ``json`` refuses.
    """
    try:
        payload = json.loads(paths.install_json.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


#: The image-downscaling extra (Pillow).  Carried through every upgrade path,
#: or an upgrade would silently drop the downscaling the installers put there.
IMAGES_EXTRA = "images"


def with_images(source: str) -> str:
    """``source`` with the ``images`` extra requested.

    A URL needs the PEP 508 direct-reference form (``name[extra] @ url``); a
    path or a plain package name takes the extra on the end.  A source that
    already asks for an extra is left alone.
    """
    if "[" in source:
        return source
    if "://" in source:
        return f"{PACKAGE}[{IMAGES_EXTRA}] @ {source}"
    return f"{source}[{IMAGES_EXTRA}]"


def write_install_json(paths: Paths, method: str, source: str) -> None:
    """Record how snowpea was installed (used by the installers and tests)."""
    paths.ensure()
    payload = {"method": method, "source": source, "time": _utc_now()}
    from snowpea_core.util.atomic import write_atomic

    write_atomic(paths.install_json, json.dumps(payload, indent=2) + "\n")


#: The official uv installers, the same ones ``installer/install.sh`` runs.
UV_INSTALL_SH = "https://astral.sh/uv/install.sh"
UV_INSTALL_PS1 = "https://astral.sh/uv/install.ps1"

#: What ``uv tool install`` is told to run on: the package's ``requires-python``.
#: Without it uv takes the first interpreter it finds, and a Mac's system
#: Python 3.9 ends the install with "no solution" instead of uv downloading one.
UV_PYTHON = ">=3.11"

_RELEASE_TAG_RE = re.compile(r"^v(?P<version>\d+\.\d+\.\d+)$")


def _on_windows() -> bool:
    return os.name == "nt"


def uv_bin_dir() -> Path:
    """Where uv puts its own binary and the tools it installs: ``~/.local/bin``."""
    return Path.home() / ".local" / "bin"


def find_uv() -> str | None:
    """``uv`` on PATH, else where its installer puts it.

    An app opened from Finder or the dock hands the daemon a bare PATH, so a
    uv the user installed in ``~/.local/bin`` is not on it.
    """
    if shutil.which("uv"):
        return "uv"
    exe = "uv.exe" if _on_windows() else "uv"
    for folder in (
        os.environ.get("UV_INSTALL_DIR"),
        os.environ.get("XDG_BIN_HOME"),
        str(uv_bin_dir()),
        str(Path.home() / ".cargo" / "bin"),
    ):
        if folder and (Path(folder) / exe).is_file():
            return str(Path(folder) / exe)
    return None


def git_usable() -> bool:
    """True when ``git`` can actually run.

    A Mac without the Xcode command line tools still has ``/usr/bin/git``: a
    stub that opens the tools installer and fails, so it is only trusted when
    ``xcode-select -p`` finds the tools.
    """
    if not shutil.which("git"):
        return False
    if sys.platform != "darwin":
        return True
    try:
        found = subprocess.run(  # noqa: S603 - fixed argv
            ["xcode-select", "-p"], capture_output=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return found.returncode == 0


def installable_source(source: str) -> str:
    """``source``, or the release's wheel when installing it would need git.

    A ``git+…@vX.Y.Z`` source makes uv clone the repository, and a machine
    with only the desktop app has no git (a bare Mac answers with the Xcode
    tools prompt).  Every release publishes its wheel, so that is installed
    instead; anything that is not a release tag is left alone.
    """
    split = _split_git_source(source)
    if split is None or git_usable():
        return source
    _url, ref = split
    match = _RELEASE_TAG_RE.match(ref or "")
    if match is None:
        return source
    version = match.group("version")
    return f"{REPO_URL}/releases/download/{ref}/snowpea_agent-{version}-py3-none-any.whl"


def python_args(platform: str | None = None) -> list[str]:
    """The ``uv tool install`` flags that pick the Python to run snowpea on.

    On macOS only uv's own downloaded Pythons: ``/usr/bin/python3`` is a stub
    on a Mac without the command line tools, and touching it opens the Xcode
    tools dialog in front of the user (addendum 26).
    """
    flags = ["--python", UV_PYTHON]
    if (platform or sys.platform) == "darwin":
        flags += ["--python-preference", "only-managed"]
    return flags


def bootstrap_command(requirement: str) -> list[str]:
    """Install uv with its official installer, then snowpea with it.

    For a machine with only the desktop app: the update button has to work
    there too.  uv goes to ``~/.local/bin`` without touching shell profiles
    (``UV_NO_MODIFY_PATH``); the desktop app looks for the core there.
    """
    folder = str(uv_bin_dir())
    if _on_windows():
        uv = str(Path(folder) / "uv.exe")
        script = (
            f"$env:UV_INSTALL_DIR='{folder}'; $env:UV_NO_MODIFY_PATH='1'; "
            f"irm {UV_INSTALL_PS1} | iex; "
            f"& '{uv}' tool install --force --reinstall --python '{UV_PYTHON}' "
            f"'{requirement}'; exit $LASTEXITCODE"
        )
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "ByPass", "-Command", script]
    script = (
        '(curl -LsSf "$1" || wget -qO- "$1") '
        '| env UV_INSTALL_DIR="$2" UV_NO_MODIFY_PATH=1 sh '
        '&& shift 2 && "$UV_DIR/uv" tool install --force --reinstall "$@"'
    )
    return [
        "sh",
        "-c",
        'UV_DIR="$2"; ' + script,
        "sh",
        UV_INSTALL_SH,
        folder,
        *python_args(),
        requirement,
    ]


def update_command(paths: Paths, source: str) -> list[str] | None:
    """The argv that upgrades snowpea to ``source``, or ``None`` if unknown.

    ``uv tool install`` is how the installers put snowpea on the machine, so it
    is what the upgrade uses whenever uv can be found.  Otherwise the method the
    installer recorded in ``install.json`` decides.  With no uv and no other
    record — a machine with only the desktop app — uv is installed first, so
    the update button works there as well.  ``None`` is left for a recorded
    method whose tool is missing (pipx), where a manual command is clearer.
    """
    method = str(read_install_json(paths).get("method", "")).strip().lower()
    requirement = with_images(installable_source(source))
    uv = find_uv()
    if uv:
        return [uv, "tool", "install", "--force", "--reinstall", *python_args(), requirement]
    if method == "pipx":
        return ["pipx", "install", "--force", requirement] if shutil.which("pipx") else None
    # A frozen core (the desktop app's bundle) is no Python: ``exe -m pip``
    # would start another daemon, so it installs uv like a bare machine.
    if method == "pip" and not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "pip", "install", "--upgrade", requirement]
    return bootstrap_command(requirement)


def manual_command(source: str) -> str:
    """What to tell the user to run when nothing can be run for them."""
    return shlex.join(
        ["uv", "tool", "install", "--force", "--reinstall", *python_args(), with_images(source)]
    )


def start_update(paths: Paths, command: list[str]) -> subprocess.Popen[bytes]:
    """Spawn the upgrade detached, appending its output to ``logs/update.log``.

    The parent's copy of the log handle is closed as soon as the child has its
    own dup of it, so a long upgrade never keeps a file object alive here.
    """
    paths.ensure()
    from snowpea_core.util.atomic import open_append

    handle = open_append(paths.update_log, binary=True)
    try:
        handle.write(f"\n=== {_utc_now()} {shlex.join(command)}\n".encode())
        handle.flush()
        return subprocess.Popen(  # noqa: S603 - argv is built above, never user text
            command,
            stdout=handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            cwd=str(paths.home),
            # No console window flashing up on Windows (0, ignored, elsewhere).
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    finally:
        handle.close()


def uv_tool_dir() -> Path:
    """uv's tools directory: ``UV_TOOL_DIR``, else ``$XDG_DATA_HOME/uv/tools``."""
    explicit = os.environ.get("UV_TOOL_DIR")
    if explicit:
        return Path(explicit)
    data = os.environ.get("XDG_DATA_HOME")
    base = Path(data) if data else Path.home() / ".local" / "share"
    return base / "uv" / "tools"


def uv_tool_bin_dir() -> Path:
    """Where uv links executables: ``UV_TOOL_BIN_DIR``, ``XDG_BIN_HOME``, ``~/.local/bin``."""
    return Path(os.environ.get("UV_TOOL_BIN_DIR") or os.environ.get("XDG_BIN_HOME") or uv_bin_dir())


def clear_quarantine(paths: Paths, platform: str | None = None) -> None:
    """macOS: drop ``com.apple.quarantine`` from the engine ``uv tool install`` just wrote.

    A quarantine-enabled GUI parent makes macOS tag every installed file, and
    Gatekeeper then refuses to load the venv's native ``.so`` files.  Only the
    tool's own directory and the ``snowpea`` entry point are touched, never the
    whole bin dir.  Best effort: a failure is logged and never fails the update.
    """
    if (platform or sys.platform) != "darwin":
        return
    tools = uv_tool_dir()
    tool = tools / PACKAGE
    entry = uv_tool_bin_dir() / "snowpea"
    try:
        from snowpea_core.util.atomic import open_append

        with open_append(paths.update_log, binary=True) as handle:
            for target in (tool, entry):
                try:
                    if not target.exists():
                        continue
                    if target is tool and tools.resolve() not in target.resolve().parents:
                        continue
                    done = subprocess.run(  # noqa: S603 - fixed argv, exact path
                        ["xattr", "-dr", "com.apple.quarantine", str(target)],
                        capture_output=True,
                        timeout=120,
                        check=False,
                    )
                    line = f"=== xattr -dr com.apple.quarantine {target} -> {done.returncode}\n"
                    handle.write(line.encode())
                except (OSError, subprocess.SubprocessError) as exc:
                    handle.write(f"=== xattr {target} failed: {exc}\n".encode())
    except Exception:  # noqa: BLE001 - best effort, never fails the update
        log.debug("could not clear the quarantine flag", exc_info=True)


def replaces_running_core() -> bool:
    """True on Windows when the upgrade would rewrite the files this core runs from.

    ``uv tool install --force`` removes the tool's ``Scripts`` folder, which a
    running core keeps open: Windows refuses ("os error 5") and the update
    fails. A frozen (bundled) core runs from elsewhere and is not affected.
    """
    if not _on_windows() or getattr(sys, "frozen", False):
        return False
    return "snowpea-agent" in {part.lower() for part in Path(sys.executable).parts}


#: Waits for the core (and the launcher that started it) to exit, runs the
#: upgrade, then starts the core again with the same arguments and port, so
#: a client waiting on that port reconnects to the new code.
WINDOWS_UPDATE_HELPER = r"""
param([string]$Plan)
$p = Get-Content -Raw -Encoding UTF8 $Plan | ConvertFrom-Json
$deadline = (Get-Date).AddSeconds(120)
# The core and every launcher above it (snowpea-core.exe, the venv's
# python.exe): each keeps the tool's files open until it exits.
$wait = @()
$id = [int]$p.pid
while ($id) {
  $row = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue
  if (-not $row) { break }
  if ($row.Name -notlike 'snowpea-core*' -and $row.Name -notlike 'python*') { break }
  $wait += $id
  $id = [int]$row.ParentProcessId
}
foreach ($id in $wait) {
  while ((Get-Process -Id $id -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $deadline)) {
    Start-Sleep -Milliseconds 300
  }
}
Start-Sleep -Seconds 1
$cmd = @($p.command)
$rest = @()
if ($cmd.Length -gt 1) { $rest = $cmd[1..($cmd.Length - 1)] }
& $cmd[0] @rest *>> $p.log
Add-Content -Path $p.log -Value "=== exit $LASTEXITCODE"
$quoted = @($p.args) | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }
# CreateProcess with CREATE_NO_WINDOW: Start-Process -WindowStyle Hidden is
# only a hint, and Windows Terminal (the default on Windows 11) ignores it.
$si = New-Object System.Diagnostics.ProcessStartInfo
$si.FileName = $p.exe
$si.Arguments = ($quoted -join ' ')
$si.UseShellExecute = $false
$si.CreateNoWindow = $true
$si.WorkingDirectory = $p.cwd
$core = [System.Diagnostics.Process]::Start($si)
# Until the new core writes its own advert, daemon.json names a live process:
# a client that sees "restarting" with a dead pid takes the home for its own.
try {
  $ad = Get-Content -Raw -Encoding UTF8 $p.advert | ConvertFrom-Json
  if ($ad.restarting -and [int]$ad.pid -eq $PID) {
    $ad.pid = $core.Id
    $tmp = "$($p.advert).helper"
    [IO.File]::WriteAllText($tmp, ($ad | ConvertTo-Json -Depth 4))
    Move-Item -Force $tmp $p.advert
  }
} catch {}
"""


def relaunch_argv(argv: list[str], port: int, home: Path | None = None) -> list[str]:
    """``argv`` (without the program) pinned to ``port``, so clients find it again.

    With ``home``, an argv that names no ``--home`` gets this one: a core that
    found its home through ``SNOWPEA_HOME`` comes back in the same home even
    if whatever starts it again lacks that variable (field fix 2026-12-08).
    """
    out: list[str] = []
    skip = False
    for index, item in enumerate(argv):
        if skip:
            skip = False
            continue
        if item == "--port" and index + 1 < len(argv):
            skip = True
            continue
        if item.startswith("--port="):
            continue
        out.append(item)
    named = any(
        item in ("--home", "--state-dir") or item.startswith(("--home=", "--state-dir="))
        for item in out
    )
    if home is not None and not named:
        out += ["--home", str(home)]
    return [*out, "--port", str(port)]


def start_windows_update(
    paths: Paths, command: list[str], *, port: int, pid: int
) -> subprocess.Popen[bytes]:
    """Hand the upgrade to a hidden PowerShell that outlives this core.

    The caller stops the core (``pid``) next; the helper waits for it and the
    launchers above it, upgrades, and starts the new core on the same port.
    """
    paths.ensure()
    from snowpea_core.util.atomic import write_atomic

    helper = paths.home / "update-helper.ps1"
    write_atomic(helper, WINDOWS_UPDATE_HELPER)
    # Data goes through a file: JSON on a PowerShell command line loses its quotes.
    plan = paths.home / "update-plan.json"
    write_atomic(
        plan,
        json.dumps(
            {
                "pid": pid,
                "log": str(paths.update_log),
                "exe": str(Path(sys.executable).with_name("snowpea-core.exe")),
                "args": relaunch_argv(sys.argv[1:], port, paths.home),
                "cwd": str(paths.home),
                "advert": str(paths.daemon_json),
                "command": command,
            }
        ),
        encoding="utf-8",
    )
    from snowpea_core.util.atomic import open_append
    from snowpea_core.util.frozen_env import frozen_child_env

    with open_append(paths.update_log, binary=True) as handle:
        handle.write(
            f"\n=== {_utc_now()} (after the core exits) {shlex.join(command)}\n".encode()
        )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    return subprocess.Popen(  # noqa: S603 - argv is built here, never user text
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(helper),
            "-Plan",
            str(plan),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=str(paths.home),
        creationflags=flags,
        # The helper starts this executable again: not as a PyInstaller worker.
        env=frozen_child_env(),
    )


async def notify_progress(
    core: Core, phase: str, message: str, *, self_restart: bool = False
) -> None:
    """Broadcast ``system.updateProgress`` to every connected client."""
    hub = getattr(core, "hub", None)
    if hub is None:  # pragma: no cover - a core without a hub is a test double
        return
    payload: dict[str, Any] = {"phase": phase, "message": message}
    if self_restart:
        payload["selfRestart"] = True
    try:
        await hub.notify("system.updateProgress", payload)
    except Exception:  # noqa: BLE001 - a dead socket must not break the upgrade
        log.debug("could not broadcast updateProgress", exc_info=True)


async def wait_for_exit(
    process: subprocess.Popen[bytes],
    *,
    timeout: float = UPDATE_TIMEOUT_SEC,
    poll_interval: float = POLL_INTERVAL_SEC,
) -> int | None:
    """Poll ``process`` until it exits; ``None`` when ``timeout`` runs out.

    Deliberately a poll rather than ``asyncio.to_thread(process.wait)``: a
    thread parked in ``wait()`` cannot be cancelled, so an installer that hung
    would keep a non-daemon executor thread alive for the life of the process
    (and block interpreter shutdown with it). Polling makes the wait ordinary
    cancellable async work, which is what ``Daemon.stop`` relies on.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        code = process.poll()
        if code is not None:
            return code
        if loop.time() >= deadline:
            return None
        await asyncio.sleep(poll_interval)


async def watch_update(
    core: Core,
    process: subprocess.Popen[bytes],
    latest: str,
    tracking_source: str | None = None,
    version_reader: Callable[[], str | None] | None = None,
) -> None:
    """Wait for the upgrade to finish, then announce ``done`` or ``failed``.

    ``version_reader`` exists so callers — tests above all — can say what the
    freshly installed executable reports without shelling out to whatever
    ``snowpea`` happens to be on the host's PATH (CORE-fixes-v017 F2).
    """
    code = await wait_for_exit(process)
    if code is None:
        await notify_progress(
            core,
            "failed",
            f"the upgrade did not finish within {UPDATE_TIMEOUT_SEC:.0f}s; "
            f"see {core.paths.update_log}",
        )
        return
    if code == 0:
        if tracking_source:
            try:
                method = str(read_install_json(core.paths).get("method") or "uv")
                write_install_json(core.paths, method, tracking_source)
            except OSError:
                log.warning("could not persist update tracking source", exc_info=True)
        clear_quarantine(core.paths)
        core.restart_required = True
        read_version = version_reader or installed_cli_version
        installed = read_version() or latest.lstrip("v")
        await notify_progress(core, "done", f"updated to v{installed}")
    else:
        await notify_progress(
            core, "failed", f"the upgrade exited with status {code}; see {core.paths.update_log}"
        )


def installed_cli_version() -> str | None:
    """Ask the freshly replaced executable what version is now on disk."""
    executable = shutil.which("snowpea")
    if not executable:
        return None
    try:
        completed = subprocess.run(  # noqa: S603 - executable came from PATH
            [executable, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\bsnowpea\s+v?([0-9]+\.[0-9]+\.[0-9]+)", completed.stdout)
    return match.group(1) if completed.returncode == 0 and match else None


async def background_check(core: Core) -> None:
    """The daemon's own daily check; swallows everything it can go wrong with."""
    try:
        answer = await check_update(core.paths, core.settings)
    except Exception:  # noqa: BLE001 - defensive: check_update already catches
        log.debug("background update check failed", exc_info=True)
        return
    if answer.get("available"):
        log.info("snowpea v%s is available (running v%s)", answer["latest"], answer["current"])


__all__ = [
    "CACHE_TTL_SEC",
    "CHECK_ENV",
    "HTTP_TIMEOUT_SEC",
    "IMAGES_EXTRA",
    "PACKAGE",
    "POLL_INTERVAL_SEC",
    "PYPI_URL",
    "REPO",
    "REPO_URL",
    "TAGS_URL",
    "UPDATE_TIMEOUT_SEC",
    "background_check",
    "check_enabled",
    "check_update",
    "is_newer",
    "manual_command",
    "notify_progress",
    "parse_version",
    "read_cache",
    "read_cache_any",
    "read_install_json",
    "with_images",
    "start_update",
    "update_command",
    "version_suffix",
    "wait_for_exit",
    "watch_update",
    "write_cache",
    "write_install_json",
]
