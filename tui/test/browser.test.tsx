/**
 * `/browser` (M90 §16): the headless browser module from the TUI — the parser,
 * the status lines, the install job's progress lines, uninstall asking first,
 * and the AppArmor step that only points at `snowpea install browser` (nothing
 * privileged is run here, and no command from a daemon answer is printed).
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import { runBrowserCommand, type BrowserDeps } from "../src/hooks/browser.js";
import {
  APPARMOR_NOTE,
  ProgressPrinter,
  browserSubCommands,
  moduleLines,
  parseBrowserCommand,
  readModuleStatus,
} from "../src/slash/browser.js";
import { fakeStdin, fakeStdout, sleep, type } from "./tty.js";

const STATUS = {
  target: "linux_x64",
  compatible: true,
  installed: { version: "154-40", sandbox: "userns" },
  latest: { version: "154-41", compatible: true },
  apparmorNeeded: false,
  instances: [{ role: "agents", state: "ready", sessions: 2 }],
};

describe("parseBrowserCommand", () => {
  it("reads the forms and refuses the rest", () => {
    expect(parseBrowserCommand("/browser")).toEqual({ kind: "status" });
    expect(parseBrowserCommand("/browser status")).toEqual({ kind: "status" });
    expect(parseBrowserCommand(" /browser install ")).toEqual({ kind: "install" });
    expect(parseBrowserCommand("/browser update")).toEqual({ kind: "update", check: false });
    expect(parseBrowserCommand("/browser update check")).toEqual({ kind: "update", check: true });
    expect(parseBrowserCommand("/browser uninstall")).toEqual({ kind: "uninstall" });
    expect(parseBrowserCommand("/browser apparmor")).toEqual({ kind: "apparmor" });
    for (const bad of ["/browser wipe", "/browser install now", "/browser update soon", "/browser status x"]) {
      expect(parseBrowserCommand(bad)?.kind, bad).toBe("invalid");
    }
    expect(parseBrowserCommand("/browserx")).toBeNull();
    expect(parseBrowserCommand("/guidelines")).toBeNull();
  });

  it("completes the sub-actions once one is being typed", () => {
    expect(browserSubCommands("/browser u").map((c) => c.name)).toEqual(["browser update", "browser uninstall"]);
    expect(browserSubCommands("/browser ")).toEqual([]);
    expect(browserSubCommands("/guidelines u")).toEqual([]);
  });
});

describe("moduleLines", () => {
  it("says what is installed, the newest and what runs", () => {
    const text = moduleLines(readModuleStatus(STATUS)!).join("\n");
    expect(text).toContain("154-40 installed (linux_x64), sandbox userns.");
    expect(text).toContain("Newest for this machine: 154-41 — /browser update installs it");
    expect(text).toContain("Running: agents browser, ready, 2 sessions");
  });

  it("says why a module cannot start, and when none is installed", () => {
    const bad = moduleLines(readModuleStatus({ ...STATUS, compatible: false, reason: "core_range" })!).join("\n");
    expect(bad).toContain("this core cannot start it");
    expect(bad).toContain("does not fit this core's version");
    expect(moduleLines(readModuleStatus({ target: "linux_x64", compatible: false, installed: null })!).join("\n")).toContain("not installed");
  });

  it("points at the terminal for the sandbox step and never prints a command", () => {
    const text = moduleLines(readModuleStatus({ ...STATUS, apparmorNeeded: true })!).join("\n");
    expect(text).toContain("snowpea install browser");
    expect(text).not.toMatch(/sudo|apparmor_parser|\btee\b/);
    expect(APPARMOR_NOTE).toContain("snowpea install browser");
    expect(APPARMOR_NOTE).not.toMatch(/sudo|apparmor_parser|\btee\b/);
  });
});

describe("ProgressPrinter", () => {
  it("prints each phase once, a download at every quarter, and the end", () => {
    const p = new ProgressPrinter();
    p.begin("j1");
    const lines: string[] = [];
    for (const event of [
      { jobId: "j1", phase: "download", done: 0, total: 100 },
      { jobId: "j1", phase: "download", done: 10, total: 100 },
      { jobId: "j1", phase: "download", done: 30, total: 100 },
      { jobId: "j1", phase: "download", done: 80, total: 100 },
      { jobId: "j1", phase: "verify" },
      { jobId: "j1", phase: "extract" },
      { jobId: "j1", phase: "switch" },
      { jobId: "j1", phase: "done", result: "installed", version: "154-41" },
    ]) {
      lines.push(...p.accept(event));
    }
    expect(lines).toEqual([
      "Browser module: downloading…",
      "  downloading 25%",
      "  downloading 75%",
      "Browser module: checking the signature and checksum…",
      "Browser module: unpacking…",
      "Browser module: switching to the new version…",
      "Browser module 154-41: installed.",
    ]);
    expect(p.active).toBe(false);
  });

  it("words a failure and ignores another job's events", () => {
    const p = new ProgressPrinter();
    p.begin("j1");
    expect(p.accept({ jobId: "other", phase: "failed", reason: "busy" })).toEqual([]);
    expect(p.accept({ jobId: "j1", phase: "failed", reason: "sha_mismatch" })).toEqual([
      "Browser module: failed — the download's checksum does not match.",
    ]);
    expect(p.accept({ jobId: "j1", phase: "download" })).toEqual([]);
  });

  it("prints nothing for a job it did not start", () => {
    expect(new ProgressPrinter().accept({ jobId: "x", phase: "done" })).toEqual([]);
  });
});

function deps(over: Partial<BrowserDeps> & { handlers?: Record<string, any> } = {}) {
  const calls: Array<{ method: string; params: any }> = [];
  const notes: string[] = [];
  const toasts: string[] = [];
  const handlers: Record<string, any> = {
    "browser.module.status": STATUS,
    "browser.module.install": { started: true, jobId: "j1", version: "154-41" },
    "browser.module.update": { started: true, jobId: "j2", version: "154-41" },
    "browser.module.uninstall": { removed: ["154-40"] },
    "jarvis.browser.status": { state: "stopped", provider: "snowpea" },
    "settings.get": { settings: { browser: { provider: "snowpea" } } },
    ...over.handlers,
  };
  const progress = new ProgressPrinter();
  const value: BrowserDeps = {
    call: async (method, params) => {
      calls.push({ method, params });
      const answer = handlers[method];
      if (answer instanceof Error) throw answer;
      return answer;
    },
    capabilities: ["browserModule", "jarvisBrowser", "agentBrowserDefault"],
    note: (text) => notes.push(text),
    toast: (text) => toasts.push(text),
    progress,
    confirm: async () => true,
    ...over,
  };
  return { value, calls, notes, toasts, progress };
}

describe("runBrowserCommand", () => {
  it("status prints the module, Jarvis's browser and the agents' provider", async () => {
    const env = deps();
    await runBrowserCommand({ kind: "status" }, env.value);
    expect(env.calls.map((c) => c.method)).toEqual(["browser.module.status", "jarvis.browser.status", "settings.get"]);
    expect(env.notes[0]).toContain("154-40 installed");
    expect(env.notes[0]).toContain("Jarvis's browser: stopped, on snowpea.");
    expect(env.notes[0]).toContain("Agents' browser: snowpea browser");
  });

  it("asks only for what the daemon has", async () => {
    const env = deps({ capabilities: ["browserModule"] });
    await runBrowserCommand({ kind: "status" }, env.value);
    expect(env.calls.map((c) => c.method)).toEqual(["browser.module.status"]);
  });

  it("says so on a daemon without the capability and calls nothing", async () => {
    const env = deps({ capabilities: [] });
    for (const kind of ["status", "install", "uninstall", "apparmor"] as const) {
      await runBrowserCommand({ kind } as any, env.value);
    }
    expect(env.calls).toEqual([]);
    expect(env.notes.every((n) => n.includes("newer snowpea core"))).toBe(true);
  });

  it("install starts the job and hands its id to the printer", async () => {
    const env = deps();
    await runBrowserCommand({ kind: "install" }, env.value);
    expect(env.calls).toEqual([{ method: "browser.module.install", params: {} }]);
    expect(env.progress.active).toBe(true);
    expect(env.progress.accept({ jobId: "j1", phase: "done", result: "installed" })).toEqual(["Browser module: installed."]);
  });

  it("update check only asks and reports", async () => {
    const env = deps({ handlers: { "browser.module.update": { started: false, available: true, version: "154-41" } } });
    await runBrowserCommand({ kind: "update", check: true }, env.value);
    expect(env.calls[0]).toEqual({ method: "browser.module.update", params: { check: true } });
    expect(env.notes[0]).toContain("A newer browser module is available (154-41)");
    expect(env.progress.active).toBe(false);
  });

  it("says why nothing started", async () => {
    const env = deps({ handlers: { "browser.module.update": { started: false, reason: "current" } } });
    await runBrowserCommand({ kind: "update", check: false }, env.value);
    expect(env.notes[0]).toContain("already the newest module");
  });

  it("uninstall asks first and removes only on a yes", async () => {
    const no = deps({ confirm: async () => false });
    await runBrowserCommand({ kind: "uninstall" }, no.value);
    expect(no.calls).toEqual([]);
    expect(no.toasts[0]).toContain("not removed");

    const yes = deps();
    await runBrowserCommand({ kind: "uninstall" }, yes.value);
    expect(yes.calls.map((c) => c.method)).toEqual(["browser.module.uninstall"]);
    expect(yes.notes[0]).toContain("Profiles are kept");
  });

  it("uninstall without a way to ask removes nothing", async () => {
    const env = deps({ confirm: undefined });
    await runBrowserCommand({ kind: "uninstall" }, env.value);
    expect(env.calls).toEqual([]);
    expect(env.notes[0]).toContain("nothing was removed");
  });

  it("words a busy refusal and any other error", async () => {
    const busy = Object.assign(new Error("busy"), { data: { code: "browser_module_busy" } });
    const env = deps({ handlers: { "browser.module.uninstall": busy } });
    await runBrowserCommand({ kind: "uninstall" }, env.value);
    expect(env.notes[0]).toContain("a browser is running");
    const other = deps({ handlers: { "browser.module.install": new Error("only on the computer that runs snowpea") } });
    await runBrowserCommand({ kind: "install" }, other.value);
    expect(other.notes[0]).toContain("only on the computer that runs snowpea");
  });

  it("apparmor explains and never calls browser.module.apparmor", async () => {
    const env = deps();
    await runBrowserCommand({ kind: "apparmor" }, env.value);
    expect(env.calls).toEqual([]);
    expect(env.notes[0]).toBe(APPARMOR_NOTE);
  });

  it("an invalid command prints the usage", async () => {
    const env = deps();
    await runBrowserCommand({ kind: "invalid", usage: "x" }, env.value);
    expect(env.notes[0]).toContain("usage: /browser");
    expect(env.calls).toEqual([]);
  });
});

function fakeClient(capabilities: string[], overrides: Record<string, any> = {}) {
  let listeners: any;
  const calls: Array<{ method: string; params: any }> = [];
  return {
    calls,
    listeners: () => listeners,
    getStatus: () => "connected",
    serverCapabilities: () => capabilities,
    setListeners: (given: any) => {
      listeners = given;
    },
    onApprovalRequest: () => undefined,
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.1.9", latest: "0.1.9" }),
    call: async (method: string, params: any) => {
      calls.push({ method, params });
      if (method === "command.list") return { commands: [] };
      if (method in overrides) return overrides[method];
      return {};
    },
    prompt: async () => ({ turnId: "t-1" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" }),
  };
}

async function open(client: ReturnType<typeof fakeClient>) {
  const stdin = fakeStdin();
  const stdout = fakeStdout(120, 30);
  const instance = render(<App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" />, {
    stdin,
    stdout: stdout.stream,
    exitOnCtrlC: false,
    patchConsole: false,
  });
  await sleep(300);
  return { stdin, stdout, instance };
}

describe("/browser in the app", () => {
  it("prints the status through browser.module.status and is never sent as a prompt", async () => {
    const client = fakeClient(["browserModule"], { "browser.module.status": STATUS });
    const { stdin, stdout, instance } = await open(client);
    await type(stdin, "/browser ", 8);
    stdin.write("\r");
    await sleep(500);
    const text = stdout.text();
    instance.unmount();
    expect(client.calls.map((c) => c.method)).toContain("browser.module.status");
    expect(client.calls.map((c) => c.method)).not.toContain("command.run");
    expect(text).toContain("154-40 installed");
  });

  it("an install's progress events print as lines", async () => {
    const client = fakeClient(["browserModule"], { "browser.module.install": { started: true, jobId: "j9", version: "154-41" } });
    const { stdin, stdout, instance } = await open(client);
    await type(stdin, "/browser install ", 8);
    stdin.write("\r");
    await sleep(400);
    client.listeners().onBrowserModuleProgress({ jobId: "j9", phase: "verify" });
    client.listeners().onBrowserModuleProgress({ jobId: "j9", phase: "done", result: "installed", version: "154-41" });
    await sleep(300);
    const text = stdout.text();
    instance.unmount();
    expect(text).toContain("checking the signature and checksum");
    expect(text).toContain("Browser module 154-41: installed.");
  });

  it("offers /browser only with the capability", async () => {
    const without = fakeClient([]);
    const a = await open(without);
    await type(a.stdin, "/brow", 8);
    await sleep(200);
    const hidden = !a.stdout.text().includes("headless snowpea browser");
    a.instance.unmount();
    expect(hidden).toBe(true);

    const withIt = fakeClient(["browserModule"]);
    const b = await open(withIt);
    await type(b.stdin, "/brow", 8);
    await sleep(200);
    const shown = b.stdout.text().includes("headless snowpea browser");
    b.instance.unmount();
    expect(shown).toBe(true);
  });
});
