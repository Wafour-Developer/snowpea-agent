"""``snowpea-core --stop-unresponsive``: stops that home's wedged daemon, and nothing else.

The real-daemon cases start ``python -m snowpea_core`` on a throwaway home and
end every process they start through its own ``Popen`` handle.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from snowpea_core.server import stop_unresponsive as su

linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not hasattr(os, "pidfd_open"),
    reason="the real-daemon cases use a Linux pidfd and /proc/locks",
)


def _start_daemon(home: Path) -> subprocess.Popen[bytes]:
    env = {**os.environ, "SNOWPEA_HOME": str(home)}
    return subprocess.Popen(
        [sys.executable, "-m", "snowpea_core", "--home", str(home), "--port", "0"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )


def _ready_advert(home: Path, proc: subprocess.Popen[bytes], timeout: float = 60.0) -> dict:
    from snowpea_core.cli.daemon_client import read_daemon_json

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        assert proc.poll() is None, "the daemon exited"
        info = read_daemon_json(home)
        if info is not None and info.pid == proc.pid and info.ready:
            return json.loads((home / "daemon.json").read_text())
        time.sleep(0.2)
    raise AssertionError("the daemon never published a ready advert")


def _end(proc: subprocess.Popen[bytes]) -> None:
    """End a process this test started, through its handle."""
    if proc.poll() is None:
        proc.send_signal(signal.SIGCONT)
        proc.kill()
    proc.wait(timeout=10)


@pytest.fixture
def daemon(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    proc = _start_daemon(home)
    try:
        advert = _ready_advert(home, proc)
        yield home, proc, advert
    finally:
        _end(proc)


@linux_only
def test_an_answering_daemon_is_left_alone(daemon) -> None:
    home, proc, advert = daemon
    outcome = su.stop_unresponsive(home, proc.pid, advert["port"], probe_timeout=5.0)
    assert outcome.code == su.EXIT_ANSWERING, outcome.message
    assert proc.poll() is None


@linux_only
def test_a_wedged_daemon_is_stopped(daemon) -> None:
    home, proc, advert = daemon
    proc.send_signal(signal.SIGSTOP)  # alive, holding the home, silent
    outcome = su.stop_unresponsive(home, proc.pid, advert["port"], probe_timeout=1.0)
    assert outcome.code == su.EXIT_STOPPED, outcome.message
    assert proc.wait(timeout=10) is not None


@linux_only
def test_a_bystander_named_by_forged_adverts_is_never_signalled(daemon) -> None:
    home, proc, advert = daemon
    bystander = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"],
        stdin=subprocess.DEVNULL,
    )
    try:
        # Both texts now name the bystander; the kernel's lock table does not.
        (home / "daemon.json").write_text(json.dumps({**advert, "pid": bystander.pid}))
        (home / "daemon.lock").write_text(str(bystander.pid).ljust(16))
        outcome = su.stop_unresponsive(home, bystander.pid, advert["port"], probe_timeout=1.0)
        assert outcome.code == su.EXIT_NOT_PROVEN, outcome.message
        assert "does not hold" in outcome.message
        time.sleep(0.3)
        assert bystander.poll() is None
    finally:
        _end(bystander)


@linux_only
def test_a_lock_holder_that_is_not_a_core_of_this_home_is_never_signalled(tmp_path: Path) -> None:
    """A process holding the lock file but not running snowpea_core for this home."""
    home = tmp_path / "home"
    home.mkdir()
    script = (
        "import fcntl, os, sys, time\n"
        f"f = open({str(home / 'daemon.lock')!r}, 'a+')\n"
        "fcntl.flock(f.fileno(), fcntl.LOCK_EX)\n"
        "print('locked', flush=True)\n"
        "time.sleep(120)\n"
    )
    holder = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE)
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == b"locked"
        (home / "daemon.json").write_text(json.dumps({"port": 1, "pid": holder.pid, "token": "t"}))
        outcome = su.stop_unresponsive(
            home, holder.pid, 1, probe_timeout=0.5, answers=lambda *_: False
        )
        assert outcome.code == su.EXIT_NOT_PROVEN, outcome.message
        assert "not a snowpea core" in outcome.message
        assert holder.poll() is None
    finally:
        _end(holder)


def test_an_update_in_progress_is_never_stopped(tmp_path: Path) -> None:
    (tmp_path / "daemon.json").write_text(
        json.dumps({"port": 5, "pid": os.getpid(), "token": "t", "restarting": True})
    )
    signalled: list[int] = []

    class Fake(su.Handle):
        pid = os.getpid()

        def alive(self) -> bool:
            return True

        def signal(self, sig: int) -> None:
            signalled.append(sig)

    outcome = su.stop_unresponsive(tmp_path, os.getpid(), 5, opener=lambda _pid: Fake())
    assert outcome.code == su.EXIT_NOT_PROVEN
    assert "update" in outcome.message
    assert signalled == []


def test_an_advert_naming_another_daemon_is_never_stopped(tmp_path: Path) -> None:
    (tmp_path / "daemon.json").write_text(json.dumps({"port": 6, "pid": 4242, "token": "t"}))

    class Fake(su.Handle):
        pid = 4141

        def alive(self) -> bool:
            return True

        def signal(self, sig: int) -> None:  # pragma: no cover - must not happen
            raise AssertionError("signalled")

    outcome = su.stop_unresponsive(tmp_path, 4141, 6, opener=lambda _pid: Fake())
    assert outcome.code == su.EXIT_NOT_PROVEN
    assert "no longer names" in outcome.message


def test_lock_table_lines_are_read_for_the_right_file(tmp_path: Path) -> None:
    lock = tmp_path / "daemon.lock"
    lock.write_text("1")
    st = lock.stat()
    dev = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
    table = "\n".join(
        [
            f"1: FLOCK  ADVISORY  WRITE 111 {dev} 0 EOF",
            f"1: -> FLOCK  ADVISORY  WRITE 222 {dev} 0 EOF",
            "2: POSIX  ADVISORY  WRITE 333 08:02:999999 0 EOF",
        ]
    )
    assert su.lock_holders_linux(lock, table) == {111}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX command lines")
def test_a_core_of_this_home_is_recognised_and_others_are_not(tmp_path: Path) -> None:
    home = tmp_path / "h"
    home.mkdir()
    other = tmp_path / "o"
    other.mkdir()
    assert su.is_core_of(["python", "-m", "snowpea_core", "--home", str(home)], {}, home)
    assert su.is_core_of(["/x/snowpea-core", f"--state-dir={home}"], {}, home)
    assert su.is_core_of(["/x/snowpea-core", "--port", "0"], {"SNOWPEA_HOME": str(home)}, home)
    assert not su.is_core_of(["python", "-m", "snowpea_core", "--home", str(other)], {}, home)
    assert not su.is_core_of(["sleep", "300", str(home)], {"SNOWPEA_HOME": str(home)}, home)


def test_the_entry_point_takes_the_command(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    from snowpea_core import __main__ as entry

    seen: dict[str, object] = {}

    def fake(home: Path, pid: int, port: int) -> su.Outcome:
        seen.update(home=home, pid=pid, port=port)
        return su.Outcome(su.EXIT_ANSWERING, "answers")

    monkeypatch.setattr(su, "stop_unresponsive", fake)
    code = entry.main(["--stop-unresponsive", "--home", "/tmp/h", "--pid", "12", "--port", "34"])
    assert code == su.EXIT_ANSWERING
    assert seen == {"home": Path("/tmp/h"), "pid": 12, "port": 34}
    assert "answers" in capsys.readouterr().out


async def test_the_advert_carries_the_launch_id_and_children_do_not_inherit_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from snowpea_core.server.app_server import Daemon

    monkeypatch.setenv("SNOWPEA_LAUNCH_ID", "ide-3f2a")
    daemon = Daemon(port=0, home=tmp_path)
    await daemon.start()
    try:
        advert = json.loads((tmp_path / "daemon.json").read_text())
        assert advert["launchId"] == "ide-3f2a"
        assert "SNOWPEA_LAUNCH_ID" not in os.environ
    finally:
        await daemon.stop()


async def test_a_malformed_launch_id_is_not_advertised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from snowpea_core.server.app_server import Daemon

    monkeypatch.setenv("SNOWPEA_LAUNCH_ID", "../../etc x")
    daemon = Daemon(port=0, home=tmp_path)
    await daemon.start()
    try:
        assert "launchId" not in json.loads((tmp_path / "daemon.json").read_text())
    finally:
        await daemon.stop()
