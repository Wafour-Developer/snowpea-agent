/**
 * Reproducible harness for typing lag while the model streams (fullscreen).
 *
 * Drives `screenTranscriptLines` with a long session, then simulates batched
 * deltas at ~15 Hz coalescing and keystrokes at ~15/s. Counts layout work and
 * memo hits — not a Vitest assertion file; imported by `stream-lag.test.tsx`.
 */

import type { Message, State } from "../src/state/store.js";
import { initialState, reducer } from "../src/state/store.js";
import type { SessionEvent } from "../src/rpc/sdk.js";
import { screenTranscriptLines } from "../src/layout/screen-transcript.js";

export interface StreamLagSample {
  layoutMs: number;
  lineCount: number;
}

export interface StreamLagBench {
  samples: StreamLagSample[];
  totalLayoutMs: number;
  avgLayoutMs: number;
  deltas: number;
  keystrokes: number;
}

const CODE = "```typescript\nfunction fib(n: number): number {\n  return n < 2 ? n : fib(n - 1) + fib(n - 2);\n}\n```\n";

function longAssistant(i: number): string {
  const ko = `## 단계 ${i}\n한글 설명이 길게 이어집니다. `;
  return `${ko}${CODE}English paragraph ${i} with **markdown** and a list:\n- one\n- two\n\n`;
}

function buildLongSession(messageCount: number): State {
  let state = initialState;
  let seq = 0;
  for (let i = 0; i < messageCount; i += 1) {
    state = reducer(state, { type: "user/message", text: `질문 ${i}: 이 부분을 설명해줘` });
    state = reducer(state, {
      type: "session/event",
      event: {
        sessionId: "sess-1",
        seq: (seq += 1),
        kind: "message.delta",
        payload: { text: longAssistant(i) },
      } as SessionEvent,
    });
    state = reducer(state, {
      type: "session/event",
      event: {
        sessionId: "sess-1",
        seq: (seq += 1),
        kind: "message.done",
        payload: { role: "assistant", text: longAssistant(i) },
      } as SessionEvent,
    });
  }
  return state;
}

function appendDelta(state: State, text: string, seq: number): State {
  return reducer(state, {
    type: "session/event",
    event: { sessionId: "sess-1", seq, kind: "message.delta", payload: { text } } as SessionEvent,
  });
}

/** Simulate coalesced batches: first token immediate, then merge windows. */
function batchedDeltas(tokens: string[]): string[] {
  const out: string[] = [];
  for (let i = 0; i < tokens.length; i += 1) {
    if (i === 0) {
      out.push(tokens[0]!);
      continue;
    }
    const window = tokens.slice(i, Math.min(tokens.length, i + 4));
    out.push(window.join(""));
    i += window.length - 1;
  }
  return out;
}

/**
 * @param width terminal content width
 * @param streamTokenCount how many raw deltas to simulate (before batching)
 */
export function runStreamLagBench(
  width = 100,
  streamTokenCount = 200,
  keystrokes = 30,
): StreamLagBench {
  let state = buildLongSession(120);
  const tokens = Array.from({ length: streamTokenCount }, (_, i) => `tok${i} `);
  const batches = batchedDeltas(tokens);
  let seq = 9000;

  state = reducer(state, { type: "user/message", text: "계속 작성해줘" });
  state = appendDelta(state, "시작", (seq += 1));

  const samples: StreamLagSample[] = [];

  const layoutOnce = (): StreamLagSample => {
    const t0 = performance.now();
    const lines = screenTranscriptLines(state, width);
    const layoutMs = performance.now() - t0;
    return {
      layoutMs,
      lineCount: lines.length,
    };
  };

  for (const batch of batches) {
    state = appendDelta(state, batch, (seq += 1));
    samples.push(layoutOnce());
  }

  for (let k = 0; k < keystrokes; k += 1) {
    // Typing does not change state; measure whether layout is still invoked.
    samples.push(layoutOnce());
  }

  const totalLayoutMs = samples.reduce((n, s) => n + s.layoutMs, 0);
  return {
    samples,
    totalLayoutMs,
    avgLayoutMs: totalLayoutMs / samples.length,
    deltas: batches.length,
    keystrokes,
  };
}