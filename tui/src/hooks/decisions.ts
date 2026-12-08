/**
 * `/jarvis decisions` (M90 §18.5–18.7): the decision records, revoke, Jarvis's
 * recent direct answers and "Correct this", through `jarvis.decisions.list/revoke`,
 * `jarvis.ledger` and `jarvis.decision.correct`. Revoking asks first. A refusal is
 * worded by its code; a correction's text is never echoed in an error. Written
 * against small dependencies so tests drive it without a terminal.
 */

import { rpcErrorFacts } from "../state/external.js";
import {
  DECISIONS_USAGE,
  PRECEDENTS_CAPABILITY,
  answersLines,
  decisionsLines,
  pick,
  readAnswers,
  readDecisions,
  type DecisionsCommand,
} from "../slash/decisions.js";

export interface DecisionsDeps {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
  capabilities: readonly string[];
  note(text: string, warning?: boolean): void;
  toast(text: string): void;
  confirm?: (question: string) => Promise<boolean>;
}

const REFUSED: Record<string, string> = {
  local_only: "only the person on this computer may do that",
  jarvis_person_only: "only the person on this computer may do that",
};

function why(error: unknown): string {
  const facts = rpcErrorFacts(error);
  return (facts.code && REFUSED[facts.code]) || "the daemon refused it";
}

const DELIVERED: Record<string, string> = {
  steered: "sent into the running turn",
  started: "sent as a new turn",
  none: "recorded (the session is gone)",
};

export async function runDecisionsCommand(command: DecisionsCommand, deps: DecisionsDeps): Promise<void> {
  if (command.kind === "invalid") {
    deps.note(`usage: ${DECISIONS_USAGE}`);
    return;
  }
  if (!deps.capabilities.includes(PRECEDENTS_CAPABILITY)) {
    deps.note("decision records need a newer snowpea core (/update)");
    return;
  }
  try {
    if (command.kind === "answers") {
      deps.note(answersLines(readAnswers(await deps.call("jarvis.ledger", { limit: 50 }))));
      return;
    }
    if (command.kind === "correct") {
      const answer = pick(readAnswers(await deps.call("jarvis.ledger", { limit: 50 })), command.ref, (r) => r.id);
      if (!answer) {
        deps.note(`no direct answer is ${JSON.stringify(command.ref)}; /jarvis decisions answers lists them`);
        return;
      }
      const r = await deps.call("jarvis.decision.correct", { ledgerId: answer.id, text: command.text });
      const delivered = DELIVERED[String(r?.delivered ?? "none")] ?? "recorded";
      const ask = r?.askPrecedent === true && answer.precedentId ? ` It cited ${answer.precedentId}: /jarvis decisions revoke ${answer.precedentId} revokes it.` : "";
      deps.note(`Correction ${delivered}.${ask}`);
      return;
    }
    const { rows, stats } = readDecisions(await deps.call("jarvis.decisions.list", { state: "active" }));
    if (command.kind === "list") {
      deps.note(decisionsLines(rows, stats));
      return;
    }
    // revoke
    const row = pick(rows, command.ref, (r) => r.id);
    if (!row) {
      deps.note(`no decision record is ${JSON.stringify(command.ref)}; /jarvis decisions lists them`);
      return;
    }
    if (!deps.confirm) {
      deps.note("this terminal cannot ask you to confirm; nothing was revoked", true);
      return;
    }
    if (!(await deps.confirm(`Revoke this decision? ${JSON.stringify(row.statement)} Jarvis may no longer cite it.`))) {
      deps.toast("decision: not revoked");
      return;
    }
    await deps.call("jarvis.decisions.revoke", { id: row.id });
    deps.note(`Decision ${row.id} revoked.`);
  } catch (error: unknown) {
    deps.note(`/jarvis decisions ${command.kind} failed: ${why(error)}`, true);
  }
}
