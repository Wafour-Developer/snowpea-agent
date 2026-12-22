"""Chat-provider registry (M1 contract §5, M3 contract §2).

Resolution order for :meth:`ProviderRegistry.get`:

1. ``SNOWPEA_PROVIDER`` — ``fake:<script.json>`` for the deterministic scripted
   provider, or ``<vendor>[:model]`` to pin a vendor for the whole process.
2. the ``vendor`` argument (a session's ``provider``), or a provider registered
   explicitly with :meth:`register`.
3. ``settings.providers.default``.
4. the first configured vendor, in preset order.

Credentials come from ``settings.providers[vendor].api_key`` or, failing that,
the vendor's ``env_keys``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any

from snowpea_core.config.paths import Paths, resolve_home
from snowpea_core.config.settings import THINKING_CHOICES, Settings
from snowpea_core.providers import content as content_parts
from snowpea_core.providers import context_windows, key_verify
from snowpea_core.providers import effort as effort_scale
from snowpea_core.providers import models as model_discovery
from snowpea_core.providers import vision as vision_scale
from snowpea_core.providers.base import ChatProvider, ProviderError
from snowpea_core.providers.fake import FakeProvider
from snowpea_core.providers.presets import (
    DEFAULT_VENDOR,
    PRESETS,
    VendorPreset,
    is_local_vendor_config,
    local_vendor_ids,
    preset_for,
    resolve_parallel_tools,
    resolve_reasoning_replay,
    validate_custom_vendor_id,
)
from snowpea_core.server.protocol import AuthStatus, ProviderInfo, ProviderVerify

log = logging.getLogger("snowpea.providers")

FAKE_PREFIX = "fake"

#: ``auth_method`` values that mean "this vendor is authenticated by an OAuth
#: session, not an API key".  They make the key fields in the block
#: irrelevant — see :meth:`ProviderRegistry.api_key_for`.
OAUTH_AUTH_METHODS: frozenset[str] = frozenset(
    {"chatgpt", "device_code", "google_oauth", "google_adc", "oauth_token"}
)

#: Renew this long before a stored token actually expires, so a turn never
#: starts with a credential that dies mid-request.
REFRESH_SKEW_SEC = 60.0

#: What to tell a user whose vendor has no usable model id.
NO_MODEL_HINT = "run `snowpea setup provider`, or pick one in a session with `/model <name>`"


def _as_positive_int(value: Any) -> int | None:
    """A positive int from a settings value, else ``None`` (CORE-context)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        try:
            number = int(value.strip())
        except ValueError:
            return None
        return number if number > 0 else None
    return None


def _split_env(value: str) -> tuple[str, str | None]:
    """``"openai:gpt-4.1"`` -> ``("openai", "gpt-4.1")``."""
    vendor, _, model = value.partition(":")
    return vendor.strip(), (model.strip() or None)


#: Largest window assumed for a local-style server nobody has asked yet.
UNVERIFIED_LOCAL_WINDOW = 131072


@dataclass(frozen=True)
class WindowInfo:
    """A context window, where it came from, and what requests taught us about it."""

    window: int
    #: ``settings`` | ``server`` | ``error`` | ``catalog`` | ``learned`` | ``assumed``
    source: str
    #: Largest prompt that was accepted / smallest refused for its length.
    lower: int | None = None
    upper: int | None = None
    #: For ``source == "settings"``: ``model`` (providers.<v>.context_windows[m])
    #: or ``vendor`` (providers.<v>.context_window).  None for every other source.
    scope: str | None = None



@dataclass(frozen=True)
class _VerifyTarget:
    """Everything a key check sends; the key itself never leaves this object."""

    fingerprint: str
    preset: VendorPreset
    api_key: str | None
    base_url: str | None
    model: str


class ProviderRegistry:
    """Vendor/model -> :class:`ChatProvider` lookup."""

    def __init__(self, settings: Settings | None = None, paths: Paths | None = None) -> None:
        self.settings = settings or Settings()
        self.paths = paths
        self._providers: dict[str, Any] = {}
        #: Called after a successful :meth:`save`; the daemon points it at
        #: ``Core.mark_settings_saved`` so its own write is not mistaken for an
        #: outside edit on the next prompt (CORE-settings-reload).
        self.on_saved: Callable[[], None] | None = None

    def bind(self, settings: Settings, paths: Paths | None = None) -> None:
        self.settings = settings
        if paths is not None:
            self.paths = paths

    def register(self, vendor: str, provider: Any) -> None:
        """Install an explicit provider, overriding the built-in resolution."""
        self._providers[vendor] = provider

    # -- configuration -------------------------------------------------
    def vendor_config(self, vendor: str) -> dict[str, Any]:
        raw = self.settings.providers.get(vendor)
        return dict(raw) if isinstance(raw, dict) else {}

    def preset(self, vendor: str) -> VendorPreset:
        """The preset for ``vendor``, honouring variants and named servers.

        A key under ``providers`` that declares ``preset: local`` is a
        self-hosted OpenAI-compatible server the user named, so it gets a
        preset synthesized from its own block rather than a lookup failure.
        """
        config = self.vendor_config(vendor)
        variant = config.get("variant")
        try:
            return preset_for(vendor, str(variant) if variant else None, config)
        except KeyError:
            raise ProviderError("invalid_params", f"unknown provider vendor: {vendor}") from None

    def preset_or_none(self, vendor: str) -> VendorPreset | None:
        """:meth:`preset`, or ``None`` for a vendor nothing describes."""
        try:
            return self.preset(vendor)
        except ProviderError:
            return None

    def _profile_record_for(self, vendor: str, model: str) -> dict[str, Any] | None:
        for profile in self.settings.models.profiles.values():
            if profile.provider == vendor and profile.model == model:
                return profile.model_dump()
        return None

    def effective_preset(self, vendor: str, model: str | None = None) -> VendorPreset:
        """Static preset with the per-model settings resolved.

        That is ``supports_parallel_tools`` and ``reasoning_replay``, each of
        which the vendor config or the model profile may override.
        """
        preset = self.preset(vendor)
        resolved_model = self.model_for(vendor, model)
        vendor_config = self.vendor_config(vendor)
        profile = self._profile_record_for(vendor, resolved_model)
        parallel = resolve_parallel_tools(
            preset, model=resolved_model, vendor_config=vendor_config, profile=profile
        )
        reasoning = resolve_reasoning_replay(preset, vendor_config=vendor_config, profile=profile)
        if (parallel, reasoning) == (preset.supports_parallel_tools, preset.reasoning_replay):
            return preset
        return replace(preset, supports_parallel_tools=parallel, reasoning_replay=reasoning)

    def is_local_style(self, vendor: str) -> bool:
        """True for ``local`` and for every named OpenAI-compatible server.

        This is the test that replaced ``vendor == "local"``: keyless auth,
        ``/v1/models`` discovery, the Ollama listing fallback and live
        context-window probing all key off it, so a server the user called
        ``hon2`` behaves exactly like the built-in one.
        """
        preset = self.preset_or_none(vendor)
        return bool(preset is not None and preset.local_style)

    def local_vendors(self) -> list[str]:
        """Configured local-style vendor ids, ``local`` first, then by name."""
        found = local_vendor_ids(self.settings.providers)
        return sorted(found, key=lambda name: (name != "local", name))

    def custom_vendors(self) -> list[str]:
        """Local-style vendors the user added, i.e. everything but ``local``."""
        return [name for name in self.local_vendors() if name not in PRESETS]

    def known_vendors(self) -> list[str]:
        """Every vendor a surface may show: the presets, then the named servers."""
        return [*PRESETS, *self.custom_vendors()]

    def auth_method_for(self, vendor: str) -> str | None:
        """``settings.providers[vendor].auth_method``, when one was recorded."""
        value = self.vendor_config(vendor).get("auth_method")
        return str(value) if isinstance(value, str) and value else None

    def api_key_for(self, vendor: str) -> str | None:
        """Configured key from settings, else the vendor's environment variable.

        A vendor whose ``auth_method`` names an OAuth flow has **no** API key,
        whatever is still lying in its block: a key left over from an earlier
        setup used to outlive the login that replaced it and silently win here,
        so the user was told the sign-in worked while every request kept using
        the stale key (report §6.7 A-P1-2).
        """
        config = self.vendor_config(vendor)
        if self.auth_method_for(vendor) in OAUTH_AUTH_METHODS:
            return None
        for field in ("api_key", "token"):
            value = config.get(field)
            if isinstance(value, str) and value:
                return value
        preset = self.preset_or_none(vendor)
        for name in preset.env_keys if preset else ():
            from_env = os.environ.get(name)
            if from_env:
                return from_env
        return None

    def base_url_for(self, vendor: str) -> str | None:
        configured = self.vendor_config(vendor).get("base_url")
        if isinstance(configured, str) and configured:
            return configured
        preset = self.preset_or_none(vendor)
        return preset.base_url if preset else None

    def _profile(self, profile_id: str | None) -> tuple[str, str] | None:
        if not profile_id:
            return None
        profile = self.settings.models.profiles.get(profile_id)
        if profile is None:
            return None
        return profile.provider, profile.model

    def default_profile(self) -> tuple[str, str] | None:
        """Configured default model profile, if one exists."""
        return self._profile(self.settings.models.default)

    def model_for(self, vendor: str, model: str | None = None) -> str:
        if model:
            return model
        default = self.default_profile()
        if default is not None and default[0] == vendor:
            return default[1]
        configured = self.vendor_config(vendor).get("model")
        if vendor == "openai" and self.auth_method_for(vendor) == "chatgpt":
            # A ChatGPT login uses the Codex backend's catalog, not the API-key
            # preset: its first live entry, and a saved model only while the
            # catalog still has it.
            if isinstance(configured, str) and not model_discovery.rejected_for_oauth(
                vendor, "chatgpt", configured
            ):
                return configured
            return model_discovery.codex_default_model()
        if vendor == "gemini" and self.auth_method_for(vendor) == "google_oauth":
            # Same rule for a Google sign-in, against its Code Assist list.
            if isinstance(configured, str) and not model_discovery.rejected_for_oauth(
                vendor, "google_oauth", configured
            ):
                return configured
            return model_discovery.codeassist_default_model()
        if isinstance(configured, str) and configured:
            return configured
        preset = self.preset_or_none(vendor)
        return preset.default_model if preset else ""

    def is_configured(self, vendor: str) -> bool:
        """True when this machine has *some* credential for ``vendor``.

        An expired OAuth session still counts as configured — it is a session
        that needs renewing, not an absent one — and :meth:`auth_status` is
        what tells the two apart for a surface that shows it.
        """
        if vendor in self._providers:
            return True
        config = self.vendor_config(vendor)
        preset = self.preset_or_none(vendor)
        # A keyless vendor (the self-hosted OpenAI-compatible ``local`` one and
        # its vLLM/Ollama/LM Studio variants) is configured by what it points
        # at, not by a credential: a saved ``base_url`` or ``model`` is the
        # whole setup, and reporting it as unconfigured is what made the setup
        # wizard print ``[inactive]`` next to a provider the user had finished
        # configuring and selected as the default.
        if preset is not None and not preset.key_required:
            if config.get("base_url") or config.get("model"):
                return True
        if self.auth_method_for(vendor) in OAUTH_AUTH_METHODS:
            return bool(
                config.get("access_token")
                or config.get("oauth_token")
                or config.get("token")
                or self.auth_method_for(vendor) == "google_adc"
            )
        if isinstance(config.get("oauth_token"), str) and config.get("oauth_token"):
            return True
        return bool(self.api_key_for(vendor))

    def auth_status(self, vendor: str) -> AuthStatus:
        """``"unconfigured" | "active" | "expired"`` for ``vendor``.

        ``expired`` means the stored OAuth session is past (or within the
        refresh skew of) its expiry.  It is still renewable without the user
        typing anything as long as a refresh token is stored, so surfaces show
        it as a state, not an error; only a refresh that *fails* asks for a new
        login (``auth_expired``).
        """
        if not self.is_configured(vendor):
            return "unconfigured"
        config = self.vendor_config(vendor)
        method = self.auth_method_for(vendor)
        if method not in OAUTH_AUTH_METHODS or method == "google_adc":
            # google_adc has no token of ours: gcloud owns the refresh.
            return "active"
        expires_at = config.get("expires_at")
        if not isinstance(expires_at, int | float):
            return "active"
        return "expired" if float(expires_at) <= time.time() + REFRESH_SKEW_SEC else "active"

    def configure(self, vendor: str, config: dict[str, Any]) -> dict[str, Any]:
        """Merge ``config`` into ``settings.providers[vendor]`` and return it.

        Persisting to ``settings.json`` is the caller's job (the RPC handler
        knows the daemon's :class:`~snowpea_core.config.paths.Paths`).
        """
        merged = {**self.vendor_config(vendor)}
        for key, value in config.items():
            if value is None:
                merged.pop(key, None)
            elif key == "context_windows" and isinstance(value, dict):
                # Per-model windows merge entry by entry: a model set to null
                # loses its override and the others stay (1.42.0).
                kept = {
                    str(model): int(window)
                    for model, window in (merged.get("context_windows") or {}).items()
                    if isinstance(window, int | float) and window > 0
                }
                for model, window in value.items():
                    if window is None:
                        kept.pop(str(model), None)
                    elif _as_positive_int(window) is not None:
                        kept[str(model)] = int(window)
                if kept:
                    merged[key] = kept
                else:
                    merged.pop(key, None)
            else:
                merged[key] = value
        if vendor not in PRESETS:
            # A name nothing knows is only acceptable when the block says what
            # it is: ``preset: local`` (or ``openai-compatible``) declares a
            # self-hosted server, and anything else is a typo we must refuse
            # rather than silently persist as a vendor that can never answer.
            if not is_local_vendor_config(merged):
                raise ProviderError("invalid_params", f"unknown provider vendor: {vendor}")
            try:
                validate_custom_vendor_id(vendor)
            except ValueError as exc:
                raise ProviderError("invalid_params", str(exc)) from None
        self.settings.providers[vendor] = merged
        self.settings.set_section("providers")
        return merged

    def remove(self, vendor: str) -> bool:
        """Forget ``vendor`` entirely: its block, its profiles, its assignments.

        Removing only ``providers.<vendor>`` would leave ``models.profiles``
        pointing at a server that no longer exists, which is how a deleted
        provider comes back as ``unknown provider vendor`` on the next prompt.
        Returns False when there was nothing to remove.
        """
        removed = self.settings.providers.pop(vendor, None) is not None
        if removed:
            self.settings.set_section("providers")
        if self.settings.providers.get("default") == vendor:
            self.settings.providers.pop("default", None)
        stale = {
            pid
            for pid, profile in self.settings.models.profiles.items()
            if profile.provider == vendor
        }
        if stale:
            self.settings.set_section("models", "agents")
        for pid in stale:
            self.settings.models.profiles.pop(pid, None)
            removed = True
        if self.settings.models.default in stale:
            self.settings.models.default = None
        self.settings.agents.models = {
            agent: pid for agent, pid in self.settings.agents.models.items() if pid not in stale
        }
        return removed

    def save(self) -> bool:
        """Write ``settings.json`` when a :class:`Paths` is bound; else do nothing."""
        if self.paths is None:
            return False
        try:
            self.settings.save(self.paths)
        except OSError as exc:  # pragma: no cover - disk failure
            log.warning("could not persist settings.json: %s", exc)
            return False
        if self.on_saved is not None:
            self.on_saved()
        return True

    # -- model discovery -----------------------------------------------
    async def list_models(self, vendor: str, *, refresh: bool = False) -> list[str]:
        """Model ids ``vendor``'s endpoint offers (M3 contract §2, model discovery)."""
        return (await self.model_listing(vendor, refresh=refresh)).models

    async def model_listing(
        self, vendor: str, *, refresh: bool = False, transport: Any = None
    ) -> model_discovery.ModelListing:
        """The catalog *and* which rung answered — live, settings, cache, curated.

        Every surface that lists models goes through here, so the wizard, the
        ``provider.models`` RPC, ``snowpea provider models`` and the TUI
        ``/model`` picker cannot disagree about what an account can run, or
        about whether the list is the vendor's own answer or a fallback.
        """
        auth_method = self.auth_method_for(vendor)
        preset = self.preset(vendor)

        def remember(credentials: dict[str, Any]) -> None:
            """Keep a token refreshed during discovery instead of burning it."""
            self.settings.providers[vendor] = {**self.vendor_config(vendor), **credentials}

        return await model_discovery.resolve_models(
            vendor,
            preset=preset,
            auth_method=auth_method,
            api_key=self.api_key_for(vendor),
            base_url=self.base_url_for(vendor),
            credentials=self.vendor_config(vendor),
            home=self.paths.home if self.paths is not None else resolve_home(),
            refresh=refresh,
            transport=transport,
            on_credentials=remember,
        )

    # -- key verification (1.75.0, providerKeyVerify) ------------------
    def verify_target(self, vendor: str) -> _VerifyTarget | None:
        """What a key check for ``vendor`` would send, or ``None`` when none applies.

        Only a vendor that authenticates with a key (or a keyless local server)
        is checked: an OAuth sign-in has its own refresh and login errors, and a
        provider registered in-process (tests, the scripted fake) has no vendor
        to ask.
        """
        if vendor in self._providers or vendor == FAKE_PREFIX:
            return None
        if (os.environ.get("SNOWPEA_PROVIDER") or "").strip():
            return None
        preset = self.preset_or_none(vendor)
        if preset is None or not self.is_configured(vendor):
            return None
        if self.auth_method_for(vendor) in OAUTH_AUTH_METHODS:
            return None
        api_key = self.api_key_for(vendor)
        if not api_key and preset.key_required:
            return None
        base_url = self.base_url_for(vendor)
        return _VerifyTarget(
            fingerprint=key_verify.fingerprint(vendor, base_url, api_key),
            preset=preset,
            api_key=api_key,
            base_url=base_url,
            model=self.model_for(vendor),
        )

    def verify_state(self, vendor: str) -> key_verify.VerifyResult | None:
        """The cached answer for the stored key, ``unchecked`` when none; ``None`` if n/a."""
        target = self.verify_target(vendor)
        if target is None:
            return None
        found = key_verify.cached(target.fingerprint)
        if found is not None:
            return found
        if not key_verify.enabled():
            return key_verify.VerifyResult("unchecked", "", None, "disabled")
        pending = key_verify.inflight(target.fingerprint) is not None
        return key_verify.VerifyResult("unchecked", "", None, "pending" if pending else "")

    def verify_wire(self, vendor: str) -> ProviderVerify | None:
        state = self.verify_state(vendor)
        return ProviderVerify.model_validate(state.wire()) if state is not None else None

    def verify_task(
        self, vendor: str, *, refresh: bool = False, transport: Any = None
    ) -> asyncio.Task[key_verify.VerifyResult] | None:
        """The running check for ``vendor``'s key, started if needed; ``None`` if n/a
        or (without ``refresh``) already answered."""
        target = self.verify_target(vendor)
        if target is None or (transport is None and not key_verify.enabled()):
            return None
        if not refresh and key_verify.cached(target.fingerprint) is not None:
            return None
        running = key_verify.inflight(target.fingerprint)
        if running is not None and not refresh:
            return running

        async def run() -> key_verify.VerifyResult:
            result = await key_verify.verify_credentials(
                target.preset,
                api_key=target.api_key,
                base_url=target.base_url,
                model=target.model,
                transport=transport,
            )
            key_verify.remember(target.fingerprint, result)
            return result

        task = asyncio.ensure_future(run())
        key_verify.track(target.fingerprint, task)
        return task

    async def verify(
        self, vendor: str, *, refresh: bool = False, transport: Any = None
    ) -> key_verify.VerifyResult:
        """Ask the vendor about the stored key (cached unless ``refresh``)."""
        task = self.verify_task(vendor, refresh=refresh, transport=transport)
        if task is not None:
            return await asyncio.shield(task)
        state = self.verify_state(vendor)
        if state is not None:
            return state
        method = self.auth_method_for(vendor)
        if method in OAUTH_AUTH_METHODS:
            return key_verify.VerifyResult("unchecked", "signed in with OAuth", None, "oauth")
        return key_verify.VerifyResult("unchecked", "no API key is stored", None, "no_key")

    async def verify_draft(
        self, vendor: str, config: dict[str, Any], *, transport: Any = None
    ) -> key_verify.VerifyResult | None:
        """Check the key ``config`` would leave ``vendor`` with, before anything is stored.

        A copy of the settings takes the change, so a key the vendor refuses
        never reaches this registry.  ``None`` when nothing is checked: an
        OAuth vendor, a provider registered in-process, or a change the copy
        refuses (the real save then reports why).
        """
        if vendor in self._providers:
            return None
        draft = ProviderRegistry(self.settings.model_copy(deep=True), self.paths)
        try:
            draft.configure(vendor, config)
        except ProviderError:
            return None
        if draft.verify_target(vendor) is None:
            return None
        return await draft.verify(vendor, refresh=True, transport=transport)

    def rejected_key(self, vendor: str) -> key_verify.VerifyResult | None:
        """The cached refusal of ``vendor``'s stored key, else ``None``."""
        state = self.verify_state(vendor)
        return state if state is not None and state.state == "invalid" else None

    def refuse_rejected_key(self, vendor: str) -> None:
        """Raise the clear ``invalid_key`` error when the vendor refused the stored key."""
        state = self.rejected_key(vendor)
        if state is not None:
            raise self.invalid_key_error(vendor, state)

    def invalid_key_error(self, vendor: str, state: key_verify.VerifyResult) -> ProviderError:
        preset = self.preset_or_none(vendor)
        text = key_verify.rejected_message(preset.label if preset else vendor)
        if state.message:
            text = f"{text} ({state.message})"
        return ProviderError(
            "invalid_params",
            text,
            {"reason": "invalid_key", "vendor": vendor, "verify": state.wire()},
        )

    def note_auth_failure(self, vendor: str, detail: str) -> key_verify.VerifyResult | None:
        """A chat or listing on ``vendor`` was refused with a 401: remember it.

        Returns the recorded answer, or ``None`` when ``vendor`` is not a
        key-authenticated one (an OAuth session words its own errors).
        """
        target = self.verify_target(vendor)
        if target is None:
            return None
        message = key_verify.redact(detail, target.api_key)[:300]
        result = key_verify.VerifyResult("invalid", message, time.time(), "auth")
        key_verify.remember(target.fingerprint, result)
        return result

    # -- context windows (CORE-context) --------------------------------
    def window_info(self, vendor: str, model: str | None = None) -> WindowInfo:
        """Context window of ``vendor``/``model`` and where it came from, no I/O.

        A window is never unknown (1.42.0).  The first source that has one
        wins: ``providers.<v>.context_windows[<model>]``, then
        ``providers.<v>.context_window`` (both ``settings``), what the server
        reported (``server``), what a refusal named (``error``), the static
        table and catalog (``catalog``), else an assumed 131072 (``assumed``).
        What requests taught us then moves a non-``settings`` window: up to the
        largest prompt that went through, and below the smallest one refused
        for its length (``learned``).
        """
        config = self.vendor_config(vendor)
        resolved_model = self.model_for(vendor, model)
        base_url = (self.base_url_for(vendor) or "").rstrip("/")
        context_windows.bind_store(self.paths.home if self.paths is not None else None)
        lower, upper = context_windows.bounds_get(vendor, base_url, resolved_model)
        per_model = config.get("context_windows")
        override = (
            _as_positive_int(per_model.get(resolved_model))
            if isinstance(per_model, dict)
            else None
        )
        if override is not None:
            return WindowInfo(override, "settings", lower, upper, scope="model")
        override = _as_positive_int(config.get("context_window"))
        if override is not None:
            return WindowInfo(override, "settings", lower, upper, scope="vendor")
        window: int | None = None
        source = "assumed"
        learned_error = context_windows.error_window(vendor, base_url, resolved_model)
        if learned_error is not None:
            window, source = learned_error, "error"
        if window is None:
            hit, cached = context_windows.cache_get(vendor, base_url, resolved_model)
            if hit and cached is not None:
                window, source = cached, "server"
        if window is None:
            # Expired, not unknown: what the server said still beats the family
            # default until it can be asked again.
            known = context_windows.last_known(vendor, base_url, resolved_model)
            if known is not None:
                window, source = known, "server"
        if window is None:
            table = self._table_window(vendor, resolved_model)
            if table is not None:
                window, source = table, "catalog"
        if window is None:
            window, source = context_windows.ASSUMED_WINDOW, "assumed"
        moved, changed = context_windows.apply_bounds(window, lower, upper)
        if changed:
            window, source = moved, "learned"
        return WindowInfo(window, source, lower, upper)

    def context_window(self, vendor: str, model: str | None = None) -> int:
        """Context window of ``vendor``/``model`` in tokens, without any I/O.

        See :meth:`window_info` for the order of sources.  A ``local`` window
        already discovered from the server is served from cache here;
        :meth:`resolve_context_window` is the one that may go and ask.
        """
        return self.window_info(vendor, model).window

    def window_map(self, vendor: str, models: list[str]) -> dict[str, WindowInfo]:
        """``window_info`` for each of ``models`` (no I/O), for ``provider.models``."""
        return {model: self.window_info(vendor, model) for model in models}

    def learn_context_window(self, vendor: str, model: str | None, window: int) -> None:
        """Keep a window a server named in a refusal; it beats any table entry."""
        resolved = self.model_for(vendor, model)
        base = (self.base_url_for(vendor) or "").rstrip("/")
        context_windows.bind_store(self.paths.home if self.paths is not None else None)
        context_windows.remember_error_window(vendor, base, resolved, int(window))

    def note_prompt_accepted(self, vendor: str, model: str | None, tokens: int) -> None:
        """A prompt of ``tokens`` went through: the window is at least that."""
        resolved = self.model_for(vendor, model)
        base = (self.base_url_for(vendor) or "").rstrip("/")
        context_windows.bind_store(self.paths.home if self.paths is not None else None)
        context_windows.note_accepted(vendor, base, resolved, int(tokens))

    def note_prompt_refused(self, vendor: str, model: str | None, tokens: int) -> None:
        """A prompt of ``tokens`` was refused for its length: the window is below that."""
        resolved = self.model_for(vendor, model)
        base = (self.base_url_for(vendor) or "").rstrip("/")
        context_windows.bind_store(self.paths.home if self.paths is not None else None)
        context_windows.note_refused(vendor, base, resolved, int(tokens))

    async def reset_context_window(
        self, vendor: str, model: str | None = None
    ) -> tuple[WindowInfo, bool]:
        """Clear learned data for ``vendor``/``model`` and probe a local server again."""
        resolved = self.model_for(vendor, model)
        base = (self.base_url_for(vendor) or "").rstrip("/")
        context_windows.bind_store(self.paths.home if self.paths is not None else None)
        cleared = context_windows.clear_learned(vendor, base, resolved)
        if self.is_local_style(vendor):
            await self.resolve_context_window(vendor, model, refresh=True)
        return self.window_info(vendor, model), cleared

    def _table_window(self, vendor: str, model: str) -> int | None:
        """The window no server was asked for: the table and the catalog.

        The static table is matched by family prefix ("glm-5" also covered
        glm-5.1, 200k, with the 1M of glm-5.3); models.dev lists each hosted
        model exactly but also beta-only windows (1M Claude).  The smaller of
        the two wins: too large never compacts and then overflows, too small
        only compacts early.  A self-hosted server serves whatever it was
        started with, so no catalog describes it.
        """
        preset = self.preset_or_none(vendor)
        if preset is None:
            return None
        table = preset.context_window(model)
        if self.is_local_style(vendor):
            # A self-hosted server serves whatever it was started with; a big
            # hosted family default (deepseek-v4 = 1M) must not stand in for it
            # when the server could not be asked.
            if table is not None and table > UNVERIFIED_LOCAL_WINDOW:
                return UNVERIFIED_LOCAL_WINDOW
            return table
        home = self.paths.home if self.paths is not None else None
        listed = context_windows.catalog_window(vendor, model, home)
        if listed is None or table is None:
            return listed if listed is not None else table
        return min(listed, table)

    # -- output budget and thinking (CORE-reasoning-budget) ------------
    def max_tokens_for(self, vendor: str, model: str | None = None) -> int:
        """Output tokens one call to ``vendor``/``model`` may produce.

        ``settings.providers.<vendor>.max_tokens`` overrides the global
        ``agent.max_tokens``; either way the answer is clamped to what the
        model actually accepts, because a budget above a vendor's ceiling is
        an HTTP 400 rather than a longer answer.
        """
        override = _as_positive_int(self.vendor_config(vendor).get("max_tokens"))
        budget = override if override is not None else self.settings.agent.max_tokens
        return context_windows.clamp_output_tokens(self.model_for(vendor, model), int(budget))

    def supports_effort(self, vendor: str) -> bool:
        """True when ``vendor``'s API takes a reasoning-effort setting.

        A local-style server is opt-in: ``providers.<name>.effort_param: true``
        says this one accepts ``reasoning_effort``.  Most do not — vLLM passes
        it to the template, which either ignores it or 400s depending on the
        model — so sending it by default would break working setups.
        """
        preset = self.preset_or_none(vendor)
        return bool(preset is not None and preset.supports_effort)

    def efforts_for(self, vendor: str, model: str | None = None) -> list[str]:
        """The effort tiers ``vendor``/``model`` offers; ``[]`` = no effort setting.

        A known model profile (``agent.effortMap`` or built in) wins, and makes
        effort work on a self-hosted server even without ``effort_param``.
        Otherwise the vendor decides: Anthropic and Gemini take a thinking
        budget (all four tiers), the ChatGPT-login Codex backend has its own
        four, an OpenAI-style API has three (no ``max``), and a vendor or model
        that takes none offers none.
        """
        resolved = self.model_for(vendor, model)
        profile = effort_scale.model_profile(self.settings, vendor, resolved)
        if profile is not None:
            return profile.available()
        if self.preset_or_none(vendor) is None:
            # A vendor with no preset (a test double, a plugin transport): not
            # known to lack effort, so it is not reported as unsupported.
            return list(effort_scale.EFFORTS)
        if not self.supports_effort(vendor):
            return []
        if vendor in ("anthropic", "gemini"):
            return list(effort_scale.EFFORTS)
        if vendor == "openai":
            from snowpea_core.providers import openai_oauth

            if openai_oauth.is_chatgpt_auth(self.vendor_config("openai")):
                return list(effort_scale.EFFORTS)
        preset = self.preset_or_none(vendor)
        if preset is not None and preset.local_style:
            return ["low", "medium", "high"]
        if effort_scale.supports_openai_effort(resolved):
            return ["low", "medium", "high"]
        return []

    def effort_for(
        self,
        vendor: str,
        model: str | None = None,
        *,
        session_effort: str | None = None,
        override: str | None = None,
    ) -> tuple[str, str]:
        """``(effort, source)`` in force for ``vendor``/``model`` (CORE-effort).

        The chain lives in :func:`snowpea_core.providers.effort.resolve`; this
        is the binding that knows which model a bare vendor resolves to.
        """
        return effort_scale.resolve(
            self.settings,
            vendor,
            self.model_for(vendor, model),
            session_effort=session_effort,
            override=override,
        )

    # -- vision (CORE-vision) ------------------------------------------
    def vision_for(self, vendor: str, model: str | None = None) -> bool | None:
        """Whether ``vendor``/``model`` may be sent images.

        ``True``/``False`` are answers; ``None`` means "nobody knows yet, and
        this is a server we may ask" — the adapter then sends the images once
        and remembers what came back.  Only a local-style vendor ever gets
        ``None``: a hosted catalog is knowable, and probing it would spend a
        real request to learn something the name already implies.

        The single source for the tool gates and every transport, in order:
        what the provider's own model listing/metadata said (the Codex list's
        ``input_modalities``, OpenRouter's ``architecture.input_modalities``,
        Ollama's ``capabilities``, …), then ``providers.<vendor>.vision``
        settings, then models.dev, then the name hints.
        """
        resolved = self.model_for(vendor, model)
        listed = self._listed_vision(vendor, resolved)
        if listed is not None:
            return listed
        configured = vision_scale.settings_override(self.vendor_config(vendor), resolved)
        if configured is not None:
            return configured
        from_catalog = self._models_dev_vision(vendor, resolved)
        if from_catalog is not None:
            return from_catalog
        if content_parts.vision_from_name(vendor, resolved):
            return True
        if not self.is_local_style(vendor):
            # An unrecognised hosted model degrades to the text fallback, as it
            # always has: a 400 there costs a request and tells us nothing the
            # vendor's own catalog would not have.
            return False
        learned = self._vision_memory().get(vendor, self.base_url_for(vendor) or "", resolved)
        return learned

    def _listed_vision(self, vendor: str, model: str) -> bool | None:
        """What the provider's model listing said, in memory or in its disk cache."""
        auth_method = self.auth_method_for(vendor)
        if vendor == "openai" and auth_method == "chatgpt":
            info = model_discovery.codex_model_info(model) or {}
            said = info.get("vision")
        else:
            preset = self.preset_or_none(vendor)
            base = (
                model_discovery.listing_base(preset, self.base_url_for(vendor))
                if preset is not None
                else ""
            )
            said = model_discovery.listed_vision(base).get(model)
        if isinstance(said, bool):
            return said
        home = self.paths.home if self.paths is not None else resolve_home()
        cached = model_discovery.read_cache_vision(
            model_discovery.cache_path(home, vendor, auth_method)
        )
        return cached.get(model)

    def _vision_memory(self) -> vision_scale.VisionMemory:
        """The learned-capability store, pointed at this machine's home."""
        home = self.paths.home if self.paths is not None else None
        if home is not None and vision_scale.MEMORY.home != home:
            vision_scale.MEMORY.home = home
            vision_scale.MEMORY.clear()
        return vision_scale.MEMORY

    def forget_vision(self, vendor: str, model: str | None = None) -> tuple[str, bool]:
        """Forget the learned answer for ``vendor``/``model``; ``(model, had_one)``."""
        resolved = self.model_for(vendor, model)
        gone = self._vision_memory().forget(vendor, self.base_url_for(vendor) or "", resolved)
        return resolved, gone

    def remember_vision(self, vendor: str, model: str | None, vision: bool) -> None:
        """Record what a try-once probe found, so it is asked at most once."""
        self._vision_memory().remember(
            vendor, self.base_url_for(vendor) or "", self.model_for(vendor, model), vision
        )

    def _models_dev_vision(self, vendor: str, model: str) -> bool | None:
        """The public catalog's answer, from the disk cache only (no I/O)."""
        home = self.paths.home if self.paths is not None else resolve_home()
        catalog = model_discovery.models_dev_cached(home)
        return vision_scale.from_models_dev(
            catalog, model_discovery.MODELS_DEV_IDS.get(vendor, ()), model
        )

    def vision_map(self, vendor: str, models: list[str]) -> dict[str, bool]:
        """``{model: can_see}`` for the ids a picker is about to show.

        Only the models with a *known* answer appear; a missing key means "not
        known yet", which is what a surface draws as no badge rather than as a
        crossed-out eye.
        """
        known: dict[str, bool] = {}
        for name in models:
            answer = self.vision_for(vendor, name)
            if answer is not None:
                known[name] = answer
        return known

    def thinking_for(self, vendor: str) -> str:
        """``"on"`` | ``"off"`` | ``"auto"`` for ``vendor``.

        ``settings.providers.<vendor>.thinking`` wins over ``agent.thinking``;
        an unrecognised value is read as ``"auto"`` rather than refused, so a
        typo degrades to today's behaviour instead of failing every turn.
        """
        configured = self.vendor_config(vendor).get("thinking")
        if not isinstance(configured, str) or not configured:
            configured = self.settings.agent.thinking
        return configured if configured in THINKING_CHOICES else "auto"

    async def resolve_context_window(
        self, vendor: str, model: str | None = None, *, refresh: bool = False
    ) -> int:
        """Like :meth:`context_window`, but asks a ``local`` server when it must.

        Only the ``local`` vendor is queried: every hosted vendor publishes a
        fixed window that the static table already carries, and a round trip
        per turn to learn a constant would be pure latency.  The answer (even
        a negative one) is cached, so at most one lookup per model per TTL.
        """
        info = self.window_info(vendor, model)
        if info.source == "settings":
            return info.window
        resolved_model = self.model_for(vendor, model)
        if not self.is_local_style(vendor):
            return info.window
        base_url = (self.base_url_for(vendor) or "").rstrip("/")
        if not base_url or model_discovery.is_placeholder(resolved_model):
            return info.window
        if not refresh:
            hit, _cached = context_windows.cache_get(vendor, base_url, resolved_model)
            if hit:
                return info.window
        discovered = await context_windows.discover_window(
            base_url, resolved_model, api_key=self.api_key_for(vendor)
        )
        if discovered is not None:
            context_windows.remember_discovered(vendor, base_url, resolved_model, discovered)
            return self.window_info(vendor, model).window
        # The server could not be asked this time. Keep what it said before if
        # it ever answered; only a model never seen falls back to the table.
        known = context_windows.last_known(vendor, base_url, resolved_model)
        fallback = known if known is not None else self._table_window(vendor, resolved_model)
        context_windows.remember_failure(vendor, base_url, resolved_model, fallback)
        return self.window_info(vendor, model).window

    async def resolve_model(self, vendor: str, model: str | None = None) -> str:
        """Like :meth:`model_for`, but never returns a placeholder.

        When the configured model is a placeholder (the ``local`` preset ships
        ``local-model``, which no server recognises) the endpoint is asked for
        its list and the first id wins.  The choice is persisted so the next
        prompt costs no round trip.
        """
        resolved = self.model_for(vendor, model)
        if not model_discovery.is_placeholder(resolved):
            return resolved
        try:
            available = await self.list_models(vendor)
        except ProviderError as exc:
            raise ProviderError(
                "model_not_configured",
                f"{vendor}: no model configured and the server could not be asked "
                f"({exc}); {NO_MODEL_HINT}",
            ) from exc
        available = [name for name in available if not model_discovery.is_placeholder(name)]
        if not available:
            raise ProviderError(
                "model_not_configured",
                f"{vendor}: no model configured and {self.base_url_for(vendor)} listed "
                f"none; {NO_MODEL_HINT}",
            )
        picked = available[0]
        self.configure(vendor, {"model": picked})
        self.save()
        log.info("%s: auto-selected model %s", vendor, picked)
        return picked

    # -- resolution ----------------------------------------------------
    def get(self, vendor: str | None = None, model: str | None = None) -> ChatProvider:
        """Return a provider for ``vendor``/``model`` (M3 contract §2)."""
        env = (os.environ.get("SNOWPEA_PROVIDER") or "").strip()
        if env:
            env_vendor, env_model = _split_env(env)
            if env_vendor == FAKE_PREFIX:
                return FakeProvider.from_env(env)
            vendor, model = env_vendor, model or env_model

        name = vendor or self.default_vendor()
        explicit = self._providers.get(name)
        if explicit is not None:
            return explicit  # type: ignore[no-any-return]
        if name == FAKE_PREFIX:
            return FakeProvider()
        return self.build(name, model)

    def _oauth_saver(self, vendor: str) -> Callable[[dict[str, Any]], None]:
        """Persist credentials a transport refreshed, so the renewal survives.

        A refresh that is not written back is one round trip saved and then
        paid for again on the next process start; the transports hand the
        merged record here the moment they get it.
        """

        def save(credentials: dict[str, Any]) -> None:
            self.configure(vendor, dict(credentials))
            self.save()

        return save

    def _oauth_provider(self, vendor: str, resolved_model: str) -> ChatProvider | None:
        """The adapter an OAuth session needs, or ``None`` for an API key.

        A ChatGPT or Google sign-in cannot use the vendor's ordinary endpoint —
        ``api.openai.com`` rejects a subscription token outright, and Gemini's
        API-key host has no notion of a Google account — so those sessions are
        routed to the backend their own CLI uses (CORE-codex-login).
        """
        config = self.vendor_config(vendor)
        if vendor == "openai":
            from snowpea_core.providers import openai_oauth

            if openai_oauth.is_chatgpt_auth(config):
                from snowpea_core.providers.codex_transport import CodexProvider

                credentials = openai_oauth.normalize_stored_credentials(config)
                model = resolved_model
                # Only an API-key model id (gpt-4.1) is dropped.  A model the
                # account's own Codex catalog offers must be sent as chosen,
                # even when this build has never heard of it — the live list is
                # where new and preview models turn up first.
                if model_discovery.rejected_for_oauth(vendor, "chatgpt", model):
                    model = ""
                return CodexProvider(
                    credentials,
                    model=model or None,
                    reasoning_effort=str(config.get("reasoning_effort") or "") or None,
                    on_credentials=self._oauth_saver(vendor),
                    # The same answer the tool gates get, so a captured image
                    # is not swapped for the no-vision note on the way out.
                    vision=self.vision_for(vendor, model) if model else None,
                )
        if vendor == "gemini":
            from snowpea_core.providers import google_oauth

            if google_oauth.is_google_oauth(config):
                from snowpea_core.providers.gemini_codeassist_transport import CodeAssistProvider

                model = resolved_model
                if model_discovery.rejected_for_oauth(vendor, "google_oauth", model):
                    model = model_discovery.codeassist_default_model()
                return CodeAssistProvider(
                    dict(config),
                    model=model or None,
                    # As the Gemini CLI: a Workspace account names its project
                    # in settings, else in GOOGLE_CLOUD_PROJECT(_ID).
                    project_id=str(
                        config.get("project_id")
                        or os.environ.get("GOOGLE_CLOUD_PROJECT")
                        or os.environ.get("GOOGLE_CLOUD_PROJECT_ID")
                        or ""
                    )
                    or None,
                    on_credentials=self._oauth_saver(vendor),
                )
        return None

    def build(self, vendor: str, model: str | None = None) -> ChatProvider:
        """Instantiate the adapter a preset names, with resolved credentials."""
        preset = self.effective_preset(vendor, model)
        resolved_model = self.model_for(vendor, model)
        oauth = self._oauth_provider(vendor, resolved_model)
        if oauth is not None:
            return oauth
        api_key = self.api_key_for(vendor)
        if vendor == "openai" and not api_key:
            oauth_token = self.vendor_config(vendor).get("oauth_token")
            api_key = oauth_token if isinstance(oauth_token, str) and oauth_token else None
        base_url = self.base_url_for(vendor)
        if preset.adapter == "anthropic_native":
            from snowpea_core.providers.anthropic_native import AnthropicProvider

            return AnthropicProvider(
                api_key=api_key,
                model=resolved_model,
                base_url=base_url,
                **self._timeout_kwargs(),
            )
        if preset.adapter == "gemini_native":
            from snowpea_core.providers.gemini_native import GeminiProvider

            return GeminiProvider(
                preset,
                api_key=api_key,
                auth_method=str(self.vendor_config(vendor).get("auth_method") or "") or None,
                oauth_token=str(self.vendor_config(vendor).get("oauth_token") or "") or None,
                model=resolved_model,
                base_url=base_url,
                **self._timeout_kwargs(),
            )
        from snowpea_core.providers.openai_compat import OpenAICompatProvider

        resolver: Callable[[], Awaitable[str]] | None = None
        if model_discovery.is_placeholder(resolved_model):
            # Resolve at first use: the constructor is sync, discovery is not.
            async def _resolve() -> str:
                return await self.resolve_model(vendor, model)

            resolver = _resolve

        def learned(can_see: bool) -> None:
            """Persist what the try-once probe found (CORE-vision)."""
            self.remember_vision(vendor, model, can_see)

        return OpenAICompatProvider(
            preset,
            api_key=api_key,
            model=resolved_model,
            base_url=base_url,
            model_resolver=resolver,
            vision=self.vision_for(vendor, model),
            on_vision=learned,
            settings=self.settings,
            **self._timeout_kwargs(),
        )

    def _timeout_kwargs(self) -> dict[str, float]:
        """``agent.provider_timeout_sec`` as an adapter argument, or nothing (1.37.0)."""
        value = getattr(self.settings.agent, "provider_timeout_sec", None)
        return {"timeout": float(value)} if value else {}

    def default_vendor(self) -> str:
        """``settings.providers.default``, else the first configured vendor."""
        env = (os.environ.get("SNOWPEA_PROVIDER") or "").strip()
        if env:
            env_vendor, _ = _split_env(env)
            if env_vendor:
                return env_vendor
        profile = self.default_profile()
        known = set(self.known_vendors())
        if profile is not None and profile[0] in known:
            return profile[0]
        if profile is not None:
            # ``ModelProfile`` only checks that the strings are non-empty, so a
            # default profile naming a vendor that does not exist used to be
            # returned here ahead of every other candidate — bricking *every*
            # session, not just routed ones (CORE-model-assignment B-P1-3).
            log.warning(
                "models.default profile names unknown provider %r; "
                "falling back to the configured vendor",
                profile[0],
            )
        configured = self.settings.providers.get("default")
        if isinstance(configured, str) and configured:
            return configured
        for vendor in self.known_vendors():
            if self.is_configured(vendor):
                return vendor
        return DEFAULT_VENDOR

    # -- listing -------------------------------------------------------
    def list(self) -> list[ProviderInfo]:
        """Every known vendor with its models, auth methods and state."""
        default = self.default_vendor()
        infos: list[ProviderInfo] = []
        for vendor in self.known_vendors():
            preset = self.preset_or_none(vendor)
            if preset is None:  # pragma: no cover - known_vendors only yields describable ids
                continue
            config = self.vendor_config(vendor)
            # The same rungs ``model_listing`` uses, minus the live one: a
            # synchronous listing may not make eleven HTTP calls, but it must
            # not contradict the picker either, so a catalog discovered live
            # once is served from the cache here.
            models = model_discovery.offline_models(
                vendor,
                self.auth_method_for(vendor),
                config,
                home=self.paths.home if self.paths is not None else resolve_home(),
            )
            base_url = ""
            variant = ""
            if preset.local_style:
                raw_url = config.get("base_url")
                if isinstance(raw_url, str):
                    base_url = raw_url.strip()
                if not base_url and preset.base_url:
                    base_url = preset.base_url
                raw_variant = config.get("variant")
                if isinstance(raw_variant, str):
                    variant = raw_variant.strip()
                if not variant and preset.variant:
                    variant = preset.variant
            infos.append(
                ProviderInfo(
                    vendor=vendor,
                    label=preset.label,
                    defaultModel=self.model_for(vendor),
                    models=models,
                    configured=self.is_configured(vendor),
                    default=vendor == default,
                    authMethods=list(preset.auth_methods),
                    authStatus=self.auth_status(vendor),
                    preset="local" if preset.local_style else vendor,
                    custom=vendor not in PRESETS,
                    baseUrl=base_url,
                    defaultBaseUrl=preset.base_url or "",
                    variant=variant,
                    supportsEffort=preset.supports_effort,
                    hiddenModels=model_discovery.hidden_models(config),
                    verify=self.verify_wire(vendor),
                )
            )
        return infos


__all__ = ["FAKE_PREFIX", "NO_MODEL_HINT", "ProviderRegistry"]
