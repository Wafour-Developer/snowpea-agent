/**
 * What the working indicator says while a turn is running.
 *
 * The phase is derived from the same state the transcript is drawn from, so
 * there is no second source of truth about what the agent is doing: a running
 * tool call, a pending approval and a live subagent are all already in `State`.
 *
 * Pure, so `test/working.test.ts` can check every phase and every string
 * without a terminal or a clock.
 */

import { formatTokens } from "../layout/hud.js";
import type { State, ToolCallEntry } from "./store.js";

/** The glyphs the spinner cycles through. */
export const SPINNER_FRAMES: readonly string[] = ["✢", "✱", "✶", "✻", "✽"];

/** One spinner step. Five frames a second is smooth and cheap. */
export const SPINNER_INTERVAL_MS = 200;

/** Shown instead of a spinner while the turn is blocked on a person. */
export const PAUSED_GLYPH = "‖";

export type WorkingPhase =
  /** Nothing is running. */
  | { kind: "idle" }
  /** Blocked on a human decision. */
  | { kind: "approval" }
  /** One tool call is in flight. */
  | { kind: "tool"; label: string }
  /**
   * Delegates are doing the work. The token counts are the running children's
   * own usage so far, so the line can say something is happening while the
   * parent session itself spends nothing.
   */
  | { kind: "subagents"; running: number; inputTokens: number; outputTokens: number }
  /** A slash command owns the turn. */
  | { kind: "command"; name: string }
  /**
   * The model is thinking. `after` names what it was last handed (a finished
   * tool's result, a delegate's report), so the line can say what it is
   * chewing on instead of a bare "Thinking".
   */
  | { kind: "thinking"; after?: string }
  /** The model is thinking *out loud*, and the daemon is counting it. */
  | { kind: "reasoning"; chars: number; after?: string }
  /** The history is being compacted; nothing else can run until it is done. */
  | { kind: "compacting"; reason: string };

/** First argument that looks like what the tool is working on. */
function firstArg(args: Record<string, unknown>, keys: string[]): string | null {
  for (const key of keys) {
    const value = args[key];
    if (typeof value === "string" && value.length > 0) return value;
  }
  return null;
}

/** `/long/path/file.py` → `file.py`; anything else is left alone. */
export function basename(path: string): string {
  const cut = path.replace(/[/\\]+$/, "");
  const at = Math.max(cut.lastIndexOf("/"), cut.lastIndexOf("\\"));
  return at === -1 ? cut : cut.slice(at + 1);
}

/** Cut to `max`, marking the cut. */
export function clip(text: string, max: number): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length <= max ? flat : `${flat.slice(0, Math.max(1, max - 1))}…`;
}

/** What a running tool call is doing, in words. */
export function toolLabel(call: ToolCallEntry): string {
  const name = call.name.toLowerCase();
  const args = call.args ?? {};
  if (/(^|_)(bash|shell|exec|run|terminal)/.test(name)) {
    const command = firstArg(args, ["command", "cmd", "script"]);
    return command ? `Running shell: ${clip(command, 40)}` : "Running shell";
  }
  if (/(^|_)(read|cat|open|view)/.test(name)) {
    const path = firstArg(args, ["path", "file", "file_path", "filename"]);
    return path ? `Reading ${basename(path)}` : "Reading a file";
  }
  if (/(^|_)(search|grep|glob|find|rg)/.test(name)) {
    const pattern = firstArg(args, ["pattern", "query", "q", "regex"]);
    return pattern ? `Searching "${clip(pattern, 30)}"` : "Searching";
  }
  if (/(^|_)(edit|patch|apply|replace)/.test(name)) {
    const path = firstArg(args, ["path", "file", "file_path", "filename"]);
    return path ? `Editing ${basename(path)}` : "Editing";
  }
  if (/(^|_)(write|create|save)/.test(name)) {
    const path = firstArg(args, ["path", "file", "file_path", "filename"]);
    return path ? `Writing ${basename(path)}` : "Writing";
  }
  if (/(^|_)(fetch|http|curl|web|browse)/.test(name)) {
    const url = firstArg(args, ["url", "uri", "href"]);
    return url ? `Fetching ${clip(url, 40)}` : "Fetching";
  }
  return `Running ${clip(call.name, 30)}`;
}

/** What a finished call handed the model, in words ("shell output"). */
export function resultNoun(call: ToolCallEntry): string {
  const name = call.name.toLowerCase();
  if (/(^|_)(bash|shell|exec|run|terminal)/.test(name)) return "shell output";
  if (/(^|_)(read|cat|open|view)/.test(name)) return "file contents";
  if (/(^|_)(search|grep|glob|find|rg)/.test(name)) return "search results";
  if (/(^|_)(edit|patch|apply|replace|write|create|save)/.test(name)) return "edit";
  if (/(^|_)(fetch|http|curl|web|browse)/.test(name)) return "page";
  if (/(^|_)(delegate|agent|task)/.test(name)) return "delegate's report";
  return `${clip(call.name, 24)} result`;
}

/**
 * What the indicator should be showing.
 *
 * The order is deliberate: anything waiting on a person outranks anything the
 * machine is doing, a tool in flight is more specific than the command that
 * started it, and "thinking" is what is left when nothing else is known.
 */
export function derivePhase(
  state: State,
  {
    runningCommand = null,
    queued = state.approvalQueue.length,
  }: {
    runningCommand?: string | null;
    /** Queued requests this session answers (not Jarvis's proposals for its own session). */
    queued?: number;
  } = {},
): WorkingPhase {
  if (state.pendingApproval || queued > 0) return { kind: "approval" };
  // Compaction holds up everything, and it can also run between turns, so it
  // is asked about before the turn itself.
  if (state.compacting) return { kind: "compacting", reason: state.compacting.reason };
  if (!state.turnActive) return { kind: "idle" };

  const running = state.toolCalls.filter((call) => call.state === "running");
  const last = running[running.length - 1];
  if (last) return { kind: "tool", label: toolLabel(last) };

  const agents = state.subagents.filter((agent) => agent.status === "running");
  if (agents.length > 0) {
    return {
      kind: "subagents",
      running: agents.length,
      // Only the running children: a finished one's tokens are already part of
      // the parent turn's own usage, and counting them here would double them.
      inputTokens: agents.reduce((sum, agent) => sum + (agent.inputTokens || 0), 0),
      outputTokens: agents.reduce((sum, agent) => sum + (agent.outputTokens || 0), 0),
    };
  }

  if (runningCommand) return { kind: "command", name: runningCommand };
  // Nothing is running, so the newest finished call is what the model was
  // last handed; a delegate that has ended counts the same way.
  // Calls of earlier turns stay in the list, so only those started since this
  // turn began count.
  const since = state.turnStartedAt ?? 0;
  const lastCall = state.toolCalls
    .filter((call) => (call.startedAt ?? Number.POSITIVE_INFINITY) >= since)
    .pop();
  const after = lastCall
    ? resultNoun(lastCall)
    : state.subagents.some((agent) => agent.status !== "running" && agent.startedAt >= since)
      ? "delegate's report"
      : undefined;
  // Hidden reasoning is the one thing the transcript cannot show, so the
  // indicator says how much of it there has been.
  if (state.reasoningChars > 0) {
    return after
      ? { kind: "reasoning", chars: state.reasoningChars, after }
      : { kind: "reasoning", chars: state.reasoningChars };
  }
  return after ? { kind: "thinking", after } : { kind: "thinking" };
}

/** `71000` → `1m 11s`. Coarser than the HUD's clock, and easier to read. */
export function formatDuration(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

/** `(1m 11s · ↑ 1.2k · ↓ 3.7k tokens)` — input only once the daemon reports it. */
export function formatStats({
  elapsedMs,
  inputTokens = 0,
  outputTokens = 0,
  waited = false,
}: {
  elapsedMs: number;
  inputTokens?: number;
  outputTokens?: number;
  waited?: boolean;
}): string {
  // A turn that sat in the queue would otherwise look like a slow model.
  const parts = waited ? ["started after waiting", formatDuration(elapsedMs)] : [formatDuration(elapsedMs)];
  if (inputTokens > 0) parts.push(`↑ ${formatTokens(inputTokens)}`);
  parts.push(`↓ ${formatTokens(outputTokens)} tokens`);
  return `(${parts.join(" · ")})`;
}

/** A rough token count for streamed text while the daemon has not reported yet. */
export function estimateTokens(chars: number): number {
  return Math.ceil(Math.max(0, chars) / 4);
}

export interface WorkingLineInput {
  phase: WorkingPhase;
  /** Milliseconds since the turn started. */
  elapsedMs: number;
  inputTokens?: number;
  outputTokens?: number;
  /** Spinner frame index; the caller owns the timer. */
  frame?: number;
  /** Moves the verb list's starting point so turns do not all open alike. */
  verbOffset?: number;
  /** The turn spent time in the queue before it started. */
  waited?: boolean;
}

/** The whole line, or null when there is nothing to say. */
export function workingLine(input: WorkingLineInput): string | null {
  const { phase } = input;
  if (phase.kind === "idle") return null;
  if (phase.kind === "approval") return `${PAUSED_GLYPH} Waiting for approval`;

  const spinner = SPINNER_FRAMES[Math.abs(input.frame ?? 0) % SPINNER_FRAMES.length];
  // While delegates run, the parent spends nothing, so its own counters sit at
  // zero for minutes. Adding the children's usage keeps the line alive.
  const stats =
    phase.kind === "subagents"
      ? formatStats({
          ...input,
          inputTokens: (input.inputTokens ?? 0) + phase.inputTokens,
          outputTokens: (input.outputTokens ?? 0) + phase.outputTokens,
        })
      : formatStats(input);

  if (phase.kind === "compacting") {
    // Compaction can run between turns, when the turn clock says nothing, so
    // this phase carries no stats.
    // `overflow` (1.55.0): the server refused the request for its length; the turn retries once after this.
    return `${spinner} ${phase.reason === "auto" ? "Compacting (auto)" : phase.reason === "overflow" ? "Compacting (the request was too long)" : "Compacting"}…`;
  }
  if (phase.kind === "tool") return `${spinner} ${phase.label}… ${stats}`;
  if (phase.kind === "subagents") {
    const plural = phase.running === 1 ? "agent" : "agents";
    return `${spinner} ${phase.running} ${plural} working… ${stats}`;
  }
  if (phase.kind === "command") return `${spinner} ${phase.name}… ${stats}`;
  if (phase.kind === "reasoning") {
    const about = phase.after ? ` about the ${phase.after}` : "";
    return `${spinner} Reasoning${about} (${formatTokens(phase.chars)} chars)… ${stats}`;
  }

  // Say what is happening rather than a rotating word: a random verb said
  // nothing, and over a turn that had in fact died it looked like progress.
  return `${spinner} ${phase.after ? `Reviewing the ${phase.after}` : "Thinking"}… ${stats}`;
}

/**
 * `◷ 2 queued`, appended to the working line.
 *
 * Typing while a turn runs queues the prompt rather than interrupting; this is
 * the part that says so at a glance, with the prompts themselves listed under
 * the input.
 */
export function queuedLabel(count: number): string {
  return `◷ ${count} queued`;
}

/**
 * The `✓ Done` line for a turn rebuilt from the event log.
 *
 * A live turn is timed by the surface itself and can report the tokens it
 * spent; a replayed one has only the timestamps the daemon stamped on its
 * events, and an older log may not even have those — so the duration is
 * dropped rather than invented, and tokens are left to the HUD.
 */
export function replayTurnSummaryLine(
  ok: boolean,
  elapsedMs: number | null,
  reason?: string | null,
  error?: string | null,
): string {
  return withStopReason(replayHead(ok, elapsedMs), reason, error);
}

/** Second line of a stopped turn's note: the error for "error", else the reason word. */
export function withStopReason(head: string, reason?: string | null, error?: string | null): string {
  if (!reason || reason === "complete") return head;
  let why = reason;
  if (reason === "error" && error) {
    const flat = error.replace(/\s+/g, " ").trim();
    why = flat.length > 200 ? `${flat.slice(0, 199)}…` : flat;
  }
  return `${head}\n  reason: ${why}`;
}

function replayHead(ok: boolean, elapsedMs: number | null): string {
  const head = ok ? "✓ Done" : "✗ Stopped";
  if (elapsedMs === null || !Number.isFinite(elapsedMs) || elapsedMs < 0) return head;
  const span = formatDuration(elapsedMs);
  return ok ? `✓ Done in ${span}` : `✗ Stopped after ${span}`;
}

/** The line pushed to the scrollback once the turn is over. */
export function turnSummaryLine({
  ok,
  elapsedMs,
  inputTokens = 0,
  outputTokens = 0,
  reason = null,
  error = null,
}: {
  reason?: string | null;
  error?: string | null;
  ok: boolean;
  elapsedMs: number;
  inputTokens?: number;
  outputTokens?: number;
}): string {
  const head = ok ? `✓ Done in ${formatDuration(elapsedMs)}` : `✗ Stopped after ${formatDuration(elapsedMs)}`;
  const parts = [head];
  if (inputTokens > 0) parts.push(`↑ ${formatTokens(inputTokens)}`);
  parts.push(`↓ ${formatTokens(outputTokens)} tokens`);
  return withStopReason(parts.join(" · "), reason, error);
}
