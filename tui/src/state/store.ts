/**
 * TUI state: a plain reducer driven by `session.event` notifications plus a few
 * local actions. No store library — `useReducer` in `app.tsx` owns an instance.
 *
 * Event kinds and payload shapes follow m1-core-contract §1.
 */

import type {
  ApprovalRequestParams,
  ApprovalScope,
  CommandInfo,
  CompactionStarted,
  Mode,
  QuestionRequestParams,
  SessionEvent,
  ToolProgress,
  TurnStarted,
} from "../rpc/sdk.js";
import type { ConnectionStatus } from "../rpc/client.js";
import { uiLanguage } from "../layout/language.js";
import type { FileDiagnostics, LspServer } from "./lsp.js";
import { applyMcpChange, type McpServerRow } from "./mcp.js";
import { replayTurnSummaryLine } from "./working.js";
import { alwaysAsksYou } from "./person-only.js";
import { sessionErrorView } from "./errors.js";
import { commandResultText } from "./command-result.js";

/**
 * `note` is this surface talking, not the conversation: the `✓ Done` line a
 * replayed turn leaves behind, drawn without a speaker's marker so it reads as
 * the same aside a live turn leaves in the scrollback.
 */
export type MessageRole = "user" | "assistant" | "system" | "note";

export interface Message {
  id: string;
  role: MessageRole;
  text: string;
  /** True while `message.delta` chunks are still being appended. */
  streaming: boolean;
  /** Files sent with the prompt, shown under it in the transcript. */
  attachments?: { name: string; mime?: string; size?: number }[];
  /** Skill body folded under the typed slash command; full text is never kept. */
  expansion?: { kind: "skill"; name: string; chars: number; lines: number };
  /**
   * A slash prompt drawn locally whose `message.user` has not arrived: a skill
   * command's fold line comes with that event, so the line waits for it. It
   * is cleared by the event, or by anything that proves no fold is coming — a
   * core command answers with tool calls or text and never sends the event.
   */
  awaitingFold?: boolean;
  /** A provider-retry line: the next retry rewrites it instead of stacking another. */
  retryNotice?: boolean;
  /** A line about something the security lists refused: drawn in red. */
  blocked?: boolean;
  /** A line that is a warning, not an error: drawn with a yellow "!" (an urgent Jarvis notice). */
  warning?: boolean;
  /**
   * A command that ran beside the running turn (`command.result`, 1.55.0): a
   * compact aside, not a turn. It never counts as a waiting prompt.
   */
  side?: boolean;
}

/** Why a reply to an approval or question was refused (1.55.0 `refused`); the prompt stays open. */
export interface Refusal {
  code: string;
  message: string;
  reason: string;
}

export type ToolCallState = "running" | "ok" | "error";

/** One line of a running tool's output. */
export interface ProgressLine {
  text: string;
  /** stderr is drawn apart from stdout; a delegate's text counts as stdout. */
  stream: "stdout" | "stderr";
}

/** Lines of live output kept per call. */
export const PROGRESS_TAIL = 8;

export interface ToolCallEntry {
  callId: string;
  name: string;
  args: Record<string, unknown>;
  state: ToolCallState;
  output?: string;
  error?: string;
  /** Wall-clock start, so a long-running call can say how long it has been. */
  startedAt?: number;
  /**
   * Live output while the call runs, newest last.
   *
   * The daemon streams `tool.progress` for the shell and for a delegate; this
   * is the tail of it, kept short because it is a glimpse of a running job, not
   * a log. The final `tool.result` replaces it.
   */
  progress?: ProgressLine[];
  /** True once the daemon said it stopped sending output for this call. */
  progressTruncated?: boolean;
  /**
   * A host tool said it is waiting (1.55.0 `tool.progress` `state: "waiting"`):
   * the card shows "waiting" with the host's note. `"running"` clears it.
   */
  waiting?: { note: string };
}

export interface DiffEntry {
  id: string;
  path: string;
  patch: string;
  /** True when the patch creates the file rather than changing it. */
  created?: boolean;
}

/**
 * How much of the model's context window the session is using.
 *
 * Filled from the `context` event. The daemon may not know the window size, in
 * which case only `used` is meaningful.
 */
export interface ContextUsage {
  used: number;
  window: number | null;
  percent: number | null;
  /** True when the daemon counted tokens approximately rather than exactly. */
  estimated: boolean;
  /** The `used` value at which the next turn compacts first (1.55.0); null when auto-compaction is off or the window is unknown. */
  autoCompactAt?: number | null;
}

/** One compaction, so the transcript can show where history was folded away. */
export interface CompactionEntry {
  id: string;
  before: number;
  after: number;
  /** Why it ran (1.55.0): the server refused the request for its length, the threshold, or asked for. */
  reason?: "overflow" | "auto" | "manual";
}

/** Team task states, counted for the board line (contract §1, team.task.update). */
export type TeamTaskStatus =
  | "pending"
  | "queued"
  | "claimed"
  | "running"
  | "done"
  | "conflict"
  | "merged"
  | "failed";

export interface TeamTaskEntry {
  taskId: string;
  teamId: string;
  status: TeamTaskStatus;
  assignee: string | null;
}

/** Lifecycle of one delegated subagent, mirroring `SubagentStatus`. */
export type SubagentStatus = "queued" | "running" | "done" | "error";

export interface SubagentEntry {
  agentId: string;
  /** Agent definition it runs as, when it was given one. */
  name: string;
  task: string;
  /**
   * One-line label the delegating model wrote, in the user's language.
   *
   * Empty when it wrote none; the panel and the summary line then fall back to
   * their own wording, which is how every delegation before this field looked.
   */
  title: string;
  status: SubagentStatus;
  /** Most recent thing it said or did, shown while it runs. */
  lastText: string;
  /** Its final answer, once `subagent.done` has arrived. */
  summary: string;
  /** The child's own session, for clients that follow both streams. */
  sessionId: string | null;
  inputTokens: number;
  outputTokens: number;
  /** Wall-clock start and finish, so the panel can time each delegate. */
  startedAt: number;
  endedAt: number | null;
}

export type ApprovalSource = "interactive" | "queue";

export interface ApprovalEntry extends ApprovalRequestParams {
  source: ApprovalSource;
}

/** A question from `ask_user`, waiting on this surface. */
export type QuestionEntry = QuestionRequestParams;

export interface Usage {
  inputTokens: number;
  outputTokens: number;
}

/**
 * A prompt the daemon took but has not started yet.
 *
 * Sending while a turn is running queues the prompt rather than refusing it,
 * and the daemon says so with `turn.queued`. The text is not in that event —
 * this surface is the one that knows what it sent — so it is attached when
 * `session.prompt` answers with the same turn id.
 */
export interface QueuedPrompt {
  turnId: string;
  text: string;
  /** 1-based place behind the running turn. */
  position: number;
  /** Files or images the prompt carries (newer daemons say so). */
  attachments?: number;
}

/** Ordered render list; each item points at one of the collections below. */
export type TimelineItem =
  | { kind: "message"; id: string }
  | { kind: "tool"; id: string }
  | { kind: "diff"; id: string }
  | { kind: "compaction"; id: string };

export interface State {
  sessionId: string | null;
  status: ConnectionStatus;
  mode: Mode;
  /**
   * PLAN mode with every approval answered yes, then auto once the plan is
   * done ("Allow Everything" pressed while planning, 1.32.0). Only ever true
   * while `mode` is plan.
   */
  autoAfterPlan: boolean;
  provider: string | null;
  model: string | null;
  /** Where the model came from — pin, profile, project, global — when told. */
  modelSource: string | null;
  /** How hard the model may think: low | medium | high | max. */
  effort: string | null;
  /** Which rule set it: session | model | vendor | default. */
  effortSource: string | null;
  /**
   * Tiers the session's model offers, weakest first; `[]` when it has no
   * effort setting; `null` until the daemon says (older daemons never do).
   */
  efforts: string[] | null;
  /** Delegation mode: the lead hands the work to its team (`/delegation`). */
  delegation: boolean;
  messages: Message[];
  toolCalls: ToolCallEntry[];
  diffs: DiffEntry[];
  timeline: TimelineItem[];
  /** Refusals core announced for requests still open, by request id (1.55.0). */
  refusals: Record<string, Refusal>;
  /** Interactive prompt (from `onRequest`), at most one at a time. */
  pendingApproval: ApprovalEntry | null;
  /** Unattended backlog, seeded from `approval.list`. */
  approvalQueue: ApprovalEntry[];
  /**
   * Requests of this session the delegation engine routed to Jarvis (1.53):
   * held without a prompt while Jarvis decides, promoted to the prompt when the
   * daemon routes them to the person after all.
   */
  heldApprovals: ApprovalEntry[];
  heldQuestions: QuestionEntry[];
  /** The `ask_user` question this surface is being asked, at most one.
   *  It is drawn ahead of any approval: the daemon is blocked on it, and the
   *  question is the thing the user was in the middle of thinking about. */
  pendingQuestion: QuestionEntry | null;
  commands: CommandInfo[];
  /** Delegated children of this session, in the order they were spawned. */
  subagents: SubagentEntry[];
  /** Team board, keyed by task; only present while a `/team` run is going. */
  teamTasks: TeamTaskEntry[];
  usage: Usage;
  /** Context-window usage, once the daemon has reported any. */
  context: ContextUsage | null;
  /** Compaction markers, drawn as dividers in the transcript. */
  compactions: CompactionEntry[];
  /** Tools the session has available, from `tool.list`. */
  toolCount: number | null;
  /** Prompts accepted but not started, oldest first. */
  queued: QueuedPrompt[];
  /**
   * User prompts typed while the model was mid-answer, waiting for a place in
   * the transcript.
   *
   * A queued prompt must not be spliced into the timeline while an assistant
   * message is still streaming: the deltas that arrive after it would start a
   * second message, leaving the answer as two entries with the user's line
   * between them. Neither half ever closes, so both stay in the live region;
   * `message.done` then replaces only the newer half with the complete text and
   * the prefix is on screen twice. The prompt is visible in the queued list the
   * whole time, and joins the transcript after the message it interrupted.
   */
  deferredPrompts: Message[];
  /**
   * Prompts this surface drew itself, each waiting for its `message.user`.
   *
   * The daemon publishes the prompt when it joins the history, which is what
   * lets a resumed session show the user's own words. A live session has
   * already drawn that line — the moment Enter was pressed, rather than when
   * the turn reached the model — so the event would be the same prompt twice.
   * The local entry is kept (it is what makes typing feel immediate, and it is
   * what a queued prompt has instead of an event for the minutes it waits) and
   * its event is swallowed here.
   */
  pendingEchoes: string[];
  /** Language servers the daemon has running, from `lsp.status`. */
  lsp: LspServer[];
  /** MCP servers the daemon has configured, from `mcp.list` (M14 §5). */
  mcp: McpServerRow[];
  /** Diagnostics counts per file, from `lsp.diagnostics` events. */
  diagnostics: Record<string, FileDiagnostics>;
  /**
   * Text of prompts by turn id, until their turn finishes.
   *
   * `session.prompt` answers with the turn id and the `turn.queued` event can
   * arrive either side of that answer, so the text is parked here and picked up
   * by whichever of the two comes second.
   */
  promptTexts: Record<string, string>;
  /**
   * Transcripts of the child sessions delegates run in, keyed by session id.
   *
   * A subagent is a session of its own; `session.resume` replays it and the
   * connection then receives its events live. They are kept apart from the main
   * transcript so opening an agent shows its conversation, not a mixture.
   */
  children: Record<string, State>;
  lastSeq: number;
  turnActive: boolean;
  /**
   * When the running turn actually began.
   *
   * `turn.started` says so; until the daemon sends it the surface stamps the
   * moment the prompt was accepted, which is the same thing for a turn that
   * did not wait.
   */
  turnStartedAt: number | null;
  /** True when the running turn sat in the queue before it began. */
  turnWaited: boolean;
  /** Reason from the most recent turn.done event. */
  lastTurnReason: string | null;
  /** The last `error` event of the running turn; reset when a turn starts. */
  lastTurnError: string | null;
  /** Set while a compaction is running; cleared by the `compaction` event. */
  compacting: { reason: NonNullable<CompactionStarted["reason"]>; before: number } | null;
  /**
   * Characters of hidden reasoning the model has streamed in this turn.
   *
   * Reasoning never joins the transcript — it is not the answer, and it counts
   * against the output budget — so the working line is the only place it shows.
   * Reset when a turn starts.
   */
  reasoningChars: number;
  /** Answer characters streamed since the last usage report; ≈ tokens until the daemon says. */
  streamedChars: number;
  /**
   * Answer characters `message.delta` brought in the current model call (since
   * `step.started`). Zero at `step.done` means the deltas are not there — a
   * replay of a log that keeps only the settled step — so the step's own text
   * is the answer (M18 5.3).
   */
  stepStreamed: number;
  errors: string[];
}

export const initialState: State = {
  sessionId: null,
  status: "connecting",
  mode: "accept",
  autoAfterPlan: false,
  provider: null,
  model: null,
  modelSource: null,
  effort: null,
  effortSource: null,
  efforts: null,
  delegation: false,
  messages: [],
  toolCalls: [],
  diffs: [],
  timeline: [],
  refusals: {},
  pendingApproval: null,
  heldApprovals: [],
  heldQuestions: [],
  approvalQueue: [],
  pendingQuestion: null,
  commands: [],
  subagents: [],
  teamTasks: [],
  usage: { inputTokens: 0, outputTokens: 0 },
  context: null,
  compactions: [],
  toolCount: null,
  queued: [],
  deferredPrompts: [],
  pendingEchoes: [],
  promptTexts: {},
  lsp: [],
  mcp: [],
  diagnostics: {},
  children: {},
  lastSeq: 0,
  turnActive: false,
  turnStartedAt: null,
  turnWaited: false,
  lastTurnReason: null,
  lastTurnError: null,
  compacting: null,
  reasoningChars: 0,
  streamedChars: 0,
  stepStreamed: 0,
  errors: [],
};

export type Action =
  | {
      type: "session/ready";
      sessionId: string;
      mode: Mode;
      provider?: string;
      model?: string;
      delegation?: boolean;
    }
  | { type: "delegation"; on: boolean }
  | { type: "model/snapshot"; sessionId: string; seq: number; provider: string | null; model: string | null }
  | { type: "status"; status: ConnectionStatus }
  | { type: "mode"; mode: Mode; autoAfterPlan?: boolean }
  | { type: "commands"; commands: CommandInfo[] }
  | { type: "tools"; count: number }
  | { type: "lsp/status"; servers: LspServer[] }
  | { type: "mcp/list"; servers: McpServerRow[] }
  /** One `mcp.changed` notification, applied without waiting for `mcp.list`. */
  | { type: "mcp/changed"; payload: unknown }
  /** A line this surface wrote itself, e.g. the `/lsp` table. */
  | { type: "note"; text: string; blocked?: boolean; warning?: boolean }
  /** `session.prompt` answered: this turn id is the text we just sent. */
  | { type: "prompt/turn"; turnId: string; text: string }
  | {
      type: "user/message";
      text: string;
      attachments?: { name: string; mime?: string; size?: number }[];
      /**
       * False when the text will not come back as a `message.user` event.
       *
       * A slash command is not a model turn: the daemon runs it instead of
       * appending it to the history, so nothing is published and there is no
       * echo to wait for.
       */
      expectEvent?: boolean;
    }
  | { type: "session/reset"; sessionId: string }
  | { type: "session/event"; event: SessionEvent }
  /**
   * A whole `session.resume` backlog, applied in one pass.
   *
   * Dispatching the events one at a time is one reducer pass and one Ink frame
   * each, and every finished entry is promoted into `<Static>` on its own
   * frame — so a long session appears to type its own history back out. Folding
   * them here means the reconstructed transcript reaches the scrollback in a
   * single render.
   */
  | { type: "session/replay"; events: SessionEvent[] }
  | { type: "session/reconnected" }
  | { type: "child/event"; sessionId: string; event: SessionEvent }
  | { type: "child/replay"; sessionId: string; events: SessionEvent[] }
  | { type: "approval/request"; request: ApprovalRequestParams }
  | { type: "approval/list"; requests: ApprovalRequestParams[] }
  | { type: "approval/resolved"; requestId: string }
  /** The re-announcement of an open approval or question whose reply was refused (1.55.0 `refused`). */
  | { type: "refusal"; requestId: string; refused: Refusal | null }
  /** `approval.route.changed`: a waiting approval was routed to Jarvis, or came back to the person. */
  | { type: "approval/route"; requestId: string; route: ApprovalRequestParams["route"] }
  /** `question.route.changed`. */
  | { type: "question/route"; requestId: string; route: QuestionRequestParams["route"] }
  | { type: "question/list"; requests: QuestionRequestParams[] }
  | { type: "question/request"; request: QuestionRequestParams }
  | { type: "question/resolved"; requestId: string }
  | { type: "errors/clear" }
  | { type: "error"; message: string };

let counter = 0;
function nextId(prefix: string): string {
  counter += 1;
  return `${prefix}-${counter}`;
}

/** Exposed for deterministic ids in tests. */
export function __resetIdCounter(): void {
  counter = 0;
}

/**
 * True when a unified diff adds a file rather than editing one.
 *
 * `--- /dev/null` is the conventional marker; a patch with no removals and no
 * old-file header is treated the same way, because not every producer writes
 * the marker.
 */
export function isCreation(patch: string): boolean {
  if (/^---\s+\/dev\/null/m.test(patch)) return true;
  const lines = patch.split("\n").filter((line) => line.length > 0);
  if (lines.length === 0) return false;
  const body = lines.filter((line) => !/^(\+\+\+|---|@@|diff |index )/.test(line));
  if (body.length === 0) return false;
  return body.every((line) => line.startsWith("+"));
}

function pushTimeline(state: State, item: TimelineItem): TimelineItem[] {
  return [...state.timeline, item];
}

function appendDelta(state: State, text: string): State {
  const last = state.messages[state.messages.length - 1];
  if (last && last.role === "assistant" && last.streaming) {
    const messages = state.messages.slice(0, -1).concat({ ...last, text: last.text + text });
    return { ...state, messages };
  }
  const message: Message = { id: nextId("msg"), role: "assistant", text, streaming: true };
  return {
    ...state,
    messages: [...state.messages, message],
    timeline: pushTimeline(state, { kind: "message", id: message.id }),
  };
}

/**
 * What to say when the model ran out of room.
 *
 * A turn that was resumed still delivered a whole answer, so it only gets a
 * footnote; one that is still cut off after the daemon's two continuations has
 * to say so, or a half review reads as a short one.
 */
export function outputLimitNote(
  truncated: boolean,
  continuations: number,
): string | null {
  if (truncated) return "response hit the output limit and is incomplete";
  if (continuations > 0) return "response hit the output limit; continued";
  return null;
}

function int(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? Math.round(value) : null;
}

/** The one line for a `provider.retry` (1.51.0 `reason`); null from an older daemon. */
export function providerRetryLine(payload: Record<string, unknown>): string | null {
  const attempt = int(payload.attempt);
  const max = int(payload.max);
  const delay = int(payload.delaySec);
  const left = int(payload.waitLeftSec);
  const count = attempt !== null && max !== null ? `${attempt}/${max}` : attempt !== null ? String(attempt) : "";
  const inDelay = delay !== null ? ` in ${delay}s` : "";
  const retry = `retry${count ? ` ${count}` : ""}${inDelay}`;
  switch (payload.reason) {
    case "unreachable": {
      const tries = attempt !== null ? `attempt ${attempt}` : "";
      const minutes = left !== null ? `up to ${Math.max(1, Math.ceil(left / 60))} min left` : "";
      const detail = [tries, minutes].filter(Boolean).join(", ");
      return `Network or model server unreachable — retrying${detail ? ` (${detail})` : ""}`;
    }
    case "silent":
      return `Model server is silent — ${retry}`;
    case "transient": {
      const error = typeof payload.error === "string" && payload.error ? payload.error : "";
      return `Model server error${error ? ` (${error})` : ""} — ${retry}`;
    }
    default:
      return null;
  }
}

const CONTINUE_LABELS: Record<string, string> = {
  unfinished_work: "unfinished work",
  verify_gate: "checks",
  stop_hook: "stop hook",
  overflow: "context trimmed",
  handback: "handback",
  budget: "budget",
  goal: "goal",
  other: "",
};

/** The line for a `hook.continue`; null when a `provider.retry` line already says it. */
export function hookContinueLine(payload: Record<string, unknown>): string | null {
  const reason = typeof payload.reason === "string" ? payload.reason.trim() : "";
  const raw = payload.hookKind ?? payload.kind;
  const kind = typeof raw === "string" && raw !== "hook.continue" ? raw : "";
  if (kind === "provider_retry") return null;
  if (!kind) return reason || null;
  const label = CONTINUE_LABELS[kind] ?? "";
  const count = int(payload.count);
  const limit = int(payload.limit);
  const counter = count !== null && count > 0 ? (limit !== null ? `${count}/${limit}` : String(count)) : "";
  const tag = [label, counter].filter(Boolean).join(" ");
  // "context trimmed" says it all (always 1/1); the English text adds nothing to it.
  if (kind === "overflow") return `↻ continuing (${label})`;
  const head = `↻ continuing${tag ? ` (${tag})` : ""}`;
  return reason ? `${head}: ${reason}` : head;
}

function withLimitNote(state: State, payload: Record<string, unknown>): State {
  const note = outputLimitNote(
    Boolean(payload.truncated),
    Number(payload.continuations ?? 0),
  );
  if (!note) return state;
  const message: Message = { id: nextId("msg"), role: "system", text: note, streaming: false };
  return {
    ...state,
    messages: [...state.messages, message],
    timeline: pushTimeline(state, { kind: "message", id: message.id }),
  };
}

/**
 * The plan `set_mode` puts up for review (1.32.0), placed before the call that
 * is still running.
 *
 * Appended after it, the plan would wait behind that open card in the live
 * region — entries leave for the scrollback only in timeline order — and a
 * plan as tall as the terminal there makes Ink clear the screen every frame.
 * Before it, the plan is settled at once and printed into the scrollback while
 * the card and the question stay live below it. A running card has never been
 * released, so nothing already on screen moves.
 */
function planForReview(state: State, payload: Record<string, unknown>): State {
  const text = typeof payload.text === "string" ? payload.text : "";
  if (!text.trim()) return state;
  const message: Message = { id: nextId("msg"), role: "assistant", text, streaming: false };
  // Right before the first entry still open (a running card — parallel calls
  // included — or a streaming message): nothing from there on has been
  // released, so the plan cannot land behind anything still being drawn.
  const timeline = [...state.timeline];
  let at = timeline.findIndex((item) => {
    if (item.kind === "tool") {
      const call = state.toolCalls.find((entry) => entry.callId === item.id);
      return call?.state === "running";
    }
    if (item.kind === "message") {
      const open = state.messages.find((entry) => entry.id === item.id);
      return Boolean(open?.streaming || open?.awaitingFold);
    }
    return false;
  });
  if (at === -1) at = timeline.length;
  timeline.splice(at, 0, { kind: "message", id: message.id });
  return { ...state, messages: [...state.messages, message], timeline };
}

function finishMessage(state: State, payload: Record<string, unknown>): State {
  let text = typeof payload.text === "string" ? payload.text : undefined;
  const payloadKind = String(payload.kind ?? payload.messageKind ?? "");
  if (payloadKind === "interrupted" && uiLanguage() === "ko") {
    text = "중단했습니다. 무엇을 바꿀지 알려주세요 — 다음 메시지가 이 세션을 이어갑니다.";
  }
  const role = (
    payloadKind === "interrupted"
      ? "note"
      : typeof payload.role === "string"
        ? payload.role
        : "assistant"
  ) as MessageRole;
  const last = state.messages[state.messages.length - 1];
  if (last && last.streaming && last.role === role) {
    const messages = state.messages
      .slice(0, -1)
      .concat({ ...last, text: text ?? last.text, streaming: false });
    return withLimitNote({ ...state, messages }, payload);
  }
  if (text === undefined) return state;
  const message: Message = { id: nextId("msg"), role, text, streaming: false };
  return withLimitNote(
    {
      ...state,
      messages: [...state.messages, message],
      timeline: pushTimeline(state, { kind: "message", id: message.id }),
    },
    payload,
  );
}

/**
 * Move prompts that waited for the answer into the transcript, in order.
 *
 * Called wherever a message stops streaming, so the user's line lands after the
 * message it interrupted rather than inside it.
 */
/**
 * Close every tool call still marked running.
 *
 * A call only stops running when its `tool.result` arrives. A turn that ends
 * without one — interrupted, failed, or cut off by a daemon restart the TUI
 * was not connected for — used to leave the card running for good, and since
 * `<Static>` releases entries in timeline order, everything after it (every
 * later prompt and reply) stayed pinned in the live region. Once that region
 * outgrew the terminal the replies flashed past and were gone.
 */
function settleRunningCalls(toolCalls: ToolCallEntry[], why: string): ToolCallEntry[] {
  if (!toolCalls.some((call) => call.state === "running")) return toolCalls;
  return toolCalls.map((call) =>
    call.state === "running" ? { ...call, state: "error" as ToolCallState, error: call.error ?? why } : call,
  );
}

function flushDeferred(state: State): State {
  if (state.deferredPrompts.length === 0) return state;
  let next: State = { ...state, deferredPrompts: [] };
  for (const message of state.deferredPrompts) {
    next = {
      ...next,
      messages: [...next.messages, message],
      timeline: pushTimeline(next, { kind: "message", id: message.id }),
    };
  }
  return next;
}

/**
 * What the list under the input shows: the daemon's queue, then every prompt
 * still waiting in `deferredPrompts` that no queue row stands for.
 *
 * A deferred prompt is in neither the transcript nor `queued` for the round
 * trip before `turn.queued`, and again after `turn.dequeued` says it was
 * steered into the running turn until the open answer closes. Listing it here
 * keeps what the user just sent on screen the whole time.
 */
export function waitingPrompts(state: State): QueuedPrompt[] {
  if (state.deferredPrompts.length === 0) return state.queued;
  const rows = state.queued.slice();
  const extra: QueuedPrompt[] = [];
  for (const message of state.deferredPrompts) {
    // An aside from a command that ran beside the turn is not a waiting prompt.
    if (message.side) continue;
    let at = rows.findIndex((entry) => entry.text === message.text);
    // A row whose text has not arrived yet is this prompt's, too.
    if (at === -1) at = rows.findIndex((entry) => entry.text === "");
    if (at !== -1) {
      rows.splice(at, 1);
      continue;
    }
    extra.push({
      turnId: message.id,
      text: message.text,
      position: state.queued.length + extra.length + 1,
    });
  }
  return extra.length > 0 ? [...state.queued, ...extra] : state.queued;
}

/** Replace one subagent entry in place; unknown ids are ignored. */
function patchSubagent(
  state: State,
  agentId: string,
  patch: (entry: SubagentEntry) => SubagentEntry,
): State {
  const index = state.subagents.findIndex((entry) => entry.agentId === agentId);
  if (index === -1) return state;
  const subagents = state.subagents.slice();
  subagents[index] = patch(subagents[index]);
  return { ...state, subagents };
}

/**
 * How a replayed event differs from a live one.
 *
 * Only two things: a live turn's `✓ Done` line is written by the surface as it
 * watches the turn end, so a replay has to rebuild it here, and the only clock
 * it has is the timestamps on the events themselves.
 */
interface ApplyOptions {
  replay?: boolean;
  /** Timestamp of the first event of the turn being replayed. */
  turnStartedAt?: string | null;
}

/** Every slash prompt has now heard back: nothing is waiting for a fold line. */
function settleFolds(messages: Message[]): Message[] {
  if (!messages.some((m) => m.awaitingFold)) return messages;
  return messages.map((m) => {
    if (!m.awaitingFold) return m;
    const { awaitingFold: _, ...rest } = m;
    return rest;
  });
}

function parseSkillExpansion(payload: Record<string, unknown>): Message["expansion"] | undefined {
  const raw = payload.expansion;
  if (!raw || typeof raw !== "object") return undefined;
  const text = (raw as { text?: unknown }).text;
  if (typeof text !== "string") return undefined;
  return {
    kind: "skill",
    name: String((raw as { name?: unknown }).name ?? ""),
    chars: text.length,
    lines: text.split("\n").length,
  };
}

/**
 * The one quiet line for a message the system sent Jarvis (a wake, a briefing).
 *
 * Core's text starts with a plain first line ("Jarvis intake (automatic;
 * nobody typed this).") followed by the session-derived part inside an
 * `<untrusted …>` fence and a closing instruction. Only that first line is
 * shown, with how many lines there are; nothing from inside the fence ever
 * reaches the transcript, and a text whose first line already is the fence
 * shows no line at all.
 */
export function wakeLine(text: string, label: string): string {
  const lines = text.replace(/\n+$/, "").split("\n");
  const first = (lines.find((line) => line.trim() !== "") ?? "").trim();
  const headline = first === "" || /^<\/?untrusted/.test(first) ? "" : first;
  const shown = Array.from(headline).length > 100 ? `${Array.from(headline).slice(0, 99).join("")}…` : headline;
  const count = lines.length > 1 ? ` (${lines.length} lines)` : "";
  return `${shown ? `${label}: ${shown}` : `${label} message`}${count}`;
}

function applySessionEvent(
  state: State,
  event: SessionEvent,
  options: ApplyOptions = {},
): State {
  const payload = (event.payload ?? {}) as Record<string, any>;
  // An event this session has already accounted for is dropped rather than
  // applied twice. The daemon may re-send the tail it just replayed — a resume
  // races with the live subscription it sets up — and applying a delta twice
  // would duplicate text that is already in the transcript.
  if (typeof event.seq === "number" && state.lastSeq > 0 && event.seq <= state.lastSeq) {
    return state;
  }
  let base: State =
    typeof event.seq === "number" && event.seq > state.lastSeq
      ? { ...state, lastSeq: event.seq }
      : state;

  switch (event.kind) {
    // The prompt that opened the turn. Live, this surface drew it already; on a
    // replay it is the only record of what was asked.
    case "message.user": {
      const text = String(payload.text ?? "");
      // Jarvis's own wake messages (a briefing's facts, a digest) are not the
      // person's words: one quiet line instead of a "you" bubble holding a
      // fenced dump. The reply they cause is an ordinary assistant message.
      const originKind = (payload.origin as { kind?: string } | null | undefined)?.kind;
      if (originKind === "system" || originKind === "jarvis") {
        const message: Message = {
          id: nextId("msg"),
          role: "system",
          text: wakeLine(text, originKind === "jarvis" ? "Jarvis" : "wake"),
          streaming: false,
        };
        return {
          ...base,
          messages: [...base.messages, message],
          timeline: pushTimeline(base, { kind: "message", id: message.id }),
        };
      }
      const expansion = parseSkillExpansion(payload);
      const attachExpansion = (messages: Message[]): Message[] | null => {
        if (!expansion) return null;
        for (let index = messages.length - 1; index >= 0; index -= 1) {
          const entry = messages[index];
          if (entry.role === "user" && entry.text === text && !entry.expansion) {
            const next = messages.slice();
            const { awaitingFold: _, ...rest } = entry;
            next[index] = { ...rest, expansion };
            return next;
          }
        }
        return null;
      };
      const echo = base.pendingEchoes.indexOf(text);
      if (echo !== -1) {
        const pendingEchoes = base.pendingEchoes.slice();
        pendingEchoes.splice(echo, 1);
        const messages = settleFolds(attachExpansion(base.messages) ?? base.messages);
        return { ...base, pendingEchoes, messages };
      }
      const merged = attachExpansion(base.messages);
      if (merged) return { ...base, messages: settleFolds(merged) };
      // Some runtimes publish a skill slash prompt echo before they attach the
      // expansion payload, or omit the expansion entirely on older versions.
      // If this surface already drew the exact slash line and is waiting for a
      // fold, consume that echo instead of adding a duplicate `/ralph` row.
      const slashEcho = base.messages.findIndex(
        (entry) => entry.role === "user" && entry.text === text && entry.awaitingFold,
      );
      if (slashEcho !== -1) {
        const messages = base.messages.slice();
        const { awaitingFold: _, ...rest } = messages[slashEcho];
        messages[slashEcho] = rest;
        return { ...base, messages };
      }
      const files = Array.isArray(payload.attachments)
        ? payload.attachments
          .map((entry: any) => ({ name: String(entry?.name ?? "") }))
          .filter((entry: { name: string }) => entry.name.length > 0)
        : [];
      const message: Message = {
        id: nextId("msg"),
        role: "user",
        text,
        streaming: false,
        attachments: files.length > 0 ? files : undefined,
        expansion,
      };
      return {
        ...base,
        messages: [...base.messages, message],
        timeline: pushTimeline(base, { kind: "message", id: message.id }),
      };
    }

    case "message.delta": {
      const text = String(payload.text ?? "");
      const settled = { ...base, messages: settleFolds(base.messages) };
      return {
        ...appendDelta(settled, text),
        streamedChars: base.streamedChars + text.length,
        stepStreamed: base.stepStreamed + text.length,
      };
    }

    // One model call. Live (and in a full replay) its text already arrived as
    // deltas; when it did not, the settled text `step.done` carries stands in
    // for them, at the same place in the stream — before the step's tool calls.
    case "step.started":
      // Automatic compaction can fail and let generation resume without a divider.
      return { ...base, stepStreamed: 0, compacting: null };

    case "step.done": {
      const text = typeof payload.text === "string" ? payload.text : "";
      if (base.stepStreamed > 0 || !text) return { ...base, stepStreamed: 0 };
      const settled = { ...base, messages: settleFolds(base.messages) };
      return { ...appendDelta(settled, text), stepStreamed: 0 };
    }

    // Thinking, not an answer: counted for the working line, never appended.
    case "message.reasoning":
      return { ...base, reasoningChars: Number(payload.chars ?? base.reasoningChars) };

    case "message.done":
      if (payload.kind === "plan") return planForReview(base, payload);
      return flushDeferred(finishMessage(base, payload));

    case "tool.call": {
      base = { ...base, messages: settleFolds(base.messages) };
      const entry: ToolCallEntry = {
        callId: String(payload.callId ?? nextId("call")),
        name: String(payload.name ?? "unknown"),
        args: (payload.args ?? {}) as Record<string, unknown>,
        state: "running",
        startedAt: Number(payload.at ?? Date.now()),
      };
      // A tool call closes whatever the model was saying: it stopped writing to
      // go and do something, so that message will never grow again. The daemon
      // does not send `message.done` here — it would reach the chat gateways
      // and forward a model's intermediate muttering to people's phones — so
      // the inference is made here. It matters because an open message can
      // never leave the live region, and entries may only reach the scrollback
      // in order: one unclosed message pins every tool card and diff behind it
      // on screen for the rest of the turn, until the region is taller than the
      // terminal and Ink starts clearing the screen for every frame.
      const last = base.messages[base.messages.length - 1];
      const messages =
        last && last.streaming && last.role === "assistant"
          ? base.messages.slice(0, -1).concat({ ...last, streaming: false })
          : base.messages;
      // The message just closed, so anything that was waiting on it can land —
      // before the tool card, which is where it happened in time.
      const settled = flushDeferred({ ...base, messages });
      return {
        ...settled,
        toolCalls: [...settled.toolCalls, entry],
        timeline: pushTimeline(settled, { kind: "tool", id: entry.callId }),
      };
    }

    case "tool.result": {
      const callId = String(payload.callId ?? "");
      const ok = payload.ok !== false;
      const idx = base.toolCalls.findIndex((c) => c.callId === callId);
      const patch = {
        state: (ok ? "ok" : "error") as ToolCallState,
        output: typeof payload.output === "string" ? payload.output : undefined,
        error: typeof payload.error === "string" ? payload.error : undefined,
      };
      if (idx === -1) {
        const entry: ToolCallEntry = {
          callId: callId || nextId("call"),
          name: String(payload.name ?? "unknown"),
          args: {},
          ...patch,
        };
        return {
          ...base,
          toolCalls: [...base.toolCalls, entry],
          timeline: pushTimeline(base, { kind: "tool", id: entry.callId }),
        };
      }
      const toolCalls = base.toolCalls.slice();
      toolCalls[idx] = { ...toolCalls[idx], ...patch };
      return { ...base, toolCalls };
    }

    case "diff": {
      const patch = String(payload.patch ?? "");
      const entry: DiffEntry = {
        id: nextId("diff"),
        path: String(payload.path ?? ""),
        patch,
        created: payload.created === true || isCreation(patch),
      };
      return {
        ...base,
        diffs: [...base.diffs, entry],
        timeline: pushTimeline(base, { kind: "diff", id: entry.id }),
      };
    }

    case "subagent.spawn": {
      const entry: SubagentEntry = {
        agentId: String(payload.agentId ?? nextId("agent")),
        name: String(payload.name ?? ""),
        task: String(payload.task ?? ""),
        title: String(payload.title ?? ""),
        status: (payload.status ?? "queued") as SubagentStatus,
        lastText: "",
        summary: "",
        sessionId: typeof payload.sessionId === "string" ? payload.sessionId : null,
        inputTokens: 0,
        outputTokens: 0,
        // Stamped here because the event carries no clock of its own; the panel
        // needs a start to count from. `at` lets tests pin it.
        startedAt: Number(payload.at ?? Date.now()),
        endedAt: null,
      };
      // A spawn for an id we already track is a replay, not a second child.
      if (base.subagents.some((s) => s.agentId === entry.agentId)) return base;
      return { ...base, subagents: [...base.subagents, entry] };
    }

    case "subagent.update":
      return patchSubagent(base, String(payload.agentId ?? ""), (entry) => ({
        ...entry,
        status: (payload.status ?? entry.status) as SubagentStatus,
        lastText: String(payload.lastText ?? payload.text ?? entry.lastText),
        name: String(payload.name ?? entry.name),
        title: String(payload.title ?? entry.title),
        inputTokens: Number(payload.usage?.inputTokens ?? entry.inputTokens),
        outputTokens: Number(payload.usage?.outputTokens ?? entry.outputTokens),
        sessionId:
          typeof payload.sessionId === "string" ? payload.sessionId : entry.sessionId,
      }));

    case "subagent.done":
      return patchSubagent(base, String(payload.agentId ?? ""), (entry) => ({
        ...entry,
        status: (payload.status ?? (payload.ok === false ? "error" : "done")) as SubagentStatus,
        summary: String(payload.summary ?? payload.result ?? ""),
        title: String(payload.title ?? entry.title),
        lastText: "",
        inputTokens: Number(payload.usage?.inputTokens ?? entry.inputTokens),
        outputTokens: Number(payload.usage?.outputTokens ?? entry.outputTokens),
        sessionId:
          typeof payload.sessionId === "string" ? payload.sessionId : entry.sessionId,
        endedAt: Number(payload.at ?? Date.now()),
      }));

    // The daemon re-routed the session: a pin, a profile change, or a project
    // default that just took effect. It is the authority, so the HUD follows it
    // rather than what this surface last asked for.
    case "model.changed": {
      // A field that is present but null means "cleared" — the daemon sends
      // that when a pin is dropped — while an absent field means "unchanged".
      // Keeping the old model after a clear would name a pin that is gone.
      const model = "model" in payload ? (payload.model ?? null) : base.model;
      const provider = "provider" in payload ? (payload.provider ?? null) : base.provider;
      const source =
        typeof payload.source === "string" && payload.source.length > 0
          ? payload.source
          : "model" in payload && payload.model === null
            ? null
            : base.modelSource;
      // The effort rides along on the same event, so a pin or a model change
      // that altered the effective tier repaints the HUD in one round trip.
      const effort = "effort" in payload ? (payload.effort ?? null) : base.effort;
      const effortSource =
        "effortSource" in payload ? (payload.effortSource ?? null) : base.effortSource;
      const efforts = Array.isArray(payload.efforts) ? (payload.efforts as string[]) : base.efforts;
      return { ...base, model, provider, modelSource: source, effort, effortSource, efforts };
    }

    case "mode.changed":
      // `delegation` rides along only when /delegation moved it; a plain
      // mode change sends null, which leaves it as it was.
      {
        const mode = (payload.mode ?? base.mode) as Mode;
        const flag = typeof payload.autoAfterPlan === "boolean" ? payload.autoAfterPlan : undefined;
        return {
          ...base,
          mode,
          autoAfterPlan: nextAutoAfterPlan(base, mode, flag),
          delegation: typeof payload.delegation === "boolean" ? payload.delegation : base.delegation,
        };
      }

    case "usage":
      // The daemon's count replaces the estimate the stream built up.
      return {
        ...base,
        streamedChars: 0,
        reasoningChars: 0,
        usage: {
          inputTokens: base.usage.inputTokens + Number(payload.inputTokens ?? 0),
          outputTokens: base.usage.outputTokens + Number(payload.outputTokens ?? 0),
        },
      };

    // The daemon reports context usage after every turn and after a compaction.
    // Older daemons never send it, which is why the HUD hides the segment until
    // the first one arrives.
    // The daemon names these `used`/`window`; `usedTokens`/`windowTokens` are
    // accepted too so a differently-shaped emitter still lights the segment up.
    case "context": {
      const used = Number(payload.used ?? payload.usedTokens ?? 0);
      const rawWindow = payload.window ?? payload.windowTokens ?? null;
      const window = rawWindow === null || rawWindow === undefined ? null : Number(rawWindow);
      const percent =
        payload.percent === null || payload.percent === undefined
          ? window && window > 0
            ? (used / window) * 100
            : null
          : Number(payload.percent);
      const autoAt = payload.autoCompactAt;
      return {
        ...base,
        context: {
          used,
          window,
          percent,
          estimated: payload.estimated === true,
          // 1.55.0: null when auto-compaction is off or the window is unknown; absent from an older core.
          autoCompactAt: typeof autoAt === "number" && Number.isFinite(autoAt) && autoAt > 0 ? autoAt : null,
        },
      };
    }

    case "compaction": {
      // Whatever started it has finished; the divider says what it did.
      const entry: CompactionEntry = {
        id: nextId("compaction"),
        before: Number(payload.before ?? payload.from ?? 0),
        after: Number(payload.after ?? payload.to ?? 0),
        ...(payload.reason === "overflow" || payload.reason === "auto" || payload.reason === "manual" ? { reason: payload.reason } : {}),
      };
      return {
        ...base,
        compacting: null,
        compactions: [...base.compactions, entry],
        timeline: pushTimeline(base, { kind: "compaction", id: entry.id }),
      };
    }

    case "team.task.update": {
      const taskId = String(payload.taskId ?? "");
      if (taskId.length === 0) return base;
      const entry: TeamTaskEntry = {
        taskId,
        teamId: String(payload.teamId ?? ""),
        status: (payload.status ?? "pending") as TeamTaskStatus,
        assignee: typeof payload.assignee === "string" ? payload.assignee : null,
      };
      const index = base.teamTasks.findIndex((task) => task.taskId === taskId);
      if (index === -1) return { ...base, teamTasks: [...base.teamTasks, entry] };
      const teamTasks = base.teamTasks.slice();
      teamTasks[index] = entry;
      return { ...base, teamTasks };
    }

    case "error": {
      const view = sessionErrorView(
        typeof payload.code === "string" ? payload.code : undefined,
        typeof payload.message === "string" ? payload.message : "",
        payload.details,
      );
      // A plugin hook that is not running, or a refusal by the security lists,
      // is something to read in the transcript, not a failed turn.
      if (view.kind !== "error") {
        const message: Message = {
          id: nextId("msg"),
          role: "system",
          text: view.text,
          streaming: false,
          ...(view.kind === "blocked" ? { blocked: true } : {}),
        };
        return {
          ...base,
          messages: [...base.messages, message],
          timeline: pushTimeline(base, { kind: "message", id: message.id }),
        };
      }
      // The status line is one truncated row; a long explanation is also written out, wrapped.
      const detail: Message | null = view.detail
        ? { id: nextId("msg"), role: "system", text: view.detail, streaming: false, blocked: true }
        : null;
      return {
        ...base,
        errors: [...base.errors, view.text],
        lastTurnError: view.text,
        ...(detail
          ? { messages: [...base.messages, detail], timeline: pushTimeline(base, { kind: "message", id: detail.id }) }
          : {}),
      };
    }

    // A language server published for a file this session touched. Only the
    // counts arrive: the text of every diagnostic is already in the tool result
    // the model saw.
    case "lsp.diagnostics": {
      const path = String(payload.path ?? "");
      if (path.length === 0) return base;
      const entry: FileDiagnostics = {
        count: Number(payload.count ?? 0),
        errors: Number(payload.errors ?? 0),
        warnings: Number(payload.warnings ?? 0),
      };
      // A file that came back clean drops out rather than sitting at zero.
      if (entry.count <= 0) {
        if (!(path in base.diagnostics)) return base;
        const diagnostics = { ...base.diagnostics };
        delete diagnostics[path];
        return { ...base, diagnostics };
      }
      return { ...base, diagnostics: { ...base.diagnostics, [path]: entry } };
    }

    // The turn is running now, which is when its clock starts. A turn that sat
    // in the queue says so: the elapsed time on screen would otherwise look
    // like the model taking its time.
    case "turn.started": {
      const started = payload as TurnStarted;
      const turnId = started.turnId ?? "";
      // The daemon says whether the turn was queued; a `turn.dequeued` may have
      // already emptied the local queue, so its own flag is asked first.
      const waited =
        typeof started.queued === "boolean"
          ? started.queued
          : base.queued.some((entry) => entry.turnId === turnId);
      // Replay has no live clock; the event's own timestamp is the only one.
      const stamped = Date.parse(typeof event.ts === "string" ? event.ts : "");
      const text = started.prompt ?? "";
      // A Jarvis status turn (M90 sessionAside) was offered no tools and ran none: say so in the transcript.
      const statusLine: Message | null =
        (started as { noTools?: boolean | null }).noTools === true
          ? { id: nextId("msg"), role: "system", text: "Status check from Jarvis (tools off)", streaming: false }
          : null;
      return {
        ...base,
        ...(statusLine
          ? { messages: [...base.messages, statusLine], timeline: pushTimeline(base, { kind: "message", id: statusLine.id }) }
          : {}),
        turnActive: true,
        turnStartedAt: Number.isFinite(stamped) ? stamped : Date.now(),
        turnWaited: waited,
        lastTurnReason: null,
        lastTurnError: null,
        promptTexts:
          text.length > 0 && turnId.length > 0
            ? { ...base.promptTexts, [turnId]: text }
            : base.promptTexts,
        queued: base.queued.filter((entry) => entry.turnId !== turnId),
      };
    }

    // Output from a tool while it is still running.
    case "tool.progress": {
      const progressed = payload as ToolProgress;
      const index = base.toolCalls.findIndex((call) => call.callId === progressed.callId);
      if (index === -1) return base;
      const stream: ProgressLine["stream"] = progressed.stream === "stderr" ? "stderr" : "stdout";
      const arriving = (progressed.chunk ?? "").split("\n").filter((line) => line.length > 0);
      // A host tool that reports a state (1.55.0): "waiting" shows the card as
      // waiting with the host's note, "running" clears it.
      const heldNote = base.toolCalls[index].waiting;
      const waiting =
        progressed.state === "waiting"
          ? typeof progressed.note === "string" && heldNote?.note === progressed.note
            ? heldNote
            : { note: typeof progressed.note === "string" ? progressed.note : "" }
          : progressed.state === "running"
            ? undefined
            : base.toolCalls[index].waiting;
      const waitingChanged = waiting !== base.toolCalls[index].waiting;
      if (arriving.length === 0 && progressed.truncated !== true && !waitingChanged) return base;
      const call = base.toolCalls[index];
      const progress = [...(call.progress ?? []), ...arriving.map((text) => ({ text, stream }))];
      const toolCalls = base.toolCalls.slice();
      toolCalls[index] = {
        ...call,
        progress: progress.slice(-PROGRESS_TAIL),
        progressTruncated: call.progressTruncated || progressed.truncated === true,
        waiting,
      };
      return { ...base, toolCalls };
    }

    // Compaction takes a moment and a turn cannot run during it; saying so
    // beats a screen that looks stuck.
    case "compaction.started": {
      const compaction = payload as CompactionStarted;
      return {
        ...base,
        compacting: {
          reason: compaction.reason ?? "auto",
          before: compaction.before ?? 0,
        },
      };
    }

    case "provider.retry": {
      const text = providerRetryLine(payload);
      if (!text) return base;
      const last = base.messages.at(-1);
      if (last?.retryNotice) {
        const messages = base.messages.slice();
        messages[messages.length - 1] = { ...last, text };
        return { ...base, messages };
      }
      const message: Message = { id: nextId("msg"), role: "system", text, streaming: false, retryNotice: true };
      return {
        ...base,
        messages: [...base.messages, message],
        timeline: pushTimeline(base, { kind: "message", id: message.id }),
      };
    }

    case "hook.continue": {
      const text = hookContinueLine(payload);
      if (!text) return base;
      const message: Message = { id: nextId("msg"), role: "system", text, streaming: false };
      return {
        ...base,
        messages: [...base.messages, message],
        timeline: pushTimeline(base, { kind: "message", id: message.id }),
      };
    }

    // An instant command that ran beside the running turn (1.55.0). It is an
    // aside: no turn starts, nothing is queued and the stream is not touched.
    // Mid-answer it waits for the open message to close, like a typed prompt.
    case "command.result": {
      const message: Message = {
        id: nextId("msg"),
        role: "system",
        text: commandResultText(payload),
        streaming: false,
        side: true,
        ...(payload.ok === false ? { blocked: true } : {}),
      };
      if (base.messages.some((m) => m.streaming)) {
        return { ...base, deferredPrompts: [...base.deferredPrompts, message] };
      }
      return {
        ...base,
        messages: [...base.messages, message],
        timeline: pushTimeline(base, { kind: "message", id: message.id }),
      };
    }

    case "turn.queued": {
      const turnId = String(payload.turnId ?? "");
      if (turnId.length === 0) return base;
      const position = Number(payload.position ?? base.queued.length + 1);
      const index = base.queued.findIndex((entry) => entry.turnId === turnId);
      if (index !== -1) {
        const queued = base.queued.slice();
        queued[index] = {
          ...queued[index],
          position,
          text: queued[index].text || (typeof payload.text === "string" ? payload.text : ""),
        };
        return { ...base, queued };
      }
      // The prompt call may already have said what this turn is; a newer
      // daemon also puts the text in the event, which covers a prompt another
      // client sent or one sent before this surface reconnected.
      const text = base.promptTexts[turnId] ?? (typeof payload.text === "string" ? payload.text : "");
      const attachments = Number(payload.attachments ?? 0);
      return {
        ...base,
        queued: [...base.queued, { turnId, text, position, ...(attachments > 0 ? { attachments } : {}) }],
      };
    }

    case "turn.dequeued": {
      const turnId = String(payload.turnId ?? "");
      // started, dropped, or steered: all mean this row is no longer queued.
      return { ...base, queued: base.queued.filter((entry) => entry.turnId !== turnId) };
    }

    case "turn.done": {
      base = { ...base, messages: settleFolds(base.messages) };
      const finished = String(payload.turnId ?? "");
      const promptTexts = { ...base.promptTexts };
      if (finished) delete promptTexts[finished];
      const messages = base.messages.map((m) => (m.streaming ? { ...m, streaming: false } : m));
      // Nothing may be left stranded by a turn that ended without a final
      // message — an interrupt, or an error.
      const reason = String(payload.reason ?? "complete");
      const settled = {
        ...flushDeferred({ ...base, messages }),
        toolCalls: settleRunningCalls(base.toolCalls, `stopped: the turn ended (${reason})`),
        promptTexts,
        compacting: null,
        turnActive: false,
        turnStartedAt: null,
        turnWaited: false,
        lastTurnReason: String(payload.reason ?? "complete"),
      };
      if (!options.replay) return settled;
      // A live turn's summary is written by `app.tsx`, which watched it run. A
      // replayed one has to be rebuilt, and the event timestamps are the only
      // clock there is.
      const started = Date.parse(options.turnStartedAt ?? "");
      const ended = Date.parse(typeof event.ts === "string" ? event.ts : "");
      const elapsed =
        Number.isFinite(started) && Number.isFinite(ended) ? ended - started : null;
      const note: Message = {
        id: nextId("msg"),
        role: "note",
        text: replayTurnSummaryLine(
          String(payload.reason ?? "complete") === "complete",
          elapsed,
          String(payload.reason ?? "complete"),
          base.lastTurnError,
        ),
        streaming: false,
      };
      return {
        ...settled,
        messages: [...settled.messages, note],
        timeline: pushTimeline(settled, { kind: "message", id: note.id }),
      };
    }

    default:
      // team.task.update and future kinds are accepted silently.
      return base;
  }
}

/**
 * Fold a whole `session.resume` backlog in one pass.
 *
 * A turn's wall-clock span is the gap between its first event and its
 * `turn.done`; the first event of a turn is whatever follows the previous one's
 * `turn.done`, which is the prompt itself for anything recorded since
 * `message.user` existed and the first token of the answer for a log older
 * than that.
 */
function replayEvents(state: State, events: SessionEvent[]): State {
  let turnStartedAt: string | null = null;
  let next = state;
  for (const event of events) {
    if (turnStartedAt === null && typeof event.ts === "string") turnStartedAt = event.ts;
    next = applySessionEvent(next, event, { replay: true, turnStartedAt });
    if (event.kind === "turn.done") turnStartedAt = null;
  }
  return next;
}

/**
 * The plan-then-auto flag after a mode change, by the daemon's own rule: any
 * mode but plan clears it, an explicit value wins, and without one it is kept
 * while staying in plan and cleared when plan is entered afresh.
 */
function nextAutoAfterPlan(state: State, mode: Mode, flag: boolean | undefined): boolean {
  if (mode !== "plan") return false;
  if (flag !== undefined) return flag;
  return state.mode === "plan" ? state.autoAfterPlan : false;
}

function withoutKey<T>(map: Record<string, T>, key: string): Record<string, T> {
  if (!(key in map)) return map;
  const { [key]: _gone, ...rest } = map;
  return rest;
}

export function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "session/reset":
      return { ...initialState, status: state.status, sessionId: action.sessionId };

    case "session/ready":
      return {
        ...state,
        sessionId: action.sessionId,
        mode: action.mode,
        // Another session's flag is not this one's; a resume says if it is set.
        autoAfterPlan: false,
        provider: action.provider ?? state.provider,
        model: action.model ?? state.model,
        delegation: action.delegation ?? state.delegation,
      };

    case "delegation":
      return { ...state, delegation: action.on };

    case "model/snapshot":
      if (state.sessionId !== action.sessionId || action.seq < state.lastSeq) return state;
      return { ...state, provider: action.provider, model: action.model };

    case "status":
      return { ...state, status: action.status };

    case "mode":
      return {
        ...state,
        mode: action.mode,
        autoAfterPlan: nextAutoAfterPlan(state, action.mode, action.autoAfterPlan),
      };

    case "commands":
      return { ...state, commands: action.commands };

    case "tools":
      return { ...state, toolCount: action.count };

    case "lsp/status":
      return { ...state, lsp: action.servers };

    case "mcp/list":
      return { ...state, mcp: action.servers };

    case "mcp/changed":
      return { ...state, mcp: applyMcpChange(state.mcp, action.payload) };

    case "note": {
      const message: Message = {
        id: nextId("msg"),
        role: "system",
        text: action.text,
        streaming: false,
        ...(action.blocked ? { blocked: true } : {}),
        ...(action.warning ? { warning: true } : {}),
      };
      return {
        ...state,
        messages: [...state.messages, message],
        timeline: pushTimeline(state, { kind: "message", id: message.id }),
      };
    }

    case "prompt/turn": {
      const promptTexts = { ...state.promptTexts, [action.turnId]: action.text };
      const index = state.queued.findIndex((entry) => entry.turnId === action.turnId);
      if (index === -1) return { ...state, promptTexts };
      const queued = state.queued.slice();
      queued[index] = { ...queued[index], text: action.text };
      return { ...state, queued, promptTexts };
    }

    case "errors/clear":
      return state.errors.length === 0 ? state : { ...state, errors: [] };

    case "user/message": {
      const message: Message = {
        id: nextId("msg"),
        role: "user",
        text: action.text,
        streaming: false,
        attachments: action.attachments?.length ? action.attachments : undefined,
        ...(action.text.startsWith("/") ? { awaitingFold: true } : {}),
      };
      // The daemon will publish this same prompt as `message.user` when the
      // turn reaches the model; that copy is for a resume, and is dropped here.
      const pendingEchoes =
        action.expectEvent === false
          ? state.pendingEchoes
          : [...state.pendingEchoes, action.text];
      // Mid-answer, this prompt waits: see `deferredPrompts`. The queued list
      // under the input is what shows it in the meantime.
      if (state.messages.some((m) => m.streaming)) {
        return {
          ...state,
          pendingEchoes,
          deferredPrompts: [...state.deferredPrompts, message],
          reasoningChars: 0,
          streamedChars: 0,
        };
      }
      return {
        ...state,
        pendingEchoes,
        messages: [...state.messages, message],
        timeline: pushTimeline(state, { kind: "message", id: message.id }),
        turnActive: true,
          reasoningChars: 0,
          streamedChars: 0,
      };
    }

    case "session/event":
      return applySessionEvent(state, action.event);

    case "session/replay":
      return replayEvents(state, action.events);

    case "session/reconnected": {
      const messages = state.messages.map((m) => (m.streaming ? { ...m, streaming: false } : m));
      return {
        ...flushDeferred({ ...state, messages }),
        // The daemon that was running these calls is gone; their results
        // are not coming.
        toolCalls: settleRunningCalls(state.toolCalls, "stopped: the daemon restarted"),
        turnActive: false,
        turnStartedAt: null,
        turnWaited: false,
      };
    }

    case "child/replay": {
      const current = state.children[action.sessionId] ?? initialState;
      const next = replayEvents(current, action.events);
      if (next === current) return state;
      return { ...state, children: { ...state.children, [action.sessionId]: next } };
    }

    case "child/event": {
      const current = state.children[action.sessionId] ?? initialState;
      const next = applySessionEvent(current, action.event);
      if (next === current) return state;
      return { ...state, children: { ...state.children, [action.sessionId]: next } };
    }

    case "approval/request": {
      // Routed to Jarvis: it decides, the person is not asked. A person-only
      // request is never Jarvis's, whatever its route says.
      if (action.request.route === "jarvis" && !alwaysAsksYou(action.request)) {
        const rest = state.heldApprovals.filter((r) => r.requestId !== action.request.requestId);
        return { ...state, heldApprovals: [...rest, { ...action.request, source: "interactive" }] };
      }
      return { ...state, pendingApproval: { ...action.request, source: "interactive" } };
    }

    case "approval/list": {
      const fallen = state.heldApprovals.flatMap((held) => {
        const now = action.requests.find((r) => r.requestId === held.requestId);
        return now && now.route !== "jarvis" ? [{ ...held, ...now, source: "interactive" as const }] : [];
      });
      const heldIds = new Set(state.heldApprovals.map((r) => r.requestId));
      const stillHeld = state.heldApprovals.filter(
        (held) => !fallen.some((f) => f.requestId === held.requestId),
      );
      // The daemon routed some to the person after all: the first takes the
      // prompt when it is free, the rest wait in the queue.
      const promoted = state.pendingApproval ? [] : fallen.slice(0, 1);
      const pending = state.pendingApproval ?? promoted[0] ?? null;
      return {
        ...state,
        pendingApproval: pending,
        heldApprovals: stillHeld,
        approvalQueue: [
          ...action.requests
            .filter((r) => r.requestId !== pending?.requestId)
            .filter((r) => !heldIds.has(r.requestId) || fallen.some((f) => f.requestId === r.requestId))
            .map((r) => ({ ...r, source: "queue" as const })),
        ],
      };
    }

    case "approval/route": {
      const { requestId, route } = action;
      const held = state.heldApprovals.find((r) => r.requestId === requestId);
      const pending = state.pendingApproval?.requestId === requestId ? state.pendingApproval : null;
      const queued = state.approvalQueue.some((r) => r.requestId === requestId);
      const retag = <T extends ApprovalEntry>(r: T): T => (r.requestId === requestId ? { ...r, route } : r);
      if (route === "jarvis") {
        // Jarvis decides: an interactive prompt on screen is withdrawn (the
        // daemon still waits on this connection's answer, which it may give
        // later); a person-only request is never Jarvis's.
        if (pending && !alwaysAsksYou(pending)) {
          return {
            ...state,
            pendingApproval: null,
            heldApprovals: [...state.heldApprovals.filter((r) => r.requestId !== requestId), { ...pending, route }],
          };
        }
        return {
          ...state,
          pendingApproval: state.pendingApproval ? retag(state.pendingApproval) : null,
          heldApprovals: state.heldApprovals.map(retag),
          approvalQueue: state.approvalQueue.map(retag),
        };
      }
      if (held) {
        // Back to the person: the prompt if it is free, else the queue.
        const entry = { ...held, route };
        const rest = state.heldApprovals.filter((r) => r.requestId !== requestId);
        return state.pendingApproval
          ? { ...state, heldApprovals: rest, approvalQueue: [...state.approvalQueue, { ...entry, source: "queue" as const }] }
          : { ...state, heldApprovals: rest, pendingApproval: entry };
      }
      if (!pending && !queued) return state;
      return {
        ...state,
        pendingApproval: state.pendingApproval ? retag(state.pendingApproval) : null,
        approvalQueue: state.approvalQueue.map(retag),
      };
    }

    case "question/route": {
      const { requestId, route } = action;
      const held = state.heldQuestions.find((r) => r.requestId === requestId);
      const pending = state.pendingQuestion?.requestId === requestId ? state.pendingQuestion : null;
      if (route === "jarvis") {
        if (!pending || alwaysAsksYou(pending)) return state;
        return {
          ...state,
          pendingQuestion: null,
          heldQuestions: [...state.heldQuestions.filter((r) => r.requestId !== requestId), { ...pending, route }],
        };
      }
      if (held) {
        const rest = state.heldQuestions.filter((r) => r.requestId !== requestId);
        // Only one question is on screen at a time; a second waits (no longer
        // "deciding") and takes the prompt when the first is answered.
        return state.pendingQuestion
          ? { ...state, heldQuestions: state.heldQuestions.map((r) => (r.requestId === requestId ? { ...r, route } : r)) }
          : { ...state, heldQuestions: rest, pendingQuestion: { ...held, route } };
      }
      return pending ? { ...state, pendingQuestion: { ...pending, route } } : state;
    }

    case "refusal": {
      if (action.refused === null) {
        if (!(action.requestId in state.refusals)) return state;
        const { [action.requestId]: _gone, ...rest } = state.refusals;
        return { ...state, refusals: rest };
      }
      return { ...state, refusals: { ...state.refusals, [action.requestId]: action.refused } };
    }

    case "approval/resolved":
      return {
        ...state,
        refusals: withoutKey(state.refusals, action.requestId),
        pendingApproval:
          state.pendingApproval?.requestId === action.requestId ? null : state.pendingApproval,
        approvalQueue: state.approvalQueue.filter((r) => r.requestId !== action.requestId),
        heldApprovals: state.heldApprovals.filter((r) => r.requestId !== action.requestId),
      };

    case "question/request":
      // A mode picker or any personOnly question is the person's, never Jarvis's.
      if (action.request.route === "jarvis" && !alwaysAsksYou(action.request)) {
        const rest = state.heldQuestions.filter((r) => r.requestId !== action.request.requestId);
        return { ...state, heldQuestions: [...rest, action.request] };
      }
      return { ...state, pendingQuestion: action.request };

    case "question/list": {
      const fallen = state.heldQuestions.filter((held) =>
        action.requests.some((r) => r.requestId === held.requestId && r.route !== "jarvis"),
      );
      if (fallen.length === 0) return state;
      const take = state.pendingQuestion ? null : fallen[0];
      return {
        ...state,
        pendingQuestion: state.pendingQuestion ?? take,
        heldQuestions: state.heldQuestions.filter((held) => held.requestId !== take?.requestId),
      };
    }

    case "question/resolved": {
      const pending =
        state.pendingQuestion?.requestId === action.requestId ? null : state.pendingQuestion;
      const held = state.heldQuestions.filter((r) => r.requestId !== action.requestId);
      // A question the daemon gave back to the person while another was on
      // screen takes the prompt now.
      const next = pending ? undefined : held.find((r) => r.route !== "jarvis");
      return {
        ...state,
        refusals: withoutKey(state.refusals, action.requestId),
        pendingQuestion: pending ?? next ?? null,
        heldQuestions: held.filter((r) => r !== next),
      };
    }

    case "error":
      return { ...state, errors: [...state.errors, action.message] };

    default:
      return state;
  }
}

export const APPROVAL_SCOPES: ApprovalScope[] = ["once", "session", "project", "always"];
