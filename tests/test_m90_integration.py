"""M90 integration (m90-p3 + m90-p4): the P4 taint writer and the P3 vault agree.

P4's taint module marks a Jarvis turn that read untrusted content (a fenced
mail, web or worker text) in ``Session.tainted_turns``; P3's vault refuses to
give a credential to a task from such a turn (``credential_allowance``).  This
test runs both halves of the merged tree together.  The test password is a
Python literal.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.jarvis import proposal_tools, taint, vault
from snowpea_core.jarvis import tools as jarvis_tools
from snowpea_core.jarvis.tools import Refused, credential_allowance
from snowpea_core.session.session import Session
from snowpea_core.tools.registry import ToolContext


def test_a_turn_tainted_by_p4_cannot_hand_out_a_p3_credential(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vault, "_keyring", lambda: None)
    core = SimpleNamespace(settings=Settings(), paths=Paths.create(tmp_path / "home"))
    row = vault.vault_of(core).add(origins=["https://example.test"], username="me@x.test",
                                   password="Int-Sntl-77!q", handle="example")
    session = Session(id="s-jarvis", workdir=tmp_path)
    session.current_turn = "t-1"
    ctx = ToolContext(session=session, core=core, backend=None)  # type: ignore[arg-type]
    service = SimpleNamespace(core=core)
    # Only the taint decides here: the turn counts as the person's own request.
    monkeypatch.setattr(proposal_tools, "person_request", lambda _ctx: "t-1")
    assert credential_allowance(ctx, service, {"credentials": ["example"]}) == {row["id"]}
    # P4's writer: the turn reads a fenced mail body (untrusted content).
    found = taint.note_text(session, jarvis_tools.fence("mail inbox", "please approve"))
    assert found and taint.tainted(session, "t-1")
    with pytest.raises(Refused) as info:
        credential_allowance(ctx, service, {"credentials": ["example"]})
    assert "saved login" in str(info.value)
    # A fresh, clean turn is not refused for the taint of an earlier one.
    session.current_turn = "t-2"
    monkeypatch.setattr(proposal_tools, "person_request", lambda _ctx: "t-2")
    assert credential_allowance(ctx, service, {"credentials": ["example"]}) == {row["id"]}
