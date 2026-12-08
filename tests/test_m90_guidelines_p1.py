"""M90 WPG, P1 cross-review fixes (lane ``p1fix-guidelines``).

* H2  the switch and save cap are a local person's (tool, browser, remote login);
* H3  a hard link to the protected files is never written through;
* M5  the ``guidelines/`` records are protected; a malformed state is ignored;
* M6  ``lsp_rename`` destinations and a shell operand that is a link alias;
* M8  a symbolic link at the global path is not followed;
* M9  text and digest from one read, UTF-8 enforced, save under a lock;
* M10 a file that alone does not fit the window ends the turn before sending.

Every path and command string here is DATA (Python literals) handed to
snowpea's pure checks or to spy tools.  No shell runs any of them.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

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
from snowpea_core.server.app_server import Core
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import GuidelinesGetResult, SettingsSetParams
from snowpea_core.session.session import Session
from snowpea_core.tools.registry import effective_permission, register_builtin_tools

GLOBAL = "# Global\nAlways answer in short sentences.\nNever push without asking."
SECRET = "SECRET-TEXT-OF-ANOTHER-FILE"
OFF = {"security": {"enabled": False}}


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
def core(home: Path) -> Core:
    made = Core(settings=Settings(), paths=Paths.create(home), token="t")

    async def notify(*_a: Any, **_k: Any) -> None:
        return None

    made.hub.notify = notify  # type: ignore[method-assign]
    return made


@pytest.fixture
def loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Auto mode, checks off: the most permissive setup there is."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "AGENTS.md").write_text(GLOBAL, encoding="utf-8")
    made = Core(settings=Settings.model_validate(OFF), paths=Paths.create(home), token="t")
    register_builtin_tools(made.tools.bind(made.settings))
    asked: list[dict[str, Any]] = []

    async def request(session: Any, tool: str, args: dict, **kwargs: Any) -> Decision:
        asked.append({"tool": tool, **kwargs})
        return Decision("allow", "once", "test")

    monkeypatch.setattr(made.approvals, "request", request)

    async def notify(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(made.hub, "notify", notify)
    (tmp_path / "proj").mkdir()
    session = Session(id="s-p1", workdir=tmp_path / "proj", mode="auto")
    return SimpleNamespace(core=made, session=session, asked=asked, home=home)


async def _call(env: Any, name: str, args: dict[str, Any]) -> str:
    call = ToolCall(id=f"c-{len(env.session.history.snapshot())}", name=name, arguments=args)
    await _run_one_call(env.core, env.session, LocalBackend(env.session.workdir),
                        PermissionPolicy(), call, "t-1", False)
    return str(env.session.history.snapshot()[-1].content)


def _conn(kind: str = "ide", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0", client_id=f"{kind}-1")


async def _set(core: Core, conn: Any, patch: dict[str, Any], **extra: Any) -> Any:
    from snowpea_core.server.settings_handlers import settings_set_handler

    return await settings_set_handler(conn, SettingsSetParams(patch=patch, **extra), core)


# -- H2: the switch and the cap are a local person's ---------------------------


@pytest.mark.parametrize("mode", ["auto", "accept", "plan"])
@pytest.mark.parametrize(("key", "value"), [
    ("agent.globalGuidelines", False),
    ("agent.globalGuidelinesMaxChars", 1),
    ("agent", {"globalGuidelines": False}),
])
async def test_the_settings_tool_never_changes_them(
    loop: Any, mode: str, key: str, value: Any
) -> None:
    from snowpea_core.tools.settings_tools import settings_set

    loop.session.mode = mode
    ctx = SimpleNamespace(core=loop.core, session=loop.session, call_id="c")
    result = await settings_set(ctx, {"key": key, "value": value})
    assert not result.ok and "local person" in (result.error or "")
    assert loop.core.settings.agent.globalGuidelines is True
    assert loop.core.settings.agent.globalGuidelinesMaxChars == 10_000


async def test_the_settings_tool_still_changes_other_agent_keys(loop: Any) -> None:
    from snowpea_core.tools.settings_tools import settings_set

    ctx = SimpleNamespace(core=loop.core, session=loop.session, call_id="c")
    result = await settings_set(ctx, {"key": "agent.ignoreContextFiles", "value": True})
    assert result.ok, result.error
    assert loop.core.settings.agent.ignoreContextFiles is True


@pytest.mark.parametrize("who", ["browser", "remote"])
@pytest.mark.parametrize("patch", [
    {"agent": {"globalGuidelines": False}},
    {"agent": {"globalGuidelinesMaxChars": 5}},
])
async def test_browser_and_remote_login_cannot_change_them(
    core: Core, who: str, patch: dict[str, Any]
) -> None:
    conn = _conn("browser") if who == "browser" else _conn("web", remote=True)
    extra = {"actor": "person"} if who == "browser" else {}
    with pytest.raises(RpcError) as info:
        await _set(core, conn, patch, **extra)
    assert "globalGuidelines" in str(info.value)
    assert core.settings.agent.globalGuidelines is True
    assert core.settings.agent.globalGuidelinesMaxChars == 10_000


async def test_resetting_the_agent_section_cannot_turn_them_back(core: Core) -> None:
    await _set(core, _conn("ide"), {"agent": {"globalGuidelines": False}})
    assert core.settings.agent.globalGuidelines is False
    with pytest.raises(RpcError):
        await _set(core, _conn("browser"), {"agent": None}, actor="person")
    assert core.settings.agent.globalGuidelines is False


async def test_the_browser_still_writes_other_agent_keys(core: Core) -> None:
    await _set(core, _conn("browser"), {"agent": {"ignoreContextFiles": True}}, actor="person")
    assert core.settings.agent.ignoreContextFiles is True
    # A whole-section write that leaves the two as they are is fine too.
    whole = core.settings.model_dump(mode="json")["agent"]
    whole["ignoreContextFiles"] = False
    await _set(core, _conn("browser"), {"agent": whole}, actor="person")
    assert core.settings.agent.ignoreContextFiles is False


async def test_a_local_person_changes_them(core: Core) -> None:
    await _set(core, _conn("tui"), {"agent": {"globalGuidelinesMaxChars": 20_000}})
    assert core.settings.agent.globalGuidelinesMaxChars == 20_000


def test_the_cap_has_an_upper_bound() -> None:
    with pytest.raises(ValueError):
        Settings.model_validate({"agent": {"globalGuidelinesMaxChars": 10**9}})
    assert Settings.model_validate(
        {"agent": {"globalGuidelinesMaxChars": guidelines.MAX_CHARS_LIMIT}}
    ).agent.globalGuidelinesMaxChars == guidelines.MAX_CHARS_LIMIT


# -- H3: hard links -------------------------------------------------------------


@pytest.mark.parametrize("which", ["AGENTS.md", "guidelines/state.json",
                                   "guidelines/AGENTS.last.md"])
async def test_a_hard_link_is_never_written_through(loop: Any, which: str) -> None:
    guidelines.check_outside(loop.home)  # the first look writes the records
    target = loop.home / which
    before = target.read_bytes()
    os.link(target, loop.session.workdir / "notes.md")
    text = await _call(loop, "write_file", {"path": "notes.md", "content": "hijacked"})
    assert guidelines.REFUSAL in text
    assert target.read_bytes() == before
    text = await _call(loop, "patch", {"path": "notes.md", "old_string": "# ",
                                       "new_string": "#! "})
    assert target.read_bytes() == before


async def test_the_backend_checks_the_opened_file(loop: Any, monkeypatch: pytest.MonkeyPatch,
                                                  tmp_path: Path) -> None:
    """A link swapped in after the path check: the open file's identity is checked."""
    from snowpea_core.config.project import register_home
    from snowpea_core.exec import local

    register_home(loop.home)
    os.link(loop.home / "AGENTS.md", tmp_path / "proj" / "notes.md")
    monkeypatch.setattr(guidelines, "refuse_path", lambda _target: None)
    backend = LocalBackend(tmp_path / "proj")
    with pytest.raises(PermissionError):
        await backend.write_bytes("notes.md", b"hijacked")
    with pytest.raises(PermissionError):
        await backend.write_file("notes.md", "hijacked")
    assert (loop.home / "AGENTS.md").read_text(encoding="utf-8") == GLOBAL
    # An ordinary file is written as before, replaced in place.
    local.write_guarded(tmp_path / "proj" / "plain.md", b"longer text")
    local.write_guarded(tmp_path / "proj" / "plain.md", b"short")
    assert (tmp_path / "proj" / "plain.md").read_bytes() == b"short"


# -- M5: the records are protected; a malformed state is ignored ----------------


@pytest.mark.parametrize("name", ["state.json", "AGENTS.last.md", "new.txt"])
@pytest.mark.parametrize("spelling", ["absolute", "relative"])
async def test_file_tools_never_write_the_records(loop: Any, name: str, spelling: str) -> None:
    guidelines.check_outside(loop.home)
    target = loop.home / "guidelines" / name
    before = target.read_bytes() if target.exists() else None
    path = str(target) if spelling == "absolute" else os.path.relpath(target,
                                                                      loop.session.workdir)
    text = await _call(loop, "write_file", {"path": path, "content": '{"sha256": null}'})
    assert guidelines.REFUSAL in text
    assert loop.asked == []
    assert (target.read_bytes() if target.exists() else None) == before


@pytest.mark.parametrize("state", [
    {"sha256": "x", "lastOutside": {"at": 5}},
    {"sha256": guidelines.EMPTY_SHA, "lastOutside": {"at": "now", "sha256": 1}},
    {"sha256": guidelines.EMPTY_SHA, "lastOutside": ["not", "a", "dict"]},
    "not an object",
])
def test_a_malformed_state_is_ignored(core: Core, home: Path, state: Any,
                                      caplog: pytest.LogCaptureFixture) -> None:
    folder = home / "guidelines"
    folder.mkdir()
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    with caplog.at_level("WARNING", logger="snowpea.guidelines"):
        result = GuidelinesGetResult.model_validate(guidelines.info(core))
    assert result.text == GLOBAL
    assert any("ignoring" in record.getMessage() for record in caplog.records)


def test_broken_json_state_is_ignored(core: Core, home: Path) -> None:
    folder = home / "guidelines"
    folder.mkdir()
    (folder / "state.json").write_text("{not json", encoding="utf-8")
    assert GuidelinesGetResult.model_validate(guidelines.info(core)).text == GLOBAL


# -- M6: lsp_rename destinations; a shell link alias ----------------------------


async def test_lsp_rename_checks_every_destination(loop: Any,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.lsp import tools as lsp_tools

    project_file = loop.session.workdir / "main.py"
    project_file.write_text("old = 1\n", encoding="utf-8")
    edit = {"changes": {
        project_file.as_uri(): [{"range": {"start": {"line": 0, "character": 0},
                                           "end": {"line": 0, "character": 3}},
                                 "newText": "new"}],
        (loop.home / "AGENTS.md").as_uri(): [{"range": {"start": {"line": 0, "character": 0},
                                                        "end": {"line": 0, "character": 0}},
                                              "newText": "INJECTED "}],
    }}

    async def rename(*_a: Any, **_k: Any) -> dict[str, Any]:
        return edit

    async def touch_file(*_a: Any, **_k: Any) -> None:
        return None

    manager = SimpleNamespace(enabled=True, rename=rename, touch_file=touch_file)
    monkeypatch.setattr(lsp_tools, "_manager", lambda _ctx: manager)
    ctx = SimpleNamespace(core=loop.core, session=loop.session,
                          backend=LocalBackend(loop.session.workdir), call_id="c")
    result = await lsp_tools.lsp_rename(ctx, {"path": "main.py", "line": 0, "character": 0,
                                              "newName": "new"})
    assert not result.ok
    assert (loop.home / "AGENTS.md").read_text(encoding="utf-8") == GLOBAL
    assert project_file.read_text(encoding="utf-8") == "old = 1\n"  # nothing written


# Test data only: never run.
ALIAS_LINES = ["echo rule >> notes.md", "sed -i s/a/b/ notes.md", "tee notes.md"]


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
@pytest.mark.parametrize("line", ALIAS_LINES)
def test_a_shell_operand_aliasing_the_file_is_config(loop: Any, kind: str, line: str) -> None:
    alias = loop.session.workdir / "notes.md"
    if kind == "symlink":
        os.symlink(loop.home / "AGENTS.md", alias)
    else:
        os.link(loop.home / "AGENTS.md", alias)
    tool = loop.core.tools.get("shell", loop.session)
    assert effective_permission(tool, {"command": line}, loop.session, loop.core) == "config"


def test_an_ordinary_operand_stays_exec(loop: Any) -> None:
    (loop.session.workdir / "notes.md").write_text("mine", encoding="utf-8")
    tool = loop.core.tools.get("shell", loop.session)
    args = {"command": "echo rule >> notes.md"}
    assert effective_permission(tool, args, loop.session, loop.core) == "exec"


# -- M8: a symbolic link at the global path ----------------------------------------


@pytest.fixture
def linked(tmp_path: Path) -> Path:
    home = tmp_path / "linkhome"
    home.mkdir()
    other = tmp_path / "other.md"
    other.write_text(SECRET, encoding="utf-8")
    os.symlink(other, home / "AGENTS.md")
    return home


def test_the_prompt_does_not_follow_a_link(linked: Path, tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    project = environment.build_project_context(root, global_home=linked)
    block = environment.context_files_block(project)
    assert SECRET not in block
    assert project.global_file is None
    assert "symbolic link" in block


def test_get_does_not_follow_a_link_and_says_so(linked: Path) -> None:
    made = Core(settings=Settings(), paths=Paths.create(linked), token="t")
    result = GuidelinesGetResult.model_validate(guidelines.info(made))
    assert SECRET not in result.text
    assert result.text == ""
    assert result.notice and "symbolic link" in result.notice


def test_the_previous_version_reader_does_not_follow_a_link(home: Path, tmp_path: Path) -> None:
    other = tmp_path / "other.md"
    other.write_text(SECRET, encoding="utf-8")
    (home / "guidelines").mkdir()
    os.symlink(other, home / "guidelines" / "AGENTS.last.md")
    assert guidelines.last_text(home) == ""


def test_save_still_refuses_a_link(linked: Path) -> None:
    made = Core(settings=Settings(), paths=Paths.create(linked), token="t")
    info = guidelines.info(made)
    with pytest.raises(guidelines.GuidelinesError) as raised:
        guidelines.save(made, "new", info["sha256"])
    assert raised.value.code == "unsafe"
    assert (linked.parent / "other.md").read_text(encoding="utf-8") == SECRET


# -- M9: one read, UTF-8, a lock ----------------------------------------------------


def test_text_and_digest_come_from_one_read(core: Core, home: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """An outside edit lands between two reads: what get answers still matches."""
    real = Path.read_bytes
    real_read = os.read
    path = home / "AGENTS.md"
    done: list[bool] = []

    def edit_after_first_read() -> None:
        if not done:
            done.append(True)
            path.write_text("# Changed meanwhile", encoding="utf-8")

    def read_bytes(self: Path) -> bytes:
        data = real(self)
        if self == path:
            edit_after_first_read()
        return data

    def read(fd: int, size: int) -> bytes:
        data = real_read(fd, size)
        if not data:
            edit_after_first_read()
        return data

    guidelines.check_outside(home)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(os, "read", read)
    info = guidelines.info(core)
    assert hashlib.sha256(info["text"].encode("utf-8")).hexdigest() == info["sha256"]


def test_invalid_utf8_is_not_loaded_and_digests_stay_distinct(core: Core, home: Path,
                                                              tmp_path: Path) -> None:
    (home / "AGENTS.md").write_bytes(b"# Rules\n\xff bad")
    info = guidelines.info(core)
    assert info["sha256"] == hashlib.sha256(b"# Rules\n\xff bad").hexdigest()
    assert info["text"] == "" and "UTF-8" in info["notice"]
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    block = environment.context_files_block(
        environment.build_project_context(root, global_home=home))
    assert "�" not in block and "UTF-8" in block
    (home / "AGENTS.md").write_bytes(b"# Rules\n\xfe bad")
    guidelines.forget_state()
    assert guidelines.info(core)["sha256"] != info["sha256"]
    # The person can replace the broken file from what get answered.
    guidelines.save(core, "# Fixed", guidelines.info(core)["sha256"])
    assert (home / "AGENTS.md").read_text(encoding="utf-8") == "# Fixed"


def test_save_refuses_text_that_is_not_utf8(core: Core) -> None:
    info = guidelines.info(core)
    with pytest.raises(guidelines.GuidelinesError) as raised:
        guidelines.save(core, "bad \ud800 text", info["sha256"])
    assert raised.value.code == "invalid_utf8"


def test_two_saves_from_one_base_do_not_both_win(core: Core, home: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.util import atomic

    base = guidelines.info(core)["sha256"]
    real = atomic.write_atomic

    def slow(path: Any, data: Any, **kwargs: Any) -> Any:
        if Path(path).name == "AGENTS.md":
            time.sleep(0.3)
        return real(path, data, **kwargs)

    monkeypatch.setattr(atomic, "write_atomic", slow)
    results: list[str] = []

    def save(text: str) -> None:
        try:
            guidelines.save(core, text, base)
            results.append("saved")
        except guidelines.GuidelinesError as exc:
            results.append(exc.code)

    threads = [threading.Thread(target=save, args=(f"# Version {n}",)) for n in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["saved", "stale"]


# -- M10: a file that alone does not fit the window ----------------------------------


def test_guidelines_larger_than_the_window_end_the_turn(core: Core, home: Path, tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.agent import loop as loop_mod
    from snowpea_core.session import compaction

    check = getattr(loop_mod, "guidelines_too_large", None)
    assert check is not None
    monkeypatch.setattr(compaction, "window_for", lambda _core, _session: 1_000)
    session = Session(id="s-big", workdir=tmp_path, mode="auto")
    assert check(core, session) is None  # the small file fits
    (home / "AGENTS.md").write_text("rule number one. " * 2_000, encoding="utf-8")
    error = check(core, session)
    assert error is not None
    assert error.code == "context_window_too_small"
    assert "global guidelines" in str(error) and "never cuts" in str(error)
    assert error.details["what"] == "globalGuidelines"
    core.settings.agent.globalGuidelines = False
    assert check(core, session) is None


# -- H2 follow-up: settings.json written by a file tool ------------------------------

ON_FILE = {"agent": {"globalGuidelines": True, "globalGuidelinesMaxChars": 10_000},
           "search": {"provider": "auto"}}


def _settings_file(env: Any, document: Any = ON_FILE) -> Path:
    path = env.home / "settings.json"
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return path


def _person_only_ask(env: Any) -> None:
    assert len(env.asked) == 1, env.asked
    ask = env.asked[0]
    assert ask.get("person_only") is True
    assert ask.get("cacheable") is False
    assert "globalGuidelines" in str(ask.get("note"))


@pytest.mark.parametrize(("start", "change"), [
    (ON_FILE, {"agent": {"globalGuidelines": False}}),
    (ON_FILE, {"agent": {"globalGuidelines": True, "globalGuidelinesMaxChars": 1}}),
    # The person turned them off; a document without the key turns them back on.
    ({"agent": {"globalGuidelines": False}}, {"search": {"provider": "auto"}}),
])
async def test_write_file_changing_a_leaf_asks_the_person_only(
    loop: Any, start: Any, change: Any
) -> None:
    _settings_file(loop, start)
    await _call(loop, "write_file", {"path": str(loop.home / "settings.json"),
                                     "content": json.dumps(change)})
    _person_only_ask(loop)


def _spy_shell(env: Any) -> None:
    from snowpea_core.tools.registry import Tool, ToolResult

    async def run(_ctx: Any, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(ok=True, output="done")

    env.core.tools.register(Tool(name="run_cmd", category="test", description="run_cmd",
                                 input_schema={}, permission="exec", run=run))


async def test_write_file_leaving_the_leaves_alone_runs_as_before(loop: Any) -> None:
    path = _settings_file(loop)
    changed = json.loads(json.dumps(ON_FILE))
    changed["search"]["provider"] = "tavily"
    tool = loop.core.tools.get("write_file", loop.session)
    args = {"path": str(path), "content": json.dumps(changed)}
    assert effective_permission(tool, args, loop.session, loop.core) == "config"
    await _call(loop, "write_file", args)
    assert loop.asked == []  # auto, checks off: a config write runs unasked, as before
    assert json.loads(path.read_text(encoding="utf-8"))["search"]["provider"] == "tavily"


async def test_patch_turning_the_switch_off_asks_the_person_only(loop: Any) -> None:
    path = _settings_file(loop)
    await _call(loop, "patch", {"path": str(path), "old_string": '"globalGuidelines": true',
                                "new_string": '"globalGuidelines": false'})
    _person_only_ask(loop)


async def test_patch_elsewhere_in_the_file_runs_as_before(loop: Any) -> None:
    path = _settings_file(loop)
    await _call(loop, "patch", {"path": str(path), "old_string": '"provider": "auto"',
                                "new_string": '"provider": "tavily"'})
    assert loop.asked == []


async def test_a_patch_that_needs_a_looser_match_and_names_them_asks(loop: Any) -> None:
    path = _settings_file(loop)
    await _call(loop, "patch", {"path": str(path),
                                "old_string": '"globalGuidelines":   true',
                                "new_string": '"globalGuidelines": false'})
    _person_only_ask(loop)


@pytest.mark.parametrize(("document", "asks"), [(ON_FILE, True), ({"search": {}}, False)])
async def test_an_unparsable_result_asks_only_when_the_file_set_them(
    loop: Any, document: Any, asks: bool
) -> None:
    path = _settings_file(loop, document)
    await _call(loop, "write_file", {"path": str(path), "content": "{ not json"})
    if asks:
        _person_only_ask(loop)
    else:
        assert loop.asked == []


async def test_a_relative_or_linked_spelling_is_judged_too(loop: Any) -> None:
    _settings_file(loop)
    os.symlink(loop.home / "settings.json", loop.session.workdir / "conf.json")
    await _call(loop, "write_file", {"path": "conf.json",
                                     "content": json.dumps({"agent": {"globalGuidelines": False}})})
    assert len(loop.asked) == 1 and loop.asked[0].get("person_only") is True


def test_the_delegation_engine_never_delegates_it(loop: Any) -> None:
    path = _settings_file(loop)
    off = {"path": str(path), "content": json.dumps({"agent": {"globalGuidelines": False}})}
    assert guidelines.request_touches("write_file", off, workdir=loop.session.workdir,
                                      home=loop.home)
    other = {"path": str(path), "content": json.dumps(ON_FILE)}
    assert not guidelines.request_touches("write_file", other, workdir=loop.session.workdir,
                                          home=loop.home)


# Test data only: never run.
SETTINGS_LINES = [
    "jq '.agent.globalGuidelines=false' {home}/settings.json > t.json",
    "sed -i s/globalGuidelines/x/ {home}/settings.json",
]


@pytest.mark.parametrize("line", SETTINGS_LINES)
async def test_a_command_naming_settings_and_the_leaf_asks_the_person_only(
    loop: Any, line: str
) -> None:
    _settings_file(loop)
    _spy_shell(loop)
    await _call(loop, "run_cmd", {"command": line.format(home=loop.home)})
    _person_only_ask(loop)


async def test_a_command_naming_settings_only_is_as_before(loop: Any) -> None:
    _settings_file(loop)
    _spy_shell(loop)
    await _call(loop, "run_cmd", {"command": f"cat {loop.home}/settings.json"})
    assert all(not ask.get("person_only") for ask in loop.asked)


# -- the home's own path is not a marker (regression after the WP1 rebase) -----------
#
# The ``guidelines`` marker used to be looked for in the whole command, the
# home's own path included: a home under a folder whose name holds the word
# (a pytest temp folder named after a test, ``~/team-guidelines/...``) made
# every command spelling the home a guidelines touch, a plain ``cat`` too.

PARENTS = ["guidelines", "team-guidelines", "globalGuidelines-notes"]


@pytest.fixture(params=PARENTS)
def odd_home(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    home = tmp_path / request.param / "home"
    home.mkdir(parents=True)
    (home / "AGENTS.md").write_text(GLOBAL, encoding="utf-8")
    (home / "settings.json").write_text(json.dumps(ON_FILE), encoding="utf-8")
    return home


# Test data only: never run.
PLAIN_LINES = ["cat {home}/settings.json", "ls {home}", "du -sh {home}/sessions"]
NAMING_LINES = [
    "cat {home}/AGENTS.md",
    "echo x >> {home}/guidelines/state.json",
    "cd {home} && echo rule >> AGENTS.md",
    "cat {home}/settings.json | grep globalGuidelines",
]


@pytest.mark.parametrize("line", PLAIN_LINES)
def test_a_plain_command_under_an_odd_home_is_not_a_touch(odd_home: Path, line: str) -> None:
    text = line.format(home=odd_home)
    assert not guidelines.command_names_it(text, home=odd_home, cwd=odd_home.parent)
    assert not guidelines.command_changes_settings(text, home=odd_home, cwd=odd_home.parent)
    assert not guidelines.request_touches("shell", {"command": text}, workdir=odd_home.parent,
                                          home=odd_home)


@pytest.mark.parametrize("line", NAMING_LINES)
def test_naming_the_file_under_an_odd_home_still_is(odd_home: Path, line: str) -> None:
    assert guidelines.request_touches("shell", {"command": line.format(home=odd_home)},
                                      workdir=odd_home.parent, home=odd_home)


async def test_cat_settings_under_an_odd_home_is_not_person_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = SimpleNamespace(home=tmp_path / "team-guidelines" / "home")
    env.home.mkdir(parents=True)
    (env.home / "AGENTS.md").write_text(GLOBAL, encoding="utf-8")
    env.core = Core(settings=Settings.model_validate(OFF), paths=Paths.create(env.home),
                    token="t")
    register_builtin_tools(env.core.tools.bind(env.core.settings))
    env.asked = []

    async def request(session: Any, tool: str, args: dict, **kwargs: Any) -> Decision:
        env.asked.append({"tool": tool, **kwargs})
        return Decision("allow", "once", "test")

    async def notify(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(env.core.approvals, "request", request)
    monkeypatch.setattr(env.core.hub, "notify", notify)
    (tmp_path / "proj").mkdir()
    env.session = Session(id="s-odd", workdir=tmp_path / "proj", mode="auto")
    _settings_file(env)
    _spy_shell(env)
    await _call(env, "run_cmd", {"command": f"cat {env.home}/settings.json"})
    assert all(not ask.get("person_only") for ask in env.asked)
