"""The tool-round budget: a checkpoint that reports, then asks (CORE-subagent-budget)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import RpcClient, connect, make_daemon
from test_session_loop import prompt

from snowpea_core.agent import loop as agent_loop

pytestmark = pytest.mark.asyncio

FIXTURE = Path(__file__).parent / "fixtures" / "providers" / "fake" / "tool_rounds.json"
CONTINUE = agent_loop._CONTINUE_ROWS["ko"][2].format(n=2)
STOP = agent_loop._CONTINUE_ROWS["ko"][3]


@pytest_asyncio.fixture
async def daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("SNOWPEA_PROVIDER", f"fake:{FIXTURE}")
    monkeypatch.setenv("SNOWPEA_TEST", "1")
    instance = await make_daemon(
        tmp_path / "home",
        settings={"agent": {"max_tool_rounds": 2, "auto_budget_continuations": 0}},
    )
    try:
        yield instance
    finally:
        await instance.stop()


@pytest_asyncio.fixture
async def http() -> Any:
    async with aiohttp.ClientSession() as s:
        yield s


async def open_session(client: RpcClient, workdir: Path, mode: str) -> str:
    result = await client.ok("session.create", {"workdir": str(workdir), "mode": mode})
    return str(result["sessionId"])


async def test_continue_lets_the_turn_run_past_the_budget(
    daemon: Any, http: aiohttp.ClientSession, tmp_path: Path
) -> None:
    workdir = tmp_path / "proj"
    workdir.mkdir()
    client = await connect(http, daemon, question_answer=[{"selected": [CONTINUE], "text": None}])
    session_id = await open_session(client, workdir, "auto")

    turn_id = await prompt(client, session_id, "파일 세 번 써줘")
    assert await client.wait_turn(turn_id) == "complete"
    # Three writes need three rounds; the budget was two, so the checkpoint fired once.
    assert [q["questions"][0]["header"] for q in client.questions] == ["도구 호출 한도"]
    assert sorted(p.name for p in workdir.glob("*.txt")) == ["a.txt", "b.txt", "c.txt"]
    assert client.of_kind("error") == []
    # The report is written *before* the question, so the person deciding can
    # see what the turn has done so far; the turn then finishes normally.
    said = [e["payload"]["text"] for e in client.of_kind("message.done")]
    assert said[0] == "a.txt와 b.txt를 썼습니다. c.txt가 남았습니다."
    assert said[-1] == "다 썼습니다"
    await client.stop()


async def test_budget_continues_automatically_with_the_same_context(
    daemon: Any, http: aiohttp.ClientSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    daemon.core.settings.agent.auto_budget_continuations = 3
    workdir = tmp_path / "automatic"
    workdir.mkdir()
    client = await connect(http, daemon)
    session_id = await open_session(client, workdir, "auto")
    turn_id = await prompt(client, session_id, "파일 세 번 써줘")
    assert await client.wait_turn(turn_id) == "complete"
    assert client.questions == []
    assert sorted(p.name for p in workdir.glob("*.txt")) == ["a.txt", "b.txt", "c.txt"]
    assert len(client.of_kind("hook.continue")) == 1
    assert client.of_kind("error") == []
    await client.stop()


async def test_automatic_continuation_is_bounded_and_stop_is_respected(
    http: aiohttp.ClientSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = tmp_path / "endless.json"
    fixture.write_text(
        json.dumps(
            {
                "steps": [],
                "default": {
                    "text": "Still checking the same file.",
                    "tool_calls": [{"name": "read_file", "arguments": {"path": "a.txt"}}],
                },
            }
        )
    )
    monkeypatch.setenv("SNOWPEA_PROVIDER", f"fake:{fixture}")
    monkeypatch.setenv("SNOWPEA_TEST", "1")
    instance = await make_daemon(tmp_path / "home", settings={"agent": {"max_tool_rounds": 2}})
    client = None
    try:
        workdir = tmp_path / "proj"
        workdir.mkdir()
        (workdir / "a.txt").write_text("check me")
        client = await connect(http, instance, question_answer=[{"selected": [STOP], "text": None}])
        session_id = await open_session(client, workdir, "auto")
        turn_id = await prompt(client, session_id, "계속 확인해줘")
        # 33 fake model calls: about 2 s alone, near 10 s late in a serial CI run.
        assert await client.wait_turn(turn_id, timeout=60) == "budget"
        continued = client.of_kind("hook.continue")
        assert (
            len([e for e in continued if e["payload"]["kind"] == "budget"])
            == instance.core.settings.agent.auto_budget_continuations
        )
        # Twenty read-only rounds also bring the one answer-now note (0.2.91).
        assert [e["payload"]["kind"] for e in continued].count("other") == 1
        assert len(client.questions) == 1
        assert client.of_kind("error") == []
    finally:
        if client:
            await client.stop()
        await instance.stop()


async def test_stop_ends_the_turn_at_the_budget(
    daemon: Any, http: aiohttp.ClientSession, tmp_path: Path
) -> None:
    workdir = tmp_path / "proj"
    workdir.mkdir()
    client = await connect(http, daemon, question_answer=[{"selected": [STOP], "text": None}])
    session_id = await open_session(client, workdir, "auto")

    turn_id = await prompt(client, session_id, "파일 세 번 써줘")
    # The budget is its own reason now: the turn ended having said something,
    # so it is not an error and the surface has a report to show.
    assert await client.wait_turn(turn_id) == "budget"
    assert len(client.questions) == 1
    assert sorted(p.name for p in workdir.glob("*.txt")) == ["a.txt", "b.txt"]
    assert client.of_kind("error") == []
    assert [e["payload"]["text"] for e in client.of_kind("message.done")] == [
        "a.txt와 b.txt를 썼습니다. c.txt가 남았습니다."
    ]
    await client.stop()


DONE_FIXTURE = Path(__file__).parent / "fixtures" / "providers" / "fake" / "tool_rounds_done.json"


@pytest_asyncio.fixture
async def done_daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("SNOWPEA_PROVIDER", f"fake:{DONE_FIXTURE}")
    monkeypatch.setenv("SNOWPEA_TEST", "1")
    instance = await make_daemon(tmp_path / "home", settings={"agent": {"max_tool_rounds": 2}})
    try:
        yield instance
    finally:
        await instance.stop()


async def test_a_turn_that_finishes_exactly_at_the_budget_asks_nothing(
    done_daemon: Any, http: aiohttp.ClientSession, tmp_path: Path
) -> None:
    """Two writes on a budget of two: the model is done, so the turn ends
    ``complete`` with its final answer and no checkpoint question."""
    workdir = tmp_path / "proj"
    workdir.mkdir()
    client = await connect(http, done_daemon, question_answer=[{"selected": [STOP], "text": None}])
    session_id = await open_session(client, workdir, "auto")

    turn_id = await prompt(client, session_id, "파일 두 번 써줘")
    assert await client.wait_turn(turn_id) == "complete"
    assert client.questions == []
    assert sorted(p.name for p in workdir.glob("*.txt")) == ["a.txt", "b.txt"]
    assert [e["payload"]["text"] for e in client.of_kind("message.done")] == ["둘 다 썼습니다"]
    await client.stop()


async def test_budget_boundary_final_answer_still_runs_completion_verification(
    done_daemon: Any,
    http: aiohttp.ClientSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nudges = iter(["Verify the changed files before finishing.", None])
    monkeypatch.setattr(agent_loop.verify_gate, "nudge", lambda *_: next(nudges, None))
    workdir = tmp_path / "verified"
    workdir.mkdir()
    client = await connect(http, done_daemon)
    try:
        session_id = await open_session(client, workdir, "auto")
        turn_id = await prompt(client, session_id, "파일 두 번 써줘")
        assert await client.wait_turn(turn_id) == "complete"
        assert client.questions == []
        assert [e["payload"]["reason"] for e in client.of_kind("hook.continue")] == [
            "Verify the changed files before finishing."
        ]
    finally:
        await client.stop()


async def test_each_model_round_has_a_durable_prior_tool_transcript(
    daemon: Any,
    http: aiohttp.ClientSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from snowpea_core.session.history import message_to_json

    original = agent_loop._model_turn
    snapshots = []

    async def inspect_round(core, session, *args, **kwargs):
        rows = await core.store.messages(session.id)
        stored = [{"role": row["role"], "content": row["content"]} for row in rows]
        expected = [
            {"role": m.role, "content": message_to_json(m)} for m in session.history.snapshot()
        ]
        assert stored == expected
        sent_messages = args[1]
        assert "child attempt failed: expected 2, got 1" in str(sent_messages)
        for message in session.history.snapshot():
            if message.role == "tool":
                assert any(
                    sent.role == "tool"
                    and sent.tool_call_id == message.tool_call_id
                    and sent.content == message.content
                    for sent in sent_messages
                )
        snapshots.append(stored)
        return await original(core, session, *args, **kwargs)

    monkeypatch.setattr(agent_loop, "_model_turn", inspect_round)
    daemon.core.settings.agent.auto_budget_continuations = 1
    workdir = tmp_path / "durable-rounds"
    workdir.mkdir()
    client = await connect(http, daemon)
    try:
        sid = await open_session(client, workdir, "auto")
        daemon.core.sessions.get(sid).pending_notices.append(
            "child attempt failed: expected 2, got 1; task: 파일 세 번 써줘"
        )
        tid = await prompt(client, sid, "파일 세 번 써줘")
        assert await client.wait_turn(tid) == "complete"
        assert len(snapshots) >= 3
        assert any(row["role"] == "tool" for row in snapshots[-1])
    finally:
        await client.stop()


async def test_provider_failure_is_retained_for_next_message(
    daemon: Any,
    http: aiohttp.ClientSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from snowpea_core.providers.base import ProviderError

    async def failing_model(*_args, **_kwargs):
        raise ProviderError("internal", "HTTP 503: backend down; api_key=private-secret")

    monkeypatch.setattr(agent_loop, "_model_turn", failing_model)
    workdir = tmp_path / "failure"
    workdir.mkdir()
    client = await connect(http, daemon)
    try:
        sid = await open_session(client, workdir, "auto")
        tid = await prompt(client, sid, "계속해줘")
        assert await client.wait_turn(tid) == "error"
        rows = await daemon.core.store.messages(sid)
        text = str(rows)
        assert "HTTP 503: backend down" in text
        assert "private-secret" not in text
    finally:
        await client.stop()


async def test_interrupted_turn_retains_unverified_status(daemon: Any, tmp_path: Path) -> None:
    session = await daemon.core.sessions.create(tmp_path, mode="auto")
    session.pending_notices.append("child failed: check returned exit code 1")
    await agent_loop.finish_turn(daemon.core, session, "t-evidence", "interrupted")
    rows = await daemon.core.store.messages(session.id)
    text = str(rows)
    assert "child failed: check returned exit code 1" in text
    assert "stopped: interrupted" in text
    assert "Work remains unverified" in text
