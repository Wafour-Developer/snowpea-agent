/**
 * `/jarvis agenda` and `/jarvis loop` (M90 §18; capabilities `jarvisAgenda`,
 * `jarvisLoop`): Jarvis's agenda and its periodic review from the terminal.
 * Pure parts: the parsers, the readers and the lines.
 *
 *   /jarvis agenda [all]                   list (open items; `all` adds done and dropped)
 *   /jarvis agenda add <title>             add an item
 *   /jarvis agenda close <n> [outcome]     mark an item done
 *   /jarvis loop [status]                  state, next and last review, tokens
 *   /jarvis loop pause [minutes]           pause (until resumed without minutes)
 *   /jarvis loop resume | run | reports    resume, check now, recent reports
 *
 * The person's edits win and items derived from mail, calendar, news or an MCP
 * probe are read only. A report is Jarvis's own words: printed as plain text.
 */

import type { CommandInfo } from "../rpc/sdk.js";

export const AGENDA_CAPABILITY = "jarvisAgenda";
export const LOOP_CAPABILITY = "jarvisLoop";

export type AgendaCommand =
  | { kind: "list"; all: boolean }
  | { kind: "add"; title: string }
  | { kind: "close"; ref: string; outcome: string | null }
  | { kind: "invalid"; usage: string };

export type LoopCommand =
  | { kind: "status" }
  | { kind: "pause"; minutes: number | null }
  | { kind: "resume" }
  | { kind: "run" }
  | { kind: "reports" }
  | { kind: "invalid"; usage: string };

export const AGENDA_USAGE = "/jarvis agenda [all | add <title> | close <n> [outcome]]";
export const LOOP_USAGE = "/jarvis loop [status | pause [minutes] | resume | run | reports]";

export const TITLE_MAX = 160;

/** `null` when the line is not `/jarvis agenda …`. */
export function parseAgendaCommand(line: string): AgendaCommand | null {
  const match = /^\/jarvis\s+agenda(?:\s+([\s\S]*))?$/.exec(line.trim());
  if (!match) return null;
  const rest = (match[1] ?? "").trim();
  if (rest === "" || rest === "list") return { kind: "list", all: false };
  if (rest === "all") return { kind: "list", all: true };
  const add = /^add\s+([\s\S]+)$/.exec(rest);
  if (add) {
    const title = add[1]!.trim();
    return title.length > 0 && title.length <= TITLE_MAX ? { kind: "add", title } : { kind: "invalid", usage: AGENDA_USAGE };
  }
  const close = /^close\s+(\S+)(?:\s+([\s\S]+))?$/.exec(rest);
  if (close) return { kind: "close", ref: close[1]!, outcome: close[2]?.trim() || null };
  return { kind: "invalid", usage: AGENDA_USAGE };
}

/** `null` when the line is not `/jarvis loop …`. */
export function parseLoopCommand(line: string): LoopCommand | null {
  const match = /^\/jarvis\s+loop(?:\s+(.*))?$/.exec(line.trim());
  if (!match) return null;
  const words = (match[1] ?? "").trim().split(/\s+/).filter((w) => w !== "");
  const [action, arg, ...more] = words;
  if (action === undefined || action === "status") return arg === undefined ? { kind: "status" } : { kind: "invalid", usage: LOOP_USAGE };
  if (action === "resume" || action === "run" || action === "reports") {
    return arg === undefined ? { kind: action } : { kind: "invalid", usage: LOOP_USAGE };
  }
  if (action === "pause") {
    if (arg === undefined) return { kind: "pause", minutes: null };
    const minutes = Number(arg);
    if (more.length === 0 && Number.isInteger(minutes) && minutes >= 1 && minutes <= 7 * 24 * 60) return { kind: "pause", minutes };
  }
  return { kind: "invalid", usage: LOOP_USAGE };
}

export const AGENDA_ACTIONS: ReadonlyArray<{ action: string; summary: string }> = [
  { action: "agenda", summary: "Jarvis's agenda: /jarvis agenda [all | add <title> | close <n>]." },
  { action: "loop", summary: "Jarvis's periodic review: /jarvis loop [status | pause | resume | run | reports]." },
];

export function agendaLoopSubCommands(draft: string): CommandInfo[] {
  const match = /^\/jarvis\s+([a-z]*)$/.exec(draft);
  if (!match) return [];
  return AGENDA_ACTIONS.filter((entry) => entry.action.startsWith(match[1]!) && match[1] !== "").map((entry) => ({
    name: `jarvis ${entry.action}`,
    summary: entry.summary,
    source: "tui",
  }));
}

// ---- readers -------------------------------------------------------------

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

export interface AgendaRow {
  id: string;
  title: string;
  kind: string;
  status: string;
  source: string;
  dueAt: string | null;
  nextCheckAt: string | null;
}

const KIND_ORDER = ["project", "calendar", "mail", "news", "recurring", "mcp", "other"];
const KIND_WORDS: Record<string, string> = {
  project: "Projects",
  calendar: "Calendar",
  mail: "Mail",
  news: "News",
  recurring: "Recurring",
  mcp: "Other services",
  other: "Other",
};
const DERIVED = new Set(["mail", "calendar", "news", "mcp"]);

export function readAgenda(raw: unknown): AgendaRow[] {
  const items = record(raw).items;
  return (Array.isArray(items) ? items : []).flatMap((row) => {
    const r = record(row);
    if (typeof r.id !== "string" || typeof r.title !== "string") return [];
    return [
      {
        id: r.id,
        title: r.title,
        kind: KIND_ORDER.includes(String(r.kind)) ? String(r.kind) : "other",
        status: text(r.status) ?? "open",
        source: text(r.source) ?? "jarvis",
        dueAt: text(r.dueAt),
        nextCheckAt: text(r.nextCheckAt),
      },
    ];
  });
}

export const isOpenStatus = (status: string): boolean => status === "open" || status === "waiting_person" || status === "waiting_agent";

/** The rows as shown, numbered in display order: the number `close <n>` takes. */
export function agendaOrder(rows: AgendaRow[], all: boolean): AgendaRow[] {
  return KIND_ORDER.flatMap((kind) =>
    rows
      .filter((row) => row.kind === kind && (all || isOpenStatus(row.status)))
      .sort((a, b) => (a.dueAt ?? a.nextCheckAt ?? "￿").localeCompare(b.dueAt ?? b.nextCheckAt ?? "￿")),
  );
}

function stamp(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

export function agendaLines(ordered: AgendaRow[]): string {
  if (ordered.length === 0) return "The agenda is empty. /jarvis agenda add <title> adds an item.";
  const lines: string[] = [];
  let kind = "";
  ordered.forEach((row, i) => {
    if (row.kind !== kind) {
      kind = row.kind;
      lines.push(`${KIND_WORDS[kind]}:`);
    }
    const bits = [
      isOpenStatus(row.status) ? null : row.status,
      row.dueAt ? `due ${stamp(row.dueAt)}` : null,
      row.nextCheckAt ? `checks ${stamp(row.nextCheckAt)}` : null,
      DERIVED.has(row.source) ? `from ${row.source}, read only` : null,
    ].filter(Boolean);
    lines.push(`  ${i + 1}. ${row.title}${bits.length ? ` [${bits.join("; ")}]` : ""}`);
  });
  return lines.join("\n");
}

export interface LoopState {
  enabled: boolean;
  paused: boolean;
  pausedUntil: string | null;
  intervalMinutes: number;
  backoff: number;
  lastTickAt: string | null;
  nextTickAt: string | null;
  tokensToday: number;
  quiet: { active: boolean; start: string; end: string } | null;
  lastReport: string | null;
}

export function readLoop(raw: unknown): LoopState | null {
  const r = record(raw);
  if (typeof r.enabled !== "boolean" || typeof r.paused !== "boolean") return null;
  const q = record(r.quietHours);
  return {
    enabled: r.enabled,
    paused: r.paused,
    pausedUntil: text(r.pausedUntil),
    intervalMinutes: typeof r.intervalMinutes === "number" ? r.intervalMinutes : 0,
    backoff: typeof r.backoff === "number" ? r.backoff : 0,
    lastTickAt: text(r.lastTickAt),
    nextTickAt: text(r.nextTickAt),
    tokensToday: typeof r.tokensToday === "number" ? r.tokensToday : 0,
    quiet: typeof q.start === "string" && typeof q.end === "string" ? { active: q.active === true, start: q.start, end: q.end } : null,
    lastReport: text(record(r.lastReport).text),
  };
}

export function loopLines(s: LoopState): string {
  const state = !s.enabled ? "off" : s.paused ? `paused${s.pausedUntil ? ` until ${stamp(s.pausedUntil)}` : " until resumed"}` : s.quiet?.active ? "quiet hours" : "running";
  const lines = [
    `Jarvis's review loop: ${state}.`,
    `  every ${s.intervalMinutes} min${s.backoff > 0 ? `, slowed ${s.backoff}×` : ""}; next ${stamp(s.nextTickAt) || "—"}; last ${stamp(s.lastTickAt) || "—"}`,
    `  tokens today: ${s.tokensToday}${s.quiet ? `; quiet hours ${s.quiet.start}–${s.quiet.end}` : ""}`,
  ];
  return lines.join("\n");
}

export interface ReportRow {
  at: string;
  importance: string;
  held: boolean;
  text: string;
}

export function readReports(raw: unknown): ReportRow[] {
  const list = record(raw).reports;
  return (Array.isArray(list) ? list : []).flatMap((row) => {
    const r = record(row);
    return typeof r.text === "string" ? [{ at: text(r.at) ?? "", importance: text(r.importance) ?? "normal", held: r.held === true, text: r.text }] : [];
  });
}

/** Reports as plain text, newest first; a report held by quiet hours says so. */
export function reportLines(rows: ReportRow[]): string {
  if (rows.length === 0) return "No loop reports yet.";
  return rows
    .map((r) => `[${r.importance}${r.held ? ", held for quiet hours" : ""}] ${stamp(r.at)}\n  ${r.text.replace(/\n/g, "\n  ")}`)
    .join("\n");
}

/** The transcript line a status turn (`turn.started.noTools`) leaves. */
export const STATUS_TURN_LINE = "Status check from Jarvis (tools off)";

// TODO(WP19): `/jarvis decisions` (decision records and correction) hooks in here once its wire lands.
