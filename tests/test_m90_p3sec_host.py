"""M90 P3 security review (Codex, b2f4dacd), lane ``p3sec-host``: browser host trust.

Each test names its finding.  A "launched process" is a sleeping Python child
this test starts in its own session and ends through its own handle; the
module browser is the fake of ``test_m90_agent_browser``.  Hostile values are
Python literals.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_m90_agent_browser as base
from _support import Daemon
from test_m90_agent_browser import (
    FakeChromium,
    _ctx,
    _service,
    _session,
    write_fake,
    write_locator,
)

from snowpea_core import browser_agents
from snowpea_core import browser_nonce as bn
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import PROTOCOL_VERSION, SessionToolContentParams
from snowpea_core.server.rpc import RpcConnection
from snowpea_core.server.settings_gate import kind_method_refusal
from snowpea_core.tools import browser
from snowpea_core.tools.host_tools import HOST_TOOLS

daemon = base.daemon
chromium = base.chromium
CLIENT = "snowpea-browser-agents-k1"


@pytest.fixture
def child() -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()  # by its own handle: the child this test started
        proc.wait(timeout=10)


class _Sent:
    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []

    async def __call__(self, obj: dict[str, Any]) -> None:
        self.frames.append(obj)


def _core(home: Path) -> Core:
    return Core(settings=Settings(), paths=Paths.create(home), token="t")


def _hello_params(**extra: Any) -> dict[str, Any]:
    params = {"token": "t", "clientVersion": "0.4.0", "protocolVersion": PROTOCOL_VERSION,
              "clientKind": "browser", "clientId": CLIENT}
    params.update(extra)
    return params


async def _hello(dispatcher: Any, conn: RpcConnection | None = None, **extra: Any
                 ) -> tuple[RpcConnection, dict[str, Any]]:
    conn = conn or RpcConnection(_Sent())
    result = await dispatcher._invoke(conn, {"method": "system.hello",
                                             "params": _hello_params(**extra)})
    return conn, result if isinstance(result, dict) else result.model_dump()


# -- High: a second system.hello resets the role -----------------------------------------------


async def test_a_second_hello_cannot_reset_a_launched_hosts_role(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="agents", pid=child.pid, client_id=CLIENT, profile_key="k1")
    dispatcher = build_dispatcher(_core(home))
    conn, _ = await _hello(dispatcher, hostRole="agents", launchNonce=nonce)
    assert conn.host_role == "agents"
    # The same socket says hello again as a plain person browser, then as another client.
    for extra in ({}, {"clientId": "snowpea-browser-A"},
                  {"hostRole": "jarvis", "launchNonce": nonce}):
        with pytest.raises(RpcError):
            await _hello(dispatcher, conn, **extra)
        assert conn.host_role == "agents" and conn.client_id == CLIENT
        assert conn.browser_profile_key == "k1" and conn.launch_pid == child.pid
    with pytest.raises(RpcError):
        kind_method_refusal("session.prompt", {}, conn, None)


# -- High: session.toolContent ignores the caller ----------------------------------------------


async def test_a_launched_host_reads_only_tool_output_of_its_own_calls(
        daemon: Daemon, tmp_path: Path, chromium: FakeChromium) -> None:
    from snowpea_core.server.host_handlers import session_tool_content_handler

    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    mine = await _session(daemon, tmp_path)
    other = await _session(daemon, tmp_path)
    assert (await browser.browser_snapshot(_ctx(daemon, mine, "c-mine"), {})).ok
    HOST_TOOLS.keep_content(mine.id, "c-mine", [{"type": "text", "text": "mine"}])
    HOST_TOOLS.keep_content(other.id, "c-other", [{"type": "text", "text": "secret other"}])
    conn = HOST_TOOLS.connection(_service(daemon).instance("agents", mine.id).surface)
    own = await session_tool_content_handler(
        conn, SessionToolContentParams(sessionId=mine.id, callId="c-mine"), daemon.core)
    assert own.content[0].text == "mine"
    for sid, call in ((other.id, "c-other"), (mine.id, "c-other")):
        with pytest.raises(RpcError):
            await session_tool_content_handler(
                conn, SessionToolContentParams(sessionId=sid, callId=call), daemon.core)


# -- Medium: nonce replay where peer identity is missing ----------------------------------------


async def test_the_reconnect_credential_rotates_after_use(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="agents", pid=child.pid, client_id=CLIENT, profile_key="k1")
    dispatcher = build_dispatcher(_core(home))
    first, result = await _hello(dispatcher, hostRole="agents", launchNonce=nonce)
    assert first.host_role == "agents"
    following = result.get("launchNonceNext")
    assert following and following != nonce and bn.NONCE_RE.match(following)
    second, again = await _hello(dispatcher, hostRole="agents", launchNonce=following)
    assert second.host_role == "agents" and again.get("launchNonceNext")
    # The used nonce no longer grants anything once its successor was used.
    replay, _ = await _hello(dispatcher, hostRole="agents", launchNonce=nonce)
    assert replay.host_role == "person"


async def test_a_host_restart_with_the_launch_nonce_still_works(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    """The browser keeps only its launch nonce: a restarted host (its old
    connection gone) gets the role with it again, and the chain rotated before
    stops working."""
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="agents", pid=child.pid, client_id=CLIENT, profile_key="k1")
    dispatcher = build_dispatcher(_core(home))
    first, result = await _hello(dispatcher, hostRole="agents", launchNonce=nonce)
    second, again = await _hello(dispatcher, hostRole="agents",
                                 launchNonce=result["launchNonceNext"])
    await first.close()
    await second.close()
    restarted, _ = await _hello(dispatcher, hostRole="agents", launchNonce=nonce)
    assert restarted.host_role == "agents"
    stale, _ = await _hello(dispatcher, hostRole="agents",
                            launchNonce=result["launchNonceNext"])
    assert stale.host_role == "person"
    del again


async def test_an_unadopted_rotation_keeps_working_and_stays_bounded(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="agents", pid=child.pid, client_id=CLIENT, profile_key="k1")
    dispatcher = build_dispatcher(_core(home))
    for _ in range(80):  # an older host that never adopts the next nonce
        conn, _ = await _hello(dispatcher, hostRole="agents", launchNonce=nonce)
        assert conn.host_role == "agents"
    assert len(bn._read(home)) <= 2


# -- Medium: group-writable executable on a shared GID -------------------------------------------


def test_a_group_writable_executable_needs_a_private_group(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if os.name == "nt":
        pytest.skip("POSIX modes")
    exe = write_fake(tmp_path / "bin")
    os.chown(exe, -1, os.getgid())
    exe.chmod(0o775)
    monkeypatch.setattr(browser_agents, "_private_group", lambda gid: False, raising=False)
    with pytest.raises(browser_agents.BrowserUnavailable):
        browser_agents.check_executable(exe)
    exe.chmod(0o755)
    monkeypatch.undo()  # this user's own group (a private one) is decided for real
    if browser_agents._private_group(os.getgid()):
        assert browser_agents.check_executable(exe) == exe.resolve()


# -- Medium: frame ingress backlog ----------------------------------------------------------------


async def test_oversized_frames_and_a_backlog_are_dropped_before_dispatch(
        tmp_path: Path) -> None:
    import json

    dispatcher = build_dispatcher(_core(tmp_path / "home"))
    dispatched: list[str] = []

    async def spy(conn: Any, message: dict[str, Any]) -> None:
        dispatched.append(str(message.get("method")))

    dispatcher._dispatch = spy  # type: ignore[method-assign]
    conn = RpcConnection(_Sent())
    conn.authenticated = True
    conn.client_kind = "browser"
    conn.host_role = "agents"
    big = {"jsonrpc": "2.0", "method": "host.view.frame",
           "params": {"viewId": "v", "seq": 1, "data": "A" * 400_000, "width": 1, "height": 1}}
    await dispatcher.handle_message(conn, json.dumps(big))
    small = {"jsonrpc": "2.0", "method": "host.view.frame",
             "params": {"viewId": "v", "seq": 2, "data": "A" * 1000, "width": 1, "height": 1}}
    await dispatcher.handle_message(conn, json.dumps(small))
    for task in list(conn._tasks):
        await task
    assert dispatched == ["host.view.frame"]  # only the small one
    # Over the outstanding cap: notifications dropped, requests answered busy.
    import asyncio

    hold = asyncio.Event()
    for _ in range(200):
        conn.spawn(hold.wait())
    sent = conn._sender  # type: ignore[attr-defined]
    dispatched.clear()
    await dispatcher.handle_message(conn, json.dumps(small))
    await dispatcher.handle_message(conn, json.dumps(
        {"jsonrpc": "2.0", "id": 7, "method": "tool.progress", "params": {}}))
    assert dispatched == []
    assert any(f.get("id") == 7 and f.get("error") for f in sent.frames)
    hold.set()
    for task in list(conn._tasks):
        await task


# -- Medium: fallback Chromium contexts outside maxSessions ---------------------------------------


async def test_fallback_chromium_contexts_are_bounded(
        daemon: Daemon, tmp_path: Path, chromium: FakeChromium) -> None:
    daemon.core.settings.browser.agents.maxSessions = 1
    one = await _session(daemon, tmp_path)
    two = await _session(daemon, tmp_path)
    assert (await browser.browser_navigate(_ctx(daemon, one), {"url": "https://a.test"})).ok
    refused = await browser.browser_navigate(_ctx(daemon, two), {"url": "https://b.test"})
    assert not refused.ok and "maxSessions" in (refused.error or "")
    assert [sid for sid, _ in chromium.calls] == [one.id]
    # The first one keeps working; a closed one frees its place.
    assert (await browser.browser_navigate(_ctx(daemon, one, "c2"),
                                           {"url": "https://c.test"})).ok
    await daemon.core.sessions.close(one.id)
    assert (await browser.browser_navigate(_ctx(daemon, two, "c3"),
                                           {"url": "https://b.test"})).ok


# -- Coverage: host.* methods are listed, not a wildcard ------------------------------------------


def test_only_the_listed_host_methods_reach_a_launched_host() -> None:
    conn = SimpleNamespace(client_kind="browser", host_role="agents", authenticated=True,
                           closed=False, remote_login=False, client_id="x", surface_id="y")
    for method in ("host.human.needed", "host.human.ended", "host.view.frame",
                   "host.view.ended"):
        kind_method_refusal(method, {}, conn, None)
    for method in ("host.anything.new", "host.session.end", "host.credential.fill"):
        with pytest.raises(RpcError):
            kind_method_refusal(method, {}, conn, None)
