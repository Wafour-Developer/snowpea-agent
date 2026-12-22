"""A Google sign-in lists the models its own Code Assist account can use.

Code Assist has no listing endpoint; gemini-cli learns the account's models
from ``retrieveUserQuota`` (one bucket per model) and ``listExperiments``
(launch flags).  These tests pin that behaviour and the fallbacks.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from snowpea_core.providers import gemini_codeassist_transport as code_assist
from snowpea_core.providers import models as model_discovery


def _credentials(**overrides: Any) -> dict[str, Any]:
    credentials: dict[str, Any] = {
        "auth_method": "google_oauth",
        "access_token": "ya29.at",
        "refresh_token": "1//rt",
        "email": "user@example.com",
        "project_id": "proj-1",
        # Far in the future, so no refresh is attempted.
        "expires_at": 4_102_444_800,
    }
    credentials.update(overrides)
    return credentials


def _transport(
    buckets: list[dict[str, Any]],
    flags: list[dict[str, Any]] | None = None,
    *,
    quota_status: int = 200,
    seen: list[tuple[str, dict[str, Any]]] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit(":", 1)[-1]
        body = json.loads(request.content or b"{}")
        if seen is not None:
            seen.append((method, body))
        if method == "retrieveUserQuota":
            if quota_status != 200:
                return httpx.Response(quota_status, text="boom")
            return httpx.Response(200, json={"buckets": buckets})
        if method == "listExperiments":
            return httpx.Response(200, json={"flags": flags or []})
        return httpx.Response(404, text=f"unexpected {method}")

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def _clear() -> Any:
    model_discovery.cache_clear()
    yield
    model_discovery.cache_clear()


def _bucket(model: str) -> dict[str, Any]:
    return {"modelId": model, "remainingFraction": 1.0, "tokenType": "REQUESTS"}


def test_models_from_quota_newest_first_without_embeddings() -> None:
    quota = {
        "buckets": [
            _bucket("gemini-2.5-flash"),
            _bucket("gemini-2.5-pro"),
            _bucket("gemini-4-neon"),
            _bucket("gemini-embedding-001"),
            _bucket("gemini-2.5-pro"),
            {"remainingFraction": 1.0},
        ]
    }
    assert code_assist.models_from_quota(quota) == [
        "gemini-4-neon",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
    ]


def test_flags_rename_like_gemini_cli() -> None:
    quota = {
        "buckets": [
            _bucket("gemini-3-pro-preview"),
            _bucket("gemini-3.5-flash"),
            _bucket("gemini-3.1-flash-lite"),
        ]
    }
    # No flags: 3.5 Flash is served as 3 Flash on Code Assist.
    assert code_assist.models_from_quota(quota) == [
        "gemini-3.1-flash-lite",
        "gemini-3-flash",
        "gemini-3-pro-preview",
    ]
    flags = {
        code_assist.FLAG_GEMINI_3_1_PRO: True,
        code_assist.FLAG_LATEST_FLASH_GA: True,
        code_assist.FLAG_LATEST_FLASH_LITE_GA: True,
    }
    assert code_assist.models_from_quota(quota, flags) == [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-pro-preview",
    ]


def test_pro_no_access_drops_pro_models() -> None:
    quota = {"buckets": [_bucket("gemini-2.5-pro"), _bucket("gemini-2.5-flash")]}
    flags = {code_assist.FLAG_PRO_NO_ACCESS: True}
    assert code_assist.models_from_quota(quota, flags) == ["gemini-2.5-flash"]


def test_experiment_flags_reads_bool_flags_only() -> None:
    payload = {
        "flags": [
            {"flagId": 1, "boolValue": True},
            {"flagId": 2, "intValue": "5"},
            {"flagId": "x", "boolValue": True},
            "junk",
        ]
    }
    assert code_assist.experiment_flags(payload) == {1: True}


@pytest.mark.asyncio
async def test_catalog_asks_the_account_and_caches() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    transport = _transport(
        [_bucket("gemini-2.5-pro"), _bucket("gemini-4-neon")],
        [{"flagId": code_assist.FLAG_LATEST_FLASH_GA, "boolValue": True}],
        seen=seen,
    )
    ids, error = await model_discovery.codeassist_catalog_result(
        _credentials(), transport=transport
    )
    assert error is None
    assert ids == ["gemini-4-neon", "gemini-2.5-pro"]
    assert [method for method, _body in seen] == ["retrieveUserQuota", "listExperiments"]
    assert seen[0][1] == {"project": "proj-1"}
    assert seen[1][1]["metadata"]["duetProject"] == "proj-1"
    assert model_discovery.codeassist_live_models() == ids
    assert model_discovery.codeassist_default_model() == "gemini-4-neon"

    again, _ = await model_discovery.codeassist_catalog_result(_credentials(), transport=transport)
    assert again == ids
    assert len(seen) == 2  # served from the cache


@pytest.mark.asyncio
async def test_catalog_failure_is_reported_not_cached() -> None:
    ids, error = await model_discovery.codeassist_catalog_result(
        _credentials(), transport=_transport([], quota_status=500)
    )
    assert ids == []
    assert error and "500" in error
    assert model_discovery.codeassist_live_models() is None
    assert model_discovery.codeassist_default_model() == code_assist.DEFAULT_MODEL


@pytest.mark.asyncio
async def test_empty_buckets_fall_back() -> None:
    ids, error = await model_discovery.codeassist_catalog_result(
        _credentials(), transport=_transport([])
    )
    assert ids == []
    assert error and "no models" in error


@pytest.mark.asyncio
async def test_listing_without_a_session_is_an_error() -> None:
    ids, error = await model_discovery.codeassist_catalog_result({"auth_method": "google_oauth"})
    assert ids == []
    assert error == "no Google session to list with"


@pytest.mark.asyncio
async def test_resolve_models_is_live_for_a_google_login(tmp_path: Any) -> None:
    listing = await model_discovery.resolve_models(
        "gemini",
        auth_method="google_oauth",
        credentials=_credentials(),
        home=tmp_path,
        transport=_transport([_bucket("gemini-3.1-pro-preview"), _bucket("gemini-2.5-pro")]),
    )
    assert listing.source == model_discovery.SOURCE_LIVE
    assert listing.models == ["gemini-3.1-pro-preview", "gemini-2.5-pro"]
    assert "Google account" in listing.detail
    assert model_discovery.has_live_listing("gemini", "google_oauth")
    assert not model_discovery.has_live_listing("gemini", "google_adc")


@pytest.mark.asyncio
async def test_resolve_models_falls_back_to_curated(tmp_path: Any) -> None:
    listing = await model_discovery.resolve_models(
        "gemini",
        auth_method="google_oauth",
        credentials=_credentials(),
        home=tmp_path,
        transport=_transport([], quota_status=503),
    )
    assert listing.source == model_discovery.SOURCE_CURATED
    assert listing.models == list(code_assist.CODE_ASSIST_MODELS)
    assert listing.error


@pytest.mark.asyncio
async def test_live_list_decides_saved_models() -> None:
    # Before any answer the built-in list decides.
    assert not model_discovery.rejected_for_oauth("gemini", "google_oauth", "gemini-2.5-pro")
    await model_discovery.codeassist_catalog_result(
        _credentials(), transport=_transport([_bucket("gemini-4-neon")])
    )
    assert not model_discovery.rejected_for_oauth("gemini", "google_oauth", "gemini-4-neon")
    assert model_discovery.rejected_for_oauth("gemini", "google_oauth", "gemini-2.5-pro")
