"""Inbound secret redaction for Jarvis's chat (M90 §4.1, §8.3).

A Google client ID or secret belongs only in the settings form on the PC.  A
person who pastes one into the Jarvis chat, a messenger or an ``ask_user``
answer by mistake must not leave it in the model's context or in the
transcript.  :func:`scrub` replaces it with ``[removed: <what>]`` before the
text reaches either; :func:`model_note` is the line that tells the model what
happened, so Jarvis answers "please paste it in the settings window instead; I
did not keep it" instead of asking again.

Applied only to the Jarvis session (``session.role == "jarvis"``), in
:func:`snowpea_core.agent.prompt_refs.prepare_prompt` (the one place the
desktop, web, TUI and messenger prompts all pass) and in ``ask_user``'s answer.

What is caught:

* a Google client secret (``GOCSPX-…``);
* a Google client ID (``<digits>-<id>.apps.googleusercontent.com``);
* ``NAME = value`` / ``"NAME": "value"`` for ``client_secret`` and for every
  input a preset's catalog entry marks ``secret`` (``GOOGLE_OAUTH_CLIENT_SECRET``…),
  which also covers the ``client_secret.json`` Google lets you download;
* the same inside text attachments and ``@file`` contents that are inlined
  into the prompt, since they are scrubbed as part of the model's text.

What is not caught (so nothing here is a promise that a paste is harmless):

* a secret inside an image, a screenshot or a binary attachment;
* a bare legacy secret with no ``GOCSPX-`` prefix and no name next to it;
* a secret that is split over several messages or spelled out with spaces;
* the message as it stays in the messenger's own history (Telegram, Discord):
  snowpea cannot delete it there, so the guide tells the person to.

Passwords for a site login and API keys of other kinds are the browser
credentials work package's (WP25); this module has one place to add patterns
(:data:`RULES`) when that lands.
"""

from __future__ import annotations

import contextlib
import logging
import re
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("snowpea.jarvis.secret_scrub")

#: The marker that replaces a secret: short, readable in the transcript.
MARK = "[removed: {what}]"


@dataclass(frozen=True)
class Rule:
    """One thing to remove: its pattern and what the marker calls it."""

    what: str
    pattern: re.Pattern[str]
    #: Named groups holding the value to replace (the one that matched); empty: the
    #: whole match.
    groups: tuple[str, ...] = ()
    #: A named value is removed only when it looks like a secret (not prose).
    named: bool = False


#: A reference or a placeholder as a whole value, not a secret (matched exactly, so
#: ``$realsecret`` or ``xxxreal`` is still removed).
_NOT_A_VALUE = re.compile(
    r"^(?:(?-i:\$\{[A-Z_][A-Z0-9_]*\}|\$[A-Z_][A-Z0-9_]*)|<[^<>\s]*>|x{3,}|\*{3,}|\.{3,}"
    r"|\[removed:[^\]]*\])$",
    re.IGNORECASE,
)


def looks_like_secret(value: str) -> bool:
    """A value next to a secret's name that is not plain prose (``optional``, ``required``):
    it has no whitespace and a digit, a symbol or enough length to be random."""
    if re.search(r"\s", value) or len(value) < 6:
        return False
    return bool(re.search(r"[0-9_\-/+=~]", value)) or len(value) >= 20


def _secret_names() -> list[str]:
    """Names that hold a client secret: ``client_secret`` and the catalog's secret inputs."""
    from snowpea_core.tools import mcp_catalog

    names = {"client_secret", "clientSecret"}
    for preset in mcp_catalog.PRESETS:
        for item in preset.get("inputs") or []:
            if item.get("secret") and item.get("name"):
                names.add(str(item["name"]))
    return sorted(names, key=len, reverse=True)


def _build() -> tuple[Rule, ...]:
    named = "|".join(re.escape(n) for n in _secret_names())
    return (
        Rule(
            "client secret",
            re.compile(
                rf"(?i)(?<![A-Za-z0-9_])(?:{named})[\"']?\s*[:=]\s*"
                r"(?:\"(?P<dq>[^\"\n]{6,}?)\"|'(?P<sq>[^'\n]{6,}?)'"
                r"|(?P<bare>\$\{[^}\s]*\}|[^\s\"',;{}\[\]]{6,}))",
            ),
            groups=("dq", "sq", "bare"),
            named=True,
        ),
        Rule("Google client secret", re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{8,}")),
        Rule(
            "Google client ID",
            re.compile(r"\b\d{6,}-[a-z0-9]{8,}\.apps\.googleusercontent\.com\b"),
        ),
    )


#: Every rule, in the order they apply (a named assignment before the bare token).
RULES: tuple[Rule, ...] = _build()


@dataclass(frozen=True)
class Scrubbed:
    text: str
    #: What was removed, once each, in the order found (``"Google client secret"``…).
    found: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.found)


def scrub(text: str | None) -> Scrubbed:
    """``text`` with every secret replaced by its marker, and what was removed."""
    body = str(text or "")
    found: list[str] = []
    for rule in RULES:

        def swap(match: re.Match[str], rule: Rule = rule) -> str:
            name = next((g for g in rule.groups if match.group(g) is not None), None)
            value = match.group(name) if name else match.group(0)
            if _NOT_A_VALUE.match(value) or (rule.named and not looks_like_secret(value)):
                return match.group(0)
            if rule.what not in found:
                found.append(rule.what)
            mark = MARK.format(what=rule.what)
            if name is None:
                return mark
            whole = match.group(0)
            start, end = match.start(name) - match.start(0), match.end(name) - match.start(0)
            return whole[:start] + mark + whole[end:]

        body = rule.pattern.sub(swap, body)
    return Scrubbed(body, tuple(found))


def model_note(found: tuple[str, ...]) -> str:
    """The line that goes to the model after a scrubbed message."""
    names = ", ".join(found)
    return (
        f"[snowpea removed a pasted secret from the message above ({names}) before you saw it; "
        "it was not stored. Do not ask for it again and do not guess it. Tell the person, in "
        "their language, to enter it only in the settings window on their PC (Settings > "
        "Jarvis > Connect), and that a copy may remain in a messenger's own chat history, "
        "where they should delete it.]"
    )


def is_jarvis(session: Any) -> bool:
    return getattr(session, "role", None) == "jarvis"


def scrub_text_for(session: Any, text: str) -> tuple[str, tuple[str, ...]]:
    """``text`` as the Jarvis session may keep or be sent it, with what was removed
    (any other session: unchanged).  The note for the model is the caller's to add."""
    if not is_jarvis(session):
        return text, ()
    clean = scrub(text)
    return clean.text, clean.found


def scrub_prompt(text: str, model_text: str) -> tuple[str, str, tuple[str, ...]]:
    """``(text, model_text, found)`` for one prompt: both scrubbed, and the note appended
    to the model's text when anything was removed."""
    clean = scrub(text)
    model = scrub(model_text)
    found = tuple(dict.fromkeys((*clean.found, *model.found)))
    if not found:
        return text, model_text, ()
    return clean.text, f"{model.text}\n\n{model_note(found)}", found


def record(core: Any, found: tuple[str, ...]) -> None:
    """One ledger line per scrubbed message: what kinds, never the values."""
    log.info("jarvis: removed a pasted secret from an inbound message (%s)", ", ".join(found))
    service = getattr(core, "jarvis", None)
    with contextlib.suppress(Exception):
        service.engine.ledger.append({"type": "secret_removed", "what": list(found)})


__all__ = ["MARK", "RULES", "Rule", "Scrubbed", "is_jarvis", "model_note", "record", "scrub",
           "scrub_prompt"]
