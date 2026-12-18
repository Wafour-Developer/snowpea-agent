/**
 * snowpea TUI entry point. Bundled to dist/snowpea-tui.js by esbuild.config.mjs.
 *
 * Invoked by `snowpea` (cli/main.py) as:
 *   SNOWPEA_TUI_TOKEN=<t> node dist/snowpea-tui.js --port <n> [--token <t>] [--mode plan|accept|auto] [--cwd DIR]
 *                            [--start jarvis|external] [--session ID]
 *
 * Renders full screen on the alternate buffer by default; `--inline` keeps the
 * older layout that leaves the transcript in the terminal's scrollback.
 *
 * Nothing renders at import time: failures during connect are reported on
 * stderr and exit non-zero rather than throwing out of module evaluation.
 */

import React from "react";
import { render } from "ink";
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, isAbsolute, join, resolve } from "node:path";

import { App, type AppProps } from "./app.js";
import { OscEmitter, oscEnabled } from "./util/osc-status.js";
import { HerdrReporter } from "./util/herdr.js";
import { captureClipboardImage, type CommandRunner } from "./util/clipboard.js";
import { createLocalAudio, type LocalProcess, type Spawner } from "./util/audio-tools.js";
import { createEditorRunner } from "./util/editor.js";
import type { FileProbe } from "./state/attachments.js";
import {
  SessionMemory,
  TuiHistory,
  priorSession,
  stateDir,
  type FileStore,
  type SessionRecord,
} from "./state/history.js";
import { createFrameWriter, type FrameWriter } from "./layout/frame.js";
import { installAltScreen } from "./layout/screen.js";
import { splitKeypresses } from "./input/keys.js";
import { TuiClient } from "./rpc/client.js";
import type { Mode } from "./rpc/sdk.js";
import { resumeParams } from "./resumeLimit.js";
import { rpcCode, rpcErrorText } from "./state/errors.js";
import { TUI_VERSION } from "./version.js";

const CLIENT_VERSION = TUI_VERSION;
const MODES: readonly string[] = ["plan", "accept", "auto"];
/** Screens `snowpea jarvis` / `snowpea external` open first (`--start`, or `SNOWPEA_TUI_START`). */
const START_SCREENS: readonly string[] = ["jarvis", "external"];

/** Flags that stand alone: they must not swallow the next argv entry. */
const BOOLEAN_FLAGS = new Set(["fullscreen", "no-fullscreen", "inline"]);

/**
 * Exit code that asks `cli/main.py` to re-exec `snowpea` (CORE-update).
 * Kept in step with `TUI_RESTART_EXIT` there; 75 is EX_TEMPFAIL, which no
 * other snowpea exit path uses.
 */
export const RESTART_EXIT_CODE = 75;

export interface CliArgs {
  port: number;
  token: string;
  mode?: Mode;
  cwd: string;
  /** `--remote HOST`: the daemon is HOST's, reached through a tunnel on `port`. */
  remote?: string;
  /**
   * `--start jarvis|external` (or `SNOWPEA_TUI_START`): land on the Jarvis screen
   * or the external-session picker. `snowpea jarvis` passes it; see the note on
   * the launcher in `cli/main.py`.
   */
  start?: "jarvis" | "external";
  /**
   * Draw full screen on the alternate buffer: the input, the HUD and the agent
   * panel stay put at the bottom and only the transcript scrolls. The default
   * since 0.2.29 — the inline layout repainted its live region on every frame
   * and, once that region outgrew the terminal, repeated the answer and shook
   * the screen. `--inline` (or `SNOWPEA_TUI_INLINE=1`) keeps the old layout,
   * which leaves the history in the terminal's own scrollback.
   */
  fullscreen: boolean;
  /** `--session <id>`: attach to this daemon session instead of creating one. */
  session?: string;
}

/** Parse `--key value`, `--key=value` and the standalone flags above. */
export function parseArgs(
  argv: string[],
  cwd = process.cwd(),
  env: NodeJS.ProcessEnv = process.env,
): CliArgs {
  const values = new Map<string, string>();
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (!arg.startsWith("--")) continue;
    const eq = arg.indexOf("=");
    if (eq !== -1) {
      values.set(arg.slice(2, eq), arg.slice(eq + 1));
    } else if (BOOLEAN_FLAGS.has(arg.slice(2))) {
      values.set(arg.slice(2), "true");
    } else {
      values.set(arg.slice(2), argv[i + 1] ?? "");
      i += 1;
    }
  }

  const portRaw = values.get("port");
  const port = Number(portRaw);
  if (!portRaw || !Number.isInteger(port) || port <= 0) {
    throw new Error("--port <number> is required");
  }
  // The launcher hands the token over in SNOWPEA_TUI_TOKEN so it stays out of
  // `ps`; --token is still read for older launchers. The variable is removed
  // so nothing this process spawns inherits it.
  const token = values.get("token") || env.SNOWPEA_TUI_TOKEN;
  delete env.SNOWPEA_TUI_TOKEN;
  if (!token) throw new Error("--token <token> (or SNOWPEA_TUI_TOKEN) is required");

  const modeRaw = values.get("mode");
  if (modeRaw !== undefined && !MODES.includes(modeRaw)) {
    throw new Error(`--mode must be one of ${MODES.join("|")}`);
  }

  const startRaw = values.get("start") || env.SNOWPEA_TUI_START || undefined;
  if (startRaw !== undefined && !START_SCREENS.includes(startRaw)) {
    throw new Error(`--start must be one of ${START_SCREENS.join("|")}`);
  }

  // Full screen is the default; the inline layout has to be asked for.
  // `--fullscreen` stays accepted — it is now redundant, not wrong.
  const inlineRequested =
    values.get("no-fullscreen") === "true" ||
    values.get("inline") === "true" ||
    values.get("fullscreen") === "false" ||
    env.SNOWPEA_TUI_INLINE === "1";

  return {
    port,
    token,
    mode: modeRaw as Mode | undefined,
    cwd: values.get("cwd") || cwd,
    remote: values.get("remote") || undefined,
    start: startRaw as CliArgs["start"],
    fullscreen: !inlineRequested,
    session: values.get("session") || undefined,
  };
}

/**
 * A stdout that sends Ink's frames through `writer`.
 *
 * Everything else about the stream — `columns`, `rows`, the `resize` event Ink
 * listens on — has to keep working, so this proxies the real stream and only
 * takes over `write`.
 */
export function frameStdout(stdout: NodeJS.WriteStream, writer: FrameWriter): NodeJS.WriteStream {
  return new Proxy(stdout, {
    get(target, property, receiver) {
      if (property === "write") {
        return (chunk: unknown): boolean => {
          writer.write(String(chunk));
          return true;
        };
      }
      const value = Reflect.get(target, property, receiver);
      return typeof value === "function" ? value.bind(target) : value;
    },
  });
}

/**
 * The real file system, behind the tiny interface `state/history.ts` wants.
 *
 * Every operation is best-effort: the history and the last-session record are
 * conveniences, and a home directory that cannot be written must not stop the
 * TUI from running.
 */
export const fileStore: FileStore = {
  read(path) {
    try {
      return readFileSync(path, "utf8");
    } catch {
      return null;
    }
  },
  write(path, contents) {
    try {
      mkdirSync(join(path, ".."), { recursive: true });
      writeFileSync(path, contents, "utf8");
    } catch {
      /* nothing to do about it, and nothing depends on it. */
    }
  },
  join(...parts) {
    return join(...parts);
  },
};

/**
 * The file facts the attachment scanner asks for, against the real disk.
 *
 * `~` is expanded here because a path pasted from a shell prompt often carries
 * it, and nothing below this point knows what home means.
 */
export function createProbe(cwd: string, home: string): FileProbe {
  return {
    resolve(path) {
      const expanded = path.startsWith("~/") ? join(home, path.slice(2)) : path;
      return isAbsolute(expanded) ? expanded : resolve(cwd, expanded);
    },
    size(path) {
      try {
        const stats = statSync(path);
        return stats.isFile() ? stats.size : null;
      } catch {
        return null;
      }
    },
    basename(path) {
      return basename(path);
    },
  };
}

/** Runs a clipboard tool, answering null when it is not installed. */
export const commandRunner: CommandRunner = {
  run(command, args) {
    try {
      const result = spawnSync(command, args, { maxBuffer: 64 * 1024 * 1024 });
      if (result.error) return null;
      return { status: result.status ?? 1, stdout: result.stdout ?? new Uint8Array() };
    } catch {
      return null;
    }
  },
};

/**
 * Starts a recorder or a player in the background.
 *
 * A tool that is not installed makes `spawn` emit `ENOENT` asynchronously, so
 * the error is swallowed here and the caller simply sees a process that does
 * nothing; the table tries the next one only when `spawn` itself throws.
 */
export const spawner: Spawner = {
  start(command, args) {
    try {
      const child = spawn(command, args, { stdio: "ignore", detached: false });
      let failed = false;
      child.on("error", () => {
        failed = true;
      });
      if (failed) return null;
      const handle: LocalProcess = {
        command,
        stop() {
          try {
            child.kill("SIGINT");
          } catch {
            /* it had already gone. */
          }
        },
      };
      return handle;
    } catch {
      return null;
    }
  },
};

/** `--session` named something the daemon does not have (or could not resume). */
export class AttachError extends Error {}

/**
 * Attach to an existing session with `session.resume` (replaying from the
 * start). Any refusal is reported as "not found" with the daemon's own words;
 * a lost connection stays a plain error so the caller can say so.
 */
export async function attachSession(
  client: Pick<TuiClient, "call"> & Partial<Pick<TuiClient, "serverCapabilities">>,
  id: string,
): Promise<{ sessionId: string; attached: NonNullable<AppProps["attached"]> }> {
  let result: any;
  try {
    // A core that can bound the replay is asked for the newest events only.
    result = await client.call("session.resume", resumeParams(id, client.serverCapabilities?.()));
  } catch (error) {
    const raw = error as { code?: unknown; data?: unknown } | null;
    if (!raw || (raw.code === undefined && raw.data === undefined)) throw error;
    throw new AttachError(`session ${id} not found or cannot be resumed: ${rpcErrorText(error)}`);
  }
  if (!result || typeof result !== "object") {
    throw new AttachError(`session ${id} not found`);
  }
  return {
    sessionId: id,
    attached: {
      events: Array.isArray(result.events) ? result.events : [],
      mode: typeof result.mode === "string" ? result.mode : undefined,
      autoAfterPlan: result.autoAfterPlan === true,
      delegation: result.delegation === true,
      ...(result.more === true ? { more: true } : {}),
    },
  };
}

export async function main(argv: string[] = process.argv.slice(2)): Promise<number> {
  let args: CliArgs;
  try {
    args = parseArgs(argv);
  } catch (error) {
    process.stderr.write(`snowpea-tui: ${(error as Error).message}\n`);
    return 2;
  }

  const client = new TuiClient({
    port: args.port,
    token: args.token,
    clientVersion: CLIENT_VERSION,
    remote: args.remote !== undefined,
  });

  let sessionId: string;
  let delegation = false;
  let attached: AppProps["attached"];
  try {
    await client.connect();
    if (args.session) {
      ({ sessionId, attached } = await attachSession(client, args.session));
      delegation = attached?.delegation === true;
    } else {
      ({ sessionId, delegation } = await client.createSessionInfo({
        workdir: args.cwd,
        mode: args.mode,
        originSurface: "tui",
      }));
    }
  } catch (error) {
    if (error instanceof AttachError) {
      process.stderr.write(`snowpea-tui: ${error.message}\n`);
      await client.close().catch(() => undefined);
      return 1;
    }
    // A refusal of the starting mode (--mode wider than the project's default) is core's answer, not a lost connection.
    process.stderr.write(
      rpcCode(error) === "jarvis_person_only"
        ? `snowpea-tui: ${rpcErrorText(error)}\n`
        : `snowpea-tui: cannot connect to daemon: ${(error as Error).message}\n`,
    );
    await client.close().catch(() => undefined);
    return 1;
  }

  // Only `--fullscreen` takes the alternate buffer. The alternate buffer goes
  // up before Ink's first frame, so nothing the app draws lands in the
  // scrollback. `installAltScreen` also arms the
  // signal and uncaught-error paths that would otherwise leave the terminal on
  // the alternate buffer with the cursor hidden.
  const screen = args.fullscreen
    ? installAltScreen({ stdout: process.stdout, process })
    : null;

  // Full-screen frames are diffed against the last one, so a keystroke costs a
  // single row update instead of a repaint of the whole screen.
  const stdout = args.fullscreen
    ? frameStdout(process.stdout, createFrameWriter(process.stdout))
    : process.stdout;

  const dir = stateDir(process.env, homedir());
  const history = new TuiHistory(fileStore, dir);
  const sessions = new SessionMemory(fileStore, dir);

  // Asked for before the first frame, because the launch banner is written
  // into the scrollback once and cannot be revised afterwards.
  let prior: SessionRecord | null = null;
  try {
    const listed = await client.call("session.list", {});
    const open = Array.isArray(listed?.sessions) ? listed.sessions : [];
    prior = priorSession(open, args.cwd, sessionId);
  } catch {
    // An older daemon, or none of our business: the local record still serves.
  }

  const probe = createProbe(args.cwd, homedir());
  const captureClipboard = (): string | null =>
    captureClipboardImage(
      {
        runner: commandRunner,
        platform: process.platform,
        writeFile(path, data) {
          try {
            mkdirSync(join(path, ".."), { recursive: true });
            writeFileSync(path, data);
            return true;
          } catch {
            return false;
          }
        },
        size: (path) => probe.size(path),
        join,
      },
      dir,
      Date.now(),
    );

  const localAudio = createLocalAudio(spawner, process.platform);
  const recordingPath = join(dir, "tmp", `recording-${Date.now()}.wav`);

  const osc = new OscEmitter(
    (chunk) => {
      try {
        process.stdout.write(chunk);
      } catch {
        /* a closed stdout has nothing to tell. */
      }
    },
    oscEnabled(process.stdout),
  );
  // The remote launcher does not expose a reconnect command to the TUI.
  const herdr = HerdrReporter.fromEnv(process.env, args.remote === undefined
    ? { cwd: args.cwd, home: process.env.SNOWPEA_HOME, inline: !args.fullscreen }
    : undefined);

  splitKeypresses(process.stdin);
  let restart = false;
  let interruptedExit: { active: boolean } | undefined;
  const instance = render(
    <App
      client={client}
      sessionId={sessionId}
      initialDelegation={delegation}
      attached={attached}
      osc={osc}
      herdr={herdr}
      mode={args.mode ?? "accept"}
      workdir={args.cwd}
      remote={args.remote}
      startScreen={args.start}
      fullscreen={args.fullscreen}
      history={history}
      sessions={sessions}
      priorSession={prior}
      probe={probe}
      captureClipboard={captureClipboard}
      localAudio={localAudio}
      editor={createEditorRunner()}
      recordingPath={recordingPath}
      onRestart={() => {
        restart = true;
      }}
      onInterruptedExit={(active) => {
        if (!args.session && args.remote === undefined) interruptedExit = { active };
      }}
      startDaemon={() => {
        // A remote daemon is not ours to start: the ssh tunnel brings it back.
        if (args.remote !== undefined) return;
        const cmd = process.env.SNOWPEA_DAEMON_CMD;
        if (cmd) {
          const parts = cmd.split(" ");
          const child = spawn(parts[0], parts.slice(1), { detached: true, stdio: "ignore" });
          child.unref();
        } else {
          const child = spawn("snowpea", ["daemon", "start"], { detached: true, stdio: "ignore" });
          child.on("error", () => {
            const fallback = spawn("python3", ["-m", "snowpea_core", "--port", "0"], { detached: true, stdio: "ignore" });
            fallback.unref();
          });
          child.unref();
        }
      }}
    />,
    // Ink's own Ctrl+C handling unmounts before the app can tear the screen
    // down; `App` handles the key itself and calls `exit()`.
    { stdout, exitOnCtrlC: false },
  );

  // A signal or an uncaught error can reach us mid-frame. Unmounting Ink from
  // inside the restore path flushes its last frame onto the alternate buffer,
  // so nothing of the UI is left behind on the main one.
  screen?.setBeforeRestore(() => instance.unmount());

  try {
    await instance.waitUntilExit();
  } finally {
    osc.clear();
    const releaseHerdr = herdr?.release();
    if (interruptedExit) {
      // Closing would discard the in-memory request history, including reasoning
      // replay, and change the prompt prefix when this session is resumed.
      if (interruptedExit.active) await client.interrupt(sessionId).catch(() => undefined);
    } else if (!args.session) {
      await client.closeSession(sessionId).catch(() => undefined);
    }
    await client.close().catch(() => undefined);
    screen?.restore();
    await releaseHerdr;
  }
  return restart ? RESTART_EXIT_CODE : 0;
}

const isDirectRun =
  typeof process.argv[1] === "string" && !process.env.SNOWPEA_TUI_NO_AUTORUN;

if (isDirectRun) {
  main().then(
    (code) => {
      process.exitCode = code;
    },
    (error: unknown) => {
      process.stderr.write(`snowpea-tui: ${String(error)}\n`);
      process.exitCode = 1;
    },
  );
}
