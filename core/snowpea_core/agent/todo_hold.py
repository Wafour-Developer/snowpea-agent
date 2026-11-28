"""Task-list hold after a person stops the turn (Stop / interrupt).

While held, verify-on-stop and unfinished-work must not keep the old list going
until the person asks to resume or the model updates the list with ``write_todos``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core
    from snowpea_core.session.session import Session

from snowpea_core.agent.verify_gate import todo_waits

#: Whole-message resume phrases only; nothing matches inside a long paragraph.
_MAX_RESUME_LEN = 120
_RESUME = re.compile(
    r"^(?:"
    r"계속(?:해|하세요|해줘|해\s*주세요|하자)?|이어서(?:\s*해)?|재개|"
    r"continue|go\s+on|resume|keep\s+going"
    r")\s*[.!?…]*$",
    re.IGNORECASE,
)

HELD_RUNTIME_LINE = (
    "The task list is on hold because the person stopped the work; "
    "do not resume it unless they ask."
)


def open_items(session: Any) -> list[dict[str, str]]:
    """Open to-do rows that are not blocked or waiting on the person."""
    todos = [t for t in (getattr(session, "todos", None) or []) if isinstance(t, dict)]
    return [
        t
        for t in todos
        if t.get("status") in ("pending", "in_progress")
        and not todo_waits(str(t.get("content") or ""))
    ]


def held(session: Any) -> bool:
    return bool(getattr(session, "todos_held_since", None))


def resume_requested(text: str) -> bool:
    """True when a short user message clearly asks to continue the stopped work."""
    stripped = (text or "").strip()
    if not stripped or len(stripped) > _MAX_RESUME_LEN:
        return False
    return bool(_RESUME.match(stripped))


def resume_granted(session: Any) -> bool:
    return bool(getattr(session, "todos_resume_granted", False))


def block_stop_continuations(session: Any, *, step: int) -> bool:
    """Whether turn.stopping must not nudge about the held list this turn."""
    if resume_granted(session):
        return False
    if held(session):
        return True
    # A reply-only turn right after Stop must not reopen the old list.
    if step == 0 and getattr(session, "last_turn_reason", None) == "interrupted":
        return True
    return False


async def persist_held(core: Core | None, session: Session) -> None:
    store = getattr(core, "store", None) if core is not None else None
    if store is None or not hasattr(store, "update_todos_held"):
        return
    value = getattr(session, "todos_held_since", None)
    await store.update_todos_held(session.id, value)


async def mark_held(core: Core, session: Session, turn_id: str) -> None:
    if session.is_subagent or not open_items(session):
        return
    session.todos_held_since = turn_id
    session.todos_resume_granted = False
    await persist_held(core, session)


async def release_hold(core: Core | None, session: Session, *, grant_resume: bool = False) -> None:
    if not held(session) and not grant_resume:
        return
    session.todos_held_since = None
    if grant_resume:
        session.todos_resume_granted = True
    await persist_held(core, session)


__all__ = [
    "HELD_RUNTIME_LINE",
    "block_stop_continuations",
    "held",
    "mark_held",
    "open_items",
    "persist_held",
    "release_hold",
    "resume_granted",
    "resume_requested",
]