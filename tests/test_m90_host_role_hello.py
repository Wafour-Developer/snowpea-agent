"""M90 §7.3 (P3): ``system.hello {hostRole, launchNonce}`` is accepted and recorded.

The SDK passes both through for a browser process core launched (browser B2).
Core records the claim and the nonce; the granted role stays ``person`` until
the launcher (WP6) matches the nonce, so a claim alone never makes a host the
Jarvis or agents browser.  The nonce is a secret: a refused hello never echoes it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server import errors
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    CAPABILITIES,
    PENDING_CAPABILITIES,
    PROTOCOL_VERSION,
    HelloParams,
)
from snowpea_core.server.rpc import RpcConnection

NONCE = "Nonce_0123456789abcdefABCDEF-xyz"


async def _nothing(_obj: dict[str, Any]) -> None:
    return None


@pytest.fixture
def dispatcher(tmp_path: Path) -> Any:
    core = Core(settings=Settings(), paths=Paths.create(tmp_path / "home"), token="t")
    return build_dispatcher(core)


def _hello(**extra: Any) -> dict[str, Any]:
    params = {"token": "t", "clientVersion": "0.4.0", "protocolVersion": PROTOCOL_VERSION,
              "clientKind": "browser", "clientId": "snowpea-browser-jarvis"}
    params.update(extra)
    return {"method": "system.hello", "params": params}


def test_contract() -> None:
    assert {"hostRole", "launchNonce"} <= set(HelloParams.model_fields)
    # Honoured since WP6 (the launcher records the nonces it grants): advertised.
    assert "hostRole" not in PENDING_CAPABILITIES
    assert "hostRole" in CAPABILITIES


async def test_hello_records_role_and_nonce_but_grants_person(dispatcher: Any) -> None:
    conn = RpcConnection(_nothing)
    await dispatcher._invoke(conn, _hello(hostRole="jarvis", launchNonce=NONCE))
    assert conn.authenticated
    assert conn.host_role_requested == "jarvis"
    assert conn.launch_nonce == NONCE
    assert conn.host_role == "person"


async def test_a_browser_without_role_is_a_person_browser(dispatcher: Any) -> None:
    conn = RpcConnection(_nothing)
    await dispatcher._invoke(conn, _hello())
    assert conn.host_role_requested == "person"
    assert conn.launch_nonce is None
    assert conn.host_role == "person"


async def test_role_is_ignored_for_other_clients(dispatcher: Any) -> None:
    conn = RpcConnection(_nothing)
    await dispatcher._invoke(conn, _hello(clientKind="tui", clientId=None, hostRole="jarvis",
                                          launchNonce=NONCE))
    assert conn.host_role is None
    assert conn.host_role_requested is None
    assert conn.launch_nonce is None


@pytest.mark.parametrize("extra", [
    {"hostRole": "root"},
    {"hostRole": "jarvis", "launchNonce": "tooShort9"},
    {"hostRole": "jarvis", "launchNonce": "has spaces in it, 1234567890"},
    {"hostRole": "jarvis", "launchNonce": "x" * 129},
])
async def test_bad_values_are_refused_without_echoing_the_nonce(dispatcher: Any,
                                                                 extra: dict[str, Any]) -> None:
    conn = RpcConnection(_nothing)
    with pytest.raises(RpcError) as info:
        await dispatcher._invoke(conn, _hello(**extra))
    assert info.value.code == errors.INVALID_PARAMS
    assert not conn.authenticated
    nonce = extra.get("launchNonce")
    if nonce:
        assert nonce not in repr(info.value.data)
        assert nonce not in str(info.value)
