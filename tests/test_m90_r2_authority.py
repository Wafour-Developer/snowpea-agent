"""M90 security round 2, authority lane (p34-verify.md, P4): connector accounts, nested
recipients, exact question fingerprints and linked-machine mode ceilings.

Each test reproduces one item of the closure verification on the code before the fix.
Daemons run on throwaway homes under ``tmp_path``; MCP servers are stand-in tools.
Hostile values are Python literals here, never shell input.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from test_m90_answering import _rig
from test_m90_p4sec_authority import (
    OWN,
    Tools,
    _action_card,
    _confirm_last,
    _connector,
    _order_card,
)

from snowpea_core.jarvis import decisions as dec
from snowpea_core.jarvis import orders, remote_work
from snowpea_core.jarvis import tools as jt
from snowpea_core.server.protocol import (
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisPrecedentMatch,
)
from snowpea_core.tools import mcp_client, mcp_oauth
from snowpea_core.tools.registry import ToolContext

URL = "https://mail.example/mcp"
BOSS = "boss@example.com"


def _sign_in(home: Any, principal: str | None, token: str, **kw: Any) -> None:
    """What a finished sign-in (or a refresh) leaves in the token store."""
    record: dict[str, Any] = {"url": URL, "access_token": token, "refresh_token": "r-" + token}
    if principal is not None:
        record["principal"] = principal
    mcp_oauth.TokenStore(home).put("mailer", record, **kw)


# -- an OAuth account change breaks the binding --------------------------------------------


async def test_an_oauth_account_change_needs_a_new_confirmation(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        home = rig.core.paths.home
        mail = Tools(rig.core, "mailer")
        mail.add("send_mail")
        _connector("mailer", URL)
        _sign_in(home, "https://login.example|alice", "t-1")
        call = {"to": [BOSS], "subject": "Re: plan", "body": "tomorrow"}
        made = await _action_card(rig, {"server": "mailer", "tool": "send_mail", "args": call})
        assert made.ok, made.error
        # Signed in again as someone else while the card is open.
        _sign_in(home, "https://login.example|mallory", "t-2")
        settled = await _confirm_last(rig)
        assert settled.state == "failed" and mail.calls == []
        # A refresh of the same account keeps the confirmation good.
        made = await _action_card(rig, {"server": "mailer", "tool": "send_mail", "args": call})
        assert made.ok, made.error
        _sign_in(home, "https://login.example|mallory", "t-3")
        settled = await _confirm_last(rig)
        assert settled.state == "confirmed" and len(mail.calls) == 1
    finally:
        mcp_client.MANAGER._servers.pop("mailer", None)
        await rig.stop()


def test_a_sign_in_whose_account_is_unknown_bumps_the_generation(tmp_path: Path) -> None:
    store = mcp_oauth.TokenStore(tmp_path)
    _sign_in(tmp_path, None, "t-1", fresh_sign_in=True)
    first = store.get("mailer", URL)
    _sign_in(tmp_path, None, "t-2")  # a refresh: same generation
    assert store.get("mailer", URL)["generation"] == first["generation"]
    _sign_in(tmp_path, None, "t-3", fresh_sign_in=True)  # a new sign-in, account unknown
    assert store.get("mailer", URL)["generation"] > first["generation"]
    _sign_in(tmp_path, "iss|alice", "t-4", fresh_sign_in=True)
    known = store.get("mailer", URL)["generation"]
    _sign_in(tmp_path, "iss|alice", "t-5", fresh_sign_in=True)  # the same account again
    assert store.get("mailer", URL)["generation"] == known


async def test_a_live_connection_never_sends_another_accounts_token(tmp_path: Path) -> None:
    _sign_in(tmp_path, "iss|alice", "t-1", fresh_sign_in=True)
    auth = mcp_oauth.BearerAuth(mcp_oauth.TokenStore(tmp_path), "mailer", URL)
    flow = auth.async_auth_flow(httpx2.Request("POST", URL))
    sent = await flow.__anext__()
    assert sent.headers["Authorization"] == "Bearer t-1"
    await flow.aclose()
    _sign_in(tmp_path, "iss|mallory", "t-2", fresh_sign_in=True)
    again = auth.async_auth_flow(httpx2.Request("POST", URL))
    with pytest.raises(mcp_oauth.OAuthError):
        await again.__anext__()


def test_the_id_token_names_the_account() -> None:
    import base64
    import json

    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    token = ".".join([part({"alg": "none"}), part({"iss": "https://login.example",
                                                   "sub": "alice", "tid": "t1"}), ""])
    assert mcp_oauth.principal_of({"id_token": token}) == "https://login.example|alice|t1"
    assert mcp_oauth.principal_of({"id_token": "not-a-jwt"}) is None
    assert mcp_oauth.principal_of({}) is None


# -- nested recipients, unsupported shapes, the item at every write --------------------------


async def test_an_order_never_covers_nested_or_defaulted_recipients(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        core = rig.core
        mail = Tools(core, "mailer")
        mail.add("send_nested", {"type": "object", "properties": {
            "to": {"type": "array"}, "body": {"type": "string"},
            "message": {"type": "object", "properties": {"cc": {"type": "array"}}}}})
        mail.add("send_default", {"type": "object", "properties": {
            "to": {"type": "array"}, "body": {"type": "string"},
            "cc": {"type": "array", "default": [BOSS]}}})
        mail.add("send_any", {"type": "object", "properties": {
            "to": {"type": "array"}, "body": {"type": "string"},
            "extra": {"anyOf": [{"type": "string"}, {"type": "object"}]}}})
        core.settings.jarvis.person.addresses = [OWN]
        item = rig.service.agenda.create(
            JarvisAgendaCreateParams(title="digest", kind="mail", action="report"),
            actor="person")
        nested = await _order_card(rig, "mailer", ["send_nested"], {
            "to": {"personAddresses": True}, "body": {"maxLength": 100},
            "message": {"equals": {"cc": [BOSS]}}}, item.id)
        assert not nested.ok and "message" in nested.error
        defaulted = await _order_card(rig, "mailer", ["send_default"], {
            "to": {"personAddresses": True}, "body": {"maxLength": 100}}, item.id)
        assert not defaulted.ok and "default" in defaulted.error
        shaped = await _order_card(rig, "mailer", ["send_any"], {
            "to": {"personAddresses": True}, "body": {"maxLength": 100}}, item.id)
        assert not shaped.ok and "extra" in shaped.error
        assert mail.calls == []
    finally:
        await rig.stop()


async def test_every_guarded_write_rechecks_the_item(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        core = rig.core
        mail = Tools(core, "mailer")
        mail.add("send_mail")
        core.settings.jarvis.person.addresses = [OWN]
        item = rig.service.agenda.create(
            JarvisAgendaCreateParams(title="digest", kind="mail", action="report"),
            actor="person")
        made = await _order_card(rig, "mailer", ["send_mail"], {
            "to": {"personAddresses": True}, "subject": {"prefix": "[Jarvis]"},
            "body": {"maxLength": 100}}, item.id)
        assert made.ok, made.error
        assert (await _confirm_last(rig)).state == "confirmed"
        [order] = orders.book_of(rig.service).list()
        worker = await rig.worker()
        ctx = ToolContext(session=worker, core=core, backend=None)  # type: ignore[arg-type]
        guarded = orders.guarded_tool(core, order.id, "mailer", "send_mail")
        assert guarded is not None
        ok_call = {"to": [OWN], "subject": "[Jarvis] digest", "body": "3 new"}
        assert (await guarded.run(ctx, ok_call)).ok
        # The person closes the item while the worker still runs.
        rig.service.agenda.close(JarvisAgendaCloseParams(id=item.id, outcome="done"),
                                 actor="person")
        late = await guarded.run(ctx, ok_call)
        assert not late.ok and "open" in (late.error or "")
        assert len(mail.calls) == 1
    finally:
        await rig.stop()


# -- exact question fingerprints compare exactly ----------------------------------------------


def test_an_exact_question_record_never_folds_case_spacing_or_width() -> None:
    asked = [{"question": "Deploy to Prod-A?", "options": [
        {"label": "Prod-A", "description": "the prod cluster", "preview": "kubectl apply"}]}]
    variants = [
        [{"question": "deploy to prod-a?", "options": asked[0]["options"]}],
        [{"question": "Deploy  to Prod-A?", "options": asked[0]["options"]}],
        [{"question": "Deploy to Prod-A?", "options": [
            {"label": "prod-a", "description": "the prod cluster", "preview": "kubectl apply"}]}],
        [{"question": "Deploy to Prod-A?", "options": [
            {"label": "Prod-A", "description": "the ｐｒｏｄ cluster",
             "preview": "kubectl apply"}]}],
        [{"question": "Deploy to Prod-A?", "options": [
            {"label": "Prod-A", "description": "the prod cluster",
             "preview": "kubectl  apply"}]}],
    ]
    texts, options = dec.question_shape(asked)
    exact = JarvisPrecedentMatch(
        fingerprint=dec.question_fingerprint(asked), questions=texts, options=options,
        optionsDigest=dec.options_digest(asked),
        answers=[{"selected": ["Prod-A"], "text": None}])  # type: ignore[list-item]
    assert dec.question_matches(exact, asked)
    for other in variants:
        assert not dec.question_matches(exact, other), other
    # "similar" still folds the question text, but the options must be the same, exactly.
    similar = exact.model_copy(update={"similar": True})
    reworded = [{"question": "Deploy to Prod-A now?", "options": asked[0]["options"]}]
    assert dec.question_matches(similar, reworded)
    for other in variants[2:]:
        assert not dec.question_matches(similar, other), other


# -- a linked machine's unknown mode is never "accept" ----------------------------------------


async def test_a_remote_prompt_with_an_unknown_mode_respects_the_ceiling(
        monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    async def fake_call(_service: Any, _machine: str, method: str, _params: Any) -> Any:
        sent.append(method)
        return {"turnId": "t-1"}

    class Cache:
        def __init__(self, mode: str | None) -> None:
            self.mode = mode

        def get_session(self, _qid: str) -> Any:
            return SimpleNamespace(mode=self.mode, title="remote")

    cache = Cache(None)
    settings = SimpleNamespace(web=SimpleNamespace(remote=SimpleNamespace(maxMode="accept")))
    service = SimpleNamespace(core=SimpleNamespace(settings=settings, machines=None),
                              record_decision=lambda **_kw: None)
    monkeypatch.setattr(remote_work, "_call", fake_call)
    monkeypatch.setattr(remote_work, "_cache", lambda _service: cache)
    monkeypatch.setattr(jt, "cause", lambda _ctx: SimpleNamespace(kind="remote_login"))

    async def no_access(*_a: Any, **_kw: Any) -> None:
        return None

    monkeypatch.setattr(jt, "_access", no_access)
    target = jt.Target("m1:s-1", None, None, False, "remote", "machine:m1",
                       machine_id="m1", remote_id="s-1")
    with pytest.raises(jt.Refused):
        await remote_work.remote_session_prompt(service, None, target, "go", None)
    with pytest.raises(jt.Refused):
        await remote_work.remote_session_steer(service, None, target, "go")
    assert sent == []
    cache.mode = "auto"
    with pytest.raises(jt.Refused):
        await remote_work.remote_session_prompt(service, None, target, "go", None)
    cache.mode = "accept"
    await remote_work.remote_session_prompt(service, None, target, "go", None)
    assert sent == ["session.prompt"]
    # No ceiling (maxMode auto, the default): an unknown mode is no reason to refuse.
    settings.web.remote.maxMode = "auto"
    cache.mode = None
    await remote_work.remote_session_prompt(service, None, target, "go", None)
    assert sent == ["session.prompt", "session.prompt"]
