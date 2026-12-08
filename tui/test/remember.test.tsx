/**
 * "Remember this answer" (M90 §18.5) on the approval and question prompts, and
 * Jarvis's recommendation on a question prompt.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import { EXPIRIES, rememberOffered, rememberParam, rememberScopes } from "../src/slash/remember.js";
import type { ApprovalRequestParams, ApprovalResponse, QuestionRequestParams } from "../src/rpc/sdk.js";
import { fakeStdin, fakeStdout, sleep } from "./tty.js";

describe("rules", () => {
  const caps = ["jarvisPrecedents"];
  it("offered only with the capability and never on person-only, guard, secret or empty", () => {
    expect(rememberOffered({ capabilities: caps })).toBe(true);
    expect(rememberOffered({ capabilities: [] })).toBe(false);
    expect(rememberOffered({ capabilities: caps, personOnly: true })).toBe(false);
    expect(rememberOffered({ capabilities: caps, guard: "agent_switch" })).toBe(false);
    expect(rememberOffered({ capabilities: caps, secret: true })).toBe(false);
    expect(rememberOffered({ capabilities: caps, empty: true })).toBe(false);
  });

  it("everywhere only for a local person; 30 days first; at most 180 days; or never", () => {
    expect(rememberScopes(true)).toEqual(["session", "project", "global"]);
    expect(rememberScopes(false)).toEqual(["session", "project"]);
    expect(EXPIRIES[0]!.value).toBe("30d");
    const now = Date.parse("2026-12-08T00:00:00Z");
    expect(Date.parse(rememberParam("project", "30d", now).expiresAt!) - now).toBe(30 * 86_400_000 - 60_000);
    expect(Date.parse(rememberParam("session", "180d", now).expiresAt!) - now).toBeLessThan(180 * 86_400_000);
    expect(rememberParam("global", "never", now)).toEqual({ scope: "global", never: true });
  });
});

function fakeClient(capabilities: string[]) {
  let onApproval: ((request: ApprovalRequestParams) => Promise<ApprovalResponse>) | undefined;
  let onQuestion: ((request: QuestionRequestParams) => Promise<unknown>) | undefined;
  const approvals: Array<{ requestId: string; decision: string; scope: string; remember?: any }> = [];
  const questions: Array<{ requestId: string; answers: any; remember?: any }> = [];
  return {
    approvals,
    questions,
    getStatus: () => "connected",
    serverCapabilities: () => capabilities,
    setListeners: () => undefined,
    onApprovalRequest: (handler: any) => {
      onApproval = handler;
    },
    onQuestionRequest: (handler: any) => {
      onQuestion = handler;
    },
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.1.9", latest: "0.1.9" }),
    call: async () => ({ commands: [] }),
    prompt: async () => ({ turnId: "t" }),
    interrupt: async () => undefined,
    respondApproval: async (requestId: string, decision: string, scope: string, _reason?: string, _proposal?: unknown, remember?: any) => {
      approvals.push({ requestId, decision, scope, remember });
    },
    respondQuestion: async (requestId: string, answers: any, remember?: any) => {
      questions.push({ requestId, answers, remember });
    },
    ask(extra: Record<string, unknown> = {}): Promise<ApprovalResponse> {
      return onApproval!({ requestId: "req-1", tool: "shell", risk: "high", args: { command: "git push origin main" }, ...extra } as ApprovalRequestParams);
    },
    askQuestion(extra: Record<string, unknown> = {}): Promise<unknown> {
      return onQuestion!({
        requestId: "q-1",
        questions: [{ question: "Which database?", header: "DB", options: [{ label: "Postgres", description: "" }, { label: "SQLite", description: "" }] }],
        ...extra,
      } as QuestionRequestParams);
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

async function key(stdin: { write: (s: string) => void }, text: string): Promise<void> {
  stdin.write(text);
  await sleep(200);
}

describe("approval prompt", () => {
  it("asks whether to remember, then where and how long, and sends remember on approval.respond", async () => {
    const client = fakeClient(["jarvisPrecedents"]);
    const { stdin, stdout, instance } = await open(client);
    void client.ask();
    await sleep(300);
    await key(stdin, "y");
    const asked = stdout.text();
    expect(asked).toContain("Remember this answer");
    await key(stdin, "2"); // in this project
    expect(stdout.text()).toContain("how long");
    await key(stdin, "1"); // 30 days
    instance.unmount();
    expect(client.approvals).toHaveLength(1);
    expect(client.approvals[0]!.remember.scope).toBe("project");
    expect(client.approvals[0]!.remember.expiresAt).toBeTruthy();
  });

  it("'no' answers once as before, without remember", async () => {
    const client = fakeClient(["jarvisPrecedents"]);
    const { stdin, instance } = await open(client);
    const answer = client.ask();
    await sleep(300);
    await key(stdin, "y");
    await key(stdin, "n");
    instance.unmount();
    await expect(answer).resolves.toMatchObject({ decision: "allow" });
    expect(client.approvals).toEqual([]);
  });

  it("is not asked without the capability, or on a person-only request", async () => {
    for (const [caps, extra] of [[[], {}], [["jarvisPrecedents"], { personOnly: true }]] as const) {
      const client = fakeClient([...caps]);
      const { stdin, stdout, instance } = await open(client);
      const answer = client.ask(extra);
      await sleep(300);
      await key(stdin, "y");
      const text = stdout.text();
      instance.unmount();
      expect(text).not.toContain("Remember this answer");
      await expect(answer).resolves.toMatchObject({ decision: "allow" });
    }
  });
});

describe("question prompt", () => {
  it("shows Jarvis's recommendation like an approval does", async () => {
    const client = fakeClient([]);
    const { stdout, instance } = await open(client);
    void client.askQuestion({ jarvisRecommendation: { summary: "It picks a database.", recommendation: "Postgres", why: "the project uses it", at: "t" } });
    await sleep(300);
    const text = stdout.text();
    instance.unmount();
    expect(text).toContain("Which database?");
    expect(text).toContain("Jarvis's recommendation");
    expect(text).toContain('"Postgres"');
  });

  it("offers remember after the answer and sends it on question.respond", async () => {
    const client = fakeClient(["jarvisPrecedents"]);
    const { stdin, stdout, instance } = await open(client);
    void client.askQuestion();
    await sleep(300);
    await key(stdin, "1");
    await key(stdin, "\r");
    let text = stdout.text();
    for (let i = 0; i < 4 && !text.includes("Remember this answer"); i += 1) {
      await key(stdin, "\r");
      text = stdout.text();
    }
    expect(text).toContain("Remember this answer");
    await key(stdin, "1"); // in this session
    await key(stdin, "1"); // 30 days
    instance.unmount();
    expect(client.questions).toHaveLength(1);
    expect(client.questions[0]!.remember.scope).toBe("session");
  });
});
