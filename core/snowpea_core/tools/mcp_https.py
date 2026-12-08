"""An ``http://`` MCP endpoint whose server moved it to ``https://`` (field fix 2026-12-08).

A user's ``.mcp.json`` named ``http://grp.example.com/mcp``; the server answers
every request with a 307 to ``https://grp.example.com/mcp``.  The MCP SDK follows
that redirect itself only between default ports, and even then it sends every
request (headers, bearer token, body) over plain http first.

:class:`HttpsUpgrade` is the transport under the MCP client.  The first time a
request to ``http://<host>`` is answered 307/308 with ``https://<same host>``,
it repeats that request there once and from then on sends every request for
that endpoint straight to ``https``.  It never follows a redirect to another
host and never one from ``https`` down to ``http``: those reach the SDK as they
are, which refuses them with an error naming the location
(``Redirect to … not followed; use that URL as the endpoint …``).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx2

log = logging.getLogger("snowpea.mcp")

#: Redirect statuses that keep the method and body (a POST stays a POST).
KEEP_METHOD = (307, 308)


def https_target(request_url: httpx2.URL, status: int, location: str | None) -> httpx2.URL | None:
    """Where an http request's redirect may be followed: the same host on https, else ``None``."""
    if status not in KEEP_METHOD or not location or request_url.scheme != "http":
        return None
    try:
        target = request_url.join(location)
    except Exception:  # noqa: BLE001 - a malformed Location is simply not followed
        return None
    if target.scheme != "https" or target.host != request_url.host or not target.host:
        return None
    if target.userinfo and target.userinfo != request_url.userinfo:
        return None
    return target


def default_transport() -> httpx2.AsyncBaseTransport | None:
    """A transport to put under :class:`HttpsUpgrade` instead of the client's own (a test seam).

    ``None`` keeps the transports the client builds itself.  Those honour
    ``HTTP(S)_PROXY`` / ``ALL_PROXY`` / ``NO_PROXY``, which an explicit
    ``transport=`` argument would switch off.
    """
    return None


class HttpsUpgrade(httpx2.AsyncBaseTransport):
    """Follow one http->https redirect of the same host, then go to https directly."""

    def __init__(self, name: str, inner: httpx2.AsyncBaseTransport | None = None) -> None:
        self.name = name
        self.inner = inner or httpx2.AsyncHTTPTransport()
        #: ``(host, http path) -> https URL`` learned from a redirect.
        self.moved: dict[tuple[str, str], httpx2.URL] = {}

    def _moved_to(self, url: httpx2.URL) -> httpx2.URL | None:
        if url.scheme != "http":
            return None
        target = self.moved.get((url.host, url.path))
        if target is None:
            return None
        return url.copy_with(scheme="https", port=target.port, path=target.path)

    async def _resend(self, request: httpx2.Request, url: httpx2.URL) -> httpx2.Response:
        body = await request.aread()
        headers = [(k, v) for k, v in request.headers.multi_items() if k.lower() != "host"]
        again = httpx2.Request(
            request.method, url, headers=headers, content=body, extensions=request.extensions
        )
        return await self.inner.handle_async_request(again)

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        known = self._moved_to(request.url)
        if known is not None:
            return await self._resend(request, known)
        response = await self.inner.handle_async_request(request)
        target = https_target(request.url, response.status_code, response.headers.get("location"))
        if target is None:
            return response
        await response.aclose()
        first = not self.moved
        self.moved[(request.url.host, request.url.path)] = target
        clean = target.copy_with(query=None, fragment=None, userinfo=b"")
        if first:
            log.warning(
                "mcp server %s: %s moved to %s; using https. Change its url in .mcp.json to %s",
                self.name, request.url.copy_with(query=None, fragment=None, userinfo=b""),
                clean, clean,
            )
        # Once: whatever this answers (another redirect included) goes up as it is.
        return await self._resend(request, target)

    async def aclose(self) -> None:
        await self.inner.aclose()


def client_factory(name: str) -> Any:
    """An MCP ``httpx_client_factory`` whose clients use :class:`HttpsUpgrade`."""
    from mcp.shared._httpx_utils import MCP_DEFAULT_SSE_READ_TIMEOUT, MCP_DEFAULT_TIMEOUT

    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
    ) -> httpx2.AsyncClient:
        kwargs: dict[str, Any] = {
            "timeout": timeout
            or httpx2.Timeout(MCP_DEFAULT_TIMEOUT, read=MCP_DEFAULT_SSE_READ_TIMEOUT),
        }
        base = default_transport()
        if base is not None:
            kwargs["transport"] = base
        if headers is not None:
            kwargs["headers"] = headers
        if auth is not None:
            kwargs["auth"] = auth
        client = httpx2.AsyncClient(**kwargs)
        # Wrap what the client built (its default transport and one per env proxy
        # mount; ``None`` mounts are NO_PROXY hosts and use the default transport).
        client._transport = HttpsUpgrade(name, client._transport)
        for pattern, mounted in client._mounts.items():
            if mounted is not None:
                client._mounts[pattern] = HttpsUpgrade(name, mounted)
        return client

    return factory


__all__ = ["KEEP_METHOD", "HttpsUpgrade", "client_factory", "https_target"]
