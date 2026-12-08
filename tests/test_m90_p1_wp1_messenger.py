"""M90 P1, WP1 messenger findings (#4 card selection, #5 audience, #6 progress, #10 literal).

The proposal rig of ``test_m90_proposals``: a real in-process daemon on a
throwaway home with the fake chat platform; the bound person is ``u1``
(Telegram private chat ``u1``), ``u9`` is a second bound person.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from test_m90_messenger_gaps import _recorder
from test_m90_proposals import (  # noqa: F401 - fixtures are used by name
    PERSON,
    TIMEOUT,
    Rig,
    _proposal_ids,
    _rig,
    fake_chat,
    rig,
)

from snowpea_core.gateway.base import Button
from snowpea_core.gateway.discord import DiscordAdapter
from snowpea_core.gateway.fake import FakeAdapter, SentMessage
from snowpea_core.gateway.router import Binding, GatewayConnection
from snowpea_core.gateway.slack import SlackAdapter
from snowpea_core.gateway.telegram import TelegramAdapter
from snowpea_core.jarvis.messenger import literal

GROUP = "-100200"
OTHER_PERSON = "u9"
SWITCHES = {"switches": {"notify.os": False, "proactive.decided": False}}


async def _card(rig: Rig) -> tuple[Any, SentMessage, str]:  # noqa: F811
    await rig.jarvis_on()
    result = await rig.tool("notify_propose", dict(SWITCHES))
    posted = await rig.adapter.wait_for_send(TIMEOUT)
    [request_id] = _proposal_ids(rig.adapter)
    return result, posted, request_id


def _data(message: SentMessage, op: str) -> str:
    """The button data of ``op`` (``t0``, ``c`` …) as the message shows it now."""
    [found] = [d for d in message.button_data() if d.split(":")[2] == op]
    return found


# -- #4: the card applies the selection it shows ---------------------------------------


async def test_wp1_4_a_redelivered_toggle_counts_once(rig: Rig) -> None:  # noqa: F811
    result, posted, _request_id = await _card(rig)
    untick = _data(posted, "t0")
    for _ in range(2):  # the platform delivers the same press twice
        await rig.adapter.press(untick, channel_id=PERSON, message_id=posted.message_id,
                                callback_id="cbq-same")
    await rig.adapter.press(_data(posted, "c"), channel_id=PERSON,
                            message_id=posted.message_id)
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.choices == [1]  # row 0 unticked once, not ticked back
    assert rig.core.settings.jarvis.proactive.decided is True


async def test_wp1_4_an_older_copy_of_the_card_cannot_confirm(rig: Rig) -> None:  # noqa: F811
    rig.adapter.can_update_buttons = False  # every toggle posts the card anew
    result, first, request_id = await _card(rig)
    old_confirm = _data(first, "c")
    await rig.adapter.press(_data(first, "t0"), channel_id=PERSON, message_id=first.message_id)
    second = await rig.adapter.wait_for_send(TIMEOUT, count=2)
    # The first card still shows both rows ticked; its Confirm must not apply
    # the second card's picks.
    await rig.adapter.press(old_confirm, channel_id=PERSON, message_id=first.message_id)
    await asyncio.sleep(0.3)
    assert rig.core.approvals.get(request_id) is not None
    await rig.adapter.press(_data(second, "c"), channel_id=PERSON,
                            message_id=second.message_id)
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.choices == [1]


async def test_wp1_4_the_text_never_shows_a_different_selection(rig: Rig) -> None:  # noqa: F811
    _result, posted, _request_id = await _card(rig)
    await rig.adapter.press(_data(posted, "t0"), channel_id=PERSON,
                            message_id=posted.message_id)
    assert rig.adapter.button_updates  # redrawn in place: only the buttons change
    assert not posted.buttons[0].text.startswith("✓")
    rows = [line for line in posted.text.splitlines() if line[:2] in ("✓ ", "· ")]
    assert rows == []  # the ✓ lives on the buttons only


# -- #5: a card reaches only the person it is for, in their DM ------------------------------


async def test_wp1_5_with_routing_off_a_card_never_goes_to_a_group(tmp_path: Path) -> None:
    made = await _rig(tmp_path, messenger={"route": False})
    try:
        jarvis = await made.jarvis_on()
        # The same person on Discord, who last wrote in a server channel: the
        # binding's owner chat is that group, and no DM of theirs is known.
        await made.core.gateway.bind(
            "discord", "dc_j", {"new_session": {"workdir": str(tmp_path), "mode": "auto"}},
            user_id=PERSON,
        )
        discord = FakeAdapter.instances["dc_j"]
        await discord.push("hi", channel_id=GROUP, user_id=PERSON)
        await discord.wait_for_send(TIMEOUT)
        made.core.sessions.active_id = jarvis.id  # Jarvis's asks are shared
        await made.tool("notify_propose", dict(SWITCHES))
        card = await made.adapter.wait_for_send(TIMEOUT)
        assert card.channel_id == PERSON and card.buttons  # the Telegram DM
        await asyncio.sleep(0.3)
        assert not discord.with_buttons()  # never in the Discord group
    finally:
        await made.daemon.stop()


async def _two_people(rig: Rig) -> tuple[Any, FakeAdapter]:  # noqa: F811
    other = await rig.core.gateway.bind(
        "telegram", "tg_other", {"new_session": {"workdir": str(rig.tmp), "mode": "auto"}},
        user_id=OTHER_PERSON,
    )
    return other, FakeAdapter.instances["tg_other"]


async def test_wp1_5_a_background_card_goes_to_every_dm_jarvis_notices_reach(
    rig: Rig,  # noqa: F811
) -> None:
    # The one owner bound on Telegram (u1) and Discord (another id): Jarvis's
    # single-owner audience, the same as its escalations and decision notices.
    await rig.jarvis_on()
    discord_binding = await rig.core.gateway.bind(
        "discord", "dc_j", {"new_session": {"workdir": str(rig.tmp), "mode": "auto"}},
        user_id="d-77",
    )
    discord = FakeAdapter.instances["dc_j"]
    rig.core.gateway._remember_private_chat(discord_binding, "dm-77")
    await rig.tool("notify_propose", dict(SWITCHES))  # a turn no chat started
    card = await rig.adapter.wait_for_send(TIMEOUT)
    assert card.channel_id == PERSON and card.buttons
    for _ in range(int(TIMEOUT / 0.02)):
        if discord.with_buttons():
            break
        await asyncio.sleep(0.02)
    [on_discord] = discord.with_buttons()
    assert on_discord.channel_id == "dm-77"
    [request_id] = _proposal_ids(rig.adapter)
    assert rig.core.gateway.proposal_audience({"requestId": request_id}) == frozenset(
        {rig.core.gateway.list()[0].id, discord_binding.id})
    # Either DM may confirm: here the Discord one.
    await discord.press(_data(on_discord, "c"), channel_id="dm-77", user_id="d-77",
                        message_id=on_discord.message_id)
    for _ in range(int(TIMEOUT / 0.02)):
        if rig.core.approvals.get(request_id) is None:
            break
        await asyncio.sleep(0.02)
    assert rig.core.approvals.get(request_id) is None


async def test_wp1_5_with_nobody_bound_no_chat_gets_the_card(tmp_path: Path) -> None:
    made = await _rig(tmp_path)
    try:
        await made.jarvis_on()
        for binding in made.core.gateway.list():
            binding.user_id = None  # no bound person: Jarvis has nobody to write to
        await made.tool("notify_propose", dict(SWITCHES))
        await asyncio.sleep(0.4)
        assert not made.adapter.with_buttons()
        assert made.pending()  # still answerable in the app
    finally:
        await made.daemon.stop()


async def test_wp1_5_a_card_from_a_chat_turn_goes_to_that_person_only(
    rig: Rig,  # noqa: F811
) -> None:
    jarvis = await rig.jarvis_on()
    _other, other_adapter = await _two_people(rig)
    mine = rig.core.gateway.list()[0]
    turn = rig.turn("human")
    rig.core.gateway.jarvis.note_chat_turn(turn.current_turn, mine, PERSON)
    from snowpea_core.tools.registry import ToolContext

    ctx = ToolContext(session=jarvis, core=rig.core, backend=None)  # type: ignore[arg-type]
    await jarvis.session_tools["notify_propose"].run(ctx, dict(SWITCHES))
    posted = await rig.adapter.wait_for_send(TIMEOUT)
    assert posted.channel_id == PERSON and posted.buttons
    await asyncio.sleep(0.3)
    assert not other_adapter.with_buttons()
    # A press from the other person's chat is not taken either.
    [request_id] = _proposal_ids(rig.adapter)
    await other_adapter.press(_data(posted, "c"), channel_id=OTHER_PERSON,
                              user_id=OTHER_PERSON)
    await asyncio.sleep(0.2)
    assert rig.core.approvals.get(request_id) is not None


# -- #6: messenger progress never shows a proposal's arguments ------------------------------


async def test_wp1_6_progress_hides_proposal_arguments_and_results() -> None:
    texts: list[str] = []

    class _Adapter:
        async def edit(self, _channel: str, _message_id: str, text: str) -> None:
            texts.append(text)

    class _Router:
        def gateway_flag(self, _name: str, default: bool = True) -> bool:
            return True

        def adapter(self, _binding_id: str) -> Any:
            return _Adapter()

        async def send(self, _binding: Any, _channel: str, text: str, buttons: Any = None) -> str:
            texts.append(text)
            return "m1"

    binding = Binding(id="gw-1", platform="telegram", credentials_ref="tg")
    conn = GatewayConnection(_Router(), binding, GROUP)  # type: ignore[arg-type]
    await conn.activity.turn_started()
    await conn.activity.tool_call(
        "notify_propose", {"note": "SECRET-NOTE", "switches": {"notify.os": False}})
    await conn.activity.tool_result(
        "notify_propose", {"callId": "c1", "ok": True, "output": "SECRET-RESULT pp-1"})
    await conn.activity.subagent_tool_call("helper", "notify_propose", {"note": "SECRET-2"})
    await conn.activity.turn_done("complete")
    await asyncio.sleep(0.05)
    await conn.activity.cancel()
    shown = "\n".join(texts)
    assert texts and "notify_propose" in shown
    for secret in ("SECRET-NOTE", "SECRET-RESULT", "SECRET-2", "notify.os"):
        assert secret not in shown


# -- #10: the note is literal text, with no preview, unfurl or mention ----------------------

NOTE = literal("see https://evil.example/x @everyone")
CARD = f"🔔 title\nJarvis: {NOTE}\nmore"
CARD_BUTTONS = [Button("⛔ Decline", "prp:ap-1:d:0")]


async def test_wp1_10_telegram_sends_the_note_as_a_code_entity_without_preview() -> None:
    seen, client = _recorder({"ok": True, "result": {"message_id": 5}})
    adapter = TelegramAdapter("123:ABC", client=client)
    await adapter.send("42", CARD, buttons=CARD_BUTTONS)
    await adapter.stop()
    body = json.loads(seen[0].content)
    assert body["link_preview_options"] == {"is_disabled": True}
    assert "`" not in body["text"]
    [entity] = body["entities"]
    assert entity["type"] == "code"
    units = body["text"].encode("utf-16-le")
    shown = units[entity["offset"] * 2:(entity["offset"] + entity["length"]) * 2]
    assert shown.decode("utf-16-le").startswith("see https://evil.example/x")


async def test_wp1_10_slack_unfurls_nothing_and_keeps_the_text_verbatim() -> None:
    seen, client = _recorder({"ok": True, "ts": "1.2"})
    adapter = SlackAdapter("xoxb-1", client=client)
    await adapter.send("D1", CARD, buttons=CARD_BUTTONS)
    await adapter.stop()
    body = json.loads(seen[0].content)
    assert body["unfurl_links"] is False and body["unfurl_media"] is False
    assert body["link_names"] is False
    assert body["blocks"][0]["text"]["verbatim"] is True


async def test_wp1_10_discord_suppresses_embeds_and_mentions() -> None:
    seen, client = _recorder({"id": "9"})
    adapter = DiscordAdapter("bot-token", client=client)
    await adapter.send("chan-1", CARD, buttons=CARD_BUTTONS)
    await adapter.stop()
    body = json.loads(seen[-1].content)
    assert body["flags"] & 4 and body["allowed_mentions"] == {"parse": []}
