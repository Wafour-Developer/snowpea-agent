/**
 * Typing while the model streams — layout cost and transcript memoization.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import { transcriptRenderCount } from "../src/components/TranscriptView.js";
import {
  messageBlockBuildCount,
  resetScreenTranscriptCache,
  screenTranscriptBuildStats,
  screenTranscriptLines,
} from "../src/layout/screen-transcript.js";
import type { SessionEvent } from "../src/rpc/sdk.js";
import { lineText } from "../src/layout/transcript.js";
import type { Message, State } from "../src/state/store.js";
import { initialState, reducer } from "../src/state/store.js";
import { createLiveEventThrottle } from "../src/state/coalesce.js";
import { runStreamLagBench } from "./stream-lag.bench.js";
import { fakeStdin, fakeStdout, sleep } from "./tty.js";

function fakeClient() {
  let onSessionEvent: ((event: SessionEvent) => void) | undefined;
  return {
    getStatus: () => "connected",
    setListeners: (l: any) => {
      onSessionEvent = l.onSessionEvent;
    },
    onApprovalRequest: () => undefined,
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.2.108", latest: "0.2.108" }),
    call: async (method: string) =>
      method === "system.info"
        ? { pid: 1, lifecycle: { summary: "idle" } }
        : { commands: [], tools: [], agents: [] },
    prompt: async () => ({ turnId: "t" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" }),
    emit(event: SessionEvent) {
      onSessionEvent?.(event);
    },
  };
}

describe("stream lag", () => {
  it("batches the last delta before message.done without dropping text", () => {
    let timer: (() => void) | null = null;
    const delivered: SessionEvent[] = [];
    const throttle = createLiveEventThrottle<SessionEvent>((event) => delivered.push(event), {
      setTimer: (fn) => {
        timer = fn;
        return 1;
      },
      clearTimer: () => {
        timer = null;
      },
    });
    throttle.push({ kind: "message.delta", payload: { text: "a" }, seq: 1, sessionId: "s" });
    throttle.push({ kind: "message.delta", payload: { text: "b" }, seq: 2, sessionId: "s" });
    throttle.push({
      kind: "message.done",
      payload: { role: "assistant", text: "ab" },
      seq: 3,
      sessionId: "s",
    });
    const text = delivered
      .filter((e) => e.kind === "message.delta")
      .map((e) => (e.payload as { text?: string }).text ?? "")
      .join("");
    expect(text).toBe("ab");
    expect(delivered.at(-1)?.kind).toBe("message.done");
    timer?.();
  });

  it("does not re-layout finished messages when a streaming delta arrives", () => {
    resetScreenTranscriptCache();
    screenTranscriptBuildStats.reset();
    messageBlockBuildCount.reset();

    let state = initialState;
    let seq = 0;
    state = reducer(state, { type: "user/message", text: "hello" });
    for (let i = 0; i < 40; i += 1) {
      state = reducer(state, { type: "user/message", text: `질문 ${i}` });
      state = reducer(state, {
        type: "session/event",
        event: {
          sessionId: "s",
          seq: (seq += 1),
          kind: "message.delta",
          payload: { text: `답변 ${i}\n\n` },
        } as SessionEvent,
      });
      state = reducer(state, {
        type: "session/event",
        event: {
          sessionId: "s",
          seq: (seq += 1),
          kind: "message.done",
          payload: { role: "assistant", text: `답변 ${i}\n\n` },
        } as SessionEvent,
      });
    }
    messageBlockBuildCount.reset();
    screenTranscriptBuildStats.reset();

    state = reducer(state, { type: "user/message", text: "stream more" });
    state = reducer(state, {
      type: "session/event",
      event: { sessionId: "s", seq: (seq += 1), kind: "message.delta", payload: { text: "x" } } as SessionEvent,
    });
    screenTranscriptLines(state, 100);
    const afterFirst = messageBlockBuildCount.value;

    state = reducer(state, {
      type: "session/event",
      event: { sessionId: "s", seq: (seq += 1), kind: "message.delta", payload: { text: "y" } } as SessionEvent,
    });
    screenTranscriptLines(state, 100);
    const afterSecond = messageBlockBuildCount.value;

    expect(afterFirst).toBeGreaterThan(0);
    expect(afterSecond - afterFirst).toBeLessThanOrEqual(1);
    expect(screenTranscriptBuildStats.snapshot().prefixHits).toBeGreaterThan(0);
  });

  it("keeps transcript repaints at zero while typing during a stream (fullscreen)", async () => {
    const client = fakeClient();
    const stdin = fakeStdin();
    const stdout = fakeStdout(100, 30);
    let seq = 100;
    const instance = render(
      <App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" fullscreen />,
      { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
    );
    await sleep(120);
    stdin.write("go\r");
    await sleep(120);
    for (let i = 0; i < 80; i += 1) {
      client.emit({ sessionId: "sess-1", seq: (seq += 1), kind: "message.delta", payload: { text: `line ${i}\n` } });
      await sleep(8);
    }
    await sleep(80);
    const before = transcriptRenderCount.value;
    const latencies: number[] = [];
    for (const ch of "abcd") {
      const t0 = performance.now();
      stdin.write(ch);
      await sleep(1);
      latencies.push(performance.now() - t0);
    }
    const keyLatency = latencies.reduce((a, b) => a + b, 0) / latencies.length;
    await sleep(40);
    const after = transcriptRenderCount.value;
    instance.unmount();
    stdin.end();

    expect(after - before).toBe(0);
    expect(keyLatency).toBeLessThan(30);
    console.log(`KEY_LATENCY_MS=${keyLatency.toFixed(1)} transcriptExtraRenders=${after - before}`);
  }, 30_000);

  it("shows new text when a finished message is replaced at the same id and length", () => {
    resetScreenTranscriptCache();
    messageBlockBuildCount.reset();
    const id = "msg-fixed";
    const before: Message = { id, role: "assistant", text: "abcd", streaming: false };
    const after: Message = { id, role: "assistant", text: "wxyz", streaming: false };
    let state: State = {
      ...initialState,
      messages: [before],
      timeline: [{ kind: "message", id }],
    };
    screenTranscriptLines(state, 40);
    expect(messageBlockBuildCount.value).toBe(1);

    state = { ...state, messages: [after] };
    const lines = screenTranscriptLines(state, 40).map(lineText).join("\n");
    expect(lines).toContain("wxyz");
    expect(lines).not.toContain("abcd");
    expect(messageBlockBuildCount.value).toBe(2);
  });

  it("reflects memo-relevant state fields in the transcript output", () => {
    resetScreenTranscriptCache();
    const apply = (s: State, ...events: Parameters<typeof reducer>[1][]) =>
      events.reduce((acc, action) => reducer(acc, action), s);

    let state = apply(
      initialState,
      { type: "user/message", text: "edit" },
      {
        type: "session/event",
        event: {
          sessionId: "s",
          seq: 1,
          kind: "diff",
          payload: { path: "/work/a.py", patch: "+hello\n", created: false },
        },
      },
    );
    const diffId = state.diffs[0]!.id;
    const plain = screenTranscriptLines(state, 60).map(lineText).join("\n");
    expect(plain).toContain("a.py");
    expect(plain).not.toMatch(/▲\s*\d/);

    state = apply(state, {
      type: "session/event",
      event: {
        sessionId: "s",
        seq: 2,
        kind: "lsp.diagnostics",
        payload: { path: "/work/a.py", count: 2, errors: 1, warnings: 1 },
      },
    });
    const withDiag = screenTranscriptLines(state, 60).map(lineText).join("\n");
    expect(withDiag).toMatch(/▲\s*2/);

    state = {
      ...state,
      timeline: [...state.timeline, { kind: "message", id: "m-stream" }],
      messages: [...state.messages, { id: "m-stream", role: "assistant", text: "partial", streaming: true }],
      turnActive: true,
    };
    const streaming = screenTranscriptLines(state, 60, { expandedId: diffId }).map(lineText).join("\n");
    expect(streaming.length).toBeGreaterThan(plain.length);

    state = {
      ...state,
      messages: state.messages.map((m) => (m.id === "m-stream" ? { ...m, text: "partial!" } : m)),
    };
    const delta = screenTranscriptLines(state, 60).map(lineText).join("\n");
    expect(delta).toContain("partial!");
  });

  it("meets layout throughput targets on a long session", () => {
    const result = runStreamLagBench(100, 180, 20);
    const avg = result.avgLayoutMs;
    const sorted = [...result.samples].sort((a, b) => a.layoutMs - b.layoutMs);
    const p95 = sorted[Math.ceil(sorted.length * 0.95) - 1]?.layoutMs ?? avg;
    console.log(
      `BENCH avgLayoutMs=${avg.toFixed(2)} p95=${p95.toFixed(2)} totalMs=${result.totalLayoutMs.toFixed(1)} samples=${result.samples.length}`,
    );
    expect(avg).toBeLessThan(8);
    expect(p95).toBeLessThan(25);
  });
});