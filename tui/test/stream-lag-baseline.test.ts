import { describe, it } from "vitest";

import { runStreamLagBench } from "./stream-lag.bench.js";

describe("stream lag baseline (pre-fix capture)", () => {
  it("logs layout cost", () => {
    const r = runStreamLagBench(100, 180, 20);
    const sorted = [...r.samples].map((s) => s.layoutMs).sort((a, b) => a - b);
    const p95 = sorted[Math.ceil(sorted.length * 0.95) - 1] ?? r.avgLayoutMs;
    console.log(
      `BASELINE avgLayoutMs=${r.avgLayoutMs.toFixed(2)} p95=${p95.toFixed(2)} totalMs=${r.totalLayoutMs.toFixed(1)}`,
    );
  });
});