"""``agent.images``: hosted models get few, small, low-detail pictures.

Owner, on GPT burning tokens in image-heavy work: "Image 첨부 ... 최대한
보수적으로".  Every image kept in history is sent again on every round
(~1.1-1.4k tokens for a 1568 px screenshot under OpenAI's tile rule), and
hosted sessions in the owner's state.db kept up to 35.  So, for a hosted
vendor:

* at most ``maxKept`` (4) full images stay in history; older ones become text
  stubs, in batches (``stubBatch``, 4), so the cached prefix breaks once per
  batch instead of on every new screenshot;
* a tool's screenshot is shrunk to ``maxEdge`` (1024) and stored with
  ``detail: low``, which only OpenAI's and the ChatGPT backend's wire send.
"""

from __future__ import annotations

import base64
from types import SimpleNamespace
from typing import Any

import pytest

from snowpea_core.config.settings import AgentImagesSettings, Settings
from snowpea_core.providers import codex_transport, content, normalize
from snowpea_core.providers.base import ChatMessage
from snowpea_core.providers.presets import PRESETS
from snowpea_core.session import compaction
from snowpea_core.session.history import History
from snowpea_core.tools import view_image
from snowpea_core.tools.registry import ToolResult

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


def _image(name: str) -> ChatMessage:
    block: dict[str, Any] = {"type": "image", "text": f"[image: {name}]", "name": name}
    return ChatMessage(role="user", content=[{"type": "text", "text": "(images)"}, block])


def _session(*messages: ChatMessage, provider: str = "openai") -> Any:
    history = History()
    history.extend(list(messages))
    return SimpleNamespace(
        history=history, provider=provider, model="gpt-5.6", pending_tool_images=[]
    )


def _images_left(session: Any) -> list[str]:
    return [
        block["name"]
        for message in session.history.messages
        for block in message.content
        if isinstance(block, dict) and block.get("type") == "image"
    ]


class _Providers:
    def __init__(self, local: bool = False, vision: bool | None = True) -> None:
        self.local, self.vision = local, vision

    def is_local_style(self, _vendor: str) -> bool:
        return self.local

    def vision_for(self, _vendor: str, _model: str | None) -> bool | None:
        return self.vision


def _core(local: bool = False, vision: bool | None = True, **images: Any) -> Any:
    settings = Settings()
    for key, value in images.items():
        setattr(settings.agent.images, key, value)
    return SimpleNamespace(settings=settings, providers=_Providers(local, vision))


# -- settings -------------------------------------------------------------------


def test_the_defaults_are_conservative() -> None:
    images = Settings().agent.images
    assert (images.maxKept, images.stubBatch, images.screenshotDetail, images.maxEdge) == (
        4,
        4,
        "low",
        1024,
    )


def test_the_settings_load_from_json() -> None:
    settings = Settings.model_validate(
        {"agent": {"images": {"maxKept": 2, "stubBatch": 0, "screenshotDetail": "auto"}}}
    )
    assert settings.agent.images.maxKept == 2
    assert settings.agent.images.screenshotDetail == "auto"
    with pytest.raises(ValueError):
        AgentImagesSettings(screenshotDetail="tiny")  # type: ignore[arg-type]


# -- history cap ----------------------------------------------------------------


def test_a_hosted_vision_model_keeps_four_in_batches_of_four() -> None:
    session = _session()
    assert compaction.history_image_policy(_core(), session) == (4, 4)


def test_a_local_server_keeps_its_two_image_cap() -> None:
    session = _session(provider="hon1")
    assert compaction.history_image_policy(_core(local=True), session) == (2, 0)


def test_a_blind_hosted_model_keeps_nothing_to_stub() -> None:
    assert compaction.history_image_policy(_core(vision=False), _session()) == (0, 0)


def test_stubs_wait_for_the_batch_then_trim_to_max_kept_at_once() -> None:
    names = [f"i{n}" for n in range(9)]
    session = _session(*(_image(name) for name in names[:8]))
    # Eight images: within maxKept + stubBatch, nothing is rewritten.
    assert compaction.persist_image_stubs(session, 4, 8, 4) is False
    assert len(_images_left(session)) == 8
    # The ninth crosses the line: the five oldest go in one rewrite.
    session.history.append(_image(names[8]))
    assert compaction.persist_image_stubs(session, 4, 9, 4) is True
    assert _images_left(session) == names[5:]
    stub = session.history.messages[0].content[1]
    assert stub == {
        "type": "text",
        "text": "[image: i0] (not kept — only the newest 4 images are)",
    }
    # And the next rounds leave the prefix alone until the batch fills again.
    for extra in range(4):
        session.history.append(_image(f"j{extra}"))
        assert compaction.persist_image_stubs(session, 4, len(session.history), 4) is False


def test_without_a_batch_the_local_cap_still_trims_every_time() -> None:
    session = _session(_image("a"), _image("b"), _image("c"))
    assert compaction.persist_image_stubs(session, 2, 3) is True
    assert _images_left(session) == ["b", "c"]


# -- wire: detail -----------------------------------------------------------------


def _block_message(detail: str | None) -> ChatMessage:
    block: dict[str, Any] = {
        "type": "image",
        "text": "[image: shot.png]",
        "name": "shot.png",
        "mime": "image/png",
        "data": base64.b64encode(PNG).decode("ascii"),
    }
    if detail:
        block["detail"] = detail
    return ChatMessage(role="user", content=[{"type": "text", "text": "look"}, block])


def test_openai_sends_the_stored_detail() -> None:
    body = normalize.build_openai_request(
        PRESETS["openai"], "gpt-5.6", [_block_message("low")], [], max_tokens=10, vision=True
    )
    [image] = [p for p in body["messages"][0]["content"] if p["type"] == "image_url"]
    assert image["image_url"]["detail"] == "low"


def test_other_servers_never_see_detail() -> None:
    body = normalize.build_openai_request(
        PRESETS["local"], "m", [_block_message("low")], [], max_tokens=10, vision=True
    )
    [image] = [p for p in body["messages"][0]["content"] if p["type"] == "image_url"]
    assert "detail" not in image["image_url"]


def test_codex_sends_detail_on_the_input_image() -> None:
    _instructions, items = codex_transport.messages_to_responses(
        [_block_message("low")], vision=True
    )
    [image] = [p for p in items[0]["content"] if p["type"] == "input_image"]
    assert image["detail"] == "low"


def test_an_image_without_detail_is_unchanged_on_the_wire() -> None:
    parts = content.parts_from_blocks(_block_message(None).content)  # type: ignore[arg-type]
    converted = content.to_openai(parts, vision=True, detail=True)
    assert isinstance(converted, list)
    assert converted[1]["image_url"] == {"url": converted[1]["image_url"]["url"]}


# -- screenshots ----------------------------------------------------------------


def _shot_result() -> ToolResult:
    return ToolResult(
        ok=True,
        output="shot",
        meta={
            "image": {
                "bytes_b64": base64.b64encode(PNG).decode("ascii"),
                "mime": "image/png",
                "name": "shot.png",
            }
        },
    )


@pytest.fixture
def shrink_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []

    def fake_downscale(data: bytes, mime: str, max_edge: int = 0) -> tuple[bytes, str]:
        calls.append(max_edge)
        return data + b"-small", mime

    monkeypatch.setattr(view_image, "downscale_image", fake_downscale)
    monkeypatch.setattr(view_image, "session_can_see_images", lambda *_a: True)
    return calls


def _flushed_image(session: Any) -> dict[str, Any]:
    [block] = [b for b in session.history.messages[-1].content if b["type"] == "image"]
    return block


def test_a_hosted_screenshot_is_shrunk_to_max_edge_and_stored_low(
    shrink_calls: list[int],
) -> None:
    session = _session()
    session.pending_tool_images.append(("repl", _shot_result()))
    view_image.flush_tool_image_messages(_core(), session)
    block = _flushed_image(session)
    assert shrink_calls == [1024]
    assert block["detail"] == "low"
    assert base64.b64decode(block["data"]).endswith(b"-small")


def test_a_local_screenshot_keeps_its_size(shrink_calls: list[int]) -> None:
    session = _session(provider="hon1")
    session.pending_tool_images.append(("repl", _shot_result()))
    view_image.flush_tool_image_messages(_core(local=True), session)
    assert shrink_calls == []
    assert _flushed_image(session)["detail"] == "low"  # harmless: only OpenAI sends it


def test_view_image_keeps_its_own_edge_and_detail(shrink_calls: list[int]) -> None:
    session = _session()
    session.pending_tool_images.append(("view_image", _shot_result()))
    view_image.flush_tool_image_messages(_core(), session)
    assert shrink_calls == []
    assert "detail" not in _flushed_image(session)


def test_detail_auto_stores_nothing(shrink_calls: list[int]) -> None:
    session = _session()
    session.pending_tool_images.append(("repl", _shot_result()))
    view_image.flush_tool_image_messages(_core(screenshotDetail="auto", maxEdge=800), session)
    assert shrink_calls == [800]
    assert "detail" not in _flushed_image(session)
