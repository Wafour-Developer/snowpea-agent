"""M90 WP25: the Jarvis vault (§9.6.2, §9.6.3, §9.6.7, §9.6.8).

Every test password is a Python literal here (never a shell string).  The
sentinel :data:`SENTINEL` is grepped after the flows across the snowpea home
(vault index, ledger, proposals, state.db, events), every log record, every
event a client received and the model's own requests: only the encrypted
``vault.enc`` may hold it, and only encrypted.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import stat
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import pytest_asyncio
from _support import connect, env_vars, make_daemon

from snowpea_core.gateway.fake import FakeAdapter
from snowpea_core.jarvis import proposals, vault, vault_capture
from snowpea_core.jarvis.vault import Vault, VaultError, normalize_origin
from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.server import protocol, rpc
from snowpea_core.server.errors import RpcError
from snowpea_core.server.person_gate import PERSON_METHODS
from snowpea_core.session.history import message_text

SENTINEL = "Sntl-Pw-7f3a9c!q"
TIMEOUT = 10.0
PERSON = "u1"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _Echo:
    """A model that echoes the first line of the last message (and records every request)."""

    vendor = "fake"
    model = "fake-1"
    seen: list[str] = []

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        _Echo.seen.extend(message_text(m) for m in messages)
        last = (message_text(messages[-1]).splitlines() or [""])[0]
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text=f"echo {last}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001
            self.lines.append(str(record.msg))
        if record.exc_info:
            self.lines.append(logging.Formatter().formatException(record.exc_info))


@pytest.fixture
def records() -> Iterator[_Records]:
    handler = _Records()
    root = logging.getLogger()
    old = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(old)


@pytest.fixture
def no_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vault, "_keyring", lambda: None)


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.store.get((service, account))

    def set_password(self, service: str, account: str, value: str) -> None:
        self.store[(service, account)] = value


def _settings(**vault_fields: Any) -> Any:
    from snowpea_core.config.settings import Settings

    settings = Settings()
    for key, value in vault_fields.items():
        setattr(settings.jarvis.vault, key, value)
    return settings


def _vault(home: Path, **fields: Any) -> Vault:
    settings = _settings(**fields)
    return Vault(home, settings=lambda: settings)


def sentinel_files(root: Path) -> list[str]:
    """Files under ``root`` whose bytes contain the sentinel (vault.enc never in plaintext)."""
    hits = []
    needle = SENTINEL.encode()
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            try:
                if needle in path.read_bytes():
                    hits.append(str(path))
            except OSError:
                continue
    return hits


def _person(kind: str = "tui", *, remote: bool = False, tunnel: bool = False,
            reauth: Any = None, unlocked: bool = False) -> Any:
    conn = SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0",
                           client_id=f"{kind}-1", surface_id=f"{kind}-s", locale=None,
                           via_tunnel=tunnel)
    if reauth is not None:
        async def check(password: Any) -> Any:
            return "ok" if password == reauth else "wrong"
        conn.remote_reauth = check
    conn.tunnel_unlocked = lambda: unlocked
    return conn


# ---------------------------------------------------------------------------
# contract
# ---------------------------------------------------------------------------


def test_contract_wire_gates_and_settings() -> None:
    assert "jarvisVault" in protocol.CAPABILITIES
    methods = ("list", "add", "replace", "update", "revoke", "uses", "fillStep")
    for name in methods:
        method = f"jarvis.vault.{name}"
        assert method in protocol.METHODS and method in protocol.IMPLEMENTED_METHODS
        assert method in PERSON_METHODS
    assert PERSON_METHODS["jarvis.vault.replace"] is True
    assert PERSON_METHODS["jarvis.vault.add"] is False  # the handler applies V3
    assert "jarvis.vault.code" not in protocol.METHODS  # codes: WP8 browser.login.code
    for event in ("jarvis.vault.changed",
                  "jarvis.credential.used"):
        assert event in protocol.EVENTS
    for kind in ("credential_confirm", "credential_request"):
        assert kind in protocol.ProposalKind.__args__  # type: ignore[attr-defined]
    # No result model carries a value field.
    for model in (protocol.JarvisCredential, protocol.JarvisVaultListResult,
                  protocol.JarvisVaultUse, protocol.JarvisCredentialUsedNotification):
        assert not {"password", "username", "value", "secret"} & set(model.model_fields)
    assert {"username", "password", "code", "reauth"} <= rpc.SECRET_PARAMS
    assert {"jarvis.vault.add", "jarvis.vault.replace"} <= rpc.NO_LOG_METHODS
    settings = _settings()
    assert settings.jarvis.vault.enabled is True
    assert settings.jarvis.vault.keyFileFallback is True
    assert settings.jarvis.vault.chatCapture is True
    assert settings.jarvis.vault.maxAttemptsPerDay == 5


def test_the_vault_is_a_secret_no_agent_reads(tmp_path: Path) -> None:
    from snowpea_core.jarvis import classify
    from snowpea_core.security import control_plane as cp

    entry = cp.entry_for(("jarvis", "vault", "vault.enc"))
    assert entry is not None and entry.level == "all" and cp.unallowable_read(entry)
    assert cp.entry_for(("jarvis", "vault", "key")).level == "all"
    assert classify._home_secret_name("vault.enc")
    assert classify._SNOWPEA_HOME_TEXT.search("cat ~/.snowpea/jarvis/vault/index.json")


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------


def test_files_are_private_and_hold_no_plaintext(tmp_path: Path, no_keychain: None) -> None:
    home = tmp_path / "home"
    v = _vault(home)
    row = v.add(origins=["https://GitHub.com/"], username="kimdev@example.com",
                password=SENTINEL, label="work")
    assert row["origins"] == ["https://github.com"]
    assert row["userHint"] == "ki***@example.com" and row["handle"] == "github-com"
    assert v.status().source == "file" and v.status().warning == vault.KEY_FILE_WARNING
    folder = home / "jarvis" / "vault"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    for name in ("vault.enc", "index.json", "key"):
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600, name
    assert sentinel_files(home) == []
    index = (folder / "index.json").read_text()
    assert "kimdev" not in index and "password" not in index
    # The fill path alone reads it back.
    assert v.reveal(row["handle"]) == ("kimdev@example.com", SENTINEL)
    # No public row has a value.
    assert SENTINEL not in json.dumps(v.list())


def test_the_master_key_lives_in_the_keychain(tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    ring = FakeKeyring()
    monkeypatch.setattr(vault, "_keyring", lambda: ring)
    home = tmp_path / "home"
    v = _vault(home)
    v.add(origins=["https://example.test"], username="u1", password=SENTINEL)
    assert v.status().source == "keyring" and v.status().warning is None
    assert not (home / "jarvis" / "vault" / "key").exists()
    [(service, account)] = list(ring.store)
    assert service == "snowpea" and account.startswith("jarvis-vault:")
    # A fresh process (new Vault object) reads the same key.
    assert _vault(home).reveal("example-test")[1] == SENTINEL


def test_without_keychain_and_fallback_off_nothing_is_stored(tmp_path: Path,
                                                             no_keychain: None) -> None:
    v = _vault(tmp_path / "home", keyFileFallback=False)
    with pytest.raises(VaultError) as info:
        v.add(origins=["https://example.test"], username="u1", password=SENTINEL)
    assert info.value.code == "vault_no_keychain"
    assert SENTINEL not in str(info.value)


def test_a_vault_moved_or_edited_does_not_decrypt(tmp_path: Path, no_keychain: None) -> None:
    import shutil

    home = tmp_path / "home"
    v = _vault(home)
    v.add(origins=["https://example.test"], username="u1", password=SENTINEL)
    other = tmp_path / "other"
    (other / "jarvis").mkdir(parents=True)
    shutil.copytree(home / "jarvis" / "vault", other / "jarvis" / "vault")
    with pytest.raises(VaultError) as info:
        _vault(other).reveal("example-test")  # same key file, another home: AAD differs
    assert info.value.code == "vault_decrypt_failed"
    # Editing the index to bind the record to another origin breaks it too.
    index_path = home / "jarvis" / "vault" / "index.json"
    data = json.loads(index_path.read_text())
    data["credentials"][0]["origins"] = ["https://evil.test"]
    index_path.write_text(json.dumps(data))
    with pytest.raises(VaultError) as info:
        _vault(home).reveal("example-test")
    assert info.value.code == "vault_decrypt_failed"


def test_origins_are_exact(tmp_path: Path, no_keychain: None) -> None:
    assert normalize_origin("https://example.com:443/") == "https://example.com"
    assert normalize_origin("https://example.com:8443") == "https://example.com:8443"
    assert normalize_origin("http://example.com") is None
    assert normalize_origin("https://user:pw@example.com") is None
    assert normalize_origin("https://bücher.example") == "https://xn--bcher-kva.example"
    # A Cyrillic "е" is a different host after IDNA.
    assert normalize_origin("https://еxample.com") != "https://example.com"
    v = _vault(tmp_path / "home")
    for bad in (["http://example.com"], ["https://*.example.com"], ["https://example.com/login"],
                [f"https://h{i}.example" for i in range(6)], []):
        with pytest.raises(VaultError):
            v.add(origins=bad, username="u", password=SENTINEL)


def test_lockout_and_rate_rules(tmp_path: Path, no_keychain: None) -> None:
    v = _vault(tmp_path / "home", maxAttemptsPerDay=3)
    row = v.add(origins=["https://example.test"], username="u1", password=SENTINEL)
    origin = "https://example.test"
    assert v.check_attempt(row["id"], origin, "task-a") is None
    v.record_attempt(row["id"], origin, "task-a")
    # Another task, same origin, within 10 minutes.
    assert "10 minutes" in (v.check_attempt(row["id"], origin, "task-b") or "")
    v.record_attempt(row["id"], origin, "task-a")
    assert "retried once" in (v.check_attempt(row["id"], origin, "task-a") or "")
    v.record_attempt(row["id"], "https://other.test", "task-c")
    assert "at most 3" in (v.check_attempt(row["id"], "https://x.test", "task-d") or "")
    # Two wrong passwords: suspect; a replace clears it.
    assert v.record_outcome(row["id"], "wrong_password")["state"] == "active"
    assert v.record_outcome(row["id"], "wrong_password")["state"] == "suspect"
    assert "suspect" in (v.usable(v.find(row["id"])) or "")
    assert v.replace(row["id"], password="new-" + SENTINEL)["state"] == "active"
    assert v.reveal(row["id"]) == ("u1", "new-" + SENTINEL)
    # A locked signal suspends at once.
    assert v.record_outcome(row["id"], "locked")["state"] == "suspect"
    # Expiry.
    v.update(row["id"], expires_at="2000-01-01T00:00:00Z")
    v.replace(row["id"], password=SENTINEL)
    assert "expired" in (v.usable(v.find(row["id"])) or "")


# ---------------------------------------------------------------------------
# RPC
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    started = await make_daemon(tmp_path / "home", {"memory": {"enabled": False}})
    try:
        yield started
    finally:
        await started.stop()


async def test_rpc_round_trip_never_returns_a_value(daemon: Any, records: _Records,
                                                    http: aiohttp.ClientSession) -> None:
    client = await connect(http, daemon)
    added = await client.ok("jarvis.vault.add", {
        "origins": ["https://example.test"], "username": "kim@example.test",
        "password": SENTINEL, "label": "Example", "confirmEachUse": True})
    cred = added["credential"]
    assert cred["userHint"] == "k***@example.test" and cred["confirmEachUse"] is True
    listed = await client.ok("jarvis.vault.list")
    assert [c["handle"] for c in listed["credentials"]] == ["example-test"]
    assert listed["keySource"] == "file" and listed["warning"]
    updated = await client.ok("jarvis.vault.update", {"id": cred["id"], "label": "Ex",
                                                      "allowSessions": "all"})
    assert updated["credential"]["allowSessions"] == "all"
    await client.ok("jarvis.vault.replace", {"id": cred["id"], "password": SENTINEL + "2"})
    # A bad call never echoes the password back.
    frame = await client.call("jarvis.vault.add", {"origins": "not-a-list-" * 0 + "x",
                                                   "username": 5, "password": SENTINEL})
    assert "error" in frame and SENTINEL not in json.dumps(frame)
    frame = await client.call("jarvis.vault.add", {"origins": ["http://example.test"],
                                                   "username": "u", "password": SENTINEL})
    assert frame["error"]["data"]["details"]["reason"] == "vault_bad_origin"
    assert SENTINEL not in json.dumps(frame)
    uses = await client.ok("jarvis.vault.uses", {"id": "example-test"})
    assert uses == {"uses": []}
    revoked = await client.ok("jarvis.vault.revoke", {"id": cred["id"]})
    assert revoked["credential"]["state"] == "revoked"
    assert (await client.ok("jarvis.vault.list"))["credentials"] == []
    await asyncio.sleep(0.1)
    actions = [n["params"]["action"] for n in client.notifications
               if n.get("method") == "jarvis.vault.changed"]
    assert actions[:4] == ["added", "updated", "replaced", "revoked"]
    home = daemon.core.paths.home
    ledger = (home / "jarvis" / "ledger.jsonl").read_text()
    assert [json.loads(line)["action"] for line in ledger.splitlines()
            if json.loads(line)["type"] == "vault"] == ["added", "updated", "replaced",
                                                         "revoked"]
    await client.stop()
    assert sentinel_files(home) == []
    assert not [line for line in records.lines if SENTINEL in line]
    assert SENTINEL not in json.dumps(client.notifications)


async def test_a_remote_web_login_adds_and_revokes_only_under_v3(daemon: Any) -> None:
    from snowpea_core.server import jarvis_vault_handlers as h

    core = daemon.core
    add = protocol.JarvisVaultAddParams(origins=["https://example.test"], username="u",
                                        password=SENTINEL)

    async def refused(coro: Any) -> str:
        with pytest.raises(RpcError) as info:
            await coro
        assert SENTINEL not in str(info.value)
        return str((info.value.data or {}).get("reason"))

    # No reauth.
    assert await refused(h.vault_add_handler(_person("web", remote=True, reauth="pw"), add, core)) \
        == "reauth_required"
    # Wrong reauth.
    wrong = add.model_copy(update={"reauth": "nope"})
    assert await refused(h.vault_add_handler(_person("web", remote=True, reauth="pw"), wrong,
                                       core)) == "reauth_failed"
    good = add.model_copy(update={"reauth": "pw"})
    # Through the tunnel without the unlock.
    assert await refused(h.vault_add_handler(_person("web", remote=True, reauth="pw", tunnel=True),
                                       good, core)) == "terminal_locked"
    # allowSessions is a local person's.
    widened = good.model_copy(update={"allowSessions": "all"})
    assert await refused(h.vault_add_handler(_person("web", remote=True, reauth="pw"), widened,
                                       core)) == "person_only"
    # The switch off.
    core.settings.jarvis.vault.remoteAdd = False
    assert await refused(h.vault_add_handler(_person("web", remote=True, reauth="pw"), good,
                                       core)) == "person_only"
    core.settings.jarvis.vault.remoteAdd = True
    row = (await h.vault_add_handler(_person("web", remote=True, reauth="pw", tunnel=True,
                                       unlocked=True), good, core)).credential
    # Update from remote: narrowing only.
    upd = protocol.JarvisVaultUpdateParams(id=row.id, confirmEachUse=True)
    assert (await h.vault_update_handler(_person("web", remote=True), upd, core)).credential \
        .confirmEachUse is True
    off = protocol.JarvisVaultUpdateParams(id=row.id, confirmEachUse=False)
    assert await refused(h.vault_update_handler(_person("web", remote=True), off, core)) \
        == "vault_remote_narrowing"
    allow = protocol.JarvisVaultUpdateParams(id=row.id, allowSessions=["/tmp/p"])
    assert await refused(h.vault_update_handler(_person("web", remote=True), allow, core)) \
        == "vault_remote_narrowing"
    # Revoke from remote needs reauth too.
    rev = protocol.JarvisVaultRevokeParams(id=row.id)
    assert await refused(h.vault_revoke_handler(_person("web", remote=True, reauth="pw"), rev,
                                          core)) == "reauth_required"
    rev = protocol.JarvisVaultRevokeParams(id=row.id, reauth="pw")
    assert (await h.vault_revoke_handler(_person("web", remote=True, reauth="pw"), rev, core)) \
        .credential.state == "revoked"


# ---------------------------------------------------------------------------
# chat capture
# ---------------------------------------------------------------------------


def test_the_scanner_finds_labelled_pairs_only() -> None:
    caught = [
        f"github 아이디 kimdev 비번 {SENTINEL}",
        f"아이디는 kimdev이고 비밀번호는 {SENTINEL}",
        f"id: kim@example.com pw: {SENTINEL}",
        f"ID/PW: kimdev / {SENTINEL} for naver",
        f"username kim password {SENTINEL} on github.com",
    ]
    for text in caught:
        [found] = vault_capture.scan(text)
        assert found.password == SENTINEL, text
        assert SENTINEL not in vault_capture.redact(text, [found])
    assert vault_capture.site_of(caught[0], vault_capture.scan(caught[0]))[1] == \
        "https://github.com"
    assert vault_capture.site_of(caught[4], vault_capture.scan(caught[4]))[1] == \
        "https://github.com"
    for text in ("my password is wrong and the user is confused", "비번은 뭐야? 아이디는 뭐였지",
                 "the id of the user and password please", "please reset my password"):
        assert vault_capture.scan(text) == [], text
    # Known misses (documented): an unlabelled pair is NOT captured.
    assert vault_capture.scan(f"my github login is kim / {SENTINEL}") == []


class Rig:
    def __init__(self, daemon: Any, adapter: FakeAdapter) -> None:
        self.daemon = daemon
        self.core = daemon.core
        self.adapter = adapter
        self.told: list[str] = []

    async def jarvis_on(self) -> Any:
        await self.core.jarvis.enable()
        session = self.core.jarvis.session()

        async def tell(text: str, **_: Any) -> bool:
            self.told.append(text)
            return True

        self.core.jarvis.deliver_wake = tell
        return session

    async def card(self, kind: str) -> Any:
        for _ in range(int(TIMEOUT / 0.02)):
            for request in self.core.approvals.list():
                if request.proposal is not None and request.proposal.kind == kind:
                    return request
            await asyncio.sleep(0.02)
        raise AssertionError(f"no {kind} card")

    async def settled(self, proposal_id: str, state: str) -> Any:
        for _ in range(int(TIMEOUT / 0.02)):
            record = proposals.desk_of(self.core.jarvis).book.get(proposal_id)
            if record is not None and record.state == state:
                return record
            await asyncio.sleep(0.02)
        raise AssertionError(f"{proposal_id} never became {state}")


@pytest_asyncio.fixture
async def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Rig]:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    _Echo.seen = []
    with env_vars(SNOWPEA_GATEWAY_FAKE="1"):
        FakeAdapter.instances.clear()
        daemon = await make_daemon(tmp_path / "home", {
            "memory": {"enabled": False},
            "jarvis": {"folder": str(tmp_path / "JarvisFolder")}})
        daemon.core.providers.get = lambda _p, _m: _Echo()
        await daemon.core.gateway.bind(
            "telegram", "tg_v", {"new_session": {"workdir": str(tmp_path), "mode": "auto"}},
            user_id=PERSON)
        try:
            yield Rig(daemon, FakeAdapter.instances["tg_v"])
        finally:
            await daemon.stop()
            FakeAdapter.instances.clear()


async def _idle(core: Any, session: Any) -> None:
    for _ in range(int(TIMEOUT / 0.02)):
        if not getattr(session, "turn_live", False):
            return
        await asyncio.sleep(0.02)


async def test_a_login_typed_to_jarvis_is_captured_before_the_model_and_saved_on_confirm(
        rig: Rig, records: _Records, http: aiohttp.ClientSession) -> None:
    jarvis = await rig.jarvis_on()
    client = await connect(http, rig.daemon)
    await client.ok("session.prompt", {
        "sessionId": jarvis.id,
        "text": f"save this: github 아이디 kimdev 비번 {SENTINEL}"})
    request = await rig.card("credential_confirm")
    card = request.proposal
    assert card.title == "Save the login for https://github.com as ki***?" or \
        card.title.startswith("https://github.com의 로그인을")
    assert request.personOnly is True and SENTINEL not in json.dumps(request.model_dump())
    await _idle(rig.core, jarvis)
    # The model read the note, never the value.
    assert _Echo.seen and not [m for m in _Echo.seen if SENTINEL in m]
    assert any("credential pending-" in m for m in _Echo.seen)
    assert any(vault_capture.MARK in m for m in _Echo.seen)
    # Only a person confirms; then it is in the vault.
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"))
    await rig.settled(card.id, "confirmed")
    v = vault.vault_of(rig.core)
    [row] = v.list()
    assert row["origins"] == ["https://github.com"] and row["userHint"] == "ki***"
    assert v.reveal(row["id"]) == ("kimdev", SENTINEL)
    assert vault_capture.slots_of(rig.core).ids() == []
    await client.stop()
    await asyncio.sleep(0.1)
    assert sentinel_files(rig.core.paths.home) == []
    assert not [line for line in records.lines if SENTINEL in line]
    assert SENTINEL not in json.dumps(client.notifications)


async def test_a_declined_capture_wipes_the_slot(rig: Rig, http: aiohttp.ClientSession) -> None:
    jarvis = await rig.jarvis_on()
    client = await connect(http, rig.daemon)
    await client.ok("session.prompt", {"sessionId": jarvis.id,
                                       "text": f"naver id: kim pw: {SENTINEL}"})
    request = await rig.card("credential_confirm")
    assert vault_capture.slots_of(rig.core).ids()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s",
                                     conn=_person("tui"))
    await rig.settled(request.proposal.id, "declined")
    assert vault_capture.slots_of(rig.core).ids() == []
    assert vault.vault_of(rig.core).list() == []
    await client.stop()


async def test_a_project_session_prompt_is_not_captured(rig: Rig, tmp_path: Path) -> None:
    from snowpea_core.agent.prompt_refs import prepare_prompt

    await rig.jarvis_on()
    project = tmp_path / "proj"
    project.mkdir()
    session = await rig.core.sessions.create(workdir=project)
    text = f"id: kim pw: {SENTINEL}"
    from snowpea_core.server.session_handlers import _accept_attachments

    prepared = prepare_prompt(rig.core, session, text, None, accept_wire=_accept_attachments)
    assert prepared.text == text  # a project agent's chat is the person's own business


async def test_a_messenger_login_is_deleted_on_telegram_and_warned_elsewhere(
        rig: Rig, records: _Records) -> None:
    await rig.jarvis_on()
    await rig.adapter.push(f"github id: kimdev pw: {SENTINEL}", channel_id=PERSON,
                           user_id=PERSON, message_id="m-1")
    await rig.card("credential_confirm")
    assert rig.adapter.deleted == [(PERSON, "m-1")]
    told = [t for t in rig.adapter.texts() if "took the login out" in t]
    assert told and "deleted your message" in told[0] and "may keep a copy" in told[0]
    # A platform whose bot cannot delete (Discord, Slack): the warning.
    rig.adapter.can_delete = False
    await rig.adapter.push(f"naver id: kim2 pw: {SENTINEL}x", channel_id=PERSON,
                           user_id=PERSON, message_id="m-2")
    for _ in range(200):
        told = [t for t in rig.adapter.texts() if "please delete" in t]
        if told:
            break
        await asyncio.sleep(0.02)
    assert told and "Telegram keeps your message" in told[0]
    jarvis = rig.core.jarvis.session()
    await asyncio.sleep(0.3)
    await _idle(rig.core, jarvis)
    assert not [m for m in _Echo.seen if SENTINEL in m]
    assert not [t for t in rig.adapter.texts() if SENTINEL in t]
    assert sentinel_files(rig.core.paths.home) == []
    assert not [line for line in records.lines if SENTINEL in line]


async def test_without_jarvis_running_a_messenger_login_is_removed_and_not_saved(
        rig: Rig) -> None:
    await rig.adapter.push(f"id: kim pw: {SENTINEL}", channel_id=PERSON, user_id=PERSON,
                           message_id="m-9")
    for _ in range(200):
        if [t for t in rig.adapter.texts() if "took the login out" in t]:
            break
        await asyncio.sleep(0.02)
    told = [t for t in rig.adapter.texts() if "took the login out" in t]
    assert told and "It was not saved." in told[0]
    assert vault_capture.slots_of(rig.core).ids() == []
    assert not [m for m in _Echo.seen if SENTINEL in m]


async def test_jarvis_tools_list_handles_never_values(rig: Rig, tmp_path: Path) -> None:
    from snowpea_core.tools.registry import ToolContext

    jarvis = await rig.jarvis_on()
    vault.vault_of(rig.core).add(origins=["https://example.test"], username="kimdev",
                                 password=SENTINEL)
    ctx = ToolContext(session=jarvis, core=rig.core, backend=None)  # type: ignore[arg-type]
    result = await jarvis.session_tools["credential_list"].run(ctx, {})
    assert result.ok and "example-test" in result.output and "ki***" in result.output
    assert SENTINEL not in result.output and "kimdev" not in result.output
    assert {"credential_request", "credential_confirm", "credential_report_leak"} <= set(
        jarvis.session_tools)
    leak = await jarvis.session_tools["credential_report_leak"].run(ctx, {"where": "msg 3"})
    assert leak.ok
    ledger = (rig.core.paths.home / "jarvis" / "ledger.jsonl").read_text()
    assert '"leak_reported"' in ledger and SENTINEL not in ledger


def test_the_messenger_adapters_can_delete_on_telegram_only() -> None:
    from snowpea_core.gateway import discord, slack, telegram

    assert hasattr(telegram.TelegramAdapter, "delete_message")
    assert not hasattr(discord.DiscordAdapter, "delete_message")
    assert not hasattr(slack.SlackAdapter, "delete_message")


def test_home_paths_are_not_leaked_by_errors(tmp_path: Path, no_keychain: None) -> None:
    v = _vault(tmp_path / "home")
    with pytest.raises(VaultError) as info:
        v.add(origins=["https://example.test"], username="", password=SENTINEL)
    assert SENTINEL not in str(info.value)
    assert os.sep + "home" not in str(info.value) or "required" in str(info.value)
