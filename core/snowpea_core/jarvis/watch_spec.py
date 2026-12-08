"""What an agenda item's ``watch`` may say (M90 §18.11.5, WP24).

A watch is a small JSON object kept on the item.  The server evaluates it **without
a model** on every loop tick and wakes Jarvis only when it changed.  Three
conditions exist; an item has at most one of them:

``{"session": "<session id>", "until": "idle|error|stalled|waiting|closed"}``
    true while that session (one Jarvis may see) is in that state.
``{"item": "<agenda id>"}``
    true once that other agenda item is done or dropped.
``{"probe": {"server", "tool", "args", "path"?}}``
    a read probe (L14): one ``read``-tagged tool of a connected MCP server is
    called, the result (or the JSON path of it) is hashed and compared with the
    last hash.

Every other key is a mark some other part of the server keeps (``event``,
``message``, ``topic``, ``job``, ``repeat`` ...) and is not a condition.  What the
server learns while watching is kept under ``state``; the person's or Jarvis's
words are never rewritten.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

SESSION_UNTIL = ("idle", "error", "stalled", "waiting", "closed")
SERVER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
TOOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$")
ARGS_LIMIT = 1000
PATH_LIMIT = 200
CONDITIONS = ("session", "item", "probe")


class WatchError(ValueError):
    """A watch that does not say what it means."""


@dataclass(frozen=True)
class SessionWatch:
    session: str
    until: str


@dataclass(frozen=True)
class ItemWatch:
    item: str


@dataclass(frozen=True)
class ProbeWatch:
    server: str
    tool: str
    args: dict[str, Any]
    path: str | None = None


Condition = SessionWatch | ItemWatch | ProbeWatch


def parse(watch: dict[str, Any] | None) -> Condition | None:
    """The condition of ``watch``; ``None`` when it is only a mark (or a repeat rule).

    Raises :class:`WatchError` for a condition that is malformed.
    """
    if not watch or "repeat" in watch:
        return None
    present = [key for key in CONDITIONS if key in watch]
    if not present:
        return None
    if len(present) > 1:
        raise WatchError("a watch has one condition: session, item or probe")
    key = present[0]
    value = watch[key]
    if key == "session":
        if not isinstance(value, str) or not ID_RE.match(value):
            raise WatchError("watch.session is a session id")
        until = watch.get("until", "idle")
        if until not in SESSION_UNTIL:
            raise WatchError("watch.until is one of " + ", ".join(SESSION_UNTIL))
        return SessionWatch(value, until)
    if key == "item":
        if not isinstance(value, str) or not ID_RE.match(value):
            raise WatchError("watch.item is an agenda item id")
        return ItemWatch(value)
    if not isinstance(value, dict):
        raise WatchError("watch.probe is an object: server, tool, args, path")
    server, tool = value.get("server"), value.get("tool")
    if not isinstance(server, str) or not SERVER_RE.match(server):
        raise WatchError("watch.probe.server is a configured MCP server name")
    if not isinstance(tool, str) or not TOOL_RE.match(tool):
        raise WatchError("watch.probe.tool is a tool name")
    args = value.get("args", {})
    if not isinstance(args, dict):
        raise WatchError("watch.probe.args is an object")
    if len(json.dumps(args, ensure_ascii=False)) > ARGS_LIMIT:
        raise WatchError(f"watch.probe.args is longer than {ARGS_LIMIT} characters")
    path = value.get("path")
    if path is not None and (not isinstance(path, str) or not path or len(path) > PATH_LIMIT):
        raise WatchError("watch.probe.path is a dotted path such as items.0.status")
    return ProbeWatch(server, tool, args, path)


def check(watch: dict[str, Any] | None) -> None:
    """Refuse a malformed condition (the same call :func:`parse` makes)."""
    parse(watch)


def state_of(watch: dict[str, Any]) -> dict[str, Any]:
    state = watch.get("state")
    return dict(state) if isinstance(state, dict) else {}


def pick(value: Any, path: str | None) -> Any:
    """``value`` at the dotted ``path`` (list indexes are numbers); ``None`` when absent."""
    if not path:
        return value
    for part in path.split("."):
        if isinstance(value, dict):
            if part not in value:
                return None
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value
