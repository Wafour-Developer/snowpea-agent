"""The shell tool finds the person's own tools and really runs bash."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from snowpea_core.exec import local
from snowpea_core.exec.local import LocalBackend, sanitized_path
from snowpea_core.prompts import environment
from snowpea_core.tools import process as process_tools

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX shells")

needs_bash = pytest.mark.skipif(local.bash_program() is None, reason="no bash here")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "users" / "me"
    (folder / ".local" / "bin").mkdir(parents=True)
    monkeypatch.setattr(local.Path, "home", classmethod(lambda cls: folder))
    yield folder
    local.set_project_roots(None)


def test_home_opened_as_a_project_keeps_the_tools_below_it(home: Path, tmp_path: Path) -> None:
    tools = str(home / ".local" / "bin")
    value = os.pathsep.join([tools, "/usr/bin"])
    elsewhere = tmp_path / "proj"
    for root in (home, home.parent):
        local.set_project_roots(lambda root=root: [str(root)])
        assert sanitized_path(value, elsewhere) == value
    local.set_project_roots(None)
    assert sanitized_path(value, home) == value  # a session in the home folder itself


def test_the_home_folder_itself_is_never_on_the_path(home: Path) -> None:
    value = os.pathsep.join([str(home), "/usr/bin"])
    assert sanitized_path(value, home) == "/usr/bin"


def test_a_project_below_home_is_still_dropped(home: Path) -> None:
    project = home / "work" / "app"
    planted = project / "node_modules" / ".bin"
    planted.mkdir(parents=True)
    local.set_project_roots(lambda: [str(home), str(project)])
    value = os.pathsep.join([str(planted), str(home / ".local" / "bin"), "/usr/bin"])
    assert sanitized_path(value, home) == os.pathsep.join(
        [str(home / ".local" / "bin"), "/usr/bin"]
    )


@needs_bash
async def test_bash_syntax_runs(tmp_path: Path) -> None:
    line = 'a=(one two); [[ ${#a[@]} -eq 2 ]] && time (for i in 1; do echo "ok ${a[1]}"; done)'
    result = await LocalBackend(tmp_path).run(line)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "ok two"


@needs_bash
async def test_an_inherited_bash_env_is_not_sourced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    startup = tmp_path / "startup.sh"
    startup.write_text("echo sourced\n", encoding="utf-8")
    monkeypatch.setenv("BASH_ENV", str(startup))
    result = await LocalBackend(tmp_path).run("echo line")
    assert result.stdout.strip() == "line"


async def test_without_bash_the_line_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(local, "_BASH_PLACES", ())
    assert environment.shell_name("linux", {"SHELL": "/bin/bash"}) == "sh"
    result = await LocalBackend(tmp_path).run("echo plain")
    assert result.stdout.strip() == "plain"


@needs_bash
def test_the_prompt_names_the_shell_that_runs() -> None:
    assert environment.shell_name("linux", {"SHELL": "/usr/bin/fish"}) == "bash"


@pytest.mark.parametrize(("kind", "bash"), [("local", True), ("docker", False), ("ssh", False)])
async def test_a_background_command_uses_the_same_shell(kind: str, bash: bool) -> None:
    seen: list[str] = []

    async def run(script: str, **_kwargs: object) -> SimpleNamespace:
        seen.append(script)
        return SimpleNamespace(stdout="", stderr="stop here", exit_code=1)

    ctx = SimpleNamespace(backend=SimpleNamespace(kind=kind, run=run), session=None)
    await process_tools.launch(ctx, "echo hi")  # type: ignore[arg-type]
    program = local.bash_program() if bash else None
    assert f"nohup {program or 'sh'} -c 'echo hi'" in seen[0]
