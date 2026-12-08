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
}): boolean {
  return (
    input.capabilities.includes(REMEMBER_CAPABILITY) &&
    input.personOnly !== true &&
    !input.guard &&
    input.secret !== true &&
    input.empty !== true
  );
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
