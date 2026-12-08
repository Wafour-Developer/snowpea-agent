import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { WebSocketServer, type WebSocket } from "ws";

import { connect, Client, ConnectionClosedError, type ClientLifecycleEvents } from "../src/index.js";

interface FakeServer {
  port: number;
  token: string;
  server: WebSocketServer;
  clients: Set<WebSocket>;
  requests: { method: string; params: any; id: number | string }[];
  close(): Promise<void>;
  drop(): void;
  dropResumes(n: number): void;
}

function startFakeServer(token: string, port = 0): Promise<FakeServer> {
  let dropResumes = 0;
  return new Promise((resolve) => {
    const server = new WebSocketServer({ port, path: "/ws" }, () => {
      const addr = server.address();
      const actualPort = typeof addr === "object" && addr ? addr.port : port;
      const clients = new Set<WebSocket>();
      const requests: { method: string; params: any; id: number | string }[] = [];

      server.on("connection", (ws) => {
        clients.add(ws);
        ws.on("close", () => clients.delete(ws));
        ws.on("message", (raw) => {
          try {
            const msg = JSON.parse(String(raw));
            if (msg.method && msg.id !== undefined) {
              requests.push({ method: msg.method, params: msg.params, id: msg.id });
              if (msg.method === "system.hello") {
                if (msg.params?.token !== token) {
                  ws.send(JSON.stringify({
                    jsonrpc: "2.0",
                    id: msg.id,
                    error: { code: -32000, message: "unauthorized" },
                  }));
                  return;
                }
                ws.send(JSON.stringify({
                  jsonrpc: "2.0",
                  id: msg.id,
                  result: {
                    protocolVersion: "1.0.0",
                    serverVersion: "0.2.4",
                    capabilities: [],
                  },
                }));
              } else if (msg.method === "session.create") {
                ws.send(JSON.stringify({
                  jsonrpc: "2.0",
                  id: msg.id,
                  result: { sessionId: "sess-test" },
                }));
              } else if (msg.method === "session.resume") {
                if (dropResumes > 0) {
                  dropResumes -= 1;
                  ws.close(1001, "server restart");
                  return;
                }
                ws.send(JSON.stringify({
                  jsonrpc: "2.0",
                  id: msg.id,
                  result: {
                    sessionId: msg.params?.sessionId,
                    events: [
                      {
                        sessionId: msg.params?.sessionId,
                        seq: 3,
                        kind: "turn.done",
                        payload: { turnId: "t-1", reason: "interrupted", synthetic: true },
                      },
                    ],
                  },
                }));
              } else if (msg.method === "session.prompt") {
                ws.send(JSON.stringify({
                  jsonrpc: "2.0",
                  id: msg.id,
                  result: { turnId: "t-2" },
                }));
              } else {
                ws.send(JSON.stringify({
                  jsonrpc: "2.0",
                  id: msg.id,
                  result: {},
                }));
              }
            }
          } catch {
            // malformed
          }
        });
      });

      resolve({
        port: actualPort,
        token,
        server,
        clients,
        requests,
        close: () => new Promise<void>((res) => {
          for (const c of clients) c.terminate();
          server.close(() => res());
        }),
        drop: () => {
          for (const c of clients) c.close(1001, "server restart");
        },
        dropResumes: (n: number) => {
          dropResumes = n;
        },
      });
    });
  });
}

describe("Client reconnect", () => {
  let tempHome: string;
  let prevHome: string | undefined;

  beforeEach(() => {
    tempHome = mkdtempSync(path.join(tmpdir(), "snowpea-test-home-"));
    prevHome = process.env.SNOWPEA_HOME;
    process.env.SNOWPEA_HOME = tempHome;
  });

  afterEach(() => {
    if (prevHome !== undefined) process.env.SNOWPEA_HOME = prevHome;
    else delete process.env.SNOWPEA_HOME;
    try {
      rmSync(tempHome, { recursive: true, force: true });
    } catch {
      // ignore
    }
  });

  it("reconnects to new port and token, resumes session, and resolves call() issued during outage", async () => {
    // 1. Start server 1
    const server1 = await startFakeServer("token-first");
    writeFileSync(
      path.join(tempHome, "daemon.json"),
      JSON.stringify({ port: server1.port, token: server1.token, pid: 123 }),
    );

    const client = await connect({
      port: server1.port,
      token: server1.token,
      clientVersion: "0.2.4",
      reconnectInitialDelayMs: 20,
      reconnectMaxDelayMs: 100,
      reconnectWaitMs: 5000,
    });

    const eventsEmitted: { reconnecting: any[]; reconnected: any[]; disconnected: any[] } = {
      reconnecting: [],
      reconnected: [],
      disconnected: [],
    };

    client.on("reconnecting", (p) => eventsEmitted.reconnecting.push(p));
    client.on("reconnected", (p) => eventsEmitted.reconnected.push(p));
    client.on("disconnected", (p) => eventsEmitted.disconnected.push(p));

    // Create a session and stream events
    const sessionRes = await client.call("session.create", { workdir: "/tmp" } as any);
    assert.equal(sessionRes.sessionId, "sess-test");

    // Simulate events from server 1
    const ws1 = [...server1.clients][0];
    ws1.send(JSON.stringify({
      jsonrpc: "2.0",
      method: "session.event",
      params: { sessionId: "sess-test", seq: 1, kind: "turn.started", payload: { turnId: "t-1" } },
    }));
    ws1.send(JSON.stringify({
      jsonrpc: "2.0",
      method: "session.event",
      params: { sessionId: "sess-test", seq: 2, kind: "message.delta", payload: { text: "working..." } },
    }));

    // Wait briefly for seq to register in client
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(client.sessionSeq("sess-test"), 2);

    // 2. Drop the socket and wait for client to enter the disconnected gap
    const disconnected = new Promise((r) => client.once("disconnected", r));
    server1.drop();
    await server1.close();
    await disconnected;

    // 3. While socket is down, issue call("session.prompt") during the gap
    let promptSettled = false;
    const promptPromise = client.call("session.prompt", {
      sessionId: "sess-test",
      text: "hello after restart",
    } as any).then((res) => {
      promptSettled = true;
      return res;
    });

    // Verify it does NOT throw immediately
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(promptSettled, false);
    assert.equal(client.connected, false);

    // 4. Start server 2 on a new port with a new token and update daemon.json
    const server2 = await startFakeServer("token-second");
    writeFileSync(
      path.join(tempHome, "daemon.json"),
      JSON.stringify({ port: server2.port, token: server2.token, pid: 456 }),
    );

    // 5. The prompt call should now resolve!
    const result = await promptPromise;
    assert.equal(promptSettled, true);
    assert.equal(result.turnId, "t-2");

    // 6. Verify handshake and resume requests reached server2
    const helloReq = server2.requests.find((r) => r.method === "system.hello");
    assert.ok(helloReq, "system.hello reached server2");
    assert.equal(helloReq.params?.token, "token-second");

    const resumeReq = server2.requests.find((r) => r.method === "session.resume");
    assert.ok(resumeReq, "session.resume reached server2");
    assert.equal(resumeReq.params?.sessionId, "sess-test");
    assert.equal(resumeReq.params?.afterSeq, 2);

    const promptReq = server2.requests.find((r) => r.method === "session.prompt");
    assert.ok(promptReq, "session.prompt reached server2");
    assert.equal(promptReq.params?.text, "hello after restart");

    // 7. Verify lifecycle events
    assert.ok(eventsEmitted.disconnected.length >= 1, "emitted disconnected");
    assert.ok(eventsEmitted.reconnecting.length >= 1, "emitted reconnecting");
    assert.ok(eventsEmitted.reconnected.length >= 1, "emitted reconnected");
    const reconnected = eventsEmitted.reconnected[0];
    assert.deepEqual(reconnected.sessions, ["sess-test"]);
    assert.deepEqual(reconnected.resumedSessions, ["sess-test"]);
    assert.equal(typeof reconnected.attempts, "number");

    await client.close();
    await server2.close();
  });

  it("treats a socket dropped mid-resume as a failed reconnect and retries", async () => {
    const server = await startFakeServer("token-resume");
    const client = await connect({
      port: server.port,
      token: server.token,
      clientVersion: "0.2.4",
      reconnectInitialDelayMs: 20,
      reconnectMaxDelayMs: 100,
      reconnectWaitMs: 5000,
    });
    const reconnecting: any[] = [];
    const reconnected: any[] = [];
    client.on("reconnecting", (p) => reconnecting.push(p));
    client.on("reconnected", (p) => reconnected.push(p));

    await client.call("session.create", { workdir: "/tmp" } as any);
    const resumedOnce = new Promise((r) => client.once("reconnected", r));
    // Let the reconnect's first session.resume drop the socket, as a core that
    // closes and comes back quickly does.
    server.dropResumes(1);
    server.drop();
    await resumedOnce;

    assert.equal(reconnected.length, 1);
    assert.equal(client.connected, true, "reconnected only fires on a live socket");
    assert.ok(reconnecting.length >= 2, `retried after the drop (${reconnecting.length} attempts)`);
    assert.deepEqual(reconnected[0].sessions, ["sess-test"]);
    assert.equal(server.requests.filter((r) => r.method === "session.resume").length, 2);
    const result = await client.call("session.prompt", { sessionId: "sess-test", text: "hi" } as any);
    assert.equal(result.turnId, "t-2");

    await client.close();
    await server.close();
  });

  it("call() fails with clear error when daemon is unreachable within timeout", async () => {
    const server = await startFakeServer("token-temp");
    const client = await connect({
      port: server.port,
      token: server.token,
      clientVersion: "0.2.4",
      reconnectInitialDelayMs: 20,
      reconnectMaxDelayMs: 50,
      reconnectWaitMs: 100, // 100ms timeout
    });

    server.drop();
    await server.close();

    await new Promise((r) => setTimeout(r, 40));

    await assert.rejects(
      async () => {
        await client.call("session.prompt", { sessionId: "s-1", text: "hi" } as any);
      },
      (err: Error) => {
        assert.ok(
          err.message.includes("daemon unreachable"),
          `expected daemon unreachable error, got: ${err.message}`,
        );
        return true;
      },
    );

    await client.close();
  });

  it("sends the locale in system.hello, and leaves it out when none is given (1.65.0)", async () => {
    const server = await startFakeServer("token-locale");
    const withLocale = await connect({
      port: server.port,
      token: server.token,
      clientVersion: "0.2.4",
      reconnect: false,
      locale: "ko-KR",
    });
    const without = await connect({
      port: server.port,
      token: server.token,
      clientVersion: "0.2.4",
      reconnect: false,
    });
    const hellos = server.requests.filter((r) => r.method === "system.hello");
    assert.equal(hellos.length, 2);
    assert.equal(hellos[0].params.locale, "ko-KR");
    assert.ok(!("locale" in hellos[1].params));

    await withLocale.close();
    await without.close();
    await server.close();
  });

  it("still connects to a daemon before 1.65.0 that refuses the locale field", async () => {
    const hellos: any[] = [];
    const server = await new Promise<WebSocketServer>((resolve) => {
      const made: WebSocketServer = new WebSocketServer({ port: 0, path: "/ws" }, () => resolve(made));
      made.on("connection", (ws) => {
        ws.on("message", (raw) => {
          const msg = JSON.parse(String(raw));
          if (msg.method !== "system.hello") return;
          hellos.push(msg.params);
          if ("locale" in msg.params) {
            // What an old core's extra="forbid" HelloParams answers.
            ws.send(JSON.stringify({ jsonrpc: "2.0", id: msg.id, error: {
              code: -32602, message: "invalid params", data: { code: "invalid_params" } } }));
          } else {
            ws.send(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: {
              protocolVersion: "1.64.0", serverVersion: "0.2.97", capabilities: [] } }));
          }
        });
      });
    });
    const addr = server.address();
    const port = typeof addr === "object" && addr ? addr.port : 0;
    const client = await connect({ port, token: "t", clientVersion: "0.2.4", reconnect: false,
      locale: "ko" });
    assert.equal(client.serverVersion, "0.2.97");
    assert.equal(hellos.length, 2);
    assert.equal(hellos[0].locale, "ko");
    assert.ok(!("locale" in hellos[1]));
    await client.close();
    await new Promise<void>((res) => server.close(() => res()));
  });

  it("sends hostRole and launchNonce in system.hello, and leaves them out when not given (M90)", async () => {
    const server = await startFakeServer("token-role");
    const nonce = "n0nce_ABCDEFGHIJKLMNOPQRSTUV";
    const withRole = await connect({
      port: server.port,
      token: server.token,
      clientVersion: "0.2.4",
      reconnect: false,
      clientKind: "browser",
      clientId: "snowpea-browser-jarvis",
      hostRole: "jarvis",
      launchNonce: nonce,
    });
    const without = await connect({
      port: server.port,
      token: server.token,
      clientVersion: "0.2.4",
      reconnect: false,
    });
    const hellos = server.requests.filter((r) => r.method === "system.hello");
    assert.equal(hellos.length, 2);
    assert.equal(hellos[0].params.hostRole, "jarvis");
    assert.equal(hellos[0].params.launchNonce, nonce);
    assert.ok(!("hostRole" in hellos[1].params));
    assert.ok(!("launchNonce" in hellos[1].params));

    await withRole.close();
    await without.close();
    await server.close();
  });

  // An old core's extra="forbid" HelloParams: refuses any field in `unknown`.
  async function strictServer(unknown: string[], hellos: any[]): Promise<WebSocketServer> {
    return new Promise<WebSocketServer>((resolve) => {
      const made: WebSocketServer = new WebSocketServer({ port: 0, path: "/ws" }, () => resolve(made));
      made.on("connection", (ws) => {
        ws.on("message", (raw) => {
          const msg = JSON.parse(String(raw));
          if (msg.method !== "system.hello") return;
          hellos.push(msg.params);
          if (unknown.some((f) => f in msg.params)) {
            ws.send(JSON.stringify({ jsonrpc: "2.0", id: msg.id, error: {
              code: -32602, message: "invalid params", data: { code: "invalid_params" } } }));
          } else {
            ws.send(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: {
              protocolVersion: "1.85.0", serverVersion: "0.2.111", capabilities: [] } }));
          }
        });
      });
    });
  }

  it("still connects to a daemon that refuses hostRole, keeping the locale (M90)", async () => {
    const hellos: any[] = [];
    const server = await strictServer(["hostRole", "launchNonce"], hellos);
    const addr = server.address();
    const port = typeof addr === "object" && addr ? addr.port : 0;
    const client = await connect({ port, token: "t", clientVersion: "0.2.4", reconnect: false,
      locale: "ko", clientKind: "browser", hostRole: "jarvis", launchNonce: "n0nce_ABCDEFGHIJKLMNOP" });
    assert.equal(client.serverVersion, "0.2.111");
    assert.equal(hellos.length, 2);
    assert.equal(hellos[0].hostRole, "jarvis");
    assert.ok(!("hostRole" in hellos[1]));
    assert.ok(!("launchNonce" in hellos[1]));
    assert.equal(hellos[1].locale, "ko");
    await client.close();
    await new Promise<void>((res) => server.close(() => res()));
  });

  it("still connects to a daemon before 1.65.0 when hostRole and locale are both set (M90)", async () => {
    const hellos: any[] = [];
    const server = await strictServer(["hostRole", "launchNonce", "locale"], hellos);
    const addr = server.address();
    const port = typeof addr === "object" && addr ? addr.port : 0;
    const client = await connect({ port, token: "t", clientVersion: "0.2.4", reconnect: false,
      locale: "ko", clientKind: "browser", hostRole: "jarvis", launchNonce: "n0nce_ABCDEFGHIJKLMNOP" });
    assert.equal(client.serverVersion, "0.2.111");
    assert.equal(hellos.length, 3);
    assert.ok(!("hostRole" in hellos[2]));
    assert.ok(!("locale" in hellos[2]));
    assert.equal(hellos[2].clientKind, "browser");
    await client.close();
    await new Promise<void>((res) => server.close(() => res()));
  });
});
