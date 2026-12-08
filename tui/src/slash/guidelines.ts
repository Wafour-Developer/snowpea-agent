/**
 * `/guidelines`: the person's global guidelines, `$SNOWPEA_HOME/AGENTS.md`
 * (M90 §17.3, capability `globalGuidelines`). Pure parts: the parser, the
 * summary line, the line diff `/guidelines diff` prints and the status line a
 * `guidelines.changed {by: "outside"}` leaves.
 *
 * `/guidelines` opens `$EDITOR` on a temporary copy and saves it with
 * `guidelines.set {text, baseSha256}`; `/guidelines show` prints the file;
 * `/guidelines diff` shows what an edit outside snowpea changed.
 */

import type { CommandInfo } from "../rpc/sdk.js";

export type GuidelinesCommand =
  | { kind: "edit" }
  | { kind: "show" }
  | { kind: "diff" }
  | { kind: "invalid"; usage: string };

export const GUIDELINES_USAGE = "/guidelines [show | diff]";

export const GUIDELINES_SUMMARY =
  "Your global guidelines ($SNOWPEA_HOME/AGENTS.md) for every project: /guidelines edits, /guidelines show | diff.";

export const GUIDELINES_ACTIONS: ReadonlyArray<{ action: string; summary: string }> = [
  { action: "show", summary: "Print the global guidelines." },
  { action: "diff", summary: "What an edit outside snowpea changed." },
];

/** The status line after `guidelines.changed {by: "outside"}`. */
export const OUTSIDE_CHANGE_NOTE =
  "Global guidelines changed outside snowpea — they apply from the next turn. /guidelines diff shows the change.";

/** `null` when the line is not a `/guidelines` command. */
export function parseGuidelinesCommand(line: string): GuidelinesCommand | null {
  const match = /^\/guidelines(?:\s+([\s\S]*))?$/.exec(line.trim());
  if (!match) return null;
  const rest = (match[1] ?? "").trim();
  if (rest === "" || rest === "edit") return { kind: "edit" };
  if (rest === "show") return { kind: "show" };
  if (rest === "diff") return { kind: "diff" };
  return { kind: "invalid", usage: GUIDELINES_USAGE };
}

export function guidelinesSubCommands(draft: string): CommandInfo[] {
  const match = /^\/guidelines(?:\s+([^\s]*))?$/.exec(draft);
  if (!match) return [];
  const typed = match[1] ?? "";
  // `/guidelines ` with nothing after it is the bare command, ready to run on
  // Enter; the sub-actions appear once a letter of one is typed.
  if (typed === "" && /\s$/.test(draft)) return [];
  return GUIDELINES_ACTIONS.filter((entry) => entry.action.startsWith(typed)).map((entry) => ({
    name: `guidelines ${entry.action}`,
    summary: entry.summary,
    source: "tui",
  }));
}

/** What `guidelines.get` answers, as far as this surface reads it. */
export interface GuidelinesInfo {
  path: string;
  text: string;
  sha256: string;
  chars: number;
  maxChars: number;
  overCap: boolean;
  enabled: boolean;
  changedOutside: boolean;
  previousText: string | null;
  /** Why a file that is there is not used (a symbolic link, not UTF-8 …). */
  notice: string | null;
}

export function readGuidelines(raw: unknown): GuidelinesInfo | null {
  if (!raw || typeof raw !== "object") return null;
  const value = raw as Record<string, unknown>;
  if (typeof value.path !== "string" || typeof value.sha256 !== "string") return null;
  const text = typeof value.text === "string" ? value.text : "";
  const outside = value.lastOutside as Record<string, unknown> | null | undefined;
  return {
    path: value.path,
    text,
    sha256: value.sha256,
    chars: typeof value.chars === "number" ? value.chars : text.length,
    maxChars: typeof value.maxChars === "number" ? value.maxChars : 10_000,
    overCap: value.overCap === true,
    enabled: value.enabled !== false,
    changedOutside: value.changedOutside === true,
    previousText:
      outside && typeof outside.previousText === "string" ? outside.previousText : null,
    notice: typeof value.notice === "string" && value.notice ? value.notice : null,
  };
}

/** `~/.snowpea/AGENTS.md — 812 / 10000 characters`, plus what needs saying. */
export function guidelinesSummary(info: GuidelinesInfo): string {
  let line = `${info.path} — ${info.chars} / ${info.maxChars} characters`;
  if (info.overCap) line += " (over the save limit; still loaded whole)";
  if (!info.enabled) line += " — off (agent.globalGuidelines is false)";
  if (info.changedOutside) line += " — changed outside snowpea (/guidelines diff)";
  return line;
}

/**
 * The most cells of the line table {@link lineDiff} builds (P1 review, L15):
 * past it — after the common head and tail are set aside — a summary is
 * shown instead of a diff, so a large outside edit cannot stall the TUI.
 */
export const DIFF_CELL_LIMIT = 1_000_000;

/**
 * A line diff of `before` → `after`: `-` removed, `+` added, `  ` kept, with
 * at most `context` unchanged lines around each change. `""` when equal.
 * Bounded: the lines both share at the start and the end are not compared,
 * and when what is left would need more than `cellLimit` table cells, a
 * one-paragraph summary is returned instead.
 */
export function lineDiff(
  before: string,
  after: string,
  context = 2,
  cellLimit = DIFF_CELL_LIMIT,
): string {
  if (before === after) return "";
  const allA = before.split("\n");
  const allB = after.split("\n");
  let head = 0;
  while (head < allA.length && head < allB.length && allA[head] === allB[head]) head += 1;
  let tail = 0;
  while (
    tail < allA.length - head &&
    tail < allB.length - head &&
    allA[allA.length - 1 - tail] === allB[allB.length - 1 - tail]
  ) {
    tail += 1;
  }
  const middleA = allA.length - head - tail;
  const middleB = allB.length - head - tail;
  if ((middleA + 1) * (middleB + 1) > cellLimit) {
    return (
      `  (too large to compare line by line here: ${allA.length} lines before, ` +
      `${allB.length} after; the first ${head} and last ${tail} lines are the same, ` +
      `${middleA} lines in between were replaced by ${middleB}. Open the file to compare.)`
    );
  }
  // Context lines from the shared head and tail, then the table on the rest.
  const lead = Math.min(head, context);
  const trail = Math.min(tail, context);
  const a = allA.slice(head - lead, allA.length - tail + trail);
  const b = allB.slice(head - lead, allB.length - tail + trail);
  const skippedHead = head - lead > 0;
  const skippedTail = tail - trail > 0;
  const body = tableDiff(a, b, context);
  const lines = body ? body.split("\n") : [];
  if (skippedHead && lines[0] !== "  …") lines.unshift("  …");
  if (skippedTail && lines[lines.length - 1] !== "  …") lines.push("  …");
  return lines.join("\n");
}

function tableDiff(a: string[], b: string[], context: number): string {
  // Longest common subsequence table, from the end.
  const rows = a.length + 1;
  const cols = b.length + 1;
  const table: number[][] = Array.from({ length: rows }, () => new Array<number>(cols).fill(0));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const ops: Array<{ mark: " " | "-" | "+"; text: string }> = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      ops.push({ mark: " ", text: a[i] });
      i += 1;
      j += 1;
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      ops.push({ mark: "-", text: a[i] });
      i += 1;
    } else {
      ops.push({ mark: "+", text: b[j] });
      j += 1;
    }
  }
  while (i < a.length) ops.push({ mark: "-", text: a[i++] });
  while (j < b.length) ops.push({ mark: "+", text: b[j++] });
  const keep = ops.map((op, index) =>
    op.mark !== " " ||
    ops.slice(Math.max(0, index - context), index + context + 1).some((near) => near.mark !== " "),
  );
  const out: string[] = [];
  let skipped = false;
  ops.forEach((op, index) => {
    if (!keep[index]) {
      skipped = true;
      return;
    }
    if (skipped) out.push("  …");
    skipped = false;
    out.push(`${op.mark} ${op.text}`);
  });
  if (skipped) out.push("  …");
  return out.join("\n");
}
