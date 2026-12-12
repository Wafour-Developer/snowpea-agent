"""Hotfix 0.2.113: a "remember" the daemon may not keep never stops the person's answer.

The owner answered an ordinary multiple-choice question in the TUI ("which tag?",
options naming the latest stable tag and a release) and chose "Remember". Core
refused the whole question.respond ("a secret or guarded question is always the
person's to answer") because the question mentions a release, so the answer never
reached the agent. Now the answer is applied, only the record is skipped and the
result's ``rememberRefused`` says why; every request says up front whether it is
``rememberable``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from test_m90_answering import _conn, _rig

from snowpea_core.jarvis import answering
from snowpea_core.server.protocol import (
    ApprovalRespondParams,
    JarvisRemember,
    OptionalSessionParams,
    QuestionItem,
    QuestionOption,
    QuestionRespondParams,
)
from snowpea_core.server.session_handlers import (
    approval_list_handler,
    approval_respond_handler,
    question_list_handler,
    question_respond_handler,
)

TAG_QUESTION = "어느 태그로 진행할까요?"
TAG_OPTIONS = ["v0.2.112 (최신 안정 태그, 릴리스 12-08)", "main 최신 커밋"]


async def test_a_guarded_question_answered_with_remember_still_answers(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        tag = await rig.question(worker, TAG_QUESTION, TAG_OPTIONS)
        asked = rig.tasks[-1]
        result = await question_respond_handler(_conn(), QuestionRespondParams(
            requestId=tag.requestId,
            answers=[{"selected": [TAG_OPTIONS[0]]}],  # type: ignore[list-item]
            remember=JarvisRemember(scope="project")), rig.core)
        assert result.ok is True
        assert result.rememberRefused is not None
        assert result.rememberRefused.code == "invalid_params"
        assert "guarded" in result.rememberRefused.reason
        # The answer reached the agent; nothing was remembered.
        answers = await asyncio.wait_for(asked, 5)
        assert answers[0].selected == [TAG_OPTIONS[0]]
        assert rig.core.questions.get(tag.requestId) is None
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


async def test_a_secret_question_answered_with_remember_still_answers(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        secret = await rig.question(worker, "Which API token should I use?")
        asked = rig.tasks[-1]
        result = await question_respond_handler(_conn(), QuestionRespondParams(
            requestId=secret.requestId, answers=[{"text": "the staging one"}],  # type: ignore[list-item]
            remember=JarvisRemember()), rig.core)
        assert result.rememberRefused is not None
        answers = await asyncio.wait_for(asked, 5)
        assert answers[0].text == "the staging one"
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


async def test_an_ordinary_question_is_still_remembered(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        db = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        result = await question_respond_handler(_conn(), QuestionRespondParams(
            requestId=db.requestId, answers=[{"selected": ["sqlite"]}],  # type: ignore[list-item]
            remember=JarvisRemember(scope="session")), rig.core)
        assert result.rememberRefused is None
        assert [r.statement for r in answering.decisions_of(rig.service).list()] == ["sqlite"]
    finally:
        await rig.stop()


async def test_questions_say_whether_they_are_rememberable(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        db = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        tag = await rig.question(worker, TAG_QUESTION, TAG_OPTIONS)
        secret = await rig.question(worker, "Which API token should I use?")
        assert db.rememberable is True
        assert tag.rememberable is False
        assert secret.rememberable is False
        # A person-only question (a mode picker) never is either.
        picker = asyncio.ensure_future(rig.core.questions.ask(
            worker, [QuestionItem(question="Switch to auto?",
                                  options=[QuestionOption(label="yes")])],
            timeout_sec=60, person_only=True, kind="mode"))
        rig.tasks.append(picker)
        await asyncio.sleep(0.05)
        mode = next(r for r in rig.core.questions.list(worker.id) if r.personOnly)
        assert mode.rememberable is False
        # The wire carries it.
        assert tag.model_dump(mode="json")["rememberable"] is False
    finally:
        await rig.stop()


async def test_a_guarded_approval_answered_with_remember_still_answers(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        push = await rig.approval(worker, "git push origin main")
        assert push.rememberable is False
        asked = rig.tasks[-1]
        result = await approval_respond_handler(_conn(), ApprovalRespondParams(
            requestId=push.requestId, decision="deny",
            remember=JarvisRemember(scope="project")), rig.core)
        assert result.ok is True
        assert result.rememberRefused is not None
        assert result.rememberRefused.code == "invalid_params"
        decision = await asyncio.wait_for(asked, 5)
        assert decision.decision == "deny"
        assert rig.core.approvals.get(push.requestId) is None
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


async def test_approvals_say_whether_they_are_rememberable(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        build = await rig.approval(worker, "make build")
        assert build.rememberable is True
        rig.core.settings.jarvis.loop.alwaysAsk = ["make *"]
        again = await rig.approval(worker, "make test")
        assert again.rememberable is False
    finally:
        await rig.stop()


async def test_a_remote_global_remember_is_skipped_not_the_answer(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        build = await rig.approval(worker, "make build")
        asked = rig.tasks[-1]
        result = await approval_respond_handler(_conn("web", remote=True), ApprovalRespondParams(
            requestId=build.requestId, decision="deny",
            remember=JarvisRemember(scope="global")), rig.core)
        assert result.rememberRefused is not None
        assert result.rememberRefused.code == "jarvis_person_only"
        assert (await asyncio.wait_for(asked, 5)).decision == "deny"
        assert rig.core.approvals.get(build.requestId) is None
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


# -- owner rule: nothing is remembered that Jarvis could not use -------------------------


async def test_jarvis_off_nothing_is_rememberable(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        await rig.service.disable()
        assert rig.service.running is False
        worker = await rig.worker()
        db = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        build = await rig.approval(worker, "make build")
        assert db.rememberable is False
        assert build.rememberable is False
        asked = rig.tasks[-2]
        result = await question_respond_handler(_conn(), QuestionRespondParams(
            requestId=db.requestId, answers=[{"selected": ["sqlite"]}],  # type: ignore[list-item]
            remember=JarvisRemember(scope="session")), rig.core)
        assert result.rememberRefused is not None
        assert result.rememberRefused.code == "jarvis_off"
        answers = await asyncio.wait_for(asked, 5)
        assert answers[0].selected == ["sqlite"]
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


async def test_a_session_not_shared_with_jarvis_is_not_rememberable(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        rig.service.engine.set_switch(worker.id, False, by="person")
        assert not rig.service.sees(worker)
        db = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        assert db.rememberable is False
        asked = rig.tasks[-1]
        result = await question_respond_handler(_conn(), QuestionRespondParams(
            requestId=db.requestId, answers=[{"selected": ["postgres"]}],  # type: ignore[list-item]
            remember=JarvisRemember(scope="session")), rig.core)
        assert result.rememberRefused is not None
        assert result.rememberRefused.code == "not_shared"
        assert (await asyncio.wait_for(asked, 5))[0].selected == ["postgres"]
        assert answering.decisions_of(rig.service).list() == []
    finally:
        await rig.stop()


async def test_shared_and_eligible_is_rememberable_and_kept_current(tmp_path: Path) -> None:
    rig = await _rig(tmp_path)
    try:
        worker = await rig.worker()
        assert rig.service.running and rig.service.sees(worker)
        db = await rig.question(worker, "Which db for tests?", ["sqlite", "postgres"])
        build = await rig.approval(worker, "make build")
        assert db.rememberable is True and build.rememberable is True
        # The session's switch goes off while both wait: the flags follow, and the
        # listings say so too, so no surface offers a step Jarvis could not use.
        rig.service.engine.set_switch(worker.id, False, by="person")
        await asyncio.sleep(0.1)
        assert rig.core.questions.get(db.requestId).rememberable is False
        assert rig.core.approvals.get(build.requestId).rememberable is False
        listed_q = await question_list_handler(_conn(), OptionalSessionParams(), rig.core)
        listed_a = await approval_list_handler(_conn(), OptionalSessionParams(), rig.core)
        assert [r.rememberable for r in listed_q.requests if r.requestId == db.requestId] == [False]
        assert [r.rememberable for r in listed_a.requests
                if r.requestId == build.requestId] == [False]
        # ... and back on.
        rig.service.engine.set_switch(worker.id, True, by="person")
        await asyncio.sleep(0.1)
        assert rig.core.questions.get(db.requestId).rememberable is True
    finally:
        await rig.stop()
