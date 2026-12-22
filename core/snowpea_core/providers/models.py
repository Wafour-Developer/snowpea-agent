"""Model discovery — one answer to "what can this account actually run?".

:func:`resolve_models` is that answer, and every surface uses it: the setup
wizard, ``provider.models``, ``snowpea provider models``, ``/model`` and the
TUI picker.  It tries four rungs in order and reports which one replied, so a
fallback can never pass for the vendor's own catalog:

1. **live** — the endpoint that *this account* reaches.  ``/v1/models`` for the
   OpenAI-compatible vendors, ``/v1beta/models`` for a Gemini API key,
   Anthropic's ``/v1/models``, Ollama's ``/api/tags`` for a local server with no
   OpenAI-compatible listing, and the Codex backend's per-account catalog for a
   ChatGPT subscription.  Google Code Assist is the one backend that publishes
   nothing (confirmed against google-gemini/gemini-cli, whose
   ``packages/core/src/code_assist`` holds static constants).
2. **settings** — ``providers.<vendor>.models``, or ``.oauth_models`` for an
   OAuth account, for a server whose listing lies or an account with early
   access to something unadvertised.
3. **cache** — the last good listing, under
   ``<SNOWPEA_HOME>/cache/models-<vendor>-<auth>.json``.
4. **curated** — the preset's hand-kept list merged with the public models.dev
   catalog, so a model released after this build still reaches the picker.

A preset's ``default_model`` is only a guess.  For ``local`` it is the
placeholder ``local-model``, which no vLLM / Ollama / LM Studio server
recognises, so sending it produces ``HTTP 404: The model 'local-model' does not
exist`` — which is why discovery exists at all.

Live answers are also cached in-process for :data:`CACHE_TTL_SEC` per
``(vendor, base_url)`` so the wizard, ``/model`` and the lazy auto-pick share
one round trip.  The structure is ported from hermes-agent (MIT):
``hermes_cli/codex_models.py`` and ``hermes_cli/models.py``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx

from snowpea_core.providers import replay
from snowpea_core.providers.base import ProviderError
from snowpea_core.providers.presets import PRESETS_BY_VENDOR, VendorPreset

log = logging.getLogger("snowpea.providers.models")

#: Model ids that mean "nobody chose one yet" — never send these to a server.
PLACEHOLDER_MODELS: frozenset[str] = frozenset({"", "local-model", "default", "unset"})

#: Discovery must never stall a prompt: five seconds, then give up.
LIST_TIMEOUT = 5.0

#: How long one ``(vendor, base_url)`` answer stays fresh.
CACHE_TTL_SEC = 600.0

ANTHROPIC_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
#: Pages of ``/v1/models`` followed at most (the API answers newest first).
ANTHROPIC_MAX_PAGES = 20

#: ``(vendor, base_url)`` -> ``(expires_at, model_ids)``.
_CACHE: dict[tuple[str, str], tuple[float, list[str]]] = {}
#: ``base_url -> {model: takes images}``, as the server's own listing said.
_LISTED_VISION: dict[str, dict[str, bool]] = {}


def vision_from_listing(row: Any) -> bool | None:
    """What one model-listing entry says about image input; ``None`` = it says nothing.

    The documented shapes: ``input_modalities`` (the Codex backend's model
    list), ``architecture.input_modalities`` (OpenRouter ``/models``),
    ``modalities.input`` (the models.dev card shape, which some gateways copy),
    ``modalities.vision`` (llama.cpp ``/props``), a ``capabilities`` list
    (Ollama ``/api/show``) or object, LM Studio's ``type: "vlm"``
    (``/api/v0/models``), Moonshot's ``supports_image_in``, and
    ``supports_vision`` / ``supports_image_input`` flags.
    """
    if not isinstance(row, dict):
        return None
    architecture = row.get("architecture")
    modalities = row.get("modalities")
    if isinstance(modalities, dict) and isinstance(modalities.get("vision"), bool):
        return bool(modalities["vision"])
    for inputs in (
        row.get("input_modalities"),
        architecture.get("input_modalities") if isinstance(architecture, dict) else None,
        modalities.get("input") if isinstance(modalities, dict) else modalities,
    ):
        if isinstance(inputs, list):
            return any(str(kind).lower() == "image" for kind in inputs)
    capabilities = row.get("capabilities")
    if isinstance(capabilities, list):
        return any(str(kind).lower() == "vision" for kind in capabilities)
    if isinstance(capabilities, dict):
        for key in ("vision", "image_input"):
            value = capabilities.get(key)
            if isinstance(value, dict):
                value = value.get("supported")
            if isinstance(value, bool):
                return value
    for key in ("supports_vision", "supports_image_input", "supports_image_in"):
        if isinstance(row.get(key), bool):
            return bool(row[key])
    kind = row.get("type")
    if kind in ("vlm", "llm"):
        return kind == "vlm"
    return None


def note_listed_vision(base_url: str, model: str, vision: bool | None) -> None:
    """Record one model's answer from a metadata probe (context-window discovery)."""
    if vision is not None and model:
        _LISTED_VISION.setdefault(base_url.rstrip("/"), {})[model] = vision


def _remember_listed_vision(base_url: str, rows: Sequence[Any], id_key: str = "id") -> None:
    """Keep what a live listing said about image input, per model id."""
    answers: dict[str, bool] = {}
    for row in rows:
        vision = vision_from_listing(row)
        name = str(row.get(id_key) or "").strip() if isinstance(row, dict) else ""
        if name and vision is not None:
            answers[name] = vision
    _LISTED_VISION.setdefault(base_url.rstrip("/"), {}).update(answers)


def listed_vision(base_url: str | None) -> dict[str, bool]:
    """``{model: takes images}`` from the newest live listing of ``base_url``."""
    return dict(_LISTED_VISION.get((base_url or "").rstrip("/"), {}))


#: Auth methods that reach a vendor's OAuth backend rather than its public API.
OAUTH_METHODS: frozenset[str] = frozenset({"chatgpt", "google_oauth", "google_adc"})


def oauth_models(vendor: str, auth_method: str | None) -> list[str] | None:
    """The static list an OAuth account must use, or ``None`` to go and ask.

    A ChatGPT or Google sign-in does not reach the vendor's ordinary API.  The
    Codex backend has its own per-account list (:func:`codex_catalog`), and
    this is only its fallback; Code Assist answers for the *project*, not the
    account, so its declared set is all there is.
    """
    method = (auth_method or "").strip()
    if vendor == "openai" and method == "chatgpt":
        from snowpea_core.providers.codex_transport import CODEX_MODELS

        return list(CODEX_MODELS)
    if vendor == "gemini" and method == "google_oauth":
        from snowpea_core.providers.gemini_codeassist_transport import CODE_ASSIST_MODELS

        return list(CODE_ASSIST_MODELS)
    return None


def is_placeholder(model: str | None) -> bool:
    """True when ``model`` is a stand-in rather than a real model id."""
    return (model or "").strip().lower() in PLACEHOLDER_MODELS


def cache_clear() -> None:
    """Drop every cached listing (tests, and ``/model --refresh``)."""
    _CACHE.clear()
    _LISTED_VISION.clear()
    _CODEX_LIVE.clear()
    _CODEX_INFO.clear()
    _CODEASSIST_LIVE.clear()


def cache_get(vendor: str, base_url: str) -> list[str] | None:
    entry = _CACHE.get((vendor, base_url))
    if entry is None:
        return None
    expires_at, ids = entry
    if expires_at < time.monotonic():
        _CACHE.pop((vendor, base_url), None)
        return None
    return list(ids)


def cache_put(vendor: str, base_url: str, ids: list[str]) -> None:
    _CACHE[(vendor, base_url)] = (time.monotonic() + CACHE_TTL_SEC, list(ids))


# ---------------------------------------------------------------------------
# listing
# ---------------------------------------------------------------------------


async def list_models(
    preset: VendorPreset,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: float = LIST_TIMEOUT,
    refresh: bool = False,
    transport: Any = None,
    strict: bool = False,
) -> list[str]:
    """Model ids ``preset``'s endpoint offers, newest cache first.

    Raises :class:`ProviderError` (``internal``) when the server cannot be
    reached; callers that can carry on without a list catch it.

    ``strict`` stops the Anthropic path from quietly substituting the preset's
    static list for an endpoint that did not answer.  :func:`resolve_models`
    passes it so that a fallback is reported as a fallback — the static list is
    its own (curated) rung, and mislabelling it ``live`` is how a user ends up
    trusting a catalog nobody served.
    """
    resolved_base = (base_url or preset.base_url or _fallback_base(preset)).rstrip("/")
    if not resolved_base:
        raise ProviderError("invalid_params", f"{preset.id}: no base_url configured")
    if not refresh:
        cached = cache_get(preset.id, resolved_base)
        if cached is not None:
            return cached
    if replay.is_replay():
        # Replay fixtures record chat exchanges, not model listings; the static
        # preset list keeps the matrix test's request order intact.
        ids = list(preset.models)
        cache_put(preset.id, resolved_base, ids)
        return ids

    if preset.adapter == "anthropic_native":
        ids = await _list_anthropic(preset, api_key, resolved_base, timeout, transport, strict)
    elif preset.adapter == "gemini_native":
        ids = await _list_gemini(preset, api_key, resolved_base, timeout, transport)
    else:
        ids = await _list_openai(preset, api_key, resolved_base, timeout, transport)
    cache_put(preset.id, resolved_base, ids)
    return ids


def _fallback_base(preset: VendorPreset) -> str:
    return ANTHROPIC_BASE_URL if preset.adapter == "anthropic_native" else ""


def listing_base(preset: VendorPreset, base_url: str | None) -> str:
    """The base URL :func:`list_models` asks, which keys what its listing said."""
    return (base_url or preset.base_url or _fallback_base(preset)).rstrip("/")


async def _get_json(
    url: str,
    headers: dict[str, str],
    timeout: float,
    vendor: str,
    *,
    transport: Any = None,
) -> dict[str, Any]:
    """One JSON ``GET``.  ``transport`` is how the tests stand in for a vendor."""
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=headers, transport=transport
        ) as client:
            response = await client.get(url)
            if response.status_code >= 400:
                detail = response.text[:200]
                raise ProviderError(
                    "internal", f"{vendor}: HTTP {response.status_code} from {url}: {detail}"
                )
            payload = response.json()
    except ProviderError:
        raise
    except httpx.HTTPError as exc:
        raise ProviderError("internal", f"{vendor}: {type(exc).__name__}: {exc}") from exc
    except ValueError as exc:
        raise ProviderError("internal", f"{vendor}: {url} did not return JSON: {exc}") from exc
    return payload if isinstance(payload, dict) else {}


def _dedupe(ids: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in ids:
        text = str(value).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


#: ``api.openai.com/v1/models`` lists every model the key can reach; these
#: families do not chat (and ``models[0]`` must be one that does).
_OPENAI_NON_CHAT = re.compile(
    r"(embedding|tts|whisper|dall-e|davinci|babbage|moderation|realtime|audio|transcribe"
    r"|search|image|sora|computer-use)",
    re.IGNORECASE,
)


def _newest_first(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows by ``created`` descending; rows without it keep their order, after."""
    dated = [row for row in rows if isinstance(row.get("created"), int | float)]
    undated = [row for row in rows if not isinstance(row.get("created"), int | float)]
    return sorted(dated, key=lambda row: -float(row["created"])) + undated


async def _list_openai(
    preset: VendorPreset, api_key: str | None, base_url: str, timeout: float, transport: Any = None
) -> list[str]:
    headers = {"accept": "application/json", **preset.extra_headers}
    if api_key:
        headers["authorization"] = f"Bearer {api_key}"
    payload = await _get_json(
        f"{base_url}/models", headers, timeout, preset.id, transport=transport
    )
    data = payload.get("data")
    rows = [row for row in (data if isinstance(data, list) else []) if isinstance(row, dict)]
    if preset.id == "openai":
        rows = [row for row in rows if not _OPENAI_NON_CHAT.search(str(row.get("id", "")))]
    if not preset.local_style:
        # Newest first, so ``models[0]`` is a sensible default; a self-hosted
        # server's own order (often the one model it serves) is kept.
        rows = _newest_first(rows)
    _remember_listed_vision(base_url, rows)
    return _dedupe([row.get("id", "") for row in rows])


#: Pages followed at most; v1beta/models pages at 50 by default.
GEMINI_MAX_PAGES = 20


def _gemini_rank(name: str) -> tuple[float, int, str]:
    """Sort key, newest first: version, then pro > flash > flash-lite, previews last."""
    match = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
    version = float(match.group(1)) if match else 0.0
    tier = 0 if "-pro" in name else (2 if "lite" in name else 1)
    preview = 1 if ("preview" in name or "exp" in name) else 0
    return (-version, preview * 10 + tier, name)


async def _list_gemini(
    preset: VendorPreset, api_key: str | None, base_url: str, timeout: float, transport: Any = None
) -> list[str]:
    """Every model that can ``generateContent``, following ``nextPageToken``, newest first."""
    headers = {"accept": "application/json"}
    if api_key:
        headers["x-goog-api-key"] = api_key
    names: list[str] = []
    token = ""
    for _page in range(GEMINI_MAX_PAGES):
        url = f"{base_url}/models?pageSize=1000" + (f"&pageToken={token}" if token else "")
        payload = await _get_json(url, headers, timeout, preset.id, transport=transport)
        raw = payload.get("models")
        for row in raw if isinstance(raw, list) else []:
            if not isinstance(row, dict):
                continue
            methods = row.get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" not in methods:
                continue
            names.append(str(row.get("name", "")).removeprefix("models/"))
        token = str(payload.get("nextPageToken") or "")
        if not token:
            break
    return _dedupe(sorted(_dedupe(names), key=_gemini_rank))


async def _list_anthropic(
    preset: VendorPreset,
    api_key: str | None,
    base_url: str,
    timeout: float,
    transport: Any = None,
    strict: bool = False,
) -> list[str]:
    """``/v1/models`` (every page, newest first), or the preset list when it cannot answer.

    When the endpoint answers, its list is the whole answer: appending the
    preset's ids resurfaced retired models the account no longer has.
    """
    headers = {"accept": "application/json", "anthropic-version": ANTHROPIC_VERSION}
    if api_key:
        headers["x-api-key"] = api_key
    live: list[str] = []
    after = ""
    try:
        for _page in range(ANTHROPIC_MAX_PAGES):
            url = f"{base_url}/v1/models?limit=1000" + (f"&after_id={after}" if after else "")
            payload = await _get_json(url, headers, timeout, preset.id, transport=transport)
            data = payload.get("data")
            rows = data if isinstance(data, list) else []
            _remember_listed_vision(base_url, rows)
            live.extend(str(row.get("id", "")) for row in rows if isinstance(row, dict))
            after = str(payload.get("last_id") or "")
            if not payload.get("has_more") or not after:
                break
    except ProviderError as exc:
        if strict:
            raise
        log.debug("anthropic model listing unavailable, using presets: %s", exc)
        return _dedupe(list(preset.models))
    return _dedupe(live)


# ---------------------------------------------------------------------------
# the resolution chain (one answer for every vendor and every auth method)
# ---------------------------------------------------------------------------

#: Which rung of :func:`resolve_models` produced a listing.
SOURCE_LIVE = "live"
SOURCE_SETTINGS = "settings"
SOURCE_CACHE = "cache"
SOURCE_CURATED = "curated"

#: The per-account Codex catalog.  A ChatGPT subscription does not serve
#: ``api.openai.com/v1/models``, but the Codex backend the subscription *does*
#: reach publishes its own list — the same one the Codex CLI shows.  Ported
#: from hermes-agent (MIT), ``hermes_cli/codex_models.py``.
CODEX_MODELS_URL = "https://chatgpt.com/backend-api/codex/models"
CODEX_CLIENT_VERSION = "1.0.0"

#: The public model catalog every vendor's curated list is enriched with.
MODELS_DEV_URL = "https://models.dev/api.json"
#: models.dev changes on release timescales; four hours is Hermes' figure too.
MODELS_DEV_TTL_SEC = 4 * 3600.0

#: ``vendor -> models.dev provider ids to try, in order``.  A tuple because the
#: public catalog has renamed providers more than once (zhipuai → zai) and a
#: miss must degrade to "no extras", never to a wrong vendor's models.
MODELS_DEV_IDS: dict[str, tuple[str, ...]] = {
    "anthropic": ("anthropic",),
    "openai": ("openai",),
    "openrouter": ("openrouter",),
    "gemini": ("google",),
    "xai": ("xai",),
    "glm": ("zai", "zhipuai", "z-ai"),
    "minimax": ("minimax",),
    "kimi": ("moonshotai", "kimi-for-coding", "moonshot"),
    "deepseek": ("deepseek",),
    "qwen": ("alibaba", "qwen"),
    "meta": ("meta", "meta-model-api"),
    # A self-hosted server serves whatever was loaded into it; no public
    # catalog can describe it.
    "local": (),
}

#: Ollama does not implement ``/v1/models``; this is the native equivalent.
OLLAMA_TAGS_PATH = "/api/tags"


@dataclass(frozen=True)
class ModelListing:
    """A model catalog plus where it came from.

    Every surface that shows models — the setup wizard, ``provider.models``,
    ``snowpea provider models`` and the TUI ``/model`` picker — renders this,
    so a curated fallback can never be mistaken for the vendor's own answer.
    """

    vendor: str
    auth: str
    models: list[str]
    source: str
    detail: str
    error: str | None = None
    #: The live listing failed because the vendor refused the credential (a
    #: 401, or a body naming a bad key; 1.75.0).  models is then a fallback
    #: nobody can run, and a picker must say so instead of offering it.
    auth_error: str | None = None

    @property
    def live(self) -> bool:
        return self.source == SOURCE_LIVE


def _auth_key(auth_method: str | None) -> str:
    """A filesystem-safe name for one authentication method."""
    text = (auth_method or "").strip().lower() or "api_key"
    return "".join(char if char.isalnum() or char in "-_" else "-" for char in text)


def cache_path(home: Path | str, vendor: str, auth_method: str | None) -> Path:
    """``<SNOWPEA_HOME>/cache/models-<vendor>-<auth>.json``.

    Keyed by the auth method as well as the vendor because the two catalogs
    genuinely differ: an API key sees ``api.openai.com``'s models, a ChatGPT
    session sees the Codex backend's.
    """
    from snowpea_core.config.paths import Paths

    return Paths(home=Path(home)).cache_dir / f"models-{vendor}-{_auth_key(auth_method)}.json"


def read_cache_file(path: Path, *, max_age_sec: float | None = None) -> list[str]:
    """The remembered listing, or ``[]`` when there is none worth having.

    Age is advisory: an hour-old catalog beats an empty picker, so the cache is
    only consulted once the live call has already failed.  ``max_age_sec``
    exists for the models.dev cache, which *is* refreshed on a timer.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(payload, dict):
        return []
    if max_age_sec is not None:
        saved_at = payload.get("saved_at")
        if not isinstance(saved_at, int | float) or time.time() - float(saved_at) > max_age_sec:
            return []
    raw = payload.get("models")
    return _dedupe([str(item) for item in raw]) if isinstance(raw, list) else []


def read_cache_vision(path: Path) -> dict[str, bool]:
    """``{model: takes images}`` the remembered listing carried, or ``{}``."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    raw = payload.get("vision") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {str(name): value for name, value in raw.items() if isinstance(value, bool)}


def write_cache_file(
    path: Path, ids: Sequence[str], vision: dict[str, bool] | None = None
) -> None:
    """Remember a *non-empty* listing; a failed write is never an error.

    Only good answers are stored: pinning an empty list would turn one flaky
    minute into a permanently empty picker.  ``vision`` is what the listing
    said about image input, per model, for :meth:`ProviderRegistry.vision_for`.
    """
    if not ids:
        return
    payload: dict[str, Any] = {"saved_at": time.time(), "models": list(ids)}
    if vision:
        payload["vision"] = dict(vision)
    try:
        from snowpea_core.util.atomic import write_atomic

        write_atomic(path, json.dumps(payload))
    except OSError as exc:  # pragma: no cover - read-only home
        log.debug("could not cache the model listing at %s: %s", path, exc)


def override_models(config: dict[str, Any] | None, *, oauth: bool) -> list[str]:
    """``providers.<vendor>.models`` / ``.oauth_models`` from settings.json.

    Both are lists of model ids, or maps of model id to that model's
    capabilities (``{"qwen2.5-vl": {"vision": true}}``), in which case the keys
    are the catalog.  ``oauth_models`` is consulted only for an
    OAuth account, so one provider block can pin the Codex catalog without
    also pinning what an API key would see.  A value of the wrong shape is
    ignored with a warning rather than crashing a picker.
    """
    if not isinstance(config, dict):
        return []
    for field in ("oauth_models", "models") if oauth else ("models",):
        raw = config.get(field)
        if raw is None:
            continue
        if isinstance(raw, dict):
            # The object form carries per-model capabilities
            # (``{"qwen2.5-vl": {"vision": true}}``, CORE-vision).  Its keys
            # are the same catalog the list form pins, so both shapes answer
            # here and neither use has to know about the other.
            raw = [name for name in raw if isinstance(name, str)]
        elif not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
            log.warning(
                "providers.%s must be a list of model ids, or a map of them to "
                "their capabilities; ignoring it",
                field,
            )
            continue
        ids = _dedupe(raw)
        if ids:
            return ids
    return []


#: ``providers.<vendor>.hiddenModels`` (1.60.0): ids the person removed from
#: this vendor's pickers.  Global settings only.
HIDDEN_FIELD = "hiddenModels"


def hidden_models(config: dict[str, Any] | None) -> list[str]:
    """``providers.<vendor>.hiddenModels``, stripped and de-duplicated (``[]`` when absent).

    Ids match exactly, as the vendor lists them.  A slash is part of the id
    (OpenRouter's ``openai/gpt-4o`` is its own model, not the ``openai``
    vendor's ``gpt-4o``), so nothing is split off or prefixed; hiding is per
    vendor because the list lives in that vendor's own block.
    """
    raw = config.get(HIDDEN_FIELD) if isinstance(config, dict) else None
    if not isinstance(raw, list):
        return []
    return _dedupe([item for item in raw if isinstance(item, str)])


def without_hidden(ids: Sequence[str], config: dict[str, Any] | None) -> list[str]:
    """``ids`` minus the vendor's hidden models, order kept."""
    hidden = set(hidden_models(config))
    return [name for name in ids if name not in hidden] if hidden else list(ids)


def rejected_for_oauth(vendor: str, auth_method: str | None, model: str) -> bool:
    """True when ``model`` belongs to the vendor's API-key endpoint, not this backend.

    The Codex and Code Assist backends answer ``HTTP 400`` for an API-key model
    id (``gpt-4.1``), so those are dropped and the backend's own default used.
    Everything else is kept — including ids this build has never heard of.  The
    live per-account catalog is precisely where new and preview models appear
    first, and filtering the picker down to what this release happens to know
    is what left a subscriber staring at six ids their account had long since
    outgrown.
    """
    if not model or is_placeholder(model):
        return True
    if vendor == "openai" and (auth_method or "") == "chatgpt":
        live = codex_live_models()
        if live is not None:
            # The account's own catalog is the authority once it has answered:
            # a model saved from an older fallback (gpt-5-codex) gives way to
            # the live default instead of failing every turn.
            return model not in live
    if vendor == "gemini" and (auth_method or "") == "google_oauth":
        live = codeassist_live_models()
        if live is not None:
            # As for Codex: the account's own list decides once it has
            # answered, so a model saved from the old built-in list gives way.
            return model not in live
    if model in set(oauth_models(vendor, auth_method) or ()):
        return False
    preset = PRESETS_BY_VENDOR.get(vendor)
    return model in set(preset.models if preset else ())


def offline_models(
    vendor: str,
    auth_method: str | None,
    config: dict[str, Any] | None = None,
    *,
    home: Path | str | None = None,
) -> list[str]:
    """The best catalog available with no I/O: override, then cache, then curated.

    :func:`resolve_models` is the real answer, but ``provider.list`` is a
    synchronous surface that must not make eleven HTTP calls to render a table.
    It gets the same three lower rungs, so a list discovered live once is still
    the one it shows.  Hidden models (``hiddenModels``) are left out.
    """
    pinned = override_models(config, oauth=(auth_method or "") in OAUTH_METHODS)
    if pinned:
        return without_hidden(pinned, config)
    if home is not None:
        remembered = read_cache_file(cache_path(home, vendor, auth_method))
        if remembered:
            return without_hidden(remembered, config)
    return without_hidden(curated_models(vendor, auth_method), config)


def curated_models(vendor: str, auth_method: str | None) -> list[str]:
    """The hand-kept list for ``vendor``: the last word when nothing answers.

    OAuth accounts have their own: a ChatGPT session reaches the Codex backend
    and a Google sign-in reaches Code Assist, neither of which serves the
    vendor's public model set.
    """
    static = oauth_models(vendor, auth_method)
    if static is not None:
        return list(static)
    preset = PRESETS_BY_VENDOR.get(vendor)
    return [name for name in (preset.models if preset else ()) if not is_placeholder(name)]


# ---------------------------------------------------------------------------
# models.dev
# ---------------------------------------------------------------------------


def models_dev_enabled() -> bool:
    """``SNOWPEA_MODELS_DEV=0`` turns the public catalog off (tests, airgaps)."""
    return os.environ.get("SNOWPEA_MODELS_DEV", "1").strip() not in {"0", "false", "no"}


async def models_dev_catalog(
    vendor: str,
    *,
    home: Path | str | None = None,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
) -> list[str]:
    """Tool-calling model ids models.dev lists for ``vendor``, or ``[]``.

    The catalog is shared by every vendor, so it is fetched once and cached in
    ``<SNOWPEA_HOME>/cache/models-dev.json`` for :data:`MODELS_DEV_TTL_SEC`.
    Anything that goes wrong — offline, a 502, a reshaped payload — returns
    ``[]``: this rung only ever *adds* models to a curated list.
    """
    candidates = MODELS_DEV_IDS.get(vendor, ())
    if not candidates or (transport is None and not models_dev_enabled()):
        return []
    catalog = await _models_dev_payload(home=home, timeout=timeout, transport=transport)
    for provider_id in candidates:
        entry = catalog.get(provider_id)
        models = entry.get("models") if isinstance(entry, dict) else None
        if not isinstance(models, dict):
            continue
        ids = [
            model_id
            for model_id, meta in models.items()
            if isinstance(meta, dict) and meta.get("tool_call", False)
        ]
        if ids:
            return _dedupe(ids)
    return []


def models_dev_cached(home: Path | str | None) -> dict[str, Any]:
    """The models.dev document already on disk, or ``{}`` — never fetches.

    The capability chain runs on the way into every request, where a network
    round trip would cost far more than the fallback it prevents.  Whatever
    :func:`models_dev_catalog` last wrote is what this sees; a cold machine
    simply has no catalog rung.
    """
    if home is None:
        return {}
    from snowpea_core.config.paths import Paths

    path = Paths(home=Path(home)).cache_dir / "models-dev.json"
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(cached, dict):
        return {}
    saved_at = cached.get("saved_at")
    payload = cached.get("catalog")
    if not isinstance(saved_at, int | float) or not isinstance(payload, dict):
        return {}
    # Deliberately generous: a stale capability is still a better guess than
    # none, and the freshness that matters (which models exist) is enforced by
    # the fetching path, not here.
    return payload


async def models_dev_document(
    *,
    home: Path | str | None = None,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
) -> dict[str, Any]:
    """The whole models.dev document, fetched or served from the shared cache.

    :func:`models_dev_catalog` answers "which ids", which is all the curated
    rung needs; picking a vendor's *default* needs the metadata beside them
    (release date, status, modalities), so this hands over the document itself.
    Same cache, same TTL, same ``SNOWPEA_MODELS_DEV=0`` switch, and the same
    promise: it never raises, it returns ``{}``.
    """
    if transport is None and not models_dev_enabled():
        return {}
    return await _models_dev_payload(home=home, timeout=timeout, transport=transport)


async def _models_dev_payload(
    *, home: Path | str | None, timeout: float, transport: Any
) -> dict[str, Any]:
    """The whole models.dev document, from the disk cache when it is fresh."""
    from snowpea_core.config.paths import Paths

    path = Paths(home=Path(home)).cache_dir / "models-dev.json" if home is not None else None
    if path is not None:
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        if isinstance(cached, dict):
            saved_at = cached.get("saved_at")
            payload = cached.get("catalog")
            fresh = (
                isinstance(saved_at, int | float)
                and time.time() - float(saved_at) <= MODELS_DEV_TTL_SEC
            )
            if fresh and isinstance(payload, dict):
                return payload
    try:
        catalog = await _get_json(
            MODELS_DEV_URL,
            {"accept": "application/json"},
            timeout,
            "models.dev",
            transport=transport,
        )
    except ProviderError as exc:
        log.debug("models.dev unavailable: %s", exc)
        return {}
    if path is not None and catalog:
        try:
            from snowpea_core.util.atomic import write_atomic

            write_atomic(path, json.dumps({"saved_at": time.time(), "catalog": catalog}))
        except OSError:  # pragma: no cover - read-only home
            pass
    return catalog


# ---------------------------------------------------------------------------
# the live rungs
# ---------------------------------------------------------------------------


def _codex_headers(access_token: str, account_id: str | None = None) -> dict[str, str]:
    """``Authorization`` plus the account id the per-account catalog needs.

    Without ``ChatGPT-Account-Id`` the backend answers ``HTTP 200
    {"models": []}`` — an empty picker that looks like "this account has no
    models" rather than a missing header (hermes ``codex_models.py``).
    """
    from snowpea_core.providers import openai_oauth
    from snowpea_core.providers.codex_transport import USER_AGENT

    headers = {
        "authorization": f"Bearer {access_token}",
        "accept": "application/json",
        "user-agent": USER_AGENT,
    }
    account = account_id or openai_oauth.account_id_of(access_token)
    if account:
        headers["ChatGPT-Account-Id"] = account
    return headers


def codex_slugs(entries: Any) -> list[str]:
    """Visible slugs from a Codex ``models`` payload, lowest ``priority`` first.

    ``supported_in_api`` is deliberately *not* filtered on: it describes the
    public API, and the Codex backend accepts slugs marked false there (the
    research-preview models).  Entries are sorted by priority so the picker's
    first row is the one the account is meant to use.
    """
    visible = _codex_visible(entries)
    return _dedupe([str(item.get("slug") or item.get("id")).strip() for item in visible])


#: How long a Codex catalog is reused before it is asked again (with its ETag).
CODEX_CATALOG_TTL_SEC = 600.0
#: One more try after this long when the first call fails: right after a login
#: the listing can race the credential save or a token refresh.
CODEX_RETRY_DELAY_SEC = 1.0

#: ``account -> (expires_at, etag, visible entries in priority order)``.
_CODEX_LIVE: dict[str, tuple[float, str | None, list[dict[str, Any]]]] = {}
#: ``slug -> what the newest live catalog says about it`` (see codex_model_info).
_CODEX_INFO: dict[str, dict[str, Any]] = {}


def _codex_visible(entries: Any) -> list[dict[str, Any]]:
    """The listed entries of a Codex payload, lowest ``priority`` first."""
    ranked: list[tuple[int, int, dict[str, Any]]] = []
    for index, item in enumerate(entries if isinstance(entries, list) else []):
        if not isinstance(item, dict):
            continue
        slug = item.get("slug") or item.get("id")
        if not isinstance(slug, str) or not slug.strip():
            continue
        visibility = item.get("visibility")
        if isinstance(visibility, str) and visibility.strip().lower() in {"hide", "hidden"}:
            continue
        priority = item.get("priority")
        rank = int(priority) if isinstance(priority, int | float) else 10_000
        ranked.append((rank, index, item))
    ranked.sort(key=lambda row: (row[0], row[1]))
    return [item for _rank, _index, item in ranked]


def _remember_codex_info(entries: list[dict[str, Any]]) -> None:
    """Keep per-model reasoning levels and windows, and feed the window cache."""
    from snowpea_core.providers import context_windows
    from snowpea_core.providers.presets import PRESETS

    window_key = (PRESETS["openai"].base_url or "").rstrip("/")
    for item in entries:
        slug = str(item.get("slug") or item.get("id") or "").strip()
        if not slug:
            continue
        levels = item.get("supported_reasoning_levels")
        efforts: list[str] | None = None
        if isinstance(levels, list):
            efforts = [
                str(level.get("effort") if isinstance(level, dict) else level)
                for level in levels
                if (level.get("effort") if isinstance(level, dict) else level)
            ]
        window = item.get("context_window") or item.get("max_context_window")
        info = {
            # ``input_modalities``; ``None`` when the entry does not say.
            "vision": vision_from_listing(item),
            "displayName": str(item.get("display_name") or slug),
            "efforts": efforts,
            "defaultEffort": str(item.get("default_reasoning_level") or "") or None,
            "contextWindow": (
                int(window) if isinstance(window, int | float) and window > 0 else None
            ),
        }
        _CODEX_INFO[slug] = info
        if info["contextWindow"] is not None:
            context_windows.remember_discovered("openai", window_key, slug, info["contextWindow"])


def codex_model_info(model: str | None) -> dict[str, Any] | None:
    """``{vision, displayName, ...}`` from the live list, or ``None``."""
    return _CODEX_INFO.get((model or "").strip())


def codex_live_models() -> list[str] | None:
    """Slugs of the newest live Codex catalog in priority order; ``None`` if never fetched."""
    if not _CODEX_LIVE:
        return None
    _expires, _etag, entries = max(_CODEX_LIVE.values(), key=lambda row: row[0])
    return [str(item.get("slug") or item.get("id")) for item in entries]


def codex_default_model() -> str:
    """A new ChatGPT login's model: the first live entry, else the fallback's first."""
    from snowpea_core.providers.codex_transport import CODEX_MODELS

    live = codex_live_models()
    return live[0] if live else CODEX_MODELS[0]


async def codex_catalog(
    credentials: dict[str, Any] | None,
    *,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
    on_credentials: Callable[[dict[str, Any]], None] | None = None,
    refresh: bool = False,
) -> list[str]:
    """What the Codex backend lists for this ChatGPT account, or ``[]``."""
    ids, _error = await codex_catalog_result(
        credentials,
        timeout=timeout,
        transport=transport,
        on_credentials=on_credentials,
        refresh=refresh,
    )
    return ids


async def codex_catalog_result(
    credentials: dict[str, Any] | None,
    *,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
    on_credentials: Callable[[dict[str, Any]], None] | None = None,
    refresh: bool = False,
) -> tuple[list[str], str | None]:
    """``(slugs, error)`` for this ChatGPT account: ``GET {codex}/models?client_version=…``.

    The same call the Codex CLI makes (``codex-api/src/endpoint/models.rs``).
    Listed entries only, in ``priority`` order, so the first one is the
    account's recommended model.  ``supported_in_api`` is *not* filtered on:
    it describes the public API, and the Codex backend accepts slugs marked
    false there.  The answer is reused for :data:`CODEX_CATALOG_TTL_SEC` and
    then revalidated with its ETag; ``refresh`` asks again at once.  A failed
    call is tried once more after :data:`CODEX_RETRY_DELAY_SEC` and then
    reported as ``error`` — never cached.

    An access token that is expired (or about to be) is refreshed first, and
    the refreshed credentials are handed to ``on_credentials`` so they reach
    ``settings.json`` — otherwise the very next turn would pay for the same
    refresh again.  The token only ever goes to ``chatgpt.com``.
    """
    from snowpea_core.providers import openai_oauth

    resolved = openai_oauth.normalize_stored_credentials(credentials or {})
    if openai_oauth.is_expired(resolved) and resolved.get("refresh_token"):
        try:
            resolved = await openai_oauth.refresh_credentials(resolved)
        except Exception as exc:  # noqa: BLE001 - a listing never fails a login
            log.warning("could not refresh the ChatGPT session before listing: %s", exc)
        else:
            if on_credentials is not None:
                on_credentials(dict(resolved))
    access_token = str(resolved.get("access_token") or "")
    if not access_token:
        return [], "no ChatGPT session to list with"
    # The token's own claim first: after a refresh the stored id can be stale.
    account = str(openai_oauth.account_id_of(access_token) or resolved.get("account_id") or "")
    cached = _CODEX_LIVE.get(account)
    if cached is not None and not refresh and cached[0] > time.monotonic():
        return [str(item.get("slug") or item.get("id")) for item in cached[2]], None
    headers = _codex_headers(access_token, account)
    if cached is not None and cached[1]:
        headers["if-none-match"] = cached[1]
    url = f"{CODEX_MODELS_URL}?client_version={CODEX_CLIENT_VERSION}"
    error: str | None = None
    for attempt in range(2):
        if attempt:
            await asyncio.sleep(CODEX_RETRY_DELAY_SEC)
        try:
            status, etag, payload = await _get_codex(url, headers, timeout, transport)
        except ProviderError as exc:
            error = str(exc)
            continue
        if status == 304 and cached is not None:
            entries = cached[2]
        else:
            entries = _codex_visible(payload.get("models"))
        if not entries:
            # Without the account header the backend answers 200 with no
            # models; an empty list is a failure to report, not a catalog.
            error = "the Codex backend listed no models for this account"
            continue
        _CODEX_LIVE[account] = (
            time.monotonic() + CODEX_CATALOG_TTL_SEC,
            etag or (cached[1] if cached else None),
            entries,
        )
        _remember_codex_info(entries)
        return [str(item.get("slug") or item.get("id")) for item in entries], None
    log.warning("ChatGPT model listing failed, using the built-in list: %s", error)
    return [], error


async def _get_codex(
    url: str, headers: dict[str, str], timeout: float, transport: Any
) -> tuple[int, str | None, dict[str, Any]]:
    """``(status, etag, payload)`` — a 304 comes back with an empty payload."""
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=headers, transport=transport
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise ProviderError("internal", f"openai: {type(exc).__name__}: {exc}") from exc
    if response.status_code == 304:
        return 304, response.headers.get("etag"), {}
    if response.status_code >= 400:
        raise ProviderError(
            "internal", f"openai: HTTP {response.status_code} from the Codex model list"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError(
            "internal", f"openai: the Codex model list was not JSON: {exc}"
        ) from exc
    body = payload if isinstance(payload, dict) else {}
    return response.status_code, response.headers.get("etag"), body


#: How long a Code Assist account's model list is reused before asking again.
CODEASSIST_CATALOG_TTL_SEC = 600.0

#: ``project -> (expires_at, models newest first)``.
_CODEASSIST_LIVE: dict[str, tuple[float, list[str]]] = {}


def codeassist_live_models() -> list[str] | None:
    """The newest live Code Assist list; ``None`` if no account has answered."""
    if not _CODEASSIST_LIVE:
        return None
    _expires, models = max(_CODEASSIST_LIVE.values(), key=lambda row: row[0])
    return list(models)


def codeassist_default_model() -> str:
    """A new Google login's model: the newest live one, else the built-in default."""
    from snowpea_core.providers.gemini_codeassist_transport import DEFAULT_MODEL

    live = codeassist_live_models()
    return live[0] if live else DEFAULT_MODEL


def _codeassist_project(config: dict[str, Any]) -> str | None:
    """The project gemini-cli would use: settings, then GOOGLE_CLOUD_PROJECT(_ID)."""
    return (
        str(
            config.get("project_id")
            or os.environ.get("GOOGLE_CLOUD_PROJECT")
            or os.environ.get("GOOGLE_CLOUD_PROJECT_ID")
            or ""
        )
        or None
    )


async def codeassist_catalog_result(
    credentials: dict[str, Any] | None,
    *,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
    on_credentials: Callable[[dict[str, Any]], Any] | None = None,
    refresh: bool = False,
) -> tuple[list[str], str | None]:
    """``(models, error)`` this Google account can use, asked of Code Assist itself.

    See :meth:`CodeAssistProvider.account_models`.  Answers are reused for
    :data:`CODEASSIST_CATALOG_TTL_SEC`; ``refresh`` asks again at once.  A
    failure is reported, never cached, and the caller falls back to the
    built-in list.  The token only ever goes to Google.
    """
    from snowpea_core.providers.gemini_codeassist_transport import CodeAssistProvider

    config = dict(credentials or {})
    if not config.get("access_token"):
        return [], "no Google session to list with"
    key = _codeassist_project(config) or str(config.get("email") or "") or "default"
    cached = _CODEASSIST_LIVE.get(key)
    if cached is not None and not refresh and cached[0] > time.monotonic():
        return list(cached[1]), None
    try:
        provider = CodeAssistProvider(
            config,
            timeout=timeout,
            project_id=_codeassist_project(config),
            on_credentials=on_credentials,
            transport=transport,
        )
        models = await provider.account_models()
    except ProviderError as exc:
        log.warning("Code Assist model listing failed, using the built-in list: %s", exc)
        return [], str(exc)
    except Exception as exc:  # noqa: BLE001 - a listing never breaks a picker
        log.warning("Code Assist model listing failed, using the built-in list: %s", exc)
        return [], f"gemini: {type(exc).__name__}: {exc}"
    if not models:
        return [], "Google Code Assist reported no models for this account"
    # Keyed by the project the call resolved, so a free-tier account (no
    # project in settings) is found again next time.
    resolved = provider.project_id or key
    entry = (time.monotonic() + CODEASSIST_CATALOG_TTL_SEC, list(models))
    _CODEASSIST_LIVE[resolved] = entry
    _CODEASSIST_LIVE[key] = entry
    return list(models), None


async def _list_ollama(base_url: str, timeout: float, transport: Any) -> list[str]:
    """``GET /api/tags`` — what Ollama serves instead of ``/v1/models``."""
    root = base_url.removesuffix("/v1").rstrip("/")
    payload = await _get_json(
        f"{root}{OLLAMA_TAGS_PATH}",
        {"accept": "application/json"},
        timeout,
        "local",
        transport=transport,
    )
    raw = payload.get("models")
    rows = raw if isinstance(raw, list) else []
    _remember_listed_vision(base_url, rows, id_key="name")
    return _dedupe([str(row.get("name", "")) for row in rows if isinstance(row, dict)])


async def _live_catalog(
    vendor: str,
    *,
    preset: VendorPreset,
    auth_method: str | None,
    api_key: str | None,
    base_url: str | None,
    credentials: dict[str, Any] | None,
    timeout: float,
    transport: Any,
    refresh: bool,
    on_credentials: Callable[[dict[str, Any]], None] | None,
) -> tuple[list[str], str | None]:
    """One live listing attempt: ``(ids, error)``, never raising.

    Which endpoint that is depends on the *account*, not only the vendor: a
    ChatGPT subscription is served by the Codex backend, and a Google sign-in
    by Code Assist, which publishes no catalog at all (checked against
    google-gemini/gemini-cli ``packages/core/src/code_assist``: it ships static
    constants, so there is nothing to ask).
    """
    method = (auth_method or "").strip()
    if vendor == "openai" and method == "chatgpt":
        # A failed fetch falls back to the built-in list; ``error`` says why,
        # so a picker can show it next to the fallback.
        return await codex_catalog_result(
            credentials,
            timeout=timeout,
            transport=transport,
            on_credentials=on_credentials,
            refresh=refresh,
        )
    if vendor == "gemini" and method == "google_oauth":
        return await codeassist_catalog_result(
            credentials,
            timeout=timeout,
            transport=transport,
            on_credentials=on_credentials,
            refresh=refresh,
        )
    if vendor == "gemini" and method == "google_adc":
        return [], None
    if not api_key and preset.key_required:
        return [], "no credential to list with"
    try:
        ids = await list_models(
            preset,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            refresh=refresh,
            transport=transport,
            strict=True,
        )
        error: str | None = None
    except ProviderError as exc:
        ids, error = [], str(exc)
    if ids or not preset.local_style:
        return ids, error
    # Ollama answers ``/api/tags``, not ``/v1/models``; a local server that
    # refused the OpenAI-compatible route is usually that one.  This applies to
    # every local-style vendor, named ones included — ``preset.local_style`` is
    # what says so, because the vendor id is now whatever the user called it.
    resolved_base = (base_url or preset.base_url or "").rstrip("/")
    if not resolved_base:
        return [], error
    try:
        return await _list_ollama(resolved_base, timeout, transport), None
    except ProviderError as exc:
        return [], error or str(exc)


def has_live_listing(vendor: str, auth_method: str | None) -> bool:
    """False for a backend that publishes no catalog at all.

    Only Google ADC is in that position now.  A Google sign-in is listed from
    the account's Code Assist quota buckets (:func:`codeassist_catalog_result`).
    """
    return not (vendor == "gemini" and (auth_method or "") == "google_adc")


def _describe(
    vendor: str, source: str, *, auth_method: str | None, preset: VendorPreset | None = None
) -> str:
    """The one line a picker prints above the list."""
    if preset is not None:
        label = preset.label
    else:
        label = PRESETS_BY_VENDOR[vendor].label if vendor in PRESETS_BY_VENDOR else vendor
    if vendor == "openai" and (auth_method or "") == "chatgpt":
        label = "ChatGPT (Codex)"
    elif vendor == "gemini" and (auth_method or "") in {"google_oauth", "google_adc"}:
        label = "Google Code Assist"
    unavailable = (
        f"the {label} listing is unavailable right now"
        if has_live_listing(vendor, auth_method)
        else f"{label} publishes no model listing"
    )
    if vendor == "openai" and (auth_method or "") == "chatgpt":
        live = "from your ChatGPT account"
    elif vendor == "gemini" and (auth_method or "") == "google_oauth":
        live = "from your Google account"
    else:
        live = f"from the {label} API"
    return {
        SOURCE_LIVE: live,
        SOURCE_SETTINGS: f"from providers.{vendor} in settings.json",
        SOURCE_CACHE: f"cached list — {unavailable}",
        SOURCE_CURATED: f"curated list — {unavailable}",
    }[source]


async def resolve_models(
    vendor: str,
    *,
    preset: VendorPreset | None = None,
    auth_method: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    credentials: dict[str, Any] | None = None,
    home: Path | str | None = None,
    refresh: bool = False,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
    on_credentials: Callable[[dict[str, Any]], None] | None = None,
) -> ModelListing:
    """:func:`_resolve_all` minus ``credentials``' ``hiddenModels`` (1.60.0).

    Hiding filters what a picker offers, after the rung is chosen: the cache
    keeps the vendor's whole answer, so unhiding needs no new round trip, and
    a hidden id that is in use still runs (nothing on the request path asks).
    """
    listing = await _resolve_all(
        vendor,
        preset=preset,
        auth_method=auth_method,
        api_key=api_key,
        base_url=base_url,
        credentials=credentials,
        home=home,
        refresh=refresh,
        timeout=timeout,
        transport=transport,
        on_credentials=on_credentials,
    )
    config = credentials if isinstance(credentials, dict) else None
    if not hidden_models(config):
        return listing
    return replace(listing, models=without_hidden(listing.models, config))


async def _resolve_all(
    vendor: str,
    *,
    preset: VendorPreset | None = None,
    auth_method: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    credentials: dict[str, Any] | None = None,
    home: Path | str | None = None,
    refresh: bool = False,
    timeout: float = LIST_TIMEOUT,
    transport: Any = None,
    on_credentials: Callable[[dict[str, Any]], None] | None = None,
) -> ModelListing:
    """Every model ``vendor`` can serve this account, and where the list came from.

    One chain, the same for all eleven vendors and for every authentication
    method (M3 contract §2; the structure is hermes-agent's, MIT):

    1. **live** — the vendor's own endpoint: ``/v1/models`` for the
       OpenAI-compatible ones, ``/v1beta/models`` for Gemini, Anthropic's
       ``/v1/models``, Ollama's ``/api/tags``, and the Codex backend's
       per-account catalog for a ChatGPT subscription;
    2. **settings** — ``providers.<vendor>.models`` (or ``.oauth_models`` for
       an OAuth account), for a server whose listing lies or an account with
       early access to a model nothing advertises yet;
    3. **cache** — the last good answer, under
       ``<SNOWPEA_HOME>/cache/models-<vendor>-<auth>.json``, so a dropped
       network leaves the picker populated;
    4. **curated** — the preset's hand-kept list, merged with the public
       models.dev catalog so a model released after this version still shows up.

    Never raises: a picker with a stale list beats a traceback, and
    :attr:`ModelListing.source` is what tells the user which one they got.
    """
    resolved_preset = preset or PRESETS_BY_VENDOR.get(vendor)
    if resolved_preset is None:
        raise ProviderError("invalid_params", f"unknown provider vendor: {vendor}")
    oauth = (auth_method or "") in OAUTH_METHODS
    config = credentials if isinstance(credentials, dict) else {}
    path = cache_path(home, vendor, auth_method) if home is not None else None

    ids, error = await _live_catalog(
        vendor,
        preset=resolved_preset,
        auth_method=auth_method,
        api_key=api_key,
        base_url=base_url,
        credentials=config,
        timeout=timeout,
        transport=transport,
        refresh=refresh,
        on_credentials=on_credentials,
    )
    ids = [name for name in ids if not is_placeholder(name)]
    from snowpea_core.providers.key_verify import is_auth_failure

    auth_error = error if (not ids and error and is_auth_failure(error)) else None
    if ids:
        if path is not None:
            if vendor == "openai" and (auth_method or "") == "chatgpt":
                said = {
                    name: info["vision"]
                    for name, info in _CODEX_INFO.items()
                    if isinstance(info.get("vision"), bool)
                }
            else:
                said = listed_vision(listing_base(resolved_preset, base_url))
            write_cache_file(path, ids, vision=said)
        return ModelListing(
            vendor=vendor,
            auth=_auth_key(auth_method),
            models=ids,
            source=SOURCE_LIVE,
            detail=_describe(vendor, SOURCE_LIVE, auth_method=auth_method, preset=resolved_preset),
        )

    pinned = override_models(config, oauth=oauth)
    if pinned:
        return ModelListing(
            vendor=vendor,
            auth=_auth_key(auth_method),
            models=pinned,
            source=SOURCE_SETTINGS,
            detail=_describe(
                vendor, SOURCE_SETTINGS, auth_method=auth_method, preset=resolved_preset
            ),
            error=error,
            auth_error=auth_error,
        )

    if path is not None:
        remembered = read_cache_file(path)
        if remembered:
            return ModelListing(
                vendor=vendor,
                auth=_auth_key(auth_method),
                models=remembered,
                source=SOURCE_CACHE,
                detail=_describe(
                    vendor, SOURCE_CACHE, auth_method=auth_method, preset=resolved_preset
                ),
                error=error,
                auth_error=auth_error,
            )

    curated = curated_models(vendor, auth_method)
    # models.dev lists the vendor's *API-key* models; a ChatGPT or Google
    # sign-in reaches a backend that answers 400 for those ids.
    extras = (
        []
        if oauth
        else await models_dev_catalog(vendor, home=home, timeout=timeout, transport=transport)
    )
    # Curated first: those ids are the ones this version is known to route
    # correctly, and models.dev is the long tail behind them.
    merged = _dedupe([*curated, *extras])
    return ModelListing(
        vendor=vendor,
        auth=_auth_key(auth_method),
        models=merged,
        source=SOURCE_CURATED,
        detail=_describe(vendor, SOURCE_CURATED, auth_method=auth_method, preset=resolved_preset),
        error=error,
        auth_error=auth_error,
    )


__all__ = [
    "ANTHROPIC_VERSION",
    "CACHE_TTL_SEC",
    "CODEX_MODELS_URL",
    "HIDDEN_FIELD",
    "LIST_TIMEOUT",
    "MODELS_DEV_IDS",
    "MODELS_DEV_TTL_SEC",
    "MODELS_DEV_URL",
    "OAUTH_METHODS",
    "PLACEHOLDER_MODELS",
    "SOURCE_CACHE",
    "SOURCE_CURATED",
    "SOURCE_LIVE",
    "SOURCE_SETTINGS",
    "ModelListing",
    "cache_clear",
    "cache_get",
    "cache_path",
    "cache_put",
    "codeassist_catalog_result",
    "codeassist_default_model",
    "codeassist_live_models",
    "codex_catalog",
    "codex_slugs",
    "curated_models",
    "has_live_listing",
    "hidden_models",
    "is_placeholder",
    "list_models",
    "models_dev_cached",
    "models_dev_catalog",
    "models_dev_document",
    "models_dev_enabled",
    "offline_models",
    "oauth_models",
    "override_models",
    "read_cache_file",
    "rejected_for_oauth",
    "resolve_models",
    "without_hidden",
    "write_cache_file",
]
