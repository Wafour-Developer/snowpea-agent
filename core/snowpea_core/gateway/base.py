"""Chat-platform adapter protocol (M5 contract §3).

An adapter knows one platform and nothing about snowpea: it turns whatever the
platform sends into an :class:`InboundMessage` and whatever snowpea says into a
platform message.  Everything above it — sessions, approvals, permissions — is
:class:`~snowpea_core.gateway.router.GatewayRouter`'s business.

Two kinds of inbound traffic share one callback.  A normal chat message carries
``text``; a button press carries ``callback_data`` (``"apr:<requestId>:allow"``)
and is answered by the router without ever reaching the model.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

#: Prefix of the ``callback_data`` an approval button carries (contract §4).
APPROVAL_CALLBACK_PREFIX = "apr"
#: Prefix of the ``callback_data`` an ``ask_user`` option button carries.
QUESTION_CALLBACK_PREFIX = "qst"
#: The index reserved for the free-text row, so "Other" is a button too.
QUESTION_OTHER = "other"
#: The index of a multi-select question's "Done" button (M90 G4).
QUESTION_DONE = "done"
#: What a picked option of a multi-select question shows on its button.
PICKED_MARK = "✓"
#: Prefix of the ``callback_data`` a ``/sessions`` row carries.
SESSION_CALLBACK_PREFIX = "ses"
#: Prefix of the ``callback_data`` a ``/projects`` row carries.
PROJECT_CALLBACK_PREFIX = "prj"
#: Prefix of the ``callback_data`` a ``/sessions`` page button carries.
SESSION_PAGE_CALLBACK_PREFIX = "sesp"
#: Telegram's cap on ``callback_data``, in bytes; the tightest of the platforms.
CALLBACK_DATA_BYTES = 64
#: Prefix of the ``callback_data`` a Jarvis proposal card's button carries (M90 G5).
PROPOSAL_CALLBACK_PREFIX = "prp"
#: A proposal button's operation code -> ``(decision, action)`` for approval.respond.
PROPOSAL_OPS: dict[str, tuple[str, str | None]] = {
    "c": ("allow", None),
    "d": ("deny", None),
    "l": ("deny", "later"),
    "w": ("allow", "open_window"),
    "r": ("allow", "open_remote"),
}
#: The operation code of each proposal action.
PROPOSAL_ACTION_OPS: dict[str, str] = {
    "confirm": "c", "decline": "d", "later": "l", "open_window": "w", "open_remote": "r",
}


class GatewayError(RuntimeError):
    """An adapter could not talk to its platform."""


class GatewayUnreachable(GatewayError):
    """The platform said this chat cannot be written to (field fix 2026-12-08).

    Not a passing failure: Telegram's "chat not found" (the person never
    opened the bot, or the bound user id is wrong), "bot was blocked by the
    user", a deactivated user.  Sending again soon gives the same answer, so
    the router stops sending there for a while (``GatewayRouter.send``).
    """


@dataclass(frozen=True)
class MessengerProof:
    """A gateway's word that the bound person of a binding pressed allow on one
    request (M90 WP1 review #1).

    The router issues it (``GatewayRouter.issue_proof``) only after checking
    the binding's approver and that the request was shown in that chat; the
    approval queue redeems it once (``GatewayRouter.redeem_proof``).  A
    connectionless answer whose ``by`` merely says ``gateway:…`` without one
    is nobody's: it may decline, never confirm a person-only request.
    """

    nonce: str
    binding_id: str
    user_id: str
    request_id: str


@dataclass
class Button:
    """One inline button; ``data`` comes back as :attr:`InboundMessage.callback_data`."""

    text: str
    data: str


@dataclass
class InboundMessage:
    """Something a human sent us on a chat platform."""

    platform: str
    channel_id: str
    user_id: str
    text: str = ""
    attachments: list[dict[str, Any]] = field(default_factory=list)
    message_id: str | None = None
    reply_to: str | None = None
    #: Set when this is a button press rather than a typed message.
    callback_data: str | None = None
    #: Platform handle for answering the press (Telegram's callback query id).
    callback_id: str | None = None
    #: Platform-specific non-secret facts, such as Telegram's chat type.
    metadata: dict[str, Any] = field(default_factory=dict)


#: What an adapter calls for every inbound message.
OnMessage = Callable[[InboundMessage], Awaitable[None]]


@runtime_checkable
class PlatformAdapter(Protocol):
    """The whole surface the router needs from a platform.

    Two more methods are *optional*, and the router feature-detects them with
    ``getattr`` rather than requiring them here — not every platform has them
    (Slack bots cannot show a typing indicator at all):

    ``async def typing(self, channel_id: str) -> None``
        Show the "…is typing" hint for a few seconds.  See :class:`SupportsTyping`.
    ``async def edit(self, channel_id: str, message_id: str, text: str) -> None``
        Replace the text of a message this bot sent.  See :class:`SupportsEdit`.
    ``async def update_buttons(self, press: InboundMessage, buttons: list[Button],
    note: str = "") -> bool``
        Replace the buttons of the message whose button was just pressed, and
        answer the press (M90 G4, a multi-select question's toggles).  False
        when it could not; the router then answers the press and posts the
        buttons anew.  See :class:`SupportsButtonUpdate`.
    """

    platform: str

    async def start(self, on_message: OnMessage) -> None:
        """Begin receiving; must return once the receive loop is running."""

    async def send(self, channel_id: str, text: str, *, buttons: list[Button] | None = None) -> str:
        """Post ``text`` (optionally with buttons) and return the message id."""

    async def stop(self) -> None:
        """Stop receiving and release the transport."""


@runtime_checkable
class SupportsTyping(Protocol):
    """An adapter that can show a transient "typing…" hint."""

    async def typing(self, channel_id: str) -> None:
        """Show the indicator once; platforms expire it after a few seconds."""


@runtime_checkable
class SupportsEdit(Protocol):
    """An adapter that can rewrite a message it already sent."""

    async def edit(self, channel_id: str, message_id: str, text: str) -> None:
        """Replace the text of ``message_id`` in ``channel_id``."""


@runtime_checkable
class SupportsButtonUpdate(Protocol):
    """An adapter that can redraw the buttons of a message whose button was pressed."""

    async def update_buttons(
        self, press: InboundMessage, buttons: list[Button], note: str = ""
    ) -> bool:
        """Swap the pressed message's buttons for ``buttons`` and answer the press."""


def session_callback(session_id: str) -> str:
    """``ses:<sessionId>`` — what a ``/sessions`` row button carries.

    The id rather than the row number: the list a person is looking at can be
    minutes old, and a number would then resume whatever has since taken that
    position.
    """
    return f"{SESSION_CALLBACK_PREFIX}:{session_id}"


def parse_session_callback(data: str | None) -> str | None:
    """The session id in a ``/sessions`` button callback, or ``None``."""
    if not data:
        return None
    prefix, _, session_id = data.partition(":")
    if prefix != SESSION_CALLBACK_PREFIX or not session_id or ":" in session_id:
        return None
    return session_id


def session_page_callback(page: int, query: str = "") -> str | None:
    """``sesp:<page>[:<query>]`` — a ``/sessions`` page button; ``None`` when too long.

    The search travels with the page so a press shows the same matches; a
    query that would push the data past :data:`CALLBACK_DATA_BYTES` gets no
    button, and the list says what to type instead.
    """
    data = f"{SESSION_PAGE_CALLBACK_PREFIX}:{page}"
    if query:
        data = f"{data}:{query}"
    return data if len(data.encode("utf-8")) <= CALLBACK_DATA_BYTES else None


def parse_session_page_callback(data: str | None) -> tuple[int, str] | None:
    """``(page, query)`` from a ``/sessions`` page button callback, or ``None``."""
    if not data:
        return None
    prefix, _, rest = data.partition(":")
    page, _, query = rest.partition(":")
    if prefix != SESSION_PAGE_CALLBACK_PREFIX or not page.isdigit():
        return None
    return int(page), query


def project_callback(index: int) -> str:
    """``prj:<n>`` — what a ``/projects`` row button carries.

    A position, not a path: a filesystem path does not fit in Telegram's 64
    bytes of callback data, and the list is rebuilt the same way on the press.
    """
    return f"{PROJECT_CALLBACK_PREFIX}:{index}"


def parse_project_callback(data: str | None) -> int | None:
    """The 1-based row number in a ``/projects`` button callback, or ``None``."""
    if not data:
        return None
    prefix, _, index = data.partition(":")
    if prefix != PROJECT_CALLBACK_PREFIX or not index.isdigit():
        return None
    return int(index)


def question_callback(request_id: str, choice: str, question: int | None = None) -> str:
    """``qst:<requestId>:<index>[:<question>]`` — what an option button carries.

    ``<index>`` is the option's position from 1, or ``other`` for the free-text
    row.  A number, not the label: platform callback payloads are short, and a
    label in Korean would not survive the limit.  ``<question>`` is the
    position (from 0) in its batch of the question the button belongs to, so
    a button left on an earlier question's message cannot answer a later one
    (M90 P1 M12).
    """
    data = f"{QUESTION_CALLBACK_PREFIX}:{request_id}:{choice}"
    return data if question is None else f"{data}:{int(question)}"


def parse_question_callback_at(data: str | None) -> tuple[str, str, int | None] | None:
    """``(requestId, index-or-"other"/"done", question-or-None)`` of an option callback.

    ``question`` is ``None`` for a button drawn before buttons named their
    question (the three-part form).
    """
    if not data:
        return None
    parts = data.split(":")
    if len(parts) not in (3, 4) or parts[0] != QUESTION_CALLBACK_PREFIX:
        return None
    request_id, choice = parts[1], parts[2]
    if not request_id or not choice:
        return None
    if choice not in (QUESTION_OTHER, QUESTION_DONE) and not choice.isdigit():
        return None
    question: int | None = None
    if len(parts) == 4:
        if not parts[3].isdigit():
            return None
        question = int(parts[3])
    return request_id, choice, question


def parse_question_callback(data: str | None) -> tuple[str, str] | None:
    """Split an option callback back into ``(requestId, index-or-"other")``."""
    found = parse_question_callback_at(data)
    return None if found is None else (found[0], found[1])


def question_options_shown(
    count: int, *, multi: bool, allow_other: bool, max_buttons: int | None
) -> int:
    """How many option buttons fit beside the reserved Done / Other buttons (M90 P1 L14).

    Discord and Slack take 25 buttons on a message; a question with more
    options keeps its Done and Other buttons and shows as many options as fit
    (the rest are answered by typing their numbers).
    """
    if not max_buttons or max_buttons <= 0:
        return count
    reserved = (1 if multi and count else 0) + (1 if allow_other else 0)
    return max(0, min(count, max_buttons - reserved))


def question_buttons(
    request_id: str,
    options: list[dict[str, Any]],
    allow_other: bool,
    *,
    multi: bool = False,
    picked: Collection[int] = (),
    question: int | None = None,
    max_buttons: int | None = None,
) -> list[Button]:
    """One numbered button per option, plus "Other" when free text is allowed.

    The button says the number and the label; the numbers also appear in the
    message body, so a platform that drops the keyboard still leaves the user
    able to reply "2".  A ``multi`` question's buttons toggle (M90 G4): a
    picked option (``picked``, 1-based) shows a ✓, and "Done" sends the picks.
    ``question`` binds every button to that question of the batch (M12);
    ``max_buttons`` is the platform's cap, and Done and Other always fit (L14).
    """
    shown = question_options_shown(
        len(options), multi=multi, allow_other=allow_other, max_buttons=max_buttons
    )
    buttons = [
        Button(
            text=(f"{PICKED_MARK} " if multi and index in picked else "")
            + f"{index}. {str(option.get('label', ''))[:40]}",
            data=question_callback(request_id, str(index), question),
        )
        for index, option in enumerate(options[:shown], start=1)
    ]
    if multi and options:
        count = f" ({len(picked)})" if picked else ""
        buttons.append(
            Button(
                text=f"✅ 완료 / Done{count}",
                data=question_callback(request_id, QUESTION_DONE, question),
            )
        )
    if allow_other:
        buttons.append(
            Button(
                text="\u270f\ufe0f 기타 / Other",
                data=question_callback(request_id, QUESTION_OTHER, question),
            )
        )
    return buttons


def question_text(item: dict[str, Any], index: int = 1, total: int = 1) -> str:
    """One question as chat text: header, question, numbered options, how to reply.

    A messenger has no tabs, so it walks the batch one message at a time and
    the counter says where in it the user is.
    """
    lines: list[str] = []
    header = str(item.get("header") or "").strip()
    counter = f" ({index}/{total})" if total > 1 else ""
    lines.append(f"\u2753 {header}{counter}" if header else f"\u2753 질문{counter}")
    lines.append(str(item.get("question") or "").strip())
    options = list(item.get("options") or [])
    for position, option in enumerate(options, start=1):
        label = str(option.get("label", ""))
        description = str(option.get("description") or "").strip()
        lines.append(f"{position}. {label}" + (f" \u2014 {description}" if description else ""))
    if options:
        if item.get("multi"):
            lines.append(
                "(여러 개를 눌러 고른 뒤 완료, 또는 번호로 답해 주세요 (예: 1,3) / tap to pick "
                "several, then Done, or reply with the numbers, or type your own answer)"
            )
        else:
            lines.append(
                "(번호로 답해 주세요 / reply with the number, or type your own answer)"
            )
    else:
        lines.append("(답을 그대로 적어 주세요 / reply with your answer)")
    return "\n".join(line for line in lines if line)


def approval_callback(request_id: str, decision: str) -> str:
    """``apr:<requestId>:allow|deny`` — what an approval button carries."""
    return f"{APPROVAL_CALLBACK_PREFIX}:{request_id}:{decision}"


def parse_approval_callback(data: str | None) -> tuple[str, str] | None:
    """Split an approval callback back into ``(requestId, decision)``.

    Anything that is not a well-formed ``allow``/``deny`` callback returns
    ``None``, so a stray button press is ignored rather than guessed at.
    """
    if not data:
        return None
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != APPROVAL_CALLBACK_PREFIX:
        return None
    request_id, decision = parts[1], parts[2]
    if not request_id or decision not in ("allow", "deny"):
        return None
    return request_id, decision


def proposal_callback(request_id: str, op: str, rev: int | None = None) -> str:
    """``prp:<requestId>:<op>[:<rev>]``: a proposal card's button (M90 G5).

    ``op`` is a :data:`PROPOSAL_OPS` code, or ``t<row>`` (0-based) to toggle a
    picker row.  ``rev`` is the card's selection revision the button was drawn
    with (WP1 #4): a button of an older drawing cannot toggle or confirm.
    """
    data = f"{PROPOSAL_CALLBACK_PREFIX}:{request_id}:{op}"
    return data if rev is None else f"{data}:{int(rev)}"


def _ascii_number(text: str, digits: int) -> bool:
    """A short plain ASCII number (``isdigit`` alone admits digits ``int`` refuses)."""
    return 0 < len(text) <= digits and text.isascii() and text.isdigit()


def parse_proposal_callback_at(data: str | None) -> tuple[str, str, int | None] | None:
    """``(requestId, op, rev-or-None)`` of a well-formed proposal button, else ``None``."""
    if not data:
        return None
    parts = data.split(":")
    if len(parts) not in (3, 4) or parts[0] != PROPOSAL_CALLBACK_PREFIX or not parts[1]:
        return None
    op = parts[2]
    if not (op in PROPOSAL_OPS or (op[:1] == "t" and _ascii_number(op[1:], 3))):
        return None
    rev: int | None = None
    if len(parts) == 4:
        if not _ascii_number(parts[3], 6):
            return None
        rev = int(parts[3])
    return parts[1], op, rev


def parse_proposal_callback(data: str | None) -> tuple[str, str] | None:
    """``(requestId, op)`` of a well-formed proposal button, else ``None``."""
    found = parse_proposal_callback_at(data)
    return None if found is None else (found[0], found[1])


def approval_buttons(request_id: str) -> list[Button]:
    """The allow/deny pair attached to an unattended approval."""
    return [
        Button(text="✅ allow", data=approval_callback(request_id, "allow")),
        Button(text="⛔ deny", data=approval_callback(request_id, "deny")),
    ]


def approval_text(tool: str, args: dict[str, Any], session_id: str) -> str:
    """Human-readable body of an approval message."""
    command = args.get("command") or args.get("path") or ""
    detail = f"\n{command}" if command else ""
    return f"snowpea wants to run `{tool}` (session {session_id}).{detail}"


__all__ = [
    "APPROVAL_CALLBACK_PREFIX",
    "CALLBACK_DATA_BYTES",
    "PICKED_MARK",
    "PROJECT_CALLBACK_PREFIX",
    "PROPOSAL_ACTION_OPS",
    "PROPOSAL_CALLBACK_PREFIX",
    "PROPOSAL_OPS",
    "QUESTION_CALLBACK_PREFIX",
    "QUESTION_DONE",
    "QUESTION_OTHER",
    "SESSION_CALLBACK_PREFIX",
    "SESSION_PAGE_CALLBACK_PREFIX",
    "Button",
    "GatewayError",
    "GatewayUnreachable",
    "InboundMessage",
    "MessengerProof",
    "OnMessage",
    "PlatformAdapter",
    "SupportsButtonUpdate",
    "SupportsEdit",
    "SupportsTyping",
    "approval_buttons",
    "approval_callback",
    "approval_text",
    "parse_approval_callback",
    "parse_project_callback",
    "parse_proposal_callback",
    "parse_proposal_callback_at",
    "parse_question_callback",
    "parse_question_callback_at",
    "parse_session_callback",
    "parse_session_page_callback",
    "project_callback",
    "proposal_callback",
    "question_buttons",
    "question_callback",
    "question_options_shown",
    "question_text",
    "session_callback",
    "session_page_callback",
]


#: What a platform accepts in one message when the adapter does not say.
DEFAULT_MAX_MESSAGE_CHARS = 4000


def split_message(text: str, limit: int) -> list[str]:
    """Cut ``text`` into pieces no longer than ``limit``, at line breaks when
    one is near, so a long answer arrives as several messages instead of a
    platform's ``400 Bad Request``.  An empty text stays one empty piece."""
    if limit <= 0 or len(text) <= limit:
        return [text]
    pieces: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        pieces.append(rest[:cut].rstrip("\n"))
        rest = rest[cut:].lstrip("\n")
    pieces.append(rest)
    return [piece for piece in pieces if piece] or [text[:limit]]
