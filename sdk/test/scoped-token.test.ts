// M90 P3 security round 2 (r2-nonce): a browser host that authenticated with its
// launch's scoped token (SNOWPEA_HOST_TOKEN) keeps that token across the
// default reconnect, which re-reads daemon.json for the endpoint.  Before the
// fix the reconnect replaced it with daemon.json's ordinary daemon token.
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { WebSocketServer, type WebSocket } from "ws";

import { connect } from "../src/index.js";

const SCOPED = "scoped-launch-token-0123456789abcdef";
const DAEMON = "daemon-json-token";

interface Hellos {
  port: number;
  tokens: string[];
  drop(): void;
  close(): Promise<void>;
}

function fakeDaemon(): Promise<Hellos> {
  return new Promise((resolve) => {
    const server = new WebSocketServer({ port: 0, path: "/ws" }, () => {
      const addr = server.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      const clients = new Set<WebSocket>();
      const tokens: string[] = [];
      server.on("connection", (ws) => {
        clients.add(ws);
        ws.on("close", () => clients.delete(ws));
        ws.on("message", (raw) => {
          const msg = JSON.parse(String(raw));
          if (msg.method !== "system.hello" || msg.id === undefined) return;
          tokens.push(msg.params?.token);
          ws.send(JSON.stringify({
            jsonrpc: "2.0",
            id: msg.id,
            result: { protocolVersion: "1.0.0", serverVersion: "0.2.4", capabilities: [] },
          }));
        });
      });
      resolve({
        port,
        tokens,
        drop: () => {
          for (const c of clients) c.close(1001, "host restart");
        },
        close: () => new Promise<void>((res) => {
          for (const c of clients) c.terminate();
          server.close(() => res());
        }),
      });
    });
  });
}

describe("scoped host token across reconnect", () => {
  let home: string;
  let prevHome: string | undefined;
  let prevToken: string | undefined;

  beforeEach(() => {
    home = mkdtempSync(path.join(tmpdir(), "snowpea-scoped-token-"));
    prevHome = process.env.SNOWPEA_HOME;
    prevToken = process.env.SNOWPEA_HOST_TOKEN;
    process.env.SNOWPEA_HOME = home;
  });

  afterEach(() => {
    if (prevHome !== undefined) process.env.SNOWPEA_HOME = prevHome;
    else delete process.env.SNOWPEA_HOME;
    if (prevToken !== undefined) process.env.SNOWPEA_HOST_TOKEN = prevToken;
    else delete process.env.SNOWPEA_HOST_TOKEN;
    rmSync(home, { recursive: true, force: true });
  });

  async function reconnectTokens(options: { token: string; hostToken?: string }): Promise<string[]> {
    const daemon = await fakeDaemon();
    writeFileSync(path.join(home, "daemon.json"), JSON.stringify({ port: daemon.port, token: DAEMON }));
    const client = await connect({
      port: daemon.port,
      clientVersion: "0.4.0",
      clientKind: "browser",
      clientId: "snowpea-browser-agents-k1",
      hostRole: "agents",
      launchNonce: "n".repeat(43),
      reconnectInitialDelayMs: 10,
      reconnectMaxDelayMs: 50,
      ...options,
    });
    try {
      const back = new Promise((r) => client.once("reconnected", r));
      daemon.drop();
      await back;
      return [...daemon.tokens];
    } finally {
      await client.close();
      await daemon.close();
    }
  }

  it("keeps the hostToken option", async () => {
    const tokens = await reconnectTokens({ token: DAEMON, hostToken: SCOPED });
    assert.deepEqual(tokens, [SCOPED, SCOPED]);
  });

  it("keeps a token that is SNOWPEA_HOST_TOKEN", async () => {
    process.env.SNOWPEA_HOST_TOKEN = SCOPED;
    const tokens = await reconnectTokens({ token: SCOPED });
    assert.deepEqual(tokens, [SCOPED, SCOPED]);
  });

  it("still follows daemon.json for an ordinary token", async () => {
    const tokens = await reconnectTokens({ token: "older-daemon-token" });
    assert.deepEqual(tokens, ["older-daemon-token", DAEMON]);
  });
});
