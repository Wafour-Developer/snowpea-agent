/**
 * Full-screen: after turn.done the last line of the answer must be visible, and
 * PageDown must reach the true bottom when the reader was already following.
 */

import fs from "node:fs";

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import type { SessionEvent } from "../src/rpc/sdk.js";
import { fakeStdin, fakeStdout, screen, sleep } from "./tty.js";
import {
  computeLayout,
  bottomRows as reserveBottomRows,
  sliceViewport,
  HEADER_ROWS,
} from "../src/layout/viewport.js";
import { screenTranscriptLines } from "../src/layout/screen-transcript.js";
import { initialState, reducer } from "../src/state/store.js";
import { lineText } from "../src/layout/transcript.js";

const ev = (seq: number, kind: string, payload: Record<string, unknown>): SessionEvent => ({
  sessionId: "sess-1",
  seq,
  kind,
  payload,
});

const apply = (...events: SessionEvent[]) =>
  events.reduce((s, e) => reducer(s, { type: "session/event", event: e }), initialState);

const MARKER = "⟪LAST-LINE-MARKER⟫";
const MARKER2 = "⟪SECOND-LAST-MARKER⟫";
const ko =
  "한국어 문장이 길게 이어지면 터미널 너비에 맞춰 줄이 감깁니다. CJK는 두 칸을 씁니다.";

function longAnswer(lines: number): string {
  const body = Array.from({ length: lines - 2 }, (_, i) =>
    `${i + 1}. ${ko} line ${i + 1}`,
  ).join("\n");
  return `${body}\n${MARKER2}\n${MARKER}`;
}

function fakeClient() {
  let listeners: any;
  return {
    getStatus: () => "connected",
    serverCapabilities: () => [],
    setListeners: (given: any) => {
      listeners = given;
    },
    onApprovalRequest: () => undefined,
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.2.0", latest: "0.2.0" }),
    call: async () => ({ commands: [] }),
    prompt: async () => ({ turnId: "t-1" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" }),
    emit(event: SessionEvent) {
      listeners?.onSessionEvent?.(event);
    },
  };
}

describe("turn.done leaves the answer tail on screen (fullscreen)", () => {
  for (const [columns, rows] of [
    [80, 24],
    [120, 40],
    [200, 50],
  ] as const) {
    it(`${columns}x${rows}`, async () => {
      const client = fakeClient();
      const stdin = fakeStdin();
      const stdout = fakeStdout(columns, rows);
      const text = longAnswer(55);
      const instance = render(
        <App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" fullscreen />,
        { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
      );
      await sleep(200);
      client.emit(ev(1, "turn.started", { turnId: "t-0" }));
      client.emit(ev(2, "message.delta", { text }));
      await sleep(120);
      client.emit(ev(3, "turn.done", { turnId: "t-0", reason: "complete" }));
      await sleep(200);
      const visible = screen(stdout.text(), rows);
      const beforePg = visible.join("\n");
      stdin.write("\u001B[6~");
      await sleep(80);
      const afterPg = screen(stdout.text(), rows).join("\n");
      instance.unmount();
      stdin.end();

      expect(beforePg, "last answer line on screen after turn.done").toContain(MARKER);
      expect(beforePg, "second-last answer line on screen after turn.done").toContain(MARKER2);
      expect(afterPg).toContain(MARKER);
    }, 20000);
  }
});

describe("CJK and emoji wrapping for the viewport", () => {
  it("counts wrapped rows the same way Ink will draw them", () => {
    const width = 40;
    const mixed = "가나다라 😀 " + "한글".repeat(30) + " END😀";
    let state = apply(
      ev(1, "message.done", { text: mixed }),
      ev(2, "turn.done", { turnId: "t-0", reason: "complete" }),
    );
    const flat = screenTranscriptLines(state, width);
    const view = sliceViewport(flat, 12, 0);
    expect(lineText(flat.at(-1) ?? { key: "", segments: [{ text: "" }] })).toContain("END");
    expect(view.hiddenBelow).toBe(0);
    expect(view.atBottom).toBe(true);
  });
});

const pyteCapturePath = process.env.PYTE_CAPTURE;
const pyteCols = Number(process.env.PYTE_COLS ?? "80");
const pyteRows = Number(process.env.PYTE_ROWS ?? "24");

(pyteCapturePath ? it : it.skip)("writes terminal bytes for pyte (PYTE_CAPTURE)", async () => {
  const client = fakeClient();
  const stdin = fakeStdin();
  const stdout = fakeStdout(pyteCols, pyteRows);
  const text = longAnswer(48).replaceAll(MARKER, "⟪PTY-TAIL-MARKER⟫");
  const instance = render(
    <App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" fullscreen />,
    { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false },
  );
  await sleep(200);
  client.emit(ev(1, "turn.started", { turnId: "t-0" }));
  client.emit(ev(2, "message.delta", { text }));
  await sleep(120);
  client.emit(ev(3, "turn.done", { turnId: "t-0", reason: "complete" }));
  await sleep(200);
  fs.writeFileSync(pyteCapturePath!, stdout.text());
  instance.unmount();
  stdin.end();
}, 20000);

describe("viewport line count vs layout after turn.done", () => {
  const widths = [78, 118, 198];
  const terminals = [
    [80, 24],
    [120, 40],
    [200, 50],
  ] as const;

  for (let i = 0; i < terminals.length; i += 1) {
    const [columns, rows] = terminals[i];
    const contentWidth = Math.max(1, columns - 2);
    it(`${columns}x${rows} — last wrapped line is in the bottom viewport`, () => {
      const text = longAnswer(40) + "\n```\n" + "코드 fence 끝\n".repeat(3) + "```";
      let state = apply(
        ev(1, "turn.started", { turnId: "t-0" }),
        ev(2, "message.delta", { text }),
        ev(3, "message.done", { text }),
        ev(4, "turn.done", { turnId: "t-0", reason: "complete" }),
      );
      const flat = screenTranscriptLines(state, contentWidth);
      const bottomRows = reserveBottomRows({ inputRows: 1, workingVisible: false });
      const layout = computeLayout({
        rows: rows - 1,
        columns,
        bottomRows,
        headerRows: HEADER_ROWS,
        statusRows: 6,
      });
      const view = sliceViewport(flat, layout.transcriptRows, 0);
      const visible = view.lines.map(lineText).join("\n");
      expect(view.hiddenBelow, "scroll offset 0 should pin to the newest line").toBe(0);
      expect(visible).toContain(MARKER);
    });
  }
});