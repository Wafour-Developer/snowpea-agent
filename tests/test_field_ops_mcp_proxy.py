"""The MCP http client keeps the person's proxy settings (regression of 6f8f1ed6).

``client_factory`` once passed ``transport=HttpsUpgrade(...)`` to the client, and
httpx drops ``HTTP(S)_PROXY`` / ``ALL_PROXY`` / ``NO_PROXY`` whenever a transport
is given.  Every http/sse MCP server then bypassed the proxy.
"""

from __future__ import annotations

import httpx2
import pytest

from snowpea_core.tools import mcp_https

PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
              "http_proxy", "https_proxy", "all_proxy", "no_proxy")


def _client(monkeypatch: pytest.MonkeyPatch, **env: str) -> httpx2.AsyncClient:
    for var in PROXY_VARS:
        monkeypatch.delenv(var, raising=False)
    for var, value in env.items():
        monkeypatch.setenv(var, value)
    return mcp_https.client_factory("proxied")()


def _route(client: httpx2.AsyncClient, url: str) -> tuple[bool, bool]:
    """``(upgrade wrapper is used, the transport under it goes through a proxy)``."""
    transport = client._transport_for_url(httpx2.URL(url))
    inner = getattr(transport, "inner", None)
    proxied = "Proxy" in type(inner._pool).__name__  # type: ignore[union-attr]
    return isinstance(transport, mcp_https.HttpsUpgrade), proxied


def test_env_proxy_is_used_and_still_upgraded(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch, HTTP_PROXY="http://proxy.local:3128",
                     HTTPS_PROXY="http://proxy.local:3128")
    assert _route(client, "http://mcp.example.com/mcp") == (True, True)
    assert _route(client, "https://mcp.example.com/mcp") == (True, True)


def test_no_proxy_bypasses_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch, ALL_PROXY="http://proxy.local:3128",
                     NO_PROXY="internal.example.com")
    assert _route(client, "http://internal.example.com/mcp") == (True, False)
    assert _route(client, "http://mcp.example.com/mcp") == (True, True)


def test_without_env_proxy_the_connection_is_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch)
    assert _route(client, "http://mcp.example.com/mcp") == (True, False)
