/**
 * Jarvis proposal cards (M90 §3.3, capability `jarvisProposals`).
 *
 * A proposal rides an ordinary person-only approval: `request.proposal` holds
 * the server-written title, facts, picker and buttons. This module is the
 * pure half of the TUI's card: what it shows, which keys it offers and what
 * `approval.respond` carries for each. An older client never reads it and
 * shows the generic person-only prompt; an unknown `kind` draws like any other
 * card, because everything on it is data.
 *
 * Nothing here is markup: Jarvis's note and every server line are drawn as
 * literal text (the TUI boundary has already stripped control sequences).
 */

import { formatRemaining } from "./jarvis.js";
import { graphemes, textWidth } from "../layout/text-width.js";

export type ProposalActionId = "confirm" | "decline" | "later" | "open_window" | "open_remote";

export interface ProposalAction {
  id: ProposalActionId;
  label: string;
  personOnly: boolean;
}

export interface ProposalOption {
  label: string;
  detail: string | null;
  picked: boolean;
}

export interface ProposalCard {
  id: string;
  kind: string;
  title: string;
  lines: string[];
  note: string | null;
  options: ProposalOption[] | null;
  actions: ProposalAction[];
  localOnly: boolean;
  expiresAt: string;
  secureLink: { deepLink: string | null; webPath: string | null; localOnly: boolean } | null;
}

/** The request fields a card reads (a structural subset of `ApprovalRequestParams`). */
export interface ProposalSource {
  proposal?: unknown;
}

const KNOWN_ACTIONS: readonly ProposalActionId[] = ["confirm", "decline", "later", "open_window", "open_remote"];

/** Most fact lines and picker rows a card draws; more are summarised so the prompt keeps a fixed height. */
export const MAX_CARD_LINES = 8;
export const MAX_CARD_OPTIONS = 8;

/**
 * Cards whose fact lines carry typed-JSON arguments (an MCP call, a standing order's
 * constraints): drawn wrapped, never cut off at the edge, so the person reads all
 * of what they confirm. More rows are allowed for them.
 */
const WRAPPED_KINDS: ReadonlySet<string> = new Set(["mcp_action", "standing_order"]);
export const MAX_WRAPPED_ROWS = 24;

/** `line` broken into rows of at most `width` cells, keeping its indentation (a hard break inside a long token). */
export function wrapCardLine(line: string, width: number): string[] {
  const flat = line.replace(/[\r\t]+/g, " ");
  const parts = flat.split("\n");
  const rows: string[] = [];
  for (const part of parts) {
    const indent = /^ */.exec(part)![0].slice(0, Math.max(0, Math.floor(width / 2)));
    const room = Math.max(4, width - indent.length - 2);
    let row = "";
    let used = 0;
    let first = true;
    const flush = (): void => {
      rows.push(first ? row : `${indent}  ${row}`);
      first = false;
      row = "";
      used = 0;
    };
    // Break at the last space inside the row when there is one, else inside the token.
    for (const g of graphemes(part)) {
      const limit = first ? Math.max(4, width) : room;
      if (used + g.width > limit) {
        const cut = row.lastIndexOf(" ");
        if (cut > 0 && cut > row.length / 3 && g.text !== " ") {
          const keep = row.slice(0, cut);
          const carry = row.slice(cut + 1);
          row = keep;
          flush();
          row = carry;
          used = textWidth(carry);
        } else {
          flush();
        }
      }
      if (g.text === " " && row === "" && !first) continue;
      row += g.text;
      used += g.width;
    }
    flush();
  }
  return rows;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

/** The card of a request, or null when it carries no (usable) proposal. */
export function proposalOf(request: ProposalSource | null | undefined): ProposalCard | null {
  const raw = request?.proposal as Record<string, unknown> | null | undefined;
  if (!raw || typeof raw !== "object") return null;
  const title = str(raw["title"]);
  if (!title) return null;
  const actionsRaw = Array.isArray(raw["actions"]) ? (raw["actions"] as unknown[]) : [];
  const actions: ProposalAction[] = [];
  for (const item of actionsRaw) {
    const entry = item as Record<string, unknown> | null;
    const id = entry?.["id"] as ProposalActionId | undefined;
    if (!id || !KNOWN_ACTIONS.includes(id) || actions.some((action) => action.id === id)) continue;
    actions.push({ id, label: str(entry?.["label"]) ?? id, personOnly: entry?.["personOnly"] === true });
  }
  // A card that names no buttons still confirms or declines, as the generic prompt does.
  if (actions.length === 0) {
    actions.push({ id: "confirm", label: "Confirm", personOnly: true }, { id: "decline", label: "Decline", personOnly: false });
  }
  const optionsRaw = Array.isArray(raw["options"]) ? (raw["options"] as unknown[]) : null;
  const options: ProposalOption[] | null =
    optionsRaw && optionsRaw.length > 0
      ? optionsRaw.map((item) => {
          const entry = (item ?? {}) as Record<string, unknown>;
          return { label: str(entry["label"]) ?? "(unnamed)", detail: str(entry["detail"]), picked: entry["picked"] === true };
        })
      : null;
  const link = raw["secureLink"] as Record<string, unknown> | null | undefined;
  return {
    id: str(raw["id"]) ?? "",
    kind: str(raw["kind"]) ?? "unknown",
    title,
    lines: Array.isArray(raw["lines"]) ? (raw["lines"] as unknown[]).filter((line): line is string => typeof line === "string") : [],
    note: str(raw["note"]),
    options,
    actions,
    localOnly: raw["localOnly"] === true,
    expiresAt: str(raw["expiresAt"]) ?? "",
    secureLink: link && typeof link === "object"
      ? { deepLink: str(link["deepLink"]), webPath: str(link["webPath"]), localOnly: link["localOnly"] === true }
      : null,
  };
}

/** One key per button the TUI can answer. `open_remote` is the remote-login hand-off and has no meaning here. */
export const ACTION_KEYS: Record<ProposalActionId, string> = {
  confirm: "c",
  decline: "d",
  later: "l",
  open_window: "o",
  open_remote: "",
};

/**
 * Kinds the person sets off themselves from whatever session they are in (a
 * login typed into a chat): the card follows them there, wherever Jarvis runs.
 */
const FOLLOWS_THE_PERSON: ReadonlySet<string> = new Set(["credential_confirm"]);

/**
 * True when `entry` is a Jarvis proposal raised in another session (Jarvis's
 * own): an ordinary session does not hand its prompt to it or list it with its
 * approvals — one line says something waits, and Ctrl+W or `/jarvis waiting`
 * answers it. Before, every session the person opened drew the same consent
 * card over its input until someone answered it.
 * A request naming no session (older daemons), or this one, is drawn here.
 */
export function proposalElsewhere(
  entry: (ProposalSource & { sessionId?: string | null }) | null | undefined,
  sessionId: string | null | undefined,
): boolean {
  if (!entry || !sessionId) return false;
  const card = proposalOf(entry);
  if (!card) return false;
  if (!entry.sessionId || entry.sessionId === sessionId) return false;
  return !FOLLOWS_THE_PERSON.has(card.kind);
}

/** The line an ordinary session shows for proposals waiting in Jarvis's session, or null. */
export function proposalsElsewhereLine(count: number): string | null {
  if (count <= 0) return null;
  const what = count === 1 ? "a proposal" : `${count} proposals`;
  return `Jarvis has ${what} waiting for you — Ctrl+W or /jarvis waiting to answer`;
}

export function offeredActions(card: ProposalCard): ProposalAction[] {
  return card.actions.filter((action) => action.id !== "open_remote");
}

/** True once the card has lapsed unanswered (an expired proposal can no longer be confirmed). */
export function proposalExpired(card: ProposalCard, now: number): boolean {
  if (!card.expiresAt) return false;
  const at = Date.parse(card.expiresAt);
  return Number.isFinite(at) && at <= now;
}

/** The rows picked when the card opens. */
export function initialPicks(card: ProposalCard): boolean[] {
  return (card.options ?? []).map((option) => option.picked);
}

/** What `approval.respond` carries for a press, or null when the press cannot be sent yet. */
export interface ProposalAnswer {
  decision: "allow" | "deny";
  action: ProposalActionId | null;
  choices: number[] | null;
}

export function proposalAnswer(card: ProposalCard, action: ProposalActionId, picks: readonly boolean[]): ProposalAnswer | null {
  const decision = action === "decline" || action === "later" ? "deny" : "allow";
  let choices: number[] | null = null;
  if (decision === "allow" && card.options && action === "confirm") {
    choices = picks.flatMap((on, index) => (on ? [index] : []));
    if (choices.length === 0) return null; // the picker needs at least one row
  }
  // Plain confirm and decline need no `action`; the others say which button it was.
  const named = action === "confirm" || action === "decline" ? null : action;
  return { decision, action: named, choices };
}

/** The secure-link line: the settings path, never a form in the terminal. */
export function secureLinkLine(card: ProposalCard): string | null {
  const link = card.secureLink;
  if (!link) return null;
  const where = link.deepLink ?? link.webPath;
  if (!where) return null;
  return `Secrets go in the app, not here: ${where}`;
}

/** Everything the card draws, as plain rows (the component only styles them). */
export interface ProposalView {
  title: string;
  lines: string[];
  note: string | null;
  options: { label: string; detail: string | null }[];
  link: string | null;
  localOnly: string | null;
  expiry: string;
  moreLines: number;
  moreOptions: number;
  /** Rows scrolled past above the window (scrolling cards only). */
  above: number;
}

function cardRows(card: ProposalCard, width?: number): { all: string[]; cap: number; scrolls: boolean } {
  const wrapped = width !== undefined && WRAPPED_KINDS.has(card.kind);
  const all = wrapped ? card.lines.flatMap((line) => wrapCardLine(line, width)) : card.lines;
  const cap = wrapped ? MAX_WRAPPED_ROWS : MAX_CARD_LINES;
  return { all, cap, scrolls: wrapped && all.length > cap };
}

/** Wrapped rows of `card` at `width`, and how many fit in its window. */
export function cardWindow(card: ProposalCard, width?: number): { total: number; cap: number; scrolls: boolean } {
  const { all, cap, scrolls } = cardRows(card, width);
  return { total: all.length, cap, scrolls };
}

/**
 * Why Confirm does nothing yet, or null (M90 security round 2). An mcp_action or
 * standing_order card longer than its window is confirmed only after the person has
 * scrolled through every row: `seenEnd` is the furthest row they had on screen.
 */
export function confirmBlocked(card: ProposalCard, width: number | undefined, seenEnd: number): string | null {
  const { total, scrolls } = cardWindow(card, width);
  if (!scrolls || seenEnd >= total) return null;
  return `${total - seenEnd} rows not seen yet — scroll to the end (↓ / PgDn) before confirming`;
}

export function proposalView(card: ProposalCard, now: number, width?: number, offset = 0): ProposalView {
  const left = formatRemaining(card.expiresAt, now);
  const { all, cap, scrolls } = cardRows(card, width);
  const start = scrolls ? Math.max(0, Math.min(offset, all.length - cap)) : 0;
  return {
    above: start,
    title: card.title,
    lines: all.slice(start, start + cap),
    note: card.note ? `Jarvis says: “${card.note.replace(/\s+/g, " ")}”` : null,
    options: (card.options ?? []).slice(0, MAX_CARD_OPTIONS).map((option) => ({ label: option.label, detail: option.detail })),
    link: secureLinkLine(card),
    localOnly: card.localOnly ? "Finish this at this PC: only a person here can confirm it." : null,
    expiry: proposalExpired(card, now) ? "expired — it can no longer be confirmed" : left ? `expires in ${left}` : "",
    moreLines: Math.max(0, all.length - start - cap),
    moreOptions: Math.max(0, (card.options ?? []).length - MAX_CARD_OPTIONS),
  };
}

/** Rows the card occupies (border, title, from-line, content, hint), so the layout reserves them. */
export function proposalCardRows(card: ProposalCard, now: number, width?: number): number {
  const view = proposalView(card, now, width);
  return (
    2 + // border
    1 + // title
    1 + // from
    view.lines.length +
    (view.moreLines > 0 || view.above > 0 ? 1 : 0) + // "… more" / the scroll position

    (view.note ? 1 : 0) +
    view.options.length +
    (view.moreOptions > 0 ? 1 : 0) +
    (view.link ? 1 : 0) +
    (view.localOnly ? 1 : 0) +
    (view.expiry ? 1 : 0) +
    1 // key hints
  );
}
