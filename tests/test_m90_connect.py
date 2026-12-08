"""M90 WP3: Google guided connect (§4): the guide, the ``preset_connect`` proposal, the
``connect_propose`` / ``connect_status`` tools, and the inbound secret redaction.

A real in-process daemon on a throwaway home, the fake chat platform
(``SNOWPEA_GATEWAY_FAKE=1``) and a scripted provider; no model, no messenger and no
Google server is contacted.  The new modules are imported inside the tests that need
them, so the end-to-end redaction tests also run (and fail) against the old code.
The "secrets" are made-up strings assembled here.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, env_vars
from _support import make_shared_daemon as make_daemon

from snowpea_core.agent.prompt_refs import prepare_prompt
from snowpea_core.gateway.base import proposal_callback
from snowpea_core.gateway.fake import FakeAdapter
from snowpea_core.jarvis import proposals
from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.server import errors, protocol
from snowpea_core.server.errors import RpcError
from snowpea_core.session.history import message_text
from snowpea_core.tools.registry import ToolContext

TIMEOUT = 10.0
PERSON = "u1"
MEMBER = "u2"

#: Made-up values shaped like Google's.
SECRET = "GOCSPX-" + "Ab12Cd34Ef56Gh78Ij90Kl12Mn34"
CLIENT_ID = "1234567890-" + "abcdefghijklmnopqrstuvwx" + ".apps.googleusercontent.com"


class _Capture:
    """A provider that records everything the model is sent."""

    vendor = "fake"
    model = "fake-1"

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        self.calls.append("\n".join(message_text(m) for m in messages))
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text="ok")
        yield StreamEvent(kind="done", stop_reason="end_turn")


@pytest_asyncio.fixture(autouse=True)
async def fake_chat() -> AsyncIterator[None]:
    with env_vars(SNOWPEA_GATEWAY_FAKE="1"):
        FakeAdapter.instances.clear()
        try:
            yield None
        finally:
            FakeAdapter.instances.clear()


class Rig:
    def __init__(self, daemon: Any, tmp: Path, adapter: FakeAdapter, model: _Capture) -> None:
        self.daemon = daemon
        self.core = daemon.core
        self.tmp = tmp
        self.adapter = adapter
        self.model = model
        self.told: list[str] = []

    @property
    def service(self) -> Any:
        return self.core.jarvis

    async def jarvis_on(self, *, setup_open: bool = False) -> Any:
        """Jarvis on.  The test daemon starts with setup finished (every step skipped);
        ``setup_open`` reopens it, so the steps are pending as for a new person."""
        await self.service.enable()
        session = self.service.session()
        assert session is not None

        async def tell(text: str, **_: Any) -> bool:
            self.told.append(text)
            return True

        self.service.deliver_wake = tell
        if setup_open:
            from snowpea_core.jarvis import onboarding

            await onboarding.onboarding_of(self.service).restart()
        return session

    def turn(self, origin: str = "human") -> Any:
        from snowpea_core.server.person_gate import CallerSnapshot

        jarvis = self.service.session()
        turn = f"t-{origin}-{len(jarvis.turn_origins)}"
        jarvis.current_turn = turn
        jarvis.turn_origins[turn] = origin
        if origin == "human":
            jarvis.turn_callers[turn] = CallerSnapshot(kind="person")
        return jarvis

    async def tool(self, name: str, args: dict[str, Any], *, origin: str = "human") -> Any:
        jarvis = self.turn(origin)
        ctx = ToolContext(session=jarvis, core=self.core, backend=None)  # type: ignore[arg-type]
        return await jarvis.session_tools[name].run(ctx, args)

    def pending(self) -> list[Any]:
        return [r for r in self.core.approvals.list() if r.proposal is not None]

    async def settled(self, proposal_id: str, state: str) -> Any:
        for _ in range(int(TIMEOUT / 0.02)):
            record = proposals.desk_of(self.service).book.get(proposal_id)
            if record is not None and record.state == state:
                return record
            await asyncio.sleep(0.02)
        raise AssertionError(f"{proposal_id} never became {state}")

    def everything_on_disk(self) -> str:
        """Every file under the daemon's home, as text (a secret must be in none)."""
        parts = []
        for path in Path(self.core.paths.home).rglob("*"):
            if path.is_file():
                parts.append(path.read_bytes().decode("utf-8", "replace"))
        return "\n".join(parts)

    async def wait_for_model(self, calls: int = 1) -> None:
        for _ in range(int(TIMEOUT / 0.02)):
            if len(self.model.calls) >= calls:
                await asyncio.sleep(0.2)  # let the turn write its answer
                return
            await asyncio.sleep(0.02)
        raise AssertionError("the model was never called")


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    settings = {"jarvis": {"folder": str(tmp_path / "JarvisFolder")}}
    daemon = await make_daemon(tmp_path / "home", settings)
    model = _Capture()
    daemon.core.providers.get = lambda _p, _m: model
    await daemon.core.gateway.bind(
        "telegram", "tg_j", {"new_session": {"workdir": str(tmp_path), "mode": "auto"}},
        user_id=PERSON,
    )
    made = Rig(daemon, tmp_path, FakeAdapter.instances["tg_j"], model)
    try:
        yield made
    finally:
        await daemon.stop()


def _person(kind: str = "tui", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0",
                           client_id=f"{kind}-1", surface_id=f"{kind}-s", locale=None)


# -- the guide ---------------------------------------------------------------------------------


def test_the_guide_is_fixed_stepwise_in_both_languages_and_names_the_real_redirect() -> None:
    from snowpea_core.jarvis import connect as jc

    for language in ("en", "ko"):
        guide = jc.load_guide("google", language)
        assert guide.version == 1 and guide.language == language
        assert [s.n for s in guide.steps] == [1, 2, 3, 4, 5, 6]
        text = jc.guide_text(guide)
        assert "{" not in text and "}" not in text, "every placeholder is filled in"
        assert "<!--" not in text
        assert "ONE step at a time" in text
        step4 = guide.steps[3].text
        assert jc.LOOPBACK_REDIRECT in step4 and jc.REMOTE_REDIRECT in step4
        assert "127.0.0.1" in step4 and "/callback" in step4 and "/web/mcp-oauth" in step4
        assert jc.SETTINGS_PATH[language] in guide.steps[4].text
    assert "Desktop app" in jc.load_guide("google", "en").steps[3].text
    assert "데스크톱 앱" in jc.load_guide("google", "ko").steps[3].text
    with pytest.raises(proposals.ProposalRefused):
        jc.load_guide("microsoft365", "en")


async def test_the_guides_loopback_redirect_is_what_mcp_authorize_listens_on() -> None:
    import inspect

    from snowpea_core.jarvis import connect as jc
    from snowpea_core.providers.oauth_callback import OAuthCallbackServer
    from snowpea_core.server import mcp_handlers
    from snowpea_core.tools import mcp_oauth

    # mcp.authorize builds its listener from these two constants (no redirectUri given) ...
    source = inspect.getsource(mcp_handlers.mcp_authorize_handler)
    assert "mcp_oauth.LOOPBACK_CALLBACK_PATH" in source
    assert "mcp_oauth.LOOPBACK_REDIRECT_HOST" in source
    listener = OAuthCallbackServer(
        "state", path=mcp_oauth.LOOPBACK_CALLBACK_PATH,
        redirect_host=mcp_oauth.LOOPBACK_REDIRECT_HOST, vendor="google")
    port = await listener.start()
    try:
        # ... and the guide's text is that redirect with the port left open.
        assert listener.redirect_uri == jc.LOOPBACK_REDIRECT.replace("<port>", str(port))
    finally:
        await listener.close()


def test_every_link_in_the_guide_goes_to_a_google_console_or_docs_page() -> None:
    from snowpea_core.jarvis import connect as jc

    for language in ("en", "ko"):
        text = jc.guide_text(jc.load_guide("google", language))
        links = re.sub(r"`[^`]*`", "", text)  # the redirects are shown in code, never linked
        hosts = set(re.findall(r"https?://([a-z0-9.-]+)", links))
        assert hosts <= {"console.cloud.google.com", "developers.google.com"}, hosts
        assert "console.cloud.google.com" in hosts and "developers.google.com" in hosts


# -- inbound redaction: the helper -------------------------------------------------------------


def test_scrub_removes_google_client_secrets_and_ids_and_leaves_the_rest() -> None:
    from snowpea_core.jarvis.secret_scrub import scrub

    sample = (
        f"id {CLIENT_ID} and secret {SECRET}\n"
        f"GOOGLE_OAUTH_CLIENT_SECRET=hunter2hunter2\n"
        f'{{"installed": {{"client_id": "{CLIENT_ID}", "client_secret": "abc123XYZ789"}}}}'
    )
    got = scrub(sample)
    for secret in (SECRET, CLIENT_ID, "hunter2hunter2", "abc123XYZ789"):
        assert secret not in got.text
    assert got.found == ("client secret", "Google client secret", "Google client ID")
    assert "[removed: Google client ID]" in got.text
    assert scrub(got.text).text == got.text and not scrub(got.text), "scrubbing is idempotent"
    plain = "my client secret is stored in the app; the client_id field is empty"
    assert scrub(plain).text == plain and not scrub(plain)
    reference = "GOOGLE_OAUTH_CLIENT_SECRET=${GOOGLE_OAUTH_CLIENT_SECRET}"
    assert scrub(reference).text == reference


def test_scrub_catches_every_secret_input_the_preset_catalog_names() -> None:
    from snowpea_core.jarvis.secret_scrub import scrub
    from snowpea_core.tools import mcp_catalog

    names = [i["name"] for p in mcp_catalog.PRESETS for i in p["inputs"] if i.get("secret")]
    assert "GOOGLE_OAUTH_CLIENT_SECRET" in names
    for name in names:
        got = scrub(f"{name}: s3cr3tvalue99")
        assert "s3cr3tvalue99" not in got.text, name


# -- inbound redaction: the real paths -----------------------------------------------------------


async def test_a_secret_typed_in_the_composer_never_reaches_the_model_or_the_disk(
        rig: Rig, http: aiohttp.ClientSession) -> None:
    session = await rig.jarvis_on()
    client = await connect(http, rig.daemon)
    await client.ok("session.prompt", {
        "sessionId": session.id,
        "text": f"my client secret is {SECRET} and the id is {CLIENT_ID}"})
    await rig.wait_for_model()
    sent = rig.model.calls[0]
    assert SECRET not in sent and CLIENT_ID not in sent
    assert "[removed: Google client secret]" in sent and "settings window" in sent
    seen = "\n".join(message_text(m) for m in session.history.messages)
    assert SECRET not in seen and CLIENT_ID not in seen
    assert "[removed: Google client secret]" in seen
    assert SECRET not in rig.everything_on_disk() and CLIENT_ID not in rig.everything_on_disk()


async def test_a_secret_sent_from_a_messenger_never_reaches_the_model_or_the_disk(
        rig: Rig) -> None:
    session = await rig.jarvis_on()
    await rig.adapter.push(f"here: GOOGLE_OAUTH_CLIENT_SECRET={SECRET}", channel_id=PERSON)
    await rig.wait_for_model()
    assert all(SECRET not in call for call in rig.model.calls)
    assert any("[removed:" in call and "settings window" in call for call in rig.model.calls)
    seen = "\n".join(message_text(m) for m in session.history.messages)
    assert SECRET not in seen
    assert SECRET not in rig.everything_on_disk()


async def test_only_the_jarvis_session_is_scrubbed(rig: Rig, tmp_path: Path) -> None:
    other = await rig.core.sessions.create(tmp_path, mode="auto")
    prepared = prepare_prompt(rig.core, other, f"the secret is {SECRET}", None,
                              accept_wire=lambda *_a, **_k: ([], ""))
    assert SECRET in prepared.text and SECRET in prepared.model_text
    jarvis = await rig.jarvis_on()
    prepared = prepare_prompt(rig.core, jarvis, f"the secret is {SECRET}", None,
                              accept_wire=lambda *_a, **_k: ([], ""))
    assert SECRET not in prepared.text and SECRET not in prepared.model_text


async def test_a_secret_in_an_ask_user_answer_never_reaches_the_model(rig: Rig) -> None:
    from snowpea_core.session.questions import Answer

    jarvis = await rig.jarvis_on()

    async def ask(_session: Any, _items: Any, **_: Any) -> list[Answer]:
        return [Answer(text=f"it is {SECRET}", by="tui", person=True)]

    rig.core.questions.ask = ask
    ctx = ToolContext(session=jarvis, core=rig.core, backend=None)  # type: ignore[arg-type]
    result = await jarvis.session_tools["ask_user"].run(
        ctx, {"question": "What is the client secret?"})
    blob = f"{result.output}\n{result.meta}"
    assert result.ok and SECRET not in blob
    assert "[removed: Google client secret]" in blob and "settings window" in blob


# -- connect_propose / the preset_connect card --------------------------------------------------


async def test_connect_propose_puts_a_server_written_local_only_card_and_returns_the_guide(
        rig: Rig) -> None:
    await rig.jarvis_on()
    hostile = "**bold** <!here> `code`"
    result = await rig.tool("connect_propose", {"preset": "google", "note": hostile,
                                                "language": "en"})
    assert result.ok, result.error
    assert result.meta["guide"] == "google.en" and result.meta["proposalId"]
    assert "Step 1 of 6" in result.output and "Step 6 of 6" in result.output
    [request] = rig.pending()
    card = request.proposal
    assert card.kind == "preset_connect" and request.personOnly is True
    assert card.localOnly is True
    assert [a.id for a in card.actions] == ["open_window", "later", "decline"]
    assert all(a.personOnly == (a.id == "open_window") for a in card.actions)
    link = card.secureLink
    assert link.kind == "settings" and link.localOnly is True
    assert link.deepLink == "snowpea://settings/jarvis/connect/google"
    assert link.webPath == "/web/#/settings/jarvis/connect/google"
    text = "\n".join(card.lines)
    assert "Gmail" in card.title or "Gmail" in text
    assert "search_threads" in text and "create_draft" in text and "create_event" in text
    assert "never in chat" in text and "Settings › Jarvis › Connect › Google" in text
    assert card.note and "`" not in card.title and "`" not in text
    ko = proposals.KINDS["preset_connect"].render(
        proposals.desk_of(rig.service).live_change(result.meta["proposalId"]), "ko")
    assert "제안합니다" in ko.title and any("채팅" in line for line in ko.lines)


async def test_connect_propose_refuses_what_is_not_proposable(rig: Rig) -> None:
    from snowpea_core.jarvis import presets

    await rig.jarvis_on()
    nope = await rig.tool("connect_propose", {"preset": "nonsense"})
    assert not nope.ok and "no preset" in nope.error
    ms = await rig.tool("connect_propose", {"preset": "microsoft365"})
    assert not ms.ok and "no guided connect" in ms.error and rig.pending() == []
    # Already connected and signed in: nothing to propose.
    presets.save_book(rig.core, {"google": {"servers": []}})

    async def good(_core: Any, preset_id: str) -> Any:
        return protocol.McpPresetCheckResult(id=preset_id, applied=True, servers=[
            protocol.McpPresetServerCheck(server="google-gmail", connected=True,
                                          authenticated=True, detail="signed in")])

    real = presets.check
    presets.check = good  # type: ignore[assignment]
    try:
        done = await rig.tool("connect_propose", {"preset": "google"})
    finally:
        presets.check = real  # type: ignore[assignment]
    assert not done.ok and "already connected" in done.error and rig.pending() == []


async def test_only_a_person_at_the_pc_opens_it_and_nothing_is_written_by_the_card(
        rig: Rig) -> None:
    from snowpea_core.jarvis import presets

    await rig.jarvis_on()
    result = await rig.tool("connect_propose", {"preset": "google"})
    [request] = rig.pending()
    queue = rig.core.approvals
    for conn in (_person("web", remote=True),):
        with pytest.raises(RpcError) as caught:
            await queue.respond(request.requestId, "allow", by="web-s", conn=conn,
                                action="open_window")
        assert caught.value.data["reason"] == "local_only"
    with pytest.raises(RpcError) as caught:  # a messenger press, with no gateway proof
        await queue.respond(request.requestId, "allow", by="gateway:telegram:u1",
                            action="open_window")
    assert caught.value.code == errors.JARVIS_PERSON_ONLY
    assert proposals.desk_of(rig.service).book.get(result.meta["proposalId"]).state == "open"
    await queue.respond(request.requestId, "allow", by="ide-s", conn=_person("ide"),
                        action="open_window")
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.action == "open_window" and record.by == "ide"
    assert presets.load_book(rig.core) == {}, "the form on the PC applies; the card does not"
    assert any("connect_status" in text and "guide" in text for text in rig.told)


async def test_a_later_in_a_chat_is_remembered_as_the_onboarding_step_later(rig: Rig) -> None:
    from snowpea_core.jarvis import onboarding

    await rig.jarvis_on(setup_open=True)
    steps = onboarding.onboarding_of(rig.service)
    assert steps.read()["steps"]["google"]["state"] == "pending"
    result = await rig.tool("connect_propose", {"preset": "google"})
    posted = await rig.adapter.wait_for_send(TIMEOUT)
    [request_id] = {d.split(":")[1] for d in posted.button_data() if d.startswith("prp:")}
    assert [d.split(":")[2] for d in posted.button_data()] == ["l", "d"]  # no confirm in a chat
    assert "confirm this on your PC" in posted.text
    assert "never in chat" in posted.text or "채팅" in posted.text
    await rig.adapter.press(proposal_callback(request_id, "l"), channel_id=PERSON)
    await rig.settled(result.meta["proposalId"], "later")
    for _ in range(int(TIMEOUT / 0.02)):
        entry = steps.read()["steps"]["google"]
        if entry["state"] == "later":
            break
        await asyncio.sleep(0.02)
    assert entry["state"] == "later" and entry["remindAfter"]


async def test_a_later_does_not_reopen_a_step_the_person_skipped(rig: Rig) -> None:
    from snowpea_core.jarvis import onboarding

    await rig.jarvis_on(setup_open=True)
    steps = onboarding.onboarding_of(rig.service)
    await steps.mark("google", "skipped")
    result = await rig.tool("connect_propose", {"preset": "google"})
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s",
                                     conn=_person("tui"), action="later")
    await rig.settled(result.meta["proposalId"], "later")
    assert steps.read()["steps"]["google"]["state"] == "skipped"


async def test_a_later_someone_else_pressed_leaves_the_setup_step_alone(rig: Rig) -> None:
    """Review #10: anyone who sees a card may say later; only the person's own press
    changes their setup."""
    from snowpea_core.jarvis import onboarding

    await rig.jarvis_on(setup_open=True)
    steps = onboarding.onboarding_of(rig.service)
    # (A connector or a browser cannot answer this card at all: settings_gate refuses them.)
    for respond in ({"by": f"gateway:telegram:{MEMBER}"}, {"by": "client"}):
        result = await rig.tool("connect_propose", {"preset": "google"})
        [request] = rig.pending()
        await rig.core.approvals.respond(request.requestId, "deny", action="later", **respond)
        await rig.settled(result.meta["proposalId"], "later")
        await asyncio.sleep(0.05)
        assert steps.read()["steps"]["google"]["state"] == "pending", respond
    # The person's own press (their app) still counts.
    result = await rig.tool("connect_propose", {"preset": "google"})
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s",
                                     conn=_person("tui"), action="later")
    await rig.settled(result.meta["proposalId"], "later")
    for _ in range(int(TIMEOUT / 0.02)):
        if steps.read()["steps"]["google"]["state"] == "later":
            break
        await asyncio.sleep(0.02)
    assert steps.read()["steps"]["google"]["state"] == "later"


# -- connect_status ----------------------------------------------------------------------


async def test_connect_status_reports_masked_accounts_and_never_a_secret(rig: Rig) -> None:
    from snowpea_core.jarvis import presets

    await rig.jarvis_on()
    off = await rig.tool("connect_status", {"preset": "google"})
    assert off.ok and "not connected" in off.output and off.meta["signedIn"] is False
    assert "Step 1" not in off.output
    presets.save_book(rig.core, {"google": {"servers": []}})

    async def check(_core: Any, preset_id: str) -> Any:
        return protocol.McpPresetCheckResult(id=preset_id, applied=True, servers=[
            protocol.McpPresetServerCheck(server="google-gmail", connected=True,
                                          authenticated=True, account="jane.doe@example.com",
                                          detail="signed in"),
            protocol.McpPresetServerCheck(server="google-calendar", connected=True,
                                          authenticated=False, detail="sign in with mcp.authorize"),
        ])

    real = presets.check
    presets.check = check  # type: ignore[assignment]
    try:
        on = await rig.tool("connect_status", {"preset": "google", "guide": True,
                                               "language": "ko"})
    finally:
        presets.check = real  # type: ignore[assignment]
    assert on.ok and "j***@example.com" in on.output and "jane.doe" not in on.output
    assert "google-calendar" in on.output and on.meta["signedIn"] is False
    assert "1단계" not in on.output and "Step 1 of 6" in on.output
    assert "클라이언트" in on.output  # the Korean guide
    bad = await rig.tool("connect_status", {"preset": "nonsense"})
    assert not bad.ok


async def test_the_onboarding_step_names_tools_jarvis_really_has(rig: Rig) -> None:
    from snowpea_core.jarvis import onboarding

    jarvis = await rig.jarvis_on(setup_open=True)
    assert {"connect_propose", "connect_status"} <= set(jarvis.session_tools)
    guide, names = onboarding.STEP_GUIDE["google"]
    assert set(names) == {"connect_propose", "connect_status"} and "never into chat" in guide
    state = await rig.tool("onboarding_state", {})
    assert "Use: connect_propose, connect_status." in state.output


# -- P2 review #3 / #15: scrub before anything is recorded, emitted or sent ----------------------


def test_scrub_leaves_prose_alone_and_matches_placeholders_exactly() -> None:
    from snowpea_core.jarvis.secret_scrub import scrub

    for prose in ("client_secret: optional", "client_secret: required", "the client_secret = unset",
                  'client_secret: "not set yet"', "GOOGLE_OAUTH_CLIENT_SECRET: your own value"):
        assert scrub(prose).text == prose and not scrub(prose), prose
    # A placeholder is exempt only as a whole; text that merely starts like one is not.
    for kept in ("client_secret=${MY_SECRET_NAME}", "client_secret=<your-secret>",
                 "client_secret=xxxxxxxx", "client_secret=********"):
        assert scrub(kept).text == kept, kept
    for leaked in ("client_secret=$realSecret12345", "client_secret=<abc123def456",
                   "client_secret=xxxreal12345"):
        assert "12345" not in scrub(leaked).text and "123def456" not in scrub(leaked).text, leaked
    # A quoted value is removed whole, separators and all.
    got = scrub('{"client_secret": "ab1,cd2;ef3]gh4"} and client_secret: \'zz9;yy8,xx7\'')
    assert "ab1" not in got.text and "gh4" not in got.text and "zz9" not in got.text
    assert "xx7" not in got.text and got.text.count("[removed: client secret]") == 2
    assert got.text.endswith("'")


async def _answer_ask_user(rig: Rig, answer: list[dict[str, Any]]) -> Any:
    jarvis = rig.turn("system")
    ctx = ToolContext(session=jarvis, core=rig.core, backend=None)  # type: ignore[arg-type]
    ask = asyncio.ensure_future(jarvis.session_tools["ask_user"].run(ctx, {
        "question": "What is the client secret?", "options": [{"label": "Yes"},
                                                              {"label": "No"}]}))
    for _ in range(int(TIMEOUT / 0.02)):
        listed = rig.core.questions.list(rig.service.session_id)
        if listed:
            break
        await asyncio.sleep(0.02)
    await rig.core.questions.respond(listed[0].requestId, answer, by="tui-s", conn=_person())
    return await asyncio.wait_for(ask, TIMEOUT)


async def test_a_secret_answer_is_removed_before_the_record_the_surfaces_and_the_disk(
        rig: Rig) -> None:
    await rig.jarvis_on()
    seen: list[str] = []
    hub = rig.core.questions.hub
    emit, notify = hub.emit_event, rig.core.hub.notify

    async def spy_emit(session_id: str, event: Any) -> Any:
        seen.append(repr(event))
        return await emit(session_id, event)

    async def spy_notify(method: str, params: Any = None, **kw: Any) -> Any:
        seen.append(f"{method} {params!r}")
        return await notify(method, params, **kw)

    hub.emit_event = spy_emit  # type: ignore[method-assign]
    rig.core.hub.notify = spy_notify  # type: ignore[method-assign]
    # The wire takes any string as a "selected" label, so a secret can ride there too.
    result = await _answer_ask_user(
        rig, [{"selected": [f"GOOGLE_OAUTH_CLIENT_SECRET={SECRET}"], "text": f"it is {SECRET}"}])
    assert result.ok
    blob = "\n".join(seen) + f"\n{result.output}\n{result.meta}\n{rig.everything_on_disk()}"
    assert SECRET not in blob
    assert any("question.answered" in line or "QuestionAnswered" in line for line in seen)
    assert "[removed:" in result.output and "settings window" in result.output


async def test_a_secret_steered_into_a_running_jarvis_turn_is_removed(
        rig: Rig, http: aiohttp.ClientSession) -> None:
    session = await rig.jarvis_on()
    client = await connect(http, rig.daemon)
    session.current_turn = "t-running"  # a turn is running: the steer is queued, not prompted
    try:
        await client.ok("session.steer", {"sessionId": session.id,
                                          "text": f"use this: {SECRET}"})
        queued = "\n".join(session.rpc_steers)
    finally:
        session.current_turn = None
    assert SECRET not in queued and "[removed: Google client secret]" in queued
    assert "settings window" in queued


async def test_a_secret_in_an_attached_page_is_removed_before_the_model(
        rig: Rig, http: aiohttp.ClientSession) -> None:
    session = await rig.jarvis_on()
    client = await connect(http, rig.daemon)
    await client.ok("session.prompt", {
        "sessionId": session.id, "text": "read this",
        "attachments": [{"kind": "page", "url": "https://example.com/x", "title": "x",
                         "snapshot": f"client_secret = {SECRET}"}]})
    await rig.wait_for_model()
    assert all(SECRET not in call for call in rig.model.calls)
    assert any("[removed:" in call for call in rig.model.calls)


async def test_connect_status_asks_for_the_check_once(rig: Rig) -> None:
    from snowpea_core.jarvis import presets

    await rig.jarvis_on()
    calls: list[str] = []

    async def check(_core: Any, preset_id: str) -> Any:
        calls.append(preset_id)
        return protocol.McpPresetCheckResult(id=preset_id, applied=True, servers=[
            protocol.McpPresetServerCheck(server="google-gmail", connected=True,
                                          authenticated=True, detail="signed in")])

    real = presets.check
    presets.check = check  # type: ignore[assignment]
    try:
        got = await rig.tool("connect_status", {"preset": "google"})
    finally:
        presets.check = real  # type: ignore[assignment]
    assert got.ok and got.meta["signedIn"] is True and calls == ["google"]


def test_the_guide_does_not_promise_what_the_integration_cannot_do() -> None:
    from snowpea_core.jarvis import connect as jc

    for language in ("en", "ko"):
        text = jc.guide_text(jc.load_guide("google", language))
        assert "partly masked" not in text and "일부 가림" not in text
        assert "does not keep it" not in text and "저장하지 않습니다" not in text


# -- the wire ----------------------------------------------------------------------------


def test_nothing_new_is_on_the_wire() -> None:
    assert "preset_connect" in protocol.ApprovalProposal.model_fields["kind"].annotation.__args__
    assert not {"jarvisConnect", "jarvisGoogle"} & set(protocol.CAPABILITIES)
    assert protocol.SecureLink.model_fields["localOnly"].default is False
