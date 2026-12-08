"""Jarvis's vault tools and the vault's proposal cards (M90 §9.6.3, §9.6.8; WP25).

Jarvis sees handles, labels, origins and masked usernames (``credential_list``),
never a value.  Two proposal kinds:

``credential_confirm``
    A login captured from a chat (:mod:`snowpea_core.jarvis.vault_capture`) is
    saved only when the person confirms the exact origin on this card.  The
    stored change holds the slot id, the origin and the masked username, never
    a value; confirming moves the slot into the vault, anything else wipes it.
``credential_request``
    Jarvis asks the person to add a login for an origin; the card opens the
    secure form (Settings › Jarvis › Logins › Add).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from snowpea_core.jarvis import proposals
from snowpea_core.jarvis import tools as jt
from snowpea_core.jarvis.proposals import (
    Draft,
    ProposalKindSpec,
    ProposalRefused,
    Rendered,
    Settled,
)
from snowpea_core.jarvis.vault import VaultError, normalize_origin, vault_of
from snowpea_core.jarvis.vault_capture import slots_of
from snowpea_core.server.protocol import SecureLink
from snowpea_core.tools.registry import Tool, ToolContext, ToolResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.jarvis.service import JarvisService

FORM_DEEP_LINK = "snowpea://settings/jarvis/logins/add"
FORM_WEB_PATH = "/web/#/settings/jarvis/logins/add"
MESSENGER_COPY = {
    "en": "The chat's servers may keep a copy of that message; consider changing this "
          "password.",
    "ko": "메신저 서버에 그 메시지 사본이 남을 수 있습니다. 이 비밀번호를 바꾸는 것도 고려해 "
          "주세요.",
}


def form_link(origin: str | None) -> SecureLink:
    query = f"?origin={quote(origin, safe='')}" if origin else ""
    return SecureLink(kind="settings", deepLink=FORM_DEEP_LINK + query,
                      webPath=FORM_WEB_PATH + query, localOnly=False)


# -- credential_confirm --------------------------------------------------------------


def _starts(service: Any) -> dict[str, tuple[str, Any]]:
    """Browser tasks waiting for a login confirmation: ``session id -> (prompt, who)``."""
    found = getattr(service, "_login_starts", None)
    if not isinstance(found, dict):
        found = {}
        service._login_starts = found
    return found


def _grant_prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    """A login for a browser task the person's words did not name (p3sec-vault)."""
    task = str(args.get("task") or "")
    if task not in _starts(service):
        raise ProposalRefused("that browser task is not waiting for a login")
    vault = vault_of(service.core)
    rows = []
    for cred in args.get("grant") or []:
        row = vault.find(str(cred))
        if row is None or vault.usable(row) is not None:
            raise ProposalRefused(f"the login {cred!r} cannot be used now")
        rows.append(row)
    if not rows:
        raise ProposalRefused("no login to give")
    session = service.core.sessions.get(task)
    change = {
        "grant": [r["id"] for r in rows], "task": task,
        "taskTitle": str(getattr(session, "title", None) or "")[:120],
        "logins": [{"handle": r["handle"], "label": r.get("label"),
                    "origins": list(r.get("origins") or []), "userHint": r.get("userHint")}
                   for r in rows]}
    return Draft(target=f"grant:{task}", change=change, actions=("confirm", "decline"))


def _confirm_prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    if args.get("grant"):
        return _grant_prepare(service, args)
    slot_id = str(args.get("pending") or "").strip()
    slot = slots_of(service.core).peek(slot_id)
    if slot is None:
        raise ProposalRefused(
            f"no captured login {slot_id!r} (it is wiped 10 minutes after capture); ask the "
            "person to use the secure form")
    origin = normalize_origin(args.get("origin"), stored=True)
    if origin is None:
        raise ProposalRefused("origin must be an exact https origin (https://host[:port])")
    change = {"pending": slot.id, "origin": origin, "userHint": slot.user_hint,
              "site": (slot.site or "")[:80], "surface": slot.surface,
              "guessed": slot.origin is not None and slot.origin != origin}
    return Draft(target=f"{slot.id}:{origin}", change=change,
                 actions=("confirm", "decline"))


def _grant_render(change: dict[str, Any], locale: str) -> Rendered:
    logins = change.get("logins") or []
    task = str(change.get("taskTitle") or change.get("task") or "")
    names = ", ".join(str(x.get("label") or x.get("handle")) for x in logins)
    lines_for = [f"{x.get('label') or x.get('handle')}: {', '.join(x.get('origins') or [])} "
                 f"({x.get('userHint')})" for x in logins]
    if locale == "ko":
        lines = [f"작업: {task}", *lines_for,
                 "자비스는 비밀번호를 보지 못합니다. 이 작업에서만, 이 사이트에서만 쓰입니다."]
        return Rendered(title=f"브라우저 작업에 로그인 {names}을(를) 쓰게 할까요?", lines=lines)
    lines = [f"Task: {task}", *lines_for,
             "Jarvis never sees the password; it is used only in this task, only on these "
             "sites."]
    return Rendered(title=f"Let the browser task use the login {names}?", lines=lines)


def _confirm_render(change: dict[str, Any], locale: str) -> Rendered:
    if change.get("grant"):
        return _grant_render(change, locale)
    origin = str(change.get("origin") or "")
    user = str(change.get("userHint") or "")
    ko = locale == "ko"
    lines = []
    if ko:
        lines.append(f"사이트: {origin} (정확히 이 주소에서만 사용됩니다)")
        lines.append("자비스는 비밀번호를 보지 못하며, 채팅 기록에서는 지웠습니다.")
        if change.get("guessed"):
            lines.append("주의: 자비스가 고른 주소입니다. 맞는지 확인하세요.")
        if change.get("surface") not in (None, "", "app"):
            lines.append(MESSENGER_COPY["ko"])
        lines.append("다음부터는 설정 › 자비스 › 로그인의 보안 양식을 쓰세요.")
        title = f"{origin}의 로그인을 {user}(으)로 저장할까요?"
    else:
        lines.append(f"Site: {origin} (used only on exactly this address)")
        lines.append("Jarvis never sees the password; it was removed from the chat.")
        if change.get("guessed"):
            lines.append("Note: Jarvis picked this address; check it is right.")
        if change.get("surface") not in (None, "", "app"):
            lines.append(MESSENGER_COPY["en"])
        lines.append("Next time use the secure form: Settings › Jarvis › Logins.")
        title = f"Save the login for {origin} as {user}?"
    return Rendered(title=title, lines=lines)


async def _grant_apply(service: JarvisService, change: dict[str, Any], caller: Any) -> str:
    from snowpea_core.jarvis import vault_login

    task = str(change.get("task") or "")
    session = service.core.sessions.get(task)
    if session is None:
        raise RuntimeError("the browser task is gone")
    vault = vault_of(service.core)
    ids = []
    for cred in change.get("grant") or []:
        row = vault.find(str(cred))
        if row is None or vault.usable(row) is not None:
            raise RuntimeError(f"the login {cred} cannot be used now")
        ids.append(row["id"])
    by = f"confirmed:{getattr(caller, 'label', None) or 'person'}"
    vault_login.add_grant(session, frozenset(ids), person_turn=by, message_id=None)
    vault_login.install(session)
    with contextlib.suppress(Exception):
        from snowpea_core.jarvis.delegation import engine_for

        engine_for(service.core).ledger.append({
            "type": "vault", "action": "granted", "sessionId": task,
            "credentialIds": sorted(ids), "personTurn": by, "by": "card"})
    waiting = _starts(service).pop(task, None)
    if waiting is None:
        return (f"the login is given to {task}; its start was lost (a restart): send it its "
                "prompt with session_prompt")
    prompt, who = waiting
    turn = jt._start(service, session, prompt, None, who)
    return f"the login is given to browser session {task}; turn {turn} started"


async def propose_grant(service: JarvisService, jarvis: Any, task: Any, ids: frozenset[str],
                        *, prompt: str, who: Any, person_turn: str | None) -> Any:
    """Put the one-press card for logins the person's words did not name; the task
    ``task`` starts when it is confirmed.  ``None`` when no card could be put up
    (the caller then starts the task without those logins)."""
    from snowpea_core.util import i18n

    _starts(service)[task.id] = (prompt, who)
    try:
        return await proposals.desk_of(service).propose(
            jarvis, "credential_confirm", {"grant": sorted(ids), "task": task.id},
            person_turn=person_turn, locale=i18n.current_locale())
    except ProposalRefused:
        _starts(service).pop(task.id, None)
        return None


async def _confirm_apply(service: JarvisService, change: dict[str, Any],
                         _choices: list[int] | None, _action: str | None, caller: Any) -> str:
    if change.get("grant"):
        return await _grant_apply(service, change, caller)
    slot = slots_of(service.core).take(str(change.get("pending") or ""))
    if slot is None:
        raise RuntimeError("the captured login expired (10 minutes) and was wiped; ask the "
                           "person to use the secure form")
    try:
        row = vault_of(service.core).add(
            origins=[str(change["origin"])], username=slot.username, password=slot.password,
            by=f"chat:{getattr(caller, 'label', None) or 'person'}")
    except VaultError as exc:
        raise RuntimeError(str(exc)) from None
    finally:
        slot.wipe()
    _vault_ledger(service.core, "added", row, by="chat-capture")
    return f"saved as {row['handle']} for {row['origins'][0]} ({row['userHint']})"


async def _confirm_settled(service: JarvisService, settled: Settled) -> None:
    if settled.change.get("grant"):
        if settled.record.state != "confirmed":
            # Declined or expired: the task never started and has no login;
            # Jarvis hears the outcome and may start it with session_prompt.
            _starts(service).pop(str(settled.change.get("task") or ""), None)
        return
    if settled.record.state != "confirmed":
        slots_of(service.core).wipe(str(settled.change.get("pending") or ""))


def _confirm_public(change: dict[str, Any]) -> dict[str, Any]:
    if change.get("grant"):
        return {k: change.get(k) for k in ("grant", "task", "taskTitle")}
    return {k: change.get(k) for k in ("pending", "origin", "userHint")}


CONFIRM_KIND = proposals.register(ProposalKindSpec(
    name="credential_confirm", prepare=_confirm_prepare, render=_confirm_render,
    apply=_confirm_apply, on_settled=_confirm_settled, public=_confirm_public))


# -- credential_request --------------------------------------------------------------


def _request_prepare(service: JarvisService, args: dict[str, Any]) -> Draft:
    del service
    origin = normalize_origin(args.get("origin"), stored=True)
    if origin is None:
        raise ProposalRefused("origin must be an exact https origin (https://host[:port])")
    reason = " ".join(str(args.get("reason") or "").split())[:200]
    return Draft(target=origin, change={"origin": origin, "reason": reason},
                 actions=("open_window", "later", "decline"), secure_link=form_link(origin))


def _request_render(change: dict[str, Any], locale: str) -> Rendered:
    origin = str(change.get("origin") or "")
    reason = str(change.get("reason") or "")
    if locale == "ko":
        lines = [f"이유: {reason}"] if reason else []
        lines.append("보안 양식에서 입력합니다. 자비스는 비밀번호를 보지 못합니다.")
        return Rendered(title=f"자비스가 {origin} 로그인을 요청합니다", lines=lines)
    lines = [f"Why: {reason}"] if reason else []
    lines.append("You enter it in the secure form; Jarvis never sees the password.")
    return Rendered(title=f"Jarvis asks for a login for {origin}", lines=lines)


async def _request_apply(service: JarvisService, change: dict[str, Any],
                         _choices: list[int] | None, _action: str | None, _caller: Any) -> str:
    del service
    return (f"the person opened the secure login form for {change.get('origin')}; when they "
            "have saved it, credential_list shows the handle")


REQUEST_KIND = proposals.register(ProposalKindSpec(
    name="credential_request", prepare=_request_prepare, render=_request_render,
    apply=_request_apply))


# -- ledger ------------------------------------------------------------------------


def _vault_ledger(core: Any, action: str, row: dict[str, Any], *, by: str) -> None:
    from snowpea_core.jarvis.delegation import engine_for

    with contextlib.suppress(Exception):
        engine_for(core).ledger.append({
            "type": "vault", "action": action, "handle": row.get("handle"),
            "credentialId": row.get("id"), "origins": list(row.get("origins") or []),
            "by": by})


# -- tools ---------------------------------------------------------------------------


async def credential_list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    del args
    vault = vault_of(ctx.core)
    rows = vault.list()
    if not rows:
        return jt._result(
            "no saved logins. The person adds one in Settings › Jarvis › Logins; you can "
            "propose it with credential_request")
    lines = []
    for row in rows:
        extra = []
        if row.get("confirmEachUse"):
            extra.append("asks before each use")
        if row.get("expiresAt"):
            extra.append(f"expires {row['expiresAt']}")
        lines.append(
            f"{row['handle']} · {', '.join(row['origins'])} · {row['userHint']} · "
            f"{row['state']}" + (f" · {row['label']}" if row.get("label") else "")
            + (f" · {'; '.join(extra)}" if extra else ""))
    lines.append("(You never see passwords; name a login by its handle in session_create "
                 "credentials, and the browser task logs in with browser_login.)")
    return jt._result("\n".join(lines))


async def _propose(ctx: ToolContext, kind: str, args: dict[str, Any]) -> ToolResult:
    from snowpea_core.jarvis.proposal_tools import person_request
    from snowpea_core.util import i18n

    service = jt._service(ctx)
    note = args.pop("note", None)
    try:
        record = await proposals.desk_of(service).propose(
            ctx.session, kind, args, note=note, person_turn=person_request(ctx),
            locale=i18n.current_locale())
    except ProposalRefused as exc:
        raise jt.Refused(str(exc)) from exc
    return jt._result(
        f"proposal {record.id} is waiting for the person on a card ({record.title}); you will "
        "hear how it ends", proposalId=record.id, state=record.state)


async def credential_request(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return await _propose(ctx, "credential_request", dict(args))


async def credential_confirm(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    if args.get("grant") or args.get("task"):
        # A task's login card is the server's (session_create), never Jarvis's own.
        raise jt.Refused("give a browser task a login with session_create credentials")
    return await _propose(ctx, "credential_confirm", dict(args))


#: What a reported message holds in the model's history from then on.
LEAK_MARK = "[message removed: it held a password or secret (credential_report_leak)]"
#: How far back a report may point (the person's messages, newest first).
MAX_MESSAGES_BACK = 20


def _redact_person_message(session: Any, back: int) -> bool:
    """The ``back``-th newest person message of ``session``'s history, replaced by
    :data:`LEAK_MARK` (the stored provider history follows at the next save)."""
    history = getattr(session, "history", None)
    messages = list(getattr(history, "messages", None) or [])
    seen = 0
    for message in reversed(messages):
        source = getattr(message, "source", None)
        producer = source.get("producer") if isinstance(source, dict) else None
        if message.role != "user" or producer not in (None, "user"):
            continue  # a tool result, a notice, Jarvis's own steer: not the person's
        seen += 1
        if seen == back:
            message.content = LEAK_MARK
            message.turn_context = None
            with contextlib.suppress(Exception):
                history.mark_rewritten()
            return True
    return False


async def credential_report_leak(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Jarvis noticed a likely secret in its own context (no value is passed).

    The report names the message by position (``messagesBack``: 1 is the
    person's newest message), never by quoting it: the server removes that
    message from the model's history.  A free-text ``where`` is accepted for
    older callers but copied nowhere (review: it went to the ledger and the
    notice and could carry the secret itself)."""
    from snowpea_core.jarvis.vault_login import tell_person

    try:
        back = int(args.get("messagesBack") or 0)
    except (TypeError, ValueError):
        back = 0
    redacted = 0 < back <= MAX_MESSAGES_BACK and _redact_person_message(ctx.session, back)
    with contextlib.suppress(Exception):
        from snowpea_core.jarvis.delegation import engine_for

        engine_for(ctx.core).ledger.append({
            "type": "vault", "action": "leak_reported", "sessionId": ctx.session.id,
            "messagesBack": back or None, "redacted": bool(redacted)})
    await tell_person(ctx.core, (
        "A password may have been typed into a chat with Jarvis"
        + (" (Jarvis no longer sees that message)" if redacted else "")
        + ". Delete that message where you can, consider changing the password, and use "
        "Settings › Jarvis › Logins next time."))
    return jt._result(
        "the person was told"
        + ("; that message is removed from your context" if redacted else "")
        + ". Do not repeat, quote or use the value; point them to the secure form "
        "(Settings › Jarvis › Logins)")


_NOTE = {"type": "string", "description": "Why, in one sentence for the person."}


def tools() -> list[Tool]:
    return [
        jt._tool(
            "credential_list",
            "The logins the person saved for you: handle, sites, masked username and state. "
            "Never a password.",
            {},
            [],
            credential_list,
        ),
        jt._tool(
            "credential_request",
            "Ask the person to save a login for one exact https origin; the card opens the "
            "secure form. Never ask for a password in chat.",
            {"origin": {"type": "string", "description": "https://host[:port]"},
             "reason": {"type": "string"}, "note": _NOTE},
            ["origin"],
            credential_request,
            tag="write",
        ),
        jt._tool(
            "credential_confirm",
            "A login was captured from the chat as pending-<n> without a site: once the "
            "person told you the site, propose saving it for that exact https origin. The "
            "person confirms on a card.",
            {"pending": {"type": "string"},
             "origin": {"type": "string", "description": "https://host[:port]"},
             "note": _NOTE},
            ["pending", "origin"],
            credential_confirm,
            tag="write",
        ),
        jt._tool(
            "credential_report_leak",
            "You noticed what looks like a password or secret in a message the person sent: "
            "report it by position (never repeat it). The server removes that message from "
            "your context and tells the person to delete it and change the password.",
            {"messagesBack": {"type": "integer", "minimum": 1, "maximum": MAX_MESSAGES_BACK,
                              "description": "Which of the person's messages: 1 is their "
                                             "newest, 2 the one before, and so on."}},
            [],
            credential_report_leak,
        ),
    ]


def factory(service: JarvisService) -> list[Tool]:
    del service
    return tools()


__all__ = ["CONFIRM_KIND", "REQUEST_KIND", "factory", "form_link", "tools"]
