"""M90 P3: the scoped transport token of a browser process core launched.

``SNOWPEA_HOST_TOKEN`` (in the launched process's environment, its SHA-256 in
the launch record) authenticates exactly that launch's role hello —
``hostRole`` + ``clientId`` + ``launchNonce`` — in place of daemon.json's
token, and nothing else.  It lives as long as the launch.  A "launched
process" is a sleeping child this test starts and ends through its own handle.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_m90_agent_browser as base
from _support import Daemon
from test_m90_agent_browser import fake_log, write_fake, write_locator

from snowpea_core import browser_agents
from snowpea_core import browser_nonce as bn
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server import errors
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import PROTOCOL_VERSION
from snowpea_core.server.rpc import RpcConnection

daemon = base.daemon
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
            proc.kill()  # by its own handle
        proc.wait(timeout=10)


async def _nothing(_obj: dict[str, Any]) -> None:
    return None


def _core(home: Path) -> Core:
    return Core(settings=Settings(), paths=Paths.create(home), token="daemon-token")


async def _hello(dispatcher: Any, conn: RpcConnection | None = None, **extra: Any
                 ) -> tuple[RpcConnection, Any]:
    conn = conn or RpcConnection(_nothing)
    params = {"token": "daemon-token", "clientVersion": "0.4.0",
              "protocolVersion": PROTOCOL_VERSION, "clientKind": "browser", "clientId": CLIENT}
    params.update(extra)
    result = await dispatcher._invoke(conn, {"method": "system.hello", "params": params})
    return conn, result


def _launch(home: Path, pid: int, client: str = CLIENT, key: str = "k1") -> tuple[str, str]:
    nonce, token = bn.new_nonce(), bn.new_host_token()
    bn.record(home, nonce, role="agents", pid=pid, client_id=client, profile_key=key,
              host_token=token)
    return nonce, token


async def test_the_scoped_token_authenticates_that_launchs_role_hello(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    conn, result = await _hello(dispatcher, token=token, hostRole="agents", launchNonce=nonce)
    assert conn.authenticated and conn.host_role == "agents"
    assert conn.browser_profile_key == "k1" and conn.launch_pid == child.pid
    following = result["launchNonceNext"] if isinstance(result, dict) else \
        result.launchNonceNext
    # A reconnect with the rotated nonce, the same token.
    again, _ = await _hello(dispatcher, token=token, hostRole="agents", launchNonce=following)
    assert again.host_role == "agents"
    # A core restart on the same home while the launch lives.
    restarted, _ = await _hello(build_dispatcher(_core(home)), token=token,
                                hostRole="agents", launchNonce=following)
    assert restarted.host_role == "agents"


async def test_the_scoped_token_grants_nothing_else(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce, token = _launch(home, child.pid)
    other_nonce, other_token = _launch(home, child.pid, "snowpea-browser-agents-k2", "k2")
    dispatcher = build_dispatcher(_core(home))
    refused = [
        {"token": token},  # a plain browser
        {"token": token, "hostRole": "agents"},  # no nonce
        {"token": token, "clientKind": "tui", "clientId": None},  # a person's app
        {"token": token, "hostRole": "jarvis", "launchNonce": nonce},  # another role
        {"token": token, "hostRole": "agents", "launchNonce": nonce,
         "clientId": "snowpea-browser-A"},  # another client
        {"token": token, "hostRole": "agents", "launchNonce": other_nonce,
         "clientId": "snowpea-browser-agents-k2"},  # another launch's nonce
        {"token": other_token, "hostRole": "agents", "launchNonce": nonce},
    ]
    for extra in refused:
        conn = RpcConnection(_nothing)
        with pytest.raises(RpcError) as info:
            await _hello(dispatcher, conn, **extra)
        assert info.value.code == errors.UNAUTHORIZED, extra
        assert not conn.authenticated and conn.host_role is None, extra


async def test_the_scoped_token_dies_with_the_launch(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    assert bn.revoke(home, pid=child.pid)  # core stopped it (idle stop, clear, ...)
    with pytest.raises(RpcError):
        await _hello(dispatcher, token=token, hostRole="agents", launchNonce=nonce)
    nonce, token = _launch(home, child.pid)
    child.kill()  # the process is gone
    child.wait(timeout=10)
    with pytest.raises(RpcError):
        await _hello(dispatcher, token=token, hostRole="agents", launchNonce=nonce)


async def test_the_token_is_never_kept_or_logged(
        tmp_path: Path, child: subprocess.Popen[bytes],
        caplog: pytest.LogCaptureFixture) -> None:
    home = tmp_path / "home"
    with caplog.at_level(logging.DEBUG):
        nonce, token = _launch(home, child.pid)
        dispatcher = build_dispatcher(_core(home))
        await _hello(dispatcher, token=token, hostRole="agents", launchNonce=nonce)
        with pytest.raises(RpcError) as info:
            await _hello(dispatcher, token=token)
    assert token not in bn.nonce_file(home).read_text()
    assert token not in caplog.text
    assert token not in repr(info.value.data) and token not in str(info.value)


async def test_a_launch_gets_its_own_token_in_its_environment(
        daemon: Daemon, tmp_path: Path) -> None:
    write_locator(daemon.core.paths.home, write_fake(tmp_path / "bin"))
    await browser_agents.service_of(daemon.core).ensure("agents", "k-env")
    profile = daemon.core.paths.home / "browser" / "sessions" / "k-env" / "profile"
    started = fake_log(profile)[0]
    assert "SNOWPEA_HOST_TOKEN" in started["env"]
    records = bn._read(daemon.core.paths.home)
    assert all(r.get("tokenSha") for r in records.values())
    env = browser_agents.launch_env(tmp_path, bn.new_nonce(), "tok-123")
    assert env["SNOWPEA_HOST_TOKEN"] == "tok-123"
    await browser_agents.service_of(daemon.core).stop("agents", "k-env")


# -- the SDK's hello fallback on the same socket -------------------------------------------------


async def test_a_hello_refused_as_invalid_params_sets_no_role(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    """The SDK says hello again on the SAME socket after invalid_params (without
    hostRole / launchNonce, then without locale).  The refused hello must leave
    nothing behind, so the retry is judged as a fresh hello."""
    home = tmp_path / "home"
    nonce, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    conn = RpcConnection(_nothing)
    for bad in ({"launchNonce": "short"},  # a malformed nonce
                {"clientId": "browser"},  # a reserved client id
                {"futureField": 1}):  # a field this core does not know
        with pytest.raises(RpcError) as info:
            await _hello(dispatcher, conn, hostRole="agents", **{"launchNonce": nonce, **bad})
        assert info.value.code == errors.INVALID_PARAMS, bad
        assert not conn.authenticated and conn.host_role is None, bad
        assert getattr(conn, "pre_grant", None) is None, bad
    # The daemon-token retry without the role: a plain browser, as before.
    retry, _ = await _hello(dispatcher, conn)
    assert retry.authenticated and retry.host_role == "person"
    # The scoped-token retry without the role: refused, nothing set.
    fresh = RpcConnection(_nothing)
    with pytest.raises(RpcError):
        await _hello(dispatcher, fresh, token=token, hostRole="agents", launchNonce="short")
    with pytest.raises(RpcError) as info:
        await _hello(dispatcher, fresh, token=token)
    assert info.value.code == errors.UNAUTHORIZED and fresh.host_role is None
