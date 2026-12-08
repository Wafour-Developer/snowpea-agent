"""Windows job objects from a field report (2026-12-08), on any OS with fakes.

"AssignProcessToJobObject failed (winerror 5)" was logged 150 times in a day,
tool trees were then stopped with taskkill, and 11 conhost and 3 cmd
processes lingered after terminals closed.  No Windows binary runs here.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from snowpea_core.exec import winproc
from snowpea_core.terminal import pty_win


class FakeApi:
    def __init__(self, *, flags: int | None = None) -> None:
        self.flags = flags
        self.assign_fails = True
        self.running = True

    def open_process(self, pid: int) -> int:
        return 1000 + pid

    def create_job(self) -> int:
        return 77

    def assign(self, job: int, process: int) -> None:
        if self.assign_fails:
            raise OSError(5, "AssignProcessToJobObject failed (winerror 5)")

    def is_running(self, process: int) -> bool:
        return self.running

    def active_processes(self, job: int) -> int:
        return 0

    def terminate_job(self, job: int, code: int = 1) -> bool:
        return True

    def close(self, handle: int) -> None:
        return None

    def own_job_flags(self) -> int | None:
        return self.flags


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    api = FakeApi()
    monkeypatch.setattr(winproc, "enabled", lambda: True)
    monkeypatch.setattr(winproc, "_API", api)
    monkeypatch.setattr(winproc, "_BREAKAWAY", None, raising=False)
    monkeypatch.setattr(winproc, "_UNASSIGNED", 0, raising=False)
    monkeypatch.setattr(winproc, "taskkill_tree", lambda pid: True)
    winproc._LIVE.clear()
    yield api
    winproc._LIVE.clear()


def test_a_refused_assignment_is_logged_once_and_not_for_an_ended_child(
    windows: FakeApi, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="snowpea.exec.winproc")
    windows.running = False
    for pid in (11, 12, 13):
        winproc.contain(pid)  # quick commands that ended before the assignment
    assert caplog.records == []
    windows.running = True
    for pid in (21, 22, 23, 24):
        tree = winproc.contain(pid)
        assert tree is not None and not tree.contained
    shown = [r for r in caplog.records if r.levelno >= logging.INFO]
    assert len(shown) == 1 and shown[0].levelno == logging.WARNING
    assert "said once" in shown[0].getMessage()


@pytest.mark.parametrize(
    ("flags", "breakaway"),
    [
        (None, False),  # not in a job
        (0x2000, False),  # a job that allows no breakaway
        (0x2000 | 0x800, True),  # breakaway allowed: children start outside it
        (0x2000 | 0x800 | 0x1000, False),  # silent breakaway: already outside
    ],
)
def test_children_break_away_from_a_daemon_job_that_allows_it(
    windows: FakeApi, flags: int | None, breakaway: bool
) -> None:
    windows.flags = flags
    got = winproc.spawn_kwargs()["creationflags"]
    assert bool(got & 0x01000000) is breakaway
    assert got & 0x08000000 and got & 0x00000200


class _Proc:
    def __init__(self, alive: bool) -> None:
        self.alive = alive
        self.closed = False

    def isalive(self) -> bool:
        return self.alive

    def close(self, force: bool = False) -> None:
        self.closed = True

    def terminate(self, force: bool = False) -> None:
        self.alive = False


@pytest.mark.parametrize(("contained", "alive", "ended"), [
    (False, True, [4242]),  # no job: the program's tree is ended by pid
    (True, True, []),  # in a job: closing the holder ends the tree already
    (False, False, []),  # the program already ended: nothing by pid
])
def test_an_uncontained_terminal_ends_the_programs_tree_on_close(
    monkeypatch: pytest.MonkeyPatch, contained: bool, alive: bool, ended: list[int]
) -> None:
    killed: list[int] = []
    monkeypatch.setattr(winproc, "taskkill_tree", lambda pid: killed.append(pid) or True)
    monkeypatch.setattr(pty_win, "_CONTAINED", contained, raising=False)
    pty: Any = pty_win.WinPty()
    pty._proc = _Proc(alive)
    pty.pid = 4242
    pty.close()
    assert killed == ended
    assert pty._proc.closed
