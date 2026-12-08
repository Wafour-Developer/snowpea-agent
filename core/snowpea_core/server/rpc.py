"""JSON-RPC 2.0 dispatch over a bidirectional connection.

A :class:`RpcConnection` is one client (one WebSocket).  Requests flow both
ways: the client calls methods from :data:`snowpea_core.server.protocol.METHODS`
and the server calls ``approval.request`` back.  Batching is not supported.
"""

from __future__ import annotations

import asyncio
import contextvars
import itertools
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import METHODS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.rpc")

Handler = Callable[["RpcConnection", Any, "Core"], Awaitable[Any]]
Sender = Callable[[dict[str, Any]], Awaitable[None]]

#: The only method a client may call before ``system.hello`` succeeds.
PUBLIC_METHODS: frozenset[str] = frozenset({"system.hello"})

#: The ``actor`` of the call being handled (``"person"`` or ``None``), set by the
#: dispatcher for every method: the one place the gates read it from.
CURRENT_ACTOR: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "snowpea_rpc_actor", default=None
)


def current_actor() -> str | None:
    """The ``actor`` the current RPC call carried (``None`` outside one)."""
    return CURRENT_ACTOR.get()

DEFAULT_CALL_TIMEOUT = 60.0


#: Methods allowed on a session running a browser-owned job: they read it,
#: stop it, or are its host's own calls (1.23.0).  Everything else that names
#: a session is refused there.
OWNED_RUN_METHODS = frozenset(
    {
        "approval.ask",
        "approval.list",
        "checkpoint.diff",
        "checkpoint.list",
        "command.list",
        "file.complete",
        "llm.sample",
        "memory.list",
        "question.list",
        "session.artifacts",
        "session.paths",
        "session.attachments",
        "session.close",
        "session.events",
        "turn.outcome",
        "session.interrupt",
        "session.resume",
        "session.toolContent",
        "tool.list",
    }
)


class RpcConnection:
    """One connected client; carries auth state and pending server->client calls."""

    def __init__(self, sender: Sender, *, peer: str = "") -> None:
        self._sender = sender
        self.peer = peer
        self.surface_id: str = uuid.uuid4().hex
        #: ``time.monotonic()`` when it connected: a host still inside its
        #: first seconds may not have sent ``tool.register`` yet.
        self.connected_at: float = time.monotonic()
        self.authenticated: bool = False
        self.client_version: str | None = None
        #: Semver the client declared in ``system.hello`` (used for transport defaults).
        self.protocol_version: str | None = None
        self.closed: bool = False
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._ids = itertools.count(1)
        self._tasks: set[asyncio.Task[None]] = set()
        #: From ``system.hello`` (protocol 1.6.0): what kind of client this is,
        #: its id stable across restarts, and this run's instance id.
        self.client_kind: str | None = None
        self.client_id: str | None = None
        self.instance_id: str | None = None
        self.keep_alive: bool = False
        #: M90 §7.3 (P3): a browser host's ``system.hello {hostRole, launchNonce}``
        #: as claimed, and the role core grants it (the role recorded for a
        #: valid launch nonce, else ``"person"``; ``None`` for non-browser clients).  The
        #: nonce is a secret: never logged or returned.
        self.host_role_requested: str | None = None
        self.launch_nonce: str | None = None
        self.host_role: str | None = None
        #: The profile key a verified ``agents`` host serves (``browser_nonce``).
        self.browser_profile_key: str | None = None
        #: The pid of the launch a verified host belongs to (its generation).
        self.launch_pid: int | None = None
        #: The socket's two ends (``(host, port)``), for the peer check of a
        #: core-launched browser's hello (review #3); ``None`` in-process.
        self.peer_addr: Any = None
        self.sock_addr: Any = None
        #: The person's language from ``system.hello {locale}`` (1.65.0), normalised
        #: (``ko-KR``); ``None`` means English.  See :mod:`snowpea_core.util.i18n`.
        self.locale: str | None = None
        #: Came in through the remote web listener's password login (M19):
        #: it may not hand guarded classes to Jarvis.
        self.remote_login: bool = False
        #: The remote listener's check of a login's capability (``system.hello``).
        self.remote_capability: Callable[[str | None], bool] | None = None
        #: The remote listener's re-check of this login's password (1.56.0):
        #: ``await remote_reauth(password)`` -> ``"ok"`` or why not.
        self.remote_reauth: Callable[[Any], Any] | None = None
        #: M37: came in through the web tunnel (its Host is the tunnel's).  Terminal
        #: calls then need a terminal unlock (``server/tunnel.require_terminal_unlock``).
        self.via_tunnel: bool = False
        #: Whether this sign-in session re-entered the web password for terminals
        #: (``web.tunnel.unlock``), and the call that records it.
        self.tunnel_unlocked: Callable[[], bool] | None = None
        self.tunnel_mark_unlocked: Callable[[], None] | None = None
        #: Called with this connection once it closes (host tools, keep-alive).
        self.on_close: list[Callable[[RpcConnection], Any]] = []

    # -- outgoing -----------------------------------------------------
    async def send_json(self, obj: dict[str, Any]) -> None:
        """Serialise and write one JSON-RPC frame."""
        if self.closed:
            return
        await self._sender(obj)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        """Fire-and-forget server->client notification."""
        await self.send_json({"jsonrpc": "2.0", "method": method, "params": params})

    async def call(
        self, method: str, params: dict[str, Any], timeout: float | None = DEFAULT_CALL_TIMEOUT
    ) -> dict[str, Any]:
        """Server->client request; resolves when the client answers."""
        request_id = f"s{next(self._ids)}"
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[request_id] = future
        try:
            await self.send_json(
                {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
            )
            if timeout is None:
                return await future
            return await asyncio.wait_for(future, timeout)
        finally:
            self._pending.pop(request_id, None)

    # -- incoming responses -------------------------------------------
    def handle_response(self, message: dict[str, Any]) -> None:
        key = str(message.get("id"))
        future = self._pending.get(key)
        if future is None or future.done():
            log.debug("dropping response for unknown id %s", key)
            return
        if "error" in message and message["error"] is not None:
            err = message["error"] or {}
            data = err.get("data") or {}
            code = data.get("code") if isinstance(data, dict) else None
            future.set_exception(
                RpcError(code or errors.INTERNAL, str(err.get("message", "remote error")))
            )
            return
        result = message.get("result")
        future.set_result(result if isinstance(result, dict) else {"result": result})

    # -- lifecycle -----------------------------------------------------
    def spawn(self, coro: Awaitable[None]) -> None:
        """Run a handler concurrently so the read loop keeps draining."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def close(self) -> None:
        """Cancel in-flight handlers and fail outstanding server->client calls."""
        if self.closed:
            return
        self.closed = True
        for callback in list(self.on_close):
            try:
                outcome = callback(self)
                if asyncio.iscoroutine(outcome):
                    await outcome
            except Exception:  # noqa: BLE001 - one cleanup must not stop the rest
                log.exception("on_close callback failed for %s", self.surface_id)
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(RpcError(errors.INTERNAL, "connection closed"))
        self._pending.clear()
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
        self._tasks.clear()


def _shutting_down() -> RpcError:
    """``daemon_shutting_down``: refused, nothing done, retry on the next daemon."""
    return RpcError(
        errors.DAEMON_SHUTTING_DOWN,
        "the daemon is shutting down; reconnect and try again",
        {"retryable": True},
    )


class RpcDispatcher:
    """Routes incoming frames to registered handlers."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self._handlers: dict[str, Handler] = {}
        self._params: dict[str, type[BaseModel]] = {}

    def register(
        self, name: str, handler: Handler, params_model: type[BaseModel] | None = None
    ) -> None:
        """Register ``name``; params are validated with the protocol model."""
        model = params_model
        if model is None:
            method = METHODS.get(name)
            if method is None:
                raise KeyError(f"{name} is not in protocol.METHODS; pass params_model explicitly")
            model = method.params
        self._handlers[name] = handler
        self._params[name] = model

    def has(self, name: str) -> bool:
        return name in self._handlers

    def method_names(self) -> list[str]:
        return sorted(self._handlers)

    async def handle_message(self, conn: RpcConnection, raw: str | bytes) -> None:
        """Parse one frame and route it (request, notification or response)."""
        if (getattr(conn, "host_role", None) not in (None, "person")
                and len(raw) > CORE_HOST_FRAME_MAX
                and "host.view.frame" in (raw[:512] if isinstance(raw, str)
                                          else raw[:512].decode("utf-8", "replace"))):
            # P3 review (Medium): an oversized view frame from a launched browser
            # is dropped before it is parsed or dispatched.
            log.debug("dropped an oversized host.view.frame (%d bytes)", len(raw))
            return
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            await conn.send_json(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": errors.PARSE_ERROR, "message": "invalid JSON"},
                }
            )
            return
        if isinstance(message, list):
            await conn.send_json(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": errors.INVALID_REQUEST,
                        "message": "batch requests are not supported",
                    },
                }
            )
            return
        if not isinstance(message, dict):
            await conn.send_json(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": errors.INVALID_REQUEST, "message": "expected an object"},
                }
            )
            return
        if "method" not in message:
            conn.handle_response(message)
            return
        if getattr(conn, "host_role", None) not in (None, "person") and len(
                conn._tasks) >= CORE_HOST_MAX_INFLIGHT:
            # P3 review (Medium): a launched browser that floods core waits for
            # its own work to finish; a notification is dropped, a request busy.
            if message.get("id") is not None:
                await conn.send_json({"jsonrpc": "2.0", "id": message.get("id"), "error": {
                    "code": errors.jsonrpc_code(errors.UNAVAILABLE),
                    "message": "too many calls in flight",
                    "data": {"code": errors.UNAVAILABLE}}})
            return
        conn.spawn(self._dispatch(conn, message))

    async def _dispatch(self, conn: RpcConnection, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        method = message.get("method")
        try:
            result = await self._invoke(conn, message)
        except RpcError as exc:
            if request_id is not None:
                await conn.send_json(
                    {"jsonrpc": "2.0", "id": request_id, "error": exc.to_jsonrpc()}
                )
            return
        except asyncio.CancelledError:  # pragma: no cover - shutdown path
            raise
        except Exception as exc:  # noqa: BLE001 - handlers must not kill the loop
            from snowpea_core.server.person_gate import connection_kind

            if method in NO_LOG_METHODS:
                error_id = errors.new_error_id()
                log.error("handler for %s failed: %s (error id %s)", method,
                          type(exc).__name__, error_id)
                err = RpcError(errors.INTERNAL, errors.internal_text(error_id),
                               {"errorId": error_id})
            elif getattr(self.core, "stopping", False):
                # Field fix 2026-12-08: a request caught by the stop (job.list
                # on a closed store during an update) is a retryable refusal,
                # not an internal error.
                log.info("%s failed while the daemon stops: %s", method, exc)
                err = _shutting_down()
            elif connection_kind(conn) == "person":
                log.exception("handler for %s failed", method)
                err = RpcError(errors.INTERNAL, f"{type(exc).__name__}: {exc}")
            else:
                # Security review 6: exception text can carry paths, settings and
                # other callers' data.  Everyone but a local person gets an id to
                # quote; the text stays in the daemon log under that id.
                error_id = errors.new_error_id()
                log.exception("handler for %s failed (error id %s)", method, error_id)
                err = RpcError(errors.INTERNAL, errors.internal_text(error_id),
                               {"errorId": error_id})
            if request_id is not None:
                await conn.send_json(
                    {"jsonrpc": "2.0", "id": request_id, "error": err.to_jsonrpc()}
                )
            return
        if request_id is not None:
            await conn.send_json({"jsonrpc": "2.0", "id": request_id, "result": result})

    async def _invoke(self, conn: RpcConnection, message: dict[str, Any]) -> dict[str, Any]:
        method = message.get("method")
        if not isinstance(method, str):
            raise RpcError(errors.INVALID_PARAMS, "method must be a string")
        if getattr(self.core, "stopping", False):
            # Nothing new starts once the stop began: the stores close next.
            raise _shutting_down()
        if not conn.authenticated and method not in PUBLIC_METHODS:
            raise RpcError(errors.UNAUTHORIZED, f"{method} requires system.hello first")
        handler = self._handlers.get(method)
        if handler is None:
            raise RpcError(errors.METHOD_NOT_FOUND_CODE, f"unknown method: {method}")
        raw_params = message.get("params")
        if raw_params is None:
            raw_params = {}
        if not isinstance(raw_params, dict):
            raise RpcError(errors.INVALID_PARAMS, "params must be an object")
        model = self._params[method]
        from snowpea_core.machines.proxy import strip_machine
        from snowpea_core.server import settings_gate

        machine_id, raw_params = strip_machine(dict(raw_params))
        gated = raw_params
        actor: str | None = None
        if "actor" in raw_params:
            # ``actor`` is a dispatcher-level param on EVERY method, from every
            # connection kind (a browser stamps it on whatever it sends): checked
            # here, recorded for the gates (:func:`current_actor`), and taken off
            # the params unless the method's model declares it.
            if raw_params["actor"] not in (None, "person"):
                raise RpcError(errors.INVALID_PARAMS, "actor must be 'person' when given")
            actor = raw_params["actor"]
            if "actor" not in getattr(model, "model_fields", {}):
                raw_params = {k: v for k, v in raw_params.items() if k != "actor"}
        try:
            params = model.model_validate(raw_params)
        except ValidationError as exc:
            raise RpcError(
                errors.INVALID_PARAMS, "invalid params", _without_secrets(exc, raw_params)
            ) from None
        from snowpea_core.util import i18n

        # 1.65.0 (clientLocale): the language of this call's human texts — its own
        # ``locale`` param where the method has one, else the connection's hello
        # locale — set before the gates so their refusals are in it too.
        explicit = (getattr(params, "locale", None)
                    if "locale" in getattr(model, "model_fields", {}) else None)
        locale_token = i18n.CURRENT_LOCALE.set(
            (conn.surface_id, i18n.call_locale(conn, explicit)))
        try:
            self._refuse_owned_run(method, params)
            from snowpea_core.server.person_gate import method_refusal

            if conn.authenticated or method not in PUBLIC_METHODS:
                # (The handshake itself comes from a connection that is nobody yet.)
                method_refusal(method, conn)
                settings_gate.browser_method_refusal(method, gated, conn, self.core)
                settings_gate.kind_method_refusal(method, gated, conn, self.core)
            token = CURRENT_ACTOR.set(actor)
            try:
                if machine_id:
                    from snowpea_core.server.machine_handlers import proxy_call

                    result = await proxy_call(
                        conn,
                        method,
                        machine_id,
                        params.model_dump(mode="json", exclude_unset=True),
                        self.core,
                    )
                else:
                    result = await handler(conn, params, self.core)
            finally:
                CURRENT_ACTOR.reset(token)
        finally:
            i18n.CURRENT_LOCALE.reset(locale_token)
        return _as_dict(result)

    def _refuse_owned_run(self, method: str, params: BaseModel) -> None:
        """No outside input into a run of a browser-owned job (1.23.0).

        One check for every method that names a session, so a new method is
        refused until it is listed as only watching or stopping a run.
        """
        session_id = getattr(params, "sessionId", None)
        sessions = getattr(self.core, "sessions", None)
        if not session_id or method in OWNED_RUN_METHODS or sessions is None:
            return
        from snowpea_core.tools.host_tools import runs_owned_job

        session = sessions.get(str(session_id))
        if session is not None and runs_owned_job(self.core, session):
            raise RpcError(
                errors.UNAUTHORIZED,
                f"{method}: this session runs a browser-owned job and takes no outside input",
            )


#: P3 review: a launched browser's ``host.view.frame`` above this many bytes
#: (a 200 KB JPEG in base64 plus its envelope) is dropped before dispatch, and
#: at most this many of its messages are handled at a time.
CORE_HOST_FRAME_MAX = 320_000
CORE_HOST_MAX_INFLIGHT = 64

#: Params that carry a secret (1.56.0: the remote password again): a validation
#: error of a call that holds one never echoes any input back.
SECRET_PARAMS: frozenset[str] = frozenset(
    {"reauth", "token", "password", "pastedKey", "secret", "launchNonce",
     # M90 §9 (WP8): a one-time code, a view ticket, the view's typed input;
     # M90 §9.6 (WP25): the vault's username.
     "code", "ticket", "events", "username"}
)

#: M90 §9.6.2: methods whose failure is logged by type only (no exception text,
#: which could hold a param) and answered without it.
NO_LOG_METHODS: frozenset[str] = frozenset({
    "jarvis.vault.add", "jarvis.vault.replace", "jarvis.vault.update",
    "jarvis.vault.revoke", "jarvis.vault.fillStep",
})


def _without_secrets(exc: ValidationError, raw: dict[str, Any]) -> list[Any]:
    """``exc.errors()`` for the wire; without ``input``/``ctx`` when ``raw`` holds a
    secret param (an error's input can be that value, or the whole object)."""
    found = exc.errors(include_url=False)
    if SECRET_PARAMS.isdisjoint(raw):
        return found
    return [{k: v for k, v in item.items() if k not in ("input", "ctx")} for item in found]


def _as_dict(result: Any) -> dict[str, Any]:
    if result is None:
        return {}
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    if isinstance(result, dict):
        return result
    return {"result": result}


__all__ = [
    "DEFAULT_CALL_TIMEOUT",
    "PUBLIC_METHODS",
    "Handler",
    "RpcConnection",
    "RpcDispatcher",
]
