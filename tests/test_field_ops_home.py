"""The home a client uses after a drop (field report 2026-12-08).

On a user's PC the real home was elsewhere (``SNOWPEA_HOME``) and the default
``~/.snowpea/daemon.json`` was a dead advert from an old version.  Anything
that fell back to the default home called that dead port.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pytest

from snowpea_core import update as update_mod
from snowpea_core.cli import main as cli_main
from snowpea_core.cli.daemon_client import DaemonInfo


def test_the_tui_gets_the_home_its_daemon_runs_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`snowpea --home X` alone: the TUI's reconnect reads X's advert, not ~/.snowpea's."""
    home = tmp_path / "real home"
    monkeypatch.delenv("SNOWPEA_HOME", raising=False)
    monkeypatch.setattr(cli_main, "resolve_tui_command", lambda: ["tui"])

    async def ensure(_home: Any) -> DaemonInfo:
        return DaemonInfo(port=50473, pid=4404, token="t")

    monkeypatch.setattr(cli_main, "ensure_daemon", ensure)
    seen: dict[str, Any] = {}

    def call(command: list[str], env: dict[str, str]) -> int:
        seen.update(command=command, env=env)
        return 0

    monkeypatch.setattr(cli_main.subprocess, "call", call)
    args = argparse.Namespace(cwd=str(tmp_path), mode=None, inline=False, session=None,
                              start_screen=None)
    assert cli_main.launch_tui(args, str(home)) == 0
    assert seen["env"]["SNOWPEA_HOME"] == str(home.resolve())
    assert seen["env"]["SNOWPEA_TUI_TOKEN"] == "t"


def test_an_updated_core_comes_back_in_the_same_home() -> None:
    home = Path("/srv/snowpea home")
    assert update_mod.relaunch_argv(["--token", "t"], 9, home) == [
        "--token", "t", "--home", str(home), "--port", "9"]
    # A home already named is kept as it is, under either spelling.
    named = ["--state-dir", "/x", "--port", "0"]
    assert update_mod.relaunch_argv(named, 9, home) == ["--state-dir", "/x", "--port", "9"]
    assert update_mod.relaunch_argv(["--home=/y"], 9, home) == ["--home=/y", "--port", "9"]
