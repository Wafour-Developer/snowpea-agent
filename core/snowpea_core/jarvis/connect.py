"""Guided connect of an assistant preset: the ``preset_connect`` proposal kind and the
``connect_propose`` / ``connect_status`` tools (M90 §4).

Google's Gmail and Calendar servers are bring-your-own-client: the person makes
an OAuth client in their own Google Cloud project and enters its ID and secret
**only** in the settings form on their PC (``mcp.preset.apply``, local-only),
then signs in (``mcp.authorize``, the PC's browser).  Jarvis walks them through
the Cloud console steps with a fixed, versioned text (``guides/google.<lang>.md``,
not written by the model) and checks the result.

``connect_propose`` puts a card to the person.  It is a *local-only* kind: its
one allow is "open on this PC" (``open_window``), pressed at the PC; a chat or a
remote web login may only decline it or say later (the approval queue refuses
anything else), and a later the person pressed themselves is remembered as the
onboarding step ``google`` = ``later``.  Nothing is written by the proposal
itself: the settings form on the PC does the apply, behind its own person-only,
local-only gate.

``connect_status`` reads ``mcp.preset.check`` (masked account, no secrets) and,
on request, returns the guide.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from snowpea_core.jarvis import proposals
from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis.proposals import (
    Draft,
    ProposalKindSpec,
    ProposalRefused,
    Rendered,
    Settled,
)
from snowpea_core.server.protocol import SecureLink
from snowpea_core.tools import mcp_catalog, mcp_oauth
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService
    from snowpea_core.server.app_server import Core

GUIDES_DIR = Path(__file__).parent / "guides"
#: Presets with a written guide, and the onboarding step each one finishes.
GUIDED: dict[str, str] = {"google": "google"}

#: The redirect the daemon's own sign-in listener uses (``mcp.authorize`` with no
#: ``redirectUri``): ``http://127.0.0.1:<free port>/callback``.
LOOPBACK_REDIRECT = (
    f"http://{mcp_oauth.LOOPBACK_REDIRECT_HOST}:<port>{mcp_oauth.LOOPBACK_CALLBACK_PATH}"
)
#: What snowpea web opened from another computer passes instead
#: (``snowpea-ide`` ``oauthCallback.ts``: ``<origin><web base>mcp-oauth``).
REMOTE_REDIRECT = "<the web address>/web/mcp-oauth"
#: Where the secure form lives, as the guide names it.
SETTINGS_PATH = {
    "en": "Settings › Jarvis › Connect › Google",
    "ko": "설정 › 자비스 › 연결 › Google",
}


def deep_link(preset: str) -> str:
    return f"snowpea://settings/jarvis/connect/{preset}"


def web_path(preset: str) -> str:
    return f"/web/#/settings/jarvis/connect/{preset}"


def secure_link(preset: str) -> SecureLink:
    """The settings form on the PC (§3.1): finished at the PC only."""
    return SecureLink(kind="settings", deepLink=deep_link(preset), webPath=web_path(preset),
                      localOnly=True)


# -- the guide ------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    n: int
    title: str
    text: str


@dataclass(frozen=True)
class Guide:
    preset: str
    version: int
    language: str
    steps: tuple[Step, ...]


_VERSION = re.compile(r"version:\s*(\d+)")
_HEADING = re.compile(r"^##\s+(\d+)\.\s+(.+?)\s*$", re.MULTILINE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def load_guide(preset: str, language: str = "en") -> Guide:
    """The fixed guide for ``preset`` in ``language`` (``ko``, else English)."""
    preset = str(preset or "").strip().lower()
    if preset not in GUIDED:
        raise ProposalRefused(
            f"there is no written guide for {preset!r}; the guided connect covers: "
            + ", ".join(GUIDED))
    lang = "ko" if str(language or "").lower().startswith("ko") else "en"
    raw = (GUIDES_DIR / f"{preset}.{lang}.md").read_text(encoding="utf-8")
    header = _VERSION.search(raw)
    body = _COMMENT.sub("", raw)
    body = (body.replace("{loopback_redirect}", LOOPBACK_REDIRECT)
            .replace("{remote_redirect}", REMOTE_REDIRECT)
            .replace("{settings_path}", SETTINGS_PATH[lang]))
    marks = list(_HEADING.finditer(body))
    steps = tuple(
        Step(int(m.group(1)), m.group(2),
             body[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(body)].strip())
        for i, m in enumerate(marks))
    return Guide(preset, int(header.group(1)) if header else 1, lang, steps)


def guide_text(guide: Guide) -> str:
    """The guide as the model reads it: how to send it, then every step verbatim."""
    head = (
        f"Guide {guide.preset} v{guide.version} ({guide.language}): fixed text. Send it ONE step "
        "at a time, word for word (links included), and wait for the person to say they are "
        "done before the next. Never ask for the client ID or secret in chat; step 5 is done "
        "on their PC only. If they are on a messenger, steps 1-4 can be done anywhere; say "
        "step 5 waits until they are at the PC."
    )
    return head + "\n\n" + "\n\n".join(
        f"Step {s.n} of {len(guide.steps)}: {s.title}\n{s.text}" for s in guide.steps)


# -- is it connected? -----------------------------------------------------------------


async def signed_in(core: Core, preset: str) -> bool:
    """The preset is applied and every one of its servers is signed in (and connected
    when its sign-in cannot be read)."""
    from snowpea_core.jarvis import presets

    return signed_in_from(await presets.check(core, preset))


def signed_in_from(result: Any) -> bool:
    """:func:`signed_in` from one ``mcp.preset.check`` result (one check, one answer)."""
    rows = list(result.servers or [])
    return bool(result.applied and rows and all(
        row.authenticated is True or (row.authenticated is None and row.connected)
        for row in rows))


# -- the preset_connect proposal -----------------------------------------------------


def _flat(text: Any, limit: int = 120) -> str:
    return " ".join(str(text or "").replace("`", "'").split())[:limit]


def _prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    preset_id = str(args.get("preset") or "").strip().lower()
    row = mcp_catalog.preset(preset_id)
    if row is None:
        raise ProposalRefused(
            f"no preset {preset_id!r}; the assistant presets are: "
            + ", ".join(mcp_catalog.preset_ids()))
    if row["id"] not in GUIDED:
        raise ProposalRefused(
            f"{row['id']} has no guided connect yet. It needs no client ID or secret from chat: "
            "tell the person to open Settings > Presets in the app on their PC")
    change = {
        "preset": row["id"],
        "title": _flat(row.get("title")),
        "servers": [
            {"title": _flat(s.get("title")),
             "reads": [_flat(t, 60) for t in s.get("readTools") or []],
             "asks": [_flat(t, 60) for t in s.get("sendTools") or []]}
            for s in row["servers"]
        ],
    }
    return Draft(target=row["id"], change=change,
                 actions=("open_window", "later", "decline"),
                 secure_link=secure_link(row["id"]), local_only=True)


def _render(change: dict[str, Any], locale: str) -> Rendered:
    ko = locale == "ko"
    title = str(change.get("title") or change.get("preset") or "")
    lines: list[str] = []
    for server in change.get("servers") or []:
        name = str(server.get("title") or "")
        reads = ", ".join(server.get("reads") or [])
        asks = ", ".join(server.get("asks") or [])
        if ko:
            lines.append(f"{name}: 묻지 않고 읽기 — {reads}")
            if asks:
                lines.append(f"{name}: 매번 먼저 묻기 — {asks}")
        else:
            lines.append(f"{name}: reads without asking — {reads}")
            if asks:
                lines.append(f"{name}: asks first — {asks}")
    where = SETTINGS_PATH["ko" if ko else "en"]
    if ko:
        lines.append("본인 Google Cloud 프로젝트의 OAuth 클라이언트가 필요합니다. 클라이언트 ID와 "
                     "보안 비밀은 채팅이 아니라 이 PC의 설정 창에만 입력합니다.")
        lines.append(f"이 PC에서 마치세요: {where}")
        head = f"자비스가 {title} 연결을 제안합니다"
    else:
        lines.append("Needs an OAuth client from your own Google Cloud project. The client ID and "
                     "secret are entered only in the settings window on this PC, never in chat.")
        lines.append(f"Finish on this PC: {where}")
        head = f"Jarvis suggests connecting {title}"
    return Rendered(title=head, lines=lines)


async def _apply(service: JarvisService, change: dict[str, Any], _choices: list[int] | None,
                 _action: str | None, _caller: Any) -> str:
    """Nothing is written here: the person opened the settings form on their PC."""
    del service
    preset = str(change.get("preset") or "")
    return (
        f"the person opened the {preset} connect form on their PC ({deep_link(preset)}). Walk "
        "them through the guide one step at a time (connect_status with guide=true), and when "
        "they say they are done, call connect_status to check the sign-in"
    )


async def _settled(service: JarvisService, settled: Settled) -> None:
    """A later (a chat can only say that) is remembered as the onboarding step ``later``.

    Only the person's own press counts (``Settled.person_later``: their app, TUI or
    web login, or the bound person in a chat); anyone who sees a card may press
    later, and that must not change the person's setup."""
    if settled.record.state != "later" or not settled.person_later:
        return
    step = GUIDED.get(str(settled.change.get("preset") or ""))
    if step is None:
        return
    from snowpea_core.jarvis import onboarding

    steps = onboarding.onboarding_of(service)
    if steps.read()["steps"][step]["state"] == "pending":
        await steps.mark(step, "later")


KIND = proposals.register(ProposalKindSpec(
    name="preset_connect", prepare=_prepare, render=_render, apply=_apply,
    on_settled=_settled))


# -- the tools -------------------------------------------------------------------------


def _locale(args: dict[str, Any]) -> str:
    from snowpea_core.util import i18n

    wanted = str(args.get("language") or "").strip().lower()
    return wanted if wanted in ("ko", "en") else proposals.pick_locale(i18n.current_locale())


async def connect_propose(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from snowpea_core.jarvis import proposal_tools

    service = jt._service(ctx)
    language = _locale(args)
    preset = str(args.get("preset") or "").strip().lower()
    if preset in GUIDED and await signed_in(service.core, preset):
        raise jt.Refused(f"{preset} is already connected and signed in; connect_status shows it")
    proposed = await proposal_tools._propose(ctx, "preset_connect", dict(args))
    if not proposed.ok:  # pragma: no cover - _propose raises Refused instead
        return proposed
    return ToolResult(
        ok=True,
        output=f"{proposed.output}\n\n{guide_text(load_guide(preset, language))}",
        meta={**(proposed.meta or {}), "guide": f"{preset}.{language}"},
    )


async def connect_status(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from snowpea_core.jarvis import presets

    service = jt._service(ctx)
    preset = str(args.get("preset") or "").strip().lower()
    row = mcp_catalog.preset(preset)
    if row is None:
        raise jt.Refused(f"no preset {preset!r}; the assistant presets are: "
                         + ", ".join(mcp_catalog.preset_ids()))
    result = await presets.check(service.core, row["id"])
    if not result.applied:
        text = (f"{row['id']}: not connected (the preset is not applied; the person has not "
                "finished the form on their PC yet)")
    else:
        lines = []
        for server in result.servers:
            account = f", account {presets.mask_account(server.account)}" if server.account else ""
            lines.append(
                f"{server.server}: {'connected' if server.connected else 'not connected'}, "
                f"{server.detail}{account}")
        text = f"{row['id']}: applied\n" + "\n".join(lines)
    ok = signed_in_from(result)
    text += f"\nsigned in: {'yes' if ok else 'no'}"
    if args.get("guide"):
        text += "\n\n" + guide_text(load_guide(row["id"], _locale(args)))
    return jt._result(text, preset=row["id"], applied=result.applied, signedIn=ok)


def tools() -> list[Tool]:
    return [
        jt._tool(
            "connect_propose",
            "Offer to connect Gmail and Calendar (preset google). The person gets a card with "
            "a button that opens the settings form on their PC; the result carries the fixed "
            "step-by-step guide to send them one step at a time, word for word. The client ID "
            "and secret go only into that form, never into chat. A chat or remote web login can "
            "only say later or decline. Do not offer it when connect_status says signed in.",
            {
                "preset": {"type": "string", "enum": ["google", "microsoft365"],
                           "description": "The assistant preset to connect."},
                "language": {"type": "string", "enum": ["ko", "en"],
                             "description": "The guide's language (the person's)."},
                "note": {"type": "string",
                         "description": "Why, in one or two sentences (shown quoted as yours)."},
            },
            ["preset"],
            connect_propose,
            tag="write",
        ),
        jt._tool(
            "connect_status",
            "Whether a preset (google, microsoft365) is connected and signed in: per server "
            "connected or not, and the account partly masked. guide=true also returns the "
            "fixed connect guide (google) to resume it.",
            {
                "preset": {"type": "string", "enum": ["google", "microsoft365"]},
                "guide": {"type": "boolean"},
                "language": {"type": "string", "enum": ["ko", "en"]},
            },
            ["preset"],
            connect_status,
        ),
    ]


__all__ = [
    "GUIDED",
    "KIND",
    "LOOPBACK_REDIRECT",
    "REMOTE_REDIRECT",
    "Guide",
    "Step",
    "connect_propose",
    "connect_status",
    "deep_link",
    "guide_text",
    "load_guide",
    "secure_link",
    "signed_in",
    "tools",
    "web_path",
]
