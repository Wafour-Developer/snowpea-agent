"""Global settings (``$SNOWPEA_HOME/settings.json``).

Defaults are the ones fixed by ``docs/design/m1-core-contract.md``; the field
spelling intentionally mixes ``snake_case`` and ``camelCase`` because the
contract does.
"""

from __future__ import annotations

import json
import logging
import os
import stat
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from snowpea_core.config.paths import Paths
from snowpea_core.config.project import AllowlistEntry, ModelProfile, normalise_teams
from snowpea_core.server.errors import INVALID_PARAMS, RpcError
from snowpea_core.util.atomic import UnsafePath, read_owned, write_atomic

log = logging.getLogger("snowpea.settings")

#: Owner read/write only; ``settings.json`` holds provider credentials.
FILE_MODE = 0o600


def _chmod_quietly(path: Path) -> None:
    """Best-effort ``chmod 0600``; a filesystem without modes must not break saving."""
    try:
        os.chmod(path, FILE_MODE)
    except OSError:  # pragma: no cover - Windows/exotic filesystems
        log.debug("could not chmod %s to %o", path, FILE_MODE)

#: Regexes (ko/en) that mark a user message as something to remember by
#: itself (M5 contract §1).  They live here rather than in ``memory`` so the
#: memory package can depend on settings and not the other way round.
DEFAULT_REMEMBER_PATTERNS: tuple[str, ...] = (
    r"기억해",
    r"(?i)\bremember\s+(that\s+)?",
    r"(?i)\bnote\s+that\s+",
    r"내\s+\S+(은|는)\s+\S+.*(이다|다|야|예요|입니다)",
)

#: Output tokens one provider call may produce, before per-model clamping.
DEFAULT_MAX_TOKENS = 16384

#: Values ``agent.thinking`` and ``providers.<vendor>.thinking`` accept.
THINKING_CHOICES: tuple[str, ...] = ("on", "off", "auto")

#: Values ``agent.effort`` and ``agent.effortBy`` accept (``providers/effort.py``
#: owns the mappings; this is only what the document may say).
EFFORT_CHOICES: tuple[str, ...] = ("low", "medium", "high", "max")
DEFAULT_EFFORT = "medium"

#: Earlier built-in default teams (sorted), upgraded to DEFAULT_AGENT_TEAM on load.
_PREVIOUS_DEFAULT_TEAMS: tuple[list[str], ...] = (
    sorted(["architect", "critic", "executor", "explorer", "test-engineer", "verifier"]),
)

DEFAULT_AGENT_TEAM: tuple[str, ...] = (
    "architect",
    "critic",
    "executor",
    "explorer",
    "test-engineer",
    "verifier",
    "writer",
)


def _load_without_invalid_sections(
    cls: Any, raw: dict[str, Any], invalid: ValidationError
) -> tuple[Any, list[str]]:
    """``raw`` validated with its failing top-level sections left out.

    Returns the settings and the sections that went (``[]`` with all-default
    settings when even that does not validate).  Used only when the file on
    disk does not validate, so the daemon starts and can be repaired from.
    """
    document = dict(raw)
    gone: list[str] = []
    for _ in range(4):  # a dropped section can uncover a reference to it
        sections = sorted({
            str(error["loc"][0]) for error in invalid.errors(include_url=False)
            if error.get("loc") and str(error["loc"][0]) in document
        })
        if not sections:
            break
        for name in sections:
            document.pop(name, None)
        gone += sections
        document, _refs = _drop_unresolvable_model_refs(document)
        try:
            return cls.model_validate(document), gone
        except ValidationError as again:
            invalid = again
    return cls(), []


def _keep_invalid_copy(path: Path, source: Path | None = None) -> Path | None:
    """Copy a settings file that does not validate to ``settings.json.invalid`` (0600)
    beside ``path``; ``source`` is the file read (a linked file's target)."""
    target = path.with_name(path.name + ".invalid")
    try:
        write_atomic(target, read_owned(source or path))
    except OSError:
        return None
    return target


def settings_file(paths: Paths) -> Path:
    """The file ``settings.json`` is read from and written to (security review 9, F2).

    ``$SNOWPEA_HOME/settings.json`` itself, or — when it is a symbolic link (stow,
    chezmoi, home-manager) — the file it resolves to, resolved now, provided that
    is a regular file owned by the user.  A link to anything else (a folder, a
    file of another user, nothing, a loop) raises :class:`UnsafePath`.  The
    caller still opens the result without following a link (``read_owned``,
    ``write_atomic``), so a swap after this check is refused, not followed.
    """
    path = paths.settings_json
    if not os.path.islink(path):
        return path
    try:
        target = Path(os.path.realpath(path, strict=True))
        info = os.lstat(target)
    except (OSError, RuntimeError) as exc:
        raise UnsafePath(f"{path} is a symbolic link that does not lead to a file; replace "
                         "the link with the file itself") from exc
    geteuid = getattr(os, "geteuid", None)
    if not stat.S_ISREG(info.st_mode) or (geteuid is not None and info.st_uid != geteuid()):
        raise UnsafePath(f"{path} is a symbolic link to {target}, which is not a regular file "
                         "of yours; snowpea does not use it (replace the link with the file "
                         "itself)")
    return target


class SettingsUnreadable(RpcError):
    """``settings.json`` could not be read as a whole (security review 9, F3): snowpea
    does not write over it until the person fixes it.  An ``invalid_params`` error
    with ``details.reason: "settings_unreadable"`` for every RPC caller."""

    def __init__(self, path: Path) -> None:
        invalid = path.with_name(path.name + ".invalid")
        message = (f"{path} could not be read, so snowpea runs on defaults and does not "
                   f"write over it; fix the file (the copy as it was: {invalid}), then "
                   "restart the daemon or reload its settings, and try again")
        super().__init__(INVALID_PARAMS, message,
                         {"reason": "settings_unreadable", "path": str(path),
                          "invalid": str(invalid)})


def _unreadable_on_disk(paths: Paths) -> bool:
    """``settings.json`` exists but is not a JSON object snowpea may read."""
    if not os.path.lexists(paths.settings_json):
        return False
    try:
        raw = json.loads(read_owned(settings_file(paths)).decode("utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return not isinstance(raw, dict)


def _drop_unresolvable_model_refs(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Remove ``models.default`` / ``agents.models`` entries with no profile.

    Returns the repaired document and a human-readable list of what went, so
    the caller can log it.  Only these two keys are touched: any other
    validation failure is a real error and must still raise.
    """
    models = raw.get("models")
    profiles = models.get("profiles") if isinstance(models, dict) else None
    known = set(profiles) if isinstance(profiles, dict) else set()
    repaired = dict(raw)
    dropped: list[str] = []

    if isinstance(models, dict) and isinstance(models.get("default"), str):
        if models["default"] not in known:
            dropped.append(f"models.default={models['default']}")
            repaired["models"] = {k: v for k, v in models.items() if k != "default"}

    agents = raw.get("agents")
    if isinstance(agents, dict) and isinstance(agents.get("models"), dict):
        assignments = agents["models"]
        keep = {
            agent: profile
            for agent, profile in assignments.items()
            if isinstance(profile, str) and profile in known
        }
        if len(keep) != len(assignments):
            gone = sorted(set(assignments) - set(keep))
            dropped += [f"agents.models.{agent}={assignments[agent]}" for agent in gone]
            repaired["agents"] = {**agents, "models": keep}
    return repaired, dropped


class _Model(BaseModel):
    model_config = ConfigDict(extra="allow")


class AgentsSettings(_Model):
    max_concurrent: int = 3
    #: Per-agent model profile assignment, e.g. {"executor": "openai-fast"}.
    models: dict[str, str] = Field(default_factory=dict)
    #: Tool rounds one delegated turn may make before it has to stop and
    #: report (CORE-subagent-budget).  Either a number for every agent or, like
    #: :attr:`models`, a mapping of agent name -> number with ``"default"`` as
    #: the catch-all key. Unset uses ``defaultToolRounds`` for child sessions.
    toolRounds: int | dict[str, int] | None = None
    #: Hermes-compatible independent child budget, unless explicitly overridden.
    defaultToolRounds: int = Field(default=50, ge=1)
    #: Honour ``identity: own`` in agent definitions: their prompt replaces
    #: the core coding identity (env ``SNOWPEA_AGENT_IDENTITY`` overrides).
    #: Off until an A/B shows no task is worse for it.
    ownIdentity: bool = False
    #: Global ceiling on tool rounds for subagents.
    maxToolRounds: int | None = None
    #: Per-agent tool-round ceilings, e.g. {"explore": 8, "reviewer": 12}.
    maxToolRoundsBy: dict[str, int] = Field(default_factory=dict)
    #: Reusable global teams. The starter team keeps automatic delegation
    #: bounded to the built-in roles instead of every custom definition.
    teams: dict[str, list[str]] = Field(default_factory=dict)
    default_team: str | None = None
    #: Whether a new session starts in delegation mode: the lead hands
    #: implementation, tests and verification to the team's agents instead of
    #: doing them itself.  Off by default; ``/delegation on|off`` pins one
    #: session either way.
    delegateByDefault: bool = False
    #: In delegation mode, how many write/exec calls the lead may make itself
    #: per turn before the rest are refused with "hand it to delegate_task".
    #: The brief allows a trivial edit or one command; a lead that kept
    #: implementing everything itself is what this stops.
    leadDirectCalls: int = 3
    #: How much of the parent's context a delegated child starts with.
    #: ``"lean"`` drops the memory recall block, the skills index and the
    #: nested instruction files, and narrows a read-only child's eager tool
    #: set; ``"full"`` gives a child the same prompt a person's session gets
    #: (CORE-round-cost).
    childContext: str = "lean"
    #: When a child stops incomplete (``budget``, ``timeout``, or a failed
    #: turn with no report), how many times ``SubagentManager.run`` re-issues
    #: the work with a continuation brief before returning to the parent.
    #: Mirrors Hermes/OMC "re-issue incomplete work" rather than extending
    #: the same turn's round counter.  ``0`` disables.  Default ``3``.
    incompleteRetries: int = 3
    #: Generalist role used when no specialised ``prefer`` role is available
    #: (``delegate_task``, ultrawork, …).  A string or a list; default
    #: ``executor``.
    generalAgent: str | list[str] | None = "executor"
    #: When neither a preferred role nor the generalist is on the roster:
    #: ``general`` still tries the generalist (and stops); ``anonymous``
    #: spawns an unnamed child; ``parent`` asks the main agent to do the work
    #: without spawning.
    missingRole: str = "general"
    #: Whether a delegated child may run as an agent whose tools reach beyond
    #: the session's root agent (a ``browser`` root spawning ``browser-code``).
    #: Off: such a delegation is refused, and an unnamed or auto-picked child
    #: is narrowed to the root's tools (host-security-review).
    allowBroaderChildren: bool = False

    _normalise_teams = field_validator("teams", mode="before")(normalise_teams)


class ModelsSettings(_Model):
    #: Default profile id used for new sessions when no provider/model is explicit.
    default: str | None = None
    #: Named model profiles, keyed by user-chosen ids.
    profiles: dict[str, ModelProfile] = Field(default_factory=dict)
    #: Model slots, each a ``<profile id | vendor:model | vendor>``: ``fast`` and
    #: ``standard`` are ``delegate_task(model_category=…)`` targets (protocol
    #: 1.7.0); ``deep`` (1.33.0) is ``llm.sample``/``delegate_task`` "deep", a
    #: delegated planner/architect/critic with no model of its own and a root
    #: turn in plan mode; ``vision`` (1.33.0) describes the images a turn
    #: carries when the session's model cannot see them.  An unset slot changes
    #: nothing.  Other keys are kept but unused.
    categories: dict[str, str] = Field(default_factory=dict)


class TeamPipelineSettings(_Model):
    """``/team "<task>"`` — the roster run by role, staged (M6/M7 §9).

    ``review`` and ``test`` are three-valued on purpose: unset means "on when
    the roster has somebody for that stage", which is what makes the pipeline
    follow the team the user actually assembled instead of a global flag.
    Setting either to ``false`` turns the stage off even with an owner.
    """

    #: Ceiling on the task list the plan stage may produce.
    maxTasks: int = 8
    review: bool | None = None
    test: bool | None = None


class TeamSettings(_Model):
    max_conflict_retries: int = 2
    #: Run a read-only ``reviewer`` child over each task's merge before it is
    #: accepted (M15 §C5).  Off by default: a review is a model turn the user
    #: did not ask for, and review is opt-in everywhere in snowpea.
    review: bool = False
    pipeline: TeamPipelineSettings = Field(default_factory=TeamPipelineSettings)


#: Globs a plan-mode write may land on, relative to the workdir (M2 §9).
#: Documents only: the plan itself is a file, everything else waits for the
#: user to leave plan mode.  ``permissions/plan_paths.py`` is what reads them.
DEFAULT_PLAN_WRITABLE_GLOBS: tuple[str, ...] = (
    "**/*.md",
    "**/*.markdown",
    "**/*.txt",
    ".snowpea/plans/**",
    "docs/**",
)


class PlanModeSettings(_Model):
    """``modes.plan`` — the one place plan mode's write deny can be widened."""

    writableGlobs: list[str] = Field(
        default_factory=lambda: list(DEFAULT_PLAN_WRITABLE_GLOBS),
        description="Globs a plan-mode write may land on, relative to the workdir.",
    )


class ModesSettings(_Model):
    plan: PlanModeSettings = Field(default_factory=PlanModeSettings)


class RalphSettings(_Model):
    """The ``/ralph`` loop's stopping rule (M7 contract §4)."""

    max_iterations: int = 10


class PlanningSettings(_Model):
    """``planning`` — the plan-first gate on ``/ralph``, ``/team``, ``/ultrawork``.

    ``ask`` (default): a short request with nothing concrete in it ("개선해줘",
    "improve performance") and no current plan asks whether to plan it with
    ``/ralplan`` first; ``off`` runs it as typed (CORE-plan-continuity).
    """

    gate: Literal["ask", "off"] = "ask"


class ApprovalsSettings(_Model):
    timeoutSec: int = 300
    #: Ask before web_search / web_extract in accept mode too (addendum 18).
    #: Off by default: they are read-only fetches, and a subagent doing a
    #: lookup raised dozens of approval cards.
    readOnlyWebAsk: bool = False


class QuestionsSettings(_Model):
    """``ask_user``.  Longer than an approval: a real question needs thinking about."""

    timeoutSec: int = 600


class AgentImagesSettings(_Model):
    """Pictures sent to a hosted model (owner: "as conservative as possible").

    Every image kept in a session's history is sent again on every round, at
    roughly 1-1.5k input tokens apiece for a 1568 px screenshot.  These caps
    apply to hosted vendors; a self-hosted server keeps its own two-image cap.
    """

    #: Full images kept in the history; older ones become a text stub.
    #: ``0`` keeps every image.
    maxKept: int = Field(default=4, ge=0, le=100)
    #: Stubbing waits until ``maxKept + stubBatch`` images and then stubs down to
    #: ``maxKept`` at once: rewriting an old message breaks the provider's
    #: cached prefix from there on, so it happens once per batch, not per round.
    stubBatch: int = Field(default=4, ge=0, le=100)
    #: OpenAI's ``detail`` for a screenshot a tool took (browser, host
    #: screenshot): ``low`` is a fixed 85 tokens.  Sent to OpenAI and the
    #: ChatGPT backend only; ``auto`` sends nothing.
    screenshotDetail: Literal["low", "high", "auto"] = "low"
    #: Longest edge of a tool's screenshot sent to a hosted model.  An image
    #: the person attaches, or one ``view_image`` opens, keeps its own edge.
    maxEdge: int = Field(default=1024, ge=256, le=4096)


class AgentSettings(_Model):
    #: Hermes-compatible tool-use round budget; max_turns is accepted in JSON.
    max_tool_rounds: int = Field(default=500, ge=1)
    #: Automatic budget renewals before Continue/Stop; zero disables renewals.
    auto_budget_continuations: int = Field(default=10, ge=0)
    #: The cap instead, when the person asked this turn to finish the work
    #: ("끝까지 진행해줘", "finish it"): automatic budget renewals and
    #: unfinished-work continuations both run up to it (the larger of the two
    #: settings wins).  ``auto_budget_continuations: 0`` still disables
    #: renewals, and the loop and no-progress guards still apply.
    finish_request_continuations: int = Field(default=30, ge=0)
    #: Rounds granted to verify-on-stop and Stop-hook continuations that fire
    #: after a budget probe, counted against ``auto_budget_continuations``.
    verify_continue_rounds: int = Field(default=20, ge=1)
    #: Retries of a model call that failed transiently (timeout, reset, 429/5xx),
    #: with 2 s, 4 s, 8 s … backoff; 0 turns retrying off.
    provider_retries: int = Field(default=3, ge=0)
    #: Seconds a model server may stay silent on the socket before the call
    #: fails (and is retried): the HTTP read timeout (1.37.0).  ``None`` keeps
    #: each adapter's own (300 s; the Anthropic SDK's 600 s).
    provider_timeout_sec: float | None = Field(default=None, ge=5)
    #: Seconds without the first streamed event before the call is treated as
    #: timed out and retried; ``0`` waits (a long local prefill is normal).
    provider_first_token_sec: float = Field(default=0, ge=0)
    #: Seconds between two streamed events before the call is treated as
    #: timed out; ``0`` waits.  Adapters emit a tool call only when its
    #: arguments are complete, so a long file write is silent: keep this off
    #: or generous.
    provider_idle_sec: float = Field(default=0, ge=0)
    #: Seconds one model step may spend over all its tries.  A server that stays
    #: silent for the read timeout gets one more try, not three; once this much
    #: time has passed no further retry starts and the turn ends with "model
    #: server too slow".  ``0`` removes the cap.  The first-token and idle
    #: limits stay off by default: a long local prefill is silent by design.
    provider_step_budget_sec: float = Field(default=600, ge=0)
    #: Seconds a model call that never reached the server (DNS failure,
    #: connection refused or unreachable, connect timeout) keeps being retried,
    #: counted from the first such failure.  These retries do not use up
    #: ``provider_retries`` or the step budget: nothing was sent.  ``0`` counts
    #: them as ordinary retries.
    provider_connect_wait_sec: float = Field(default=300, ge=0)
    #: Consecutive rounds with no new call signature or output before stopping.
    no_progress_rounds: int = Field(default=40, ge=0)
    #: Optional wall-clock ceiling for one turn. ``0`` keeps Hermes-like unlimited.
    turn_max_minutes: float = Field(default=0, ge=0)
    #: Optional provider-reported token ceiling for one turn. ``0`` is unlimited.
    turn_max_tokens: int = Field(default=0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _max_turns_alias(cls, value: Any) -> Any:
        if isinstance(value, dict) and "max_turns" in value:
            value = dict(value)
            value["max_tool_rounds"] = value.pop("max_turns")
        return value

    #: What to do with prompts submitted while a turn is busy:
    #: ``"steer"`` folds them into the running turn before the next model call,
    #: ``"queue"`` keeps the legacy "run as a later turn" behaviour.
    busy: Literal["steer", "queue"] = "steer"
    #: Verify-on-stop (Hermes): a turn that edited code and ran no passing check
    #: since — or changed a UI file and never looked at it in the browser — is
    #: sent back to verify, at most twice.  ``"auto"`` is on everywhere except
    #: messaging gateways.
    verifyOnStop: Literal["auto", "on", "off"] = "auto"
    #: Times one turn is sent back when the model's final answer lists work
    #: it could still do now ("남은 일 (다음 턴): 1. …") and asks the person
    #: nothing (``agent/unfinished_work.py``); ``0`` turns it off.
    unfinished_continue: int = Field(default=2, ge=0)
    #: Tool rounds after which a person's main turn that has only read (no
    #: write, edit, mutating command or browser action) is told once to answer
    #: now if it can (``agent/answer_nudge.py``); ``0`` turns it off.
    answerNudgeRounds: int = Field(default=20, ge=0)
    #: Language the model answers in.  ``"auto"`` follows whatever the user
    #: wrote; a tag like ``"ko"`` emits a directed override (CORE-prompts).
    replyLanguage: str = "auto"
    #: Output budget for one provider call.  A reasoning model spends this on
    #: hidden thinking *before* it writes anything, so the old 4096 produced
    #: empty and half-written answers; the default is generous and clamped per
    #: model by ``providers/context_windows.py`` (CORE-reasoning-budget).
    max_tokens: int = DEFAULT_MAX_TOKENS
    #: ``"on"`` | ``"off"`` | ``"auto"``.  ``"auto"`` thinks in the session a
    #: person is watching and stays quiet in a delegated one, where the report
    #: is the whole output.  ``settings.providers.<vendor>.thinking`` overrides
    #: it per vendor, and an agent definition's ``thinking:`` outranks both.
    thinking: str = "auto"
    #: How hard a reasoning model may think: ``"low"`` | ``"medium"`` |
    #: ``"high"`` | ``"max"``.  One scale for every vendor; each adapter maps
    #: it to its own request field (``providers/effort.py``, CORE-effort).
    effort: str = DEFAULT_EFFORT
    #: Per-vendor and per-model effort rules, e.g.
    #: ``{"openai": "high", "anthropic:claude-opus-4-1": "max"}``.  The
    #: ``"<vendor>:<model>"`` rule wins over the bare ``"<vendor>"`` one.
    effortBy: dict[str, str] = Field(default_factory=dict)
    #: A model's own effort scale: ``{"<vendor>:<model>" | "<model>": {"tiers":
    #: {"low": "low", "high": "xhigh"}, "field": "reasoning_effort" | "template"}}``.
    #: Tiers left out do not exist for that model; ``{}`` means it has none.
    #: Qwen3.8 Flash Next is built in (``providers/effort.py``).
    effortMap: dict[str, Any] = Field(default_factory=dict)
    #: Characters of one project instruction file (AGENTS.md, CLAUDE.md,
    #: .snowpea/instructions.md, .cursorrules) that reach the prompt, and the
    #: ceiling on the merged block.  ``None`` derives it from the session's
    #: context window, clamped to [20_000, 500_000] (CORE-context-files),
    #: with the floor dropping to 8_000 for windows <= 32k (CORE-round-cost).
    contextFileMaxChars: int | None = None
    #: Characters the whole ``# Project Context`` block may spend, across
    #: every instruction file it quotes.  ``None`` derives it from the
    #: session's context window, clamped to [12_000, 120_000]; past it the
    #: deepest files are truncated first (CORE-round-cost).
    contextFilesMaxChars: int | None = None
    #: Skip project instruction files entirely, the way Hermes'
    #: ``--ignore-rules`` does — for a session that must run on snowpea's own
    #: defaults, or to reproduce a problem without the project's prose.
    ignoreContextFiles: bool = False
    #: Merge the person's global guidelines (``$SNOWPEA_HOME/AGENTS.md``, M90
    #: §17) into every session's context block, before the project's files.
    #: ``ignoreContextFiles`` does not turn them off; this does.  This and the
    #: cap below are a local person's (``guidelines.PERSON_SETTINGS``).
    globalGuidelines: bool = True
    #: Save cap of the global guidelines (``guidelines.set`` refuses more);
    #: the file is never cut in the prompt.  At most ``guidelines.MAX_CHARS_LIMIT``.
    globalGuidelinesMaxChars: int = Field(default=10_000, ge=1, le=200_000)
    #: False keeps every tool result in the outgoing request verbatim.  True
    #: replaces results older than :attr:`keepToolRounds` tool rounds with a
    #: one-line stub and head/tail trims the long ones that remain
    #: (CORE-repeat-guard).  The stored transcript is never changed.
    pruneToolOutputs: bool = True
    #: Tool rounds whose results reach the provider in full.
    keepToolRounds: int = 6
    #: When true, image paths written in a prompt without ``@`` are attached
    #: automatically (CORE-prompt-refs).
    autoAttachImages: bool = True
    #: How many pictures a hosted model is sent, and how big (``agent.images``).
    images: AgentImagesSettings = Field(default_factory=AgentImagesSettings)


class DaemonSettings(_Model):
    idleTimeoutSec: int = 1800
    #: Keep the machine from idle-sleeping while a turn runs (``caffeinate -i``
    #: on macOS, ``systemd-inhibit --what=idle`` on Linux,
    #: ``SetThreadExecutionState`` on Windows).  The display still sleeps and
    #: closing a laptop's lid still sleeps the machine.
    keepAwake: bool = True


class WebTunnelSettings(_Model):
    """``web.remote.tunnel`` (1.73.0): a local person's only (``settings_gate``)."""

    provider: Literal["off", "cloudflare-quick", "cloudflare", "ngrok"] = "off"
    #: Start it with the daemon when web.remote is on.
    autoStart: bool = True
    #: ``cloudflare``: the public hostname of the named tunnel.
    hostname: str = ""
    #: Absolute path of the tunnel program; empty: PATH, then ``$SNOWPEA_HOME/bin``.
    binary: str = ""


class WebRemoteSettings(_Model):
    """snowpea web from another machine (``docs/manual/en/web.md``).

    Read at daemon start; a change applies on the next restart.  The password
    is never here: ``snowpea web password`` keeps a scrypt hash in
    ``credentials.json``.
    """

    enabled: bool = False
    host: str = "0.0.0.0"
    port: int = Field(default=8787, ge=0, le=65535)
    username: str = ""
    sessionHours: int = Field(default=12, ge=1)
    #: Origins besides the request's own scheme+host the WebSocket accepts.
    allowedOrigins: list[str] = Field(default_factory=list)
    #: Believe ``X-Forwarded-Proto``/``X-Forwarded-For`` (only behind your own proxy).
    trustProxy: bool = False
    #: The widest mode a remote sign-in may use (security review 7): it cannot
    #: raise a session or a job above it, nor start or prompt one already above
    #: it.  ``auto`` (the default) is no limit.  Read at every call, so a change
    #: applies at once.  It stops unattended runs, not the holder of the link:
    #: that person still answers each approval (``session/mode_guard.py``).
    maxMode: Literal["plan", "accept", "auto"] = "auto"
    #: A remote sign-in may start, type into and resize terminals (watching one is
    #: always allowed).  A local person's switch; over the tunnel the terminal unlock
    #: still applies.  Terminals also need ``maxMode`` ``auto`` for a remote sign-in.
    terminals: bool = True
    #: A remote web sign-in may use already-connected machines (M40, default off).
    machines: bool = False
    #: Public URL through an ngrok or Cloudflare tunnel (M37, 1.73.0).  The tokens
    #: live in ``credentials.json``, never here.
    tunnel: WebTunnelSettings = Field(default_factory=WebTunnelSettings)


class WebSettings(_Model):
    remote: WebRemoteSettings = Field(default_factory=WebRemoteSettings)


class SearchModelSettings(_Model):
    """A configured provider's model used as the ``provider_model`` search engine.

    ``search``/``extract`` record what the last probe (``snowpea search model``)
    saw the model actually do, so a model that cannot search is skipped with a
    reason instead of costing a slow failed call on every ``web_search``.
    """

    #: A key under ``settings.providers`` (e.g. ``alibaba``).
    provider: str = ""
    model: str = ""
    #: The probe saw the model call its built-in web search.
    search: bool = False
    #: The probe saw the model's built-in page extractor return page text.
    extract: bool = False
    #: ISO time of the last probe.
    checkedAt: str | None = None
    #: What the last probe reported when something did not work.
    detail: str | None = None


class SearchSettings(_Model):
    """Which web-search provider ``web_search`` prefers (M2 contract §3)."""

    #: Primary engine.
    provider: str = "ddgs"
    #: Asked when the primary cannot answer, before the built-in fallback chain.
    secondary: str | None = None
    #: The model behind the ``provider_model`` engine, when one was set up.
    model: SearchModelSettings | None = None
    #: Per-provider credentials, e.g. ``{"brave_free": {"api_key": "..."}}``.
    credentials: dict[str, dict[str, Any]] = Field(default_factory=dict)


class BrowserModuleSettings(_Model):
    """The headless browser module core installs (M90 §16).  A local person's only."""

    #: Plain ``snowpea update`` (and its daemon check) updates the installed module too.
    autoUpdate: bool = True
    #: Feed URL override (https; http only on loopback, for tests).  The feed is
    #: still verified with the key pinned in core.
    feed: str | None = None
    #: Run a module whose ``--version-json`` reports ``sandbox: none``.
    allowNoSandbox: bool = False


class BrowserAgentsSettings(_Model):
    """The ``agents`` instances of the headless module (M90 §7.8, WP28): one
    browser process per profile key (a root session, or ``job-<id>``)."""

    #: Running key processes at most; one more key falls back to Playwright
    #: Chromium with a notice (``agents_busy``).
    maxSessions: int = Field(default=8, ge=1, le=64)
    #: Minutes without a ``browser_*`` call after which a key's process is
    #: stopped (its profile folder stays).  Fractions are for tests.
    sessionIdleMinutes: float = Field(default=15, gt=0, le=24 * 60)


class BrowserSettings(_Model):
    """Which browser provider the ``browser_*`` tools drive (M2 contract §4)."""

    #: M90 §7.8: ``snowpea`` (the default since WP28) resolves per session: the
    #: session's own browser host, then the headless module's ``agents``
    #: process for its profile key, then ``local_chromium`` with one notice.
    #: An explicit ``local_chromium`` stored by an older setup is kept.
    provider: str = "snowpea"
    #: Who wrote ``provider``: ``"setup"`` (the wizard's default) or
    #: ``"person"`` (a choice); ``None`` before M90 (§7.8.6).
    providerChosenBy: Literal["person", "setup"] | None = None
    agents: BrowserAgentsSettings = Field(default_factory=BrowserAgentsSettings)
    headless: bool = True
    credentials: dict[str, dict[str, Any]] = Field(default_factory=dict)
    #: Agent definition a session gets when a browser-kind client creates it
    #: without naming one (addendum 17), e.g. the plugin's ``browser`` agent.
    defaultAgent: str | None = None
    #: Site memory (addendum 20): False refuses ``site.get`` / ``site.put`` /
    #: ``site.mark``; ``site.list`` / ``site.delete`` keep working so the user
    #: can still see and clear what was remembered.  The browser's
    #: "remember site structure" switch writes it through ``settings.set``.
    siteMemory: bool = True
    #: Model for the host's ``llm.sample {modelCategory: "fast"}`` and for
    #: ``delegate_task {model: "fast"}`` (addendum 23): a profile id, a
    #: ``vendor:model`` pair or a bare vendor.  Unset, ``models.categories.fast``
    #: answers, and then the session's own model.
    fastModel: str | None = None
    #: M90 §16: the headless module (``snowpea install browser``).
    module: BrowserModuleSettings = Field(default_factory=BrowserModuleSettings)


class ToolsSettings(_Model):
    """Limits shared by every tool that returns fetched or scanned text."""

    max_output_chars: int = 20_000
    #: Lines of ``shell`` / ``grep`` / ``glob`` / ``list_dir`` output kept in
    #: context before the middle is spilled to a file the agent can read back
    #: (M15 §A4).
    maxResultLines: int = 400
    #: Characters of a browser tab snapshot (a host result with ``meta.kind:
    #: "snapshot"``) kept in the conversation; past this the middle goes to a
    #: file the agent can read back.  Applied once, when the result arrives, so
    #: the stored message never changes afterwards (prefix caching).
    snapshotMaxChars: int = 40000
    #: Longest MCP tool result kept in the conversation; the rest is on disk
    #: with a pointer.  An 80 KB ``get_project`` is ~25k tokens on every later
    #: request, and a few of them turn each model call into minutes of prefill.
    mcpResultMaxChars: int = 24000
    #: Longest result of any other tool kept in the conversation (M16 P1.4);
    #: past it the middle goes to a file with a read/grep pointer.  Scanning
    #: tools are cut earlier, by lines (``maxResultLines``).
    maxResultChars: int = 100000
    #: False disables the read-before-write guard (M15 §A3): ``patch`` and
    #: ``write_file`` stop refusing a write to a file this session has not read
    #: in full.  The prompt rule stays either way.
    readBeforeWrite: bool = True
    #: False disables the repeat guard (CORE-repeat-guard): a re-read of an
    #: unchanged file, an identical call repeated in a row and a call whose
    #: output never changes all stop being stubbed, warned about or refused.
    repeatGuard: bool = True
    #: Tool categories the setup wizard turned on (M3 contract §5).  Empty
    #: means "nothing was chosen yet", which every reader treats as the
    #: catalog defaults in ``setup/catalog.py``.
    enabled_categories: list[str] = Field(default_factory=list)
    #: Send only the core tools' schemas each round and name the rest in one
    #: grouped line, which ``tool_search`` expands on demand
    #: (CORE-round-cost).  False restores the full list on every round.
    deferred: bool = True
    #: Tools that must be sent in full whatever the default eager set says —
    #: an MCP tool a project leans on, say.
    eager: list[str] = Field(default_factory=list)
    #: True puts each tool's description in the system prompt's tool list as
    #: well.  Every adapter sends tools natively, with their descriptions, so
    #: by default the list is names only — the same text twice cost a browser
    #: session ~5.6k tokens a round.
    listDescriptions: bool = False
    #: Honour ``deferredTools`` in agent definitions and ``deferred`` on host
    #: tool specs (env ``SNOWPEA_AGENT_DEFERRED`` overrides).  Off until an
    #: A/B shows no task is worse for it.
    agentDeferred: bool = False


class CheckpointsSettings(_Model):
    """Per-turn filesystem checkpoint retention and shell scanning."""

    enabled: bool = True
    maxTurns: int = 100
    maxBytes: int = 500 * 1024 * 1024
    scanShellWrites: bool = True


class MediaMcpSettings(_Model):
    """How to reach the snowpea-studio MCP server (M2 contract §5)."""

    command: str | None = None
    args: list[str] = Field(default_factory=list)
    url: str | None = None
    api_key: str | None = None
    env: dict[str, str] = Field(default_factory=dict)

    def configured(self) -> bool:
        """True once a command or a url is known; credentials gate the tools."""
        return bool(self.command) or bool(self.url)


class MediaSettings(_Model):
    mcp: MediaMcpSettings = Field(default_factory=MediaMcpSettings)


#: Value an older settings file may carry for a voice provider.  It used to
#: mean "try every backend in order"; it now reads as **unset**, which means
#: that direction of voice is off until the user picks an engine.  Rewritten
#: away on the next save, so it disappears rather than lingering.
LEGACY_AUTO = "auto"


def _drop_auto(value: Any) -> Any:
    """``"auto"`` -> ``None``.  There is no chain to fall back to any more."""
    return None if isinstance(value, str) and value.strip().lower() == LEGACY_AUTO else value


class SttSettings(_Model):
    """Speech to text (CORE-multimodal).

    ``provider`` is **unset** (voice in is off) or one engine's id.  There is
    no ``"auto"``: a chain that silently tried five backends meant a user who
    asked for voice and got silence had no way to tell which of them had been
    tried, and the honest answer — "nothing is set up" — was the one the code
    could never give.  The OpenAI credentials are not repeated here: the
    provider registry's ``openai`` key is reused.
    """

    provider: str | None = None
    #: ``command`` backend only: a template containing ``{path}``.
    command: str | None = None
    #: Backend-specific model id (``whisper-1``, ``base``, …).
    model: str | None = None
    #: ``"auto"`` (the engine detects, or the reply language decides) or a
    #: BCP-47 tag that forces one.  It is not only a hint: a single-language
    #: engine like a sherpa Zipformer has *one model per language*, so this is
    #: what picks the model.
    language: str = "auto"

    _drop_auto_provider = field_validator("provider", mode="before")(_drop_auto)


class TtsSettings(_Model):
    """Text to speech (CORE-multimodal)."""

    enabled: bool = True
    #: **Unset** (voice out is off) or one engine's id.  See :class:`SttSettings`.
    provider: str | None = None
    #: ``command`` backend only: a template containing ``{text}`` and ``{out}``.
    command: str | None = None
    model: str | None = None
    #: The voice for one language, kept for settings written before
    #: :attr:`voices` existed.  It reads as ``voices["*"]``.
    voice: str | None = None
    #: Voice per language: ``{"ko": "F2", "en": "M1", "*": "M1"}``.  A reply is
    #: spoken with its own language's entry, then ``*``, then the engine's own
    #: default — one engine can sound like a different person per language,
    #: which is the whole reason this is a mapping rather than a string.
    voices: dict[str, str] = Field(default_factory=dict)
    #: Speak every assistant reply without being asked.
    autoSpeak: bool = False
    #: Also say the opening acknowledgement — the line the agent writes before
    #: its first tool call.  A silent minute after a spoken request feels dead,
    #: and the agent has already said what it is about to do.
    speakAck: bool = True

    _drop_auto_provider = field_validator("provider", mode="before")(_drop_auto)


class AudioSettings(_Model):
    """Voice in and out; every part degrades to off with a reason."""

    stt: SttSettings = Field(default_factory=SttSettings)
    tts: TtsSettings = Field(default_factory=TtsSettings)
    #: Force one player / recorder instead of the first one found on PATH.
    player: str | None = None
    recorder: str | None = None


class MemorySettings(_Model):
    """Long-term memory (M5 contract §1)."""

    enabled: bool = True
    #: How many memories the retrieval hook puts in the system prompt.
    top_k: int = 8
    #: Regexes (ko/en) that make a user message worth remembering by itself.
    auto_remember_patterns: list[str] = Field(
        default_factory=lambda: list(DEFAULT_REMEMBER_PATTERNS)
    )
    #: Kept so existing settings files stay valid.  ``save_memory`` no longer
    #: asks whether a note is the project's or global: the question blocked
    #: the turn for up to 600 s (feedback report), so a note without a scope
    #: goes to the project at once whatever this says.
    askScope: bool = True
    #: Project memories listed in the standing digest every turn starts with.
    digestEntries: int = 30
    #: Character budget for that digest's project section; the rest is counted
    #: in a "… and K more" line rather than dropped silently.
    digestChars: int = 6000
    #: True puts pages a browser host ingested (the ``browser`` namespace) in
    #: the automatic recall block again.  Off by default: that namespace is
    #: raw page text, noisy and page-derived, so it is only searched when
    #: asked (``search_memory {namespace: "browser"}``; snowpea-browser
    #: addendum 22).
    recallBrowser: bool = False
    #: After a completed turn of the person's own words, propose at most one
    #: lasting preference (shopping, output, site habit) from those words:
    #: ``"off"`` never, ``"suggest"`` sends a ``memory.candidate`` event and
    #: stores nothing until ``memory.confirm``, ``"on"`` stores it as
    #: ``auto-pref`` (snowpea-browser addendum 27, C7).  Off until a client
    #: has asked the person.
    autoExtract: Literal["off", "suggest", "on"] = "off"


class SchedulerSettings(_Model):
    """The scheduler loop (M5 contract §2)."""

    enabled: bool = True
    #: How often the daemon looks for due jobs.
    tickSec: int = 15
    #: A ``once`` job missed while the daemon was down still runs if it is less
    #: than this late; anything older is marked missed and disabled.
    catchUpSec: int = 3600
    #: How long an approval a scheduled run needs waits for a person (1.68.0).
    #: Longer than ``approvals.timeoutSec``: nobody is at the screen when a
    #: routine fires, so the request has to outlast a notification being seen.
    #: A job's own ``approvalTimeoutSec`` wins.  Runs fire one after another,
    #: so a waiting run holds later due jobs back for up to this long.
    approvalTimeoutSec: int = 900


class StorageSettings(_Model):
    """Growth control for ``state.db`` (scale audit 2026-12-08); all of it off by default.

    See ``session/growth.py``.  ``storage.compact`` and ``storage.vacuum`` (and
    ``snowpea storage``) run on demand whatever these say.
    """

    #: Fold the streaming fragments of turns that finished more than this many
    #: days ago into one event per run (what a coalesced replay shows).  Null
    #: or 0: never.
    fragmentRetentionDays: int | None = None
    #: Fold and drop the provider history of subagent sessions closed more
    #: than this many days ago; their transcript stays.  Null or 0: never.
    subagentCompactionDays: int | None = None
    #: How often the daemon runs the two above, while no turn runs (at least 1).
    maintenanceIntervalHours: int = 24


class UpdatesSettings(_Model):
    """Update checking and the channel upgrades come from (CORE-update)."""

    #: False turns the daily background check off; the RPC still works on demand.
    check: bool = True
    #: ``"auto"`` prefers PyPI and falls back to git tags; ``"pypi"`` and
    #: ``"git"`` pin one source.
    channel: str = "auto"


class ContextSettings(_Model):
    """Context-window accounting and compaction (CORE-context)."""

    #: False turns automatic compaction off entirely; ``/compact`` still works.
    autoCompact: bool = True
    #: Percentage of the model's context window at which a turn compacts first.
    autoCompactPercent: int = 85
    #: Messages kept verbatim after the summary when compacting.
    keepLastMessages: int = 4


class LspSettings(_Model):
    """Language-server integration (M13 contract §3).

    Off-by-default auto-install is deliberate: AC-46 requires that nothing is
    ever downloaded unless the user asked for it, so a server that is not on
    PATH simply produces no diagnostics.
    """

    #: False takes the seven ``lsp_*`` tools out of ``tool.list`` and stops the
    #: ``Diagnostics`` block being appended to an edit.
    enabled: bool = True
    #: True lets snowpea install a missing server with npm, pip, go, dotnet or
    #: rustup into ``$SNOWPEA_HOME/lsp``.  False never touches the network
    #: unless the user asks for one with ``lsp.install``.
    autoInstall: bool = False
    #: Server ids to leave alone, e.g. ``["eslint"]``.
    disabled: list[str] = Field(default_factory=list)
    #: Default-off builtins to turn on as they are, e.g. ``["ruff", "ty"]``;
    #: unlike an ``lsp.servers`` entry this keeps their auto-install.
    enable: list[str] = Field(default_factory=list)
    #: User-defined servers, and overrides for builtin ones:
    #: ``{"clangd": {"command": ["clangd", "--header-insertion=never"]}}``.
    servers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    #: Seconds a server may sit unused before it is shut down; 0 disables the
    #: sweep and keeps every started server alive for the daemon's lifetime.
    idleTimeoutSec: int = 600


class McpSettings(_Model):
    """Extra MCP servers and their permission tags (M2 contract §6)."""

    #: ``{"server": "network"}``; anything absent defaults to ``network``.
    permissions: dict[str, str] = Field(default_factory=dict)
    #: Servers declared inline, same shape as ``.mcp.json``'s ``mcpServers``.
    servers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    enabled: bool = True
    #: ``${NAME}`` variables a project, plugin or draft MCP entry may expand
    #: (1.34.0).  The user's own ``$SNOWPEA_HOME/.mcp.json`` and
    #: ``mcp.servers`` expand any name; everything else only these.
    allowVars: list[str] = Field(default_factory=list)


class SkillRegistrySettings(_Model):
    """The hosted skill registry ``skill.search``/``skill publish`` talk to.

    ``url`` and ``token`` are both overridable per call: ``url`` by
    ``SNOWPEA_REGISTRY_URL`` or ``--registry``, ``token`` by
    ``SNOWPEA_REGISTRY_TOKEN`` or ``--token``.  ``None`` means "use the
    built-in default" (``registry_client.REGISTRY_URL``), not "no registry".
    """

    url: str | None = None
    token: str | None = None


class SkillsSettings(_Model):
    """Skill discovery/publishing configuration (M6-M7 §1, M15 §B)."""

    registry: SkillRegistrySettings = Field(default_factory=SkillRegistrySettings)
    #: List every installed skill in the system prompt, so the model can see
    #: what exists without calling a tool first (M15 §B1).
    indexInPrompt: bool = True
    #: Ceiling on the index; the rest is summarised as "… and K more".
    indexMaxEntries: int = 60
    #: ``skill_view`` results loaded within this many turns survive a
    #: compaction intact instead of being replaced by a prune marker.
    protectRecentViews: int = 2
    #: Skill and command names switched off (1.34.0): left out of the prompt
    #: index, the slash commands and auto-injection, but still listed (with
    #: ``enabled: false``), readable and removable.  ``<plugin>:<name>`` names
    #: one plugin's copy.
    disabled: list[str] = Field(default_factory=list)
    #: Read what Codex has installed (``$CODEX_HOME``, else ``~/.codex``):
    #: its plugins, skills, prompts and agent roles, and a project's
    #: ``.agents/skills``.  Claude Code's tree has no switch: it is read
    #: whenever it exists.
    importCodex: bool = True


class JarvisDelegationSettings(_Model):
    """Delegation defaults (M19, 1.53.0); grants themselves live in ``jarvis/delegation.db``."""

    #: Level with no grant: ``staged`` lets Jarvis decide only safe approvals
    #: and how-to questions.  ``full`` is not a settable default (security
    #: review H2): "everything delegated" is a global grant the person makes
    #: through ``jarvis.delegation.set``; a stored ``full`` loads as ``staged``.
    default: Literal["staged"] = "staged"

    @field_validator("default", mode="before")
    @classmethod
    def _no_full_default(cls, value: Any) -> Any:
        if value == "full":
            LEGACY_VALUES.add("jarvis.delegation.default=full")
            return "staged"
        return value
    #: Lifetime of a project grant given without an expiry, in hours.
    projectTtlHours: int = Field(default=24, ge=1, le=24 * 365)
    #: 1.56.0: a remote web login may give a grant — re-authenticated with the
    #: remote password, one session or project, no guarded classes, at most 24 h
    #: (``jarvis/remote_grant.py``).  Off by default; a local person's switch:
    #: ``jarvis.*`` is never written by a remote login, a browser or a connector
    #: (``settings_gate.PERSON_LOCAL_ONLY``), waits for a local person when edited
    #: on disk (``hot_reload.GATED_SECTIONS``), and the ``settings_set`` tool
    #: refuses it.  A degraded settings document reads it as off.
    remoteGrant: bool = False


class JarvisSessionsSettings(_Model):
    """The per-session Jarvis switch (1.56.0, owner decision 2026-11-17).

    Jarvis sees only the sessions whose switch is on; the switch itself lives
    with the delegation rules (``jarvis/delegation.db``), never in this file.
    """

    #: What a NEW session starts with: ``off`` (default) or ``on``.  Sessions
    #: Jarvis itself creates always start on; children and forks inherit their
    #: parent's switch.  A local person's setting like every ``jarvis.*`` key
    #: (``settings_gate.PERSON_LOCAL_ONLY``, ``hot_reload.GATED_SECTIONS``; the
    #: ``settings_set`` tool refuses it).  A degraded settings document reads
    #: it as ``off``.
    default: Literal["off", "on"] = "off"


class JarvisProactiveSettings(_Model):
    """What Jarvis tells the person without being asked (M19, 1.53.0)."""

    finished: bool = True
    error: bool = True
    needsYou: bool = True
    decided: bool = True


class JarvisBriefingSettings(_Model):
    """The periodic briefing (M19 WP8); off until the person asks for one."""

    enabled: bool = False
    #: Cron expression, daemon-local time.
    schedule: str = "0 9 * * 1-5"
    instructions: str = ""
    #: IANA zone the schedule is read in; ``None`` is the daemon's.
    timezone: str | None = None
    #: What it covers: ``sessions``, ``waiting``, ``todos``, ``mail``, ``calendar``.
    sections: list[str] = Field(
        default_factory=lambda: ["sessions", "waiting", "todos", "mail", "calendar"]
    )


class JarvisProjectBriefingSettings(_Model):
    """One project's own briefing (M90 §6); the root is the key."""

    project: str
    enabled: bool = True
    #: Cron expression of its own briefing; None = a block inside the global one.
    schedule: str | None = None
    timezone: str | None = None
    #: sessions, waiting, changes, todos (mail and calendar stay global).
    sections: list[str] = Field(
        default_factory=lambda: ["sessions", "waiting", "changes", "todos"]
    )
    instructions: str = ""


class JarvisBriefingsSettings(_Model):
    """Per-project briefings (M90 §6)."""

    projects: list[JarvisProjectBriefingSettings] = Field(default_factory=list)


class JarvisBudgetSettings(_Model):
    """Jarvis's allowance; once spent, everything goes to the person (M19, 1.53.0)."""

    wakesPerHour: int = Field(default=30, ge=1, le=3600)
    #: Tokens the Jarvis session may use per local day; 0 means no cap.
    dailyTokens: int = Field(default=2_000_000, ge=0)


class JarvisLoopQuietHours(_Model):
    """When only ``urgent`` loop reports reach the person (M90 §18.2)."""

    #: ``HH:MM``, read in ``timezone``; an end before the start runs past midnight.
    start: str = "22:00"
    end: str = "08:00"
    #: IANA zone; ``None`` is the daemon's.
    timezone: str | None = None
    #: The days on which quiet hours start (``mon`` … ``sun``); ``None`` is every day.
    days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] | None = None

    @field_validator("start", "end")
    @classmethod
    def _clock_time(cls, value: str) -> str:
        parts = value.strip().split(":")
        if (len(parts) != 2 or not all(part.isdigit() and len(part) == 2 for part in parts)
                or int(parts[0]) > 23 or int(parts[1]) > 59):
            raise ValueError("quiet hours are HH:MM (00:00-23:59)")
        return value.strip()

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value.strip())
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}") from exc
        return value.strip()


class JarvisLoopSettings(_Model):
    """Jarvis's periodic review of every exposed project (M90 §18.2)."""

    #: On while Jarvis mode is on (L1); the loop stops with Jarvis mode.
    enabled: bool = True
    #: Minutes between regular ticks (L3).
    intervalMinutes: int = Field(default=60, ge=5, le=24 * 60)
    #: Quiet ticks double the interval up to this (L3).
    maxIntervalMinutes: int = Field(default=240, ge=5, le=7 * 24 * 60)
    #: Quiet ticks in a row before the interval doubles.
    quietTicksBeforeBackoff: int = Field(default=3, ge=1, le=100)
    #: ``None``: off (L4).
    quietHours: JarvisLoopQuietHours | None = None
    #: The loop's share of ``jarvis.budget.dailyTokens``; past it the loop is table-only.
    dailyTokenShare: float = Field(default=0.4, ge=0.0, le=1.0)
    #: A review wake is interrupted once it used this many tokens (``truncated``).
    maxTokensPerTick: int = Field(default=60_000, ge=1000, le=2_000_000)
    #: A request waiting for the person this long is an early trigger.
    waitingNudgeMinutes: int = Field(default=120, ge=1, le=7 * 24 * 60)
    #: ``session_ask`` (§18.4): at most one status question per session this often.
    askPerSessionMinutes: int = Field(default=30, ge=1, le=24 * 60)
    #: ``session_ask``: at most this many status questions per rolling hour, in total.
    asksPerHour: int = Field(default=12, ge=0, le=200)
    #: M90 §18.8 loop breaker: Jarvis's answers, prompts and asks per session per
    #: hour; past it everything for that session is the person's for the hour.
    maxActionsPerSessionHour: int = Field(default=10, ge=1, le=1000)
    #: M90 §18.5-18.6 (L6): Jarvis may answer by citing the person's decision records.
    precedents: bool = True
    #: M90 §18.7 (L5): no delay; Jarvis's direct answers go out at once.  Kept as a
    #: setting with its decided default; only 0 is acted on in this release.
    answerDelaySeconds: int = Field(default=0, ge=0, le=600)
    #: M90 §18.5: the person's own patterns (case-insensitive text, or a glob with
    #: ``*``/``?``) matched against a request's text and command: a match is always
    #: the person's, whatever was delegated or decided before.  A local person's only.
    alwaysAsk: list[str] = Field(default_factory=list, max_length=200)


class JarvisMessengerSettings(_Model):
    """Messenger behaviour in Jarvis mode (M19, 1.53.0)."""

    #: While Jarvis mode is on, every binding talks to the Jarvis session
    #: (stored targets are kept, so turning the mode off restores them).
    route: bool = True
    #: A grant may be confirmed from a messenger, still with a one-press,
    #: person-only confirmation (the owner's override of the design: true).
    allowGrants: bool = True


#: External CLIs Jarvis mode can host (``external.clis``).
EXTERNAL_CLI_IDS = ("claude", "codex", "agy", "cursor")


#: Settings values earlier betas accepted that are no longer settable, found
#: while loading (``"jarvis.delegation.default=full"``,
#: ``"jarvis.external.clis.<id>.defaultMode=unrestricted"``).  They load as the
#: safe value; Jarvis mode raises one escalation explaining how to grant the
#: old behaviour properly (:func:`take_legacy_values`).  Security review H2.
LEGACY_VALUES: set[str] = set()


def take_legacy_values() -> list[str]:
    """The legacy values seen since the last call (and forget them)."""
    found = sorted(LEGACY_VALUES)
    LEGACY_VALUES.clear()
    return found


class JarvisExternalCliSettings(_Model):
    enabled: bool = True
    #: Absolute executable path; ``None`` searches ``PATH``.  An override is
    #: never run (not even ``--version``) until the person confirmed its
    #: resolved real path (``external.clis.confirmPath``, stored in
    #: ``confirmedPath``).
    path: str | None = None
    #: The resolved real path of ``path`` the person confirmed; written only by
    #: ``external.clis.confirmPath`` (``settings.set`` refuses it).
    confirmedPath: str | None = None
    #: Mode a new or continued session gets unless one is chosen; ``None``
    #: means the CLI's own default (``readonly`` for cursor).  A mode the CLI
    #: does not offer (agy has no ``readonly``) falls back to that default.
    #: ``unrestricted`` is never a default: it comes only from an explicit
    #: ``mode`` in the person's own request (security review H2).
    defaultMode: Literal["default", "readonly"] | None = None
    #: Environment variables (names) passed to this CLI besides the allowlist,
    #: e.g. ``ANTHROPIC_API_KEY`` (security review L3).  Person only.
    passEnv: list[str] = Field(default_factory=list)

    @field_validator("defaultMode", mode="before")
    @classmethod
    def _no_unrestricted_default(cls, value: Any) -> Any:
        if value == "unrestricted":
            LEGACY_VALUES.add("jarvis.external.clis.defaultMode=unrestricted")
            return None
        return value

    @field_validator("passEnv")
    @classmethod
    def _env_names(cls, value: list[str]) -> list[str]:
        import re

        for name in value:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", name):
                raise ValueError(f"passEnv: {name!r} is not an environment variable name")
            if name.upper().startswith("SNOWPEA_"):
                raise ValueError("passEnv: snowpea's own variables are never passed")
        return value


class JarvisExternalSettings(_Model):
    """External agent CLIs (M19 WP5-6)."""

    enabled: bool = True
    #: How an external session opens in a client that asks for the default (M37,
    #: 1.73.0): ``terminal`` runs the CLI in a real terminal (transport 'pty'),
    #: ``chat`` keeps the structured chat view.
    view: Literal["terminal", "chat"] = "terminal"
    #: Per CLI id (``claude``, ``codex``, ``agy``, ``cursor``).
    clis: dict[str, JarvisExternalCliSettings] = Field(default_factory=dict)
    #: Most CLI processes snowpea runs at once.
    maxProcesses: int = Field(default=4, ge=1, le=32)
    #: Seconds an idle CLI process is kept before it is stopped.
    idleSec: int = Field(default=900, ge=30)

    @field_validator("clis")
    @classmethod
    def _known_clis(
        cls, value: dict[str, JarvisExternalCliSettings]
    ) -> dict[str, JarvisExternalCliSettings]:
        unknown = sorted(set(value) - set(EXTERNAL_CLI_IDS))
        if unknown:
            raise ValueError(
                f"unknown external CLI {', '.join(unknown)}; expected one of "
                f"{', '.join(EXTERNAL_CLI_IDS)}"
            )
        agy = value.get("agy")
        if agy is not None and agy.defaultMode == "readonly":
            raise ValueError(
                "agy has no 'readonly' mode (its plan mode still writes files); use 'default' "
                "or 'unrestricted'"
            )
        return value


class JarvisNotifySettings(_Model):
    """Where Jarvis's escalations and decisions are shown (M19, 1.53.0)."""

    #: Badge and list inside the IDE, web and TUI.
    inApp: bool = True
    #: An OS notification from importance ``normal`` up.
    os: bool = True
    #: Forwarded to the bound messenger from importance ``high`` up.
    messenger: bool = True


class JarvisProposalsSettings(_Model):
    """Jarvis's proposals (M90 §2.4, §3): changes it asks the person to confirm."""

    #: Jarvis may propose on its own (in a wake, outside the person's own turn),
    #: within the rate limits.  Off: only while handling the person's request.
    proactive: bool = True


class JarvisOnboardingSettings(_Model):
    """Jarvis's setup conversation (M90 §2, jarvis/onboarding.py)."""

    #: A step the person put off ("later") comes back after this many days.
    remindDays: int = Field(default=3, ge=1, le=90)


class JarvisBrowserSettings(_Model):
    """Jarvis's own headless browser (M90 §7.2, §12; WP6)."""

    #: ``auto`` (the module, else a full snowpea browser; Chromium once WP7
    #: lands) | ``snowpea`` | ``chromium`` | ``off``.  A local person's only.
    provider: Literal["auto", "snowpea", "chromium", "off"] = "auto"
    #: Override of the executable discovery.  A local person's only: core runs it.
    path: str | None = None
    #: Minutes the instance stays up after its last Jarvis browser session ended.
    idleMinutes: float = Field(default=10, gt=0, le=24 * 60)
    #: Largest download the Jarvis browser saves (``tool.invoke maxDownloadBytes``).
    maxDownloadMB: int = Field(default=50, ge=1, le=4096)
    #: M90 §9.2 (WP8): a human step's lifetime (``tool.invoke humanStepTtlMs``);
    #: core expires it at this deadline too.  Fractions are for tests.
    loginTimeoutMinutes: float = Field(default=20, gt=0, le=120)
    #: M90 §9.4: offer the view from a phone (remote web) when the listener runs.
    remoteView: bool = True


class JarvisVaultSettings(_Model):
    """The Jarvis vault (M90 §9.6, §12; WP25).  All a local person's (jarvis.*)."""

    #: Saved logins may be added and used.
    enabled: bool = True
    #: V1: without an OS keychain, keep the master key in a 0600 file in the home.
    keyFileFallback: bool = True
    #: V3: a remote web login may add and revoke (reauth + tunnel unlock), never read.
    remoteAdd: bool = True
    #: V2: take logins typed into a chat out before any model turn (a safety net).
    chatCapture: bool = True
    #: Login attempts per credential per day (§9.6.5).
    maxAttemptsPerDay: int = Field(default=5, ge=1, le=50)


class JarvisAgendaCalendarSettings(_Model):
    """Calendar items (M90 §18.11.1, L9): on once Calendar is connected."""

    enabled: bool = True
    syncMinutes: int = Field(default=30, ge=5, le=24 * 60)
    remindLeadMinutes: int = Field(default=10, ge=1, le=24 * 60)
    prepareLeadMinutes: int = Field(default=60, ge=1, le=24 * 60)


class JarvisAgendaMailSettings(_Model):
    """Mail items (M90 §18.11.1): on once the mail server is connected."""

    enabled: bool = True
    syncMinutes: int = Field(default=60, ge=5, le=24 * 60)
    #: ``HH:MM-HH:MM`` in the daemon's local time; ``None`` is any hour.
    workingHours: str | None = None


class JarvisAgendaNewsSettings(_Model):
    """News topics (M90 §18.11.1, L12): none until the person adds some."""

    topics: list[str] = Field(default_factory=list, max_length=10)
    #: Cron expression, daemon-local time.
    schedule: str = "0 8 * * *"
    source: Literal["search"] = "search"


class JarvisAgendaMcpSettings(_Model):
    """Read probes of other MCP servers (M90 §18.11.5, L14)."""

    #: At most this many probe calls per loop tick (0 turns probes off).
    probesPerTick: int = Field(default=5, ge=0, le=20)


class JarvisAgendaSettings(_Model):
    """What fills the agenda besides Jarvis's own items (M90 §18.11)."""

    calendar: JarvisAgendaCalendarSettings = Field(default_factory=JarvisAgendaCalendarSettings)
    mail: JarvisAgendaMailSettings = Field(default_factory=JarvisAgendaMailSettings)
    news: JarvisAgendaNewsSettings = Field(default_factory=JarvisAgendaNewsSettings)
    mcp: JarvisAgendaMcpSettings = Field(default_factory=JarvisAgendaMcpSettings)


class JarvisPersonSettings(_Model):
    """Who the person is, for what may reach only them (M90 §18.11.2, L10/L11)."""

    #: The person's own mail addresses: the only recipients a standing order may
    #: send to without asking.  A local person's setting (``jarvis.*``).
    addresses: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("addresses")
    @classmethod
    def _addresses(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for raw in value:
            text = str(raw or "").strip().lower()
            if not text:
                continue
            if text.count("@") != 1 or any(ch in text for ch in " ,;<>\"'\t\r\n"):
                raise ValueError(f"not a mail address: {raw!r}")
            if text not in out:
                out.append(text)
        return out


class JarvisSettings(_Model):
    """Jarvis mode (M19, beta, 1.53.0): one supervising session per daemon.

    Design: docs/design/m19-jarvis-mode.md.
    """

    enabled: bool = False
    #: Model profile id (``models.profiles``) Jarvis runs on; ``None`` follows
    #: ``models.default``.
    model: str | None = None
    #: Jarvis's working folder and its only write root.
    folder: str = "~/Snowpea/Jarvis"
    delegation: JarvisDelegationSettings = Field(default_factory=JarvisDelegationSettings)
    #: 1.56.0: which sessions Jarvis sees (the per-session switch's default).
    sessions: JarvisSessionsSettings = Field(default_factory=JarvisSessionsSettings)
    #: Minutes without the person's input after which a paused session's
    #: delegation returns by itself.
    quietMinutes: int = Field(default=10, ge=1, le=24 * 60)
    #: Minutes a fully delegated session may sit still before Jarvis is woken:
    #: a running turn with no event at all, or an idle session whose last
    #: answer said work remains (the unfinished-work gate's wording).
    stallMinutes: int = Field(default=15, ge=1, le=24 * 60)
    #: Browser-host sessions (owned by a browser connection) are read and
    #: instructed like any other exposed session.  Off: they are listed with
    #: their status only — no transcript, no prompts.  Their approvals are
    #: never Jarvis's either way.
    exposeBrowser: bool = True
    #: M90 §7: Jarvis's own headless browser (``session_create {browser: true}``).
    browser: JarvisBrowserSettings = Field(default_factory=JarvisBrowserSettings)
    #: M90 §9.6: the logins Jarvis may use (the vault).
    vault: JarvisVaultSettings = Field(default_factory=JarvisVaultSettings)
    proactive: JarvisProactiveSettings = Field(default_factory=JarvisProactiveSettings)
    briefing: JarvisBriefingSettings = Field(default_factory=JarvisBriefingSettings)
    briefings: JarvisBriefingsSettings = Field(default_factory=JarvisBriefingsSettings)
    #: M90 §18.11: calendar, mail and news items.
    agenda: JarvisAgendaSettings = Field(default_factory=JarvisAgendaSettings)
    #: M90 §18.11.2: the person's own addresses (standing orders, L10/L11).
    person: JarvisPersonSettings = Field(default_factory=JarvisPersonSettings)
    budget: JarvisBudgetSettings = Field(default_factory=JarvisBudgetSettings)
    #: M90 §18.2: the periodic review (jarvis/loop.py).
    loop: JarvisLoopSettings = Field(default_factory=JarvisLoopSettings)
    messenger: JarvisMessengerSettings = Field(default_factory=JarvisMessengerSettings)
    notify: JarvisNotifySettings = Field(default_factory=JarvisNotifySettings)
    #: M90 §3: proposals (jarvis/proposals.py).
    proposals: JarvisProposalsSettings = Field(default_factory=JarvisProposalsSettings)
    #: M90 §2: the setup conversation (jarvis/onboarding.py).
    onboarding: JarvisOnboardingSettings = Field(default_factory=JarvisOnboardingSettings)
    external: JarvisExternalSettings = Field(default_factory=JarvisExternalSettings)

    @field_validator("folder")
    @classmethod
    def _folder_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("jarvis.folder must not be empty")
        return value


class SecurityProtectedPath(_Model):
    """One protected folder or file of ``security.protectedPaths.custom``."""

    path: str
    #: ``write``: no changes (reads allowed); ``all``: no access at all.
    level: Literal["write", "all"] = "write"


def _coerce_protected(value: Any) -> Any:
    """A bare string is a ``write`` entry; an unusable item is dropped (a hand-edited
    file still loads; ``security.get`` reports nothing it cannot use)."""
    if not isinstance(value, list):
        return []
    out: list[Any] = []
    for item in value:
        if isinstance(item, str):
            out.append({"path": item, "level": "write"})
        elif isinstance(item, dict) and isinstance(item.get("path"), str):
            level = item.get("level", "write")
            # An unknown level fails closed: no access at all.
            out.append({"path": item["path"], "level": level if level in ("write", "all")
                        else "all"})
    return out


def _coerce_strings(value: Any) -> Any:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


#: What a hand-edited ``security.*.presets`` that is not a list was read as
#: (security review 5, L2): ``security.get`` reports these.  Keyed by section.
SECURITY_PRESET_PROBLEMS: dict[str, str] = {}


def _coerce_presets(section: str) -> Any:
    """A non-list ``presets`` (``"essential"``, ``null``) means the defaults, never
    "no protection", and is reported (security review 5, L2)."""

    def coerce(value: Any) -> Any:
        if isinstance(value, list):
            SECURITY_PRESET_PROBLEMS.pop(section, None)
            return [item for item in value if isinstance(item, str)]
        SECURITY_PRESET_PROBLEMS[section] = (
            f"security.{section}.presets must be a list; {value!r} was read as the defaults "
            "(essential)")
        return ["essential"]

    return coerce


def _coerce_custom(section: str, inner: Any) -> Any:
    """A ``custom`` that is not a list holds nothing usable; say so (security review 6,
    L-5: it used to be dropped without a word).  Reported with the preset problems."""
    key = f"{section}.custom"

    def coerce(value: Any) -> Any:
        if value is None or isinstance(value, list):
            SECURITY_PRESET_PROBLEMS.pop(key, None)
        else:
            SECURITY_PRESET_PROBLEMS[key] = (
                f"security.{section}.custom must be a list; {value!r} was ignored (none of "
                "it is in force)")
        return inner(value)

    return coerce


class SecurityBlockedCommands(_Model):
    """``security.blockedCommands`` (protocol 1.54.0, ``docs/manual/en/security.md``).

    An absent key means the defaults (preset ``essential``); an explicit empty
    list stays empty.  Values are checked by ``settings.set``
    (:mod:`snowpea_core.security.lists`), not here, so a hand-edited file never
    stops the daemon: an unknown preset or a broken pattern is skipped and
    reported by ``security.get``.
    """

    presets: list[str] = Field(default_factory=lambda: ["essential"])
    #: Command patterns (:mod:`snowpea_core.security.patterns`).
    custom: list[str] = Field(default_factory=list)

    _presets = field_validator("presets", mode="before")(_coerce_presets("blockedCommands"))
    _strings = field_validator("custom", mode="before")(
        _coerce_custom("blockedCommands", _coerce_strings))


class SecurityProtectedPaths(_Model):
    """``security.protectedPaths``; defaults as for :class:`SecurityBlockedCommands`."""

    presets: list[str] = Field(default_factory=lambda: ["essential"])
    custom: list[SecurityProtectedPath] = Field(default_factory=list)

    _strings = field_validator("presets", mode="before")(_coerce_presets("protectedPaths"))
    _custom = field_validator("custom", mode="before")(
        _coerce_custom("protectedPaths", _coerce_protected))


class SecuritySettings(_Model):
    """The security lists: blocked commands and protected paths (1.54.0).

    Only a local person changes them (``settings_gate.PERSON_LOCAL_ONLY``); a
    project's ``.snowpea/settings.json`` may only add to them.  The browser's
    Settings page (``actor: "person"``) may change ``enabled``,
    ``unknownCode`` and the two lists too (1.58.0,
    ``settings_gate.BROWSER_PERSON_SECURITY_KEYS``).
    """

    #: The master switch (1.58.0, owner decision 2026-11-18): ``false`` stops
    #: applying the blocked-command and protected-path lists (presets, custom
    #: and a project's additions), lets unresolved code through as under
    #: ``unknownCode: "allow"`` and (1.66.0) leaves reads of tokens and logins
    #: to the mode rules.  The stored lists and ``unknownCode`` are kept as they
    #: are, so ``true`` restores them.  snowpea's own controls and the mode rules
    #: apply either way.  Off by default since 1.66.0 (owner decision
    #: 2026-11-19): a person turns the checks on.  No value (or ``null``) is
    #: off; any value but ``false`` or ``null`` reads as ``true``.
    enabled: bool = False
    blockedCommands: SecurityBlockedCommands = Field(default_factory=SecurityBlockedCommands)
    protectedPaths: SecurityProtectedPaths = Field(default_factory=SecurityProtectedPaths)
    #: Commands and scripts snowpea cannot tell the effect of before they run (a
    #: write whose target is computed, a program named by a variable, a script it
    #: cannot read, code it cannot parse): ``ask`` puts them to the person in every
    #: mode; ``auto`` (the default since 0.2.90) lets them run unasked in a session
    #: in auto mode and asks in plan and accept; ``allow`` lets them run unasked in
    #: every mode.  Security review 6, M-1; m21.  A local person's only; the
    #: control-plane rule and every blocked finding apply whatever it says.  A
    #: value other than these three reads as ``ask``.
    unknownCode: str = "auto"

    @field_validator("unknownCode", mode="before")
    @classmethod
    def _unknown_code(cls, value: Any) -> Any:
        return value if value in ("auto", "allow") else "ask"

    @field_validator("enabled", mode="before")
    @classmethod
    def _enabled(cls, value: Any) -> Any:
        # 1.66.0: off unless set; a value that is not a boolean fails closed (on).
        return value is not False and value is not None


class TerminalSoundsSettings(_Model):
    """Alerts when a terminal needs the person (M37, 1.73.0)."""

    #: Sound and toast when a terminal enters blocked or error.
    blocked: bool = True
    #: Sound and toast when a terminal is done and the person is not looking.
    done: bool = True


class TerminalsSettings(_Model):
    """``terminals.*`` (M37, 1.73.0): a local person's only (``settings_gate``)."""

    #: Most terminals at once.
    max: int = Field(default=16, ge=1, le=64)
    #: After the snowpea TUI exits, drop back to the person's shell instead of
    #: closing.  External CLI profiles always end when the CLI exits.
    keepShell: bool = True
    #: Size while no viewer is attached.
    headlessCols: int = Field(default=160, ge=40, le=500)
    headlessRows: int = Field(default=48, ge=10, le=200)
    sounds: TerminalSoundsSettings = Field(default_factory=TerminalSoundsSettings)


class UiSettings(_Model):
    """View preferences of a person's own surface (M37, 1.73.0)."""

    #: Default view of a snowpea session: the chat or the snowpea CLI in a terminal.
    sessionView: Literal["chat", "terminal"] = "chat"
    #: Default view of a snowpea session on a remote machine (1.77.0, jarvisRemote).
    remoteSessionView: Literal["chat", "terminal"] = "chat"


class Settings(_Model):
    """Daemon-wide settings, persisted as JSON."""

    agents: AgentsSettings = Field(default_factory=AgentsSettings)
    ralph: RalphSettings = Field(default_factory=RalphSettings)
    planning: PlanningSettings = Field(default_factory=PlanningSettings)
    team: TeamSettings = Field(default_factory=TeamSettings)
    modes: ModesSettings = Field(default_factory=ModesSettings)
    approvals: ApprovalsSettings = Field(default_factory=ApprovalsSettings)
    questions: QuestionsSettings = Field(default_factory=QuestionsSettings)
    agent: AgentSettings = Field(default_factory=AgentSettings)
    daemon: DaemonSettings = Field(default_factory=DaemonSettings)
    web: WebSettings = Field(default_factory=WebSettings)
    #: Terminal sessions (M37, 1.73.0); a local person's only.
    terminals: TerminalsSettings = Field(default_factory=TerminalsSettings)
    #: View preferences (M37, 1.73.0).
    ui: UiSettings = Field(default_factory=UiSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    browser: BrowserSettings = Field(default_factory=BrowserSettings)
    tools: ToolsSettings = Field(default_factory=ToolsSettings)
    checkpoints: CheckpointsSettings = Field(default_factory=CheckpointsSettings)
    media: MediaSettings = Field(default_factory=MediaSettings)
    audio: AudioSettings = Field(default_factory=AudioSettings)
    mcp: McpSettings = Field(default_factory=McpSettings)
    lsp: LspSettings = Field(default_factory=LspSettings)
    skills: SkillsSettings = Field(default_factory=SkillsSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    context: ContextSettings = Field(default_factory=ContextSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)
    #: state.db growth control (scale audit 2026-12-08); off by default.
    storage: StorageSettings = Field(default_factory=StorageSettings)
    updates: UpdatesSettings = Field(default_factory=UpdatesSettings)
    #: Jarvis mode (M19, beta, 1.53.0); off by default.
    jarvis: JarvisSettings = Field(default_factory=JarvisSettings)
    #: Blocked commands and protected paths (1.54.0); a local person's only.
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    providers: dict[str, Any] = Field(default_factory=dict)
    #: Multi-model profiles and the default profile for new sessions.
    models: ModelsSettings = Field(default_factory=ModelsSettings)
    #: Chat gateways the setup wizard enabled, ``{"telegram": {"enabled":
    #: true, "token": "..."}}``.  Absent gateways are off.
    #:
    #: Two keys of this block are switches rather than platforms —
    #: ``typing`` and ``progress``, both default ``true``, which is why the
    #: values are ``Any`` and not ``dict`` (CORE-gateway-chat).  They turn off
    #: the "typing…" hint and the edited-in-place progress message a chat
    #: shows while a turn runs.  ``desired_gateways`` skips any value that is
    #: not a dict, so a switch is never mistaken for a messenger to bind.
    #: A platform block may also carry ``shareActive`` (default ``true``
    #: wherever ``allowed_user_id`` is set): post the owner's active session's
    #: questions and approvals to the owner's chat (see ``gateway/router.py``).
    gateway: dict[str, Any] = Field(default_factory=dict)
    #: Global allowlist patterns (contract §7); the project store lives in
    #: ``<workdir>/.snowpea/settings.json``.
    allowlist: list[AllowlistEntry] = Field(default_factory=list)
    #: extensions in ``$SNOWPEA_HOME/extensions`` (M16 Phase 3), by name:
    #: ``{"enabled": bool, "config": {...}}``.  A plugin with no entry is enabled.
    extensions: dict[str, dict[str, Any]] = Field(default_factory=dict)

    #: Top-level sections that did not validate when this was read from disk
    #: (security review 8, Low): ``system.info``/``web.remote.status``
    #: ``settingsDegraded``.  ``["*"]``: the whole file was unreadable.
    _degraded: list[str] = PrivateAttr(default_factory=list)
    #: The raw on-disk JSON value of each degraded section, as read: :meth:`save`
    #: writes it back instead of the defaults in use (review 9 follow-up).
    _degraded_raw: dict[str, Any] = PrivateAttr(default_factory=dict)

    def degraded_sections(self) -> list[str]:
        return list(self._degraded)

    def carry_degraded(self, source: Settings, touched: Any = ()) -> Settings:
        """Take ``source``'s degraded mark (and raw values) onto this document.

        Every writer that builds a fresh document from the one the daemon holds
        calls this, so the mark travels and :meth:`save` keeps the person's
        invalid sections on disk.  A section in ``touched`` (one the writer set)
        is no longer degraded: the value it now holds replaces the raw one.
        """
        gone = {str(name).split(".")[0] for name in touched}
        self._degraded = [s for s in getattr(source, "_degraded", ()) if s not in gone]
        self._degraded_raw = {s: v for s, v in getattr(source, "_degraded_raw", {}).items()
                              if s in self._degraded}
        return self

    def set_section(self, *names: str) -> Settings:
        """``names`` were just set in place (by a person or the daemon): they are no
        longer degraded, so :meth:`save` writes their values, not the raw ones."""
        return self.carry_degraded(self, names)

    def mark_degraded(self, sections: list[str], *, close: bool = True) -> Settings:
        """Record ``sections`` as degraded and (``close``) make the gated ones fail CLOSED.

        ``security``: the checks on (1.66.0: whatever the default), the lists a
        fresh install has (the default presets) and
        ``unknownCode: "ask"`` — security review 9, F3: not every preset, which
        stopped ordinary work (a reload keeps the daemon's last valid lists:
        ``hot_reload.hold_back``, which is why it records only).  ``web``:
        remote access off.  ``"*"`` (the file could not be read as an object)
        counts as both, and :meth:`save` refuses to write over the file.
        """
        self._degraded = sorted(set(sections))
        if not close:
            return self
        every = "*" in sections
        if every or "security" in sections:
            self.security = SecuritySettings(unknownCode="ask", enabled=True)
        if every or "web" in sections:
            self.web.remote.enabled = False
        return self

    @classmethod
    def load(cls, paths: Paths) -> Settings:
        """Read ``settings.json``; a missing file yields defaults.

        A file that cannot be read as a JSON object, or whose sections do not
        validate, loads DEGRADED (:meth:`mark_degraded`): the failing sections
        fail closed or go to their defaults, and say so.
        """
        path = paths.settings_json
        if not os.path.lexists(path):
            return cls()
        source = path
        try:
            # Security review 8, H8-2: a file that is not the user's is not taken
            # as snowpea's settings.  Review 9, F2: a link to the user's own
            # regular file is followed (once, then read without following).
            source = settings_file(paths)
            raw = json.loads(read_owned(source).decode("utf-8"))
        except UnsafePath as exc:
            log.error("%s; snowpea uses the default settings and does not write over it "
                      "until it is fixed: the default security lists apply with unknown code "
                      "asking, and remote access stays off", exc)
            return cls().mark_degraded(["*"])
        except (OSError, ValueError):
            raw = None
        if not isinstance(raw, dict):
            kept = _keep_invalid_copy(path, source)
            log.error("%s cannot be read as settings: every section is at its defaults, the "
                      "default security lists apply with unknown code asking, remote access "
                      "stays off, and snowpea does not write over the file until it is "
                      "fixed%s", path, f" (the file as it was: {kept})" if kept else "")
            return cls().mark_degraded(["*"])
        try:
            settings = cls.model_validate(raw)
        except ValidationError as first:
            # A settings file the strict validator rejects used to escape out
            # of ``load``, and the daemon died on startup — which left no
            # ``settings.set`` to repair it with, so the only way back was
            # hand-editing JSON.  Boot degraded instead: drop the references
            # that do not resolve, keep everything else, and say so loudly
            # (CORE-model-assignment B-P1-2).
            failure = first
            original = raw
            raw, dropped = _drop_unresolvable_model_refs(raw)
            repaired: Settings | None = None
            if dropped:
                try:
                    repaired = cls.model_validate(raw)
                except ValidationError as again:
                    failure = again
            if repaired is not None:
                log.error(
                    "ignoring unusable model routing in %s (%s); "
                    "fix it with `snowpea model profiles` or by editing the file",
                    path,
                    "; ".join(dropped),
                )
            else:
                # Security review 7, H-2: a document that still does not
                # validate (a project document written over it, a hand edit)
                # never stops the daemon from starting: the sections that fail
                # go back to their defaults, the rest is kept, the file as it
                # was is copied beside it, and the log says which.
                repaired, sections = _load_without_invalid_sections(cls, raw, failure)
                kept = _keep_invalid_copy(path, source)
                log.error(
                    "%s is not valid: using defaults for %s%s; the rest is kept. Fix the "
                    "file or set the values again",
                    path,
                    ", ".join(sections) or "every section",
                    f" (the file as it was: {kept})" if kept else "",
                )
                # Security review 8, Low: what failed is surfaced, and the
                # person's own lists and the remote door fail CLOSED.
                repaired.mark_degraded(sections or ["*"])
                repaired._degraded_raw = {s: original[s] for s in sections if s in original}
                if "security" in sections or not sections:
                    log.error("the security section is not valid: the default lists apply "
                              "and unknown code asks until it is fixed")
            settings = repaired
        # Existing installations predate teams. Loading their settings is the
        # first-setup migration point; explicit empty/disabled teams can still
        # be represented with ``default_team: null`` after a team is defined.
        if not settings.agents.teams and "agents" in raw:
            settings.agents.teams["default"] = list(DEFAULT_AGENT_TEAM)
            settings.agents.default_team = "default"
        # A default team saved before a role joined the built-in roster (writer)
        # is still exactly the old built-in list: it was never customised, so
        # it follows the roster. A team the user edited is left alone.
        default = settings.agents.teams.get("default")
        if default is not None and sorted(default) in _PREVIOUS_DEFAULT_TEAMS:
            settings.agents.teams["default"] = list(DEFAULT_AGENT_TEAM)
        return settings

    @model_validator(mode="after")
    def _validate_model_profile_refs(self) -> Settings:
        profiles = self.models.profiles
        if self.models.default and self.models.default not in profiles:
            raise ValueError(f"models.default references unknown profile: {self.models.default}")
        missing = {
            agent: profile
            for agent, profile in self.agents.models.items()
            if profile not in profiles
        }
        if missing:
            pairs = ", ".join(f"{agent}={profile}" for agent, profile in sorted(missing.items()))
            raise ValueError(f"agents.models references unknown model profile(s): {pairs}")
        return self

    def save(self, paths: Paths) -> None:
        """Write ``settings.json`` atomically, owner-readable only.

        The document holds ``providers.<vendor>.api_key`` and, since the web
        login work, ``oauth_token`` as well, so it is written with the same
        ``0600`` that :mod:`snowpea_core.config.credentials` and the daemon
        auth token already use (CORE-fixes-v017 R2).  The mode is applied to
        the temp file *before* the rename so the secret is never visible at
        the final path under a wider umask, and re-applied afterwards so an
        existing world-readable file is tightened too.

        Security review 9: a ``settings.json`` that links to the user's own file
        is written by replacing THAT file (:func:`settings_file`; the link stays
        a link, the target keeps its mode).  While the whole file is unreadable
        (loaded as ``"*"``, or not a JSON object on disk now) nothing is written:
        :class:`SettingsUnreadable`.  A section that did not validate is written
        back as it was read (:meth:`carry_degraded`), not as the defaults in use.
        """
        if "*" in self._degraded or _unreadable_on_disk(paths):
            raise SettingsUnreadable(paths.settings_json)
        paths.ensure()
        target = settings_file(paths)
        mode = FILE_MODE
        if target != paths.settings_json:
            try:
                mode = stat.S_IMODE(os.lstat(target).st_mode)
            except OSError:
                mode = FILE_MODE
        document = self.model_dump(mode="json")
        for section in self._degraded:
            if section in self._degraded_raw:
                document[section] = self._degraded_raw[section]
        # Security review 8, H8-2: random temp name, never through a link.
        write_atomic(target, json.dumps(document, indent=2) + "\n", mode=mode)


__all__ = [
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_REMEMBER_PATTERNS",
    "FILE_MODE",
    "DEFAULT_AGENT_TEAM",
    "DEFAULT_EFFORT",
    "EFFORT_CHOICES",
    "THINKING_CHOICES",
    "AgentSettings",
    "AgentsSettings",
    "ApprovalsSettings",
    "AudioSettings",
    "BrowserSettings",
    "ContextSettings",
    "DaemonSettings",
    "EXTERNAL_CLI_IDS",
    "JarvisSettings",
    "LspSettings",
    "McpSettings",
    "MediaMcpSettings",
    "MediaSettings",
    "MemorySettings",
    "ModelProfile",
    "ModelsSettings",
    "PlanningSettings",
    "RalphSettings",
    "SchedulerSettings",
    "SearchModelSettings",
    "SearchSettings",
    "Settings",
    "SkillRegistrySettings",
    "SkillsSettings",
    "SttSettings",
    "TeamSettings",
    "ToolsSettings",
    "TtsSettings",
    "UpdatesSettings",
]
