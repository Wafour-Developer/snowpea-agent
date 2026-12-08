"""``snowpea install|update|uninstall browser`` — the headless browser module (M90 §16.4).

Everything goes through the daemon (``browser.module.*``), as ``snowpea
update`` does, so the desktop app, the TUI and the CLI share one code path and
one lock.  The CLI only asks, prints and waits for ``browser.module.progress``.

The Linux AppArmor step (§16.7) is the one thing that needs root.  Core never
runs it: after an install whose sandbox is ``none`` on a machine whose
AppArmor restricts user namespaces, the CLI shows the exact profile text and
the exact commands, and runs them with ``sudo`` only when the person at this
terminal says yes (``--yes`` does not answer that question; without a
terminal the commands are only printed).  ``sudo`` asks for the person's own
password on this terminal, so nobody but the local person can complete it.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from snowpea_core.cli.daemon_client import DaemonClient, DaemonError, RpcCallError, ensure_daemon

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_DAEMON = 3

JOB_TIMEOUT_SEC = 1800.0
Ask = Callable[[str], str]


def _fail(message: str, code: int) -> int:
    print(f"snowpea: {message}", file=sys.stderr)
    return code


def _mb(size: Any) -> str:
    return f"{int(size) / 1_000_000:.0f} MB" if isinstance(size, int) and size > 0 else "? MB"


async def _connect(home: Path | str | None) -> DaemonClient:
    info = await ensure_daemon(home)
    client = DaemonClient(info)
    await client.connect()
    return client


async def wait_job(client: DaemonClient, job_id: str, *, as_json: bool = False,
                   timeout: float = JOB_TIMEOUT_SEC) -> dict[str, Any]:
    """Follow ``browser.module.progress`` for ``job_id`` until done or failed."""

    async def listen() -> dict[str, Any]:
        last = ""
        async for frame in client.notifications():
            if frame.get("method") != "browser.module.progress":
                continue
            params = frame.get("params") or {}
            if params.get("jobId") != job_id:
                continue
            phase = str(params.get("phase") or "")
            if phase in ("done", "failed"):
                if not as_json and last:
                    print()
                return dict(params)
            if as_json:
                continue
            total, done = int(params.get("total") or 0), int(params.get("done") or 0)
            line = f"  {phase}: {done * 100 // total}%" if phase == "download" and total else \
                f"  {phase}"
            if line != last:
                print(f"\r{line}   ", end="", flush=True)
                last = line
        return {"phase": "failed", "error": "the daemon closed the connection"}

    try:
        return await asyncio.wait_for(listen(), timeout=timeout)
    except TimeoutError:
        return {"phase": "failed", "error": f"no answer within {timeout:.0f}s"}


def _describe(done: dict[str, Any]) -> str:
    result = done.get("result")
    version = done.get("version")
    return {
        "installed": f"snowpea browser module {version} installed",
        "already": f"snowpea browser module {version} is already installed",
        "pending_restart_of_browser": (
            f"snowpea browser module {version} is ready; it is used once the running "
            "snowpea browser processes stop"
        ),
        "staged": f"snowpea browser module {version} is staged for the next snowpea start",
        "current": f"snowpea browser module {version} is up to date",
    }.get(str(result), f"browser module: {result} {version or ''}".strip())


def _confirmed(ask: Ask, interactive: bool | None, question: str) -> bool:
    if interactive is None:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not interactive:
        print("Run them yourself in a terminal.")
        return False
    return ask(question).strip().lower() in ("y", "yes")


def _run_all(commands: list[list[str]], run: Callable[..., Any], stdin: bytes | None) -> bool:
    for index, command in enumerate(commands):
        done = run(command, input=stdin if index == 0 else None,
                   stdout=subprocess.DEVNULL, check=False)
        if getattr(done, "returncode", 1) != 0:
            print(f"`{' '.join(command)}` failed ({getattr(done, 'returncode', '?')})")
            return False
    return True


def apparmor_step(home: Path | str | None, *, ask: Ask = input,
                  interactive: bool | None = None, needed: bool | None = None,
                  run: Callable[..., Any] = subprocess.run,
                  commands: Callable[[], list[list[str]]] | None = None) -> bool:
    """Show the profile and, after a yes at this terminal, run the root step.

    Everything privileged is built HERE, in the CLI process: the profile from
    core's own template and the resolved versions folder of this home, the
    commands from absolute, root-owned programs.  Nothing the daemon (or the
    module) says reaches sudo.  The bytes shown are the bytes piped to tee.
    Returns True when the commands ran.  Never runs anything without a terminal.
    """
    from snowpea_core import browser_module as bm
    from snowpea_core.config.paths import resolve_home

    if needed is None:
        needed = bm.apparmor_restricts()
    if not needed:
        return False
    try:
        text = bm.apparmor_profile_text(bm.Layout(Path(resolve_home(home))))
        argv = (commands or bm.root_step_argv)()
    except bm.ModuleError as exc:
        print(f"AppArmor profile not available: {exc}")
        return False
    data = text.encode("utf-8")
    print("This Linux restricts unprivileged user namespaces through AppArmor, so the")
    print("module's sandbox needs a one-time AppArmor profile (root). The profile:")
    print("-" * 72)
    print(text, end="")
    print("-" * 72)
    print(f"sha256 {hashlib.sha256(data).hexdigest()}  ->  {bm.APPARMOR_TARGET}")
    print("Commands (the profile text above goes to the first one's input):")
    for command in argv:
        print("  " + " ".join(command))
    print("The profile lets programs named `chrome` in that folder use user namespaces;")
    print("`snowpea uninstall browser` offers to remove it.")
    if not _confirmed(ask, interactive, "Run these commands with sudo now? [y/N] "):
        print("Skipped. Without it the module is not used; agents use Chromium instead.")
        return False
    return _run_all(argv, run, data)


def apparmor_revoke_step(*, ask: Ask = input, interactive: bool | None = None,
                         present: bool | None = None,
                         run: Callable[..., Any] = subprocess.run,
                         commands: Callable[[], list[list[str]]] | None = None) -> bool:
    """Offer to remove the AppArmor profile (uninstall); the same rules as installing it."""
    from snowpea_core import browser_module as bm

    if present is None:
        present = bm.apparmor_installed()
    if not present:
        return False
    try:
        argv = (commands or bm.root_revoke_argv)()
    except bm.ModuleError as exc:
        print(f"AppArmor profile not removed: {exc}")
        return False
    print(f"The AppArmor profile {bm.APPARMOR_TARGET} is still installed. To remove it:")
    for command in argv:
        print("  " + " ".join(command))
    if not _confirmed(ask, interactive, "Remove it with sudo now? [y/N] "):
        print("Kept.")
        return False
    return _run_all(argv, run, None)


async def install(home: Path | str | None, *, version: str | None, yes: bool, as_json: bool,
                  ask: Ask = input, downgrade: bool = False) -> int:
    try:
        client = await _connect(home)
    except DaemonError as exc:
        return _fail(str(exc), EXIT_NO_DAEMON)
    try:
        status = await client.call("browser.module.status", {})
        installed = (status.get("installed") or {}).get("version")
        if not yes and not as_json and not installed:
            latest = status.get("latest") or {}
            size = f" (about {_mb(latest.get('size'))})" if latest.get("size") else ""
            print(f"This downloads the headless snowpea browser module{size} from "
                  "browser.snowpea.ai into ~/.snowpea/browser.")
            if ask("Download and install? [Y/n] ").strip().lower() not in ("", "y", "yes"):
                print("cancelled")
                return EXIT_OK
        params: dict[str, Any] = {"version": version} if version else {}
        if downgrade:
            if not version:
                return _fail("--downgrade needs --version", EXIT_USAGE)
            params["downgrade"] = True
        started = await client.call("browser.module.install", params)
        done = await wait_job(client, str(started.get("jobId")), as_json=as_json)
        if as_json:
            print(json.dumps(done, indent=2, sort_keys=True))
        if done.get("phase") != "done":
            return _fail(f"browser module install failed: {done.get('error')}"
                         + (f" ({done.get('reason')})" if done.get("reason") else ""),
                         EXIT_FAILED)
        if not as_json:
            print(_describe(done))
        if done.get("sandbox") == "none" and not as_json and apparmor_step(home, ask=ask):
            again = await client.call("browser.module.install", params)
            recheck = await wait_job(client, str(again.get("jobId")))
            print(f"sandbox now: {recheck.get('sandbox')}")
        return EXIT_OK
    except RpcCallError as exc:
        return _fail(f"browser module install failed ({exc.code}): {exc.message}", EXIT_FAILED)
    finally:
        await client.close()


async def update(home: Path | str | None, *, check: bool, as_json: bool) -> int:
    try:
        client = await _connect(home)
    except DaemonError as exc:
        return _fail(str(exc), EXIT_NO_DAEMON)
    try:
        try:
            answer = await client.call("browser.module.update", {"check": check})
        except RpcCallError as exc:
            if exc.code == "not_found":
                return _fail("no browser module is installed; run `snowpea install browser`",
                             EXIT_USAGE)
            raise
        if check or not answer.get("started"):
            if as_json:
                print(json.dumps(answer, indent=2, sort_keys=True))
            else:
                print(module_update_line(answer))
            return EXIT_OK
        done = await wait_job(client, str(answer.get("jobId")), as_json=as_json)
        if as_json:
            print(json.dumps(done, indent=2, sort_keys=True))
        if done.get("phase") != "done":
            return _fail(f"browser module update failed: {done.get('error')}", EXIT_FAILED)
        if not as_json:
            print(_describe(done))
        return EXIT_OK
    except RpcCallError as exc:
        return _fail(f"browser module update failed ({exc.code}): {exc.message}", EXIT_FAILED)
    finally:
        await client.close()


def module_update_line(answer: dict[str, Any]) -> str:
    current = answer.get("current")
    if answer.get("available"):
        return f"snowpea browser module {current} — update available: {answer.get('version')}"
    if answer.get("reason") == "auto_update_off":
        return f"snowpea browser module {current} — automatic updates are off"
    if answer.get("reason"):
        return f"snowpea browser module {current} — {answer['reason'].replace('_', ' ')}"
    return f"snowpea browser module {current} is up to date."


async def uninstall(home: Path | str | None, *, yes: bool, ask: Ask = input) -> int:
    try:
        client = await _connect(home)
    except DaemonError as exc:
        return _fail(str(exc), EXIT_NO_DAEMON)
    try:
        status = await client.call("browser.module.status", {})
        installed = (status.get("installed") or {}).get("version")
        if not installed:
            print("no browser module is installed")
            return EXIT_OK
        if not yes and ask(f"Remove the snowpea browser module {installed}? [y/N] "
                           ).strip().lower() not in ("y", "yes"):
            print("cancelled")
            return EXIT_OK
        try:
            done = await client.call("browser.module.uninstall", {})
        except RpcCallError as exc:
            if exc.code == "browser_module_busy":
                return _fail("a snowpea browser process is running; stop it first "
                             "(it stops by itself when idle)", EXIT_FAILED)
            raise
        print("removed: " + (", ".join(done.get("removed") or []) or "nothing"))
        apparmor_revoke_step(ask=ask)
        print("Browser profiles (logins) are kept; reset Jarvis's with "
              "jarvis.browser.resetProfile.")
        return EXIT_OK
    except RpcCallError as exc:
        return _fail(f"browser module uninstall failed ({exc.code}): {exc.message}", EXIT_FAILED)
    finally:
        await client.close()


async def after_core_update(client: DaemonClient, *, new_core: str | None, check: bool,
                            as_json: bool) -> None:
    """Plain ``snowpea update`` (Q10): the installed module follows the core.

    ``new_core``: the core version just installed (the module is staged for it
    and switches at the next start); ``None`` when core did not change.
    Never fails the core update: a module problem is printed only.
    """
    try:
        status = await client.call("browser.module.status", {})
    except RpcCallError:
        return  # an older daemon without the module
    if not (status.get("installed") or {}).get("version"):
        return
    params: dict[str, Any] = {"check": check, "auto": True}
    if new_core:
        params["forCore"] = new_core
    try:
        answer = await client.call("browser.module.update", params)
    except RpcCallError as exc:
        print(f"browser module: not updated ({exc.code}: {exc.message})")
        return
    if check or not answer.get("started"):
        if not as_json:
            print(module_update_line(answer))
        return
    done = await wait_job(client, str(answer.get("jobId")), as_json=as_json)
    if done.get("phase") != "done":
        print(f"browser module: not updated ({done.get('error')})")
    elif not as_json:
        print(_describe(done))


def add_parsers(sub: argparse._SubParsersAction[Any]) -> None:
    install_parser = sub.add_parser("install", help="install a snowpea component (browser)")
    install_parser.add_argument("component", choices=["browser"],
                                help="browser: the headless snowpea browser module")
    install_parser.add_argument("--version", dest="module_version", default=None,
                                help="this module version (if it fits this core)")
    install_parser.add_argument("--downgrade", action="store_true",
                                help="with --version: allow an older or rolled-back version")
    install_parser.add_argument("--yes", action="store_true", help="download without asking")
    install_parser.add_argument("--json", dest="sub_json", action="store_true", help="emit JSON")
    uninstall_parser = sub.add_parser("uninstall", help="remove a snowpea component (browser)")
    uninstall_parser.add_argument("component", choices=["browser"])
    uninstall_parser.add_argument("--yes", action="store_true", help="remove without asking")


__all__ = [
    "add_parsers",
    "after_core_update",
    "apparmor_revoke_step",
    "apparmor_step",
    "install",
    "module_update_line",
    "uninstall",
    "update",
]
