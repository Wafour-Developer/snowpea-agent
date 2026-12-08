/**
 * `/jarvis agenda` and `/jarvis loop` (M90 §18): Jarvis's agenda and its periodic
 * review through `jarvis.agenda.*` and `jarvis.loop.*`. Create, update, close,
 * pause, resume and run are a local person's: a refusal is worded by its code.
 * Derived items (mail, calendar, news, an MCP probe) are read only and cannot be
 * closed here. Written against small dependencies so tests drive it without a
 * terminal.
 */

import { rpcErrorFacts } from "../state/external.js";
import {
  AGENDA_CAPABILITY,
  AGENDA_USAGE,
  LOOP_CAPABILITY,
  LOOP_USAGE,
  agendaLines,
  agendaOrder,
  loopLines,
  readAgenda,
  readLoop,
  readReports,
  reportLines,
  type AgendaCommand,
  type AgendaRow,
  type LoopCommand,
} from "../slash/agendaLoop.js";

export interface AgendaLoopDeps {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
  capabilities: readonly string[];
  note(text: string, warning?: boolean): void;
}

const REFUSED: Record<string, string> = {
  local_only: "only the person on this computer may change that",
  jarvis_person_only: "only the person on this computer may change that",
};

function why(error: unknown): string {
  const facts = rpcErrorFacts(error);
  return (facts.code && REFUSED[facts.code]) || String((error as Error)?.message ?? error);
}

const DERIVED = new Set(["mail", "calendar", "news", "mcp"]);

export async function runAgendaCommand(command: AgendaCommand, deps: AgendaLoopDeps): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${AGENDA_USAGE}`);
    return;
  }
  if (!deps.capabilities.includes(AGENDA_CAPABILITY)) {
    deps.note("Jarvis's agenda needs a newer snowpea core (/update)");
    return;
  }
  if (command.kind === "add") {
    try {
      await deps.call("jarvis.agenda.create", { title: command.title });
      deps.note(`Added to the agenda: ${command.title}`);
    } catch (error: unknown) {
      deps.note(`adding to the agenda failed: ${why(error)}`, true);
    }
    return;
  }
  let rows: AgendaRow[];
  try {
    rows = readAgenda(await deps.call("jarvis.agenda.list", {}));
  } catch (error: unknown) {
    deps.note(`jarvis.agenda.list failed: ${why(error)}`, true);
    return;
  }
  if (command.kind === "list") {
    deps.note(agendaLines(agendaOrder(rows, command.all)));
    return;
  }
  // close: the number is the one the open list shows
  const ordered = agendaOrder(rows, false);
  const row = /^\d+$/.test(command.ref) ? ordered[Number(command.ref) - 1] : ordered.find((r) => r.id === command.ref);
  if (!row) {
    deps.note(`no open agenda item is ${JSON.stringify(command.ref)}; /jarvis agenda lists them`);
    return;
  }
  if (DERIVED.has(row.source)) {
    deps.note(`“${row.title}” comes from ${row.source} and is read only here.`);
    return;
  }
  try {
    await deps.call("jarvis.agenda.close", { id: row.id, ...(command.outcome ? { outcome: command.outcome } : {}) });
    deps.note(`Marked done: ${row.title}`);
  } catch (error: unknown) {
    deps.note(`closing the item failed: ${why(error)}`, true);
  }
}

export async function runLoopCommand(command: LoopCommand, deps: AgendaLoopDeps): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${LOOP_USAGE}`);
    return;
  }
  if (!deps.capabilities.includes(LOOP_CAPABILITY)) {
    deps.note("Jarvis's review loop needs a newer snowpea core (/update)");
    return;
  }
  try {
    if (command.kind === "status") {
      const s = readLoop(await deps.call("jarvis.loop.status", {}));
      deps.note(s ? loopLines(s) : "the daemon did not answer jarvis.loop.status as expected");
      return;
    }
    if (command.kind === "reports") {
      deps.note(reportLines(readReports(await deps.call("jarvis.loop.reports", { limit: 5 }))));
      return;
    }
    if (command.kind === "run") {
      const r = await deps.call("jarvis.loop.run", {});
      deps.note(r?.started === false ? `Nothing started: ${String(r.reason ?? "not now")}.` : "Checking now.");
      return;
    }
    if (command.kind === "pause") {
      const until = command.minutes === null ? null : new Date(Date.now() + command.minutes * 60_000).toISOString();
      const s = readLoop(await deps.call("jarvis.loop.pause", until ? { until } : {}));
      deps.note(s ? loopLines(s) : "Paused.");
      return;
    }
    const s = readLoop(await deps.call("jarvis.loop.resume", {}));
    deps.note(s ? loopLines(s) : "Resumed.");
  } catch (error: unknown) {
    deps.note(`/jarvis loop ${command.kind} failed: ${why(error)}`, true);
  }
}
