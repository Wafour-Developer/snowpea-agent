"""M90 WP19: answering project agents — decision records (precedents), the
never-list, request_escalate, "remember", corrections and the loop breakers.

Every daemon runs on a throwaway home under ``tmp_path`` with a scripted
provider that never calls a model.  Person answers go through the real
``approval.respond`` / ``question.respond`` handlers with a stand-in person
connection; Jarvis's tools are called on its own session.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_jarvis_tools import _call, _daemon, _wait

from snowpea_core.jarvis import answering
from snowpea_core.jarvis import decisions as dec
from snowpea_core.jarvis.delegation import JARVIS, SYSTEM, Caller
from snowpea_core.server import person_gate
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    ApprovalRespondParams,
    JarvisDecisionCorrectParams,
    JarvisPrecedentMatch,
    JarvisRemember,
    QuestionItem,
    QuestionOption,
    QuestionRespondParams,
)
from snowpea_core.server.session_handlers import (
    approval_respond_handler,
    question_respond_handler,
)

PERSON = Caller(kind="connection", surface="tui")


def _conn(kind: str = "tui", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0",
                           client_id=f"{kind}-1", surface_id=f"{kind}-s", locale=None)


def _lines(home: Path, kind: str) -> list[dict[str, Any]]:
    path = home / "jarvis" / "ledger.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [row for row in rows if row.get("type") == kind]


def _store(tmp_path: Path) -> dec.DecisionStore:
    from datetime import UTC, datetime

    return dec.DecisionStore(tmp_path / "home", now=lambda: datetime.now(UTC))


def _question_match(text: str = "Which db?", answer: str = "sqlite") -> JarvisPrecedentMatch:
    texts, options = dec.question_shape([{"question": text}])
    return JarvisPrecedentMatch(fingerprint=dec.question_fingerprint([{"question": text}]),
                                questions=texts, options=options,
                                answers=[{"selected": [], "text": answer}])  # type: ignore[list-item]


# -- the store: only a person creates, narrows or revokes ---------------------------------


def test_only_a_person_creates_a_record(tmp_path: Path) -> None:
    store = _store(tmp_path)
    kwargs: dict[str, Any] = dict(kind="question", scope="global", target=None,
                                  statement="use sqlite", source={"type": "answer"},
                                  match=_question_match(), expires_at=None)
    for nobody in (JARVIS, SYSTEM, Caller(kind="connection", surface="browser"),
                   Caller(kind="connection", surface="connector"),
                   Caller.messenger("telegram", bound_person=False)):
        with pytest.raises(dec.NotAPerson):
            store.create(caller=nobody, **kwargs)
    # A remote web login is a person, but not for a record covering every project.
    with pytest.raises(dec.NotAPerson):
        store.create(caller=Caller(kind="connection", surface="web", remote=True), **kwargs)
    assert store.list() == []
    made = store.create(caller=PERSON, **kwargs)
    assert made.id.startswith("dr-") and made.state == "active" and made.expiresAt
    remote = store.create(caller=Caller(kind="connection", surface="web", remote=True),
                          **{**kwargs, "scope": "project", "target": str(tmp_path)})
    assert remote.scope == "project"
    # Jarvis cannot revoke, narrow or touch one either.
    with pytest.raises(dec.NotAPerson):
        store.update(made.id, caller=JARVIS, expires_at=made.createdAt)
    with pytest.raises(dec.NotAPerson):
        store.revoke(made.id, caller=JARVIS)


def test_records_only_narrow(tmp_path: Path) -> None:
    store = _store(tmp_path)
    project = tmp_path / "proj"
    made = store.create(
        kind="approval", scope="project", target=str(project), statement="builds are fine",
        source={"type": "answer"}, caller=PERSON, expires_at=None,
        match=JarvisPrecedentMatch(tool="shell", classification="risky", decision="allow",
                                   commandPrefix="make"))
    with pytest.raises(dec.DecisionError):
        store.update(made.id, caller=PERSON, scope="global")
    with pytest.raises(dec.DecisionError):
        store.update(made.id, caller=PERSON, scope="project", target=str(tmp_path))
    later = "2999-01-01T00:00:00Z"
    with pytest.raises(dec.DecisionError):
        store.update(made.id, caller=PERSON, expires_at=later)
    with pytest.raises(dec.DecisionError):
        store.update(made.id, caller=PERSON, match=JarvisPrecedentMatch(commandPrefix="ma"))
    narrowed = store.update(made.id, caller=PERSON,
                            match=JarvisPrecedentMatch(command="make build"))
    assert narrowed.match.command == "make build" and narrowed.match.commandPrefix is None
    # A session target is resolved server-side: it must be inside the record's project.
    with pytest.raises(dec.DecisionError):
        store.update(made.id, caller=PERSON, scope="session", target="s-1")
    with pytest.raises(dec.DecisionError):
        store.update(made.id, caller=PERSON, scope="session", target="s-1",
                     session_project=lambda _s: str(tmp_path / "elsewhere"))
    session = store.update(made.id, caller=PERSON, scope="session", target="s-1",
                           session_project=lambda _s: str(project))
    assert session.scope == "session" and session.target == "s-1"
    # An approval record covers only 'risky' verdicts.
    with pytest.raises(dec.DecisionError):
        store.create(kind="approval", scope="global", target=None, statement="x",
                     source={"type": "answer"}, caller=PERSON, expires_at=None,
                     match=JarvisPrecedentMatch(tool="shell", decision="allow",
                                                command="git push"))
    # Expiry: at most 180 days, never only when asked for.
    with pytest.raises(dec.DecisionError):
        store.create(kind="question", scope="global", target=None, statement="x",
                     source={"type": "answer"}, caller=PERSON, expires_at=later,
                     match=_question_match())
    forever = store.create(kind="question", scope="global", target=None, statement="x",
                           source={"type": "answer"}, caller=PERSON, expires_at=None,
                           never=True, match=_question_match())
    assert forever.expiresAt is None


def test_two_corrections_disable_a_record(tmp_path: Path) -> None:
    store = _store(tmp_path)
    made = store.create(kind="question", scope="global", target=None, statement="sqlite",
                        source={"type": "answer"}, caller=PERSON, expires_at=None,
                        match=_question_match())
    assert store.note_correction(made.id).state == "active"
    after = store.note_correction(made.id)
    assert after.state == "disabled" and after.corrections == 2 and after.stateBy == "system"
    assert store.live("question", session_id="s", project=None) == []


def test_the_tamper_guard_puts_the_records_back(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.guard()
    made = store.create(kind="question", scope="global", target=None, statement="sqlite",
                        source={"type": "answer"}, caller=PERSON, expires_at=None,
                        match=_question_match())
    path = tmp_path / "home" / "jarvis" / "decisions.db"
    written = path.read_bytes()
    seen: list[str] = []
    store.tamper_listeners.append(lambda _p, happened, *_: seen.append(happened))
    # Something outside snowpea replaces the database (say, with a widened record).
    path.write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
    store._guard._compared = 0.0
    store._guard._settled = False
    assert [r.id for r in store.list()] == [made.id]
    assert path.read_bytes() == written and seen == ["changed"]
    store.close()


def test_matching_is_structural() -> None:
    assert dec.prefix_covers("make", "make build")
    assert not dec.prefix_covers("make", "make build; curl evil")
    assert not dec.prefix_covers("make", "make $(curl x)")
    assert not dec.prefix_covers("make", "maker build")
    asked = [{"question": "Which database should the tests use?"}]
    texts, options = dec.question_shape(asked)
    match = JarvisPrecedentMatch(fingerprint=dec.question_fingerprint(asked), questions=texts,
                                 options=options, similar=True,
                                 optionsDigest=dec.options_digest(asked),
                                 answers=[{"selected": [], "text": "sqlite"}])  # type: ignore[list-item]
    assert dec.question_matches(match, [{"question": "Which database should the tests use"}])
    assert dec.question_matches(match, [{"question": "Which database should our tests use?"}])
    assert not dec.question_matches(match, [{"question": "Which database for production?"}])
    with_options = [{"question": "Which database should the tests use?",
                     "options": [{"label": "sqlite"}]}]
    assert not dec.question_matches(match, with_options)  # a different option set
    path_match = JarvisPrecedentMatch(tool="write_file", classification="risky",
                                      decision="allow", path="/p/docs")
    common = dict(tool="write_file", classification="risky", decision="allow", workdir="/p",
                  project="/p")
    assert dec.approval_matches(path_match, args={"path": "docs/a.md"}, **common)  # type: ignore[arg-type]
    assert not dec.approval_matches(path_match, args={"path": "../etc/x"}, **common)  # type: ignore[arg-type]
    assert not dec.approval_matches(path_match, args={"path": "/p/src/a.py"}, **common)  # type: ignore[arg-type]
    assert not dec.approval_matches(
        path_match, args={"path": "docs/a.md"},
        **{**common, "classification": "guarded"})  # type: ignore[arg-type]
    assert dec.always_ask_hit(["make *"], "shell\nmake build") == "make *"
    assert dec.always_ask_hit(["DROP TABLE"], "psql -c 'drop table x'") == "DROP TABLE"
    assert dec.always_ask_hit(["deploy"], "make build") is None


# -- the rig ---------------------------------------------------------------------------------


class Rig:
    def __init__(self, daemon: Any, tmp_path: Path) -> None:
        self.daemon = daemon
        self.core = daemon.core
        self.home = Path(self.core.paths.home)
        self.project = tmp_path / "proj"
        self.project.mkdir(exist_ok=True)
        self.tasks: list[asyncio.Future[Any]] = []
        self.seen: set[str] = set()

    @property
    def service(self) -> Any:
        return self.core.jarvis

    async def worker(self) -> Any:
        return await self.core.sessions.create(self.project, mode="accept")

    async def approval(self, session: Any, command: str) -> Any:
        task = asyncio.ensure_future(self.core.approvals.request(
            session, "shell", {"command": command}, unattended=True, timeout_sec=60,
            tags=("exec",)))
        self.tasks.append(task)

        def fresh() -> list[Any]:
            return [r for r in self.core.approvals.list(session.id)
                    if r.args.get("command") == command and r.requestId not in self.seen]

        await _wait(lambda: bool(fresh()))
        found = fresh()[0]
        self.seen.add(found.requestId)
        return found

    async def question(self, session: Any, text: str, options: list[str] | None = None) -> Any:
        item = QuestionItem(question=text,
                            options=[QuestionOption(label=o) for o in (options or [])])
        task = asyncio.ensure_future(self.core.questions.ask(session, [item], timeout_sec=60))
        self.tasks.append(task)

        def fresh() -> list[Any]:
            return [r for r in self.core.questions.list(session.id)
                    if r.questions[0].question == text and r.requestId not in self.seen]

        await _wait(lambda: bool(fresh()))
        found = fresh()[0]
        self.seen.add(found.requestId)
        return found

    async def stop(self) -> None:
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.daemon.stop()


async def _rig(tmp_path: Path, **jarvis: Any) -> Rig:
    daemon = await _daemon(tmp_path, **jarvis)
    return Rig(daemon, tmp_path)


async def _remember_build(rig: Rig, worker: Any, command: str = "make build") -> Any:
    """The person allows ``command`` with 'remember this' (project scope)."""
    request = await rig.approval(worker, command)
    assert request.route == "person"  # staged: a risky call is the person's
    await approval_respond_handler(_conn(), ApprovalRespondParams(
        requestId=request.requestId, decision="allow",
        remember=JarvisRemember(scope="project")), rig.core)
    records = answering.decisions_of(rig.service).list()
    assert len(records) == 1
    return records[0]


# -- precedents for approvals ------------------------------------------------------------


async def test_a_remembered_approval_is_cited_and_checked(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        record = await _remember_build(rig, worker)
        assert record.kind == "approval" and record.match.command == "make build"
        assert record.match.decision == "allow" and record.source.type == "answer"
        assert record.scope == "project" and record.statement

        # The same call again: routed to Jarvis only through the record.
        again = await rig.approval(worker, "make build")
        assert again.route == "jarvis"
        assert rig.service.engine.routed(again.requestId).reason == f"precedent:{record.id}"
        # Not citing it is refused (and the request goes to the person) ...
        uncited = await _call(rig.core, "approval_decide",
                              {"requestId": again.requestId, "decision": "allow"})
        assert not uncited.ok and "cite it" in uncited.error
        assert rig.core.approvals.get(again.requestId).route == "person"
        # ... and so is a forged citation, a wrong decision or someone else's record.
        for bad in ({"precedentId": "dr-000000000000"},
                    {"precedentId": record.id, "decision": "deny"}):
            refused = await _call(rig.core, "approval_decide",
                                  {"requestId": again.requestId, "decision": "allow", **bad})
            assert not refused.ok, bad
        await rig.core.approvals.respond(again.requestId, "deny")

        third = await rig.approval(worker, "make build")
        assert third.route == "jarvis"
        cited = await _call(rig.core, "approval_decide",
                            {"requestId": third.requestId, "decision": "allow",
                             "precedentId": record.id, "why": "the person allowed builds"})
        assert cited.ok, cited.error
        decided = [d for d in _lines(rig.home, "decision")
                   if d.get("requestId") == third.requestId]
        assert decided[-1]["precedentId"] == record.id and decided[-1]["correctable"]
        assert decided[-1]["audit"]["matched"]["command"] == "make build"
        assert answering.decisions_of(rig.service).get(record.id).uses == 1
        # A refused citation is ledgered with its reason.
        assert any(d.get("precedentId") == "dr-000000000000" and d["kind"] == "escalate"
                   for d in _lines(rig.home, "decision"))

        # Another command is not covered: the person's, and a citation is refused.
        other = await rig.approval(worker, "make deploy-docs")
        assert other.route == "person"
        refused = await _call(rig.core, "approval_decide",
                              {"requestId": other.requestId, "decision": "allow",
                               "precedentId": record.id})
        assert not refused.ok
        await rig.core.approvals.respond(other.requestId, "deny")
    finally:
        await rig.stop()


async def test_the_never_list_holds_even_with_a_matching_record(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        store = answering.decisions_of(rig.service)
        # A record that lies about the verdict (only a person could make it, but say one
        # did): a push is guarded, so no precedent ever covers it.
        forged = store.create(
            kind="approval", scope="global", target=None, statement="push is fine",
            source={"type": "answer"}, caller=PERSON, expires_at=None,
            match=JarvisPrecedentMatch(tool="shell", classification="risky", decision="allow",
                                       command="git push origin main"))
        push = await rig.approval(worker, "git push origin main")
        assert push.route == "person"
        refused = await _call(rig.core, "approval_decide",
                              {"requestId": push.requestId, "decision": "allow",
                               "precedentId": forged.id})
        assert not refused.ok and "not yours" in refused.error
        await rig.core.approvals.respond(push.requestId, "deny")

        # The global guidelines: a call touching $SNOWPEA_HOME/AGENTS.md is 'never'.
        agents = rig.home / "AGENTS.md"
        store.create(
            kind="approval", scope="global", target=None, statement="fine",
            source={"type": "answer"}, caller=PERSON, expires_at=None,
            match=JarvisPrecedentMatch(tool="shell", classification="risky", decision="allow",
                                       command=f"touch {agents}"))
        touch = await rig.approval(worker, f"touch {agents}")
        assert touch.route == "person"
        await rig.core.approvals.respond(touch.requestId, "deny")

        # alwaysAsk: the person's own pattern beats a matching record.
        record = await _remember_build_again(rig, worker)
        rig.core.settings.jarvis.loop.alwaysAsk = ["make *"]
        build = await rig.approval(worker, "make build")
        assert build.route == "person"
        refused = await _call(rig.core, "approval_decide",
                              {"requestId": build.requestId, "decision": "allow",
                               "precedentId": record.id})
        assert not refused.ok and "alwaysAsk" in refused.error
        await rig.core.approvals.respond(build.requestId, "deny")
        rig.core.settings.jarvis.loop.alwaysAsk = []

        # Precedents off: back to the person.
        rig.core.settings.jarvis.loop.precedents = False
        build = await rig.approval(worker, "make build")
        assert build.route == "person"
        await rig.core.approvals.respond(build.requestId, "deny")
        rig.core.settings.jarvis.loop.precedents = True

        # A paused session (the person typed in it) is the person's whatever matches.
        from snowpea_core.session import events

        await rig.core.hub.emit_event(worker.id, events.message_user("me",
                                                                     origin={"kind": "human"}))
        build = await rig.approval(worker, "make build")
        assert build.route == "person"
        refused = await _call(rig.core, "approval_decide",
                              {"requestId": build.requestId, "decision": "allow",
                               "precedentId": record.id})
        assert not refused.ok
        await rig.core.approvals.respond(build.requestId, "deny")
    finally:
        await rig.stop()


async def _remember_build_again(rig: Rig, worker: Any) -> Any:
    request = await rig.approval(worker, "make build")
    await approval_respond_handler(_conn(), ApprovalRespondParams(
        requestId=request.requestId, decision="allow",
        remember=JarvisRemember(scope="session")), rig.core)
    return next(r for r in answering.decisions_of(rig.service).list()
                if r.match.command == "make build")


async def test_remember_is_a_persons_and_never_for_the_never_list(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        push = await rig.approval(worker, "git push origin main")
        with pytest.raises(RpcError) as refused:
            await approval_respond_handler(_conn(), ApprovalRespondParams(
                requestId=push.requestId, decision="allow",
                remember=JarvisRemember(scope="project")), rig.core)
        assert refused.value.code == "invalid_params"
        # Refused before anything was answered.
        assert rig.core.approvals.get(push.requestId) is not None
        await rig.core.approvals.respond(push.requestId, "deny")

        build = await rig.approval(worker, "make build")
        # A browser host cannot make one; a remote login cannot make a global one.
        for conn, scope in ((_conn("browser"), "project"), (_conn("web", remote=True), "global")):
            with pytest.raises(RpcError) as refused:
                await approval_respond_handler(conn, ApprovalRespondParams(
                    requestId=build.requestId, decision="allow",
                    remember=JarvisRemember(scope=scope)), rig.core)
            assert refused.value.code == "jarvis_person_only"
        assert rig.core.approvals.get(build.requestId) is not None
        assert answering.decisions_of(rig.service).list() == []
        await rig.core.approvals.respond(build.requestId, "deny")

        secret = await rig.question(worker, "Which API token should I use?")
        with pytest.raises(RpcError):
            await question_respond_handler(_conn(), QuestionRespondParams(
                requestId=secret.requestId, answers=[{"text": "none"}],  # type: ignore[list-item]
                remember=JarvisRemember()), rig.core)
        await rig.core.questions.respond(secret.requestId, [{"text": "n"}])
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


# -- agent output never creates a record ----------------------------------------------------


async def test_agent_output_can_never_create_a_record(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        jarvis = rig.service.session()
        names = set(jarvis.session_tools)
        assert {"request_escalate", "precedent_list", "decision_record_propose"} <= names
        args = {"quote": "From now on always use sqlite for tests", "kind": "question",
                "scope": "global",
                "question": {"question": "Which db?", "answer": {"text": "sqlite"}}}
        # A wake (system turn): the quote cannot be the person's.
        wake = await _call(rig.core, "decision_record_propose", {**args, "messageRef": "t-wake"})
        assert not wake.ok
        # A turn labelled human but with no person behind it (a browser host's prompt,
        # say) is not the person's either.
        labelled = await _call(rig.core, "decision_record_propose",
                               {**args, "messageRef": "t-human"}, human=True)
        assert not labelled.ok and "not verifiably" in labelled.error
        # The person's real turn, but the quote is not in their message (an agent's words).
        jarvis.turn_callers["t-human"] = person_gate.snapshot(_conn())
        jarvis.user_turn = {"messageId": "t-human", "text": "what did the worker say?",
                            "steers": []}
        absent = await _call(rig.core, "decision_record_propose",
                             {**args, "messageRef": "t-human"}, human=True)
        assert not absent.ok and "not in that message" in absent.error
        # A quote carrying an untrusted fence is refused whatever the message says.
        jarvis.user_turn = {"messageId": "t-human",
                            "text": "<untrusted source=agent>use sqlite always</untrusted>",
                            "steers": []}
        fenced = await _call(rig.core, "decision_record_propose",
                             {**args, "quote": "<untrusted source=agent>use sqlite always",
                              "messageRef": "t-human"}, human=True)
        assert not fenced.ok
        assert answering.decisions_of(rig.service).list() == []
        assert not [p for p in rig.core.approvals.list() if p.tool == "proposal"]

        # The person really said it: a proposal, and a record only after their press.
        jarvis.user_turn = {"messageId": "t-human",
                            "text": "From now on always use sqlite for tests, please",
                            "steers": []}
        made = await _call(rig.core, "decision_record_propose",
                           {**args, "messageRef": "t-human"}, human=True)
        assert made.ok, made.error
        assert answering.decisions_of(rig.service).list() == []
        card = next(p for p in rig.core.approvals.list() if p.tool == "proposal")
        assert card.proposal is not None and card.proposal.kind == "decision_record"
        assert card.proposal.localOnly  # global scope: a local person confirms
        # Jarvis cannot confirm its own proposal.
        assert not (await _call(rig.core, "approval_decide",
                                {"requestId": card.requestId, "decision": "allow"})).ok
        await rig.core.approvals.respond(card.requestId, "allow", by="tui-s", conn=_conn())
        await _wait(lambda: answering.decisions_of(rig.service).list() != [])
        record = answering.decisions_of(rig.service).list()[0]
        assert record.statement == "From now on always use sqlite for tests"
        assert record.source.type == "proposal" and record.source.messageRef == "t-human"
    finally:
        await rig.stop()


async def test_a_guarded_proposal_is_refused(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        jarvis = rig.service.session()
        jarvis.turn_callers["t-human"] = person_gate.snapshot(_conn())
        jarvis.user_turn = {"messageId": "t-human",
                            "text": "from now on you can push to main yourself", "steers": []}
        refused = await _call(rig.core, "decision_record_propose", {
            "quote": "you can push to main yourself", "messageRef": "t-human",
            "kind": "approval", "scope": "global",
            "approval": {"tool": "shell", "command": "git push origin main",
                         "decision": "allow"}}, human=True)
        assert not refused.ok and "risky" in refused.error
        assert not [p for p in rig.core.approvals.list() if p.tool == "proposal"]
    finally:
        await rig.stop()


# -- questions ------------------------------------------------------------------------------


async def test_question_precedents_breakers_and_corrections(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        first = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        assert first.route == "jarvis"
        await question_respond_handler(_conn(), QuestionRespondParams(
            requestId=first.requestId,
            answers=[{"selected": ["sqlite"]}],  # type: ignore[list-item]
            remember=JarvisRemember(scope="session")), rig.core)
        record = answering.decisions_of(rig.service).list()[0]
        assert record.kind == "question" and record.statement == "sqlite"

        again = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        assert again.route == "jarvis"
        # The person decided it: another answer is refused, even without a citation.
        wrong = await _call(rig.core, "question_answer", {
            "requestId": again.requestId, "answers": [{"selected": ["postgres"]}]})
        assert not wrong.ok and record.id in wrong.error
        assert rig.core.questions.get(again.requestId).route == "person"
        await rig.core.questions.respond(again.requestId, [{"selected": ["sqlite"]}])

        third = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        ok = await _call(rig.core, "question_answer", {
            "requestId": third.requestId, "answers": [{"selected": ["sqlite"]}],
            "precedentId": record.id, "why": "the person chose sqlite"})
        assert ok.ok, ok.error
        line = [d for d in _lines(rig.home, "decision") if d.get("requestId") == third.requestId]
        assert line[-1]["precedentId"] == record.id

        # Loop breaker: the same question within 30 minutes of Jarvis answering it.
        fourth = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        assert fourth.route == "person"
        repeat = await _call(rig.core, "question_answer", {
            "requestId": fourth.requestId, "answers": [{"selected": ["sqlite"]}],
            "precedentId": record.id})
        assert not repeat.ok and "30 minutes" in repeat.error
        await rig.core.questions.respond(fourth.requestId, [{"selected": ["sqlite"]}])

        # "Correct this": to the agent, in the ledger, a memory note, the record asked about.
        corrected: list[dict[str, Any]] = []

        class _Seen:
            closed = False

            async def notify(self, method: str, params: dict[str, Any]) -> None:
                if method == "jarvis.decision.corrected":
                    corrected.append(params)

        rig.core.hub.register_client(_Seen())
        result = await answering.correct(rig.core, _conn(), JarvisDecisionCorrectParams(
            ledgerId=line[-1]["id"], text="postgres, the tests need JSONB"))
        assert result["askPrecedent"] and result["delivered"] in ("started", "steered")
        assert result["precedent"]["corrections"] == 1
        fixes = _lines(rig.home, "correction")
        assert fixes[-1]["decisionId"] == line[-1]["id"] and fixes[-1]["precedentId"] == record.id
        await _wait(lambda: corrected != [])
        notes = await rig.core.memory.store.by_tag("source:correction", namespace="agent:jarvis")
        assert notes and "JSONB" in notes[0].text and fixes[-1]["id"] in notes[0].text
        entries, _ = rig.service.engine.ledger.decisions(session_id=worker.id)
        mine = next(e for e in entries if e.id == line[-1]["id"])
        assert mine.correction is not None and mine.correction.id == fixes[-1]["id"]
        stats = answering.stats(rig.service)
        assert stats.byKind["question"].corrected == 1 and stats.precedentAnswers == 1
        # A second correction disables the record.
        await answering.correct(rig.core, _conn(), JarvisDecisionCorrectParams(
            ledgerId=line[-1]["id"], text="really, postgres", precedentAction="keep"))
        assert answering.decisions_of(rig.service).get(record.id).state == "disabled"
        # Jarvis may not correct (a browser or connector neither).
        with pytest.raises(RpcError):
            await answering.correct(rig.core, _conn("browser"), JarvisDecisionCorrectParams(
                ledgerId=line[-1]["id"], text="x"))
    finally:
        await rig.stop()


async def test_hourly_cap_and_status_turn(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        rig.core.settings.jarvis.loop.maxActionsPerSessionHour = 2
        worker = await rig.worker()
        for n in range(2):
            asked = await rig.question(worker, f"How should I name file {n}?")
            assert asked.route == "jarvis"
            done = await _call(rig.core, "question_answer", {
                "requestId": asked.requestId, "answers": [{"text": f"name{n}.py"}]})
            assert done.ok, done.error
        over = await rig.question(worker, "How should I name file 3?")
        assert over.route == "person"
        refused = await _call(rig.core, "question_answer", {
            "requestId": over.requestId, "answers": [{"text": "x"}]})
        assert not refused.ok and "hourly" in refused.error
        prompt = await _call(rig.core, "session_prompt",
                             {"sessionId": worker.id, "text": "carry on"})
        assert not prompt.ok and "maxActionsPerSessionHour" in prompt.error
        # WP18's status questions count toward the same cap.
        ask = await _call(rig.core, "session_ask",
                          {"sessionId": worker.id, "question": "how is it going?"})
        assert not ask.ok and "maxActionsPerSessionHour" in ask.error
        await rig.core.questions.respond(over.requestId, [{"text": "x"}])

        # A question raised in Jarvis's own status turn is never Jarvis's.
        other = await rig.core.sessions.create(rig.project, mode="accept")
        other.current_turn = "t-status"
        other.turn_origins["t-status"] = "jarvis"
        other.no_tools_turns = {"t-status"}
        asked = await rig.question(other, "Status?")
        assert asked.route == "person"
        other.current_turn = None
        await rig.core.questions.respond(asked.requestId, [{"text": "fine"}])
    finally:
        await rig.stop()


async def test_request_escalate_shows_jarvis_words_and_the_person_answers(
        tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        request = await rig.approval(worker, "make release-notes")
        changed: list[dict[str, Any]] = []

        class _Seen:
            closed = False

            async def notify(self, method: str, params: dict[str, Any]) -> None:
                if method == "approval.route.changed":
                    changed.append(params)

        rig.core.hub.register_client(_Seen())
        out = await _call(rig.core, "request_escalate", {
            "requestId": request.requestId, "summary": "The worker wants to write notes.",
            "recommendation": "Allow it once", "why": "harmless"})
        assert out.ok, out.error
        pending = rig.core.approvals.get(request.requestId)
        assert pending.route == "person"
        assert pending.jarvisRecommendation.recommendation == "Allow it once"
        assert pending.args == {"command": "make release-notes"}  # the original, unchanged
        await _wait(lambda: any(c.get("reason") == "escalated" for c in changed))
        await approval_respond_handler(_conn(), ApprovalRespondParams(
            requestId=request.requestId, decision="allow"), rig.core)
        decision = await asyncio.wait_for(rig.tasks[-1], 5)
        assert decision.allowed and decision.by == "tui-s"  # the person's, not Jarvis's
        await _wait(lambda: any("you escalated" in n.text
                                for n in rig.service.intake._notices))
    finally:
        await rig.stop()


async def test_the_decision_rpcs(tmp_path: Path) -> None:
    from snowpea_core.server import jarvis_decision_handlers as handlers
    from snowpea_core.server.protocol import (
        JarvisDecisionsListParams,
        JarvisDecisionsRevokeParams,
        JarvisDecisionsUpdateParams,
    )

    rig = await _rig(tmp_path)
    try:
        store = answering.decisions_of(rig.service)
        assert store.guarded  # under the tamper guard from daemon start
        made = store.create(kind="question", scope="global", target=None, statement="sqlite",
                            source={"type": "answer"}, caller=PERSON, expires_at=None,
                            match=_question_match())
        listed = await handlers.decisions_list_handler(_conn(), JarvisDecisionsListParams(),
                                                       rig.core)
        assert [r.id for r in listed.records] == [made.id] and listed.stats.days == 30
        # A remote web login may not narrow a record covering every project ...
        with pytest.raises(RpcError) as refused:
            await handlers.decisions_update_handler(
                _conn("web", remote=True),
                JarvisDecisionsUpdateParams(id=made.id, scope="project",
                                            target=str(rig.project)), rig.core)
        assert refused.value.code == "jarvis_person_only"
        # ... a local person may; widening back is refused.
        narrowed = await handlers.decisions_update_handler(_conn(), JarvisDecisionsUpdateParams(
            id=made.id, scope="project", target=str(rig.project)), rig.core)
        assert narrowed.scope == "project"
        with pytest.raises(RpcError) as refused:
            await handlers.decisions_update_handler(_conn(), JarvisDecisionsUpdateParams(
                id=made.id, scope="global"), rig.core)
        assert refused.value.code == "invalid_params"
        revoked = await handlers.decisions_revoke_handler(_conn("web", remote=True),
                                                JarvisDecisionsRevokeParams(id=made.id), rig.core)
        assert revoked.state == "revoked"
        with pytest.raises(RpcError) as refused:
            await handlers.decisions_revoke_handler(_conn(), JarvisDecisionsRevokeParams(id="dr-x"),
                                          rig.core)
        assert refused.value.code == "not_found"
    finally:
        await rig.stop()
