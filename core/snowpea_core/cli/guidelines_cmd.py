"""``snowpea guidelines show|edit|path`` — the person's global guidelines (M90 §17.3).

``$SNOWPEA_HOME/AGENTS.md`` is merged before every project's own files in
every session's prompt.  ``show`` and ``edit`` go through the daemon
(``guidelines.get`` / ``guidelines.set``), so a save is checked against the
version that was opened (a stale base is refused, never written over) and
against ``agent.globalGuidelinesMaxChars``; ``path`` only prints where the
file is.

``edit`` opens ``$VISUAL`` / ``$EDITOR`` (else ``vi``) on a temporary copy;
nothing is passed to a shell.  When the save is refused the copy is kept and
its path printed, so no typing is lost.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from snowpea_core.cli.daemon_client import DaemonClient, DaemonError, RpcCallError, ensure_daemon

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_DAEMON = 3

USAGE = "usage: snowpea guidelines show [--json] | edit | path"


def add_parser(sub: argparse._SubParsersAction[Any]) -> None:
    parser = sub.add_parser(
        "guidelines", help="show or edit your global guidelines ($SNOWPEA_HOME/AGENTS.md)"
    )
    actions = parser.add_subparsers(dest="action", metavar="<action>")
    show = actions.add_parser("show", help="print the global guidelines")
    show.add_argument("--json", dest="sub_json", action="store_true", help="emit JSON")
    actions.add_parser("edit", help="edit them in $EDITOR and save through the daemon")
    actions.add_parser("path", help="print where the file is")


def editor_argv(env: dict[str, str] | os._Environ[str] | None = None) -> list[str]:
    """``$VISUAL``, then ``$EDITOR``, then ``vi``, split like a shell would (no shell)."""
    source = os.environ if env is None else env
    chosen = (source.get("VISUAL") or source.get("EDITOR") or "").strip()
    try:
        words = shlex.split(chosen) if chosen else []
    except ValueError:
        words = chosen.split()
    return words or ["vi"]


def _run_editor(path: str) -> int:
    try:
        return subprocess.call([*editor_argv(), path])
    except OSError as exc:
        print(f"snowpea: could not start the editor: {exc}", file=sys.stderr)
        return -1


async def _client(home: Path | None) -> DaemonClient:
    info = await ensure_daemon(home)
    client = DaemonClient(info)
    await client.connect()
    return client


def _summary(result: dict[str, Any]) -> str:
    chars = int(result.get("chars") or 0)
    cap = int(result.get("maxChars") or 0)
    line = f"{result.get('path')} — {chars} / {cap} characters"
    if result.get("overCap"):
        line += " (over the save limit; still loaded whole)"
    if result.get("enabled") is False:
        line += " — off (agent.globalGuidelines is false)"
    if result.get("changedOutside"):
        line += " — changed outside snowpea"
    return line


async def run(
    args: argparse.Namespace,
    home: Path | None,
    *,
    editor: Callable[[str], int] | None = None,
) -> int:
    action = getattr(args, "action", None)
    if action == "path":
        from snowpea_core.config.paths import resolve_home
        from snowpea_core.guidelines import path_for

        print(path_for(resolve_home(home)))
        return EXIT_OK
    if action not in ("show", "edit"):
        print(f"snowpea: {USAGE}", file=sys.stderr)
        return EXIT_USAGE
    try:
        client = await _client(home)
    except DaemonError as exc:
        print(f"snowpea: {exc}", file=sys.stderr)
        return EXIT_NO_DAEMON
    try:
        current = await client.call("guidelines.get", {})
        if action == "show":
            if getattr(args, "sub_json", False) or getattr(args, "json", False):
                print(json.dumps(current, ensure_ascii=False, indent=2))
                return EXIT_OK
            print(_summary(current), file=sys.stderr)
            text = str(current.get("text") or "")
            if text:
                print(text if text.endswith("\n") else text + "\n", end="")
            else:
                print("(no global guidelines yet: snowpea guidelines edit)", file=sys.stderr)
            return EXIT_OK
        return await _edit(client, current, editor or _run_editor)
    except RpcCallError as exc:
        print(f"snowpea: {exc.code}: {exc.message}", file=sys.stderr)
        return EXIT_FAILED
    finally:
        await client.close()


async def _edit(client: DaemonClient, current: dict[str, Any],
                editor: Callable[[str], int]) -> int:
    before = str(current.get("text") or "")
    fd, temp = tempfile.mkstemp(prefix="snowpea-guidelines-", suffix=".md")
    keep = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(before)
        code = editor(temp)
        if code != 0:
            print(f"snowpea: the editor exited with {code}; nothing was saved", file=sys.stderr)
            return EXIT_FAILED
        after = Path(temp).read_text(encoding="utf-8")
        if after == before:
            print("no changes")
            return EXIT_OK
        try:
            saved = await client.call(
                "guidelines.set", {"text": after, "baseSha256": current.get("sha256", "")}
            )
        except RpcCallError as exc:
            keep = True
            if exc.code == "guidelines_stale":
                print("snowpea: the global guidelines changed while you edited them; nothing "
                      f"was saved. Your text is kept in {temp}", file=sys.stderr)
            else:
                print(f"snowpea: {exc.code}: {exc.message}. Your text is kept in {temp}",
                      file=sys.stderr)
            return EXIT_FAILED
        print(f"saved {current.get('path')} ({len(after)} characters, "
              f"{str(saved.get('sha256', ''))[:12]})")
        return EXIT_OK
    finally:
        if not keep:
            with contextlib.suppress(OSError):
                os.unlink(temp)


__all__ = ["add_parser", "editor_argv", "run"]
