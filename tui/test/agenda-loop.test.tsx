/**
 * `/jarvis agenda` and `/jarvis loop` (M90 §18): the agenda and the periodic
 * review from the TUI — parsers, lines, every command with fakes, derived items
 * read only, the capability gates, the app wiring, the status-turn line and the
 * access line for a status question.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import { runAgendaCommand, runLoopCommand, type AgendaLoopDeps } from "../src/hooks/agendaLoop.js";
import {
  STATUS_TURN_LINE,
  agendaLines,
  agendaLoopSubCommands,
  agendaOrder,
  loopLines,
  parseAgendaCommand,
  parseLoopCommand,
  readAgenda,
  readLoop,
  readReports,
  reportLines,
} from "../src/slash/agendaLoop.js";
import { accessLine } from "../src/state/jarvis.js";
import { initialState, reducer } from "../src/state/store.js";
import { fakeStdin, fakeStdout, sleep, type } from "./tty.js";

const ITEMS = {
  items: [
    { id: "p1", title: "Finish the release notes", kind: "project", source: "jarvis", status: "open", dueAt: "2026-12-09T09:00:00Z", nextCheckAt: "2026-12-08T15:00:00Z" },
    { id: "m1", title: "Reply to Kim", kind: "mail", source: "mail", status: "open" },
    { id: "d1", title: "Old chore", kind: "other", source: "person", status: "done" },
    { id: "p0", title: "Plan the demo", kind: "project", source: "person", status: "open" },
  ],
};
const LOOP = {
  enabled: true,
  paused: false,
  intervalMinutes: 60,
  backoff: 2,
  lastTickAt: "2026-12-08T10:00:00Z",
  nextTickAt: "2026-12-08T11:00:00Z",
  tokensToday: 4321,
  quietHours: { active: false, start: "22:00", end: "08:00" },
};

describe("parsers", () => {
  it("agenda: list, all, add, close", () => {
    expect(parseAgendaCommand("/jarvis agenda")).toEqual({ kind: "list", all: false });
    expect(parseAgendaCommand("/jarvis agenda all")).toEqual({ kind: "list", all: true });
    expect(parseAgendaCommand("/jarvis agenda add Call the bank")).toEqual({ kind: "add", title: "Call the bank" });
    expect(parseAgendaCommand("/jarvis agenda close 2 shipped it")).toEqual({ kind: "close", ref: "2", outcome: "shipped it" });
    expect(parseAgendaCommand("/jarvis agenda close 1")).toEqual({ kind: "close", ref: "1", outcome: null });
    expect(parseAgendaCommand("/jarvis agenda add")?.kind).toBe("invalid");
    expect(parseAgendaCommand(`/jarvis agenda add ${"x".repeat(161)}`)?.kind).toBe("invalid");
    expect(parseAgendaCommand("/jarvis agenda wipe")?.kind).toBe("invalid");
    expect(parseAgendaCommand("/jarvis status")).toBeNull();
  });

  it("loop: status, pause [minutes], resume, run, reports", () => {
    expect(parseLoopCommand("/jarvis loop")).toEqual({ kind: "status" });
    expect(parseLoopCommand("/jarvis loop pause")).toEqual({ kind: "pause", minutes: null });
    expect(parseLoopCommand("/jarvis loop pause 90")).toEqual({ kind: "pause", minutes: 90 });
    expect(parseLoopCommand("/jarvis loop resume")).toEqual({ kind: "resume" });
    expect(parseLoopCommand("/jarvis loop run")).toEqual({ kind: "run" });
    expect(parseLoopCommand("/jarvis loop reports")).toEqual({ kind: "reports" });
    for (const bad of ["/jarvis loop pause soon", "/jarvis loop pause 0", "/jarvis loop run now", "/jarvis loop stop"]) expect(parseLoopCommand(bad)?.kind, bad).toBe("invalid");
    expect(parseLoopCommand("/jarvis agenda")).toBeNull();
  });

  it("completes the two words", () => {
    expect(agendaLoopSubCommands("/jarvis ag").map((c) => c.name)).toEqual(["jarvis agenda"]);
    expect(agendaLoopSubCommands("/jarvis lo").map((c) => c.name)).toEqual(["jarvis loop"]);
    expect(agendaLoopSubCommands("/jarvis ")).toEqual([]);
  });
});

describe("lines", () => {
  it("numbers open items by kind in display order, with due, checks and read-only notes", () => {
    const ordered = agendaOrder(readAgenda(ITEMS), false);
    expect(ordered.map((r) => r.id)).toEqual(["p1", "p0", "m1"]);
    const text = agendaLines(ordered);
    expect(text).toContain("Projects:");
    expect(text).toContain("1. Finish the release notes [due 2026-12-09 09:00 UTC; checks 2026-12-08 15:00 UTC]");
    expect(text).toContain("3. Reply to Kim [from mail, read only]");
    expect(text).not.toContain("Old chore");
    expect(agendaLines(agendaOrder(readAgenda(ITEMS), true))).toContain("Old chore [done]");
    expect(agendaLines([])).toContain("agenda is empty");
  });

  it("the loop and its reports", () => {
    expect(loopLines(readLoop(LOOP)!)).toContain("running");
    expect(loopLines(readLoop({ ...LOOP, paused: true })!)).toContain("paused until resumed");
    expect(loopLines(readLoop({ ...LOOP, quietHours: { active: true, start: "22:00", end: "08:00" } })!)).toContain("quiet hours");
    expect(loopLines(readLoop(LOOP)!)).toContain("slowed 2×");
    const reports = reportLines(readReports({ reports: [{ at: "2026-12-08T10:00:00Z", importance: "urgent", text: "Server is down.\nCheck it." }, { at: "2026-12-08T09:00:00Z", importance: "low", held: true, text: "Quiet." }] }));
    expect(reports).toContain("[urgent] 2026-12-08 10:00 UTC\n  Server is down.\n  Check it.");
    expect(reports).toContain("held for quiet hours");
    expect(readLoop({})).toBeNull();
  });
});

function deps(over: Partial<AgendaLoopDeps> & { answers?: Record<string, any> } = {}) {
  const calls: Array<{ method: string; params: any }> = [];
  const notes: string[] = [];
  const answers: Record<string, any> = {
    "jarvis.agenda.list": ITEMS,
    "jarvis.agenda.create": { id: "n1", title: "x" },
    "jarvis.agenda.close": { id: "p1" },
    "jarvis.loop.status": LOOP,
    "jarvis.loop.reports": { reports: [{ at: "2026-12-08T10:00:00Z", importance: "high", text: "Two things." }] },
    "jarvis.loop.run": { started: true },
    "jarvis.loop.pause": { ...LOOP, paused: true, pausedUntil: "2026-12-08T12:00:00Z" },
    "jarvis.loop.resume": LOOP,
    ...over.answers,
  };
  const value: AgendaLoopDeps = {
    call: async (method, params) => {
      calls.push({ method, params });
      const a = answers[method];
      if (a instanceof Error) throw a;
      return a;
    },
    capabilities: ["jarvisAgenda", "jarvisLoop"],
    note: (t) => notes.push(t),
    ...over,
  };
  return { value, calls, notes };
}

describe("runAgendaCommand", () => {
  it("lists, and adds with a title", async () => {
    const env = deps();
    await runAgendaCommand({ kind: "list", all: false }, env.value);
    expect(env.notes[0]).toContain("Finish the release notes");
    await runAgendaCommand({ kind: "add", title: "Call the bank" }, env.value);
    expect(env.calls.at(-1)).toEqual({ method: "jarvis.agenda.create", params: { title: "Call the bank" } });
  });

  it("closes by the number the list shows, with an outcome", async () => {
    const env = deps();
    await runAgendaCommand({ kind: "close", ref: "2", outcome: "shipped" }, env.value);
    expect(env.calls.at(-1)).toEqual({ method: "jarvis.agenda.close", params: { id: "p0", outcome: "shipped" } });
  });

  it("a derived item is read only and is never sent to close", async () => {
    const env = deps();
    await runAgendaCommand({ kind: "close", ref: "3", outcome: null }, env.value);
    expect(env.calls.map((c) => c.method)).toEqual(["jarvis.agenda.list"]);
    expect(env.notes[0]).toContain("comes from mail and is read only");
  });

  it("names an item that is not there, words a refusal and is gated", async () => {
    const env = deps();
    await runAgendaCommand({ kind: "close", ref: "9", outcome: null }, env.value);
    expect(env.notes[0]).toContain("no open agenda item");
    const refused = deps({ answers: { "jarvis.agenda.create": Object.assign(new Error("nope"), { data: { code: "local_only" } }) } });
    await runAgendaCommand({ kind: "add", title: "x" }, refused.value);
    expect(refused.notes[0]).toContain("only the person on this computer");
    const old = deps({ capabilities: [] });
    await runAgendaCommand({ kind: "list", all: false }, old.value);
    expect(old.calls).toEqual([]);
    expect(old.notes[0]).toContain("newer snowpea core");
  });
});

describe("runLoopCommand", () => {
  it("status and reports", async () => {
    const env = deps();
    await runLoopCommand({ kind: "status" }, env.value);
    expect(env.notes[0]).toContain("review loop: running");
    await runLoopCommand({ kind: "reports" }, env.value);
    expect(env.calls.at(-1)).toEqual({ method: "jarvis.loop.reports", params: { limit: 5 } });
    expect(env.notes[1]).toContain("Two things.");
  });

  it("run, pause for minutes, pause until resumed and resume", async () => {
    const env = deps();
    await runLoopCommand({ kind: "run" }, env.value);
    expect(env.notes[0]).toBe("Checking now.");
    await runLoopCommand({ kind: "pause", minutes: 30 }, env.value);
    const until = (env.calls.at(-1)!.params as { until: string }).until;
    expect(Date.parse(until)).toBeGreaterThan(Date.now());
    await runLoopCommand({ kind: "pause", minutes: null }, env.value);
    expect(env.calls.at(-1)).toEqual({ method: "jarvis.loop.pause", params: {} });
    await runLoopCommand({ kind: "resume" }, env.value);
    expect(env.calls.at(-1)!.method).toBe("jarvis.loop.resume");
  });

  it("says why a check did not start, and is gated", async () => {
    const env = deps({ answers: { "jarvis.loop.run": { started: false, reason: "budget" } } });
    await runLoopCommand({ kind: "run" }, env.value);
    expect(env.notes[0]).toContain("budget");
    const old = deps({ capabilities: ["jarvisAgenda"] });
    await runLoopCommand({ kind: "status" }, old.value);
    expect(old.calls).toEqual([]);
  });
});

describe("a status turn and a status question", () => {
  const started = (payload: Record<string, unknown>) => reducer(initialState, { type: "session/event", event: { kind: "turn.started", payload, seq: 1, sessionId: "s", ts: "2026-12-08T00:00:00Z" } } as never);

  it("a turn with tools off leaves the line; an ordinary turn does not", () => {
    expect(started({ turnId: "t", noTools: true }).messages.map((m) => m.text)).toContain(STATUS_TURN_LINE);
    expect(started({ turnId: "t", noTools: false }).messages.map((m) => m.text)).not.toContain(STATUS_TURN_LINE);
    expect(started({ turnId: "t" }).messages.map((m) => m.text)).not.toContain(STATUS_TURN_LINE);
  });

  it("the access line says a status question for 'ask'", () => {
    expect(accessLine({ action: "ask", summary: "how is it going?" })).toBe("Jarvis asked a status question in this session — how is it going?");
    expect(accessLine({ action: "read", summary: "" })).toBe("Jarvis read this session");
  });
});

function fakeClient(overrides: Record<string, any> = {}) {
  const calls: Array<{ method: string; params: any }> = [];
  return {
    calls,
    getStatus: () => "connected",
    serverCapabilities: () => ["jarvis", "jarvisAgenda", "jarvisLoop"],
    setListeners: () => undefined,
    onApprovalRequest: () => undefined,
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.1.9", latest: "0.1.9" }),
    call: async (method: string, params: any) => {
      calls.push({ method, params });
      if (method === "command.list") return { commands: [] };
      if (method in overrides) return overrides[method];
      return {};
    },
    prompt: async () => ({ turnId: "t-1" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" }),
  };
}

async function open(client: ReturnType<typeof fakeClient>) {
  const stdin = fakeStdin();
  const stdout = fakeStdout(120, 30);
  const instance = render(<App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" />, { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false });
  await sleep(300);
  return { stdin, stdout, instance };
}

describe("in the app", () => {
  it("/jarvis agenda reaches the agenda, not the Jarvis screens", async () => {
    const client = fakeClient({ "jarvis.agenda.list": ITEMS });
    const { stdin, stdout, instance } = await open(client);
    await type(stdin, "/jarvis agenda ", 8);
    stdin.write("\r");
    await sleep(500);
    const text = stdout.text();
    instance.unmount();
    expect(client.calls.map((c) => c.method)).toContain("jarvis.agenda.list");
    expect(client.calls.map((c) => c.method)).not.toContain("command.run");
    expect(text).toContain("Finish the release notes");
  });

  it("/jarvis loop shows the status", async () => {
    const client = fakeClient({ "jarvis.loop.status": LOOP });
    const { stdin, stdout, instance } = await open(client);
    await type(stdin, "/jarvis loop ", 8);
    stdin.write("\r");
    await sleep(500);
    const text = stdout.text();
    instance.unmount();
    expect(client.calls.map((c) => c.method)).toContain("jarvis.loop.status");
    expect(text).toContain("review loop: running");
  });
});
