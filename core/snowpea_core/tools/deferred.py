"""Deferred tools: the model gets a handful of schemas and a list of names.

Every round re-sends the whole tool list, so a daemon with two MCP servers pays
for forty tool schemas on every single provider call whether or not the turn
could ever use one.  The fix is claw-code's: keep a small *eager* set whose
schemas are always sent, and describe everything else by **name only** in one
grouped line.  ``tool_search`` turns a name into a schema, and a tool loaded
that way stays loaded for the rest of the session.

Nothing is taken away from the model: a deferred tool that is called anyway
still runs — the registry wraps it so the call loads it on the way.

``tools.deferred: false`` restores the old behaviour, and ``tools.eager``
forces named tools back into the always-sent set.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.providers.base import ToolSpec

#: The tool that turns a deferred name into a schema.  Always eager: without it
#: the grouped line would name tools the model has no way to reach.
TOOL_SEARCH = "tool_search"

#: Always sent in full.  These are the tools a coding turn reaches for before
#: it knows anything about the task, so deferring them would only cost a round.
EAGER_TOOLS: frozenset[str] = frozenset(
    {
        "read_file",
        "view_image",
        "write_file",
        "patch",
        "shell",
        "execute_code",
        "grep",
        "glob",
        "ask_user",
        "delegate_task",
        "skill_view",
        "set_mode",
    }
)

#: The eager set for a read-only child (an ``explore`` or ``reviewer``
#: definition).  Its whole job is to look and report, so it starts with the
#: three tools that do that and loads an LSP or git tool if it wants one.
READONLY_EAGER_TOOLS: frozenset[str] = frozenset({"read_file", "view_image", "grep", "glob"})

#: What an agent keeps however its tool list is narrowed: reading and finding
#: tools harm nothing, and a delegated child told to "check the output" but
#: handed only ``shell`` spent its rounds on refusals for ``read_file``/``glob``.
ALWAYS_ALLOWED: frozenset[str] = READONLY_EAGER_TOOLS | {"tool_search"}


def narrowed(allowed: Iterable[str] | None, session: Any = None) -> set[str] | None:
    """An agent's tool list with :data:`ALWAYS_ALLOWED` added; ``None`` stays ``None``.

    Given a delegated ``session``, the host tools it inherited from its parent
    (a browser's ``repl`` and ``browser_*``) are added too: a definition written
    for coding does not name them, and a child of a browser session that could
    not reach the page spent its rounds on ``tool_search`` looking for them.
    """
    if allowed is None:
        return None
    if session is not None and getattr(session, "exclusive_tools", False):
        return {str(name) for name in allowed}
    names = {str(name) for name in allowed} | ALWAYS_ALLOWED
    if session is not None and getattr(session, "is_subagent", False):
        names.update(inherited_host_tools(session))
    return names


def inherited_host_tools(session: Any) -> list[str]:
    """Host tools a delegated ``session`` sees through its parent's host; else ``[]``."""
    if session is None or not getattr(session, "is_subagent", False):
        return []
    from snowpea_core.tools.host_tools import HOST_TOOLS

    return HOST_TOOLS.names_for(session)

#: A session that may call one of these is not read-only, whatever its role
#: says.  ``shell`` is deliberately absent: a read-only reviewer is routinely
#: allowed to run the test suite.
WRITE_TOOLS: frozenset[str] = frozenset({"write_file", "patch", "git_commit", "lsp_rename"})

#: Prefix of the line appended to a deferred tool's first result.
LOADED_NOTE = "loaded {name} for this session"

#: Heading of the one line that names the deferred tools.
DEFERRED_PREFIX = "Deferred (load with tool_search):"

#: What the tools fragment says once about the scheme.
DEFERRED_HINT = (
    "The tools below are not the only ones you have. The groups on the last line "
    "are loaded on demand: call tool_search with what you need (\"select:name,name\" "
    "for exact tools, or a few keywords) and their schemas join your tool list for "
    "the rest of the session. Calling one by name works too."
)

#: Matches at most this many tools per ``tool_search`` call.
MAX_RESULTS = 5

_WORD = re.compile(r"[A-Za-z0-9_]+")


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------


def enabled(settings: Any) -> bool:
    """``tools.deferred``; on by default, and on when there are no settings."""
    tools = getattr(settings, "tools", None)
    if tools is None:
        return True
    return bool(getattr(tools, "deferred", True))


def forced_eager(settings: Any) -> frozenset[str]:
    """``tools.eager`` — names the user wants sent in full whatever we think."""
    tools = getattr(settings, "tools", None)
    names = getattr(tools, "eager", None) or ()
    return frozenset(str(name).strip() for name in names if str(name).strip())


# ---------------------------------------------------------------------------
# which tools a session sends in full
# ---------------------------------------------------------------------------


def loaded(session: Any) -> set[str]:
    """Tools ``tool_search`` (or a lucky guess) has already loaded."""
    names = getattr(session, "loaded_tools", None)
    return set(names) if names else set()


def load(session: Any, names: Iterable[str]) -> list[str]:
    """Mark ``names`` loaded for the rest of ``session``; returns the new ones."""
    current = getattr(session, "loaded_tools", None)
    if current is None:
        current = set()
        try:
            session.loaded_tools = current
        except AttributeError:  # pragma: no cover - a frozen stand-in in a test
            return []
    fresh = [str(name) for name in names if str(name) not in current]
    current.update(fresh)
    return fresh


def is_readonly_child(session: Any) -> bool:
    """True for a delegated session whose tool list contains nothing that writes."""
    if session is None or not getattr(session, "is_subagent", False):
        return False
    allowed = getattr(session, "allowed_tools", None)
    if not allowed:
        return False
    return not (set(allowed) & WRITE_TOOLS)


def eager_names(session: Any = None, extra: Iterable[str] = ()) -> frozenset[str]:
    """Every tool described in full in this session's system prompt.

    A session narrowed by a skill's ``allowed-tools`` or an agent definition is
    already paying for a short list, so all of it stays eager — except a
    read-only child, whose definition hands it fifteen read tools it will use
    two of.
    """
    allowed = getattr(session, "allowed_tools", None) if session is not None else None
    if is_readonly_child(session):
        base = set(READONLY_EAGER_TOOLS)
    elif allowed:
        base = narrowed(allowed, session) or set()
    else:
        base = set(EAGER_TOOLS)
    if not getattr(session, "exclusive_tools", False):
        base.add(TOOL_SEARCH)
    base.update(str(name) for name in extra)
    if not getattr(session, "fixed_tool_list", False):
        base.update(loaded(session))
    # A host's tools are why it attached (a browser's page actions): sent in full.
    from snowpea_core.tools.host_tools import HOST_TOOLS

    base.update(HOST_TOOLS.names_for(session))
    held = held_back(session)
    if held:
        base = {name for name in base if name == TOOL_SEARCH or not held(name)}
    return frozenset(base)


def held_back(session: Any) -> Any:
    """A predicate for the tools an agent definition or host defers, or ``None``.

    ``deferredTools`` patterns and host specs marked ``deferred`` keep even
    allowed, host or always-allowed tools behind ``tool_search``.  Only when
    the session's prompt plan switched it on (``tools.agentDeferred``) and only
    on a provider whose system prompt keeps the tool descriptions fixed. A definition's
    own ``deferredTools`` is its explicit opt-in, so it applies on such a
    provider without the global switch; the hosts' ``deferred`` hints still
    need the switch.
    """
    plan = getattr(session, "prompt_plan", None)
    patterns = tuple(getattr(plan, "deferred", ()) or ())
    switched = bool(getattr(plan, "agent_deferred", False))
    if not switched and not (patterns and getattr(plan, "fixed_list", False)):
        return None
    from snowpea_core.tools.host_tools import HOST_TOOLS

    hosted = {
        name
        for name, tool in HOST_TOOLS.for_session(session).items()
        if switched and getattr(tool, "deferred_hint", False)
    }
    if not patterns and not hosted:
        return None

    def held(name: str) -> bool:
        if name in hosted:
            return True
        return any(
            name.startswith(pattern[:-1]) if pattern.endswith("*") else name == pattern
            for pattern in patterns
        )

    return held


def split(
    specs: Sequence[ToolSpec], session: Any = None, settings: Any = None
) -> tuple[list[ToolSpec], list[ToolSpec]]:
    """``(sent in full, named only)`` for one round's tool list.

    Every spec is stamped with :attr:`ToolSpec.deferred` on the way through, so
    a caller that wants the whole catalogue back can still tell the two apart.
    """
    if not enabled(settings):
        for spec in specs:
            spec.deferred = False
        return list(specs), []
    extra = forced_eager(settings)
    if getattr(session, "fixed_tool_list", False):
        # Some compatible servers only emit native calls for names declared in
        # the request's tools array. Built-in browser tools are used directly
        # from the first round of a local session.
        extra |= {
            spec.name
            for spec in specs
            if spec.source == "builtin"
            and (spec.category == "browser" or spec.name == "web_search")
        }
    eager = eager_names(session, extra)
    keep: list[ToolSpec] = []
    hidden: list[ToolSpec] = []
    for spec in specs:
        spec.deferred = spec.name not in eager
        (hidden if spec.deferred else keep).append(spec)
    return keep, hidden


# ---------------------------------------------------------------------------
# the grouped line
# ---------------------------------------------------------------------------


def group_of(spec: Any) -> str:
    """The label a deferred tool is counted under: its MCP server or category."""
    source = str(getattr(spec, "source", "") or "")
    if source.startswith("mcp:"):
        return source
    category = str(getattr(spec, "category", "") or "")
    if category:
        return category
    name = str(getattr(spec, "name", ""))
    return name.partition("_")[0] or "other"


#: A group this small is listed by tool name: a model that cannot see the name
#: cannot ask ``tool_search`` for it, and a short list costs less than the
#: round spent guessing.
NAMED_GROUP_MAX = 15


def deferred_line(specs: Sequence[Any]) -> str:
    """``Deferred (load with tool_search): browser (8), git (4), …``.

    Names only, grouped, no descriptions — the descriptions are the whole cost
    this scheme exists to avoid.  A group of at most :data:`NAMED_GROUP_MAX`
    tools names them (``browser: repl, current_tab``); a larger one, an MCP
    server's forty tools, stays a count.
    """
    if not specs:
        return ""
    return f"{DEFERRED_HINT}\n\n{DEFERRED_PREFIX} {'; '.join(_grouped(specs))}"


def _grouped(specs: Sequence[Any]) -> list[str]:
    groups_by_label: dict[str, list[str]] = {}
    for spec in specs:
        groups_by_label.setdefault(group_of(spec), []).append(str(getattr(spec, "name", "")))
    parts = []
    for label, names in sorted(groups_by_label.items()):
        if len(names) <= NAMED_GROUP_MAX:
            parts.append(f"{label}: {', '.join(sorted(names))}")
        else:
            parts.append(f"{label} ({len(names)})")
    return parts


def deferred_note(specs: Sequence[Any]) -> str:
    """``{{deferred_tools_note}}`` for an agent prompt (1.55.0): the real deferred state.

    Empty when nothing is deferred, so a prompt never advertises a search
    catalogue that does not exist.
    """
    if not specs:
        return ""
    return (
        "Some of your tools are named but not loaded: "
        f"{'; '.join(_grouped(specs))}. Load one with tool_search "
        "(\"select:name\") before you call it. "
        "Loaded tools join your tool list from the next round on."
    )


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def _terms(query: str) -> tuple[list[str], list[str]]:
    """``"+slack send"`` -> ``(["slack"], ["send"])`` — required, then optional."""
    required: list[str] = []
    optional: list[str] = []
    for raw in str(query or "").split():
        token = raw.strip()
        if not token:
            continue
        if token.startswith("+") and len(token) > 1:
            required.append(token[1:].lower())
        else:
            optional.append(token.lower())
    return required, optional


def _haystack(spec: Any) -> str:
    return f"{getattr(spec, 'name', '')} {getattr(spec, 'description', '')}".lower()


def _score(spec: Any, terms: Sequence[str]) -> int:
    """How well one tool answers the query; name hits count double."""
    name = str(getattr(spec, "name", "")).lower()
    text = _haystack(spec)
    total = 0
    for term in terms:
        if term in name:
            total += 3
        if term in text:
            total += 1
        if any(word.startswith(term) for word in _WORD.findall(text)):
            total += 1
    return total


def search(
    specs: Sequence[ToolSpec], query: str, limit: int = MAX_RESULTS
) -> list[ToolSpec]:
    """Match ``query`` against ``specs``: ``select:a,b`` is exact, else keywords."""
    text = str(query or "").strip()
    if not text:
        return []
    if text.lower().startswith("select:"):
        wanted = [part.strip() for part in text.partition(":")[2].split(",") if part.strip()]
        by_name = {spec.name: spec for spec in specs}
        return [by_name[name] for name in wanted if name in by_name]
    required, optional = _terms(text)
    terms = required + optional
    scored: list[tuple[int, int, ToolSpec]] = []
    for index, spec in enumerate(specs):
        if required and not all(term in _haystack(spec) for term in required):
            continue
        points = _score(spec, terms)
        if points > 0:
            scored.append((points, -index, spec))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [spec for _, _, spec in scored[: max(1, limit)]]


__all__ = [
    "DEFERRED_HINT",
    "DEFERRED_PREFIX",
    "EAGER_TOOLS",
    "LOADED_NOTE",
    "MAX_RESULTS",
    "READONLY_EAGER_TOOLS",
    "TOOL_SEARCH",
    "WRITE_TOOLS",
    "deferred_line",
    "eager_names",
    "enabled",
    "forced_eager",
    "group_of",
    "inherited_host_tools",
    "is_readonly_child",
    "load",
    "loaded",
    "narrowed",
    "search",
    "split",
]
