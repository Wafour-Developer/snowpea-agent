"""An MCP server at http:// that redirects to https:// (field report 2026-12-08).

A user's ``.mcp.json`` pointed at ``http://grp…/mcp``, which answers 307 to the
https URL.  The redirect to the same host on https is followed once, and the
server is then reached over https only; any other redirect fails with the
location named.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest

from snowpea_core.tools import mcp_client, mcp_https


def _server(location: str, seen: list[tuple[str, str]]) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append((request.method, str(request.url)))
        if str(request.url).startswith(("http://grp.example.com", "https://grp.example.com/old")):
            return httpx2.Response(307, headers={"Location": location})
        if request.method != "POST":
            return httpx2.Response(405)
        body = json.loads(request.content)
        method = body.get("method")
        if method == "initialize":
            result = {
                "protocolVersion": body["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "grp", "version": "1"},
            }
        elif method == "tools/list":
            result = {"tools": []}
        else:
            return httpx2.Response(202)
        return httpx2.Response(
            200, json={"jsonrpc": "2.0", "id": body["id"], "result": result},
            headers={"content-type": "application/json"},
        )

    return httpx2.MockTransport(handler)


async def _start(
    url: str, location: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[mcp_client.McpServer, list[tuple[str, str]], Exception | None]:
    seen: list[tuple[str, str]] = []
    transport = _server(location, seen)
    monkeypatch.setattr(mcp_https, "default_transport", lambda: transport)
    # The SDK's own client, for the code before this fix.
    import mcp.shared._httpx_utils as httpx_utils

    plain = httpx_utils.create_mcp_http_client

    def sdk_factory(headers=None, timeout=None, auth=None):  # type: ignore[no-untyped-def]
        client = plain(headers=headers, timeout=timeout, auth=auth)
        client._transport = transport
        return client

    monkeypatch.setattr(httpx_utils, "create_mcp_http_client", sdk_factory)
    config = mcp_client.McpServerConfig(name="grp", url=url, source="global")
    server = mcp_client.McpServer(config, announce=False, home=tmp_path)
    error: Exception | None = None
    try:
        await server.start()
    except Exception as exc:  # noqa: BLE001 - the test inspects it
        error = exc
    return server, seen, error


@pytest.mark.parametrize(
    "location", ["https://grp.example.com/mcp", "https://grp.example.com:8443/mcp"]
)
async def test_http_to_https_on_the_same_host_is_followed_once_then_https_only(
    location: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, seen, error = await _start(
        "http://grp.example.com/mcp", location, tmp_path, monkeypatch)
    try:
        assert error is None, error
        assert server.state == "ready"
        plain_http = [url for _method, url in seen if url.startswith("http://")]
        assert len(plain_http) == 1, seen
        assert all(url.startswith(location) for _m, url in seen[1:]), seen
    finally:
        await server.close()


async def test_a_redirect_to_another_host_is_refused_with_the_url_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, seen, error = await _start(
        "http://grp.example.com/mcp", "https://evil.example.net/mcp", tmp_path, monkeypatch)
    try:
        assert error is not None
        assert "https://evil.example.net/mcp" in str(error)
        assert not any("evil.example.net" in url for _m, url in seen)
    finally:
        await server.close()


async def test_https_is_never_downgraded_to_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, seen, error = await _start(
        "https://grp.example.com/old", "http://grp.example.com/mcp", tmp_path, monkeypatch)
    try:
        assert error is not None
        assert not any(url.startswith("http://") for _m, url in seen)
    finally:
        await server.close()


def test_only_a_same_host_https_307_or_308_counts() -> None:
    url = httpx2.URL("http://grp.example.com/mcp")
    assert mcp_https.https_target(url, 307, "https://grp.example.com/mcp") is not None
    assert mcp_https.https_target(url, 308, "https://grp.example.com:8443/x") is not None
    assert mcp_https.https_target(url, 302, "https://grp.example.com/mcp") is None
    assert mcp_https.https_target(url, 307, "https://other.example.com/mcp") is None
    assert mcp_https.https_target(url, 307, "http://grp.example.com:81/mcp") is None
    assert mcp_https.https_target(
        httpx2.URL("https://grp.example.com/mcp"), 307, "https://grp.example.com/x") is None
