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

Both are protected like the file itself (P1 review, M5): a file tool never
writes anything in that folder.

Reading (P1 review, M8/M9): the file and ``AGENTS.last.md`` are read once,
without following a symbolic link, as regular files only; text and SHA-256
come from that one byte snapshot (:func:`snapshot`).  A link, a non-regular
file, a file that is not UTF-8 or one past :data:`READ_LIMIT` is not used: the
prompt and ``guidelines.get`` carry a notice instead (:func:`notice_for`).

Hard links (P1 review, H3): a path check cannot see that a project file is the
same inode as the protected ones, so :func:`protected_identities` lists their
``(st_dev, st_ino)`` and the local backend compares the file it opened with
them before writing a byte (:func:`refuse_open_file`).

An outside edit takes effect at once (owner decision Q12): the next prompt
reads the new text, ``guidelines.changed {by: "outside"}`` tells every
surface, and ``guidelines.get`` reports ``lastOutside`` until the next save.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shlex
import stat
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from snowpea_core.config.person_settings import LOCAL_PERSON_SETTINGS
from snowpea_core.util import pathcase

log = logging.getLogger("snowpea.guidelines")

#: The file, directly under ``$SNOWPEA_HOME``.
FILE_NAME = "AGENTS.md"
#: The daemon's own records about it.
DIR_NAME = "guidelines"
LAST_NAME = "AGENTS.last.md"
STATE_NAME = "state.json"
LOCK_NAME = ".lock"

#: ``agent.globalGuidelinesMaxChars``: the save cap (about 2 500 tokens).  A
#: file grown past it outside snowpea is still loaded whole.
DEFAULT_MAX_CHARS = 10_000
#: The largest value ``agent.globalGuidelinesMaxChars`` takes (P1 review, H2).
MAX_CHARS_LIMIT = 200_000
#: The largest file snowpea reads there (bytes).  Past it the file is not used.
READ_LIMIT = 4 * 1024 * 1024
#: ``state.json`` is a few hundred bytes; anything past this is not ours.
_STATE_LIMIT = 64 * 1024

#: The settings only a local person changes (P1 review, H2): the guidelines'
#: switch and save cap, and (M90 WP14 review) the browser module's
#: ``browser.module.*``.  Not the agent's ``settings_set`` tool in any mode,
#: not a remote web login, not the browser, not a connector.  One table for
#: every writer: :mod:`snowpea_core.config.person_settings`.
PERSON_SETTINGS: tuple[tuple[str, ...], ...] = LOCAL_PERSON_SETTINGS

#: What an agent is told when a file tool aims at the file.
REFUSAL = "the global guidelines are edited by the person in Settings"

#: The note on the person-only card for a command naming the file.
ASK_NOTE = ("names your global guidelines ($SNOWPEA_HOME/AGENTS.md); only you can answer "
            "this, never Jarvis or a saved rule")

#: A project file whose text is the global text, in the prompt.
SAME_MARKER = "(same as the global guidelines)"

#: The digest of a missing (or empty) file.
EMPTY_SHA = hashlib.sha256(b"").hexdigest()

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_SHA_RE = re.compile(r"[0-9a-f]{64}")


def path_for(home: str | os.PathLike[str]) -> Path:
    """``<home>/AGENTS.md`` (``home`` as given, ``~`` expanded)."""
    return Path(os.path.expanduser(os.fspath(home))) / FILE_NAME


def _dir(home: str | os.PathLike[str]) -> Path:
    return Path(os.path.expanduser(os.fspath(home))) / DIR_NAME


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


# -- reading: one no-follow byte snapshot (P1 review, M8/M9) ---------------------


class _Unusable(Exception):
    def __init__(self, code: str, sha: str = EMPTY_SHA) -> None:
        super().__init__(code)
        self.code = code
        self.sha = sha


def _read_regular(path: Path, limit: int) -> tuple[bytes, str]:
    """``(bytes, sha256)`` of the regular file at ``path``, never through a link.

    Raises ``FileNotFoundError`` when it is missing and :class:`_Unusable`
    (``symlink``, ``not_regular``, ``too_large`` with the digest of all its
    bytes) otherwise.  On a system without ``O_NOFOLLOW`` the ``lstat`` before
    and the ``fstat`` after must name the same file."""
    try:
        before = os.lstat(path)
    except FileNotFoundError:
        raise
    if stat.S_ISLNK(before.st_mode):
        raise _Unusable("symlink")
    if not stat.S_ISREG(before.st_mode):
        raise _Unusable("not_regular")
    try:
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW | _CLOEXEC | _BINARY | _NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError as exc:
        if os.path.islink(path):
            raise _Unusable("symlink") from exc
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise _Unusable("not_regular")
        if (info.st_dev, info.st_ino) != (before.st_dev, before.st_ino):
            raise _Unusable("symlink")  # swapped between the two looks
        hasher = hashlib.sha256()
        kept: list[bytes] = []
        size = 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            hasher.update(chunk)
            size += len(chunk)
            if size <= limit:
                kept.append(chunk)
        sha = hasher.hexdigest()
        if size > limit:
            raise _Unusable("too_large", sha)
        return b"".join(kept), sha
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Snapshot:
    """The file as one read saw it: text and digest from the same bytes."""

    #: The text (``""`` when missing or not usable).
    text: str = ""
    #: SHA-256 of the bytes (:data:`EMPTY_SHA` when missing, a link or not a file).
    sha256: str = EMPTY_SHA
    #: Why the file is not used: ``symlink``, ``not_regular``, ``invalid_utf8``,
    #: ``too_large``, ``unreadable``; ``None`` when it is (or is missing).
    problem: str | None = None


def _snapshot_of(path: Path) -> Snapshot:
    try:
        raw, sha = _read_regular(path, READ_LIMIT)
    except FileNotFoundError:
        return Snapshot()
    except _Unusable as exc:
        return Snapshot(sha256=exc.sha, problem=exc.code)
    except OSError:
        log.debug("could not read %s", path, exc_info=True)
        return Snapshot(problem="unreadable")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return Snapshot(sha256=sha, problem="invalid_utf8")
    return Snapshot(text=text, sha256=sha)


#: ``path`` -> ``(lstat stamp, Snapshot)``: the file is re-read only when a
#: cheap ``lstat`` says it moved.
_SNAPSHOTS: dict[str, tuple[tuple[int, int, int, int, int], Snapshot]] = {}


def _stamp(path: Path) -> tuple[int, int, int, int, int] | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size, info.st_ino, info.st_dev, info.st_mode)


def snapshot(home: str | os.PathLike[str], *, fresh: bool = False) -> Snapshot:
    """The file, read once (cached on its ``lstat``; ``fresh`` always re-reads)."""
    path = path_for(home)
    key = str(path)
    stamp = _stamp(path)
    if stamp is None:
        _SNAPSHOTS.pop(key, None)
        return Snapshot()
    cached = _SNAPSHOTS.get(key)
    if not fresh and cached is not None and cached[0] == stamp:
        return cached[1]
    value = _snapshot_of(path)
    _SNAPSHOTS[key] = (stamp, value)
    if value.problem is not None:
        log.warning("the global guidelines at %s are not used: %s", path, value.problem)
    return value


def read_raw(home: str | os.PathLike[str]) -> str:
    """The file's text as stored; ``""`` when missing or not usable."""
    return snapshot(home, fresh=True).text


def digest(home: str | os.PathLike[str], *, fresh: bool = False) -> str:
    """SHA-256 of the file's bytes (:data:`EMPTY_SHA` when missing)."""
    return snapshot(home, fresh=fresh).sha256


_WHY = {
    "symlink": ("it is a symbolic link, and snowpea reads only the file itself there; "
                "put the file at that path (a link elsewhere pointing to it is fine)"),
    "not_regular": "it is not a regular file",
    "invalid_utf8": "it is not valid UTF-8 text; save it as UTF-8",
    "too_large": f"it is larger than {READ_LIMIT // (1024 * 1024)} MB",
    "unreadable": "it could not be read",
}


def notice_for(home: str | os.PathLike[str], problem: str | None) -> str | None:
    """What the person (and the model) is told when the file is not used."""
    if problem is None:
        return None
    why = _WHY.get(problem, problem)
    return f"the global guidelines ({shown_path(home)}) are not used: {why}"


def load_for_prompt(home: str | os.PathLike[str]) -> tuple[str, str | None]:
    """``(stripped text, notice)`` for the prompt: one snapshot, no link followed."""
    snap = snapshot(home)
    return snap.text.strip(), notice_for(home, snap.problem)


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
    """``agent.globalGuidelinesMaxChars`` (default 10 000, at most :data:`MAX_CHARS_LIMIT`)."""
    value = getattr(_agent_settings(core), "globalGuidelinesMaxChars", None)
    try:
        number = int(value) if value is not None else DEFAULT_MAX_CHARS
    except (TypeError, ValueError):
        number = DEFAULT_MAX_CHARS
    if number <= 0:
        return DEFAULT_MAX_CHARS
    return min(number, MAX_CHARS_LIMIT)


def _setting(settings: Any, path: tuple[str, ...]) -> Any:
    node = settings
    for part in path:
        if isinstance(node, dict):
            node = node.get(part)
        else:
            node = getattr(node, part, None)
        if node is None:
            return None
    return node


def changed_person_settings(before: Any, after: Any) -> list[str]:
    """Dotted :data:`PERSON_SETTINGS` whose value differs between two settings
    documents (models or dumps): what a caller other than a local person may not
    change, however the patch is shaped (a leaf, the whole ``agent`` section,
    a reset to the defaults)."""
    return [
        ".".join(path) for path in PERSON_SETTINGS
        if _setting(before, path) != _setting(after, path)
    ]


def settings_tool_refusal(before: Any, after: Any) -> str | None:
    """Why the agent's ``settings_set`` tool may not make this change."""
    changed = changed_person_settings(before, after)
    if not changed:
        return None
    return (f"{', '.join(changed)} is a local person's setting: change it in Settings, "
            "not from a session")


def home_of(core: Any) -> Path | None:
    home = getattr(getattr(core, "paths", None), "home", None)
    return Path(home) if home is not None else None


def for_prompt(core: Any) -> tuple[Path | None, str]:
    """``(home, key)`` when the prompt should carry the global block, else
    ``(None, "")``.  ``key`` changes whenever what the prompt shows changes:
    the digest, and why the file is not used."""
    if not enabled(core):
        return None, ""
    home = home_of(core)
    if home is None:
        return None, ""
    snap = snapshot(home)
    return home, snap.sha256 + (f":{snap.problem}" if snap.problem else "")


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


def _protected_paths(home: Path) -> list[Path]:
    folder = _dir(home)
    return [path_for(home), folder / LAST_NAME, folder / STATE_NAME, folder / LOCK_NAME]


def protected_identities(home: Any) -> set[tuple[int, int]]:
    """``(st_dev, st_ino)`` of the file and the daemon's records about it, as
    they are now (each save makes a new inode).  A missing one is skipped;
    any other ``stat`` failure raises, so a writer fails closed."""
    if home is None:
        return set()
    base = Path(os.path.expanduser(os.fspath(home)))
    found: set[tuple[int, int]] = set()
    for path in _protected_paths(base):
        try:
            info = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        if info.st_ino:  # a file system without inode numbers names no identity
            found.add((info.st_dev, info.st_ino))
    return found


class _Guard:
    """What one home protects, computed once per check."""

    def __init__(self, home: Any) -> None:
        base = Path(os.path.expanduser(os.fspath(home)))
        path = path_for(base)
        files = {Path(os.path.normpath(path)), Path(os.path.realpath(path))}
        folders = {Path(os.path.normpath(_dir(base))), Path(os.path.realpath(_dir(base)))}
        with contextlib.suppress(OSError, ValueError):
            real_home = Path(os.path.realpath(base))
            files.add(real_home / FILE_NAME)
            folders.add(real_home / DIR_NAME)
        self.files = {pathcase.path_key(form) for form in files}
        self.folders = {pathcase.path_key(form) for form in folders}
        try:
            self.identities = protected_identities(base)
            self.failed = False
        except OSError:
            self.identities = set()
            self.failed = True

    def _in_folder(self, key: Path) -> bool:
        return any(key == folder or folder in key.parents for folder in self.folders)

    def covers(self, path: Any, cwd: Any = None) -> bool:
        forms = _resolved_forms(path, cwd)
        for form in forms:
            key = pathcase.path_key(form)
            if key in self.files or self._in_folder(key):
                return True
        if not forms:
            return False
        try:
            info = os.stat(forms[0])
        except (OSError, ValueError):
            return False
        if self.failed:
            return True  # the protected files could not be looked at: fail closed
        return (info.st_dev, info.st_ino) in self.identities


def is_global_guidelines(path: str | os.PathLike[str], *, home: Any,
                         cwd: Any = None) -> bool:
    """``path`` is the global guidelines or the daemon's records about them:
    ``<home>/AGENTS.md`` or anything in ``<home>/guidelines/`` (symlinks followed
    both ways, case-folded on macOS and Windows), or an existing file that is
    the same inode as one of them (a hard link)."""
    if home is None:
        return False
    return _Guard(home).covers(path, cwd)


is_protected = is_global_guidelines


def protected_homes() -> set[Path]:
    """Every daemon home this process knows (and ``$SNOWPEA_HOME``)."""
    from snowpea_core.config.project import _known_homes

    return set(_known_homes())


def refuse_path(target: str | os.PathLike[str]) -> None:
    """Raise ``PermissionError`` (:data:`REFUSAL`) when a write to ``target``
    would land on a protected file of any known home (check time)."""
    for home in protected_homes():
        if _Guard(home).covers(target):
            raise PermissionError(REFUSAL)


def refuse_open_file(fd: int) -> None:
    """Raise ``PermissionError`` when the open file ``fd`` is a protected file
    (by identity: a hard link or a link swapped in after the path check).
    Fails closed when the protected files cannot be looked at."""
    info = os.fstat(fd)
    mine = (info.st_dev, info.st_ino)
    for home in protected_homes():
        try:
            identities = protected_identities(home)
        except OSError as exc:
            raise PermissionError(REFUSAL) from exc
        if mine in identities:
            raise PermissionError(REFUSAL)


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
    guidelines or their records, else ``None``.  Not a setting, not a mode: always."""
    if tool is None or not writes_files(tool):
        return None
    from snowpea_core.tools.call_paths import call_paths

    home = home_for(core)
    if home is None:
        return None
    guard = _Guard(home)
    workdir = getattr(session, "workdir", None)
    for raw in call_paths(args):
        if guard.covers(raw, workdir):
            return REFUSAL
    return None


_WORD_SPLIT = re.compile(r"[\s;|&()<>`'\"=]+")
#: Words that make a command worth the closer look (case-folded).
_MARKERS: tuple[str, ...] = ("agents.md", "agents.last.md", DIR_NAME)
#: The same, as found in a command: ``guidelines`` only as a word of its own
#: (not ``globalGuidelines``, not ``my-guidelines``).
_MARKER_RE = re.compile(r"agents\.md|agents\.last\.md|(?<![\w-])guidelines(?![\w-])")


def _rest_after_homes(folded: str, spellings: list[str]) -> str:
    """``folded`` with every spelling of the home taken out: a marker must be
    in what is left, never inside the home's own path (a home under a folder
    named ``guidelines`` must not make every command naming it a touch)."""
    for spelling in sorted({s.casefold() for s in spellings}, key=len, reverse=True):
        folded = folded.replace(spelling, "\0")
    return folded
#: The most words of one command that are resolved on disk.
_MAX_WORDS = 256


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

    A path word resolving to it or its records (an existing link or hard link
    under any name too, P1 review M6), or the home spelled any common way
    together with ``AGENTS.md``, or ``AGENTS.md`` in a command run inside the
    home.  A program that computes the path while it runs is not caught.
    """
    if home is None or not text:
        return False
    home_path = Path(os.path.expanduser(os.fspath(home)))
    guard = _Guard(home_path)
    try:
        words = shlex.split(text, posix=True)
    except ValueError:
        words = []
    seen: set[str] = set()
    for word in [*words, *_WORD_SPLIT.split(text)]:
        if not word or word in seen or len(word) > 4096 or word.startswith("-"):
            continue
        seen.add(word)
        if len(seen) > _MAX_WORDS:
            break
        if guard.covers(word, cwd):
            return True
    folded = text.casefold()
    spellings = _home_spellings(home_path)
    rest = _rest_after_homes(folded, spellings)
    if not _MARKER_RE.search(rest):
        return False
    if "\0" in rest:
        return True  # the home, spelled some common way, and a marker outside it
    if cwd and "agents.md" in rest:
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
        if isinstance(value, str) and (
            command_names_it(value, home=home, cwd=cwd)
            or command_changes_settings(value, home=home, cwd=cwd)
        ):
            return True
    return False


# -- the two settings, written as a file (follow-up to P1 review H2) -------------
#
# ``settings.set`` and the ``settings_set`` tool judge the switch and the cap
# (:data:`PERSON_SETTINGS`).  A file tool writing ``$SNOWPEA_HOME/settings.json``
# directly is judged here: the document the call would leave is worked out and
# its two leaves compared with the file's.  A change (or a document that will
# not parse, while the file set either leaf) makes the call a guidelines touch:
# asked, of the person only, never cached.  Every other settings write is as
# before.  A shell command is best effort: it is a touch when it names the
# file and the word ``globalGuidelines`` (what it does to the file cannot be
# known ahead; a program that builds either name while it runs is not seen).

SETTINGS_NAME = "settings.json"
#: The defaults of the two leaves, when the document does not set them.
_LEAF_DEFAULTS: dict[str, Any] = {
    "globalGuidelines": True,
    "globalGuidelinesMaxChars": DEFAULT_MAX_CHARS,
}
_LEAF_WORD = "globalguidelines"
#: The note on the person-only card for such a settings write.
SETTINGS_ASK_NOTE = ("changes your global guidelines' settings (agent.globalGuidelines or "
                     "agent.globalGuidelinesMaxChars in settings.json); only you can answer "
                     "this, never Jarvis or a saved rule")


class _NotKnown(Exception):
    """What the call would write cannot be worked out ahead."""


def _settings_path(home: Any) -> Path:
    return Path(os.path.expanduser(os.fspath(home))) / SETTINGS_NAME


def _is_settings(path: Any, home: Any, cwd: Any = None) -> bool:
    """``path`` is the global ``settings.json`` (spelling, link or hard link)."""
    target = _settings_path(home)
    keys = {pathcase.path_key(Path(os.path.normpath(target))),
            pathcase.path_key(Path(os.path.realpath(target)))}
    with contextlib.suppress(OSError, ValueError):
        keys.add(pathcase.path_key(Path(os.path.realpath(target.parent)) / SETTINGS_NAME))
    forms = _resolved_forms(path, cwd)
    if any(pathcase.path_key(form) in keys for form in forms):
        return True
    if not forms:
        return False
    try:
        mine, theirs = os.stat(forms[0]), os.stat(target)
    except (OSError, ValueError):
        return False
    return bool(mine.st_ino) and (mine.st_dev, mine.st_ino) == (theirs.st_dev, theirs.st_ino)


def _leaves(document: Any) -> dict[str, Any] | None:
    """The two leaves as the document sets them (defaults filled in); ``None``
    when it is not a JSON object."""
    if not isinstance(document, dict):
        return None
    agent = document.get("agent")
    agent = agent if isinstance(agent, dict) else {}
    return {name: agent.get(name, default) for name, default in _LEAF_DEFAULTS.items()}


def _sets_a_leaf(document: Any) -> bool:
    agent = document.get("agent") if isinstance(document, dict) else None
    return isinstance(agent, dict) and any(name in agent for name in _LEAF_DEFAULTS)


def _parse(text: str | None) -> Any:
    if text is None:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        return None


def _replace(text: str, old: str, new: str, every: bool) -> str:
    if not old or old not in text:
        # The patch tool would try a looser match: not known ahead.
        raise _NotKnown
    return text.replace(old, new) if every else text.replace(old, new, 1)


def _written_text(tool_name: str, args: dict[str, Any], current: str | None,
                  path: str) -> str:
    """The file's text after the call, worked out from its arguments."""
    if tool_name == "write_file":
        return str(args.get("content", ""))
    if tool_name in ("patch", "edit_file", "multi_edit"):
        edits = args.get("edits")
        if isinstance(edits, list | tuple) and edits:
            text = current or ""
            top = str(args.get("path") or "").strip()
            for edit in edits:
                if not isinstance(edit, dict):
                    raise _NotKnown
                own = str(edit.get("path") or "").strip() or top
                if own != path:
                    continue
                text = _replace(text, str(edit.get("old_string") or ""),
                                str(edit.get("new_string") or ""),
                                bool(edit.get("replace_all", False)))
            return text
        return _replace(current or "", str(args.get("old_string") or ""),
                        str(args.get("new_string") or ""), bool(args.get("replace_all", False)))
    raise _NotKnown


def _args_mention_leaves(args: dict[str, Any]) -> bool:
    try:
        return _LEAF_WORD in json.dumps(args, default=str).casefold()
    except (TypeError, ValueError):
        return True


def settings_write_touches(tool: Any, args: dict[str, Any] | None, session: Any = None,
                           core: Any = None) -> bool:
    """A file tool writing the global ``settings.json`` in a way that changes
    ``agent.globalGuidelines`` or ``agent.globalGuidelinesMaxChars`` (or leaves a
    document that will not parse while the file set either one).  When the
    result cannot be worked out (a looser patch match, an unknown file tool), it
    is a touch if the arguments name the leaves or the file sets them."""
    if tool is None or not writes_files(tool):
        return False
    home = home_for(core)
    if home is None:
        return False
    from snowpea_core.tools.call_paths import call_paths

    args = args or {}
    workdir = getattr(session, "workdir", None)
    target = _settings_path(home)
    for raw in call_paths(args):
        if not _is_settings(raw, home, workdir):
            continue
        try:
            current: str | None = target.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        except (OSError, ValueError):
            return True  # the file as it is cannot be read: the person decides
        before = _parse(current)
        try:
            after = _parse(_written_text(str(getattr(tool, "name", "") or ""), args, current,
                                         raw))
        except _NotKnown:
            if _args_mention_leaves(args) or _sets_a_leaf(before):
                return True
            continue
        old, new = _leaves(before), _leaves(after)
        if new is None:
            if _sets_a_leaf(before):
                return True
            continue
        if old is None or old != new:
            if old is None and new == _LEAF_DEFAULTS:
                continue  # a broken file (all defaults) made whole without them
            return True
    return False


def command_changes_settings(text: str, *, home: Any, cwd: Any = None) -> bool:
    """Best effort: a command naming the global ``settings.json`` and the word
    ``globalGuidelines``."""
    if home is None or not text or _LEAF_WORD not in text.casefold():
        return False
    home_path = Path(os.path.expanduser(os.fspath(home)))
    spellings = _home_spellings(home_path)
    rest = _rest_after_homes(text.casefold(), spellings)
    if _LEAF_WORD not in rest:
        return False  # only inside the home's own path
    try:
        words = shlex.split(text, posix=True)
    except ValueError:
        words = []
    for word in [*words, *_WORD_SPLIT.split(text)][:_MAX_WORDS * 2]:
        if word and len(word) <= 4096 and not word.startswith("-") and _is_settings(
                word, home_path, cwd):
            return True
    if SETTINGS_NAME not in rest:
        return False
    if "\0" in rest:
        return True
    if cwd:
        with contextlib.suppress(OSError, ValueError):
            if pathcase.path_key(Path(os.path.realpath(os.fspath(cwd)))) == pathcase.path_key(
                    Path(os.path.realpath(home_path))):
                return True
    return False


def ask_note(tool: Any, args: dict[str, Any] | None, session: Any = None,
             core: Any = None) -> str:
    """The person-only card's note for a guidelines touch: the settings note
    when the call is about ``settings.json``, else :data:`ASK_NOTE`."""
    if refusal(tool, args, session, core) is not None:
        return ASK_NOTE
    if settings_write_touches(tool, args, session, core):
        return SETTINGS_ASK_NOTE
    args = args or {}
    home = home_for(core)
    cwd = str(args.get("cwd") or "").strip() or getattr(session, "workdir", None)
    if cwd and not os.path.isabs(os.path.expanduser(str(cwd))):
        base = getattr(session, "workdir", None)
        cwd = os.path.join(os.fspath(base), str(cwd)) if base else None
    if any(isinstance(args.get(name), str)
           and command_changes_settings(args[name], home=home, cwd=cwd) for name in _TEXT_ARGS):
        return SETTINGS_ASK_NOTE
    return ASK_NOTE


def retag(tag: str, args: dict[str, Any] | None, session: Any = None, core: Any = None) -> str:
    """``config`` for an ``exec`` call whose text names the global guidelines
    (§17.4: the shell, best effort), else ``tag`` unchanged."""
    if tag == "exec" and call_names_it(args, session, core):
        return "config"
    return tag


def touches(tool: Any, tag: str, args: dict[str, Any] | None, session: Any = None,
            core: Any = None) -> bool:
    """The call aims at the global guidelines: a file tool writing them, a
    command naming them, or a write of ``settings.json`` that changes their two
    settings.  Such a ``config`` call is never let through unasked."""
    if refusal(tool, args, session, core) is not None:
        return True
    if tag == "config" and settings_write_touches(tool, args, session, core):
        return True
    return tag in ("exec", "config") and call_names_it(args, session, core)


def request_touches(tool_name: str, args: dict[str, Any] | None, *, workdir: Any = None,
                    home: Any = None) -> bool:
    """For the delegation engine, which sees a tool's name and arguments only:
    the request writes the global guidelines with a file tool, names them in
    a command, or changes their two settings in ``settings.json``.  Such a
    request is ``never`` delegable (M90 §17.4)."""
    from types import SimpleNamespace

    session = SimpleNamespace(workdir=workdir)
    tool = SimpleNamespace(name=str(tool_name or ""), permission_for=None)
    if refusal(tool, args, session, home) is not None:
        return True
    if settings_write_touches(tool, args, session, home):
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


def _is_sha(value: Any) -> bool:
    return isinstance(value, str) and _SHA_RE.fullmatch(value) is not None


def _valid_outside(value: Any) -> dict[str, Any] | None:
    """``lastOutside`` as ``guidelines.get`` may answer it, else ``None``."""
    if not isinstance(value, dict):
        return None
    at = value.get("at")
    if not (isinstance(at, str) and 0 < len(at) <= 64):
        return None
    if not (_is_sha(value.get("sha256")) and _is_sha(value.get("baseSha256"))):
        return None
    return {"at": at, "sha256": value["sha256"], "baseSha256": value["baseSha256"]}


def _load_state(home: Path) -> _State:
    key = _state_key(home)
    state = _STATES.get(key)
    if state is not None:
        return state
    state = _State()
    path = _dir(home) / STATE_NAME
    try:
        raw, _sha = _read_regular(path, _STATE_LIMIT)
        data = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        data = None
    except (OSError, ValueError, _Unusable):
        log.warning("ignoring the global guidelines' state at %s: not a valid record", path)
        data = None
    if isinstance(data, dict):
        known = data.get("sha256")
        if _is_sha(known):
            state.known = known
        elif known is not None:
            log.warning("ignoring the global guidelines' state at %s: bad sha256", path)
        outside = data.get("lastOutside")
        state.last_outside = _valid_outside(outside)
        if outside is not None and state.last_outside is None:
            log.warning("ignoring the global guidelines' lastOutside at %s: malformed", path)
    elif data is not None:
        log.warning("ignoring the global guidelines' state at %s: not an object", path)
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
    """``AGENTS.last.md``, read like the file itself (no link, regular, UTF-8)."""
    return _snapshot_of(_dir(home) / LAST_NAME).text


def forget_state(home: Path | None = None) -> None:
    """Tests: drop what is held in memory (one home, or all)."""
    if home is None:
        _STATES.clear()
        _SNAPSHOTS.clear()
        return
    _STATES.pop(_state_key(home), None)
    _SNAPSHOTS.pop(str(path_for(home)), None)


def check_outside(home: Path) -> dict[str, Any] | None:
    """Compare the file with the version the daemon knows.

    Returns the ``guidelines.changed`` payload when it moved outside snowpea
    (the state is updated first, so two callers never announce it twice), else
    ``None``.  The first look ever only records the file.
    """
    snap = snapshot(home)
    current = snap.sha256
    state = _load_state(home)
    if state.known is None:
        state.known = current
        if current != EMPTY_SHA:
            # Nothing is written to a home without the file.
            _write_last(home, snap.text)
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
    """Notice an outside edit and tell every surface (cheap: one ``lstat``)."""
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
    """``guidelines.set`` refused: ``code`` is ``stale``, ``over_cap``, ``unsafe``
    or ``invalid_utf8``."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


def info(core: Any) -> dict[str, Any]:
    """What ``guidelines.get`` answers: text and digest from one read."""
    home = home_of(core)
    assert home is not None
    check_outside(home)
    snap = snapshot(home, fresh=True)
    text = snap.text
    cap = max_chars(core)
    state = _load_state(home)
    out: dict[str, Any] = {
        "path": str(path_for(home)),
        "text": text,
        "sha256": snap.sha256,
        "chars": len(text),
        "maxChars": cap,
        "overCap": len(text) > cap,
        "enabled": enabled(core),
        "changedOutside": state.last_outside is not None,
    }
    notice = notice_for(home, snap.problem)
    if notice is not None:
        out["notice"] = notice
    if state.last_outside is not None:
        out["lastOutside"] = {**state.last_outside, "previousText": last_text(home)}
    return out


#: One writer at a time in this process; the lock file keeps other snowpea
#: processes on the same home out too (POSIX).  An editor outside snowpea does
#: not take it: the stale check narrows that race, it cannot close it.
_WRITE_LOCK = threading.Lock()


@contextlib.contextmanager
def _writer_lock(home: Path) -> Iterator[None]:
    with _WRITE_LOCK:
        fd: int | None = None
        try:
            folder = _dir(home)
            folder.mkdir(parents=True, exist_ok=True)
            fd = os.open(folder / LOCK_NAME, os.O_RDWR | os.O_CREAT | _NOFOLLOW | _CLOEXEC,
                         0o600)
            try:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX)
            except ImportError:  # pragma: no cover - Windows: the process lock only
                pass
        except OSError:
            log.debug("could not take the global guidelines' lock file", exc_info=True)
        try:
            yield
        finally:
            if fd is not None:
                os.close(fd)  # releases the flock


def save(core: Any, text: str, base_sha256: str) -> str:
    """Write the file for a person; returns the new SHA-256.

    Refuses text that is not valid UTF-8 (a lone surrogate), a text over
    ``agent.globalGuidelinesMaxChars``, and a stale ``base_sha256`` (the file
    changed since it was opened).  Compare and replace happen under one lock
    (:func:`_writer_lock`).  The file is written in place (``write_atomic``); a
    symbolic link there is refused.
    """
    home = home_of(core)
    assert home is not None
    try:
        payload = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise GuidelinesError("invalid_utf8", "the text is not valid UTF-8 "
                              f"(character {exc.start} cannot be encoded)") from exc
    cap = max_chars(core)
    if len(text) > cap:
        raise GuidelinesError("over_cap", f"the global guidelines are limited to {cap} "
                              f"characters; this text has {len(text)}",
                              {"chars": len(text), "maxChars": cap})
    from snowpea_core.util.atomic import UnsafePath, write_atomic

    with _writer_lock(home):
        current = snapshot(home, fresh=True)
        if current.problem in ("symlink", "not_regular"):
            raise GuidelinesError("unsafe", notice_for(home, current.problem) or "unsafe path")
        if base_sha256 != current.sha256:
            raise GuidelinesError("stale", "the global guidelines changed since they were opened",
                                  {"sha256": current.sha256})
        try:
            write_atomic(path_for(home), payload, mode=0o600)
        except UnsafePath as exc:
            raise GuidelinesError("unsafe", str(exc)) from exc
        new = hashlib.sha256(payload).hexdigest()
        _SNAPSHOTS.pop(str(path_for(home)), None)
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
    "MAX_CHARS_LIMIT",
    "PERSON_SETTINGS",
    "READ_LIMIT",
    "REFUSAL",
    "SAME_MARKER",
    "GuidelinesError",
    "Snapshot",
    "call_names_it",
    "changed_person_settings",
    "check_outside",
    "command_names_it",
    "digest",
    "enabled",
    "for_prompt",
    "info",
    "is_global_guidelines",
    "is_protected",
    "load_for_prompt",
    "max_chars",
    "notice_for",
    "observe",
    "path_for",
    "protected_identities",
    "read_raw",
    "refuse_open_file",
    "refuse_path",
    "refusal",
    "retag",
    "save",
    "settings_tool_refusal",
    "shown_path",
    "snapshot",
    "touches",
]
