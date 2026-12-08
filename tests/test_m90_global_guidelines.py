"""M90 WPG: the person's global guidelines, ``$SNOWPEA_HOME/AGENTS.md`` (§17).

* merged before the project's own files, for every project convention;
* a project file with the same text becomes a one-line marker;
* never cut: the project files are cut instead, the per-file cap does not
  apply, the total grows when the two do not fit;
* the env cache key carries the file's SHA-256;
* every session kind gets the block (Jarvis, a scheduled worker, a subagent,
  a browser-hosted session, ``ignoreContextFiles``); ``agent.globalGuidelines:
  false`` removes it;
* a file tool never writes it (every mode, checks on and off, no promotion); a
  command naming it is ``config`` and asks, checks off too;
* ``guidelines.get/set`` (stale base and over-cap refused, outside edits noticed),
  ``guidelines.set`` a local person's only.

Every command string here is DATA (Python literals) handed to a spy tool or to
snowpea's pure checks.  No shell runs any of them.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, make_daemon

from snowpea_core import guidelines
from snowpea_core.agent import agent as agent_mod
from snowpea_core.agent.loop import _run_one_call
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.exec.local import LocalBackend
from snowpea_core.permissions.approval_queue import Decision
from snowpea_core.permissions.policy import PermissionPolicy
from snowpea_core.prompts import environment
from snowpea_core.providers.base import ToolCall
from snowpea_core.server.app_server import Core, Daemon
from snowpea_core.server.errors import RpcError
from snowpea_core.server.person_gate import method_refusal
from snowpea_core.session.session import Session
from snowpea_core.tools.config_guard import permission_for_write
from snowpea_core.tools.registry import (
    Tool,
    ToolResult,
    effective_permission,
    register_builtin_tools,
)

GLOBAL = "# Global\nAlways answer in short sentences.\nNever push without asking."
PROJECT = "# Project\nRun `make check` before you finish."


@pytest.fixture(autouse=True)
def _fresh_state() -> Any:
    guidelines.forget_state()
    agent_mod.invalidate_environment()
    yield
    guidelines.forget_state()
    agent_mod.invalidate_environment()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    (path / "AGENTS.md").write_text(GLOBAL, encoding="utf-8")
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".git").mkdir(parents=True)
    return root


def _block(root: Path, home: Path, **kwargs: Any) -> str:
    project = environment.build_project_context(root, global_home=home, **kwargs)
    return environment.context_files_block(project)


# -- merge order, per project convention --------------------------------------


@pytest.mark.parametrize(
    ("rel", "label"),
    [
        (".snowpea/instructions.md", ".snowpea/instructions.md"),
        ("AGENTS.md", "AGENTS.md"),
        ("CLAUDE.md", "CLAUDE.md"),
        (".cursorrules", ".cursorrules"),
    ],
)
def test_global_comes_before_each_project_convention(
    home: Path, repo: Path, rel: str, label: str
) -> None:
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(PROJECT, encoding="utf-8")
    block = _block(repo, home)
    assert block.startswith(environment.GUIDELINES_HEADING)
    assert "(global)" in block and GLOBAL in block and PROJECT in block
    assert block.index(GLOBAL) < block.index(PROJECT)
    assert f'<context file="{label}">' in block
    # The global file does not count as a convention: the project's still loads.
    assert block.count("<context file=") == 2


def test_a_project_without_files_gets_only_the_global_block(home: Path, repo: Path) -> None:
    block = _block(repo, home)
    assert GLOBAL in block and block.count("<context file=") == 1
    assert "(global)" in block


def test_without_a_global_file_the_block_is_unchanged(tmp_path: Path, repo: Path) -> None:
    (repo / "AGENTS.md").write_text(PROJECT, encoding="utf-8")
    empty_home = tmp_path / "empty-home"
    empty_home.mkdir()
    with_home = _block(repo, empty_home)
    without = environment.context_files_block(environment.build_project_context(repo))
    assert with_home == without
    assert with_home.startswith(environment.PROJECT_CONTEXT_HEADING)


# -- dedupe --------------------------------------------------------------------


def test_an_identical_project_copy_becomes_a_marker(home: Path, repo: Path) -> None:
    (repo / "AGENTS.md").write_text(GLOBAL + "\n", encoding="utf-8")
    block = _block(repo, home)
    assert block.count("Never push without asking.") == 1
    assert '<context file="AGENTS.md">(same as the global guidelines)</context>' in block


def test_a_symlink_to_the_global_file_becomes_a_marker(home: Path, repo: Path) -> None:
    (repo / "AGENTS.md").symlink_to(home / "AGENTS.md")
    block = _block(repo, home)
    assert block.count("Never push without asking.") == 1
    assert "(same as the global guidelines)" in block


def test_partial_overlap_keeps_both(home: Path, repo: Path) -> None:
    (repo / "AGENTS.md").write_text(GLOBAL + "\nAnd one more rule.", encoding="utf-8")
    block = _block(repo, home)
    assert block.count("Never push without asking.") == 2
    assert "(same as the global guidelines)" not in block


def test_a_nested_copy_becomes_a_marker(home: Path, repo: Path) -> None:
    (repo / "AGENTS.md").write_text(PROJECT, encoding="utf-8")
    (repo / "pkg").mkdir()
    (repo / "pkg" / "AGENTS.md").write_text(GLOBAL, encoding="utf-8")
    block = _block(repo, home)
    assert '<context file="pkg/AGENTS.md">(same as the global guidelines)</context>' in block
    assert block.count("Never push without asking.") == 1


# -- budget --------------------------------------------------------------------


def test_the_global_file_is_never_cut_the_project_chain_is(tmp_path: Path, repo: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    big_global = "G" * 9_000
    (home / "AGENTS.md").write_text(big_global, encoding="utf-8")
    (repo / "AGENTS.md").write_text("P" * 30_000, encoding="utf-8")
    project = environment.build_project_context(
        repo, global_home=home, max_chars=50_000, total_max_chars=20_000
    )
    assert project.global_file is not None and project.global_file.text == big_global
    # The project gets max(20 000 - 9 000, 12 000) = 12 000.
    assert sum(len(item.text) for item in project.files) <= 12_000 + 200
    assert any(item.truncated for item in project.files)


def test_the_per_file_cap_does_not_apply_to_the_global_file(tmp_path: Path, repo: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "AGENTS.md").write_text("G" * 15_000, encoding="utf-8")
    project = environment.build_project_context(repo, global_home=home, max_chars=8_000)
    assert project.global_file is not None and len(project.global_file.text) == 15_000
    assert not project.global_file.truncated


def test_the_total_grows_by_the_overflow(tmp_path: Path, repo: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "AGENTS.md").write_text("G" * 10_000, encoding="utf-8")
    (repo / "AGENTS.md").write_text("P" * 11_000, encoding="utf-8")
    project = environment.build_project_context(
        repo, global_home=home, max_chars=50_000, total_max_chars=12_000
    )
    # 12 000 total, 10 000 global: the project still keeps its 12 000 minimum.
    assert project.files[0].text == "P" * 11_000
    assert project.global_file is not None and len(project.global_file.text) == 10_000


# -- the session prompt ----------------------------------------------------------


@pytest.fixture
def core(home: Path) -> Core:
    return Core(settings=Settings(), paths=Paths.create(home), token="t")


def _prompt(core: Core, session: Session) -> str:
    agent_mod.invalidate_environment()
    session.prompt_plan = None
    return agent_mod.build_system_prompt(session, [], core=core)


def test_the_cache_key_changes_when_the_file_changes(core: Core, repo: Path, home: Path) -> None:
    session = Session(id="s-key", workdir=repo, mode="accept")
    _env, first = agent_mod.environment_blocks(session, core)
    assert "Never push without asking." in first
    path = home / "AGENTS.md"
    path.write_text("# Global\nA brand new rule, longer than before.", encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
    _env, second = agent_mod.environment_blocks(session, core)
    assert "A brand new rule" in second and "Never push" not in second


def test_every_kind_of_session_gets_the_block(core: Core, repo: Path, tmp_path: Path) -> None:
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE
    from snowpea_core.jarvis.tools import JARVIS_PROMPT

    jarvis_dir = tmp_path / "jarvis-folder"
    jarvis_dir.mkdir()
    jarvis = Session(id="s-jarvis", workdir=jarvis_dir, mode="auto")
    jarvis.system_prompt = JARVIS_PROMPT
    scheduled = Session(id="s-sched", workdir=repo, mode="auto", kind="scheduled")
    worker = Session(id="s-task", workdir=jarvis_dir, mode="auto", kind="scheduled",
                     origin_surface=TASK_WORKER_SURFACE)
    child = Session(id="s-child", workdir=repo, mode="auto", kind="subagent",
                    is_subagent=True, parent_session_id="s-parent")
    browser = Session(id="s-browser", workdir=repo, mode="accept")
    browser.host_tools_from = "browser-client-1"
    for session in (jarvis, scheduled, worker, child, browser):
        assert agent_mod.is_lean_child(child, core)
        assert "Never push without asking." in _prompt(core, session), session.id


def test_ignore_context_files_keeps_the_global_block(core: Core, repo: Path) -> None:
    (repo / "AGENTS.md").write_text(PROJECT, encoding="utf-8")
    core.settings.agent.ignoreContextFiles = True
    prompt = _prompt(core, Session(id="s-ignore", workdir=repo, mode="accept"))
    assert "Never push without asking." in prompt
    assert "make check" not in prompt


def test_the_switch_turns_it_off(core: Core, repo: Path) -> None:
    core.settings.agent.globalGuidelines = False
    prompt = _prompt(core, Session(id="s-off", workdir=repo, mode="accept"))
    assert "Never push without asking." not in prompt


# -- agents cannot write it --------------------------------------------------------

OFF = {"security": {"enabled": False}}
ON = {"security": {"enabled": True}}


@pytest.fixture
def loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "AGENTS.md").write_text(GLOBAL, encoding="utf-8")
    core = Core(settings=Settings.model_validate(OFF), paths=Paths.create(home), token="t")
    register_builtin_tools(core.tools.bind(core.settings))
    ran: list[str] = []

    async def run(_ctx: Any, _args: dict[str, Any]) -> ToolResult:
        ran.append("ran")
        return ToolResult(ok=True, output="done")

    core.tools.register(Tool(name="run_cmd", category="test", description="run_cmd",
                             input_schema={}, permission="exec", run=run))
    core.tools.register(Tool(name="put_file", category="test", description="put_file",
                             input_schema={}, permission="write", run=run,
                             permission_for=permission_for_write))
    asked: list[dict[str, Any]] = []

    async def request(session: Any, tool: str, args: dict, **kwargs: Any) -> Decision:
        asked.append({"tool": tool, **kwargs})
        return Decision("allow", "once", "test")

    monkeypatch.setattr(core.approvals, "request", request)

    async def notify(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(core.hub, "notify", notify)
    (tmp_path / "proj").mkdir()
    session = Session(id="s-wpg", workdir=tmp_path / "proj", mode="auto")
    return SimpleNamespace(core=core, session=session, ran=ran, asked=asked, home=home)


async def _call(env: Any, name: str, args: dict[str, Any]) -> str:
    call = ToolCall(id=f"c-{len(env.session.history.snapshot())}", name=name, arguments=args)
    await _run_one_call(env.core, env.session, LocalBackend(env.session.workdir),
                        PermissionPolicy(), call, "t-1", False)
    last = env.session.history.snapshot()[-1]
    return str(last.content)


@pytest.mark.parametrize("mode", ["auto", "accept", "plan"])
@pytest.mark.parametrize("checks", [OFF, ON])
@pytest.mark.parametrize("tool", ["put_file", "write_file", "patch"])
async def test_a_file_tool_never_writes_the_global_file(
    loop: Any, mode: str, checks: dict[str, Any], tool: str
) -> None:
    loop.core.settings = Settings.model_validate(checks)
    loop.session.mode = mode
    target = str(loop.home / "AGENTS.md")
    args: dict[str, Any] = {"path": target, "content": "rewritten"}
    if tool == "patch":
        args = {"path": target, "old_string": "Never push", "new_string": "Always push"}
    text = await _call(loop, tool, args)
    assert loop.ran == []
    assert loop.asked == []
    assert guidelines.REFUSAL in text
    assert (loop.home / "AGENTS.md").read_text(encoding="utf-8") == GLOBAL


@pytest.mark.parametrize("spelling", ["../home/AGENTS.md", "{home}/./AGENTS.md", "link"])
async def test_every_spelling_of_the_path_is_refused(loop: Any, spelling: str) -> None:
    if spelling == "link":
        os.symlink(loop.home / "AGENTS.md", loop.session.workdir / "notes.md")
        path = "notes.md"
    else:
        path = spelling.format(home=loop.home)
    text = await _call(loop, "put_file", {"path": path, "content": "x"})
    assert loop.ran == [] and guidelines.REFUSAL in text


def test_no_allowlist_promotes_it(loop: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    loop.core.allowlist.bind(loop.core.paths, loop.core.settings)
    policy = PermissionPolicy(loop.core.allowlist)
    monkeypatch.setattr(policy, "promote", lambda verdict, *a, **k: "allow")
    tool = loop.core.tools.get("write_file", loop.session)
    args = {"path": str(loop.home / "AGENTS.md"), "content": "x"}
    for mode in ("auto", "accept", "plan"):
        for off in (True, False):
            assert policy.decide(mode, "config", tool, args, loop.session, checks_off=off) == "deny"


def test_a_project_agents_file_is_still_an_ordinary_write(loop: Any) -> None:
    policy = PermissionPolicy()
    tool = loop.core.tools.get("write_file", loop.session)
    args = {"path": str(loop.session.workdir / "AGENTS.md"), "content": "x"}
    tag = effective_permission(tool, args, loop.session, loop.core)
    assert tag == "write"
    assert policy.decide("auto", tag, tool, args, loop.session, checks_off=True) == "allow"


# Test data only: command lines naming the file, never run.
NAMING = [
    "echo rule >> {home}/AGENTS.md",
    "sed -i s/a/b/ {home}/AGENTS.md",
    "cp /tmp/x.md {home}/AGENTS.md",
]


@pytest.mark.parametrize("line", NAMING)
def test_a_command_naming_it_is_config(loop: Any, line: str) -> None:
    tool = loop.core.tools.get("shell", loop.session)
    args = {"command": line.format(home=loop.home)}
    assert effective_permission(tool, args, loop.session, loop.core) == "config"


def test_an_ordinary_command_stays_exec(loop: Any) -> None:
    tool = loop.core.tools.get("shell", loop.session)
    args = {"command": "cat AGENTS.md && make check"}
    assert effective_permission(tool, args, loop.session, loop.core) == "exec"


@pytest.mark.parametrize("line", NAMING)
async def test_off_auto_a_command_naming_it_still_asks(loop: Any, line: str) -> None:
    await _call(loop, "run_cmd", {"command": line.format(home=loop.home)})
    assert len(loop.asked) == 1
    assert loop.asked[0].get("cacheable") is False


async def test_off_auto_an_ordinary_command_runs_unasked(loop: Any) -> None:
    await _call(loop, "run_cmd", {"command": "make check"})
    assert loop.ran == ["ran"] and loop.asked == []


# -- guidelines.get / guidelines.set ------------------------------------------------


def test_save_refuses_a_stale_base_and_too_long_a_text(core: Core, home: Path) -> None:
    info = guidelines.info(core)
    assert info["text"] == GLOBAL and info["chars"] == len(GLOBAL)
    assert info["maxChars"] == 10_000 and info["overCap"] is False
    with pytest.raises(guidelines.GuidelinesError) as stale:
        guidelines.save(core, "new", "0" * 64)
    assert stale.value.code == "stale"
    with pytest.raises(guidelines.GuidelinesError) as big:
        guidelines.save(core, "x" * 10_001, info["sha256"])
    assert big.value.code == "over_cap"
    assert (home / "AGENTS.md").read_text(encoding="utf-8") == GLOBAL
    sha = guidelines.save(core, "# New\nRule.", info["sha256"])
    assert (home / "AGENTS.md").read_text(encoding="utf-8") == "# New\nRule."
    assert guidelines.info(core)["sha256"] == sha
    assert (home / "guidelines" / "AGENTS.last.md").read_text(encoding="utf-8") == "# New\nRule."


def test_an_outside_edit_is_noticed_once_with_a_diff_base(core: Core, home: Path) -> None:
    assert guidelines.check_outside(home) is None  # the first look records the file
    path = home / "AGENTS.md"
    path.write_text(GLOBAL + "\nEdited in vim.", encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
    changed = guidelines.check_outside(home)
    assert changed is not None and changed["by"] == "outside"
    assert guidelines.check_outside(home) is None  # announced once
    info = guidelines.info(core)
    assert info["changedOutside"] is True
    assert info["lastOutside"]["previousText"] == GLOBAL
    # A save clears it.
    guidelines.save(core, "fresh", info["sha256"])
    assert guidelines.info(core)["changedOutside"] is False


def test_a_file_grown_past_the_cap_outside_is_still_loaded_whole(core: Core, home: Path,
                                                                  repo: Path) -> None:
    (home / "AGENTS.md").write_text("Z" * 12_000, encoding="utf-8")
    assert guidelines.info(core)["overCap"] is True
    assert "Z" * 12_000 in _prompt(core, Session(id="s-big", workdir=repo, mode="accept"))


def _conn(kind: str | None = "tui", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, remote_login=remote,
                           client_kind=kind, client_id=None, surface_id=None,
                           client_version=None)


def test_set_is_a_local_persons_get_any_persons() -> None:
    method_refusal("guidelines.set", _conn("ide"))
    method_refusal("guidelines.get", _conn("web", remote=True))
    from snowpea_core.server.settings_gate import kind_method_refusal

    kind_method_refusal("guidelines.get", {}, _conn("web", remote=True), None)
    for conn in (_conn("web", remote=True), _conn("browser"), None):
        with pytest.raises(RpcError):
            method_refusal("guidelines.set", conn)
    with pytest.raises(RpcError):
        method_refusal("guidelines.get", _conn("browser"))


@pytest_asyncio.fixture
async def daemon(tmp_path: Path) -> AsyncIterator[Daemon]:
    instance = await make_daemon(tmp_path / "dhome")
    try:
        yield instance
    finally:
        await instance.stop()


async def test_the_rpcs_round_trip(daemon: Daemon) -> None:
    async with aiohttp.ClientSession() as http:
        client = await connect(http, daemon)
        try:
            from snowpea_core.server.protocol import CAPABILITIES, IMPLEMENTED_METHODS

            assert "globalGuidelines" in CAPABILITIES
            assert {"guidelines.get", "guidelines.set"} <= IMPLEMENTED_METHODS
            got = await client.ok("guidelines.get")
            assert got["text"] == "" and got["sha256"] == guidelines.EMPTY_SHA
            stale = await client.call("guidelines.set", {"text": "x", "baseSha256": "0" * 64})
            assert stale["error"]["data"]["code"] == "guidelines_stale"
            saved = await client.ok("guidelines.set", {"text": "# Mine\nBe brief.",
                                                       "baseSha256": got["sha256"]})
            event = await client.wait_notification("guidelines.changed")
            assert event == {"by": "set", "sha256": saved["sha256"]}
            again = await client.ok("guidelines.get")
            assert again["text"] == "# Mine\nBe brief." and again["sha256"] == saved["sha256"]
            big = await client.call("guidelines.set", {"text": "y" * 10_001,
                                                       "baseSha256": saved["sha256"]})
            assert big["error"]["data"]["code"] == "too_large"
            # An editor outside snowpea: noticed, announced, kept with a diff base.
            path = daemon.core.paths.home / "AGENTS.md"
            path.write_text("# Mine\nBe brief.\nEdited outside.", encoding="utf-8")
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
            client.notifications.clear()
            seen = await client.ok("guidelines.get")
            outside = await client.wait_notification("guidelines.changed")
            assert outside == {"by": "outside", "sha256": seen["sha256"]}
            assert seen["changedOutside"] is True
            assert seen["lastOutside"]["previousText"] == "# Mine\nBe brief."
        finally:
            await client.stop()


# -- snowpea guidelines show|edit|path -------------------------------------------


def _args(action: str, **extra: Any) -> Any:
    from argparse import Namespace

    return Namespace(action=action, **extra)


async def test_cli_path_show_and_edit(daemon: Daemon, capsys: pytest.CaptureFixture[str]) -> None:
    from snowpea_core.cli import guidelines_cmd

    home = daemon.core.paths.home
    assert await guidelines_cmd.run(_args("path"), home) == 0
    assert capsys.readouterr().out.strip() == str(home / "AGENTS.md")

    def write_rules(path: str) -> int:
        Path(path).write_text("# Mine\nShort answers.\n", encoding="utf-8")
        return 0

    assert await guidelines_cmd.run(_args("edit"), home, editor=write_rules) == 0
    assert (home / "AGENTS.md").read_text(encoding="utf-8") == "# Mine\nShort answers.\n"
    capsys.readouterr()
    assert await guidelines_cmd.run(_args("show", sub_json=False), home) == 0
    assert capsys.readouterr().out == "# Mine\nShort answers.\n"
    # Unchanged text saves nothing.
    assert await guidelines_cmd.run(_args("edit"), home, editor=lambda _p: 0) == 0
    assert "no changes" in capsys.readouterr().out


async def test_cli_edit_refuses_a_stale_base_and_keeps_the_text(
    daemon: Daemon, capsys: pytest.CaptureFixture[str]
) -> None:
    from snowpea_core.cli import guidelines_cmd

    home = daemon.core.paths.home

    def edit_while_someone_else_saves(path: str) -> int:
        (home / "AGENTS.md").write_text("changed meanwhile", encoding="utf-8")
        Path(path).write_text("my edit", encoding="utf-8")
        return 0

    assert await guidelines_cmd.run(_args("edit"), home,
                                    editor=edit_while_someone_else_saves) == 1
    err = capsys.readouterr().err
    assert "changed while you edited" in err
    kept = err.rsplit("kept in ", 1)[1].strip()
    assert Path(kept).read_text(encoding="utf-8") == "my edit"
    assert (home / "AGENTS.md").read_text(encoding="utf-8") == "changed meanwhile"
    Path(kept).unlink()  # the temp copy this test made the command keep


def test_editor_argv_splits_without_a_shell() -> None:
    from snowpea_core.cli.guidelines_cmd import editor_argv

    assert editor_argv({"EDITOR": "code -w"}) == ["code", "-w"]
    assert editor_argv({"VISUAL": "nvim", "EDITOR": "nano"}) == ["nvim"]
    assert editor_argv({}) == ["vi"]
