"""M90 §7.5 / §7.8.9: ``browser.profile.clear {sessionId}`` and ``jarvis.browser.clearProfile``.

A local person clears a session's own browser profile (or resets Jarvis's).
The key's process is stopped first; the folder goes only when no process holds
it, otherwise ``busy`` and core retries.  The browser is the fake module
executable of ``test_m90_agent_browser``; every process is ended through its
own handle.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import test_m90_agent_browser as base
from _support import Daemon, connect
from test_m90_agent_browser import (
    FakeChromium,
    _ctx,
    _gone,
    _service,
    write_fake,
    write_locator,
)

from snowpea_core import browser_agents
from snowpea_core.server import protocol
from snowpea_core.server.errors import RpcError
from snowpea_core.server.person_gate import PERSON_METHODS
from snowpea_core.server.settings_gate import kind_method_refusal
from snowpea_core.tools import browser

daemon = base.daemon
chromium = base.chromium


def test_contract() -> None:
    assert "browserProfileClear" in protocol.CAPABILITIES
    for method in ("browser.profile.clear", "jarvis.browser.clearProfile"):
        assert method in protocol.METHODS and method in protocol.IMPLEMENTED_METHODS
        assert PERSON_METHODS[method] is True  # a local person only


@pytest.mark.parametrize("kind", ["remote", "browser", "connector"])
@pytest.mark.parametrize("method", ["browser.profile.clear", "jarvis.browser.clearProfile"])
def test_only_a_local_person(kind: str, method: str) -> None:
    from snowpea_core.server.person_gate import method_refusal

    conn = SimpleNamespace(client_kind={"remote": "web", "browser": "browser",
                                        "connector": "gateway"}[kind],
                           authenticated=True, closed=False, remote_login=kind == "remote",
                           host_role="person" if kind == "browser" else None,
                           client_id="c", surface_id="s")
    with pytest.raises(RpcError):
        kind_method_refusal(method, {}, conn, None)
        method_refusal(method, conn)


async def _project_session(daemon: Daemon, http: aiohttp.ClientSession, tmp_path: Path) -> Any:
    client = await connect(http, daemon)
    workdir = tmp_path / "project"
    workdir.mkdir(exist_ok=True)
    created = await client.ok("session.create", {"workdir": str(workdir)})
    return client, daemon.core.sessions.get(created["sessionId"])


async def test_clear_stops_the_process_and_deletes_its_profile(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession, chromium: FakeChromium
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin"))
    client, session = await _project_session(daemon, http, tmp_path)
    assert (await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})).ok
    pid = _service(daemon).instance("agents", session.id).pid
    child = await daemon.core.sessions.create(workdir=session.workdir,
                                              parent_session_id=session.id, kind="subagent")
    # A sub-agent's id names its root's profile.
    answer = await client.ok("browser.profile.clear", {"sessionId": child.id})
    assert answer["key"] == session.id and answer["state"] == "cleared"
    assert await _gone(pid)
    assert not (home / "browser" / "sessions" / session.id).exists()
    again = await client.ok("browser.profile.clear", {"sessionId": session.id})
    assert again["state"] == "cleared"  # nothing left: still cleared
    frame = await client.call("browser.profile.clear", {"sessionId": "s-nobody"})
    assert frame["error"]["data"]["code"] == "not_found"


async def test_busy_while_another_process_holds_it_then_retried(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    home = daemon.core.paths.home
    client, session = await _project_session(daemon, http, tmp_path)
    profile = browser_agents.ensure_profile(home, "agents", session.id)
    lock = profile / "SingletonLock"
    lock.symlink_to(f"{socket.gethostname()}-{os.getpid()}")
    answer = await client.ok("browser.profile.clear", {"sessionId": session.id})
    assert answer["state"] == "busy" and answer["reason"]
    assert profile.is_dir() and lock.is_symlink()
    lock.unlink()  # the link this test made, by its exact path
    assert await _service(daemon).retry_clears() == [session.id]
    assert not (home / "browser" / "sessions" / session.id).exists()


async def test_a_jarvis_worker_session_is_pointed_to_the_jarvis_reset(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE

    client = await connect(http, daemon)
    worker = await daemon.core.sessions.create(workdir=tmp_path,
                                               origin_surface=TASK_WORKER_SURFACE)
    frame = await client.call("browser.profile.clear", {"sessionId": worker.id})
    assert frame["error"]["data"]["code"] == "invalid_params"


async def test_jarvis_reset_stops_it_and_deletes_exactly_its_profiles(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    home = daemon.core.paths.home
    write_locator(home, write_fake(tmp_path / "bin"))
    client = await connect(http, daemon)
    status = await client.ok("jarvis.browser.start")
    pid = status["pid"]
    parent = home / "jarvis" / "browser"
    browser_agents.ensure_chromium_profile(home)
    (parent / "logins.json").write_text('{"logins": [{"origin": "https://a.test"}]}',
                                        encoding="utf-8")
    keep = home / "jarvis" / "ledger-keep.txt"
    keep.write_text("keep", encoding="utf-8")
    answer = await client.ok("jarvis.browser.clearProfile")
    assert answer["key"] == "jarvis" and answer["state"] == "cleared"
    assert await _gone(pid)
    for name in ("profile", "chromium-profile", "logins.json"):
        assert not (parent / name).exists(), name
    assert keep.exists()
    assert (await client.ok("jarvis.browser.status"))["logins"] == []


async def test_jarvis_reset_is_busy_while_its_profile_is_held(
    daemon: Daemon, tmp_path: Path, http: aiohttp.ClientSession
) -> None:
    home = daemon.core.paths.home
    client = await connect(http, daemon)
    profile = browser_agents.ensure_profile(home, "jarvis", None)
    lock = profile / "SingletonLock"
    lock.symlink_to(f"{socket.gethostname()}-{os.getpid()}")
    answer = await client.ok("jarvis.browser.clearProfile")
    assert answer["state"] == "busy"
    assert profile.is_dir() and "@jarvis" in browser_agents._pending(home)
    lock.unlink()  # the link this test made
    assert await _service(daemon).retry_clears() == ["@jarvis"]
    assert not profile.exists()
