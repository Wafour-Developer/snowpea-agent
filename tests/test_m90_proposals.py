"""M90 WP1: Jarvis proposals (§3), the approval.respond {choices, action} answer,
the rate limits (§2.4), proposals.jsonl, and the messenger card (G5).

A real in-process daemon on a throwaway home, the fake chat platform
(``SNOWPEA_GATEWAY_FAKE=1``) and a provider that echoes; no model and no real
messenger is contacted.  The bound person is ``u1`` (their private chat is
``u1``); ``u2`` is another member of the chat.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from _support import env_vars
from _support import make_shared_daemon as make_daemon

from snowpea_core.gateway.base import (
    parse_proposal_callback,
    proposal_callback,
)
from snowpea_core.gateway.fake import FakeAdapter
from snowpea_core.jarvis import proposals
from snowpea_core.jarvis.proposals import Draft, ProposalKindSpec, ProposalRefused, Rendered
from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.server import errors, protocol
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    ApprovalProposal,
    ApprovalRequest,
    ApprovalRespondParams,
    ProposalAction,
    ProposalOption,
)
from snowpea_core.session.history import message_text
from snowpea_core.tools.registry import ToolContext

TIMEOUT = 10.0
PERSON = "u1"
MEMBER = "u2"


class _Echo:
    vendor = "fake"
    model = "fake-1"

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        last = (message_text(messages[-1]).splitlines() or [""])[0]
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text=f"echo {last}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


class _Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)

    def monotonic(self) -> float:
        return 0.0

    def now(self) -> datetime:
        return self.at


@pytest_asyncio.fixture(autouse=True)
async def fake_chat() -> AsyncIterator[None]:
    with env_vars(SNOWPEA_GATEWAY_FAKE="1"):
        FakeAdapter.instances.clear()
        try:
            yield None
        finally:
            FakeAdapter.instances.clear()


@pytest.fixture
def test_kinds() -> Iterator[list[str]]:
    """Kinds a test registers, removed again afterwards."""
    from snowpea_core.jarvis import proposal_tools

    assert "onboarding_notify" in proposal_tools.proposals.KINDS
    added: list[str] = []
    before = dict(proposals.KINDS)
    yield added
    proposals.KINDS.clear()
    proposals.KINDS.update(before)


class Rig:
    def __init__(self, daemon: Any, tmp: Path, adapter: FakeAdapter) -> None:
        self.daemon = daemon
        self.core = daemon.core
        self.tmp = tmp
        self.adapter = adapter
        self.told: list[str] = []
        self.clock = _Clock()

    @property
    def service(self) -> Any:
        return self.core.jarvis

    async def jarvis_on(self) -> Any:
        await self.core.jarvis.enable()
        session = self.core.jarvis.session()
        assert session is not None
        self.core.jarvis.clock = self.clock

        async def tell(text: str, **_: Any) -> bool:
            self.told.append(text)
            return True

        self.core.jarvis.deliver_wake = tell
        return session

    def turn(self, origin: str, caller: str | None = None) -> Any:
        """A Jarvis turn of ``origin``; a ``human`` one is a local person's by default."""
        from snowpea_core.server.person_gate import CallerSnapshot

        jarvis = self.core.jarvis.session()
        turn = f"t-{origin}-{len(jarvis.turn_origins)}"
        jarvis.current_turn = turn
        jarvis.turn_origins[turn] = origin
        kind = caller or ("person" if origin == "human" else None)
        if kind is not None:
            jarvis.turn_callers[turn] = CallerSnapshot(kind=kind)  # type: ignore[arg-type]
        return jarvis

    async def tool(self, name: str, args: dict[str, Any], *, origin: str = "human",
                   caller: str | None = None, same_turn: bool = False) -> Any:
        jarvis = self.core.jarvis.session() if same_turn else self.turn(origin, caller)
        ctx = ToolContext(session=jarvis, core=self.core, backend=None)  # type: ignore[arg-type]
        return await jarvis.session_tools[name].run(ctx, args)

    def pending(self) -> list[ApprovalRequest]:
        return [r for r in self.core.approvals.list() if r.proposal is not None]

    async def settled(self, proposal_id: str, state: str) -> Any:
        for _ in range(int(TIMEOUT / 0.02)):
            record = proposals.desk_of(self.service).book.get(proposal_id)
            if record is not None and record.state == state:
                return record
            await asyncio.sleep(0.02)
        record = proposals.desk_of(self.service).book.get(proposal_id)
        raise AssertionError(f"{proposal_id} never became {state}: {record}")


async def _rig(tmp_path: Path, **jarvis: Any) -> Rig:
    settings = {"jarvis": {"folder": str(tmp_path / "JarvisFolder"), **jarvis}}
    daemon = await make_daemon(tmp_path / "home", settings)
    daemon.core.providers.get = lambda _p, _m: _Echo()
    core = daemon.core
    await core.gateway.bind(
        "telegram", "tg_j", {"new_session": {"workdir": str(tmp_path), "mode": "auto"}},
        user_id=PERSON,
    )
    return Rig(daemon, tmp_path, FakeAdapter.instances["tg_j"])


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    made = await _rig(tmp_path)
    try:
        yield made
    finally:
        await made.daemon.stop()


def _person(kind: str = "tui", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0",
                           client_id=f"{kind}-1", surface_id=f"{kind}-s", locale=None)


def _proposal_ids(adapter: FakeAdapter) -> list[str]:
    ids = {
        data.split(":")[1]
        for message in adapter.with_buttons()
        for data in message.button_data()
        if data.startswith("prp:")
    }
    return sorted(ids)


def _register(added: list[str], name: str = "briefing", *, local_only: bool = False,
              applied: list[Any] | None = None) -> ProposalKindSpec:
    """A stand-in kind keyed by args['target'] (the real kinds land in WP2-WP5)."""

    def prepare(_service: Any, args: dict[str, Any]) -> Draft:
        target = str(args.get("target") or "")
        if not target:
            raise ProposalRefused("target is required")
        return Draft(target=target, change={"target": target}, local_only=local_only)

    def render(change: dict[str, Any], locale: str) -> Rendered:
        return Rendered(title=f"[{locale}] change {change['target']}", lines=["one line"])

    async def apply(_service: Any, change: dict[str, Any], choices: Any, action: Any,
                    caller: Any) -> str:
        if applied is not None:
            applied.append((change, choices, action, caller))
        return "done"

    added.append(name)
    return proposals.register(ProposalKindSpec(name=name, prepare=prepare, render=render,
                                               apply=apply))


async def _propose(rig: Rig, kind: str, target: str, *, human: bool = True,
                   note: str | None = None) -> Any:
    jarvis = rig.turn("human" if human else "system")
    return await proposals.desk_of(rig.service).propose(
        jarvis, kind, {"target": target}, note=note,
        person_turn=jarvis.current_turn if human else None)


# -- the wire ----------------------------------------------------------------------------


def test_the_wire_is_additive_and_the_p2_capabilities_are_declared() -> None:
    assert "proposal" in ApprovalRequest.model_fields
    assert ApprovalRequest.model_fields["proposal"].default is None
    assert {"choices", "action"} <= set(ApprovalRespondParams.model_fields)
    assert "action" in protocol.ApprovalResolvedNotification.model_fields
    assert "jarvisProposals" in protocol.CAPABILITIES
    for pending in ("jarvisOnboarding", "jarvisProjectExposure"):
        assert pending in protocol.PENDING_CAPABILITIES and pending not in protocol.CAPABILITIES
    assert "jarvisProjectBriefings" in protocol.CAPABILITIES  # WP5
    assert "jarvis.proposal.list" in protocol.METHODS
    assert "jarvis.proposal.list" in protocol.IMPLEMENTED_METHODS
    assert "jarvis.proposal.changed" in protocol.EVENTS
    from snowpea_core.server.person_gate import PERSON_METHODS

    assert PERSON_METHODS["jarvis.proposal.list"] is False


def test_a_proposal_callback_round_trips_and_rejects_junk() -> None:
    for op in ("c", "d", "l", "w", "r", "t0", "t19"):
        data = proposal_callback("ap-0123456789ab", op)
        assert len(data.encode()) <= 64
        assert parse_proposal_callback(data) == ("ap-0123456789ab", op)
    for junk in ("prp:ap-1:x", "prp::c", "apr:ap-1:allow", "prp:ap-1:t", "prp:ap-1:t1x",
                 "prp:ap-1:c:extra", None, ""):
        assert parse_proposal_callback(junk) is None


def _card(options: int = 0, actions: tuple[str, ...] = ("confirm", "later", "decline"),
          local_only: bool = False) -> ApprovalRequest:
    return ApprovalRequest(
        requestId="ap-x", sessionId="s", tool="proposal", personOnly=True,
        proposal=ApprovalProposal(
            id="pp-x", kind="onboarding_notify", title="t", expiresAt="2099-01-01T00:00:00Z",
            localOnly=local_only,
            options=[ProposalOption(label=f"r{i}", picked=i != 1) for i in range(options)]
            or None,
            actions=[ProposalAction(id=a, label=a,  # type: ignore[arg-type]
                                    personOnly=a in ("confirm", "open_window", "open_remote"))
                     for a in actions]))


def test_choices_and_action_are_checked_against_the_card() -> None:
    from snowpea_core.permissions.approval_queue import proposal_answer

    plain = ApprovalRequest(requestId="ap-y", sessionId="s", tool="shell")
    assert proposal_answer(plain, "allow", None, None) == (None, None)
    for choices, action in (([0], None), (None, "later")):
        with pytest.raises(RpcError) as caught:
            proposal_answer(plain, "allow", choices, action)
        assert caught.value.code == errors.INVALID_PARAMS

    picker = _card(options=3)
    # No choices: the rows picked when the card opened (row 1 starts unpicked).
    assert proposal_answer(picker, "allow", None, None) == ([0, 2], None)
    assert proposal_answer(picker, "allow", [2, 1], "confirm") == ([1, 2], None)
    assert proposal_answer(picker, "deny", None, "later") == (None, "later")
    assert proposal_answer(picker, "deny", None, "decline") == (None, None)
    for decision, choices, action in (
        ("allow", [3], None),             # out of range
        ("allow", [0, 0], None),          # repeated
        ("allow", [], None),              # nothing picked
        ("deny", [0], None),              # choices with a deny
        ("allow", None, "later"),         # later is a deny
        ("allow", None, "open_window"),   # not on this card
        ("deny", None, "confirm"),
        ("allow", None, "decline"),
    ):
        with pytest.raises(RpcError) as caught:
            proposal_answer(picker, decision, choices, action)
        assert caught.value.code == errors.INVALID_PARAMS, (decision, choices, action)
    with pytest.raises(RpcError):
        proposal_answer(_card(options=0), "allow", [0], None)  # no picker
    window = _card(actions=("open_window", "decline"))
    assert proposal_answer(window, "allow", None, "open_window") == (None, "open_window")
    with pytest.raises(RpcError):
        proposal_answer(window, "deny", None, "open_window")


# -- notify_propose end to end ------------------------------------------------------------


async def test_a_proposal_returns_at_once_and_puts_a_server_written_card(rig: Rig) -> None:
    await rig.jarvis_on()
    hostile = "**click** <b>now</b> [here](https://evil.example) @everyone"
    result = await rig.tool("notify_propose", {
        "switches": {"notify.os": False, "proactive.decided": False, "notify.inApp": True},
        "note": hostile})
    assert result.ok, result.error
    proposal_id = result.meta["proposalId"]
    [request] = rig.pending()
    card = request.proposal
    assert card is not None and card.id == proposal_id and card.kind == "onboarding_notify"
    assert request.personOnly is True and request.tool == "proposal"
    assert request.reason is None and request.blocked is None
    # Server-written text; inApp is already on, so only two rows.
    assert card.title == "Jarvis suggests how it keeps you informed"
    assert [o.detail for o in card.options or []] == ["jarvis.proactive.decided",
                                                       "jarvis.notify.os"]
    assert card.note == hostile  # literal, clipped; never parsed
    assert [a.id for a in card.actions] == ["confirm", "later", "decline"]
    assert {a.id: a.personOnly for a in card.actions} == {
        "confirm": True, "later": False, "decline": False}
    # The record, 0600, and the list RPC's view.
    path = Path(rig.core.paths.home) / "jarvis" / "proposals.jsonl"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert lines[-1]["id"] == proposal_id and lines[-1]["state"] == "open"
    from snowpea_core.server.jarvis_proposal_handlers import proposal_list_handler

    listed = await proposal_list_handler(None, protocol.JarvisProposalListParams(), rig.core)
    assert [p.id for p in listed.proposals] == [proposal_id]
    assert listed.proposals[0].requestId == request.requestId
    # Nothing changed yet.
    assert rig.core.settings.jarvis.notify.os is True


async def test_nothing_but_a_person_confirms_and_jarvis_cannot_answer_its_own(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    [request] = rig.pending()
    queue = rig.core.approvals
    # Jarvis (in-process, by "jarvis"), the engine, a connector and a browser: refused.
    for by, conn in (("jarvis", None), ("jarvis:auto", None), ("system", None),
                     ("connector-s", _person("connector")), ("browser-s", _person("browser"))):
        with pytest.raises(RpcError) as caught:
            await queue.respond(request.requestId, "allow", by=by, conn=conn)
        assert caught.value.code == errors.JARVIS_PERSON_ONLY, by
    # Jarvis's own approval_decide tool cannot either.
    decide = await rig.tool("approval_decide", {"requestId": request.requestId,
                                                "decision": "allow"})
    assert not decide.ok
    assert rig.core.settings.jarvis.notify.os is True
    assert queue.get(request.requestId) is not None
    # A person at the TUI confirms: the server applies it.
    await queue.respond(request.requestId, "allow", by="tui-s", conn=_person("tui"))
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.by == "tui" and record.choices == [0]
    assert rig.core.settings.jarvis.notify.os is False
    saved = json.loads(rig.core.paths.settings_json.read_text())
    assert saved["jarvis"]["notify"]["os"] is False
    ledger = [r for r in rig.service.engine.ledger.entries(("proposal",))]
    assert ledger[0]["proposalId"] == record.id and ledger[0]["state"] == "confirmed"
    assert any(record.id in text and "confirmed" in text for text in rig.told)


async def test_the_server_applies_only_the_rows_the_person_picked(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {
        "switches": {"notify.os": False, "proactive.decided": False, "notify.messenger": False}})
    [request] = rig.pending()
    # Rows: proactive.decided, notify.os, notify.messenger. Pick only row 2.
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"), choices=[2])
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.choices == [2]
    jarvis = rig.core.settings.jarvis
    assert (jarvis.proactive.decided, jarvis.notify.os, jarvis.notify.messenger) == (
        True, True, False)


async def test_later_is_not_a_decline_and_an_expiry_is_neither(rig: Rig, monkeypatch: Any) -> None:
    await rig.jarvis_on()
    first = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s",
                                     conn=_person("tui"), action="later")
    record = await rig.settled(first.meta["proposalId"], "later")
    assert record.action == "later"
    desk = proposals.desk_of(rig.service)
    assert desk.book.declined_since("onboarding_notify", "notify",
                                    rig.clock.at - timedelta(days=30)) is None

    monkeypatch.setattr(proposals, "PROPOSAL_TTL", timedelta(seconds=1))
    second = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    rig.clock.at += timedelta(seconds=0)  # the queue's own timer ends it
    expired = await rig.settled(second.meta["proposalId"], "expired")
    assert expired.by == "system"
    assert any("expired" in text and "not declined" in text for text in rig.told)
    assert desk.book.declined_since("onboarding_notify", "notify",
                                    rig.clock.at - timedelta(days=30)) is None
    assert rig.core.settings.jarvis.notify.os is True


async def test_turning_jarvis_off_withdraws_open_proposals(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    [request] = rig.pending()
    await rig.core.jarvis.disable()
    record = await rig.settled(result.meta["proposalId"], "cancelled")
    assert record.by == "system"
    assert rig.core.approvals.get(request.requestId) is None
    assert rig.core.settings.jarvis.notify.os is True


async def test_an_open_record_left_by_an_earlier_daemon_is_closed_on_load(tmp_path: Path) -> None:
    path = tmp_path / "proposals.jsonl"
    path.write_text(json.dumps({
        "id": "pp-old", "kind": "onboarding_notify", "target": "notify", "state": "open",
        "title": "t", "requestId": "ap-gone", "createdAt": "2026-12-01T00:00:00.000Z",
        "expiresAt": "2026-12-02T00:00:00.000Z", "at": "2026-12-01T00:00:00.000Z"}) + "\n")
    book = proposals.ProposalBook(path, now=lambda: datetime(2026, 12, 8, tzinfo=UTC))
    [record] = book.all()
    assert record.state == "cancelled" and record.requestId is None
    assert json.loads(path.read_text().splitlines()[-1])["state"] == "cancelled"


# -- rate limits ----------------------------------------------------------------------------


async def test_at_most_three_open_and_one_per_kind_and_target(rig: Rig,
                                                              test_kinds: list[str]) -> None:
    await rig.jarvis_on()
    _register(test_kinds)
    for target in ("a", "b"):
        await _propose(rig, "briefing", target)
    with pytest.raises(ProposalRefused, match="already waiting"):
        await _propose(rig, "briefing", "a")
    await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    with pytest.raises(ProposalRefused, match="at most 3"):
        await _propose(rig, "briefing", "c")
    assert len(rig.pending()) == 3


async def test_proactive_proposals_are_limited_per_kind_and_after_a_decline(
    rig: Rig, test_kinds: list[str]
) -> None:
    await rig.jarvis_on()
    _register(test_kinds)
    first = await _propose(rig, "briefing", "a", human=False)
    assert first.proactive is True
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s", conn=_person("tui"))
    await rig.settled(first.id, "declined")
    # Within 24 h: one proactive proposal of a kind a day, whatever the target.
    with pytest.raises(ProposalRefused, match="24 hours"):
        await _propose(rig, "briefing", "b", human=False)
    rig.clock.at += timedelta(hours=25)
    # A day later another target is fine, the declined one is not (14 days).
    other = await _propose(rig, "briefing", "b", human=False)
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s", conn=_person("tui"),
                                     action="later")
    await rig.settled(other.id, "later")
    rig.clock.at += timedelta(hours=25)
    with pytest.raises(ProposalRefused, match="declined"):
        await _propose(rig, "briefing", "a", human=False)
    # The person's own request is not limited by the proactive rules.
    mine = await _propose(rig, "briefing", "a", human=True)
    assert mine.proactive is False
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s", conn=_person("tui"))
    await rig.settled(mine.id, "declined")
    rig.clock.at += timedelta(days=15)
    again = await _propose(rig, "briefing", "a", human=False)
    assert again.state == "open"


async def test_proactive_proposals_can_be_turned_off(rig: Rig) -> None:
    await rig.jarvis_on()
    rig.core.settings.jarvis.proposals.proactive = False
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}},
                            origin="system")
    assert not result.ok and "jarvis.proposals.proactive" in (result.error or "")
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    assert result.ok, result.error


async def test_unknown_or_unchanged_switches_are_refused(rig: Rig) -> None:
    await rig.jarvis_on()
    for switches in ({"notify.os": True}, {"security.mode": False}, {"notify.os": "no"}, {}):
        result = await rig.tool("notify_propose", {"switches": switches})
        assert not result.ok, switches
    assert rig.pending() == []


# -- local-only kinds -------------------------------------------------------------------------


async def test_a_local_only_kind_is_confirmed_at_this_machine_only(
    rig: Rig, test_kinds: list[str]
) -> None:
    await rig.jarvis_on()
    applied: list[Any] = []
    _register(test_kinds, "preset_connect", local_only=True, applied=applied)
    record = await _propose(rig, "preset_connect", "google")
    [request] = rig.pending()
    assert request.proposal is not None and request.proposal.localOnly is True
    queue = rig.core.approvals
    with pytest.raises(RpcError) as caught:
        await queue.respond(request.requestId, "allow", by="web-s",
                            conn=_person("web", remote=True))
    assert caught.value.code == errors.JARVIS_PERSON_ONLY
    assert caught.value.data["reason"] == "local_only"
    # A real messenger press (with the gateway's proof) is refused as local-only too:
    # test_a_local_only_card_offers_no_confirm_in_a_chat.  A bare "gateway:" by is nobody.
    with pytest.raises(RpcError) as caught:
        await queue.respond(request.requestId, "allow", by="gateway:telegram:u1")
    assert caught.value.code == errors.JARVIS_PERSON_ONLY
    assert applied == []
    await queue.respond(request.requestId, "allow", by="ide-s", conn=_person("ide"))
    await rig.settled(record.id, "confirmed")
    [(change, _choices, _action, caller)] = applied
    assert change == {"target": "google"} and caller.surface == "ide"


async def test_a_remote_login_confirms_an_ordinary_kind(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "allow", by="web-s",
                                     conn=_person("web", remote=True))
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.by == "web"


# -- the messenger card (G5) ------------------------------------------------------------------


async def test_the_chat_card_toggles_rows_and_only_the_bound_person_confirms(rig: Rig) -> None:
    await rig.jarvis_on()
    hostile = "**bold** <!here> @everyone `code`"
    result = await rig.tool("notify_propose", {
        "switches": {"notify.os": False, "proactive.decided": False}, "note": hostile})
    posted = await rig.adapter.wait_for_send(TIMEOUT)
    assert posted.channel_id == PERSON  # the private chat
    assert "알림 방식" in posted.text and "keeps you informed" in posted.text
    # Jarvis's words are quoted literally: no markup, link or mention survives.
    assert "Jarvis: `**bold** ‹!here› @​everyone 'code'`" in posted.text
    [request_id] = _proposal_ids(rig.adapter)
    data = posted.button_data()
    # Each button carries the card's selection revision (WP1 #4).
    assert data == [proposal_callback(request_id, op, 0) for op in ("t0", "t1", "c", "l", "d")]

    # A member can neither pick rows nor confirm.
    await rig.adapter.press(proposal_callback(request_id, "t0", 0), channel_id=PERSON,
                            user_id=MEMBER, message_id=posted.message_id)
    await rig.adapter.press(proposal_callback(request_id, "c", 0), channel_id=PERSON,
                            user_id=MEMBER, message_id=posted.message_id)
    await asyncio.sleep(0.2)
    assert rig.core.approvals.get(request_id) is not None

    # The bound person unticks row 0 (proactive.decided) and confirms.
    await rig.adapter.press(proposal_callback(request_id, "t0", 0), channel_id=PERSON,
                            message_id=posted.message_id)
    assert rig.adapter.button_updates, "the toggle redraws the buttons in place"
    assert not posted.buttons[0].text.startswith("✓") and posted.buttons[1].text.startswith("✓")
    await rig.adapter.press(proposal_callback(request_id, "c", 1), channel_id=PERSON,
                            message_id=posted.message_id)
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.by == "telegram" and record.choices == [1]
    assert rig.core.settings.jarvis.notify.os is False
    assert rig.core.settings.jarvis.proactive.decided is True


async def test_anyone_in_the_chat_may_press_later_or_decline(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    await rig.adapter.wait_for_send(TIMEOUT)
    [request_id] = _proposal_ids(rig.adapter)
    await rig.adapter.press(proposal_callback(request_id, "l"), channel_id=PERSON,
                            user_id=MEMBER)
    record = await rig.settled(result.meta["proposalId"], "later")
    assert record.by == "telegram"
    assert rig.core.settings.jarvis.notify.os is True
    closed = await rig.adapter.wait_for_send(TIMEOUT, count=2)
    assert f"approval {request_id}: later" in closed.text


async def test_a_local_only_card_offers_no_confirm_in_a_chat(rig: Rig,
                                                             test_kinds: list[str]) -> None:
    await rig.jarvis_on()
    _register(test_kinds, "preset_connect", local_only=True)
    await _propose(rig, "preset_connect", "google")
    posted = await rig.adapter.wait_for_send(TIMEOUT)
    [request_id] = _proposal_ids(rig.adapter)
    assert [d.split(":")[2] for d in posted.button_data()] == ["l", "d"]
    assert "confirm this on your PC" in posted.text
    # A forged confirm press by the bound person is refused by the core, and said so.
    await rig.adapter.press(proposal_callback(request_id, "c"), channel_id=PERSON)
    refusal = await rig.adapter.wait_for_send(TIMEOUT, count=2)
    assert "computer" in refusal.text
    assert rig.core.approvals.get(request_id) is not None


async def test_a_proposal_is_not_posted_in_a_group_routed_to_jarvis(rig: Rig) -> None:
    await rig.jarvis_on()
    group = "-100200"
    conn = rig.core.gateway._conns.get(("tg_j", group))  # noqa: SLF001
    if conn is None:
        from snowpea_core.gateway.router import GatewayConnection

        binding = rig.core.gateway.list()[0]
        conn = GatewayConnection(rig.core.gateway, binding, group)
        conn.session_id = rig.core.jarvis.session_id
        conn.routed = True
        rig.core.gateway._conns[("tg_j", group)] = conn  # noqa: SLF001
    await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    [request] = rig.pending()
    await conn.notify("approval.pending", {"request": request.model_dump(mode="json")})
    await rig.adapter.wait_for_send(TIMEOUT)
    await asyncio.sleep(0.2)
    assert all(message.channel_id != group for message in rig.adapter.sent)
    assert request.requestId not in conn.asked
