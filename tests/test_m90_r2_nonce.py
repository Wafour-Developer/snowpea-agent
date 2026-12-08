"""M90 P3 security round 2, lane ``r2-nonce``: the browser host's reconnect nonce.

From the closure verification (p34-verify.md):

- Medium: a REFUSED hello could change the nonce chain (``verify`` consumed
  and wiped records before the client id, peer, live-connection and scoped
  token checks), so it could invalidate the genuine host's next reconnect.
  Checking is read-only now; the rotation is committed once, after every check.
- Medium: a consumed intermediate nonce survived the next rotation (as
  "superseded", usable while the launch was disconnected), and a reconnecting
  launch piled up records that pushed other launches out of the global cap.
  Every launch keeps an immutable root id; every consumed non-root nonce is
  deleted, so a launch holds at most three records.

A "launched process" is a sleeping Python child this test starts in its own
session and ends through its own handle.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from snowpea_core import browser_nonce as bn
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server import errors
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import PROTOCOL_VERSION
from snowpea_core.server.rpc import RpcConnection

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


child2 = child


async def _nothing(_obj: dict[str, Any]) -> None:
    return None


def _core(home: Path) -> Core:
    return Core(settings=Settings(), paths=Paths.create(home), token="daemon-token")


async def _hello(dispatcher: Any, conn: RpcConnection | None = None, **extra: Any
                 ) -> tuple[RpcConnection, dict[str, Any]]:
    conn = conn or RpcConnection(_nothing)
    params = {"token": "daemon-token", "clientVersion": "0.4.0",
              "protocolVersion": PROTOCOL_VERSION, "clientKind": "browser",
              "clientId": CLIENT, "hostRole": "agents"}
    params.update(extra)
    result = await dispatcher._invoke(conn, {"method": "system.hello", "params": params})
    return conn, result if isinstance(result, dict) else result.model_dump()


async def _refused(dispatcher: Any, **extra: Any) -> None:
    """A hello that must not get the role (refused outright, or a person)."""
    conn = RpcConnection(_nothing)
    try:
        await _hello(dispatcher, conn, **extra)
    except RpcError:
        return
    assert conn.host_role == "person", extra
    await conn.close()


def _launch(home: Path, pid: int, client: str = CLIENT, key: str = "k1") -> tuple[str, str]:
    nonce, token = bn.new_nonce(), bn.new_host_token()
    bn.record(home, nonce, role="agents", pid=pid, client_id=client, profile_key=key,
              host_token=token)
    return nonce, token


# -- Medium: a refused hello changes nothing ----------------------------------------------------


def test_verify_is_read_only(tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    root, _token = _launch(home, child.pid)
    nxt = bn.new_nonce()
    bn.record(home, nxt, role="agents", pid=child.pid, client_id=CLIENT, profile_key="k1",
              previous=root)
    before = bn.nonce_file(home).read_bytes()
    for nonce in (root, nxt):
        for client in (CLIENT, "snowpea-browser-agents-other"):
            bn.verify(home, nonce, client_id=client)
            assert bn.nonce_file(home).read_bytes() == before, (nonce == root, client)


async def test_a_refused_hello_with_the_root_keeps_the_genuine_reconnect(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    root, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    first, result = await _hello(dispatcher, token=token, launchNonce=root)
    second, result = await _hello(dispatcher, token=token, launchNonce=result["launchNonceNext"])
    current = result["launchNonceNext"]
    assert first.host_role == second.host_role == "agents"
    # Refused hellos bearing the root (and the current nonce): another client
    # id, a wrong token, and the root replayed while the launch is connected.
    for extra in ({"launchNonce": root, "clientId": "snowpea-browser-agents-x"},
                  {"launchNonce": root, "token": "not-the-token"},
                  {"launchNonce": current, "token": "not-the-token"},
                  {"launchNonce": current, "clientId": "snowpea-browser-agents-x"},
                  {"launchNonce": root, "token": token}):
        await _refused(dispatcher, **extra)
    await first.close()
    await second.close()
    back, _ = await _hello(dispatcher, token=token, launchNonce=current)
    assert back.host_role == "agents"


async def test_a_refused_hello_with_the_current_nonce_keeps_the_root_usable(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    """A refused hello bearing the not-yet-used successor must not mark the
    root superseded (which would refuse the genuine host restart while it is
    still connected on the root)."""
    home = tmp_path / "home"
    root, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    first, result = await _hello(dispatcher, token=token, launchNonce=root)
    await _refused(dispatcher, launchNonce=result["launchNonceNext"], token="not-the-token")
    assert not any(r.get("superseded") for r in bn._read(home).values())
    # The host restarts in the same process while its old socket lingers.
    again, _ = await _hello(dispatcher, token=token, launchNonce=root)
    assert again.host_role == "agents"
    del first


async def test_a_refused_scoped_token_hello_is_unauthorized_and_changes_nothing(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    root, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    _first, result = await _hello(dispatcher, token=token, launchNonce=root)
    before = bn.nonce_file(home).read_bytes()
    conn = RpcConnection(_nothing)
    with pytest.raises(RpcError) as info:
        await _hello(dispatcher, conn, token=token, launchNonce=result["launchNonceNext"],
                     clientId="snowpea-browser-agents-x")
    assert info.value.code == errors.UNAUTHORIZED
    assert bn.nonce_file(home).read_bytes() == before


# -- Medium: consumed intermediate nonces ------------------------------------------------------


async def test_a_consumed_intermediate_nonce_is_deleted(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    root, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    used: list[str] = [root]
    conns: list[RpcConnection] = []
    for _ in range(4):
        conn, result = await _hello(dispatcher, token=token, launchNonce=used[-1])
        assert conn.host_role == "agents"
        conns.append(conn)
        used.append(result["launchNonceNext"])
    for conn in conns:
        await conn.close()
    # Every intermediate nonce whose successor was used is gone, even while
    # the launch has no live connection.
    for stale in used[1:-2]:
        assert bn.verify(home, stale, client_id=CLIENT) is None
        await _refused(dispatcher, token=token, launchNonce=stale)
    # The current one (and the root, for a host restart) still work.
    current, _ = await _hello(dispatcher, token=token, launchNonce=used[-2])
    assert current.host_role == "agents"


async def test_a_reconnecting_launch_stays_bounded_and_keeps_other_launches(
        tmp_path: Path, child: subprocess.Popen[bytes],
        child2: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    other_root, other_token = _launch(home, child2.pid, "snowpea-browser-agents-k2", "k2")
    root, token = _launch(home, child.pid)
    dispatcher = build_dispatcher(_core(home))
    nonce = root
    for _ in range(bn.MAX_RECORDS + 10):
        conn, result = await _hello(dispatcher, token=token, launchNonce=nonce)
        assert conn.host_role == "agents"
        await conn.close()
        nonce = result["launchNonceNext"]
        mine = [r for r in bn._read(home).values() if r.get("pid") == child.pid]
        assert len(mine) <= 3
    other, _ = await _hello(dispatcher, token=other_token, launchNonce=other_root,
                            clientId="snowpea-browser-agents-k2")
    assert other.host_role == "agents"
    # The root keeps its immutable id: a host restart with it still works.
    restarted, _ = await _hello(dispatcher, token=token, launchNonce=root)
    assert restarted.host_role == "agents"
