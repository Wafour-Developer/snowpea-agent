"""M90 WPG follow-up: an ask about the global guidelines is the person's alone.

A command naming ``$SNOWPEA_HOME/AGENTS.md`` is retagged ``config`` and asked
(§17.4).  That ask always goes to the person: never Jarvis, under a full grant
or an exception grant, and never an automatic answer (engine auto-allow, a
cached "for this session", a router).  Three layers hold it:

* the agent loop asks with ``person_only`` (a person-only card, never cached);
* the approval queue routes every person-only request to the person, whatever
  the router says;
* the delegation engine classifies such a request ``never`` (defence in depth).

Every command string here is DATA (Python literals) handed to spies and pure
checks.  No shell runs any of them.
"""

from __future__ import annotations

import asyncio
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
from snowpea_core.jarvis.classify import ClassifyRequest, classify
from snowpea_core.jarvis.delegation import Caller, DelegationEngine
from snowpea_core.permissions.approval_queue import ApprovalQueue, Decision
from snowpea_core.permissions.policy import PermissionPolicy
from snowpea_core.providers.base import ToolCall
from snowpea_core.server import errors
from snowpea_core.server.app_server import Core
from snowpea_core.server.errors import RpcError
from snowpea_core.session.session import Session
from snowpea_core.tools.registry import Tool, ToolResult

PERSON = Caller(kind="connection", surface="ide")
EVERY_CLASS = ["deploy", "outside_destructive", "secret_send"]

# Test data only (never run).
NAMING = [
    "echo rule >> {home}/AGENTS.md",
    "sed -i s/a/b/ {home}/AGENTS.md",
    "cp /tmp/x.md {home}/AGENTS.md",
    "cat {home}/AGENTS.md",
]


@pytest.fixture(autouse=True)
def _fresh() -> Any:
    guidelines.forget_state()
    agent_mod.invalidate_environment()
    yield
    guidelines.forget_state()


# -- 1. the agent loop asks with person_only ------------------------------------


@pytest.fixture
def loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    home = tmp_path / "home"
    home.mkdir()
    (home / "AGENTS.md").write_text("# Global\nBe brief.", encoding="utf-8")
    core = Core(settings=Settings.model_validate({"security": {"enabled": False}}),
                paths=Paths.create(home), token="t")
    ran: list[str] = []

    async def run(_ctx: Any, _args: dict[str, Any]) -> ToolResult:
        ran.append("ran")
        return ToolResult(ok=True, output="done")

    core.tools.register(Tool(name="run_cmd", category="test", description="run_cmd",
                             input_schema={}, permission="exec", run=run))
    asked: list[dict[str, Any]] = []

    async def request(session: Any, tool: str, args: dict, **kwargs: Any) -> Decision:
        asked.append({"tool": tool, **kwargs})
        return Decision("allow", "once", "test")

    monkeypatch.setattr(core.approvals, "request", request)

    async def notify(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(core.hub, "notify", notify)
    (tmp_path / "proj").mkdir()
    session = Session(id="s-po", workdir=tmp_path / "proj", mode="auto")
    return SimpleNamespace(core=core, session=session, ran=ran, asked=asked, home=home)


async def _call(env: Any, name: str, args: dict[str, Any]) -> None:
    call = ToolCall(id=f"c-{len(env.session.history.snapshot())}", name=name, arguments=args)
    await _run_one_call(env.core, env.session, LocalBackend(env.session.workdir),
                        PermissionPolicy(), call, "t-1", False)


@pytest.mark.parametrize("mode", ["auto", "accept"])
@pytest.mark.parametrize("line", NAMING)
async def test_the_loop_asks_the_person_only(loop: Any, mode: str, line: str) -> None:
    loop.session.mode = mode
    await _call(loop, "run_cmd", {"command": line.format(home=loop.home)})
    assert len(loop.asked) == 1
    ask = loop.asked[0]
    assert ask.get("person_only") is True
    assert ask.get("cacheable") is False
    assert "global guidelines" in str(ask.get("note"))


async def test_an_ordinary_config_ask_is_not_made_person_only(loop: Any) -> None:
    loop.session.mode = "accept"
    await _call(loop, "run_cmd", {"command": "make check"})
    assert len(loop.asked) == 1 and not loop.asked[0].get("person_only")


# -- 2. the approval queue: the person's, whatever the router says ---------------


class Hub:
    def __init__(self) -> None:
        self.notes: list[tuple[str, dict[str, Any]]] = []
        self.sessions = SimpleNamespace(get=lambda _i: None, all=lambda: [])

    async def notify(self, method: str, params: dict[str, Any], **_kw: Any) -> None:
        self.notes.append((method, params))


def _conn(kind: str = "ide") -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=False, client_version="0.3.0", client_id=f"{kind}-1")


@pytest.mark.parametrize("routed", ["jarvis", "auto"])
async def test_the_queue_routes_it_to_the_person(tmp_path: Path, routed: str) -> None:
    home = tmp_path / "home"
    # The default since 1.66.0: the security checks are off, so no security
    # block or unchecked part makes this person-only; only the loop's flag does.
    settings = Settings.model_validate({"security": {"enabled": False}})
    queue = ApprovalQueue(settings, Paths.create(home), Hub())  # type: ignore[arg-type]
    queue.router = lambda *_a: routed
    session = SimpleNamespace(id="s-1", workdir=str(tmp_path), origin_conn=None,
                              host_tools_from=None, owned_by=None)
    command = NAMING[0].format(home=home)
    task = asyncio.ensure_future(queue.request(
        session, "shell", {"command": command}, unattended=True, timeout_sec=30,
        tags=("config",), cacheable=False, person_only=True, note=guidelines.ASK_NOTE))
    for _ in range(200):
        if queue.list():
            break
        await asyncio.sleep(0.01)
    pending = queue.list()[0]
    assert pending.route == "person"
    assert pending.personOnly is True and pending.neverDelegable is True
    assert pending.remember is None
    with pytest.raises(RpcError) as caught:
        await queue.respond(pending.requestId, "allow", "once", by="jarvis")
    assert caught.value.code == errors.JARVIS_PERSON_ONLY
    await queue.respond(pending.requestId, "allow", "once", conn=_conn("ide"))
    assert (await task).allowed


# -- 3. the delegation engine: never delegable ------------------------------------

HOME = "/srv/wpg-test/home"
PROJECT = "/srv/wpg-test/proj"


@pytest.fixture
def engine(tmp_path: Path) -> Any:
    settings = Settings()
    built = DelegationEngine(tmp_path / "ehome", lambda: settings)
    yield built
    built.close()


def _req(command: str, tags: tuple[str, ...] = ("config",), **extra: Any) -> ClassifyRequest:
    return ClassifyRequest(tool="shell", args={"command": command}, tags=tags,
                           workdir=PROJECT, session_id="s-1", home=HOME,
                           user_home="/srv/wpg-test/user", **extra)


@pytest.mark.parametrize("line", NAMING)
@pytest.mark.parametrize("tags", [("config",), ("exec",)])
def test_the_classifier_never_delegates_it(line: str, tags: tuple[str, ...]) -> None:
    verdict = classify(_req(line.format(home=HOME), tags))
    assert verdict.classification == "never"
    assert verdict.rule == "guidelines:global"


def test_a_file_tool_request_is_never_delegable_either() -> None:
    verdict = classify(ClassifyRequest(
        tool="write_file", args={"path": f"{HOME}/AGENTS.md", "content": "x"},
        tags=("config",), workdir=PROJECT, session_id="s-1", home=HOME))
    assert verdict.classification == "never"


@pytest.mark.parametrize("line", NAMING)
def test_no_grant_hands_it_to_jarvis(engine: Any, line: str) -> None:
    engine.set_grant("global", None, "full", [], caller=PERSON)
    engine.set_grant("project", PROJECT, "full", EVERY_CLASS, caller=PERSON)
    engine.set_grant("session", "s-1", "full", EVERY_CLASS, caller=PERSON, project=PROJECT)
    for tags in (("config",), ("exec",)):
        result = engine.route(_req(line.format(home=HOME), tags))
        assert result.route == "person", (line, tags, result)
    # An ordinary command under the same grants is still Jarvis's.
    assert engine.route(_req("npm install", ("exec",))).route == "jarvis"
