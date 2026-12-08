/**
 * `/guidelines`, `/guidelines show`, `/guidelines diff` (M90 §17.3): the
 * person's global guidelines through `guidelines.get` / `guidelines.set`.
 *
 * The edit opens `$EDITOR` on a temporary copy in the session's scratch folder
 * (`session.paths` → `scratchDir`, else the system temp folder) and saves it
 * with the `sha256` it was opened at: a file changed meanwhile is refused by
 * the daemon (`guidelines_stale`), never written over, and the copy is kept so
 * nothing typed is lost. Written against small dependencies so the tests drive
 * it without a terminal.
 */

import { randomBytes } from "node:crypto";
import { promises as fs } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import type { EditorRunner } from "../util/editor.js";
import { rpcErrorFacts } from "../state/external.js";
import {
  GUIDELINES_USAGE,
  guidelinesSummary,
  lineDiff,
  readGuidelines,
  type GuidelinesCommand,
} from "../slash/guidelines.js";

export const GUIDELINES_CAPABILITY = "globalGuidelines";

export interface GuidelinesDeps {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
  sessionId: string | null;
  editor?: EditorRunner;
  /** Hands the terminal to the editor and takes it back (the TUI draws nothing meanwhile). */
  suspend?: <T>(run: () => Promise<T>) => Promise<T>;
  note(text: string, warning?: boolean): void;
  toast(text: string): void;
  capabilities: readonly string[];
}

async function scratchFolder(deps: GuidelinesDeps): Promise<string> {
  if (deps.sessionId) {
    try {
      const paths = await deps.call("session.paths", { sessionId: deps.sessionId });
      if (typeof paths?.scratchDir === "string" && paths.scratchDir) {
        await fs.mkdir(paths.scratchDir, { recursive: true });
        return paths.scratchDir;
      }
    } catch {
      // An older daemon or no workspace: the system temp folder will do.
    }
  }
  return tmpdir();
}

export async function runGuidelinesCommand(
  command: GuidelinesCommand,
  deps: GuidelinesDeps,
): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${command.usage}`);
    return;
  }
  if (!deps.capabilities.includes(GUIDELINES_CAPABILITY)) {
    deps.note("global guidelines need a newer snowpea core (/update)");
    return;
  }
  let info;
  try {
    info = readGuidelines(await deps.call("guidelines.get", {}));
  } catch (error: unknown) {
    deps.note(`guidelines.get failed: ${String((error as Error)?.message ?? error)}`);
    return;
  }
  if (!info) {
    deps.note("the daemon did not answer guidelines.get as expected");
    return;
  }
  if (command.kind === "show") {
    deps.note(`${guidelinesSummary(info)}\n\n${info.text || "(empty: /guidelines to write them)"}`);
    return;
  }
  if (command.kind === "diff") {
    if (info.previousText === null) {
      deps.note("no change outside snowpea since the last save");
      return;
    }
    const diff = lineDiff(info.previousText, info.text);
    deps.note(diff ? `Changed outside snowpea (${info.path}):\n${diff}` : "no difference in the text");
    return;
  }
  // edit
  if (!deps.editor) {
    deps.toast("no editor available in this terminal");
    return;
  }
  const editor = deps.editor;
  const folder = await scratchFolder(deps);
  const temp = join(folder, `guidelines-${randomBytes(4).toString("hex")}.md`);
  await fs.writeFile(temp, info.text, { encoding: "utf-8", mode: 0o600, flag: "wx" });
  let keep = false;
  try {
    deps.note(guidelinesSummary(info));
    const code = deps.suspend ? await deps.suspend(() => editor.run(temp)) : await editor.run(temp);
    if (code !== 0) {
      deps.toast(`${editor.command()} exited with ${code}; nothing was saved`);
      return;
    }
    const after = await fs.readFile(temp, "utf-8");
    if (after === info.text) {
      deps.toast("global guidelines: no changes");
      return;
    }
    try {
      await deps.call("guidelines.set", { text: after, baseSha256: info.sha256 });
    } catch (error: unknown) {
      keep = true;
      const facts = rpcErrorFacts(error);
      if (facts.code === "guidelines_stale") {
        deps.note(
          `The global guidelines changed while you edited them; nothing was saved. Your text is kept in ${temp}`,
          true,
        );
      } else {
        deps.note(
          `Could not save the global guidelines (${facts.code ?? "error"}: ${String((error as Error)?.message ?? error)}). Your text is kept in ${temp}`,
          true,
        );
      }
      return;
    }
    deps.toast(`saved the global guidelines (${after.length} characters)`);
  } finally {
    if (!keep) await fs.unlink(temp).catch(() => undefined);
  }
}

export { GUIDELINES_USAGE };
