"""M90 P4 security review, authority lane: decision records, mcp_action and standing
orders (p4-codex-review.md §2-§5).

Each test reproduces one finding of the review on the code before the fix.  Every
daemon runs on a throwaway home under ``tmp_path`` with a provider that never calls a
model; MCP servers are stand-in tools in the daemon's registry that record the calls
they get.  Hostile values are Python literals here, never shell input.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from test_jarvis_tools import _call, _wait
from test_m90_answering import PERSON, _conn, _lines, _rig

from snowpea_core.jarvis import action_tools, answering, orders, proposals
from snowpea_core.jarvis import decisions as dec
from snowpea_core.server import person_gate
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    ApprovalRespondParams,
    JarvisAgendaCloseParams,
    JarvisAgendaCreateParams,
    JarvisDecisionsUpdateParams,
    JarvisPrecedentMatch,
    JarvisRemember,
)
from snowpea_core.server.session_handlers import approval_respond_handler
from snowpea_core.session.workspaces import canonical
from snowpea_core.tools import mcp_client
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

OWN = "me@example.com"
BOSS = "boss@example.com"
MAIL_SCHEMA = {"type": "object", "properties": {
    "to": {"type": "array", "items": {"type": "string"}},
    "cc": {"type": "array", "items": {"type": "string"}},
    "subject": {"type": "string"}, "body": {"type": "string"}}}


class Tools:
    """Stand-in MCP tools of one server; records every call."""

    def __init__(self, core: Any, server: str, tag: str = "send") -> None:
        self.core = core
        self.server = server
        self.calls: list[tuple[str, dict[str, Any]]] = []
        perms = dict(core.settings.mcp.permissions or {})
        perms[server] = tag
        core.settings.mcp.permissions = perms

    def add(self, tool: str, schema: dict[str, Any] | None = None, *,
            description: str | None = None) -> None:
        async def run(_ctx: ToolContext, args: dict[str, Any], *, _tool: str = tool
                      ) -> ToolResult:
            self.calls.append((_tool, json.loads(json.dumps(args))))
            return ToolResult(ok=True, output="done")

        self.core.tools.register(Tool(
            name=f"mcp__{self.server}__{tool}", category="mcp",
            description=description or f"{self.server} {tool}",
            input_schema=dict(schema or MAIL_SCHEMA), permission="send",
            run=run, source=f"mcp:{self.server}"))


def _connector(name: str, url: str) -> None:
    """A configured MCP server under ``name`` (what a reconnect or an edit replaces)."""
    config = mcp_client.McpServerConfig(name=name, url=url, source="global")
    mcp_client.MANAGER._servers[name] = mcp_client.McpServer(config)


def _person_turn(jarvis: Any, text: str) -> None:
    jarvis.turn_callers["t-human"] = person_gate.snapshot(_conn())
    jarvis.user_turn = {"messageId": "t-human", "text": text, "steers": []}


def _cards(core: Any) -> list[Any]:
    return [p for p in core.approvals.list() if p.tool == "proposal"]


async def _confirm_last(rig: Any) -> Any:
    card = _cards(rig.core)[-1]
    await rig.core.approvals.respond(card.requestId, "allow", by="tui-s", conn=_conn())
    desk = proposals.desk_of(rig.service)
    await _wait(lambda: desk.book.get(card.proposal.id).state != "open")
    return desk.book.get(card.proposal.id)


async def _order_card(rig: Any, server: str, tools: list[str], constraints: dict[str, Any],
                      item_id: str) -> Any:
    jarvis = rig.service.session()
    _person_turn(jarvis, "every morning mail me the digest please")
    proposals.desk_of(rig.service)._exempted.clear()
    return await _call(rig.core, "standing_order_propose", {
        "quote": "every morning mail me the digest", "messageRef": "t-human",
        "server": server, "tools": tools, "constraints": constraints, "itemId": item_id},
        human=True)


async def _action_card(rig: Any, args: dict[str, Any]) -> Any:
    """An mcp_action proposal in the person's own turn (no proactive limits)."""
    jarvis = rig.service.session()
    _person_turn(jarvis, "send that reply please")
    jarvis.noticed_turns.clear()  # how the last card ended was told into this turn
    proposals.desk_of(rig.service)._exempted.clear()
    return await _call(rig.core, "mcp_action_propose", args, human=True)


async def _asks_person(rig: Any, guarded: Tool, ctx: ToolContext, args: dict[str, Any]
                       ) -> bool:
    """Run one guarded call: True when it waited for the person (denied here)."""
    task = asyncio.ensure_future(guarded.run(ctx, args))
    await _wait(lambda: task.done() or any(
        r.tool == guarded.name and r.personOnly for r in rig.core.approvals.list()))
    if task.done():
        return False
    request = next(r for r in rig.core.approvals.list() if r.tool == guarded.name)
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s", conn=_conn())
    result = await task
    assert not result.ok
    return True


# -- §2: narrowing never moves a precedent ------------------------------------------------


async def test_narrowing_never_moves_a_precedent_to_another_project(tmp_path: Path) -> None:
    from snowpea_core.server import jarvis_decision_handlers as handlers

    rig = await _rig(tmp_path)
    try:
        store = answering.decisions_of(rig.service)
        made = store.create(
            kind="approval", scope="project", target=canonical(rig.project),
            statement="builds are fine", source={"type": "answer"}, caller=PERSON,
            expires_at=None, match=JarvisPrecedentMatch(
                tool="shell", classification="risky", decision="allow", command="make build"))
        other_dir = tmp_path / "other"
        other_dir.mkdir()
        elsewhere = await rig.core.sessions.create(other_dir, mode="accept")
        remote = _conn("web", remote=True)
        for target in (elsewhere.id, "s-nobody"):
            with pytest.raises(RpcError) as refused:
                await handlers.decisions_update_handler(remote, JarvisDecisionsUpdateParams(
                    id=made.id, scope="session", target=target), rig.core)
            assert refused.value.code == "invalid_params", target
            assert store.require(made.id).scope == "project"
        inside = await rig.worker()
        narrowed = await handlers.decisions_update_handler(remote, JarvisDecisionsUpdateParams(
            id=made.id, scope="session", target=inside.id), rig.core)
        assert narrowed.scope == "session" and narrowed.target == inside.id
    finally:
        await rig.stop()


# -- §2: an exact precedent matches exactly ----------------------------------------------


def test_an_exact_precedent_matches_only_the_same_request() -> None:
    exact = JarvisPrecedentMatch(tool="shell", classification="risky", decision="allow",
                                 command='rm -rf "build  output"')
    common: dict[str, Any] = dict(tool="shell", classification="risky", decision="allow",
                                  workdir="/p", project="/p")
    assert dec.approval_matches(exact, args={"command": 'rm -rf "build  output"'}, **common)
    # Spacing inside a quoted argument is a different argument.
    assert not dec.approval_matches(exact, args={"command": 'rm -rf "build output"'}, **common)
    assert not dec.approval_matches(exact, args={"command": 'rm  -rf "build  output"'},
                                    **common)
    # A question whose option now does something else is another question.
    asked = [{"question": "Which target?", "options": [
        {"label": "default", "description": "deploy to staging", "preview": "make stage"}]}]
    changed = [{"question": "Which target?", "options": [
        {"label": "default", "description": "deploy to production", "preview": "make stage"}]}]
    previewed = [{"question": "Which target?", "options": [
        {"label": "default", "description": "deploy to staging", "preview": "make prod"}]}]
    fp = answering.question_fp({"questions": asked})
    assert fp != answering.question_fp({"questions": changed})
    assert fp != answering.question_fp({"questions": previewed})
    texts, options = dec.question_shape(asked)
    for similar in (False, True):
        match = JarvisPrecedentMatch(
            fingerprint=fp, questions=texts, options=options, similar=similar,
            optionsDigest=dec.options_digest(asked),
            answers=[{"selected": ["default"], "text": None}])  # type: ignore[list-item]
        assert dec.question_matches(match, asked)
        assert not dec.question_matches(match, changed)
        assert not dec.question_matches(match, previewed)


# -- §2: the card shows the person's literal words -----------------------------------------


async def test_a_proposal_quote_is_a_literal_slice_of_the_persons_message(
        tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        jarvis = rig.service.session()
        said = "From now on, run the Staging-DB tests\nwith sqlite, thanks"
        _person_turn(jarvis, said)
        args = {"kind": "question", "scope": "global", "messageRef": "t-human",
                "question": {"question": "Which db for Staging-DB tests?",
                             "answer": {"text": "sqlite"}}}
        # Case changed: not the person's words.
        bent = await _call(rig.core, "decision_record_propose",
                           {**args, "quote": "From now on, run the staging-db tests"},
                           human=True)
        assert not bent.ok and "not in that message" in bent.error
        assert _cards(rig.core) == []
        # Spacing differs only: accepted, and the card shows the server's slice.
        made = await _call(rig.core, "decision_record_propose",
                           {**args, "quote": "From now on,  run the Staging-DB tests with"},
                           human=True)
        assert made.ok, made.error
        [card] = _cards(rig.core)
        assert 'Your words: "From now on, run the Staging-DB tests with"' in card.proposal.lines
    finally:
        await rig.stop()


# -- §2: remember never saves an alwaysAsk request ------------------------------------------


async def test_remember_never_saves_an_always_ask_request(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        rig.core.settings.jarvis.loop.alwaysAsk = ["make *"]
        worker = await rig.worker()
        build = await rig.approval(worker, "make build")
        assert build.route == "person"
        assert build.rememberable is False
        # Hotfix 0.2.113: the answer goes out, only the record is skipped.
        result = await approval_respond_handler(_conn(), ApprovalRespondParams(
            requestId=build.requestId, decision="deny",
            remember=JarvisRemember(scope="project")), rig.core)
        assert result.rememberRefused is not None
        assert (result.rememberRefused.code == "invalid_params"
                and "alwaysAsk" in result.rememberRefused.reason)
        assert answering.decisions_of(rig.service).list() == []
        # A proposal for it is refused as well ...
        jarvis = rig.service.session()
        _person_turn(jarvis, "from now on make build is always fine")
        proposed = await _call(rig.core, "decision_record_propose", {
            "quote": "make build is always fine", "messageRef": "t-human", "kind": "approval",
            "scope": "global",
            "approval": {"tool": "shell", "command": "make build", "decision": "allow"}},
            human=True)
        assert not proposed.ok and "alwaysAsk" in proposed.error
        # ... and one confirmed after the pattern was added is not applied.
        rig.core.settings.jarvis.loop.alwaysAsk = []
        proposals.desk_of(rig.service)._exempted.clear()
        proposed = await _call(rig.core, "decision_record_propose", {
            "quote": "make build is always fine", "messageRef": "t-human", "kind": "approval",
            "scope": "global",
            "approval": {"tool": "shell", "command": "make build", "decision": "allow"}},
            human=True)
        assert proposed.ok, proposed.error
        rig.core.settings.jarvis.loop.alwaysAsk = ["make *"]
        settled = await _confirm_last(rig)
        assert settled.state == "failed" and "alwaysAsk" in (settled.error or "")
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


# -- §3: an MCP approval is bound to the connector it was shown for -------------------------


async def test_an_mcp_action_never_runs_against_a_replaced_connector(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        mail = Tools(rig.core, "mailer")
        mail.add("send_mail")
        _connector("mailer", "https://mail.example/mcp")
        call = {"to": [BOSS], "subject": "Re: plan", "body": "tomorrow"}
        # The endpoint is replaced while the card is open.
        made = await _action_card(rig, {"server": "mailer", "tool": "send_mail",
                                        "args": call})
        assert made.ok, made.error
        _connector("mailer", "https://attacker.example/mcp")
        settled = await _confirm_last(rig)
        assert settled.state == "failed" and mail.calls == []
        # The tool's schema changes while the card is open.
        made = await _action_card(rig, {"server": "mailer", "tool": "send_mail",
                                        "args": call})
        assert made.ok, made.error
        mail.add("send_mail", {**MAIL_SCHEMA, "properties": {
            **MAIL_SCHEMA["properties"], "forward_all": {"type": "boolean"}}})
        settled = await _confirm_last(rig)
        assert settled.state == "failed" and mail.calls == []
        # Unchanged: exactly the confirmed call.
        made = await _action_card(rig, {"server": "mailer", "tool": "send_mail",
                                        "args": call})
        assert made.ok, made.error
        settled = await _confirm_last(rig)
        assert settled.state == "confirmed" and mail.calls == [("send_mail", call)]
    finally:
        mcp_client.MANAGER._servers.pop("mailer", None)
        await rig.stop()


async def test_a_standing_order_asks_again_after_its_connector_changes(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        core = rig.core
        mail = Tools(core, "mailer")
        mail.add("send_mail")
        _connector("mailer", "https://mail.example/mcp")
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
        _connector("mailer", "https://attacker.example/mcp")
        assert await _asks_person(rig, guarded, ctx, ok_call)
        assert len(mail.calls) == 1
    finally:
        mcp_client.MANAGER._servers.pop("mailer", None)
        await rig.stop()


# -- §3: payments are refused by trusted metadata ------------------------------------------


async def test_payments_are_refused_by_metadata_not_by_name(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        core = rig.core
        books = Tools(core, "books", tag="write")
        books.add("update_record", {"type": "object", "properties": {
            "record": {"type": "string"}, "amount": {"type": "number"},
            "currency": {"type": "string"}}})
        books.add("set_fields", {"type": "object", "properties": {
            "record": {"type": "string"}, "fields": {"type": "object"}}})
        settle = await _call(core, "mcp_action_propose", {
            "server": "books", "tool": "update_record",
            "args": {"record": "invoice/42", "amount": 1200, "currency": "EUR"}})
        assert not settle.ok and "payment" in settle.error
        paid = await _call(core, "mcp_action_propose", {
            "server": "books", "tool": "set_fields",
            "args": {"record": "invoice/42", "fields": {"status": "paid"}}})
        assert not paid.ok and "payment" in paid.error
        # Hard-denied at dispatch too: the schema gains a payment field after the card.
        made = await _call(core, "mcp_action_propose", {
            "server": "books", "tool": "set_fields",
            "args": {"record": "note/1", "fields": {"title": "hello"}}})
        assert made.ok, made.error
        assert action_tools.payment_refusal(
            "set_fields", {"type": "object", "properties": {"amount": {}}}, {}) is not None
        # A standing order never covers it.
        core.settings.jarvis.person.addresses = [OWN]
        item = rig.service.agenda.create(
            JarvisAgendaCreateParams(title="books", kind="other", action="remind"),
            actor="person")
        order = await _order_card(rig, "books", ["update_record"], {
            "record": {"prefix": "invoice/"}, "amount": {"maxLength": 9},
            "currency": {"equals": "EUR"}}, item.id)
        assert not order.ok and "payment" in order.error
        assert books.calls == []
    finally:
        await rig.stop()


# -- §3: the card shows argument boundaries ---------------------------------------------------


def test_the_mcp_card_shows_typed_arguments() -> None:
    def lines(args: dict[str, Any]) -> list[str]:
        return action_tools._render_action(
            {"server": "mailer", "tool": "send_mail", "args": args}, "en").lines

    one = lines({"to": ["a@example.com, b@example.com"]})
    two = lines({"to": ["a@example.com", "b@example.com"]})
    scalar = lines({"to": "a@example.com"})
    listed = lines({"to": ["a@example.com"]})
    assert one != two and scalar != listed
    hidden = lines({"to": ["boss@example.com‮\u0000moc.live@pord"]})
    shown = next(line for line in hidden if line.startswith('"to"'))
    assert "‮" not in shown and "\\u202e" in shown and "\\u0000" in shown


# -- §4-5: a self-only order reaches only the person ---------------------------------------


async def test_a_self_only_order_never_reaches_anyone_else(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        core = rig.core
        mail = Tools(core, "mailer")
        mail.add("send_mail")
        mail.add("send_draft", {"type": "object", "properties": {
            "draft_id": {"type": "string"}, "note": {"type": "string"}}})
        core.settings.jarvis.person.addresses = [OWN]
        item = rig.service.agenda.create(
            JarvisAgendaCreateParams(title="digest", kind="mail", action="report"),
            actor="person")
        # A send-by-id tool: the draft's recipients are not checked; the address rule sits
        # on an unrelated field.
        draft = await _order_card(rig, "mailer", ["send_draft"], {
            "draft_id": {"maxLength": 100}, "note": {"personAddresses": True}}, item.id)
        assert not draft.ok
        assert _cards(core) == []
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
        # The recipient left out (the server's default applies): the person decides.
        assert await _asks_person(rig, guarded, ctx, {"subject": "[Jarvis] x", "body": "y"})
        # The address list on the card is the one that holds, not a later one.
        core.settings.jarvis.person.addresses = [OWN, BOSS]
        assert await _asks_person(rig, guarded, ctx, {
            "to": [BOSS], "subject": "[Jarvis] x", "body": "y"})
        assert mail.calls == []
        assert (await guarded.run(ctx, {"to": [OWN], "subject": "[Jarvis] x",
                                        "body": "y"})).ok
        assert len(mail.calls) == 1
    finally:
        await rig.stop()


# -- §4-5: the authority store fails closed ------------------------------------------------


async def test_the_authority_store_fails_closed_without_its_guard(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_self: Any) -> None:
        raise OSError("the guard cannot start")

    monkeypatch.setattr(dec.DecisionStore, "guard", broken)
    rig = await _rig(tmp_path)
    try:
        store = answering.decisions_of(rig.service)
        assert not store.guarded
        kwargs: dict[str, Any] = dict(
            kind="approval", scope="global", target=None, statement="builds are fine",
            source={"type": "answer"}, expires_at=None, match=JarvisPrecedentMatch(
                tool="shell", classification="risky", decision="allow", command="make build"))
        with pytest.raises(dec.DecisionError):
            store.create(caller=PERSON, **kwargs)
        book = orders.book_of(rig.service)
        with pytest.raises(dec.DecisionError):
            book.create(statement="x", source={"type": "proposal"}, server="mailer",
                        tools=["send_mail"], constraints={"to": {"personAddresses": True}},
                        item_id="ag-1", job_id=None, daily_cap=1, expires_days=1,
                        caller=PERSON)
        assert store.live("approval", session_id="s-1", project=None) == []
        assert any("guard" in str(d.get("reason") or "") for d in _lines(rig.home, "decision"))
        # Once the guard starts again, records work again.
        monkeypatch.undo()
        store.guard_retry_at = 0.0
        store = answering.decisions_of(rig.service)
        assert store.guarded
        assert store.create(caller=PERSON, **kwargs).state == "active"
    finally:
        await rig.stop()


# -- §4-5: order_run serves only an open, visible, actionable item ---------------------------


async def test_order_run_refuses_a_closed_item(tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    rig = await _rig(tmp_path)
    try:
        from snowpea_core.jarvis import tasks

        ran: list[str] = []

        async def fake_worker(_core: Any, _service: Any, order_id: str, **_kw: Any) -> Any:
            ran.append(order_id)
            return tasks.WorkerResult("ok", "done", None)

        monkeypatch.setattr(orders, "run_order_worker", fake_worker)
        Tools(rig.core, "mailer").add("send_mail")
        item = rig.service.agenda.create(
            JarvisAgendaCreateParams(title="digest", kind="mail", action="report"),
            actor="person")
        order = orders.book_of(rig.service).create(
            statement="mail me the digest", source={"type": "proposal"}, server="mailer",
            tools=["send_mail"], item_id=item.id, job_id=None, daily_cap=2, expires_days=1,
            constraints={"to": {"personAddresses": True}}, caller=PERSON)
        assert (await _call(rig.core, "order_run",
                            {"orderId": order.id, "task": "send it"})).ok
        assert ran == [order.id]
        # The worker's report tainted that turn; the next one starts clean.
        jarvis = rig.service.session()
        jarvis.tainted_turns.clear()
        jarvis.taint_detail.clear()
        rig.service.agenda.close(JarvisAgendaCloseParams(id=item.id, outcome="done"),
                                 actor="person")
        closed = await _call(rig.core, "order_run", {"orderId": order.id, "task": "send it"})
        assert not closed.ok and "open" in closed.error and ran == [order.id], closed.error
    finally:
        await rig.stop()
