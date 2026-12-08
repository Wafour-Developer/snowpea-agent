/**
 * A bounded resume (capability `resumeLimit`).
 *
 * Each case failed before: the TUI always asked `session.resume` for every
 * event of a session, so a session with hundreds of thousands of them was a
 * multi-second wait and a reply of tens of MB, printed whole into the
 * scrollback; and nothing said when older history was missing.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import { EARLIER_LEFT_OUT, RESUME_LIMIT, resumeParams } from "../src/resumeLimit.js";
import type { SessionEvent } from "../src/rpc/sdk.js";
import { fakeStdin, fakeStdout, sleep } from "./tty.js";

const OLD = "sess-old";

const EVENTS = [
  { sessionId: OLD, seq: 9, kind: "message.done", payload: { role: "assistant", text: "NEWEST-REPLY" } },
  { sessionId: OLD, seq: 10, kind: "turn.done", payload: { turnId: "t", reason: "complete" } },
] as SessionEvent[];

function fakeClient(capabilities: string[], more: boolean) {
  const resumes: unknown[] = [];
  return {
    resumes,
    getStatus: () => "connected",
    serverCapabilities: () => capabilities,
    setListeners: () => undefined,
    onApprovalRequest: () => undefined,
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.1.2", latest: "0.1.2" }),
    call: async (method: string, params: any) => {
      if (method === "session.resume") {
        resumes.push(params);
        return { sessionId: params.sessionId, events: EVENTS, more, firstSeq: 9 };
      }
      if (method === "system.info") return { pid: 1, lifecycle: { summary: "idle" } };
      if (method === "session.list") {
        return { sessions: [{ sessionId: OLD, workdir: "/tmp/project", at: Date.now() }] };
      }
      return { commands: [], tools: [], agents: [] };
    },
    prompt: async () => ({ turnId: "t" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" }),
  };
}

async function resumeOld(client: ReturnType<typeof fakeClient>): Promise<string> {
  const stdin = fakeStdin();
  const stdout = fakeStdout(120, 35);
  const instance = render(
    <App client={client as any} sessionId="sess-new" mode="accept" workdir="/tmp/project" />,
    { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
  );
  await sleep(200);
  stdin.write(`/resume ${OLD}`);
  await sleep(120);
  stdin.write("\r");
  await sleep(700);
  const text = stdout.text();
  instance.unmount();
  stdin.end();
  return text;
}

describe("resumeParams", () => {
  it("bounds the replay when the core can", () => {
    expect(resumeParams("s", ["resumeLimit", "resumeCoalesce"])).toEqual({
      sessionId: "s",
      afterSeq: 0,
      coalesce: true,
      limit: RESUME_LIMIT,
    });
  });

  it("asks a core without the capability the old question", () => {
    expect(resumeParams("s", ["resumeCoalesce"])).toEqual({ sessionId: "s", afterSeq: 0 });
    expect(resumeParams("s", undefined)).toEqual({ sessionId: "s", afterSeq: 0 });
  });
});

describe("/resume", () => {
  it("asks for the newest events only and says older ones were left out", async () => {
    const client = fakeClient(["resumeLimit"], true);
    const text = await resumeOld(client);
    expect(client.resumes).toEqual([
      { sessionId: OLD, afterSeq: 0, coalesce: true, limit: RESUME_LIMIT },
    ]);
    expect(text).toContain("NEWEST-REPLY");
    expect(text).toContain(EARLIER_LEFT_OUT);
  }, 40000);

  it("says nothing when the replay was whole", async () => {
    const client = fakeClient(["resumeLimit"], false);
    const text = await resumeOld(client);
    expect(text).toContain("NEWEST-REPLY");
    expect(text).not.toContain(EARLIER_LEFT_OUT);
  }, 40000);

  it("sends no limit to a core without the capability", async () => {
    const client = fakeClient([], false);
    await resumeOld(client);
    expect(client.resumes).toEqual([{ sessionId: OLD, afterSeq: 0 }]);
  }, 40000);
});

describe("--session attach", () => {
  it("is bounded too, and reports what was left out", async () => {
    const { attachSession } = await import("../src/index.js");
    const calls: unknown[] = [];
    const client = {
      serverCapabilities: () => ["resumeLimit"],
      call: async (m: string, p: unknown) => {
        calls.push([m, p]);
        return { events: [{ seq: 5 }], more: true };
      },
    };
    const out = await attachSession(client as never, "abc");
    expect(calls).toEqual([
      ["session.resume", { sessionId: "abc", afterSeq: 0, coalesce: true, limit: RESUME_LIMIT }],
    ]);
    expect(out.attached.more).toBe(true);
  });
});
