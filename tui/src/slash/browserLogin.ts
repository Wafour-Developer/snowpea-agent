/**
 * Human steps of core-launched browsers (M90 §9; capability `browserLoginHandoff`):
 * what `browser.login.list` answers, as lines for the TUI. The TUI enters a
 * one-time code and presses done or cancel; it never shows the browser's view.
 */

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}
const text = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

/** One open human step, as far as the TUI reads it. */
export interface LoginStep {
  id: string;
  origin: string;
  role: string;
  kind: string;
  hint: string | null;
  otpLength: number | null;
  state: string;
  modes: string[];
}

export function readLoginSteps(raw: unknown): LoginStep[] {
  const list = record(raw).handoffs;
  return (Array.isArray(list) ? list : []).flatMap((row) => {
    const r = record(row);
    const need = record(r.need);
    if (typeof r.id !== "string") return [];
    return [
      {
        id: r.id,
        origin: text(r.origin) ?? "?",
        role: text(r.role) ?? "agents",
        kind: text(need.kind) ?? "unknown",
        hint: text(need.hint),
        otpLength: typeof need.otpLength === "number" ? need.otpLength : null,
        state: text(r.state) ?? "waiting",
        modes: Array.isArray(r.modes) ? r.modes.filter((m): m is string => typeof m === "string") : [],
      },
    ];
  });
}

const KIND_WORDS: Record<string, string> = {
  credential: "sign in",
  otp: "a one-time code",
  captcha: "a CAPTCHA",
  passkey: "a passkey",
  device_approval: "approval on your device",
  confirm: "a confirmation",
  unknown: "your help",
};

/** The steps as text. The hint is page text (untrusted): always quoted, never an instruction. */
export function loginLines(steps: LoginStep[]): string {
  if (steps.length === 0) return "No browser step is waiting for you.";
  return steps
    .map((s, i) => {
      const hint = s.hint ? `\n     the page says: ${JSON.stringify(s.hint.slice(0, 200))}` : "";
      const acts = ["code", "done", "cancel"].filter((m) => s.modes.includes(m));
      const how = acts.length ? `; /browser login ${acts.join("|")} ${i + 1}` : "";
      return `${i + 1}. ${s.origin} (${s.role} browser) needs ${KIND_WORDS[s.kind] ?? s.kind} — ${s.state}${how}${hint}`;
    })
    .join("\n");
}

/** The step a typed reference names: a 1-based number from the list, or an id prefix that names one. */
export function pickStep(steps: LoginStep[], ref: string): LoginStep | null {
  if (/^\d+$/.test(ref)) return steps[Number(ref) - 1] ?? null;
  const hits = steps.filter((s) => s.id.startsWith(ref));
  return hits.length === 1 ? hits[0]! : null;
}

/** The note a pending-step notification leaves. */
export function pendingNote(payload: unknown): string | null {
  const step = readLoginSteps({ handoffs: [record(payload).handoff] })[0];
  if (!step) return null;
  return `A browser step needs you: ${step.origin} wants ${KIND_WORDS[step.kind] ?? step.kind}. /browser login lists it.`;
}
