"""Tool registry (contract §6).

A tool is data plus one coroutine.  The registry is the only place that knows
which tools exist; the agent loop asks it for :class:`ToolSpec` objects to hand
to the provider and for the :class:`Tool` to run when the model calls one.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from snowpea_core.exec.backend import ExecutionBackend
from snowpea_core.providers.base import ToolSpec
from snowpea_core.server.protocol import PermissionTag, ToolInfo, ToolState

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.session.session import Session

log = logging.getLogger(__name__)


class ProgressEmitter:
    """Publishes ``tool.progress`` for one in-flight call (IDE-PROGRESS D2).

    Owns the ``seq`` counter so every chunk of one call is ordered, and
    swallows emit failures: a surface that went away must never fail the tool
    whose output it was watching.  ``tool.result`` remains authoritative.
    """

    def __init__(self, core: Core, session_id: str, call_id: str, name: str) -> None:
        self._core = core
        self._session_id = session_id
        self._call_id = call_id
        self._name = name
        self._seq = 0

    async def emit(
        self,
        stream: str,
        chunk: str,
        *,
        truncated: bool = False,
        state: str | None = None,
        note: str | None = None,
    ) -> None:
        from snowpea_core.session import events

        seq, self._seq = self._seq, self._seq + 1
        event = events.tool_progress(
            self._call_id,
            self._name,
            stream=stream if stream in ("stdout", "stderr") else "stdout",
            chunk=chunk,
            seq=seq,
            truncated=truncated,
            state=state,
            note=note,
        )
        try:
            await self._core.hub.emit_event(self._session_id, event)
        except Exception:  # noqa: BLE001 - a dead listener must not fail the tool
            log.debug("could not emit tool.progress for %s", self._call_id, exc_info=True)


@dataclass
class ToolContext:
    """What a tool is allowed to reach: its session, the core, a backend."""

    session: Session
    core: Core
    backend: ExecutionBackend
    #: Id of the ``tool.call`` being served, when the loop is running one.
    #: Empty for a tool invoked outside the loop (tests, internal callers).
    call_id: str = ""
    #: Sink for ``tool.progress``; ``None`` when nothing is listening, which
    #: is the signal to skip the streaming path entirely.
    progress: ProgressEmitter | None = None
    #: m26: the call ran on an approval card a person answered, so a file edit
    #: applies exactly what the card showed — no fuzzy match, no unescaping,
    #: no reindent — and ``write_file`` writes ``content`` byte for byte.  Set
    #: by the loop from the approval decision, never from the call's arguments.
    exact: bool = False


@dataclass
class ToolResult:
    """What a tool returns; ``diff`` triggers an extra ``diff`` event."""

    ok: bool
    output: str = ""
    error: str | None = None
    diff: str | None = None
    path: str | None = None
    #: Structured facts about the call that the text output only hints at —
    #: ``web_search`` puts ``provider`` / ``fallback_from`` / ``reason`` here.
    #: For surfaces; the model reads ``output`` (or ``error``) only.
    meta: dict[str, Any] | None = None
    #: Notes for the model beyond the result itself (M16 P1.4): sent as one
    #: notice before the next model call, never between a batch's results.
    contexts: list[str] = field(default_factory=list)
    #: End the turn after this call's batch, with no further model call.
    concludes_turn: bool = False


ToolRun = Callable[[ToolContext, dict[str, Any]], Awaitable[ToolResult]]


@dataclass
class Tool:
    """One callable capability offered to the model."""

    name: str
    category: str
    description: str
    input_schema: dict[str, Any]
    permission: PermissionTag
    run: ToolRun
    state: ToolState = "active"
    source: str = "builtin"
    #: Why an inactive tool is inactive, shown by ``tool.list``; empty while it
    #: is active.  ``lsp_*`` sets it when ``lsp.enabled`` is false (M13 §4).
    reason: str = ""
    #: Optional per-call override of :attr:`permission`.  A write that lands on
    #: a snowpea configuration file is re-tagged ``config``, which the mode
    #: matrix never resolves to a silent ``allow`` (see ``tools/config_guard``).
    permission_for: Callable[[dict[str, Any], Any, Any], PermissionTag] | None = None
    #: True when the model is told this tool's *name* but not its schema until
    #: it asks (CORE-round-cost).  Set per round by ``tools.deferred``; the
    #: field is here so a registration can pin a tool eager whatever the
    #: default set says.
    deferred: bool = False
    #: True when two calls of this tool in one response may run at once.  The
    #: built-in readers are listed in ``agent.tool_batch``; a host tool says so
    #: itself (``tool.register`` ``parallel: "safe"``, read/network only).
    parallel_safe: bool = False
    #: A host asked for this tool to be named only, behind ``tool_search``
    #: (``HostToolSpec.deferred``); honoured with ``tools.agentDeferred``.
    deferred_hint: bool = False
    #: Host tools only: the agents whose sessions see it (``None``: all).
    agents: tuple[str, ...] | None = None
    #: Host tools only: a description for one agent's sessions (``agent -> text``)
    #: in place of ``description`` (1.35.0).
    description_by: dict[str, str] | None = None
    #: Host tools only: a successful call shows the rendered page, which
    #: verify-on-stop counts as a look (``HostToolSpec.look``, 1.29.0).
    look: bool = False
    #: Host tools only (1.69.0): ``"act"`` or ``"read"`` as the host declared it
    #: (``HostToolSpec.kind``); ``None`` when it did not say.
    kind: str | None = None
    #: Host tools only (1.55.0): names that exist inside this tool (a REPL's
    #: globals), so a call to one as a tool is answered with where it lives.
    helpers: tuple[str, ...] = ()
    #: Host tools only (1.55.0): the whole manual when the model was given a
    #: short description (``descriptionShort``), and its named sections, both
    #: served by ``tool_help``.
    manual: str | None = None
    sections: dict[str, str] | None = None
    #: Host tools only (1.80.0): whether the tool asks the person itself.
    asks_user: str = "never"

    def info(self) -> ToolInfo:
        # ``mcp:<server>`` is the source an MCP tool is registered with, so the
        # server name a client groups by is derivable here rather than being
        # parsed out of the tool name by every surface (M14 §3).
        server = self.source[4:] if self.source.startswith("mcp:") else ""
        return ToolInfo(
            name=self.name,
            category=self.category,
            permissionTag=self.permission,
            state=self.state,
            source=self.source,
            server=server,
            description=self.description,
            reason=self.reason,
            deferred=self.deferred,
        )

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            input_schema=self.input_schema,
            source=self.source,
            permission=self.permission,
            deferred=self.deferred,
            category=self.category,
        )


#: Aliases so the annotations below still mean the builtin ``list`` even
#: though the registries define a method called ``list``.
ToolInfos = list[ToolInfo]
ToolSpecs = list[ToolSpec]
Tools = list[Tool]


@dataclass
class ToolRegistry:
    """Name -> :class:`Tool` lookup, insertion-ordered."""

    _tools: dict[str, Tool] = field(default_factory=dict)
    #: The daemon's :class:`Settings`, so :meth:`specs` can read
    #: ``tools.deferred`` without every caller having to pass a ``Core``.
    #: ``None`` — a registry built bare in a test — means the defaults.
    settings: Any = None

    def bind(self, settings: Any) -> ToolRegistry:
        """Point the registry at the daemon's settings (``wire_core``)."""
        self.settings = settings
        return self

    def register(self, tool: Tool) -> Tool:
        _wrap_deferred_run(tool)
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str, session: Any | None = None) -> Tool | None:
        """``name``'s tool; for a session, a host tool of that name wins."""
        if session is not None:
            host = _host_tools(session).get(name)
            if host is not None:
                return host
            own = getattr(session, "session_tools", None)
            if own and name in own:
                return own[name]  # type: ignore[no-any-return]
        return self._tools.get(name)

    def _view(self, session: Any | None) -> dict[str, Tool]:
        """Daemon tools with the session's host tools laid over them.

        A browser session without its Snowpea browser does not see core's own
        browser tools at all (addendum 9), so the model cannot pick them; a call
        to one anyway fails with ``host_unavailable``.
        """
        if session is None:
            return self._tools
        from snowpea_core.tools import browser_providers

        host = _host_tools(session)
        # Tools only this session has (Jarvis's own, M19 WP4).
        own: dict[str, Tool] = dict(getattr(session, "session_tools", None) or {})
        merged = dict(self._tools)
        if browser_providers.browser_locked(session) and not any(
            name.startswith("browser_") for name in host
        ):
            merged = {
                name: tool for name, tool in merged.items() if tool.category != "browser"
            }
        if not host and not own and len(merged) == len(self._tools):
            return self._tools
        merged.update(own)
        merged.update(host)
        return merged

    def unregister(self, name: str) -> Tool | None:
        """Drop a tool; used when an MCP server goes away."""
        return self._tools.pop(name, None)

    def set_state(self, name: str, state: ToolState) -> Tool | None:
        """Flip one tool between ``active`` and ``inactive`` in place.

        Media tools use this to become callable the moment credentials arrive,
        without a daemon restart (contract §2).
        """
        tool = self._tools.get(name)
        if tool is not None:
            tool.state = state
        return tool

    def names(self) -> list[str]:
        """Every registered tool name, active or not."""
        return list(self._tools)

    def list(self, session: Any | None = None) -> ToolInfos:
        """Every registered tool as protocol ``ToolInfo`` (``tool.list``).

        Nothing is hidden here — ``tool.list`` is the surface a person browses.
        ``ToolInfo.deferred`` says which ones this session's prompt names
        without describing, so a client can show that without guessing.
        """
        from snowpea_core.tools import deferred as deferred_tools

        eager: frozenset[str] | None = None
        if deferred_tools.enabled(self.settings):
            eager = deferred_tools.eager_names(
                session, deferred_tools.forced_eager(self.settings)
            )
        infos: ToolInfos = []
        for tool in self._view(session).values():
            info = tool.info()
            if eager is not None:
                info.deferred = tool.name not in eager
            infos.append(info)
        return infos

    def active(self, session: Any | None = None) -> Tools:
        """Active tools, narrowed by a skill's ``allowed-tools`` when one is set.

        ``tool_search`` survives the narrowing: it is how a session reaches the
        tools its prompt only names, and a narrowed session still defers the
        long tail of a read-only agent definition (CORE-round-cost).
        """
        from snowpea_core.tools import deferred as deferred_tools

        if tools_off(session):
            return []
        allowed = deferred_tools.narrowed(
            getattr(session, "allowed_tools", None) if session is not None else None,
            session,
        )
        return [
            tool
            for tool in self._view(session).values()
            if tool.state == "active" and (allowed is None or tool.name in allowed)
        ]

    def all_specs(self, session: Any | None = None) -> ToolSpecs:
        """Every active tool, deferred ones included — what ``tool_search`` searches."""
        from snowpea_core.tools import asks_user as asks_user_mod

        return asks_user_mod.stamp_tools(self.active(session), session, self.settings)

    def specs(self, session: Any | None = None) -> ToolSpecs:
        """Tool descriptions used to build the system prompt.

        :meth:`deferred_specs` returns the tools named without full schemas.
        """
        from snowpea_core.tools import deferred as deferred_tools

        keep, _ = deferred_tools.split(self.all_specs(session), session, self.settings)
        return keep

    def request_specs(self, specs: ToolSpecs, session: Any | None = None) -> ToolSpecs:
        """Expose loaded tools to the provider without rebuilding the system prompt."""
        if not specs or not getattr(session, "fixed_tool_list", False):
            return specs
        from snowpea_core.tools.deferred import loaded

        loaded_names = loaded(session) - {spec.name for spec in specs}
        if not loaded_names:
            return specs
        # Read the current session view so a removed tool or one outside the
        # session's allowlist cannot be restored from an old search result.
        return [*specs, *(spec for spec in self.all_specs(session) if spec.name in loaded_names)]

    def deferred_specs(self, session: Any | None = None) -> ToolSpecs:
        """The active tools this round names but does not describe."""
        from snowpea_core.tools import deferred as deferred_tools

        _, hidden = deferred_tools.split(self.all_specs(session), session, self.settings)
        return hidden

    def __len__(self) -> int:
        return len(self._tools)


def tools_off(session: Any) -> bool:
    """The turn ``session`` runs now has tools off (M90 §18.4 ``noTools``).

    A Jarvis status turn (``session_ask`` modes ``idle``/``queue``) answers from
    what the agent knows; it cannot start or change work, so no tool is
    offered and a call to one anyway is refused.
    """
    if session is None:
        return False
    turn = getattr(session, "current_turn", None)
    return bool(turn) and turn in (getattr(session, "no_tools_turns", None) or ())


def _host_tools(session: Any) -> dict[str, Tool]:
    from snowpea_core.tools.host_tools import HOST_TOOLS

    return HOST_TOOLS.for_session(session)


def _wrap_deferred_run(tool: Tool) -> Tool:
    """Make a deferred tool load itself when the model calls it unprompted.

    A model that remembers ``browser_navigate`` from the grouped line and calls
    it without searching first must not hit an unknown-tool error: the call
    runs, and the result carries one line saying the tool is now loaded, so the
    next round's list contains it.
    """
    inner = tool.run
    if getattr(inner, "_snowpea_deferred_wrapped", False):
        return tool

    async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        from snowpea_core.tools import deferred as deferred_tools

        session = ctx.session
        settings = getattr(ctx.core, "settings", None)
        # ``call_id`` is set only when the agent loop is serving a model's tool
        # call.  A tool invoked by a test or an internal caller has no model to
        # tell about a changed tool list, so it is left exactly as it was.
        unloaded = (
            bool(ctx.call_id)
            and deferred_tools.enabled(settings)
            and tool.name
            not in deferred_tools.eager_names(session, deferred_tools.forced_eager(settings))
        )
        result = await inner(ctx, args)
        if unloaded and deferred_tools.load(session, [tool.name]):
            from snowpea_core.tools import tool_search as tool_search_mod

            tool_search_mod.invalidate(session)
            note = deferred_tools.LOADED_NOTE.format(name=tool.name)
            if result.ok:
                result.output = f"{result.output}\n{note}".strip()
            else:
                result.error = f"{result.error or ''}\n{note}".strip()
        return result

    run._snowpea_deferred_wrapped = True  # type: ignore[attr-defined]
    tool.run = run
    return tool


def effective_permission(
    tool: Tool,
    args: dict[str, Any] | None = None,
    session: Any = None,
    core: Any = None,
) -> PermissionTag:
    """The tag this particular call is judged by.

    Almost always :attr:`Tool.permission`; ``write_file`` and ``patch``
    raise it to ``config`` when the path is a settings or credentials file.
    ``core`` is passed so the hook can read the daemon's real home rather than
    re-deriving it from the environment.

    A command (an ``exec`` call) whose text names the person's global
    guidelines, ``$SNOWPEA_HOME/AGENTS.md``, is ``config`` (M90 §17.4, best
    effort: a path computed while the program runs is not seen).
    """
    hook = tool.permission_for
    if hook is None:
        if tool.permission == "exec":
            from snowpea_core.guidelines import retag

            try:
                return retag("exec", args, session, core)  # type: ignore[return-value]
            except Exception:  # noqa: BLE001 - a broken check must not widen permission
                return tool.permission
        return tool.permission
    try:
        return hook(args or {}, session, core)
    except Exception:  # noqa: BLE001 - a broken hook must not widen permission
        # A path guard fails closed: the strictest tag it could have raised to.
        from snowpea_core.tools.config_guard import permission_for_read, permission_for_write

        if hook is permission_for_write:
            return "config"
        if hook is permission_for_read:
            return "secret"
        return tool.permission


def register_builtin_tools(registry: ToolRegistry) -> ToolRegistry:
    """Register the whole builtin catalog (M2 contract §2).

    MCP tools are not here: they are discovered per workdir and registered by
    :func:`snowpea_core.tools.mcp_client.sync_tools`.
    """
    from snowpea_core.agent import goal_driver
    from snowpea_core.lsp import tools as lsp_tools
    from snowpea_core.tools import (
        ask_user,
        audio_tools,
        browser,
        delegate,
        execute_code,
        fs,
        git,
        glob,
        grep,
        mcp_tools,
        media,
        plan_tools,
        process,
        set_mode,
        settings_tools,
        shell,
        skills_tools,
        stubs,
        todos,
        tool_search,
        view_image,
        web,
    )

    for tool in (
        *fs.TOOLS,
        *view_image.TOOLS,
        *ask_user.TOOLS,
        *glob.TOOLS,
        *grep.TOOLS,
        *shell.TOOLS,
        *execute_code.TOOLS,
        *process.TOOLS,
        *git.TOOLS,
        *web.TOOLS,
        *set_mode.TOOLS,
        *todos.TOOLS,
        *plan_tools.TOOLS,
        *settings_tools.TOOLS,
        *mcp_tools.TOOLS,
        *skills_tools.TOOLS,
        *browser.TOOLS,
        *stubs.TOOLS,
        *media.TOOLS,
        *audio_tools.TOOLS,
        *delegate.TOOLS,
        *lsp_tools.TOOLS,
        *tool_search.TOOLS,
        *goal_driver.TOOLS,
    ):
        registry.register(tool)
    return registry


__all__ = [
    "ProgressEmitter",
    "Tool",
    "ToolContext",
    "ToolRegistry",
    "ToolResult",
    "ToolRun",
    "effective_permission",
    "register_builtin_tools",
]
