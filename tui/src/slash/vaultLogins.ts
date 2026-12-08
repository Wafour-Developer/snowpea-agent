/**
 * `/jarvis logins` (M90 §9.6, capability `jarvisVault`): the logins Jarvis may
 * fill in for the person. List and revoke, and the masked prompt for a 2FA code
 * request. Pure parts: the parser, the readers and the lines.
 *
 * Adding a login is NOT done here: a password typed in a terminal can end up in
 * history, scrollback or a log. `/jarvis logins add` points at the desktop
 * app's secure form. A password or a code never goes through a note.
 */

import type { CommandInfo } from "../rpc/sdk.js";

export const VAULT_CAPABILITY = "jarvisVault";

export type LoginsCommand =
  | { kind: "list" }
  | { kind: "revoke"; ref: string; logout: boolean }
  | { kind: "code"; ref: string }
  | { kind: "add" }
  | { kind: "invalid"; usage: string };

export const LOGINS_USAGE = "/jarvis logins [revoke <n> [logout] | code <n>]";

export const LOGINS_ACTIONS: ReadonlyArray<{ action: string; summary: string }> = [
  { action: "logins", summary: "The logins Jarvis may fill in: /jarvis logins [revoke <n> | code <n>]." },
];

/** `null` when the line is not `/jarvis logins …` (so the Jarvis screens' own parser sees it). */
export function parseLoginsCommand(line: string): LoginsCommand | null {
  const match = /^\/jarvis\s+logins(?:\s+(.*))?$/.exec(line.trim());
  if (!match) return null;
  const words = (match[1] ?? "").trim().split(/\s+/).filter((w) => w !== "");
  const [action, ref, ...rest] = words;
  if (action === undefined || (action === "list" && ref === undefined)) return { kind: "list" };
  if (action === "add" && ref === undefined) return { kind: "add" };
  if (action === "code" && ref !== undefined && rest.length === 0) return { kind: "code", ref };
  if (action === "revoke" && ref !== undefined) {
    if (rest.length === 0) return { kind: "revoke", ref, logout: false };
    if (rest.length === 1 && rest[0] === "logout") return { kind: "revoke", ref, logout: true };
  }
  return { kind: "invalid", usage: LOGINS_USAGE };
}

export function loginsSubCommands(draft: string): CommandInfo[] {
  const match = /^\/jarvis\s+(l[a-z]*)$/.exec(draft);
  if (!match) return [];
  return "logins".startsWith(match[1]!)
    ? LOGINS_ACTIONS.map((entry) => ({ name: `jarvis ${entry.action}`, summary: entry.summary, source: "tui" }))
    : [];
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

export interface LoginRow {
  id: string;
  handle: string;
  label: string | null;
  origins: string[];
  userHint: string;
  state: string;
  confirmEachUse: boolean;
  failures: number;
  lastUsedAt: string | null;
}

export interface CodeRequestRow {
  requestId: string;
  handle: string;
  origin: string;
}

export interface Vault {
  logins: LoginRow[];
  codeRequests: CodeRequestRow[];
  enabled: boolean;
  keySource: string | null;
  warning: string | null;
}

export function readVault(raw: unknown): Vault | null {
  const r = record(raw);
  if (!("credentials" in r) && !("enabled" in r)) return null;
  return {
    enabled: r.enabled !== false,
    keySource: text(r.keySource),
    warning: text(r.warning),
    logins: (Array.isArray(r.credentials) ? r.credentials : []).flatMap((row) => {
      const c = record(row);
      if (typeof c.id !== "string" || typeof c.handle !== "string" || c.state === "revoked") return [];
      return [
        {
          id: c.id,
          handle: c.handle,
          label: text(c.label),
          origins: Array.isArray(c.origins) ? c.origins.filter((o): o is string => typeof o === "string") : [],
          userHint: text(c.userHint) ?? "",
          state: text(c.state) ?? "active",
          confirmEachUse: c.confirmEachUse === true,
          failures: typeof c.failures === "number" ? c.failures : 0,
          lastUsedAt: text(c.lastUsedAt),
        },
      ];
    }),
    codeRequests: (Array.isArray(r.codeRequests) ? r.codeRequests : []).flatMap((row) => {
      const c = record(row);
      return typeof c.requestId === "string" ? [{ requestId: c.requestId, handle: text(c.handle) ?? "", origin: text(c.origin) ?? "" }] : [];
    }),
  };
}

/** The list as text: a masked hint, the sites, the state; never a value. */
export function vaultLines(vault: Vault): string {
  const lines: string[] = [];
  if (!vault.enabled) lines.push("The login vault is turned off.");
  if (vault.keySource === "file" || vault.warning) {
    lines.push(`Warning: ${vault.warning ?? "the vault's key is a file on this computer, not in the system keychain."}`);
  }
  if (vault.logins.length === 0) lines.push("No saved logins. Add one in the desktop app (Settings › Jarvis › Logins).");
  vault.logins.forEach((l, i) => {
    const flags = [l.state !== "active" ? l.state : null, l.confirmEachUse ? "asks each time" : null, l.failures > 0 ? `${l.failures} wrong password(s)` : null].filter(Boolean).join(", ");
    lines.push(`${i + 1}. ${l.label ?? l.handle} (${l.handle}) ${l.userHint} — ${l.origins.join(" ")}${flags ? ` [${flags}]` : ""}`);
  });
  vault.codeRequests.forEach((c, i) => lines.push(`Code wanted ${i + 1}: ${c.handle} at ${c.origin} — /jarvis logins code ${i + 1}`));
  return lines.join("\n");
}

export const ADD_NOTE =
  "Add a login in the desktop app (Settings › Jarvis › Logins). A password is not typed in the terminal: it could end up in history or scrollback.";

export function codeRequestNote(payload: unknown): string | null {
  const p = record(payload);
  const handle = text(p.handle);
  if (!handle) return null;
  return `${handle} needs a one-time code${text(p.origin) ? ` at ${text(p.origin)}` : ""}. /jarvis logins code lists it.`;
}
