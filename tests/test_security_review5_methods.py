"""Security review 5, M1: deny by default, one verdict per method and connection kind.

Every registered RPC method has an explicit row here: whether the dispatcher's
gates (``person_gate.method_refusal``, ``settings_gate.browser_method_refusal``,
``settings_gate.kind_method_refusal``) let it through for each kind.  A method
that is registered but not listed fails :func:`test_every_method_has_a_verdict`,
so a new method is refused to everyone but a local person until it is placed.

Columns: local person, remote web login, connector, legacy browser (< 0.3.0),
browser 0.3.0 without the ``actor`` marker, browser 0.3.0 with it.  ``y`` passes
the dispatcher (the handler may still refuse), ``n`` is ``jarvis_person_only``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import Settings
from snowpea_core.server import errors, settings_gate
from snowpea_core.server.app_server import Core, build_dispatcher
from snowpea_core.server.errors import RpcError
from snowpea_core.server.person_gate import method_refusal

KINDS = ("person", "remote", "connector", "legacy", "unmarked", "marked")

#: verdict code -> methods.  Each method appears exactly once.
TABLE: dict[str, tuple[str, ...]] = {
    # Everyone: the handshake, liveness, reads and streams a connector's
    # watchers use, and the calls that only take authority away from Jarvis.
    "yyyyyy": (
        "system.hello", "system.info", "system.health",
        "session.list", "session.resume", "session.events", "session.trajectory",
        "job.list", "job.preview", "job.runs", "job.nextRunForClient",
        "external.clis", "external.list", "external.get", "external.read", "external.unwatch",
        "mcp.preset.list", "jarvis.takeover", "jarvis.delegation.revoke",
    ),
    # Every local connection (installers and launchers stop the daemon), never a
    # remote login.
    "ynyyyy": ("system.shutdown",),
    # Operating sessions: people (local and remote) and browsers; no connector.
    "yynyyy": (
        "system.checkUpdate",
        "session.create", "session.prompt", "session.steer", "session.interrupt",
        "session.close", "session.rename", "session.setMode", "session.setModel",
        "session.setEffort", "session.setAgent", "session.setActive", "session.pin",
        "session.archive", "session.deleteSaved", "session.delete", "session.fork",
        "session.lineage",
        "session.compact", "session.continue", "session.notice", "session.artifacts",
        "session.paths",
        "session.attachments",
        "goal.set", "goal.get", "goal.pause", "goal.resume", "goal.clear",
        "checkpoint.list", "checkpoint.diff", "checkpoint.restore", "checkpoint.delete",
        "command.list", "command.run", "tool.list", "file.complete", "usage.summary",
        "approval.list", "approval.respond", "question.list", "question.respond",
        "fs.list", "fs.glob", "fs.stat", "fs.read", "fs.hash", "fs.write",
        "workspace.list", "workspace.add", "workspace.remove", "workspace.rename",
        "workspace.reorder",
        "agent.list", "agent.spawn",
        "team.start", "team.status", "team.guide.list", "team.guide.get",
        "job.schedule", "job.cancel", "job.delete", "job.runNow", "job.update",
        "settings.get", "setup.catalog", "setup.status", "provider.list", "provider.models",
        "provider.test", "search.testModel", "provider.verify", "mcp.list", "mcp.catalog",
        "skill.list", "skill.read", "skill.search",
        "memory.list", "memory.search", "memory.write", "memory.delete", "memory.confirm",
        "lsp.status", "lsp.catalog", "lsp.restart",
        "audio.capabilities", "audio.voices", "audio.speak", "audio.transcribe",
        "audio.record.start", "audio.record.stop",
        "gateway.list", "gateway.unbind", "gateway.sync", "permission.allowlist.list",
        "external.open", "external.send", "external.setMode", "external.interrupt",
        "external.create", "external.close",
        "external.setModel",
        # 1.58.0 (was yynnnn): a browser's Settings page shows the security master
        # switch and the lists it may now change with the marker (reads only).
        "security.get", "security.check", "security.presets.list",
    ),
    # A browser host's own runtime: never a remote login (M3) or a connector.
    "ynnyyy": (
        "session.attach", "session.setBrowserProvider", "session.toolContent",
        "tool.register", "tool.unregister", "tool.progress", "turn.outcome",
        "approval.ask", "approval.evaluate", "llm.sample", "web.search", "memory.ingest",
        "site.get", "site.list", "site.stats", "site.put", "site.mark", "site.markPart",
        "site.delete", "site.playbook.get", "site.playbook.put", "site.playbook.edit",
        "site.playbook.delete", "site.playbook.mark",
        # Security review 8, M-1 (was yynyyy): the code of an MCP sign-in stores
        # the account an owner's server uses — not a remote login's.
        "mcp.authorize.complete",
        # 1.83.0 (browser context window): Settings reads learned bounds (no marker).
        "provider.contextWindow",
    ),
    # Config a remote login may change; a browser only with the marker.
    "yynyny": (
        "settings.set", "system.reloadSettings",
        "provider.configure", "provider.remove", "provider.visionReset",
        "mcp.add", "mcp.update", "mcp.remove", "mcp.reload", "mcp.authorize",
        "mcp.deauthorize", "mcp.test",
        "skill.create", "skill.learn", "skill.reload", "skill.remove", "skill.write",
        "skill.install", "memory.update", "audio.install", "lsp.install",
    ),
    # Config a browser changes with the marker, but no remote login.
    # Security review 7, Low 8: team.guide.delete is the class of team.guide.set
    # (it was yynyyy: a remote login and an unmarked browser call could delete).
    "ynnyny": ("setup.applyDefaults", "permission.allowlist.remove", "team.guide.set",
               "team.guide.delete",
               # Security review 8, M-1 (was yynyny): a provider sign-in is the
               # account the owner's traffic and billing go to.
               "provider.loginWeb",
               # 1.83.0 (browser context window): learned bounds reset — local person
               # or browser Settings with the marker, never a remote login.
               "provider.resetContextWindow",
               # 1.68.0 (lspToolchainInstall): the handler also refuses a legacy
               # browser and wants personConfirm 'window' for a removal.
               "lsp.toolchain.remove", "lsp.toolchain.cancel"),
    # 1.60.0 hidden models: provider.remove's class (a remote login too), but a
    # browser only with the marker and 0.3.0+ (a legacy browser never sends them).
    "yynnny": ("provider.model.remove", "provider.model.unhide"),
    # 1.62.0 (browserProjectTrust, was yynnnn): people read a project's trust; a
    # browser too, its handler judging (local, its own session's folder).
    "yynyyy_trust": ("project.trust.status",),
    # 1.62.0 (was ynnnnn): a local person; a browser reaches the handler, which
    # judges it (settings_gate.browser_trust_refusal: 0.4.0+, personConfirm
    # 'window', local, its own session's folder, default scopes).
    "ynnyyy_trust": ("project.trust.set", "project.trust.revoke"),
    # People (local and remote): Jarvis, project trust status.
    "yynnnn": (
        # Security review 6 (the browser team's source check): no browser calls
        # these, marker or not, any version.
        "agent.delete",
        # The tmux bridge: a pane's text is read by a person, never a browser or connector.
        "external.terminalSnapshot",
        "jarvis.status", "jarvis.overview", "jarvis.disable", "jarvis.project.list",
        "jarvis.project.rename", "jarvis.project.alias", "jarvis.escalations.list",
        "jarvis.escalations.dismiss", "jarvis.ledger", "jarvis.delegation.list",
        "jarvis.handback", "jarvis.briefing.get",
        "jarvis.agenda.list", "jarvis.agenda.get",
        # M90 WP16: the periodic review, from any person surface.
        "jarvis.loop.status", "jarvis.loop.run", "jarvis.loop.pause", "jarvis.loop.resume",
        "jarvis.loop.reports",
        # M90 WP19: decision records (list, revoke, narrow, correct) from any person surface.
        "jarvis.decisions.list", "jarvis.decisions.revoke", "jarvis.decisions.update",
        "jarvis.decision.correct",
        # M90 WP23: standing orders (list, revoke) from any person surface.
        "jarvis.orders.list", "jarvis.orders.revoke",
        # 1.56.0: the per-session Jarvis switch (grants nothing by itself).
        "jarvis.session.set",
        # jarvis.briefing.set: a remote login only turns it off (review 8, H8-2).
        "jarvis.briefing.set", "mcp.preset.check",
        # M37 (1.73.0): terminals are a person's (a remote login too: the tunnel unlock
        # and the dangerous options are judged by the handlers); never a browser.
        "terminal.profiles", "terminal.list", "terminal.create", "terminal.attach",
        "terminal.detach", "terminal.write", "terminal.resize", "terminal.ack",
        "terminal.read", "terminal.send", "terminal.keys", "terminal.interrupt",
        "terminal.wait", "terminal.close", "terminal.seen", "terminal.setJarvis",
        "terminal.unlock",
        "web.tunnel.unlock",
        # 1.59.0 개선하기: a person sends a conversation (never a browser or connector).
        "feedback.preview", "feedback.send",
        # M90 §17: people read the global guidelines (a remote login too).
        "guidelines.get",
        # M90 §3: people read Jarvis's proposal history (a remote login too).
        "jarvis.proposal.list",
        # M90 §2: Jarvis's setup steps are the person's (a remote login too).
        "jarvis.onboarding.get", "jarvis.onboarding.restart", "jarvis.onboarding.set",
        # M90 §5: the person shows or hides a project to Jarvis (a remote login too).
        "jarvis.project.expose",
        # M90 §16: the browser module's status (a remote login too).
        "browser.module.status",
        # M90 §7.2: Jarvis's browser's status, and stopping it (a remote login too).
        "jarvis.browser.status", "jarvis.browser.stop",
        # M90 §9 (WP8): the person answers a browser's human step and opens its view
        # (a remote login too; the view also needs the ticket and the tunnel unlock).
        "browser.login.list", "browser.login.open", "browser.login.code", "browser.login.done",
        "browser.login.cancel", "browser.view.open", "browser.view.input", "browser.view.ack",
        "browser.view.close",
        # M90 §9.6 (V3): the vault; the handlers judge a remote login (reauth,
        # tunnel unlock, narrowing only).
        "jarvis.vault.list", "jarvis.vault.add", "jarvis.vault.update",
        "jarvis.vault.revoke", "jarvis.vault.uses", "jarvis.vault.fillStep",
    ),
    # A local person only.
    "ynnnnn": (
        "jarvis.enable", "mcp.preset.apply", "mcp.preset.remove", "external.clis.confirmPath",
        "permission.allowlist.add",
        # M90 §17: the global guidelines shape every session's prompt.
        "guidelines.set",
        # state.db growth control rewrites and drops stored history.
        "storage.stats", "storage.compact", "storage.vacuum",
        # M90 §16: the browser module downloads, and later runs, an executable;
        # the AppArmor step is root's, run by the person at a terminal.
        "browser.module.install", "browser.module.update", "browser.module.uninstall",
        "browser.module.apparmor",
        # M90 §7.2: starting Jarvis's browser runs an executable.
        "jarvis.browser.start",
        # M90 §7.5 / §7.8.9: clearing a browser profile logs every site out.
        "jarvis.browser.clearProfile", "browser.profile.clear",
        # M90 §9 (WP8): the browser's step and view notifications.  The dispatcher
        # lets them reach the handler only from a local connection and from a
        # browser core launched (CORE_HOST_ALLOWED, not a column here); the handler
        # refuses every connection but a core-launched browser.
        "host.human.needed", "host.human.ended", "host.view.frame", "host.view.ended",
        # M90 §9.6.7: replacing a saved login's value is a local person's.
        "jarvis.vault.replace",
        # M90 WP17: the agenda's writes; its reads are with the Jarvis reads.
        "jarvis.agenda.create", "jarvis.agenda.update", "jarvis.agenda.close",
        # Security review 8, H8-2 (was yynnnn): a grant persists; a remote login
        # still revokes, takes over and hands back.
        "jarvis.delegation.set",
        # Security review 6, M-4: binding a messenger chat is a local person's
        # (never a browser since 1.55.0, no longer a remote login either).
        "gateway.bind",
        # Security review 7, M-1/Low 8: agent.create (was yynnnn: it writes a
        # project's agent definition, a control file, and a named agent runs
        # unattended) and agent.bindChannel (was yynyyy: a messenger binding,
        # judged by nobody) are a local person's.
        "agent.create", "agent.bindChannel",
        "web.remote.status", "web.remote.listen", "web.remote.stop", "web.remote.setPassword",
        "web.remote.clearPassword", "web.remote.rotateToken",
        # M37 (1.73.0): CLI hook installs, the tunnel, and the hook report (a terminal's
        # own token, called locally).
        "integration.list", "integration.install", "integration.uninstall",
        "web.tunnel.status", "web.tunnel.start", "web.tunnel.stop", "web.tunnel.setToken",
        "web.tunnel.install", "terminal.report",
        # M40 (1.76.0): registered remote machines — local person only.
        "machine.list", "machine.add", "machine.update", "machine.remove",
        "machine.connect", "machine.disconnect", "machine.answer",
        "machine.sshKeys", "machine.sshHosts",
        "extension.enable", "extension.disable", "extension.configure", "extension.reload",
        "extension.list", "system.update", "system.restart",
        # Security review 7, P2: security settings edited on disk wait for a local person.
        "settings.acceptDiskChange",
        "system.echoRequest",  # registered only under SNOWPEA_TEST=1
    ),
}


def _conn(kind: str) -> Any:
    client_kind = {"person": "ide", "remote": "web", "connector": "connector"}.get(kind, "browser")
    return SimpleNamespace(
        authenticated=True, closed=False, client_kind=client_kind,
        remote_login=kind == "remote",
        client_version="0.2.0" if kind == "legacy" else "0.3.0",
        client_id=f"{kind}-1", surface_id=f"{kind}-s",
    )


def verdict(method: str, kind: str) -> str:
    """``y`` when the dispatcher's gates let ``method`` through for ``kind``."""
    conn = _conn(kind)
    params: dict[str, Any] = {"actor": "person"} if kind == "marked" else {}
    try:
        method_refusal(method, conn)
        settings_gate.browser_method_refusal(method, params, conn, None)
        settings_gate.kind_method_refusal(method, params, conn, None)
    except RpcError as exc:
        assert exc.code == errors.JARVIS_PERSON_ONLY, (method, kind, exc)
        return "n"
    return "y"


def _expected() -> dict[str, str]:
    out: dict[str, str] = {}
    for code, methods in TABLE.items():
        for method in methods:
            assert method not in out, f"{method} is listed twice"
            out[method] = code.split("_", 1)[0]
    return out


@pytest.fixture
def registered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setenv("SNOWPEA_TEST", "1")
    core = Core(settings=Settings(), paths=Paths.create(tmp_path / "home"), token="t")
    return build_dispatcher(core).method_names()


def test_every_method_has_a_verdict(registered: list[str]) -> None:
    expected = _expected()
    unlisted = sorted(set(registered) - set(expected))
    assert not unlisted, f"methods with no verdict (place them in TABLE): {unlisted}"
    wrong: list[str] = []
    for method in registered:
        got = "".join(verdict(method, kind) for kind in KINDS)
        if got != expected[method]:
            wrong.append(f"{method}: expected {expected[method]}, got {got}")
    assert not wrong, "\n".join(wrong)


def test_a_new_method_is_refused_to_every_kind_but_a_local_person() -> None:
    assert "".join(verdict("brand.new.method", kind) for kind in KINDS) == "ynnnnn"


def test_listed_methods_are_registered(registered: list[str]) -> None:
    stale = sorted(set(_expected()) - set(registered))
    assert not stale, f"listed but not registered: {stale}"


def test_the_tables_name_only_registered_methods(registered: list[str]) -> None:
    names = set(registered)
    for table in (settings_gate.CONNECTOR_ALLOWED, settings_gate.REMOTE_LOGIN_ALLOWED,
                  settings_gate.BROWSER_OPEN_METHODS):
        assert table <= names, sorted(table - names)
