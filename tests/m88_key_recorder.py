"""Test helper: put the tty in raw mode and append every byte received to a file.

Usage: ``python m88_key_recorder.py OUTFILE``.  Writes ``ready`` to
``OUTFILE.ready`` once raw mode is on; received bytes are appended to OUTFILE
as they arrive (hex, one line per read).
"""

import os
import sys
import tty

out = sys.argv[1]
tty.setraw(0)
with open(out + ".ready", "w") as ready:
    ready.write("ready")
while True:
    data = os.read(0, 64)
    if not data:
        break
    with open(out, "a") as handle:
        handle.write(data.hex() + "\n")
