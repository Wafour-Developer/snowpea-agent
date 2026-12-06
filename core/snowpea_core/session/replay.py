"""A compact ``session.resume`` replay (capability ``resumeCoalesce``).

A long session's log is mostly streaming fragments: one ``message.delta`` or
``message.reasoning`` event per few characters the model produced.  The
largest sessions on a real machine hold 200 000+ events, 9 in 10 of them
fragments, and a full replay sent them all (tens of megabytes) for a client
to fold one by one.  Every surface folds a run of fragments by appending their
text in order, so one event carrying the run's text has the same effect.
"""

from __future__ import annotations

from typing import Any

#: Kinds whose consecutive events (same turn and step) fold into one.
_FOLDED = frozenset({"message.delta", "message.reasoning"})


def coalesce_events(
    events: list[dict[str, Any]], *, open_turn: str | None = None
) -> list[dict[str, Any]]:
    """``events`` with each run of fragments folded into its last event.

    A run is consecutive events of one kind in :data:`_FOLDED` with the same
    ``turnId`` and ``step``.  It becomes one event of that kind whose
    ``payload.text`` is the run's text joined, whose other payload fields
    (``chars``, a running total) are the last event's, and whose ``seq`` and
    ``ts`` are the last event's, so a client tracking the highest seq seen
    stays exact.  Left as stored: the events of ``open_turn`` (the turn still
    running, whose fragments may also reach the client live) and a run that
    ends the list (it may still be growing).  The input is not changed.
    """
    out: list[dict[str, Any]] = []
    run: list[dict[str, Any]] = []

    def flush(*, last: bool) -> None:
        if not run:
            return
        if len(run) == 1 or last:
            out.extend(run)
        else:
            tail = run[-1]
            payload = dict(tail.get("payload") or {})
            payload["text"] = "".join(
                str((event.get("payload") or {}).get("text") or "") for event in run
            )
            out.append({**tail, "payload": payload})
        run.clear()

    for event in events:
        kind = event.get("kind")
        foldable = kind in _FOLDED and (
            open_turn is None or event.get("turnId") != open_turn
        )
        if run and not (
            foldable
            and kind == run[0].get("kind")
            and event.get("turnId") == run[0].get("turnId")
            and event.get("step") == run[0].get("step")
        ):
            flush(last=False)
        if foldable:
            run.append(event)
        else:
            out.append(event)
    flush(last=True)
    return out
