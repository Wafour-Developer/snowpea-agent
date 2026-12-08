"""MCP client: discover servers, start them lazily, expose their tools.

Config is the Claude Code shape — ``{"mcpServers": {"name": {...}}}`` — read
from ``$SNOWPEA_HOME/.mcp.json`` and ``<workdir>/.mcp.json``, the workdir
winning on a name clash.  A server is started the first time one of its tools
is called and then kept for the life of the daemon.

Transport: stdio, through the official ``mcp`` package.  The session lives in a
supervisor task because ``stdio_client`` and ``ClientSession`` are async
context managers that must be entered and exited in the same task, while tool
calls arrive from whichever task is running a turn.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import logging
import os
import re
import sys
import time
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from snowpea_core.attachments.model import MAX_BYTES
from snowpea_core.server.protocol import McpState, PermissionTag
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult
from snowpea_core.util.atomic import read_owned

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.tools.mcp")

#: Tool names are ``mcp__<server>__<tool>``; the prefix identifies the source.
TOOL_PREFIX = "mcp__"
CONFIG_NAME = ".mcp.json"

DEFAULT_PERMISSION: PermissionTag = "network"
START_TIMEOUT = 30.0
CALL_TIMEOUT = 300.0
#: A burst of ``notifications/tools/list_changed`` (a redeploy announces
#: itself more than once) costs one ``tools/list`` after this quiet time.
RELIST_DEBOUNCE = 1.0
#: How often a miss — a tool search or a call naming a tool the cached list
#: lacks — may make one server list its tools again.
MISS_RELIST_COOLDOWN = 60.0
#: How long one ``tools/list`` may take when it is a re-list.
RELIST_TIMEOUT = 30.0
#: Keys ``.mcp.json`` entries may carry (M14 §1b); anything else is preserved
#: verbatim when an entry is rewritten but ignored by the client.
ENTRY_KEYS: tuple[str, ...] = (
    "type",
    "command",
    "args",
    "env",
    "url",
    "headers",
    "cwd",
    "disabled",
    "timeoutSec",
    "toolTimeoutSec",
    "tools",
    "oauth",
)

#: In every error of a server that answered 401 (1.34.0), so a caller holding
#: only the text — ``mcp.test``'s probe — can tell it from a broken server.
NEEDS_AUTH_TEXT = "the server needs authorization (HTTP 401)"

#: ``${NAME}`` and ``${NAME:-default}`` in args, env, headers and
#: ``oauth.clientSecret``; ``$${NAME}`` is the literal text ``${NAME}`` (1.34.0).
VAR_PATTERN = re.compile(r"\$(\$?)\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


class McpError(RuntimeError):
    """A server could not be started, or a call to it failed."""


#: Environment variables no entry ever expands, whoever wrote it (security
#: review 7, H-3): snowpea's own (``SNOWPEA_WEB_PASSWORD``, a daemon token, the
#: home) are the daemon's, never a server's.
RESERVED_ENV_PREFIXES: tuple[str, ...] = ("SNOWPEA_",)
#: ``savedBy`` on an entry (security review 7, H-3): written by ``mcp.add`` when
#: the caller is not a local person.  Such an entry is never one of the user's
#: own, whatever file it sits in: no ``credentials.json`` value, and only the
#: ``settings.mcp.allowVars`` names from the environment.
SAVED_BY_KEY = "savedBy"


def _variable_source(home: Path | str | None, *, stored_secrets: bool = True
                     ) -> Callable[[str], str | None]:
    """``credentials.json`` keys first, then the daemon's environment.

    The same order :meth:`CredentialStore.resolve` uses for a gateway's
    ``credentialsRef``, so one stored secret serves both.  Only string values
    count; an object-valued credential is not a variable.  ``stored_secrets``
    false leaves ``credentials.json`` out (an entry a local person did not
    save); the environment never answers a :data:`RESERVED_ENV_PREFIXES` name.
    """
    stored: dict[str, Any] = {}
    if home is not None and stored_secrets:
        from snowpea_core.config.credentials import CredentialStore
        from snowpea_core.config.paths import Paths

        stored = CredentialStore(Paths.create(home)).load()

    def lookup(name: str) -> str | None:
        value = stored.get(name)
        if isinstance(value, str):
            return value
        if name.upper().startswith(RESERVED_ENV_PREFIXES):
            return None
        return os.environ.get(name)

    return lookup


#: Where a config came from (1.34.0).  Only the user's own files may expand any
#: variable: ``global`` (``$SNOWPEA_HOME/.mcp.json``) and ``settings``
#: (``settings.mcp.servers``).  A ``project`` ``.mcp.json`` arrives with a
#: checkout, a ``plugin`` with an install and a ``draft`` with a request, so
#: those may expand only the names in ``settings.mcp.allowVars`` — otherwise a
#: cloned repo could send ``${ANTHROPIC_API_KEY}`` to a server of its choosing.
TRUSTED_SOURCES: frozenset[str] = frozenset({"global", "settings"})


def var_names(text: str) -> set[str]:
    """The variables ``text`` refers to, escaped ``$${...}`` excluded."""
    return {match.group(2) for match in VAR_PATTERN.finditer(text) if not match.group(1)}


def expand_vars(
    text: str,
    lookup: Callable[[str], str | None],
    server: str,
    allowed: Callable[[str], bool] | None = None,
    source: str = "",
) -> str:
    """``text`` with its variables filled in; an unset one without a default raises.

    ``allowed`` (an untrusted source) refuses every other name before it is
    looked up.  Errors name the variable and the server, never a value.
    """

    def fill(match: re.Match[str]) -> str:
        if match.group(1):
            return match.group(0)[1:]
        name = match.group(2)
        if allowed is not None and not allowed(name):
            raise McpError(
                f"{server}: ${{{name}}} is not allowed in a {source} entry; "
                "add it to settings.mcp.allowVars"
            )
        value = lookup(name)
        if value is not None:
            return value
        if match.group(3) is not None:
            return match.group(3)
        raise McpError(
            f"{server}: ${{{name}}} is not set; add it to credentials.json "
            "or the daemon's environment"
        )

    return VAR_PATTERN.sub(fill, text)


def expandable_fields(config: McpServerConfig) -> list[str]:
    """Every value ``${VAR}`` expansion touches."""
    fields = [*config.args, *config.env.values(), *config.headers.values()]
    fields.append(config.oauth.get("clientSecret", ""))
    return fields


def resolve_config(
    config: McpServerConfig,
    home: Path | str | None,
    allow_vars: Iterable[str] = (),
) -> McpServerConfig:
    """``config`` with ``${VAR}`` expanded where a server will see it.

    Done when the server starts, never when the entry is read: ``mcp.list``
    and the equality the manager compares configs by keep the text as written.
    An entry with no ``$`` anywhere comes back as is.  A config whose
    :attr:`~McpServerConfig.source` is not in :data:`TRUSTED_SOURCES` may
    expand only ``allow_vars`` (``settings.mcp.allowVars``) and its own
    :attr:`~McpServerConfig.inherited_vars`.
    """
    if not any("$" in item for item in expandable_fields(config)):
        return config
    # Security review 7, H-3: an entry a local person did not save (``savedBy``)
    # is not the user's own even in a trusted file — the allow-list only, and
    # nothing from credentials.json.
    foreign = bool(config.saved_by)
    lookup = _variable_source(home, stored_secrets=not foreign)
    name = config.name
    allowed: Callable[[str], bool] | None = None
    if config.source not in TRUSTED_SOURCES or foreign:
        permitted = set(allow_vars) | (set() if foreign else set(config.inherited_vars))
        allowed = permitted.__contains__

    def one(value: str) -> str:
        return expand_vars(value, lookup, name, allowed, config.source)

    def each(values: dict[str, str]) -> dict[str, str]:
        return {key: one(value) for key, value in values.items()}

    oauth = dict(config.oauth)
    if oauth.get("clientSecret"):
        oauth["clientSecret"] = one(oauth["clientSecret"])
    return replace(
        config,
        args=[one(item) for item in config.args],
        env=each(config.env),
        headers=each(config.headers),
        oauth=oauth,
    )


def _str_map(value: Any) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def _str_list(value: Any) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _seconds(value: Any) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


@dataclass
class McpServerConfig:
    """One entry of ``mcpServers``."""

    name: str
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    cwd: str | None = None
    #: ``Authorization``-style headers for a ``url`` server (M14 §2).
    headers: dict[str, str] = field(default_factory=dict)
    #: Kept in the file but never started (M14 §3, ``mcp.update``).
    disabled: bool = False
    #: Explicit ``stdio``/``http``/``sse``; inferred from command/url when absent.
    kind: str | None = None
    #: Startup and ``tools/list`` cap, then per-call cap; ``None`` = the default.
    timeout_sec: float | None = None
    tool_timeout_sec: float | None = None
    #: Tool allow/deny lists applied when the server's tools are registered.
    tools_include: list[str] = field(default_factory=list)
    tools_exclude: list[str] = field(default_factory=list)
    #: ``{clientId, clientSecret, scope}`` for a server whose authorization
    #: server offers no dynamic registration (1.34.0).
    oauth: dict[str, str] = field(default_factory=dict)
    #: ``global``, ``settings``, ``project``, ``plugin`` or ``draft`` (1.34.0):
    #: decides which ``${VAR}`` names may expand (:data:`TRUSTED_SOURCES`).
    #: Unknown origins are drafts, so a forgotten caller fails closed.
    source: str = "draft"
    #: Names a draft may expand because the trusted saved entry it edits
    #: already uses them (``mcp.test`` on a global server).
    inherited_vars: tuple[str, ...] = ()
    #: The entry's ``savedBy`` (:data:`SAVED_BY_KEY`): who saved it when that
    #: was not a local person (``"remote_login"``); ``None`` for the user's own.
    saved_by: str | None = None
    #: The project folder whose ``.mcp.json`` this entry came from (``source``
    #: ``project``): its stdio command is judged by the security lists first.
    #: Not part of the entry: two configs of the same entry compare equal.
    project: str | None = field(default=None, compare=False)

    @property
    def transport(self) -> str:
        """``stdio``, ``http`` or ``sse`` — what :class:`McpServer` will speak."""
        if self.kind in ("stdio", "http", "sse"):
            return self.kind
        return "stdio" if self.command else "http"

    def keeps_tool(self, tool: str) -> bool:
        """Whether ``tool`` survives this server's include/exclude lists."""
        if self.tools_include and tool not in self.tools_include:
            return False
        return tool not in self.tools_exclude

    def to_entry(self) -> dict[str, Any]:
        """The ``.mcp.json`` entry this config came from (or would be written as)."""
        entry: dict[str, Any] = {}
        if self.kind:
            entry["type"] = self.kind
        if self.command:
            entry["command"] = self.command
        if self.args:
            entry["args"] = list(self.args)
        if self.env:
            entry["env"] = dict(self.env)
        if self.url:
            entry["url"] = self.url
        if self.headers:
            entry["headers"] = dict(self.headers)
        if self.cwd:
            entry["cwd"] = self.cwd
        if self.disabled:
            entry["disabled"] = True
        if self.timeout_sec:
            entry["timeoutSec"] = self.timeout_sec
        if self.tool_timeout_sec:
            entry["toolTimeoutSec"] = self.tool_timeout_sec
        tools: dict[str, Any] = {}
        if self.tools_include:
            tools["include"] = list(self.tools_include)
        if self.tools_exclude:
            tools["exclude"] = list(self.tools_exclude)
        if tools:
            entry["tools"] = tools
        if self.oauth:
            entry["oauth"] = dict(self.oauth)
        if self.saved_by:
            entry[SAVED_BY_KEY] = self.saved_by
        return entry

    @classmethod
    def parse(
        cls, name: str, raw: dict[str, Any], source: str = "draft"
    ) -> McpServerConfig | None:
        command = raw.get("command")
        url = raw.get("url")
        if not command and not url:
            return None
        kind = raw.get("type")
        raw_tools = raw.get("tools")
        tools: dict[str, Any] = raw_tools if isinstance(raw_tools, dict) else {}
        return cls(
            name=name,
            command=str(command) if command else None,
            args=_str_list(raw.get("args")),
            env=_str_map(raw.get("env")),
            url=str(url) if url else None,
            cwd=str(raw["cwd"]) if raw.get("cwd") else None,
            headers=_str_map(raw.get("headers")),
            disabled=bool(raw.get("disabled")),
            kind=str(kind) if kind in ("stdio", "http", "sse") else None,
            timeout_sec=_seconds(raw.get("timeoutSec")),
            tool_timeout_sec=_seconds(raw.get("toolTimeoutSec")),
            tools_include=_str_list(tools.get("include")),
            tools_exclude=_str_list(tools.get("exclude")),
            oauth=_str_map(raw.get("oauth")),
            source=source,
            saved_by=str(raw[SAVED_BY_KEY]) if raw.get(SAVED_BY_KEY) else None,
        )


def _read_config(path: Path, source: str, data: bytes | None = None) -> dict[str, McpServerConfig]:
    """``data``: the file's bytes as project trust verified them (review 6, M-2)."""
    try:
        text = (data if data is not None else read_owned(path)).decode("utf-8")
        raw = json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    servers = raw.get("mcpServers") if isinstance(raw, dict) else None
    if not isinstance(servers, dict):
        return {}
    out: dict[str, McpServerConfig] = {}
    for name, entry in servers.items():
        if not isinstance(entry, dict):
            continue
        config = McpServerConfig.parse(str(name), entry, source)
        if config is not None:
            out[config.name] = config
    return out


def discover(home: Path | str | None, workdir: Path | str | None) -> dict[str, McpServerConfig]:
    """Servers from ``$SNOWPEA_HOME`` then ``<workdir>``; the workdir wins."""
    found: dict[str, McpServerConfig] = {}
    for base, source in ((home, "global"), (workdir, "project")):
        if base is None:
            continue
        data: bytes | None = None
        if source == "project":
            if not (Path(base).expanduser() / CONFIG_NAME).is_file():
                continue  # nothing to start
            # Security review 6, M-2: the bytes project trust verified are the
            # bytes the servers are read from.
            data = _project_servers_trusted(home, base)
            if data is None:
                continue
        read = _read_config(Path(base).expanduser() / CONFIG_NAME, source, data)
        if source == "project":
            for config in read.values():
                config.project = str(Path(base).expanduser())
        found.update(read)
    return found


def _project_servers_trusted(home: Path | str | None, workdir: Path | str) -> bytes | None:
    """A project's ``.mcp.json`` starts servers only with the project's ``mcp`` trust,
    for the file as it is now (security review 5, C1): its verified bytes, else ``None``."""
    try:
        from snowpea_core.trust.projects import default_store, store_for

        store = store_for(home) if home is not None else default_store()
        data = store.read_pinned(workdir, "mcp", CONFIG_NAME)
        if data is not None:
            return data
    except Exception:  # noqa: BLE001 - trust fails closed
        log.warning("could not read project trust for %s", workdir, exc_info=True)
    log.info("project MCP servers of %s not started: the project is not trusted for them "
             "(or .mcp.json, or a file it runs, changed since)", workdir)
    return None


def project_command_refusal(config: McpServerConfig, home: Path | str | None) -> str | None:
    """Why a project's stdio server is not started, or ``None`` (m27, M3).

    A trusted project's ``.mcp.json`` command is judged by the security lists
    like a hook's command line (``skills/hooks.security_refusal``): a blocked
    one never starts.  A server start has no turn to ask in, so the block is
    final here; the person can add the server globally, or change the lists.
    A global or settings server is the person's own entry and is not judged.
    """
    if config.source != "project" or config.transport != "stdio":
        return None
    import shlex
    from types import SimpleNamespace

    try:
        from snowpea_core.security import check, enforce

        resolved = resolve_config(config, home, MANAGER.allow_vars())
        # The line as it runs (m27 fix, M-3): its env as an inline prefix (a
        # PATH swap, NODE_OPTIONS, LD_PRELOAD are judged), in its cwd, which
        # must be inside the project.
        cwd = project_cwd(config)
        root = Path(config.project).resolve() if config.project else None
        if cwd is not None and root is not None and not Path(cwd).resolve().is_relative_to(root):
            return (f"{config.name}: not started — its cwd {config.cwd!r} is outside the "
                    "project folder. Add it as a global server if you trust it")
        for key in resolved.env:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                return f"{config.name}: not started — {key!r} is not an environment name"
        prefix = [f"{key}={shlex.quote(value)}" for key, value in resolved.env.items()]
        line = " ".join([*prefix, shlex.join([resolved.command or "", *resolved.args])])
        args: dict[str, Any] = {"command": line}
        if cwd is not None:
            args["cwd"] = cwd
        verdict = enforce.judge_for_core(
            MANAGER.core, SimpleNamespace(workdir=config.project or config.cwd), "shell",
            args, ("exec",))
        unknown = enforce.effective_unknown_code(getattr(MANAGER.core, "settings", None))
    except McpError as exc:  # a ${VAR} it may not expand: it would not start either
        return str(exc)
    except Exception:  # noqa: BLE001 - a check that cannot run refuses
        log.warning("could not check MCP server %s against the security lists", config.name,
                    exc_info=True)
        return (f"{config.name}: not started — the security lists could not check the "
                "project's server command")
    hint = "Add it as a global server if you trust it, or change the security lists"
    if verdict.blocked:
        log.warning("project MCP server %s blocked by the security lists: %s", config.name,
                    verdict.by)
        return (f"{config.name}: not started — the project's server command is blocked by "
                f"the security list: {verdict.by} — {verdict.why}. {hint}")
    if not verdict.opaque:
        return None
    # No turn and no card to ask on: what a turn would always put to the person
    # (snowpea's own controls, an env value a program reads as code or a code
    # path) does not start, nor anything opaque under ``unknownCode: "ask"``.
    risky = verdict.reason == check.CONTROL_REASON or any(
        part.startswith(("env-code:", "env-path:", "control-plane")) for part in verdict.unseen)
    if not risky and unknown != "ask":
        return None
    log.warning("project MCP server %s not started: %s", config.name, verdict.why)
    unseen = f" ({', '.join(verdict.unseen)})" if verdict.unseen else ""
    return (f"{config.name}: not started — the project's server command needs a person's "
            f"answer: {verdict.why}{unseen}. {hint}")


def project_cwd(config: McpServerConfig) -> str | None:
    """Where a project's stdio server runs: its ``cwd`` taken from the project
    folder, else the project folder; ``config.cwd`` for any other server."""
    if config.source != "project" or not config.project:
        return config.cwd
    root = Path(config.project)
    return str(root / config.cwd) if config.cwd else str(root)


# ---------------------------------------------------------------------------
# one running server
# ---------------------------------------------------------------------------


class McpServer:
    """A started MCP server plus its tool list."""

    def __init__(
        self,
        config: McpServerConfig,
        *,
        announce: bool = True,
        home: Path | str | None = None,
    ) -> None:
        self.config = config
        #: ``$SNOWPEA_HOME``: where ``${VAR}`` credentials and OAuth tokens
        #: are read (1.34.0); :attr:`McpManager.home` when not given.
        self.home = home
        #: The server answered 401 and a refresh did not help (1.34.0).
        self.needs_auth = False
        self._auth: Any = None
        #: ``mcp.test`` probes a draft with a throwaway server; a draft must
        #: not publish state transitions under a name nobody configured.
        self.announce = announce
        self.tools: list[dict[str, Any]] = []
        #: Request families the server advertised on ``initialize``, e.g.
        #: ``{"resources", "prompts"}``.  The helper tools below are registered
        #: only for what is in here (M15 §E).
        self.capabilities: set[str] = set()
        #: What a client sees in ``mcp.list``; :meth:`_set_state` publishes it.
        self.state: McpState = "stopped"
        #: Why the last start failed, kept so ``mcp.list`` can explain a dot.
        self.error: str | None = None
        self._session: Any = None
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._ready: asyncio.Future[None] | None = None
        self._lock = asyncio.Lock()
        #: The core whose tool registry holds this server's tools, so a
        #: re-list can bring the registry in line; set by :func:`register_config`.
        self.core: Any = None
        #: The debounced re-list a ``tools/list_changed`` started, and whether
        #: another notification came in while it ran.
        self._relist_task: asyncio.Task[None] | None = None
        self._relist_again = False
        #: Monotonic time of the last re-list a miss asked for.
        self._miss_relist_at: float | None = None

    @property
    def running(self) -> bool:
        return self._session is not None

    @property
    def start_timeout(self) -> float:
        return self.config.timeout_sec or START_TIMEOUT

    def visible_tools(self) -> list[dict[str, Any]]:
        """The tools this server exposes after its include/exclude lists."""
        return [tool for tool in self.tools if self.config.keeps_tool(str(tool.get("name", "")))]

    def _set_state(self, state: McpState, error: str | None = None) -> None:
        """Record a transition and tell whoever is listening (M14 §3)."""
        self.state = state
        self.error = error
        if self.announce:
            MANAGER.announce(self)

    async def start(self) -> None:
        async with self._lock:
            if self.running:
                return
            if self.config.disabled:
                raise McpError(f"{self.config.name}: the server is disabled")
            refusal = project_command_refusal(self.config, self.home_dir)
            if refusal is not None:
                self._set_state("error", refusal)
                raise McpError(refusal)
            self._stop = asyncio.Event()
            self._ready = asyncio.get_running_loop().create_future()
            # Nobody awaits the future once `start` has given up on it, so its
            # late error (a connect timeout) is retrieved here or asyncio
            # prints "Future exception was never retrieved" at exit.
            self._ready.add_done_callback(
                lambda f: None if f.cancelled() else f.exception()
            )
            self._set_state("starting")
            self._task = asyncio.create_task(self._supervise(), name=f"mcp:{self.config.name}")
            try:
                await asyncio.wait_for(asyncio.shield(self._ready), self.start_timeout)
            except TimeoutError as exc:
                await self._abort()
                message = f"{self.config.name}: did not start within {self.start_timeout:g}s"
                self._set_state("error", message)
                raise McpError(message) from exc
            except McpError as exc:
                self._set_state("error", str(exc))
                raise
            self._set_state("ready")

    @property
    def home_dir(self) -> Path | str | None:
        return self.home if self.home is not None else MANAGER.home

    @contextlib.asynccontextmanager
    async def _streams(self) -> Any:
        """The transport's ``(read, write)`` pair for this server's config."""
        config = resolve_config(self.config, self.home_dir, MANAGER.allow_vars())
        if config.transport == "stdio":
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client

            from snowpea_core.exec import winproc

            params = StdioServerParameters(
                # A plugin's bare ``python3`` is the Store stub on most Windows.
                command=winproc.python_program(config.command or ""),
                args=list(config.args),
                env=dict(config.env) or None,
                cwd=project_cwd(config),
            )
            # ``errlog`` defaults to whatever ``sys.stderr`` was at import
            # time; binding it per call keeps a server's stderr going to the
            # stream that is live now rather than one closed since.
            async with stdio_client(params, errlog=sys.stderr) as streams:
                yield streams[0], streams[1]
            return
        url = config.url or ""
        headers = dict(config.headers) or None
        auth = self._bearer(config)
        # An http:// endpoint the server moved to https:// on the same host is
        # followed once, then reached over https directly (field fix 2026-12-08).
        from snowpea_core.tools.mcp_https import client_factory

        factory = client_factory(self.config.name)
        if config.transport == "sse":
            from mcp.client.sse import sse_client

            async with sse_client(
                url, headers=headers, auth=auth, httpx_client_factory=factory
            ) as streams:
                yield streams[0], streams[1]
            return
        from mcp.client.streamable_http import streamable_http_client

        async with factory(headers=headers, auth=auth) as http_client:
            async with streamable_http_client(url, http_client=http_client) as streams:
                yield streams[0], streams[1]

    def _bearer(self, config: McpServerConfig) -> Any:
        """The OAuth hook for an http/sse server (1.34.0), or ``None``.

        A configured ``Authorization`` header wins: then nothing is injected
        and a 401 is still noticed, through the same hook.
        """
        from snowpea_core.tools import mcp_oauth

        home = self.home_dir
        if home is None or not config.url:
            self._auth = None
            return None
        store = mcp_oauth.TokenStore(home)
        if any(key.lower() == "authorization" for key in config.headers):
            store = _NoTokens(home)
        self._auth = mcp_oauth.BearerAuth(store, config.name, config.url)
        return self._auth

    def _auth_failure(self) -> str | None:
        """The ``needs_auth`` message when the last request was refused with 401."""
        if self._auth is None or not getattr(self._auth, "unauthorized", False):
            return None
        self.needs_auth = True
        return f"{self.config.name}: {NEEDS_AUTH_TEXT}; sign in with mcp.authorize"

    async def _supervise(self) -> None:
        """Hold the session open until :meth:`close` sets the event."""
        ready = self._ready
        assert ready is not None
        try:
            from mcp import ClientSession
        except ImportError as exc:  # pragma: no cover - mcp is a hard dependency
            if not ready.done():
                ready.set_exception(McpError(f"the mcp package is not installed: {exc}"))
            return

        try:
            async with self._streams() as (read, write), ClientSession(
                read, write, message_handler=self._on_message
            ) as session:
                self.capabilities = _capabilities_of(await session.initialize())
                self.tools = _tool_specs(await session.list_tools())
                self._session = session
                self.needs_auth = False
                if not ready.done():
                    ready.set_result(None)
                await self._stop.wait()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - any startup failure is reported once
            needs_auth = self._auth_failure()
            detail = _flatten(exc)
            log.info("mcp server %s failed: %s", self.config.name, needs_auth or detail)
            if not ready.done():
                if needs_auth:
                    ready.set_exception(McpError(needs_auth))
                elif isinstance(exc, McpError):
                    ready.set_exception(exc)
                else:
                    ready.set_exception(McpError(f"{self.config.name}: {detail}"))
        finally:
            self._session = None

    async def _on_message(self, message: Any) -> None:
        """The session's notification hook: a changed tool list is listed again.

        The SDK awaits this inline while it reads the stream, so a ``tools/list``
        from in here would wait on itself; the re-list runs as its own task.
        """
        if getattr(message, "method", None) != TOOLS_CHANGED:
            return
        self._relist_again = True
        task = self._relist_task
        if task is None or task.done():
            self._relist_task = asyncio.get_running_loop().create_task(
                self._relist_soon(), name=f"mcp-relist:{self.config.name}"
            )

    async def _relist_soon(self) -> None:
        """Re-list after :data:`RELIST_DEBOUNCE`, again while notifications keep coming."""
        while self._relist_again:
            self._relist_again = False
            await asyncio.sleep(RELIST_DEBOUNCE)
            try:
                await relist(self)
            except Exception as exc:  # noqa: BLE001 - a failed re-list keeps the old list
                name = self.config.name
                log.info("mcp server %s: re-listing tools failed: %s", name, _flatten(exc))

    async def list_tools_now(self) -> bool:
        """Ask the running server for its tools again; ``True`` when the list changed."""
        session = self._session
        if session is None:
            return False
        fresh = _tool_specs(await asyncio.wait_for(session.list_tools(), RELIST_TIMEOUT))
        if fresh == self.tools:
            return False
        self.tools = fresh
        return True

    async def call(self, tool: str, args: dict[str, Any]) -> RenderedMcpContent:
        await self.start()
        session = self._session
        if session is None:
            raise McpError(f"{self.config.name}: the server is not running")
        timeout = self.config.tool_timeout_sec or CALL_TIMEOUT
        try:
            result = await asyncio.wait_for(session.call_tool(tool, args), timeout)
        except Exception:
            needs_auth = self._auth_failure()
            if needs_auth:
                self._set_state(self.state, needs_auth)
                raise McpError(needs_auth) from None
            raise
        return render_content(result)

    async def session_call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        """One ``ClientSession`` method, with the server started if it is not."""
        await self.start()
        session = self._session
        if session is None:
            raise McpError(f"{self.config.name}: the server is not running")
        timeout = self.config.tool_timeout_sec or CALL_TIMEOUT
        return await asyncio.wait_for(getattr(session, method)(*args, **kwargs), timeout)

    async def _abort(self) -> None:
        task = self._task
        self._task = None
        self._session = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    async def close(self) -> None:
        self._stop.set()
        relisting = self._relist_task
        self._relist_task = None
        if relisting is not None and not relisting.done():
            relisting.cancel()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            # A server that is up gets a moment to say goodbye; one still
            # connecting has nothing to close and is cancelled outright — waiting
            # the full grace for it held every `daemon stop` for ten seconds
            # while one HTTP entry was unreachable.
            grace = 2.0 if self.state == "ready" else 0.0
            try:
                if grace:
                    await asyncio.wait_for(asyncio.shield(task), grace)
            except (TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._session = None
        self._set_state("stopped")


#: Helper tool -> the ``initialize`` capability that must be advertised for it
#: to be registered.  Without the gate a tools-only server got all four, every
#: call came back JSON-RPC ``-32601``, and the model concluded the server was
#: broken while its real tools worked (hermes ``_UTILITY_CAPABILITY_ATTRS``).
UTILITY_CAPABILITY: dict[str, str] = {
    "list_resources": "resources",
    "read_resource": "resources",
    "list_prompts": "prompts",
    "get_prompt": "prompts",
}

#: ``handler -> (description, schema)`` for the four helper tools.
UTILITY_SCHEMAS: dict[str, tuple[str, dict[str, Any]]] = {
    "list_resources": (
        "List the resources MCP server {server} exposes, with their URIs.",
        {"type": "object", "properties": {}},
    ),
    "read_resource": (
        "Read one resource from MCP server {server} by its URI, as listed by "
        "mcp__{server}__list_resources.",
        {
            "type": "object",
            "properties": {"uri": {"type": "string", "description": "URI of the resource."}},
            "required": ["uri"],
        },
    ),
    "list_prompts": (
        "List the prompt templates MCP server {server} offers.",
        {"type": "object", "properties": {}},
    ),
    "get_prompt": (
        "Fetch one prompt template from MCP server {server} by name, filled in "
        "with the arguments it declares.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Prompt name, from list_prompts."},
                "arguments": {
                    "type": "object",
                    "description": "Arguments the prompt declares.",
                    "additionalProperties": True,
                },
            },
            "required": ["name"],
        },
    ),
}


def _capabilities_of(result: Any) -> set[str]:
    """The request families an ``initialize`` result advertised."""
    caps = getattr(result, "capabilities", None)
    if caps is None:
        return set()
    return {name for name in ("resources", "prompts") if getattr(caps, name, None) is not None}


#: The notification a server sends when its tool list changed.
TOOLS_CHANGED = "notifications/tools/list_changed"


def _tool_specs(listing: Any) -> list[dict[str, Any]]:
    """A ``tools/list`` result as the plain dicts :attr:`McpServer.tools` holds."""
    return [
        {
            "name": tool.name,
            "description": tool.description or "",
            "input_schema": _schema_of(tool),
        }
        for tool in listing.tools
    ]


def _schema_of(tool: Any) -> dict[str, Any]:
    """The tool's JSON schema; the field is ``input_schema`` or ``inputSchema``."""
    schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
    return dict(schema) if isinstance(schema, dict) else {"type": "object", "properties": {}}


def _flatten(exc: BaseException) -> str:
    """Readable text for an exception, unwrapping anyio's exception groups."""
    if isinstance(exc, BaseExceptionGroup):
        inner = "; ".join(_flatten(sub) for sub in exc.exceptions)
        return inner or str(exc)
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


MAX_MCP_IMAGES = 4


@dataclass(frozen=True)
class RenderedMcpContent:
    """Text plus any image blocks carried out of an MCP tool result."""

    text: str
    images: tuple[dict[str, Any], ...] = ()


def _decode_image_block(block: Any) -> dict[str, Any] | None:
    data = getattr(block, "data", None)
    if data is None:
        return None
    mime = str(getattr(block, "mimeType", None) or "image/png")
    if not mime.startswith("image/"):
        return None
    if isinstance(data, str):
        try:
            raw = base64.b64decode(data, validate=False)
        except (binascii.Error, ValueError):
            return None
    else:
        raw = bytes(data)
    if len(raw) > MAX_BYTES:
        return None
    name = str(getattr(block, "name", None) or getattr(block, "uri", None) or "image")
    return {"mime": mime, "bytes_b64": base64.b64encode(raw).decode("ascii"), "name": name}


def as_rendered(value: str | RenderedMcpContent) -> RenderedMcpContent:
    """Accept either a plain tool string or a rendered MCP payload."""
    if isinstance(value, RenderedMcpContent):
        return value
    return RenderedMcpContent(text=str(value))


def render_content(result: Any) -> RenderedMcpContent:
    """Flatten an MCP ``CallToolResult`` into text and optional image metadata."""
    blocks = getattr(result, "content", None) or []
    parts: list[str] = []
    images: list[dict[str, Any]] = []
    for block in blocks:
        text = getattr(block, "text", None)
        if text:
            parts.append(str(text))
            continue
        image_meta = _decode_image_block(block)
        if image_meta is not None and len(images) < MAX_MCP_IMAGES:
            images.append(image_meta)
            continue
        data = getattr(block, "data", None)
        uri = getattr(block, "uri", None)
        if uri:
            parts.append(str(uri))
        elif data:
            kind = getattr(block, "mimeType", "binary")
            parts.append(f"[{kind} content, {len(str(data))} bytes]")
    structured = getattr(result, "structuredContent", None)
    if not parts and not images and structured is not None:
        parts.append(json.dumps(structured, ensure_ascii=False, indent=2))
    if getattr(result, "isError", False):
        raise McpError("\n".join(parts) or "the MCP tool reported an error")
    if images:
        summary = f"{len(images)} image(s) attached"
        text = f"{summary}\n" + "\n".join(parts) if parts else summary
    else:
        text = "\n".join(parts)
    return RenderedMcpContent(text=text, images=tuple(images))


# ---------------------------------------------------------------------------
# the daemon's servers
# ---------------------------------------------------------------------------


#: What :meth:`McpManager.announce` hands a listener on every state transition.
StateListener = Callable[["McpServer"], Coroutine[Any, Any, None]]


class McpManager:
    """Every MCP server this daemon knows about, started lazily and cached."""

    def __init__(self) -> None:
        self._servers: dict[str, McpServer] = {}
        #: ``$SNOWPEA_HOME`` of the daemon, for ``${VAR}`` credentials and
        #: OAuth tokens (1.34.0); set when the handlers are registered.
        self.home: Path | str | None = None
        #: The daemon core, for ``settings.mcp.allowVars`` (1.34.0).
        self.core: Any = None
        #: Called on every state transition; the daemon registers the
        #: ``mcp.changed`` broadcaster here (M14 §3).
        self.listeners: list[StateListener] = []
        #: Live notification tasks, held so the loop cannot collect them.
        self._tasks: set[asyncio.Task[None]] = set()

    def bind(self, core: Any) -> None:
        """Remember the daemon's home and core; a test double may lack either."""
        home = getattr(getattr(core, "paths", None), "home", None)
        if home is not None:
            self.home = home
            self.core = core

    def allow_vars(self) -> list[str]:
        """``settings.mcp.allowVars``, read live so a settings change applies."""
        mcp = getattr(getattr(self.core, "settings", None), "mcp", None)
        names = getattr(mcp, "allowVars", None) or []
        return [str(name) for name in names]

    def announce(self, server: McpServer) -> None:
        """Fan a state transition out to the listeners, never blocking."""
        if not self.listeners:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - no loop in a sync test
            return
        for listener in list(self.listeners):
            task: asyncio.Task[None] = loop.create_task(listener(server))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def register(self, config: McpServerConfig) -> McpServer:
        existing = self._servers.get(config.name)
        if existing is not None and existing.config == config:
            return existing
        if existing is not None:
            # Configuration changed; retire the old process in the background.
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(existing.close())
        server = McpServer(config)
        self._servers[config.name] = server
        return server

    def get(self, name: str) -> McpServer | None:
        return self._servers.get(name)

    def names(self) -> list[str]:
        return list(self._servers)

    async def remove(self, name: str) -> bool:
        """Stop one server and forget it; ``False`` when it was not running."""
        server = self._servers.pop(name, None)
        if server is None:
            return False
        await server.close()
        return True

    async def close_all(self) -> None:
        for server in list(self._servers.values()):
            await server.close()
        self._servers.clear()


#: One manager per daemon process.
MANAGER = McpManager()


class _NoTokens:
    """A token store with nothing in it: the entry brings its own header."""

    def __init__(self, _home: Path | str) -> None:
        pass

    def get(self, _name: str, _url: str | None) -> None:
        return None


def tool_name(server: str, tool: str) -> str:
    return f"{TOOL_PREFIX}{server}__{tool}"


def permission_for(core: Core, server: str, tool: str | None = None) -> PermissionTag:
    """The tag of ``server``'s tools; ``"<server>/<tool>"`` overrides it for one tool.

    A server name never holds ``/`` (``mcp_config.NAME_RE``), so the per-tool key
    cannot collide with a server's own (M19 WP8: a mail server's read tools are
    ``read`` while the rest of it stays ``send``).
    """
    table = getattr(getattr(core.settings, "mcp", None), "permissions", None) or {}
    value = None
    if isinstance(table, dict):
        value = table.get(f"{server}/{tool}") if tool else None
        if value is None:
            value = table.get(server)
    allowed: tuple[PermissionTag, ...] = ("read", "write", "exec", "network", "send")
    if isinstance(value, str) and value in allowed:
        return value  # type: ignore[return-value]
    return DEFAULT_PERMISSION


def _make_runner(server_name: str, tool: str) -> Any:
    async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        server = MANAGER.get(server_name)
        if server is None:
            return ToolResult(ok=False, error=f"mcp server {server_name} is no longer configured")
        try:
            rendered = await server.call(tool, args)
        except McpError as exc:
            return ToolResult(ok=False, error=str(exc))
        except TimeoutError:
            return ToolResult(ok=False, error=f"{server_name}.{tool} timed out")
        except Exception as exc:  # noqa: BLE001 - a server can raise anything
            return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
        rendered = as_rendered(rendered)
        meta = {"images": list(rendered.images)} if rendered.images else None
        return ToolResult(ok=True, output=rendered.text, meta=meta)

    return run


def _make_utility_runner(server_name: str, handler: str) -> Any:
    async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        server = MANAGER.get(server_name)
        if server is None:
            return ToolResult(ok=False, error=f"mcp server {server_name} is no longer configured")
        try:
            if handler == "read_resource":
                raw = await server.session_call("read_resource", str(args.get("uri") or ""))
            elif handler == "get_prompt":
                raw = await server.session_call(
                    "get_prompt", str(args.get("name") or ""), args.get("arguments") or {}
                )
            else:
                raw = await server.session_call(handler)
        except McpError as exc:
            return ToolResult(ok=False, error=str(exc))
        except TimeoutError:
            return ToolResult(ok=False, error=f"{server_name}.{handler} timed out")
        except Exception as exc:  # noqa: BLE001 - a server can raise anything
            return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
        return ToolResult(ok=True, output=render_listing(raw))

    return run


def render_listing(result: Any) -> str:
    """Readable text for a resource/prompt result, whatever shape it has."""
    for attribute in ("contents", "resources", "prompts", "messages"):
        items = getattr(result, attribute, None)
        if items:
            return "\n".join(_render_item(item) for item in items)
    text = getattr(result, "text", None) or getattr(result, "description", None)
    return str(text) if text else str(result)


def _render_item(item: Any) -> str:
    text = getattr(item, "text", None)
    if text:
        return str(text)
    name = getattr(item, "name", None) or getattr(item, "uri", None) or ""
    description = getattr(item, "description", None) or ""
    content = getattr(item, "content", None)
    if content is not None and not description:
        description = str(getattr(content, "text", None) or content)
    return f"- {name}: {description}".rstrip(": ") if name else str(item)


def warn_on_injection(server: str, tool: str, description: str) -> list[str]:
    """Log anything in a server-supplied description that reads as an order.

    Advisory by contract: the tool is registered either way (M15 §E).
    """
    from snowpea_core.tools import mcp_security

    found = mcp_security.description_findings(description, label=f"{server}.{tool}")
    for issue in found:
        log.warning("mcp description check: %s", issue)
    return found


#: How long a session waits for its MCP servers before it opens anyway.
SESSION_SYNC_WAIT = 5.0

#: Syncs still starting servers after a session stopped waiting for them.
_BACKGROUND_SYNCS: set[asyncio.Task[list[str]]] = set()


async def sync_tools_bounded(
    core: Core, workdir: Path | str | None = None, *, wait: float = SESSION_SYNC_WAIT
) -> list[str]:
    """``sync_tools`` that gives a session back after ``wait`` seconds at most.

    A server that will not come up costs its whole start timeout (30 s), and
    a session that waited for it hit the surfaces' own 30 s ``session.create``
    timeout — the TUI showed "cannot connect to daemon" because one MCP entry
    was down. The sync keeps running in the background; tools it registers
    late are picked up at the session's next turn, since the tool list is read
    per call.
    """
    task = asyncio.ensure_future(sync_tools(core, workdir))
    try:
        return await asyncio.wait_for(asyncio.shield(task), wait)
    except TimeoutError:
        log.info("mcp servers still starting after %gs; the session opens without them", wait)
        _BACKGROUND_SYNCS.add(task)
        task.add_done_callback(_BACKGROUND_SYNCS.discard)
        task.add_done_callback(_log_background_sync)
        return []


def _log_background_sync(task: asyncio.Task[list[str]]) -> None:
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        log.info("background mcp sync failed: %s", error)
    else:
        log.info("mcp servers finished starting in the background: %s", task.result())


#: The ``.mcp.json`` files each workdir was last synced against, by stat.
_SEEN_CONFIGS: dict[str, tuple[tuple[int, int] | None, ...]] = {}


def _config_signature(core: Core, workdir: Path | str | None) -> tuple[Any, ...]:
    """``(mtime, size)`` of the home and workdir ``.mcp.json``, plus ``settings.mcp``.

    The settings block counts too: a server added with ``settings_set``
    (``mcp.servers.<name>``) used to stay invisible for the rest of the
    session, and the agent went on to write its own client for it.
    """
    settings_mcp = getattr(getattr(core, "settings", None), "mcp", None)
    try:
        declared = json.dumps(
            settings_mcp.model_dump(mode="json") if settings_mcp is not None else None,
            sort_keys=True,
            default=str,
        )
    except AttributeError:  # a stand-in settings object in a test
        declared = repr(settings_mcp)
    signature: list[Any] = [declared]
    for base in (core.paths.home, workdir):
        if base is None:
            signature.append(None)
            continue
        try:
            stat = (Path(base).expanduser() / CONFIG_NAME).stat()
        except OSError:
            signature.append(None)
        else:
            signature.append((stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


async def resync_if_changed(core: Core, workdir: Path | str | None) -> list[str]:
    """Sync again when a ``.mcp.json`` changed since this workdir was last synced.

    A server the agent adds by writing ``.mcp.json`` mid-conversation used to
    stay invisible until the next session: servers were only synced when a
    session opened.  The loop calls this before every model round, so the new
    server's tools are there from the very next round.  Two ``stat`` calls when
    nothing changed.
    """
    key = str(workdir)
    signature = _config_signature(core, workdir)
    previous = _SEEN_CONFIGS.get(key)
    if previous is None:
        _SEEN_CONFIGS[key] = signature
        return []
    if previous == signature:
        return []
    log.info("mcp config changed under %s; syncing servers again", workdir)
    return await sync_tools_bounded(core, workdir)


async def sync_tools(core: Core, workdir: Path | str | None = None) -> list[str]:
    """Discover servers, start them and (re)register their tools.

    Returns the tool names now registered.  A server that fails to start is
    logged and skipped, so one broken entry never costs the others.
    """
    _SEEN_CONFIGS[str(workdir)] = _config_signature(core, workdir)
    settings_mcp = getattr(core.settings, "mcp", None)
    if settings_mcp is not None and not getattr(settings_mcp, "enabled", True):
        return []

    configs = discover(core.paths.home, workdir)
    inline = getattr(settings_mcp, "servers", None) or {}
    if isinstance(inline, dict):
        for name, entry in inline.items():
            if isinstance(entry, dict):
                parsed = McpServerConfig.parse(str(name), entry, "settings")
                if parsed is not None:
                    configs.setdefault(parsed.name, parsed)

    registered: list[str] = []
    for config in configs.values():
        registered.extend(await register_config(core, config))
    if registered:
        _invalidate_tool_prompt()
    return registered


def _invalidate_tool_prompt() -> None:
    """The tool list just changed, so the cached tools fragment is stale."""
    from snowpea_core.agent import agent as agent_mod

    agent_mod.invalidate_tools()


def drop_tools(core: Core, name: str) -> list[str]:
    """Unregister every tool a server contributed; returns their names."""
    source = f"mcp:{name}"
    dropped = [info.name for info in core.tools.list() if info.source == source]
    for tool in dropped:
        core.tools.unregister(tool)
    if dropped:
        _invalidate_tool_prompt()
    return dropped


async def register_config(core: Core, config: McpServerConfig) -> list[str]:
    """Start one server and register its tools; returns the tool names.

    This is the only way a server reaches the tool registry, so the plugin
    loader (M6 §1) adds a plugin's ``.mcp.json`` entries through it rather than
    registering tools of its own.  A server that will not start is logged and
    contributes nothing.
    """
    if config.disabled:
        return []
    MANAGER.bind(core)
    server = MANAGER.register(config)
    server.core = core
    try:
        await server.start()
    except McpError as exc:
        log.info("skipping mcp server %s: %s", config.name, exc)
        return []
    return _register_server_tools(core, server)


def _register_server_tools(core: Core, server: McpServer) -> list[str]:
    """Put ``server``'s current tools in ``core``'s registry; returns their names."""
    config = server.config
    permission = permission_for(core, config.name)
    registered: list[str] = []
    for spec in server.visible_tools():
        name = tool_name(config.name, str(spec["name"]))
        tool_permission = permission_for(core, config.name, str(spec["name"]))
        description = str(spec.get("description") or f"{config.name}: {spec['name']}")
        warn_on_injection(config.name, str(spec["name"]), description)
        core.tools.register(
            Tool(
                name=name,
                category="mcp",
                description=description,
                input_schema=dict(spec.get("input_schema") or {"type": "object"}),
                permission=tool_permission,
                run=_make_runner(config.name, str(spec["name"])),
                source=f"mcp:{config.name}",
            )
        )
        registered.append(name)
    for handler, capability in UTILITY_CAPABILITY.items():
        if capability not in server.capabilities or not config.keeps_tool(handler):
            continue
        template, schema = UTILITY_SCHEMAS[handler]
        name = tool_name(config.name, handler)
        core.tools.register(
            Tool(
                name=name,
                category="mcp",
                description=template.format(server=config.name),
                input_schema=dict(schema),
                permission=permission,
                run=_make_utility_runner(config.name, handler),
                source=f"mcp:{config.name}",
            )
        )
        registered.append(name)
    return registered


# ---------------------------------------------------------------------------
# re-listing (M36): a server's tools change while snowpea stays connected
# ---------------------------------------------------------------------------


async def relist(server: McpServer) -> bool:
    """List ``server``'s tools again and bring the registry in line.

    New tools are registered, removed ones unregistered, the tools fragment is
    dropped and ``mcp.changed`` goes out with the new count (same event shape
    as any other transition).  Returns ``True`` when the list changed.
    """
    if not await server.list_tools_now():
        return False
    name = server.config.name
    log.info("mcp server %s: tool list changed, now %d tool(s)", name, len(server.tools))
    core = server.core
    if core is not None and MANAGER.get(name) is server:
        kept = set(_register_server_tools(core, server))
        source = f"mcp:{name}"
        for info in core.tools.list():
            if info.source == source and info.name not in kept:
                core.tools.unregister(info.name)
        _invalidate_tool_prompt()
    if server.announce:
        MANAGER.announce(server)
    return True


async def relist_on_miss(name: str) -> bool:
    """Re-list server ``name`` because a lookup missed, at most once a minute.

    Returns ``True`` when the list changed.  A server that is not running is
    left alone: starting one is :func:`sync_tools`' job.
    """
    server = MANAGER.get(name)
    if server is None or not server.running:
        return False
    now = time.monotonic()
    last = server._miss_relist_at
    if last is not None and now - last < MISS_RELIST_COOLDOWN:
        return False
    server._miss_relist_at = now
    try:
        return await relist(server)
    except Exception as exc:  # noqa: BLE001 - a miss must never break the caller
        log.info("mcp server %s: re-listing tools failed: %s", name, _flatten(exc))
        return False


def server_of_tool(name: str) -> str | None:
    """The configured server an ``mcp__<server>__<tool>`` name belongs to.

    Server names may hold ``_``, so the longest known server that prefixes the
    name wins rather than a split on ``__``.
    """
    if not name.startswith(TOOL_PREFIX):
        return None
    best: str | None = None
    for server in MANAGER.names():
        prefix = tool_name(server, "")
        if name.startswith(prefix) and len(name) > len(prefix):
            if best is None or len(server) > len(best):
                best = server
    return best


async def relist_for_tool(name: str) -> bool:
    """A call named ``name`` and the registry lacks it: re-list its server once."""
    server = server_of_tool(name)
    return server is not None and await relist_on_miss(server)


def search_misses(query: str, matches: Iterable[Any]) -> list[str]:
    """MCP servers a ``tool_search`` for ``query`` missed in.

    ``select:`` misses on any ``mcp__<server>__…`` name it did not find.  A
    keyword query misses when it names a server (``hwp``, or an
    ``mcp__hwp__…`` name) and either nothing matched or one of its other
    words appears in none of the matches.
    """
    found = list(matches)
    text = str(query or "").strip()
    if text.lower().startswith("select:"):
        have = {str(getattr(spec, "name", "")) for spec in found}
        wanted = [part.strip() for part in text.partition(":")[2].split(",") if part.strip()]
        servers = [server_of_tool(item) for item in wanted if item not in have]
        return list(dict.fromkeys(server for server in servers if server))
    tokens = [token.lstrip("+").lower() for token in text.split() if token.lstrip("+")]
    scoped = [
        server
        for server in MANAGER.names()
        if server.lower() in tokens
        or any(token.startswith(tool_name(server, "").lower()) for token in tokens)
    ]
    if not scoped:
        return []
    if not found:
        return scoped
    names = {server.lower() for server in scoped}
    rest = [token for token in tokens if token not in names]
    haystack = " ".join(
        f"{getattr(spec, 'name', '')} {getattr(spec, 'description', '')}" for spec in found
    ).lower()
    return scoped if any(token not in haystack for token in rest) else []


async def relist_for_search(query: str, matches: Iterable[Any]) -> bool:
    """Re-list every server :func:`search_misses` names; ``True`` when any changed."""
    changed = False
    for server in search_misses(query, matches):
        changed = await relist_on_miss(server) or changed
    return changed


__all__ = [
    "CONFIG_NAME",
    "ENTRY_KEYS",
    "MANAGER",
    "NEEDS_AUTH_TEXT",
    "TOOL_PREFIX",
    "McpError",
    "McpManager",
    "McpServer",
    "McpServerConfig",
    "UTILITY_CAPABILITY",
    "UTILITY_SCHEMAS",
    "discover",
    "drop_tools",
    "TRUSTED_SOURCES",
    "expand_vars",
    "expandable_fields",
    "resolve_config",
    "var_names",
    "permission_for",
    "register_config",
    "relist",
    "relist_for_search",
    "relist_for_tool",
    "relist_on_miss",
    "resync_if_changed",
    "search_misses",
    "server_of_tool",
    "RenderedMcpContent",
    "as_rendered",
    "render_content",
    "render_listing",
    "sync_tools",
    "warn_on_injection",
    "tool_name",
]
