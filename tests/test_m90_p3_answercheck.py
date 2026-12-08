"""M90 P3 (browser team's window, B9): a host.loginWall.check follows every
host.human.answer, on success and on every failure path; ``submitted: false``
is ``submit_failed``.  Codes are Python literals here.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import test_m90_browser_login as bl
from test_m90_browser_login import ORIGIN, SENTINEL, TIMEOUT, USER, _ctx, _StepHost, _worker
from test_m90_p3sec_vault import _forget_attempts, _ScriptedHost

from snowpea_core.jarvis import login_handoff, vault, vault_login

daemon = bl.daemon
steps = bl.steps


class _AnswerHost(_StepHost):
    """Answers host.human.answer as scripted; records every call in order."""

    def __init__(self, behaviour: Any, check: Any = None) -> None:
        super().__init__()
        self.surface_id = "s-answercheck-host"
        self.behaviour = behaviour
        self.check = check
        self.gate = asyncio.Event()
        self.order: list[str] = []

    async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                   ) -> dict[str, Any]:
        self.order.append(method)
        if method == "host.loginWall.check":
            if self.check == "hang":
                await self.gate.wait()
            return self.check if isinstance(self.check, dict) else {"wall": False}
        if self.behaviour == "hang":
            await self.gate.wait()
        if isinstance(self.behaviour, BaseException):
            raise self.behaviour
        return {"state": "resolved", "wall": {"present": False}}

    def checked_after_each_answer(self) -> bool:
        for index, method in enumerate(self.order):
            if method == "host.human.answer" and "host.loginWall.check" not in self.order[
                    index + 1:index + 2]:
                return False
        return "host.human.answer" in self.order


async def _otp_step(steps: Any, host: Any, step_id: str) -> Any:
    return await steps.store.needed(host, {
        "stepId": step_id, "sessionId": "sess-1", "targetId": "t", "origin": ORIGIN,
        "need": {"kind": "otp"}, "canView": False})


async def test_a_login_wall_check_follows_every_step_answer(
        steps: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    monkeypatch.setattr(login_handoff, "ANSWER_CHECK_TIMEOUT", 0.3, raising=False)
    paths = {
        "success": (None, None),
        "refused": (RuntimeError("OriginMismatch: not the step's page"), "OriginMismatch"),
        "field not found": (RuntimeError("FieldNotFound: the page changed"), "FieldNotFound"),
        "timeout": (TimeoutError(), "host_timeout"),
        "check hangs": (None, None),
    }
    for index, (name, (behaviour, reason)) in enumerate(paths.items()):
        host = _AnswerHost(behaviour, check="hang" if name == "check hangs" else None)
        HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
        try:
            step = await _otp_step(steps, host, f"a{index}")
            if reason is None:
                out = await asyncio.wait_for(steps.store.answer_code(step.id, "123456"),
                                             TIMEOUT)
                assert out["id"] == step.id
            else:
                with pytest.raises(login_handoff.StepError) as info:
                    await asyncio.wait_for(steps.store.answer_code(step.id, "123456"),
                                           TIMEOUT)
                assert info.value.reason == reason, name
            assert host.checked_after_each_answer(), (name, host.order)
        finally:
            HOST_TOOLS._hosts.pop(host.surface_id, None)

    # Cancelled while the browser holds the answer: the check still goes out.
    host = _AnswerHost("hang")
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    try:
        step = await _otp_step(steps, host, "ac")
        task = asyncio.ensure_future(steps.store.answer_code(step.id, "123456"))
        for _ in range(200):
            if "host.human.answer" in host.order:
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert host.checked_after_each_answer(), host.order
        # A step the store ends itself (expiry, session end) tells the browser
        # with a cancel answer: that one is followed by a check too.
        step = await _otp_step(steps, host, "ad")
        host.behaviour = None
        host.order.clear()
        await steps.store.finish(step, "expired", tell_host=True)
        assert host.checked_after_each_answer(), host.order
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)


async def test_the_check_s_outcome_fills_in_the_step_s_wall(steps: Any) -> None:
    from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

    class NoWall(_AnswerHost):
        async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                       ) -> dict[str, Any]:
            self.order.append(method)
            if method == "host.loginWall.check":
                return {"wall": True, "kind": "captcha"}
            return {"state": "verifying"}

    host = NoWall(None)
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    try:
        step = await _otp_step(steps, host, "w1")
        out = await steps.store.answer_code(step.id, "123456")
        assert out.get("wall") is True
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)


async def test_submitted_false_is_submit_failed(daemon: Any, tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    v = vault.vault_of(daemon.core)
    v.add(origins=[ORIGIN], username=USER, password=SENTINEL, handle="example")
    host = _ScriptedHost(**{"host.credential.submit": {"submitted": False}})

    async def driver(_ctx: Any) -> Any:
        return vault_login.HostDriver(host, "sess")

    monkeypatch.setattr(vault_login, "driver_for", driver)
    _forget_attempts(v)
    worker = await _worker(daemon, tmp_path, "example")
    result = await vault_login.browser_login(_ctx(daemon, worker), {"credential": "example"})
    assert not result.ok and result.meta["code"] == "submit_failed"
    assert host.calls.count("host.credential.submit") == 1
    assert host.checks_after_last_write()
