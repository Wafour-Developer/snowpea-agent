"""RPC handlers for ``browser.module.*`` — the headless browser module (M90 §16).

``status`` is a person's read (a remote web login too).  ``install``,
``update``, ``uninstall`` and ``apparmor`` are a local person's only
(``person_gate.PERSON_METHODS``): they download, and later run, an
executable.  The blocking work (network, extraction, ``--version-json``) runs
in a worker thread; a job's phases go out as ``browser.module.progress``.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import TYPE_CHECKING, Any

from snowpea_core import browser_module
from snowpea_core.browser_module import ModuleError
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    BrowserModuleApparmorResult,
    BrowserModuleInstallParams,
    BrowserModuleJobResult,
    BrowserModuleStatusResult,
    BrowserModuleUninstallResult,
    BrowserModuleUpdateParams,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.server.browser_module")

HANDLED_METHODS: tuple[str, ...] = (
    "browser.module.status",
    "browser.module.install",
    "browser.module.update",
    "browser.module.uninstall",
    "browser.module.apparmor",
)

#: The running job per daemon (one at a time; the file lock is the last word).
_JOBS: dict[int, asyncio.Task[None]] = {}


def _rpc_error(exc: ModuleError) -> RpcError:
    code = {
        "busy": errors.BROWSER_MODULE_BUSY,
        "not_installed": errors.NOT_FOUND,
        "unsafe_path": errors.PROTECTED,
    }.get(exc.code, errors.UNAVAILABLE)
    return RpcError(code, str(exc), {"moduleError": exc.code})


def _running(core: Core) -> bool:
    task = _JOBS.get(id(core))
    return task is not None and not task.done()


async def _notify(core: Core, payload: dict[str, Any]) -> None:
    hub = getattr(core, "hub", None)
    if hub is None:
        return
    try:
        await hub.notify("browser.module.progress", payload)
    except Exception:  # noqa: BLE001 - a dead socket must not fail the job
        log.debug("browser.module.progress not delivered", exc_info=True)


def start_job(core: Core, **kwargs: Any) -> str:
    """Run :func:`browser_module.install` in a thread; returns the job id."""
    if _running(core):
        raise RpcError(errors.BROWSER_MODULE_BUSY, "a browser module job is already running")
    job_id = uuid.uuid4().hex
    loop = asyncio.get_running_loop()
    ctx = browser_module.service_of(core).context()

    def progress(phase: str, done: int, total: int) -> None:
        if phase == "done":
            return  # the final event carries the result
        asyncio.run_coroutine_threadsafe(
            _notify(core, {"jobId": job_id, "phase": phase, "done": done, "total": total}), loop
        )

    async def run() -> None:
        try:
            result = await asyncio.to_thread(
                browser_module.install, ctx, job_id=job_id, progress=progress, **kwargs
            )
        except ModuleError as exc:
            browser_module.write_log(ctx.layout, "failed", job=job_id, reason=exc.code,
                                     error=str(exc))
            await _notify(core, {"jobId": job_id, "phase": "failed", "error": str(exc),
                                 "reason": exc.code})
            return
        except Exception as exc:  # noqa: BLE001 - reported, never raised into the loop
            log.warning("browser module job failed", exc_info=True)
            await _notify(core, {"jobId": job_id, "phase": "failed",
                                 "error": f"internal error ({type(exc).__name__})",
                                 "reason": "internal"})
            return
        await _notify(core, {"jobId": job_id, "phase": "done", "done": 1, "total": 1,
                             "result": result.get("result"), "version": result.get("version"),
                             "sandbox": result.get("sandbox")})

    _JOBS[id(core)] = asyncio.ensure_future(run())
    return job_id


async def wait_job(core: Core) -> None:
    """Tests and shutdown: wait for the running job, if any."""
    task = _JOBS.get(id(core))
    if task is not None:
        await task


async def module_status_handler(_conn: RpcConnection, _params: Any, core: Core
                         ) -> BrowserModuleStatusResult:
    ctx = browser_module.service_of(core).context()
    found = await asyncio.to_thread(browser_module.status, ctx)
    # M90 §16.7: the module processes running now (the launcher's, WP6/WP28).
    from snowpea_core import browser_agents

    found["instances"] = browser_agents.service_of(core).instances_info()
    return BrowserModuleStatusResult.model_validate(found)


async def module_install_handler(
    _conn: RpcConnection, params: BrowserModuleInstallParams, core: Core
) -> BrowserModuleJobResult:
    if params.downgrade and not params.version:
        raise RpcError(errors.INVALID_PARAMS, "downgrade needs an exact version")
    job_id = start_job(core, want=params.version, downgrade=params.downgrade)
    return BrowserModuleJobResult(started=True, jobId=job_id, version=params.version)


async def module_update_handler(
    _conn: RpcConnection, params: BrowserModuleUpdateParams, core: Core
) -> BrowserModuleJobResult:
    ctx = browser_module.service_of(core).context()
    current = browser_module.read_record(ctx.layout.current)
    if current is None:
        raise RpcError(errors.NOT_FOUND,
                       "no browser module is installed; run `snowpea install browser`",
                       {"moduleError": "not_installed"})
    if params.auto and not _auto_update(core):
        return BrowserModuleJobResult(started=False, available=False,
                                      current=current["version"], reason="auto_update_off")
    try:
        cand = await asyncio.to_thread(browser_module.find_candidate, ctx,
                                       for_core=params.forCore)
    except ModuleError as exc:
        if exc.code in ("incompatible", "no_module"):
            return BrowserModuleJobResult(started=False, available=False,
                                          current=current["version"], reason=exc.code)
        raise _rpc_error(exc) from exc
    newer = browser_module.module_version_key(cand.version) > browser_module.module_version_key(
        current["version"])
    if not newer:
        return BrowserModuleJobResult(started=False, available=False, current=current["version"],
                                      version=cand.version)
    if params.check:
        return BrowserModuleJobResult(started=False, available=True, current=current["version"],
                                      version=cand.version)
    job_id = start_job(core, want=cand.version, for_core=params.forCore, update_only=True)
    return BrowserModuleJobResult(started=True, jobId=job_id, available=True,
                                  current=current["version"], version=cand.version)


async def module_uninstall_handler(_conn: RpcConnection, _params: Any, core: Core
                            ) -> BrowserModuleUninstallResult:
    if _running(core):
        raise RpcError(errors.BROWSER_MODULE_BUSY, "a browser module job is running")
    ctx = browser_module.service_of(core).context()
    try:
        done = await asyncio.to_thread(browser_module.uninstall, ctx)
    except ModuleError as exc:
        raise _rpc_error(exc) from exc
    return BrowserModuleUninstallResult(removed=done["removed"])


async def module_apparmor_handler(_conn: RpcConnection, _params: Any, core: Core
                           ) -> BrowserModuleApparmorResult:
    ctx = browser_module.service_of(core).context()
    needed = browser_module.apparmor_restricts()
    current = browser_module.read_record(ctx.layout.current)
    try:
        commands = browser_module.root_step_argv()
    except ModuleError:
        commands = []
    base = {"needed": needed, "target": browser_module.APPARMOR_TARGET, "commands": commands}
    if current is None:
        return BrowserModuleApparmorResult(**base, reason="not_installed")
    try:
        profile = await asyncio.to_thread(browser_module.apparmor_profile, ctx.layout, current)
    except ModuleError as exc:
        return BrowserModuleApparmorResult(**base, reason=exc.code)
    return BrowserModuleApparmorResult(needed=needed, **{k: profile[k] for k in (
        "text", "sha256", "target", "commands")})


def _auto_update(core: Core) -> bool:
    module = getattr(getattr(getattr(core, "settings", None), "browser", None), "module", None)
    return bool(getattr(module, "autoUpdate", True))


def register_browser_module_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    dispatcher.register("browser.module.status", module_status_handler)
    dispatcher.register("browser.module.install", module_install_handler)
    dispatcher.register("browser.module.update", module_update_handler)
    dispatcher.register("browser.module.uninstall", module_uninstall_handler)
    dispatcher.register("browser.module.apparmor", module_apparmor_handler)
    return dispatcher


__all__ = [
    "HANDLED_METHODS",
    "register_browser_module_handlers",
    "start_job",
    "wait_job",
]
