"""Which projects Jarvis may see (M90 §5): the person's choice, kept outside every project.

New projects are **hidden** from Jarvis (owner decision Q2).  A project
becomes visible only when the person exposes it — with one press on Jarvis's
``project_expose`` proposal card, or with ``jarvis.project.expose`` from a
settings page.  Nothing Jarvis reads, and nothing a project ships, can do it:

* The choice lives in ``$SNOWPEA_HOME/jarvis/exposure.json`` (0600)::

      {"projects": {"<root>": {"exposed": true, "by": "person", "at": "…"}}}

  under the tamper guard (:class:`~snowpea_core.security.tamper.FileGuard`),
  like the delegation store: while the daemon runs it is the only writer,
  and a change from outside is put back.  The ``jarvis`` folder is a control
  folder (``security/control_plane.py``), so an agent's write there is
  blocked in every mode before it happens.
* A project's own ``jarvis.expose: false`` (``<root>/.snowpea/settings.json``)
  still hides it — a project can only restrict.  Its ``expose: true`` is
  ignored: a cloned repository cannot expose itself (§5.1a).
* A registered project above a folder that is hidden hides the folder too
  (``projects.py`` rule, security review M2); a folder too wide to stand for
  its contents (``/``, the home folder) hides only itself.

What Jarvis learns about a hidden project is its **name and aliases** (Q3),
so it can ask "should I see project X?" (``project_list``,
``project_expose_request``).  Its path, sessions, memory and files stay out
of Jarvis's reach; the path is shown to the person only, on the card.

Migration (§5.1b) runs once at daemon start (:func:`migrate`): when Jarvis
mode was used before, every root visible under the old rule is recorded
``exposed`` (``by: "migration"``), so nothing that was visible disappears;
otherwise everything starts hidden.  Roots first seen later start hidden.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from snowpea_core.config.project import ProjectSettings
from snowpea_core.jarvis import proposals
from snowpea_core.jarvis.clock import parse_iso
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.security.tamper import FileGuard
from snowpea_core.server.protocol import ProposalOption
from snowpea_core.session.workspaces import canonical
from snowpea_core.util import pathcase
from snowpea_core.util.atomic import write_atomic

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

log = logging.getLogger("snowpea.jarvis.exposure")

#: The record and its one-time migration marker, under ``$SNOWPEA_HOME/jarvis``.
FILE_NAME = "exposure.json"
MARKER_NAME = "exposure-migrated.json"
#: Most rows on one exposure card (a messenger's toggle buttons, §5.1b rules).
PICKER_MAX = 20
#: Most projects one ``project_expose_request`` may name.
NAMES_MAX = 20
#: ``JarvisProject.hiddenBy`` values besides a parent root.
HIDDEN_NOT_EXPOSED = "not_exposed"
HIDDEN_PROJECT_FILE = "project_settings"
#: Proposal kind.
KIND = "project_expose"


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def root_id(root: str) -> str:
    """A short stable id of ``root`` for records Jarvis may read (never the path)."""
    return hashlib.sha256(root.encode("utf-8", "surrogatepass")).hexdigest()[:12]


# ---------------------------------------------------------------------------
# the record
# ---------------------------------------------------------------------------


class ExposureStore:
    """``$SNOWPEA_HOME/jarvis/exposure.json`` and its migration marker."""

    #: What a root without a record is.  Hidden (owner decision Q2); the test
    #: suites written before M90 set this to the old rule (``tests/conftest.py``).
    unrecorded_exposed: ClassVar[bool] = False

    def __init__(self, home: str | os.PathLike[str]) -> None:
        self.home = Path(home)
        self.dir = self.home / "jarvis"
        self.path = self.dir / FILE_NAME
        self.marker = self.dir / MARKER_NAME
        self._lock = threading.RLock()
        self._guards = [
            FileGuard(self.path, home=self.home, what="Jarvis's project exposure record"),
            FileGuard(self.marker, home=self.home, what="the exposure migration marker"),
        ]
        #: ``(path, what happened, note)`` when a file was changed from outside.
        self.tamper_listeners: list[Any] = []
        for guard in self._guards:
            guard.listeners = self.tamper_listeners
        self._parsed: tuple[bytes | None, dict[str, dict[str, Any]]] = (None, {})

    # -- the tamper guard ---------------------------------------------------
    def guard(self) -> None:
        """Take the files as they are now; from here on only this store writes them."""
        with self._lock:
            for guard in self._guards:
                guard.arm()

    @property
    def guarded(self) -> bool:
        return self._guards[0].armed

    # -- reading --------------------------------------------------------------
    def records(self) -> dict[str, dict[str, Any]]:
        """Every recorded root, from the bytes the guard verified (never a second read)."""
        data = self._guards[0].verified()
        with self._lock:
            if data is not None and data == self._parsed[0]:
                return self._parsed[1]
            parsed: dict[str, dict[str, Any]] = {}
            try:
                raw = json.loads(data.decode("utf-8")) if data is not None else {}
            except (UnicodeDecodeError, ValueError):
                log.warning("%s is unreadable; every project reads hidden", self.path)
                raw = {}
            rows = raw.get("projects") if isinstance(raw, dict) else None
            for root, entry in (rows or {}).items() if isinstance(rows, dict) else ():
                if isinstance(root, str) and isinstance(entry, dict):
                    parsed[root] = {
                        "exposed": entry.get("exposed") is True,
                        "by": str(entry.get("by") or "") or None,
                        "at": str(entry.get("at") or "") or None,
                    }
            self._parsed = (data, parsed)
            return parsed

    def entry(self, root: str) -> dict[str, Any] | None:
        records = self.records()
        found = records.get(root)
        if found is not None or not pathcase.FOLD:
            return found
        # P2 review #6: on a case-insensitive volume a case variant is the same root.
        key = pathcase.fold_text(root)
        for other, entry in records.items():
            if pathcase.fold_text(other) == key:
                return entry
        return None

    def migrated(self) -> dict[str, Any] | None:
        """The migration marker's content; ``None`` before the migration ran."""
        data = self._guards[1].verified()
        if data is None:
            return None
        try:
            raw = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    # -- writing (the daemon's own) -------------------------------------------
    def _write(self, guard: FileGuard, payload: bytes) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self.dir, 0o700)
        # A guarded file is replaced even when a link was planted in its place.
        write_atomic(guard.path, payload, replace_link=guard.armed)
        guard.wrote(payload)

    def set(self, changes: dict[str, bool], *, by: str, at: str | None = None) -> None:
        """Record ``root -> exposed`` for each root in ``changes``."""
        if not changes:
            return
        stamp = at or _now_iso()
        with self._lock:
            rows = {root: dict(entry) for root, entry in self.records().items()}
            for root, exposed in changes.items():
                rows[str(root)] = {"exposed": bool(exposed), "by": by, "at": stamp}
            payload = (json.dumps({"projects": dict(sorted(rows.items()))}, indent=2,
                                  ensure_ascii=False) + "\n").encode("utf-8")
            self._write(self._guards[0], payload)

    def mark_migrated(self, info: dict[str, Any]) -> None:
        payload = (json.dumps(info, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        with self._lock:
            self._write(self._guards[1], payload)


def store_for(core: Any) -> ExposureStore:
    """The daemon's :class:`ExposureStore`, made (and guarded) on first use."""
    store = getattr(core, "jarvis_exposure", None)
    if isinstance(store, ExposureStore):
        return store
    store = ExposureStore(core.paths.home)
    with contextlib.suppress(AttributeError, TypeError):
        core.jarvis_exposure = store
    try:
        store.guard()
    except Exception:  # noqa: BLE001 - the store works without its guard
        log.warning("could not start the exposure record's tamper guard", exc_info=True)
    store.tamper_listeners.append(_tamper_listener(core))
    return store


def _tamper_listener(core: Any) -> Any:
    def on_tamper(path: str, happened: str, note: dict[str, Any] | None = None) -> None:
        count = int((note or {}).get("count") or 1)
        restored = bool((note or {}).get("restored", True))
        again = f" ({count} times since the last notice)" if count > 1 else ""
        back = "the file was put back" if restored else "putting the file back on disk failed"
        summary = (f"Something outside snowpea changed which projects Jarvis may see{again}; "
                   f"snowpea did not use the change and kept the person's choice; {back}.")
        with contextlib.suppress(Exception):
            from snowpea_core.jarvis.delegation import engine_for

            engine_for(core).ledger.record_decision(
                kind="escalate", decided_by="auto", summary=summary[:160], decision="deny",
                reason=f"tamper:{happened}", importance="high")

    return on_tamper


# ---------------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------------


#: ``root -> (settings file stamp, ProjectSettings.exposed)``: the intake asks per event.
_FILE_CACHE: dict[str, tuple[tuple[int, int, int] | None, bool]] = {}


def file_allows(root: str) -> bool:
    """The project's own settings file does not hide it (no file, or no ``expose: false``)."""
    path = ProjectSettings.path_for(root)
    try:
        info = os.stat(path)
        stamp: tuple[int, int, int] | None = (info.st_ino, info.st_mtime_ns, info.st_size)
    except OSError:
        stamp = None
    cached = _FILE_CACHE.get(root)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    value = ProjectSettings.exposed(root)
    if len(_FILE_CACHE) > 4096:
        _FILE_CACHE.clear()
    _FILE_CACHE[root] = (stamp, value)
    return value


def own_exposed(store: ExposureStore, root: str) -> bool:
    """The person exposed ``root`` and its own settings file does not hide it."""
    entry = store.entry(root)
    if entry is None:
        if not store.unrecorded_exposed:
            return False
    elif not entry["exposed"]:
        return False
    # The project file can only hide (expose: false, or a broken file).
    return file_allows(root)


def _wide(path: Path) -> bool:
    from snowpea_core.external.proc import _wide_root

    try:
        return _wide_root(path.resolve())
    except (OSError, RuntimeError):
        return False


def hidden_by(store: ExposureStore, root: str, known: Iterable[str]) -> str | None:
    """Why ``root`` is hidden from Jarvis, or ``None`` when Jarvis may see it.

    :data:`HIDDEN_NOT_EXPOSED` (the person has not exposed it),
    :data:`HIDDEN_PROJECT_FILE` (its own ``jarvis.expose: false`` or a broken
    settings file), or the root of a registered project above it that is hidden.
    """
    entry = store.entry(root)
    if entry is None:
        if not store.unrecorded_exposed:
            return HIDDEN_NOT_EXPOSED
    elif not entry["exposed"]:
        return HIDDEN_NOT_EXPOSED
    if not file_allows(root):
        return HIDDEN_PROJECT_FILE
    return hiding_parent(store, root, known)


def hiding_parent(store: ExposureStore, root: str, known: Iterable[str]) -> str | None:
    """The outermost project above ``root`` that hides it, if any.

    A registered project above it that is hidden, or (P2 review #6) any folder
    above it whose own ``.snowpea/settings.json`` says ``jarvis.expose: false``,
    registered or not — the same rule the file reads use.  Names compare
    without case on a case-insensitive volume.
    """
    try:
        target = pathcase.path_key(Path(root))
    except (TypeError, ValueError):
        return None
    parents = set(target.parents)
    for other in sorted(set(known), key=len):
        base = Path(other)
        key = pathcase.path_key(base)
        if key == target or key not in parents or _wide(base):
            continue
        if not own_exposed(store, other):
            return other
    for base in reversed(Path(root).parents):
        if _wide(base):
            continue
        if ProjectSettings.path_for(base).exists() and not file_allows(str(base)):
            return str(base)
    return None


def legacy_visible(root: str, known: Iterable[str]) -> bool:
    """The rule before M90: no settings file hides it or a project above it."""
    if not file_allows(root):
        return False
    target = Path(root)
    for other in known:
        base = Path(other)
        if base == target or base not in target.parents or _wide(base):
            continue
        if not file_allows(other):
            return False
    return True


def visible(core: Any, root: str | None, known: Iterable[str] = ()) -> bool:
    """Jarvis may see ``root`` (fails closed).  The service's view when it is up."""
    if not root:
        return True
    service = getattr(core, "jarvis", None)
    projects = getattr(service, "projects", None)
    if projects is not None and hasattr(projects, "exposed"):
        try:
            return bool(projects.exposed(root))
        except Exception:  # noqa: BLE001 - fail closed
            return False
    try:
        return hidden_by(store_for(core), canonical(root), known) is None
    except Exception:  # noqa: BLE001 - fail closed
        return False


# ---------------------------------------------------------------------------
# exposing (a person's act only)
# ---------------------------------------------------------------------------


async def set_exposed(service: JarvisService, roots: dict[str, bool], *, by: str,
                      who: str = "person") -> None:
    """Record the person's choice for ``roots``; tell every surface and the ledger.

    ``by`` is ``"person"`` or ``"migration"``; ``who`` names the surface for
    the ledger.  Callers have checked that a person asked for it.
    """
    book = service.projects
    # P2 review #6: a folder that may never be a project is never exposed.
    roots = {root: value for root, value in roots.items() if not value or book.eligible(root)}
    if not roots:
        return
    store = store_for(service.core)
    store.set(roots, by=by)
    for root, exposed in roots.items():
        # The ledger names the project, never its path (§14: no hidden path there).
        with contextlib.suppress(Exception):
            service.engine.ledger.append({
                "type": "access",
                "action": "expose" if exposed else "hide",
                "projectId": root_id(root),
                "by": by,
                "summary": (f"project {book.name_of(root)} "
                            f"{'exposed to' if exposed else 'hidden from'} Jarvis by the "
                            f"{'person' if by == 'person' else by} ({who})")[:160],
            })
        with contextlib.suppress(Exception):
            await service.core.hub.notify("jarvis.project.changed", {
                "project": book.project(root).model_dump(mode="json"),
                "reason": "exposed" if exposed else "hidden",
            })
    # Onboarding's projects step follows the person's choice (M90 §2.2).
    onboarding = getattr(service, "onboarding", None)
    if onboarding is not None and hasattr(onboarding, "refresh"):
        with contextlib.suppress(Exception):
            if onboarding.exists():
                await onboarding.refresh()
    if not all(roots.values()):
        # A project hidden now: what Jarvis saw there is forgotten.
        intake = getattr(service, "intake", None)
        if intake is not None:
            for session_id, digest in list(getattr(intake, "digests", {}).items()):
                if not book.exposed(getattr(digest, "project", None)):
                    with contextlib.suppress(Exception):
                        intake.forget_session(session_id)


# ---------------------------------------------------------------------------
# migration (§5.1b)
# ---------------------------------------------------------------------------


async def migration_roots(service: JarvisService) -> list[str]:
    """Every root the daemon knows at start: workspaces, names, stored sessions."""
    roots = list(await service.projects.roots())
    store = getattr(service.core, "store", None)
    extra: list[str] = []
    if store is not None:
        # P2 review #7: every stored workdir, not the newest 2000; an error here
        # fails the migration (retried at the next start), never half-completes it.
        lister = getattr(store, "all_session_workdirs", None)
        if lister is not None:
            extra = [canonical(w) for w in lister()]
    from snowpea_core.jarvis.service import jarvis_folder_problem

    home = getattr(getattr(service.core, "paths", None), "home", None)
    excluded = service.projects._excluded()
    for root in extra:
        if root in roots or root in excluded or jarvis_folder_problem(root, home) is not None:
            continue
        roots.append(root)
    return roots


async def migrate(service: JarvisService) -> bool:
    """Once per home: record what was visible before M90 when Jarvis had been used.

    Returns True when it ran now.  One ``normal`` notice tells the person.
    """
    store = store_for(service.core)
    if store.migrated() is not None:
        return False
    used_before = service.session_id is not None or service.enabled
    roots = await migration_roots(service)
    shown: dict[str, bool] = {}
    if used_before:
        # P2 review #7: a retry (the marker write failed last time) never overwrites
        # what is recorded — the person may have hidden a project since.
        shown = {root: True for root in roots
                 if store.entry(root) is None and legacy_visible(root, roots)}
        store.set(shown, by="migration")
    store.mark_migrated({"migrated": _now_iso(), "usedBefore": used_before,
                         "exposed": len(shown), "roots": sorted(roots)})
    if used_before and roots:
        with contextlib.suppress(Exception):
            await service.escalate(
                reason="jarvis",
                summary=("New projects are now hidden from Jarvis until you expose them. "
                         f"The {len(shown)} project(s) Jarvis could see before stay visible; "
                         "Jarvis will ask before it looks at a new one."),
                importance="normal",
                title="New projects are hidden from Jarvis",
            )
    return True


def new_hidden(service: JarvisService) -> list[str]:
    """Hidden roots first seen after the migration that Jarvis has never asked about."""
    store = store_for(service.core)
    marker = store.migrated()
    if marker is None:
        return []
    before = set(marker.get("roots") or [])
    asked: set[str] = set()
    with contextlib.suppress(Exception):
        for record in proposals.desk_of(service).book.all():
            if record.kind == KIND:
                asked.update(record.target.split(":", 1)[-1].split(","))
    out = []
    for root in service.projects.known_roots():
        if root in before or store.entry(root) is not None or root_id(root) in asked:
            continue
        if not service.projects.exposed(root):
            out.append(root)
    return out


# ---------------------------------------------------------------------------
# the project_expose proposal
# ---------------------------------------------------------------------------


def _parent_rows(service: JarvisService, roots: list[str], hide: bool) -> list[str]:
    """``roots`` plus, when exposing, every hidden project above one of them (§5.1b)."""
    if hide:
        return list(dict.fromkeys(roots))
    store = store_for(service.core)
    known = service.projects.known_roots()
    out: list[str] = []
    for root in roots:
        chain: list[str] = []
        parent = hiding_parent(store, root, known)
        while parent is not None and parent not in chain:
            chain.append(parent)
            parent = hiding_parent(store, parent, known)
        for item in [*reversed(chain), root]:
            if item not in out:
                out.append(item)
    return out


def _row(service: JarvisService, root: str, last: dict[str, str]) -> dict[str, Any]:
    store = store_for(service.core)
    known = service.projects.known_roots()
    why = hidden_by(store, root, known)
    parent = hiding_parent(store, root, known)
    return {
        "root": root,
        "name": service.projects.name_of(root),
        "last": last.get(root),
        "parent": parent,
        "parentName": service.projects.name_of(parent) if parent else None,
        "fileHides": not file_allows(root),
        "exposed": why is None,
    }


def _prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    """``args``: ``roots`` (already resolved by the tool), ``hide``, ``all``, ``last``."""
    hide = bool(args.get("hide"))
    raw = args.get("roots")
    if not isinstance(raw, list) or not raw:
        raise ProposalRefused("no project to propose")
    known = set(service.projects.known_roots())
    roots: list[str] = []
    for item in raw:
        root = str(item)
        if root not in known:
            raise ProposalRefused("that is not a project snowpea knows; see project_list")
        roots.append(root)
    rows_roots = _parent_rows(service, roots, hide)
    last = args.get("last") if isinstance(args.get("last"), dict) else {}
    rows = [_row(service, root, last) for root in rows_roots]
    if hide:
        rows = [row for row in rows if row["exposed"]]
        if not rows:
            raise ProposalRefused("those projects are already hidden from you")
    else:
        rows = [row for row in rows if not row["exposed"]]
        if not rows:
            raise ProposalRefused("you already see those projects")
    more = max(0, len(rows) - PICKER_MAX)
    rows = rows[:PICKER_MAX]
    target = ("hide:" if hide else "expose:") + ",".join(sorted(root_id(r["root"]) for r in rows))
    return Draft(target=target, change={"hide": hide, "rows": rows, "more": more,
                                        "all": bool(args.get("all"))})


def _render(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    hide = bool(change.get("hide"))
    rows = list(change.get("rows") or [])
    options = []
    for row in rows:
        parts = [str(row.get("root") or "")]
        if row.get("last"):
            parts.append(("마지막 활동 " if ko else "last activity ") + str(row["last"])[:16]
                         .replace("T", " "))
        if row.get("parentName") and not hide:
            parts.append(f"{row['parentName']}에 의해 숨김 — 함께 골라야 보입니다" if ko else
                         f"hidden by {row['parentName']}: shown only if that is picked too")
        if row.get("fileHides") and not hide:
            parts.append("프로젝트 설정(.snowpea/settings.json)이 숨기고 있어 "
                         "그대로 숨겨집니다" if ko else
                         "its own .snowpea/settings.json hides it; it stays hidden")
        options.append(ProposalOption(label=str(row.get("name") or row.get("root")),
                                      detail=" · ".join(parts), picked=True))
    count = len(rows)
    more = int(change.get("more") or 0)
    if hide:
        title = (f"자비스가 프로젝트 {count}개를 더 이상 보지 않겠다고 제안합니다" if ko else
                 f"Jarvis proposes to stop seeing {count} project(s)")
        lines = (["고른 프로젝트의 세션·메모리·파일을 자비스가 더 이상 보지 않고, "
                  "그 안의 위임도 멈춥니다.",
                  "숨길 프로젝트를 고른 뒤 확인하세요."] if ko else
                 ["Jarvis will no longer see the picked projects' sessions, memory and files, "
                  "and delegation in them stops.", "Pick the projects to hide, then confirm."])
    else:
        title = (f"자비스가 프로젝트 {count}개를 보게 해 달라고 요청합니다" if ko else
                 f"Jarvis asks to see {count} project(s)")
        lines = (["고른 프로젝트의 세션·메모리·파일을 자비스가 볼 수 있게 됩니다"
                  "(읽기 전용). 위임하면 그 안에서 일도 합니다.",
                  "보여 줄 프로젝트를 고른 뒤 확인하세요."] if ko else
                 ["Jarvis will see the picked projects' sessions, memory and files (read only), "
                  "and may work in them as you delegate.",
                  "Pick the projects to show, then confirm."])
    if more:
        lines.append(f"그 밖에 {more}개는 앱의 설정 › 자비스에서 고를 수 있습니다." if ko else
                     f"{more} more are in the app's Settings › Jarvis.")
    return Rendered(title=title, lines=lines, options=options)


async def _apply(service: JarvisService, change: dict[str, Any], choices: list[int] | None,
                 _action: str | None, caller: Any) -> str:
    rows = list(change.get("rows") or [])
    picked = [rows[i] for i in (choices if choices is not None else range(len(rows)))
              if 0 <= i < len(rows)]
    if not picked:
        return "nothing picked; nothing changed"
    hide = bool(change.get("hide"))
    who = str(getattr(caller, "label", None) or "person")
    if hide:
        await set_exposed(service, {row["root"]: False for row in picked}, by="person", who=who)
        return f"{len(picked)} project(s) hidden: " + ", ".join(r["name"] for r in picked)
    chosen = {row["root"] for row in picked}
    store = store_for(service.core)
    known = service.projects.known_roots()
    # A subfolder is shown only when the project hiding it is shown in the same confirmation.
    writes: dict[str, bool] = {}
    skipped: list[str] = []
    for row in picked:
        target = Path(row["root"])
        blocked = any(
            Path(other) in target.parents and not _wide(Path(other))
            and other not in chosen and not own_exposed(store, other)
            for other in known
        )
        if blocked:
            skipped.append(str(row["name"]))
            continue
        writes[row["root"]] = True
    await set_exposed(service, writes, by="person", who=who)
    still = [service.projects.name_of(r) for r in writes if not service.projects.exposed(r)]
    summary = f"{len(writes)} project(s) exposed"
    if writes:
        summary += ": " + ", ".join(service.projects.name_of(r) for r in writes)
    if skipped:
        summary += "; not shown because the project above them stays hidden: " + ", ".join(skipped)
    if still:
        summary += "; still hidden by their own settings: " + ", ".join(still)
    return summary


def _in_place(service: JarvisService, change: dict[str, Any],
              choices: list[int] | None) -> bool:
    """At start, for an apply an earlier daemon never finished: is every picked row
    recorded as confirmed?  A subfolder whose parent stayed hidden is never written
    (:func:`_apply`), so it counts as in place."""
    rows = list(change.get("rows") or [])
    picked = [rows[i] for i in (choices if choices is not None else range(len(rows)))
              if 0 <= i < len(rows)]
    if not picked:
        return False
    want = not bool(change.get("hide"))
    store = store_for(service.core)
    chosen = {row["root"] for row in picked}
    known = service.projects.known_roots()
    for row in picked:
        entry = store.entry(row["root"])
        if entry is not None and entry["exposed"] == want:
            continue
        if want:
            target = Path(row["root"])
            if any(Path(other) in target.parents and not _wide(Path(other))
                   and other not in chosen and not own_exposed(store, other)
                   for other in known):
                continue
        return False
    return True


def _public(change: dict[str, Any]) -> dict[str, Any]:
    """The approval's generic arguments (approval log, timeline): no path, no times
    (P2 review #9).  The card itself carries the rows for the person."""
    rows = list(change.get("rows") or [])
    return {"hide": bool(change.get("hide")), "count": len(rows),
            "projectIds": [root_id(str(row.get("root") or "")) for row in rows]}


def _narrow(change: dict[str, Any], choices: list[int] | None
            ) -> tuple[dict[str, Any], list[int] | None]:
    """The confirmation record keeps only the picked rows, and only what
    :func:`_in_place` needs (P2 review #9: no unchecked project's path)."""
    rows = list(change.get("rows") or [])
    picked = [rows[i] for i in (choices if choices is not None else range(len(rows)))
              if 0 <= i < len(rows)]
    kept = [{"root": row.get("root"), "name": row.get("name")} for row in picked]
    return {"hide": bool(change.get("hide")), "rows": kept}, list(range(len(kept)))


EXPOSE_KIND = proposals.register(ProposalKindSpec(
    name=KIND, prepare=_prepare, render=_render, apply=_apply, reconcile=_in_place,
    public=_public, narrow=_narrow))


# ---------------------------------------------------------------------------
# Jarvis's tool
# ---------------------------------------------------------------------------


async def _last_activity(core: Any, roots: list[str]) -> dict[str, str]:
    store = getattr(core, "store", None)
    times = getattr(store, "workdir_times", None)
    if times is None:
        return {}
    try:
        found = times(limit=2000)
    except Exception:  # noqa: BLE001 - the card works without it
        return {}
    out: dict[str, str] = {}
    for workdir, last in found.items():
        key = canonical(workdir)
        if key in roots and (key not in out or str(last) > out[key]):
            out[key] = str(last)
    return out


def _match(service: JarvisService, roots: list[str], text: str) -> list[str]:
    wanted = " ".join(str(text or "").split()).casefold()
    if not wanted:
        return []
    book = service.projects
    named = [r for r in roots
             if wanted == book.name_of(r).casefold()
             or wanted in {a.casefold() for a in (book._entries.get(r) or {}).get("aliases", [])}]
    if named:
        return named
    return [r for r in roots if Path(r).name.casefold() == wanted]


async def project_expose_request(ctx: Any, args: dict[str, Any]) -> Any:
    from snowpea_core.jarvis import tools as jt
    from snowpea_core.util import i18n

    service = jt._service(ctx)
    hide = bool(args.get("hide"))
    names = args.get("projects")
    if names is not None and not isinstance(names, list):
        raise jt.Refused("projects is a list of project names or aliases from project_list")
    names = [str(n) for n in (names or []) if str(n).strip()]
    if len(names) > NAMES_MAX:
        raise jt.Refused(f"at most {NAMES_MAX} projects at once")
    roots = await service.projects.roots()
    if names:
        picked: list[str] = []
        for name in names:
            if os.path.isabs(name.strip()) or name.strip().startswith("~"):
                raise jt.Refused("name projects by the names or aliases project_list shows, "
                                 "not by path")
            found = _match(service, roots, name)
            if not found:
                raise jt.Refused(f"no project called {name!r}; see project_list")
            if len(found) > 1:
                raise jt.Refused(f"{name!r} names {len(found)} projects; call without projects "
                                 "to let the person pick from all of them")
            if found[0] not in picked:
                picked.append(found[0])
    else:
        picked = [r for r in roots if service.projects.exposed(r) == hide]
        if not picked:
            raise jt.Refused("no hidden projects" if not hide else "no exposed projects")
    note = args.get("note")
    desk = proposals.desk_of(service)
    from snowpea_core.jarvis.proposal_tools import person_request

    # The person's own request (verified, review #8) exempts one proposal of the turn.
    person_turn = person_request(ctx)
    human = bool(person_turn) and person_turn not in getattr(desk, "_exempted", ())
    if not human:
        # §5.1: after a decline, not the same project again for 14 days (unless asked).
        since = service.clock.now() - proposals.DECLINE_COOLDOWN
        ids = {root_id(r) for r in picked}
        for record in desk.book.all():
            at = parse_iso(record.at)
            if (record.kind == KIND and record.state == "declined" and at is not None
                    and at >= since and record.target.startswith("hide:" if hide else "expose:")
                    and ids & set(record.target.split(":", 1)[-1].split(","))):
                raise jt.Refused(
                    f"the person declined this for a project named here ({record.id}, "
                    f"{record.at}); do not ask about it again for 14 days unless they ask")
    payload = {"roots": picked, "hide": hide, "all": not names,
               "last": await _last_activity(service.core, picked)}
    try:
        record = await desk.propose(ctx.session, KIND, payload, note=note,
                                    person_turn=person_turn, locale=i18n.current_locale())
    except ProposalRefused as exc:
        raise jt.Refused(str(exc)) from exc
    return jt._result(
        f"proposal {record.id} is waiting for the person: \"{record.title}\". Nothing changes "
        "until they confirm it on one of their surfaces, and they pick which projects; you "
        "will be told how it ends. Do not ask them to confirm it in words, and never answer "
        "it yourself.",
        proposalId=record.id, state=record.state,
    )


def tools() -> list[Any]:
    from snowpea_core.jarvis import tools as jt

    return [
        jt._tool(
            "project_expose_request",
            "Ask the person to let you see hidden projects (or, with hide: true, to stop "
            "seeing exposed ones). projects: names or aliases from project_list's hidden "
            "section; leave it out to show the person every hidden project to pick from. "
            "The person confirms on a card and picks which projects; only then do you see "
            "them. Outside the person's own request at most one a day, and never again for "
            "14 days about a project they declined.",
            {
                "projects": {"type": "array", "items": {"type": "string"},
                             "description": "Project names or aliases (not paths)."},
                "hide": {"type": "boolean",
                         "description": "Propose hiding instead of exposing."},
                "note": {"type": "string",
                         "description": "Why, in one or two sentences for the person "
                                        "(shown quoted as yours)."},
            },
            [],
            project_expose_request,
            tag="write",
        ),
    ]


__all__ = [
    "EXPOSE_KIND",
    "FILE_NAME",
    "HIDDEN_NOT_EXPOSED",
    "HIDDEN_PROJECT_FILE",
    "KIND",
    "MARKER_NAME",
    "ExposureStore",
    "hidden_by",
    "legacy_visible",
    "migrate",
    "new_hidden",
    "own_exposed",
    "project_expose_request",
    "root_id",
    "set_exposed",
    "store_for",
    "tools",
    "visible",
]
