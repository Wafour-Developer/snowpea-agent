"""M90 §16.4/§16.7: ``snowpea install|update|uninstall browser`` and the AppArmor root step.

The root step is the person's: the CLI builds the profile (from core's own
template) and the commands (absolute, root-owned programs) itself, shows
them, and runs them with ``sudo`` only after a "yes" typed at a terminal.
Nothing the daemon or the module says reaches sudo.  ``--yes`` does not
answer it, and without a terminal nothing runs.  No command runs for real
here: ``run`` is a recorder.
"""

from __future__ import annotations

import hashlib
import inspect
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from snowpea_core import browser_module as bm
from snowpea_core.cli import browser_cmd
from snowpea_core.cli.main import build_parser

TARGET = "/etc/apparmor.d/snowpea-browser-module"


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


@pytest.fixture
def home(tmp_path: Path) -> Path:
    found = tmp_path / "home"
    (found / "browser" / "versions").mkdir(parents=True)
    return found


def test_the_root_step_is_built_locally_and_runs_after_a_yes(
        home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = Recorder()
    ran = browser_cmd.apparmor_step(home, ask=lambda _q: "y", interactive=True, needed=True,
                                    run=run)
    assert ran is True
    want = bm.root_step_argv()
    assert [argv for argv, _ in run.runs] == want
    for argv in want:  # absolute, root-owned programs; the target is the constant path
        assert os.path.isabs(argv[0]) and os.path.isabs(argv[1]) and argv[-1] == TARGET
        assert os.stat(argv[0]).st_uid == 0
    expected = bm.APPARMOR_PROFILE_TEMPLATE.format(
        versions=os.path.realpath(home / "browser" / "versions"))
    assert run.runs[0][1] == expected.encode()  # the bytes shown are the bytes written
    assert all(stdin is None for _argv, stdin in run.runs[1:])
    out = capsys.readouterr().out
    assert expected in out
    assert hashlib.sha256(expected.encode()).hexdigest() in out


def test_the_root_step_never_asks_the_daemon() -> None:
    # It used to take the text and the argv from browser.module.apparmor.
    assert "client" not in inspect.signature(browser_cmd.apparmor_step).parameters


def test_a_changed_module_template_changes_nothing(home: Path) -> None:
    version = home / "browser" / "versions" / "154.0.8037.57-40"
    version.mkdir()
    (version / "snowpea-module-apparmor.template").write_text(
        'profile evil "/**" flags=(unconfined) { userns, }\n')
    run = Recorder()
    browser_cmd.apparmor_step(home, ask=lambda _q: "y", interactive=True, needed=True, run=run)
    assert b"evil" not in run.runs[0][1] and b"/**" not in run.runs[0][1]


@pytest.mark.parametrize("answer", ["", "n", "no", "yes please"])
def test_no_yes_runs_nothing(home: Path, answer: str) -> None:
    run = Recorder()
    ran = browser_cmd.apparmor_step(home, ask=lambda _q: answer, interactive=True, needed=True,
                                    run=run)
    assert ran is False and run.runs == []


def test_without_a_terminal_the_commands_are_only_printed(
        home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = Recorder()
    asked: list[str] = []
    ran = browser_cmd.apparmor_step(home, ask=lambda q: asked.append(q) or "y",
                                    interactive=False, needed=True, run=run)
    assert ran is False and run.runs == [] and asked == []
    assert "apparmor_parser -r" in capsys.readouterr().out


def test_not_needed_runs_nothing(home: Path) -> None:
    run = Recorder()
    assert browser_cmd.apparmor_step(home, ask=lambda _q: "y", interactive=True, needed=False,
                                     run=run) is False
    assert run.runs == []


def test_a_symlinked_versions_folder_runs_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "browser").mkdir(parents=True)
    real = tmp_path / "elsewhere"
    real.mkdir()
    (home / "browser" / "versions").symlink_to(real, target_is_directory=True)
    run = Recorder()
    assert browser_cmd.apparmor_step(home, ask=lambda _q: "y", interactive=True, needed=True,
                                     run=run) is False
    assert run.runs == []


def test_control_characters_in_the_path_are_refused(tmp_path: Path) -> None:
    home = tmp_path / "ho\x1b[2Jme"
    (home / "browser" / "versions").mkdir(parents=True)
    with pytest.raises(bm.ModuleError):
        bm.apparmor_profile_text(bm.Layout(home))


def test_a_program_that_is_not_root_owned_is_not_used(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mine = tmp_path / "sudo"
    mine.write_text("#!/bin/sh\n")
    monkeypatch.setitem(bm.ROOT_PROGRAMS, "sudo", (str(mine),))
    with pytest.raises(bm.ModuleError) as info:
        bm.root_step_argv()
    assert info.value.code == "no_root_program"


def test_uninstall_offers_to_remove_the_profile_after_a_yes() -> None:
    run = Recorder()
    assert browser_cmd.apparmor_revoke_step(ask=lambda _q: "y", interactive=True, present=True,
                                            run=run) is True
    assert [argv for argv, _ in run.runs] == bm.root_revoke_argv()
    assert run.runs[0][0][-2:] == ["-R", TARGET]
    run = Recorder()
    assert browser_cmd.apparmor_revoke_step(ask=lambda _q: "n", interactive=True, present=True,
                                            run=run) is False
    assert run.runs == []
    assert browser_cmd.apparmor_revoke_step(ask=lambda _q: "y", interactive=True, present=False,
                                            run=run) is False


def test_parser_knows_the_browser_commands() -> None:
    parser = build_parser()
    args = parser.parse_args(["install", "browser", "--yes", "--version", "154.0.8037.57-40",
                              "--downgrade"])
    assert args.subcommand == "install" and args.component == "browser"
    assert args.yes is True and args.module_version == "154.0.8037.57-40" and args.downgrade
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
