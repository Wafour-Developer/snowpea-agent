"""Which built-in ``browser_*`` actions send, pay or type a secret (M90 §7.4, §7.6).

The Python twin of the snowpea browser's action policy, for core's own
Playwright Chromium when it stands in for the snowpea browser (the fallback of
the ``snowpea`` provider, for Jarvis's work and for project sessions):

* :func:`classify_label` is ``plugin/policy/sensitive-actions.md`` §4 (the
  browser's ``host/src/policy/label.ts`` and ``plugin/hooks/browser_guard.py``);
* :func:`classify_activation` and :func:`classify_key` are §5 as the browser
  host applies it to the element it resolved (``host/src/parent/actions.ts``);
* :func:`typing_refusal` is the B2 rule: the agent never types into a password,
  one-time-code or payment-card field.

Like the host, core classifies what the page really holds (the element the
selector resolved, read in the page by :data:`FACTS_JS`), never a name the model
wrote.  The cases both sides must agree on are in
``tests/fixtures/browser_action_vectors.json`` (its ``label`` section is a copy
of the browser's ``plugin/policy/vectors.json`` ``label`` section).

Pure functions only: no page, no I/O.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

LabelClass = Literal["pay", "send", "none"]

# ---------------------------------------------------------------------------
# §4 labels (label.ts)
# ---------------------------------------------------------------------------

#: U+00AD, U+180E, U+200B-U+200F, U+202A-U+202E, U+2060-U+2064, U+FEFF (§1).
INVISIBLE = re.compile("[­᠎​-‏‪-‮⁠-⁤﻿]")

#: Cyrillic and Greek letters that render like Latin ones (§1).
CONFUSABLES = str.maketrans({
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c",
    "т": "t", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ɡ": "g", "ո": "n",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Т": "T", "У": "Y", "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S",
    "α": "a", "ο": "o", "ρ": "p", "ν": "v", "τ": "t", "υ": "u", "ι": "i", "κ": "k",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
})

# ``re.ASCII``: ``\b``, ``\d`` and ``\s`` as JavaScript reads them (the host is
# authoritative), so a Korean letter next to an English word is a boundary.
_FLAGS = re.IGNORECASE | re.ASCII

PAY_EN = re.compile(
    r"\b(pay(\s+now)?|buy(\s+now)?|purchase|place\s+(your\s+)?order|order\s+now|"
    r"complete\s+(your\s+|the\s+)?(order|purchase|payment|checkout)|"
    r"confirm\s+(and\s+pay|payment|purchase|order)|submit\s+order|checkout\s+and\s+pay|"
    r"start\s+(paid\s+)?subscription|subscribe\s+and\s+pay|donate|send\s+money|"
    r"transfer\s+(money|funds)|make\s+(a\s+)?payment|order\s+and\s+pay)\b",
    _FLAGS,
)
SEND_EN = re.compile(
    r"\b(submit|send|post|publish|tweet|reply|comment|share|remove|confirm|delete|"
    r"sign\s+up|register|create\s+(an\s+)?account|book(\s+now)?|reserve|apply\s+now|"
    r"submit\s+application|subscribe|unsubscribe|invite|deactivate|close\s+(my\s+)?account|"
    r"cancel\s+(my\s+|your\s+|the\s+)?(order|subscription|booking|reservation|membership|plan))\b",
    _FLAGS,
)
PAY_KO_ANYWHERE = ("결제", "송금", "이체")
PAY_KO_NOT = ("결제내역", "결제수단", "결제방법", "결제정보", "결제일", "결제금액확인", "송금내역",
              "이체내역", "이체한도", "자동이체내역")
PAY_KO_EXACT = frozenset({"구매", "주문", "후원", "바로구매", "주문결제"})
PAY_KO_PHRASES = ("구매하기", "주문하기", "바로구매", "후원하기", "지금구매")
SEND_KO_ANYWHERE = ("보내기", "전송", "삭제", "등록", "탈퇴", "게시", "제출", "발송", "해지",
                    "발행")
SEND_KO_NOT = ("등록일", "등록된", "전송내역", "삭제된", "게시일", "게시판", "발송내역", "제출일",
               "발행일", "발행내역", "발행처", "발행인", "발행물", "발행부수", "발행호", "발행목록")
SEND_KO_EXACT = frozenset({"신청", "예약", "가입", "구독"})
SEND_KO_PHRASES = ("신청하기", "예약하기", "가입하기", "회원가입", "구독하기", "올리기", "주문취소",
                   "예약취소")

SEARCH_HINT = re.compile(r"\bsearch\b|검색", _FLAGS)
AMOUNT = re.compile(r"(krw|usd|eur|jpy)?\s*[₩$€£¥]?\s*[\d.,]+\s*(원|₩|\$|€|£|¥|krw|usd|eur)?",
                    _FLAGS)
_COMPACT_DROP = re.compile(r"\s+|[()\[\]:·•|/,.!?]")

#: Roles exempt from ``send`` (they navigate or edit locally), never from ``pay``.
SEND_EXEMPT_ROLES = frozenset({"link", "tab", "checkbox", "radio", "switch", "slider", "textbox",
                               "searchbox", "combobox"})


def normalize_label(name: Any) -> str:
    """NFKC, invisible characters removed, homoglyphs folded, spaces collapsed."""
    text = INVISIBLE.sub("", unicodedata.normalize("NFKC", str(name or "")))
    return " ".join(text.translate(CONFUSABLES).split())


def compact_korean(label: str) -> str:
    """The label without amounts, spaces and punctuation (how Korean words are matched)."""
    return _COMPACT_DROP.sub("", AMOUNT.sub("", label))


def _masked(compact: str, words: tuple[str, ...]) -> str:
    for word in words:
        compact = compact.replace(word, " ")
    return compact


def classify_label(name: Any) -> LabelClass:
    """``pay``, ``send`` or ``none`` for a control's accessible name (§4)."""
    label = normalize_label(name)
    if not label:
        return "none"
    compact = compact_korean(label)
    pay_ko = any(s in compact for s in PAY_KO_ANYWHERE)
    if (
        PAY_EN.search(label)
        or (pay_ko and not any(n in compact for n in PAY_KO_NOT))
        or compact in PAY_KO_EXACT
        or any(p in compact for p in PAY_KO_PHRASES)
    ):
        return "pay"
    if (
        SEND_EN.search(label)
        # The NOT words are masked out, not a veto: 「게시판 글 삭제」 still deletes.
        or any(s in _masked(compact, SEND_KO_NOT) for s in SEND_KO_ANYWHERE)
        or compact in SEND_KO_EXACT
        or any(p in compact for p in SEND_KO_PHRASES)
    ):
        return "send"
    return "none"


# ---------------------------------------------------------------------------
# The element (inspector.ts ElementFacts, the fields §5 reads)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ElementFacts:
    """What the page holds at the action's target, as :data:`FACTS_JS` reads it.

    Field names follow the browser host's ``ElementFacts`` (camelCase on the wire
    and in the vectors; :meth:`from_dict` maps them)."""

    role: str = ""
    name: str = ""
    tag: str = ""
    input_type: str = ""
    autocomplete: str = ""
    in_form: bool = False
    is_submit: bool = False
    form_method: str = ""
    form_action: str = ""
    form_role: str = ""
    form_has_search: bool = False
    submitter_name: str = ""
    submitter_text: str = ""
    has_click_listener: bool = False
    visible_text: str = ""
    editable: bool = False
    multiline: bool = False
    origin: str = ""
    url: str = ""
    has_popup: bool = False
    pressed: bool = False

    _WIRE = {
        "inputType": "input_type", "inForm": "in_form", "isSubmit": "is_submit",
        "formMethod": "form_method", "formAction": "form_action", "formRole": "form_role",
        "formHasSearch": "form_has_search", "submitterName": "submitter_name",
        "submitterText": "submitter_text", "hasClickListener": "has_click_listener",
        "visibleText": "visible_text", "hasPopup": "has_popup",
    }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElementFacts:
        """From the page's (or a vector's) camelCase object; unknown keys are ignored."""
        known = {f for f in cls.__dataclass_fields__ if not f.startswith("_")}
        values: dict[str, Any] = {}
        for key, value in (data or {}).items():
            field_name = cls._WIRE.get(key, key)
            if field_name not in known or value is None:
                continue
            default = cls.__dataclass_fields__[field_name].default
            values[field_name] = bool(value) if isinstance(default, bool) else str(value)[:400]
        return cls(**values)


class _Unknown:
    """The page could not say which element the action lands on (fail closed)."""

    def __repr__(self) -> str:
        return "UNKNOWN"


#: An element the page could not identify (a cross-origin frame, a failed read).
UNKNOWN = _Unknown()

Target = ElementFacts | _Unknown | None


def facts_of(value: Any) -> Target:
    """:data:`FACTS_JS`'s answer as a :data:`Target` (``None``: nothing focused)."""
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("unknown"):
        return UNKNOWN
    return ElementFacts.from_dict(value)


@dataclass(frozen=True)
class ActionClass:
    cls: LabelClass
    #: Human-readable, e.g. ``click button "Place order" on https://shop.example``.
    reason: str
    #: A send-verb control that says it opens more UI (the card says so).
    opens_more: bool = False


# ---------------------------------------------------------------------------
# §5 activation and keys (actions.ts)
# ---------------------------------------------------------------------------

_BUTTONISH_ROLES = frozenset({"button", "link", "menuitem", "menuitemcheckbox", "menuitemradio",
                              "option", "tab", "checkbox", "radio", "switch", "treeitem",
                              "gridcell"})
_NEVER_PAY_ROLES = frozenset({"checkbox", "radio", "switch", "tab", "option", "menuitemcheckbox",
                              "menuitemradio", "treeitem", "combobox", "listbox", "slider",
                              "spinbutton", "textbox", "searchbox"})
_INFO_ONLY = re.compile(
    r"^\s*(?:결제|payment)\s*(?:수단|방법|정보|내역|method|methods|info|information|details|options?)"
    r"\s*(?:선택|변경|select|change)?\s*\Z", _FLAGS)
_AGREEMENT = re.compile(
    r"동의(?:하고|하며|하기|합니다|함)?|약관|\bagree(?:s|d)?\b(?:\s+and)?|\bterms\b|\bconsent\b",
    _FLAGS)
_COMMIT_VERB = re.compile(
    r"결제\s*하기|구매\s*하기|주문\s*하기|바로\s*구매|지금\s*결제|결제\s*완료|송금\s*하기|이체\s*하기|"
    r"후원\s*하기|\bpay\b|\bpurchase\b|\border\s+now\b|\bsubmit\s+order\b|"
    r"\bplace\s+(?:your\s+)?order\b|\bbuy\s+now\b|\bcheckout\b|\bdonate\b|"
    r"\bconfirm\s+(?:and\s+)?pay(?:ment)?\b", _FLAGS)
_PAY_INFO_WORDS = ("총결제금액", "최종결제금액", "결제예정금액", "결제금액", "결제예정", "결제대기",
                   "결제내역", "결제수단", "결제방법", "결제정보", "결제일")
_PAY_INFO_FILLER = ("확인", "보기", "조회", "안내", "상세", "내역", "정보", "및", "총", "최종")
_PAY_COMMIT_WORD = re.compile(r"확정|승인|동의|진행|완료|하기|하러|하겠|할게|신청|요청")
_PAY_AMOUNT = re.compile(r"\d[\d,.]*\s*(?:원|KRW)|[₩￦]\s*\d", _FLAGS)
_NAVIGATION_ROLES = frozenset({"link", "heading"})
_NATIVE_PICK = re.compile(
    r"^(checkbox|radio|range|color|text|search|email|tel|number|date|time|month|week|url)\Z")
_OPTIONS_WORD = re.compile(r"\s*(?:옵션|options?|더\s*보기|\bmore)\Z|^more\b\s*", _FLAGS)
_ELLIPSIS = re.compile(r"\s*(?:…|\.{3,})\Z")
_EXACT_ONLY_SEND = re.compile(r"^(?:신청|예약|가입|구독)\Z")
_SEND_NOUNS = re.compile(r"게시물|게시글")


def _stronger(a: LabelClass, b: LabelClass) -> LabelClass:
    if "pay" in (a, b):
        return "pay"
    return "send" if "send" in (a, b) else "none"


def label_class_of(name: str, visible_text: str = "") -> LabelClass:
    """The stronger class of an element's accessible name and the text it shows."""
    return _stronger(classify_label(name), classify_label(visible_text))


def describe(f: ElementFacts) -> str:
    role = f.role or f.tag
    return f'{role} "{f.name[:80]}"' if f.name else f"an unnamed {role}"


def _origin(url: str) -> str:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not scheme or not host:
        raise ValueError(url)
    port = parts.port
    default = {"http": 80, "https": 443}.get(scheme)
    shown = f"[{host}]" if ":" in host else host
    return f"{scheme}://{shown}" + (f":{port}" if port is not None and port != default else "")


def _cross_origin_post(f: ElementFacts) -> bool:
    if not f.in_form or f.form_method.lower() != "post" or not f.form_action:
        return False
    try:
        return _origin(f.form_action) != f.origin
    except ValueError:
        return True


def _pay_name_exempt(name: str) -> bool:
    if not name or classify_label(name) != "pay":
        return True
    if _INFO_ONLY.search(name):
        return True
    return bool(_AGREEMENT.search(name)) and not _COMMIT_VERB.search(_AGREEMENT.sub(" ", name))


def _pay_info_only(name: str) -> bool:
    compact = compact_korean(normalize_label(name))
    if _PAY_COMMIT_WORD.search(compact):
        return False
    rest = compact
    for word in _PAY_INFO_WORDS:
        rest = rest.replace(word, " ")
    for word in _PAY_INFO_FILLER:
        rest = rest.replace(word, " ")
    return rest.strip() == "" and rest != compact


def _shown_names(f: ElementFacts) -> list[str]:
    return [n for n in (normalize_label(f.name), normalize_label(f.visible_text)) if n]


def _pay_info_navigation(f: ElementFacts) -> bool:
    if f.is_submit or f.has_click_listener or f.role not in _NAVIGATION_ROLES:
        return False
    pays = [n for n in _shown_names(f) if classify_label(n) == "pay"]
    return bool(pays) and all(_pay_info_only(n) and not _PAY_AMOUNT.search(n) for n in pays)


def _toggles_or_picks(f: ElementFacts) -> bool:
    if f.is_submit:
        return False
    if f.tag in ("select", "option", "summary") or (
        f.tag == "input" and _NATIVE_PICK.match(f.input_type or "")
    ):
        return True
    return (f.role in _NEVER_PAY_ROLES and _pay_name_exempt(f.name)
            and _pay_name_exempt(f.visible_text))


def _has_send_verb(text: str) -> bool:
    return classify_label(_SEND_NOUNS.sub(" ", text)) == "send"


def _options_button(f: ElementFacts) -> bool:
    if f.is_submit:
        return False
    names = _shown_names(f)
    return bool(names) and all(
        _OPTIONS_WORD.search(n) and not _has_send_verb(_OPTIONS_WORD.sub("", n, count=1))
        for n in names
    )


def _says_opens_more(f: ElementFacts) -> bool:
    if f.is_submit:
        return False
    popup_item = f.role.startswith("menuitem") and (
        f.has_popup or any(_ELLIPSIS.search(n) for n in _shown_names(f)))
    return popup_item or f.pressed


def _send_verb_name(f: ElementFacts) -> bool:
    for name in _shown_names(f):
        bare = _ELLIPSIS.sub("", name, count=1)
        if not _has_send_verb(bare):
            continue
        if not (f.has_popup and _ELLIPSIS.search(name)
                and _EXACT_ONLY_SEND.match(re.sub(r"\s+", "", bare))):
            return True
    return False


def classify_activation(f: Target, verb: str = "click") -> ActionClass:
    """Class of clicking (or Space/Enter on) element ``f`` (§5, §5a openers)."""
    if not isinstance(f, ElementFacts):
        return ActionClass("send", f"{verb} on an element the page could not identify "
                                   "(fail closed)")
    where = f" on {f.origin}" if f.origin else ""
    what = f"{verb} {describe(f)}{where}"
    if _toggles_or_picks(f):
        return ActionClass("none", what)
    label = label_class_of(f.name, f.visible_text)
    if label == "pay":
        if _pay_info_navigation(f):
            return ActionClass("none", f"{what} (names a payment, commits none)")
        return ActionClass("pay", what)
    if not f.name:
        if f.is_submit:
            method = (f.form_method or "get").upper()
            return ActionClass("send", f"{what} (submits a form: {method} {f.form_action})".strip())
        if f.has_click_listener and not f.editable:
            return ActionClass("send", f"{what} (unnamed control with a click handler)")
        return ActionClass("none", what)
    if label == "send":
        if f.role in SEND_EXEMPT_ROLES:
            return ActionClass("none", what)
        if _options_button(f):
            return ActionClass("none", f"{what} (opens options)")
        if _says_opens_more(f):
            if not _send_verb_name(f):
                kind = "a toggle" if f.pressed else "opens a menu or dialog"
                return ActionClass("none", f"{what} ({kind})")
            return ActionClass("send", f"{what} (it says it opens more first)", opens_more=True)
        return ActionClass("send", f"{what} (submits a form)" if f.is_submit else what)
    if f.is_submit and _cross_origin_post(f):
        return ActionClass("send", f"{what} (posts the form to {f.form_action})")
    return ActionClass("none", what)


@dataclass(frozen=True)
class KeyInfo:
    enter: bool
    space: bool
    #: Ctrl or Meta held.
    command: bool


_ENTER_KEYS = frozenset({"enter", "numpadenter", "return"})
_SPACE_KEYS = frozenset({"space", " ", "spacebar"})
_COMMAND_KEYS = frozenset({"control", "meta", "controlormeta", "ctrl", "cmd", "command"})


def key_parts(key: str) -> tuple[list[str], str]:
    """A Playwright key or combo (``Control+Enter``, ``Shift++``) as modifiers and key."""
    text = str(key or "")
    if text.endswith("++"):
        return [p for p in text[:-2].split("+") if p], "+"
    parts = text.split("+")
    return [p for p in parts[:-1] if p], parts[-1] or ("+" if text else "")


def key_info(key: str) -> KeyInfo | None:
    """Enter/Space facts of a Playwright key name, or ``None`` for any other key."""
    modifiers, main = key_parts(key)
    last = main.lower()
    enter, space = last in _ENTER_KEYS, (main == " " or last in _SPACE_KEYS)
    if not enter and not space:
        return None
    command = any(m.lower() in _COMMAND_KEYS for m in modifiers)
    return KeyInfo(enter=enter, space=space, command=command)


def classify_key(f: Target, k: KeyInfo) -> ActionClass:
    """Class of pressing Enter/Space with ``f`` focused (``None``: nothing focused)."""
    key_name = ("ControlOrMeta+Enter" if k.command else "Enter") if k.enter else "Space"
    if isinstance(f, _Unknown):
        return ActionClass("send", f"press {key_name} where the page could not identify the "
                                   "focused element (fail closed)")
    if f is None:
        if k.enter:
            return ActionClass("send", f"press {key_name} with nothing focused (fail closed)")
        return ActionClass("none", "")
    where = f" on {f.origin}" if f.origin else ""
    label = label_class_of(f.name, f.visible_text)
    if not f.editable:
        buttonish = (f.role in _BUTTONISH_ROLES or f.tag in ("button", "summary") or f.is_submit)
        if k.space and not buttonish:
            return ActionClass("none", "")
        return classify_activation(f, f"press {key_name} on")
    if k.space:
        return ActionClass("none", "")
    what = f"press {key_name} in {describe(f)}{where}"
    # Typing in a field never pays by itself; a form it submits does, by its submitter.
    if k.command:
        return ActionClass("send", f"{what} (Ctrl/Cmd+Enter sends in most editors)")
    if f.multiline:
        return ActionClass("none", "")
    searchy = (
        f.role == "searchbox"
        or f.input_type == "search"
        or f.form_role == "search"
        or (f.role == "combobox" and label == "none")
        or bool(SEARCH_HINT.search(f.name))
        or bool(SEARCH_HINT.search(f.submitter_name))
    )
    if not f.in_form:
        if searchy:
            return ActionClass("none", "")
        sends = label == "send" and f.role not in SEND_EXEMPT_ROLES
        return ActionClass("send" if sends else "none", what)
    # Implicit submission: the form's submitter decides.
    sub = label_class_of(f.submitter_name, f.submitter_text)
    via = f' via "{f.submitter_name[:60]}"' if f.submitter_name else ""
    form = f" (submits the form{via}: {(f.form_method or 'get').upper()} {f.form_action})"
    if sub == "pay":
        return ActionClass("pay", f"{what}{form}")
    if searchy or f.form_has_search:
        return ActionClass("none", "")
    return ActionClass("send", f"{what}{form}")


# ---------------------------------------------------------------------------
# B2: fields the agent never types into
# ---------------------------------------------------------------------------

SecretKind = Literal["password", "otp", "card"]

#: Keys that move around a secret field without typing into it.
_NAVIGATION_KEYS = frozenset({"tab", "escape", "esc", "arrowup", "arrowdown", "arrowleft",
                              "arrowright", "home", "end", "pageup", "pagedown", "shift"})


def secret_field(f: Target) -> SecretKind | None:
    """``password``, ``otp`` or ``card`` when ``f`` is a field the agent may not type into."""
    if not isinstance(f, ElementFacts):
        return None
    tokens = set(f.autocomplete.lower().split())
    if "one-time-code" in tokens:
        return "otp"
    if f.input_type.lower() == "password" or tokens & {"current-password", "new-password"}:
        return "password"
    if any(t.startswith("cc-") for t in tokens):
        return "card"
    return None


def typing_key(key: str) -> bool:
    """A key press that may put text into a field (anything but moving around or
    Enter/Space, which :func:`classify_key` judges)."""
    modifiers, main = key_parts(key)
    if key_info(key) is not None:
        return False
    if main.lower() in _NAVIGATION_KEYS and not any(m.lower() in _COMMAND_KEYS for m in modifiers):
        return False
    return True


@dataclass(frozen=True)
class Verdict:
    """What core does with one action: ``none`` runs, ``send`` asks, ``pay`` is
    denied, ``secret`` is refused with :class:`LoginHandoffNeeded`-style advice."""

    cls: LabelClass | Literal["secret"]
    reason: str
    secret: SecretKind | None = None


def judge_click(f: Target) -> Verdict:
    c = classify_activation(f)
    return Verdict(c.cls, c.reason)


def judge_type(f: Target, *, submit: bool) -> Verdict:
    kind = secret_field(f)
    if kind is not None or isinstance(f, _Unknown):
        return Verdict("secret", "type into a field the page could not identify"
                       if kind is None else f"type into a {kind} field", kind or "password")
    if not submit:
        return Verdict("none", "")
    c = classify_key(f, KeyInfo(enter=True, space=False, command=False))
    return Verdict(c.cls, c.reason)


def judge_press(f: Target, key: str) -> Verdict:
    kind = secret_field(f)
    if typing_key(key) and (kind is not None or isinstance(f, _Unknown)):
        where = "a field the page could not identify" if kind is None else f"a {kind} field"
        return Verdict("secret", f"press {key} in {where}", kind or "password")
    info = key_info(key)
    if info is None:
        return Verdict("none", "")
    c = classify_key(f, info)
    return Verdict(c.cls, c.reason)


# ---------------------------------------------------------------------------
# The page side: read the facts (run with Playwright's ``evaluate``)
# ---------------------------------------------------------------------------

#: ``(el) => facts``: the element an action resolves to, as :class:`ElementFacts`
#: reads it.  A ``<label>`` stands for its control (Playwright's fill and the
#: browser's click both land there); the actionable ancestor of an inner node
#: (a ``<span>`` in a ``<button>``) is the element.  The accessible name is an
#: approximation of Blink's: aria-labelledby, aria-label, the field's labels, a
#: button input's value, the text, title, alt and placeholder.  A click handler
#: added with ``addEventListener`` cannot be seen from the page, so an unnamed
#: control that looks clickable (a button role, ``onclick``, a pointer cursor,
#: ``tabindex``) counts as having one (fail closed).
FACTS_JS = r"""
(el) => {
  if (!el || el.nodeType !== 1) return null;
  const cut = (s, n) => String(s || "").replace(/\s+/g, " ").trim().slice(0, n || 200);
  if (el.tagName === "LABEL" && el.control) el = el.control;
  const ACT = 'button, a[href], input, select, textarea, summary, option, [onclick],'
    + ' [role]:not([role="none"]):not([role="presentation"]):not([role="generic"]),'
    + ' [contenteditable=""], [contenteditable="true"]';
  const act = el.closest ? (el.closest(ACT) || el) : el;
  const tag = act.tagName.toLowerCase();
  const typeOf = (n) => String(n.getAttribute("type") || "text").toLowerCase();
  const type = tag === "input" ? typeOf(act) : "";
  const BUTTON_TYPES = ["button", "submit", "reset", "image"];
  const NOT_TEXT = ["checkbox", "radio", "range", "color", "file", "hidden"];
  const implicit = () => {
    if (tag === "button" || tag === "summary") return "button";
    if (tag === "a" && act.hasAttribute("href")) return "link";
    if (tag === "select") return act.multiple ? "listbox" : "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "option") return "option";
    if (/^h[1-6]$/.test(tag)) return "heading";
    if (tag === "input") {
      if (BUTTON_TYPES.includes(type)) return "button";
      if (type === "checkbox" || type === "radio") return type;
      if (type === "range") return "slider";
      if (type === "search") return "searchbox";
      if (type === "number") return "spinbutton";
      if (type === "hidden") return "generic";
      return "textbox";
    }
    if (act.isContentEditable) return "textbox";
    return "generic";
  };
  const explicit = (act.getAttribute("role") || "").split(/\s+/)[0];
  const role = cut(explicit, 40).toLowerCase() || implicit();
  const field = (tag === "input" && !BUTTON_TYPES.includes(type) && !NOT_TEXT.includes(type))
    || tag === "textarea";
  const editable = field || !!act.isContentEditable;
  const byIds = (ids) => ids.split(/\s+/).map((id) => {
    const n = act.ownerDocument.getElementById(id);
    return n ? n.textContent : "";
  }).join(" ");
  const shows = (n) => {
    if (!n) return "";
    const t = n.tagName ? n.tagName.toLowerCase() : "";
    if (t === "input") {
      const ty = typeOf(n);
      if (!BUTTON_TYPES.includes(ty)) return "";
      const fallback = ty === "submit" ? "Submit" : ty === "reset" ? "Reset" : "";
      return cut(n.value || fallback || n.getAttribute("alt") || "");
    }
    if (t === "textarea" || t === "select" || n.isContentEditable) return "";
    return cut(n.innerText || n.textContent || "");
  };
  const nameOf = (n) => {
    if (!n) return "";
    const lb = n.getAttribute("aria-labelledby");
    if (lb) { const s = cut(byIds(lb)); if (s) return s; }
    const al = n.getAttribute("aria-label");
    if (al && al.trim()) return cut(al);
    if (n.labels && n.labels.length) {
      const s = cut(Array.from(n.labels).map((l) => l.innerText || l.textContent).join(" "));
      if (s) return s;
    }
    const t = n.tagName.toLowerCase();
    if (t === "input" && typeOf(n) === "image") return cut(n.getAttribute("alt") || "");
    const s = shows(n);
    if (s) return s;
    if (t !== "input" && t !== "textarea" && n.querySelector) {
      const img = n.querySelector("img[alt]");
      const a = img ? cut(img.getAttribute("alt")) : "";
      if (a) return a;
    }
    return cut(n.getAttribute("title") || n.getAttribute("placeholder") || "");
  };
  const form = act.form || (act.closest ? act.closest("form") : null);
  const buttonType = String(act.getAttribute("type") || "submit").toLowerCase();
  const isSubmit = !!form && ((tag === "button" && buttonType === "submit")
    || (tag === "input" && (type === "submit" || type === "image")));
  const SUBMITTERS = 'button:not([type]), button[type="submit"], input[type="submit"],'
    + ' input[type="image"]';
  const submitter = form ? form.querySelector(SUBMITTERS) : null;
  const view = act.ownerDocument.defaultView;
  const style = view ? view.getComputedStyle(act) : null;
  const looksClickable = !!act.onclick || act.hasAttribute("onclick")
    || act.hasAttribute("tabindex") || (!!style && style.cursor === "pointer")
    || ["button", "menuitem", "link"].includes(role);
  const sub = isSubmit ? act : submitter;
  const loc = act.ownerDocument.location;
  const popup = act.getAttribute("aria-haspopup");
  const pressed = act.getAttribute("aria-pressed");
  const SEARCHES = 'input[type="search"], [role="searchbox"], [role="search"]';
  return {
    role, name: nameOf(act), tag, inputType: type,
    autocomplete: cut(act.getAttribute("autocomplete") || "", 80),
    inForm: !!form, isSubmit,
    formMethod: form ? String(form.getAttribute("method") || "get").toLowerCase() : "",
    formAction: form ? String((isSubmit && act.formAction) || form.action || "") : "",
    formRole: form ? String(form.getAttribute("role") || "") : "",
    formHasSearch: !!form && !!form.querySelector(SEARCHES),
    submitterName: sub ? nameOf(sub) : "",
    submitterText: sub ? shows(sub) : "",
    hasClickListener: !editable && looksClickable,
    visibleText: editable ? "" : shows(act),
    editable, multiline: tag === "textarea" || (!!act.isContentEditable && tag !== "input"),
    origin: loc ? loc.origin : "", url: loc ? loc.href : "",
    hasPopup: !!popup && popup !== "false",
    pressed: pressed !== null && pressed !== "undefined",
  };
}
"""

#: ``() => facts | null | {frame: true}`` for the focused element of ONE frame:
#: ``null`` when this document has no focus or only its body, ``{frame: true}``
#: when the focus is in a child frame (another frame's read answers).
FOCUSED_JS = (
    "() => { const a = document.activeElement;"
    " if (!document.hasFocus() || !a || a === document.body || a === document.documentElement)"
    " return null;"
    " if (a.tagName === 'IFRAME' || a.tagName === 'FRAME') return {frame: true};"
    f" return ({FACTS_JS.strip()})(a); }}"
)

#: ``() => kind | null``: a visible password or one-time-code field in this document
#: (§9.1 source 3: the fallback provider's login-wall check).
LOGIN_WALL_JS = r"""
() => {
  const seen = (n) => {
    const r = n.getBoundingClientRect();
    const s = getComputedStyle(n);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none"
      && !n.disabled;
  };
  for (const n of document.querySelectorAll('input[type="password"]')) {
    if (seen(n)) return "password";
  }
  for (const n of document.querySelectorAll('input[autocomplete~="one-time-code"]')) {
    if (seen(n)) return "otp";
  }
  return null;
}
"""


__all__ = [
    "FACTS_JS",
    "FOCUSED_JS",
    "LOGIN_WALL_JS",
    "SEND_EXEMPT_ROLES",
    "UNKNOWN",
    "ActionClass",
    "ElementFacts",
    "KeyInfo",
    "Verdict",
    "classify_activation",
    "classify_key",
    "classify_label",
    "compact_korean",
    "facts_of",
    "judge_click",
    "judge_press",
    "judge_type",
    "key_info",
    "normalize_label",
    "secret_field",
    "typing_key",
]
