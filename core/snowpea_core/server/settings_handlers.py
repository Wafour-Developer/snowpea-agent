"""RPC handlers for ``settings.*`` and ``setup.*`` (M8, additive to protocol 1.1.0).

Settings persist through the same pydantic models the daemon already loads at
startup: :class:`~snowpea_core.config.settings.Settings` for the global scope
and :class:`~snowpea_core.config.project.ProjectSettings` for the project one.
A ``settings.set`` patch is deep-merged onto the *current* document, validated
by re-running it through the model (so a bad patch is ``invalid_params``, not
a corrupt file), then persisted and echoed back with secrets masked.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from snowpea_core.audio import capabilities as audio_capabilities
from snowpea_core.config import hot_reload
from snowpea_core.config.patch import deep_merge, mask_secrets, reject_masked_secrets
from snowpea_core.config.project import ProjectSettings
from snowpea_core.config.settings import Settings
from snowpea_core.server import errors
from snowpea_core.server.audio_handlers import audio_config, speech_caller
from snowpea_core.server.errors import RpcError
from snowpea_core.server.protocol import (
    Empty,
    Ok,
    ProviderModelParams,
    ProviderModelRemoveResult,
    SettingsGetParams,
    SettingsResult,
    SettingsSetParams,
    SetupCatalogItem,
    SetupCatalogResult,
)
from snowpea_core.server.rpc import RpcConnection, RpcDispatcher
from snowpea_core.setup.catalog import (
    CatalogItem,
    browser_catalog,
    gateway_catalog,
    search_catalog,
    stt_catalog,
    tools_catalog,
    tts_catalog,
    vendor_catalog,
    vendor_default_models,
)
from snowpea_core.util import i18n

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.server.app_server import Core

log = logging.getLogger("snowpea.server.settings")

#: Methods this module implements.
HANDLED_METHODS: tuple[str, ...] = (
    "settings.get",
    "settings.set",
    "setup.catalog",
    "provider.model.remove",
    "provider.model.unhide",
)

_mask_secrets = mask_secrets


#: Merge for ``settings.set``: a dict merges key by key, a list or scalar
#: replaces, and ``null`` **deletes** the key — the only way to remove a model
#: profile, an agent assignment or a team over RPC (CORE-model-assignment).
#: Shared with the ``settings_set`` tool so the two cannot drift.
_deep_merge = deep_merge


#: Settings changes written to the Jarvis ledger (who changed what).
_LEDGERED: tuple[tuple[str, ...], ...] = (
    ("jarvis", "delegation", "default"),
    ("jarvis", "external", "clis", "*", "path"),
    ("jarvis", "external", "clis", "*", "defaultMode"),
    ("jarvis", "external", "clis", "*", "passEnv"),
)


def _touches(patch: Any, key: tuple[str, ...]) -> bool:
    node = patch
    for part in key:
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def _leaves(node: Any, prefix: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], Any]]:
    if isinstance(node, dict) and node:
        out: list[tuple[tuple[str, ...], Any]] = []
        for key, value in node.items():
            out.extend(_leaves(value, (*prefix, str(key))))
        return out
    return [(prefix, node)]


def _matches(path: tuple[str, ...], pattern: tuple[str, ...]) -> bool:
    return len(path) >= len(pattern) and all(
        want in ("*", got) for want, got in zip(pattern, path, strict=False)
    )


def guard_patch(
    conn: Any,
    patch: dict[str, Any],
    *,
    project: bool,
    actor: str | None = None,
    core: Any = None,
) -> list[str]:
    """Refuse a patch a caller may not make (security review H2, review 3 N7).

    The tables live in :mod:`snowpea_core.server.settings_gate`: a local
    person may change anything (the value checks below still hold); every
    other caller only its table's keys of the global scope, never
    ``PERSON_LOCAL_ONLY``, and — while Jarvis mode is on — never a key of
    Jarvis's authority chain (``details.reason: "jarvis_on"``).  A refusal is
    written to the ledger.  Returns the Jarvis-relevant keys a non-local
    caller changed, for the ledger once the change is saved.
    """
    from snowpea_core.server import settings_gate as gate
    from snowpea_core.server.person_gate import connection_kind

    kind = connection_kind(conn)
    if kind == "remote_login":
        # Security review 6, H-1/M-4: programs to run, messenger identity, a
        # provider's endpoint, the skill registry — a local person's, either scope.
        local = gate.remote_login_local_keys(patch)
        if not project:
            # Security review 7, H-3: a saved server's url/headers/oauth, and any
            # ``${VAR}`` (the daemon would fill it from credentials.json).
            mcp_settings = getattr(getattr(core, "settings", None), "mcp", None)
            local += gate.remote_mcp_settings_keys(patch, getattr(mcp_settings, "servers", None))
        if local:
            gate.ledger_settings(core, conn, local, refused=True, method="settings.set")
            gate.refuse(conn, f"change {', '.join(local[:6])}", reason=gate.LOCAL_ONLY,
                        extra={"what": "settings", "keys": local[:20]})
        if project and patch.get("defaultMode"):
            # web.remote.maxMode (security review 7): no default above it either.
            from snowpea_core.session import mode_guard

            mode_guard.check_remote_max(kind, patch["defaultMode"],
                                        getattr(core, "settings", None),
                                        "making a project's default mode")
    authority = gate.jarvis_authority(core) if core is not None else ()
    refused, jarvis_on, relevant = gate.judge_patch(
        kind, patch, project=project,
        actor=gate.ACTOR_PERSON if gate.acts_for_person(conn, actor) else None,
        authority=authority,
        # The security keys need the marker from a browser that can send it: a
        # legacy browser's marker (it predates the marker) does not count.
        marked=actor == gate.ACTOR_PERSON
        and not (kind == "browser" and gate.legacy_browser(conn)),
    )
    if refused:
        gate.ledger_settings(core, conn, refused, refused=True, method="settings.set")
        gate.refuse(conn, f"change {', '.join(refused[:6])}")
    if jarvis_on:
        gate.ledger_settings(core, conn, jarvis_on, refused=True, method="settings.set")
        gate.refuse(conn, f"change {', '.join(jarvis_on[:6])}", reason="jarvis_on")
    if project or not isinstance(patch.get("jarvis"), dict):
        return [] if kind == "person" else relevant
    for path, value in _leaves(patch["jarvis"]):
        full = ("jarvis", *path)
        if _matches(full, ("jarvis", "delegation", "default")) and value not in (None, "staged"):
            raise RpcError(
                errors.INVALID_PARAMS,
                "jarvis.delegation.default can only be 'staged'; to delegate everything, "
                "make a global grant (jarvis.delegation.set {scope: 'global', level: 'full'})",
            )
        if _matches(full, ("jarvis", "external", "clis", "*", "defaultMode")) and (
            value == "unrestricted"
        ):
            raise RpcError(
                errors.INVALID_PARAMS,
                "defaultMode cannot be 'unrestricted'; choose unrestricted for one session "
                "when you open or create it",
            )
        if _matches(full, ("jarvis", "external", "clis", "*", "confirmedPath")):
            raise RpcError(
                errors.INVALID_PARAMS, "confirmedPath is set only by external.clis.confirmPath"
            )
    return [] if kind == "person" else relevant


def _ledger_changes(core: Any, conn: Any, patch: dict[str, Any]) -> None:
    """One ledger record per change of a ledgered Jarvis setting (who changed what)."""
    raw = patch.get("jarvis")
    if not isinstance(raw, dict):
        return
    changes = [
        (".".join(("jarvis", *path)), value)
        for path, value in _leaves(raw)
        if any(_matches(("jarvis", *path), pattern) for pattern in _LEDGERED)
    ]
    if not changes:
        return
    try:
        from snowpea_core.jarvis.delegation import engine_for

        ledger = engine_for(core).ledger
        by = str(getattr(conn, "client_kind", None) or "local")
        for key, value in changes:
            ledger.record_decision(
                kind="escalate",
                decided_by="person",
                summary=f"setting {key} changed to {value!r} (settings.set from {by})"[:300],
                reason="settings",
                importance="normal",
            )
    except Exception:  # noqa: BLE001 - the change itself was allowed and saved
        log.warning("could not ledger a Jarvis settings change", exc_info=True)


def _note_security_switch(core: Any, conn: Any, before: Any, after: Any) -> None:
    """``security.enabled`` changed (1.58.0): who and when, and one audit line."""
    from snowpea_core.security import enforce
    from snowpea_core.server.person_gate import connection_kind

    was, now = enforce.enabled(before), enforce.enabled(after)
    if was == now:
        return
    by = str(getattr(conn, "client_kind", None) or connection_kind(conn))
    enforce.note_switch(getattr(core.paths, "home", None), was, now, by=by)


def _person_wrote_project(conn: Any, core: Any, workdir: str, before: str) -> None:
    """A LOCAL person's write of the project settings keeps its trust when what
    was there was trusted or held nothing widening (security review 5, C1 c);
    anyone else's write waits for the person (``project.trust.set``)."""
    from snowpea_core.server.person_gate import connection_kind

    if connection_kind(conn) != "person":
        return
    try:
        from snowpea_core.trust.projects import SETTINGS_FILE, store_for

        store_for(core.paths.home).person_wrote(workdir, SETTINGS_FILE, before)
    except Exception:  # noqa: BLE001 - the settings are saved; trust stays as it was
        log.warning("could not re-pin the project settings of %s", workdir, exc_info=True)


async def _mirror_exposure(conn: Any, core: Any, workdir: str, patch: dict[str, Any]) -> None:
    """M90 §5.1a compat: an older client's project Jarvis switch (``settings.set``
    of the project's ``jarvis.expose`` by a LOCAL person) is the person's choice,
    so it is recorded in ``exposure.json`` too — the file alone can only hide.
    Anyone else's write never exposes a project.

    P2 review #8: only an explicit toggle (a patch that is exactly
    ``{jarvis: {expose: <bool>}}``) changes exposure; a client that sends the whole
    document back to change something else consents to nothing — neither the
    file's default ``expose: true`` nor the effective ``false`` that
    settings.get now reports (compat for desktop 0.2.75, which reads the toggle
    from settings.get).  A failed record is an error.
    """
    from snowpea_core.server.person_gate import connection_kind

    section = patch.get("jarvis") if isinstance(patch, dict) else None
    value = section.get("expose") if isinstance(section, dict) else None
    if not isinstance(value, bool) or connection_kind(conn) != "person":
        return
    if getattr(conn, "remote_login", False):
        return
    if set(patch) != {"jarvis"} or set(section) != {"expose"}:
        return
    try:
        from snowpea_core.jarvis import exposure
        from snowpea_core.jarvis.service import jarvis_folder_problem, service_of
        from snowpea_core.session.workspaces import canonical

        root = canonical(workdir)
        if jarvis_folder_problem(root, core.paths.home) is not None:
            return
        service = service_of(core)
        if root not in await service.projects.roots():
            return
        await exposure.set_exposed(service, {root: value}, by="person",
                                   who=str(getattr(conn, "client_kind", None) or "person"))
    except Exception as exc:  # noqa: BLE001 - the settings are saved; exposure is not
        log.warning("could not record the exposure of %s", workdir, exc_info=True)
        raise RpcError(errors.INTERNAL,
                       "the project settings were saved, but Jarvis's project exposure could "
                       "not be recorded; use the Jarvis switch again") from exc


def _exposure_root(core: Any, workdir: str) -> str | None:
    """The canonical root whose Jarvis exposure the project document stands for,
    or ``None`` when the folder can never be a project Jarvis is shown."""
    try:
        from snowpea_core.jarvis.service import jarvis_folder_problem
        from snowpea_core.session.workspaces import canonical

        root = canonical(workdir)
        if jarvis_folder_problem(root, core.paths.home) is not None:
            return None
        return root
    except Exception:  # noqa: BLE001 - not a project: the file is shown as it is
        return None


def _effective_exposed(core: Any, workdir: str) -> bool | None:
    """Whether Jarvis sees the project now (M90 §5.1a): the person's central choice,
    a hidden parent and the project's own ``expose: false`` together.  ``None``
    when it does not apply.  Fails closed (hidden)."""
    root = _exposure_root(core, workdir)
    if root is None:
        return None
    try:
        from snowpea_core.jarvis.service import service_of

        return bool(service_of(core).projects.exposed(root))
    except Exception:  # noqa: BLE001 - fail closed
        return False


def _file_hides(workdir: str) -> bool:
    """The project's own settings file says ``jarvis.expose: false`` (or is broken)."""
    from snowpea_core.jarvis.exposure import file_allows
    from snowpea_core.session.workspaces import canonical

    try:
        return not file_allows(canonical(workdir))
    except Exception:  # noqa: BLE001 - unreadable: it hides
        return True


def _keep_expose_out_of_file(patch: dict[str, Any], workdir: str) -> dict[str, Any]:
    """The patch to write into the project FILE: an ``expose: false`` leaf is dropped
    unless the file already says so (compat trap guard, desktop 0.2.75).

    A client that saves the whole document back with the effective ``false``
    from settings.get would otherwise write it into the file, and the project
    would stay hidden for good, even after the person exposes it.  Hiding is
    the central record's job (:func:`_mirror_exposure`); the file only keeps a
    ``false`` the project itself already carried.  Every other leaf is written.
    """
    section = patch.get("jarvis") if isinstance(patch, dict) else None
    if not isinstance(section, dict) or section.get("expose") is not False:
        return patch
    if _file_hides(workdir):
        return patch
    trimmed = {key: value for key, value in section.items() if key != "expose"}
    out = {key: value for key, value in patch.items() if key != "jarvis"}
    if trimmed:
        out["jarvis"] = trimmed
    return out


def _invalid(conn: Any, exc: ValidationError) -> RpcError:
    """``invalid_params`` for a document that does not validate.

    Security review 7, Low 5: pydantic's text quotes the input values — other
    keys of the stored document included, secrets among them.  A local person
    gets it; everyone else the fields and what is wrong with them, no values.
    """
    from snowpea_core.server.person_gate import connection_kind

    if connection_kind(conn) == "person":
        return RpcError(errors.INVALID_PARAMS, str(exc))
    problems = [
        {"field": ".".join(str(part) for part in item.get("loc", ())), "problem": item.get("type")}
        for item in exc.errors(include_url=False, include_input=False, include_context=False)
    ][:20]
    fields = ", ".join(p["field"] for p in problems[:6] if p["field"])
    return RpcError(errors.INVALID_PARAMS, f"the settings are not valid: {fields or 'see details'}",
                    {"problems": problems})


def _mark_remote_servers(conn: Any, patch: dict[str, Any], current: dict[str, Any],
                         merged: dict[str, Any]) -> None:
    """``savedBy: "remote_login"`` on an MCP server a remote web login ADDS with
    ``settings.set mcp.servers.<name>`` — the mark ``mcp.add`` sets (security
    review 8, M-3): it expands no stored credential and is counted by
    ``web.remote.status.remoteLeft.mcpServers``."""
    from snowpea_core.server.person_gate import connection_kind
    from snowpea_core.tools.mcp_client import SAVED_BY_KEY

    if connection_kind(conn) != "remote_login":
        return
    mcp = patch.get("mcp")
    servers = mcp.get("servers") if isinstance(mcp, dict) else None
    if not isinstance(servers, dict):
        return
    saved = (current.get("mcp") or {}).get("servers") or {}
    merged_servers = (merged.get("mcp") or {}).get("servers") or {}
    for name, entry in servers.items():
        if isinstance(entry, dict) and name not in saved and isinstance(
            merged_servers.get(name), dict
        ):
            merged_servers[name][SAVED_BY_KEY] = "remote_login"


def _guidelines_settings_guard(conn: Any, core: Any, before: Any, after: Any) -> None:
    """P1 review, H2: ``agent.globalGuidelines`` and ``agent.globalGuidelinesMaxChars``
    (and, M90 WP14 review, ``browser.module.*``; ``config.person_settings``)
    are a local person's.  Judged on the merged document, not the patch, so a
    write that replaces or resets the whole ``agent`` section cannot change them
    either; a browser or remote web login still writes every other ``agent`` key."""
    from snowpea_core.guidelines import changed_person_settings
    from snowpea_core.server import settings_gate as gate
    from snowpea_core.server.person_gate import connection_kind

    if connection_kind(conn) == "person":
        return
    changed = changed_person_settings(before, after)
    if changed:
        gate.ledger_settings(core, conn, changed, refused=True, method="settings.set")
        gate.refuse(conn, f"change {', '.join(changed)}")


def _require_workdir(params: SettingsGetParams | SettingsSetParams) -> str:
    if not params.workdir:
        raise RpcError(errors.INVALID_PARAMS, 'workdir is required when scope is "project"')
    return params.workdir


def _show_effective_expose(core: Any, workdir: str, document: dict[str, Any]) -> None:
    """Compat (desktop 0.2.75 reads its Jarvis toggle as ``jarvis.expose !== false``):
    the response shows whether Jarvis sees the project now, never the file's
    default ``true`` for a project the central record hides.  The file is untouched."""
    effective = _effective_exposed(core, workdir)
    if effective is None:
        return
    section = document.setdefault("jarvis", {})
    if isinstance(section, dict):
        section["expose"] = effective


async def settings_get_handler(
    _conn: RpcConnection, params: SettingsGetParams, core: Core
) -> SettingsResult:
    """``settings.get`` — read the global or project settings document."""
    if params.scope == "project":
        workdir = _require_workdir(params)
        project = ProjectSettings.load(workdir)
        document = project.model_dump(mode="json")
        _show_effective_expose(core, workdir, document)
        return SettingsResult(settings=_mask_secrets(document))
    return SettingsResult(settings=_mask_secrets(core.settings.model_dump(mode="json")))


async def settings_set_handler(
    conn: RpcConnection, params: SettingsSetParams, core: Core
) -> SettingsResult:
    """``settings.set`` — deep-merge ``patch`` into settings and persist it."""
    if not isinstance(params.patch, dict):
        raise RpcError(errors.INVALID_PARAMS, "patch must be an object")
    if params.scope == "project":
        # Security review 7, H-2: snowpea's own home is not a project (for every
        # caller): its "project" settings file IS the global settings.json.
        from snowpea_core.server.project_gate import require_project

        require_project(core, _require_workdir(params))
    relevant = guard_patch(
        conn,
        params.patch,
        project=params.scope == "project",
        actor=params.actor,
        core=core,
    )

    # A client that reads back ``settings.get``'s masked response and echoes
    # it into a patch (naive read-modify-write) must not be able to persist
    # the literal "***" mask as a real credential.
    try:
        reject_masked_secrets(params.patch)
    except ValueError as exc:
        raise RpcError(errors.INVALID_PARAMS, str(exc)) from exc

    from snowpea_core.server.security_handlers import settings_problems

    if params.scope == "project":
        workdir = _require_workdir(params)
        hidden_models_problems(params.patch, project=True)
        current = ProjectSettings.load(workdir)
        # The security lists: valid entries only, and a project may only add.
        settings_problems(params.patch, project_current=current.security, project=True)
        merged = _deep_merge(current.model_dump(mode="json"),
                             _keep_expose_out_of_file(params.patch, workdir))
        try:
            updated = ProjectSettings.model_validate(merged)
        except ValidationError as exc:
            raise _invalid(conn, exc) from exc
        from snowpea_core.permissions.allowlist import _project_digest

        before = _project_digest(workdir)
        from snowpea_core.config.project import ProjectSettingsUnsafe

        try:
            updated.save(workdir)
        except ProjectSettingsUnsafe as exc:
            from snowpea_core.server.project_gate import unsafe_write

            raise unsafe_write(exc) from exc
        _person_wrote_project(conn, core, workdir, before)
        await _mirror_exposure(conn, core, workdir, params.patch)
        document = updated.model_dump(mode="json")
        _show_effective_expose(core, workdir, document)
        return SettingsResult(settings=_mask_secrets(document))

    settings_problems(params.patch)
    hidden_models_problems(params.patch)
    if "*" in getattr(core.settings, "degraded_sections", list)():
        # Security review 9, F3: the person's unreadable file is not replaced by
        # the defaults plus this patch; it is fixed, then reloaded.
        from snowpea_core.config.settings import SettingsUnreadable

        raise SettingsUnreadable(core.paths.settings_json)
    current_global = core.settings.model_dump(mode="json")
    merged_global = _deep_merge(current_global, params.patch)
    _mark_remote_servers(conn, params.patch, current_global, merged_global)
    try:
        updated_settings = Settings.model_validate(merged_global)
    except ValidationError as exc:
        raise _invalid(conn, exc) from exc
    _guidelines_settings_guard(conn, core, core.settings, updated_settings)
    # A section that did not validate stays as it is on disk unless this sets it.
    updated_settings.carry_degraded(core.settings, params.patch)
    unknown = _unknown_profile_vendors(params.patch, updated_settings)
    if unknown:
        raise RpcError(errors.INVALID_PARAMS, unknown)
    raw_jarvis = params.patch.get("jarvis")
    if isinstance(raw_jarvis, dict) and "folder" in raw_jarvis:
        from snowpea_core.jarvis.service import jarvis_folder_problem

        service = getattr(core, "jarvis", None)
        roots = service.projects.known_roots() if service is not None else []
        problem = jarvis_folder_problem(
            updated_settings.jarvis.folder, core.paths.home, roots=roots
        )
        if problem:
            raise RpcError(errors.INVALID_PARAMS, problem)
    updated_settings.save(core.paths)
    _ledger_changes(core, conn, params.patch)
    _note_security_switch(core, conn, core.settings, updated_settings)
    if relevant:
        from snowpea_core.server.settings_gate import ledger_settings

        # A Jarvis-relevant change from a browser, connector or remote login.
        ledger_settings(core, conn, relevant, refused=False, method="settings.set")
    # The daemon holds the old document in half a dozen places; rebinding here
    # is what makes settings.get and the next turn agree without a restart
    # (CORE-settings-reload).
    changed = hot_reload.changed_keys(current_global, merged_global)
    await core.adopt_settings(updated_settings, changed)
    await _sync_gateways(core)
    return SettingsResult(settings=_mask_secrets(updated_settings.model_dump(mode="json")))


#: ``providers.<vendor>.hiddenModels`` limits (1.60.0): one id, and one list.
MODEL_ID_MAX = 256
HIDDEN_MODELS_MAX = 2000


def _model_id_ok(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= MODEL_ID_MAX
        and value.isprintable()
    )


def hidden_models_problems(patch: dict[str, Any], *, project: bool = False) -> None:
    """``settings.set``'s check of ``providers.<vendor>.hiddenModels`` (1.60.0).

    A list of model ids (or ``null`` to clear it), global scope only: a project
    cannot hide a model from the person's pickers (``details.reason:
    "global_only"``).
    """
    providers = patch.get("providers")
    if not isinstance(providers, dict):
        return
    from snowpea_core.providers.models import HIDDEN_FIELD

    for vendor, block in providers.items():
        if not isinstance(block, dict) or HIDDEN_FIELD not in block:
            continue
        key = f"providers.{vendor}.{HIDDEN_FIELD}"
        if project:
            raise RpcError(
                errors.INVALID_PARAMS,
                i18n.text("settings.global_only", key=key),
                {"reason": "global_only", "key": key},
            )
        value = block[HIDDEN_FIELD]
        if value is None:
            continue
        if (
            not isinstance(value, list)
            or len(value) > HIDDEN_MODELS_MAX
            or not all(_model_id_ok(item) for item in value)
        ):
            raise RpcError(
                errors.INVALID_PARAMS,
                i18n.text("settings.hidden_models", key=key, max=HIDDEN_MODELS_MAX,
                          chars=MODEL_ID_MAX),
                {"key": key},
            )


def _model_target(conn: Any, params: ProviderModelParams, core: Any, method: str
                  ) -> tuple[str, str]:
    """``(vendor, model)`` of a ``provider.model.*`` call, or the refusal (1.60.0).

    A local person, a remote web login (provider.remove's rule) and a browser
    0.3.0+ with ``actor: "person"``; never a connector, a legacy or unmarked
    browser, Jarvis or any other in-process caller.  While Jarvis mode is on
    its own provider is a local person's (``guard_call``).
    """
    from snowpea_core.server import settings_gate as gate
    from snowpea_core.server.person_gate import connection_kind

    kind = connection_kind(conn)
    if kind in ("none", "closed"):
        gate.refuse(conn, f"call {method}")
    if kind == "browser" and (params.actor != gate.ACTOR_PERSON or gate.legacy_browser(conn)):
        gate.ledger_settings(core, conn, [method], refused=True, method=method)
        gate.refuse(conn, f"call {method} outside its Settings page")
    vendor = (params.vendor or "").strip()
    model = (params.model or "").strip()
    if not vendor or vendor == "default":
        raise RpcError(errors.INVALID_PARAMS, f"{method} needs a vendor")
    if not _model_id_ok(model):
        raise RpcError(errors.INVALID_PARAMS, f"{method} needs a model id")
    gate.guard_call(conn, params.actor, core, method=method, key=("providers", vendor))
    if vendor not in core.providers.known_vendors():
        raise RpcError(errors.NOT_FOUND, f"no provider {vendor!r}")
    return vendor, model


def _vendor_block(core: Any, vendor: str) -> dict[str, Any]:
    """``settings.providers.<vendor>`` as ``settings.set`` will merge onto it."""
    raw = core.settings.providers.get(vendor)
    return dict(raw) if isinstance(raw, dict) else {}


def _unlist_patch(config: dict[str, Any], model: str) -> dict[str, Any]:
    """The ``providers.<vendor>`` patch that takes a hand-added ``model`` off its list."""
    patch: dict[str, Any] = {}
    for field in ("models", "oauth_models"):
        raw = config.get(field)
        if isinstance(raw, list):
            kept = [item for item in raw if not (isinstance(item, str) and item.strip() == model)]
            if len(kept) != len(raw):
                patch[field] = kept or None
        elif isinstance(raw, dict) and model in raw:
            patch[field] = {model: None} if len(raw) > 1 else None
    return patch


async def _write_provider_block(conn: Any, core: Any, actor: Literal["person"] | None, vendor: str,
                                block: dict[str, Any]) -> None:
    """Through ``settings.set`` itself: the same gate, checks, save and ``settings.changed``."""
    await settings_set_handler(
        conn, SettingsSetParams(actor=actor, patch={"providers": {vendor: block}}), core
    )


async def provider_model_remove_handler(
    conn: RpcConnection, params: ProviderModelParams, core: Core
) -> ProviderModelRemoveResult:
    """``provider.model.remove`` — unlist a hand-added id, else hide it (1.60.0)."""
    from snowpea_core.providers.models import HIDDEN_FIELD, hidden_models

    vendor, model = _model_target(conn, params, core, "provider.model.remove")
    config = _vendor_block(core, vendor)
    unlist = _unlist_patch(config, model)
    if unlist:
        await _write_provider_block(conn, core, params.actor, vendor, unlist)
        return ProviderModelRemoveResult(action="unlisted")
    hidden = hidden_models(config)
    if model not in hidden:
        if len(hidden) >= HIDDEN_MODELS_MAX:
            raise RpcError(errors.INVALID_PARAMS,
                           f"providers.{vendor}.{HIDDEN_FIELD} is full ({HIDDEN_MODELS_MAX})")
        await _write_provider_block(
            conn, core, params.actor, vendor, {HIDDEN_FIELD: [*hidden, model]}
        )
    return ProviderModelRemoveResult(action="hidden")


async def provider_model_unhide_handler(
    conn: RpcConnection, params: ProviderModelParams, core: Core
) -> Ok:
    """``provider.model.unhide`` — take a model off ``hiddenModels`` (1.60.0)."""
    from snowpea_core.providers.models import HIDDEN_FIELD, hidden_models

    vendor, model = _model_target(conn, params, core, "provider.model.unhide")
    hidden = hidden_models(_vendor_block(core, vendor))
    if model in hidden:
        kept = [name for name in hidden if name != model]
        await _write_provider_block(conn, core, params.actor, vendor, {HIDDEN_FIELD: kept or None})
    return Ok(ok=True)


def _unknown_profile_vendors(patch: dict[str, Any], settings: Settings) -> str | None:
    """Why a profile this patch points at cannot run, or ``None`` when every one can.

    Only what the patch touches is checked — a profile it adds, an agent it
    assigns, the default it sets — so an old hand-edited entry elsewhere does
    not block an unrelated write.  Seen live: ``deep-a6000`` -> ``hon2`` was
    accepted while ``hon2`` was not a registered server, and every stage
    routed to it failed with "unknown provider vendor".
    """
    from snowpea_core.providers.presets import PRESETS, local_vendor_ids

    raw_models = patch.get("models")
    raw_agents = patch.get("agents")
    models: dict[str, Any] = raw_models if isinstance(raw_models, dict) else {}
    agents: dict[str, Any] = raw_agents if isinstance(raw_agents, dict) else {}
    touched: set[str] = set()
    if isinstance(models.get("profiles"), dict):
        touched.update(k for k, v in models["profiles"].items() if v is not None)
    if isinstance(models.get("default"), str):
        touched.add(models["default"])
    if isinstance(agents.get("models"), dict):
        touched.update(v for v in agents["models"].values() if isinstance(v, str))
    known = set(PRESETS) | set(local_vendor_ids(settings.providers))
    for profile_id in sorted(touched):
        profile = settings.models.profiles.get(profile_id)
        if profile is None or profile.provider in known:
            continue
        return (
            f"model profile {profile_id!r} uses vendor {profile.provider!r}, which is neither "
            f"a built-in vendor nor a registered server; add it first with "
            f"`snowpea provider add-local {profile.provider} --url <base-url>`"
        )
    return None


async def _sync_gateways(core: Core) -> None:
    """Let a ``settings.gateway`` change take effect without a daemon restart.

    A messenger enabled here starts listening immediately, and one disabled
    here stops.  A failure is logged rather than raised: the settings write
    already succeeded, and the next daemon start syncs again.
    """
    router = getattr(core, "gateway", None)
    if router is None:
        return
    try:
        await router.sync_from_settings(core.settings)
    except Exception as exc:  # noqa: BLE001 - a dead platform must not fail the write
        log.warning("could not apply the messenger settings: %s", exc)


def _to_wire(item: CatalogItem) -> SetupCatalogItem:
    return SetupCatalogItem(
        id=item.id,
        label=item.label,
        tier=item.tier,
        key=item.key,
        default=item.default,
        description=item.description,
        active=item.active,
        tags=list(item.tags),
        installable=item.installable,
        installHint=item.install_hint,
        recommended=item.recommended,
        defaultModel=item.default_model,
        defaultModelSource=item.default_model_source,
    )


async def setup_catalog_handler(
    _conn: RpcConnection, _params: Empty, core: Core
) -> SetupCatalogResult:
    """``setup.catalog`` — the same catalogs the CLI setup wizard renders."""
    # Detection has to match the CLI's audio screen exactly (CORE-setup-catalog-audio),
    # so this reuses ``audio.capabilities`` rather than re-deriving PATH/key checks.
    report = audio_capabilities(audio_config(core), caller=speech_caller(core))
    # The vendor rows carry a live default model (CORE-default-models); asking
    # here rather than inside ``vendor_catalog`` keeps that function synchronous
    # for the CLI wizard, which has its own budget for the same call.
    defaults = await vendor_default_models(core.settings)
    return SetupCatalogResult(
        vendors=[_to_wire(item) for item in vendor_catalog(core.settings, defaults)],
        search=[_to_wire(item) for item in search_catalog()],
        browser=[_to_wire(item) for item in browser_catalog()],
        tools=[_to_wire(item) for item in tools_catalog()],
        gateway=[_to_wire(item) for item in gateway_catalog()],
        stt=[_to_wire(item) for item in stt_catalog(report["sttProviders"])],
        tts=[_to_wire(item) for item in tts_catalog(report["ttsProviders"])],
    )


def register_settings_handlers(dispatcher: RpcDispatcher) -> RpcDispatcher:
    """Register every method in :data:`HANDLED_METHODS`."""
    dispatcher.register("settings.get", settings_get_handler)
    dispatcher.register("settings.set", settings_set_handler)
    dispatcher.register("setup.catalog", setup_catalog_handler)
    dispatcher.register("provider.model.remove", provider_model_remove_handler)
    dispatcher.register("provider.model.unhide", provider_model_unhide_handler)
    return dispatcher


__all__ = ["HANDLED_METHODS", "register_settings_handlers"]
