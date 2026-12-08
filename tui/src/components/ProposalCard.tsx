/**
 * The card for a Jarvis proposal (M90 §3.3): title, the server's facts, Jarvis's
 * quoted note, a picker when there is one, and one key per button.
 *
 * Keys: `c` confirm, `d` decline, `l` later, `o` open on this PC (when offered),
 * ↑/↓ move in the picker, Space toggles a row, Esc declines. Enter does nothing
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
  const view = proposalView(card, now, Math.max(10, width - 4));
  const expired = proposalExpired(card, now);
  const actions = offeredActions(card);
  const rows = view.options.length;

  const press = (id: ProposalActionId): void => {
    if (expired && id !== "decline" && id !== "later") {
      setHint("expired — decline it or press l");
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

  const inner = Math.max(10, width - 4);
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
      {view.moreLines > 0 ? <Text dimColor>{fit(`… ${view.moreLines} more`, inner)}</Text> : null}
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
                <Text bold color={action.id === "confirm" || action.id === "open_window" ? "green" : action.id === "decline" ? "red" : undefined}>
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
