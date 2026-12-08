/**
 * `/jarvis orders` (M90 WP23) and the typed-JSON lines on mcp_action and
 * standing_order proposal cards.
 */

import React from "react";
import { render } from "ink";
import { describe, expect, it, vi } from "vitest";

import { App } from "../src/app.js";
import { runOrdersCommand, type OrdersDeps } from "../src/hooks/orders.js";
import { constraintText, ordersLines, ordersSubCommands, parseOrdersCommand, pickOrder, readOrders } from "../src/slash/orders.js";
import { proposalCardRows, proposalView, wrapCardLine, type ProposalCard } from "../src/state/proposal.js";
import { fakeStdin, fakeStdout, sleep, type } from "./tty.js";

const LIST = {
  orders: [
    {
      id: "so-1",
      server: "gmail",
      tools: ["send_email"],
      constraints: { to: { personAddresses: true }, subject: { prefix: "Report", maxLength: 80 } },
      dailyCap: 5,
      usesToday: 2,
      uses: 9,
      expiresAt: "2027-01-15T00:00:00Z",
      statement: "Mail me the daily report",
      state: "active",
    },
    { id: "so-2", server: "files", tools: ["read", "list"], constraints: {}, dailyCap: 50, usesToday: 0, expiresAt: null, state: "active" },
  ],
};

describe("parsing and lines", () => {
  it("list and revoke", () => {
    expect(parseOrdersCommand("/jarvis orders")).toEqual({ kind: "list" });
    expect(parseOrdersCommand("/jarvis orders revoke 2")).toEqual({ kind: "revoke", ref: "2" });
    expect(parseOrdersCommand("/jarvis orders revoke")?.kind).toBe("invalid");
    expect(parseOrdersCommand("/jarvis orders wipe")?.kind).toBe("invalid");
    expect(parseOrdersCommand("/jarvis loop")).toBeNull();
    expect(ordersSubCommands("/jarvis or").map((c) => c.name)).toEqual(["jarvis orders"]);
  });

  it("each order shows tool, constraints, uses today of the cap and expiry; the statement is quoted", () => {
    const text = ordersLines(readOrders(LIST));
    expect(text).toContain("1. gmail: send_email — used 2/5 today, expires 2027-01-15");
    expect(text).toContain("to: only your own addresses");
    expect(text).toContain('subject: starts with "Report", at most 80 characters');
    expect(text).toContain('you said: "Mail me the daily report"');
    expect(text).toContain("2. files: read, list — used 0/50 today, no expiry");
    expect(text).toContain("no argument may be set");
    expect(ordersLines([])).toContain("No standing orders");
  });

  it("constraints in words; an order is picked by number or id", () => {
    expect(constraintText({ oneOf: ["a", "b"] })).toBe('one of ["a","b"]');
    expect(constraintText({ equals: 3 })).toBe("exactly 3");
    expect(constraintText({})).toBe("any value");
    const rows = readOrders(LIST);
    expect(pickOrder(rows, "2")?.id).toBe("so-2");
    expect(pickOrder(rows, "so-1")?.id).toBe("so-1");
    expect(pickOrder(rows, "9")).toBeUndefined();
  });
});

function deps(overrides: Partial<OrdersDeps> = {}) {
  const calls: Array<{ method: string; params: unknown }> = [];
  const notes: string[] = [];
  const value: OrdersDeps = {
    call: async (method, params) => {
      calls.push({ method, params });
      return method === "jarvis.orders.list" ? LIST : {};
    },
    capabilities: ["jarvisStandingOrders"],
    note: (text) => notes.push(text),
    toast: () => undefined,
    ...overrides,
  };
  return { value, calls, notes };
}

describe("the command", () => {
  it("lists the active orders", async () => {
    const d = deps();
    await runOrdersCommand({ kind: "list" }, d.value);
    expect(d.calls).toEqual([{ method: "jarvis.orders.list", params: { state: "active" } }]);
    expect(d.notes[0]).toContain("gmail: send_email");
  });

  it("revoke asks first and revokes only after a yes", async () => {
    const no = deps({ confirm: async () => false });
    await runOrdersCommand({ kind: "revoke", ref: "1" }, no.value);
    expect(no.calls.map((c) => c.method)).toEqual(["jarvis.orders.list"]);
    const yes = deps({ confirm: async () => true });
    await runOrdersCommand({ kind: "revoke", ref: "1" }, yes.value);
    expect(yes.calls.at(-1)).toEqual({ method: "jarvis.orders.revoke", params: { id: "so-1" } });
    const none = deps();
    await runOrdersCommand({ kind: "revoke", ref: "1" }, none.value);
    expect(none.calls.map((c) => c.method)).not.toContain("jarvis.orders.revoke");
  });

  it("an older core without the capability gets one line and no call", async () => {
    const old = deps({ capabilities: [] });
    await runOrdersCommand({ kind: "list" }, old.value);
    expect(old.calls).toEqual([]);
    expect(old.notes[0]).toContain("newer snowpea core");
  });
});

describe("proposal cards with typed-JSON lines", () => {
  const long = '  "body": "' + "x".repeat(150) + '", "to": ["a@b.c"]';
  const card = (kind: string): ProposalCard => ({
    id: "p1",
    kind,
    title: "Send an email",
    lines: ["gmail.send_email", long],
    note: null,
    options: null,
    actions: [],
    localOnly: false,
    expiresAt: "2027-01-01T00:00:00Z",
    secureLink: null,
  });

  it("wraps a long line without losing a character, keeping the indent", () => {
    const rows = wrapCardLine(long, 40);
    expect(rows.length).toBeGreaterThan(3);
    expect(rows.every((row) => row.length <= 40)).toBe(true);
    expect(rows[0]!.startsWith("  ")).toBe(true);
    expect(rows.slice(1).every((row) => row.startsWith("    "))).toBe(true);
    expect(rows.map((r) => r.trim()).join("").replace(/\s/g, "")).toBe(long.replace(/\s/g, ""));
  });

  it("mcp_action and standing_order wrap; other kinds still draw one row per line", () => {
    for (const kind of ["mcp_action", "standing_order"]) {
      const view = proposalView(card(kind), 0, 40);
      expect(view.lines.length).toBeGreaterThan(4);
      expect(view.lines.every((row) => row.length <= 40)).toBe(true);
      expect(proposalCardRows(card(kind), 0, 40)).toBeGreaterThan(proposalCardRows(card("briefing"), 0, 40));
    }
    expect(proposalView(card("briefing"), 0, 40).lines).toEqual(card("briefing").lines);
  });
});

function fakeClient(capabilities: string[]) {
  const calls: Array<{ method: string; params: any }> = [];
  return {
    calls,
    getStatus: () => "connected",
    serverCapabilities: () => capabilities,
    setListeners: () => undefined,
    onApprovalRequest: () => undefined,
    onQuestionRequest: () => undefined,
    listApprovals: async () => ({ requests: [] }),
    checkUpdate: async () => ({ available: false, current: "0.1.9", latest: "0.1.9" }),
    call: async (method: string, params: any) => {
      calls.push({ method, params });
      if (method === "command.list") return { commands: [] };
      if (method === "jarvis.orders.list") return LIST;
      return {};
    },
    prompt: async () => ({ turnId: "t" }),
    interrupt: async () => undefined,
    setMode: vi.fn(async (_s: string, mode: string) => ({ mode })),
  };
}

describe("in the app", () => {
  it("/jarvis orders reaches the orders, not the Jarvis screens", async () => {
    const client = fakeClient(["jarvis", "jarvisStandingOrders"]);
    const stdin = fakeStdin();
    const stdout = fakeStdout(110, 30);
    const instance = render(<App client={client as any} sessionId="sess-1" mode="accept" workdir="/work" />, { stdin, stdout: stdout.stream, exitOnCtrlC: false, patchConsole: false });
    await sleep(250);
    await type(stdin, "/jarvis orders ", 8);
    stdin.write("\r");
    await sleep(500);
    const text = stdout.text();
    instance.unmount();
    const methods = client.calls.map((c) => c.method);
    expect(methods).toContain("jarvis.orders.list");
    expect(methods).not.toContain("command.run");
    expect(text).toContain("gmail: send_email");
  });
});
