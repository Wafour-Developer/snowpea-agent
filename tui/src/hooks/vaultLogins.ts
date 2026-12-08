/**
 * `/jarvis logins` (M90 §9.6, capability `jarvisVault`): list, revoke (after a
 * confirmation) and the masked code prompt, through `jarvis.vault.list`,
 * `jarvis.vault.revoke` and `jarvis.vault.code`. No password is ever typed or
 * stored here; a code goes through the masked prompt to one call and is not
 * echoed in a note, a toast or an error line. Written against small
 * dependencies so the tests drive it without a terminal.
 */

import { rpcErrorFacts } from "../state/external.js";
import {
  ADD_NOTE,
  LOGINS_USAGE,
  VAULT_CAPABILITY,
  readVault,
  vaultLines,
  type LoginsCommand,
  type Vault,
} from "../slash/vaultLogins.js";

export interface VaultDeps {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
  capabilities: readonly string[];
  note(text: string, warning?: boolean): void;
  toast(text: string): void;
  confirm?: (question: string) => Promise<boolean>;
  askCode?: (question: string) => Promise<string | null>;
}

const REFUSED: Record<string, string> = {
  terminal_locked: "the terminal is locked for web access: unlock it first",
  local_only: "only the person on this computer may do that",
};

/** The way a refusal is worded: only the code's words, never the daemon's text (it may quote what was sent). */
function why(error: unknown): string {
  const facts = rpcErrorFacts(error);
  return (facts.code && REFUSED[facts.code]) || "the daemon refused it";
}

function pick<T>(items: T[], ref: string, match: (item: T) => string[]): T | null {
  if (/^\d+$/.test(ref)) return items[Number(ref) - 1] ?? null;
  const hits = items.filter((item) => match(item).some((key) => key === ref || key.startsWith(ref)));
  return hits.length === 1 ? hits[0]! : null;
}

export async function runLoginsCommand(command: LoginsCommand, deps: VaultDeps): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${LOGINS_USAGE}`);
    return;
  }
  if (!deps.capabilities.includes(VAULT_CAPABILITY)) {
    deps.note("the login vault needs a newer snowpea core (/update)");
    return;
  }
  if (command.kind === "add") {
    deps.note(ADD_NOTE);
    return;
  }
  let vault: Vault | null;
  try {
    vault = readVault(await deps.call("jarvis.vault.list", {}));
  } catch (error: unknown) {
    deps.note(`jarvis.vault.list failed: ${why(error)}`, true);
    return;
  }
  if (!vault) {
    deps.note("the daemon did not answer jarvis.vault.list as expected");
    return;
  }
  if (command.kind === "list") {
    deps.note(vaultLines(vault));
    return;
  }
  if (command.kind === "revoke") {
    const login = pick(vault.logins, command.ref, (l) => [l.id, l.handle]);
    if (!login) {
      deps.note(`no saved login is named ${JSON.stringify(command.ref)}; /jarvis logins lists them`);
      return;
    }
    if (!deps.confirm) {
      deps.note("this terminal cannot ask you to confirm; nothing was removed", true);
      return;
    }
    if (!(await deps.confirm(`Remove the login ${login.handle}${command.logout ? " and sign out of its sites" : ""}? This deletes it for good.`))) {
      deps.toast("login: not removed");
      return;
    }
    try {
      await deps.call("jarvis.vault.revoke", { id: login.id, ...(command.logout ? { logout: true } : {}) });
      deps.note(`Login ${login.handle} removed${command.logout ? " and signed out" : ""}.`);
    } catch (error: unknown) {
      deps.note(`removing the login failed: ${why(error)}`, true);
    }
    return;
  }
  // code
  const request = pick(vault.codeRequests, command.ref, (c) => [c.requestId, c.handle]);
  if (!request) {
    deps.note("no code is being asked for; /jarvis logins lists what waits");
    return;
  }
  if (!deps.askCode) {
    deps.note("this terminal cannot take a code safely; nothing was sent", true);
    return;
  }
  const code = await deps.askCode(`Code for ${request.handle}${request.origin ? ` at ${request.origin}` : ""}:`);
  if (code === null || code === "") {
    deps.toast("login code: none sent");
    return;
  }
  try {
    const answer = await deps.call("jarvis.vault.code", { requestId: request.requestId, code });
    deps.note(answer?.accepted === true ? `Code sent to ${request.handle}.` : "The code was not accepted; the request may have expired.");
  } catch (error: unknown) {
    deps.note(`sending the code failed: ${why(error)}`, true);
  }
}
