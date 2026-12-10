/**
 * Proposal cards and `/jarvis setup` / `/jarvis briefing` through the real
 * App with a fake daemon (M90 WP9). The request shape is `docs/protocol.md`'s
 * `approval.request` with `proposal`.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env["FORCE_COLOR"] = "1";
});

import { App } from "../src/app.js";
import { fakeStdin, fakeStdout, screen, sleep, type } from "./tty.js";

function fakeClient(caps: string[], answers: Record<string, any> = {}, queued: any[] = []) {
  let listeners: any = {};
  const calls: Array<{ method: string; params: any }> = [];
  const client: any = {
    calls,
    getStatus: () => "connected",
    serverCapabilities: () => caps,
    setListeners: (next: any) => {
      listeners = next;
    },
    onApprovalRequest: (handler: any) => {
      client.ask = handler;
    },
    onQuestionRequest: (handler: any) => {
      client.askQuestion = handler;
    },
    listApprovals: async () => ({ requests: queued }),
    checkUpdate: async () => ({ available: false, current: "0.2.111", latest: "0.2.111" }),
    prompt: async () => ({ turnId: "t" }),
    interrupt: async () => undefined,
    setMode: async () => ({ mode: "accept" }),
    respondApproval: async (requestId: string, decision: string, scope: string, reason: string | undefined, proposal: any) => {
      calls.push({ method: "approval.respond", params: { requestId, decision, scope, reason, ...proposal } });
      return {};
    },
    respondQuestion: async () => undefined,
    call: async (method: string, params: any = {}) => {
      calls.push({ method, params });
      if (answers[method]) return answers[method](params);
      switch (method) {
        case "command.list":
          return { commands: [] };
        case "session.list":
          return { sessions: [] };
        case "question.list":
          return { requests: [] };
        default:
          return {};
      }
    },
    fire: (name: string, payload: unknown) => listeners[name]?.(payload),
  };
  return client;
}

async function mount(client: any, columns = 100, rows = 36) {
  const stdin = fakeStdin();
  const stdout = fakeStdout(columns, rows);
  const instance = render(<App client={client} sessionId="s-1" mode="accept" workdir="/tmp/project" />, {
    stdin,
    stdout: stdout.stream,
    exitOnCtrlC: false,
    patchConsole: false,
  });
  await sleep(200);
  const view = () => screen(stdout.text(), rows).join("\n");
  return { stdin, view, done: () => { instance.unmount(); stdin.end(); } };
}

const proposalRequest = (overrides: Record<string, unknown> = {}) => ({
  requestId: "r-prop-1",
  sessionId: "s-1",
  tool: "proposal",
  personOnly: true,
  args: {},
  proposal: {
    id: "pp-1",
    kind: "project_expose",
    title: "Show these projects to Jarvis?",
    lines: ["Jarvis would see their sessions."],
    note: "for the morning briefing",
    options: [
      { label: "alpha", detail: "/w/alpha", picked: true },
      { label: "beta", picked: false },
    ],
    actions: [
      { id: "confirm", label: "Show them", personOnly: true },
      { id: "later", label: "Later", personOnly: false },
      { id: "decline", label: "No", personOnly: false },
    ],
    localOnly: false,
    locale: "en",
    expiresAt: new Date(Date.now() + 3_600_000).toISOString(),
    ...overrides,
  },
});

describe("a proposal card in the approval prompt", () => {
  it("draws the title, facts, quoted note and picker; Space toggles and c confirms the picked rows", async () => {
    const client = fakeClient(["jarvis", "jarvisProposals"]);
    const app = await mount(client);
    void client.ask(proposalRequest());
    await sleep(300);
    const view = app.view();
    expect(view).toContain("Show these projects to Jarvis?");
    expect(view).toContain("Jarvis would see their sessions.");
    expect(view).toContain("Jarvis says: “for the morning briefing”");
    expect(view).toContain("[x] alpha");
    expect(view).toContain("[ ] beta");
    expect(view).toContain("expires in");

    // Move to beta and pick it too, then confirm.
    app.stdin.write("\x1b[B");
    await sleep(80);
    app.stdin.write(" ");
    await sleep(80);
    expect(app.view()).toContain("[x] beta");
    app.stdin.write("c");
    await sleep(300);
    const sent = client.calls.find((c: any) => c.method === "approval.respond");
    expect(sent.params).toMatchObject({ requestId: "r-prop-1", decision: "allow", scope: "once", choices: [0, 1] });
    expect(sent.params.action ?? undefined).toBeUndefined();
    expect(app.view()).not.toContain("Show these projects to Jarvis?");
    app.done();
  });

  it("l is a later (deny with action later), d a plain decline, and Enter grants nothing", async () => {
    const client = fakeClient(["jarvis", "jarvisProposals"]);
    const app = await mount(client);
    void client.ask(proposalRequest());
    await sleep(300);
    app.stdin.write("\r");
    await sleep(200);
    expect(client.calls.some((c: any) => c.method === "approval.respond")).toBe(false);
    app.stdin.write("l");
    await sleep(300);
    const later = client.calls.find((c: any) => c.method === "approval.respond");
    expect(later.params).toMatchObject({ decision: "deny", action: "later" });
    expect(later.params.reason ?? undefined).toBeUndefined();

    void client.ask({ ...proposalRequest(), requestId: "r-prop-2" });
    await sleep(300);
    app.stdin.write("d");
    await sleep(300);
    const declined = client.calls.filter((c: any) => c.method === "approval.respond")[1];
    expect(declined.params).toMatchObject({ requestId: "r-prop-2", decision: "deny" });
    expect(declined.params.action ?? undefined).toBeUndefined();
    app.done();
  });

  it("a confirm with every row unpicked is not sent", async () => {
    const client = fakeClient(["jarvis", "jarvisProposals"]);
    const app = await mount(client);
    void client.ask(proposalRequest());
    await sleep(300);
    app.stdin.write(" "); // untick alpha
    await sleep(80);
    app.stdin.write("c");
    await sleep(250);
    expect(client.calls.some((c: any) => c.method === "approval.respond")).toBe(false);
    expect(app.view()).toContain("pick at least one row");
    app.done();
  });

  it("a Google connect card names the secure link and says it finishes at this PC", async () => {
    const client = fakeClient(["jarvis", "jarvisProposals"]);
    const app = await mount(client);
    void client.ask(
      proposalRequest({
        kind: "preset_connect",
        title: "Connect Google?",
        options: null,
        localOnly: true,
        actions: [
          { id: "open_window", label: "Open settings", personOnly: true },
          { id: "later", label: "Later", personOnly: false },
          { id: "decline", label: "No", personOnly: false },
        ],
        secureLink: { kind: "settings", deepLink: "snowpea://settings/jarvis/connect/google", webPath: "/web/#/settings/jarvis/connect/google", localOnly: true },
      }),
    );
    await sleep(300);
    const view = app.view();
    expect(view).toContain("snowpea://settings/jarvis/connect/google");
    expect(view).toContain("Finish this at this PC");
    app.stdin.write("o");
    await sleep(300);
    const sent = client.calls.find((c: any) => c.method === "approval.respond");
    expect(sent.params).toMatchObject({ decision: "allow", action: "open_window" });
    expect(sent.params.choices ?? undefined).toBeUndefined();
    app.done();
  });

  it("an unknown kind still gets a card that confirms or declines", async () => {
    const client = fakeClient(["jarvis"]);
    const app = await mount(client);
    void client.ask({ ...proposalRequest({ kind: "from_the_future", title: "New thing", options: null, actions: [] }) });
    await sleep(300);
    expect(app.view()).toContain("New thing");
    app.stdin.write("c");
    await sleep(300);
    expect(client.calls.find((c: any) => c.method === "approval.respond").params).toMatchObject({ decision: "allow" });
    app.done();
  });
});

describe("a proposal waiting in the shared queue", () => {
  it("is drawn as a card once nothing else holds the prompt, and answered through approval.respond", async () => {
    // Core raises a proposal unattended: no interactive approval.request, only the shared queue.
    const client = fakeClient(["jarvis", "jarvisProposals"], {}, [proposalRequest()]);
    const app = await mount(client);
    await sleep(300);
    const view = app.view();
    expect(view).toContain("Show these projects to Jarvis?");
    expect(view).not.toContain("Unattended approvals");
    app.stdin.write("c");
    await sleep(300);
    const sent = client.calls.find((c: any) => c.method === "approval.respond");
    expect(sent.params).toMatchObject({ requestId: "r-prop-1", decision: "allow", choices: [0] });
    app.done();
  });

  it("raised in Jarvis's own session, it does not take an ordinary session's prompt: one line points to Ctrl+W", async () => {
    // The owner's report: a project_expose proposal from Jarvis's session was drawn over
    // the input of every ordinary session, so the same consent question kept coming up.
    const client = fakeClient(["jarvis", "jarvisProposals"], {}, [{ ...proposalRequest(), sessionId: "s-jarvis" }]);
    const app = await mount(client);
    await sleep(300);
    const view = app.view();
    expect(view).not.toContain("Show these projects to Jarvis?");
    expect(view).not.toContain("Unattended approvals");
    expect(view).toContain("Jarvis has a proposal waiting for you");
    app.stdin.write("c");
    await sleep(300);
    expect(client.calls.some((c: any) => c.method === "approval.respond")).toBe(false);
    app.done();
  });

  it("a login the person typed in this chat (credential_confirm) still follows them here", async () => {
    const request = proposalRequest({ kind: "credential_confirm", title: "Save this login for https://example.com?", options: null });
    const client = fakeClient(["jarvis", "jarvisProposals"], {}, [{ ...request, sessionId: "s-jarvis" }]);
    const app = await mount(client);
    await sleep(300);
    expect(app.view()).toContain("Save this login for https://example.com?");
    expect(app.view()).not.toContain("Jarvis has a proposal waiting");
    app.done();
  });
});

describe("/jarvis setup and /jarvis briefing", () => {
  const submit = async (app: { stdin: any }, text: string) => {
    await type(app.stdin, `${text} `, 8);
    app.stdin.write("\r");
    await sleep(350);
  };

  it("/jarvis setup restarts onboarding and /jarvis setup status only reads it", async () => {
    const state = { steps: { projects: { state: "done" }, google: { state: "pending" } }, next: "google" };
    const client = fakeClient(["jarvis", "jarvisOnboarding"], {
      "jarvis.onboarding.restart": () => state,
      "jarvis.onboarding.get": () => state,
    });
    const app = await mount(client);
    await submit(app, "/jarvis setup");
    expect(client.calls.some((c: any) => c.method === "jarvis.onboarding.restart")).toBe(true);
    expect(app.view()).toContain("Setup restarted");
    expect(app.view()).toContain("[ ] google");
    await submit(app, "/jarvis setup status");
    expect(client.calls.filter((c: any) => c.method === "jarvis.onboarding.get")).toHaveLength(1);
    expect(client.calls.filter((c: any) => c.method === "jarvis.onboarding.restart")).toHaveLength(1);
    app.done();
  });

  it("an older core without the capability gets one line and no call", async () => {
    const client = fakeClient(["jarvis"]);
    const app = await mount(client);
    await submit(app, "/jarvis setup");
    await submit(app, "/jarvis briefing");
    expect(client.calls.some((c: any) => c.method.startsWith("jarvis.onboarding") || c.method === "jarvis.briefing.get")).toBe(false);
    expect(app.view()).toContain("Jarvis setup needs a newer core");
    expect(app.view()).toContain("Per-project briefings needs a newer core");
    app.done();
  });

  it("/jarvis briefing shows the project entries", async () => {
    const client = fakeClient(["jarvis", "jarvisProjectBriefings"], {
      "jarvis.briefing.get": () => ({
        enabled: true,
        schedule: "0 8 * * *",
        projects: [{ project: "/w/alpha", name: "alpha", enabled: true, exposed: true, schedule: "30 9 * * 1-5" }],
      }),
    });
    const app = await mount(client);
    await submit(app, "/jarvis briefing");
    expect(app.view()).toContain("alpha — on · 30 9 * * 1-5");
    app.done();
  });

  it("/jarvis projects lists; expose calls jarvis.project.expose with the root", async () => {
    const list = { projects: [{ name: "alpha", root: "/w/alpha", exposed: false, hiddenBy: "not_exposed" }] };
    const client = fakeClient(["jarvis", "jarvisProjectExposure"], {
      "jarvis.project.list": () => list,
      "jarvis.project.expose": () => ({ project: {} }),
    });
    const app = await mount(client);
    await submit(app, "/jarvis projects");
    expect(app.view()).toContain("alpha — not exposed yet");
    await submit(app, "/jarvis projects expose alpha");
    const call = client.calls.find((c: any) => c.method === "jarvis.project.expose");
    expect(call.params).toEqual({ root: "/w/alpha", exposed: true });
    app.done();
  });

  it("/jarvis projects on an older core says so and calls nothing", async () => {
    const client = fakeClient(["jarvis"]);
    const app = await mount(client);
    await submit(app, "/jarvis projects");
    expect(client.calls.some((c: any) => c.method.startsWith("jarvis.project"))).toBe(false);
    expect(app.view()).toContain("Project exposure needs a newer core");
    app.done();
  });
});
