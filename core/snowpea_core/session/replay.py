"""A compact ``session.resume`` replay (capability ``resumeCoalesce``).

A long session's log is mostly streaming fragments: one ``message.delta`` or
``message.reasoning`` event per few characters the model produced.  The
largest sessions on a real machine hold 200 000+ events, 9 in 10 of them
fragments, and a full replay sent them all (tens of megabytes) for a client
to fold one by one.  Every surface folds a run of fragments by appending their
text in order, so one event carrying the run's text has the same effect.

:class:`Coalescer` folds a stream batch by batch, so the store can feed it a
400 000-event log without holding the raw events all at once.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

#: Kinds whose consecutive events (same turn and step) fold into one.
_FOLDED = frozenset({"message.delta", "message.reasoning"})


class Coalescer:
    """Folds events fed in seq order; see :func:`coalesce_events` for the rules.

    :meth:`feed` returns the events that are final so far, :meth:`finish` the
    rest.  Each output is ``(event, first_seq)``: ``first_seq`` is the seq of
    the first stored event folded into it (its own seq when nothing was).
    ``fold=False`` passes every event through unchanged.
    """

    def __init__(self, *, open_turn: str | None = None, fold: bool = True) -> None:
        self.open_turn = open_turn
        self.fold = fold
        self._run: list[dict[str, Any]] = []

    def _flush(self, out: list[tuple[dict[str, Any], int]], *, last: bool) -> None:
        run = self._run
        if not run:
            return
        if len(run) == 1 or last:
            out.extend((event, int(event.get("seq") or 0)) for event in run)
        else:
            tail = run[-1]
            payload = dict(tail.get("payload") or {})
            payload["text"] = "".join(
                str((event.get("payload") or {}).get("text") or "") for event in run
            )
            out.append(({**tail, "payload": payload}, int(run[0].get("seq") or 0)))
        self._run = []

    def feed(self, events: Iterable[dict[str, Any]]) -> list[tuple[dict[str, Any], int]]:
        """Take the next events; returns those that can no longer change."""
        out: list[tuple[dict[str, Any], int]] = []
        for event in events:
            if not self.fold:
                out.append((event, int(event.get("seq") or 0)))
                continue
            kind = event.get("kind")
            foldable = kind in _FOLDED and (
                self.open_turn is None or event.get("turnId") != self.open_turn
            )
            run = self._run
            if run and not (
                foldable
                and kind == run[0].get("kind")
                and event.get("turnId") == run[0].get("turnId")
                and event.get("step") == run[0].get("step")
            ):
                self._flush(out, last=False)
            if foldable:
                self._run.append(event)
            else:
                out.append((event, int(event.get("seq") or 0)))
        return out

    def finish(self, *, closed: bool = False) -> list[tuple[dict[str, Any], int]]:
        """The end of the stream: a run still open is left as stored.

        ``closed`` says the stream stops here because a window ended, not
        because the log did: the last run is complete and is folded too.
        """
        out: list[tuple[dict[str, Any], int]] = []
        self._flush(out, last=not closed)
        return out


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
    folder = Coalescer(open_turn=open_turn)
    out = folder.feed(events)
    out.extend(folder.finish())
    return [event for event, _ in out]
