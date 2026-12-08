"""M90 WP4: project exposure (§5) — new projects hidden from Jarvis until the person
exposes them; names only for hidden ones; the project_expose proposal; the central,
tamper-guarded ``exposure.json``; ``jarvis.project.expose``; the migration (§5.1b).

A real in-process daemon on a throwaway home and a provider that echoes; no model
and no messenger is contacted.  Every test here sees the real rule (marker
``real_exposure``); the older suites keep the pre-M90 default (tests/conftest.py).
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from _support import make_shared_daemon as make_daemon

from snowpea_core.providers.base import ChatMessage, StreamEvent, Usage
from snowpea_core.server import errors, protocol
from snowpea_core.server.errors import RpcError
from snowpea_core.session.history import message_text
from snowpea_core.tools.registry import ToolContext

pytestmark = pytest.mark.real_exposure

TIMEOUT = 10.0


class _Echo:
    vendor = "fake"
    model = "fake-1"

    async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
        last = (message_text(messages[-1]).splitlines() or [""])[0]
        yield StreamEvent(kind="usage", usage=Usage(input_tokens=5, output_tokens=2))
        yield StreamEvent(kind="text_delta", text=f"echo {last}")
        yield StreamEvent(kind="done", stop_reason="end_turn")


def _person(kind: str = "tui", *, remote: bool = False) -> Any:
    return SimpleNamespace(authenticated=True, closed=False, client_kind=kind,
                           remote_login=remote, client_version="0.3.0",
                           client_id=f"{kind}-1", surface_id=f"{kind}-s", locale=None)


class Rig:
    def __init__(self, daemon: Any, tmp: Path) -> None:
        self.daemon = daemon
        self.core = daemon.core
        self.tmp = tmp
        self.told: list[str] = []
        self.outputs: list[str] = []

    @property
    def service(self) -> Any:
        return self.core.jarvis

    async def project(self, name: str, *, settings: dict[str, Any] | None = None) -> str:
        """A project root snowpea knows (a live session in it); its canonical path."""
        root = self.tmp / name
        root.mkdir(parents=True, exist_ok=True)
        if settings is not None:
            (root / ".snowpea").mkdir(exist_ok=True)
            (root / ".snowpea" / "settings.json").write_text(json.dumps(settings))
        session = await self.core.sessions.create(root, mode="auto")
        await self.service.projects.roots()
        return str(session.workdir)

    async def jarvis_on(self) -> Any:
        await self.service.enable()
        session = self.service.session()
        assert session is not None

        async def tell(text: str, **_: Any) -> bool:
            self.told.append(text)
            return True

        self.service.deliver_wake = tell
        return session

    def turn(self, origin: str) -> Any:
        jarvis = self.service.session()
        turn = f"t-{origin}-{len(jarvis.turn_origins)}"
        jarvis.current_turn = turn
        jarvis.turn_origins[turn] = origin
        if origin == "human":
            # A local person's request (review #8: the origin label alone is not enough).
            from snowpea_core.server.person_gate import CallerSnapshot

            jarvis.turn_callers[turn] = CallerSnapshot(kind="person")  # type: ignore[arg-type]
        return jarvis

    async def tool(self, name: str, args: dict[str, Any], *, origin: str = "human") -> Any:
        jarvis = self.turn(origin)
        ctx = ToolContext(session=jarvis, core=self.core, backend=None)  # type: ignore[arg-type]
        result = await jarvis.session_tools[name].run(ctx, args)
        self.outputs.append(str(result.output or "") + str(result.error or ""))
        return result

    def pending(self) -> list[Any]:
        return [r for r in self.core.approvals.list() if r.proposal is not None]

    async def settled(self, proposal_id: str, state: str) -> Any:
        from snowpea_core.jarvis import proposals

        for _ in range(int(TIMEOUT / 0.02)):
            record = proposals.desk_of(self.service).book.get(proposal_id)
            if record is not None and record.state == state:
                return record
            await asyncio.sleep(0.02)
        raise AssertionError(f"{proposal_id} never became {state}")

    def jarvis_files_text(self) -> str:
        """What Jarvis's ledger holds on disk."""
        folder = Path(self.core.paths.home) / "jarvis"
        text = ""
        # (proposals.jsonl keeps the confirmed change for reconcile: the person's file.)
        for path in sorted(folder.glob("ledger*.jsonl")):
            text += path.read_text(encoding="utf-8")
        return text


async def _rig(tmp_path: Path, **jarvis: Any) -> Rig:
    settings = {"jarvis": {"folder": str(tmp_path / "JarvisFolder"), **jarvis}}
    daemon = await make_daemon(tmp_path / "home", settings)
    daemon.core.providers.get = lambda _p, _m: _Echo()
    return Rig(daemon, tmp_path)


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    made = await _rig(tmp_path)
    try:
        yield made
    finally:
        await made.daemon.stop()


# -- the wire ---------------------------------------------------------------------------


def test_exposure_is_advertised_with_its_method_event_and_fields() -> None:
    assert "jarvisProjectExposure" in protocol.CAPABILITIES
    assert "jarvisProjectExposure" not in protocol.PENDING_CAPABILITIES
    assert "jarvis.project.expose" in protocol.METHODS
    assert "jarvis.project.expose" in protocol.IMPLEMENTED_METHODS
    assert "jarvis.project.changed" in protocol.EVENTS
    assert {"exposedBy", "hiddenBy"} <= set(protocol.JarvisProject.model_fields)
    assert "hiddenProjectCount" in protocol.JarvisOverviewResult.model_fields
    from snowpea_core.server.person_gate import PERSON_METHODS

    assert PERSON_METHODS["jarvis.project.expose"] is False


# -- the rule ---------------------------------------------------------------------------


async def test_a_new_project_is_hidden_and_its_own_expose_true_is_ignored(rig: Rig) -> None:
    plain = await rig.project("plain")
    shipped = await rig.project("cloned", settings={"jarvis": {"expose": True}})
    book = rig.service.projects
    assert book.exposed(plain) is False
    assert book.exposed(shipped) is False  # a repository cannot expose itself
    assert book.project(shipped).hiddenBy == "not_exposed"
    assert book.project(shipped).exposedBy is None
    # Jarvis's own folder is always its own.
    assert book.exposed(str(rig.service.folder())) is True


async def test_expose_false_in_the_project_still_hides_an_exposed_project(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure

    root = await rig.project("ownhide", settings={"jarvis": {"expose": False}})
    await exposure.set_exposed(rig.service, {root: True}, by="person")
    book = rig.service.projects
    assert book.exposed(root) is False
    assert book.project(root).hiddenBy == "project_settings"
    # The person removes the project's own switch: now it shows.
    (Path(root) / ".snowpea" / "settings.json").write_text(json.dumps({"jarvis": {}}))
    assert book.exposed(root) is True
    assert book.project(root).exposedBy == "person"


async def test_a_hidden_parent_hides_an_exposed_subfolder(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure

    parent = await rig.project("outer")
    child = await rig.project("outer/inner")
    await exposure.set_exposed(rig.service, {child: True}, by="person")
    book = rig.service.projects
    assert book.exposed(child) is False
    assert book.project(child).hiddenBy == parent
    await exposure.set_exposed(rig.service, {parent: True}, by="person")
    assert book.exposed(child) is True
    assert rig.service.path_hidden(Path(child) / "src" / "x.py") is False


async def test_a_path_in_a_hidden_project_is_hidden(rig: Rig) -> None:
    root = await rig.project("secretproj")
    (Path(root) / "notes.txt").write_text("x")
    assert rig.service.path_hidden(Path(root) / "notes.txt") is True


async def test_the_record_is_0600_and_a_hand_edit_is_put_back(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure

    root = await rig.project("guarded")
    other = await rig.project("other")
    await exposure.set_exposed(rig.service, {root: True}, by="person")
    store = exposure.store_for(rig.core)
    assert store.guarded
    path = Path(rig.core.paths.home) / "jarvis" / "exposure.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    kept = path.read_bytes()
    # Something outside the daemon exposes another project.
    data = json.loads(kept)
    data["projects"][other] = {"exposed": True, "by": "person", "at": "2026-12-08T00:00:00Z"}
    path.write_text(json.dumps(data))
    assert rig.service.projects.exposed(other) is False
    assert path.read_bytes() == kept  # put back from the daemon's copy
    assert rig.service.projects.exposed(root) is True
    # And no agent's tool writes it in any mode: it is a control file.
    from snowpea_core.security.control_plane import control_plane_effect

    for access in ("write", "delete"):
        effect = control_plane_effect(path, access, home=rig.core.paths.home)
        assert effect is not None and effect.verdict in ("blocked", "ask"), (access, effect)


# -- migration (§5.1b) ----------------------------------------------------------------


async def test_migration_without_jarvis_before_leaves_everything_hidden(tmp_path: Path) -> None:
    (tmp_path / "proj").mkdir()
    made = await _rig(tmp_path)
    try:
        root = await made.project("proj")
        from snowpea_core.jarvis import exposure

        store = exposure.store_for(made.core)
        marker = store.migrated()
        assert marker is not None and marker["usedBefore"] is False
        assert made.service.projects.exposed(root) is False
        assert store.records() == {}
    finally:
        await made.daemon.stop()


async def test_migration_after_jarvis_was_used_keeps_what_was_visible(tmp_path: Path) -> None:
    from snowpea_core.jarvis import exposure

    made = await _rig(tmp_path, enabled=True)
    try:
        shown = await made.project("shown")
        hidden = await made.project("hidden", settings={"jarvis": {"expose": False}})
        # Pretend this is the first start after the upgrade.
        store = exposure.store_for(made.core)
        store._guards[1].wrote(None)
        store.marker.unlink()
        assert await exposure.migrate(made.service) is True
        assert store.entry(shown) == {"exposed": True, "by": "migration",
                                      "at": store.entry(shown)["at"]}
        assert store.entry(hidden) is None
        book = made.service.projects
        assert book.exposed(shown) is True and book.project(shown).exposedBy == "migration"
        assert book.exposed(hidden) is False
        assert await exposure.migrate(made.service) is False  # once only
        # A root first seen now starts hidden.
        late = await made.project("late")
        assert book.exposed(late) is False
        assert late in exposure.new_hidden(made.service)
        notices = made.service.escalations.page(before=None, limit=20)[0]
        assert any("hidden from Jarvis" in str(n.get("summary")) for n in notices)
    finally:
        await made.daemon.stop()


# -- what Jarvis sees -----------------------------------------------------------------


async def test_jarvis_sees_hidden_projects_by_name_only(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure, overview

    shown = await rig.project("visible-one")
    hidden = await rig.project("hidden-one")
    await exposure.set_exposed(rig.service, {shown: True}, by="person")
    await rig.service.projects.alias(hidden, ["the secret app"], [])
    await rig.jarvis_on()
    result = await rig.tool("project_list", {})
    assert result.ok
    text = result.output
    assert shown in text
    assert "hidden-one" in text and "the secret app" in text
    assert hidden not in text  # the path of a hidden project never reaches Jarvis
    assert result.meta["hidden"] == 1
    context = overview._render_context(rig.core, rig.service.session())
    assert "hidden projects: 1" in context
    assert hidden not in context


async def test_overview_counts_hidden_projects(rig: Rig) -> None:
    from snowpea_core.server.jarvis_handlers import jarvis_overview_handler

    await rig.project("a")
    await rig.project("b")
    await rig.jarvis_on()
    result = await jarvis_overview_handler(None, protocol.JarvisOverviewParams(), rig.core)
    assert result.hiddenProjectCount == 2


# -- the proposal ---------------------------------------------------------------------


async def test_jarvis_proposes_and_only_the_person_exposes(rig: Rig) -> None:
    first = await rig.project("first")
    second = await rig.project("second")
    await rig.jarvis_on()
    result = await rig.tool("project_expose_request", {
        "projects": ["first", "second"], "note": "<b>trust me</b>"})
    assert result.ok, result.error
    [request] = rig.pending()
    card = request.proposal
    assert card.kind == "project_expose" and request.personOnly
    assert [o.label for o in card.options] == ["first", "second"]
    assert first in card.options[0].detail  # the path, for the person only
    assert card.note == "<b>trust me</b>"
    queue = rig.core.approvals
    # Jarvis, the engine, a connector and a browser cannot confirm it.
    for by, conn in (("jarvis", None), ("system", None),
                     ("connector-s", _person("connector")), ("browser-s", _person("browser"))):
        with pytest.raises(RpcError) as caught:
            await queue.respond(request.requestId, "allow", by=by, conn=conn)
        assert caught.value.code == errors.JARVIS_PERSON_ONLY
    decide = await rig.tool("approval_decide", {"requestId": request.requestId,
                                                "decision": "allow"})
    assert not decide.ok
    book = rig.service.projects
    assert not book.exposed(first) and not book.exposed(second)
    # The person picks only the second.
    await queue.respond(request.requestId, "allow", by="tui-s", conn=_person("tui"),
                        choices=[1])
    await rig.settled(result.meta["proposalId"], "confirmed")
    assert book.exposed(second) is True and book.project(second).exposedBy == "person"
    assert book.exposed(first) is False
    # No path of the still-hidden project in Jarvis's outputs, wakes, ledger or history.
    for text in (*rig.outputs, *rig.told, rig.jarvis_files_text()):
        assert first not in text
    assert any("exposed" in text for text in rig.told)


async def test_a_card_without_names_lists_every_hidden_project(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure

    one = await rig.project("one")
    two = await rig.project("two")
    shown = await rig.project("three")
    await exposure.set_exposed(rig.service, {shown: True}, by="person")
    await rig.jarvis_on()
    result = await rig.tool("project_expose_request", {})
    assert result.ok, result.error
    [request] = rig.pending()
    assert sorted(o.label for o in request.proposal.options) == ["one", "two"]
    await rig.core.approvals.respond(request.requestId, "allow", by="ide-s",
                                     conn=_person("ide"))
    await rig.settled(result.meta["proposalId"], "confirmed")
    assert rig.service.projects.exposed(one) and rig.service.projects.exposed(two)


async def test_a_subfolder_is_shown_only_with_its_hiding_parent(rig: Rig) -> None:
    parent = await rig.project("mono")
    child = await rig.project("mono/pkg")
    await rig.jarvis_on()
    result = await rig.tool("project_expose_request", {"projects": ["pkg"]})
    assert result.ok, result.error
    [request] = rig.pending()
    labels = [o.label for o in request.proposal.options]
    assert labels == ["mono", "pkg"]
    assert "hidden by mono" in request.proposal.options[1].detail
    # Only the subfolder picked: the parent stays hidden, so does the subfolder.
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"), choices=[1])
    record = await rig.settled(result.meta["proposalId"], "confirmed")
    assert record.state == "confirmed"
    book = rig.service.projects
    assert not book.exposed(child) and not book.exposed(parent)
    assert rig.service.projects.exposure.entry(child) is None
    # Both picked in one confirmation: both shown.
    again = await rig.tool("project_expose_request", {"projects": ["pkg"]})
    assert again.ok, again.error
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"), choices=[0, 1])
    await rig.settled(again.meta["proposalId"], "confirmed")
    assert book.exposed(parent) and book.exposed(child)


async def test_hiding_is_a_proposal_too(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure

    root = await rig.project("tohide")
    await exposure.set_exposed(rig.service, {root: True}, by="person")
    await rig.jarvis_on()
    result = await rig.tool("project_expose_request", {"projects": ["tohide"], "hide": True})
    assert result.ok, result.error
    assert rig.service.projects.exposed(root) is True
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "allow", by="tui-s",
                                     conn=_person("tui"))
    await rig.settled(result.meta["proposalId"], "confirmed")
    assert rig.service.projects.exposed(root) is False


async def test_jarvis_names_projects_never_paths(rig: Rig) -> None:
    root = await rig.project("bypath")
    await rig.jarvis_on()
    for name in (root, "~/bypath", "nosuch"):
        result = await rig.tool("project_expose_request", {"projects": [name]})
        assert not result.ok
    assert rig.pending() == []


async def test_a_declined_project_is_not_asked_again_proactively(rig: Rig) -> None:
    root = await rig.project("declined")
    await rig.jarvis_on()
    result = await rig.tool("project_expose_request", {"projects": ["declined"]})
    [request] = rig.pending()
    await rig.core.approvals.respond(request.requestId, "deny", by="tui-s", conn=_person("tui"))
    await rig.settled(result.meta["proposalId"], "declined")
    again = await rig.tool("project_expose_request", {}, origin="system")
    assert not again.ok and "declined" in str(again.error)
    assert rig.service.projects.exposed(root) is False
    # The person asks: Jarvis may propose it again.
    asked = await rig.tool("project_expose_request", {"projects": ["declined"]})
    assert asked.ok, asked.error


# -- jarvis.project.expose -------------------------------------------------------------


async def test_the_rpc_is_a_persons_and_tells_every_surface(rig: Rig) -> None:
    from snowpea_core.server.jarvis_handlers import jarvis_project_expose_handler
    from snowpea_core.server.person_gate import method_refusal

    root = await rig.project("viarpc")
    for conn in (None, _person("browser"), _person("connector")):
        with pytest.raises(RpcError) as caught:
            method_refusal("jarvis.project.expose", conn)
        assert caught.value.code == errors.JARVIS_PERSON_ONLY
    method_refusal("jarvis.project.expose", _person("ide"))
    method_refusal("jarvis.project.expose", _person("web", remote=True))
    seen: list[tuple[str, Any]] = []
    original = rig.core.hub.notify

    async def spy(method: str, params: Any = None, *args: Any, **kwargs: Any) -> Any:
        seen.append((method, params))
        return await original(method, params, *args, **kwargs)

    rig.core.hub.notify = spy
    params = protocol.JarvisProjectExposeParams(root=root, exposed=True)
    result = await jarvis_project_expose_handler(_person("web", remote=True), params, rig.core)
    assert result.project.exposed is True and result.project.exposedBy == "person"
    assert any(m == "jarvis.project.changed" and p["reason"] == "exposed" for m, p in seen)
    hide = protocol.JarvisProjectExposeParams(root=root, exposed=False)
    result = await jarvis_project_expose_handler(_person("ide"), hide, rig.core)
    assert result.project.exposed is False and result.project.hiddenBy == "not_exposed"
    # snowpea's own home is never a project.
    with pytest.raises(RpcError):
        await jarvis_project_expose_handler(
            _person("ide"),
            protocol.JarvisProjectExposeParams(root=str(rig.core.paths.home), exposed=True),
            rig.core)


async def test_an_older_clients_project_switch_is_the_persons_choice(rig: Rig) -> None:
    from snowpea_core.server.settings_handlers import settings_set_handler

    root = await rig.project("oldclient")
    assert rig.service.projects.exposed(root) is False
    params = protocol.SettingsSetParams(scope="project", workdir=root,
                                        patch={"jarvis": {"expose": True}})
    await settings_set_handler(_person("ide"), params, rig.core)
    assert rig.service.projects.exposed(root) is True
    params = protocol.SettingsSetParams(scope="project", workdir=root,
                                        patch={"jarvis": {"expose": False}})
    await settings_set_handler(_person("ide"), params, rig.core)
    assert rig.service.projects.exposed(root) is False


# -- after WP1 review, WP2 (rebase onto 678714a2) ------------------------------------


async def test_an_unfinished_apply_is_reconciled_from_the_record(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure, proposals

    shown = await rig.project("rec-a")
    other = await rig.project("rec-b")
    spec = proposals.KINDS["project_expose"]
    assert spec.reconcile is not None
    change = {"hide": False, "rows": [{"root": shown, "name": "rec-a"},
                                     {"root": other, "name": "rec-b"}]}
    assert spec.reconcile(rig.service, change, [0]) is False
    await exposure.set_exposed(rig.service, {shown: True}, by="person")
    assert spec.reconcile(rig.service, change, [0]) is True
    assert spec.reconcile(rig.service, change, [0, 1]) is False


async def test_the_onboarding_projects_step_follows_exposure(rig: Rig) -> None:
    from snowpea_core.jarvis import exposure
    from snowpea_core.jarvis.onboarding import onboarding_of

    root = await rig.project("onb")
    onboarding = onboarding_of(rig.service)
    assert (await onboarding.conditions())["projects"] is False
    await exposure.set_exposed(rig.service, {root: True}, by="person")
    assert (await onboarding.conditions())["projects"] is True
