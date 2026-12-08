/**
 * `/browser` (M90 §16, capability `browserModule`): the headless browser module
 * through `browser.module.status/install/update/uninstall`, with the install
 * job's `browser.module.progress` events printed as status lines.
 *
 * Install, update and uninstall are the local person's; a daemon that refuses
 * (`local_only`) says so in its own sentence. Uninstall deletes the module's
 * program folders, so it asks first (profiles are kept). The AppArmor step is
 * never run here: `/browser apparmor` explains it and points at
 * `snowpea install browser`, which builds and shows the root step itself.
 * Written against small dependencies so the tests drive it without a terminal.
 */

import { rpcErrorFacts } from "../state/external.js";
import {
  AGENT_BROWSER_CAPABILITY,
  APPARMOR_NOTE,
  BROWSER_CAPABILITY,
  BROWSER_USAGE,
  JARVIS_BROWSER_CAPABILITY,
  agentBrowserLine,
  jarvisBrowserLine,
  moduleLines,
  readModuleStatus,
  type BrowserCommand,
  type ProgressPrinter,
} from "../slash/browser.js";

export { BROWSER_CAPABILITY };

export interface BrowserDeps {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
  capabilities: readonly string[];
  note(text: string, warning?: boolean): void;
  toast(text: string): void;
  /** The install job's printer; the app feeds it every `browser.module.progress`. */
  progress: ProgressPrinter;
  /** Asks the person to confirm (a keypress on a menu); resolves true only on an explicit yes. */
  confirm?: (question: string) => Promise<boolean>;
}

const REFUSED: Record<string, string> = {
  browser_module_busy: "a browser is running: stop it first, then try again",
};

function failure(what: string, error: unknown): string {
  const facts = rpcErrorFacts(error);
  const message = String((error as Error)?.message ?? error);
  return `${what} failed${facts.code && REFUSED[facts.code] ? `: ${REFUSED[facts.code]}` : `: ${message}`}`;
}

const NOT_STARTED: Record<string, string> = {
  current: "already the newest module",
  no_module: "no module is published for this core and machine yet",
  auto_update_off: "automatic updates are off",
  not_found: "no module is installed (/browser install)",
};

export async function runBrowserCommand(command: BrowserCommand, deps: BrowserDeps): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${BROWSER_USAGE}`);
    return;
  }
  if (!deps.capabilities.includes(BROWSER_CAPABILITY)) {
    deps.note("the browser module needs a newer snowpea core (/update)");
    return;
  }
  if (command.kind === "apparmor") {
    deps.note(APPARMOR_NOTE);
    return;
  }
  if (command.kind === "status") {
    try {
      const status = readModuleStatus(await deps.call("browser.module.status", {}));
      if (!status) {
        deps.note("the daemon did not answer browser.module.status as expected");
        return;
      }
      const lines = moduleLines(status);
      if (deps.capabilities.includes(JARVIS_BROWSER_CAPABILITY)) {
        try {
          const line = jarvisBrowserLine(await deps.call("jarvis.browser.status", {}));
          if (line) lines.push(line);
        } catch {
          /* the module's own lines stand */
        }
      }
      if (deps.capabilities.includes(AGENT_BROWSER_CAPABILITY)) {
        try {
          const got = await deps.call("settings.get", { scope: "global" });
          lines.push(agentBrowserLine(got?.settings));
        } catch {
          /* the module's own lines stand */
        }
      }
      deps.note(lines.join("\n"));
    } catch (error: unknown) {
      deps.note(failure("browser.module.status", error), true);
    }
    return;
  }
  if (command.kind === "uninstall") {
    if (!deps.confirm) {
      deps.note("this terminal cannot ask you to confirm; nothing was removed", true);
      return;
    }
    if (!(await deps.confirm("Delete the browser module? Browser profiles (logins, cookies) are kept."))) {
      deps.toast("browser module: not removed");
      return;
    }
    try {
      const done = await deps.call("browser.module.uninstall", {});
      const removed = Array.isArray(done?.removed) ? done.removed.length : 0;
      deps.note(`Browser module removed (${removed} version folder${removed === 1 ? "" : "s"}). Profiles are kept.`);
    } catch (error: unknown) {
      deps.note(failure("browser.module.uninstall", error), true);
    }
    return;
  }
  // install / update
  const isUpdate = command.kind === "update";
  const check = command.kind === "update" && command.check;
  try {
    const method = isUpdate ? "browser.module.update" : "browser.module.install";
    const answer = await deps.call(method, check ? { check: true } : {});
    if (check) {
      deps.note(
        answer?.available === true
          ? `A newer browser module is available${answer.version ? ` (${answer.version})` : ""}. /browser update installs it.`
          : `No newer browser module (${NOT_STARTED[String(answer?.reason ?? "current")] ?? String(answer?.reason ?? "current")}).`,
      );
      return;
    }
    if (answer?.started === true && typeof answer.jobId === "string") {
      deps.progress.begin(answer.jobId);
      deps.note(`Browser module: ${isUpdate ? "updating" : "installing"}${answer.version ? ` ${answer.version}` : ""}…`);
      return;
    }
    const reason = String(answer?.reason ?? "current");
    deps.note(`Nothing started: ${NOT_STARTED[reason] ?? reason}.`);
  } catch (error: unknown) {
    deps.note(failure(isUpdate ? "browser.module.update" : "browser.module.install", error), true);
  }
}
