"""M69 / 1.84.0: explicit password auth on remote machines (machinePasswordAuth)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest
from _support import connect, make_daemon

from snowpea_core.cli.remote import RemoteSession, RemoteTarget
from snowpea_core.machines.manager import MachineManager
from snowpea_core.machines.registry import MachineRegistry
from snowpea_core.server import errors
from snowpea_core.server.protocol import CAPABILITIES, PROTOCOL_VERSION

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX ssh")


def test_protocol_bump_and_capability() -> None:
    assert PROTOCOL_VERSION == "1.86.0"
    assert "machinePasswordAuth" in CAPABILITIES
    assert "machinePassword" in CAPABILITIES


def test_registry_round_trip_old_and_password(tmp_path: Path) -> None:
    reg = MachineRegistry(tmp_path)
    reg.path.parent.mkdir(parents=True, exist_ok=True)
    reg.path.write_text(
        json.dumps(
            {
                "machines": [
                    {
                        "id": "11111111-1111-4111-8111-111111111111",
                        "label": "legacy",
                        "host": "old.box",
                        "autoConnect": False,
                    },
                    {
                        "id": "22222222-2222-4222-8222-222222222222",
                        "label": "pw",
                        "host": "pw.box",
                        "auth": "password",
                        "autoConnect": True,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    reg.load()
    legacy = reg.get("11111111-1111-4111-8111-111111111111")
    assert legacy is not None and legacy.auth == "key"
    pw = reg.get("22222222-2222-4222-8222-222222222222")
    assert pw is not None and pw.auth == "password"
    reg.save()
    saved = json.loads(reg.path.read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in saved["machines"]}
    assert "auth" not in by_id["11111111-1111-4111-8111-111111111111"]
    assert by_id["22222222-2222-4222-8222-222222222222"]["auth"] == "password"


def test_registry_unknown_auth_loads_as_key(tmp_path: Path) -> None:
    reg = MachineRegistry(tmp_path)
    reg.path.parent.mkdir(parents=True, exist_ok=True)
    reg.path.write_text(
        json.dumps(
            {
                "machines": [
                    {
                        "id": "33333333-3333-4333-8333-333333333333",
                        "label": "x",
                        "host": "h",
                        "auth": "oauth",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    reg.load()
    rec = reg.get("33333333-3333-4333-8333-333333333333")
    assert rec is not None and rec.auth == "key"


@posix_only
def test_password_ssh_argv_skips_identity_and_sets_options(tmp_path: Path) -> None:
    reg = MachineRegistry(tmp_path)
    rec = reg.add(
        "me@box",
        label="box",
        key_path=None,
        pasted_key=None,
        remote_cwd=None,
        auto_connect=False,
        auth="password",
    )
    session = RemoteSession(
        RemoteTarget(host="box", user="me"),
        local_protocol=PROTOCOL_VERSION,
        confirm=lambda _q: True,
    )
    session._options = [
        "UserKnownHostsFile=/tmp/kh",
        *reg.ssh_identity(rec),
        "NumberOfPasswordPrompts=1",
    ]
    session._ssh_extra = list(reg.ssh_extra_args(rec))
    argv = session.ssh_argv()
    assert "-i" not in argv
    assert "IdentitiesOnly=yes" not in argv
    assert "PubkeyAuthentication=no" in argv
    assert "PreferredAuthentications=keyboard-interactive,password" in argv
    assert "NumberOfPasswordPrompts=1" in argv


@pytest.mark.asyncio
async def test_add_rejects_password_with_key(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        async with aiohttp.ClientSession() as http:
            client = await connect(http, daemon)
            key = tmp_path / "k"
            key.write_text("k\n", encoding="utf-8")
            frame = await client.call(
                "machine.add",
                {
                    "target": "me@box",
                    "auth": "password",
                    "keyPath": str(key),
                },
            )
            assert frame.get("error") is not None
            assert frame["error"]["data"]["code"] == errors.INVALID_PARAMS
            assert frame["error"]["data"]["details"]["field"] == "keyPath"
            await client.stop()
    finally:
        await daemon.stop()


@pytest.mark.asyncio
async def test_password_machine_skips_non_interactive_connect(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        manager = MachineManager(daemon.core)
        manager.bind_loop(asyncio.get_running_loop())
        daemon.core.machines = manager
        rec = manager.registry.add(
            "me@box",
            label="box",
            key_path=None,
            pasted_key=None,
            remote_cwd=None,
            auto_connect=True,
            auth="password",
        )
        manager.connect(rec.id, interactive=False)
        await asyncio.sleep(0.2)
        row = next(r for r in manager.rows() if r.id == rec.id)
        assert row.status == "off"
    finally:
        await daemon.stop()


@pytest.mark.asyncio
async def test_update_key_machine_to_password_clears_key(tmp_path: Path) -> None:
    daemon = await make_daemon(tmp_path / "home")
    try:
        async with aiohttp.ClientSession() as http:
            client = await connect(http, daemon)
            key = tmp_path / "id_test"
            key.write_text("k\n", encoding="utf-8")
            key.chmod(0o600)
            added = await client.call(
                "machine.add", {"target": "me@box", "label": "box", "keyPath": str(key)}
            )
            assert added.get("error") is None, added
            mid = added["result"]["id"]
            assert added["result"]["keyPath"]
            frame = await client.call("machine.update", {"id": mid, "auth": "password"})
            assert frame.get("error") is None, frame
            assert frame["result"]["auth"] == "password"
            assert frame["result"]["keyPath"] is None
            await client.stop()
    finally:
        await daemon.stop()


def test_win32_hides_machine_password_auth_capability() -> None:
    from snowpea_core.server.transport_ws import _advertised_capabilities

    with patch.object(sys, "platform", "win32"):
        assert "machinePasswordAuth" not in _advertised_capabilities()
    if sys.platform != "win32":
        assert "machinePasswordAuth" in _advertised_capabilities()


_KEY_B64 = "AAAAC3NzaC1lZDI1NTE5AAAAIHmKbW0o2A1pQ4FoBvUQJnVIg7E8M2nR2PzJfWq0QUpN"

_ASK_COUNT_BLOCK = r'''
def _maybe_askpass():
    if "-G" in argv or "-O" in argv:
        return True
    if "-L" in argv:
        return True
    if "BatchMode=yes" in argv:
        if argv[-2:] == ["sh", "-s"]:
            sys.stderr.write("me@box: Permission denied (publickey).\\n")
            sys.exit(255)
        return True
    ask = os.environ.get("SSH_ASKPASS")
    if not ask or argv[-2:] != ["sh", "-s"]:
        return True
    prompt = "me@box.example.com's password:"
    done = subprocess.run([ask, prompt], capture_output=True, text=True, env=os.environ)
    path = os.environ.get("FAKE_SSH_ASK_COUNT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("ask\\n")
    secret = (done.stdout or "").strip()
    if secret != os.environ.get("FAKE_SSH_EXPECT", "s3cret"):
        sys.stderr.write("me@box: Permission denied (publickey,password).\\n")
        sys.exit(255)
    return True
'''

_ASK_COUNT_SSH = (
    """\
import asyncio, os, subprocess, sys
argv = sys.argv[1:]
"""
    + _ASK_COUNT_BLOCK
    + """
if "-G" in argv:
    print("user me")
    print("hostname box.example.com")
    print("port 22")
    print("userknownhostsfile " + os.environ["FAKE_KNOWN_HOSTS"])
    print("globalknownhostsfile /nonexistent/ssh_known_hosts")
    sys.exit(0)
if "-O" in argv:
    sys.exit(0)
if "-L" in argv:
    if "StrictHostKeyChecking=yes" not in argv:
        sys.exit(77)
    spec = argv[argv.index("-L") + 1].split(":")
    local, rport = spec[1], spec[3]
    async def pipe(r, w):
        try:
            while data := await r.read(65536):
                w.write(data); await w.drain()
        finally:
            w.close()
    async def handle(r, w):
        ur, uw = await asyncio.open_connection("127.0.0.1", int(rport))
        await asyncio.gather(pipe(r, uw), pipe(ur, w))
    async def main():
        server = await asyncio.start_server(handle, "127.0.0.1", int(local))
        async with server:
            await server.serve_forever()
    asyncio.run(main())
    sys.exit(0)
if "StrictHostKeyChecking=yes" not in argv:
    sys.exit(77)
if not _maybe_askpass():
    sys.exit(255)
if os.environ.get("FAKE_REMOTE_ADVERT"):
    import json
    advert = json.loads(os.environ["FAKE_REMOTE_ADVERT"])
    print(f"SNOWPEA_ADVERT {json.dumps(advert)}\\nSNOWPEA_CWD /home/me\\n", end="")
    sys.exit(0)
env = dict(os.environ, HOME=os.environ["FAKE_REMOTE_HOME"])
env.pop("SNOWPEA_HOME", None)
sys.exit(subprocess.run(["sh", "-s"], env=env).returncode)
"""
)

_FAKE_KEYSCAN = f"""\
import sys
print("box.example.com ssh-ed25519 {_KEY_B64}")
"""

_FAKE_KEYGEN = """\
import sys
argv = sys.argv[1:]
wanted = argv[argv.index("-F") + 1]
path = argv[argv.index("-f") + 1]
try:
    hit = any(line.split()[0] == wanted for line in open(path) if line.strip())
except OSError:
    hit = False
if hit:
    print("# Host found")
sys.exit(0 if hit else 1)
"""


def _write_fake_ssh_tools(bin_dir: Path) -> None:
    for name, body in (
        ("ssh", _ASK_COUNT_SSH),
        ("ssh-keyscan", _FAKE_KEYSCAN),
        ("ssh-keygen", _FAKE_KEYGEN),
    ):
        script = bin_dir / name
        script.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
        script.chmod(0o755)


@posix_only
@pytest.mark.asyncio
async def test_single_password_ask_per_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote_home = tmp_path / "remote-home"
    remote_home.mkdir()
    remote_daemon = await make_daemon(remote_home)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_ssh_tools(bin_dir)
    count_path = tmp_path / "ask.count"
    local_home = tmp_path / "local-home"
    local_home.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_REMOTE_HOME", str(remote_home))
    monkeypatch.setenv("FAKE_KNOWN_HOSTS", str(tmp_path / "known_hosts"))
    monkeypatch.setenv("FAKE_SSH_ASK_COUNT", str(count_path))
    monkeypatch.setenv("FAKE_SSH_EXPECT", "s3cret")
    monkeypatch.setenv("FAKE_TUNNEL_PID", str(tmp_path / "tunnel.pid"))
    monkeypatch.setenv("HOME", str(local_home))
    advert = {
        "port": remote_daemon.port,
        "token": remote_daemon.token,
        "version": "0.0.0",
        "protocolVersion": PROTOCOL_VERSION,
    }
    monkeypatch.setenv("FAKE_REMOTE_ADVERT", json.dumps(advert))
    daemon = await make_daemon(tmp_path / "local")
    manager = MachineManager(daemon.core, ssh=str(bin_dir / "ssh"))
    manager.bind_loop(asyncio.get_running_loop())
    daemon.core.machines = manager
    try:
        rec = manager.registry.add(
            "me@box",
            label="box",
            key_path=None,
            pasted_key=None,
            remote_cwd=None,
            auto_connect=False,
            auth="password",
        )
        mid = rec.id
        async with aiohttp.ClientSession() as http:
            client = await connect(http, daemon)
            await client.ok("machine.connect", {"id": mid})
            for _ in range(100):
                listed = await client.ok("machine.list")
                row = next(m for m in listed["machines"] if m["id"] == mid)
                ask = row.get("ask") or {}
                if ask.get("kind") == "hostKey":
                    await client.ok(
                        "machine.answer",
                        {"id": mid, "askId": ask["id"], "answer": True},
                    )
                elif ask.get("kind") == "password":
                    await client.ok(
                        "machine.answer",
                        {
                            "id": mid,
                            "askId": ask["id"],
                            "answer": True,
                            "secret": "s3cret",
                        },
                    )
                elif row.get("status") == "connected":
                    break
                await asyncio.sleep(0.05)
            else:
                pytest.fail("did not connect")
            assert count_path.read_text(encoding="utf-8").strip().count("ask") == 1
            await client.stop()
    finally:
        manager.disconnect(mid)
        await remote_daemon.stop()
        await daemon.stop()


def test_schema_has_auth_fields() -> None:
    from snowpea_core.server.protocol import MachineAddParams, MachineRow, MachineUpdateParams

    assert MachineRow.model_fields["auth"].default == "key"
    assert MachineAddParams.model_fields["auth"].default == "key"
    assert MachineUpdateParams.model_fields["auth"].default is None