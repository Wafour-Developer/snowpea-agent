"""M90 WP24: deterministic agenda watches, MCP read probes (L14), the cheap tick and the
sync workers' token accounting (§18.11.5).

The loop runs on the real daemon core with a hand-moved clock (the harness of
``test_m90_loop``); the MCP servers are a scripted fake behind
``watches.call_tool`` / ``is_read_tool`` / ``server_known``.  The confirmation tests
use the proposals rig (a real Jarvis session, cards and approvals).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from test_m90_loop import Harness, harness  # noqa: F401 - the fixture
from test_m90_proposals import Rig, _person, fake_chat, rig  # noqa: F401 - fixtures

from snowpea_core.jarvis import agenda_sync, tasks, watch_spec, watches
from snowpea_core.jarvis.agenda import AgendaError
from snowpea_core.jarvis.clock import iso
from snowpea_core.scheduler.jobs import Job
from snowpea_core.scheduler.scheduler import _Collector
from snowpea_core.server.protocol import (
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisAgendaListParams,
)


class FakeMcp:
    """What ``watches`` sees of the MCP servers."""

    def __init__(self) -> None:
        self.read: set[tuple[str, str]] = {("jira", "list")}
        self.results: dict[tuple[str, str], str] = {("jira", "list"): "A"}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.delay = 0.0
        self.fail: BaseException | None = None
        self.live = 0
        self.peak = 0

    async def call(self, core: Any, server: str, tool: str, args: dict[str, Any]) -> str:
        self.calls.append((server, tool, args))
        self.live += 1
        self.peak = max(self.peak, self.live)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail is not None:
                raise self.fail
            return self.results[(server, tool)]
        finally:
            self.live -= 1


@pytest.fixture
def mcp(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMcp]:
    fake = FakeMcp()
    monkeypatch.setattr(watches, "call_tool", fake.call)
    monkeypatch.setattr(watches, "is_read_tool",
                        lambda _core, server, tool: (server, tool) in fake.read)
    monkeypatch.setattr(watches, "server_known", lambda _core, _server: True)
    yield fake


def probe(title: str = "Jira board", server: str = "jira", tool: str = "list",
          path: str | None = None, **args: Any) -> JarvisAgendaCreateParams:
    spec: dict[str, Any] = {"server": server, "tool": tool, "args": args}
    if path is not None:
        spec["path"] = path
    return JarvisAgendaCreateParams(title=title, kind="mcp", action="watch",
                                    watch={"probe": spec})


def add(h: Harness, params: JarvisAgendaCreateParams) -> Any:
    return h.service.agenda.create(params, actor="person")


def snooze(h: Harness, *items: Any) -> None:
    """What Jarvis does with a due item it looked at: the next check is far off."""
    from snowpea_core.server.protocol import JarvisAgendaUpdateParams

    for item in items:
        h.service.agenda.update(JarvisAgendaUpdateParams(
            id=item.id, nextCheckAt=iso(h.clock.now() + timedelta(days=30))), actor="person")


async def settle(h: Harness) -> int:
    """One regular tick that takes the items the person just added; returns the wake count.

    A person's new item is news to the first review, so that tick wakes once; the tests
    count wakes from here.
    """
    before = len(h.wakes)
    await h.regular()
    if len(h.wakes) > before:
        await h.finish()
    return len(h.wakes)


def state_of(h: Harness, item_id: str) -> dict[str, Any]:
    return watch_spec.state_of(h.service.agenda.get(item_id, actor="person").watch or {})


# -- the spec ------------------------------------------------------------------------------


def test_a_watch_is_one_known_condition_or_only_a_mark() -> None:
    assert watch_spec.parse(None) is None
    assert watch_spec.parse({"event": "e1", "start": "x"}) is None  # a calendar mark
    assert watch_spec.parse({"repeat": {"every": "week"}}) is None  # WP22's to-do rule
    assert watch_spec.parse({"repeat": 1, "probe": {"server": "!"}}) is None  # repeat wins
    assert watch_spec.parse({"session": "s-1"}) == watch_spec.SessionWatch("s-1", "idle")
    assert watch_spec.parse({"item": "ag-1"}) == watch_spec.ItemWatch("ag-1")
    cond = watch_spec.parse({"probe": {"server": "jira", "tool": "list", "path": "a.0.b"}})
    assert cond == watch_spec.ProbeWatch("jira", "list", {}, "a.0.b")
    for bad in (
        {"session": "s-1", "until": "bogus"}, {"session": 7}, {"item": ""},
        {"session": "s-1", "item": "ag-1"}, {"probe": "jira"},
        {"probe": {"server": "bad name", "tool": "x"}}, {"probe": {"server": "j", "tool": "a b"}},
        {"probe": {"server": "j", "tool": "t", "args": []}},
        {"probe": {"server": "j", "tool": "t", "args": {"x": "y" * 2000}}},
    ):
        with pytest.raises(watch_spec.WatchError):
            watch_spec.parse(bad)
    assert watch_spec.pick({"a": [{"b": 5}]}, "a.0.b") == 5
    assert watch_spec.pick({"a": []}, "a.0.b") is None


async def test_the_store_refuses_a_malformed_watch(harness: Harness) -> None:  # noqa: F811
    with pytest.raises(AgendaError, match="until"):
        add(harness, JarvisAgendaCreateParams(
            title="x", watch={"session": "s-1", "until": "bogus"}))
    with pytest.raises(AgendaError, match="one condition"):
        add(harness, JarvisAgendaCreateParams(title="x", watch={"session": "s", "item": "i"}))


# -- the cheap tick: 200 items, 2 changes ---------------------------------------------------


async def test_200_items_with_2_changes_wake_jarvis_for_2(harness: Harness) -> None:  # noqa: F811
    h = harness
    await h.start()
    h.core.settings.jarvis.proactive.error = False
    a = await h.session("a")
    b = await h.session("b")
    quiet = [add(h, JarvisAgendaCreateParams(
        title=f"waits for s-none-{n}", action="watch",
        watch={"session": f"s-none-{n}", "until": "error"})) for n in range(198)]
    mine = [add(h, JarvisAgendaCreateParams(
        title=f"waits for {s.id}", action="watch",
        watch={"session": s.id, "until": "error"})) for s in (a, b)]
    assert h.service.agenda.counts()[0] == 200

    base = await settle(h)
    tokens = h.loop.tokens_today()
    await h.regular()  # nothing changed: no model call at all
    assert len(h.wakes) == base and h.ticks()[-1]["quiet"] is True
    assert h.loop.tokens_today() == tokens

    await h.activity(a, "t2", "error")
    await h.activity(b, "t2", "error")
    await h.poll(150)
    assert len(h.wakes) == base + 1
    text = h.wakes[-1]
    assert "Due agenda items (2 of 200 open)" in text
    assert all(item.id in text for item in mine)
    assert not any(item.id in text for item in quiet)
    assert text.count("(agenda_list") == 2  # each item: its lines and one pointer
    note = h.service.agenda.get(mine[0].id, actor="person").history[-1]
    assert note.note == f"watch: session {a.id} is error"
    assert state_of(h, mine[0].id)["met"] is True
    await h.finish()
    assert h.ticks()[-1]["due"] == 2
    snooze(h, *mine)

    # The condition stays true: nothing new, nothing woken for.
    await h.regular()
    assert len(h.wakes) == base + 1


async def test_a_session_condition_that_clears_can_fire_again(harness: Harness) -> None:  # noqa: F811
    h = harness
    await h.start()
    h.core.settings.jarvis.proactive.error = False
    session = await h.session("a")
    item = add(h, JarvisAgendaCreateParams(
        title="until it fails", action="watch", watch={"session": session.id, "until": "error"}))
    base = await settle(h)
    await h.activity(session, "t2", "error")
    await h.poll(150)
    assert state_of(h, item.id)["met"] is True and len(h.wakes) == base + 1
    await h.finish()
    snooze(h, item)
    await h.activity(session, "t3", "complete")
    await h.poll(300)
    assert state_of(h, item.id)["met"] is False and len(h.wakes) == base + 1
    await h.activity(session, "t4", "error")
    await h.poll(150)
    assert state_of(h, item.id)["met"] is True and len(h.wakes) == base + 2


async def test_a_session_of_a_hidden_project_does_not_exist_for_a_watch(
    harness: Harness,  # noqa: F811
) -> None:
    h = harness
    await h.start()
    h.core.settings.jarvis.proactive.error = False
    secret = await h.session("secretproj", hidden=True)
    item = add(h, JarvisAgendaCreateParams(
        title="watch the secret", action="watch",
        watch={"session": secret.id, "until": "error"}))
    base = await settle(h)
    await h.activity(secret, "t2", "error")
    await h.poll(150)
    assert len(h.wakes) == base
    assert state_of(h, item.id) == {}


async def test_an_item_watch_fires_when_the_other_item_closes(harness: Harness) -> None:  # noqa: F811
    h = harness
    await h.start()
    first = add(h, JarvisAgendaCreateParams(title="first"))
    second = add(h, JarvisAgendaCreateParams(
        title="after first", action="watch", watch={"item": first.id}))
    base = await settle(h)
    h.service.agenda.close(JarvisAgendaCloseParams(id=first.id, outcome="done"), actor="person")
    await h.poll(150)
    assert len(h.wakes) == base + 1 and second.id in h.wakes[-1]
    assert f"agenda item {first.id} is closed" in h.wakes[-1]


async def test_marks_and_repeat_rules_are_not_conditions(harness: Harness) -> None:  # noqa: F811
    h = harness
    await h.start()
    marks = [
        add(h, JarvisAgendaCreateParams(title="m1", watch={"event": "e1", "start": "x"})),
        add(h, JarvisAgendaCreateParams(title="m2", watch={"repeat": {"every": "week"}})),
    ]
    before = [h.service.agenda.get(i.id, actor="person") for i in marks]
    base = await settle(h)
    await h.regular()
    assert len(h.wakes) == base
    assert [h.service.agenda.get(i.id, actor="person") for i in marks] == before


# -- read probes ----------------------------------------------------------------------------


async def test_a_probe_wakes_only_when_the_result_changed(harness: Harness, mcp: FakeMcp) -> None:  # noqa: F811
    h = harness
    await h.start()
    item = add(h, probe())
    base = await settle(h)  # the first call is the baseline
    assert len(mcp.calls) == 1
    assert state_of(h, item.id)["hash"]
    await h.regular()
    assert len(mcp.calls) == 2 and len(h.wakes) == base  # same result
    mcp.results[("jira", "list")] = "B"
    await h.regular()
    assert len(mcp.calls) == 3 and len(h.wakes) == base + 1
    assert item.id in h.wakes[-1] and "the probe's result changed" in h.wakes[-1]
    assert h.ticks()[-1]["probes"] == 1
    # Nothing the server returned is kept or shown.
    stored = json.dumps(h.service.agenda.get(item.id, actor="person").model_dump())
    assert '"B"' not in stored and "B" not in state_of(h, item.id).values()
    await h.finish()


async def test_a_probe_compares_only_the_json_path_the_item_names(
    harness: Harness, mcp: FakeMcp,  # noqa: F811
) -> None:
    h = harness
    await h.start()
    add(h, probe(path="board.open"))
    mcp.results[("jira", "list")] = json.dumps({"board": {"open": 3}, "now": 1})
    base = await settle(h)
    mcp.results[("jira", "list")] = json.dumps({"board": {"open": 3}, "now": 2})
    await h.regular()
    assert len(h.wakes) == base  # only noise changed
    mcp.results[("jira", "list")] = json.dumps({"board": {"open": 4}, "now": 3})
    await h.regular()
    assert len(h.wakes) == base + 1
    await h.finish()


async def test_a_probe_is_not_repeated_within_ten_minutes(harness: Harness, mcp: FakeMcp) -> None:  # noqa: F811
    h = harness
    await h.start()
    add(h, probe())
    now = h.clock.now()
    await h.loop.watches.probes(now)
    await h.loop.watches.probes(now + timedelta(minutes=5))
    assert len(mcp.calls) == 1
    await h.loop.watches.probes(now + timedelta(minutes=11))
    assert len(mcp.calls) == 2


async def test_at_most_five_probes_a_tick_and_three_at_a_time(
    harness: Harness, mcp: FakeMcp,  # noqa: F811
) -> None:
    h = harness
    await h.start()
    for n in range(8):
        add(h, probe(f"board {n}", n=n))
    mcp.delay = 0.02
    now = h.clock.now()
    report = await h.loop.watches.probes(now)
    assert report.probed == 5 and len(mcp.calls) == 5
    assert mcp.peak == 3
    first = {c[2]["n"] for c in mcp.calls}
    # The three that did not get a turn go first next time.
    later = now + timedelta(hours=1)
    await h.loop.watches.probes(later)
    assert len(mcp.calls) == 10
    assert {c[2]["n"] for c in mcp.calls[5:8]} == set(range(8)) - first
    h.core.settings.jarvis.agenda.mcp.probesPerTick = 0
    assert (await h.loop.watches.probes(later + timedelta(hours=1))).probed == 0
    assert len(mcp.calls) == 10


async def test_a_probe_that_hangs_or_fails_is_reported_once(
    harness: Harness, mcp: FakeMcp, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    h = harness
    await h.start()
    monkeypatch.setattr(watches, "TIMEOUT_SEC", 0.05)
    item = add(h, probe())
    mcp.delay = 5.0
    base = await settle(h)
    assert "the probe failed (timeout)" in h.wakes[-1]
    snooze(h, item)
    await h.regular()  # still failing: not woken for again
    assert len(mcp.calls) == 2 and len(h.wakes) == base
    assert state_of(h, item.id)["failed"] is True
    mcp.delay = 0.0
    await h.regular()  # recovered: a baseline, no wake
    assert state_of(h, item.id)["failed"] is False and len(h.wakes) == base


async def test_only_a_read_tagged_tool_is_ever_called(harness: Harness, mcp: FakeMcp) -> None:  # noqa: F811
    h = harness
    await h.start()
    add(h, probe("sends mail", tool="send"))
    mcp.results[("jira", "send")] = "sent"
    await settle(h)
    assert mcp.calls == []  # never called
    assert "the probe failed (not tagged read)" in h.wakes[-1]


# -- the person's one press -----------------------------------------------------------------


async def test_a_jarvis_probe_needs_one_press_per_server(rig: Rig, mcp: FakeMcp) -> None:  # noqa: F811
    await rig.jarvis_on()
    mcp.read.add(("sentry", "issues"))
    mcp.results[("sentry", "issues")] = "0"
    watch = {"probe": {"server": "jira", "tool": "list", "args": {}}}
    result = await rig.tool("agenda_add", {
        "title": "Jira board", "kind": "mcp", "action": "watch", "watch": watch})
    assert result.ok, result.error
    assert "waits until the person confirms reading jira" in result.output
    [request] = rig.pending()
    assert request.proposal is not None and request.proposal.kind == "mcp_probe"
    assert "jira" in request.proposal.title
    desk_watches = rig.service.loop.watches
    now = rig.clock.now()
    report = await desk_watches.probes(now)
    assert report.unconfirmed == 1 and report.probed == 0 and mcp.calls == []

    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"))
    await rig.settled(request.proposal.id, "confirmed")
    assert watches.confirmed_servers(rig.service) == {"jira"}
    report = await desk_watches.probes(now + timedelta(hours=1))
    assert report.probed == 1 and len(mcp.calls) == 1

    # Another probe of the same server needs no new card; another server does.
    again = await rig.tool("agenda_add", {
        "title": "Jira again", "kind": "mcp", "action": "watch", "watch": watch})
    assert "waits" not in again.output and rig.pending() == []
    other = await rig.tool("agenda_add", {
        "title": "Sentry", "kind": "mcp", "action": "watch",
        "watch": {"probe": {"server": "sentry", "tool": "issues"}}}, same_turn=True)
    assert "waits until the person confirms reading sentry" in other.output \
        or "does not run until the person confirms reading sentry" in other.output


async def test_declining_the_card_means_the_probe_never_runs(rig: Rig, mcp: FakeMcp) -> None:  # noqa: F811
    await rig.jarvis_on()
    await rig.tool("agenda_add", {
        "title": "Jira board", "kind": "mcp", "action": "watch",
        "watch": {"probe": {"server": "jira", "tool": "list"}}})
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s",
                                     conn=_person("tui"))
    await rig.settled(request.proposal.id, "declined")
    for hours in (1, 2, 3):
        report = await rig.service.loop.watches.probes(rig.clock.now() + timedelta(hours=hours))
        assert report.probed == 0
    assert mcp.calls == [] and watches.confirmed_servers(rig.service) == set()


async def test_a_probe_the_person_made_needs_no_card(rig: Rig, mcp: FakeMcp) -> None:  # noqa: F811
    await rig.jarvis_on()
    rig.service.agenda.create(probe(), actor="person")
    report = await rig.service.loop.watches.probes(rig.clock.now())
    assert report.probed == 1 and report.unconfirmed == 0 and rig.pending() == []


async def test_jarvis_cannot_probe_a_tool_that_is_not_tagged_read(
    rig: Rig, mcp: FakeMcp,  # noqa: F811
) -> None:
    await rig.jarvis_on()
    result = await rig.tool("agenda_add", {
        "title": "x", "kind": "mcp", "action": "watch",
        "watch": {"probe": {"server": "jira", "tool": "delete_issue"}}})
    assert not result.ok and "not tagged read" in (result.error or "")
    assert rig.service.agenda.list(
        JarvisAgendaListParams(), actor="person") == []


# -- the loop calls the agenda sync ---------------------------------------------------------


async def test_the_tick_syncs_the_agenda_every_five_minutes(harness: Harness) -> None:  # noqa: F811
    h = harness
    await h.start()
    calls: list[int] = []

    async def counted() -> None:
        calls.append(1)

    h.service.sync_agenda = counted  # type: ignore[method-assign]
    await h.poll()
    await h.poll(10)
    assert len(calls) == 1
    await h.poll(301)
    assert len(calls) == 2


# -- worker tokens -------------------------------------------------------------------------


async def test_a_workers_tokens_are_counted_from_its_usage_events() -> None:
    collector = _Collector()
    await collector.notify("session.event", {"kind": "usage", "payload": {
        "inputTokens": 40, "outputTokens": 2}})
    await collector.notify("session.event", {"kind": "usage", "payload": {"inputTokens": 5}})
    assert collector.tokens == 47


async def test_sync_workers_count_toward_the_loop_share_and_pause_when_it_is_spent(
    harness: Harness, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    h = harness
    await h.start()
    h.core.settings.jarvis.budget.dailyTokens = 1000  # the loop's share is 0.4: 400
    runs: list[str] = []

    async def run_isolated(core: Any, service: Any, **kwargs: Any) -> Any:
        runs.append(kwargs["job_id"])
        start = iso(h.clock.now() + timedelta(hours=2))
        end = iso(h.clock.now() + timedelta(hours=3))
        answer = {"events": [{"id": "e1", "start": start, "end": end, "title": "Standup",
                              "attendeeCount": 0}]}
        # P4 review (§8): a worker settles its tokens itself (run_worker), on the
        # daily allowance and, for a sync worker (share), the loop's share.
        assert kwargs.get("share") is True
        tasks.settle_tokens(core, 300, share=True)
        return tasks.WorkerResult("ok", json.dumps(answer), "s-fake", 300)

    monkeypatch.setattr(agenda_sync, "service_of", lambda _core: h.service)
    monkeypatch.setattr(agenda_sync.tasks, "run_isolated", run_isolated)
    monkeypatch.setattr(agenda_sync, "connected_tools", lambda _core, _kind: ["cal_list"])
    job = Job(spec="every 30m", task="calendar_sync", target="jarvis-task",
              target_data={"kind": "calendar_sync", "title": "Calendar"})
    status, line, _ = await agenda_sync.run_sync(h.core, job, None)
    assert status == "ok" and "paused" not in line
    [shown] = [i for i in h.service.agenda.list(JarvisAgendaListParams(), actor="person")
               if i.source == "calendar"]
    assert h.loop.tokens_today() == 300 and not h.loop.share_spent()
    await agenda_sync.run_sync(h.core, job, None)
    assert h.loop.tokens_today() == 600 and h.loop.share_spent()
    assert len(runs) == 2

    status, line, _ = await agenda_sync.run_sync(h.core, job, None)
    assert status == "ok" and line.endswith("paused: budget")
    assert len(runs) == 2  # no worker started
    assert h.service.agenda.state_get("calendar.sync")["status"] == "paused: budget"
    history = h.service.agenda.get(shown.id, actor="person").history
    assert [e.note for e in history if e.note and "paused: budget" in e.note] == [
        history[-1].note]
    await agenda_sync.run_sync(h.core, job, None)
    again = h.service.agenda.get(shown.id, actor="person").history
    assert len(again) == len(history)  # one line a day, not one per sync
    # A new day: the share is fresh and the syncs run again.
    h.clock.advance(24 * 3600)
    assert not h.loop.share_spent()


def test_the_probe_settings_default_to_five() -> None:
    from snowpea_core.config.settings import Settings

    assert Settings().jarvis.agenda.mcp.probesPerTick == 5
