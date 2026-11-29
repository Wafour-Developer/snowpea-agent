/**
 * Full-screen layout: rendered frame height must match what `computeLayout`
 * reserves, and a finished answer's last line must stay on screen.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import type { ApprovalRequestParams, QuestionRequestParams, SessionEvent } from "../src/rpc/sdk.js";
import { splitFrame } from "../src/layout/frame.js";
import { usableRows } from "../src/layout/viewport.js";
import { fakeStdin, fakeStdout, screen, sleep, type } from "./tty.js";

const MARKER = "⟪FULLSCREEN-TAIL-MARKER⟫";
const SIZES = [
  [80, 24],
  [120, 40],
] as const;

function lastFrame(chunks: string[]): string[] | null {
  let previous: string[] | null = null;
  let last: string[] | null = null;
  for (const chunk of chunks) {
    const frame = splitFrame(chunk, previous === null);
    if (frame) {
      previous = frame;
      last = frame;
    } else previous = null;
  }
  return last;
}

function expectFrameFits(rows: number, frame: string[] | null, output: string): void {
  expect(frame?.length, "Ink frame row count").toBe(usableRows(rows));
  expect(screen(output, rows).join("\n").length).toBeGreaterThan(0);
}

function baseClient() {
  let listeners: any;
  let onApproval: ((r: ApprovalRequestParams) => Promise<unknown>) | undefined;
  let onQuestion: ((r: QuestionRequestParams) => Promise<unknown>) | undefined;
  return {
    setListeners(g: any) {
      listeners = g;
    },
    getStatus: () => "connected" as const,
    serverCapabilities: () => ["jarvis", "jarvisDelegation", "externalSessions"],
    onApprovalRequest: (h: any) => {
      onApproval = h;
    },
    onQuestionRequest: (h: any) => {
      onQuestion = h;
    },
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.2.0", latest: "0.2.0" }),
    call: async (method: string) => {
      if (method === "jarvis.status") {
        return {
          enabled: true,
          running: true,
          folder: "/jarvis",
          delegationDefault: "staged",
          sessionId: "jarvis-session",
          model: "fast",
        };
      }
      return { commands: [] };
    },
    prompt: async () => ({ turnId: "t-1" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" as const }),
    emit(event: SessionEvent) {
      listeners?.onSessionEvent?.(event);
    },
    ask(args: Record<string, unknown> = { command: "rm x" }) {
      void onApproval?.({ requestId: "req-1", tool: "shell", risk: "high", args } as ApprovalRequestParams);
    },
    askQuestion(request: QuestionRequestParams) {
      void onQuestion?.(request);
    },
  };
}

const ev = (seq: number, kind: string, payload: Record<string, unknown>): SessionEvent => ({
  sessionId: "sess-1",
  seq,
  kind,
  payload,
});

type Scenario = {
  name: string;
  sessionId?: string;
  run?: (client: ReturnType<typeof baseClient>, stdin: ReturnType<typeof fakeStdin>) => Promise<void>;
};

const scenarios: Scenario[] = [
  { name: "idle" },
  {
    name: "working (spinner)",
    async run(client) {
      client.emit(ev(1, "turn.started", { turnId: "t-0" }));
      client.emit(ev(2, "message.delta", { text: "Thinking…" }));
    },
  },
  {
    name: "error showing",
    async run(client) {
      client.emit(ev(1, "error", { message: "something broke" }));
    },
  },
  {
    name: "pending approval",
    async run(client) {
      client.ask();
    },
  },
  {
    name: "pending question",
    async run(client) {
      client.askQuestion({
        requestId: "q-1",
        sessionId: "sess-1",
        questions: [
          {
            header: "Pick",
            question: "Which one?",
            options: [{ label: "A" }, { label: "B" }],
            allowOther: false,
          },
        ],
      });
    },
  },
  {
    name: "agent panel",
    async run(client) {
      for (let a = 0; a < 6; a += 1) {
        client.emit(
          ev(10 + a, "subagent.spawn", {
            agentId: `a${a}`,
            name: `agent-${a}`,
            task: `task ${a}`,
            status: "running",
            sessionId: `child-${a}`,
          }),
        );
      }
    },
  },
  {
    name: "queued prompts",
    async run(client) {
      client.emit(ev(1, "turn.started", { turnId: "t-0" }));
      for (let q = 1; q <= 5; q += 1) client.emit(ev(q + 1, "turn.queued", { turnId: `q-${q}`, position: q }));
    },
  },
  {
    name: "a long toast",
    async run(client) {
      client.emit(ev(1, "mode.changed", { mode: "plan", text: "x".repeat(60) }));
    },
  },
  {
    name: "slash palette open",
    async run(_client, stdin) {
      await type(stdin, "/", 0);
    },
  },
  {
    name: "Jarvis session panel",
    sessionId: "jarvis-session",
    async run(client) {
      client.emit(ev(1, "jarvis.escalation", { id: "e1", message: "review me", status: "open" }));
    },
  },
];

describe("full-screen frame height invariant", () => {
  for (const scenario of scenarios) {
    for (const [columns, rows] of SIZES) {
      it(`${scenario.name} — ${columns}x${rows}`, async () => {
        const client = baseClient();
        const stdin = fakeStdin();
        const stdout = fakeStdout(columns, rows);
        const inst = render(
          <App
            client={client as any}
            sessionId={scenario.sessionId ?? "sess-1"}
            mode="accept"
            workdir="/work"
            fullscreen
          />,
          { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
        );
        await sleep(180);
        await scenario.run?.(client, stdin);
        await sleep(220);
        expectFrameFits(rows, lastFrame(stdout.chunks), stdout.text());
        inst.unmount();
        stdin.end();
      }, 20000);
    }
  }
});

describe("draft row growth keeps frame height", () => {
  it("stays one row short of the terminal on every keystroke while wrapping", async () => {
    const columns = 80;
    const rows = 24;
    const client = baseClient();
    const stdin = fakeStdin();
    const stdout = fakeStdout(columns, rows);
    const inst = render(
      <App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" fullscreen />,
      { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
    );
    await sleep(180);
    const line =
      "가나다라마바사아자차카타파하 ".repeat(6);
    for (const ch of line) {
      await type(stdin, ch, 0);
      await sleep(12);
      expectFrameFits(rows, lastFrame(stdout.chunks), stdout.text());
    }
    inst.unmount();
    stdin.end();
  }, 25_000);
});

describe("full-screen transcript tail after turn.done", () => {
  const answer = Array.from({ length: 45 }, (_, i) => `${i + 1}. 한글 줄 ${i + 1}`).join("\n") + `\n${MARKER}`;

  for (const [columns, rows] of SIZES) {
    it(`last line visible — ${columns}x${rows}`, async () => {
      const client = baseClient();
      const stdout = fakeStdout(columns, rows);
      const inst = render(
        <App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" fullscreen />,
        { stdin: fakeStdin(), stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
      );
      await sleep(180);
      client.emit(ev(1, "turn.started", { turnId: "t-0" }));
      client.emit(ev(2, "message.delta", { text: answer }));
      await sleep(80);
      client.emit(ev(3, "turn.done", { turnId: "t-0", reason: "complete" }));
      await sleep(200);
      const frame = lastFrame(stdout.chunks);
      expectFrameFits(rows, frame, stdout.text());
      expect(screen(stdout.text(), rows).join("\n"), "answer tail on screen").toContain(MARKER);
      inst.unmount();
    }, 25000);
  }
});