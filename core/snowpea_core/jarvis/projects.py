"""Projects as Jarvis and the person call them, and which ones Jarvis may see.

A project is a conversation folder: a workspace row (``session/workspaces.py``)
or the workdir of a live top-level session, keyed by its canonical path.  Its
display name is what the person settled on with ``jarvis.project.rename``,
else the workspace title, else the folder name; aliases are other names the
person uses for it.  Names and aliases live in ``$SNOWPEA_HOME/jarvis/projects.json``,
outside every project, so a session working in a project cannot rename it.

Exposure (M90 §5) is the person's choice in ``$SNOWPEA_HOME/jarvis/exposure.json``
(:mod:`snowpea_core.jarvis.exposure`): new projects are hidden until the person
exposes them.  A project's own ``jarvis.expose: false`` still hides it; its
``expose: true`` is ignored.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from snowpea_core.server.protocol import JarvisProject
from snowpea_core.session.workspaces import canonical

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.jarvis.projects")

NAME_MAX = 80
ALIAS_MAX = 64
ALIASES_MAX = 20


class ProjectError(ValueError):
    """A rename or alias change that cannot be applied."""


def _clean(text: str, limit: int, what: str) -> str:
    value = " ".join(str(text or "").split())
    if len(value) > limit:
        raise ProjectError(f"{what} is longer than {limit} characters")
    return value


class ProjectBook:
    """Names, aliases and exposure of the projects Jarvis oversees."""

    def __init__(self, core: Core, path: Path) -> None:
        self.core = core
        self.path = path
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {}
        self._titles: dict[str, str] = {}
        #: ``(jarvis.folder setting, its canonical path)``.
        self._folder: tuple[str | None, str | None] = (None, None)
        #: root -> may be a project (P2 review #6).
        self._eligible: dict[str, bool] = {}
        self._load()

    # -- storage -------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            log.warning("ignoring unreadable %s", self.path, exc_info=True)
            return
        projects = raw.get("projects") if isinstance(raw, dict) else None
        if not isinstance(projects, dict):
            return
        for root, entry in projects.items():
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            aliases = entry.get("aliases")
            self._entries[str(root)] = {
                "name": str(name) if isinstance(name, str) and name.strip() else None,
                "aliases": [str(a) for a in aliases if isinstance(a, str) and a.strip()]
                if isinstance(aliases, list)
                else [],
            }

    def _save(self) -> None:
        data = {
            "projects": {
                root: entry
                for root, entry in sorted(self._entries.items())
                if entry.get("name") or entry.get("aliases")
            }
        }
        from snowpea_core.util.atomic import write_atomic

        write_atomic(self.path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    # -- exposure ------------------------------------------------------
    @property
    def exposure(self) -> Any:
        """The daemon's exposure record (:class:`~snowpea_core.jarvis.exposure.ExposureStore`)."""
        from snowpea_core.jarvis.exposure import store_for

        return store_for(self.core)

    def exposed(self, root: str | None) -> bool:
        """Whether Jarvis may see the project at ``root`` (M90 §5.1a, security review M2).

        Visible only when the person exposed it (``exposure.json``), its own
        settings file does not hide it (``jarvis.expose: false``, or a file
        that exists but is unreadable), and no registered project above it is
        hidden: a subfolder never re-exposes what its parent hides.  (A folder
        too wide to stand for its contents — home, ``/`` — hides only itself.)
        Jarvis's own folder is always its own.
        """
        if not root:
            return True
        return self.hidden_by(root) is None

    def hidden_by(self, root: str) -> str | None:
        """Why Jarvis may not see ``root`` (:func:`~snowpea_core.jarvis.exposure.hidden_by`)."""
        from snowpea_core.jarvis import exposure

        with contextlib.suppress(Exception):
            folder = str(self.core.settings.jarvis.folder)
            if self._folder[0] != folder:
                self._folder = (folder, canonical(os.path.expanduser(folder)))
            if root == self._folder[1]:
                return None
        try:
            return exposure.hidden_by(self.exposure, root, self.known_roots())
        except Exception:  # noqa: BLE001 - fail closed (security review M2)
            log.warning("could not judge the exposure of %s", root, exc_info=True)
            return exposure.HIDDEN_NOT_EXPOSED

    # -- roots ---------------------------------------------------------
    def _excluded(self) -> set[str]:
        """Folders that are not projects: Jarvis's own folder and the home."""
        out: set[str] = set()
        with contextlib.suppress(Exception):
            out.add(canonical(os.path.expanduser(self.core.settings.jarvis.folder)))
        with contextlib.suppress(Exception):
            out.add(canonical(self.core.paths.home))
        return out

    async def roots(self) -> list[str]:
        """Every project root snowpea knows, in workspace order, then the rest by name."""
        ordered: list[str] = []
        store = getattr(self.core, "store", None)
        if store is not None:
            from snowpea_core.session import workspaces

            try:
                for row in await workspaces.list_all(store):
                    path = str(row["path"])
                    ordered.append(path)
                    if row.get("title"):
                        self._titles[path] = str(row["title"])
            except Exception:  # noqa: BLE001 - a listing never fails over the sidebar table
                log.debug("could not read the workspaces", exc_info=True)
        extra: set[str] = set(self._entries)
        for session in self.core.sessions.all():
            if getattr(session, "parent_session_id", None):
                continue
            extra.add(canonical(session.workdir))
        excluded = self._excluded()
        seen: set[str] = set()
        out: list[str] = []
        from snowpea_core.jarvis.service import jarvis_folder_problem

        home = getattr(getattr(self.core, "paths", None), "home", None)
        for root in [*ordered, *sorted(extra)]:
            if root in seen or root in excluded:
                continue
            if jarvis_folder_problem(root, home) is not None:
                # A root that is, holds or lies in $SNOWPEA_HOME or a credential
                # folder (or is / or the home folder) is never in Jarvis's reach
                # (security review 1 M1, closed in review 3).
                continue
            seen.add(root)
            out.append(root)
        self._known = list(out)
        return out

    def known_roots(self) -> list[str]:
        """The project roots as of the last :meth:`roots`, plus what is live now (sync).

        For the Jarvis session's read limits, which run inside the agent loop.
        """
        found: set[str] = set(getattr(self, "_known", []) or [])
        found.update(self._entries)
        for session in self.core.sessions.all():
            if getattr(session, "parent_session_id", None):
                continue
            with contextlib.suppress(Exception):
                found.add(canonical(session.workdir))
        # P2 review #6: one eligibility rule for every caller — a root that is, holds
        # or lies in $SNOWPEA_HOME or a credential folder (or is / or the home) is
        # never a project here either, so no card or read root can name it.
        return sorted(root for root in found - self._excluded() if self.eligible(root))

    def eligible(self, root: str) -> bool:
        """``root`` may be a project Jarvis is shown (``jarvis_folder_problem``, cached)."""
        cached = self._eligible.get(root)
        if cached is not None:
            return cached
        from snowpea_core.jarvis.service import jarvis_folder_problem

        home = getattr(getattr(self.core, "paths", None), "home", None)
        try:
            value = jarvis_folder_problem(root, home) is None
        except Exception:  # noqa: BLE001 - fail closed
            value = False
        if len(self._eligible) > 4096:
            self._eligible.clear()
        self._eligible[root] = value
        return value

    # -- names ---------------------------------------------------------
    def name_of(self, root: str) -> str:
        entry = self._entries.get(root) or {}
        if entry.get("name"):
            return str(entry["name"])
        if self._titles.get(root):
            return self._titles[root]
        return Path(root).name or root

    def project(self, root: str) -> JarvisProject:
        entry = self._entries.get(root) or {}
        why = self.hidden_by(root)
        record = None
        with contextlib.suppress(Exception):
            record = self.exposure.entry(root)
        by = (record or {}).get("by") if (record or {}).get("exposed") else None
        return JarvisProject(
            root=root,
            name=self.name_of(root),
            aliases=list(entry.get("aliases") or []),
            exposed=why is None,
            named=bool(entry.get("name")),
            exposedBy=by if by in ("person", "migration") else None,
            hiddenBy=why,
        )

    async def list(self) -> list[JarvisProject]:
        return [self.project(root) for root in await self.roots()]

    async def hidden(self) -> list[str]:
        return [root for root in await self.roots() if not self.exposed(root)]

    def resolve(self, text: str) -> str | None:
        """The root a name, alias, folder name or path refers to; ``None`` if none or ambiguous."""
        wanted = " ".join(str(text or "").split()).casefold()
        if not wanted:
            return None
        if os.path.isabs(str(text).strip()):
            return canonical(str(text).strip())
        candidates = set(self._entries) | set(self._titles)
        hits = {
            root
            for root in candidates
            if wanted == self.name_of(root).casefold()
            or wanted in {a.casefold() for a in (self._entries.get(root) or {}).get("aliases", [])}
        }
        if not hits:
            hits = {root for root in candidates if Path(root).name.casefold() == wanted}
        return next(iter(hits)) if len(hits) == 1 else None

    async def _known_root(self, root: str) -> str:
        if not root or not os.path.isabs(root):
            raise ProjectError("root must be an absolute project folder")
        key = canonical(root)
        if key in self._excluded():
            raise ProjectError(f"{key} is not a project folder")
        if key in await self.roots() or Path(key).is_dir():
            return key
        raise ProjectError(f"no project at {key}")

    def _taken(self, label: str, root: str) -> str | None:
        """The other project already called ``label``, if any."""
        folded = label.casefold()
        for other in set(self._entries) | set(self._titles):
            if other == root:
                continue
            names = {self.name_of(other).casefold()}
            names |= {a.casefold() for a in (self._entries.get(other) or {}).get("aliases", [])}
            if folded in names:
                return other
        return None

    async def rename(self, root: str, name: str | None) -> JarvisProject:
        key = await self._known_root(root)
        clean = _clean(name or "", NAME_MAX, "name")
        if clean:
            other = self._taken(clean, key)
            if other is not None:
                raise ProjectError(f"{clean!r} already names {other}")
        with self._lock:
            entry = self._entries.setdefault(key, {"name": None, "aliases": []})
            entry["name"] = clean or None
            self._save()
        return self.project(key)

    async def alias(self, root: str, add: list[str], remove: list[str]) -> JarvisProject:
        key = await self._known_root(root)
        adding = [_clean(item, ALIAS_MAX, "alias") for item in add]
        removing = {_clean(item, ALIAS_MAX, "alias").casefold() for item in remove}
        with self._lock:
            entry = self._entries.setdefault(key, {"name": None, "aliases": []})
            aliases = [a for a in entry["aliases"] if a.casefold() not in removing]
            for alias in adding:
                if not alias or alias.casefold() in {a.casefold() for a in aliases}:
                    continue
                other = self._taken(alias, key)
                if other is not None:
                    raise ProjectError(f"{alias!r} already names {other}")
                aliases.append(alias)
            if len(aliases) > ALIASES_MAX:
                raise ProjectError(f"a project keeps at most {ALIASES_MAX} aliases")
            entry["aliases"] = aliases
            self._save()
        return self.project(key)


__all__ = ["ProjectBook", "ProjectError"]
