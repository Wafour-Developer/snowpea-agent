/**
 * `/jarvis orders` (M90 WP23): the standing orders and revoking one, through
 * `jarvis.orders.list/revoke`. Revoking asks first. Written against small
 * dependencies so tests drive it without a terminal.
 */

import { rpcErrorFacts } from "../state/external.js";
import { ORDERS_CAPABILITY, ORDERS_USAGE, ordersLines, pickOrder, readOrders, type OrdersCommand } from "../slash/orders.js";

export interface OrdersDeps {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
  capabilities: readonly string[];
  note(text: string, warning?: boolean): void;
  toast(text: string): void;
  confirm?: (question: string) => Promise<boolean>;
}

const REFUSED: Record<string, string> = {
  local_only: "only a person may do that",
  jarvis_person_only: "only a person may do that",
};

function why(error: unknown): string {
  const facts = rpcErrorFacts(error);
  return (facts.code && REFUSED[facts.code]) || "the daemon refused it";
}

export async function runOrdersCommand(command: OrdersCommand, deps: OrdersDeps): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${ORDERS_USAGE}`);
    return;
  }
  if (!deps.capabilities.includes(ORDERS_CAPABILITY)) {
    deps.note("standing orders need a newer snowpea core (/update)");
    return;
  }
  try {
    const rows = readOrders(await deps.call("jarvis.orders.list", { state: "active" }));
    if (command.kind === "list") {
      deps.note(ordersLines(rows));
      return;
    }
    const row = pickOrder(rows, command.ref);
    if (!row) {
      deps.note(`no standing order is ${JSON.stringify(command.ref)}; /jarvis orders lists them`);
      return;
    }
    if (!deps.confirm) {
      deps.note("this terminal cannot ask you to confirm; nothing was revoked", true);
      return;
    }
    if (!(await deps.confirm(`End this standing order? ${row.server}: ${row.tools.join(", ")} will ask you again.`))) {
      deps.toast("standing order: not revoked");
      return;
    }
    await deps.call("jarvis.orders.revoke", { id: row.id });
    deps.note(`Standing order ${row.id} revoked.`);
  } catch (error: unknown) {
    deps.note(`/jarvis orders ${command.kind} failed: ${why(error)}`, true);
  }
}
