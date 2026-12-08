"""Settings only a local person changes, whatever the caller writes (M90).

Judged on the whole document before and after a write (never on the patch),
so a write that replaces or deletes a whole section, or resets it to the
defaults, cannot change them either.  Every writer other than a local person
checks it: the agent's ``settings_set`` tool in every mode
(``tools/settings_tools``), and ``settings.set`` from a remote web login, a
browser or a connector (``server/settings_handlers``).  An edit of
``settings.json`` on disk is held back until a local person accepts it
(``config/hot_reload``: the ``browser.module.*`` leaves are endpoint and
daemon leaves of ``settings_leaves.COMMAND_LIKE``).
"""

from __future__ import annotations

from typing import Any

#: ``(path, why)``.
LOCAL_PERSON_SETTINGS: tuple[tuple[str, ...], ...] = (
    # P1 review, H2: the global guidelines' switch and save cap.
    ("agent", "globalGuidelines"),
    ("agent", "globalGuidelinesMaxChars"),
    # M90 §16 (WP14 review): where the browser module comes from, whether it
    # updates itself and whether it may run without a sandbox.
    ("browser", "module", "feed"),
    ("browser", "module", "autoUpdate"),
    ("browser", "module", "allowNoSandbox"),
    # M90 §12 (WP6): the executable the Jarvis browser runs, and which one.
    ("jarvis", "browser", "path"),
    ("jarvis", "browser", "provider"),
)


def _setting(settings: Any, path: tuple[str, ...]) -> Any:
    node = settings
    for part in path:
        if isinstance(node, dict):
            node = node.get(part)
        else:
            node = getattr(node, part, None)
        if node is None:
            return None
    return node


def changed(before: Any, after: Any) -> list[str]:
    """Dotted :data:`LOCAL_PERSON_SETTINGS` whose value differs (models or dumps)."""
    return [
        ".".join(path) for path in LOCAL_PERSON_SETTINGS
        if _setting(before, path) != _setting(after, path)
    ]


def tool_refusal(before: Any, after: Any) -> str | None:
    """Why the agent's ``settings_set`` tool may not make this change."""
    found = changed(before, after)
    if not found:
        return None
    return (f"{', '.join(found)} is a local person's setting: change it in Settings, "
            "not from a session")


__all__ = ["LOCAL_PERSON_SETTINGS", "changed", "tool_refusal"]
