import { describe, expect, it, vi } from "vitest";

import { HerdrReporter } from "../src/util/herdr.js";

const env = { HERDR_ENV: "1", HERDR_BIN_PATH: "/opt/herdr", HERDR_PANE_ID: "w1:p2" };
const idle = { turnActive: false, permissionPending: false, questionPending: false };
const working = { ...idle, turnActive: true };
const blocked = { ...working, permissionPending: true };
const question = { ...working, questionPending: true };

function option(argv: string[], flag: string): string | undefined {
  const index = argv.indexOf(flag);
  return index < 0 ? undefined : argv[index + 1];
}

describe("Herdr custom agent", () => {
  it("only runs with Herdr's pane and binary environment", () => {
    expect(HerdrReporter.fromEnv({})).toBeUndefined();
    expect(HerdrReporter.fromEnv({ ...env, HERDR_ENV: "0" })).toBeUndefined();
    expect(HerdrReporter.fromEnv({ ...env, HERDR_PANE_ID: "" })).toBeUndefined();
    expect(HerdrReporter.fromEnv({ ...env, HERDR_BIN_PATH: "" })).toBeUndefined();
  });

  it("reports state and the current interactive session, then releases the pane", async () => {
    const run = vi.fn(async (_bin: string, _argv: string[]) => {});
    const reporter = HerdrReporter.fromEnv(env, { cwd: "/my work", home: "/private/home", inline: true }, run)!;
    const updates = [
      ["s-first", idle],
      ["s-first", idle],
      ["s-first", working],
      ["s-first", blocked],
      ["s-first", question],
      ["s-first", idle],
      ["s-second", idle],
    ] as const;
    for (const [id, status] of updates) {
      reporter.update(id, status);
      await new Promise<void>((resolve) => setImmediate(resolve));
    }
    await reporter.release();
    await reporter.release();

    const commands = run.mock.calls.map(([bin, argv]) => {
      expect(bin).toBe(env.HERDR_BIN_PATH);
      expect(argv.slice(0, 7)).toEqual(["pane", argv[1], env.HERDR_PANE_ID, "--source", "custom:snowpea", "--agent", "snowpea"]);
      return argv;
    });
    expect(commands.map((argv) => option(argv, "--state"))).toEqual(["idle", "working", "blocked", "blocked", "idle", "idle", undefined]);
    expect(option(commands[2], "--message")).toBe("Approval required");
    expect(option(commands[3], "--message")).toBe("Answer required");
    expect(commands[5].slice(commands[5].indexOf("--"))).toEqual([
      "--", "snowpea", "--session", "s-second", "--cwd", "/my work", "--home", "/private/home", "--inline",
    ]);
    expect(option(commands[5], "--agent-session-id")).toBe("s-second");
    expect(commands[6][1]).toBe("release-agent");
    const sequences = commands.map((argv) => Number(option(argv, "--seq")));
    expect(sequences.every((seq, i) => Number.isSafeInteger(seq) && (i === 0 || seq > sequences[i - 1]))).toBe(true);
  });

  it("drops superseded reports and continues after Herdr fails", async () => {
    let rejectReport!: (error: Error) => void;
    const first = new Promise<void>((_resolve, reject) => { rejectReport = reject; });
    const run = vi.fn(async (_bin: string, _argv: string[]) => {}).mockImplementationOnce(() => first);
    const reporter = HerdrReporter.fromEnv(env, undefined, run)!;
    reporter.update("s-one", idle);
    reporter.update("s-one", working);
    reporter.update("s-two", blocked);
    expect(run).toHaveBeenCalledTimes(1);
    rejectReport(new Error("Herdr unavailable"));
    await new Promise<void>((resolve) => setImmediate(resolve));
    expect(option(run.mock.calls[1][1], "--state")).toBe("blocked");
    expect(option(run.mock.calls[1][1], "--agent-session-id")).toBe("s-two");
    expect(run.mock.calls[1][1]).not.toContain("--");
    await reporter.release();
  });

  it("still reports state when Herdr cannot store the resume arguments", async () => {
    const run = vi.fn(async (_bin: string, _argv: string[]) => {});
    const reporter = HerdrReporter.fromEnv(env, { cwd: "/owner's work", inline: false }, run)!;
    reporter.update("s-one", idle);
    expect(option(run.mock.calls[0][1], "--state")).toBe("idle");
    expect(run.mock.calls[0][1]).not.toContain("--");
    await reporter.release();
  });
});
