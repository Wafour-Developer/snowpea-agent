"""M90 WP17: persistent agenda, exposure, authorship and person-only RPCs."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from _support import RpcClient, connect, make_daemon

from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.jarvis import agenda as agenda_mod
from snowpea_core.jarvis import tools as jarvis_tools
from snowpea_core.jarvis.agenda import AgendaError, AgendaNotFound, AgendaStore
from snowpea_core.jarvis.classify import ClassifyRequest, classify
from snowpea_core.jarvis.clock import Clock, iso
from snowpea_core.jarvis.overview import _render_context
from snowpea_core.security import control_plane as cp
from snowpea_core.security.check import Context, check_call, check_command
from snowpea_core.security.lists import Lists
from snowpea_core.server import errors
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.protocol import (
    PROTOCOL_VERSION,
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisAgendaListParams,
    JarvisAgendaUpdateParams,
)
from snowpea_core.server.rpc import RpcConnection
from snowpea_core.session.workspaces import canonical
from snowpea_core.tools.registry import ToolContext

USER = "/home/u"
HOME = f"{USER}/.snowpea"
WORK = f"{USER}/proj"


def _check_ctx() -> Context:
    return Context(workdir=Path(WORK), user_home=Path(USER), home=Path(HOME),
                   projects=(WORK,), mounts=(), env_venv=False)


class _Clock(Clock):
    moment = datetime(2026, 12, 8, 12, tzinfo=UTC)

    def now(self) -> datetime:
        return self.moment


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def agenda(tmp_path: Path, clock: _Clock) -> AgendaStore:
    return AgendaStore(tmp_path / "jarvis" / "agenda.db", clock,
                       resolve_project=canonical, exposed=lambda _: True)


def test_jarvis_open_and_daily_caps(agenda: AgendaStore, clock: _Clock) -> None:
    params = JarvisAgendaCreateParams(title="Follow up")
    first = agenda.create(params, actor="jarvis")
    agenda.close(JarvisAgendaCloseParams(id=first.id), actor="jarvis")
    for _ in range(19):
        agenda.create(params, actor="jarvis")
    with pytest.raises(AgendaError, match="20 agenda items per UTC day"):
        agenda.create(params, actor="jarvis")
    clock.moment += timedelta(days=1)
    for _ in range(20):
        agenda.create(params, actor="jarvis")
    clock.moment += timedelta(days=1)
    for _ in range(11):
        agenda.create(params, actor="jarvis")
    with pytest.raises(AgendaError, match="50 open"):
        agenda.create(params, actor="jarvis")
    with pytest.raises(AgendaError, match="50 open"):
        agenda.update(JarvisAgendaUpdateParams(id=first.id, status="open"), actor="jarvis")
    assert agenda.create(params, actor="person").createdBy == "person"
    assert agenda.counts() == (51, 0)


def test_request_cap_and_check_time(agenda: AgendaStore, clock: _Clock) -> None:
    params = JarvisAgendaCreateParams(title="Follow up", sessionId="session-1")
    for _ in range(5):
        agenda.create(params, actor="jarvis", source="request")
    with pytest.raises(AgendaError, match="5 open requests per session"):
        agenda.create(params, actor="jarvis", source="request")
    with pytest.raises(AgendaError, match="require a sessionId"):
        agenda.create(JarvisAgendaCreateParams(title="No session"), actor="jarvis",
                      source="request")
    with pytest.raises(AgendaError, match="10 minutes"):
        agenda.create(params.model_copy(update={"nextCheckAt": iso(clock.now())}), actor="jarvis")
    check_at = iso(clock.now() + timedelta(minutes=10))
    item = agenda.create(params.model_copy(update={"nextCheckAt": check_at}), actor="jarvis")
    assert item.nextCheckAt == check_at
    assert agenda.counts() == (6, 0)
    clock.moment += timedelta(minutes=10)
    assert agenda.counts() == (6, 1)


def test_person_edits_win_and_stay_protected(agenda: AgendaStore, clock: _Clock) -> None:
    person = agenda.create(JarvisAgendaCreateParams(title="Person's item"), actor="person")
    mine = agenda.create(JarvisAgendaCreateParams(title="Jarvis's item"), actor="jarvis")
    agenda.update(JarvisAgendaUpdateParams(id=mine.id, title="Corrected"), actor="person")

    for item in (person, mine):
        with pytest.raises(AgendaError, match="only add notes or reschedule"):
            agenda.update(JarvisAgendaUpdateParams(id=item.id, dueAt=iso(clock.now())),
                          actor="jarvis")
        checked = agenda.update(JarvisAgendaUpdateParams(
            id=item.id, note="Checked", nextCheckAt=iso(clock.now() + timedelta(hours=1)),
            ledgerIds=["decision-1"],
        ), actor="jarvis")
        assert checked.editedBy == "jarvis"
        assert checked.history[-1].ledgerIds == ["decision-1"]
        with pytest.raises(AgendaError, match="only add notes or reschedule"):
            agenda.close(JarvisAgendaCloseParams(id=item.id), actor="jarvis")

    for status in ("done", "dropped"):
        edited = agenda.update(JarvisAgendaUpdateParams(id=mine.id, status=status), actor="person")
        assert edited.title == "Corrected"
        with pytest.raises(AgendaError, match="only add notes or reschedule"):
            agenda.update(JarvisAgendaUpdateParams(id=mine.id, status="open"), actor="jarvis")
        assert agenda.get(mine.id, actor="person") == edited


async def test_hidden_project_pauses_visibility_and_context(tmp_path: Path, clock: _Clock) -> None:
    project = tmp_path / "project"
    (project / ".snowpea").mkdir(parents=True)
    config = project / ".snowpea" / "settings.json"
    daemon = await make_daemon(tmp_path / "home", {
        "jarvis": {"enabled": True, "folder": str(tmp_path / "assistant")},
    })
    try:
        core = daemon.core
        jarvis = core.jarvis
        agenda = jarvis.agenda
        agenda.clock = clock
        item = agenda.create(JarvisAgendaCreateParams(
            title="Project follow-up", project=str(project), dueAt=iso(clock.now()),
        ), actor="jarvis")
        assert "agenda: 1 open, 1 due (agenda_list)" in _render_context(core, jarvis.session())
        config.write_text('{"jarvis":{"expose":false}}', encoding="utf-8")
        paused = agenda.get(item.id, actor="person")
        assert paused.paused and paused.status == "open" and paused.history == item.history
        assert agenda.list(JarvisAgendaListParams(), actor="jarvis") == []
        with pytest.raises(AgendaNotFound):
            agenda.get(item.id, actor="jarvis")
        with pytest.raises(AgendaNotFound):
            agenda.update(JarvisAgendaUpdateParams(id=item.id, note="Checked"), actor="jarvis")
        with pytest.raises(AgendaError, match="unknown or ambiguous"):
            agenda.create(JarvisAgendaCreateParams(title="Hidden", project=str(project)),
                          actor="jarvis")
        assert "agenda: 0 open, 0 due (agenda_list)" in _render_context(core, jarvis.session())
        config.write_text('{"jarvis":{"expose":true}}', encoding="utf-8")
        assert agenda.get(item.id, actor="jarvis") == item
        assert "agenda: 1 open, 1 due (agenda_list)" in _render_context(core, jarvis.session())
    finally:
        await daemon.stop()


@pytest.mark.parametrize(("client_kind", "remote", "kind", "reads"), [
    ("connector", False, "connector", False), ("browser", False, "browser", False),
    ("ide", True, "remote_login", True),
])
async def test_dispatcher_requires_local_person(
    tmp_path: Path, client_kind: str, remote: bool, kind: str, reads: bool,
) -> None:
    """Writes are a local person's; reads are people's (a remote web login too)."""
    paths = Paths.create(tmp_path / "home")
    dispatcher = build_dispatcher(Core(settings=Settings(), paths=paths, token="t"))
    frames: list[dict[str, Any]] = []

    async def send(frame: dict[str, Any]) -> None:
        frames.append(frame)

    conn = RpcConnection(send)
    conn.authenticated = True
    conn.client_kind = client_kind
    conn.remote_login = remote
    calls = {
        "list": {}, "get": {"id": "ag-1"}, "create": {"title": "Test"},
        "update": {"id": "ag-1", "title": "Edit"}, "close": {"id": "ag-1"},
    }
    for method, params in calls.items():
        await dispatcher._dispatch(conn, {
            "jsonrpc": "2.0", "id": 1, "method": f"jarvis.agenda.{method}",
            "params": {**params, "actor": "person"},
        })
        if reads and method in ("list", "get"):
            error = frames[-1].get("error") or {}
            assert (error.get("data") or {}).get("code") != errors.JARVIS_PERSON_ONLY, frames[-1]
            continue
        assert frames[-1]["error"]["data"] == {
            "code": errors.JARVIS_PERSON_ONLY,
            "details": {"reason": "person_only", "kind": kind},
        }
    if not reads:
        assert not (paths.home / "jarvis" / "agenda.db").exists()


async def test_tools_rpc_events_and_restart(tmp_path: Path) -> None:
    home = tmp_path / "home"
    daemon = await make_daemon(home, {
        "jarvis": {"enabled": True, "folder": str(tmp_path / "assistant")},
    })
    try:
        core = daemon.core
        session = core.jarvis.session()
        session.current_turn = "t-human"
        session.turn_origins["t-human"] = "human"
        ctx = ToolContext(session=session, core=core, backend=None)
        async with aiohttp.ClientSession() as http:
            ws = await http.ws_connect(f"http://127.0.0.1:{daemon.port}/ws")
            client = RpcClient(ws)
            client.start()
            try:
                hello = await client.ok("system.hello", {
                    "token": daemon.token, "clientKind": "ide", "clientVersion": "test",
                    "protocolVersion": PROTOCOL_VERSION,
                })
                assert "jarvisAgenda" in hello["capabilities"]
                result = await session.session_tools["agenda_add"].run(ctx, {
                    "title": "Watch the board", "detail": "x" * 2050, "kind": "mcp",
                    "action": "follow_up", "watch": {"tool": "read_board"}, "jobId": "job-1",
                    "actionable": False,
                })
                assert result.ok, result.error
                item = result.meta["item"]
                assert item["createdBy"] == item["editedBy"] == item["source"] == "jarvis"
                assert len(item["detail"]) == 2000
                assert item["jobId"] == "job-1" and item["watch"] == {"tool": "read_board"}
                assert item["tools"] == "none" and item["actionable"] is False
                item_id = item["id"]
                result = await session.session_tools["agenda_update"].run(
                    ctx, {"id": item_id, "note": "Checked", "status": "waiting_agent"},
                )
                assert result.ok and result.meta["item"]["history"][-1]["by"] == "jarvis"
                result = await session.session_tools["agenda_close"].run(
                    ctx, {"id": item_id, "outcome": "Resolved"},
                )
                assert result.ok and result.meta["item"]["status"] == "done"
                result = await session.session_tools["agenda_list"].run(ctx, {"id": item_id})
                assert result.ok and result.meta["item"]["history"][-1]["note"] == "Resolved"
                forged = await session.session_tools["agenda_add"].run(
                    ctx, {"title": "Forged", "source": "person"},
                )
                assert not forged.ok

                person = await client.ok("jarvis.agenda.create", {"title": "Person's task"})
                assert person["createdBy"] == person["source"] == "person"
                target = {"id": person["id"]}
                edited = await client.ok("jarvis.agenda.update", {**target, "title": "Updated"})
                assert edited["title"] == "Updated"
                closed = await client.ok("jarvis.agenda.close", {**target, "outcome": "Done"})
                assert closed["history"][-1]["note"] == "Done"
                assert await client.ok("jarvis.agenda.get", target) == closed
                assert (await client.ok("jarvis.agenda.list", {"kind": "mcp"}))["items"] == [
                    result.meta["item"],
                ]

                events = [frame["params"] for frame in client.notifications
                          if frame["method"] == "jarvis.agenda.changed"]
                assert events == [
                    {"id": ident, "operation": operation, "by": actor}
                    for ident, actor in ((item_id, "jarvis"), (person["id"], "person"))
                    for operation in ("create", "update", "close")
                ]
            finally:
                await client.stop()
    finally:
        await daemon.stop()

    if os.name != "nt":
        assert stat.S_IMODE((home / "jarvis" / "agenda.db").stat().st_mode) == 0o600
    daemon = await make_daemon(home)
    try:
        async with aiohttp.ClientSession() as http:
            client = await connect(http, daemon)
            try:
                assert await client.ok("jarvis.agenda.get", target) == closed
                item_after_restart = await client.ok("jarvis.agenda.get", {"id": item_id})
                assert item_after_restart == result.meta["item"]
            finally:
                await client.stop()
    finally:
        await daemon.stop()


def test_the_person_wins_over_jarvis_limits(
    agenda: AgendaStore, clock: _Clock, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The caps and the 10-minute check floor bound Jarvis, never the person."""
    monkeypatch.setattr(agenda_mod, "OPEN_LIMIT", 2)
    params = JarvisAgendaCreateParams(title="Follow up")
    first = agenda.create(params, actor="jarvis")
    agenda.close(JarvisAgendaCloseParams(id=first.id), actor="jarvis")
    agenda.create(params, actor="jarvis")
    agenda.create(params, actor="jarvis")
    with pytest.raises(AgendaError, match="2 open"):
        agenda.update(JarvisAgendaUpdateParams(id=first.id, status="open"), actor="jarvis")
    reopened = agenda.update(JarvisAgendaUpdateParams(id=first.id, status="open"),
                             actor="person")
    assert reopened.status == "open" and reopened.editedBy == "person"
    soon = iso(clock.now() + timedelta(minutes=1))
    assert agenda.update(JarvisAgendaUpdateParams(id=first.id, nextCheckAt=soon),
                         actor="person").nextCheckAt == soon
    person = agenda.create(params.model_copy(update={"nextCheckAt": soon}), actor="person")
    assert person.nextCheckAt == soon


def test_free_form_fields_are_bounded(agenda: AgendaStore) -> None:
    with pytest.raises(AgendaError, match="watch is longer"):
        agenda.create(JarvisAgendaCreateParams(title="w", watch={"x": "y" * 5000}),
                      actor="jarvis")
    for key in ("jobId", "sessionId"):
        with pytest.raises(AgendaError, match=f"{key} is longer"):
            agenda.create(JarvisAgendaCreateParams(title="w", **{key: "j" * 300}),
                          actor="jarvis")
    item = agenda.create(JarvisAgendaCreateParams(title="w"), actor="jarvis")
    with pytest.raises(AgendaError, match="watch is longer"):
        agenda.update(JarvisAgendaUpdateParams(id=item.id, watch={"x": "y" * 5000}),
                      actor="person")


AGENDA_FILES = ("jarvis/agenda.db", "jarvis/agenda.db-journal")


@pytest.mark.parametrize("rel", AGENDA_FILES)
def test_agent_file_tools_cannot_touch_the_agenda_db(rel: str) -> None:
    """Jarvis state: no agent writes it in any mode (empty lists = only the
    always-on control plane), and the classifier never lets one read or write it."""
    path = f"{HOME}/{rel}"
    for tool, args, tags in (
        ("write_file", {"path": path, "content": "x"}, ("config",)),
        ("edit_file", {"path": path, "old_string": "a", "new_string": "b"}, ("config",)),
        ("delete_file", {"path": path}, ("config",)),
    ):
        verdict = check_call(tool, args, Lists(), _check_ctx(), tags=tags)
        assert verdict.blocked and verdict.by == "security", (tool, verdict)
    for line in (f"truncate -s 0 ~/.snowpea/{rel}", f"cp {WORK}/x.db {path}"):
        verdict = check_command(line, Lists(), _check_ctx(), cwd=Path(WORK))
        assert verdict.blocked, line
    hit = cp.control_plane_effect(path, "write", home=HOME, user_home=USER)
    assert hit is not None and hit.verdict == "blocked"
    for tool, tags in (("read_file", ("read",)), ("write_file", ("write",))):
        verdict = classify(ClassifyRequest(
            tool=tool, args={"path": path}, tags=tags, workdir=WORK, home=HOME,
            user_home=USER, session_id="s-1"))
        assert verdict.classification == "never", (tool, verdict)


async def test_jarvis_reads_its_agenda_only_through_its_tools(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home", {
        "jarvis": {"enabled": True, "folder": str(tmp_path / "assistant")},
    })
    try:
        core = daemon.core
        jarvis = core.jarvis.session()
        core.jarvis.agenda.create(JarvisAgendaCreateParams(title="x"), actor="jarvis")
        db = Path(core.paths.home) / "jarvis" / "agenda.db"
        assert db.exists()
        for tool, tag in (("read_file", "read"), ("write_file", "write")):
            assert jarvis_tools.guard_call(core, jarvis, tool, tag, {"path": str(db)}), tool
    finally:
        await daemon.stop()
