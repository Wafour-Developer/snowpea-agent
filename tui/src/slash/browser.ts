/**
 * `/browser`: the headless browser module (M90 §16, capability `browserModule`).
 * Pure parts: the parser, completions, the readers of what the daemon answers,
 * the lines `/browser status` prints and the progress lines of an install job.
 *
 *   /browser | /browser status      what is installed, the newest, what runs
 *   /browser install                 install the newest compatible module
 *   /browser update [check]          update (check: only say whether one exists)
 *   /browser uninstall               delete the module (profiles are kept)
 *   /browser apparmor                 the sandbox permission: how to give it
 *
 * The AppArmor root step is never run or built here, and no command from a
 * daemon answer is printed for the person to paste: the terminal's own
 * `snowpea install browser` builds the profile and the commands itself, shows
 * them and asks first.
 */

import type { CommandInfo } from "../rpc/sdk.js";

export const BROWSER_CAPABILITY = "browserModule";
export const JARVIS_BROWSER_CAPABILITY = "jarvisBrowser";
export const AGENT_BROWSER_CAPABILITY = "agentBrowserDefault";

export type BrowserCommand =
  | { kind: "status" }
  | { kind: "install" }
  | { kind: "update"; check: boolean }
  | { kind: "uninstall" }
  | { kind: "apparmor" }
  | { kind: "login"; action: "list" | "code" | "done" | "cancel"; ref: string | null }
  | { kind: "invalid"; usage: string };

export const BROWSER_USAGE =
  "/browser [status | install | update [check] | uninstall | apparmor | login [code|done|cancel <n>]]";
export const LOGIN_CAPABILITY = "browserLoginHandoff";

export const BROWSER_SUMMARY =
  "The headless snowpea browser: /browser status, install, update, uninstall, apparmor.";

export const BROWSER_ACTIONS: ReadonlyArray<{ action: string; summary: string }> = [
  { action: "status", summary: "What is installed, the newest module, what is running." },
  { action: "install", summary: "Install the newest compatible browser module." },
  { action: "update", summary: "Update the browser module (update check only reports)." },
  { action: "uninstall", summary: "Delete the browser module (profiles are kept)." },
  { action: "apparmor", summary: "How to give the module its sandbox on Linux." },
  { action: "login", summary: "Steps a browser waits on you for: login code, done, cancel." },
];

/** `null` when the line is not a `/browser` command. */
export function parseBrowserCommand(line: string): BrowserCommand | null {
  const match = /^\/browser(?:\s+([\s\S]*))?$/.exec(line.trim());
  if (!match) return null;
  const words = (match[1] ?? "").trim().split(/\s+/).filter((word) => word !== "");
  const [action, ...rest] = words;
  if (action === undefined || action === "status") {
    return rest.length === 0 ? { kind: "status" } : { kind: "invalid", usage: BROWSER_USAGE };
  }
  if (action === "install" && rest.length === 0) return { kind: "install" };
  if (action === "uninstall" && rest.length === 0) return { kind: "uninstall" };
  if (action === "apparmor" && rest.length === 0) return { kind: "apparmor" };
  if (action === "login") {
    if (rest.length === 0 || (rest.length === 1 && rest[0] === "list")) return { kind: "login", action: "list", ref: null };
    const [sub, ref, ...more] = rest;
    if ((sub === "code" || sub === "done" || sub === "cancel") && ref !== undefined && more.length === 0) {
      return { kind: "login", action: sub, ref };
    }
  }
  if (action === "update") {
    if (rest.length === 0) return { kind: "update", check: false };
    if (rest.length === 1 && rest[0] === "check") return { kind: "update", check: true };
  }
  return { kind: "invalid", usage: BROWSER_USAGE };
}

export function browserSubCommands(draft: string): CommandInfo[] {
  const match = /^\/browser(?:\s+([^\s]*))?$/.exec(draft);
  if (!match) return [];
  const typed = match[1] ?? "";
  // `/browser ` with nothing after it is the bare command, ready to run on Enter.
  if (typed === "" && /\s$/.test(draft)) return [];
  return BROWSER_ACTIONS.filter((entry) => entry.action.startsWith(typed)).map((entry) => ({
    name: `browser ${entry.action}`,
    summary: entry.summary,
    source: "tui",
  }));
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

/** What `browser.module.status` answers, as far as this surface reads it. */
export interface ModuleStatus {
  target: string;
  compatible: boolean;
  reason: string | null;
  installed: { version: string; sandbox: string | null } | null;
  latest: { version: string; compatible: boolean } | null;
  pending: string | null;
  previous: string | null;
  apparmorNeeded: boolean;
  instances: { role: string; state: string; sessions: number }[];
}

export function readModuleStatus(raw: unknown): ModuleStatus | null {
  const value = record(raw);
  if (typeof value.target !== "string") return null;
  const installed = record(value.installed);
  const latest = record(value.latest);
  return {
    target: value.target,
    compatible: value.compatible === true,
    reason: text(value.reason),
    installed: typeof installed.version === "string" ? { version: installed.version, sandbox: text(installed.sandbox) } : null,
    latest: typeof latest.version === "string" ? { version: latest.version, compatible: latest.compatible === true } : null,
    pending: text(value.pending),
    previous: text(value.previous),
    apparmorNeeded: value.apparmorNeeded === true,
    instances: (Array.isArray(value.instances) ? value.instances : []).map((row) => {
      const r = record(row);
      return { role: text(r.role) ?? "agents", state: text(r.state) ?? "unknown", sessions: typeof r.sessions === "number" ? r.sessions : 0 };
    }),
  };
}

const REASONS: Record<string, string> = {
  not_installed: "no module is installed",
  core_range: "the module does not fit this core's version",
  protocol: "the module speaks another protocol version",
  missing: "the module's program is missing",
  sandbox_none: "the module has no sandbox here",
};

/** The lines `/browser status` prints for the module. */
export function moduleLines(status: ModuleStatus): string[] {
  const lines: string[] = [];
  if (!status.installed) {
    lines.push(`Browser module: not installed (${status.target}). /browser install installs the newest.`);
  } else {
    let line = `Browser module: ${status.installed.version} installed (${status.target})`;
    if (status.installed.sandbox) line += `, sandbox ${status.installed.sandbox}`;
    lines.push(line + (status.compatible ? "." : " — this core cannot start it."));
    if (!status.compatible) lines.push(`  Why: ${REASONS[status.reason ?? ""] ?? status.reason ?? "unknown"}.`);
  }
  if (status.latest) {
    const newer = status.installed && status.installed.version !== status.latest.version;
    lines.push(
      `  Newest for this machine: ${status.latest.version}` +
        (!status.latest.compatible ? " (does not fit this core)" : newer ? " — /browser update installs it" : ""),
    );
  }
  if (status.pending) lines.push(`  Version ${status.pending} is ready and switches when no browser is running.`);
  if (status.previous) lines.push(`  Previous version kept: ${status.previous}`);
  for (const row of status.instances) {
    lines.push(`  Running: ${row.role} browser, ${row.state}${row.sessions > 0 ? `, ${row.sessions} session${row.sessions === 1 ? "" : "s"}` : ""}`);
  }
  if (status.apparmorNeeded && status.installed) lines.push(`  The sandbox needs your permission once: ${APPARMOR_HINT}`);
  return lines;
}

/** What to do about AppArmor: the CLI builds the root step itself and asks first. */
export const APPARMOR_HINT = "run `snowpea install browser` in a terminal (/browser apparmor says more).";

export const APPARMOR_NOTE = [
  "On this machine AppArmor does not let the browser module make the sandbox it needs.",
  "One administrator step gives only the module's own `chrome` program that permission.",
  "snowpea does not run it from here, and does not print commands from the daemon for you to paste.",
  "Run this in a terminal on this computer:",
  "  snowpea install browser",
  "It builds the profile and the commands itself, shows you exactly what will run, and asks before it does.",
  "Afterwards, /browser install checks the sandbox again.",
].join("\n");

/** One line for Jarvis's browser (`jarvis.browser.status`) and the agents' provider. */
export function jarvisBrowserLine(raw: unknown): string | null {
  const value = record(raw);
  const state = text(value.state);
  if (!state) return null;
  const provider = text(value.provider) ?? "none";
  const reason = text(value.reason);
  return `Jarvis's browser: ${state}, on ${provider === "none" ? "nothing usable" : provider}${reason ? ` (${reason})` : ""}.`;
}

export function agentBrowserLine(settings: unknown): string {
  const browser = record(record(settings).browser);
  const provider = text(browser.provider) ?? "snowpea";
  return `Agents' browser: ${provider === "snowpea" ? "snowpea browser (module, else Chromium)" : provider}.`;
}

const FAILURES: Record<string, string> = {
  feed_unreachable: "the update feed could not be reached",
  feed_invalid: "the update feed is not valid",
  feed_expired: "the update feed has expired",
  bad_signature: "the feed's signature does not match",
  no_module: "no module is published for this machine",
  incompatible: "the newest module does not fit this core",
  download_failed: "the download failed",
  size_mismatch: "the download has the wrong size",
  sha_mismatch: "the download's checksum does not match",
  unsafe_archive: "the archive was refused as unsafe",
  unsupported_archive: "the archive format is not supported",
  bad_module: "the module is not valid",
  bad_signature_os: "the operating system does not trust the module's signature",
  smoke_failed: "the module did not start",
  exists: "that version is already there",
  unsafe_path: "a folder on the way is a link or not a folder",
  busy: "another install or a running browser is in the way",
  not_installed: "no module is installed",
};

const RESULTS: Record<string, string> = {
  installed: "installed",
  pending_restart_of_browser: "installed; it switches when no browser is running",
  staged: "ready; it switches at the next daemon start",
  already: "already installed",
  current: "already the newest",
};

/**
 * Turns `browser.module.progress` events of one job into status lines: each new
 * phase once, a download at every 25 %, and the end. Events of any other job
 * are not this command's and print nothing.
 */
export class ProgressPrinter {
  private job: string | null = null;
  private phase: string | null = null;
  private step = -1;

  begin(jobId: string): void {
    this.job = jobId;
    this.phase = null;
    this.step = -1;
  }

  get active(): boolean {
    return this.job !== null;
  }

  /** The lines to print for one event, or none. */
  accept(raw: unknown): string[] {
    const value = record(raw);
    if (this.job === null || value.jobId !== this.job || typeof value.phase !== "string") return [];
    const phase = value.phase;
    const version = text(value.version);
    if (phase === "done") {
      this.job = null;
      const result = text(value.result) ?? "installed";
      return [`Browser module${version ? ` ${version}` : ""}: ${RESULTS[result] ?? result}.`];
    }
    if (phase === "failed") {
      this.job = null;
      const reason = text(value.reason);
      const detail = (reason && FAILURES[reason]) ?? text(value.error) ?? reason ?? "unknown";
      return [`Browser module: failed — ${detail}.`];
    }
    const lines: string[] = [];
    if (phase !== this.phase) {
      this.phase = phase;
      this.step = -1;
      lines.push(`Browser module: ${PHASE_WORDS[phase] ?? phase}…`);
    }
    if (phase === "download" && typeof value.done === "number" && typeof value.total === "number" && value.total > 0) {
      const step = Math.floor((Math.min(value.done, value.total) / value.total) * 4);
      if (step > this.step && step > 0 && step < 4) {
        this.step = step;
        lines.push(`  downloading ${step * 25}%`);
      }
    }
    return lines;
  }
}

const PHASE_WORDS: Record<string, string> = {
  download: "downloading",
  verify: "checking the signature and checksum",
  extract: "unpacking",
  switch: "switching to the new version",
};
