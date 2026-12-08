"""Mode x permission-tag policy (contract §7).

The matrix decides first.  The allowlist plugs in through
:meth:`PermissionPolicy.promote`, which may only turn ``ask`` into ``allow`` —
it can never weaken a ``deny``, because :meth:`PermissionPolicy.decide` only
calls it for an ``ask``.

**Plan mode's two exceptions** (M2 §9) are the one place a verdict is loosened,
and they are part of the *mode's own definition* rather than a hook.  That
distinction matters: m2 §2 says a per-call `permission_for` may only ever be at
least as strict as the declared tag, so a hook can never widen anything.  These
two are widened here, in the matrix's own module, where they are visible next
to the row they qualify:

* ``write`` on ``write_file``/``patch`` becomes ``allow`` for a document —
  markdown, text, ``docs/``, ``.snowpea/plans/``, ``$SNOWPEA_HOME/plans/``
  (:mod:`snowpea_core.permissions.plan_paths`).  Every other path stays denied.
* ``exec`` on ``shell`` becomes ``allow`` for a command that only inspects
  (:mod:`snowpea_core.permissions.safe_commands`).  Everything else still asks.

Neither touches ``config``: a write that lands on a settings file is re-tagged
``config`` before the policy sees it, and ``config`` is ``deny`` in plan mode
with no exception at all.

"Allow Everything" in plan mode (``session.auto_after_plan``, 1.32.0) answers
two kinds of ``ask`` with ``allow``: a ``shell`` command that does not change
files or state (:func:`~snowpea_core.permissions.safe_commands.is_mutating` —
inspection, a test run, a type check) and a ``secret`` read.  A command that
writes, installs, commits or sends still asks, as do ``execute_code``, process
control and skill installs; no ``deny`` moves.  A delegated child follows its
root conversation's flag live, so the button pressed on a child's approval, or
the flag cleared on the parent, applies to children already running.

``outside`` is a write that lands outside the session's project (addendum 29):
asked in accept mode, denied in plan mode.  The allowlist promotes it only by
folder, never by tool name, since "always allow write_file" must not cover
every folder on the disk.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

Mode = Literal["plan", "accept", "auto"]
PermissionTag = Literal[
    "read", "write", "exec", "network", "send", "config", "delegate", "secret", "outside"
]
Verdict = Literal["allow", "deny", "ask"]

if TYPE_CHECKING:  # pragma: no cover - typing only
    from snowpea_core.permissions.allowlist import Allowlist
    from snowpea_core.tools.registry import Tool

#: Contract §7 table, plus the ``config`` row (CORE-search-fix).  ``config``
#: never resolves to ``allow``: auto mode asks for it too, because an agent
#: quietly rewriting settings.json is exactly what the tag exists to stop —
#: while the security checks are on (``PermissionPolicy.decide(checks_off=…)``).
MODE_MATRIX: dict[str, dict[str, str]] = {
    "plan": {
        "read": "allow",
        # Denied except for documents — see PLAN_WRITE_TOOLS below and M2 §9.
        "write": "deny",
        # A planner that cannot run `node --version` or the test suite writes
        # a worse plan, so commands ask instead of being refused; the prompt
        # still says what plan-mode commands are for. Writes stay refused.
        "exec": "ask",
        "network": "allow",
        "send": "deny",
        "config": "deny",
        # A child inherits the session's mode, so delegating cannot do more
        # than the parent may; the child's own calls are what get asked.
        "delegate": "allow",
        # Reading a credential or key file is never refused outright — the
        # owner may want an icon under ~/.ssh or the .env for a real reason —
        # but it is asked for, except in auto mode.
        "secret": "ask",
        "outside": "deny",
    },
    "accept": {
        "read": "allow",
        "write": "allow",
        "exec": "ask",
        "network": "ask",
        "send": "ask",
        "config": "ask",
        "secret": "ask",
        "delegate": "allow",
        # Edits inside the project apply directly; one outside it is asked,
        # as Claude Code and opencode do, since checkpoints cannot undo it.
        "outside": "ask",
    },
    "auto": {
        "read": "allow",
        "write": "allow",
        "exec": "allow",
        "network": "allow",
        "send": "allow",
        "config": "ask",
        "delegate": "allow",
        "secret": "allow",
        "outside": "allow",
    },
}

#: Tags a read-only delegation refuses whatever its mode says (addendum 23).
READ_ONLY_REFUSED: frozenset[str] = frozenset({"write", "send", "config", "outside"})

#: Tools a read-only delegation may not call whatever their tag: ``set_mode``
#: asks a person and would take the child out of plan mode.
READ_ONLY_REFUSED_TOOLS: frozenset[str] = frozenset({"set_mode"})


def read_only_refusal(tool: str, tag: str) -> str:
    """What a read-only child is told when a call is refused."""
    return (
        f"{tool} ({tag}) is refused: this is a read-only delegation — read and report, "
        "and leave any change or anything that needs approval to the parent"
    )


#: Tags the allowlist may never promote from ``ask`` to ``allow``.
UNPROMOTABLE: frozenset[str] = frozenset({"config", "secret"})

#: Tools the plan-mode document exception applies to.  Only these two take a
#: ``path``; no other ``write``-tagged tool is loosened by it.
PLAN_WRITE_TOOLS: frozenset[str] = frozenset({"write_file", "patch"})

#: Tool the plan-mode read-only-command exception applies to.
PLAN_EXEC_TOOL = "shell"

#: Human-facing risk label used in ``approval.request``.
RISK_BY_TAG: dict[str, str] = {
    "read": "low",
    "network": "medium",
    "write": "medium",
    "send": "high",
    "exec": "high",
    "config": "high",
    "delegate": "low",
    "secret": "high",
    "outside": "high",
}

#: Extra sentence shown with the approval prompt for a tag that needs one.
NOTE_BY_TAG: dict[str, str] = {
    "config": "modifies snowpea configuration",
    "secret": "reads a credential or key file",
    "outside": "writes outside the project folder",
}

#: ``approval.request`` ``reasonCode`` of a call re-tagged by its path (C4).
REASON_BY_TAG: dict[str, str] = {
    "config": "config",
    "secret": "secret",
    "outside": "outside_project",
}


#: Network tools that only read (a search, a page fetch). Accept mode lets
#: them run without asking unless ``approvals.readOnlyWebAsk`` is on
#: (addendum 18); plan and auto keep their matrix answer.
READ_ONLY_WEB_TOOLS: frozenset[str] = frozenset({"web_search", "web_extract"})

#: Modes from least to most permissive.
MODE_STRICTNESS: tuple[str, ...] = ("plan", "accept", "auto")


def stricter_mode(first: str, second: str) -> str:
    """The less permissive of two modes (an unknown one counts as the strictest)."""
    rank = {mode: index for index, mode in enumerate(MODE_STRICTNESS)}
    return first if rank.get(first, -1) <= rank.get(second, -1) else second


class PermissionPolicy:
    """Decides allow / deny / ask for one tool call."""

    def __init__(self, allowlist: Allowlist | None = None) -> None:
        self.allowlist = allowlist
        #: ``core.sessions``, for a child's plan-then-auto flag (late-bound).
        self.sessions: Any = None

    def bind(self, allowlist: Allowlist) -> None:
        """Late wiring from ``app_server`` once ``Core`` exists."""
        self.allowlist = allowlist

    def decide(
        self,
        mode: Mode,
        tag: PermissionTag,
        tool: Tool | None = None,
        args: dict[str, Any] | None = None,
        session: Any = None,
        *,
        checks_off: bool = False,
    ) -> Verdict:
        """Look the pair up in :data:`MODE_MATRIX`, then apply the allowlist.

        ``checks_off`` (``security.enabled`` not true; owner decision
        2026-11-20): auto mode runs a ``config`` call unasked too — the ask on
        snowpea's own settings is the security layer's, and it is off.  Plan
        and accept keep their rows.

        The person's global guidelines (``$SNOWPEA_HOME/AGENTS.md``, M90 §17.4)
        are the exception to both: a file tool writing them is ``deny`` in every
        mode, checks on or off, and nothing promotes it; a command naming them
        (``config``) is asked in auto mode with the checks off too."""
        from snowpea_core import guidelines

        home = self._home()
        if tool is not None and guidelines.refusal(tool, args, session, home) is not None:
            return "deny"
        verdict = MODE_MATRIX.get(mode, {}).get(tag, "ask")
        if (checks_off and mode == "auto" and tag == "config"
                and not guidelines.touches(tool, tag, args, session, home)):
            verdict = "allow"
        if (
            verdict == "ask"
            and mode == "accept"
            and tag == "network"
            and tool is not None
            and tool.name in READ_ONLY_WEB_TOOLS
            and not self._read_only_web_asks()
        ):
            verdict = "allow"
        if mode == "plan":
            verdict = self.plan_exception(verdict, tag, tool, args, session)
        if verdict == "ask" and tag == "outside":
            verdict = self.promote_outside(verdict, args, session)
        elif verdict == "ask" and tag not in UNPROMOTABLE:
            verdict = self.promote(verdict, tool, args, session)
            if verdict == "ask" and tag == "exec":
                verdict = self.promote_chain(mode, tool, args, session)
        if (
            verdict == "ask"
            and mode == "plan"
            and self.plan_auto_approves(session)
            and self._plan_auto_covers(tag, tool, args, session)
        ):
            # "Allow Everything" pressed while planning (1.32.0): the planner's
            # inspection runs unasked.  Only ``ask`` moves, and only for what
            # changes nothing — a plan still writes nothing but its documents.
            verdict = "allow"
        return verdict  # type: ignore[return-value]

    def plan_auto_approves(self, session: Any) -> bool:
        """Whether ``session`` plans under "Allow Everything" (1.32.0).

        A delegated child answers with its root conversation's flag, looked up
        live, as ``inherited_override`` does for the memory switches; its own
        copy counts only when the parent is gone.  A read-only child never
        approves anything (its ``ask`` is a refusal in the loop), and a plan
        child under a root that is not planning never does either: the flag
        belongs to a plan pass, and that root has none.
        """
        if session is None or getattr(session, "read_only", False):
            return False
        seen: set[str] = set()
        current = session
        while True:
            parent_id = getattr(current, "parent_session_id", None)
            if (
                not parent_id
                or getattr(current, "kind", None) == "scheduled"
                or self.sessions is None
                or str(parent_id) in seen
            ):
                break
            seen.add(str(parent_id))
            parent = self.sessions.get(str(parent_id))
            if parent is None:
                break
            current = parent
        return getattr(current, "mode", None) == "plan" and bool(
            getattr(current, "auto_after_plan", False)
        )

    def _plan_auto_covers(
        self, tag: str, tool: Tool | None, args: dict[str, Any] | None, session: Any
    ) -> bool:
        """The asks "Allow Everything" answers in plan mode: a non-mutating shell, a secret read."""
        if tag == "secret":
            return True
        if tag != "exec" or tool is None or tool.name != PLAN_EXEC_TOOL:
            return False
        args = args or {}
        if args.get("background"):
            return False  # a process left running is not an inspection
        from pathlib import Path

        from snowpea_core.permissions.safe_commands import is_mutating

        workdir = getattr(session, "workdir", None)
        cwd = str(args.get("cwd") or "").strip()
        if cwd:
            # A cwd outside the project would let "echo > notes.md" land in
            # someone else's notes; only a folder inside it keeps the rules.
            if workdir is None or any(mark in cwd for mark in ("$", "~", "`")):
                return False
            import posixpath

            root = posixpath.normpath(str(workdir))
            target = posixpath.normpath(posixpath.join(root, cwd))
            if not (target + "/").startswith(root + "/"):
                return False
            workdir = Path(target)
        return not is_mutating(
            str(args.get("command", "") or ""),
            workdir=workdir,
            home=self._home(),
            settings=self._settings(),
        )

    def promote_outside(self, verdict: str, args: dict[str, Any] | None, session: Any) -> str:
        """``allow`` when a folder rule covers every outside path of the call."""
        if self.allowlist is None:
            return verdict
        from snowpea_core.tools.config_guard import outside_paths

        paths = outside_paths(args or {}, session, self._home())
        if paths and self.allowlist.covers_paths(
            paths,
            workdir=getattr(session, "workdir", None),
            host=getattr(session, "host_tools_from", None),
        ):
            return "allow"
        return verdict

    def _read_only_web_asks(self) -> bool:
        settings = getattr(self.allowlist, "settings", None)
        approvals = getattr(settings, "approvals", None)
        return bool(getattr(approvals, "readOnlyWebAsk", False))

    def plan_exception(
        self,
        verdict: str,
        tag: str,
        tool: Tool | None,
        args: dict[str, Any] | None,
        session: Any,
    ) -> str:
        """Plan mode's two documented widenings (M2 §9), and nothing else.

        Both are keyed on the tool *and* the tag, so a future ``write``-tagged
        tool without a ``path`` — or a ``shell`` call that somehow arrives
        tagged ``config`` — is untouched and keeps the matrix's answer.
        """
        if tool is None:
            return verdict
        if verdict == "deny" and tag == "write" and tool.name in PLAN_WRITE_TOOLS:
            from snowpea_core.permissions.plan_paths import is_plan_writable
            from snowpea_core.tools.call_paths import call_paths

            # A batched patch is a document edit only if every file it touches is.
            paths = call_paths(args) or [""]
            if all(
                is_plan_writable(
                    path,
                    workdir=getattr(session, "workdir", None),
                    home=self._home(),
                    settings=self._settings(),
                )
                for path in paths
            ):
                return "allow"
        if verdict == "ask" and tag == "exec" and tool.name == PLAN_EXEC_TOOL:
            from snowpea_core.permissions.safe_commands import is_read_only

            if is_read_only(str((args or {}).get("command", "") or "")):
                return "allow"
        return verdict

    def _settings(self) -> Any:
        return getattr(self.allowlist, "settings", None)

    def _home(self) -> Any:
        return getattr(getattr(self.allowlist, "paths", None), "home", None)

    def _guarded(self, tool: Tool, args: dict[str, Any] | None, session: Any) -> bool:
        """A skill's ``allowed-tools`` never cover a call the classifier rates
        ``guarded`` or ``never`` (security review 5, M2); unknown counts as guarded.
        (The security lists' blocked/opaque verdicts are judged before this.)"""
        try:
            from snowpea_core.jarvis.classify import ClassifyRequest, classify
            from snowpea_core.tools.registry import effective_permission

            home = self._home()
            tag = effective_permission(tool, args, session)
            verdict = classify(ClassifyRequest(
                tool=tool.name, args=dict(args or {}), tags=(str(tag),),
                workdir=getattr(session, "workdir", None),
                session_id=getattr(session, "id", None),
                home=str(home) if home else None,
            ))
        except Exception:  # noqa: BLE001 - unknown is never pre-approved
            return True
        return verdict.classification in ("guarded", "never")

    def promote(
        self,
        verdict: str,
        tool: Tool | None = None,
        args: dict[str, Any] | None = None,
        session: Any = None,
    ) -> str:
        """Promote ``ask`` to ``allow`` when the allowlist covers this call."""
        if verdict != "ask" or tool is None:
            return verdict
        approved = getattr(session, "skill_approved_tools", None)
        if approved and tool.name in approved and not self._guarded(tool, args, session):
            return "allow"
        if self._job_grant_covers(tool, args, session):
            return "allow"
        if self.allowlist is None:
            return verdict
        workdir = getattr(session, "workdir", None)
        host = getattr(session, "host_tools_from", None)
        if self.allowlist.matches(tool, args or {}, workdir=workdir, host=host):
            return "allow"
        return verdict

    def _job_grant_covers(self, tool: Tool, args: dict[str, Any] | None, session: Any) -> bool:
        """A scheduled run's job allows this call (1.68.0, ``scheduler/grants.py``):
        a person answered "always in this routine", or gave it with the job."""
        if session is None:
            return False
        from snowpea_core.scheduler.grants import covers, of_session

        lookup = getattr(self.sessions, "get", None) if self.sessions is not None else None
        grants = of_session(session, lookup if callable(lookup) else None)
        return bool(grants) and covers(grants, tool.name, args or {},
                                       getattr(session, "workdir", None))

    def promote_chain(
        self, mode: str, tool: Tool | None, args: dict[str, Any] | None, session: Any
    ) -> str:
        """``allow`` for a ``;``/``&&``/``||``/``|`` chain every simple command of
        which would run unasked on its own (m21): a stored rule covers it, or plan
        mode lets it run as an inspection.  ``ask`` otherwise.

        Only a chain :func:`~snowpea_core.permissions.shell_remember.segments`
        splits cleanly qualifies (no redirection, substitution, variable or
        quoted separator), and a part run by a shell or an interpreter is never
        covered by a rule (it would run what the pipe feeds it).  The security
        lists judged the whole line before this, and still ask what they cannot
        see through.
        """
        from snowpea_core.permissions.allowlist import command_of
        from snowpea_core.permissions.safe_commands import is_read_only
        from snowpea_core.permissions.shell_remember import chain_program_ok, segments

        if tool is None:
            return "ask"
        parts = segments(command_of(args or {}))
        if parts is None:
            return "ask"
        workdir = getattr(session, "workdir", None)
        host = getattr(session, "host_tools_from", None)
        for part in parts:
            if mode == "plan" and tool.name == PLAN_EXEC_TOOL and is_read_only(part):
                continue
            if (
                self.allowlist is not None
                and chain_program_ok(part)
                and self.allowlist.matches(
                    tool, {**(args or {}), "command": part}, workdir=workdir, host=host
                )
            ):
                continue
            return "ask"
        return "allow"

    def risk(self, tag: PermissionTag) -> str:
        return RISK_BY_TAG.get(tag, "medium")

    def note(self, tag: PermissionTag) -> str:
        """The warning the approval prompt carries for this tag, if any."""
        return NOTE_BY_TAG.get(tag, "")

    def reason_code(self, tag: PermissionTag) -> str | None:
        return REASON_BY_TAG.get(tag)


__all__ = [
    "MODE_MATRIX",
    "NOTE_BY_TAG",
    "REASON_BY_TAG",
    "PLAN_EXEC_TOOL",
    "PLAN_WRITE_TOOLS",
    "RISK_BY_TAG",
    "UNPROMOTABLE",
    "PermissionPolicy",
]
