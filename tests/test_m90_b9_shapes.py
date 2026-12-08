"""M90 P3: core on the browser team's final B9 / human-step / view shapes.

- ``host.credential.fill`` / ``.submit`` refusal codes (a known set; anything
  else is ``fill_failed``), one re-read of the page after stale refs or an
  ``agent_scripted`` touch, then the hand-off; answers marked ``sensitive``;
- ``host.loginWall.check`` without ``outcome`` (``wall`` / ``kind`` decide);
- ``host.site.forget {origins: 1-20}`` (one bad origin refuses the call);
- ``host.view.start`` settled values, ``host.view.ended`` reasons, input the
  host drops, an answer that ends the open view, a cancel during an answer,
  and "unknown method" as unsupported.

The module browser is the fake of ``test_m90_agent_browser`` (a Python literal,
launched and stopped by core); the step store runs with in-process fakes.
Test values are Python literals.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_m90_browser_login as bl
from test_m90_browser_login import (
    ORIGIN,
    SENTINEL,
    _ctx,
    _host_calls,
    _ledger,
    _login_mode,
    _sentinel_files,
    _setup,
    _worker,
)
from test_m90_login_handoff import FakeHost, Hub, Viewer

from snowpea_core import browser_agents
from snowpea_core.config.settings import Settings
from snowpea_core.jarvis.login_handoff import HandoffStore, StepError
from snowpea_core.tools.host_tools import HOST_TOOLS, _Host

daemon = bl.daemon
records = bl.records


async def _login(daemon: Any, worker: Any, call: str = "c1", **args: Any) -> Any:
    return await worker.session_tools["browser_login"].run(
        _ctx(daemon, worker, call), {"credential": "example", **args})


def _methods(daemon: Any) -> list[str]:
    return [c["method"] for c in _host_calls(daemon)]


# -- fills ------------------------------------------------------------------------------------


async def test_agent_scripted_reads_the_page_again_once(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, fills={"password": [
        {"filled": False, "refused": "agent_scripted"}, {"filled": True}]})
    worker = await _worker(daemon, tmp_path, "example")
    result = await _login(daemon, worker)
    assert result.ok, result.error
    assert _methods(daemon).count("host.loginForm.inspect") == 2
    pw = [c for c in _host_calls(daemon) if c["method"] == "host.credential.fill"
          and c["params"]["kind"] == "password"]
    assert len(pw) == 2 and all(c["params"]["valueSha"] == bl.sha(SENTINEL) for c in pw)


async def test_agent_scripted_twice_hands_the_login_over(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, fills={"password": {"filled": False, "refused": "agent_scripted"}})
    worker = await _worker(daemon, tmp_path, "example")
    result = await _login(daemon, worker)
    assert not result.ok and result.meta["code"] == "agent_scripted"
    assert "hand the login to the person" in (result.error or "")
    assert _methods(daemon).count("host.credential.submit") == 0


async def test_an_unknown_refusal_is_fill_failed_and_never_echoed(
        daemon: Any, tmp_path: Path, records: Any) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    odd = "weird " + SENTINEL
    _login_mode(bin_dir, fills={"username": {"filled": False, "refused": odd,
                                             "detail": SENTINEL}})
    worker = await _worker(daemon, tmp_path, "example")
    result = await _login(daemon, worker)
    assert not result.ok and result.meta["code"] == "fill_failed"
    assert SENTINEL not in json.dumps([result.error, result.output, result.meta])
    assert [e["result"] for e in _ledger(daemon)] == ["fill_failed"]
    assert not [line for line in records.lines if SENTINEL in line]
    assert _sentinel_files(daemon.core.paths.home) == []


def test_refusal_codes_and_wall_outcomes_unit() -> None:
    from snowpea_core.jarvis.vault_login import FILL_REFUSALS, refusal_code, wall_outcome

    assert FILL_REFUSALS >= {"insecure", "origin_changed", "cross_origin_frame", "field_gone",
                             "not_password_field", "not_username_field", "not_otp_field",
                             "taken_over", "pay_quiet", "busy", "fill_failed",
                             "not_agent_tab", "agent_scripted", "focus_moved"}
    assert refusal_code({"refused": "taken_over"}, FILL_REFUSALS) == "taken_over"
    assert refusal_code({"refused": "?"}, FILL_REFUSALS) == "fill_failed"
    assert refusal_code({}, FILL_REFUSALS) == "fill_failed"
    assert wall_outcome({"outcome": "wrong_password", "wall": True}) == "wrong_password"
    assert wall_outcome({"wall": False}) == "ok"
    assert wall_outcome({"wall": True, "kind": "captcha"}) == "captcha"
    assert wall_outcome({"wall": True, "kind": "otp"}) == "otp_required"
    assert wall_outcome({"wall": True, "kind": "password"}) == "unknown"
    assert wall_outcome({"targetId": "t"}) == "unknown"


# -- submit and the wall check ------------------------------------------------------------------


async def test_a_stale_submit_ref_reads_the_page_again_once(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, submit=[{"submitted": False, "refused": "not_submit_control"},
                                 {"submitted": True}])
    worker = await _worker(daemon, tmp_path, "example")
    result = await _login(daemon, worker)
    assert result.ok, result.error
    assert _methods(daemon).count("host.credential.submit") == 2
    assert _methods(daemon).count("host.loginForm.inspect") == 2


async def test_the_wall_check_without_outcome_uses_wall_and_kind(
        daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, check={"targetId": "t-1", "wall": True, "kind": "captcha",
                                "origin": ORIGIN})
    worker = await _worker(daemon, tmp_path, "example")
    result = await _login(daemon, worker)
    assert not result.ok and result.meta["code"] == "captcha"
    _login_mode(bin_dir, check={"targetId": "t-1", "wall": False})
    ok = await _login(daemon, worker, "c2")
    assert ok.ok and ok.meta["outcome"] == "ok"


async def test_an_unknown_method_is_unsupported(daemon: Any, tmp_path: Path) -> None:
    bin_dir, _row = _setup(daemon, tmp_path)
    _login_mode(bin_dir, unsupported=["host.loginForm.inspect"])
    worker = await _worker(daemon, tmp_path, "example")
    result = await _login(daemon, worker)
    assert not result.ok and result.meta["code"] == "unsupported"


# -- host.site.forget ----------------------------------------------------------------------------


async def test_site_forget_sends_valid_origins_in_chunks_of_twenty(
        daemon: Any, tmp_path: Path) -> None:
    from snowpea_core.server.jarvis_vault_handlers import _forget_sites

    _setup(daemon, tmp_path)
    await browser_agents.service_of(daemon.core).ensure("jarvis")
    origins = [f"https://s{i}.example.test" for i in range(25)] + ["http://plain.test", "x"]
    await _forget_sites(daemon.core, origins)
    forgets = [c["params"]["origins"] for c in _host_calls(daemon)
               if c["method"] == "host.site.forget"]
    assert [len(o) for o in forgets] == [20, 5]
    assert "http://plain.test" not in sum(forgets, [])


# -- the step store: view, answers, cancel ---------------------------------------------------------


class FinalHost(FakeHost):
    """A host answering with the final B6 shapes; ``hold`` keeps an answer pending."""

    def __init__(self) -> None:
        super().__init__("s-final-host")
        self.hold: asyncio.Event | None = None
        self.answer_error: Exception | None = None
        #: Frames read before the view.start answer (a host sends right after it).
        self.early: list[dict[str, Any]] = []
        self.store: Any = None

    async def call(self, method: str, params: dict[str, Any], timeout: Any = None
                   ) -> dict[str, Any]:
        self.calls.append((method, params))
        if method == "host.view.start":
            for frame in self.early:
                await self.store.frame(self, {**frame, "viewId": params["viewId"]})
            return {"width": 640, "height": 480, "maxFps": 3, "quality": 50, "maxWidth": 800}
        if method == "host.human.answer":
            if self.answer_error is not None:
                raise self.answer_error
            if self.hold is not None and params["answer"].get("type") != "cancel":
                await self.hold.wait()
        return {"state": "verifying", "wall": False}


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[SimpleNamespace]:
    settings = Settings()
    sessions = SimpleNamespace(get=lambda sid: SimpleNamespace(id=sid), on_close=[])
    core = SimpleNamespace(settings=settings, hub=Hub(), sessions=sessions,
                           paths=SimpleNamespace(home=tmp_path))
    found = HandoffStore(core)
    core.login_handoffs = found
    host = FinalHost()
    host.store = found
    HOST_TOOLS._hosts[host.surface_id] = _Host(conn=host, tools={})
    found.check_host = lambda conn, session_id: "jarvis"  # type: ignore[method-assign]
    try:
        yield SimpleNamespace(core=core, store=found, host=host)
    finally:
        HOST_TOOLS._hosts.pop(host.surface_id, None)
        found.detach()


async def _step(fake: SimpleNamespace, kind: str = "otp") -> Any:
    return await fake.store.needed(fake.host, {
        "stepId": "h1", "sessionId": "sess-1", "targetId": "t", "origin": "https://a.test",
        "need": {"kind": kind}, "canView": True})


async def test_the_view_takes_the_hosts_settled_values(store: SimpleNamespace) -> None:
    step = await _step(store)
    view = await store.store.open_view(step, Viewer(), None)
    sent = [p for m, p in store.host.calls if m == "host.view.start"][0]
    assert sent["maxWidth"] == 1024 and sent["quality"] == 60
    assert (view.max_fps, view.quality, view.max_width) == (3, 50, 800)


async def test_an_answer_ends_the_open_view(store: SimpleNamespace) -> None:
    step = await _step(store)
    viewer = Viewer()
    view = await store.store.open_view(step, viewer, None)
    await store.store.answer_code(step.id, "123456")
    assert step.view is None and view.view_id not in store.store.views
    assert ("browser.view.ended", {"viewId": view.view_id, "reason": "answered"}) in viewer.got
    # The host ended it itself: core does not send host.view.stop for it.
    assert not [p for m, p in store.host.notes if m == "host.view.stop"]


async def test_view_ended_reasons_are_known_ones_and_the_step_stays(
        store: SimpleNamespace) -> None:
    step = await _step(store)
    viewer = Viewer()
    view = await store.store.open_view(step, viewer, None)
    await store.store.view_ended_by_host(store.host, view.view_id, "navigation_refused")
    assert viewer.got[-1] == ("browser.view.ended",
                              {"viewId": view.view_id, "reason": "navigation_refused"})
    assert not step.ended
    other = await store.store.open_view(step, viewer, None)
    await store.store.view_ended_by_host(store.host, other.view_id, "<b>made up</b>")
    assert viewer.got[-1][1]["reason"] == "stopped"


async def test_input_the_host_drops_is_not_sent(store: SimpleNamespace) -> None:
    step = await _step(store)
    view = await store.store.open_view(step, Viewer(), None)
    events = [
        {"kind": "key", "type": "down", "key": "a", "modifiers": 2},  # Ctrl+A
        {"kind": "key", "type": "down", "key": "Tab", "modifiers": 1},  # Alt+Tab
        {"kind": "pointer", "type": "down", "button": "middle", "x": 5, "y": 5},
        {"kind": "key", "type": "down", "key": "A", "modifiers": 8},  # Shift stays
        {"kind": "pointer", "type": "down", "button": "left", "x": 5, "y": 5},
    ]
    assert await store.store.input(view, events)
    sent = [p["events"] for m, p in store.host.notes if m == "host.view.input"]
    assert sent == [[events[3], events[4]]]


async def test_a_cancel_is_taken_during_an_answer(store: SimpleNamespace) -> None:
    step = await _step(store)
    store.host.hold = asyncio.Event()
    answering = asyncio.ensure_future(store.store.answer_code(step.id, "123456"))
    await asyncio.sleep(0.05)
    cancelled = await asyncio.wait_for(store.store.cancel(step.id), 5)
    assert cancelled["state"] == "cancelled" and step.ended
    store.host.hold.set()
    await asyncio.wait_for(answering, 5)


async def test_an_unknown_human_method_is_unsupported(store: SimpleNamespace) -> None:
    from snowpea_core.server.errors import RpcError

    step = await _step(store)
    store.host.answer_error = RpcError("method_not_found", "Method not found")
    with pytest.raises(StepError) as info:
        await store.store.answer_code(step.id, "123456")
    assert info.value.reason == "unsupported"


async def test_a_frame_read_before_the_start_answer_is_relayed(store: SimpleNamespace) -> None:
    import base64

    jpeg = base64.b64encode(b"\xff\xd8\xff\xe0" + b"F" * 100).decode()
    store.host.early = [{"seq": 0, "data": jpeg, "width": 640, "height": 480},
                        {"seq": 1, "data": jpeg, "width": 640, "height": 480}]
    step = await _step(store)
    viewer = Viewer()
    view = await store.store.open_view(step, viewer, None)
    frames = [p for m, p in viewer.got if m == "browser.view.frame"]
    assert [f["seq"] for f in frames] == [0]
    # The one it could not keep is acked, so the host never stalls.
    assert {"viewId": view.view_id, "seq": 1} in [p for m, p in store.host.notes
                                                    if m == "host.view.ack"]
