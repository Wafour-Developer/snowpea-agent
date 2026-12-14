import { execFile } from "node:child_process";

import { deriveStatus, type StatusInput } from "./osc-status.js";

const AGENT = "snowpea";
const SOURCE = "custom:snowpea";
const REPORT_TIMEOUT_MS = 750;

type RunHerdr = (bin: string, argv: string[]) => Promise<void>;

const runHerdr: RunHerdr = (bin, argv) =>
  new Promise((resolve, reject) => {
    execFile(bin, argv, { timeout: REPORT_TIMEOUT_MS, killSignal: "SIGKILL", windowsHide: true }, (error) => {
      if (error) reject(error);
      else resolve();
    });
  });

interface ResumeOptions {
  cwd: string;
  home?: string;
  inline: boolean;
}

function resumeArgs(sessionId: string, options: ResumeOptions): string[] {
  const argv = ["snowpea", "--session", sessionId, "--cwd", options.cwd];
  if (options.home) argv.push("--home", options.home);
  if (options.inline) argv.push("--inline");
  // Herdr rejects the whole report if the persisted command is invalid.
  const hasInvalidArg = argv.some((arg) =>
    [...arg].some((char) => char === "'" || char.charCodeAt(0) < 32 ||
      (char.charCodeAt(0) >= 127 && char.charCodeAt(0) <= 159)),
  );
  const bytes = argv.reduce((total, arg) => total + Buffer.byteLength(arg) + 1, 0);
  return !hasInvalidArg && bytes <= 8192 ? ["--", ...argv] : [];
}

export class HerdrReporter {
  static fromEnv(
    env: NodeJS.ProcessEnv,
    resume?: ResumeOptions,
    run: RunHerdr = runHerdr,
  ): HerdrReporter | undefined {
    if (env.HERDR_ENV !== "1" || !env.HERDR_BIN_PATH || !env.HERDR_PANE_ID) return;
    return new HerdrReporter(env.HERDR_BIN_PATH, env.HERDR_PANE_ID, resume, run);
  }

  private seq = 0;
  private last: string | null = null;
  private pending: string[] | null = null;
  private inFlight: Promise<void> | null = null;
  private closed = false;

  private constructor(
    private readonly bin: string,
    private readonly pane: string,
    private readonly resume: ResumeOptions | undefined,
    private readonly run: RunHerdr,
  ) {}

  private args(command: "report-agent" | "release-agent"): string[] {
    // Herdr compares the sequence even after a Snowpea process restarts.
    this.seq = Math.max(this.seq + 1, Date.now() * 1000);
    return ["pane", command, this.pane, "--source", SOURCE, "--agent", AGENT, "--seq", String(this.seq)];
  }

  private async send(argv: string[]): Promise<void> {
    try {
      await this.run(this.bin, argv);
    } catch {
      // Herdr may be shutting down. Reporting must never interrupt the TUI.
    }
  }

  private flush(): void {
    if (this.inFlight || !this.pending) return;
    const argv = this.pending;
    this.pending = null;
    this.inFlight = this.send(argv).finally(() => {
      this.inFlight = null;
      this.flush();
    });
  }

  update(sessionId: string, input: StatusInput): void {
    if (this.closed) return;
    const status = deriveStatus(input, null);
    const message = status.kind === "permission" ? "Approval required"
      : status.kind === "question" ? "Answer required" : undefined;
    const key = JSON.stringify([sessionId, status.state, message]);
    if (key === this.last) return;
    this.last = key;
    const argv = [
      ...this.args("report-agent"), "--state", status.state, "--agent-session-id", sessionId,
    ];
    if (message) argv.push("--message", message);
    if (this.resume) argv.push(...resumeArgs(sessionId, this.resume));
    this.pending = argv;
    this.flush();
  }

  async release(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    this.pending = null;
    if (this.last === null) return;
    await this.inFlight;
    await this.send(this.args("release-agent"));
  }
}
