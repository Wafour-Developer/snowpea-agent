/**
 * "Remember this answer" (M90 §18.5, capability `jarvisPrecedents`): the person's
 * answer also becomes a decision record Jarvis may cite when the same request comes
 * again, sent as `remember` on approval.respond / question.respond. Pure parts.
 *
 * Offered only with the capability, and never on a request only a person may answer,
 * an agent-switch guard, a question with a secret answer, or an empty (declined)
 * answer: the daemon refuses those too.
 */

export const REMEMBER_CAPABILITY = "jarvisPrecedents";

export type RememberScope = "session" | "project" | "global";
export type RememberExpiry = "30d" | "7d" | "90d" | "180d" | "never";

export interface Remember {
  scope: RememberScope;
  expiresAt?: string | null;
  never?: boolean;
}

export function rememberOffered(input: {
  capabilities: readonly string[];
  personOnly?: boolean;
  guard?: string | null;
  secret?: boolean;
  empty?: boolean;
  /**
   * The request's own `rememberable` (core 0.2.113+): false means the daemon would
   * not keep it (a guarded or secret question, an approval not judged risky, an
   * alwaysAsk match …), so the step is not offered. Absent: the rules above.
   */
  rememberable?: boolean | null;
}): boolean {
  if (input.rememberable === false) return false;
  return (
    input.capabilities.includes(REMEMBER_CAPABILITY) &&
    input.personOnly !== true &&
    !input.guard &&
    input.secret !== true &&
    input.empty !== true
  );
}

/**
 * The note for an answer that went out while its `remember` did not
 * (`rememberRefused` on the respond result, core 0.2.113+), or null.
 */
export function rememberRefusedNote(result: unknown): string | null {
  const refused = (result as { rememberRefused?: { reason?: string } | null } | null | undefined)?.rememberRefused;
  if (!refused) return null;
  return `Answered, but not remembered: ${refused.reason || "the daemon keeps no record for this request"}.`;
}

/** Scopes a person may pick: everywhere only for a local person. */
export function rememberScopes(local: boolean): RememberScope[] {
  return local ? ["session", "project", "global"] : ["session", "project"];
}

export const EXPIRIES: ReadonlyArray<{ value: RememberExpiry; label: string }> = [
  { value: "30d", label: "30 days" },
  { value: "7d", label: "A week" },
  { value: "90d", label: "90 days" },
  { value: "180d", label: "180 days" },
  { value: "never", label: "No expiry" },
];

export const SCOPE_LABELS: Record<RememberScope, string> = {
  session: "In this session",
  project: "In this project",
  global: "Everywhere",
};

/** The `remember` parameter: at most 180 days ahead (a minute short, so a slow clock is not refused), or never. */
export function rememberParam(scope: RememberScope, expiry: RememberExpiry, now: number = Date.now()): Remember {
  if (expiry === "never") return { scope, never: true };
  const days = { "7d": 7, "30d": 30, "90d": 90, "180d": 180 }[expiry];
  return { scope, expiresAt: new Date(now + days * 86_400_000 - 60_000).toISOString() };
}
