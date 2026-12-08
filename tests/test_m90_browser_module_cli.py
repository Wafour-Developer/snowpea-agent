"""M90 §16.4/§16.7: ``snowpea install|update|uninstall browser`` and the AppArmor root step.

The root step is the person's: the CLI shows the profile and the commands and
runs them with ``sudo`` only after a "yes" typed at a terminal.  ``--yes`` does
not answer it, and without a terminal nothing runs.  No command runs for real
here: ``run`` is a recorder.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from snowpea_core.cli import browser_cmd
from snowpea_core.cli.main import build_parser

PROFILE = 'profile snowpea-browser-module "/home/u/.snowpea/browser/versions/*/chrome" {}\n'
COMMANDS = [["sudo", "tee", "/etc/apparmor.d/snowpea-browser-module"],
            ["sudo", "chmod", "0644", "/etc/apparmor.d/snowpea-browser-module"],
            ["sudo", "apparmor_parser", "-r", "/etc/apparmor.d/snowpea-browser-module"]]


class FakeClient:
    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, method: str, params: dict[str, Any], **_kw: Any) -> Any:
        self.calls.append((method, params))
        return self.answers[method]


class Recorder:
    def __init__(self) -> None:
        self.runs: list[tuple[list[str], Any]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> Any:
        self.runs.append((argv, kwargs.get("input")))
        return SimpleNamespace(returncode=0)


def _client(needed: bool = True, commands: list[list[str]] | None = None) -> FakeClient:
    return FakeClient({"browser.module.apparmor": {
        "needed": needed, "text": PROFILE, "sha256": "ab" * 32,
        "target": "/etc/apparmor.d/snowpea-browser-module",
        "commands": commands if commands is not None else COMMANDS}})


async def test_the_root_step_runs_only_after_a_yes_at_a_terminal(
        capsys: pytest.CaptureFixture[str]) -> None:
    run = Recorder()
    ran = await browser_cmd.apparmor_step(_client(), ask=lambda _q: "y", interactive=True, run=run)
    assert ran is True
    assert [argv for argv, _ in run.runs] == COMMANDS
    assert run.runs[0][1] == PROFILE.encode()  # the text shown is what is written
    assert all(stdin is None for _argv, stdin in run.runs[1:])
    out = capsys.readouterr().out
    assert PROFILE.strip() in out and "/etc/apparmor.d/snowpea-browser-module" in out


@pytest.mark.parametrize("answer", ["", "n", "no", "yes please"])
async def test_no_yes_runs_nothing(answer: str) -> None:
    run = Recorder()
    ran = await browser_cmd.apparmor_step(_client(), ask=lambda _q: answer, interactive=True,
                                          run=run)
    assert ran is False and run.runs == []


async def test_without_a_terminal_the_commands_are_only_printed(
        capsys: pytest.CaptureFixture[str]) -> None:
    run = Recorder()
    asked: list[str] = []
    ran = await browser_cmd.apparmor_step(
        _client(), ask=lambda q: asked.append(q) or "y", interactive=False, run=run)
    assert ran is False and run.runs == [] and asked == []
    assert "sudo apparmor_parser -r" in capsys.readouterr().out


async def test_not_needed_runs_nothing() -> None:
    run = Recorder()
    assert await browser_cmd.apparmor_step(_client(needed=False), ask=lambda _q: "y",
                                           interactive=True, run=run) is False
    assert run.runs == []


async def test_a_command_that_is_not_sudo_is_refused() -> None:
    run = Recorder()
    odd = [["sh", "-c", "anything"]]
    assert await browser_cmd.apparmor_step(_client(commands=odd), ask=lambda _q: "y",
                                           interactive=True, run=run) is False
    assert run.runs == []


def test_parser_knows_the_browser_commands() -> None:
    parser = build_parser()
    args = parser.parse_args(["install", "browser", "--yes", "--version", "154.0.8037.57-40"])
    assert args.subcommand == "install" and args.component == "browser"
    assert args.yes is True and args.module_version == "154.0.8037.57-40"
    args = parser.parse_args(["update", "browser", "--check"])
    assert args.component == "browser" and args.check_only is True
    args = parser.parse_args(["update", "--check"])
    assert args.component is None
    args = parser.parse_args(["uninstall", "browser", "--yes"])
    assert args.subcommand == "uninstall" and args.yes is True
    with pytest.raises(SystemExit):
        parser.parse_args(["install", "something-else"])


async def test_after_core_update_stages_for_the_new_core() -> None:
    client = FakeClient({
        "browser.module.status": {"installed": {"version": "154.0.8037.57-40"}},
        "browser.module.update": {"started": False, "available": False,
                                  "current": "154.0.8037.57-40"},
    })
    await browser_cmd.after_core_update(client, new_core="0.2.112", check=False, as_json=False)
    assert client.calls[-1] == ("browser.module.update",
                                {"check": False, "auto": True, "forCore": "0.2.112"})


async def test_after_core_update_does_nothing_without_a_module() -> None:
    client = FakeClient({"browser.module.status": {"compatible": False}})
    await browser_cmd.after_core_update(client, new_core="0.2.112", check=False, as_json=False)
    assert [m for m, _ in client.calls] == ["browser.module.status"]
