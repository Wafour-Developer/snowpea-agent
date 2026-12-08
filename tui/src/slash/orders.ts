/**
 * `/jarvis orders` (M90 WP23; capability `jarvisStandingOrders`): the person's
 * standing orders, what a worker may call without asking within argument
 * constraints, a daily cap and an expiry, and revoking one. Pure parts.
 *
 *   /jarvis orders                list the active orders
 *   /jarvis orders revoke <n>     end order n of the list (asks first)
 *
 * Statements and argument values are text somebody wrote: printed quoted, never
 * as an instruction.
 */

import type { CommandInfo } from "../rpc/sdk.js";

export const ORDERS_CAPABILITY = "jarvisStandingOrders";

export type OrdersCommand = { kind: "list" } | { kind: "revoke"; ref: string } | { kind: "invalid"; usage: string };

export const ORDERS_USAGE = "/jarvis orders [revoke <n>]";

export function parseOrdersCommand(line: string): OrdersCommand | null {
  const match = /^\/jarvis\s+orders(?:\s+([\s\S]*))?$/.exec(line.trim());
  if (!match) return null;
  const rest = (match[1] ?? "").trim();
  if (rest === "" || rest === "list") return { kind: "list" };
  const revoke = /^revoke\s+(\S+)$/.exec(rest);
  if (revoke) return { kind: "revoke", ref: revoke[1]! };
  return { kind: "invalid", usage: ORDERS_USAGE };
}

export function ordersSubCommands(draft: string): CommandInfo[] {
  const match = /^\/jarvis\s+(o[a-z]*)$/.exec(draft);
  if (!match || !"orders".startsWith(match[1]!)) return [];
  return [{ name: "jarvis orders", summary: "Standing orders: /jarvis orders [revoke <n>].", source: "tui" }];
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);
const num = (value: unknown, fallback = 0): number => (typeof value === "number" && Number.isFinite(value) ? value : fallback);

export interface OrderRow {
  id: string;
  server: string;
  tools: string[];
  /** One line per constrained argument: `name: what it may be`. */
  constraints: string[];
  dailyCap: number;
  usesToday: number;
  uses: number;
  expiresAt: string | null;
  expired: boolean;
  statement: string;
  state: string;
}

/** `value` as JSON on one line, cut at `max` characters (a constraint value can be long). */
function shown(value: unknown, max = 80): string {
  let out: string;
  try {
    out = JSON.stringify(value) ?? String(value);
  } catch {
    out = String(value);
  }
  return out.length > max ? `${out.slice(0, max - 1)}…` : out;
}

/** What one argument constraint allows, in words. */
export function constraintText(raw: unknown): string {
  const c = record(raw);
  const parts: string[] = [];
  if ("equals" in c && c.equals !== undefined) parts.push(`exactly ${shown(c.equals)}`);
  if (Array.isArray(c.oneOf)) parts.push(`one of ${shown(c.oneOf)}`);
  if (text(c.prefix) !== null) parts.push(`starts with ${shown(c.prefix)}`);
  if (typeof c.maxLength === "number") parts.push(`at most ${c.maxLength} characters`);
  if (c.personAddresses === true) parts.push("only your own addresses");
  return parts.length > 0 ? parts.join(", ") : "any value";
}

export function readOrders(raw: unknown): OrderRow[] {
  const orders = record(raw).orders;
  return (Array.isArray(orders) ? orders : []).flatMap((entry) => {
    const x = record(entry);
    if (typeof x.id !== "string" || typeof x.server !== "string") return [];
    const constraints = Object.entries(record(x.constraints)).map(([name, c]) => `${name}: ${constraintText(c)}`);
    return [
      {
        id: x.id,
        server: x.server,
        tools: Array.isArray(x.tools) ? x.tools.filter((t): t is string => typeof t === "string") : [],
        constraints,
        dailyCap: num(x.dailyCap),
        usesToday: num(x.usesToday),
        uses: num(x.uses),
        expiresAt: text(x.expiresAt),
        expired: x.expired === true,
        statement: text(x.statement) ?? "",
        state: text(x.state) ?? "active",
      },
    ];
  });
}

export function ordersLines(rows: OrderRow[]): string {
  if (rows.length === 0) return "No standing orders. A worker asks you each time.";
  const lines = rows.map((r, i) => {
    const head = `${i + 1}. ${r.server}: ${r.tools.length > 0 ? r.tools.join(", ") : "(no tools)"} — used ${r.usesToday}/${r.dailyCap} today, ${r.expiresAt ? `${r.expired ? "expired" : "expires"} ${r.expiresAt.slice(0, 10)}` : "no expiry"}${r.state !== "active" ? `, ${r.state}` : ""}`;
    const limits = r.constraints.length > 0 ? r.constraints.map((c) => `     ${c}`) : ["     no argument may be set"];
    const said = r.statement ? [`     you said: ${JSON.stringify(r.statement)}`] : [];
    return [head, ...limits, ...said].join("\n");
  });
  return lines.join("\n");
}

export function pickOrder(rows: OrderRow[], ref: string): OrderRow | undefined {
  const n = /^\d+$/.test(ref) ? Number(ref) : NaN;
  if (Number.isInteger(n) && n >= 1 && n <= rows.length) return rows[n - 1];
  return rows.find((r) => r.id === ref);
}
