/**
 * The full-screen transcript as wrapped lines, drawn the way the inline layout
 * draws its scrollback.
 *
 * Full-screen owns the alternate buffer and windows the transcript itself, so
 * everything it shows has to be a `Line` it can slice. The inline layout draws
 * components instead (`ToolSummary`, `ToolCall`, `DiffView`, `MessageView`);
 * this module is their line-for-line twin, so switching layouts never changes
 * what a turn looks like:
 *
 *   - every tool call keeps its card, as it looked while it ran (a call that
 *     streamed output keeps that many lines), so nothing moves when a turn
 *     settles;
 *   - a diff shows the same header, badge and 12-line fold as `DiffView`;
 *   - a prompt you sent is a band in the input colour;
 *   - each finished turn leaves its `✓ Done in 12s` line where it ended.
 *
 * The subagent list is not drawn here: the agent panel under the input already
 * holds it in a fixed place.
 *
 * Pure, so `test/screen-transcript.test.ts` checks it without a terminal.
 */

import { COLLAPSED_LINES, EXPANDED_LINES, diffHeader, diffLineColor } from "../components/DiffView.js";
import { SUMMARY_GLYPH } from "../components/ToolSummary.js";
import { diagnosticsBadge, diagnosticsColor } from "../state/lsp.js";
import type { DiffEntry, Message, State, TimelineItem, ToolCallEntry } from "../state/store.js";
import { compactionDivider } from "./bottom.js";
import { currentAccentDim, currentInputBackground } from "./palette.js";
import { textWidth } from "./text-width.js";
import { messageLines, toolCallLines, wrapLine, type Line, type Segment } from "./transcript.js";

/** The `✓ Done in 12s` line a finished turn leaves, and where it goes. */
export interface TurnNote {
  /** Timeline length when the turn ended; the note follows that entry. */
  at: number;
  text: string;
  ok: boolean;
}

export interface ScreenTranscriptOptions {
  /** The call or diff Ctrl+O opened. */
  expandedId?: string | null;
  notes?: readonly TurnNote[];
  /** Band colour behind a sent prompt; the terminal's palette decides by default. */
  inputBackground?: string;
}

/** Layout passes keyed for the memoization tests. */
export const messageBlockBuildCount = { value: 0, reset(): void { this.value = 0; } };

export const screenTranscriptBuildStats = {
  builds: 0,
  prefixHits: 0,
  reset(): void {
    this.builds = 0;
    this.prefixHits = 0;
  },
  snapshot(): { builds: number; prefixHits: number } {
    return { builds: this.builds, prefixHits: this.prefixHits };
  },
};

export function resetScreenTranscriptCache(): void {
  prefixCache = null;
}

const blank = (key: string): Line => ({ key, segments: [{ text: "" }] });

/** A prompt the user sent, filled to the full width in the input colour. */
function bandLines(lines: Line[], width: number, background: string | undefined): Line[] {
  if (!background) return lines;
  return lines.map((line) => {
    const used = line.segments.reduce((sum, segment) => sum + textWidth(segment.text), 0);
    const pad = Math.max(0, width - used);
    const segments: Segment[] = line.segments.map((segment) => ({ ...segment, backgroundColor: background }));
    if (pad > 0) segments.push({ text: " ".repeat(pad), backgroundColor: background });
    return { ...line, segments };
  });
}

function messageBlock(
  message: Message,
  width: number,
  colorize: (lines: Line[]) => Line[],
  inputBackground: string | undefined,
): Line[] {
  const base = messageLines(message, width);
  const formatted = message.role === "user" ? colorize(base) : base;
  const wrapped = formatted.flatMap((line) => wrapLine(line, width, "  "));
  const background = message.role === "user" ? inputBackground : undefined;
  const out = bandLines(wrapped, width, background);
  if (message.expansion) {
    const { name, lines } = message.expansion;
    out.push({
      key: `${message.id}-fold`,
      segments: [
        { text: `${SUMMARY_GLYPH} `, color: currentAccentDim() },
        { text: `skill ${name} · ${lines} lines`, dimColor: true },
      ],
    });
  }
  for (const attachment of message.attachments ?? []) {
    out.push(
      ...bandLines(
        [{ key: `${message.id}-att-${attachment.name}`, segments: [{ text: `  📎 ${attachment.name}`, dimColor: true }] }],
        width,
        background,
      ),
    );
  }
  return out;
}

function diffBlock(diff: DiffEntry, expanded: boolean, state: State): Line[] {
  const diagnostics = state.diagnostics[diff.path];
  const badge = diagnosticsBadge(diagnostics);
  const head: Segment[] = [{ text: diffHeader(diff), bold: true, color: diff.created ? "green" : "yellow" }];
  if (badge) head.push({ text: `  ${badge}`, color: diagnosticsColor(diagnostics) });
  const all = diff.patch.split("\n");
  const shown = all.slice(0, expanded ? EXPANDED_LINES : COLLAPSED_LINES);
  const hidden = all.length - shown.length;
  const out: Line[] = [{ key: `${diff.id}-h`, segments: head }];
  shown.forEach((line, index) => {
    const color = diffLineColor(line);
    out.push({ key: `${diff.id}-d${index}`, segments: [{ text: line, color, dimColor: color === undefined }] });
  });
  if (hidden > 0) {
    out.push({
      key: `${diff.id}-more`,
      segments: [{ text: `… ${hidden} more ${hidden === 1 ? "line" : "lines"} (Ctrl+O)`, dimColor: true }],
    });
  }
  return out;
}

interface CachedBlock {
  width: number;
  background: string | undefined;
  colorize: (lines: Line[]) => Line[];
  lines: Line[];
}

const messageCache = new WeakMap<Message, CachedBlock>();

function cachedMessageLines(
  message: Message,
  width: number,
  colorize: (lines: Line[]) => Line[],
  inputBackground: string | undefined,
): Line[] {
  const hit = messageCache.get(message);
  if (hit && hit.width === width && hit.background === inputBackground && hit.colorize === colorize) {
    return hit.lines;
  }

  messageBlockBuildCount.value += 1;
  const lines = messageBlock(message, width, colorize, inputBackground);
  const wrapped = lines.flatMap((line) => wrapLine(line, width, "  "));
  const block: CachedBlock = { width, background: inputBackground, colorize, lines: wrapped };
  messageCache.set(message, block);
  return wrapped;
}

interface PrefixCheckpoint {
  key: string;
  lines: Line[];
  fromIndex: number;
  noteIndex: number;
  last: "none" | "tools" | "block";
  run: ToolCallEntry[];
}

let prefixCache: PrefixCheckpoint | null = null;

function noteSignature(notes: readonly TurnNote[]): string {
  return notes.map((note) => `${note.at}:${note.text.length}:${note.ok ? 1 : 0}`).join("|");
}

function itemSignature(state: State, item: TimelineItem): string {
  if (item.kind === "message") {
    const message = state.messages.find((entry) => entry.id === item.id);
    if (!message) return `message:${item.id}:?`;
    return `message:${item.id}:${message.text}:${message.streaming ? 1 : 0}:${message.awaitingFold ? 1 : 0}`;
  }
  if (item.kind === "tool") {
    const call = state.toolCalls.find((entry) => entry.callId === item.id);
    if (!call) return `tool:${item.id}:?`;
    const progressLen = call.progress?.reduce((n, line) => n + line.text.length, 0) ?? 0;
    return `tool:${item.id}:${call.state}:${(call.output ?? "").length}:${progressLen}`;
  }
  if (item.kind === "diff") {
    const diff = state.diffs.find((entry) => entry.id === item.id);
    if (!diff) return `diff:${item.id}:?`;
    const badge = diagnosticsBadge(state.diagnostics[diff.path]);
    return `diff:${item.id}:${diff.patch}:${badge ?? ""}`;
  }
  if (item.kind === "compaction") {
    const entry = state.compactions.find((c) => c.id === item.id);
    return `compaction:${item.id}:${entry?.before ?? 0}:${entry?.after ?? 0}`;
  }
  const unknown = item as TimelineItem;
  return `${unknown.kind}:${unknown.id}`;
}

function streamingTimelineIndex(state: State): number {
  for (let index = state.timeline.length - 1; index >= 0; index -= 1) {
    const item = state.timeline[index];
    if (item.kind !== "message") continue;
    const message = state.messages.find((entry) => entry.id === item.id);
    if (message?.streaming) return index;
    return -1;
  }
  return -1;
}

function prefixKey(
  state: State,
  width: number,
  expandedId: string | null | undefined,
  notes: readonly TurnNote[],
  inputBackground: string | undefined,
  streamingIndex: number,
): string {
  const parts = [
    String(width),
    String(expandedId ?? ""),
    noteSignature(notes),
    String(inputBackground ?? ""),
    String(state.turnActive),
    String(streamingIndex),
  ];
  for (let index = 0; index < streamingIndex; index += 1) {
    parts.push(itemSignature(state, state.timeline[index]!));
  }
  return parts.join("\n");
}

function trimTrailingBlanks(lines: Line[]): Line[] {
  const out = lines.slice();
  while (out.length > 0 && out[out.length - 1]!.segments.every((segment) => segment.text === "")) out.pop();
  return out;
}

/**
 * Every transcript line, oldest first, wrapped to `width`.
 *
 * `colorize` marks file references in a prompt; it is passed in rather than
 * imported so this module stays free of the message component.
 */
export function screenTranscriptLines(
  state: State,
  width: number,
  { expandedId = null, notes = [], inputBackground = currentInputBackground() }: ScreenTranscriptOptions = {},
  colorize: (lines: Line[]) => Line[] = (lines) => lines,
): Line[] {
  screenTranscriptBuildStats.builds += 1;

  notes = notes.filter((note) => note.at <= state.timeline.length).sort((a, b) => a.at - b.at);
  const streamingIndex = streamingTimelineIndex(state);
  const key =
    streamingIndex >= 0
      ? prefixKey(state, width, expandedId, notes, inputBackground, streamingIndex)
      : null;

  const messages = new Map(state.messages.map((entry) => [entry.id, entry]));
  const calls = new Map(state.toolCalls.map((entry) => [entry.callId, entry]));
  const diffs = new Map(state.diffs.map((entry) => [entry.id, entry]));

  let out: Line[];
  let startIndex: number;
  let noteIndex: number;
  let last: "none" | "tools" | "block";
  let run: ToolCallEntry[];

  if (key !== null && prefixCache?.key === key && prefixCache.fromIndex === streamingIndex) {
    screenTranscriptBuildStats.prefixHits += 1;
    out = prefixCache.lines.slice();
    startIndex = prefixCache.fromIndex;
    noteIndex = prefixCache.noteIndex;
    last = prefixCache.last;
    run = prefixCache.run.slice();
  } else {
    out = [];
    startIndex = 0;
    noteIndex = 0;
    last = "none";
    run = [];
    prefixCache = null;
  }

  const push = (
    lines: Line[],
    kind: "tools" | "block",
    gapAfter: boolean,
    wrapped = false,
  ): void => {
    if (kind === "block" && last === "tools") out.push(blank(`gap-${out.length}`));
    if (wrapped) {
      for (const line of lines) out.push(line);
    } else {
      out.push(...lines.flatMap((line) => wrapLine(line, width, "  ")));
    }
    if (gapAfter) out.push(blank(`gap-${out.length}`));
    last = gapAfter ? "none" : kind;
  };

  const flush = (_live: boolean): void => {
    for (const call of run) push(toolCallLines(call, expandedId === call.callId), "tools", false);
    run = [];
  };

  const placeNotes = (position: number): void => {
    while (noteIndex < notes.length && notes[noteIndex]!.at <= position) {
      const note = notes[noteIndex]!;
      flush(false);
      push(
        [{
          key: `note-${noteIndex}`,
          segments: [
            { text: note.text.slice(0, 1), color: note.ok ? "green" : "red" },
            { text: note.text.slice(1), dimColor: true },
          ],
        }],
        "block",
        true,
      );
      noteIndex += 1;
    }
  };

  for (let index = startIndex; index < state.timeline.length; index += 1) {
    const item = state.timeline[index]!;
    if (key !== null && index === streamingIndex) {
      prefixCache = {
        key,
        lines: out.slice(),
        fromIndex: index,
        noteIndex,
        last,
        run: run.slice(),
      };
    }
    placeNotes(index);
    if (item.kind === "tool") {
      const call = calls.get(item.id);
      if (call) run.push(call);
      continue;
    }
    flush(false);
    if (item.kind === "message") {
      const message = messages.get(item.id);
      if (message) push(cachedMessageLines(message, width, colorize, inputBackground), "block", true, true);
      continue;
    }
    if (item.kind === "compaction") {
      const entry = state.compactions.find((c) => c.id === item.id);
      if (entry) {
        push(
          [{
            key: `compaction-${entry.id}`,
            segments: [{ text: compactionDivider(entry.before, entry.after, width, entry.reason), dimColor: true }],
          }],
          "block",
          true,
        );
      }
      continue;
    }
    const diff = diffs.get(item.id);
    if (diff) push(diffBlock(diff, expandedId === diff.id, state), "block", true);
  }

  const tailNotes = notes.slice(noteIndex).some((note) => note.at <= state.timeline.length);
  flush(state.turnActive && !tailNotes);
  placeNotes(state.timeline.length);

  if (streamingIndex < 0) prefixCache = null;

  return trimTrailingBlanks(out);
}