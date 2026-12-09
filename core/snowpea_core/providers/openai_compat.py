"""OpenAI-compatible ``/chat/completions`` adapter (M3 contract §2).

Nine of the eleven vendors speak this dialect: OpenAI, OpenRouter, xAI, GLM,
MiniMax, Kimi, DeepSeek, Qwen and any local vLLM / Ollama / LM Studio server.
The differences between them live in
:mod:`snowpea_core.providers.presets` (base URL, headers, parallel tool calls)
and are applied by :mod:`snowpea_core.providers.normalize`; this module only
does HTTP and SSE framing.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from snowpea_core.providers import content, replay, routing
from snowpea_core.providers import effort as effort_scale
from snowpea_core.providers import models as model_discovery
from snowpea_core.providers import vision as vision_scale
from snowpea_core.providers.base import ChatMessage, ProviderError, StreamEvent, ToolSpec
from snowpea_core.providers.normalize import OpenAIStreamNormalizer, build_openai_request
from snowpea_core.providers.presets import PRESETS, VendorPreset

log = logging.getLogger("snowpea.providers.openai_compat")

DEFAULT_TIMEOUT = 300.0

#: Pause before replaying a refused picture request as text; a gateway that
#: limits to one call per second would answer the immediate replay with a 429.
OPAQUE_REPLAY_PAUSE_SEC = 1.5
DONE = "[DONE]"


_IMAGE_DECODE_REJECTION = re.compile(
    r"failed to load image|cannot identify image|invalid image|image file is truncated"
    r"|unable to (?:decode|process) image|could not (?:decode|process) image",
    re.IGNORECASE,
)


def _is_image_decode_rejection(detail: str) -> bool:
    """True when a 400 says the server could not decode an image in the request."""
    return bool(_IMAGE_DECODE_REJECTION.search(detail))


_OPAQUE_REJECTION = re.compile(r"invalid request to model|invalid[_ ]request[^a-z_]*$", re.I)


def _is_opaque_rejection(detail: str) -> bool:
    """True for a 400 that names nothing: "invalid request to model" and the like."""
    return bool(_OPAQUE_REJECTION.search(detail.strip().rstrip('"}').strip()))


def _is_image_count_rejection(detail: str) -> bool:
    """True when a local VLM refused the request for carrying too many images."""
    lowered = detail.lower()
    return "image" in lowered and ("at most" in lowered or "too many" in lowered)


class OpenAICompatProvider:
    """Streaming ``ChatProvider`` for any OpenAI-compatible endpoint."""

    #: ``chat_template_kwargs`` reaches every server in this dialect, so the
    #: agent loop may ask this adapter to turn thinking off.
    supports_thinking_option = True
    #: And how hard to think, for the vendors and models that take it.
    supports_effort_option = True

    def __init__(
        self,
        preset: VendorPreset | str = "openai",
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        model_resolver: Callable[[], Awaitable[str]] | None = None,
        vision: bool | None = None,
        on_vision: Callable[[bool], None] | None = None,
        settings: Any = None,
    ) -> None:
        resolved = PRESETS[preset] if isinstance(preset, str) else preset
        if (
            resolved.supports_prompt_cache_key
            and base_url
            and base_url.rstrip("/") != (resolved.base_url or "").rstrip("/")
        ):
            # A proxy configured in OpenAI's place may validate its parameters
            # strictly; only OpenAI's own endpoint is known to take the key.
            resolved = dataclasses.replace(resolved, supports_prompt_cache_key=False)
        #: For ``agent.effortMap``: per-model effort tiers (CORE-effort).
        self._settings = settings
        self.preset = resolved
        self.vendor = resolved.id
        self.model = model or resolved.default_model
        self._api_key = api_key
        self._base_url = (base_url or resolved.base_url or "").rstrip("/")
        self._headers = {**resolved.extra_headers, **(extra_headers or {})}
        self._timeout = timeout
        #: Called once, at first use, when :attr:`model` is still a placeholder.
        self._model_resolver = model_resolver
        #: ``True``/``False`` settle it; ``None`` means "try once and learn"
        #: — see :mod:`snowpea_core.providers.vision`.
        self._vision = vision
        self._on_vision = on_vision
        if not self._base_url:
            raise ProviderError("invalid_params", f"{self.vendor}: no base_url configured")
        if not api_key and resolved.key_required and not replay.is_replay():
            raise ProviderError("invalid_params", f"{self.vendor}: no API key configured")

    @property
    def replays_reasoning(self) -> bool:
        """True when this vendor reads a turn's earlier thinking back."""
        return bool(self.preset.reasoning_replay)

    def _tag(self) -> str:
        """``local (qwen3-8b)`` — every error names the vendor *and* the model."""
        return f"{self.vendor} ({self.model})" if self.model else self.vendor

    def _learned_vision(self, model: str, can_see: bool) -> None:
        """Record the probe's answer, in this adapter and on disk."""
        self._vision = can_see
        if self._on_vision is not None:
            self._on_vision(can_see)

    def _forget_vision(self, model: str) -> None:
        self._learned_vision(model, False)

    def _effort_for(self, model: str, effort: str | None) -> str | None:
        """The tier to send for ``model``, or ``None`` to send none.

        A known model profile (``agent.effortMap`` or built in) decides on its
        own: the tier is clamped to what the model has.  Otherwise three gates,
        all of which must pass: the vendor's API takes the field, this model's
        family takes it, and this model has not already refused it in this
        process.
        """
        if not effort:
            return None
        profile = effort_scale.model_profile(self._settings, self.vendor, model)
        if profile is not None:
            return effort_scale.clamp(effort_scale.normalize(effort), profile.available())
        if not self.preset.supports_effort:
            return None
        if not self.preset.local_style and not effort_scale.supports_openai_effort(model):
            # A self-hosted server opted in by configuration, so its model ids
            # are not matched against OpenAI's reasoning families.
            return None
        if effort_scale.UNSUPPORTED.refused(self.vendor, model):
            return None
        return effort_scale.normalize(effort)

    async def _retry(
        self, client: Any, body: dict[str, Any], normalizer: Any
    ) -> AsyncIterator[StreamEvent]:
        """Re-send a body the server refused, with the effort field removed."""
        async with client.stream("POST", "/chat/completions", json=body) as response:
            if response.status_code >= 400:
                detail = (await response.aread()).decode("utf-8", "replace")[:400]
                if response.status_code == 400 and _is_image_decode_rejection(detail):
                    raise ProviderError(
                        "image_rejected",
                        f"{self._tag()}: HTTP 400: the server could not read an "
                        f"image in the request: {detail[:200]}",
                    )
                raise ProviderError(
                    "internal", f"{self._tag()}: HTTP {response.status_code}: {detail}"
                )
            async for payload in sse_payloads(response):
                for event in normalizer.feed(payload):
                    yield event

    async def _ensure_model(self) -> str:
        """Resolve a placeholder model id before it can reach the server.

        ``local``'s preset default is ``local-model``, which every OpenAI-
        compatible server rejects with a 404; the registry hands us a resolver
        that asks ``GET /models`` and picks the first id instead.
        """
        if replay.is_replay():
            # Fixtures were recorded against whatever model id they name; there
            # is no server to ask and no request to protect.
            return self.model
        if model_discovery.is_placeholder(self.model) and self._model_resolver is not None:
            self.model = await self._model_resolver()
            self._model_resolver = None
        if model_discovery.is_placeholder(self.model):
            raise ProviderError(
                "model_not_configured",
                f"{self.vendor}: no model configured; run `snowpea setup provider`, "
                f"or pick one in a session with `/model <name>`",
            )
        return self.model

    # -- HTTP ---------------------------------------------------------
    def _client(self) -> httpx.AsyncClient:
        headers = {
            "content-type": "application/json",
            "accept": "text/event-stream",
            **self._headers,
        }
        if self.preset.local_style:
            # A self-hosted router keeps a session on one worker by this header,
            # which is what lets each round reuse the cached prefix.
            headers.update(routing.session_headers())
        if self._api_key:
            headers["authorization"] = f"Bearer {self._api_key}"
        kwargs: dict[str, Any] = {
            "base_url": self._base_url,
            "headers": headers,
            "timeout": self._timeout,
        }
        transport = replay.transport_for(self.vendor)
        if transport is not None:
            kwargs["transport"] = transport
        return httpx.AsyncClient(**kwargs)

    async def stream(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        max_tokens: int = 4096,
        thinking: str | None = None,
        effort: str | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream one assistant turn, normalised to :class:`StreamEvent`.

        ``response_format`` is sent only when the preset says the vendor takes
        it (:attr:`VendorPreset.supports_json_mode`); otherwise it is dropped.
        """
        model = await self._ensure_model()
        wanted = self._effort_for(model, effort)
        profile = effort_scale.model_profile(self._settings, self.vendor, model)
        # ``None`` is the optimistic case: nobody knows whether this server's
        # model can see, so the images go out and the answer teaches us
        # (CORE-vision).
        probing = self._vision is None and content.messages_have_images(messages)
        body = build_openai_request(
            self.preset,
            model,
            messages,
            tools,
            max_tokens=max_tokens,
            thinking=thinking,
            effort=wanted,
            vision=True if probing else self._vision,
            effort_profile=profile,
        )
        if response_format and self.preset.supports_json_mode:
            body["response_format"] = response_format
        normalizer = OpenAIStreamNormalizer(self.preset, tools)
        try:
            async with self._client() as client:
                async with client.stream("POST", "/chat/completions", json=body) as response:
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode("utf-8", "replace")[:400]
                        if response.status_code == 400 and _is_image_decode_rejection(detail):
                            # A picture in the history the server cannot decode.
                            # The loop finds it, stubs it in the stored history
                            # and asks again, so the session does not wedge.
                            raise ProviderError(
                                "image_rejected",
                                f"{self._tag()}: HTTP 400: the server could not read an "
                                f"image in the request: {detail[:200]}",
                            )
                        if (
                            probing
                            and response.status_code in vision_scale.REJECT_STATUSES
                            and not vision_scale.is_rejection(response.status_code, detail)
                            and _is_opaque_rejection(detail)
                        ):
                            # An opaque 400 ("invalid request to model") on the
                            # first request that carries pictures: try the same
                            # request as text.  If that works the pictures were
                            # the problem; if not, the original error stands and
                            # nothing is learned about the model.
                            # Some gateways allow one request per second.
                            await asyncio.sleep(OPAQUE_REPLAY_PAUSE_SEC)
                            replay = build_openai_request(
                                self.preset,
                                model,
                                messages,
                                tools,
                                max_tokens=max_tokens,
                                thinking=thinking,
                                effort=wanted,
                                effort_profile=profile,
                                vision=False,
                            )
                            try:
                                events = [e async for e in self._retry(client, replay, normalizer)]
                            except ProviderError as _replay_exc:
                                log.debug('text replay failed: %s', _replay_exc)
                                events = None
                            if events is not None:
                                self._forget_vision(model)
                                log.warning(
                                    "%s refused a request with images (%s) but took it as text; "
                                    "remembering text only",
                                    self._tag(),
                                    detail[:120],
                                )
                                for event in events:
                                    yield event
                                return
                        if probing and vision_scale.is_rejection(response.status_code, detail):
                            # The server cannot take image parts. Remember it,
                            # say so once, and finish the turn with the text
                            # fallback rather than failing it.
                            self._forget_vision(model)
                            log.warning(
                                "%s refused image content (%s); "
                                "falling back to the text description",
                                self._tag(),
                                detail[:120],
                            )
                            async for event in self._retry(
                                client,
                                build_openai_request(
                                    self.preset,
                                    model,
                                    messages,
                                    tools,
                                    max_tokens=max_tokens,
                                    thinking=thinking,
                                    effort=wanted,
                                    effort_profile=profile,
                                    vision=False,
                                ),
                                normalizer,
                            ):
                                yield event
                            return
                        if (
                            response.status_code == 400
                            and self.preset.local_style
                            and _is_image_count_rejection(detail)
                        ):
                            from snowpea_core.session import compaction

                            pruned = compaction.prune_request_images(messages)
                            if pruned is not messages:
                                async for event in self._retry(
                                    client,
                                    build_openai_request(
                                        self.preset,
                                        model,
                                        pruned,
                                        tools,
                                        max_tokens=max_tokens,
                                        thinking=thinking,
                                        effort=wanted,
                                        effort_profile=profile,
                                        vision=True if probing else self._vision,
                                    ),
                                    normalizer,
                                ):
                                    yield event
                                return
                        if wanted and effort_scale.UNSUPPORTED.is_unsupported_error(detail):
                            # The supported-model list is a guess about someone
                            # else's catalog; a wrong guess costs one retry, not
                            # every prompt from here on (CORE-effort).
                            effort_scale.UNSUPPORTED.remember(self.vendor, model)
                            body.pop("reasoning_effort", None)
                            async for event in self._retry(client, body, normalizer):
                                yield event
                            return
                        raise ProviderError(
                            "internal",
                            f"{self._tag()}: HTTP {response.status_code}: {detail}",
                        )
                    if probing:
                        # It took the images: never probe this one again.
                        self._learned_vision(model, True)
                    async for payload in sse_payloads(response):
                        for event in normalizer.feed(payload):
                            yield event
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            log.warning("%s stream failed: %s", self._tag(), exc)
            raise ProviderError(
                "internal", f"{self._tag()}: {type(exc).__name__}: {exc}"
            ) from exc
        for event in normalizer.finish():
            yield event


async def sse_payloads(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """Decode ``data:`` lines of an SSE response into JSON objects."""
    buffer: list[str] = []
    async for line in response.aiter_lines():
        stripped = line.strip()
        if not stripped:
            payload = _join(buffer)
            buffer.clear()
            if payload is not None:
                yield payload
            continue
        if stripped.startswith(":"):
            continue
        if stripped.startswith("data:"):
            buffer.append(stripped[5:].strip())
    payload = _join(buffer)
    if payload is not None:
        yield payload


def _join(buffer: list[str]) -> dict[str, Any] | None:
    if not buffer:
        return None
    raw = "\n".join(buffer).strip()
    if not raw or raw == DONE:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        log.debug("skipping unparsable SSE payload: %r", raw[:200])
        return None
    return value if isinstance(value, dict) else None


__all__ = ["DEFAULT_TIMEOUT", "OpenAICompatProvider", "sse_payloads"]
