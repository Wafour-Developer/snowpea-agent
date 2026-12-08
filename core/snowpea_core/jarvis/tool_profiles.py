"""Tool profiles of agenda work (M90 §18.11.2).

Jarvis itself holds no MCP, mail, web or write tools.  Work on an agenda item
that needs tools runs in a worker session whose tools the **server** chooses
from the item's ``kind`` and ``action`` when the item is made
(:func:`choose`); Jarvis may only **narrow** that profile (:func:`narrow`),
never widen it.

Profiles:

``none``
    no worker; Jarvis's own read tools.
``read:<names>``
    exactly the tools tagged ``read`` in ``mcp.permissions`` for those servers
    (:func:`resolve`).  A name is a configured MCP server, or ``mail`` /
    ``calendar`` for the connected preset servers of that kind.  A tool with no
    ``read`` tag — untagged included (the default tag is ``network``) — is
    never in it.
``search``
    ``web_search`` and ``web_extract`` only.
``browser``
    a Jarvis browser worker (P3); read actions only.
``order:<id>``
    a read profile plus the write tools one standing order names, each behind
    its constraint guard (:mod:`snowpea_core.jarvis.orders`).
"""

from __future__ import annotations

import re
from typing import Any

#: Actions that never need a worker.
_NO_WORKER = frozenset({
    "follow_up", "ask_agent", "ask_person", "watch", "report", "remind",
    "person_task", "propose",
})
#: Kinds whose content is read through connected preset servers.
PRESET_KINDS = ("mail", "calendar")
#: The ``search`` profile's tools.
SEARCH_TOOLS = ("web_search", "web_extract")
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class ProfileError(ValueError):
    """A profile that is malformed or wider than allowed."""


def _probe_server(watch: dict[str, Any] | None) -> str | None:
    probe = (watch or {}).get("probe") if isinstance(watch, dict) else None
    server = probe.get("server") if isinstance(probe, dict) else None
    return str(server) if isinstance(server, str) and _NAME.match(server) else None


def choose(kind: str, action: str, watch: dict[str, Any] | None = None) -> str:
    """The profile the server gives an item of ``kind`` and ``action``."""
    if kind == "calendar":
        return "read:calendar"
    if kind == "mail":
        return "read:mail"
    if kind == "news":
        return "search"
    if kind == "mcp":
        server = _probe_server(watch)
        return f"read:{server}" if server else "none"
    if action in _NO_WORKER:
        return "none"
    # project / recurring / other: Jarvis's own read tools (a recurring job keeps its own).
    return "none"


def parse(profile: str) -> tuple[str, list[str]]:
    """``(kind, names)``: ``("read", [servers])``, ``("order", [id])`` or ``(kind, [])``."""
    text = str(profile or "").strip()
    if text in ("none", "search", "browser"):
        return text, []
    if text.startswith("read:"):
        names = [n.strip() for n in text[5:].split(",") if n.strip()]
        if not names or not all(_NAME.match(n) for n in names):
            raise ProfileError(f"bad read profile {profile!r}")
        return "read", names
    if text.startswith("order:"):
        ident = text[6:].strip()
        if not re.fullmatch(r"so-[0-9a-f]{12}", ident):
            raise ProfileError(f"bad order profile {profile!r}")
        return "order", [ident]
    raise ProfileError(f"unknown tool profile {profile!r}")


def narrow(current: str, wanted: str) -> str:
    """``wanted`` when it is ``current`` or narrower; :class:`ProfileError` otherwise.

    ``none`` is narrower than everything; ``read:a`` is narrower than
    ``read:a,b``.  Nothing else changes a profile: not ``search`` into
    ``read``, not anything into ``order:`` or ``browser``.
    """
    cur_kind, cur_names = parse(current)
    new_kind, new_names = parse(wanted)
    if new_kind == "none":
        return "none"
    if new_kind != cur_kind:
        raise ProfileError(
            f"the server chose {current!r} for this item; you can only narrow it "
            "(fewer servers, or none)")
    if new_kind == "read":
        if not set(new_names) <= set(cur_names):
            raise ProfileError(
                f"{wanted!r} names a server {current!r} does not; you can only narrow it")
        return "read:" + ",".join(dict.fromkeys(new_names))
    if new_names != cur_names:
        raise ProfileError(f"{wanted!r} is not {current!r}")
    return current


def read_tools_of(core: Any, server: str) -> list[str]:
    """The registered tools of MCP ``server`` that ``mcp.permissions`` tags ``read``."""
    from snowpea_core.tools import mcp_client

    prefix = mcp_client.tool_name(server, "")
    found: list[str] = []
    for name in list(core.tools.names()):
        if not name.startswith(prefix) or len(name) <= len(prefix):
            continue
        tool = core.tools.get(name)
        if tool is None or getattr(tool, "source", None) != f"mcp:{server}":
            continue
        raw = name[len(prefix):]
        if mcp_client.permission_for(core, server, raw) == "read":
            found.append(name)
    return sorted(found)


def _preset_servers(core: Any, kind: str) -> list[str]:
    from snowpea_core.jarvis import presets

    try:
        applied = presets.applied_servers(core)
    except Exception:  # noqa: BLE001 - no preset store: no servers
        return []
    return [name for name, entry in applied.items()
            if kind in str((entry.get("spec") or {}).get("kind") or "").split("+")]


def resolve(core: Any, profile: str) -> list[str]:
    """The tool names a worker with ``profile`` holds (read-tagged only for ``read``)."""
    kind, names = parse(profile)
    if kind == "none" or kind == "browser":
        return []
    if kind == "search":
        return [name for name in SEARCH_TOOLS if core.tools.get(name) is not None]
    if kind == "order":
        from snowpea_core.jarvis import orders

        return orders.profile_tools(core, names[0])
    tools: list[str] = []
    for name in names:
        servers = _preset_servers(core, name) if name in PRESET_KINDS else [name]
        for server in servers:
            tools.extend(read_tools_of(core, server))
    return sorted(dict.fromkeys(tools))


__all__ = [
    "PRESET_KINDS",
    "SEARCH_TOOLS",
    "ProfileError",
    "choose",
    "narrow",
    "parse",
    "read_tools_of",
    "resolve",
]
