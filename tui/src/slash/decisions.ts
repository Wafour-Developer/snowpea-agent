/**
 * `/jarvis decisions` (M90 §18.5–18.7; capability `jarvisPrecedents`): the decision
 * records Jarvis may cite, Jarvis's direct-answer accuracy, revoking a record and
 * "Correct this" on one of Jarvis's direct answers. Also Jarvis's recommendation on a
 * request it handed back. Pure parts.
 *
 *   /jarvis decisions                       records + accuracy
 *   /jarvis decisions revoke <n>            revoke record n of the list
 *   /jarvis decisions answers               Jarvis's recent direct answers you may correct
 *   /jarvis decisions correct <n> <text>    correct answer n (the text goes to the agent as yours)
 *
 * A statement, a recommendation and a correction are text somebody wrote: printed
 * quoted, never as an instruction.
 */

import type { CommandInfo } from "../rpc/sdk.js";

export const PRECEDENTS_CAPABILITY = "jarvisPrecedents";

export type DecisionsCommand =
  | { kind: "list" }
  | { kind: "revoke"; ref: string }
  | { kind: "answers" }
  | { kind: "correct"; ref: string; text: string }
  | { kind: "invalid"; usage: string };

export const DECISIONS_USAGE = "/jarvis decisions [revoke <n> | answers | correct <n> <text>]";
export const CORRECTION_MAX = 2000;

export function parseDecisionsCommand(line: string): DecisionsCommand | null {
  const match = /^\/jarvis\s+decisions(?:\s+([\s\S]*))?$/.exec(line.trim());
  if (!match) return null;
  const rest = (match[1] ?? "").trim();
  if (rest === "" || rest === "list") return { kind: "list" };
  if (rest === "answers") return { kind: "answers" };
  const revoke = /^revoke\s+(\S+)$/.exec(rest);
  if (revoke) return { kind: "revoke", ref: revoke[1]! };
  const correct = /^correct\s+(\S+)\s+([\s\S]+)$/.exec(rest);
  if (correct) {
    const text = correct[2]!.trim();
    return text.length > 0 && text.length <= CORRECTION_MAX ? { kind: "correct", ref: correct[1]!, text } : { kind: "invalid", usage: DECISIONS_USAGE };
  }
  return { kind: "invalid", usage: DECISIONS_USAGE };
}

export function decisionsSubCommands(draft: string): CommandInfo[] {
  const match = /^\/jarvis\s+(d[a-z]*)$/.exec(draft);
  if (!match || !"decisions".startsWith(match[1]!)) return [];
  return [{ name: "jarvis decisions", summary: "Decisions Jarvis may cite: /jarvis decisions [revoke <n> | answers | correct <n> <text>].", source: "tui" }];
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

export interface DecisionRow {
  id: string;
  kind: string;
  scope: string;
  target: string | null;
  statement: string;
  uses: number;
  expiresAt: string | null;
  state: string;
}

export interface Stats {
  answers: number;
  corrected: number;
  accuracy: number | null;
  days: number;
  precedentAnswers: number;
}

export function readDecisions(raw: unknown): { rows: DecisionRow[]; stats: Stats } {
  const r = record(raw);
  const s = record(r.stats);
  return {
    rows: (Array.isArray(r.records) ? r.records : []).flatMap((row) => {
      const x = record(row);
      if (typeof x.id !== "string" || typeof x.statement !== "string") return [];
      return [
        {
          id: x.id,
          kind: text(x.kind) ?? "question",
          scope: text(x.scope) ?? "session",
          target: text(x.target),
          statement: x.statement,
          uses: typeof x.uses === "number" ? x.uses : 0,
          expiresAt: text(x.expiresAt),
          state: text(x.state) ?? "active",
        },
      ];
    }),
    stats: {
      answers: typeof s.answers === "number" ? s.answers : 0,
      corrected: typeof s.corrected === "number" ? s.corrected : 0,
      accuracy: typeof s.accuracy === "number" ? s.accuracy : null,
      days: typeof s.days === "number" ? s.days : 30,
      precedentAnswers: typeof s.precedentAnswers === "number" ? s.precedentAnswers : 0,
    },
  };
}

export function decisionsLines(rows: DecisionRow[], stats: Stats): string {
  const head =
    stats.answers === 0
      ? `No direct answers by Jarvis in the last ${stats.days} days.`
      : `Jarvis answered ${stats.answers} request(s) itself in the last ${stats.days} days; you corrected ${stats.corrected} (${Math.round((stats.accuracy ?? 1) * 100)}% not corrected)${stats.precedentAnswers ? `; ${stats.precedentAnswers} cited a decision` : ""}.`;
  if (rows.length === 0) return `${head}\nNo decision records.`;
  const lines = rows.map(
    (r, i) =>
      `${i + 1}. [${r.scope}${r.target ? ` ${r.target}` : ""}] ${JSON.stringify(r.statement)} — ${r.kind}, used ${r.uses}×, ${r.expiresAt ? `expires ${r.expiresAt.slice(0, 10)}` : "no expiry"}${r.state !== "active" ? `, ${r.state}` : ""}`,
  );
  return [head, ...lines].join("\n");
}

export interface AnswerRow {
  id: string;
  summary: string;
  decision: string | null;
  precedentId: string | null;
  corrected: boolean;
}

/** Jarvis's direct answers in the ledger that may be corrected, newest first. */
export function readAnswers(raw: unknown): AnswerRow[] {
  const entries = record(raw).entries;
  return (Array.isArray(entries) ? entries : []).flatMap((e) => {
    const x = record(e);
    if (typeof x.id !== "string" || x.correctable !== true) return [];
    return [{ id: x.id, summary: text(x.summary) ?? "", decision: text(x.decision), precedentId: text(x.precedentId), corrected: x.correction != null }];
  });
}

export function answersLines(rows: AnswerRow[]): string {
  if (rows.length === 0) return "No direct answers of Jarvis to correct.";
  return rows
    .map((r, i) => `${i + 1}. ${r.summary.slice(0, 100)}${r.decision ? ` — ${r.decision}` : ""}${r.precedentId ? ` (cited ${r.precedentId})` : ""}${r.corrected ? " [corrected]" : ""}`)
    .join("\n");
}

export function pick<T>(rows: T[], ref: string, idOf: (row: T) => string): T | null {
  if (/^\d+$/.test(ref)) return rows[Number(ref) - 1] ?? null;
  const hits = rows.filter((row) => idOf(row) === ref || idOf(row).startsWith(ref));
  return hits.length === 1 ? hits[0]! : null;
}

// ---- Jarvis's recommendation ---------------------------------------------

/** What Jarvis wrote when it handed a request back: quoted and labelled, beside the unchanged request. */
export function recommendationLines(raw: unknown): string[] {
  const r = record(raw);
  const summary = text(r.summary);
  const recommendation = text(r.recommendation);
  if (!summary || !recommendation) return [];
  const lines = ["Jarvis's recommendation (Jarvis wrote this; your answer is yours):", `  summary: ${JSON.stringify(summary)}`, `  recommends: ${JSON.stringify(recommendation)}`];
  const why = text(r.why);
  if (why) lines.push(`  why: ${JSON.stringify(why)}`);
  return lines;
}
