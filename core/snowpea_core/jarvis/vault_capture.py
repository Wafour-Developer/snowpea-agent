"""Chat capture of logins (M90 §9.6.3 (b), WP25): a safety net, not a channel.

The advertised way to give Jarvis a login is the secure form (``jarvis.vault.add``
from Settings › Jarvis › Logins).  When a person types an ID and a password
into a chat anyway, this module takes them out **before any model turn**:

1. :func:`scan` finds labelled pairs ("아이디 kim 비번 hunter2", ``id: x pw: y``,
   "ID/PW: x / y", "username … password …") and a site mention.
2. The values go to a :class:`PendingSlots` slot in memory only (10 minutes,
   never written anywhere).
3. The text the transcript keeps gets :data:`MARK` in their place; the model
   reads :data:`MARK` plus a note naming the slot (``pending-<n>``), never a value.
4. When the site resolves to an exact origin, the server itself puts a
   ``credential_confirm`` card to the person ("Save the login for
   https://github.com as ki***?").  Confirm moves the values into the vault;
   decline, expiry or the slot's timeout wipe them.  Without a site, Jarvis
   asks the person and proposes the card with ``credential_confirm``.

Where it runs: :func:`snowpea_core.agent.prompt_refs.prepare_prompt` for the
Jarvis session and its workers (every surface's prompt passes there), and
``gateway.router`` for every messenger message before it is routed anywhere
(commands, question answers and prompts alike).

Known misses (it is heuristic, §9.6.3): an unlabelled password ("my github
login is kim / hunter2!"), a password split over two messages, one in an
image, a password typed with only a label but no ID, and a value containing
spaces.  The messenger provider has already received the text; on Discord
and Slack it stays visible until the person deletes it.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from snowpea_core.jarvis.vault import mask_user, normalize_origin

log = logging.getLogger("snowpea.jarvis.vault_capture")

#: What replaces a captured ID and password in the stored text.
MARK = "[로그인 정보 숨김 / login details removed]"
#: How long a captured pair waits for the person's confirmation.
SLOT_TTL_SEC = 600.0
#: Captured pairs that may wait at once; a new one wipes the oldest.
MAX_SLOTS = 20

_ID_LABELS = (r"아이디|계정|이메일|로그인\s*(?:아이디|id)?|"
              r"(?<![A-Za-z0-9])(?:user\s*name|username|user\s*id|userid|login|"
              r"e-?mail|id|user)(?![A-Za-z0-9])")
_PW_LABELS = (r"비밀번호|비번|패스워드|암호|"
              r"(?<![A-Za-z0-9])(?:password|passwd|pass\s*word|pwd|pw|pass)(?![A-Za-z0-9])")
#: A label's separator: ``:`` / ``=`` (strong), a Korean particle, ``is``, or space.
_SEP = r"(?P<{name}>\s*[:=：]\s*|\s*(?:은|는|이|가)\s*|\s+is\s+|\s+)"
_VALUE = r"[^\s,;'\"`]{1,128}"
_JOIN = r"[\s,;/]*(?:(?:이고|이구|고|이며|이랑|랑|and|&)\s*)?[^\n]{0,40}?"

_PAIR = re.compile(
    rf"(?P<il>{_ID_LABELS}){_SEP.format(name='isep')}(?P<user>{_VALUE}){_JOIN}"
    rf"(?P<pl>{_PW_LABELS}){_SEP.format(name='psep')}(?P<pw>{_VALUE})",
    re.IGNORECASE,
)
_SLASH = re.compile(
    rf"(?P<il>{_ID_LABELS})\s*/\s*(?P<pl>{_PW_LABELS})\s*(?:[:=：]|은|는)?\s*"
    rf"(?P<user>[^\s/,;'\"`]{{1,128}})\s*/\s*(?P<pw>{_VALUE})",
    re.IGNORECASE,
)
_HANGUL_TAIL = re.compile(r"(?<=[\x21-\x7e])[가-힣]+$")
_DOMAIN = re.compile(r"(?<![@\w.-])((?:[a-z0-9-]+\.)+[a-z]{2,24})(?![\w-])", re.IGNORECASE)

#: Site names people say, and the exact origin the card proposes.
KNOWN_SITES: dict[str, str] = {
    "github": "https://github.com", "깃허브": "https://github.com",
    "gitlab": "https://gitlab.com",
    "google": "https://accounts.google.com", "구글": "https://accounts.google.com",
    "gmail": "https://accounts.google.com", "지메일": "https://accounts.google.com",
    "naver": "https://nid.naver.com", "네이버": "https://nid.naver.com",
    "kakao": "https://accounts.kakao.com", "카카오": "https://accounts.kakao.com",
    "notion": "https://www.notion.so", "노션": "https://www.notion.so",
    "slack": "https://slack.com", "슬랙": "https://slack.com",
    "coupang": "https://login.coupang.com", "쿠팡": "https://login.coupang.com",
    "amazon": "https://www.amazon.com", "아마존": "https://www.amazon.com",
    "facebook": "https://www.facebook.com", "페이스북": "https://www.facebook.com",
    "instagram": "https://www.instagram.com", "인스타": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "링크드인": "https://www.linkedin.com",
}


@dataclass(frozen=True)
class Found:
    """One captured pair (values in memory only)."""

    username: str
    password: str
    start: int
    end: int


def _clean(value: str) -> str:
    return _HANGUL_TAIL.sub("", value).rstrip(".)")  # "kim이고" -> "kim"


def _strong(sep: str) -> bool:
    return bool(re.fullmatch(r"\s*[:=：]\s*", sep or ""))


def _password_like(value: str, sep: str) -> bool:
    if len(value) < 4:
        return False
    if _strong(sep):
        return True
    # Without a ':' the value must look like a password, not a word
    # ("password is wrong", "비번은 뭐야").
    return bool(re.search(r"[0-9!@#$%^&*_+\-=~?]", value)) or (
        bool(re.search(r"[a-z]", value)) and bool(re.search(r"[A-Z]", value)))


def scan(text: str) -> list[Found]:
    """Labelled ID/password pairs in ``text`` (see the module doc)."""
    if not text or len(text) > 20000:
        return []
    out: list[Found] = []
    taken: list[tuple[int, int]] = []
    for pattern in (_SLASH, _PAIR):
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < b and a < end for a, b in taken):
                continue
            user = _clean(match.group("user"))
            password = _clean(match.group("pw")) if pattern is _PAIR else match.group("pw")
            psep = match.groupdict().get("psep") or ":"
            if len(user) < 2 or not _password_like(password, psep):
                continue
            if re.fullmatch(_PW_LABELS, user, re.IGNORECASE):
                continue  # "id and password: x" is not an ID
            end = match.start("pw") + len(password)
            out.append(Found(user, password, start, end))
            taken.append((start, end))
    out.sort(key=lambda f: f.start)
    return out


def site_of(text: str, found: list[Found]) -> tuple[str | None, str | None]:
    """``(site words, exact origin)`` named in ``text`` outside the captured values."""
    holes = [(f.start, f.end) for f in found]

    def outside(span: tuple[int, int]) -> bool:
        return not any(span[0] < b and a < span[1] for a, b in holes)

    for match in _DOMAIN.finditer(text):
        if outside(match.span()):
            domain = match.group(1).lower()
            origin = normalize_origin(f"https://{domain}", stored=True)
            if origin is not None:
                return domain, origin
    lowered = text.lower()
    best: tuple[int, str] | None = None
    for name in KNOWN_SITES:
        at = lowered.find(name)
        while at >= 0 and not outside((at, at + len(name))):
            at = lowered.find(name, at + 1)
        if at >= 0 and (best is None or at < best[0]):
            best = (at, name)
    if best is not None:
        return best[1], KNOWN_SITES[best[1]]
    return None, None


# ---------------------------------------------------------------------------
# pending slots
# ---------------------------------------------------------------------------


@dataclass
class Slot:
    id: str
    username: str = field(repr=False)
    password: str = field(repr=False)
    site: str | None
    origin: str | None
    created: float
    surface: str
    session_id: str | None = None

    @property
    def user_hint(self) -> str:
        return mask_user(self.username)

    def wipe(self) -> None:
        self.username = ""
        self.password = ""


class PendingSlots:
    """Captured pairs waiting for the person (memory only, :data:`SLOT_TTL_SEC`).

    At most :data:`MAX_SLOTS` wait at once (a new one wipes the oldest), and
    each is wiped by its own timer when it expires, with no later activity
    needed (an idle daemon keeps no expired value in memory)."""

    def __init__(self, ttl: float = SLOT_TTL_SEC) -> None:
        self.ttl = ttl
        self._slots: dict[str, Slot] = {}
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def put(self, found: Found, *, site: str | None, origin: str | None, surface: str,
            session_id: str | None = None) -> Slot:
        self.sweep()
        dropped: list[Slot] = []
        with self._lock:
            slot = Slot(id=f"pending-{next(self._ids)}", username=found.username,
                        password=found.password, site=site, origin=origin,
                        created=time.monotonic(), surface=surface, session_id=session_id)
            while len(self._slots) >= MAX_SLOTS:
                oldest = next(iter(self._slots))
                dropped.append(self._slots.pop(oldest))
            self._slots[slot.id] = slot
        for old in dropped:
            self._cancel(old.id)
            old.wipe()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None  # no loop (a sync caller): the next sweep wipes it
        if loop is not None:
            self._timers[slot.id] = loop.call_later(self.ttl, self.wipe, slot.id)
        return slot

    def _cancel(self, slot_id: str) -> None:
        timer = self._timers.pop(slot_id, None)
        if timer is not None:
            timer.cancel()

    def peek(self, slot_id: str) -> Slot | None:
        self.sweep()
        with self._lock:
            return self._slots.get(str(slot_id))

    def take(self, slot_id: str) -> Slot | None:
        """Remove and return the slot (the caller wipes it after use)."""
        self.sweep()
        self._cancel(str(slot_id))
        with self._lock:
            return self._slots.pop(str(slot_id), None)

    def wipe(self, slot_id: str) -> bool:
        slot = self.take(slot_id)
        if slot is not None:
            slot.wipe()
        return slot is not None

    def sweep(self) -> None:
        now = time.monotonic()
        with self._lock:
            old = [k for k, s in self._slots.items() if now - s.created > self.ttl]
            for key in old:
                self._slots.pop(key).wipe()
        for key in old:
            self._cancel(key)

    def ids(self) -> list[str]:
        self.sweep()
        with self._lock:
            return list(self._slots)


def slots_of(core: Any) -> PendingSlots:
    found = getattr(core, "vault_slots", None)
    if not isinstance(found, PendingSlots):
        found = PendingSlots()
        core.vault_slots = found
    return found


# ---------------------------------------------------------------------------
# capture
# ---------------------------------------------------------------------------


@dataclass
class Capture:
    text: str
    model_note: str | None = None
    slots: list[Slot] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return self.model_note is not None


def enabled(core: Any) -> bool:
    vault = getattr(getattr(getattr(core, "settings", None), "jarvis", None), "vault", None)
    return bool(getattr(vault, "chatCapture", True))


def _jarvis(core: Any) -> Any:
    service = getattr(core, "jarvis", None)
    return service if service is not None and getattr(service, "running", False) else None


def can_save(core: Any) -> bool:
    vault = getattr(getattr(getattr(core, "settings", None), "jarvis", None), "vault", None)
    return bool(getattr(vault, "enabled", True)) and _jarvis(core) is not None


def redact(text: str, found: list[Found]) -> str:
    out = text
    for item in sorted(found, key=lambda f: f.start, reverse=True):
        out = out[: item.start] + MARK + out[item.end:]
    return out


def redact_like(text: str, original: str, found: list[Found]) -> str:
    """``text`` (e.g. the model's copy, with @file contents) with the same spans removed."""
    out = text
    for item in found:
        out = out.replace(original[item.start:item.end], MARK)
    return out


def capture(core: Any, text: str, *, surface: str, session_id: str | None = None,
            offer: bool = True) -> Capture:
    """Take any labelled login out of ``text`` (see the module doc).

    ``offer``: put the confirm card to the person now (when the site resolved
    and Jarvis runs).  The returned :class:`Capture` has the text to keep and
    the note for the model; it never holds a value.
    """
    if not enabled(core):
        return Capture(text)
    found = scan(text)
    if not found:
        return Capture(text)
    site, origin = site_of(text, found)
    clean = redact(text, found)
    if not can_save(core):
        return Capture(clean, (
            "[login details were removed from this message and NOT saved (Jarvis or its "
            "vault is off). Never repeat or ask for a password in chat; the secure form is "
            "Settings › Jarvis › Logins]"), [])
    slots = slots_of(core)
    made = [slots.put(item, site=site, origin=origin, surface=surface, session_id=session_id)
            for item in found]
    notes = []
    for slot in made:
        if origin is not None:
            notes.append(
                f'[credential {slot.id} captured for "{site}"; a card asks the person to '
                f"confirm saving it for {origin}. You never see the password: do not ask for "
                "it or repeat it. Tell the person you removed it from the chat, and that "
                "the secure form (Settings › Jarvis › Logins) is the way next time]")
        else:
            notes.append(
                f"[credential {slot.id} captured (no site named); ask the person which site "
                f'it is for, then call credential_confirm {{pending: "{slot.id}", origin}} '
                "with the exact https origin. You never see the password]")
    if offer:
        for slot in made:
            if slot.origin is not None:
                schedule_offer(core, slot.id, slot.origin)
    log.info("vault capture: %d login(s) taken out of a %s message", len(made), surface)
    return Capture(clean, "\n".join(notes), made)


def schedule_offer(core: Any, slot_id: str, origin: str) -> None:
    """Put the ``credential_confirm`` card up (in the background)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(offer_card(core, slot_id, origin))
    pending = getattr(core, "_vault_tasks", None)
    if pending is None:
        pending = set()
        core._vault_tasks = pending
    pending.add(task)
    task.add_done_callback(pending.discard)


async def offer_card(core: Any, slot_id: str, origin: str, *, note: Any = None) -> Any:
    """The ``credential_confirm`` proposal for ``slot_id``; wipes the slot on failure."""
    from snowpea_core.jarvis import proposals, vault_tools

    del vault_tools  # imported for its proposal kinds
    service = _jarvis(core)
    session = service.session() if service is not None else None
    if service is None or session is None:
        slots_of(core).wipe(slot_id)
        return None
    try:
        return await proposals.desk_of(service).propose(
            session, "credential_confirm", {"pending": slot_id, "origin": origin},
            note=note, person_turn=f"vault-{slot_id}")
    except proposals.ProposalRefused as exc:
        slots_of(core).wipe(slot_id)
        with contextlib.suppress(Exception):
            await service.deliver_wake(
                f"[vault] the login captured as {slot_id} could not be offered for saving "
                f"({exc}); it was wiped. Ask the person to use the secure form.")
        return None


__all__ = [
    "MARK",
    "Capture",
    "Found",
    "PendingSlots",
    "Slot",
    "capture",
    "offer_card",
    "redact",
    "scan",
    "site_of",
    "slots_of",
]
