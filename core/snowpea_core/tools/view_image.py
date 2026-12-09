"""``view_image``: show an on-disk image to a vision-capable model."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from snowpea_core.attachments.model import (
    MAX_BYTES,
    MAX_IMAGE_EDGE,
    Attachment,
    downscale_image,
    is_image,
    sniff_mime,
    validate_image,
)
from snowpea_core.prompts import tool_descriptions as descriptions
from snowpea_core.providers import content as content_parts
from snowpea_core.providers.base import ChatMessage
from snowpea_core.session.history import source as message_source
from snowpea_core.tools.config_guard import permission_for_read
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

#: Supported image extensions (the MIME sniff is authoritative).
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})

#: Longest edge when ``detail`` is ``low``.
LOW_DETAIL_EDGE = 768


def resolve_image_path(ctx: ToolContext, raw: str) -> tuple[Path | None, str | None]:
    """Resolve ``raw`` the way ``read_file`` does, or ``(None, error)``.

    Any readable image goes, inside the workdir or not — a screenshot on the
    desktop, an icon in another project. It used to be jailed to the workdir
    while ``read_file`` was not, so an absolute path the user pasted failed
    in every mode, approval or no approval.
    A secret location is not refused here: the permission hook tags the call
    ``secret`` and the mode decides whether to ask.
    """
    path = str(raw or "").strip()
    if not path:
        return None, "path is required"
    resolved = Path(ctx.backend.resolve(path))
    try:
        resolved = resolved.resolve()
    except OSError as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if not resolved.is_file():
        return None, f"no such file: {path}"
    return resolved, None


def session_can_see(ctx: ToolContext) -> bool:
    """True when the session's model may be sent image content."""
    registry = ctx.core.providers
    vendor = ctx.session.provider or registry.default_vendor()
    model = ctx.session.model
    answer = registry.vision_for(vendor, model)
    if answer is True:
        return True
    if answer is False:
        return False
    # ``None`` means "try once" for a local-style vendor — optimistic until
    # proven otherwise (CORE-vision).
    return answer is None and registry.is_local_style(vendor)


def session_can_use_images(ctx: ToolContext) -> bool:
    """True when an image this call produces reaches the model, seen or described.

    A blind model still gets one when ``models.categories.vision`` describes it
    (1.33.0); with that unset this is exactly :func:`session_can_see`.
    """
    if session_can_see(ctx):
        return True
    from snowpea_core.agent.image_describe import vision_assist

    return vision_assist(ctx.core, ctx.session) is not None


def image_dimensions(data: bytes, mime: str) -> tuple[int | None, int | None]:
    """``(width, height)`` from image bytes, or ``(None, None)`` when unknown."""
    try:  # Pillow is optional; dimensions are nice-to-have in the tool text.
        from PIL import Image  # noqa: PLC0415 - optional dependency, imported lazily
    except ImportError:
        return None, None
    import io

    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.size
    except Exception:  # noqa: BLE001 - a bad image must not fail the call
        return None, None


def build_image_meta(attachment: Attachment, resolved: Path) -> dict[str, Any]:
    """Structured facts the agent loop turns into a user image message."""
    width, height = image_dimensions(attachment.read_bytes(), attachment.mime)
    meta: dict[str, Any] = {
        "path": str(resolved),
        "mime": attachment.mime,
        "width": width,
        "height": height,
    }
    if attachment.data is not None:
        meta["bytes_b64"] = attachment.to_base64()
    elif attachment.path is not None:
        meta["path"] = str(attachment.path)
    return meta


def session_can_see_images(core: Any, session: Any) -> bool:
    """True when the session model may be sent image content."""
    registry = core.providers
    vendor = session.provider or registry.default_vendor()
    model = session.model
    answer = registry.vision_for(vendor, model)
    if answer is True:
        return True
    if answer is False:
        return False
    return registry.is_local_style(vendor)


def _image_metas(result: ToolResult) -> list[dict[str, Any]]:
    meta = result.meta or {}
    images: list[dict[str, Any]] = []
    single = meta.get("image")
    if isinstance(single, dict):
        images.append(single)
    many = meta.get("images")
    if isinstance(many, list):
        for item in many:
            if isinstance(item, dict):
                images.append(item)
    return images


def screenshot_policy(core: Any, session: Any) -> tuple[int | None, str | None]:
    """``(max_edge, detail)`` for a screenshot a tool took (``agent.images``).

    ``max_edge`` is ``None`` for a self-hosted server (its own image cap and
    edge apply) and for an unknown provider.  ``detail`` is stored on the block
    whatever the vendor — only OpenAI's wire sends it — and is ``None`` for
    ``auto``.
    """
    from snowpea_core.session.compaction import image_settings

    images = image_settings(core)
    detail = None if images.screenshotDetail == "auto" else str(images.screenshotDetail)
    vendor = getattr(session, "provider", None)
    registry = getattr(core, "providers", None)
    if not vendor or registry is None or registry.is_local_style(vendor):
        return None, detail
    return int(images.maxEdge), detail


def _shrink_screenshot(attachment: Attachment, max_edge: int | None) -> Attachment:
    """``attachment`` no longer than ``max_edge`` on its long side."""
    if max_edge is None or not attachment.is_image:
        return attachment
    try:
        data = attachment.read_bytes()
    except OSError:
        return attachment
    shrunk, mime = downscale_image(data, attachment.mime, max_edge=max_edge)
    if shrunk is data:
        return attachment
    return Attachment.from_bytes(attachment.name, shrunk, mime)


def _mark_detail(blocks: list[dict[str, Any]], detail: str | None) -> None:
    if not detail:
        return
    for block in blocks:
        if block.get("type") == "image":
            block["detail"] = detail


def _mark_ephemeral(blocks: list[dict[str, Any]], flags: list[bool]) -> None:
    """Flag the image blocks a host marked ``ephemeral`` (1.37.0).

    ``history_blocks`` writes the label text first, then one block per
    attachment, so flag ``i`` belongs to the block after the label.
    """
    attachment_blocks = [b for b in blocks if b.get("type") in ("image", "file")]
    for block, flag in zip(attachment_blocks, flags, strict=False):
        if flag:
            block["ephemeral"] = True


def flush_tool_image_messages(core: Any, session: Any, *, append: bool = True) -> None:
    """Append one user message for all pending tool images, or clear without appending."""
    pending = session.pending_tool_images
    if not pending:
        return
    if not append or not session_can_see_images(core, session):
        pending.clear()
        return
    from snowpea_core.tools.host_tools import snapshot_tab

    attachments: list[Attachment] = []
    ephemeral: list[bool] = []
    tabs: list[str | None] = []
    shots: list[bool] = []
    segments: list[str] = []
    for source, result in pending:
        labels: list[str] = []
        # A view of a tab the host marked as a snapshot (meta kind "snapshot",
        # tab), whatever else the result says: a newer view stubs it (1.55.0).
        tab = snapshot_tab(result.meta)
        for image_meta in _image_metas(result):
            path = str(image_meta.get("path") or "").strip()
            raw_b64 = image_meta.get("bytes_b64")
            mime = str(image_meta.get("mime") or "")
            name = str(image_meta.get("name") or (Path(path).name if path else "image"))
            if isinstance(raw_b64, str) and raw_b64:
                attachment = Attachment.from_bytes(name, base64.b64decode(raw_b64), mime or None)
            elif path:
                attachment = Attachment.from_path(path, name or None, mime or None)
            else:
                continue
            attachments.append(attachment)
            ephemeral.append(image_meta.get("ephemeral") is True)
            tabs.append(tab)
            # ``view_image`` opens a file the model chose, with its own
            # ``detail`` argument; everything else here is a tool's screenshot.
            shots.append(source != "view_image")
            labels.append(path or name)
        if labels:
            segments.append(f"{source}: {', '.join(labels)}")
    pending.clear()
    if not attachments:
        return
    max_edge, detail = screenshot_policy(core, session)
    attachments = [
        _shrink_screenshot(item, max_edge) if shot else item
        for item, shot in zip(attachments, shots, strict=True)
    ]
    label = f"(images from {'; '.join(segments)})"
    blocks = content_parts.history_blocks(label, attachments)
    _mark_ephemeral(blocks, ephemeral)
    attachment_blocks = [b for b in blocks if b.get("type") in ("image", "file")]
    for block, tab_id, shot in zip(attachment_blocks, tabs, shots, strict=False):
        if tab_id and block.get("type") == "image":
            block["snapshotTab"] = tab_id
        if shot:
            _mark_detail([block], detail)
    # A picture a tool showed rides as a user message for the provider, but it
    # is not the person's words: the summary's verbatim block, the note after
    # a compaction and the reply-language guess must not read it as theirs.
    session.history.append(
        ChatMessage(role="user", content=blocks, source=message_source("tool-image", "snapshot"))
    )


def append_tool_image_messages(
    core: Any, session: Any, result: ToolResult, *, source: str = "tool"
) -> None:
    """After a tool that carried images, append the blocks the provider will read."""
    if not session_can_see_images(core, session):
        return
    attachments: list[Attachment] = []
    ephemeral: list[bool] = []
    labels: list[str] = []
    for image_meta in _image_metas(result):
        path = str(image_meta.get("path") or "").strip()
        raw_b64 = image_meta.get("bytes_b64")
        mime = str(image_meta.get("mime") or "")
        name = str(image_meta.get("name") or (Path(path).name if path else "image"))
        if isinstance(raw_b64, str) and raw_b64:
            attachment = Attachment.from_bytes(name, base64.b64decode(raw_b64), mime or None)
        elif path:
            attachment = Attachment.from_path(path, name or None, mime or None)
        else:
            continue
        attachments.append(attachment)
        ephemeral.append(image_meta.get("ephemeral") is True)
        labels.append(path or name)
    if not attachments:
        return
    if source != "view_image":
        # A screenshot a tool took.  ``view_image`` opens a file the model
        # chose and has its own ``detail`` argument, so it keeps its edge.
        max_edge, detail = screenshot_policy(core, session)
        attachments = [_shrink_screenshot(item, max_edge) for item in attachments]
    else:
        detail = None
    label = ", ".join(labels)
    blocks = content_parts.history_blocks(f"(image from {source}: {label})", attachments)
    _mark_ephemeral(blocks, ephemeral)
    _mark_detail(blocks, detail)
    # A picture a tool showed rides as a user message for the provider, but it
    # is not the person's words: the summary's verbatim block, the note after
    # a compaction and the reply-language guess must not read it as theirs.
    session.history.append(
        ChatMessage(role="user", content=blocks, source=message_source("tool-image", "snapshot"))
    )


def append_view_image_message(session: Any, result: ToolResult) -> None:
    """After ``view_image``, append the image block the provider will read."""
    core = getattr(session, "core", None)
    if core is None:
        return
    append_tool_image_messages(core, session, result, source="view_image")


async def view_image(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    raw = str(args.get("path", "")).strip()
    resolved, error = resolve_image_path(ctx, raw)
    if error or resolved is None:
        return ToolResult(ok=False, error=error or "path is required")
    if not session_can_use_images(ctx):
        from snowpea_core.agent.image_describe import notify_unseen

        await notify_unseen(ctx.core, ctx.session, "no_vision_model", "tool")
        return ToolResult(
            ok=False,
            error=(
                "this model cannot see images; switch to a vision-capable model with "
                "/model, or describe the image in text"
            ),
        )
    suffix = resolved.suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        return ToolResult(
            ok=False,
            error=f"{raw} is not a supported image (png/jpg/webp/gif)",
        )
    try:
        data = resolved.read_bytes()
    except OSError as exc:
        return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
    if len(data) > MAX_BYTES:
        return ToolResult(
            ok=False,
            error=f"image is {len(data)} bytes; the limit is {MAX_BYTES}",
        )
    mime = sniff_mime(data, resolved.name)
    if not is_image(mime):
        return ToolResult(
            ok=False,
            error=f"{raw} is not a supported image (png/jpg/webp/gif)",
        )
    problem = validate_image(data, mime, decode=True)
    if problem:
        return ToolResult(
            ok=False,
            error=(
                f"{raw} is not a usable image: {problem} ({len(data)} bytes). "
                "Capture it again; on Android over Windows, "
                "`adb shell screencap -p /sdcard/x.png` then `adb pull` is safer than "
                "redirecting `adb exec-out screencap -p`."
            ),
        )
    detail = str(args.get("detail") or "high").strip().lower()
    max_edge = LOW_DETAIL_EDGE if detail == "low" else MAX_IMAGE_EDGE
    shrunk, mime = downscale_image(data, mime, max_edge=max_edge)
    if shrunk is not data:
        attachment = Attachment.from_bytes(resolved.name, shrunk, mime)
    else:
        attachment = Attachment.from_path(resolved, mime=mime)
    image_meta = build_image_meta(attachment, resolved)
    width = image_meta.get("width")
    height = image_meta.get("height")
    size_label = (
        f"{width}×{height}"
        if isinstance(width, int) and isinstance(height, int)
        else "unknown size"
    )
    size_kb = max(1, attachment.size // 1024) if attachment.size else 1
    output = (
        f"image attached: {attachment.name} {size_label} {attachment.mime} ({size_kb} KB)"
    )
    return ToolResult(
        ok=True,
        output=output,
        path=raw,
        meta={"image": image_meta},
    )


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="view_image",
        category="file",
        description=descriptions.VIEW_IMAGE,
        input_schema={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Image file to inspect (relative to the workdir).",
                },
                "detail": {
                    "type": "string",
                    "enum": ["low", "high"],
                    "description": "low sends a smaller image; high keeps more detail.",
                },
            },
            "required": ["path"],
        },
        permission="read",
        permission_for=permission_for_read,
        run=view_image,
    ),
)


__all__ = [
    "IMAGE_SUFFIXES",
    "TOOLS",
    "flush_tool_image_messages",
    "append_tool_image_messages",
    "append_view_image_message",
    "image_dimensions",
    "resolve_image_path",
    "session_can_see",
    "session_can_see_images",
    "session_can_use_images",
    "view_image",
]
