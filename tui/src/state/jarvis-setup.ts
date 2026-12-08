/**
 * `/jarvis setup` and `/jarvis briefing` (M90 §2 and §6): what they print.
 *
 * Both are gated by their own capability; a daemon without it gets one line
 * telling it to update, never an error from an unknown method. Pure.
 */

import { formatRemaining } from "./jarvis.js";

export function hasOnboarding(capabilities: readonly string[] | undefined): boolean {
  return (capabilities ?? []).includes("jarvisOnboarding");
}

export function hasProjectBriefings(capabilities: readonly string[] | undefined): boolean {
  return (capabilities ?? []).includes("jarvisProjectBriefings");
}

export function hasProjectExposure(capabilities: readonly string[] | undefined): boolean {
  return (capabilities ?? []).includes("jarvisProjectExposure");
}

export function setupRequiresLine(feature: "setup" | "briefing" | "projects"): string {
  const what = feature === "setup" ? "Jarvis setup" : feature === "projects" ? "Project exposure" : "Per-project briefings";
  return `${what} needs a newer core — this daemon is older. Run /update.`;
}

interface StepState {
  state?: string;
  auto?: boolean;
  satisfied?: boolean | null;
  remindAfter?: string | null;
}

interface OnboardingLike {
  steps?: Record<string, StepState>;
  next?: string | null;
  finishedAt?: string | null;
  due?: string[];
}

const STATE_MARK: Record<string, string> = { done: "[x]", pending: "[ ]", later: "[~]", skipped: "[-]" };

/** The steps in setup order with their states, then what comes next. */
export function onboardingLines(state: OnboardingLike | null | undefined, now: number): string[] {
  const steps = Object.entries(state?.steps ?? {});
  if (steps.length === 0) return ["Jarvis setup: no steps yet."];
  const lines = ["Jarvis setup:"];
  for (const [name, step] of steps) {
    const mark = STATE_MARK[step.state ?? "pending"] ?? "[ ]";
    const extra: string[] = [];
    if (step.state === "done" && step.auto) extra.push("detected");
    if (step.state === "later") {
      const left = formatRemaining(step.remindAfter, now);
      extra.push(left ? `reminder in ${left}` : "reminder due");
    }
    lines.push(`  ${mark} ${name} — ${step.state ?? "pending"}${extra.length ? ` (${extra.join(", ")})` : ""}`);
  }
  if (state?.finishedAt) lines.push("Setup is finished. /jarvis setup runs it again.");
  else if (state?.next) lines.push(`Next: ${state.next}. /jarvis setup status shows this again.`);
  return lines;
}

interface ProjectBriefingLike {
  project?: string;
  name?: string;
  enabled?: boolean;
  exposed?: boolean;
  schedule?: string | null;
  timezone?: string | null;
  sections?: string[];
  instructions?: string;
  nextRunAt?: string | null;
}

interface BriefingLike {
  enabled?: boolean;
  schedule?: string;
  timezone?: string | null;
  sections?: string[];
  nextRunAt?: string | null;
  projects?: ProjectBriefingLike[];
}

/** The global briefing, then one entry per project. */
export function briefingLines(result: BriefingLike | null | undefined, now: number): string[] {
  if (!result) return ["No briefing information."];
  const nextOf = (at: string | null | undefined): string => {
    const left = formatRemaining(at, now);
    return left ? `, next in ${left}` : "";
  };
  const lines = [
    `Briefing: ${result.enabled ? "on" : "off"}${result.schedule ? ` · \`${result.schedule}\`` : ""}${result.timezone ? ` (${result.timezone})` : ""}${result.enabled ? nextOf(result.nextRunAt) : ""}`,
  ];
  if (result.sections?.length) lines.push(`  covers: ${result.sections.join(", ")}`);
  const projects = result.projects ?? [];
  if (projects.length === 0) {
    lines.push("No project has its own briefing.");
    return lines;
  }
  lines.push("Projects:");
  for (const project of projects) {
    const when = project.schedule ? `\`${project.schedule}\`${project.timezone ? ` (${project.timezone})` : ""}` : "inside the global briefing";
    const flags = [project.enabled === false ? "off" : "on", project.exposed === false ? "hidden from Jarvis" : null].filter(Boolean).join(", ");
    lines.push(`  ${project.name ?? project.project ?? "(project)"} — ${flags} · ${when}${project.enabled === false ? "" : nextOf(project.nextRunAt)}`);
    if (project.sections?.length) lines.push(`      covers: ${project.sections.join(", ")}`);
    if (project.instructions) lines.push(`      ${project.instructions.replace(/\s+/g, " ").slice(0, 120)}`);
  }
  return lines;
}

export interface ExposureProject {
  name?: string;
  root: string;
  aliases?: string[];
  exposed?: boolean;
  exposedBy?: string | null;
  hiddenBy?: string | null;
}

/** Why Jarvis does not see a project, in words. */
export function hiddenReason(project: Pick<ExposureProject, "hiddenBy">): string {
  const by = project.hiddenBy;
  if (!by || by === "not_exposed") return "not exposed yet";
  if (by === "project_settings") return "its own settings say jarvis.expose is false";
  return `hidden by the project above it (${by})`;
}

/** Exposed and hidden projects with the reason each is hidden. */
export function projectLines(projects: readonly ExposureProject[] | undefined): string[] {
  const list = projects ?? [];
  if (list.length === 0) return ["No projects known."];
  const shown = list.filter((p) => p.exposed === true);
  const hidden = list.filter((p) => p.exposed !== true);
  const lines = [`Jarvis sees ${shown.length} project${shown.length === 1 ? "" : "s"}, ${hidden.length} hidden.`];
  for (const p of shown) lines.push(`  + ${p.name ?? p.root} — ${p.root}${p.exposedBy === "migration" ? " (kept from before)" : ""}`);
  for (const p of hidden) lines.push(`  - ${p.name ?? p.root} — ${hiddenReason(p)}`);
  lines.push("/jarvis projects expose|hide <name> changes one.");
  return lines;
}

/** The project a name, alias or root points at: exact first, then a single prefix match. */
export function findProject(projects: readonly ExposureProject[], target: string): ExposureProject | "ambiguous" | null {
  const wanted = target.trim().toLowerCase();
  const exact = projects.filter(
    (p) => p.root === target.trim() || (p.name ?? "").toLowerCase() === wanted || (p.aliases ?? []).some((a) => a.toLowerCase() === wanted),
  );
  if (exact.length === 1) return exact[0]!;
  if (exact.length > 1) return "ambiguous";
  const prefix = projects.filter((p) => (p.name ?? "").toLowerCase().startsWith(wanted));
  if (prefix.length === 1) return prefix[0]!;
  return prefix.length > 1 ? "ambiguous" : null;
}
