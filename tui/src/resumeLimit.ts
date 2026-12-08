/**
 * A bounded `session.resume` (capability `resumeLimit`).
 *
 * A session's whole log can be hundreds of thousands of events: asked for all
 * of them, the daemon takes seconds and sends tens of MB that the TUI then
 * prints into the scrollback. A core that can bound the replay is asked for
 * the newest {@link RESUME_LIMIT} events (counted after folding streaming
 * fragments); the answer's `more` says older ones were left out.
 *
 * The transcript is printed into the terminal's scrollback and cannot be
 * prepended to afterwards, so the TUI offers no "load earlier": it says what
 * was left out; the desktop app can page the rest in.
 */

/** Events a resume asks for when the daemon can bound its replay. */
export const RESUME_LIMIT = 2000;

/** Params of the first replay of a session (from seq 0). */
export function resumeParams(
  sessionId: string,
  capabilities: readonly string[] | undefined,
): { sessionId: string; afterSeq: 0; coalesce?: true; limit?: number } {
  return capabilities?.includes("resumeLimit")
    ? { sessionId, afterSeq: 0, coalesce: true, limit: RESUME_LIMIT }
    : { sessionId, afterSeq: 0 };
}

/** The line shown when a bounded replay left older events out. */
export const EARLIER_LEFT_OUT = "older history left out; the desktop app shows all of it";
