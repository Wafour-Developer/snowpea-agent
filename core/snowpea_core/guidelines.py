"""The person's global guidelines, ``$SNOWPEA_HOME/AGENTS.md`` (M90 §17, WPG).

One file, exactly this path: no walking, no other names.  It is merged into
every session's context block before the project's own instruction files
(:func:`snowpea_core.prompts.environment.build_project_context`), it is never
cut there, and only a person changes it (``guidelines.set``, or their own
editor).  Agents cannot write it: :func:`refusal` is the hard deny the agent
loop applies to every file-writing tool, in every mode, checks on or off.

What the daemon remembers, under ``$SNOWPEA_HOME/guidelines/``:

``AGENTS.last.md``
    The last version the daemon saw through snowpea (a save, or the first
    look).  An edit made outside snowpea is diffed against it.
``state.json``
    ``{"sha256": <the version the daemon knows>, "lastOutside": {...}?}``, so a
    change made while the daemon was down is still noticed at the next start.

An outside edit takes effect at once (owner decision Q12): the next prompt
reads the new text, ``guidelines.changed {by: "outside"}`` tells every
surface, and ``guidelines.get`` reports ``lastOutside`` until the next save.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from snowpea_core.util import pathcase

log = logging.getLogger("snowpea.guidelines")

#: The file, directly under ``$SNOWPEA_HOME``.
FILE_NAME = "AGENTS.md"
#: The daemon's own records about it.
DIR_NAME = "guidelines"
LAST_NAME = "AGENTS.last.md"
STATE_NAME = "state.json"

#: ``agent.globalGuidelinesMaxChars``: the save cap (about 2 500 tokens).  A
#: file grown past it outside snowpea is still loaded whole.
DEFAULT_MAX_CHARS = 10_000

#: What an agent is told when a file tool aims at the file.
REFUSAL = "the global guidelines are edited by the person in Settings"

#: The note on the person-only card for a command naming the file.
ASK_NOTE = ("names your global guidelines ($SNOWPEA_HOME/AGENTS.md); only you can answer "
            "this, never Jarvis or a saved rule")

#: A project file whose text is the global text, in the prompt.
SAME_MARKER = "(same as the global guidelines)"

#: The digest of a missing (or empty) file.
EMPTY_SHA = hashlib.sha256(b"").hexdigest()


def path_for(home: str | os.PathLike[str]) -> Path:
    """``<home>/AGENTS.md`` (``home`` as given, ``~`` expanded)."""
    return Path(os.path.expanduser(os.fspath(home))) / FILE_NAME


def _dir(home: str | os.PathLike[str]) -> Path:
    return Path(os.path.expanduser(os.fspath(home))) / DIR_NAME


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_raw(home: str | os.PathLike[str]) -> str:
    """The file's text as stored; ``""`` when missing or unreadable."""
    path = path_for(home)
    try:
        if not path.is_file():
            return ""
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        log.debug("could not read %s", path, exc_info=True)
        return ""


#: ``path`` -> ``((mtime_ns, size, inode), sha256)``: the file is re-hashed only
#: when a cheap ``stat`` says it moved.
_DIGESTS: dict[str, tuple[tuple[int, int, int], str]] = {}


def _stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size, info.st_ino)


def digest(home: str | os.PathLike[str], *, fresh: bool = False) -> str:
    """SHA-256 of the file's bytes (:data:`EMPTY_SHA` when missing).

    Cached on ``(mtime, size, inode)``; ``fresh`` always re-reads (a save's
    stale-base check must not trust the cache).
    """
    path = path_for(home)
    key = str(path)
    stamp = _stamp(path)
    if stamp is None:
        _DIGESTS.pop(key, None)
        return EMPTY_SHA
    cached = _DIGESTS.get(key)
    if not fresh and cached is not None and cached[0] == stamp:
        return cached[1]
    value = sha256_text(read_raw(home))
    _DIGESTS[key] = (stamp, value)
    return value


# -- settings -----------------------------------------------------------------


def _agent_settings(core: Any) -> Any:
    try:
        return core.settings.agent
    except AttributeError:
        return None


def enabled(core: Any) -> bool:
    """``agent.globalGuidelines`` (default on); off without a core."""
    if core is None or getattr(getattr(core, "paths", None), "home", None) is None:
        return False
    return bool(getattr(_agent_settings(core), "globalGuidelines", True))


def max_chars(core: Any) -> int:
    """``agent.globalGuidelinesMaxChars`` (default 10 000)."""
    value = getattr(_agent_settings(core), "globalGuidelinesMaxChars", None)
    try:
        number = int(value) if value is not None else DEFAULT_MAX_CHARS
    except (TypeError, ValueError):
        number = DEFAULT_MAX_CHARS
    return number if number > 0 else DEFAULT_MAX_CHARS


def home_of(core: Any) -> Path | None:
    home = getattr(getattr(core, "paths", None), "home", None)
    return Path(home) if home is not None else None


def for_prompt(core: Any) -> tuple[Path | None, str]:
    """``(home, digest)`` when the prompt should carry the global block, else ``(None, "")``."""
    if not enabled(core):
        return None, ""
    home = home_of(core)
    if home is None:
        return None, ""
    return home, digest(home)


def shown_path(home: str | os.PathLike[str]) -> str:
    """``~/.snowpea/AGENTS.md`` when the home is under the user's home, else absolute."""
    path = path_for(home)
    try:
        user = Path.home()
        return "~/" + path.relative_to(user).as_posix()
    except (ValueError, RuntimeError, OSError):
        return path.as_posix()


# -- the hard deny for agents (§17.4) ----------------------------------------


def _resolved_forms(path: str | os.PathLike[str], cwd: Any = None) -> list[Path]:
    try:
        text = os.path.expanduser(os.fspath(path))
        if not text.strip():
            return []
        if not os.path.isabs(text):
            if not cwd:
                return []
            text = os.path.join(os.fspath(cwd), text)
        return list(dict.fromkeys((Path(os.path.normpath(text)), Path(os.path.realpath(text)))))
    except (OSError, RuntimeError, ValueError, TypeError):
        return []


def _targets(home: str | os.PathLike[str]) -> set[Path]:
    """The file as written and with symlinks resolved, case-folded where the file
    system folds (macOS, Windows), as :mod:`config_guard` compares paths."""
    path = path_for(home)
    forms = {Path(os.path.normpath(path)), Path(os.path.realpath(path))}
    try:
        forms.add(Path(os.path.realpath(path.parent)) / FILE_NAME)
    except (OSError, ValueError):  # pragma: no cover
        pass
    return {pathcase.path_key(form) for form in forms}


def is_global_guidelines(path: str | os.PathLike[str], *, home: Any,
                         cwd: Any = None) -> bool:
    """``path`` resolves to exactly ``<home>/AGENTS.md`` (symlinks followed both
    ways, case-folded on macOS and Windows)."""
    if home is None:
        return False
    targets = _targets(home)
    return any(pathcase.path_key(form) in targets for form in _resolved_forms(path, cwd))


#: Tools that write files by their ``path``/``paths``/``edits`` arguments.
FILE_WRITE_TOOLS: frozenset[str] = frozenset(
    {"write_file", "patch", "edit_file", "apply_patch", "multi_edit", "lsp_rename"}
)


def writes_files(tool: Any) -> bool:
    """A tool that writes the files it names: a known name, or one whose
    permission hook is :func:`config_guard.permission_for_write`."""
    from snowpea_core.tools.config_guard import permission_for_write

    name = str(getattr(tool, "name", "") or "")
    return name in FILE_WRITE_TOOLS or getattr(tool, "permission_for", None) is permission_for_write


def home_for(core: Any) -> Any:
    """The daemon's home, else ``$SNOWPEA_HOME`` from the environment.

    ``core`` may also be the home itself (a path), for callers without a core.
    """
    if isinstance(core, str | os.PathLike):
        return Path(os.fspath(core))
    home = home_of(core)
    if home is not None:
        return home
    from snowpea_core.config.paths import resolve_home

    try:
        return resolve_home()
    except (OSError, RuntimeError):  # pragma: no cover
        return None


def refusal(tool: Any, args: dict[str, Any] | None, session: Any = None,
            core: Any = None) -> str | None:
    """:data:`REFUSAL` when a file-writing ``tool`` call lands on the global
    guidelines, else ``None``.  Not a setting, not a mode: always."""
    if tool is None or not writes_files(tool):
        return None
    from snowpea_core.tools.call_paths import call_paths

    home = home_for(core)
    workdir = getattr(session, "workdir", None)
    for raw in call_paths(args):
        if is_global_guidelines(raw, home=home, cwd=workdir):
            return REFUSAL
    return None


_WORD_SPLIT = re.compile(r"[\s;|&()<>`'\"=]+")


def _home_spellings(home: Path) -> list[str]:
    forms = [str(home), os.path.realpath(home), "$SNOWPEA_HOME", "${SNOWPEA_HOME}"]
    try:
        user = Path.home()
        rel = home.relative_to(user).as_posix()
        forms += [f"~/{rel}", f"$HOME/{rel}", f"${{HOME}}/{rel}"]
    except (ValueError, RuntimeError, OSError):
        pass
    return [form.rstrip("/") for form in forms if form]


def command_names_it(text: str, *, home: Any, cwd: Any = None) -> bool:
    """Best effort (§17.4): a command line or code that names the file.

    A path word resolving to it, or the home spelled any common way together
    with ``AGENTS.md``, or ``AGENTS.md`` in a command run inside the home.  A
    program that computes the path while it runs is not caught.
    """
    if home is None or not text or "agents.md" not in text.casefold():
        return False
    home_path = Path(os.path.expanduser(os.fspath(home)))
    try:
        words = shlex.split(text, posix=True)
    except ValueError:
        words = []
    for word in [*words, *_WORD_SPLIT.split(text)]:
        if word and "agents.md" in word.casefold() and is_global_guidelines(
                word, home=home_path, cwd=cwd):
            return True
    folded = text.casefold()
    for spelling in _home_spellings(home_path):
        if spelling.casefold() in folded:
            return True
    if cwd:
        try:
            if pathcase.path_key(Path(os.path.realpath(os.fspath(cwd)))) == pathcase.path_key(
                    Path(os.path.realpath(home_path))):
                return True
        except (OSError, ValueError):  # pragma: no cover
            pass
    return False


#: Argument names a shell-like tool carries its program text in.
_TEXT_ARGS: tuple[str, ...] = ("command", "code", "script", "cmd", "input")


def call_names_it(args: dict[str, Any] | None, session: Any = None, core: Any = None) -> bool:
    """An exec call (``shell``, ``execute_code``, ``process``) whose text names the file."""
    args = args or {}
    home = home_for(core)
    cwd = str(args.get("cwd") or "").strip() or getattr(session, "workdir", None)
    if cwd and not os.path.isabs(os.path.expanduser(str(cwd))):
        base = getattr(session, "workdir", None)
        cwd = os.path.join(os.fspath(base), str(cwd)) if base else None
    for name in _TEXT_ARGS:
        value = args.get(name)
        if isinstance(value, str) and command_names_it(value, home=home, cwd=cwd):
            return True
    return False


def retag(tag: str, args: dict[str, Any] | None, session: Any = None, core: Any = None) -> str:
    """``config`` for an ``exec`` call whose text names the global guidelines
    (§17.4: the shell, best effort), else ``tag`` unchanged."""
    if tag == "exec" and call_names_it(args, session, core):
        return "config"
    return tag


def touches(tool: Any, tag: str, args: dict[str, Any] | None, session: Any = None,
            core: Any = None) -> bool:
    """The call aims at the global guidelines: a file tool writing them, or a
    command naming them.  Such a ``config`` call is never let through unasked."""
    if refusal(tool, args, session, core) is not None:
        return True
    return tag in ("exec", "config") and call_names_it(args, session, core)


def request_touches(tool_name: str, args: dict[str, Any] | None, *, workdir: Any = None,
                    home: Any = None) -> bool:
    """For the delegation engine, which sees a tool's name and arguments only:
    the request writes the global guidelines with a file tool or names them in
    a command.  Such a request is ``never`` delegable (M90 §17.4)."""
    from types import SimpleNamespace

    session = SimpleNamespace(workdir=workdir)
    tool = SimpleNamespace(name=str(tool_name or ""), permission_for=None)
    if refusal(tool, args, session, home) is not None:
        return True
    return call_names_it(args, session, home)


# -- what the daemon remembers ------------------------------------------------


@dataclass
class _State:
    known: str | None = None
    last_outside: dict[str, Any] | None = None


_STATES: dict[str, _State] = {}


def _state_key(home: Path) -> str:
    return str(pathcase.path_key(Path(os.path.realpath(home))))


def _load_state(home: Path) -> _State:
    key = _state_key(home)
    state = _STATES.get(key)
    if state is not None:
        return state
    state = _State()
    try:
        data = json.loads((_dir(home) / STATE_NAME).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            known = data.get("sha256")
            state.known = known if isinstance(known, str) and known else None
            outside = data.get("lastOutside")
            state.last_outside = outside if isinstance(outside, dict) else None
    except (OSError, ValueError):
        pass
    _STATES[key] = state
    return state


def _save_state(home: Path, state: _State) -> None:
    from snowpea_core.util.atomic import write_atomic

    payload: dict[str, Any] = {"sha256": state.known}
    if state.last_outside:
        payload["lastOutside"] = state.last_outside
    try:
        write_atomic(_dir(home) / STATE_NAME, json.dumps(payload, indent=2) + "\n")
    except OSError:
        log.warning("could not record the global guidelines' state", exc_info=True)


def _write_last(home: Path, text: str) -> None:
    from snowpea_core.util.atomic import write_atomic

    try:
        write_atomic(_dir(home) / LAST_NAME, text)
    except OSError:
        log.warning("could not keep the last global guidelines", exc_info=True)


def last_text(home: Path) -> str:
    try:
        return (_dir(home) / LAST_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def forget_state(home: Path | None = None) -> None:
    """Tests: drop what is held in memory (one home, or all)."""
    if home is None:
        _STATES.clear()
        _DIGESTS.clear()
        return
    _STATES.pop(_state_key(home), None)
    _DIGESTS.pop(str(path_for(home)), None)


def check_outside(home: Path) -> dict[str, Any] | None:
    """Compare the file with the version the daemon knows.

    Returns the ``guidelines.changed`` payload when it moved outside snowpea
    (the state is updated first, so two callers never announce it twice), else
    ``None``.  The first look ever only records the file.
    """
    current = digest(home)
    state = _load_state(home)
    if state.known is None:
        state.known = current
        if current != EMPTY_SHA:
            # Nothing is written to a home without the file.
            _write_last(home, read_raw(home))
            _save_state(home, state)
        return None
    if current == state.known:
        return None
    from snowpea_core.config.paths import utc_now

    state.known = current
    state.last_outside = {
        "at": utc_now(),
        "sha256": current,
        "baseSha256": sha256_text(last_text(home)),
    }
    _save_state(home, state)
    log.info("the global guidelines changed outside snowpea")
    return {"by": "outside", "sha256": current}


async def notify(core: Any, payload: dict[str, Any]) -> None:
    hub = getattr(core, "hub", None)
    if hub is None:
        return
    try:
        await hub.notify("guidelines.changed", payload)
    except Exception:  # noqa: BLE001 - a dead socket must not break a save
        log.debug("guidelines.changed not delivered", exc_info=True)


async def observe(core: Any) -> None:
    """Notice an outside edit and tell every surface (cheap: one ``stat``)."""
    home = home_of(core)
    if home is None:
        return
    try:
        payload = check_outside(home)
    except Exception:  # noqa: BLE001 - never costs a turn
        log.debug("could not check the global guidelines", exc_info=True)
        return
    if payload is not None:
        await notify(core, payload)


class GuidelinesError(ValueError):
    """``guidelines.set`` refused: ``code`` is ``stale`` or ``over_cap`` or ``unsafe``."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


def info(core: Any) -> dict[str, Any]:
    """What ``guidelines.get`` answers."""
    home = home_of(core)
    assert home is not None
    check_outside(home)
    text = read_raw(home)
    cap = max_chars(core)
    state = _load_state(home)
    out: dict[str, Any] = {
        "path": str(path_for(home)),
        "text": text,
        "sha256": digest(home, fresh=True),
        "chars": len(text),
        "maxChars": cap,
        "overCap": len(text) > cap,
        "enabled": enabled(core),
        "changedOutside": state.last_outside is not None,
    }
    if state.last_outside is not None:
        out["lastOutside"] = {**state.last_outside, "previousText": last_text(home)}
    return out


def save(core: Any, text: str, base_sha256: str) -> str:
    """Write the file for a person; returns the new SHA-256.

    Refuses a stale ``base_sha256`` (the file changed since it was opened) and
    a text over ``agent.globalGuidelinesMaxChars``.  The file is written in
    place (``write_atomic``); a symbolic link there is refused.
    """
    home = home_of(core)
    assert home is not None
    cap = max_chars(core)
    if len(text) > cap:
        raise GuidelinesError("over_cap", f"the global guidelines are limited to {cap} "
                              f"characters; this text has {len(text)}",
                              {"chars": len(text), "maxChars": cap})
    current = digest(home, fresh=True)
    if base_sha256 != current:
        raise GuidelinesError("stale", "the global guidelines changed since they were opened",
                              {"sha256": current})
    from snowpea_core.util.atomic import UnsafePath, write_atomic

    try:
        write_atomic(path_for(home), text, mode=0o600)
    except UnsafePath as exc:
        raise GuidelinesError("unsafe", str(exc)) from exc
    new = digest(home, fresh=True)
    state = _load_state(home)
    state.known = new
    state.last_outside = None
    _write_last(home, text)
    _save_state(home, state)
    return new


__all__ = [
    "DEFAULT_MAX_CHARS",
    "EMPTY_SHA",
    "FILE_NAME",
    "REFUSAL",
    "SAME_MARKER",
    "GuidelinesError",
    "call_names_it",
    "check_outside",
    "command_names_it",
    "digest",
    "enabled",
    "for_prompt",
    "info",
    "is_global_guidelines",
    "max_chars",
    "observe",
    "path_for",
    "retag",
    "read_raw",
    "refusal",
    "save",
    "shown_path",
    "touches",
]
