/**
 * A masked one-line prompt for a one-time code (M90 §9.6.6, V5). The typed text
 * lives only in this component's state: it is drawn as dots, is never put in the
 * chat draft, the history or a transcript note, and goes to the caller once on
 * Enter. Esc cancels. While it is up it owns the keyboard.
 */

import React, { useState } from "react";
import { Box, Text, useInput } from "ink";

import { MASK_CHAR } from "./QuestionPrompt.js";

export function CodePrompt({
  question,
  onSubmit,
  isActive = true,
}: {
  question: string;
  onSubmit: (code: string | null) => void;
  isActive?: boolean;
}): React.ReactElement {
  const [typed, setTyped] = useState("");
  useInput(
    (input, key) => {
      if (key.escape) return onSubmit(null);
      if (key.return) return onSubmit(typed);
      if (key.backspace || key.delete) return setTyped((value) => value.slice(0, -1));
      if (key.ctrl || key.meta || key.tab || key.upArrow || key.downArrow || key.leftArrow || key.rightArrow) return;
      // A paste arrives as one chunk; only printable characters are taken.
      const clean = input.replace(/[^\x20-\x7e]/g, "");
      if (clean) setTyped((value) => (value + clean).slice(0, 64));
    },
    { isActive },
  );
  return (
    <Box flexDirection="column">
      <Text bold>{question}</Text>
      <Text>
        {MASK_CHAR.repeat(typed.length)}
        <Text inverse> </Text>
      </Text>
      <Text dimColor>Enter sends it once and forgets it. Esc cancels.</Text>
    </Box>
  );
}
