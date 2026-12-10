import { describe, expect, it } from "vitest";

import {
  initialPicks,
  offeredActions,
  proposalAnswer,
  proposalElsewhere,
  proposalsElsewhereLine,
  proposalCardRows,
  proposalExpired,
  proposalOf,
  proposalView,
} from "../src/state/proposal.js";
import { briefingLines, findProject, hasProjectExposure, projectLines, hasOnboarding, hasProjectBriefings, onboardingLines } from "../src/state/jarvis-setup.js";
import { parseJarvisCommand, jarvisSubCommands } from "../src/slash/jarvis.js";

const NOW = Date.parse("2026-12-08T10:00:00Z");

const exposeCard = {
  id: "pp-1",
  kind: "project_expose",
  title: "Show these projects to Jarvis?",
  lines: ["Jarvis would see their sessions and files."],
  note: "I need them for the morning briefing <b>now</b>",
  options: [
    { label: "snowpea", detail: "/work/snowpea", picked: true },
    { label: "site", picked: false },
  ],
  actions: [
    { id: "confirm", label: "Show them", personOnly: true },
    { id: "later", label: "Later", personOnly: false },
    { id: "decline", label: "No", personOnly: false },
  ],
  localOnly: false,
  locale: "en",
  expiresAt: "2026-12-09T10:00:00Z",
};

describe("proposalElsewhere", () => {
  it("is true only for a proposal raised in another session; a login card follows the person", () => {
    const jarvis = { sessionId: "s-jarvis", proposal: exposeCard };
    expect(proposalElsewhere(jarvis, "s-1")).toBe(true);
    expect(proposalElsewhere(jarvis, "s-jarvis")).toBe(false);
    expect(proposalElsewhere({ proposal: exposeCard }, "s-1")).toBe(false); // an older daemon names no session
    expect(proposalElsewhere({ sessionId: "s-jarvis", proposal: { ...exposeCard, kind: "credential_confirm" } }, "s-1")).toBe(false);
    expect(proposalElsewhere({ sessionId: "s-jarvis", args: {} } as never, "s-1")).toBe(false); // not a proposal
    expect(proposalElsewhere(jarvis, "")).toBe(false);
  });

  it("the notice names the count, and is null when nothing waits", () => {
    expect(proposalsElsewhereLine(0)).toBeNull();
    expect(proposalsElsewhereLine(1)).toContain("a proposal waiting");
    expect(proposalsElsewhereLine(3)).toContain("3 proposals waiting");
  });
});

describe("proposalOf", () => {
  it("is null without a proposal and for a card with no title", () => {
    expect(proposalOf(null)).toBeNull();
    expect(proposalOf({})).toBeNull();
    expect(proposalOf({ proposal: null })).toBeNull();
    expect(proposalOf({ proposal: { kind: "briefing", lines: [] } })).toBeNull();
  });

  it("reads the card and keeps the note as literal text", () => {
    const card = proposalOf({ proposal: exposeCard })!;
    expect(card.kind).toBe("project_expose");
    expect(card.options).toHaveLength(2);
    expect(initialPicks(card)).toEqual([true, false]);
    const view = proposalView(card, NOW);
    expect(view.note).toBe("Jarvis says: “I need them for the morning briefing <b>now</b>”");
    expect(view.expiry).toBe("expires in 24 h");
  });

  it("draws an unknown kind as a generic card with confirm and decline", () => {
    const card = proposalOf({ proposal: { id: "pp-9", kind: "from_the_future", title: "Something new", expiresAt: "" } })!;
    expect(card.kind).toBe("from_the_future");
    expect(offeredActions(card).map((action) => action.id)).toEqual(["confirm", "decline"]);
  });

  it("does not offer open_remote, which is the remote login's hand-off", () => {
    const card = proposalOf({
      proposal: { ...exposeCard, actions: [{ id: "open_remote", label: "x", personOnly: true }, { id: "decline", label: "No", personOnly: false }] },
    })!;
    expect(offeredActions(card).map((action) => action.id)).toEqual(["decline"]);
  });
});

describe("proposalAnswer", () => {
  const card = proposalOf({ proposal: exposeCard })!;

  it("sends the picked rows with a confirm", () => {
    expect(proposalAnswer(card, "confirm", [true, true])).toEqual({ decision: "allow", action: null, choices: [0, 1] });
    expect(proposalAnswer(card, "confirm", [false, true])).toEqual({ decision: "allow", action: null, choices: [1] });
  });

  it("refuses a confirm with nothing picked", () => {
    expect(proposalAnswer(card, "confirm", [false, false])).toBeNull();
  });

  it("later is a deny that says so; decline is a plain deny", () => {
    expect(proposalAnswer(card, "later", [true, false])).toEqual({ decision: "deny", action: "later", choices: null });
    expect(proposalAnswer(card, "decline", [true, false])).toEqual({ decision: "deny", action: null, choices: null });
  });

  it("open_window is an allow with that action and no rows", () => {
    expect(proposalAnswer(card, "open_window", [])).toEqual({ decision: "allow", action: "open_window", choices: null });
  });

  it("a card without a picker sends no choices", () => {
    const plain = proposalOf({ proposal: { ...exposeCard, options: null } })!;
    expect(proposalAnswer(plain, "confirm", [])).toEqual({ decision: "allow", action: null, choices: null });
  });
});

describe("card facts", () => {
  it("knows when it has expired and reserves its rows", () => {
    const card = proposalOf({ proposal: { ...exposeCard, expiresAt: "2026-12-08T09:00:00Z", localOnly: true } })!;
    expect(proposalExpired(card, NOW)).toBe(true);
    const view = proposalView(card, NOW);
    expect(view.expiry).toContain("expired");
    expect(view.localOnly).toContain("this PC");
    // border 2 + title + from + 1 line + note + 2 options + localOnly + expiry + hints
    expect(proposalCardRows(card, NOW)).toBe(2 + 1 + 1 + 1 + 1 + 2 + 1 + 1 + 1);
  });

  it("a secure link prints where the form is and never asks for a secret", () => {
    const card = proposalOf({
      proposal: {
        ...exposeCard,
        kind: "preset_connect",
        options: null,
        localOnly: true,
        secureLink: { kind: "settings", deepLink: "snowpea://settings/jarvis/connect/google", webPath: "/web/#/settings/jarvis/connect/google", localOnly: true },
      },
    })!;
    expect(proposalView(card, NOW).link).toContain("snowpea://settings/jarvis/connect/google");
  });
});

describe("/jarvis setup and /jarvis briefing", () => {
  it("parses them", () => {
    expect(parseJarvisCommand("/jarvis setup")).toEqual({ kind: "setup", mode: "restart" });
    expect(parseJarvisCommand("/jarvis setup status")).toEqual({ kind: "setup", mode: "status" });
    expect(parseJarvisCommand("/jarvis setup all")).toEqual({ kind: "setup", mode: "all" });
    expect(parseJarvisCommand("/jarvis briefing")).toEqual({ kind: "briefing" });
    expect(parseJarvisCommand("/jarvis setup nope")).toMatchObject({ kind: "invalid" });
    expect(parseJarvisCommand("/jarvis briefing now")).toMatchObject({ kind: "invalid" });
    expect(jarvisSubCommands("/jarvis se").map((c) => c.name)).toContain("jarvis setup");
  });

  it("is gated by its own capability", () => {
    expect(hasOnboarding(["jarvis"])).toBe(false);
    expect(hasOnboarding(["jarvisOnboarding"])).toBe(true);
    expect(hasProjectBriefings(undefined)).toBe(false);
    expect(hasProjectBriefings(["jarvisProjectBriefings"])).toBe(true);
  });

  it("lists the steps with their states and the next one", () => {
    const lines = onboardingLines(
      {
        steps: {
          projects: { state: "done" },
          messenger: { state: "done", auto: true },
          google: { state: "later", remindAfter: "2026-12-08T12:00:00Z" },
          briefing: { state: "pending" },
          browser: { state: "skipped" },
        },
        next: "briefing",
      },
      NOW,
    ).join("\n");
    expect(lines).toContain("[x] projects");
    expect(lines).toContain("messenger — done (detected)");
    expect(lines).toContain("[~] google — later (reminder in 2 h)");
    expect(lines).toContain("[ ] briefing — pending");
    expect(lines).toContain("[-] browser — skipped");
    expect(lines).toContain("Next: briefing");
  });

  it("lists the global briefing and one entry per project", () => {
    const lines = briefingLines(
      {
        enabled: true,
        schedule: "0 8 * * *",
        sections: ["sessions", "mail"],
        nextRunAt: "2026-12-08T22:00:00Z",
        projects: [
          { project: "/w/a", name: "alpha", enabled: true, exposed: true, schedule: "30 9 * * 1-5", sections: ["changes"], instructions: "what shipped" },
          { project: "/w/b", name: "beta", enabled: false, exposed: false, schedule: null },
        ],
      },
      NOW,
    ).join("\n");
    expect(lines).toContain("Briefing: on · `0 8 * * *`");
    expect(lines).toContain("alpha — on · `30 9 * * 1-5`");
    expect(lines).toContain("beta — off, hidden from Jarvis · inside the global briefing");
    expect(briefingLines({ enabled: false, projects: [] }, NOW).join("\n")).toContain("No project has its own briefing.");
  });
});

describe("/jarvis projects", () => {
  const projects = [
    { name: "alpha", root: "/w/alpha", exposed: true, exposedBy: "person" },
    { name: "beta", root: "/w/beta", exposed: false, hiddenBy: "not_exposed", aliases: ["b"] },
    { name: "betamax", root: "/w/betamax", exposed: false, hiddenBy: "project_settings" },
    { name: "child", root: "/w/alpha/child", exposed: false, hiddenBy: "/w/hidden" },
  ];

  it("parses list, expose and hide", () => {
    expect(parseJarvisCommand("/jarvis projects")).toEqual({ kind: "projects", action: "list", target: null });
    expect(parseJarvisCommand("/jarvis projects expose my app")).toEqual({ kind: "projects", action: "expose", target: "my app" });
    expect(parseJarvisCommand("/jarvis projects hide beta")).toEqual({ kind: "projects", action: "hide", target: "beta" });
    expect(parseJarvisCommand("/jarvis projects expose")).toMatchObject({ kind: "invalid" });
    expect(hasProjectExposure(["jarvisProjectExposure"])).toBe(true);
    expect(hasProjectExposure(["jarvis"])).toBe(false);
  });

  it("lists exposed and hidden projects with the reason", () => {
    const text = projectLines(projects).join("\n");
    expect(text).toContain("Jarvis sees 1 project, 3 hidden.");
    expect(text).toContain("+ alpha — /w/alpha");
    expect(text).toContain("- beta — not exposed yet");
    expect(text).toContain("- betamax — its own settings say jarvis.expose is false");
    expect(text).toContain("- child — hidden by the project above it (/w/hidden)");
  });

  it("finds a project by name, alias or root; a shared prefix is ambiguous", () => {
    expect((findProject(projects, "ALPHA") as any).root).toBe("/w/alpha");
    expect((findProject(projects, "b") as any).root).toBe("/w/beta");
    expect((findProject(projects, "/w/betamax") as any).name).toBe("betamax");
    expect((findProject(projects, "bet") as any)).toBe("ambiguous");
    expect(findProject(projects, "zzz")).toBeNull();
  });
});
