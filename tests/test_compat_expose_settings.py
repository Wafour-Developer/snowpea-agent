"""Compat: a shipped desktop (0.2.75) drives exposure through settings.get/set (M90 §5.1a).

0.2.75 reads its "Expose to Jarvis" toggle as ``settings.project.jarvis.expose
!== false`` and writes ``settings.set {scope: project, patch: {jarvis: {expose}}}``.
A core-only upgrade must keep that toggle truthful and working: settings.get
reports the effective value, a whole-document save of that value never writes
``expose: false`` into the project file, and one press exposes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_m90_exposure import Rig, _person, rig  # noqa: F401 - the fixture is used by name

from snowpea_core.server import protocol
from snowpea_core.server.settings_handlers import settings_get_handler, settings_set_handler

pytestmark = pytest.mark.real_exposure


async def _get(rig: Rig, root: str) -> dict[str, Any]:  # noqa: F811
    result = await settings_get_handler(
        _person("ide"), protocol.SettingsGetParams(scope="project", workdir=root), rig.core)
    return result.settings


async def _set(rig: Rig, root: str, patch: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
    result = await settings_set_handler(
        _person("ide"), protocol.SettingsSetParams(scope="project", workdir=root, patch=patch),
        rig.core)
    return result.settings


def _file(root: str) -> dict[str, Any]:
    path = Path(root) / ".snowpea" / "settings.json"
    return json.loads(path.read_text()) if path.exists() else {}


async def test_get_reports_the_effective_exposure(rig: Rig) -> None:  # noqa: F811
    from snowpea_core.jarvis import exposure

    hidden = await rig.project("hidden-new")
    shown = await rig.project("shown")
    await exposure.set_exposed(rig.service, {shown: True}, by="person")
    assert (await _get(rig, hidden))["jarvis"]["expose"] is False
    assert (await _get(rig, shown))["jarvis"]["expose"] is True
    # A hidden parent hides the child, and the get says so too.
    child = await rig.project("shown-parent/child")
    await exposure.set_exposed(rig.service, {child: True}, by="person")
    await rig.project("shown-parent")
    assert (await _get(rig, child))["jarvis"]["expose"] is False
    assert _file(hidden).get("jarvis", {}).get("expose") is None  # the file is untouched


async def test_a_whole_document_save_of_the_effective_false_writes_nothing(
        rig: Rig) -> None:  # noqa: F811
    root = await rig.project("roundtrip")
    document = await _get(rig, root)
    assert document["jarvis"]["expose"] is False
    document["defaultMode"] = "accept"  # the person changes another setting
    await _set(rig, root, document)
    assert _file(root).get("jarvis", {}).get("expose") is not False
    assert _file(root).get("defaultMode") == "accept"  # the other leaves are written
    # Still exposable with one press of the old toggle.
    await _set(rig, root, {"jarvis": {"expose": True}})
    assert rig.service.projects.exposed(root) is True
    assert (await _get(rig, root))["jarvis"]["expose"] is True
    # A project's own false (its file) is kept by the same whole-document save.
    own = await rig.project("ownfalse", settings={"jarvis": {"expose": False}})
    document = await _get(rig, own)
    assert document["jarvis"]["expose"] is False
    document["defaultMode"] = "accept"
    await _set(rig, own, document)
    assert _file(own)["jarvis"]["expose"] is False


async def test_the_old_toggle_exposes_and_hides_with_one_press(rig: Rig) -> None:  # noqa: F811
    root = await rig.project("onepress")
    assert (await _get(rig, root))["jarvis"]["expose"] is False  # the toggle shows OFF
    await _set(rig, root, {"jarvis": {"expose": True}})
    assert rig.service.projects.exposed(root) is True
    await _set(rig, root, {"jarvis": {"expose": False}})
    assert rig.service.projects.exposed(root) is False
    # The hide is the central record's: the file never carries it, so it can come back.
    assert _file(root).get("jarvis", {}).get("expose") is not False
    await _set(rig, root, {"jarvis": {"expose": True}})
    assert rig.service.projects.exposed(root) is True

