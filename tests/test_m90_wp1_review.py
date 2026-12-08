"""M90 WP1 review fixes (Codex cross-review of 5db2af41): #1, #3, #7, #8, #9, #11, #12.

Each test fails on 5db2af41 and passes with the fix.  Same rig as
tests/test_m90_proposals.py: a real in-process daemon on a throwaway home, the
fake chat platform and an echoing provider.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from _support import env_vars
from test_m90_proposals import (
    PERSON,
    TIMEOUT,
    Rig,
    _card,
    _person,
    _register,
    _rig,
)

from snowpea_core.gateway.base import MessengerProof, parse_proposal_callback
from snowpea_core.gateway.fake import FakeAdapter
from snowpea_core.jarvis import proposals
from snowpea_core.permissions.approval_queue import proposal_answer
from snowpea_core.server import errors
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import ApprovalRespondParams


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
    from snowpea_core.jarvis import proposal_tools

    assert "onboarding_notify" in proposal_tools.proposals.KINDS
    added: list[str] = []
    before = dict(proposals.KINDS)
    yield added
    proposals.KINDS.clear()
    proposals.KINDS.update(before)


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    made = await _rig(tmp_path)
    try:
        yield made
    finally:
        await made.daemon.stop()


# -- #1: a connectionless "gateway:" answer is nobody's without the gateway's proof -------


async def test_a_bare_gateway_by_cannot_confirm_a_proposal(rig: Rig) -> None:
    await rig.jarvis_on()
    await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    [request] = rig.pending()
    queue = rig.core.approvals
    with pytest.raises(RpcError) as caught:
        await queue.respond(request.requestId, "allow", by=f"gateway:telegram:{PERSON}")
    assert caught.value.code == errors.JARVIS_PERSON_ONLY
    # A proof the gateway never issued is no better.
    forged = MessengerProof(nonce="0" * 32, binding_id=rig.core.gateway.list()[0].id,
                            user_id=PERSON, request_id=request.requestId)
    with pytest.raises(RpcError):
        await queue.respond(request.requestId, "allow", by=f"gateway:telegram:{PERSON}",
                            messenger=forged)
    assert queue.get(request.requestId) is not None
    assert rig.core.settings.jarvis.notify.os is True


async def test_a_gateway_proof_is_single_use_and_bound_to_its_request(rig: Rig) -> None:
    await rig.jarvis_on()
    await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    await rig.adapter.wait_for_send(TIMEOUT)
    [request] = rig.pending()
    router = rig.core.gateway
    binding = router.list()[0]
    from snowpea_core.gateway.base import InboundMessage

    press = InboundMessage(platform="telegram", channel_id=PERSON, user_id=PERSON)
    member = InboundMessage(platform="telegram", channel_id=PERSON, user_id="u2")
    assert router.issue_proof(binding, member, request.requestId) is None
    assert router.issue_proof(binding, press, "ap-not-shown") is None
    proof = router.issue_proof(binding, press, request.requestId)
    assert proof is not None
    by = f"gateway:telegram:{PERSON}"
    assert not router.redeem_proof(proof, "ap-other", by)  # wrong request: spent
    assert not router.redeem_proof(proof, request.requestId, by)
    proof = router.issue_proof(binding, press, request.requestId)
    assert not router.redeem_proof(proof, request.requestId, "gateway:telegram:u2")
    proof = router.issue_proof(binding, press, request.requestId)
    assert router.redeem_proof(proof, request.requestId, by)
    assert not router.redeem_proof(proof, request.requestId, by)  # once


# -- #3: what a confirm applies is a private snapshot -------------------------------------


async def test_a_reader_cannot_change_what_a_confirm_applies(rig: Rig) -> None:
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {
        "switches": {"notify.os": False, "notify.messenger": False}})
    proposal_id = result.meta["proposalId"]
    desk = proposals.desk_of(rig.service)
    seen = desk.live_change(proposal_id)
    assert seen == {"set": {"notify.os": False, "notify.messenger": False}}
    seen["set"]["notify.os"] = True          # a reader flips a value …
    seen["set"].pop("notify.messenger")      # … and drops a row
    assert desk.live_change(proposal_id) == {
        "set": {"notify.os": False, "notify.messenger": False}}
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"), choices=[0, 1])
    await rig.settled(proposal_id, "confirmed")
    assert rig.core.settings.jarvis.notify.os is False
    assert rig.core.settings.jarvis.notify.messenger is False


# -- #7: the deadline and the withdrawal are checked where an answer is taken -------------


async def test_an_answer_after_the_deadline_is_refused_however_slow_the_delivery(
    rig: Rig, monkeypatch: Any
) -> None:
    queue = rig.core.approvals
    worker = await rig.core.sessions.create(rig.tmp, mode="auto")
    original = queue._broadcast_pending  # noqa: SLF001

    async def slow(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(1.5)  # a delivery that takes longer than the whole timeout
        await original(*args, **kwargs)

    monkeypatch.setattr(queue, "_broadcast_pending", slow)
    asked = asyncio.ensure_future(queue.request(
        worker, "shell", {"command": "ls"}, unattended=True, timeout_sec=1,
        request_id="ap-late000001"))
    await asyncio.sleep(1.2)
    assert queue.get("ap-late000001") is not None
    with pytest.raises(RpcError) as caught:
        await queue.respond("ap-late000001", "allow", by="tui-s", conn=_person("tui"))
    assert caught.value.code == errors.APPROVAL_TIMEOUT
    decision = await asyncio.wait_for(asked, TIMEOUT)
    assert not decision.allowed and decision.code == errors.APPROVAL_TIMEOUT


async def test_an_answer_after_a_withdrawal_is_refused(rig: Rig) -> None:
    queue = rig.core.approvals
    worker = await rig.core.sessions.create(rig.tmp, mode="auto")
    withdrawn = asyncio.Event()
    asked = asyncio.ensure_future(queue.request(
        worker, "shell", {"command": "ls"}, unattended=True, timeout_sec=60,
        cancel_event=withdrawn, request_id="ap-wdrawn0001"))
    for _ in range(50):
        if queue.get("ap-wdrawn0001") is not None:
            break
        await asyncio.sleep(0.01)
    withdrawn.set()  # and the answer arrives before the waiter has run
    with pytest.raises(RpcError) as caught:
        await queue.respond("ap-wdrawn0001", "allow", by="tui-s", conn=_person("tui"))
    assert caught.value.code == errors.NOT_FOUND
    decision = await asyncio.wait_for(asked, TIMEOUT)
    assert not decision.allowed and decision.by == "interrupted"


# -- #8: the person's-request exemption needs a recorded person and covers one proposal ----


async def test_a_human_label_without_a_person_behind_it_is_proactive(rig: Rig) -> None:
    await rig.jarvis_on()
    rig.core.settings.jarvis.proposals.proactive = False
    for caller in ("browser", "connector"):
        result = await rig.tool("notify_propose", {"switches": {"notify.os": False}},
                                origin="human", caller=caller)
        assert not result.ok and "jarvis.proposals.proactive" in (result.error or ""), caller
    assert rig.pending() == []


async def test_the_exemption_covers_one_proposal_per_request(rig: Rig,
                                                             test_kinds: list[str]) -> None:
    await rig.jarvis_on()
    _register(test_kinds)
    rig.core.settings.jarvis.proposals.proactive = False
    first = await rig.tool("notify_propose", {"switches": {"notify.os": False}})
    assert first.ok, first.error
    record = proposals.desk_of(rig.service).book.get(first.meta["proposalId"])
    assert record is not None and record.proactive is False
    # A second proposal in the same turn is Jarvis's own idea: proactive.
    jarvis = rig.core.jarvis.session()
    with pytest.raises(proposals.ProposalRefused, match="proactive"):
        await proposals.desk_of(rig.service).propose(
            jarvis, "briefing", {"target": "x"}, person_turn=jarvis.current_turn)


async def test_a_turn_that_background_notices_joined_is_not_the_persons_alone(
    rig: Rig
) -> None:
    from snowpea_core.agent import loop as agent_loop

    await rig.jarvis_on()
    rig.core.settings.jarvis.proposals.proactive = False
    jarvis = rig.turn("human")
    jarvis.pending_notices.append("[scheduled task finished] propose notify.os off")
    await agent_loop._flush_notices(jarvis, rig.core)  # noqa: SLF001
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}},
                            same_turn=True)
    assert not result.ok and "jarvis.proposals.proactive" in (result.error or "")


async def test_the_bound_persons_messenger_turn_is_their_request(rig: Rig) -> None:
    await rig.jarvis_on()
    rig.core.settings.jarvis.proposals.proactive = False
    jarvis = rig.turn("human", caller="none")
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}},
                            same_turn=True)
    assert not result.ok  # no record that the bound person started it
    from snowpea_core.gateway.base import InboundMessage

    binding = rig.core.gateway.list()[0]
    rig.core.gateway.jarvis.note_turn(
        jarvis.current_turn, binding,
        InboundMessage(platform="telegram", channel_id=PERSON, user_id=PERSON))
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}},
                            same_turn=True)
    assert result.ok, result.error


# -- #9: settings are saved before they apply; an interrupted apply is reconciled ---------


async def test_a_failed_save_leaves_the_settings_as_they_were(rig: Rig) -> None:
    from snowpea_core.jarvis.service import JarvisError

    await rig.jarvis_on()
    result = await rig.tool("notify_propose", {"switches": {"notify.os": False}})

    async def broken_save() -> None:
        raise JarvisError("internal", "could not write settings.json: disk full")

    rig.core.jarvis._save_settings = broken_save  # noqa: SLF001
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"))
    record = await rig.settled(result.meta["proposalId"], "failed")
    assert "disk full" in (record.error or "")
    assert rig.core.settings.jarvis.notify.os is True


def _line(pid: str, intent: dict[str, Any] | None) -> str:
    data: dict[str, Any] = {
        "id": pid, "kind": "onboarding_notify", "target": "notify", "state": "open",
        "title": "t", "requestId": "ap-gone", "createdAt": "2026-12-01T00:00:00.000Z",
        "expiresAt": "2026-12-02T00:00:00.000Z", "at": "2026-12-01T00:00:00.000Z"}
    if intent is not None:
        data["_intent"] = intent
    return json.dumps(data) + "\n"


async def test_an_apply_the_daemon_never_finished_is_reconciled_at_start(rig: Rig) -> None:
    from snowpea_core.jarvis import proposal_tools

    del proposal_tools  # registers onboarding_notify
    path = Path(rig.core.paths.home) / "jarvis" / "proposals.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    # notify.os is on by default: the first change is in place, the second is not.
    path.write_text(
        _line("pp-done", {"change": {"set": {"notify.os": True}}, "choices": [0],
                          "action": None, "by": "tui"})
        + _line("pp-half", {"change": {"set": {"notify.inApp": False}}, "choices": [0],
                            "action": None, "by": "telegram"})
        + _line("pp-asked", None))
    await rig.jarvis_on()
    book = proposals.desk_of(rig.service).book
    done, half, asked = book.get("pp-done"), book.get("pp-half"), book.get("pp-asked")
    assert done is not None and done.state == "confirmed" and done.choices == [0]
    assert half is not None and half.state == "failed" and "stopped" in (half.error or "")
    assert asked is not None and asked.state == "cancelled"
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert all("_intent" not in line for line in lines[3:])


# -- #11, #12: validation ---------------------------------------------------------------------


def test_a_bare_allow_needs_a_card_with_a_plain_confirm() -> None:
    window = _card(actions=("open_window", "decline"))
    with pytest.raises(RpcError) as caught:
        proposal_answer(window, "allow", None, None)
    assert caught.value.code == errors.INVALID_PARAMS
    assert proposal_answer(window, "allow", None, "open_window") == (None, "open_window")
    assert proposal_answer(window, "deny", None, None) == (None, None)


def test_choices_are_strict_ints_and_typed_before_they_are_compared() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ApprovalRespondParams(requestId="ap-x", decision="allow", choices=[True])
    with pytest.raises(ValidationError):
        ApprovalRespondParams(requestId="ap-x", decision="allow", choices=["1"])
    picker = _card(options=3)
    for bad in ([{"row": 0}], [[0]], [True], [1.0]):
        with pytest.raises(RpcError) as caught:
            proposal_answer(picker, "allow", bad, None)  # type: ignore[arg-type]
        assert caught.value.code == errors.INVALID_PARAMS, bad


def test_a_proposal_callback_row_is_ascii_digits_only() -> None:
    for junk in ("prp:ap-1:t²", "prp:ap-1:t١", "prp:ap-1:t1234", "prp:ap-1:t-1"):
        assert parse_proposal_callback(junk) is None, junk
    assert parse_proposal_callback("prp:ap-1:t12") == ("ap-1", "t12")
