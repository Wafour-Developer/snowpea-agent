"""M90 §7.3 / browser B2: launch nonces live as long as the browser process core launched.

The host sends the same ``SNOWPEA_LAUNCH_NONCE`` on every reconnect, every host
restart and after a core restart.  Core grants the recorded role while that
exact process (pid + start time) runs, and nothing otherwise.  The "browser
process" here is a sleeping Python child this test starts and stops by its own
PID.
"""

from __future__ import annotations

import logging
import os
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from snowpea_core import browser_nonce as bn
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.protocol import PROTOCOL_VERSION
from snowpea_core.server.rpc import RpcConnection

CLIENT = "snowpea-browser-jarvis"


@pytest.fixture
def child() -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()  # by its own PID: the child this test started
        proc.wait(timeout=10)


async def _nothing(_obj: dict[str, Any]) -> None:
    return None


def _core(home: Path) -> Core:
    return Core(settings=Settings(), paths=Paths.create(home), token="t")


async def _hello(core: Core, **extra: Any) -> RpcConnection:
    params = {"token": "t", "clientVersion": "0.4.0", "protocolVersion": PROTOCOL_VERSION,
              "clientKind": "browser", "clientId": CLIENT}
    params.update(extra)
    conn = RpcConnection(_nothing)
    await build_dispatcher(core)._invoke(conn, {"method": "system.hello", "params": params})
    return conn


def test_a_nonce_is_256_random_bits() -> None:
    a, b = bn.new_nonce(), bn.new_nonce()
    assert a != b and len(a) >= 43 and bn.NONCE_RE.match(a)


async def test_reconnects_keep_the_role(tmp_path: Path,
                                        child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="jarvis", pid=child.pid, client_id=CLIENT)
    core = _core(home)
    for _ in range(3):  # reconnects and host restarts inside the same process
        conn = await _hello(core, hostRole="jarvis", launchNonce=nonce)
        assert conn.host_role == "jarvis"


async def test_a_core_restart_keeps_the_role(tmp_path: Path,
                                             child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="agents", pid=child.pid, client_id=CLIENT, profile_key="s-1")
    first = await _hello(_core(home), hostRole="agents", launchNonce=nonce)
    restarted = _core(home)  # a new daemon on the same home
    bn.prune(home)  # what the daemon does at start
    again = await _hello(restarted, hostRole="agents", launchNonce=nonce)
    assert first.host_role == again.host_role == "agents"
    assert again.browser_profile_key == "s-1"


async def test_process_death_revokes_the_nonce(tmp_path: Path,
                                               child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="jarvis", pid=child.pid, client_id=CLIENT)
    child.kill()
    child.wait(timeout=10)
    conn = await _hello(_core(home), hostRole="jarvis", launchNonce=nonce)
    assert conn.authenticated and conn.host_role == "person"
    assert bn._read(home) == {}  # the dead process's record is gone


async def test_a_reused_pid_is_not_the_launched_process(tmp_path: Path,
                                                        child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="jarvis", pid=child.pid, client_id=CLIENT)
    assert bn.verify(home, nonce, client_id=CLIENT) is not None
    assert bn.verify(home, nonce, client_id=CLIENT, start_of=lambda _pid: "another") is None


async def test_a_wrong_nonce_or_role_or_client_gets_no_role(
        tmp_path: Path, child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="jarvis", pid=child.pid, client_id=CLIENT)
    core = _core(home)
    cases = [
        {"hostRole": "jarvis", "launchNonce": bn.new_nonce()},
        {"hostRole": "jarvis", "launchNonce": nonce[:-1] + ("A" if nonce[-1] != "A" else "B")},
        {"hostRole": "agents", "launchNonce": nonce},  # not the recorded role
        {"hostRole": "jarvis"},  # no nonce
        {"hostRole": "jarvis", "launchNonce": nonce, "clientId": "someone-else"},
    ]
    for extra in cases:
        conn = await _hello(core, **extra)
        assert conn.authenticated and conn.host_role == "person", extra
    # The right one still works afterwards (a wrong guess revokes nothing).
    assert (await _hello(core, hostRole="jarvis", launchNonce=nonce)).host_role == "jarvis"


async def test_revoke_when_core_stops_the_process(tmp_path: Path,
                                                  child: subprocess.Popen[bytes]) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    bn.record(home, nonce, role="jarvis", pid=child.pid, client_id=CLIENT)
    assert bn.revoke(home, pid=child.pid) == 1
    conn = await _hello(_core(home), hostRole="jarvis", launchNonce=nonce)
    assert conn.host_role == "person"


def test_the_record_holds_no_nonce_and_is_private(tmp_path: Path,
                                                  child: subprocess.Popen[bytes],
                                                  caplog: pytest.LogCaptureFixture) -> None:
    home = tmp_path / "home"
    nonce = bn.new_nonce()
    with caplog.at_level(logging.DEBUG):
        bn.record(home, nonce, role="jarvis", pid=child.pid, client_id=CLIENT)
        bn.verify(home, nonce, client_id=CLIENT)
        bn.verify(home, bn.new_nonce(), client_id=CLIENT)
    path = bn.nonce_file(home)
    assert nonce not in path.read_text()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert nonce not in caplog.text


async def test_a_refused_claim_does_not_log_the_nonce(tmp_path: Path,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    nonce = bn.new_nonce()
    with caplog.at_level(logging.DEBUG):
        conn = await _hello(_core(tmp_path / "home"), hostRole="jarvis", launchNonce=nonce)
    assert conn.host_role == "person"
    assert nonce not in caplog.text


def test_record_refuses_a_dead_pid_and_odd_values(tmp_path: Path) -> None:
    home = tmp_path / "home"
    with pytest.raises(ValueError):
        bn.record(home, bn.new_nonce(), role="jarvis", pid=999_999_999)
    with pytest.raises(ValueError):
        bn.record(home, bn.new_nonce(), role="person", pid=os.getpid())
    with pytest.raises(ValueError):
        bn.record(home, "short", role="jarvis", pid=os.getpid())


def test_agents_may_not_write_the_record() -> None:
    from snowpea_core.security import control_plane

    found = control_plane.entry_for(("browser", "launch-nonces.json"))
    assert found is not None and found.level == "write"
    sidecar = control_plane.entry_for(("browser", ".launch-nonces.json.ab12.tmp"))
    assert sidecar is not None and sidecar.level == "write"
