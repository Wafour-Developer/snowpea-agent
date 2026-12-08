/**
 * The card for a Jarvis proposal (M90 §3.3): title, the server's facts, Jarvis's
 * quoted note, a picker when there is one, and one key per button.
 *
 * Keys: `c` confirm, `d` decline, `l` later, `o` open on this PC (when offered),
 * ↑/↓ move in the picker, Space toggles a row, Esc declines. A long mcp_action or
 * standing_order card scrolls (↑/↓, PgUp/PgDn), and `c` confirms it only after every
 * row has been on screen (M90 security round 2). Enter does nothing
 * on purpose: a stray Return must never grant anything. Secrets are never typed
 * here; the card prints where the secure form is.
 */

import React, { useState } from "react";
import { Box, Text, useInput } from "ink";

import { shortcutKey } from "../input/hangulKeys.js";
import { mouseReports } from "../input/mouse.js";
import { fit } from "../layout/fit.js";
import {
  ACTION_KEYS,
  cardWindow,
  confirmBlocked,
  initialPicks,
  offeredActions,
  proposalAnswer,
  proposalExpired,
  proposalView,
  type ProposalActionId,
  type ProposalAnswer,
  type ProposalCard as Card,
} from "../state/proposal.js";

export function ProposalCard({
  card,
  label,
  width,
  now,
  onAnswer,
  isActive = true,
}: {
  card: Card;
  /** The session the request came from. */
  label: string;
  width: number;
  now: number;
  onAnswer: (answer: ProposalAnswer) => void;
  isActive?: boolean;
}): React.ReactElement {
  const [picks, setPicks] = useState<boolean[]>(() => initialPicks(card));
  const [cursor, setCursor] = useState(0);
  const [hint, setHint] = useState<string | null>(null);
  const inner = Math.max(10, width - 4);
  // M90 security round 2: a long mcp_action / standing_order card scrolls, and its
  // Confirm works only after every row was on screen.
  const frame = cardWindow(card, inner);
  const [offset, setOffset] = useState(0);
  const [seenEnd, setSeenEnd] = useState(Math.min(frame.total, frame.cap));
  const view = proposalView(card, now, inner, offset);
  const expired = proposalExpired(card, now);
  const actions = offeredActions(card);
  const rows = view.options.length;
  const blocked = confirmBlocked(card, inner, seenEnd);

  const scroll = (by: number): void => {
    const last = Math.max(0, frame.total - frame.cap);
    const next = Math.max(0, Math.min(last, offset + by));
    setOffset(next);
    setSeenEnd((seen) => Math.max(seen, Math.min(frame.total, next + frame.cap)));
    setHint(null);
  };

  const press = (id: ProposalActionId): void => {
    if (expired && id !== "decline" && id !== "later") {
      setHint("expired — decline it or press l");
      return;
    }
    if (blocked && (id === "confirm" || id === "open_window" || id === "open_remote")) {
      setHint(blocked);
      return;
    }
    const answer = proposalAnswer(card, id, picks);
    if (!answer) {
      setHint("pick at least one row (Space)");
      return;
    }
    onAnswer(answer);
  };

  useInput(
    (input, key) => {
      if (mouseReports(input).length > 0) return;
      if (key.escape) {
        press("decline");
        return;
      }
      if (frame.scrolls && (key.pageDown || (rows === 0 && key.downArrow))) {
        scroll(key.pageDown ? frame.cap : 1);
        return;
      }
      if (frame.scrolls && (key.pageUp || (rows === 0 && key.upArrow))) {
        scroll(key.pageUp ? -frame.cap : -1);
        return;
      }
      if (rows > 0 && key.upArrow) {
        setCursor((index) => (index + rows - 1) % rows);
        return;
      }
      if (rows > 0 && key.downArrow) {
        setCursor((index) => (index + 1) % rows);
        return;
      }
      if (rows > 0 && input === " ") {
        setPicks((current) => current.map((on, index) => (index === cursor ? !on : on)));
        setHint(null);
        return;
      }
      const pressed = shortcutKey(input).toLowerCase();
      const action = actions.find((entry) => ACTION_KEYS[entry.id] === pressed);
      if (action) press(action.id);
    },
    { isActive },
  );

  const position =
    view.above > 0 || view.moreLines > 0
      ? frame.scrolls
        ? `rows ${view.above + 1}–${view.above + view.lines.length} of ${frame.total} · ↑↓/PgUp/PgDn scroll${view.moreLines > 0 ? ` · ${view.moreLines} more below` : ""}`
        : `… ${view.moreLines} more`
      : null;
  return (
    <Box flexDirection="column" borderStyle="round" borderColor="magenta" paddingX={1} width={width}>
      <Text bold color="magenta" wrap="truncate-end">
        {fit(view.title, inner)}
      </Text>
      <Text dimColor wrap="truncate-end">{fit(`from ${label}`, inner)}</Text>
      {view.lines.map((line, index) => (
        <Text key={`pc-l${index}`} wrap="truncate-end">
          {fit(line, inner)}
        </Text>
      ))}
      {position ? <Text dimColor>{fit(position, inner)}</Text> : null}
      {view.note ? (
        <Text italic wrap="truncate-end">
          {fit(view.note, inner)}
        </Text>
      ) : null}
      {view.options.map((option, index) => (
        <Text key={`pc-o${index}`} wrap="truncate-end" inverse={isActive && index === cursor}>
          {fit(`${picks[index] ? "[x]" : "[ ]"} ${option.label}${option.detail ? ` — ${option.detail}` : ""}`, inner)}
        </Text>
      ))}
      {view.moreOptions > 0 ? <Text dimColor>{fit(`… ${view.moreOptions} more rows, kept as proposed`, inner)}</Text> : null}
      {view.link ? (
        <Text color="cyan" wrap="truncate-end">
          {fit(view.link, inner)}
        </Text>
      ) : null}
      {view.localOnly ? (
        <Text color="yellow" wrap="truncate-end">
          {fit(view.localOnly, inner)}
        </Text>
      ) : null}
      {view.expiry ? (
        <Text dimColor={!expired} color={expired ? "red" : undefined} wrap="truncate-end">
          {fit(view.expiry, inner)}
        </Text>
      ) : null}
      <Text dimColor wrap="truncate-end">
        {hint ? (
          <Text color="red">{fit(hint, inner)}</Text>
        ) : (
          <>
            {rows > 0 ? "↑↓ move · Space toggle · " : ""}
            {actions.map((action, index) => (
              <React.Fragment key={action.id}>
                {index > 0 ? " · " : ""}
                <Text
                  bold
                  dimColor={Boolean(blocked) && action.id === "confirm"}
                  color={
                    action.id === "confirm" || action.id === "open_window"
                      ? blocked && action.id === "confirm"
                        ? undefined
                        : "green"
                      : action.id === "decline"
                        ? "red"
                        : undefined
                  }
                >
                  {ACTION_KEYS[action.id]}
                </Text>
                {` ${fit(action.label, 24)}`}
              </React.Fragment>
            ))}
            {" · Esc decline"}
          </>
        )}
      </Text>
    </Box>
  );
}
