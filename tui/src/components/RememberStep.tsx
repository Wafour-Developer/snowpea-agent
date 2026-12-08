/**
 * The "remember this answer" step (M90 §18.5): shown after the person has chosen
 * an answer, before it is sent. Where it applies first (not at all is the default
 * and Esc), then for how long (30 days is the default row). Everywhere is offered
 * to a local person only. The result goes to `onDone` once: `null` for no.
 */

import React, { useState } from "react";
import { Box, Text } from "ink";

import { EXPIRIES, SCOPE_LABELS, rememberParam, rememberScopes, type Remember, type RememberScope } from "../slash/remember.js";
import { ConfirmMenu, type ConfirmOption } from "./ConfirmMenu.js";

export function RememberStep({
  local,
  onDone,
  isActive = true,
}: {
  local: boolean;
  onDone: (remember: Remember | null) => void;
  isActive?: boolean;
}): React.ReactElement {
  const [scope, setScope] = useState<RememberScope | null>(null);
  if (scope === null) {
    const options: ConfirmOption<RememberScope | null>[] = [
      { label: "No, just this once", value: null, shortcut: "n" },
      ...rememberScopes(local).map((value, index) => ({ label: `Remember: ${SCOPE_LABELS[value]}`, value, shortcut: String(index + 1) })),
    ];
    return (
      <Box flexDirection="column">
        <Text bold>Remember this answer for similar requests?</Text>
        <Text dimColor>Jarvis may cite it when the same request comes again. /jarvis decisions shows and revokes it.</Text>
        <ConfirmMenu<RememberScope | null>
          options={options}
          initialIndex={0}
          escapeValue={null}
          isActive={isActive}
          onChoose={(value) => (value === null ? onDone(null) : setScope(value))}
        />
      </Box>
    );
  }
  const options: ConfirmOption<(typeof EXPIRIES)[number]["value"] | null>[] = EXPIRIES.map((e, index) => ({ label: e.label, value: e.value, shortcut: String(index + 1) }));
  return (
    <Box flexDirection="column">
      <Text bold>Remember it for how long? ({SCOPE_LABELS[scope].toLowerCase()})</Text>
      <ConfirmMenu<(typeof EXPIRIES)[number]["value"] | null>
        options={options}
        initialIndex={0}
        escapeValue={null}
        isActive={isActive}
        onChoose={(value) => onDone(value === null ? null : rememberParam(scope, value))}
      />
    </Box>
  );
}
