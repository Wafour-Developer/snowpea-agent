/**
 * `/jarvis logins` (M90 §9.6, capability `jarvisVault`): list and revoke the
 * logins Jarvis may fill in. A password or a code is never typed here: codes go
 * through the login-step card (`/browser login code`).
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it } from "vitest";

import { App } from "../src/app.js";
import { runLoginsCommand, type VaultDeps } from "../src/hooks/vaultLogins.js";
import { ADD_NOTE, loginsSubCommands, parseLoginsCommand, readVault, vaultLines } from "../src/slash/vaultLogins.js";
import { fakeStdin, fakeStdout, sleep, type } from "./tty.js";

const CRED = { id: "cred-1", handle: "github-com", label: "GitHub", origins: ["https://github.com"], userHint: "ab***@gmail.com", state: "suspect", confirmEachUse: true, failures: 2 };
const LIST = {
  credentials: [CRED, { ...CRED, id: "cred-2", handle: "gone", state: "revoked" }],
  enabled: true,
  keySource: "file",
  warning: null,
};

describe("parseLoginsCommand", () => {
  it("reads list, revoke and add, and nothing else (a code is not entered here)", () => {
    expect(parseLoginsCommand("/jarvis logins")).toEqual({ kind: "list" });
    expect(parseLoginsCommand("/jarvis logins list")).toEqual({ kind: "list" });
    expect(parseLoginsCommand("/jarvis logins revoke 1")).toEqual({ kind: "revoke", ref: "1", logout: false });
    expect(parseLoginsCommand("/jarvis logins revoke github-com logout")).toEqual({ kind: "revoke", ref: "github-com", logout: true });
    expect(parseLoginsCommand("/jarvis logins code 1")?.kind).toBe("invalid");
    expect(parseLoginsCommand("/jarvis logins add")).toEqual({ kind: "add" });
    expect(parseLoginsCommand("/jarvis logins wipe")?.kind).toBe("invalid");
    expect(parseLoginsCommand("/jarvis logins code 1 482913")?.kind).toBe("invalid");
    expect(parseLoginsCommand("/jarvis logins add hunter2")?.kind).toBe("invalid");
    expect(parseLoginsCommand("/jarvis status")).toBeNull();
    expect(parseLoginsCommand("/jarvis")).toBeNull();
  });

  it("completes the word", () => {
    expect(loginsSubCommands("/jarvis log").map((c) => c.name)).toEqual(["jarvis logins"]);
    expect(loginsSubCommands("/jarvis st")).toEqual([]);
  });
});

describe("lines", () => {
  it("shows a masked hint, sites and state, skips a revoked login, warns about a key file", () => {
    const text = vaultLines(readVault(LIST)!);
    expect(text).toContain("1. GitHub (github-com) ab***@gmail.com — https://github.com [suspect, asks each time, 2 wrong password(s)]");
    expect(text).not.toContain("gone");
    expect(text).toContain("Warning: the vault's key is a file");
    expect(text).not.toContain("Code wanted");
  });
});

function deps(over: Partial<VaultDeps> & { answers?: Record<string, any> } = {}) {
  const calls: Array<{ method: string; params: any }> = [];
  const notes: string[] = [];
  const toasts: string[] = [];
  const answers: Record<string, any> = {
    "jarvis.vault.list": LIST,
    "jarvis.vault.revoke": { credential: CRED },
    ...over.answers,
  };
  const value: VaultDeps = {
    call: async (method, params) => {
      calls.push({ method, params });
      const a = answers[method];
      if (a instanceof Error) throw a;
      return a;
    },
    capabilities: ["jarvisVault"],
    note: (t) => notes.push(t),
    toast: (t) => toasts.push(t),
    confirm: async () => true,
    ...over,
  };
  return { value, calls, notes, toasts };
}

describe("runLoginsCommand", () => {
  it("lists", async () => {
    const env = deps();
    await runLoginsCommand({ kind: "list" }, env.value);
    expect(env.calls.map((c) => c.method)).toEqual(["jarvis.vault.list"]);
    expect(env.notes[0]).toContain("GitHub");
  });

  it("revokes only after a yes, by number or handle", async () => {
    const no = deps({ confirm: async () => false });
    await runLoginsCommand({ kind: "revoke", ref: "1", logout: false }, no.value);
    expect(no.calls.map((c) => c.method)).toEqual(["jarvis.vault.list"]);
    const yes = deps();
    await runLoginsCommand({ kind: "revoke", ref: "github-com", logout: true }, yes.value);
    expect(yes.calls.at(-1)).toEqual({ method: "jarvis.vault.revoke", params: { id: "cred-1", logout: true } });
    expect(yes.notes[0]).toContain("removed");
    const nobody = deps();
    await runLoginsCommand({ kind: "revoke", ref: "9", logout: false }, nobody.value);
    expect(nobody.calls.map((c) => c.method)).toEqual(["jarvis.vault.list"]);
    expect(nobody.notes[0]).toContain("no saved login");
  });

  it("add points at the desktop app and calls nothing", async () => {
    const env = deps();
    await runLoginsCommand({ kind: "add" }, env.value);
    expect(env.calls).toEqual([]);
    expect(env.notes[0]).toBe(ADD_NOTE);
  });

  it("a refused revoke is worded by its code only, never by the daemon's text", async () => {
    const locked = Object.assign(new Error("could not remove ab***@gmail.com"), { data: { code: "terminal_locked" } });
    const env = deps({ answers: { "jarvis.vault.revoke": locked } });
    await runLoginsCommand({ kind: "revoke", ref: "1", logout: false }, env.value);
    expect(env.notes.at(-1)).toContain("unlock");
    expect(JSON.stringify(env.notes)).not.toContain("could not remove");
  });

  it("is gated on the capability", async () => {
    const env = deps({ capabilities: [] });
    await runLoginsCommand({ kind: "list" }, env.value);
    expect(env.calls).toEqual([]);
    expect(env.notes[0]).toContain("newer snowpea core");
  });
});

function fakeClient(overrides: Record<string, any> = {}) {
  let listeners: any;
  const calls: Array<{ method: string; params: any }> = [];
  return {
    calls,
    listeners: () => listeners,
    getStatus: () => "connected",
    serverCapabilities: () => ["jarvisVault", "jarvis"],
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

describe("/jarvis logins in the app", () => {
  it("reaches the vault, not the Jarvis screens", async () => {
    const client = fakeClient({ "jarvis.vault.list": LIST });
    const { stdin, stdout, instance } = await open(client);
    await type(stdin, "/jarvis logins ", 8);
    stdin.write("\r");
    await sleep(500);
    const text = stdout.text();
    instance.unmount();
    expect(client.calls.map((c) => c.method)).toContain("jarvis.vault.list");
    expect(client.calls.map((c) => c.method)).not.toContain("command.run");
    expect(text).toContain("ab***@gmail.com");
  });
});
