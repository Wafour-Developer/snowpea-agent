"""PTY + pyte: the full-screen TUI shows the answer tail after turn.done.

Vitest captures one Ink frame into a file (see PYTE_CAPTURE in
tui/test/transcript-tail-visible.test.tsx); this test feeds those bytes through
pyte at three terminal sizes — the same check as the vitest suite, on a pty
emulator.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pyte
import pytest

REPO = Path(__file__).resolve().parents[1]
TUI = REPO / "tui"
MARKER = "⟪PTY-TAIL-MARKER⟫"

# Vitest writes the frame; jobs without node (CI `unit`) skip, sdk-contract runs it.
pytestmark = pytest.mark.skipif(
    shutil.which("npm") is None or not (REPO / "node_modules" / ".bin" / "vitest").exists(),
    reason="needs npm ci (node_modules) for the vitest capture",
)


def _screen_text(data: bytes, cols: int, rows: int) -> list[str]:
    screen = pyte.Screen(cols, rows)
    stream = pyte.Stream(screen)
    stream.feed(data.decode("utf-8", errors="replace"))
    return [screen.display[y] for y in range(screen.lines)]


@pytest.mark.parametrize("cols,rows", [(80, 24), (120, 40), (200, 50)])
def test_answer_tail_visible_after_turn_done_pyte(
    cols: int, rows: int, tmp_path: Path,
) -> None:
    """Last answer line is on the pyte screen once the turn finishes."""
    capture = tmp_path / f"{cols}x{rows}.ansi"
    # Ink writes no live frames when CI is set (is-in-ci), and GitHub sets it.
    env = {
        **{k: v for k, v in os.environ.items() if k != "CI"},
        "PYTE_CAPTURE": str(capture),
        "PYTE_COLS": str(cols),
        "PYTE_ROWS": str(rows),
    }
    subprocess.run(
        [
            "npm",
            "test",
            "--",
            "--run",
            "transcript-tail-visible",
            "-t",
            "writes terminal bytes for pyte",
        ],
        cwd=TUI,
        env=env,
        check=True,
        timeout=120,
    )
    assert capture.is_file(), "vitest did not write PYTE_CAPTURE"
    data = capture.read_bytes()
    lines = _screen_text(data, cols, rows)
    visible = "\n".join(lines)
    assert MARKER in visible, f"tail marker missing at {cols}x{rows}"
    marker_row = next((i for i, line in enumerate(lines) if MARKER in line), -1)
    # Above the agent hint and status rows, not buried under the composer.
    around = visible[max(0, marker_row - 1) : marker_row + 2]
    assert marker_row <= rows - 4, f"marker on row {marker_row}: {around}"