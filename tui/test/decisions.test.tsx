/**
 * `/jarvis decisions` (M90 §18.5-18.7): the decision records, revoke after a
 * yes, Jarvis's recent direct answers and "Correct this", and Jarvis's
 * recommendation on an escalated approval — quoted, labelled, beside the request.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it, vi } from "vitest";

import { App } from "../src/app.js";
import { runDecisionsCommand, type DecisionsDeps } from "../src/hooks/decisions.js";
import {
  answersLines,
  decisionsLines,
  decisionsSubCommands,
  parseDecisionsCommand,
  readAnswers,
  readDecisions,
  recommendationLines,
} from "../src/slash/decisions.js";
import type { ApprovalRequestParams, ApprovalResponse } from "../src/rpc/sdk.js";
import { fakeStdin, fakeStdout, sleep, type } from "./tty.js";

const LIST = {
  records: [
    { id: "dr-1", kind: "approval", scope: "project", target: "/w/app", statement: "Pushing to my fork is fine", uses: 3, expiresAt: "2027-01-01T00:00:00Z", state: "active" },
    { id: "dr-2", kind: "question", scope: "global", statement: "Use Postgres", uses: 0, expiresAt: null, state: "active" },
  ],
  stats: { answers: 10, corrected: 1, accuracy: 0.9, days: 30, precedentAnswers: 4 },
};
const LEDGER = {
  entries: [
    { id: "jl-1", summary: "Allowed git push", decision: "allow", correctable: true, precedentId: "dr-1" },
    { id: "jl-2", summary: "Answered DB", correctable: true, correction: { id: "c" } },
    { id: "jl-3", summary: "Person answered", correctable: false },
  ],
};

describe("parsing", () => {
  it("list, revoke, answers and correct", () => {
    expect(parseDecisionsCommand("/jarvis decisions")).toEqual({ kind: "list" });
    expect(parseDecisionsCommand("/jarvis decisions revoke 2")).toEqual({ kind: "revoke", ref: "2" });
    expect(parseDecisionsCommand("/jarvis decisions answers")).toEqual({ kind: "answers" });
    expect(parseDecisionsCommand("/jarvis decisions correct 1 No, ask me first")).toEqual({ kind: "correct", ref: "1", text: "No, ask me first" });
    for (const bad of ["/jarvis decisions revoke", "/jarvis decisions correct 1", "/jarvis decisions wipe", `/jarvis decisions correct 1 ${"x".repeat(2001)}`]) {
      expect(parseDecisionsCommand(bad)?.kind, bad).toBe("invalid");
    }
    expect(parseDecisionsCommand("/jarvis loop")).toBeNull();
  });

  it("completes the word", () => {
    expect(decisionsSubCommands("/jarvis dec").map((c) => c.name)).toEqual(["jarvis decisions"]);
    expect(decisionsSubCommands("/jarvis ag")).toEqual([]);
  });
});

describe("lines", () => {
  it("the records numbered with scope, quoted statement, uses and expiry, plus the accuracy", () => {
    const { rows, stats } = readDecisions(LIST);
    const text = decisionsLines(rows, stats);
    expect(text).toContain("answered 10 request(s) itself");
    expect(text).toContain("90% not corrected");
    expect(text).toContain("4 cited a decision");
    expect(text).toContain('1. [project /w/app] "Pushing to my fork is fine" — approval, used 3×, expires 2027-01-01');
    expect(text).toContain("2. [global]");
    expect(decisionsLines([], readDecisions({}).stats)).toContain("No decision records.");
  });

  it("only correctable direct answers, with the cited record and a corrected mark", () => {
    const text = answersLines(readAnswers(LEDGER));
    expect(text).toContain("1. Allowed git push — allow (cited dr-1)");
    expect(text).toContain("2. Answered DB [corrected]");
    expect(text).not.toContain("Person answered");
  });

  it("a recommendation is quoted and labelled as Jarvis's", () => {
    const lines = recommendationLines({ summary: "It pushes main.", recommendation: "Deny it", why: "main is protected" });
    expect(lines[0]).toContain("Jarvis wrote this");
    expect(lines).toContain('  summary: "It pushes main."');
    expect(lines).toContain('  recommends: "Deny it"');
    expect(lines).toContain('  why: "main is protected"');
    expect(recommendationLines({ summary: "x" })).toEqual([]);
    expect(recommendationLines(null)).toEqual([]);
  });
});

function deps(over: Partial<DecisionsDeps> & { answers?: Record<string, any> } = {}) {
  const calls: Array<{ method: string; params: any }> = [];
  const notes: string[] = [];
  const toasts: string[] = [];
  const answers: Record<string, any> = {
    "jarvis.decisions.list": LIST,
    "jarvis.decisions.revoke": { id: "dr-1" },
    "jarvis.ledger": LEDGER,
    "jarvis.decision.correct": { correctionId: "jc-1", delivered: "steered", askPrecedent: true },
    ...over.answers,
  };
  const value: DecisionsDeps = {
    call: async (method, params) => {
      calls.push({ method, params });
      const a = answers[method];
      if (a instanceof Error) throw a;
      return a;
    },
    capabilities: ["jarvisPrecedents"],
    note: (t) => notes.push(t),
    toast: (t) => toasts.push(t),
    confirm: async () => true,
    ...over,
  };
  return { value, calls, notes, toasts };
}

describe("runDecisionsCommand", () => {
  it("lists the records and the accuracy", async () => {
    const env = deps();
    await runDecisionsCommand({ kind: "list" }, env.value);
    expect(env.calls).toEqual([{ method: "jarvis.decisions.list", params: { state: "active" } }]);
    expect(env.notes[0]).toContain("Pushing to my fork is fine");
  });

  it("revokes only after a yes, by number or id", async () => {
    const no = deps({ confirm: async () => false });
    await runDecisionsCommand({ kind: "revoke", ref: "1" }, no.value);
    expect(no.calls.map((c) => c.method)).toEqual(["jarvis.decisions.list"]);
    const yes = deps();
    await runDecisionsCommand({ kind: "revoke", ref: "dr-2" }, yes.value);
    expect(yes.calls.at(-1)).toEqual({ method: "jarvis.decisions.revoke", params: { id: "dr-2" } });
    const nobody = deps();
    await runDecisionsCommand({ kind: "revoke", ref: "9" }, nobody.value);
    expect(nobody.notes[0]).toContain("no decision record");
  });

  it("corrects a direct answer, says where it went and points at the cited record", async () => {
    const env = deps();
    await runDecisionsCommand({ kind: "correct", ref: "1", text: "No, deploys need me" }, env.value);
    expect(env.calls.at(-1)).toEqual({ method: "jarvis.decision.correct", params: { ledgerId: "jl-1", text: "No, deploys need me" } });
    expect(env.notes[0]).toContain("sent into the running turn");
    expect(env.notes[0]).toContain("/jarvis decisions revoke dr-1");
  });

  it("a refusal never repeats the correction text, and an unknown answer is named", async () => {
    const refused = Object.assign(new Error("could not deliver: No, deploys need me"), { data: { code: "local_only" } });
    const env = deps({ answers: { "jarvis.decision.correct": refused } });
    await runDecisionsCommand({ kind: "correct", ref: "1", text: "No, deploys need me" }, env.value);
    expect(env.notes.at(-1)).toContain("only the person on this computer");
    expect(JSON.stringify(env.notes)).not.toContain("deploys need me");
    const none = deps();
    await runDecisionsCommand({ kind: "correct", ref: "9", text: "x" }, none.value);
    expect(none.notes[0]).toContain("no direct answer");
  });

  it("lists answers, and is gated on the capability", async () => {
    const env = deps();
    await runDecisionsCommand({ kind: "answers" }, env.value);
    expect(env.notes[0]).toContain("Allowed git push");
    const old = deps({ capabilities: [] });
    await runDecisionsCommand({ kind: "list" }, old.value);
    expect(old.calls).toEqual([]);
    expect(old.notes[0]).toContain("newer snowpea core");
  });
});

function fakeClient(overrides: Record<string, any> = {}) {
  let onApproval: ((request: ApprovalRequestParams) => Promise<ApprovalResponse>) | undefined;
  const calls: Array<{ method: string; params: any }> = [];
  return {
    calls,
    getStatus: () => "connected",
    serverCapabilities: () => ["jarvis", "jarvisPrecedents"],
    setListeners: () => undefined,
    onApprovalRequest: (handler: any) => {
      onApproval = handler;
    },
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.1.9", latest: "0.1.9" }),
    call: async (method: string, params: any) => {
      calls.push({ method, params });
      if (method === "command.list") return { commands: [] };
      if (method in overrides) return overrides[method];
      return {};
    },
    prompt: async () => ({ turnId: "t" }),
    interrupt: async () => undefined,
    setMode: vi.fn(async (_s: string, mode: string) => ({ mode })),
    ask(extra: Record<string, unknown>): Promise<ApprovalResponse> {
      return onApproval!({ requestId: "req-1", tool: "shell", risk: "high", args: { command: "git push origin main" }, ...extra } as ApprovalRequestParams);
    },
  };
}

async function open(client: ReturnType<typeof fakeClient>) {
  const stdin = fakeStdin();
  const stdout = fakeStdout(110, 30);
  const instance = render(<App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" />, { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false });
  await sleep(250);
  return { stdin, stdout, instance };
}

describe("in the app", () => {
  it("/jarvis decisions reaches the records, not the Jarvis screens", async () => {
    const client = fakeClient({ "jarvis.decisions.list": LIST });
    const { stdin, stdout, instance } = await open(client);
    await type(stdin, "/jarvis decisions ", 8);
    stdin.write("\r");
    await sleep(500);
    const text = stdout.text();
    instance.unmount();
    expect(client.calls.map((c) => c.method)).toContain("jarvis.decisions.list");
    expect(client.calls.map((c) => c.method)).not.toContain("command.run");
    expect(text).toContain("Pushing to my fork is fine");
  });

  it("an escalated approval shows Jarvis's recommendation beside the unchanged request", async () => {
    const client = fakeClient();
    const { stdout, instance } = await open(client);
    void client.ask({ jarvisRecommendation: { summary: "It pushes main.", recommendation: "Deny it", why: "main is protected", at: "t" } });
    await sleep(300);
    const text = stdout.text();
    instance.unmount();
    expect(text).toContain("git push origin main");
    expect(text).toContain("Jarvis's recommendation");
    expect(text).toContain('"Deny it"');
  });
});
