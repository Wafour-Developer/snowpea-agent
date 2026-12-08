"""``python -m snowpea_core`` — run the core daemon.

Kept light at import: the frozen entry imports this module for every
``--run-hook`` child too, so the daemon (``server.app_server``) and the
protocol are imported only on the paths that need them.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from snowpea_core import __version__


def build_parser() -> argparse.ArgumentParser:
    from snowpea_core.server.protocol_version import PROTOCOL_VERSION

    parser = argparse.ArgumentParser(
        prog="snowpea-core", description="Run the snowpea core daemon."
    )
    parser.add_argument("--port", type=int, default=0, help="TCP port (0 = pick a free one)")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="address to listen on (default 127.0.0.1; 0.0.0.0 inside a container whose port "
        "is published to the host only; anything else is reachable by other machines)",
    )
    parser.add_argument("--home", default=None, help="override SNOWPEA_HOME")
    parser.add_argument(
        "--state-dir", dest="home", help="alias of --home (IDE contract: snowpea-core --state-dir)"
    )
    parser.add_argument(
        "--token",
        default=None,
        help="use this pre-issued auth token instead of the one in <home>/token (written there)",
    )
    # The protocol lets an app skip an installed core it could not talk to
    # without spawning it (addendum 26).
    parser.add_argument(
        "--version",
        action="version",
        version=f"snowpea-core {__version__} (protocol {PROTOCOL_VERSION})",
    )
    return parser


def run_hook_file(argv: list[str]) -> int:
    """``snowpea-core --run-hook <file.py> [args…]``: run a plugin hook script.

    A frozen (PyInstaller) core has no ``python3`` of its own on PATH, so hook
    commands written as ``${SNOWPEA_PYTHON} hooks/x.py`` expand to this entry.
    The script runs as ``__main__`` with stdin, stdout and exit status intact.
    """
    import runpy

    if not argv:
        print("snowpea-core: --run-hook needs a script path", file=sys.stderr)
        return 2
    script = argv[0]
    sys.argv = [script, *argv[1:]]
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 1)
    return 0


#: Where macOS package managers put the tools the core shells out to (ffmpeg,
#: sox, git, node).  An app started from the Dock or Finder gets launchd's
#: minimal PATH (/usr/bin:/bin:/usr/sbin:/sbin), so the core the desktop app
#: starts could not find the ffmpeg a terminal-started one found, and reported
#: "microphone capture is not available" for the same machine.
MACOS_TOOL_DIRS = ("/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin", "/opt/local/bin")


def extend_macos_path(environ: dict[str, str] | None = None) -> None:
    """Append the Homebrew/MacPorts bin directories to PATH on macOS."""
    if sys.platform != "darwin":
        return
    env = os.environ if environ is None else environ
    parts = [part for part in env.get("PATH", "").split(os.pathsep) if part]
    for folder in MACOS_TOOL_DIRS:
        if folder not in parts and os.path.isdir(folder):
            parts.append(folder)
    env["PATH"] = os.pathsep.join(parts)


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if raw[:2] == ["hook", "report"]:
        # A CLI hook in a snowpea terminal (M37): stdlib only, exits 0 within 2 s.
        from snowpea_core.terminal.integrations.hook_report import main as hook_report_main

        return hook_report_main(raw[2:])
    extend_macos_path()
    if raw[:1] == ["--run-hook"]:
        # Before anything imports the daemon: a hook child stays small.
        return run_hook_file(raw[1:])
    if raw[:1] == ["--stop-unresponsive"]:
        # A client's "force restart" on a wedged daemon: identity-bound, and
        # it refuses unless the daemon is proven to be that home's and silent.
        from snowpea_core.server.stop_unresponsive import main as stop_main

        return stop_main(raw[1:])
    if raw[:1] == ["--terminal-holder"]:
        # A frozen core's terminal holder (M37): ``python -m`` is not available there.
        from snowpea_core.terminal.holder import main as holder_main

        return holder_main()
    if raw[:2] == ["remote", "up"]:
        print(
            '{"event":"error","code":"removed","message":"snowpea remote up was removed in 1.78.0; '
            'connect machines with machine.add / snowpea machine add"}',
            flush=True,
        )
        return 2
    args = build_parser().parse_args(raw)
    if args.home:
        # Everything that resolves the home lazily — the config-write guard in
        # tools/config_guard, and any command the agent shells out to — reads
        # $SNOWPEA_HOME, so ``--home`` has to reach the environment too.
        os.environ["SNOWPEA_HOME"] = str(args.home)
    from snowpea_core import win_detach

    if win_detach.should_detach():
        # Windows + uv trampoline + browser: the daemon must outlive uv's job.
        code = win_detach.run_detached(raw, args.home)
        if code is not None:
            return code
    import asyncio

    from snowpea_core.server.app_server import HOME_LOCKED_EXIT, HomeLocked, run_daemon

    try:
        asyncio.run(run_daemon(port=args.port, home=args.home, token=args.token, host=args.host))
    except HomeLocked as exc:
        print(f"snowpea-core: {exc}", file=sys.stderr)
        return HOME_LOCKED_EXIT
    except KeyboardInterrupt:  # pragma: no cover - interactive
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
