"""RPC handlers for ``jarvis.vault.*`` — the Jarvis vault (M90 §9.6.8, WP25).

Every method is a person's (``person_gate.PERSON_METHODS``).  ``replace`` is a
local person's only.  From a remote web login (owner decision V3):

* ``add`` and ``revoke`` need ``jarvis.vault.remoteAdd``, the remote password
  again (``reauth``) and, through the web tunnel, the terminal unlock; ``add``
  may not set ``allowSessions``;
* ``update`` may only narrow (``Vault.update(narrowing_only=True)``).

No method returns a value.  The dispatcher never logs these methods' params
(``rpc.NO_LOG_METHODS``) and drops their input from validation errors
(``rpc.SECRET_PARAMS``).  Errors carry no value: :class:`VaultError` messages
never contain one.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis.vault import VaultError, vault_of
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    JarvisVaultCredentialResult,
    JarvisVaultFillStepResult,
    JarvisVaultListResult,
    JarvisVaultUsesResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.server.jarvis_vault")

HANDLED_METHODS: tuple[str, ...] = (
    "jarvis.vault.list",
    "jarvis.vault.add",
    "jarvis.vault.replace",
    "jarvis.vault.update",
    "jarvis.vault.revoke",
    "jarvis.vault.uses",
    "jarvis.vault.fillStep",
)


def _rpc(exc: VaultError) -> RpcError:
    code = errors.NOT_FOUND if exc.code == "vault_not_found" else (
        errors.UNAVAILABLE if exc.code in ("vault_off", "vault_no_keychain", "vault_unsafe",
                                           "vault_corrupt") else errors.INVALID_PARAMS)
    return RpcError(code, str(exc), {"reason": exc.code})


def _remote(conn: Any) -> bool:
    from snowpea_core.server.person_gate import connection_kind

    return connection_kind(conn) == "remote_login"


async def _remote_change(conn: Any, core: Core, reauth: Any, what: str) -> None:
    """V3: a remote web login adds or revokes only with the switch, reauth and unlock."""
    from snowpea_core.jarvis import remote_grant
    from snowpea_core.server import tunnel

    vault = getattr(getattr(core.settings, "jarvis", None), "vault", None)
    if not bool(getattr(vault, "remoteAdd", True)):
        raise RpcError(errors.JARVIS_PERSON_ONLY, (
            f"{what} from a remote web login is off (jarvis.vault.remoteAdd); do it at this "
            "computer"), {"reason": "person_only", "kind": "remote_login"})
    tunnel.require_terminal_unlock(conn)
    try:
        await remote_grant.reauthenticate(conn, reauth)
    except Exception as exc:  # noqa: BLE001 - RemoteGrantRefused, mapped below
        raise remote_grant.as_rpc(exc) from None


def hook_events(core: Any) -> None:
    """``jarvis.vault.changed`` for every change (hooked once per vault)."""
    vault = vault_of(core)
    if getattr(vault, "_rpc_hooked", False):
        return

    def changed(action: str, row: dict[str, Any]) -> None:
        import asyncio

        async def send() -> None:
            with contextlib.suppress(Exception):
                await core.hub.notify("jarvis.vault.changed",
                                      {"action": action, "credential": row})

        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop().create_task(send())

    vault.listeners.append(changed)
    vault._rpc_hooked = True  # type: ignore[attr-defined]


def _ledger(core: Core, action: str, row: dict[str, Any], conn: Any) -> None:
    from snowpea_core.jarvis.delegation import engine_for
    from snowpea_core.server.person_gate import connection_kind

    with contextlib.suppress(Exception):
        engine_for(core).ledger.append({
            "type": "vault", "action": action, "handle": row.get("handle"),
            "credentialId": row.get("id"), "origins": list(row.get("origins") or []),
            "by": connection_kind(conn)})


async def vault_list_handler(
    _conn: RpcConnection, _params: Any, core: Core
) -> JarvisVaultListResult:
    hook_events(core)
    vault = vault_of(core)
    try:
        rows = vault.list()
    except VaultError as exc:
        raise _rpc(exc) from None
    status = vault.status()
    return JarvisVaultListResult.model_validate({
        "credentials": rows, "enabled": vault.enabled(), "keySource": status.source,
        "warning": status.warning,
    })


async def vault_add_handler(conn: RpcConnection, params: Any, core: Core
                      ) -> JarvisVaultCredentialResult:
    hook_events(core)
    if _remote(conn):
        await _remote_change(conn, core, params.reauth, "adding a login")
        if params.allowSessions not in (False, None) or params.autoEmailCode:
            raise RpcError(errors.JARVIS_PERSON_ONLY,
                           "letting project sessions use a login, or automatic email codes, "
                           "needs a local connection",
                           {"reason": "person_only", "kind": "remote_login"})
    try:
        row = vault_of(core).add(
            origins=params.origins, username=params.username, password=params.password,
            handle=params.handle, label=params.label, confirm_each_use=params.confirmEachUse,
            expires_at=params.expiresAt, allow_sessions=params.allowSessions,
            email_code_from=params.emailCodeFrom, auto_email_code=params.autoEmailCode,
            by="remote" if _remote(conn) else "person")
    except VaultError as exc:
        raise _rpc(exc) from None
    _ledger(core, "added", row, conn)
    return JarvisVaultCredentialResult.model_validate({"credential": row})


async def vault_replace_handler(conn: RpcConnection, params: Any, core: Core
                          ) -> JarvisVaultCredentialResult:
    hook_events(core)
    try:
        row = vault_of(core).replace(params.id, password=params.password,
                                     username=params.username)
    except VaultError as exc:
        raise _rpc(exc) from None
    _ledger(core, "replaced", row, conn)
    return JarvisVaultCredentialResult.model_validate({"credential": row})


async def vault_update_handler(conn: RpcConnection, params: Any, core: Core
                         ) -> JarvisVaultCredentialResult:
    hook_events(core)
    fields = params.model_fields_set
    try:
        row = vault_of(core).update(
            params.id, label=params.label if "label" in fields else None,
            confirm_each_use=params.confirmEachUse if "confirmEachUse" in fields else None,
            expires_at=params.expiresAt if "expiresAt" in fields else ...,
            allow_sessions=params.allowSessions if "allowSessions" in fields else ...,
            email_code_from=params.emailCodeFrom if "emailCodeFrom" in fields else ...,
            auto_email_code=params.autoEmailCode if "autoEmailCode" in fields else None,
            narrowing_only=_remote(conn))
    except VaultError as exc:
        raise _rpc(exc) from None
    _ledger(core, "updated", row, conn)
    return JarvisVaultCredentialResult.model_validate({"credential": row})


async def _forget_sites(core: Core, origins: list[str]) -> bool:
    """Forget ``origins`` in every profile a vault login may have been used in
    (``vault_cleanup.logout``): ``host.site.forget`` on each running snowpea
    browser (1-20 valid origins per call, final B3), the Chromium fallback's
    cookies; a profile not running now is cleaned before its next use.
    ``True`` when every profile forgot them now."""
    from snowpea_core.jarvis import vault_cleanup

    try:
        return await vault_cleanup.logout(core, origins)
    except Exception:  # noqa: BLE001 - never a silent success: reported incomplete
        log.warning("the logout of a revoked login failed", exc_info=True)
        return False


async def vault_revoke_handler(conn: RpcConnection, params: Any, core: Core
                         ) -> JarvisVaultCredentialResult:
    hook_events(core)
    if _remote(conn):
        await _remote_change(conn, core, params.reauth, "revoking a login")
    from snowpea_core.jarvis import vault_cleanup

    found = vault_of(core).find(params.id) if params.logout else None
    origins = list((found or {}).get("origins") or [])
    if origins:
        # The logout is journalled before the credential goes (review round 2).
        vault_cleanup.intend(core, origins)
    try:
        row = vault_of(core).revoke(params.id)
    except VaultError as exc:
        if origins:
            vault_cleanup.withdraw(core, origins)
        raise _rpc(exc) from None
    _ledger(core, "revoked", row, conn)
    out: dict[str, Any] = {"credential": row}
    if params.logout:
        # Review: a logout that could not reach every profile was reported as
        # done; now it says so, and the rest is cleaned before next use.
        out["logoutComplete"] = await _forget_sites(core, list(row.get("origins") or []))
    return JarvisVaultCredentialResult.model_validate(out)


async def vault_uses_handler(
    _conn: RpcConnection, params: Any, core: Core
) -> JarvisVaultUsesResult:
    from snowpea_core.jarvis.delegation import engine_for

    row = vault_of(core).find(params.id)
    if row is None:
        raise RpcError(errors.NOT_FOUND, f"no credential {params.id!r}",
                       {"reason": "vault_not_found"})
    out: list[dict[str, Any]] = []
    for entry in engine_for(core).ledger.entries(("credential_use",)):
        if entry.get("credentialId") != row["id"]:
            continue
        out.append({"at": entry.get("ts") or "", "handle": row["handle"],
                    "origin": entry.get("origin"), "step": str(entry.get("step") or ""),
                    "sessionId": entry.get("sessionId"), "result": str(entry.get("result") or "")})
        if len(out) >= 100:
            break
    return JarvisVaultUsesResult.model_validate({"uses": out})


async def vault_fill_step_handler(
    conn: RpcConnection, params: Any, core: Core
) -> JarvisVaultFillStepResult:
    """A WP8 ``credential`` step answered from the secure form (the one path:
    ``login_handoff.answer_credential``).  Never from chat; values never kept
    unless the person ticked save."""
    from snowpea_core.jarvis import login_handoff
    from snowpea_core.jarvis.vault_login import fill_step

    hook_events(core)
    if _remote(conn):
        await _remote_change(conn, core, params.reauth, "giving a login")
    try:
        out = await fill_step(
            core, params.stepId, ref=params.ref, username=params.username,
            password=params.password, save=params.save, label=params.label,
            by="remote" if _remote(conn) else "person")
    except VaultError as exc:
        raise _rpc(exc) from None
    except login_handoff.StepError as exc:
        raise RpcError(exc.code, str(exc), {"reason": exc.reason}) from None
    if out.get("credential"):
        _ledger(core, "added", out["credential"], conn)
    return JarvisVaultFillStepResult.model_validate(out)


def register_jarvis_vault_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("jarvis.vault.list", vault_list_handler)
    dispatcher.register("jarvis.vault.add", vault_add_handler)
    dispatcher.register("jarvis.vault.replace", vault_replace_handler)
    dispatcher.register("jarvis.vault.update", vault_update_handler)
    dispatcher.register("jarvis.vault.revoke", vault_revoke_handler)
    dispatcher.register("jarvis.vault.uses", vault_uses_handler)
    dispatcher.register("jarvis.vault.fillStep", vault_fill_step_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_jarvis_vault_handlers"]
