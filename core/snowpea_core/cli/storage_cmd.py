"""``snowpea storage stats|compact|vacuum`` — state.db growth control.

Through the daemon (``storage.stats``, ``storage.compact``, ``storage.vacuum``),
so the work happens where the store is open and never under a running turn.
``compact`` and ``vacuum`` only report what they would do unless ``--apply``
is given.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from snowpea_core.cli.daemon_client import DaemonClient, DaemonError, RpcCallError, ensure_daemon

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_DAEMON = 3

USAGE = (
    "usage: snowpea storage stats [--json] | compact [--fragment-days N] "
    "[--subagent-days N] [--apply] [--json] | vacuum [--apply] [--json]"
)


def add_parser(sub: argparse._SubParsersAction[Any]) -> None:
    parser = sub.add_parser("storage", help="state.db size, compaction and VACUUM")
    actions = parser.add_subparsers(dest="action", metavar="<action>")
    stats = actions.add_parser("stats", help="sizes, free space and row counts")
    stats.add_argument("--json", dest="sub_json", action="store_true", help="emit JSON")
    compact = actions.add_parser(
        "compact", help="fold old streaming fragments, compact old subagent sessions"
    )
    compact.add_argument("--fragment-days", type=int, default=None,
                         help="turns finished more than N days ago (default: settings)")
    compact.add_argument("--subagent-days", type=int, default=None,
                         help="subagent sessions closed more than N days ago (default: settings)")
    compact.add_argument("--apply", action="store_true", help="do it (default: report only)")
    compact.add_argument("--json", dest="sub_json", action="store_true", help="emit JSON")
    vacuum = actions.add_parser("vacuum", help="give state.db's free pages back to the disk")
    vacuum.add_argument("--apply", action="store_true", help="do it (default: report only)")
    vacuum.add_argument("--json", dest="sub_json", action="store_true", help="emit JSON")


def _mb(value: Any) -> str:
    return f"{int(value or 0) / 1e6:,.1f} MB"


def _print(action: str, result: dict[str, Any]) -> None:
    if action == "stats":
        print(f"{result['path']}: {_mb(result['dbBytes'])} (+ WAL {_mb(result['walBytes'])}),"
              f" {_mb(result['freeBytes'])} free inside, {_mb(result['diskFreeBytes'])} free"
              " on the disk")
        print(f"{result['sessions']} sessions ({result['subagentSessions']} subagent),"
              f" {result['events']} events, {result['messages']} history rows")
        fragment = result.get("fragmentRetentionDays")
        subagent = result.get("subagentCompactionDays")
        print(f"storage.fragmentRetentionDays: {fragment or 'off'},"
              f" storage.subagentCompactionDays: {subagent or 'off'}")
        return
    if action == "compact":
        verb = "would fold" if result["dryRun"] else "folded"
        print(f"{verb} {result['runs']} fragment runs in {result['sessions']} sessions:"
              f" {result['eventsRemoved']} events ({_mb(result['bytesFreed'])}),"
              f" {result['messagesRemoved']} history rows ({_mb(result['messageBytesFreed'])});"
              f" {result['skippedLive']} open sessions left alone")
        if result["dryRun"]:
            print("nothing changed; run again with --apply")
        else:
            print("the space is reused inside state.db; snowpea storage vacuum returns it")
        return
    if result.get("reason") == "not_enough_disk":
        print(f"not enough disk for VACUUM: needs {_mb(result['neededBytes'])},"
              f" {_mb(result['availableBytes'])} free")
    elif result["ran"]:
        print(f"vacuumed: {_mb(result['dbBytes'])} -> {_mb(result.get('afterBytes'))}"
              f" in {result.get('seconds')} s")
    else:
        print(f"state.db {_mb(result['dbBytes'])}, {_mb(result['freeBytes'])} would be given"
              f" back; needs {_mb(result['neededBytes'])} free, {_mb(result['availableBytes'])}"
              " there; run again with --apply")


async def run(args: argparse.Namespace, home: Path | None) -> int:
    action = getattr(args, "action", None)
    if action not in ("stats", "compact", "vacuum"):
        print(f"snowpea: {USAGE}", file=sys.stderr)
        return EXIT_USAGE
    params: dict[str, Any] = {}
    if action == "compact":
        if args.fragment_days is not None:
            params["fragmentDays"] = args.fragment_days
        if args.subagent_days is not None:
            params["subagentDays"] = args.subagent_days
        params["dryRun"] = not args.apply
    elif action == "vacuum":
        params["dryRun"] = not args.apply
    try:
        info = await ensure_daemon(home)
        client = DaemonClient(info)
        await client.connect()
    except DaemonError as exc:
        print(f"snowpea: {exc}", file=sys.stderr)
        return EXIT_NO_DAEMON
    try:
        result = await client.call(f"storage.{action}", params)
    except RpcCallError as exc:
        print(f"snowpea: {exc.code}: {exc.message}", file=sys.stderr)
        return EXIT_FAILED
    finally:
        await client.close()
    if getattr(args, "sub_json", False) or getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print(action, result)
    return EXIT_OK
