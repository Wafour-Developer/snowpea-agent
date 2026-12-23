// GENERATED — do not edit.
// Produced by scripts/gen_protocol.py from core/snowpea_core/server/protocol.py.
// Re-run `uv run python scripts/gen_protocol.py` after changing the protocol.

export const PROTOCOL_VERSION = "1.88.0";
export const WS_PATH = "/ws";
export const HTTP_ENDPOINTS = {
  health: "/health",
  schema: "/protocol.json",
  version: "/version",
} as const;

/** Values of JSON-RPC `error.data.code`. */
export type ErrorCode =
  | "approval_denied"
  | "approval_timeout"
  | "auth_expired"
  | "browser_module_busy"
  | "context_window_too_small"
  | "daemon_shutting_down"
  | "empty_response"
  | "exists"
  | "external_unavailable"
  | "external_view_only"
  | "feedback_busy"
  | "feedback_rejected"
  | "feedback_unreachable"
  | "fork_after_compaction"
  | "fork_child_session"
  | "fork_no_finished_turn"
  | "fork_running"
  | "fork_turn_not_found"
  | "goal_not_allowed"
  | "guidelines_stale"
  | "hook_failed"
  | "image_rejected"
  | "internal"
  | "invalid_output"
  | "invalid_params"
  | "is_dir"
  | "jarvis_disabled"
  | "jarvis_person_only"
  | "login_unsupported"
  | "mcp_auth_failed"
  | "mcp_exists"
  | "mcp_invalid"
  | "mcp_not_found"
  | "mcp_read_only"
  | "mcp_start_failed"
  | "mcp_unsafe"
  | "method_not_found"
  | "mode_denied"
  | "model_server_unavailable"
  | "not_found"
  | "not_implemented"
  | "outside_root"
  | "protected"
  | "protocol_incompatible"
  | "security_blocked"
  | "session_busy"
  | "skill_exists"
  | "steer_slash_command"
  | "too_large"
  | "tool_inactive"
  | "trust_changed"
  | "unauthorized"
  | "unavailable";
export const ERROR_CODES: readonly ErrorCode[] = [
  "approval_denied",
  "approval_timeout",
  "auth_expired",
  "browser_module_busy",
  "context_window_too_small",
  "daemon_shutting_down",
  "empty_response",
  "exists",
  "external_unavailable",
  "external_view_only",
  "feedback_busy",
  "feedback_rejected",
  "feedback_unreachable",
  "fork_after_compaction",
  "fork_child_session",
  "fork_no_finished_turn",
  "fork_running",
  "fork_turn_not_found",
  "goal_not_allowed",
  "guidelines_stale",
  "hook_failed",
  "image_rejected",
  "internal",
  "invalid_output",
  "invalid_params",
  "is_dir",
  "jarvis_disabled",
  "jarvis_person_only",
  "login_unsupported",
  "mcp_auth_failed",
  "mcp_exists",
  "mcp_invalid",
  "mcp_not_found",
  "mcp_read_only",
  "mcp_start_failed",
  "mcp_unsafe",
  "method_not_found",
  "mode_denied",
  "model_server_unavailable",
  "not_found",
  "not_implemented",
  "outside_root",
  "protected",
  "protocol_incompatible",
  "security_blocked",
  "session_busy",
  "skill_exists",
  "steer_slash_command",
  "too_large",
  "tool_inactive",
  "trust_changed",
  "unauthorized",
  "unavailable",
];
/** Values of `error.data.details.reason` clients may switch on (1.55.0). */
export type ErrorDetailReason =
  | "catch_all"
  | "global_only"
  | "invalid_key"
  | "jarvis_on"
  | "local_only"
  | "mode_raise"
  | "model_cannot_see"
  | "no_vision_model"
  | "not_bundled_plugin"
  | "person_only"
  | "project_add_only"
  | "project_settings_invalid"
  | "reauth_failed"
  | "reauth_rate_limited"
  | "reauth_required"
  | "reauth_unavailable"
  | "remote_grant_limit"
  | "settings_unreadable"
  | "snowpea_home"
  | "untrusted_project"
  | "untrusted_project_person_only";
/** The error code each `details.reason` rides on. */
export const ERROR_DETAIL_REASONS: Readonly<Record<ErrorDetailReason, ErrorCode>> = {
  catch_all: "invalid_params",
  global_only: "invalid_params",
  invalid_key: "invalid_params",
  jarvis_on: "jarvis_person_only",
  local_only: "jarvis_person_only",
  mode_raise: "jarvis_person_only",
  model_cannot_see: "unavailable",
  no_vision_model: "unavailable",
  not_bundled_plugin: "jarvis_person_only",
  person_only: "jarvis_person_only",
  project_add_only: "invalid_params",
  project_settings_invalid: "invalid_params",
  reauth_failed: "jarvis_person_only",
  reauth_rate_limited: "jarvis_person_only",
  reauth_required: "jarvis_person_only",
  reauth_unavailable: "jarvis_person_only",
  remote_grant_limit: "jarvis_person_only",
  settings_unreadable: "invalid_params",
  snowpea_home: "invalid_params",
  untrusted_project: "external_unavailable",
  untrusted_project_person_only: "external_unavailable",
};
/** Values of `details.kind` on a `jarvis_person_only` error (1.55.0). */
export type PersonOnlyKind =
  | "person"
  | "remote_login"
  | "browser"
  | "connector"
  | "closed"
  | "none"
  | "agent"
  | "mode";

// ---------------------------------------------------------------------------
// Method params / results
// ---------------------------------------------------------------------------

/** `agent.bindChannel` params. Route a gateway channel to a named agent. A local person's only (1.55.0), like gateway.bind. */
export interface AgentBindChannelParams {
  /** Gateway channel that will reach the agent. */
  channel: string;
  /** Credential entry the platform account uses; defaults to the platform name, e.g. 'telegram' for channel 'telegram:123'. */
  credentialsRef?: string | null;
  /** Agent to bind. */
  name: string;
}

/** `agent.bindChannel` result. */
export interface AgentBindChannelResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `agent.create` params. Define a named agent from a description. A local person's only (1.55.0): it writes the project's agent definition, a control file. */
export interface AgentCreateParams {
  /** Natural-language brief the daemon turns into an agent. */
  description: string;
  /** Name for the agent; when omitted the daemon takes the generated one. */
  name?: string | null;
  /** Also register a persistent named instance: its own session, the memory namespace agent:<name>, and rows that survive a daemon restart. */
  named?: boolean;
}

/** `agent.create` result. */
export interface AgentCreateResult {
  /** Name assigned to the new agent. */
  name: string;
  /** Where the definition was written. */
  path?: string | null;
}

/** `agent.delete` params. Delete a named agent. */
export interface AgentDeleteParams {
  /** Agent to delete. */
  name: string;
}

/** `agent.delete` result. */
export interface AgentDeleteResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `agent.list` params. List the named agents that are defined. */
export type AgentListParams = Record<string, unknown>;

/** `agent.list` result. */
export interface AgentListResult {
  /** Defined named agents. */
  agents?: ({
    /** For kind='team': true for the project's active team. Exactly one team row is active, or none when the project has chosen no team. */
    active?: boolean | null;
    /** For kind='subagent': the id its subagent.* events carry. */
    agentId?: string | null;
    /** For kind='team': its member agent names, in roster order. */
    agents?: string[];
    /** For kind='named': the gateway binding ids serving those channels. */
    bindings?: string[];
    /** Gateway channel bound to the agent. */
    channel?: string | null;
    /** For kind='named': every gateway channel bound to the agent. */
    channels?: string[];
    /** What the agent is for. */
    description?: string;
    /** The layout it was written for (1.52.0): snowpea, claude (Claude Code format) or codex (Codex format). */
    format?: "snowpea" | "claude" | "codex";
    /** For kind='team': true when a team guide file exists for this team. */
    hasGuide?: boolean | null;
    /** For kind='named': ids of the scheduled jobs that run as this agent. */
    jobs?: string[];
    /** definition = an agents/<name>.md file, subagent = a running child, named = a persistent named instance, team = the active project team (a label only - it is not spawnable). */
    kind?: string;
    /** Agent name used by agent.spawn. */
    name: string;
    /** For kind='named': the agent's memory namespace, agent:<name>. */
    namespace?: string | null;
    /** For kind='subagent': the session that delegated the task. */
    parentSessionId?: string | null;
    /** Definition file, when there is one. */
    path?: string | null;
    /** Session the agent runs in. */
    sessionId?: string | null;
    /** Where the definition came from. */
    source?: string;
    /** For kind='team': which member fills each stage of `/team "<task>"` — keys explore, plan, implement, test, review, and a stage nobody fills is absent. Empty when the team has no implementer and so cannot run the pipeline at all. */
    stages?: Record<string, string>;
    /** For kind='subagent': queued, running, done or error. */
    status?: string | null;
    /** For kind='subagent': the task it was given. */
    task?: string | null;
  })[];
}

/** `agent.spawn` params. Run a named agent on a task. */
export interface AgentSpawnParams {
  /** Run this one spawn on a specific model: a models.profiles id, a 'vendor:model' pair, or a bare vendor. Outranks the agent's own assignment; null uses the configured routing. */
  model?: string | null;
  /** Agent to run. */
  name: string;
  /** Parent session, when spawned from one. */
  sessionId?: string | null;
  /** Task handed to the agent. */
  task: string;
}

/** `agent.spawn` result. */
export interface AgentSpawnResult {
  /** Id correlating the subagent.* events. */
  agentId: string;
}

/** `approval.ask` params. Escalate one host action through the approval pipeline. The approver's approval.request carries tool, args with detail nested under args.detail and the site under args.site, note = reason, site, and scopeHint 'site' when a site is known. A local dev server navigation (tool 'repl.navigate', args.reasonCode 'localDevServer', args.url, args.project) gets scopeHint 'project': a 'project' answer stores a rule for the session's project and the URL's origin that only such asks match. */
export interface ApprovalAskParams {
  /** Action details to show. */
  args?: Record<string, unknown>;
  /** The tool.invoke callId, if any. */
  callId?: string | null;
  /** What the running code is about to do, e.g. {origin, element, action}; shown with the approval and merged into its args. */
  detail?: Record<string, unknown> | null;
  /** Always ask a person: the mode matrix may only deny (plan still denies write, send and config; a read is asked) and never auto-allows, not even in auto mode. The allowlist still applies unless risk is 'payment'. For any client's destructive or irreversible actions. */
  forceAsk?: boolean;
  /** Permission class of the escalated action. */
  permission: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside";
  /** What will happen, shown to the person approving. */
  reason: string;
  /** 1.56.0: the host's reason code for the ask, also accepted inside args (args.reasonCode wins). One starting with 'payment' (payment.step, ...) is always the person's: Jarvis and the engine never decide it. */
  reasonCode?: string | null;
  /** Risk hint shown with the approval; default from the permission. 'payment' also means: the allowlist is never consulted and the answer is never stored beyond this one call (scope is coerced to 'once'). */
  risk?: string | null;
  /** Session whose tool call is running. */
  sessionId: string;
  /** Origin of the page, e.g. https://github.com; derived from detail.origin or args.url if omitted. */
  site?: string | null;
  /** Host tool asking; the allowlist is keyed by it. */
  tool: string;
}

/** `approval.ask` result. */
export interface ApprovalAskResult {
  /** Who decided: 'user' (a person answered), 'allowlist', 'mode' (the mode matrix), 'readOnly' (a read-only delegation refuses changes and never asks; 1.14.0), or 'timeout' / 'interrupted' (denied without an answer). */
  by?: string;
  /** allow or deny. */
  decision: "allow" | "deny";
  /** Scope the answer applies to; always 'once' for payment. 'project' only for project-safe actions (repl.files, a localDevServer repl.navigate); 'always' for a page action only for repl.tabs, repl.clipboard and (1.13.0) repl.read and repl.attach, others are kept to 'once'. For args.onceOnly (1.12.0) the scope the person picked, which core never stores: the host may keep it on its side. */
  scope?: "once" | "session" | "project" | "always" | "site" | "task";
}

/** `approval.evaluate` params. Would a saved rule or the mode allow this action? A host-level, side-effect-free check (1.40.0): the allowlist entries of the caller's own profile (its clientId), then the mode matrix. Nothing is asked or stored. */
export interface ApprovalEvaluateParams {
  /** The action's arguments (a shell command line, a url), for rules on them. */
  args?: Record<string, unknown>;
  /** The permission mode the action would run in; the mode matrix is consulted. */
  mode?: "plan" | "accept" | "auto";
  /** Permission class of the action. */
  permission: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside";
  /** 'payment' (or args.onceOnly): the allowlist is never consulted. */
  risk?: string | null;
  /** Origin of the page (https://host); matched against site rules. */
  site?: string | null;
  /** Tool the action belongs to; the allowlist is keyed by it. */
  tool: string;
}

/** `approval.evaluate` result. */
export interface ApprovalEvaluateResult {
  /** What decided: the mode matrix, a saved rule of this profile, or neither. */
  by: "mode" | "allowlist" | "none";
  /** 'allow', 'deny', or 'ask' (a person has to decide). */
  decision: "allow" | "ask" | "deny";
}

/** `approval.list` params. List tool calls still waiting for a decision. */
export interface ApprovalListParams {
  /** Scope the listing to one session; omit for the global set. */
  sessionId?: string | null;
}

/** `approval.list` result. */
export interface ApprovalListResult {
  /** Approvals still pending. */
  requests?: ({
    /** Arguments it wants to use. */
    args?: Record<string, unknown>;
    /** True when the call's arguments held characters a surface would strip or that change how text reads (C0/C1 controls, escape sequences, NUL, bidi and invisible format characters) (1.53.0). args then shows them written out (a backslash escape such as x9d or u202e); what runs is the raw text. Such a request is never remembered or cached, and the delegation engine reports it in every guarded class (rule exec:opaque:control-chars). */
    argsEscaped?: boolean | null;
    /** 1.61.0: the call is blocked (on the block list, a protected path, snowpea's own controls or the security lists) and core puts it to the person instead of refusing it outright. Such a request is personOnly and neverDelegable, routed to the person, never cached or remembered: an allow applies to this call only (scope 'once'). reason is then 'on your block list', 'touches a protected folder' or "touches snowpea's own controls" and note carries the sentence. Not asked (refused with security_blocked as before) in a run with nobody present (a scheduled job, a Jarvis task) and for a read of the daemon's token or address or of saved logins (credentials, MCP logins, external CLI logins). Null otherwise. */
    blocked?: {
      /** What blocked it: 'commands:<preset>', 'paths:<preset>', 'custom' (your own pattern or path) or 'security' (snowpea's own controls or the security lists). */
      by: string;
      /** 'command' (a blocked command), 'path' (a protected path), 'control' (snowpea's own control files) or 'settings' (the security lists themselves). */
      kind?: string | null;
      /** What matched: the command text or the path. */
      match?: string | null;
      /** Why, in plain words, in the session's language. */
      why: string;
    } | null;
    /** For patch and write_file: the unified diff the call would write, computed without writing (1.29.0). Null for other tools, for a call that would fail, or when the diff is over 200 KB. */
    diff?: string | null;
    /** Set when the call comes from an external CLI session snowpea hosts (1.53.0); sessionId is then 'ext:<cli>:<id>' and the answer goes back to that CLI. Such a request is never sent as approval.request to a connection: it waits in the shared queue and is announced as approval.pending (with route) to every authenticated surface, listed by approval.list and answered with approval.respond. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Set when the prompt was read off the person's tmux pane (1.56.0, externalTmux): the CLI asked in its terminal, not on a wire. An answer is sent there as the CLI's own key, and only while the same prompt is still on screen; tool/args are the pending call the CLI's transcript names, or tool 'terminal.prompt' with args {question} (then personOnly). */
    externalTerminal?: {
      /** tmux pane id the answer key is sent to. */
      pane: string;
      /** The prompt as shown: plain, clipped, untrusted text. */
      text: string;
    } | null;
    /** For 'outside_project': the folder a 'project' or 'always' answer allows writes into from then on (kept with the owner's global rules, never in the project), and a 'session' answer for this session (1.30.0). Null when that folder would be too wide (a filesystem root, the home folder, or above the project): every answer then covers this call only. */
    folder?: string | null;
    /** Why this is asked whatever the mode (1.24.0): 'agent-switch' for a call in the rest of a turn session.setAgent {guardTurn} guarded. Such an answer is never remembered. */
    guard?: string | null;
    /** M90 (jarvisPrecedents): Jarvis handed this request to the person with its summary and recommendation (request_escalate). Show it labelled as Jarvis's beside the unchanged request; the person's answer goes to the agent as theirs. Null otherwise. */
    jarvisRecommendation?: {
      /** UTC ISO time Jarvis wrote it. */
      at: string;
      /** What Jarvis recommends (at most 300 characters). */
      recommendation: string;
      /** Jarvis's one-paragraph summary (at most 600 characters). */
      summary: string;
      /** Why (at most 300 characters). */
      why?: string | null;
    } | null;
    /** 1.68.0 (jobApprovals): the request comes from a run of this scheduled job (a routine), with nobody watching: it is in the shared queue (approval.pending to every surface, the messenger's private chat when one is bound) and waits settings scheduler.approvalTimeoutSec (or the job's approvalTimeoutSec). The card may offer scope 'task': remembered for this job across its runs (JobInfo.grants). Null otherwise. */
    job?: {
      /** The job's id (job.list jobId). */
      id: string;
      /** Its short name, else the start of its task. */
      title?: string | null;
    } | null;
    /** True when only a person may decide this request (1.54.0): it is personOnly, or the delegation engine classifies it 'never' (snowpea's own settings and secrets, the snowpea CLI, delegation changes, …), or the security lists cannot check it. Clients label it "always asks you". Null otherwise; additive and informational: core enforces it whatever the client shows. */
    neverDelegable?: boolean | null;
    /** Extra warning shown with the prompt, e.g. "modifies snowpea configuration". */
    note?: string;
    /** With reasonCode: the resolved absolute paths concerned (1.30.0). */
    paths?: string[] | null;
    /** True on a request only a person may answer (1.53.0): Jarvis's delegation_set proposal (tool 'delegation_set', args {scope, target, level, allow, expiresAt, note}, from the Jarvis session). Answered with approval.respond {decision, scope: 'once'}: 'allow' only from a person's connection (else jarvis_person_only); 'deny' from anyone who sees it. 1.61.0: also a blocked call put to the person (blocked); a local browser 0.4.0+ may allow a security ask (blocked or reason set) of its own session with actor 'person' and personConfirm 'window' (capability browserPersonApprovals). */
    personOnly?: boolean | null;
    /** M90 (jarvisProposals): the request is a Jarvis proposal (tool 'proposal', personOnly true); draw its card from this. A client that does not know it shows the generic person-only card, which still confirms or declines it. Null otherwise. */
    proposal?: {
      /** The card's buttons, in order. */
      actions?: ({
        /** 'confirm' (approval.respond decision 'allow'), 'decline' (decision 'deny'), 'later' (decision 'deny' with action 'later': not a decline, the proposal may come back), 'open_window' / 'open_remote' (decision 'allow' with that action; the browser login hand-off, P3). */
        id: "confirm" | "decline" | "later" | "open_window" | "open_remote";
        /** Button text, server-written in ApprovalProposal.locale. */
        label: string;
        /** True for a confirm-like action (only a person: the bound person on a messenger); false for decline and later, which anyone who sees the card may press. */
        personOnly: boolean;
      })[];
      /** When it lapses unanswered (UTC ISO; 24 h after it was made). An expired proposal is neither declined nor confirmed. */
      expiresAt: string;
      /** The proposal's id (jarvis.proposal.list), 'pp-…'. */
      id: string;
      /** What the proposal changes. */
      kind: "preset_connect" | "project_expose" | "briefing" | "browser_login" | "onboarding_notify" | "browser_private_host" | "credential_confirm" | "credential_request" | "mcp_probe" | "decision_record" | "mcp_action" | "standing_order";
      /** Server-written facts: what changes, where. */
      lines?: string[];
      /** Only a person at this machine confirms it (an app, the TUI or the local web page): a remote web login and a messenger may decline or press 'later' only (jarvis_person_only, details.reason 'local_only'). */
      localOnly?: boolean;
      /** The language of title, lines and labels. */
      locale?: string;
      /** Jarvis's own words (at most 300 characters): show as 'Jarvis says: …', quoted, never as markup. */
      note?: string | null;
      /** A picker: confirm applies the rows given by approval.respond choices (indexes into this list), or the picked ones when choices is left out. Null: no picker. */
      options?: ({
        /** A second, smaller line. */
        detail?: string | null;
        /** Server-written row text. */
        label: string;
        /** Picked when the card opens; a confirm without choices takes these. */
        picked?: boolean;
      })[] | null;
      /** Where secrets are entered; never in a chat. */
      secureLink?: {
        /** Desktop deep link, e.g. snowpea://settings/jarvis/connect/google. */
        deepLink?: string | null;
        /** 'settings': a settings page; 'remoteView': the login hand-off view (P3). */
        kind: "settings" | "remoteView";
        /** The step can only be finished at the PC. */
        localOnly?: boolean;
        /** Web path, e.g. /web/#/settings/jarvis/connect/google; a client prefixes its own origin (the tunnel URL for a remote login). */
        webPath?: string | null;
      } | null;
      /** Server-written heading, in locale. */
      title: string;
    } | null;
    /** Why core put this request to the person whatever the mode (1.54.0): 'cannot be checked against your block list' when the security lists are set and part of the call cannot be seen (a program only the shell knows, eval of a variable, a pipe into a shell, a path only the shell knows). Such a request is personOnly, routed to the person, never cached or remembered. Null otherwise. 1.55.0 (security review 6) adds two values: 'acts on snowpea's own controls' (the line runs snowpea's own CLI or code, or changes snowpea's own hooks, plugins, skills, commands or agents: asked in every mode, whatever the lists and settings say) and 'cannot tell what this code changes' (only code the check cannot resolve is in the way; security.unknownCode: 'allow' switches this one off). note carries the sentence for the person. */
    reason?: string | null;
    /** Why a call is asked by what it touches (1.30.0): 'config' (snowpea settings), 'secret' (a credential or key file), 'outside_project' (a write outside the session's project). 1.61.0, with blocked: 'blocked_command' (a command on the block list, the person's own patterns included), 'blocked_path' (a protected path) or 'blocked_control' (snowpea's own control files or the security lists themselves). Null for an ordinary ask. */
    reasonCode?: string | null;
    /** For a shell command (1.34.0, capability 'shellRemember'): the rule a 'project' or 'always' answer would store. Null when only 'once' (or 'session') can be given: a compound or complex line (; && || | & backticks $ redirects, heredocs, an env-var prefix, unquoted subshells or globs), a program named by a path or with non-ASCII letters, an argument that runs a command (--upload-pack, -c, --exec, rg --pre, …), sudo/su/doas, rm/dd/chmod/kill and the like, shells, interpreters and editors, network tools, npx-style package runners, git push/reset/clean/rm/fetch/pull/clone and other history rewrites, onceOnly args, an agent-switch guard, any reasonCode, and every non-shell call. Core keeps a 'project'/'always' answer to a shell request with a null remember to 'once'. Stored shell rules only ever match one such plain command. */
    remember?: {
      /** The same rule for people, e.g. 'git status …'. */
      display: string;
      /** 1.57.0: true for a compound line (one holding ; & | < > ` $( or a newline): 'allow for this session' remembers only this exact line (whitespace normalised) run in this folder, for this session, in memory; 'project'/'always' answers apply as 'session'. pattern is then the escaped line, display the line itself. Null for every other request: a plain command's session answer is unchanged. */
      exactLine?: boolean | null;
      /** 1.57.0: 'script' on a person-only request that asks only because of what the content of script files it runs does (a script grant): a person's allow ('session', or 'project' to keep it; 'always' is kept for the project) is remembered for this exact command (display) and these files as they are now (scripts), and asked again, saying the script changed, as soon as one changes. Never offered to, nor stored from, a remote login, a connector, Jarvis or a messenger. Null otherwise. */
      kind?: "script" | null;
      /** A warning to show with the rule, or null: 'scripts in this project decide what runs' for go run/test, cargo run/test/build, make <target>, npm/pnpm/yarn/bun run <script> (and test/start), uv/poetry/pdm run, pytest, gradle and mvn. Such rules are offered for the project only. */
      note?: string | null;
      /** The allowlist regex a 'project' or 'always' answer stores, e.g. '^git status( .*)?$': the program, its subcommand for subcommand tools, then any arguments. */
      pattern: string;
      /** The remembered answers the card may offer: ['project'], or ['project', 'always'] when the rule cannot write or run anything whatever arguments follow. An 'always' answer to a ['project'] offer is stored for the project. [] for an exact compound line (exactLine): nothing is stored. */
      scopes: ("project" | "always")[];
      /** 1.57.0, kind 'script': the script the command runs. */
      script?: {
        /** Absolute path of the file. */
        path: string;
        /** Hex SHA-256 of its bytes when the person allowed it. */
        sha256: string;
      } | null;
      /** 1.57.0, kind 'script': every file whose content the grant holds to (the script, files it imports, the package.json or Makefile it runs a line of). */
      scripts?: ({
        /** Absolute path of the file. */
        path: string;
        /** Hex SHA-256 of its bytes when the person allowed it. */
        sha256: string;
      })[] | null;
    } | null;
    /** M90 (jarvisPrecedents, hotfix 0.2.113): whether a person's answer may also be remembered as a decision record (the same check respond's remember makes). False while Jarvis mode is off or the session is not shared with Jarvis (Jarvis could not use the record), and for a person-only, guarded or secret request, a browser session's or Jarvis's own, an approval the engine does not judge 'risky', or one matching the person's alwaysAsk patterns: offer no "Remember" step then. Kept current while the request waits (approval.list / question.list work it out when listed). Null from an older daemon or when it could not tell; a client then uses its own rules and Jarvis's state. */
    rememberable?: boolean | null;
    /** Id to answer with approval.respond. */
    requestId: string;
    /** Risk hint for the UI. */
    risk?: string;
    /** Who the delegation engine routed it to while Jarvis mode is on (1.53.0): person (wait for a human, as before), jarvis (the Jarvis session decides; a person may still answer first) or auto (allowed by the engine, shown for the record). Null when Jarvis mode is off. */
    route?: "person" | "jarvis" | "auto" | null;
    /** Scope the UI should preselect. */
    scopeHint?: "once" | "session" | "project" | "always" | "site" | "task";
    /** Session whose turn is blocked. */
    sessionId: string;
    /** Origin (scheme://host) a 'site' scope would store the answer for (1.6.0). */
    site?: string | null;
    /** Seconds before the request is dropped as unanswered; 0 means no limit (1.35.0: a TUI or desktop session waits for its person). */
    timeoutSec?: number;
    /** Tool the model wants to run. */
    tool: string;
    /** With reason (1.57.0, m21): what snowpea could not check, part by part — which simple command of the line, in which script file and line when the cause is inside a script, the reason id and a sentence for the person in the session's language. Null on an ordinary ask. Additive and informational. */
    uncheckedWhy?: ({
      /** The script file it is in; absent when on the line itself. */
      file?: string | null;
      /** 1-based line in that file, when known. */
      line?: number | null;
      /** The simple command it is about, as written (clipped). */
      part: string;
      /** The reason id (unknown-path, dynamic-program, env-code:NAME, snowpea-cli, script-missing, code:…). */
      reason: string;
      /** Why, in plain words, in the session's language. */
      text: string;
    })[] | null;
  })[];
}

/** `approval.request` params. Ask the client to approve a tool call. */
export interface ApprovalRequestParams {
  /** Arguments it wants to use. */
  args?: Record<string, unknown>;
  /** True when the call's arguments held characters a surface would strip or that change how text reads (C0/C1 controls, escape sequences, NUL, bidi and invisible format characters) (1.53.0). args then shows them written out (a backslash escape such as x9d or u202e); what runs is the raw text. Such a request is never remembered or cached, and the delegation engine reports it in every guarded class (rule exec:opaque:control-chars). */
  argsEscaped?: boolean | null;
  /** 1.61.0: the call is blocked (on the block list, a protected path, snowpea's own controls or the security lists) and core puts it to the person instead of refusing it outright. Such a request is personOnly and neverDelegable, routed to the person, never cached or remembered: an allow applies to this call only (scope 'once'). reason is then 'on your block list', 'touches a protected folder' or "touches snowpea's own controls" and note carries the sentence. Not asked (refused with security_blocked as before) in a run with nobody present (a scheduled job, a Jarvis task) and for a read of the daemon's token or address or of saved logins (credentials, MCP logins, external CLI logins). Null otherwise. */
  blocked?: {
    /** What blocked it: 'commands:<preset>', 'paths:<preset>', 'custom' (your own pattern or path) or 'security' (snowpea's own controls or the security lists). */
    by: string;
    /** 'command' (a blocked command), 'path' (a protected path), 'control' (snowpea's own control files) or 'settings' (the security lists themselves). */
    kind?: string | null;
    /** What matched: the command text or the path. */
    match?: string | null;
    /** Why, in plain words, in the session's language. */
    why: string;
  } | null;
  /** For patch and write_file: the unified diff the call would write, computed without writing (1.29.0). Null for other tools, for a call that would fail, or when the diff is over 200 KB. */
  diff?: string | null;
  /** Set when the call comes from an external CLI session snowpea hosts (1.53.0); sessionId is then 'ext:<cli>:<id>' and the answer goes back to that CLI. Such a request is never sent as approval.request to a connection: it waits in the shared queue and is announced as approval.pending (with route) to every authenticated surface, listed by approval.list and answered with approval.respond. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** Set when the prompt was read off the person's tmux pane (1.56.0, externalTmux): the CLI asked in its terminal, not on a wire. An answer is sent there as the CLI's own key, and only while the same prompt is still on screen; tool/args are the pending call the CLI's transcript names, or tool 'terminal.prompt' with args {question} (then personOnly). */
  externalTerminal?: {
    /** tmux pane id the answer key is sent to. */
    pane: string;
    /** The prompt as shown: plain, clipped, untrusted text. */
    text: string;
  } | null;
  /** For 'outside_project': the folder a 'project' or 'always' answer allows writes into from then on (kept with the owner's global rules, never in the project), and a 'session' answer for this session (1.30.0). Null when that folder would be too wide (a filesystem root, the home folder, or above the project): every answer then covers this call only. */
  folder?: string | null;
  /** Why this is asked whatever the mode (1.24.0): 'agent-switch' for a call in the rest of a turn session.setAgent {guardTurn} guarded. Such an answer is never remembered. */
  guard?: string | null;
  /** M90 (jarvisPrecedents): Jarvis handed this request to the person with its summary and recommendation (request_escalate). Show it labelled as Jarvis's beside the unchanged request; the person's answer goes to the agent as theirs. Null otherwise. */
  jarvisRecommendation?: {
    /** UTC ISO time Jarvis wrote it. */
    at: string;
    /** What Jarvis recommends (at most 300 characters). */
    recommendation: string;
    /** Jarvis's one-paragraph summary (at most 600 characters). */
    summary: string;
    /** Why (at most 300 characters). */
    why?: string | null;
  } | null;
  /** 1.68.0 (jobApprovals): the request comes from a run of this scheduled job (a routine), with nobody watching: it is in the shared queue (approval.pending to every surface, the messenger's private chat when one is bound) and waits settings scheduler.approvalTimeoutSec (or the job's approvalTimeoutSec). The card may offer scope 'task': remembered for this job across its runs (JobInfo.grants). Null otherwise. */
  job?: {
    /** The job's id (job.list jobId). */
    id: string;
    /** Its short name, else the start of its task. */
    title?: string | null;
  } | null;
  /** True when only a person may decide this request (1.54.0): it is personOnly, or the delegation engine classifies it 'never' (snowpea's own settings and secrets, the snowpea CLI, delegation changes, …), or the security lists cannot check it. Clients label it "always asks you". Null otherwise; additive and informational: core enforces it whatever the client shows. */
  neverDelegable?: boolean | null;
  /** Extra warning shown with the prompt, e.g. "modifies snowpea configuration". */
  note?: string;
  /** With reasonCode: the resolved absolute paths concerned (1.30.0). */
  paths?: string[] | null;
  /** True on a request only a person may answer (1.53.0): Jarvis's delegation_set proposal (tool 'delegation_set', args {scope, target, level, allow, expiresAt, note}, from the Jarvis session). Answered with approval.respond {decision, scope: 'once'}: 'allow' only from a person's connection (else jarvis_person_only); 'deny' from anyone who sees it. 1.61.0: also a blocked call put to the person (blocked); a local browser 0.4.0+ may allow a security ask (blocked or reason set) of its own session with actor 'person' and personConfirm 'window' (capability browserPersonApprovals). */
  personOnly?: boolean | null;
  /** M90 (jarvisProposals): the request is a Jarvis proposal (tool 'proposal', personOnly true); draw its card from this. A client that does not know it shows the generic person-only card, which still confirms or declines it. Null otherwise. */
  proposal?: {
    /** The card's buttons, in order. */
    actions?: ({
      /** 'confirm' (approval.respond decision 'allow'), 'decline' (decision 'deny'), 'later' (decision 'deny' with action 'later': not a decline, the proposal may come back), 'open_window' / 'open_remote' (decision 'allow' with that action; the browser login hand-off, P3). */
      id: "confirm" | "decline" | "later" | "open_window" | "open_remote";
      /** Button text, server-written in ApprovalProposal.locale. */
      label: string;
      /** True for a confirm-like action (only a person: the bound person on a messenger); false for decline and later, which anyone who sees the card may press. */
      personOnly: boolean;
    })[];
    /** When it lapses unanswered (UTC ISO; 24 h after it was made). An expired proposal is neither declined nor confirmed. */
    expiresAt: string;
    /** The proposal's id (jarvis.proposal.list), 'pp-…'. */
    id: string;
    /** What the proposal changes. */
    kind: "preset_connect" | "project_expose" | "briefing" | "browser_login" | "onboarding_notify" | "browser_private_host" | "credential_confirm" | "credential_request" | "mcp_probe" | "decision_record" | "mcp_action" | "standing_order";
    /** Server-written facts: what changes, where. */
    lines?: string[];
    /** Only a person at this machine confirms it (an app, the TUI or the local web page): a remote web login and a messenger may decline or press 'later' only (jarvis_person_only, details.reason 'local_only'). */
    localOnly?: boolean;
    /** The language of title, lines and labels. */
    locale?: string;
    /** Jarvis's own words (at most 300 characters): show as 'Jarvis says: …', quoted, never as markup. */
    note?: string | null;
    /** A picker: confirm applies the rows given by approval.respond choices (indexes into this list), or the picked ones when choices is left out. Null: no picker. */
    options?: ({
      /** A second, smaller line. */
      detail?: string | null;
      /** Server-written row text. */
      label: string;
      /** Picked when the card opens; a confirm without choices takes these. */
      picked?: boolean;
    })[] | null;
    /** Where secrets are entered; never in a chat. */
    secureLink?: {
      /** Desktop deep link, e.g. snowpea://settings/jarvis/connect/google. */
      deepLink?: string | null;
      /** 'settings': a settings page; 'remoteView': the login hand-off view (P3). */
      kind: "settings" | "remoteView";
      /** The step can only be finished at the PC. */
      localOnly?: boolean;
      /** Web path, e.g. /web/#/settings/jarvis/connect/google; a client prefixes its own origin (the tunnel URL for a remote login). */
      webPath?: string | null;
    } | null;
    /** Server-written heading, in locale. */
    title: string;
  } | null;
  /** Why core put this request to the person whatever the mode (1.54.0): 'cannot be checked against your block list' when the security lists are set and part of the call cannot be seen (a program only the shell knows, eval of a variable, a pipe into a shell, a path only the shell knows). Such a request is personOnly, routed to the person, never cached or remembered. Null otherwise. 1.55.0 (security review 6) adds two values: 'acts on snowpea's own controls' (the line runs snowpea's own CLI or code, or changes snowpea's own hooks, plugins, skills, commands or agents: asked in every mode, whatever the lists and settings say) and 'cannot tell what this code changes' (only code the check cannot resolve is in the way; security.unknownCode: 'allow' switches this one off). note carries the sentence for the person. */
  reason?: string | null;
  /** Why a call is asked by what it touches (1.30.0): 'config' (snowpea settings), 'secret' (a credential or key file), 'outside_project' (a write outside the session's project). 1.61.0, with blocked: 'blocked_command' (a command on the block list, the person's own patterns included), 'blocked_path' (a protected path) or 'blocked_control' (snowpea's own control files or the security lists themselves). Null for an ordinary ask. */
  reasonCode?: string | null;
  /** For a shell command (1.34.0, capability 'shellRemember'): the rule a 'project' or 'always' answer would store. Null when only 'once' (or 'session') can be given: a compound or complex line (; && || | & backticks $ redirects, heredocs, an env-var prefix, unquoted subshells or globs), a program named by a path or with non-ASCII letters, an argument that runs a command (--upload-pack, -c, --exec, rg --pre, …), sudo/su/doas, rm/dd/chmod/kill and the like, shells, interpreters and editors, network tools, npx-style package runners, git push/reset/clean/rm/fetch/pull/clone and other history rewrites, onceOnly args, an agent-switch guard, any reasonCode, and every non-shell call. Core keeps a 'project'/'always' answer to a shell request with a null remember to 'once'. Stored shell rules only ever match one such plain command. */
  remember?: {
    /** The same rule for people, e.g. 'git status …'. */
    display: string;
    /** 1.57.0: true for a compound line (one holding ; & | < > ` $( or a newline): 'allow for this session' remembers only this exact line (whitespace normalised) run in this folder, for this session, in memory; 'project'/'always' answers apply as 'session'. pattern is then the escaped line, display the line itself. Null for every other request: a plain command's session answer is unchanged. */
    exactLine?: boolean | null;
    /** 1.57.0: 'script' on a person-only request that asks only because of what the content of script files it runs does (a script grant): a person's allow ('session', or 'project' to keep it; 'always' is kept for the project) is remembered for this exact command (display) and these files as they are now (scripts), and asked again, saying the script changed, as soon as one changes. Never offered to, nor stored from, a remote login, a connector, Jarvis or a messenger. Null otherwise. */
    kind?: "script" | null;
    /** A warning to show with the rule, or null: 'scripts in this project decide what runs' for go run/test, cargo run/test/build, make <target>, npm/pnpm/yarn/bun run <script> (and test/start), uv/poetry/pdm run, pytest, gradle and mvn. Such rules are offered for the project only. */
    note?: string | null;
    /** The allowlist regex a 'project' or 'always' answer stores, e.g. '^git status( .*)?$': the program, its subcommand for subcommand tools, then any arguments. */
    pattern: string;
    /** The remembered answers the card may offer: ['project'], or ['project', 'always'] when the rule cannot write or run anything whatever arguments follow. An 'always' answer to a ['project'] offer is stored for the project. [] for an exact compound line (exactLine): nothing is stored. */
    scopes: ("project" | "always")[];
    /** 1.57.0, kind 'script': the script the command runs. */
    script?: {
      /** Absolute path of the file. */
      path: string;
      /** Hex SHA-256 of its bytes when the person allowed it. */
      sha256: string;
    } | null;
    /** 1.57.0, kind 'script': every file whose content the grant holds to (the script, files it imports, the package.json or Makefile it runs a line of). */
    scripts?: ({
      /** Absolute path of the file. */
      path: string;
      /** Hex SHA-256 of its bytes when the person allowed it. */
      sha256: string;
    })[] | null;
  } | null;
  /** M90 (jarvisPrecedents, hotfix 0.2.113): whether a person's answer may also be remembered as a decision record (the same check respond's remember makes). False while Jarvis mode is off or the session is not shared with Jarvis (Jarvis could not use the record), and for a person-only, guarded or secret request, a browser session's or Jarvis's own, an approval the engine does not judge 'risky', or one matching the person's alwaysAsk patterns: offer no "Remember" step then. Kept current while the request waits (approval.list / question.list work it out when listed). Null from an older daemon or when it could not tell; a client then uses its own rules and Jarvis's state. */
  rememberable?: boolean | null;
  /** Id to answer with approval.respond. */
  requestId: string;
  /** Risk hint for the UI. */
  risk?: string;
  /** Who the delegation engine routed it to while Jarvis mode is on (1.53.0): person (wait for a human, as before), jarvis (the Jarvis session decides; a person may still answer first) or auto (allowed by the engine, shown for the record). Null when Jarvis mode is off. */
  route?: "person" | "jarvis" | "auto" | null;
  /** Scope the UI should preselect. */
  scopeHint?: "once" | "session" | "project" | "always" | "site" | "task";
  /** Session whose turn is blocked. */
  sessionId: string;
  /** Origin (scheme://host) a 'site' scope would store the answer for (1.6.0). */
  site?: string | null;
  /** Seconds before the request is dropped as unanswered; 0 means no limit (1.35.0: a TUI or desktop session waits for its person). */
  timeoutSec?: number;
  /** Tool the model wants to run. */
  tool: string;
  /** With reason (1.57.0, m21): what snowpea could not check, part by part — which simple command of the line, in which script file and line when the cause is inside a script, the reason id and a sentence for the person in the session's language. Null on an ordinary ask. Additive and informational. */
  uncheckedWhy?: ({
    /** The script file it is in; absent when on the line itself. */
    file?: string | null;
    /** 1-based line in that file, when known. */
    line?: number | null;
    /** The simple command it is about, as written (clipped). */
    part: string;
    /** The reason id (unknown-path, dynamic-program, env-code:NAME, snowpea-cli, script-missing, code:…). */
    reason: string;
    /** Why, in plain words, in the session's language. */
    text: string;
  })[] | null;
}

/** `approval.request` result. */
export interface ApprovalRequestResult {
  /** A browser host (clientKind 'browser', clientVersion 0.3.0 or later) sets 'person' when the answer came from a click; without it an allow wider than 'once' counts as 'once' (security review 3). Ignored for other kinds. */
  actor?: "person" | null;
  /** The human's decision. */
  decision: "allow" | "deny";
  /** 1.61.0 (browserPersonApprovals): a browser host 0.4.0 or later sets 'window' when the person confirmed this answer in the browser's own native window (not a page click). With actor 'person' it is what lets a local browser allow a personOnly security ask (blocked, or reason set) of a session it owns, hosts or asked (a subagent's by its parents); the allow applies once (a script grant keeps its scope). Without it, from a browser before 0.4.0, from a remote browser, for another session or for any other personOnly request (delegation_set, a mode raise, a schedule, tmux.adopt, an external CLI's, a Jarvis-routed one) the allow is refused with jarvis_person_only and details.reason browser_unconfirmed, browser_legacy, browser_remote, browser_not_owner or browser_not_allowed (RequestRefusal.reason). Ignored for other kinds. */
  personConfirm?: "window" | null;
  /** Why the human refused; quoted back to the model as the tool's refusal so the next turn can answer it (M15b §1). */
  reason?: string;
  /** How long the decision applies. */
  scope?: "once" | "session" | "project" | "always" | "site" | "task";
}

/** `approval.respond` params. Answer a pending approval and unblock the turn. */
export interface ApprovalRespondParams {
  /** M90 (jarvisProposals): which of the card's ApprovalProposal.actions was pressed when it is not plain confirm/decline: 'later' (with decision 'deny'), 'open_window' / 'open_remote' (with decision 'allow', person only). Refused (invalid_params) on a request without a proposal or for an action the card does not offer. */
  action?: "confirm" | "decline" | "later" | "open_window" | "open_remote" | null;
  /** A browser host (clientKind 'browser', clientVersion 0.3.0 or later) must set 'person' (a click) to allow with a scope wider than 'once' (security review 3); ignored for other kinds. 1.61.0: with personConfirm 'window', part of what lets a browser 0.4.0+ allow a personOnly security ask (see personConfirm). */
  actor?: "person" | null;
  /** M90 (jarvisProposals), a proposal with a picker, decision 'allow': the rows to apply (0-based indexes into ApprovalProposal.options, at least one). Left out: the rows picked when the card opened. Refused (invalid_params) on a request without a picker, with a deny, or out of range. */
  choices?: number[] | null;
  /** allow runs the tool, deny ends the turn. */
  decision: "allow" | "deny";
  /** 1.56.0, with reauth: when the grant ends (UTC ISO). It may only shorten the proposal; a remote grant ends within 24 h whatever is given (default: 24 h, or the proposal's expiry when sooner). */
  grantExpiresAt?: string | null;
  /** 1.61.0 (browserPersonApprovals): as ApprovalAnswer.personConfirm — 'window' when the person confirmed in the browser's own native window. With actor 'person', a local browser 0.4.0+ may allow a personOnly security ask of its own session (once); else refused with jarvis_person_only, details.reason browser_*. */
  personConfirm?: "window" | null;
  /** Why the human refused; quoted back to the model as the tool's refusal so the next turn can answer it (M15b §1). */
  reason?: string;
  /** 1.56.0: the remote sign-in password again, to allow Jarvis's delegation_set proposal from a remote web login while settings jarvis.delegation.remoteGrant is on (session or project scope, no guarded classes, at most 24 h). Checked like a sign-in and counted with its failures; never stored, logged or echoed. Ignored on every other answer. */
  reauth?: string | null;
  /** M90 (jarvisPrecedents): 'Remember this for similar requests' — the person's answer also becomes a decision record (jarvis.decisions.list) Jarvis may cite for the same request later. Independent of scope (which stores an allow rule). */
  remember?: {
    /** UTC ISO expiry, at most 180 days ahead; null: 30 days (or never with never). */
    expiresAt?: string | null;
    /** No expiry, chosen explicitly by the person. */
    never?: boolean;
    /** session (this session), project (this project) or global (everywhere). */
    scope?: "session" | "project" | "global";
  } | null;
  /** Request being answered. */
  requestId: string;
  /** How long the decision applies. From a remote web login (and a connector) an allow never stores a rule (1.55.0): 'project', 'always' and 'site' are applied as 'session'; the result's scope and approval.resolved say what applied. */
  scope?: "once" | "session" | "project" | "always" | "site" | "task";
}

/** `approval.respond` result. */
export interface ApprovalRespondResult {
  /** True when the call succeeded. */
  ok?: boolean;
  /** As QuestionRespondResult.rememberRefused (hotfix 0.2.113). */
  rememberRefused?: {
    /** Why the remember alone was skipped: 'jarvis_off' (Jarvis mode is not running), 'not_shared' (the session is not shared with Jarvis), 'invalid_params' (the request is never remembered) or 'jarvis_person_only' (the caller may not make this record). */
    code: string;
    /** Why no decision record was made, for the person. */
    reason: string;
  } | null;
  /** The scope that applies to this answer (as ApprovalResolvedNotification.scope); null for a deny or when the request had already been answered. */
  scope?: "once" | "session" | "project" | "always" | "site" | "task" | null;
}

/** `audio.capabilities` params. Report what voice input and output can do on this machine. */
export type AudioCapabilitiesParams = Record<string, unknown>;

/** `audio.capabilities` result. */
export interface AudioCapabilitiesResult {
  /** True when replies are spoken without being asked. */
  autoSpeak?: boolean;
  /** True when the daemon can play audio itself. */
  play?: boolean;
  /** Audio players found on PATH. */
  players?: string[];
  /** Per-capability explanation of why it is off. */
  reasons?: Record<string, string>;
  /** True when the microphone can be recorded. */
  record?: boolean;
  /** Recorders found on PATH. */
  recorders?: string[];
  /** Transcription backend in use, or null when there is none. */
  stt?: string | null;
  /** The engine actually in use, or null when none is pinned or it is missing. */
  sttEffective?: string | null;
  /** 'auto' (the engine detects, or the reply language decides) or the BCP-47 tag audio.stt.language forces. */
  sttLanguage?: string;
  /** Which rung decided it: setting | reply | detect. 'detect' means the engine works it out itself and nothing had to choose. */
  sttLanguageSource?: string;
  /** True when audio.stt.provider names an engine. False means unset, which means voice input is off: there is no fallback chain. */
  sttPinned?: boolean;
  /** Every usable transcription backend, preferred first. */
  sttProviders?: string[];
  /** True when speech synthesis is available. */
  tts?: boolean;
  /** The speech engine actually in use, or null. */
  ttsEffective?: string | null;
  /** True when audio.tts.provider names an engine. */
  ttsPinned?: boolean;
  /** Speech backend in use. */
  ttsProvider?: string | null;
  /** Every usable speech backend, preferred first. */
  ttsProviders?: string[];
  /** Configured voice, when one is set. */
  voice?: string | null;
}

/** `audio.install` params. Install a local voice engine (or one of its voices) and re-run detection. */
export interface AudioInstallParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Engine id from the setup catalog: faster-whisper (or local-whisper), piper, edge-tts. A system package (espeak-ng, say, powershell) answers ok=false with a hint instead. */
  engine: string;
  /** Install one of the engine's voices rather than the engine itself, e.g. piper's ko_KR-kss-medium. Same staged progress; installing a voice does not select it. */
  voice?: string | null;
  /** When true, download first-run assets only — Supertonic's ONNX models — with staged progress, without reinstalling the package. */
  warmup?: boolean;
}

/** `audio.install` result. */
export interface AudioInstallResult {
  /** Engine that was attempted, after id normalisation. */
  engine: string;
  /** What to do instead, when ok is false: the platform's own install command for a system package, or why the attempt could not run. */
  hint?: string | null;
  /** Tail of the installer's combined output, newest last; may be empty. */
  log?: string;
  /** True when the engine is installed and now detected. */
  ok: boolean;
  /** The voice that was installed, when the request named one. */
  voice?: string | null;
}

/** `audio.record.start` params. Start recording the microphone. */
export interface AudioRecordStartParams {
  /** Session the recording belongs to. */
  sessionId?: string | null;
}

/** `audio.record.start` result. */
export interface AudioRecordStartResult {
  /** Media type of the recording. */
  mime?: string;
  /** Wav file being written, or the finished recording. */
  path: string;
  /** Backend that transcribed it. */
  provider?: string | null;
  /** True while capture is still running. */
  recording: boolean;
  /** Transcript, when 'stop' was asked to transcribe. */
  text?: string | null;
}

/** `audio.record.stop` params. Stop the recording and return the wav it wrote. */
export interface AudioRecordStopParams {
  /** Session that is recording. */
  sessionId?: string | null;
  /** Also transcribe the recording and return its text. */
  transcribe?: boolean;
}

/** `audio.record.stop` result. */
export interface AudioRecordStopResult {
  /** Media type of the recording. */
  mime?: string;
  /** Wav file being written, or the finished recording. */
  path: string;
  /** Backend that transcribed it. */
  provider?: string | null;
  /** True while capture is still running. */
  recording: boolean;
  /** Transcript, when 'stop' was asked to transcribe. */
  text?: string | null;
}

/** `audio.speak` params. Synthesise speech, optionally playing it on the daemon's machine. */
export interface AudioSpeakParams {
  /** BCP-47 language for voice selection; defaults to the stt language setting. */
  language?: string | null;
  /** Play on the daemon's machine instead of returning only a path. */
  play?: boolean;
  /** Speech backend to use for this call only. When set, the pinned voice-out engine is not required — settings screens use this to preview before saving. */
  provider?: string | null;
  /** Session the audio belongs to. */
  sessionId?: string | null;
  /** What to say. */
  text: string;
  /** Voice id; defaults to the setting. */
  voice?: string | null;
}

/** `audio.speak` result. */
export interface AudioSpeakResult {
  /** Media type of that file. */
  mime: string;
  /** Audio file the speech was written to. */
  path: string;
  /** True when the daemon played it. */
  played?: boolean;
  /** Backend that synthesised it. */
  provider: string;
  /** Voice that was used. */
  voice?: string | null;
}

/** `audio.transcribe` params. Transcribe recorded audio to text. */
export interface AudioTranscribeParams {
  /** Base64 (or data-URI) audio. */
  data?: string | null;
  /** BCP-47 hint for the backend. */
  language?: string | null;
  /** Media type of the audio, e.g. audio/wav. */
  mime?: string | null;
  /** Audio file on the daemon's machine. From a remote web login, a browser or a connector (1.55.0): only a recording or an attachment of a session (a file under the daemon's audio or attachments folder, as audio.record.stop answers); any other path is outside_root. Inline data is not affected. */
  path?: string | null;
  /** Session the audio belongs to. */
  sessionId?: string | null;
}

/** `audio.transcribe` result. */
export interface AudioTranscribeResult {
  /** Backend that produced the transcript. */
  provider: string;
  /** What the backend heard. */
  text: string;
}

/** `audio.voices` params. List the voices one speech engine offers here. */
export interface AudioVoicesParams {
  /** Engine id, e.g. supertonic, piper, edge-tts. */
  engine: string;
  /** Filter a large catalogue to these BCP-47 tags; empty uses ko and en plus the session's reply language. Ignored by engines with few voices. */
  languages?: string[];
}

/** `audio.voices` result. */
export interface AudioVoicesResult {
  /** Installed voices first, then by language and id. */
  voices?: ({
    /** male / female, when known. */
    gender?: string | null;
    /** Voice id, as audio.tts.voices stores it. */
    id: string;
    /** False when choosing it downloads something first (piper voices). */
    installed?: boolean;
    /** Display name. */
    label: string;
    /** BCP-47 tag, or '*' for a voice that works in every language the engine supports (Supertonic's presets are '*': one multilingual model). */
    language?: string;
    /** True when a preview can be synthesised here and now. */
    sample?: boolean;
    /** Roughly what the download weighs, when it is one. */
    sizeBytes?: number | null;
  })[];
}

/** `browser.login.cancel` params. M90 §9.2: cancel the step; its view stops and the agent is told. People only. */
export interface BrowserLoginCancelParams {
  /** The hand-off id. */
  id: string;
  reason?: string | null;
}

/** `browser.login.cancel` result. */
export interface BrowserLoginCancelResult {
  filled?: string[] | null;
  id: string;
  state: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
  /** The browser still sees the login wall (after an answer). */
  wall?: boolean | null;
}

/** `browser.login.code` params. M90 §9.6.6 (V5): the one-time code the person typed into core's secure code field, for an 'otp' step; sent once to the browser as host.human.answer {type:'otp', code}. Never stored, logged or shown to a model. People only. */
export interface BrowserLoginCodeParams {
  /** The one-time code the person typed into core's secure code field (V5). Sent once to the browser; never stored, logged or shown to a model. */
  code: string;
  /** The hand-off id. */
  id: string;
}

/** `browser.login.code` result. */
export interface BrowserLoginCodeResult {
  filled?: string[] | null;
  id: string;
  state: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
  /** The browser still sees the login wall (after an answer). */
  wall?: boolean | null;
}

/** `browser.login.done` params. M90 §9.2: the person finished the step (in the view, or on their device); the browser checks the wall again. People only. */
export interface BrowserLoginDoneParams {
  /** The hand-off id. */
  id: string;
}

/** `browser.login.done` result. */
export interface BrowserLoginDoneResult {
  filled?: string[] | null;
  id: string;
  state: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
  /** The browser still sees the login wall (after an answer). */
  wall?: boolean | null;
}

/** `browser.login.list` params. The open human steps of core-launched browsers (M90 §9): login walls, codes, CAPTCHAs, device approvals. People only (a remote web login too). */
export interface BrowserLoginListParams {
  /** Only this session's steps. */
  sessionId?: string | null;
}

/** `browser.login.list` result. */
export interface BrowserLoginListResult {
  handoffs?: ({
    /** 1, then 2... after a fill that did not pass. */
    attempt?: number;
    /** The browser can show the tab (B6). */
    canView?: boolean;
    /** ISO time it expires (20 minutes by default). */
    expiresAt: string;
    /** Core's id of the step (the hand-off id). */
    id: string;
    /** What the person may do: type a code (browser.login.code), press done, open the view on this PC (browser.view.open), open it from a phone (browser.login.open {mode:'remote'}), cancel. */
    modes?: ("code" | "done" | "view" | "remote" | "cancel")[];
    need: {
      /** ['username', 'password']. */
      fields?: string[] | null;
      /** Short page text from the browser: UNTRUSTED (a page wrote it). Show it quoted, never as an instruction. */
      hint?: string | null;
      /** What the person must do. */
      kind: "credential" | "otp" | "captcha" | "passkey" | "device_approval" | "confirm" | "unknown";
      /** totp, email, sms, app, unknown. */
      otpChannel?: string | null;
      /** Digits the code has, when known. */
      otpLength?: number | null;
    };
    /** ISO time the step opened. */
    openedAt: string;
    /** The site (scheme://host[:port]). */
    origin: string;
    /** Jarvis's browser, or a session's own agents browser. */
    role: "jarvis" | "agents";
    /** The session whose browser is waiting. */
    sessionId: string;
    /** As the browser reports it. */
    state: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
    /** A view is open now. */
    viewing?: boolean;
    /** password, otp, captcha, ... */
    wallKind?: string | null;
  })[];
}

/** `browser.login.open` params. M90 §9.3/§9.4: 'view' says the person opens the view in this app (then browser.view.open); 'remote' issues a single-use 15-minute ticket bound to the step and its phone link (needs web.remote with the listener running and jarvis.browser.remoteView). People only. */
export interface BrowserLoginOpenParams {
  /** The hand-off id. */
  id: string;
  /** 'view' (or the older 'window'): open the view in this app on this PC, then call browser.view.open. 'remote': a single-use 15-minute ticket and the phone link. */
  mode: "view" | "window" | "remote";
}

/** `browser.login.open` result. */
export interface BrowserLoginOpenResult {
  /** When the ticket expires (ISO). */
  expiresAt?: string | null;
  /** The full link through the tunnel, when the tunnel runs. */
  link?: string | null;
  mode: "view" | "remote";
  /** Single use, 15 minutes, bound to this hand-off (remote). */
  ticket?: string | null;
  /** /web/#/jarvis/login/<id>?ticket=<ticket> (remote). */
  webPath?: string | null;
}

/** `browser.module.apparmor` params. Headless browser module (M90 §16.7): the AppArmor profile for the installed module (its template filled with the resolved versions folder; a symbolic link there is refused) and the root commands the PERSON runs. Core never runs them. A local person only. */
export type BrowserModuleApparmorParams = Record<string, unknown>;

/** `browser.module.apparmor` result. */
export interface BrowserModuleApparmorResult {
  /** The exact commands (text goes to the first one's stdin). Core never runs them: the CLI runs them with sudo after the person says yes, the desktop app with pkexec. */
  commands?: string[][];
  /** AppArmor restricts unprivileged user namespaces on this machine. */
  needed: boolean;
  /** Why no profile can be made. */
  reason?: string | null;
  /** SHA-256 of text. */
  sha256?: string | null;
  /** Where the person's root step writes it. */
  target: string;
  /** The filled profile: show it to the person before the step. */
  text?: string | null;
}

/** `browser.module.install` params. Headless browser module (M90 §16): install the newest module whose core range holds this core (or exactly version). The feed's ed25519 signature, its expiry and the archive's SHA-256 are checked first. Runs as a job: browser.module.progress events, the last one done or failed. Already installed: probes the sandbox again (after the AppArmor step). A local person only. */
export interface BrowserModuleInstallParams {
  /** With version: allow a version older than the installed one, or one rolled back after failed starts (the person's explicit choice). Without it such a version is refused (reason 'downgrade' or 'rejected'). */
  downgrade?: boolean;
  /** Exactly this version (from the feed or its history), if it fits this core. */
  version?: string | null;
}

/** `browser.module.install` result. */
export interface BrowserModuleInstallResult {
  /** browser.module.update: a newer compatible module exists. */
  available?: boolean | null;
  /** The installed version. */
  current?: string | null;
  /** The job, as in the events. */
  jobId?: string | null;
  /** Why nothing started or nothing is available. */
  reason?: string | null;
  /** A job runs; its browser.module.progress events follow. */
  started: boolean;
  /** The version the job installs. */
  version?: string | null;
}

/** `browser.module.status` params. Headless browser module (M90 §16, capability browserModule): what core installed under $SNOWPEA_HOME/browser, whether this core may launch it, and the latest version from the last feed read (no network). People only; a remote web login may read it. */
export type BrowserModuleStatusParams = Record<string, unknown>;

/** `browser.module.status` result. */
export interface BrowserModuleStatusResult {
  /** Linux with AppArmor restricting user namespaces: the person's one-time root step (browser.module.apparmor) would give the module its sandbox. */
  apparmorNeeded?: boolean;
  /** The installed module may be launched by this core (range, protocol, sandbox). */
  compatible: boolean;
  /** current.json; null when no module is installed. */
  installed?: {
    /** [core_min, core_max] of the module's feed entry. */
    coreRange?: string[] | null;
    /** When it was installed (ISO). */
    installedAt?: string | null;
    /** The executable core launches. */
    path?: string | null;
    /** Host roles the build serves ('jarvis', 'agents'); older builds: jarvis. */
    roles?: string[];
    /** What --version-json reported: 'userns' | 'setuid' | 'native' | 'none'. 'none' is not run (unless browser.module.allowNoSandbox); on Linux the AppArmor step fixes it. */
    sandbox?: string | null;
    /** SHA-256 of the archive installed. */
    sha256?: string | null;
    /** Module version, e.g. '154.0.8037.57-40'. */
    version: string;
  } | null;
  /** Running module processes (filled by the launcher). */
  instances?: ({
    /** Process id. */
    pid?: number | null;
    /** 'jarvis' or 'agents'. */
    role: string;
    /** Sessions it serves. */
    sessions?: number;
    /** What the launcher reports. */
    state: string;
  })[];
  /** From the last feed read (no network on status). */
  latest?: {
    /** When the feed was last read. */
    checkedAt?: string | null;
    /** Its core range holds the running core. */
    compatible: boolean;
    /** Archive size in bytes. */
    size?: number | null;
    /** The feed's newest module version for this machine. */
    version: string;
  } | null;
  /** A staged version: switched to when no module process runs, or at the next daemon start (after snowpea update). */
  pending?: string | null;
  /** The version kept for a rollback. */
  previous?: string | null;
  /** Why not: 'not_installed', 'core_range', 'protocol', 'missing' (the executable is gone), 'sandbox_none'. */
  reason?: string | null;
  /** This machine's module key, e.g. 'linux_x64'. */
  target: string;
}

/** `browser.module.uninstall` params. Headless browser module (M90 §16): delete the version folders core recorded and its records. Profiles are kept. Refused while a module process runs (browser_module_busy): stop it first. A local person only. */
export type BrowserModuleUninstallParams = Record<string, unknown>;

/** `browser.module.uninstall` result. */
export interface BrowserModuleUninstallResult {
  /** Version folders deleted (only the ones core recorded); profiles are kept. */
  removed?: string[];
}

/** `browser.module.update` params. Headless browser module (M90 §16): update to the newest compatible module (check: report only; forCore: stage it for a core not running yet). While a module process runs, the switch waits (pending_restart_of_browser). Not installed: not_found. A local person only. */
export interface BrowserModuleUpdateParams {
  /** Asked by plain snowpea update: nothing happens when browser.module.autoUpdate is false (reason 'auto_update_off'). */
  auto?: boolean;
  /** Only report whether an update is available. */
  check?: boolean;
  /** Stage the newest module that fits this core version instead of the running one (plain snowpea update, after the core upgrade). Never switches: the next daemon start does, when the new core runs. */
  forCore?: string | null;
}

/** `browser.module.update` result. */
export interface BrowserModuleUpdateResult {
  /** browser.module.update: a newer compatible module exists. */
  available?: boolean | null;
  /** The installed version. */
  current?: string | null;
  /** The job, as in the events. */
  jobId?: string | null;
  /** Why nothing started or nothing is available. */
  reason?: string | null;
  /** A job runs; its browser.module.progress events follow. */
  started: boolean;
  /** The version the job installs. */
  version?: string | null;
}

/** `browser.profile.clear` params. Clear a session's own browser profile (M90 §7.8.9, capability browserProfileClear): the profile of its key (the root session, or job-<id> for a routine run). The key's browser process is stopped first; the folder is deleted only once no process holds it (else busy, retried by core). A Jarvis worker's session is refused (use jarvis.browser.clearProfile). not_found for an unknown session. A local person only. */
export interface BrowserProfileClearParams {
  /** A session whose browser profile to clear (its root's; a routine's job). */
  sessionId: string;
}

/** `browser.profile.clear` result. */
export interface BrowserProfileClearResult {
  /** The profile key: a root session id, job-<id>, or 'jarvis'. */
  key: string;
  /** Why busy or pending. */
  reason?: string | null;
  /** 'cleared': the profile folder is gone (or there was none). 'busy': a browser still holds it (its process did not stop, or another process holds the profile lock); 'pending': the delete failed. Both are kept and retried by core until the folder goes. */
  state: "cleared" | "busy" | "pending";
}

/** `browser.view.ack` params. Acknowledge a frame of an open view (at most 2 are unacknowledged). */
export interface BrowserViewAckParams {
  seq: number;
  viewId: string;
}

/** `browser.view.ack` result. */
export interface BrowserViewAckResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `browser.view.close` params. Close an open view (the step stays open). */
export interface BrowserViewCloseParams {
  viewId: string;
}

/** `browser.view.close` result. */
export interface BrowserViewCloseResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `browser.view.input` params. Pointer, wheel, key and text input for an open view, from the connection that opened it only. Relayed, never logged or stored. */
export interface BrowserViewInputParams {
  events: ({
    button?: "left" | "middle" | "right" | "none" | null;
    clickCount?: number | null;
    code?: string | null;
    deltaX?: number | null;
    deltaY?: number | null;
    key?: string | null;
    kind: "pointer" | "wheel" | "key" | "text";
    modifiers?: number | null;
    /** Typed text; never logged or stored. */
    text?: string | null;
    /** pointer: down/up/move; key: down/up/press. */
    type?: "down" | "up" | "move" | "press" | null;
    /** In frame pixels. */
    x?: number | null;
    y?: number | null;
  })[];
  viewId: string;
}

/** `browser.view.input` result. */
export interface BrowserViewInputResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `browser.view.open` params. Open the view of a step's tab (B6). A local person needs no ticket; a remote web login needs the step's ticket and, through the tunnel, the terminal unlock (web.tunnel.unlock). Frames (browser.view.frame) go to this connection only and are never stored; another open replaces the view. */
export interface BrowserViewOpenParams {
  handoffId: string;
  maxWidth?: number | null;
  /** Required from a remote web login (browser.login.open {mode:'remote'}). */
  ticket?: string | null;
}

/** `browser.view.open` result. */
export interface BrowserViewOpenResult {
  height: number;
  /** Frames per second at most. */
  maxFps?: number;
  viewId: string;
  width: number;
}

/** `checkpoint.delete` params. Delete one checkpoint, or all checkpoints for a session. */
export interface CheckpointDeleteParams {
  /** Checkpoint to delete; omitted deletes the whole session set. */
  id?: string | null;
  /** Session whose checkpoints are deleted. */
  sessionId: string;
}

/** `checkpoint.delete` result. */
export interface CheckpointDeleteResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `checkpoint.diff` params. Show what restoring a checkpoint would change from the current workdir. */
export interface CheckpointDiffParams {
  /** Checkpoint id. */
  id: string;
  /** Optional subset of relative paths to diff. */
  paths?: string[] | null;
  /** Session whose checkpoint is inspected. */
  sessionId: string;
  /** True means restore to before this turn, considering this and all later turns in the session. */
  through?: boolean;
}

/** `checkpoint.diff` result. */
export interface CheckpointDiffResult {
  /** Per-file diffs. */
  files?: ({
    /** True when no text patch can be shown. */
    binary?: boolean;
    /** True when current disk content differs from the last recorded afterSha. */
    changedSince?: boolean;
    /** Unified diff from current disk content to the before-state. */
    patch: string;
    /** Relative file path. */
    path: string;
    /** False when restore cannot apply this file. */
    restorable?: boolean;
  })[];
}

/** `checkpoint.list` params. List restore checkpoints for a session, newest first. */
export interface CheckpointListParams {
  /** Session whose checkpoints are listed. */
  sessionId: string;
}

/** `checkpoint.list` result. */
export interface CheckpointListResult {
  /** Checkpoints, newest first. */
  checkpoints?: ({
    /** UTC ISO-8601 timestamp. */
    createdAt: string;
    /** Files in the manifest. */
    files?: ({
      /** Content-addressed blob sha after the turn, null for deleted files. */
      afterSha?: string | null;
      /** Content-addressed blob sha before the turn, null for created files. */
      beforeSha?: string | null;
      /** Path relative to the session workdir. */
      path: string;
      /** False when the daemon cannot safely restore this file. */
      restorable?: boolean;
      /** Size in bytes of the saved before-state. */
      size?: number;
      /** Why bytes were not captured, null when captured. */
      skipped?: "too_large" | "excluded" | "unreadable" | null;
      /** 'tool' or 'shell'. */
      source: "tool" | "shell";
      /** How the turn changed the file. */
      status: "modified" | "created" | "deleted";
    })[];
    /** Checkpoint id. */
    id: string;
    /** 'turn' for agent work, 'restore' for undoable restore. */
    kind: "turn" | "restore";
    /** Prompt text, truncated to 200 chars. */
    prompt?: string;
    /** Session this checkpoint belongs to. */
    sessionId: string;
    /** Turn id this checkpoint belongs to, when different clients need it. */
    turnId?: string | null;
    /** Workdir the paths are relative to. */
    workdir: string;
  })[];
}

/** `checkpoint.restore` params. Restore files to their before-turn state, optionally through later turns. */
export interface CheckpointRestoreParams {
  /** Report what would happen without writing files. */
  dryRun?: boolean;
  /** Restore even when a file changed since capture. */
  force?: boolean;
  /** Checkpoint id. */
  id: string;
  /** Optional subset of relative paths to diff. */
  paths?: string[] | null;
  /** Session whose checkpoint is inspected. */
  sessionId: string;
  /** True means restore to before this turn, considering this and all later turns in the session. */
  through?: boolean;
}

/** `checkpoint.restore` result. */
export interface CheckpointRestoreResult {
  /** Restore checkpoint id, null for dry-run or no writes. */
  checkpointId?: string | null;
  /** Paths restored. */
  restored?: string[];
  /** Paths that were not restored and why. */
  skipped?: ({
    /** Relative file path. */
    path: string;
    /** Why the file was not restored. */
    reason: "changed_since" | "not_restorable" | "missing_blob" | "excluded";
  })[];
}

/** `command.list` params. List the slash commands available to a session. */
export interface CommandListParams {
  /** Scope the listing to one session; omit for the global set. */
  sessionId?: string | null;
}

/** `command.list` result. */
export interface CommandListResult {
  /** Available slash commands. */
  commands?: ({
    /** JSON Schema for the argument string. */
    argsSchema?: Record<string, unknown>;
    /** The layout it was written for (1.52.0): snowpea, claude (Claude Code format) or codex (Codex format). */
    format?: "snowpea" | "claude" | "codex";
    /** Command name without the leading slash. */
    name: string;
    /** Where the command came from. */
    source?: string;
    /** One-line description shown in /help. */
    summary: string;
  })[];
}

/** `command.run` params. Run a slash command; the only execution path for them. */
export interface CommandRunParams {
  /** Browser marker (security review 3): a browser 0.3.0+ must send 'person' to run a command that persists a marker-required setting (commands/persists.py); ignored for other kinds. */
  actor?: "person" | null;
  /** Raw argument string, as typed after the name. */
  args?: string;
  /** Command name without the leading slash. */
  name: string;
  /** Session to run the command in. */
  sessionId: string;
  /** 1.55.0: while a turn runs, a command of kind 'turn' waits like a prompt (turn.queued); 'steer' cannot fold a command into the running request, so it queues too. An 'instant' command runs beside the turn (command.result). */
  whenBusy?: "queue" | "steer" | null;
}

/** `command.run` result. */
export interface CommandRunResult {
  /** 1.55.0: true when the slash command ran beside the running turn (an instant command); absent otherwise. */
  besideTurn?: boolean | null;
  /** Id of the started turn; turn.done carries it back. Since 1.55.0, for an instant slash command sent while a turn runs, the command's id ('c-…'): no turn starts and command.result carries it back instead (besideTurn true). */
  turnId: string;
}

/** `extension.configure` params. Save a plugin's config (validated by its configSchema) and reload it (1.49.0). */
export interface ExtensionConfigureParams {
  /** New config; checked against configSchema, saved, then the plugin reloads. */
  config: Record<string, unknown>;
  /** Plugin name. */
  name: string;
}

/** `extension.configure` result. */
export interface ExtensionConfigureResult {
  /** The plugin now. */
  extension: {
    /** Its current config. */
    config?: Record<string, unknown>;
    /** JSON Schema of its config, for a settings form. */
    configSchema?: Record<string, unknown> | null;
    /** From plugin.json. */
    description?: string;
    /** Registrations it holds (tools, sections, …). */
    effects?: number;
    /** settings.extensions.<name>.enabled. */
    enabled?: boolean;
    /** Why it is not loaded, when it failed. */
    error?: string | null;
    /** Plugin name. */
    name: string;
    /** Its folder. */
    path: string;
    /** What happened when it was last loaded. */
    state: "loaded" | "unloaded" | "disabled" | "error" | "incompatible";
    /** From plugin.json. */
    version?: string;
  };
}

/** `extension.disable` params. Unload and disable; everything it registered goes (1.49.0). */
export interface ExtensionDisableParams {
  /** Plugin name. */
  name: string;
}

/** `extension.disable` result. */
export interface ExtensionDisableResult {
  /** The plugin now. */
  extension: {
    /** Its current config. */
    config?: Record<string, unknown>;
    /** JSON Schema of its config, for a settings form. */
    configSchema?: Record<string, unknown> | null;
    /** From plugin.json. */
    description?: string;
    /** Registrations it holds (tools, sections, …). */
    effects?: number;
    /** settings.extensions.<name>.enabled. */
    enabled?: boolean;
    /** Why it is not loaded, when it failed. */
    error?: string | null;
    /** Plugin name. */
    name: string;
    /** Its folder. */
    path: string;
    /** What happened when it was last loaded. */
    state: "loaded" | "unloaded" | "disabled" | "error" | "incompatible";
    /** From plugin.json. */
    version?: string;
  };
}

/** `extension.enable` params. Enable and load (1.49.0). */
export interface ExtensionEnableParams {
  /** Plugin name. */
  name: string;
}

/** `extension.enable` result. */
export interface ExtensionEnableResult {
  /** The plugin now. */
  extension: {
    /** Its current config. */
    config?: Record<string, unknown>;
    /** JSON Schema of its config, for a settings form. */
    configSchema?: Record<string, unknown> | null;
    /** From plugin.json. */
    description?: string;
    /** Registrations it holds (tools, sections, …). */
    effects?: number;
    /** settings.extensions.<name>.enabled. */
    enabled?: boolean;
    /** Why it is not loaded, when it failed. */
    error?: string | null;
    /** Plugin name. */
    name: string;
    /** Its folder. */
    path: string;
    /** What happened when it was last loaded. */
    state: "loaded" | "unloaded" | "disabled" | "error" | "incompatible";
    /** From plugin.json. */
    version?: string;
  };
}

/** `extension.list` params. Extensions found in $SNOWPEA_HOME/extensions, rescanned on each call (1.49.0, capability 'extensions'). */
export type ExtensionListParams = Record<string, unknown>;

/** `extension.list` result. */
export interface ExtensionListResult {
  /** Installed plugins. */
  extensions?: ({
    /** Its current config. */
    config?: Record<string, unknown>;
    /** JSON Schema of its config, for a settings form. */
    configSchema?: Record<string, unknown> | null;
    /** From plugin.json. */
    description?: string;
    /** Registrations it holds (tools, sections, …). */
    effects?: number;
    /** settings.extensions.<name>.enabled. */
    enabled?: boolean;
    /** Why it is not loaded, when it failed. */
    error?: string | null;
    /** Plugin name. */
    name: string;
    /** Its folder. */
    path: string;
    /** What happened when it was last loaded. */
    state: "loaded" | "unloaded" | "disabled" | "error" | "incompatible";
    /** From plugin.json. */
    version?: string;
  })[];
}

/** `extension.reload` params. Unload and load again, picking up edits (1.49.0). */
export interface ExtensionReloadParams {
  /** Plugin name. */
  name: string;
}

/** `extension.reload` result. */
export interface ExtensionReloadResult {
  /** The plugin now. */
  extension: {
    /** Its current config. */
    config?: Record<string, unknown>;
    /** JSON Schema of its config, for a settings form. */
    configSchema?: Record<string, unknown> | null;
    /** From plugin.json. */
    description?: string;
    /** Registrations it holds (tools, sections, …). */
    effects?: number;
    /** settings.extensions.<name>.enabled. */
    enabled?: boolean;
    /** Why it is not loaded, when it failed. */
    error?: string | null;
    /** Plugin name. */
    name: string;
    /** Its folder. */
    path: string;
    /** What happened when it was last loaded. */
    state: "loaded" | "unloaded" | "disabled" | "error" | "incompatible";
    /** From plugin.json. */
    version?: string;
  };
}

/** `external.clis` params. External sessions (1.53.0, WP5): Claude Code, Codex, agy and Cursor agent on the daemon host: installed, version, path, what works, problems. */
export interface ExternalClisParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
}

/** `external.clis` result. */
export interface ExternalClisResult {
  /** All four, in a fixed order. */
  clis?: ({
    /** agy only: what the CLI's own settings say, which snowpea cannot change per session — asks (prompts are bridged) or auto (it runs without asking; edit work then needs mode 'unrestricted', confirmed by the person). Null for the others. */
    approvalPolicy?: "asks" | "auto" | null;
    /** What works with this version; null when not installed. */
    capabilities?: {
      /** bridged: the CLI's permission prompts become snowpea approvals; degraded: edits are auto-allowed and everything else is blocked (Cursor). */
      approvals: "bridged" | "degraded";
      /** A session open in another terminal can be followed live (else on refresh). */
      liveView: boolean;
      /** Modes it offers. agy has no 'readonly' (its plan mode still writes files); cursor offers readonly (its default), default (edits and sandboxed shell with no prompt: approvals 'degraded') and unrestricted. */
      modes?: ("default" | "readonly" | "unrestricted")[];
      /** external.send during a running turn adds the text to that turn (Codex turn/steer) instead of answering session_busy; the same turnId comes back. */
      steer?: boolean;
      /** Replies stream as message.delta while the CLI writes. */
      streaming: boolean;
      /** external.create {transport: 'tmux'} works: Claude Code only, on Linux/macOS with tmux installed (beta). */
      tmux?: boolean;
    } | null;
    /** jarvis.external.clis.<id>.defaultMode: the mode a new or continued session gets unless one is chosen ('readonly' for cursor). Set only by the person; never 'unrestricted' (that mode comes only from an explicit mode in the person's request). */
    defaultMode?: "default" | "readonly" | "unrestricted";
    /** 1.67.0 (externalModelSwitch): the entry of models the CLI uses when none is chosen, when it says (Codex); null when unknown. */
    defaultModel?: string | null;
    /** The native mode id a new or continued session gets unless one is chosen (defaultMode's mode; never a personOnly one). */
    defaultNativeMode?: string;
    /** jarvis.external.clis.<id>.enabled. */
    enabled?: boolean;
    /** claude, codex, agy or cursor. */
    id: "claude" | "codex" | "agy" | "cursor";
    /** An executable was found (jarvis.external.clis.<id>.path or PATH). */
    installed: boolean;
    /** Model ids external.create {model} accepts, as the CLI lists them without spending tokens. Filled in the background: empty until the CLI answered (then external.clis.changed goes out); empty when it cannot list them. */
    models?: string[];
    /** True once the CLI answered the model listing (models may still be empty: it lists none); false while it has not answered yet, or the CLI is not usable. */
    modelsLoaded?: boolean;
    /** Modes this CLI offers, also when it is not installed (as capabilities.modes): claude and codex all three, agy default|unrestricted, cursor all three. */
    modes?: ("default" | "readonly" | "unrestricted")[];
    /** The CLI's own modes (1.56.0), in the CLI's order: what its installed version offers (discovery decides; a mode its version lacks is not listed). Before discovery or when not installed, the modes every supported version has. */
    nativeModes?: ({
      /** bridged: what it still asks becomes a snowpea approval; none: nothing is. */
      approvals: "bridged" | "none";
      /** Does the CLI stop and ask the person: always (whenever a permission is needed), sometimes (it proceeds alone and asks when unsure), never. */
      asks: "always" | "sometimes" | "never";
      /** The CLI's own id: claude default|acceptEdits|plan|auto|dontAsk|bypassPermissions; codex untrusted|read-only|default|full-access; agy default|accept-edits|auto|plan|dangerously-skip-permissions; cursor ask|plan|agent|yolo. */
      id: string;
      /** The CLI's own name for it, short, not translated. */
      label: string;
      /** What an old client sees in 'mode' for a session in this mode. */
      legacy: "default" | "readonly" | "unrestricted";
      /** Only a person may choose it, with the same gate and ledger entry as 'unrestricted' (a remote web login may not); Jarvis may only ask the person. */
      personOnly: boolean;
      /** How a session in the person's tmux pane (externalTmux) is switched to it: slash (the CLI's slash command), keys (its mode key, Shift+Tab, until the pane shows it), picker (a slash command that opens a list, navigated entry by entry); null: not from snowpea there (grey it out). */
      terminal?: "slash" | "keys" | "picker" | null;
      /** What it may write without asking first or after the person allowed it: none, plan (only its plan or notes file), workspace (the project), anywhere. */
      writes: "none" | "plan" | "workspace" | "anywhere";
    })[];
    /** Absolute executable path pinned at discovery. */
    path?: string | null;
    /** The resolved real path of a jarvis.external.clis.<id>.path override the person has not confirmed yet: it is not run (not even --version) and the CLI shows as not installed until external.clis.confirmPath {cli, path: pendingPath}. Null when there is no override or it is confirmed. */
    pendingPath?: string | null;
    /** Why something does not work, e.g. 'not logged in', 'unsupported version 0.9'. */
    problems?: string[];
    /** Display name, e.g. 'Claude Code'. */
    title: string;
    /** Its --version, when it answered. */
    version?: string | null;
  })[];
}

/** `external.clis.confirmPath` params. External sessions (security review H2): the person confirms the resolved path of a jarvis.external.clis.<cli>.path override (ExternalCliInfo.pendingPath) so snowpea may run it; person's local connection only (jarvis_person_only). */
export interface ExternalClisConfirmPathParams {
  /** Which CLI. */
  cli: "claude" | "codex" | "agy" | "cursor";
  /** The resolved path the person saw (ExternalCliInfo.pendingPath); it must still be what jarvis.external.clis.<cli>.path resolves to, else invalid_params. */
  path: string;
}

/** `external.clis.confirmPath` result. */
export interface ExternalClisConfirmPathResult {
  /** All four, in a fixed order. */
  clis?: ({
    /** agy only: what the CLI's own settings say, which snowpea cannot change per session — asks (prompts are bridged) or auto (it runs without asking; edit work then needs mode 'unrestricted', confirmed by the person). Null for the others. */
    approvalPolicy?: "asks" | "auto" | null;
    /** What works with this version; null when not installed. */
    capabilities?: {
      /** bridged: the CLI's permission prompts become snowpea approvals; degraded: edits are auto-allowed and everything else is blocked (Cursor). */
      approvals: "bridged" | "degraded";
      /** A session open in another terminal can be followed live (else on refresh). */
      liveView: boolean;
      /** Modes it offers. agy has no 'readonly' (its plan mode still writes files); cursor offers readonly (its default), default (edits and sandboxed shell with no prompt: approvals 'degraded') and unrestricted. */
      modes?: ("default" | "readonly" | "unrestricted")[];
      /** external.send during a running turn adds the text to that turn (Codex turn/steer) instead of answering session_busy; the same turnId comes back. */
      steer?: boolean;
      /** Replies stream as message.delta while the CLI writes. */
      streaming: boolean;
      /** external.create {transport: 'tmux'} works: Claude Code only, on Linux/macOS with tmux installed (beta). */
      tmux?: boolean;
    } | null;
    /** jarvis.external.clis.<id>.defaultMode: the mode a new or continued session gets unless one is chosen ('readonly' for cursor). Set only by the person; never 'unrestricted' (that mode comes only from an explicit mode in the person's request). */
    defaultMode?: "default" | "readonly" | "unrestricted";
    /** 1.67.0 (externalModelSwitch): the entry of models the CLI uses when none is chosen, when it says (Codex); null when unknown. */
    defaultModel?: string | null;
    /** The native mode id a new or continued session gets unless one is chosen (defaultMode's mode; never a personOnly one). */
    defaultNativeMode?: string;
    /** jarvis.external.clis.<id>.enabled. */
    enabled?: boolean;
    /** claude, codex, agy or cursor. */
    id: "claude" | "codex" | "agy" | "cursor";
    /** An executable was found (jarvis.external.clis.<id>.path or PATH). */
    installed: boolean;
    /** Model ids external.create {model} accepts, as the CLI lists them without spending tokens. Filled in the background: empty until the CLI answered (then external.clis.changed goes out); empty when it cannot list them. */
    models?: string[];
    /** True once the CLI answered the model listing (models may still be empty: it lists none); false while it has not answered yet, or the CLI is not usable. */
    modelsLoaded?: boolean;
    /** Modes this CLI offers, also when it is not installed (as capabilities.modes): claude and codex all three, agy default|unrestricted, cursor all three. */
    modes?: ("default" | "readonly" | "unrestricted")[];
    /** The CLI's own modes (1.56.0), in the CLI's order: what its installed version offers (discovery decides; a mode its version lacks is not listed). Before discovery or when not installed, the modes every supported version has. */
    nativeModes?: ({
      /** bridged: what it still asks becomes a snowpea approval; none: nothing is. */
      approvals: "bridged" | "none";
      /** Does the CLI stop and ask the person: always (whenever a permission is needed), sometimes (it proceeds alone and asks when unsure), never. */
      asks: "always" | "sometimes" | "never";
      /** The CLI's own id: claude default|acceptEdits|plan|auto|dontAsk|bypassPermissions; codex untrusted|read-only|default|full-access; agy default|accept-edits|auto|plan|dangerously-skip-permissions; cursor ask|plan|agent|yolo. */
      id: string;
      /** The CLI's own name for it, short, not translated. */
      label: string;
      /** What an old client sees in 'mode' for a session in this mode. */
      legacy: "default" | "readonly" | "unrestricted";
      /** Only a person may choose it, with the same gate and ledger entry as 'unrestricted' (a remote web login may not); Jarvis may only ask the person. */
      personOnly: boolean;
      /** How a session in the person's tmux pane (externalTmux) is switched to it: slash (the CLI's slash command), keys (its mode key, Shift+Tab, until the pane shows it), picker (a slash command that opens a list, navigated entry by entry); null: not from snowpea there (grey it out). */
      terminal?: "slash" | "keys" | "picker" | null;
      /** What it may write without asking first or after the person allowed it: none, plan (only its plan or notes file), workspace (the project), anywhere. */
      writes: "none" | "plan" | "workspace" | "anywhere";
    })[];
    /** Absolute executable path pinned at discovery. */
    path?: string | null;
    /** The resolved real path of a jarvis.external.clis.<id>.path override the person has not confirmed yet: it is not run (not even --version) and the CLI shows as not installed until external.clis.confirmPath {cli, path: pendingPath}. Null when there is no override or it is confirmed. */
    pendingPath?: string | null;
    /** Why something does not work, e.g. 'not logged in', 'unsupported version 0.9'. */
    problems?: string[];
    /** Display name, e.g. 'Claude Code'. */
    title: string;
    /** Its --version, when it answered. */
    version?: string | null;
  })[];
}

/** `external.close` params. External sessions (1.53.0, WP5): stop the process snowpea runs for it and unsubscribe; the CLI's own transcript stays. A screen that only goes away calls external.unwatch instead. */
export interface ExternalCloseParams {
  /** The external session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.close` result. */
export interface ExternalCloseResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `external.create` params. External sessions (1.53.0, WP6): start a new session of a CLI in a registered project root and open it; the calling connection is subscribed to its external.event stream as with external.open. */
export interface ExternalCreateParams {
  /** Which CLI. */
  cli: "claude" | "codex" | "agy" | "cursor";
  /** 1.73.0: the person confirmed the dangerous options; human connections only, refused from Jarvis or any tool. */
  confirmDangerous?: boolean;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** default, readonly or unrestricted; omitted uses the CLI's defaultMode. 'unrestricted' only from a human connection (else jarvis_person_only); Jarvis asks the person through a person-only confirmation instead. */
  mode?: "default" | "readonly" | "unrestricted" | null;
  /** Model id for the CLI; validated, never a flag. */
  model?: string | null;
  /** As ExternalOpenParams.nativeMode (1.56.0): wins over mode. */
  nativeMode?: string | null;
  /** 1.73.0 (externalPty, transport 'pty'): permission option ids from terminal.profiles for this CLI. Dangerous ones need confirmDangerous. */
  options?: string[];
  /** A registered project root; anything else is refused. */
  project: string;
  /** pty (1.73.0, externalPty): a real terminal session; see ExternalOpenParams. structured (default): the daemon runs it over the CLI's own protocol (host 'snowpea'; the only transport Jarvis-managed sessions use). tmux: in a new tmux pane (host 'tmux'), only once spike S5 confirms it and the host has tmux; else external_unavailable. */
  transport?: "structured" | "tmux" | "pty";
  /** As ExternalOpenParams.trust (untrusted_project). */
  trust?: boolean;
}

/** `external.create` result. */
export interface ExternalCreateResult {
  /** The new session (already opened). */
  session: {
    /** How its permission prompts are answered right now. */
    approvals?: "bridged" | "person" | "degraded" | "none";
    /** external.send is accepted now: host none, snowpea, or tmux (pane running). */
    canSend?: boolean;
    /** 'tmux' when snowpea can type into the person's terminal (external.send, external.interrupt, external.setMode through the tmux bridge); null otherwise. */
    controllable?: "tmux" | null;
    /** False when snowpea cannot gate what it does: mode 'unrestricted', cursor outside 'readonly', agy with approvalPolicy 'auto'. Clients warn; Jarvis's guarded-class rules do not apply inside it. */
    controlled?: boolean;
    /** Working directory the CLI recorded. */
    cwd: string;
    /** Where its live process is: none (snowpea can continue it), terminal (view only until that process exits), tmux (view, input into the same pane) or snowpea. */
    host?: "none" | "terminal" | "tmux" | "snowpea";
    /** As SessionSummary.jarvisLocked (project_hidden only). */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch, keyed by its ref (1.56.0, capability jarvisSessionSwitch): as SessionSummary.jarvisOn; false by default. */
    jarvisOn?: boolean | null;
    /** How snowpea runs it (host 'snowpea' or 'tmux'); null when it runs elsewhere. */
    mode?: "default" | "readonly" | "unrestricted" | null;
    /** Model it last used, when recorded. Since 1.67.0 (externalModelSwitch) the model chosen with external.create {model} or external.setModel wins: what its next turn uses (null after setModel {model: null}: the CLI's default). */
    model?: string | null;
    /** The CLI's own mode it runs in (1.56.0, an ExternalNativeMode id of its CLI); 'mode' is that mode's legacy bucket. Null when it runs elsewhere. */
    nativeMode?: string | null;
    /** Last message, one line. */
    preview?: string;
    /** Registered project root containing cwd; null when none. */
    project?: string | null;
    /** Which CLI and its session id. */
    ref: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    };
    /** Whether the security lists can reach what it runs (1.54.0): null while both lists are empty; false when snowpea cannot see its calls (mode unrestricted or otherwise uncontrolled, prompts answered in a tmux pane, running in another terminal), so a UI can warn that blocked commands and protected folders do not apply inside it. */
    securityListsApply?: boolean | null;
    /** idle, running or error. */
    status: "idle" | "running" | "error";
    /** The person's tmux pane snowpea drives this session through (1.56.0, externalTmux), host 'tmux'; null otherwise. A terminal that is not tmux stays host 'terminal', view only. */
    terminal?: {
      /** tmux: a pane of the person's tmux. pty (1.73.0, externalPty): a terminal session snowpea runs itself (terminalId); pane, session and window are then empty. */
      kind: "tmux" | "pty";
      /** confirmed: the pane shows nativeMode; unconfirmed: snowpea switched it but the pane did not show the new mode; unknown: the pane shows no mode snowpea recognises (mode and nativeMode are then null). */
      modeState?: "confirmed" | "unconfirmed" | "unknown";
      /** tmux pane id, e.g. '%12' (kind tmux). */
      pane?: string;
      /** A permission prompt waiting in the pane, or null. */
      prompt?: {
        /** true: snowpea read it with the CLI's own pattern and asked it as an approval (ApprovalRequest.externalTerminal); false: something waits in the terminal that snowpea does not recognise — nothing is answered for it, the person answers there (external.terminalSnapshot shows the pane). */
        recognised: boolean;
        /** The prompt as shown (recognised only): plain, clipped, untrusted text. */
        text?: string | null;
      } | null;
      /** tmux session name (kind tmux). */
      session?: string;
      /** kind pty: its status. */
      status?: {
        /** Why it is blocked (permission, question, auth). */
        kind?: "permission" | "question" | "auth" | null;
        /** A person has looked since the last done (done/blocked rows). */
        seen?: boolean;
        /** osc (7501), screen (rules or a visible blocker), hook, rules. */
        source?: "osc" | "screen" | "hook" | "rules" | "none";
        /** What the program in the terminal is doing. */
        state: "idle" | "working" | "done" | "blocked" | "error";
        /** Set on entering blocked or error. */
        stuck?: boolean;
        /** Incremented when the root record leaves working. */
        turn?: number;
      } | null;
      /** kind pty: the terminal's id. */
      terminalId?: string | null;
      /** tmux window index (kind tmux). */
      window?: string;
    } | null;
    /** Title the CLI keeps, or the first prompt. */
    title?: string | null;
    /** With host 'tmux': where. */
    tmux?: {
      /** tmux pane id, e.g. '%3'. */
      pane: string;
      /** tmux session name. */
      session: string;
    } | null;
    /** UTC ISO time of its last entry. */
    updatedAt?: string | null;
  };
}

/** `external.get` params. External sessions (1.53.0): one session's row without opening or reading it (deep links, pop-outs, restored tabs). not_found when the CLI has no such session; outside_root when it is not in a registered project. */
export interface ExternalGetParams {
  /** The external session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.get` result. */
export interface ExternalGetResult {
  /** The session as it is now. */
  session: {
    /** How its permission prompts are answered right now. */
    approvals?: "bridged" | "person" | "degraded" | "none";
    /** external.send is accepted now: host none, snowpea, or tmux (pane running). */
    canSend?: boolean;
    /** 'tmux' when snowpea can type into the person's terminal (external.send, external.interrupt, external.setMode through the tmux bridge); null otherwise. */
    controllable?: "tmux" | null;
    /** False when snowpea cannot gate what it does: mode 'unrestricted', cursor outside 'readonly', agy with approvalPolicy 'auto'. Clients warn; Jarvis's guarded-class rules do not apply inside it. */
    controlled?: boolean;
    /** Working directory the CLI recorded. */
    cwd: string;
    /** Where its live process is: none (snowpea can continue it), terminal (view only until that process exits), tmux (view, input into the same pane) or snowpea. */
    host?: "none" | "terminal" | "tmux" | "snowpea";
    /** As SessionSummary.jarvisLocked (project_hidden only). */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch, keyed by its ref (1.56.0, capability jarvisSessionSwitch): as SessionSummary.jarvisOn; false by default. */
    jarvisOn?: boolean | null;
    /** How snowpea runs it (host 'snowpea' or 'tmux'); null when it runs elsewhere. */
    mode?: "default" | "readonly" | "unrestricted" | null;
    /** Model it last used, when recorded. Since 1.67.0 (externalModelSwitch) the model chosen with external.create {model} or external.setModel wins: what its next turn uses (null after setModel {model: null}: the CLI's default). */
    model?: string | null;
    /** The CLI's own mode it runs in (1.56.0, an ExternalNativeMode id of its CLI); 'mode' is that mode's legacy bucket. Null when it runs elsewhere. */
    nativeMode?: string | null;
    /** Last message, one line. */
    preview?: string;
    /** Registered project root containing cwd; null when none. */
    project?: string | null;
    /** Which CLI and its session id. */
    ref: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    };
    /** Whether the security lists can reach what it runs (1.54.0): null while both lists are empty; false when snowpea cannot see its calls (mode unrestricted or otherwise uncontrolled, prompts answered in a tmux pane, running in another terminal), so a UI can warn that blocked commands and protected folders do not apply inside it. */
    securityListsApply?: boolean | null;
    /** idle, running or error. */
    status: "idle" | "running" | "error";
    /** The person's tmux pane snowpea drives this session through (1.56.0, externalTmux), host 'tmux'; null otherwise. A terminal that is not tmux stays host 'terminal', view only. */
    terminal?: {
      /** tmux: a pane of the person's tmux. pty (1.73.0, externalPty): a terminal session snowpea runs itself (terminalId); pane, session and window are then empty. */
      kind: "tmux" | "pty";
      /** confirmed: the pane shows nativeMode; unconfirmed: snowpea switched it but the pane did not show the new mode; unknown: the pane shows no mode snowpea recognises (mode and nativeMode are then null). */
      modeState?: "confirmed" | "unconfirmed" | "unknown";
      /** tmux pane id, e.g. '%12' (kind tmux). */
      pane?: string;
      /** A permission prompt waiting in the pane, or null. */
      prompt?: {
        /** true: snowpea read it with the CLI's own pattern and asked it as an approval (ApprovalRequest.externalTerminal); false: something waits in the terminal that snowpea does not recognise — nothing is answered for it, the person answers there (external.terminalSnapshot shows the pane). */
        recognised: boolean;
        /** The prompt as shown (recognised only): plain, clipped, untrusted text. */
        text?: string | null;
      } | null;
      /** tmux session name (kind tmux). */
      session?: string;
      /** kind pty: its status. */
      status?: {
        /** Why it is blocked (permission, question, auth). */
        kind?: "permission" | "question" | "auth" | null;
        /** A person has looked since the last done (done/blocked rows). */
        seen?: boolean;
        /** osc (7501), screen (rules or a visible blocker), hook, rules. */
        source?: "osc" | "screen" | "hook" | "rules" | "none";
        /** What the program in the terminal is doing. */
        state: "idle" | "working" | "done" | "blocked" | "error";
        /** Set on entering blocked or error. */
        stuck?: boolean;
        /** Incremented when the root record leaves working. */
        turn?: number;
      } | null;
      /** kind pty: the terminal's id. */
      terminalId?: string | null;
      /** tmux window index (kind tmux). */
      window?: string;
    } | null;
    /** Title the CLI keeps, or the first prompt. */
    title?: string | null;
    /** With host 'tmux': where. */
    tmux?: {
      /** tmux pane id, e.g. '%3'. */
      pane: string;
      /** tmux session name. */
      session: string;
    } | null;
    /** UTC ISO time of its last entry. */
    updatedAt?: string | null;
  };
}

/** `external.interrupt` params. External sessions (1.53.0, WP6): stop the running turn. host 'tmux': Escape to the pane while Claude is busy (whoever started the turn; never C-c); host 'terminal': external_view_only; nothing running: ok, no-op. */
export interface ExternalInterruptParams {
  /** The external session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.interrupt` result. */
export interface ExternalInterruptResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `external.list` params. External sessions (1.53.0, WP5/6): one working directory's sessions (or every exposed project's) for the requested CLIs, newest first, paged. */
export interface ExternalListParams {
  /** List across every exposed project (the Jarvis overview); cwd is ignored. */
  allProjects?: boolean;
  /** Cursor from nextBefore. */
  before?: string | null;
  /** Only these CLIs; omitted lists all four. */
  clis?: ("claude" | "codex" | "agy" | "cursor")[] | null;
  /** Project root whose sessions to list (the CLI's recorded cwd at or under it). Omitted: the workdir of sessionId; one of cwd, sessionId, allProjects is required. */
  cwd?: string | null;
  /** Most rows, newest first. */
  limit?: number;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** snowpea session whose workdir stands in for cwd. */
  sessionId?: string | null;
}

/** `external.list` result. */
export interface ExternalListResult {
  /** Cursor for the next page. */
  nextBefore?: string | null;
  /** CLIs left out of this answer because they are still being found or listed (capability externalListPending): their rows come on a later call, so a client asks again shortly instead of taking this as the whole list. */
  pending?: ("claude" | "codex" | "agy" | "cursor")[];
  /** Newest first. */
  sessions?: ({
    /** How its permission prompts are answered right now. */
    approvals?: "bridged" | "person" | "degraded" | "none";
    /** external.send is accepted now: host none, snowpea, or tmux (pane running). */
    canSend?: boolean;
    /** 'tmux' when snowpea can type into the person's terminal (external.send, external.interrupt, external.setMode through the tmux bridge); null otherwise. */
    controllable?: "tmux" | null;
    /** False when snowpea cannot gate what it does: mode 'unrestricted', cursor outside 'readonly', agy with approvalPolicy 'auto'. Clients warn; Jarvis's guarded-class rules do not apply inside it. */
    controlled?: boolean;
    /** Working directory the CLI recorded. */
    cwd: string;
    /** Where its live process is: none (snowpea can continue it), terminal (view only until that process exits), tmux (view, input into the same pane) or snowpea. */
    host?: "none" | "terminal" | "tmux" | "snowpea";
    /** As SessionSummary.jarvisLocked (project_hidden only). */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch, keyed by its ref (1.56.0, capability jarvisSessionSwitch): as SessionSummary.jarvisOn; false by default. */
    jarvisOn?: boolean | null;
    /** How snowpea runs it (host 'snowpea' or 'tmux'); null when it runs elsewhere. */
    mode?: "default" | "readonly" | "unrestricted" | null;
    /** Model it last used, when recorded. Since 1.67.0 (externalModelSwitch) the model chosen with external.create {model} or external.setModel wins: what its next turn uses (null after setModel {model: null}: the CLI's default). */
    model?: string | null;
    /** The CLI's own mode it runs in (1.56.0, an ExternalNativeMode id of its CLI); 'mode' is that mode's legacy bucket. Null when it runs elsewhere. */
    nativeMode?: string | null;
    /** Last message, one line. */
    preview?: string;
    /** Registered project root containing cwd; null when none. */
    project?: string | null;
    /** Which CLI and its session id. */
    ref: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    };
    /** Whether the security lists can reach what it runs (1.54.0): null while both lists are empty; false when snowpea cannot see its calls (mode unrestricted or otherwise uncontrolled, prompts answered in a tmux pane, running in another terminal), so a UI can warn that blocked commands and protected folders do not apply inside it. */
    securityListsApply?: boolean | null;
    /** idle, running or error. */
    status: "idle" | "running" | "error";
    /** The person's tmux pane snowpea drives this session through (1.56.0, externalTmux), host 'tmux'; null otherwise. A terminal that is not tmux stays host 'terminal', view only. */
    terminal?: {
      /** tmux: a pane of the person's tmux. pty (1.73.0, externalPty): a terminal session snowpea runs itself (terminalId); pane, session and window are then empty. */
      kind: "tmux" | "pty";
      /** confirmed: the pane shows nativeMode; unconfirmed: snowpea switched it but the pane did not show the new mode; unknown: the pane shows no mode snowpea recognises (mode and nativeMode are then null). */
      modeState?: "confirmed" | "unconfirmed" | "unknown";
      /** tmux pane id, e.g. '%12' (kind tmux). */
      pane?: string;
      /** A permission prompt waiting in the pane, or null. */
      prompt?: {
        /** true: snowpea read it with the CLI's own pattern and asked it as an approval (ApprovalRequest.externalTerminal); false: something waits in the terminal that snowpea does not recognise — nothing is answered for it, the person answers there (external.terminalSnapshot shows the pane). */
        recognised: boolean;
        /** The prompt as shown (recognised only): plain, clipped, untrusted text. */
        text?: string | null;
      } | null;
      /** tmux session name (kind tmux). */
      session?: string;
      /** kind pty: its status. */
      status?: {
        /** Why it is blocked (permission, question, auth). */
        kind?: "permission" | "question" | "auth" | null;
        /** A person has looked since the last done (done/blocked rows). */
        seen?: boolean;
        /** osc (7501), screen (rules or a visible blocker), hook, rules. */
        source?: "osc" | "screen" | "hook" | "rules" | "none";
        /** What the program in the terminal is doing. */
        state: "idle" | "working" | "done" | "blocked" | "error";
        /** Set on entering blocked or error. */
        stuck?: boolean;
        /** Incremented when the root record leaves working. */
        turn?: number;
      } | null;
      /** kind pty: the terminal's id. */
      terminalId?: string | null;
      /** tmux window index (kind tmux). */
      window?: string;
    } | null;
    /** Title the CLI keeps, or the first prompt. */
    title?: string | null;
    /** With host 'tmux': where. */
    tmux?: {
      /** tmux pane id, e.g. '%3'. */
      pane: string;
      /** tmux session name. */
      session: string;
    } | null;
    /** UTC ISO time of its last entry. */
    updatedAt?: string | null;
  })[];
}

/** `external.open` params. External sessions (1.53.0, WP5/6): subscribe this connection to a session's external.event stream and return the newest page of its timeline; a host 'none' session is continued under snowpea (host 'snowpea'). */
export interface ExternalOpenParams {
  /** 1.73.0: the person confirmed the dangerous options; human connections only, refused from Jarvis or any tool. */
  confirmDangerous?: boolean;
  /** Newest timeline entries to return. */
  limit?: number;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Mode when this continues a host 'none' session; omitted uses the CLI's defaultMode. 'unrestricted' only from a human connection (else jarvis_person_only). */
  mode?: "default" | "readonly" | "unrestricted" | null;
  /** The CLI's own mode id (1.56.0, from external.clis nativeModes); wins over mode. Unknown or not offered by this CLI: invalid_params. A personOnly mode only from a human connection (else jarvis_person_only), with a ledger entry. */
  nativeMode?: string | null;
  /** 1.73.0 (externalPty, transport 'pty'): permission option ids from terminal.profiles for this CLI. Dangerous ones need confirmDangerous. */
  options?: string[];
  /** Session to open. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
  /** 'pty' (1.73.0, externalPty): run the CLI as a real terminal session (ExternalTerminal.kind 'pty', terminalId); a client that omits it keeps the structured transport. 'tmux' on a Claude Code session the person runs in a tmux pane of their own (listed as host 'terminal'): adopt that pane, so snowpea can type into it (host 'tmux'). The call waits for a person-only approval (tool 'tmux.adopt', personOnly, args {cli, sessionId, tmux: {session, pane}, cwd}) the person answers on any of their surfaces (approval.pending); Jarvis, the engine and unattended rules cannot. Declined or unreachable: the session stays view only. 'tmux' on a host 'none' session starts it in a new tmux pane. Omitted or 'structured': as before. */
  transport?: "structured" | "tmux" | "pty" | null;
  /** The person's one-time confirmation that external CLIs may run in this project (they load the project's own settings and hooks). Needed only when starting a CLI in a project no person trusted yet: without it external_unavailable with details.reason 'untrusted_project' (show the confirmation, retry with trust: true). Only a person's local connection can trust; anyone else gets details.reason 'untrusted_project_person_only'. */
  trust?: boolean;
}

/** `external.open` result. */
export interface ExternalOpenResult {
  /** Newest page of the timeline, oldest first. */
  events?: ({
    /** A session event kind (message.user, message.delta, tool.call, diff, turn.done, ...). */
    kind: string;
    /** The same payload that kind has in session.event. */
    payload?: Record<string, unknown>;
    /** Monotonic per external session, assigned by snowpea. */
    seq: number;
    /** UTC ISO time. */
    ts: string;
    /** Turn it belongs to, when known. */
    turnId?: string | null;
  })[];
  /** Older entries exist (external.read). */
  hasMore?: boolean;
  /** True while host is 'terminal' (or 'tmux' before spike S5 confirms input): view only, external.send refused. Opening a host 'none' session continues it under snowpea, so it comes back with host 'snowpea'. */
  readOnly?: boolean;
  /** The session as it is now. */
  session: {
    /** How its permission prompts are answered right now. */
    approvals?: "bridged" | "person" | "degraded" | "none";
    /** external.send is accepted now: host none, snowpea, or tmux (pane running). */
    canSend?: boolean;
    /** 'tmux' when snowpea can type into the person's terminal (external.send, external.interrupt, external.setMode through the tmux bridge); null otherwise. */
    controllable?: "tmux" | null;
    /** False when snowpea cannot gate what it does: mode 'unrestricted', cursor outside 'readonly', agy with approvalPolicy 'auto'. Clients warn; Jarvis's guarded-class rules do not apply inside it. */
    controlled?: boolean;
    /** Working directory the CLI recorded. */
    cwd: string;
    /** Where its live process is: none (snowpea can continue it), terminal (view only until that process exits), tmux (view, input into the same pane) or snowpea. */
    host?: "none" | "terminal" | "tmux" | "snowpea";
    /** As SessionSummary.jarvisLocked (project_hidden only). */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch, keyed by its ref (1.56.0, capability jarvisSessionSwitch): as SessionSummary.jarvisOn; false by default. */
    jarvisOn?: boolean | null;
    /** How snowpea runs it (host 'snowpea' or 'tmux'); null when it runs elsewhere. */
    mode?: "default" | "readonly" | "unrestricted" | null;
    /** Model it last used, when recorded. Since 1.67.0 (externalModelSwitch) the model chosen with external.create {model} or external.setModel wins: what its next turn uses (null after setModel {model: null}: the CLI's default). */
    model?: string | null;
    /** The CLI's own mode it runs in (1.56.0, an ExternalNativeMode id of its CLI); 'mode' is that mode's legacy bucket. Null when it runs elsewhere. */
    nativeMode?: string | null;
    /** Last message, one line. */
    preview?: string;
    /** Registered project root containing cwd; null when none. */
    project?: string | null;
    /** Which CLI and its session id. */
    ref: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    };
    /** Whether the security lists can reach what it runs (1.54.0): null while both lists are empty; false when snowpea cannot see its calls (mode unrestricted or otherwise uncontrolled, prompts answered in a tmux pane, running in another terminal), so a UI can warn that blocked commands and protected folders do not apply inside it. */
    securityListsApply?: boolean | null;
    /** idle, running or error. */
    status: "idle" | "running" | "error";
    /** The person's tmux pane snowpea drives this session through (1.56.0, externalTmux), host 'tmux'; null otherwise. A terminal that is not tmux stays host 'terminal', view only. */
    terminal?: {
      /** tmux: a pane of the person's tmux. pty (1.73.0, externalPty): a terminal session snowpea runs itself (terminalId); pane, session and window are then empty. */
      kind: "tmux" | "pty";
      /** confirmed: the pane shows nativeMode; unconfirmed: snowpea switched it but the pane did not show the new mode; unknown: the pane shows no mode snowpea recognises (mode and nativeMode are then null). */
      modeState?: "confirmed" | "unconfirmed" | "unknown";
      /** tmux pane id, e.g. '%12' (kind tmux). */
      pane?: string;
      /** A permission prompt waiting in the pane, or null. */
      prompt?: {
        /** true: snowpea read it with the CLI's own pattern and asked it as an approval (ApprovalRequest.externalTerminal); false: something waits in the terminal that snowpea does not recognise — nothing is answered for it, the person answers there (external.terminalSnapshot shows the pane). */
        recognised: boolean;
        /** The prompt as shown (recognised only): plain, clipped, untrusted text. */
        text?: string | null;
      } | null;
      /** tmux session name (kind tmux). */
      session?: string;
      /** kind pty: its status. */
      status?: {
        /** Why it is blocked (permission, question, auth). */
        kind?: "permission" | "question" | "auth" | null;
        /** A person has looked since the last done (done/blocked rows). */
        seen?: boolean;
        /** osc (7501), screen (rules or a visible blocker), hook, rules. */
        source?: "osc" | "screen" | "hook" | "rules" | "none";
        /** What the program in the terminal is doing. */
        state: "idle" | "working" | "done" | "blocked" | "error";
        /** Set on entering blocked or error. */
        stuck?: boolean;
        /** Incremented when the root record leaves working. */
        turn?: number;
      } | null;
      /** kind pty: the terminal's id. */
      terminalId?: string | null;
      /** tmux window index (kind tmux). */
      window?: string;
    } | null;
    /** Title the CLI keeps, or the first prompt. */
    title?: string | null;
    /** With host 'tmux': where. */
    tmux?: {
      /** tmux pane id, e.g. '%3'. */
      pane: string;
      /** tmux session name. */
      session: string;
    } | null;
    /** UTC ISO time of its last entry. */
    updatedAt?: string | null;
  };
}

/** `external.read` params. External sessions (1.53.0, WP5/6): an older page of a session's timeline. */
export interface ExternalReadParams {
  /** Entries older than this; omitted is the newest. */
  beforeSeq?: number | null;
  /** Entries per page. */
  limit?: number;
  /** Session to read. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.read` result. */
export interface ExternalReadResult {
  /** Oldest first. */
  events?: ({
    /** A session event kind (message.user, message.delta, tool.call, diff, turn.done, ...). */
    kind: string;
    /** The same payload that kind has in session.event. */
    payload?: Record<string, unknown>;
    /** Monotonic per external session, assigned by snowpea. */
    seq: number;
    /** UTC ISO time. */
    ts: string;
    /** Turn it belongs to, when known. */
    turnId?: string | null;
  })[];
  /** Older entries exist. */
  hasMore?: boolean;
}

/** `external.send` params. External sessions (1.53.0, WP6): send a prompt; the reply streams as external.event to the sender, which is subscribed to the ref (idempotent; no external.open needed). A host 'none' session is continued first in its current mode or the CLI's defaultMode ('unrestricted' only for a human connection, else jarvis_person_only). During a running turn: added to that turn when capabilities.steer (same turnId back), else session_busy. A tmux pane that is not ready answers session_busy with error.data.details.reason terminal_prompt, terminal_busy or terminal_typing. Refused with external_view_only while canSend is false (host 'terminal'). A send from a human connection pauses Jarvis in that session (jarvis.quietMinutes). */
export interface ExternalSendParams {
  /** Session to talk to. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
  /** Prompt text; attachments are not supported in v1. */
  text: string;
  /** As ExternalOpenParams.trust (1.54.0): continuing a host 'none' session starts the CLI, so in a project no person trusted yet the send answers external_unavailable with details.reason 'untrusted_project' (show the confirmation, retry with trust: true) or 'untrusted_project_person_only'. */
  trust?: boolean;
}

/** `external.send` result. */
export interface ExternalSendResult {
  /** Turn id its turn.started/turn.done events carry. */
  turnId: string;
  /** 'tmux' (1.56.0): typed into the person's tmux pane. The turn ends when the CLI was busy and is idle again, or after about 20 seconds when it never looked busy (agy: once delivered). */
  via?: "tmux" | null;
}

/** `external.setMode` params. External sessions (1.53.0, WP6): switch a session to default, readonly or unrestricted; unrestricted only from a human connection. */
export interface ExternalSetModeParams {
  /** default, readonly or unrestricted. 'unrestricted' only from a human connection (IDE, web, TUI, or the bound approver in a messenger); every such switch is a ledger entry. Optional since 1.56.0 when nativeMode is given; one of the two is required (else invalid_params). */
  mode?: "default" | "readonly" | "unrestricted" | null;
  /** As ExternalOpenParams.nativeMode (1.56.0): wins over mode; a personOnly mode only from a human connection, and every such switch is a ledger entry. */
  nativeMode?: string | null;
  /** The external session (host 'snowpea' or 'tmux'). */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.setMode` result. */
export interface ExternalSetModeResult {
  /** The new session (already opened). */
  session: {
    /** How its permission prompts are answered right now. */
    approvals?: "bridged" | "person" | "degraded" | "none";
    /** external.send is accepted now: host none, snowpea, or tmux (pane running). */
    canSend?: boolean;
    /** 'tmux' when snowpea can type into the person's terminal (external.send, external.interrupt, external.setMode through the tmux bridge); null otherwise. */
    controllable?: "tmux" | null;
    /** False when snowpea cannot gate what it does: mode 'unrestricted', cursor outside 'readonly', agy with approvalPolicy 'auto'. Clients warn; Jarvis's guarded-class rules do not apply inside it. */
    controlled?: boolean;
    /** Working directory the CLI recorded. */
    cwd: string;
    /** Where its live process is: none (snowpea can continue it), terminal (view only until that process exits), tmux (view, input into the same pane) or snowpea. */
    host?: "none" | "terminal" | "tmux" | "snowpea";
    /** As SessionSummary.jarvisLocked (project_hidden only). */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch, keyed by its ref (1.56.0, capability jarvisSessionSwitch): as SessionSummary.jarvisOn; false by default. */
    jarvisOn?: boolean | null;
    /** How snowpea runs it (host 'snowpea' or 'tmux'); null when it runs elsewhere. */
    mode?: "default" | "readonly" | "unrestricted" | null;
    /** Model it last used, when recorded. Since 1.67.0 (externalModelSwitch) the model chosen with external.create {model} or external.setModel wins: what its next turn uses (null after setModel {model: null}: the CLI's default). */
    model?: string | null;
    /** The CLI's own mode it runs in (1.56.0, an ExternalNativeMode id of its CLI); 'mode' is that mode's legacy bucket. Null when it runs elsewhere. */
    nativeMode?: string | null;
    /** Last message, one line. */
    preview?: string;
    /** Registered project root containing cwd; null when none. */
    project?: string | null;
    /** Which CLI and its session id. */
    ref: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    };
    /** Whether the security lists can reach what it runs (1.54.0): null while both lists are empty; false when snowpea cannot see its calls (mode unrestricted or otherwise uncontrolled, prompts answered in a tmux pane, running in another terminal), so a UI can warn that blocked commands and protected folders do not apply inside it. */
    securityListsApply?: boolean | null;
    /** idle, running or error. */
    status: "idle" | "running" | "error";
    /** The person's tmux pane snowpea drives this session through (1.56.0, externalTmux), host 'tmux'; null otherwise. A terminal that is not tmux stays host 'terminal', view only. */
    terminal?: {
      /** tmux: a pane of the person's tmux. pty (1.73.0, externalPty): a terminal session snowpea runs itself (terminalId); pane, session and window are then empty. */
      kind: "tmux" | "pty";
      /** confirmed: the pane shows nativeMode; unconfirmed: snowpea switched it but the pane did not show the new mode; unknown: the pane shows no mode snowpea recognises (mode and nativeMode are then null). */
      modeState?: "confirmed" | "unconfirmed" | "unknown";
      /** tmux pane id, e.g. '%12' (kind tmux). */
      pane?: string;
      /** A permission prompt waiting in the pane, or null. */
      prompt?: {
        /** true: snowpea read it with the CLI's own pattern and asked it as an approval (ApprovalRequest.externalTerminal); false: something waits in the terminal that snowpea does not recognise — nothing is answered for it, the person answers there (external.terminalSnapshot shows the pane). */
        recognised: boolean;
        /** The prompt as shown (recognised only): plain, clipped, untrusted text. */
        text?: string | null;
      } | null;
      /** tmux session name (kind tmux). */
      session?: string;
      /** kind pty: its status. */
      status?: {
        /** Why it is blocked (permission, question, auth). */
        kind?: "permission" | "question" | "auth" | null;
        /** A person has looked since the last done (done/blocked rows). */
        seen?: boolean;
        /** osc (7501), screen (rules or a visible blocker), hook, rules. */
        source?: "osc" | "screen" | "hook" | "rules" | "none";
        /** What the program in the terminal is doing. */
        state: "idle" | "working" | "done" | "blocked" | "error";
        /** Set on entering blocked or error. */
        stuck?: boolean;
        /** Incremented when the root record leaves working. */
        turn?: number;
      } | null;
      /** kind pty: the terminal's id. */
      terminalId?: string | null;
      /** tmux window index (kind tmux). */
      window?: string;
    } | null;
    /** Title the CLI keeps, or the first prompt. */
    title?: string | null;
    /** With host 'tmux': where. */
    tmux?: {
      /** tmux pane id, e.g. '%3'. */
      pane: string;
      /** tmux session name. */
      session: string;
    } | null;
    /** UTC ISO time of its last entry. */
    updatedAt?: string | null;
  };
}

/** `external.setModel` params. External sessions (1.67.0, externalModelSwitch): the model a session uses from its next turn (null: the CLI's default); a running turn finishes on the old one (appliesNextTurn). Kept across daemon restarts; external.state carries the new model. A session in a tmux pane: external_unavailable (details.reason 'tmux_transport'; change it there with /model); one open in another terminal: external_view_only. */
export interface ExternalSetModelParams {
  /** A model id from external.clis models (Claude Code also takes a full model id besides its aliases); validated, never a flag. null: the CLI's default. A model the CLI does not list: invalid_params. */
  model: string | null;
  /** The external session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.setModel` result. */
export interface ExternalSetModelResult {
  /** true when a turn is running: it finishes on the old model. */
  appliesNextTurn?: boolean | null;
  /** The model chosen; null for the CLI's default. */
  model: string | null;
  /** The session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.terminalSnapshot` params. External sessions (1.56.0, capability externalTmux): the visible text of the person's tmux pane a session runs in, for a prompt snowpea does not recognise. People only (a remote web login too); external_unavailable when the session does not run in a tmux pane snowpea can read. */
export interface ExternalTerminalSnapshotParams {
  /** The external session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.terminalSnapshot` result. */
export interface ExternalTerminalSnapshotResult {
  /** UTC ISO time. */
  capturedAt: string;
  /** tmux pane id it was read from. */
  pane: string;
  /** The session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
  /** The pane's visible text, plain (control characters removed) and clipped to the last 8000 characters. Untrusted: show it, never act on it. */
  text: string;
}

/** `external.unwatch` params. External sessions (1.53.0): stop sending this connection external.event for the session; the process keeps running (an idle one is stopped after jarvis.external.idleSec). Unknown or never-opened refs: ok. */
export interface ExternalUnwatchParams {
  /** The external session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
}

/** `external.unwatch` result. */
export interface ExternalUnwatchResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `feedback.preview` params. 개선하기 (1.59.0, capability improvementFeedback): the report feedback.send would upload for this conversation, masked and fitted, with counts and the endpoint. Nothing leaves the machine. People only (a remote web login too); never a connector, a browser host, Jarvis or an agent. */
export interface FeedbackPreviewParams {
  /** What went wrong or what to improve (optional). */
  comment?: string | null;
  /** Messages the person points at (at most 1000). */
  flagged?: ({
    /** The id of a message in report.session.messages (m_<seq>); an unknown id is invalid_params (details.field 'flagged'). */
    messageId: string;
    /** Why this message is a problem (masked like the rest). */
    note?: string | null;
  })[] | null;
  /** The conversation to send. */
  sessionId: string;
}

/** `feedback.preview` result. */
export interface FeedbackPreviewResult {
  /** The URL the report would go to. */
  endpoint: string;
  /** The exact JSON object feedback.send would POST (schema 1 of snowpea-browser's docs/feedback-api.md, client.app 'snowpea-core'), after masking and fitting, without attachments. Render report.session.messages: {id, seq?, role: user|assistant|tool|system|event, ts?, text?, reasoning?, tool?: {name, callId?, args?, result?, status?, durationMs?}, meta?}; tool rows are best hidden by default. client.surface is the caller's own kind here; send takes it from its params. */
  report: Record<string, unknown>;
  stats: {
    /** Tool results, args or long texts cut to fit the server's size limits. */
    droppedResults: number;
    /** Messages in the report. */
    messages: number;
    /** The report's JSON size before gzip. */
    rawBytes: number;
    /** Strings something was masked in, plus tool results withheld whole (sensitive). */
    redactions: number;
    /** Of them, tool calls (a client hides them by default). */
    toolMessages: number;
  };
}

/** `feedback.send` params. 개선하기 (1.59.0, capability improvementFeedback): upload the conversation to the Snowpea team, gzip, once (no automatic retry). Call it only after the person confirmed the preview. Errors: feedback_rejected (4xx), feedback_busy (429/503, details.retryAfterSec), feedback_unreachable (network, 5xx); details {status, retryAfterSec?, serverError?, serverMessage?}. People only, like feedback.preview. */
export interface FeedbackSendParams {
  /** Screenshots: at most 10, at most 5 MB decoded in total (invalid_params otherwise). */
  attachments?: ({
    /** Standard base64, no data: prefix. */
    bytesBase64: string;
    /** Images only; the bytes must start with the format's signature. */
    mime: "image/png" | "image/jpeg" | "image/webp" | "image/gif";
    /** A file name (no path). */
    name: string;
  })[] | null;
  /** What went wrong or what to improve (optional). */
  comment?: string | null;
  /** Messages the person points at (at most 1000). */
  flagged?: ({
    /** The id of a message in report.session.messages (m_<seq>); an unknown id is invalid_params (details.field 'flagged'). */
    messageId: string;
    /** Why this message is a problem (masked like the rest). */
    note?: string | null;
  })[] | null;
  /** The conversation to send. */
  sessionId: string;
  /** The app the person sends from (report client.surface). */
  surface: "desktop" | "tui" | "web" | "ide" | "cli" | "messenger" | "other";
  /** That app's own version (report client.surfaceVersion). */
  surfaceVersion?: string | null;
}

/** `feedback.send` result. */
export interface FeedbackSendResult {
  /** The report's id on the feedback server (24 hex). */
  id: string;
  /** When the server received it (ISO). */
  receivedAt: string;
}

/** `file.complete` params. Complete file and directory paths under a session workdir. */
export interface FileCompleteParams {
  /** Maximum entries to return (default 30, max 200). */
  limit?: number | null;
  /** Partial path to match. */
  query?: string;
  /** Session whose workdir to complete in. */
  sessionId?: string | null;
  /** Workdir to complete in when no session is set. */
  workdir?: string | null;
}

/** `file.complete` result. */
export interface FileCompleteResult {
  /** Matching paths, best first. */
  entries?: ({
    /** Whether the entry is a file or directory. */
    kind: "file" | "dir";
    /** Path relative to the workdir; directories end with '/'. */
    path: string;
    /** Byte size for files. */
    size?: number | null;
  })[];
  /** True when more matches exist than returned. */
  truncated?: boolean;
}

/** `fs.glob` params. Files and directories matching a relative glob ('*', '?', '[..]', and a '**' segment for any depth), capped by maxEntries (1.40.0). Symbolic links are matched, never followed; '**' does not enter .git or node_modules. */
export interface FsGlobParams {
  /** Stop after this many matches. */
  maxEntries?: number;
  /** Directory the pattern starts from; default the workdir. */
  path?: string;
  /** Relative glob: '*', '?', '[..]' within a name and a segment '**' for any number of directories, as in 'src/**' followed by '/*.ts'. No '..' and not absolute. */
  pattern: string;
  /** Session whose roots bound the call (see fs.stat). */
  sessionId: string;
}

/** `fs.glob` result. */
export interface FsGlobResult {
  /** Sorted by path, directories before their children. */
  entries?: ({
    /** True for a symbolic link (never followed while listing). */
    isLink: boolean;
    /** Last change, milliseconds since the epoch. */
    mtimeMs: number;
    /** Hard link count. */
    nlink: number;
    /** Path relative to the listed directory, with '/'. */
    path: string;
    /** Bytes. */
    size: number;
    /** As in fs.stat. */
    type: "file" | "dir" | "other";
  })[];
  /** The directory as resolved. */
  path: string;
  /** True when maxEntries cut the listing. */
  truncated?: boolean;
}

/** `fs.hash` params. SHA-256 of a file, read in a stream (1.40.0). */
export interface FsHashParams {
  /** File or directory; absolute, or relative to the workdir. */
  path: string;
  /** Session whose roots bound the call: its workdir, its workspaceDir and its root conversation's attachments dir. A relative path is relative to the workdir. */
  sessionId: string;
}

/** `fs.hash` result. */
export interface FsHashResult {
  /** Last change, milliseconds since the epoch. */
  mtimeMs: number;
  /** Hex SHA-256 of the whole file, read in a stream. */
  sha256: string;
  /** Bytes. */
  size: number;
}

/** `fs.list` params. List a directory, recursively up to depth, capped by maxEntries (1.40.0). Symbolic links are listed, never followed. */
export interface FsListParams {
  /** 1 lists the directory itself; more recurses. */
  depth?: number;
  /** Stop after this many entries. */
  maxEntries?: number;
  /** File or directory; absolute, or relative to the workdir. */
  path: string;
  /** Session whose roots bound the call: its workdir, its workspaceDir and its root conversation's attachments dir. A relative path is relative to the workdir. */
  sessionId: string;
}

/** `fs.list` result. */
export interface FsListResult {
  /** Sorted by path, directories before their children. */
  entries?: ({
    /** True for a symbolic link (never followed while listing). */
    isLink: boolean;
    /** Last change, milliseconds since the epoch. */
    mtimeMs: number;
    /** Hard link count. */
    nlink: number;
    /** Path relative to the listed directory, with '/'. */
    path: string;
    /** Bytes. */
    size: number;
    /** As in fs.stat. */
    type: "file" | "dir" | "other";
  })[];
  /** The directory as resolved. */
  path: string;
  /** True when maxEntries cut the listing. */
  truncated?: boolean;
}

/** `fs.read` params. Read a byte range of a file, at most 8 MiB per call (1.40.0). Errors outside_root, protected, not_found, is_dir, too_large. */
export interface FsReadParams {
  /** Bytes to read; omitted reads to the end of the file. */
  length?: number | null;
  /** Refuse (too_large) a read of more than this many bytes; at most 8 MiB, a larger value is capped. */
  maxBytes?: number;
  /** First byte to read. */
  offset?: number;
  /** File or directory; absolute, or relative to the workdir. */
  path: string;
  /** Session whose roots bound the call: its workdir, its workspaceDir and its root conversation's attachments dir. A relative path is relative to the workdir. */
  sessionId: string;
}

/** `fs.read` result. */
export interface FsReadResult {
  /** The bytes read, base64. */
  dataBase64: string;
  /** True when the bytes reach the end of the file. */
  eof: boolean;
  /** How many bytes came back. */
  length: number;
  /** Last change, milliseconds since the epoch. */
  mtimeMs: number;
  /** Where the bytes start. */
  offset: number;
  /** Size of the whole file. */
  size: number;
}

/** `fs.stat` params. File metadata inside the session's roots (1.40.0): type, size, mtimeMs, nlink, isLink. Errors outside_root, not_found. */
export interface FsStatParams {
  /** File or directory; absolute, or relative to the workdir. */
  path: string;
  /** Session whose roots bound the call: its workdir, its workspaceDir and its root conversation's attachments dir. A relative path is relative to the workdir. */
  sessionId: string;
}

/** `fs.stat` result. */
export interface FsStatResult {
  /** True when the last component is a symbolic link. */
  isLink: boolean;
  /** Last change, milliseconds since the epoch. */
  mtimeMs: number;
  /** Hard link count. */
  nlink: number;
  /** The path as resolved (symlinks in the directories followed). */
  path: string;
  /** Bytes (the link itself for a symbolic link). */
  size: number;
  /** 'file', 'dir' or 'other'. A symbolic link reports the type of its target when that target lies inside a root, else 'other'. */
  type: "file" | "dir" | "other";
}

/** `fs.write` params. Write a whole file through a temp file and an atomic rename, at most 8 MiB (1.40.0). 'create' never replaces; parents are created inside the roots. Errors outside_root, protected, exists, is_dir, too_large. 1.55.0: the person's security lists apply as to the file tools: a blocked path is security_blocked (for everyone); a path the tools would ask a person about is protected with details.reason local_only for anyone but a local person. */
export interface FsWriteParams {
  /** The whole new content, base64; at most 8 MiB decoded. */
  dataBase64: string;
  /** 'create' fails with 'exists' when the path is there; 'overwrite' replaces a regular file (a symbolic link or a file with other hard links is refused). */
  mode: "create" | "overwrite";
  /** File or directory; absolute, or relative to the workdir. */
  path: string;
  /** Session whose roots bound the call: its workdir, its workspaceDir and its root conversation's attachments dir. A relative path is relative to the workdir. */
  sessionId: string;
}

/** `fs.write` result. */
export interface FsWriteResult {
  /** True when the file did not exist before. */
  created: boolean;
  /** Last change, milliseconds since the epoch. */
  mtimeMs: number;
  /** The path written, as resolved. */
  path: string;
  /** Bytes written. */
  size: number;
}

/** `gateway.bind` params. Attach the daemon to a chat platform channel. */
export interface GatewayBindParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Restrict the binding to one chat, channel or room. */
  channelId?: string | null;
  /** Name of the credential to use: a key in credentials.json or an env var. */
  credentialsRef: string;
  /** Chat platform key: telegram, discord or slack. */
  platform: string;
  /** What the conversation talks to: {'agent': name}, {'session': id} or {'new_session': {'workdir': path, 'mode': mode}}. */
  target: Record<string, unknown>;
  /** Platform user allowed to answer approvals from chat. */
  userId?: string | null;
}

/** `gateway.bind` result. */
export interface GatewayBindResult {
  /** Id used to unbind later. */
  bindingId: string;
}

/** `gateway.list` params. List live gateway bindings. */
export type GatewayListParams = Record<string, unknown>;

/** `gateway.list` result. */
export interface GatewayListResult {
  /** Live gateway bindings. */
  bindings?: ({
    /** Binding id. */
    bindingId: string;
    /** Chat it is limited to, if any. */
    channelId?: string | null;
    /** Credential name; never the secret. */
    credentialsRef?: string;
    /** Chat platform key. */
    platform: string;
    /** Why the binding cannot reach a chat right now (the platform said 'chat not found' or the bot was blocked), or null. Nothing is sent there until the chat writes in or a later retry gets through. */
    problem?: string | null;
    /** 'manual' for a gateway.bind call, 'settings' for the catch-all binding the setup wizard's settings.gateway entry keeps in sync. */
    source?: string;
    /** Whether it is listening. */
    state?: "active" | "inactive";
    /** Target it routes to, e.g. 'agent:ops' or 'new_session'. */
    target: string;
    /** User allowed to answer approvals. */
    userId?: string | null;
  })[];
}

/** `gateway.sync` params. Reconcile the messenger bindings with settings.gateway. */
export type GatewaySyncParams = Record<string, unknown>;

/** `gateway.sync` result. */
export interface GatewaySyncResult {
  /** Platforms that started listening. */
  added?: string[];
  /** Platforms that were already listening. */
  kept?: string[];
  /** Platforms whose auto binding was dropped. */
  removed?: string[];
}

/** `gateway.unbind` params. Detach a gateway binding. */
export interface GatewayUnbindParams {
  /** Binding to remove. */
  bindingId: string;
}

/** `gateway.unbind` result. */
export interface GatewayUnbindResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `goal.clear` params. Remove the goal (1.43.0). */
export interface GoalClearParams {
  /** goal.resume only: rounds added to the cap. */
  extraRounds?: number;
  /** Session whose goal is paused, resumed or cleared. */
  sessionId: string;
}

/** `goal.clear` result. */
export interface GoalClearResult {
  /** The goal now; null when none. */
  goal?: {
    /** Rounds start by themselves only while armed; never after a restart or resume. */
    armed?: boolean;
    /** Set when blocked. */
    blockedReason?: {
      /** Condition code, a closed set (1.51.0): 'round-limit' — the round cap was reached (set by the core); the rest come from the model's goal_update: 'needs-input' — a decision, an answer or an approval from the person; 'no-credentials' — a key, a login or a token is missing or refused; 'no-access' — a permission, a file or a resource it may not reach; 'external' — a service, a tool or the environment outside its control is down or missing; 'other' — anything else (a free-form code the model gave is mapped onto this set, 'other' when nothing fits). Clients localise by this code. */
      code: "round-limit" | "needs-input" | "no-credentials" | "no-access" | "external" | "other";
      /** What is needed to go on, in English as the model (or the core, for round-limit) wrote it: a fallback to show when a client has no text for 'code'. The core does not translate it. */
      message?: string;
    } | null;
    /** UTC ISO-8601. */
    createdAt: string;
    /** What showed it complete. */
    evidence?: string | null;
    /** Goal id. */
    id: string;
    /** Round cap; reaching it blocks with 'round-limit'. */
    maxRounds: number;
    /** What the goal is. */
    objective: string;
    /** active runs rounds while armed; paused, blocked and complete do not. */
    phase: "active" | "paused" | "blocked" | "complete";
    /** Bumped on every change; goal_update must name it. */
    revision: number;
    /** Rounds started so far. */
    rounds?: number;
    /** UTC ISO-8601. */
    updatedAt: string;
  } | null;
}

/** `goal.get` params. Read the session's goal (1.43.0). */
export interface GoalGetParams {
  /** Session whose goal is read. */
  sessionId: string;
}

/** `goal.get` result. */
export interface GoalGetResult {
  /** The goal now; null when none. */
  goal?: {
    /** Rounds start by themselves only while armed; never after a restart or resume. */
    armed?: boolean;
    /** Set when blocked. */
    blockedReason?: {
      /** Condition code, a closed set (1.51.0): 'round-limit' — the round cap was reached (set by the core); the rest come from the model's goal_update: 'needs-input' — a decision, an answer or an approval from the person; 'no-credentials' — a key, a login or a token is missing or refused; 'no-access' — a permission, a file or a resource it may not reach; 'external' — a service, a tool or the environment outside its control is down or missing; 'other' — anything else (a free-form code the model gave is mapped onto this set, 'other' when nothing fits). Clients localise by this code. */
      code: "round-limit" | "needs-input" | "no-credentials" | "no-access" | "external" | "other";
      /** What is needed to go on, in English as the model (or the core, for round-limit) wrote it: a fallback to show when a client has no text for 'code'. The core does not translate it. */
      message?: string;
    } | null;
    /** UTC ISO-8601. */
    createdAt: string;
    /** What showed it complete. */
    evidence?: string | null;
    /** Goal id. */
    id: string;
    /** Round cap; reaching it blocks with 'round-limit'. */
    maxRounds: number;
    /** What the goal is. */
    objective: string;
    /** active runs rounds while armed; paused, blocked and complete do not. */
    phase: "active" | "paused" | "blocked" | "complete";
    /** Bumped on every change; goal_update must name it. */
    revision: number;
    /** Rounds started so far. */
    rounds?: number;
    /** UTC ISO-8601. */
    updatedAt: string;
  } | null;
}

/** `goal.pause` params. Pause and disarm the goal (1.43.0). */
export interface GoalPauseParams {
  /** goal.resume only: rounds added to the cap. */
  extraRounds?: number;
  /** Session whose goal is paused, resumed or cleared. */
  sessionId: string;
}

/** `goal.pause` result. */
export interface GoalPauseResult {
  /** The goal now; null when none. */
  goal?: {
    /** Rounds start by themselves only while armed; never after a restart or resume. */
    armed?: boolean;
    /** Set when blocked. */
    blockedReason?: {
      /** Condition code, a closed set (1.51.0): 'round-limit' — the round cap was reached (set by the core); the rest come from the model's goal_update: 'needs-input' — a decision, an answer or an approval from the person; 'no-credentials' — a key, a login or a token is missing or refused; 'no-access' — a permission, a file or a resource it may not reach; 'external' — a service, a tool or the environment outside its control is down or missing; 'other' — anything else (a free-form code the model gave is mapped onto this set, 'other' when nothing fits). Clients localise by this code. */
      code: "round-limit" | "needs-input" | "no-credentials" | "no-access" | "external" | "other";
      /** What is needed to go on, in English as the model (or the core, for round-limit) wrote it: a fallback to show when a client has no text for 'code'. The core does not translate it. */
      message?: string;
    } | null;
    /** UTC ISO-8601. */
    createdAt: string;
    /** What showed it complete. */
    evidence?: string | null;
    /** Goal id. */
    id: string;
    /** Round cap; reaching it blocks with 'round-limit'. */
    maxRounds: number;
    /** What the goal is. */
    objective: string;
    /** active runs rounds while armed; paused, blocked and complete do not. */
    phase: "active" | "paused" | "blocked" | "complete";
    /** Bumped on every change; goal_update must name it. */
    revision: number;
    /** Rounds started so far. */
    rounds?: number;
    /** UTC ISO-8601. */
    updatedAt: string;
  } | null;
}

/** `goal.resume` params. Re-arm a paused or blocked goal, optionally with more rounds, and start a round when idle (1.43.0); goal_not_allowed on a delegated child or a scheduled run (1.50.0). */
export interface GoalResumeParams {
  /** goal.resume only: rounds added to the cap. */
  extraRounds?: number;
  /** Session whose goal is paused, resumed or cleared. */
  sessionId: string;
}

/** `goal.resume` result. */
export interface GoalResumeResult {
  /** The goal now; null when none. */
  goal?: {
    /** Rounds start by themselves only while armed; never after a restart or resume. */
    armed?: boolean;
    /** Set when blocked. */
    blockedReason?: {
      /** Condition code, a closed set (1.51.0): 'round-limit' — the round cap was reached (set by the core); the rest come from the model's goal_update: 'needs-input' — a decision, an answer or an approval from the person; 'no-credentials' — a key, a login or a token is missing or refused; 'no-access' — a permission, a file or a resource it may not reach; 'external' — a service, a tool or the environment outside its control is down or missing; 'other' — anything else (a free-form code the model gave is mapped onto this set, 'other' when nothing fits). Clients localise by this code. */
      code: "round-limit" | "needs-input" | "no-credentials" | "no-access" | "external" | "other";
      /** What is needed to go on, in English as the model (or the core, for round-limit) wrote it: a fallback to show when a client has no text for 'code'. The core does not translate it. */
      message?: string;
    } | null;
    /** UTC ISO-8601. */
    createdAt: string;
    /** What showed it complete. */
    evidence?: string | null;
    /** Goal id. */
    id: string;
    /** Round cap; reaching it blocks with 'round-limit'. */
    maxRounds: number;
    /** What the goal is. */
    objective: string;
    /** active runs rounds while armed; paused, blocked and complete do not. */
    phase: "active" | "paused" | "blocked" | "complete";
    /** Bumped on every change; goal_update must name it. */
    revision: number;
    /** Rounds started so far. */
    rounds?: number;
    /** UTC ISO-8601. */
    updatedAt: string;
  } | null;
}

/** `goal.set` params. Give the session a goal and arm it; rounds run until goal_update completes or blocks it, or the round cap (1.43.0, capability 'goals'). A delegated child or a scheduled run is refused with goal_not_allowed (1.50.0). */
export interface GoalSetParams {
  /** Round cap (default 20, at most 256). */
  maxRounds?: number | null;
  /** What has to be true when the goal is complete. */
  objective: string;
  /** Session the goal belongs to; replaces any goal it had. */
  sessionId: string;
  /** Start the first round now when the session is idle. */
  start?: boolean;
}

/** `goal.set` result. */
export interface GoalSetResult {
  /** The goal now; null when none. */
  goal?: {
    /** Rounds start by themselves only while armed; never after a restart or resume. */
    armed?: boolean;
    /** Set when blocked. */
    blockedReason?: {
      /** Condition code, a closed set (1.51.0): 'round-limit' — the round cap was reached (set by the core); the rest come from the model's goal_update: 'needs-input' — a decision, an answer or an approval from the person; 'no-credentials' — a key, a login or a token is missing or refused; 'no-access' — a permission, a file or a resource it may not reach; 'external' — a service, a tool or the environment outside its control is down or missing; 'other' — anything else (a free-form code the model gave is mapped onto this set, 'other' when nothing fits). Clients localise by this code. */
      code: "round-limit" | "needs-input" | "no-credentials" | "no-access" | "external" | "other";
      /** What is needed to go on, in English as the model (or the core, for round-limit) wrote it: a fallback to show when a client has no text for 'code'. The core does not translate it. */
      message?: string;
    } | null;
    /** UTC ISO-8601. */
    createdAt: string;
    /** What showed it complete. */
    evidence?: string | null;
    /** Goal id. */
    id: string;
    /** Round cap; reaching it blocks with 'round-limit'. */
    maxRounds: number;
    /** What the goal is. */
    objective: string;
    /** active runs rounds while armed; paused, blocked and complete do not. */
    phase: "active" | "paused" | "blocked" | "complete";
    /** Bumped on every change; goal_update must name it. */
    revision: number;
    /** Rounds started so far. */
    rounds?: number;
    /** UTC ISO-8601. */
    updatedAt: string;
  } | null;
}

/** `guidelines.get` params. Global guidelines (M90 §17, capability globalGuidelines): the person's $SNOWPEA_HOME/AGENTS.md, merged before every project's own files in every session's prompt (never in an external CLI's). People only; a remote web login may read it. */
export type GuidelinesGetParams = Record<string, unknown>;

/** `guidelines.get` result. */
export interface GuidelinesGetResult {
  /** The file was edited outside snowpea since the last save. */
  changedOutside?: boolean;
  /** Characters in text. */
  chars: number;
  /** settings agent.globalGuidelines: false keeps the file out of every prompt. */
  enabled?: boolean;
  /** The latest outside edit, until the next guidelines.set. */
  lastOutside?: {
    /** When the daemon noticed the edit (ISO). */
    at: string;
    /** SHA-256 of previousText, the last version the daemon saw through snowpea. */
    baseSha256: string;
    /** The last version the daemon saw through snowpea ($SNOWPEA_HOME/guidelines/AGENTS.last.md), to diff the current text against. */
    previousText: string;
    /** SHA-256 of the file as the outside edit left it. */
    sha256: string;
  } | null;
  /** Save cap, settings agent.globalGuidelinesMaxChars. */
  maxChars: number;
  /** Set when the file is there but not used (a symbolic link, not a regular file, not UTF-8, too large): show it; text is then ''. guidelines.set replaces such a file, but refuses a symbolic link or a non-regular file there. */
  notice?: string | null;
  /** The file grew past maxChars outside snowpea: it is still loaded whole; show a warning. */
  overCap: boolean;
  /** The file's absolute path ($SNOWPEA_HOME/AGENTS.md). */
  path: string;
  /** SHA-256 of the file's bytes (of '' when missing); guidelines.set's baseSha256. */
  sha256: string;
  /** The file's text as stored ('' when there is none). */
  text: string;
}

/** `guidelines.set` params. Global guidelines (M90 §17, capability globalGuidelines): replace the file. Refused when baseSha256 is not the file's SHA-256 now (guidelines_stale, details.sha256) or the text is over agent.globalGuidelinesMaxChars (too_large, details {chars, maxChars}); a symbolic link there is protected. A local person only. Emits guidelines.changed {by: 'set'}. */
export interface GuidelinesSetParams {
  /** guidelines.get's sha256 the text was edited from; a different file now is guidelines_stale. */
  baseSha256: string;
  /** The whole new text. */
  text: string;
}

/** `guidelines.set` result. */
export interface GuidelinesSetResult {
  /** SHA-256 of the file as saved. */
  sha256: string;
}

/** `host.human.answer` params. Core -> browser: the person's answer to a step (15 s at most). */
export interface HostHumanAnswerParams {
  /** {type:'otp', code} | {type:'done'} | {type:'cancel', reason?} | {type:'credential', ref?, values:{username?, password?}} (only from core's secure forms). Never logged. */
  answer: Record<string, unknown>;
  stepId: string;
}

/** `host.human.answer` result. */
export interface HostHumanAnswerResult {
  filled?: string[] | null;
  state?: string;
  wall?: {
    kind?: string | null;
    present?: boolean;
  } | null;
}

/** `host.human.ended` params. Notification from a core-launched browser: a step ended. */
export interface HostHumanEndedParams {
  /** 'resolved', 'cancelled', 'expired', 'tab_closed', 'session_ended' or 'navigated_away' (anything else is read as 'failed'). */
  outcome: string;
  stepId: string;
  wall?: {
    kind?: string | null;
    present?: boolean;
  } | boolean | null;
}

/** `host.human.ended` result. */
export interface HostHumanEndedResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `host.human.needed` params. Notification from a core-launched browser: a step needs the person. Only from the host that serves the step's session. */
export interface HostHumanNeededParams {
  /** The browser's step object (browser reply §6). */
  step: {
    attempt?: number;
    canView?: boolean;
    expiresAt?: string | number | null;
    need?: {
      /** ['username', 'password']. */
      fields?: string[] | null;
      /** Short page text; untrusted, never a field value. */
      hint?: string | null;
      /** What the person must do. */
      kind?: "credential" | "otp" | "captcha" | "passkey" | "device_approval" | "confirm" | "unknown";
      otpChannel?: "totp" | "email" | "sms" | "app" | "unknown" | null;
      otpLength?: number | null;
    };
    openedAt?: string | number | null;
    origin?: string;
    sessionId: string;
    state?: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
    stepId: string;
    targetId?: string;
    url?: string | null;
    viewId?: string | null;
    wallKind?: string | null;
  };
}

/** `host.human.needed` result. */
export interface HostHumanNeededResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `host.human.status` params. Core -> browser: the open steps (after a reconnect). */
export interface HostHumanStatusParams {
  sessionId?: string | null;
}

/** `host.human.status` result. */
export interface HostHumanStatusResult {
  steps?: ({
    attempt?: number;
    canView?: boolean;
    expiresAt?: string | number | null;
    need?: {
      /** ['username', 'password']. */
      fields?: string[] | null;
      /** Short page text; untrusted, never a field value. */
      hint?: string | null;
      /** What the person must do. */
      kind?: "credential" | "otp" | "captcha" | "passkey" | "device_approval" | "confirm" | "unknown";
      otpChannel?: "totp" | "email" | "sms" | "app" | "unknown" | null;
      otpLength?: number | null;
    };
    openedAt?: string | number | null;
    origin?: string;
    sessionId: string;
    state?: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
    stepId: string;
    targetId?: string;
    url?: string | null;
    viewId?: string | null;
    wallKind?: string | null;
  })[];
}

/** `host.turnContext` params. At turn start, ask the session's host-tools connection for a note for the turn's first model call (1.31.0). Only on a browser connection that sent tool.register {capabilities: ['turnContext']}; 300 ms deadline, fail-open. */
export interface HostTurnContextParams {
  /** The turn's user text, at most 4000 characters. Use it to pick sites; keep none of it. */
  prompt?: string;
  /** Why core asks (1.37.0). 'turn': a turn is starting. 'compaction': the conversation was just summarised, and the summary drops the earlier notes; answer again with what the work needs now. Core sends 'compaction' only to a connection that declared the capability 'turnContextCompaction', with the user's latest words in 'prompt' and a 1 s deadline. */
  reason?: "turn" | "compaction";
  /** Its root conversation (the parent chain's top; the session itself for a root). */
  rootSessionId: string;
  /** Session whose turn is starting. */
  sessionId: string;
  /** Whether site memory is on for the root conversation (1.35.0). When false, leave out the part of the note that comes from site memory; a note about the host's own settings still goes. */
  siteMemory?: boolean;
  /** The turn that is starting. */
  turnId: string;
}

/** `host.turnContext` result. */
export interface HostTurnContextResult {
  /** Names of skills this note already carries (1.37.0). Core does not auto-inject them on the turn this answer belongs to (a 'compaction' answer: the next turn), and does not count them as injected, so a later turn without this cover can still bring them in. At most 16 names, not counted in the 4000-character limit. */
  coversSkills?: string[] | null;
  /** Site memory for the first call, or '' for nothing. Core keeps at most 4000 characters (cut at a line boundary), drops control characters but newlines, and adds it to the turn's user message as an untrusted <host-context> block. After a compaction (reason 'compaction') it is kept with the summary instead and the summariser never reads it. */
  text?: string;
}

/** `host.view.ack` params. Core -> browser (notification): the viewer received frame seq. */
export interface HostViewAckParams {
  seq: number;
  viewId: string;
}

/** `host.view.ack` result. */
export interface HostViewAckResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `host.view.ended` params. Notification from a core-launched browser: a view stopped. */
export interface HostViewEndedParams {
  /** 'stopped', 'idle', 'step_closed', 'tab_closed' or 'navigation_refused'. */
  reason?: string;
  viewId: string;
}

/** `host.view.ended` result. */
export interface HostViewEndedResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `host.view.frame` params. Notification from a core-launched browser: one view frame (JPEG, <= 200 KB, <= 5 fps); relayed to the viewer only, never stored. */
export interface HostViewFrameParams {
  /** Base64 JPEG, at most 200 KB decoded; never stored. */
  data: string;
  height: number;
  seq: number;
  ts?: number | null;
  viewId: string;
  width: number;
}

/** `host.view.frame` result. */
export interface HostViewFrameResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `host.view.input` params. Core -> browser (notification): the viewer's input, in frame pixels. */
export interface HostViewInputParams {
  events: ({
    button?: "left" | "middle" | "right" | "none" | null;
    clickCount?: number | null;
    code?: string | null;
    deltaX?: number | null;
    deltaY?: number | null;
    key?: string | null;
    kind: "pointer" | "wheel" | "key" | "text";
    modifiers?: number | null;
    /** Typed text; never logged or stored. */
    text?: string | null;
    /** pointer: down/up/move; key: down/up/press. */
    type?: "down" | "up" | "move" | "press" | null;
    /** In frame pixels. */
    x?: number | null;
    y?: number | null;
  })[];
  viewId: string;
}

/** `host.view.input` result. */
export interface HostViewInputResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `host.view.start` params. Core -> browser: start the view of a step's tab (B6). */
export interface HostViewStartParams {
  maxFps?: number;
  maxWidth?: number;
  quality?: number;
  stepId: string;
  viewId: string;
}

/** `host.view.start` result. */
export interface HostViewStartResult {
  height: number;
  width: number;
}

/** `host.view.stop` params. Core -> browser (notification): stop a view. */
export interface HostViewStopParams {
  viewId: string;
}

/** `host.view.stop` result. */
export interface HostViewStopResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `integration.install` params. Install the hook entries into a CLI's config; human connection only (1.73.0). */
export interface IntegrationInstallParams {
  cli: "claude" | "codex" | "cursor" | "agy" | "all";
}

/** `integration.install` result. */
export interface IntegrationInstallResult {
  changedFiles?: string[];
  integrations?: ({
    cli: "claude" | "codex" | "cursor" | "agy";
    /** The CLI itself is on this machine. */
    cliInstalled?: boolean;
    /** Why modified/outdated, one line. */
    detail?: string | null;
    files?: ({
      exists?: boolean;
      /** A file the integration edits. */
      path: string;
    })[];
    label: string;
    /** not-installed, current, outdated or modified. */
    state: "not-installed" | "current" | "outdated" | "modified";
    /** Installed hook version, if any. */
    version?: string | null;
  })[];
}

/** `integration.list` params. Hook integration status per CLI (1.73.0, cliIntegrations). */
export type IntegrationListParams = Record<string, unknown>;

/** `integration.list` result. */
export interface IntegrationListResult {
  integrations?: ({
    cli: "claude" | "codex" | "cursor" | "agy";
    /** The CLI itself is on this machine. */
    cliInstalled?: boolean;
    /** Why modified/outdated, one line. */
    detail?: string | null;
    files?: ({
      exists?: boolean;
      /** A file the integration edits. */
      path: string;
    })[];
    label: string;
    /** not-installed, current, outdated or modified. */
    state: "not-installed" | "current" | "outdated" | "modified";
    /** Installed hook version, if any. */
    version?: string | null;
  })[];
}

/** `integration.uninstall` params. Remove exactly what install added; human connection only (1.73.0). */
export interface IntegrationUninstallParams {
  cli: "claude" | "codex" | "cursor" | "agy" | "all";
}

/** `integration.uninstall` result. */
export interface IntegrationUninstallResult {
  changedFiles?: string[];
  integrations?: ({
    cli: "claude" | "codex" | "cursor" | "agy";
    /** The CLI itself is on this machine. */
    cliInstalled?: boolean;
    /** Why modified/outdated, one line. */
    detail?: string | null;
    files?: ({
      exists?: boolean;
      /** A file the integration edits. */
      path: string;
    })[];
    label: string;
    /** not-installed, current, outdated or modified. */
    state: "not-installed" | "current" | "outdated" | "modified";
    /** Installed hook version, if any. */
    version?: string | null;
  })[];
}

/** `jarvis.agenda.close` params. Mark an agenda item done with an optional outcome. Local person only (jarvisAgenda). */
export interface JarvisAgendaCloseParams {
  id: string;
  outcome?: string | null;
}

/** `jarvis.agenda.close` result. */
export interface JarvisAgendaCloseResult {
  action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose";
  actionable?: boolean;
  createdAt: string;
  createdBy: "person" | "jarvis";
  detail?: string;
  dueAt?: string | null;
  editedAt: string;
  editedBy: "person" | "jarvis";
  history?: ({
    /** When the change was recorded, in UTC. */
    at: string;
    by: "person" | "jarvis";
    /** Related ledger records. */
    ledgerIds?: string[];
    /** A check, note or outcome. */
    note?: string | null;
    operation: "create" | "update" | "close";
    /** The status after the change. */
    status: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
    /** M90: Jarvis wrote this note after reading untrusted content (mail, MCP results, agent output); it is shown to Jarvis as untrusted from then on. */
    untrusted?: boolean | null;
  })[];
  id: string;
  jobId?: string | null;
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other";
  nextCheckAt?: string | null;
  /** The associated project is hidden from Jarvis. */
  paused?: boolean;
  /** Canonical project root. */
  project?: string | null;
  sessionId?: string | null;
  source: "person" | "jarvis" | "loop" | "request" | "briefing" | "schedule" | "calendar" | "mail" | "news" | "mcp";
  status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
  title: string;
  /** Server-selected tool profile. */
  tools?: string;
  watch?: Record<string, unknown> | null;
}

/** `jarvis.agenda.create` params. Create a person-owned agenda item. Local person only (jarvisAgenda). */
export interface JarvisAgendaCreateParams {
  action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose";
  actionable?: boolean;
  /** Clipped to 2,000 characters. */
  detail?: string;
  dueAt?: string | null;
  jobId?: string | null;
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other";
  ledgerIds?: string[];
  nextCheckAt?: string | null;
  note?: string | null;
  /** Project root, name or alias. */
  project?: string | null;
  sessionId?: string | null;
  /** Clipped to 160 characters. */
  title: string;
  watch?: Record<string, unknown> | null;
}

/** `jarvis.agenda.create` result. */
export interface JarvisAgendaCreateResult {
  action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose";
  actionable?: boolean;
  createdAt: string;
  createdBy: "person" | "jarvis";
  detail?: string;
  dueAt?: string | null;
  editedAt: string;
  editedBy: "person" | "jarvis";
  history?: ({
    /** When the change was recorded, in UTC. */
    at: string;
    by: "person" | "jarvis";
    /** Related ledger records. */
    ledgerIds?: string[];
    /** A check, note or outcome. */
    note?: string | null;
    operation: "create" | "update" | "close";
    /** The status after the change. */
    status: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
    /** M90: Jarvis wrote this note after reading untrusted content (mail, MCP results, agent output); it is shown to Jarvis as untrusted from then on. */
    untrusted?: boolean | null;
  })[];
  id: string;
  jobId?: string | null;
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other";
  nextCheckAt?: string | null;
  /** The associated project is hidden from Jarvis. */
  paused?: boolean;
  /** Canonical project root. */
  project?: string | null;
  sessionId?: string | null;
  source: "person" | "jarvis" | "loop" | "request" | "briefing" | "schedule" | "calendar" | "mail" | "news" | "mcp";
  status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
  title: string;
  /** Server-selected tool profile. */
  tools?: string;
  watch?: Record<string, unknown> | null;
}

/** `jarvis.agenda.get` params. Get one agenda item and its history. People only, a remote web login too (jarvisAgenda). */
export interface JarvisAgendaGetParams {
  id: string;
}

/** `jarvis.agenda.get` result. */
export interface JarvisAgendaGetResult {
  action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose";
  actionable?: boolean;
  createdAt: string;
  createdBy: "person" | "jarvis";
  detail?: string;
  dueAt?: string | null;
  editedAt: string;
  editedBy: "person" | "jarvis";
  history?: ({
    /** When the change was recorded, in UTC. */
    at: string;
    by: "person" | "jarvis";
    /** Related ledger records. */
    ledgerIds?: string[];
    /** A check, note or outcome. */
    note?: string | null;
    operation: "create" | "update" | "close";
    /** The status after the change. */
    status: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
    /** M90: Jarvis wrote this note after reading untrusted content (mail, MCP results, agent output); it is shown to Jarvis as untrusted from then on. */
    untrusted?: boolean | null;
  })[];
  id: string;
  jobId?: string | null;
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other";
  nextCheckAt?: string | null;
  /** The associated project is hidden from Jarvis. */
  paused?: boolean;
  /** Canonical project root. */
  project?: string | null;
  sessionId?: string | null;
  source: "person" | "jarvis" | "loop" | "request" | "briefing" | "schedule" | "calendar" | "mail" | "news" | "mcp";
  status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
  title: string;
  /** Server-selected tool profile. */
  tools?: string;
  watch?: Record<string, unknown> | null;
}

/** `jarvis.agenda.list` params. List agenda items, including paused items. People only, a remote web login too (jarvisAgenda). */
export interface JarvisAgendaListParams {
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other" | null;
  /** Project root, name or alias. */
  project?: string | null;
  status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped" | null;
}

/** `jarvis.agenda.list` result. */
export interface JarvisAgendaListResult {
  items: ({
    action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose";
    actionable?: boolean;
    createdAt: string;
    createdBy: "person" | "jarvis";
    detail?: string;
    dueAt?: string | null;
    editedAt: string;
    editedBy: "person" | "jarvis";
    history?: ({
      /** When the change was recorded, in UTC. */
      at: string;
      by: "person" | "jarvis";
      /** Related ledger records. */
      ledgerIds?: string[];
      /** A check, note or outcome. */
      note?: string | null;
      operation: "create" | "update" | "close";
      /** The status after the change. */
      status: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
      /** M90: Jarvis wrote this note after reading untrusted content (mail, MCP results, agent output); it is shown to Jarvis as untrusted from then on. */
      untrusted?: boolean | null;
    })[];
    id: string;
    jobId?: string | null;
    kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other";
    nextCheckAt?: string | null;
    /** The associated project is hidden from Jarvis. */
    paused?: boolean;
    /** Canonical project root. */
    project?: string | null;
    sessionId?: string | null;
    source: "person" | "jarvis" | "loop" | "request" | "briefing" | "schedule" | "calendar" | "mail" | "news" | "mcp";
    status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
    title: string;
    /** Server-selected tool profile. */
    tools?: string;
    watch?: Record<string, unknown> | null;
  })[];
}

/** `jarvis.agenda.update` params. Edit an agenda item or append a note. Local person only (jarvisAgenda). */
export interface JarvisAgendaUpdateParams {
  action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose" | null;
  actionable?: boolean | null;
  detail?: string | null;
  dueAt?: string | null;
  id: string;
  jobId?: string | null;
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other" | null;
  ledgerIds?: string[];
  nextCheckAt?: string | null;
  note?: string | null;
  project?: string | null;
  sessionId?: string | null;
  status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped" | null;
  title?: string | null;
  watch?: Record<string, unknown> | null;
}

/** `jarvis.agenda.update` result. */
export interface JarvisAgendaUpdateResult {
  action?: "follow_up" | "ask_agent" | "ask_person" | "watch" | "report" | "digest" | "remind" | "prepare" | "person_task" | "run" | "propose";
  actionable?: boolean;
  createdAt: string;
  createdBy: "person" | "jarvis";
  detail?: string;
  dueAt?: string | null;
  editedAt: string;
  editedBy: "person" | "jarvis";
  history?: ({
    /** When the change was recorded, in UTC. */
    at: string;
    by: "person" | "jarvis";
    /** Related ledger records. */
    ledgerIds?: string[];
    /** A check, note or outcome. */
    note?: string | null;
    operation: "create" | "update" | "close";
    /** The status after the change. */
    status: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
    /** M90: Jarvis wrote this note after reading untrusted content (mail, MCP results, agent output); it is shown to Jarvis as untrusted from then on. */
    untrusted?: boolean | null;
  })[];
  id: string;
  jobId?: string | null;
  kind?: "project" | "calendar" | "mail" | "news" | "recurring" | "mcp" | "other";
  nextCheckAt?: string | null;
  /** The associated project is hidden from Jarvis. */
  paused?: boolean;
  /** Canonical project root. */
  project?: string | null;
  sessionId?: string | null;
  source: "person" | "jarvis" | "loop" | "request" | "briefing" | "schedule" | "calendar" | "mail" | "news" | "mcp";
  status?: "open" | "waiting_person" | "waiting_agent" | "done" | "dropped";
  title: string;
  /** Server-selected tool profile. */
  tools?: string;
  watch?: Record<string, unknown> | null;
}

/** `jarvis.briefing.get` params. Jarvis mode (1.53.0, WP8): the periodic briefing's settings and next run. */
export type JarvisBriefingGetParams = Record<string, unknown>;

/** `jarvis.briefing.get` result. */
export interface JarvisBriefingGetResult {
  /** jarvis.briefing.enabled. */
  enabled?: boolean;
  /** What to cover, as the person said it (adjusted in conversation). */
  instructions?: string;
  /** Scheduler job that runs it, while enabled. */
  jobId?: string | null;
  /** UTC ISO time of the next run. */
  nextRunAt?: string | null;
  /** Per-project briefings (capability jarvisProjectBriefings, §6). */
  projects?: ({
    /** Off keeps the entry but runs nothing. */
    enabled?: boolean;
    /** False while the project is hidden from Jarvis: its runs are skipped. */
    exposed?: boolean;
    /** The person's words for this briefing. */
    instructions?: string;
    /** Scheduler job, with its own schedule. */
    jobId?: string | null;
    /** The project's name as Jarvis shows it. */
    name: string;
    /** UTC ISO time of the next run. */
    nextRunAt?: string | null;
    /** Canonical project root (the key). */
    project: string;
    /** Cron expression of its own briefing; null = a block inside the global briefing. */
    schedule?: string | null;
    /** What it covers (mail and calendar stay in the global briefing). */
    sections?: ("sessions" | "waiting" | "changes" | "todos")[];
    /** IANA zone; null = the daemon's. */
    timezone?: string | null;
  })[];
  /** Cron expression, daemon-local time. */
  schedule?: string;
  /** What it covers; mail and calendar only count while a mail or calendar preset is connected. */
  sections?: ("sessions" | "waiting" | "todos" | "mail" | "calendar")[];
  /** IANA zone the schedule is read in; null = the daemon's. */
  timezone?: string | null;
}

/** `jarvis.briefing.set` params. Jarvis mode (1.53.0, WP8): turn the periodic briefing on or off, or change it. A remote web login may only turn it off ({enabled: false}; anything else is jarvis_person_only, details {reason: local_only, what: 'briefing'}, 1.55.0). */
export interface JarvisBriefingSetParams {
  /** Omitted keeps the current value. */
  enabled?: boolean | null;
  /** Omitted keeps it. */
  instructions?: string | null;
  /** Project root, name or alias: the call changes that project's own briefing (created when new, on) instead of the global one (jarvisProjectBriefings). */
  project?: string | null;
  /** With project: delete the project's briefing entry. */
  remove?: boolean | null;
  /** Cron expression; omitted keeps it. With project: '' makes the project's briefing a block inside the global one. */
  schedule?: string | null;
  /** Omitted keeps them. 'changes' counts for a project's briefing only. */
  sections?: ("sessions" | "waiting" | "todos" | "mail" | "calendar" | "sessions" | "waiting" | "changes" | "todos")[] | null;
  /** IANA zone; '' clears it (daemon-local); omitted keeps it. */
  timezone?: string | null;
}

/** `jarvis.briefing.set` result. */
export interface JarvisBriefingSetResult {
  /** jarvis.briefing.enabled. */
  enabled?: boolean;
  /** What to cover, as the person said it (adjusted in conversation). */
  instructions?: string;
  /** Scheduler job that runs it, while enabled. */
  jobId?: string | null;
  /** UTC ISO time of the next run. */
  nextRunAt?: string | null;
  /** Per-project briefings (capability jarvisProjectBriefings, §6). */
  projects?: ({
    /** Off keeps the entry but runs nothing. */
    enabled?: boolean;
    /** False while the project is hidden from Jarvis: its runs are skipped. */
    exposed?: boolean;
    /** The person's words for this briefing. */
    instructions?: string;
    /** Scheduler job, with its own schedule. */
    jobId?: string | null;
    /** The project's name as Jarvis shows it. */
    name: string;
    /** UTC ISO time of the next run. */
    nextRunAt?: string | null;
    /** Canonical project root (the key). */
    project: string;
    /** Cron expression of its own briefing; null = a block inside the global briefing. */
    schedule?: string | null;
    /** What it covers (mail and calendar stay in the global briefing). */
    sections?: ("sessions" | "waiting" | "changes" | "todos")[];
    /** IANA zone; null = the daemon's. */
    timezone?: string | null;
  })[];
  /** Cron expression, daemon-local time. */
  schedule?: string;
  /** What it covers; mail and calendar only count while a mail or calendar preset is connected. */
  sections?: ("sessions" | "waiting" | "todos" | "mail" | "calendar")[];
  /** IANA zone the schedule is read in; null = the daemon's. */
  timezone?: string | null;
}

/** `jarvis.browser.clearProfile` params. Reset Jarvis's browser (M90 §7.5, capability browserProfileClear): stops it (its browser sessions end), then deletes exactly its profile, its Playwright fallback profile and the record of its logins: every site is logged out. key 'jarvis'. A local person only. */
export type JarvisBrowserClearProfileParams = Record<string, unknown>;

/** `jarvis.browser.clearProfile` result. */
export interface JarvisBrowserClearProfileResult {
  /** The profile key: a root session id, job-<id>, or 'jarvis'. */
  key: string;
  /** Why busy or pending. */
  reason?: string | null;
  /** 'cleared': the profile folder is gone (or there was none). 'busy': a browser still holds it (its process did not stop, or another process holds the profile lock); 'pending': the delete failed. Both are kept and retried by core until the folder goes. */
  state: "cleared" | "busy" | "pending";
}

/** `jarvis.browser.start` params. Jarvis's headless browser (M90 §7.2): start it now (it also starts on demand). Clears a 'failed' state after two crashes. Fails with unavailable and the reason when no usable snowpea browser is installed. A local person only: it runs an executable. */
export type JarvisBrowserStartParams = Record<string, unknown>;

/** `jarvis.browser.start` result. */
export interface JarvisBrowserStartResult {
  /** Sites with a login (filled by the hand-off, WP8). */
  logins?: ({
    /** When it was last handed over (ISO). */
    at?: string | null;
    /** A site Jarvis's browser has a login for. */
    origin: string;
  })[];
  /** Process id while it runs. */
  pid?: number | null;
  /** Jarvis's browser profile. */
  profile: {
    /** Jarvis's browser profile folder (never read by agents). */
    path: string;
    /** Its size on disk. */
    sizeMB?: number;
  };
  /** What the Jarvis browser runs on: the snowpea browser, or none usable. */
  provider: "snowpea" | "chromium" | "none";
  /** Why it is not running or usable: 'not_installed', 'incompatible', 'off', 'chromium', 'profile_busy', 'not_ready', 'launch_failed', 'bad_path', 'idle', or a crash text. */
  reason?: string | null;
  /** Where the executable came from: the module core installed, the full browser's locator file, or jarvis.browser.path. */
  source?: "module" | "locator" | "path" | null;
  /** 'ready' (running), 'starting', 'stopping', 'stopped' (can start on demand), 'crashed' (exited; restarts once on demand), 'failed' (crashed twice in 10 minutes: only jarvis.browser.start or a daemon restart retries), 'unavailable' (reason says why). */
  state: "starting" | "ready" | "stopping" | "stopped" | "crashed" | "failed" | "unavailable";
  /** The browser's version, when known. */
  version?: string | null;
}

/** `jarvis.browser.status` params. Jarvis's headless browser (M90 §7.2, capability jarvisBrowser): whether it runs, what it runs on and why not. People only; a remote web login may read it. */
export type JarvisBrowserStatusParams = Record<string, unknown>;

/** `jarvis.browser.status` result. */
export interface JarvisBrowserStatusResult {
  /** Sites with a login (filled by the hand-off, WP8). */
  logins?: ({
    /** When it was last handed over (ISO). */
    at?: string | null;
    /** A site Jarvis's browser has a login for. */
    origin: string;
  })[];
  /** Process id while it runs. */
  pid?: number | null;
  /** Jarvis's browser profile. */
  profile: {
    /** Jarvis's browser profile folder (never read by agents). */
    path: string;
    /** Its size on disk. */
    sizeMB?: number;
  };
  /** What the Jarvis browser runs on: the snowpea browser, or none usable. */
  provider: "snowpea" | "chromium" | "none";
  /** Why it is not running or usable: 'not_installed', 'incompatible', 'off', 'chromium', 'profile_busy', 'not_ready', 'launch_failed', 'bad_path', 'idle', or a crash text. */
  reason?: string | null;
  /** Where the executable came from: the module core installed, the full browser's locator file, or jarvis.browser.path. */
  source?: "module" | "locator" | "path" | null;
  /** 'ready' (running), 'starting', 'stopping', 'stopped' (can start on demand), 'crashed' (exited; restarts once on demand), 'failed' (crashed twice in 10 minutes: only jarvis.browser.start or a daemon restart retries), 'unavailable' (reason says why). */
  state: "starting" | "ready" | "stopping" | "stopped" | "crashed" | "failed" | "unavailable";
  /** The browser's version, when known. */
  version?: string | null;
}

/** `jarvis.browser.stop` params. Jarvis's headless browser (M90 §7.2): stop it (SIGTERM, then SIGKILL of its process group after 5 s). Its Jarvis browser sessions end. People only. */
export type JarvisBrowserStopParams = Record<string, unknown>;

/** `jarvis.browser.stop` result. */
export interface JarvisBrowserStopResult {
  /** Sites with a login (filled by the hand-off, WP8). */
  logins?: ({
    /** When it was last handed over (ISO). */
    at?: string | null;
    /** A site Jarvis's browser has a login for. */
    origin: string;
  })[];
  /** Process id while it runs. */
  pid?: number | null;
  /** Jarvis's browser profile. */
  profile: {
    /** Jarvis's browser profile folder (never read by agents). */
    path: string;
    /** Its size on disk. */
    sizeMB?: number;
  };
  /** What the Jarvis browser runs on: the snowpea browser, or none usable. */
  provider: "snowpea" | "chromium" | "none";
  /** Why it is not running or usable: 'not_installed', 'incompatible', 'off', 'chromium', 'profile_busy', 'not_ready', 'launch_failed', 'bad_path', 'idle', or a crash text. */
  reason?: string | null;
  /** Where the executable came from: the module core installed, the full browser's locator file, or jarvis.browser.path. */
  source?: "module" | "locator" | "path" | null;
  /** 'ready' (running), 'starting', 'stopping', 'stopped' (can start on demand), 'crashed' (exited; restarts once on demand), 'failed' (crashed twice in 10 minutes: only jarvis.browser.start or a daemon restart retries), 'unavailable' (reason says why). */
  state: "starting" | "ready" | "stopping" | "stopped" | "crashed" | "failed" | "unavailable";
  /** The browser's version, when known. */
  version?: string | null;
}

/** `jarvis.decision.correct` params. 'Correct this' on one of Jarvis's direct answers: the correction goes to the agent (steered, or as a new turn), is ledgered, Jarvis is told and learns; a cited record is revoked, narrowed or kept, and disabled after two corrections. People only (jarvisPrecedents). */
export interface JarvisDecisionCorrectParams {
  /** The ledger id of Jarvis's direct answer ('jl-…'). */
  ledgerId: string;
  /** When the answer cited a decision record: revoke it, narrow it (its scope one step: global -> this project, project -> this session) or keep it (this case was different). Left out: the result asks (askPrecedent). */
  precedentAction?: "revoke" | "narrow" | "keep" | null;
  /** The person's correction (at most 2,000 characters); sent to the agent. */
  text: string;
}

/** `jarvis.decision.correct` result. */
export interface JarvisDecisionCorrectResult {
  /** The answer cited a record and no precedentAction was given: ask the person to revoke, narrow or keep it (jarvis.decisions.revoke/update). */
  askPrecedent?: boolean;
  /** The correction's ledger id. */
  correctionId: string;
  /** steered into the running turn, started a turn, or none (session gone). */
  delivered: "steered" | "started" | "none";
  /** The cited record as it stands after the correction. */
  precedent?: {
    /** Two corrections disable it. */
    corrections?: number;
    createdAt: string;
    /** Past expiresAt: it matches nothing. */
    expired?: boolean;
    /** UTC ISO; null: never. */
    expiresAt?: string | null;
    /** 'dr-…'. */
    id: string;
    kind: "question" | "approval";
    lastUsedAt?: string | null;
    /** What a decision record matches; the server checks it on structured fields only (M90 §18.6). Question fields for kind 'question', approval fields for 'approval'. */
    match: {
      /** Question: the recorded answer; Jarvis's must equal it. */
      answers?: ({
        /** Labels the human picked, in the order offered. */
        selected?: string[];
        /** Free text, for 'Other' or no options. */
        text?: string | null;
      })[] | null;
      /** Approval: the engine's verdict class (never a guarded or 'never' one). */
      classification?: "risky" | null;
      /** Approval: this exact command. */
      command?: string | null;
      /** Approval: commands starting with this prefix and a space (a plain command line: no ; & | ` $ < > or newline after it). */
      commandPrefix?: string | null;
      /** Approval: the recorded decision; Jarvis's must equal it. */
      decision?: "allow" | "deny" | null;
      /** Question: hash of the headers and questions exactly as sent (no case, spacing or Unicode folding) and of optionsDigest; an exact match compares it. */
      fingerprint?: string | null;
      /** Question: each question's normalised option labels. */
      options?: string[][] | null;
      /** Question: hash of every option exactly as sent (label, description, preview) and the multi, allowOther and secret switches. A re-worded match (similar) needs it equal; a record without it matches only exactly. */
      optionsDigest?: string | null;
      /** Approval: this path, or anything under it (inside the scope's project). */
      path?: string | null;
      /** Question: the normalised question texts, in order. */
      questions?: string[] | null;
      /** Question: also match a re-worded question (token Jaccard >= 0.7 per question) with the identical option sets. */
      similar?: boolean;
      /** Approval: the tool name. */
      tool?: string | null;
    };
    scope: "session" | "project" | "global";
    /** Where a decision record came from: always a person's own act. */
    source: {
      /** UTC ISO time it was created. */
      at: string;
      /** The person's surface that created it. */
      by: string;
      /** proposal: the person's human-turn message (turn) id. */
      messageRef?: string | null;
      proposalId?: string | null;
      requestId?: string | null;
      /** answer: a relayed request answered with 'remember'; proposal: a confirmed decision_record proposal quoting the person's message. */
      type: "answer" | "proposal";
    };
    state?: "active" | "revoked" | "disabled";
    stateAt?: string | null;
    stateBy?: string | null;
    /** The person's decision in the person's own words. */
    statement: string;
    /** session: the session id; project: the project root. */
    target?: string | null;
    uses?: number;
  } | null;
}

/** `jarvis.decisions.list` params. The person's decision records (precedents Jarvis may cite) and Jarvis's direct-answer accuracy over 30 days. People only, a remote web login too (jarvisPrecedents). */
export interface JarvisDecisionsListParams {
  /** Only this scope. */
  scope?: "session" | "project" | "global" | null;
  /** Only records in this state. */
  state?: "active" | "revoked" | "disabled" | null;
}

/** `jarvis.decisions.list` result. */
export interface JarvisDecisionsListResult {
  /** Newest first. */
  records?: ({
    /** Two corrections disable it. */
    corrections?: number;
    createdAt: string;
    /** Past expiresAt: it matches nothing. */
    expired?: boolean;
    /** UTC ISO; null: never. */
    expiresAt?: string | null;
    /** 'dr-…'. */
    id: string;
    kind: "question" | "approval";
    lastUsedAt?: string | null;
    /** What a decision record matches; the server checks it on structured fields only (M90 §18.6). Question fields for kind 'question', approval fields for 'approval'. */
    match: {
      /** Question: the recorded answer; Jarvis's must equal it. */
      answers?: ({
        /** Labels the human picked, in the order offered. */
        selected?: string[];
        /** Free text, for 'Other' or no options. */
        text?: string | null;
      })[] | null;
      /** Approval: the engine's verdict class (never a guarded or 'never' one). */
      classification?: "risky" | null;
      /** Approval: this exact command. */
      command?: string | null;
      /** Approval: commands starting with this prefix and a space (a plain command line: no ; & | ` $ < > or newline after it). */
      commandPrefix?: string | null;
      /** Approval: the recorded decision; Jarvis's must equal it. */
      decision?: "allow" | "deny" | null;
      /** Question: hash of the headers and questions exactly as sent (no case, spacing or Unicode folding) and of optionsDigest; an exact match compares it. */
      fingerprint?: string | null;
      /** Question: each question's normalised option labels. */
      options?: string[][] | null;
      /** Question: hash of every option exactly as sent (label, description, preview) and the multi, allowOther and secret switches. A re-worded match (similar) needs it equal; a record without it matches only exactly. */
      optionsDigest?: string | null;
      /** Approval: this path, or anything under it (inside the scope's project). */
      path?: string | null;
      /** Question: the normalised question texts, in order. */
      questions?: string[] | null;
      /** Question: also match a re-worded question (token Jaccard >= 0.7 per question) with the identical option sets. */
      similar?: boolean;
      /** Approval: the tool name. */
      tool?: string | null;
    };
    scope: "session" | "project" | "global";
    /** Where a decision record came from: always a person's own act. */
    source: {
      /** UTC ISO time it was created. */
      at: string;
      /** The person's surface that created it. */
      by: string;
      /** proposal: the person's human-turn message (turn) id. */
      messageRef?: string | null;
      proposalId?: string | null;
      requestId?: string | null;
      /** answer: a relayed request answered with 'remember'; proposal: a confirmed decision_record proposal quoting the person's message. */
      type: "answer" | "proposal";
    };
    state?: "active" | "revoked" | "disabled";
    stateAt?: string | null;
    stateBy?: string | null;
    /** The person's decision in the person's own words. */
    statement: string;
    /** session: the session id; project: the project root. */
    target?: string | null;
    uses?: number;
  })[];
  /** Jarvis's direct-answer accuracy (M90 §18.7): answers without a correction / all. */
  stats: {
    /** (answers - corrected) / answers; null with no answers. */
    accuracy?: number | null;
    answers: number;
    /** 'approval' and 'question'. */
    byKind?: Record<string, {
      /** Direct answers by Jarvis (approvals and questions). */
      answers: number;
      /** Of those, how many the person corrected. */
      corrected: number;
    }>;
    corrected: number;
    /** The window, in days (30). */
    days: number;
    /** Answers that cited a record. */
    precedentAnswers?: number;
  };
}

/** `jarvis.decisions.revoke` params. Revoke a decision record: Jarvis may no longer cite it. People only (jarvisPrecedents). */
export interface JarvisDecisionsRevokeParams {
  /** The record ('dr-…'). */
  id: string;
}

/** `jarvis.decisions.revoke` result. */
export interface JarvisDecisionsRevokeResult {
  /** Two corrections disable it. */
  corrections?: number;
  createdAt: string;
  /** Past expiresAt: it matches nothing. */
  expired?: boolean;
  /** UTC ISO; null: never. */
  expiresAt?: string | null;
  /** 'dr-…'. */
  id: string;
  kind: "question" | "approval";
  lastUsedAt?: string | null;
  /** What a decision record matches; the server checks it on structured fields only (M90 §18.6). Question fields for kind 'question', approval fields for 'approval'. */
  match: {
    /** Question: the recorded answer; Jarvis's must equal it. */
    answers?: ({
      /** Labels the human picked, in the order offered. */
      selected?: string[];
      /** Free text, for 'Other' or no options. */
      text?: string | null;
    })[] | null;
    /** Approval: the engine's verdict class (never a guarded or 'never' one). */
    classification?: "risky" | null;
    /** Approval: this exact command. */
    command?: string | null;
    /** Approval: commands starting with this prefix and a space (a plain command line: no ; & | ` $ < > or newline after it). */
    commandPrefix?: string | null;
    /** Approval: the recorded decision; Jarvis's must equal it. */
    decision?: "allow" | "deny" | null;
    /** Question: hash of the headers and questions exactly as sent (no case, spacing or Unicode folding) and of optionsDigest; an exact match compares it. */
    fingerprint?: string | null;
    /** Question: each question's normalised option labels. */
    options?: string[][] | null;
    /** Question: hash of every option exactly as sent (label, description, preview) and the multi, allowOther and secret switches. A re-worded match (similar) needs it equal; a record without it matches only exactly. */
    optionsDigest?: string | null;
    /** Approval: this path, or anything under it (inside the scope's project). */
    path?: string | null;
    /** Question: the normalised question texts, in order. */
    questions?: string[] | null;
    /** Question: also match a re-worded question (token Jaccard >= 0.7 per question) with the identical option sets. */
    similar?: boolean;
    /** Approval: the tool name. */
    tool?: string | null;
  };
  scope: "session" | "project" | "global";
  /** Where a decision record came from: always a person's own act. */
  source: {
    /** UTC ISO time it was created. */
    at: string;
    /** The person's surface that created it. */
    by: string;
    /** proposal: the person's human-turn message (turn) id. */
    messageRef?: string | null;
    proposalId?: string | null;
    requestId?: string | null;
    /** answer: a relayed request answered with 'remember'; proposal: a confirmed decision_record proposal quoting the person's message. */
    type: "answer" | "proposal";
  };
  state?: "active" | "revoked" | "disabled";
  stateAt?: string | null;
  stateBy?: string | null;
  /** The person's decision in the person's own words. */
  statement: string;
  /** session: the session id; project: the project root. */
  target?: string | null;
  uses?: number;
}

/** `jarvis.decisions.update` params. Narrow a decision record (scope, expiry, match); widening is a new record. People only; a 'global' record a local person only (jarvisPrecedents). */
export interface JarvisDecisionsUpdateParams {
  /** An earlier expiry (UTC ISO); never later than the current one. */
  expiresAt?: string | null;
  id: string;
  /** A tighter match: similar off, a commandPrefix replaced by an exact command it covers, a path under the old one. Fields left out keep their value. */
  match?: {
    /** Question: the recorded answer; Jarvis's must equal it. */
    answers?: ({
      /** Labels the human picked, in the order offered. */
      selected?: string[];
      /** Free text, for 'Other' or no options. */
      text?: string | null;
    })[] | null;
    /** Approval: the engine's verdict class (never a guarded or 'never' one). */
    classification?: "risky" | null;
    /** Approval: this exact command. */
    command?: string | null;
    /** Approval: commands starting with this prefix and a space (a plain command line: no ; & | ` $ < > or newline after it). */
    commandPrefix?: string | null;
    /** Approval: the recorded decision; Jarvis's must equal it. */
    decision?: "allow" | "deny" | null;
    /** Question: hash of the headers and questions exactly as sent (no case, spacing or Unicode folding) and of optionsDigest; an exact match compares it. */
    fingerprint?: string | null;
    /** Question: each question's normalised option labels. */
    options?: string[][] | null;
    /** Question: hash of every option exactly as sent (label, description, preview) and the multi, allowOther and secret switches. A re-worded match (similar) needs it equal; a record without it matches only exactly. */
    optionsDigest?: string | null;
    /** Approval: this path, or anything under it (inside the scope's project). */
    path?: string | null;
    /** Question: the normalised question texts, in order. */
    questions?: string[] | null;
    /** Question: also match a re-worded question (token Jaccard >= 0.7 per question) with the identical option sets. */
    similar?: boolean;
    /** Approval: the tool name. */
    tool?: string | null;
  } | null;
  /** A narrower scope: global -> project -> session. */
  scope?: "session" | "project" | "global" | null;
  /** With scope: the project root (inside the old project) or the session id. */
  target?: string | null;
}

/** `jarvis.decisions.update` result. */
export interface JarvisDecisionsUpdateResult {
  /** Two corrections disable it. */
  corrections?: number;
  createdAt: string;
  /** Past expiresAt: it matches nothing. */
  expired?: boolean;
  /** UTC ISO; null: never. */
  expiresAt?: string | null;
  /** 'dr-…'. */
  id: string;
  kind: "question" | "approval";
  lastUsedAt?: string | null;
  /** What a decision record matches; the server checks it on structured fields only (M90 §18.6). Question fields for kind 'question', approval fields for 'approval'. */
  match: {
    /** Question: the recorded answer; Jarvis's must equal it. */
    answers?: ({
      /** Labels the human picked, in the order offered. */
      selected?: string[];
      /** Free text, for 'Other' or no options. */
      text?: string | null;
    })[] | null;
    /** Approval: the engine's verdict class (never a guarded or 'never' one). */
    classification?: "risky" | null;
    /** Approval: this exact command. */
    command?: string | null;
    /** Approval: commands starting with this prefix and a space (a plain command line: no ; & | ` $ < > or newline after it). */
    commandPrefix?: string | null;
    /** Approval: the recorded decision; Jarvis's must equal it. */
    decision?: "allow" | "deny" | null;
    /** Question: hash of the headers and questions exactly as sent (no case, spacing or Unicode folding) and of optionsDigest; an exact match compares it. */
    fingerprint?: string | null;
    /** Question: each question's normalised option labels. */
    options?: string[][] | null;
    /** Question: hash of every option exactly as sent (label, description, preview) and the multi, allowOther and secret switches. A re-worded match (similar) needs it equal; a record without it matches only exactly. */
    optionsDigest?: string | null;
    /** Approval: this path, or anything under it (inside the scope's project). */
    path?: string | null;
    /** Question: the normalised question texts, in order. */
    questions?: string[] | null;
    /** Question: also match a re-worded question (token Jaccard >= 0.7 per question) with the identical option sets. */
    similar?: boolean;
    /** Approval: the tool name. */
    tool?: string | null;
  };
  scope: "session" | "project" | "global";
  /** Where a decision record came from: always a person's own act. */
  source: {
    /** UTC ISO time it was created. */
    at: string;
    /** The person's surface that created it. */
    by: string;
    /** proposal: the person's human-turn message (turn) id. */
    messageRef?: string | null;
    proposalId?: string | null;
    requestId?: string | null;
    /** answer: a relayed request answered with 'remember'; proposal: a confirmed decision_record proposal quoting the person's message. */
    type: "answer" | "proposal";
  };
  state?: "active" | "revoked" | "disabled";
  stateAt?: string | null;
  stateBy?: string | null;
  /** The person's decision in the person's own words. */
  statement: string;
  /** session: the session id; project: the project root. */
  target?: string | null;
  uses?: number;
}

/** `jarvis.delegation.list` params. Jarvis mode (1.53.0, WP2): delegation grants in force. */
export interface JarvisDelegationListParams {
  /** Also list expired and revoked grants. */
  includeExpired?: boolean;
  /** Only this scope. */
  scope?: "session" | "project" | "global" | null;
  /** Only grants for this project root or session. */
  target?: string | null;
}

/** `jarvis.delegation.list` result. */
export interface JarvisDelegationListResult {
  /** jarvis.delegation.default. */
  default?: "staged" | "full";
  /** Newest first. */
  grants?: ({
    /** Guarded classes Jarvis may decide under this grant; never on a global grant in v1. */
    allow?: ("deploy" | "outside_destructive" | "secret_send")[];
    /** UTC ISO expiry; null means until revoked (a session grant also ends with its session). */
    expiresAt?: string | null;
    /** UTC ISO time. */
    grantedAt: string;
    /** Surface of the person who confirmed it ('ide', 'tui', 'web', 'telegram', ...). */
    grantedBy: string;
    /** Grant id. */
    id: string;
    /** staged or full. */
    level: "staged" | "full";
    /** Free text the person or proposal gave. */
    note?: string;
    /** jarvis when it came from Jarvis's delegation_set proposal. */
    proposedBy?: "person" | "jarvis";
    /** 1.56.0: given from a remote web login (re-authenticated with the remote password, settings jarvis.delegation.remoteGrant on): session or project, no guarded classes, ends within 24 h. */
    remoteLogin?: boolean;
    /** global, project or session; the most specific wins. */
    scope: "session" | "project" | "global";
    /** Project root for 'project'; session id (or 'ext:<cli>:<id>') for 'session'; null for 'global'. */
    target?: string | null;
  })[];
}

/** `jarvis.delegation.revoke` params. Jarvis mode (1.53.0, WP2): revoke a grant at once. */
export interface JarvisDelegationRevokeParams {
  /** Grant to revoke. */
  id: string;
}

/** `jarvis.delegation.revoke` result. */
export interface JarvisDelegationRevokeResult {
  /** False when the grant was already gone or expired. */
  revoked: boolean;
}

/** `jarvis.delegation.set` params. Jarvis mode (1.53.0, WP2): create or replace a grant. The calling connection is the person, so it applies at once; Jarvis's own proposals never use this method but raise a person-only approval. Not from a remote web login (1.55.0: jarvis_person_only, details.reason local_only; it may still revoke, take over and hand back); from a messenger only when jarvis.messenger.allowGrants. */
export interface JarvisDelegationSetParams {
  /** Guarded classes to hand over; refused (invalid_params) on a global grant. */
  allow?: ("deploy" | "outside_destructive" | "secret_send")[];
  /** UTC ISO expiry. Omitted: a session grant lasts while the session does, a project grant 24 h. */
  expiresAt?: string | null;
  /** staged or full. */
  level: "staged" | "full";
  /** Shown in the grants list and the ledger. */
  note?: string;
  /** 1.56.0: the remote sign-in password again. From a remote web login a grant needs settings jarvis.delegation.remoteGrant on (a local person's switch) and this: scope session or project, no allow, expiresAt within 24 h (default 24 h). Checked like a sign-in and counted with its failures (details.reason reauth_required, reauth_failed, reauth_rate_limited, reauth_unavailable for a login made with the access link); never stored, logged or echoed. Ignored from a local connection. */
  reauth?: string | null;
  /** global, project or session. */
  scope: "session" | "project" | "global";
  /** Required for project (a root) and session (an id); omitted for global. */
  target?: string | null;
}

/** `jarvis.delegation.set` result. */
export interface JarvisDelegationSetResult {
  /** The grant now in force. */
  grant: {
    /** Guarded classes Jarvis may decide under this grant; never on a global grant in v1. */
    allow?: ("deploy" | "outside_destructive" | "secret_send")[];
    /** UTC ISO expiry; null means until revoked (a session grant also ends with its session). */
    expiresAt?: string | null;
    /** UTC ISO time. */
    grantedAt: string;
    /** Surface of the person who confirmed it ('ide', 'tui', 'web', 'telegram', ...). */
    grantedBy: string;
    /** Grant id. */
    id: string;
    /** staged or full. */
    level: "staged" | "full";
    /** Free text the person or proposal gave. */
    note?: string;
    /** jarvis when it came from Jarvis's delegation_set proposal. */
    proposedBy?: "person" | "jarvis";
    /** 1.56.0: given from a remote web login (re-authenticated with the remote password, settings jarvis.delegation.remoteGrant on): session or project, no guarded classes, ends within 24 h. */
    remoteLogin?: boolean;
    /** global, project or session; the most specific wins. */
    scope: "session" | "project" | "global";
    /** Project root for 'project'; session id (or 'ext:<cli>:<id>') for 'session'; null for 'global'. */
    target?: string | null;
  };
  /** Id of the grant it replaced, if any. */
  replaced?: string | null;
}

/** `jarvis.disable` params. Jarvis mode (1.53.0, WP3): clear jarvis.enabled and park the Jarvis session; everything routes to the person again, messenger bindings get their targets back. */
export type JarvisDisableParams = Record<string, unknown>;

/** `jarvis.disable` result. */
export interface JarvisDisableResult {
  /** Allowance; null while not running. */
  budget?: {
    /** jarvis.budget.dailyTokens; 0 means no cap. */
    dailyTokens: number;
    /** True while either limit is reached: nothing is routed to Jarvis. */
    exhausted?: boolean;
    /** Tokens the Jarvis session used today (local). */
    tokensToday?: number;
    /** jarvis.budget.wakesPerHour. */
    wakesPerHour: number;
    /** Wakes in the current rolling hour. */
    wakesThisHour?: number;
  } | null;
  /** jarvis.delegation.default: the level with no grant. */
  delegationDefault?: "staged" | "full";
  /** settings jarvis.enabled. */
  enabled: boolean;
  /** Jarvis's working folder (jarvis.folder, expanded); its only write root. */
  folder: string;
  /** Project roots with jarvis.expose off. */
  hiddenProjects?: string[];
  /** Model profile Jarvis runs on (jarvis.model); null follows models.default. */
  model?: string | null;
  /** Sessions where the person has taken back authority. */
  paused?: ({
    /** External session, or null. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Project root of the session. */
    project?: string | null;
    /** typing: the person sent input (returns after jarvis.quietMinutes without any); takeover: jarvis.takeover (returns at its limit or on jarvis.handback). */
    reason: "typing" | "takeover";
    /** snowpea session, or null. */
    sessionId?: string | null;
    /** UTC ISO time authority returns; null for a takeover without a limit. */
    until?: string | null;
  })[];
  /** Why it is not running as configured, e.g. an unknown model profile. */
  problems?: string[];
  /** True when the Jarvis service is up and watching sessions (enabled and started). */
  running?: boolean;
  /** The Jarvis session (SessionSummary.role 'jarvis'); null before it was first created. */
  sessionId?: string | null;
}

/** `jarvis.enable` params. Jarvis mode (1.53.0, WP3): set jarvis.enabled, create or resume the Jarvis session and start supervising every exposed project. Idempotent. */
export interface JarvisEnableParams {
  /** Also set jarvis.folder before starting; created if missing. */
  folder?: string | null;
  /** Also set jarvis.model (a models.profiles id) before starting. */
  model?: string | null;
}

/** `jarvis.enable` result. */
export interface JarvisEnableResult {
  /** Allowance; null while not running. */
  budget?: {
    /** jarvis.budget.dailyTokens; 0 means no cap. */
    dailyTokens: number;
    /** True while either limit is reached: nothing is routed to Jarvis. */
    exhausted?: boolean;
    /** Tokens the Jarvis session used today (local). */
    tokensToday?: number;
    /** jarvis.budget.wakesPerHour. */
    wakesPerHour: number;
    /** Wakes in the current rolling hour. */
    wakesThisHour?: number;
  } | null;
  /** jarvis.delegation.default: the level with no grant. */
  delegationDefault?: "staged" | "full";
  /** settings jarvis.enabled. */
  enabled: boolean;
  /** Jarvis's working folder (jarvis.folder, expanded); its only write root. */
  folder: string;
  /** Project roots with jarvis.expose off. */
  hiddenProjects?: string[];
  /** Model profile Jarvis runs on (jarvis.model); null follows models.default. */
  model?: string | null;
  /** Sessions where the person has taken back authority. */
  paused?: ({
    /** External session, or null. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Project root of the session. */
    project?: string | null;
    /** typing: the person sent input (returns after jarvis.quietMinutes without any); takeover: jarvis.takeover (returns at its limit or on jarvis.handback). */
    reason: "typing" | "takeover";
    /** snowpea session, or null. */
    sessionId?: string | null;
    /** UTC ISO time authority returns; null for a takeover without a limit. */
    until?: string | null;
  })[];
  /** Why it is not running as configured, e.g. an unknown model profile. */
  problems?: string[];
  /** True when the Jarvis service is up and watching sessions (enabled and started). */
  running?: boolean;
  /** The Jarvis session (SessionSummary.role 'jarvis'); null before it was first created. */
  sessionId?: string | null;
}

/** `jarvis.escalations.dismiss` params. Jarvis mode (1.53.0): dismiss escalations by id (or all); every client is told with jarvis.escalation.dismissed. */
export interface JarvisEscalationsDismissParams {
  /** Dismiss every open escalation. */
  all?: boolean;
  /** Escalation ids to dismiss. */
  ids?: string[];
}

/** `jarvis.escalations.dismiss` result. */
export interface JarvisEscalationsDismissResult {
  /** Ids that were open and are now dismissed. */
  dismissed?: string[];
}

/** `jarvis.escalations.list` params. Jarvis mode (1.53.0): the open escalations that are not a waiting approval or question (finished, error, stalled, budget, jarvis), newest first, paged. They persist until dismissed, across client reloads and daemon restarts. */
export interface JarvisEscalationsListParams {
  /** Cursor from a previous page's nextBefore; omitted starts at the newest. */
  before?: string | null;
  /** Escalations per page. */
  limit?: number;
}

/** `jarvis.escalations.list` result. */
export interface JarvisEscalationsListResult {
  /** Open escalations that are not a waiting approval or question (finished, error, stalled, budget, jarvis), as they were sent; kept in $SNOWPEA_HOME/jarvis/ so they survive a client reload and a daemon restart until dismissed. */
  escalations?: ({
    /** External session concerned. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** With reason 'guarded'. */
    guardedClass?: "deploy" | "outside_destructive" | "secret_send" | null;
    /** Escalation id (repeats of the same need keep it). */
    id: string;
    /** How prominently to show it: in-app badge always, OS notification from normal (jarvis.notify.os), messenger from high (jarvis.notify.messenger). */
    importance?: "low" | "normal" | "high" | "urgent";
    /** 1.55.0 (additive): 'tamper' when something outside snowpea changed Jarvis's delegation rules on disk and snowpea kept its own (reason stays 'error'); a machine-readable marker so clients need not match the wording. Absent from the event otherwise (null in jarvis.escalations.list rows). M90 (jarvisLoop): 'loop' for what Jarvis's periodic review tells the person (a loop_report, a catch-up after quiet hours, a review that keeps failing); open the Loop tab. */
    kind?: "tamper" | "loop" | null;
    /** Its project root. */
    project?: string | null;
    /** guarded/risky/never: an approval the engine routed to the person ('never': never delegable, the person may still allow it); question: a question routed to the person; finished/error/stalled: a turn ended that way in a fully delegated session; budget: Jarvis is out of allowance; jarvis: Jarvis chose to ask the person. */
    reason: "guarded" | "risky" | "never" | "question" | "finished" | "error" | "stalled" | "budget" | "jarvis";
    /** Its id, to answer with approval.respond / question.respond. */
    requestId?: string | null;
    /** Kind of the waiting request, when one. */
    requestKind?: "approval" | "question" | null;
    /** snowpea session concerned. */
    sessionId?: string | null;
    /** One short line for the person (fits an OS notification, ~120 chars). */
    summary: string;
    /** Its title. */
    title?: string | null;
    /** UTC ISO time. */
    ts: string;
  })[];
  /** Cursor for the next page; null at the end. */
  nextBefore?: string | null;
}

/** `jarvis.handback` params. Jarvis mode (1.53.0, WP2): give one session back to Jarvis now, ending a takeover or a typing pause. Human connections only (else jarvis_person_only). */
export interface JarvisHandbackParams {
  /** External session. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** snowpea session. */
  sessionId?: string | null;
}

/** `jarvis.handback` result. */
export interface JarvisHandbackResult {
  /** The session's Jarvis state after the call. */
  state: {
    /** False when the session's project has jarvis.expose off: Jarvis neither sees nor decides for it. */
    exposed: boolean;
    /** The grant in force (jarvis.delegation.list id); null for the default. */
    grantId?: string | null;
    /** Delegation in force (the most specific grant: session, then project, then global, then jarvis.delegation.default); null while Jarvis mode is off. */
    level?: "staged" | "full" | null;
    /** Which scope supplied level: a session, project or global grant, or jarvis.delegation.default (no grant); null while level is null. */
    levelScope?: "session" | "project" | "global" | "default" | null;
    /** UTC ISO time Jarvis's authority returns: set when the person types into the session (now + jarvis.quietMinutes, extended by each input) or takes it over with a limit. Null when Jarvis may decide now, or while takenOver holds it. */
    pausedUntil?: string | null;
    /** True after jarvis.takeover without a limit, until jarvis.handback. */
    takenOver?: boolean;
  };
}

/** `jarvis.ledger` params. Jarvis mode (1.53.0, WP2): decisions made for supervised sessions, newest first, by Jarvis, the person or the engine alone, with classification, rule and grant. */
export interface JarvisLedgerParams {
  /** Cursor from a previous page's nextBefore; omitted starts at the newest. */
  before?: string | null;
  /** Only decisions by this decider. */
  decidedBy?: "person" | "jarvis" | "auto" | null;
  /** Entries per page. */
  limit?: number;
  /** Only decisions for this session. */
  sessionId?: string | null;
}

/** `jarvis.ledger` result. */
export interface JarvisLedgerResult {
  /** Newest first. */
  entries?: ({
    /** Engine verdict for an approval. 'never' means never delegable: always the person's to answer (they may still allow it), not blocked. */
    classification?: "safe" | "risky" | "guarded" | "never" | null;
    /** M90: a direct answer by Jarvis (an approval or question it decided): offer 'Correct this' (jarvis.decision.correct). Null otherwise. */
    correctable?: boolean | null;
    /** M90: the person's latest correction of it, when one. */
    correction?: {
      /** UTC ISO time. */
      at: string;
      /** The person's surface. */
      by: string;
      /** The correction's ledger id. */
      id: string;
      /** What the person did with the cited decision record, if any. */
      precedentAction?: "revoke" | "narrow" | "keep" | null;
    } | null;
    /** jarvis (the model, within the engine's options), person, or auto (the engine alone). */
    decidedBy: "jarvis" | "person" | "auto";
    /** 'allow' or 'deny' for an approval; null for other kinds. */
    decision?: string | null;
    /** External session it was for. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Grant that allowed it, when one did. */
    grantId?: string | null;
    /** With classification 'guarded'. */
    guardedClass?: "deploy" | "outside_destructive" | "secret_send" | null;
    /** Ledger id. */
    id: string;
    /** How prominently clients show it (badge / OS / messenger). */
    importance?: "low" | "normal" | "high" | "urgent";
    /** approval or question answered; continue (a stopped or incomplete turn was resumed); prompt or interrupt sent to the session; escalate (handed to the person); unrestricted (an external session was created, opened or switched to mode 'unrestricted' or, since 1.56.0, another personOnly native mode named in summary — always decidedBy 'person', with external and project). */
    kind: "approval" | "question" | "continue" | "prompt" | "interrupt" | "escalate" | "unrestricted";
    /** M90 (jarvisPrecedents): the decision record ('dr-…') Jarvis cited and the server matched; null when none was cited. */
    precedentId?: string | null;
    /** Project root of that session. */
    project?: string | null;
    /** True on a 'risky' approval the engine judged read-only but would not allow alone (rule 'exec:read-like', 1.53.0): a read-only git form at the project's top level, an inspection from an external CLI's shell, or one with a glob, a recursive or symlink-following option or an expansion. Jarvis decides these at either level, once. */
    readOnly?: boolean | null;
    /** Why, as Jarvis or the engine stated it. */
    reason?: string;
    /** Approval or question id, when one. */
    requestId?: string | null;
    /** The engine rule that matched, e.g. 'exec:git-push' or 'tag:read'. */
    rule?: string | null;
    /** snowpea session it was for. */
    sessionId?: string | null;
    /** What was decided, one short line (fits an OS notification, ~120 chars). */
    summary: string;
    /** Tool of an approval. */
    tool?: string | null;
    /** UTC ISO time it was decided. */
    ts: string;
    /** M90: Jarvis's reason for citing the precedent. */
    why?: string | null;
  })[];
  /** Cursor for the next page; null at the end. */
  nextBefore?: string | null;
}

/** `jarvis.loop.pause` params. Pause the periodic review until a time, or until resumed. People only (jarvisLoop). */
export interface JarvisLoopPauseParams {
  /** UTC ISO time the pause ends; null = until resumed. */
  until?: string | null;
}

/** `jarvis.loop.pause` result. */
export interface JarvisLoopPauseResult {
  /** How many times quiet ticks doubled the interval; 0 = none. */
  backoff: number;
  /** jarvis.loop.enabled, and Jarvis mode is running. */
  enabled: boolean;
  /** The interval now, after any backoff. */
  intervalMinutes: number;
  lastReport?: {
    /** UTC ISO time it was written. */
    at: string;
    /** Held by quiet hours; sent in one catch-up summary after them. */
    held?: boolean;
    /** lr-… id. */
    id: string;
    /** low: stored only (Loop tab); normal: in-app and the next briefing; high and urgent: also OS notifications and the messenger. Only urgent passes quiet hours. */
    importance: "low" | "normal" | "high" | "urgent";
    /** The review's report file in Jarvis's folder, when written. */
    path?: string | null;
    /** Jarvis's words for the person (at most 2,000 characters). */
    text: string;
  } | null;
  lastTickAt?: string | null;
  nextTickAt?: string | null;
  /** Paused by a person (jarvis.loop.pause). */
  paused: boolean;
  /** When the pause ends by itself; null with paused = until resumed. */
  pausedUntil?: string | null;
  quietHours?: {
    /** Quiet hours are on right now. */
    active: boolean;
    /** Days they start on; null is all. */
    days?: string[] | null;
    /** HH:MM; before start means past midnight. */
    end: string;
    /** HH:MM. */
    start: string;
    /** IANA zone; null is the daemon's. */
    timezone?: string | null;
  } | null;
  /** The loop's share of the daily tokens is spent: ticks are table-only today. */
  tokenShareSpent?: boolean;
  /** Tokens the loop's review wakes used today. */
  tokensToday: number;
}

/** `jarvis.loop.reports` params. A page of the review's reports, newest first. People only (jarvisLoop). */
export interface JarvisLoopReportsParams {
  /** Only reports older than this time. */
  before?: string | null;
  limit?: number;
}

/** `jarvis.loop.reports` result. */
export interface JarvisLoopReportsResult {
  /** Older reports exist. */
  more?: boolean;
  /** Newest first. */
  reports: ({
    /** UTC ISO time it was written. */
    at: string;
    /** Held by quiet hours; sent in one catch-up summary after them. */
    held?: boolean;
    /** lr-… id. */
    id: string;
    /** low: stored only (Loop tab); normal: in-app and the next briefing; high and urgent: also OS notifications and the messenger. Only urgent passes quiet hours. */
    importance: "low" | "normal" | "high" | "urgent";
    /** The review's report file in Jarvis's folder, when written. */
    path?: string | null;
    /** Jarvis's words for the person (at most 2,000 characters). */
    text: string;
  })[];
}

/** `jarvis.loop.resume` params. End a pause of the periodic review. People only (jarvisLoop). */
export type JarvisLoopResumeParams = Record<string, unknown>;

/** `jarvis.loop.resume` result. */
export interface JarvisLoopResumeResult {
  /** How many times quiet ticks doubled the interval; 0 = none. */
  backoff: number;
  /** jarvis.loop.enabled, and Jarvis mode is running. */
  enabled: boolean;
  /** The interval now, after any backoff. */
  intervalMinutes: number;
  lastReport?: {
    /** UTC ISO time it was written. */
    at: string;
    /** Held by quiet hours; sent in one catch-up summary after them. */
    held?: boolean;
    /** lr-… id. */
    id: string;
    /** low: stored only (Loop tab); normal: in-app and the next briefing; high and urgent: also OS notifications and the messenger. Only urgent passes quiet hours. */
    importance: "low" | "normal" | "high" | "urgent";
    /** The review's report file in Jarvis's folder, when written. */
    path?: string | null;
    /** Jarvis's words for the person (at most 2,000 characters). */
    text: string;
  } | null;
  lastTickAt?: string | null;
  nextTickAt?: string | null;
  /** Paused by a person (jarvis.loop.pause). */
  paused: boolean;
  /** When the pause ends by itself; null with paused = until resumed. */
  pausedUntil?: string | null;
  quietHours?: {
    /** Quiet hours are on right now. */
    active: boolean;
    /** Days they start on; null is all. */
    days?: string[] | null;
    /** HH:MM; before start means past midnight. */
    end: string;
    /** HH:MM. */
    start: string;
    /** IANA zone; null is the daemon's. */
    timezone?: string | null;
  } | null;
  /** The loop's share of the daily tokens is spent: ticks are table-only today. */
  tokenShareSpent?: boolean;
  /** Tokens the loop's review wakes used today. */
  tokensToday: number;
}

/** `jarvis.loop.run` params. Run a review tick now ('check now'), also while paused. A tick with nothing changed or due stays quiet (no model call). People only (jarvisLoop). */
export type JarvisLoopRunParams = Record<string, unknown>;

/** `jarvis.loop.run` result. */
export interface JarvisLoopRunResult {
  /** Why not, when started is false. */
  reason?: string | null;
  /** A tick runs now (or right after the one running). */
  started: boolean;
}

/** `jarvis.loop.status` params. Jarvis's periodic review: on, paused, last and next tick, backoff, quiet hours, tokens today, the last report. People only, a remote web login too (jarvisLoop). */
export type JarvisLoopStatusParams = Record<string, unknown>;

/** `jarvis.loop.status` result. */
export interface JarvisLoopStatusResult {
  /** How many times quiet ticks doubled the interval; 0 = none. */
  backoff: number;
  /** jarvis.loop.enabled, and Jarvis mode is running. */
  enabled: boolean;
  /** The interval now, after any backoff. */
  intervalMinutes: number;
  lastReport?: {
    /** UTC ISO time it was written. */
    at: string;
    /** Held by quiet hours; sent in one catch-up summary after them. */
    held?: boolean;
    /** lr-… id. */
    id: string;
    /** low: stored only (Loop tab); normal: in-app and the next briefing; high and urgent: also OS notifications and the messenger. Only urgent passes quiet hours. */
    importance: "low" | "normal" | "high" | "urgent";
    /** The review's report file in Jarvis's folder, when written. */
    path?: string | null;
    /** Jarvis's words for the person (at most 2,000 characters). */
    text: string;
  } | null;
  lastTickAt?: string | null;
  nextTickAt?: string | null;
  /** Paused by a person (jarvis.loop.pause). */
  paused: boolean;
  /** When the pause ends by itself; null with paused = until resumed. */
  pausedUntil?: string | null;
  quietHours?: {
    /** Quiet hours are on right now. */
    active: boolean;
    /** Days they start on; null is all. */
    days?: string[] | null;
    /** HH:MM; before start means past midnight. */
    end: string;
    /** HH:MM. */
    start: string;
    /** IANA zone; null is the daemon's. */
    timezone?: string | null;
  } | null;
  /** The loop's share of the daily tokens is spent: ticks are table-only today. */
  tokenShareSpent?: boolean;
  /** Tokens the loop's review wakes used today. */
  tokensToday: number;
}

/** `jarvis.onboarding.get` params. Jarvis setup (M90 §2, capability jarvisOnboarding): every step and its state from $SNOWPEA_HOME/jarvis/onboarding.json, with the conditions checked now (a step whose condition holds becomes 'done' by itself). People only; a remote web login too. */
export type JarvisOnboardingGetParams = Record<string, unknown>;

/** `jarvis.onboarding.get` result. */
export interface JarvisOnboardingGetResult {
  /** 'later' steps whose remindAfter has passed (Jarvis may bring them up). */
  due?: ("projects" | "messenger" | "google" | "briefing" | "browser" | "notify")[];
  /** When no step was pending any more (UTC ISO); null while open. */
  finishedAt?: string | null;
  /** The step Jarvis asks about next; null when none is pending. */
  next?: "projects" | "messenger" | "google" | "briefing" | "browser" | "notify" | null;
  /** When setup first started (UTC ISO). */
  startedAt?: string | null;
  /** Step name -> its state, in setup order. */
  steps?: Record<string, {
    /** When the state last changed (UTC ISO). */
    at?: string | null;
    /** 'done' by itself: the step's condition already held (e.g. a messenger is bound, Google is applied and signed in). */
    auto?: boolean;
    /** With 'later': when the step may come back as a reminder (UTC ISO). */
    remindAfter?: string | null;
    /** The step's condition as checked now (messenger bound, Google signed in, a briefing on, a browser available; projects (M90 WP4): the person exposed a project, which does not keep 'done' from the person); null for a step that is the person's call only (notify). */
    satisfied?: boolean | null;
    /** Where the step stands. */
    state: "pending" | "done" | "skipped" | "later";
  }>;
}

/** `jarvis.onboarding.restart` params. Jarvis setup (M90 §2.3): run setup again. 'skipped' and 'later' steps (and with reviewAll the 'done' ones too) go back to pending; a running Jarvis is woken to continue. Emits jarvis.onboarding.changed. People only; a remote web login too. */
export interface JarvisOnboardingRestartParams {
  /** Also put 'done' steps back to pending (review everything). Otherwise only 'skipped' and 'later' steps return. */
  reviewAll?: boolean;
}

/** `jarvis.onboarding.restart` result. */
export interface JarvisOnboardingRestartResult {
  /** 'later' steps whose remindAfter has passed (Jarvis may bring them up). */
  due?: ("projects" | "messenger" | "google" | "briefing" | "browser" | "notify")[];
  /** When no step was pending any more (UTC ISO); null while open. */
  finishedAt?: string | null;
  /** The step Jarvis asks about next; null when none is pending. */
  next?: "projects" | "messenger" | "google" | "briefing" | "browser" | "notify" | null;
  /** When setup first started (UTC ISO). */
  startedAt?: string | null;
  /** Step name -> its state, in setup order. */
  steps?: Record<string, {
    /** When the state last changed (UTC ISO). */
    at?: string | null;
    /** 'done' by itself: the step's condition already held (e.g. a messenger is bound, Google is applied and signed in). */
    auto?: boolean;
    /** With 'later': when the step may come back as a reminder (UTC ISO). */
    remindAfter?: string | null;
    /** The step's condition as checked now (messenger bound, Google signed in, a briefing on, a browser available; projects (M90 WP4): the person exposed a project, which does not keep 'done' from the person); null for a step that is the person's call only (notify). */
    satisfied?: boolean | null;
    /** Where the step stands. */
    state: "pending" | "done" | "skipped" | "later";
  }>;
}

/** `jarvis.onboarding.set` params. Jarvis setup (M90 §2): set one step (Settings' skip toggles). 'done' only when the step's condition holds (invalid_params otherwise). Emits jarvis.onboarding.changed. People only; a remote web login too. */
export interface JarvisOnboardingSetParams {
  /** The new state. 'done' for messenger, google, briefing or browser only when its condition holds (invalid_params otherwise). */
  state: "pending" | "done" | "skipped" | "later";
  /** The step to set. */
  step: "projects" | "messenger" | "google" | "briefing" | "browser" | "notify";
}

/** `jarvis.onboarding.set` result. */
export interface JarvisOnboardingSetResult {
  /** 'later' steps whose remindAfter has passed (Jarvis may bring them up). */
  due?: ("projects" | "messenger" | "google" | "briefing" | "browser" | "notify")[];
  /** When no step was pending any more (UTC ISO); null while open. */
  finishedAt?: string | null;
  /** The step Jarvis asks about next; null when none is pending. */
  next?: "projects" | "messenger" | "google" | "briefing" | "browser" | "notify" | null;
  /** When setup first started (UTC ISO). */
  startedAt?: string | null;
  /** Step name -> its state, in setup order. */
  steps?: Record<string, {
    /** When the state last changed (UTC ISO). */
    at?: string | null;
    /** 'done' by itself: the step's condition already held (e.g. a messenger is bound, Google is applied and signed in). */
    auto?: boolean;
    /** With 'later': when the step may come back as a reminder (UTC ISO). */
    remindAfter?: string | null;
    /** The step's condition as checked now (messenger bound, Google signed in, a briefing on, a browser available; projects (M90 WP4): the person exposed a project, which does not keep 'done' from the person); null for a step that is the person's call only (notify). */
    satisfied?: boolean | null;
    /** Where the step stands. */
    state: "pending" | "done" | "skipped" | "later";
  }>;
}

/** `jarvis.orders.list` params. The person's standing orders: what a worker may call without asking, within argument constraints, a daily cap and an expiry. People only, a remote web login too (jarvisStandingOrders). */
export interface JarvisOrdersListParams {
  /** Only orders in this state. */
  state?: "active" | "revoked" | null;
}

/** `jarvis.orders.list` result. */
export interface JarvisOrdersListResult {
  /** Newest first. */
  orders?: ({
    /** Argument name -> what it may be. Arguments not named are refused. */
    constraints: Record<string, {
      /** Exactly this JSON value. */
      equals?: unknown;
      /** A string at most this long. */
      maxLength?: number | null;
      /** One of these JSON values. */
      oneOf?: unknown[] | null;
      /** The value (a string, or a list of strings; comma-separated addresses too) is only addresses in jarvis.person.addresses (the person's own). */
      personAddresses?: boolean | null;
      /** A string starting with this. */
      prefix?: string | null;
    }>;
    createdAt: string;
    /** Calls allowed per UTC day. */
    dailyCap: number;
    expired?: boolean;
    /** UTC ISO; at most 180 days (default 90). */
    expiresAt: string;
    /** 'so-…'. */
    id: string;
    /** The agenda item it serves. */
    itemId?: string | null;
    /** The scheduler job it serves. */
    jobId?: string | null;
    lastUsedAt?: string | null;
    /** The MCP server whose tools it covers. */
    server: string;
    /** Where a decision record came from: always a person's own act. */
    source: {
      /** UTC ISO time it was created. */
      at: string;
      /** The person's surface that created it. */
      by: string;
      /** proposal: the person's human-turn message (turn) id. */
      messageRef?: string | null;
      proposalId?: string | null;
      requestId?: string | null;
      /** answer: a relayed request answered with 'remember'; proposal: a confirmed decision_record proposal quoting the person's message. */
      type: "answer" | "proposal";
    };
    state?: "active" | "revoked";
    stateAt?: string | null;
    stateBy?: string | null;
    /** The person's words the order was made from. */
    statement: string;
    /** The tool names on that server (not prefixed). */
    tools: string[];
    uses?: number;
    usesToday?: number;
  })[];
}

/** `jarvis.orders.revoke` params. End a standing order now; its calls go back to the person. People only, a remote web login too (it only takes authority away; jarvisStandingOrders). */
export interface JarvisOrdersRevokeParams {
  /** The standing order ('so-…'). */
  id: string;
}

/** `jarvis.orders.revoke` result. */
export interface JarvisOrdersRevokeResult {
  /** Argument name -> what it may be. Arguments not named are refused. */
  constraints: Record<string, {
    /** Exactly this JSON value. */
    equals?: unknown;
    /** A string at most this long. */
    maxLength?: number | null;
    /** One of these JSON values. */
    oneOf?: unknown[] | null;
    /** The value (a string, or a list of strings; comma-separated addresses too) is only addresses in jarvis.person.addresses (the person's own). */
    personAddresses?: boolean | null;
    /** A string starting with this. */
    prefix?: string | null;
  }>;
  createdAt: string;
  /** Calls allowed per UTC day. */
  dailyCap: number;
  expired?: boolean;
  /** UTC ISO; at most 180 days (default 90). */
  expiresAt: string;
  /** 'so-…'. */
  id: string;
  /** The agenda item it serves. */
  itemId?: string | null;
  /** The scheduler job it serves. */
  jobId?: string | null;
  lastUsedAt?: string | null;
  /** The MCP server whose tools it covers. */
  server: string;
  /** Where a decision record came from: always a person's own act. */
  source: {
    /** UTC ISO time it was created. */
    at: string;
    /** The person's surface that created it. */
    by: string;
    /** proposal: the person's human-turn message (turn) id. */
    messageRef?: string | null;
    proposalId?: string | null;
    requestId?: string | null;
    /** answer: a relayed request answered with 'remember'; proposal: a confirmed decision_record proposal quoting the person's message. */
    type: "answer" | "proposal";
  };
  state?: "active" | "revoked";
  stateAt?: string | null;
  stateBy?: string | null;
  /** The person's words the order was made from. */
  statement: string;
  /** The tool names on that server (not prefixed). */
  tools: string[];
  uses?: number;
  usesToday?: number;
}

/** `jarvis.overview` params. Jarvis mode (1.53.0, WP3): one row per supervised session, snowpea and external. Since 1.56.0 (jarvisSessionSwitch) only sessions whose Jarvis switch is on; hiddenCount says how many are not shared. */
export interface JarvisOverviewParams {
  /** Include external CLI sessions. */
  includeExternal?: boolean;
  /** False leaves out idle rows with nothing pending. */
  includeIdle?: boolean;
  /** Most rows, newest activity first. */
  limit?: number;
  /** Only this project root. */
  project?: string | null;
}

/** `jarvis.overview` result. */
export interface JarvisOverviewResult {
  /** UTC ISO time the table was taken. */
  generatedAt: string;
  /** 1.56.0 (jarvisSessionSwitch): how many open sessions (snowpea and the external ones snowpea has open) are not shared with Jarvis — switch off, or locked hidden — so a client can say 'N sessions are not shared with Jarvis'. The rows list only sessions whose switch is on. */
  hiddenCount?: number;
  /** M90 (jarvisProjectExposure): how many known projects are hidden from Jarvis (not exposed by the person, hidden by their own settings, or below a hidden one). */
  hiddenProjectCount?: number;
  /** Newest activity first. */
  rows?: ({
    /** For an external session: as ExternalSessionRow.approvals ('person' for a tmux pane: its prompts are answered in the terminal, never by Jarvis). */
    approvals?: "bridged" | "person" | "degraded" | "none" | null;
    /** For an external session: as ExternalSessionRow.controlled. False (unrestricted, agy with approvalPolicy auto, cursor outside readonly): snowpea cannot gate what it runs and Jarvis's guarded-class rules do not apply inside it. */
    controlled?: boolean | null;
    /** One line: what it did last or is waiting for (at most 200 characters). */
    digest?: string;
    /** False for a browser-host session while jarvis.exposeBrowser is off: listed with its status only; Jarvis cannot read its transcript or instruct it. */
    exposed?: boolean;
    /** External session; null for snowpea. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** As SessionJarvisState.grantId. */
    grantId?: string | null;
    /** For an external session: where its process lives. */
    host?: "none" | "terminal" | "tmux" | "snowpea" | null;
    /** For a snowpea session: as SessionSummary.hostToolsFrom (1.54.0) — a browser profile's clientId when it runs on a browser host's tools, null for IDE, TUI and CLI sessions. */
    hostToolsFrom?: string | null;
    /** UTC ISO time of its last activity. */
    lastActivityAt?: string | null;
    /** Delegation in force for it; null when not exposed. */
    level?: "staged" | "full" | null;
    /** As SessionJarvisState.levelScope. */
    levelScope?: "session" | "project" | "global" | "default" | null;
    /** 1.77.0 (jarvisRemote): the id of the remote machine the session, external session or terminal lives on; null for this daemon's own. A remote snowpea session's sessionId is '<machineId>:<sessionId>'. */
    machine?: string | null;
    /** 1.77.0 (jarvisRemote): the remote machine's label, with machine. */
    machineLabel?: string | null;
    /** For an external session snowpea runs (host snowpea or tmux): its mode. */
    mode?: "default" | "readonly" | "unrestricted" | null;
    /** For such a session: the CLI's own mode it runs in (1.56.0), as the row's. */
    nativeMode?: string | null;
    /** For a snowpea session: as SessionSummary.originSurface (1.54.0): the surface that owns its approvals ('gateway:<platform>:<chat>' for a messenger session, 'scheduler', 'jarvis-task', a client's surface id, …). */
    originSurface?: string | null;
    /** As SessionJarvisState.pausedUntil. */
    pausedUntil?: string | null;
    /** Approvals waiting (any route). */
    pendingApprovals?: number;
    /** Questions waiting (any route). */
    pendingQuestions?: number;
    /** Project root it works in. */
    project?: string | null;
    /** For an external session: as ExternalSessionRow.securityListsApply (1.54.0). */
    securityListsApply?: boolean | null;
    /** snowpea session; null for an external one. */
    sessionId?: string | null;
    /** SessionSummary.status, or the external status. */
    status: "idle" | "running" | "awaiting_approval" | "awaiting_question" | "error";
    /** As SessionJarvisState.takenOver. */
    takenOver?: boolean;
    /** 1.73.0 (terminalSessions): a terminal row (sessionId and external null, unless the terminal runs that external session): the terminal as terminal.list shows it. */
    terminal?: {
      /** The holder and its program are running. */
      alive: boolean;
      cols?: number;
      /** ISO time. */
      createdAt?: string;
      /** Working folder. */
      cwd?: string;
      /** Started with a dangerous option. */
      dangerous?: boolean;
      /** Exit code once it ended. */
      exitCode?: number | null;
      external?: {
        /** The external CLI running in the terminal. */
        cli: "claude" | "codex" | "agy" | "cursor";
        /** Its own session id, once known. */
        sessionId?: string | null;
      } | null;
      /** The terminal's Jarvis switch (1.77.0, jarvisRemote): true when Jarvis may manage it; false by default except terminals Jarvis started (parent jarvis). */
      jarvisOn?: boolean | null;
      /** As SessionJarvisState.pausedUntil when Jarvis manages this terminal (1.77.0). */
      jarvisPausedUntil?: string | null;
      labels?: Record<string, string>;
      /** The holder is gone with no exit record (a reboot): only the entry is left; an external CLI terminal can be resumed from its session id. */
      lost?: boolean;
      /** Option ids it was started with. */
      options?: string[];
      /** Who started it, e.g. 'jarvis'. */
      parent?: string | null;
      /** The program's pid, when alive. */
      pid?: number | null;
      /** Profile it was started with. */
      profile: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
      rows?: number;
      /** The snowpea session a 'snowpea' profile terminal is attached to. */
      snowpeaSessionId?: string | null;
      /** Current status. */
      status: {
        /** Why it is blocked (permission, question, auth). */
        kind?: "permission" | "question" | "auth" | null;
        /** A person has looked since the last done (done/blocked rows). */
        seen?: boolean;
        /** osc (7501), screen (rules or a visible blocker), hook, rules. */
        source?: "osc" | "screen" | "hook" | "rules" | "none";
        /** What the program in the terminal is doing. */
        state: "idle" | "working" | "done" | "blocked" | "error";
        /** Set on entering blocked or error. */
        stuck?: boolean;
        /** Incremented when the root record leaves working. */
        turn?: number;
      };
      /** Terminal id (stable across daemon restarts). */
      terminalId: string;
      /** Program title (OSC 0/2) or the profile label. */
      title?: string;
    } | null;
    /** Session title. */
    title?: string | null;
    /** Of those, how many are routed to the person. */
    waitingOnPerson?: number;
  })[];
}

/** `jarvis.project.alias` params. Jarvis mode (1.53.0, WP3): add or remove a project's aliases. */
export interface JarvisProjectAliasParams {
  /** Aliases to add. */
  add?: string[];
  /** Aliases to remove. */
  remove?: string[];
  /** Project root. */
  root: string;
}

/** `jarvis.project.alias` result. */
export interface JarvisProjectAliasResult {
  /** The project after the change. */
  project: {
    /** Other names Jarvis and clients accept for it. */
    aliases?: string[];
    /** Jarvis may see the project. M90 (jarvisProjectExposure): the person exposed it ($SNOWPEA_HOME/jarvis/exposure.json, jarvis.project.expose or Jarvis's project_expose proposal), its own jarvis.expose is not false, and no project above it is hidden. New projects are hidden. Before M90: the project setting jarvis.expose. */
    exposed?: boolean;
    /** M90 (jarvisProjectExposure): who exposed it — the person, or the one-time migration that kept what Jarvis saw before M90. Null when not exposed. */
    exposedBy?: "person" | "migration" | null;
    /** M90 (jarvisProjectExposure): why Jarvis does not see it — 'not_exposed' (the person has not exposed it), 'project_settings' (its own .snowpea/settings.json says jarvis.expose false, or is unreadable), or the root of the hidden project above it. Null when visible. */
    hiddenBy?: string | null;
    /** Display name: as renamed, else the workspace title, else the folder name. */
    name: string;
    /** True when the name was set with jarvis.project.rename. */
    named?: boolean;
    /** Absolute project root. */
    root: string;
  };
}

/** `jarvis.project.expose` params. Project exposure (M90 §5.1a, capability jarvisProjectExposure): the person shows a project to Jarvis or hides it, recorded in $SNOWPEA_HOME/jarvis/exposure.json. A person only (a remote web login too); never Jarvis. A project's own jarvis.expose: false still hides it (project.hiddenBy 'project_settings'). Emits jarvis.project.changed. */
export interface JarvisProjectExposeParams {
  /** True: Jarvis may see it; false: hidden from Jarvis. */
  exposed: boolean;
  /** Project root (as jarvis.project.list gives it). */
  root: string;
}

/** `jarvis.project.expose` result. */
export interface JarvisProjectExposeResult {
  /** The project after the change. */
  project: {
    /** Other names Jarvis and clients accept for it. */
    aliases?: string[];
    /** Jarvis may see the project. M90 (jarvisProjectExposure): the person exposed it ($SNOWPEA_HOME/jarvis/exposure.json, jarvis.project.expose or Jarvis's project_expose proposal), its own jarvis.expose is not false, and no project above it is hidden. New projects are hidden. Before M90: the project setting jarvis.expose. */
    exposed?: boolean;
    /** M90 (jarvisProjectExposure): who exposed it — the person, or the one-time migration that kept what Jarvis saw before M90. Null when not exposed. */
    exposedBy?: "person" | "migration" | null;
    /** M90 (jarvisProjectExposure): why Jarvis does not see it — 'not_exposed' (the person has not exposed it), 'project_settings' (its own .snowpea/settings.json says jarvis.expose false, or is unreadable), or the root of the hidden project above it. Null when visible. */
    hiddenBy?: string | null;
    /** Display name: as renamed, else the workspace title, else the folder name. */
    name: string;
    /** True when the name was set with jarvis.project.rename. */
    named?: boolean;
    /** Absolute project root. */
    root: string;
  };
}

/** `jarvis.project.list` params. Jarvis mode (1.53.0, WP3): projects with the name, aliases and exposure Jarvis and clients use in conversation. */
export type JarvisProjectListParams = Record<string, unknown>;

/** `jarvis.project.list` result. */
export interface JarvisProjectListResult {
  /** Every project snowpea knows, by name. */
  projects?: ({
    /** Other names Jarvis and clients accept for it. */
    aliases?: string[];
    /** Jarvis may see the project. M90 (jarvisProjectExposure): the person exposed it ($SNOWPEA_HOME/jarvis/exposure.json, jarvis.project.expose or Jarvis's project_expose proposal), its own jarvis.expose is not false, and no project above it is hidden. New projects are hidden. Before M90: the project setting jarvis.expose. */
    exposed?: boolean;
    /** M90 (jarvisProjectExposure): who exposed it — the person, or the one-time migration that kept what Jarvis saw before M90. Null when not exposed. */
    exposedBy?: "person" | "migration" | null;
    /** M90 (jarvisProjectExposure): why Jarvis does not see it — 'not_exposed' (the person has not exposed it), 'project_settings' (its own .snowpea/settings.json says jarvis.expose false, or is unreadable), or the root of the hidden project above it. Null when visible. */
    hiddenBy?: string | null;
    /** Display name: as renamed, else the workspace title, else the folder name. */
    name: string;
    /** True when the name was set with jarvis.project.rename. */
    named?: boolean;
    /** Absolute project root. */
    root: string;
  })[];
}

/** `jarvis.project.rename` params. Jarvis mode (1.53.0, WP3): set or clear a project's display name. */
export interface JarvisProjectRenameParams {
  /** New display name; null or empty returns to the default. */
  name?: string | null;
  /** Project root. */
  root: string;
}

/** `jarvis.project.rename` result. */
export interface JarvisProjectRenameResult {
  /** The project after the change. */
  project: {
    /** Other names Jarvis and clients accept for it. */
    aliases?: string[];
    /** Jarvis may see the project. M90 (jarvisProjectExposure): the person exposed it ($SNOWPEA_HOME/jarvis/exposure.json, jarvis.project.expose or Jarvis's project_expose proposal), its own jarvis.expose is not false, and no project above it is hidden. New projects are hidden. Before M90: the project setting jarvis.expose. */
    exposed?: boolean;
    /** M90 (jarvisProjectExposure): who exposed it — the person, or the one-time migration that kept what Jarvis saw before M90. Null when not exposed. */
    exposedBy?: "person" | "migration" | null;
    /** M90 (jarvisProjectExposure): why Jarvis does not see it — 'not_exposed' (the person has not exposed it), 'project_settings' (its own .snowpea/settings.json says jarvis.expose false, or is unreadable), or the root of the hidden project above it. Null when visible. */
    hiddenBy?: string | null;
    /** Display name: as renamed, else the workspace title, else the folder name. */
    name: string;
    /** True when the name was set with jarvis.project.rename. */
    named?: boolean;
    /** Absolute project root. */
    root: string;
  };
}

/** `jarvis.proposal.list` params. Jarvis proposals (M90 §3, capability jarvisProposals): the history from $SNOWPEA_HOME/jarvis/proposals.jsonl, newest first. An open one is answered through its approval (approval.respond on requestId). People only; a remote web login may read it. */
export interface JarvisProposalListParams {
  /** Most proposals, newest first. */
  limit?: number;
  /** Only proposals in this state; all when left out. */
  state?: "open" | "confirmed" | "declined" | "later" | "expired" | "cancelled" | "failed" | null;
}

/** `jarvis.proposal.list` result. */
export interface JarvisProposalListResult {
  /** Newest first (from proposals.jsonl). */
  proposals?: ({
    /** The card's action that settled it, if not plain confirm/decline. */
    action?: "confirm" | "decline" | "later" | "open_window" | "open_remote" | null;
    /** When the state last changed (UTC ISO). */
    at: string;
    /** Who settled it: the answering surface ('telegram', 'desktop', …), 'system' for an expiry or a cancel. Null while open. */
    by?: string | null;
    /** The picker rows the person confirmed (confirmed only). */
    choices?: number[] | null;
    /** When Jarvis made it (UTC ISO). */
    createdAt: string;
    /** With 'failed': why. */
    error?: string | null;
    /** When it lapses unanswered (UTC ISO). */
    expiresAt: string;
    /** 'pp-…'; ApprovalProposal.id. */
    id: string;
    /** What it changes. */
    kind: "preset_connect" | "project_expose" | "briefing" | "browser_login" | "onboarding_notify" | "browser_private_host" | "credential_confirm" | "credential_request" | "mcp_probe" | "decision_record" | "mcp_action" | "standing_order";
    /** Made outside the person's own turn (a wake): the proactive rate limits apply. */
    proactive?: boolean;
    /** The approval request carrying the card while it is open. */
    requestId?: string | null;
    /** Where it stands now. */
    state: "open" | "confirmed" | "declined" | "later" | "expired" | "cancelled" | "failed";
    /** What it changes, as the rate limits key it (e.g. 'notify', a project root). */
    target: string;
    /** The card's heading. */
    title: string;
  })[];
}

/** `jarvis.session.set` params. Jarvis mode (1.56.0, capability jarvisSessionSwitch): turn one session's Jarvis switch on or off. A person only: a local connection or a remote web login (jarvis_person_only for a browser, a connector or an in-process caller; Jarvis has no tool for it). jarvis_disabled while Jarvis mode is off; invalid_params (details.reason project_hidden / jarvis_session / browser_hidden) when the switch is locked. Off hands what waits for Jarvis there to the person at once (route null, reason session_off); on routes what waits as if just asked (session_on). Grants are not touched. Announced as jarvis.session.changed. */
export interface JarvisSessionSetParams {
  /** On: Jarvis sees and may supervise it; off: it does not. */
  enabled: boolean;
  /** An external CLI session (exactly one of the two). */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** A snowpea session. */
  sessionId?: string | null;
}

/** `jarvis.session.set` result. */
export interface JarvisSessionSetResult {
  /** The switch now (jarvisOn). */
  enabled: boolean;
  /** As given. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** As SessionSummary.jarvisLocked; never set when the call succeeded. */
  jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
  /** The snowpea session's row after the change, when it is open; else null. */
  session?: {
    /** Named agent the session belongs to, when it has one. */
    agent?: string | null;
    /** M90 §7.8 (capability agentBrowserDefault): which browser the session's browser_* tools drive, sticky for the session: 'own' (its own browser host), 'module' (the headless snowpea browser, a process for its profile key), 'chromium' (Playwright, after one notice); null before its first browser call. 'visible' is reserved (dropped by the owner, A1). */
    agentBrowser?: "own" | "module" | "visible" | "chromium" | null;
    /** Archived; hidden by default (1.47.0). */
    archived?: boolean;
    /** PLAN mode with every approval answered yes, switching to auto once the plan is done (1.32.0); false outside plan mode. */
    autoAfterPlan?: boolean;
    /** A browser session's browser: 'host' (Snowpea browser only) or 'local' (the user opted in to core's own browser); null for non-browser sessions. */
    browserProvider?: "host" | "local" | null;
    /** Tokens the session's current prompt occupies (CORE-context). */
    contextUsed?: number;
    /** Context window of the session's model; never null from 1.42.0 (null only before the session has reported one). */
    contextWindow?: number | null;
    /** Where contextWindow came from (1.42.0). */
    contextWindowSource?: "settings" | "server" | "error" | "catalog" | "learned" | "assumed" | null;
    /** UTC ISO-8601 creation timestamp. */
    createdAt: string;
    /** The effort in force (1.29.0): the pin, or what the settings give, clamped to what the model offers; null when the model has no effort setting or the session is closed. 'effort' stays the session's own pin. */
    effectiveEffort?: "low" | "medium" | "high" | "max" | null;
    /** Reasoning effort pinned to this session, or null when it follows agent.effortBy / agent.effort. */
    effort?: "low" | "medium" | "high" | "max" | null;
    /** Rule that decided effectiveEffort (1.29.0). */
    effortSource?: "session" | "model" | "vendor" | "default" | null;
    /** Tiers the session's model offers; [] means none (1.29.0). */
    efforts?: ("low" | "medium" | "high" | "max")[] | null;
    /** Turn of forkedFrom the fork was taken at; null for a non-fork (1.50.0). */
    forkedAtTurnId?: string | null;
    /** Session this one was forked from by session.fork; null otherwise (1.50.0). A fork keeps its source's title unchanged (1.53.0). */
    forkedFrom?: string | null;
    /** Client whose host tools the session uses (a browser profile's clientId); null for IDE, TUI and CLI sessions (addendum 8). */
    hostToolsFrom?: string | null;
    /** How Jarvis stands towards this session (1.53.0): exposed, delegation level and pause; null while Jarvis mode is off and on the Jarvis session itself. */
    jarvis?: {
      /** False when the session's project has jarvis.expose off: Jarvis neither sees nor decides for it. */
      exposed: boolean;
      /** The grant in force (jarvis.delegation.list id); null for the default. */
      grantId?: string | null;
      /** Delegation in force (the most specific grant: session, then project, then global, then jarvis.delegation.default); null while Jarvis mode is off. */
      level?: "staged" | "full" | null;
      /** Which scope supplied level: a session, project or global grant, or jarvis.delegation.default (no grant); null while level is null. */
      levelScope?: "session" | "project" | "global" | "default" | null;
      /** UTC ISO time Jarvis's authority returns: set when the person types into the session (now + jarvis.quietMinutes, extended by each input) or takes it over with a limit. Null when Jarvis may decide now, or while takenOver holds it. */
      pausedUntil?: string | null;
      /** True after jarvis.takeover without a limit, until jarvis.handback. */
      takenOver?: boolean;
    } | null;
    /** M90 §11 (capability jarvisBrowser): a Jarvis worker on Jarvis's own headless browser (hostToolsFrom 'jarvis-browser'). */
    jarvisBrowser?: boolean;
    /** Why the switch cannot be changed (1.56.0): project_hidden (its project has jarvis.expose off: hidden whatever the switch says), jarvis_session (Jarvis's own session, its children or task workers: always on), browser_hidden (a browser-host session while jarvis.exposeBrowser is off). Null when it can. */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch (1.56.0, capability jarvisSessionSwitch): true when Jarvis may see, read, steer and decide for it (within its grants); false (the default for a new session, jarvis.sessions.default) when, for Jarvis, it does not exist. Changed with jarvis.session.set. Kept while Jarvis mode is off. Null for a sub-agent row and from a daemon without the capability. */
    jarvisOn?: boolean | null;
    /** Scheduled job this run belongs to; null for other kinds. */
    jobId?: string | null;
    /** What opened the session: a human (chat), a scheduled job, a spawned subagent, or a persistent named agent (CORE-session-kind). */
    kind?: "chat" | "scheduled" | "subagent" | "agent";
    /** UTC ISO time of the last activity: while a turn runs, its latest stored event (tracked in memory); otherwise the last prompt or turn end. */
    lastActivityAt?: string | null;
    /** Latest prompt a person typed (a message.user whose origin is human, or one from before 1.53.0 without an origin); goal rounds, hand-backs, scheduled and delegation prompts never replace it (1.53.0). Falls back to the newest typed /command for a session that only ever ran commands. */
    lastPrompt?: string | null;
    /** UTC ISO time of the latest prompt a person sent (a message.user event); null when there is none. Goal rounds and other system turns do not move it (1.50.0); since 1.53.0 only a message.user whose origin is human (or has no origin) does. */
    lastUserAt?: string | null;
    /** The machine whose daemon listed the row (1.40.0): a client that caches rows from several daemons matches them by machine.id. */
    machine?: {
      /** True when the daemon runs inside Docker (or another Linux container). */
      container: boolean;
      /** socket.gethostname() of the daemon's machine. */
      hostname: string;
      /** UUID made once and kept in <home>/machine-id (mode 0600): stable for one machine and one state home, not derived from hardware. */
      id: string;
      /** The daemon machine's OS. */
      os: "linux" | "darwin" | "windows";
    } | null;
    /** Current permission mode. */
    mode: "plan" | "accept" | "auto";
    /** Model id in use. */
    model?: string | null;
    /** The connection that owns approvals now; null when none ever attached in this daemon run (saved rows, schedules) (1.26.0). */
    origin?: {
      /** The client's stable id from hello — only when it is the caller's own (mine); other clients' ids are not handed out. */
      clientId?: string | null;
      /** 'browser', 'ide', 'tui', ... as the client said in hello. */
      clientKind?: string | null;
      /** False once that connection has closed. */
      live: boolean;
      /** True when the caller is that connection, or has the same clientId. */
      mine?: boolean;
    } | null;
    /** Surface that owns approvals. */
    originSurface?: string | null;
    /** Session that caused this one: the thread that scheduled the job, or the parent that spawned the subagent. */
    parentSessionId?: string | null;
    /** Approvals waiting on a person. */
    pendingApprovals?: number;
    /** Questions waiting on a person. */
    pendingQuestions?: number;
    /** Pinned to the top of its workspace (1.47.0). */
    pinned?: boolean;
    /** Chat provider vendor in use. */
    provider?: string | null;
    /** 'jarvis' for the daemon's Jarvis session (1.53.0), a kind='agent' session a client without capability 'jarvis' shows as an ordinary named agent; null for every other session. */
    role?: "jarvis" | null;
    /** True while the daemon has a turn in flight for this session. Always false for a stored row, which by definition has no live turn — a client should trust this rather than infer a running turn from a replay that ends on turn.started (CORE-dangling-turns). */
    running?: boolean;
    /** Sequence number of the latest event. */
    seq?: number;
    /** Session id. */
    sessionId: string;
    /** What the session is doing now (1.7.0). */
    status?: "idle" | "running" | "awaiting_approval" | "awaiting_question" | "error";
    /** Short label (auto or renamed). */
    title?: string | null;
    /** UTC ISO start of the running turn. */
    turnStartedAt?: string | null;
    /** Absolute working directory. */
    workdir: string;
    /** Session workspace with tmp/ and artifacts/ (1.7.0). */
    workspaceDir?: string | null;
    /** Workspace the conversation's folder belongs to (1.47.0). */
    workspaceId?: string | null;
  } | null;
  /** As given. */
  sessionId?: string | null;
}

/** `jarvis.status` params. Jarvis mode (1.53.0, WP3): enabled, the Jarvis session, model, folder, budget, pauses. */
export type JarvisStatusParams = Record<string, unknown>;

/** `jarvis.status` result. */
export interface JarvisStatusResult {
  /** Allowance; null while not running. */
  budget?: {
    /** jarvis.budget.dailyTokens; 0 means no cap. */
    dailyTokens: number;
    /** True while either limit is reached: nothing is routed to Jarvis. */
    exhausted?: boolean;
    /** Tokens the Jarvis session used today (local). */
    tokensToday?: number;
    /** jarvis.budget.wakesPerHour. */
    wakesPerHour: number;
    /** Wakes in the current rolling hour. */
    wakesThisHour?: number;
  } | null;
  /** jarvis.delegation.default: the level with no grant. */
  delegationDefault?: "staged" | "full";
  /** settings jarvis.enabled. */
  enabled: boolean;
  /** Jarvis's working folder (jarvis.folder, expanded); its only write root. */
  folder: string;
  /** Project roots with jarvis.expose off. */
  hiddenProjects?: string[];
  /** Model profile Jarvis runs on (jarvis.model); null follows models.default. */
  model?: string | null;
  /** Sessions where the person has taken back authority. */
  paused?: ({
    /** External session, or null. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Project root of the session. */
    project?: string | null;
    /** typing: the person sent input (returns after jarvis.quietMinutes without any); takeover: jarvis.takeover (returns at its limit or on jarvis.handback). */
    reason: "typing" | "takeover";
    /** snowpea session, or null. */
    sessionId?: string | null;
    /** UTC ISO time authority returns; null for a takeover without a limit. */
    until?: string | null;
  })[];
  /** Why it is not running as configured, e.g. an unknown model profile. */
  problems?: string[];
  /** True when the Jarvis service is up and watching sessions (enabled and started). */
  running?: boolean;
  /** The Jarvis session (SessionSummary.role 'jarvis'); null before it was first created. */
  sessionId?: string | null;
}

/** `jarvis.takeover` params. Jarvis mode (1.53.0, WP2): the person takes one session back; Jarvis stops deciding for it until jarvis.handback or the given minutes. */
export interface JarvisTakeoverParams {
  /** External session. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** Hand back automatically after this long; omitted holds until jarvis.handback. */
  minutes?: number | null;
  /** snowpea session. */
  sessionId?: string | null;
}

/** `jarvis.takeover` result. */
export interface JarvisTakeoverResult {
  /** The session's Jarvis state after the call. */
  state: {
    /** False when the session's project has jarvis.expose off: Jarvis neither sees nor decides for it. */
    exposed: boolean;
    /** The grant in force (jarvis.delegation.list id); null for the default. */
    grantId?: string | null;
    /** Delegation in force (the most specific grant: session, then project, then global, then jarvis.delegation.default); null while Jarvis mode is off. */
    level?: "staged" | "full" | null;
    /** Which scope supplied level: a session, project or global grant, or jarvis.delegation.default (no grant); null while level is null. */
    levelScope?: "session" | "project" | "global" | "default" | null;
    /** UTC ISO time Jarvis's authority returns: set when the person types into the session (now + jarvis.quietMinutes, extended by each input) or takes it over with a limit. Null when Jarvis may decide now, or while takenOver holds it. */
    pausedUntil?: string | null;
    /** True after jarvis.takeover without a limit, until jarvis.handback. */
    takenOver?: boolean;
  };
}

/** `jarvis.vault.add` params. Save a login from the secure form (M90 §9.6.3). The value goes only into the encrypted vault; params are never logged. A local person; a remote web login only with jarvis.vault.remoteAdd, reauth and the tunnel unlock (V3), and without allowSessions. */
export interface JarvisVaultAddParams {
  /** A local person only (§7.8.5). */
  allowSessions?: boolean | "all" | string[];
  autoEmailCode?: boolean;
  confirmEachUse?: boolean;
  emailCodeFrom?: string[];
  expiresAt?: string | null;
  /** Lowercase letters, digits, '-'. */
  handle?: string | null;
  label?: string | null;
  /** Exact https origins, at most 5, no wildcards. */
  origins: string[];
  /** Never logged, echoed or returned. */
  password: string;
  /** A remote web login (V3): the remote password again, plus the tunnel unlock over the tunnel; only with jarvis.vault.remoteAdd. */
  reauth?: string | null;
  /** Never stored outside the encrypted record. */
  username: string;
}

/** `jarvis.vault.add` result. */
export interface JarvisVaultAddResult {
  /** One saved login as the person's surfaces see it: never a value or a full username. */
  credential: {
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  };
  /** revoke with logout only: true when every browser profile forgot the login's sites now; false when one could not (its browser was not running, or refused): core forgets them there before that profile is used again. */
  logoutComplete?: boolean | null;
}

/** `jarvis.vault.fillStep` params. Answer a login step of the browser (WP8 'credential' step) from the secure form: a saved login for the step's exact origin (ref), or a typed one, optionally saved. Goes through login_handoff.answer_credential; values are never logged or returned. A remote web login needs reauth and the tunnel unlock (V3). */
export interface JarvisVaultFillStepParams {
  label?: string | null;
  /** Typed: never logged or kept. */
  password?: string | null;
  /** A remote web login (V3). */
  reauth?: string | null;
  /** A saved login (id or handle) whose origins include the step's origin. */
  ref?: string | null;
  /** Also save the typed login in the vault for the step's origin. */
  save?: boolean;
  /** The step (browser.login.list id) that asks for a login. */
  stepId: string;
  /** Typed: never logged or kept. */
  username?: string | null;
}

/** `jarvis.vault.fillStep` result. */
export interface JarvisVaultFillStepResult {
  /** The saved login, with save. */
  credential?: {
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  } | null;
  /** The step's state after the answer (no values). */
  step: Record<string, unknown>;
}

/** `jarvis.vault.list` params. The Jarvis vault (M90 §9.6, capability jarvisVault): saved logins without values, where the key is, and open 2FA code requests. People only. */
export type JarvisVaultListParams = Record<string, unknown>;

/** `jarvis.vault.list` result. */
export interface JarvisVaultListResult {
  credentials?: ({
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  })[];
  /** jarvis.vault.enabled. */
  enabled?: boolean;
  /** Where the master key is: the OS keychain, or the 0600 key file (V1). */
  keySource?: "keyring" | "file" | null;
  /** Shown in Settings when the key is a file (V1). */
  warning?: string | null;
}

/** `jarvis.vault.replace` params. Replace a login's value (clears 'suspect'). A local person only. */
export interface JarvisVaultReplaceParams {
  /** Id or handle. */
  id: string;
  password: string;
  /** Omitted: the stored one stays. */
  username?: string | null;
}

/** `jarvis.vault.replace` result. */
export interface JarvisVaultReplaceResult {
  /** One saved login as the person's surfaces see it: never a value or a full username. */
  credential: {
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  };
  /** revoke with logout only: true when every browser profile forgot the login's sites now; false when one could not (its browser was not running, or refused): core forgets them there before that profile is used again. */
  logoutComplete?: boolean | null;
}

/** `jarvis.vault.revoke` params. Delete a login for good (logout: also forget its sites' cookies in Jarvis's browser). A remote web login needs reauth and the tunnel unlock (V3). */
export interface JarvisVaultRevokeParams {
  /** Id or handle. */
  id: string;
  /** Also forget the site's cookies in Jarvis's browser (host.site.forget). */
  logout?: boolean;
  /** A remote web login (V3). */
  reauth?: string | null;
}

/** `jarvis.vault.revoke` result. */
export interface JarvisVaultRevokeResult {
  /** One saved login as the person's surfaces see it: never a value or a full username. */
  credential: {
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  };
  /** revoke with logout only: true when every browser profile forgot the login's sites now; false when one could not (its browser was not running, or refused): core forgets them there before that profile is used again. */
  logoutComplete?: boolean | null;
}

/** `jarvis.vault.update` params. Label, confirmEachUse, expiresAt, allowSessions (never origins). A remote web login may only narrow. */
export interface JarvisVaultUpdateParams {
  /** A local person only, unless narrowing to false. */
  allowSessions?: boolean | "all" | string[] | null;
  autoEmailCode?: boolean | null;
  confirmEachUse?: boolean | null;
  emailCodeFrom?: string[] | null;
  /** ISO time; '' clears it (a local person only). */
  expiresAt?: string | null;
  /** Id or handle. */
  id: string;
  label?: string | null;
}

/** `jarvis.vault.update` result. */
export interface JarvisVaultUpdateResult {
  /** One saved login as the person's surfaces see it: never a value or a full username. */
  credential: {
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  };
  /** revoke with logout only: true when every browser profile forgot the login's sites now; false when one could not (its browser was not running, or refused): core forgets them there before that profile is used again. */
  logoutComplete?: boolean | null;
}

/** `jarvis.vault.uses` params. A login's recent uses from the Jarvis ledger (handle and origin only). */
export interface JarvisVaultUsesParams {
  /** Id or handle. */
  id: string;
}

/** `jarvis.vault.uses` result. */
export interface JarvisVaultUsesResult {
  uses?: ({
    at: string;
    handle: string;
    origin?: string | null;
    result: string;
    sessionId?: string | null;
    step: string;
  })[];
}

/** `job.cancel` params. Cancel a scheduled job. */
export interface JobCancelParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Target job. */
  jobId: string;
}

/** `job.cancel` result. */
export interface JobCancelResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `job.delete` params. Delete a job, its schedule and run history; optionally its run sessions. */
export interface JobDeleteParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Also delete the sessions its runs opened, with their workspaces, as session.deleteSaved does. A run still in progress is left alone. */
  deleteRuns?: boolean;
  /** Job to delete, with its schedule and run history. */
  jobId: string;
}

/** `job.delete` result. */
export interface JobDeleteResult {
  /** Run sessions deleted with it. */
  deletedSessions?: number;
  /** The deleted job. */
  jobId: string;
}

/** `job.list` params. List scheduled jobs and their next run times. */
export type JobListParams = Record<string, unknown>;

/** `job.list` result. */
export interface JobListResult {
  /** Known jobs. */
  jobs?: ({
    /** 1.68.0: its own approval wait; null: settings scheduler.approvalTimeoutSec. */
    approvalTimeoutSec?: number | null;
    /** How long a held run waits for its host before it is missed. */
    catchUpWindowMinutes?: number;
    /** Channel that receives the output. */
    channel?: string | null;
    /** 'remote_login' when a remote web login (web.remote) scheduled the job over job.schedule; null for every other job (1.55.0). Show it: the job keeps running after that login ends. web.remote.status counts them (remoteJobs). */
    createdBy?: "remote_login" | null;
    /** 'rpc' for job.schedule, 'tool' for schedule_create or /schedule (1.23.0). */
    createdVia?: "rpc" | "tool";
    /** False once the job is cancelled or has run out. */
    enabled?: boolean;
    /** The fingerprint tool.invoke job carries; only the owner sees it. */
    fingerprint?: string | null;
    /** 1.68.0: what its runs may do without asking; job.update removeGrants. */
    grants?: ({
      /** 'approval': answered 'task' on a run's card; 'person': given with job.schedule / job.update. */
      by: "approval" | "person";
      /** UTC ISO time it was given. */
      createdAt?: string | null;
      /** The grant for people, e.g. 'git fetch …'. */
      display: string;
      /** Grant id, for job.update removeGrants. */
      id: string;
      /** 'rule': pattern matches one plain command; 'line': the exact line; 'tool': the tool itself (not a shell). */
      kind: "rule" | "line" | "tool";
      /** kind 'line': the line. */
      line?: string | null;
      /** kind 'rule': the regex. */
      pattern?: string | null;
      /** The tool it allows. */
      tool: string;
    })[];
    /** The newest occurrence when it is waiting for its host or was missed (addendum 12); null otherwise. */
    held?: {
      /** UTC ISO time the occurrence was due. */
      scheduledAt: string;
      /** Where it stands. */
      status: "waiting_for_host" | "missed";
    } | null;
    /** Job id. */
    jobId: string;
    /** How the spec repeats: a cron rule, a one-shot, or a fixed interval. */
    kind?: "cron" | "once" | "interval";
    /** 1.68.0 (jobApprovals): why the last run did not end 'ok' (as job.runs error). A run that waited for an approval nobody gave says 'approval needed: <tool> <command>'; null after an 'ok' run. 1.69.0 (jobMissedRuns): an occurrence missed past the catch-up window says 'missed: <reason>'. */
    lastError?: string | null;
    /** UTC ISO-8601 time of the last firing, null before the first. */
    lastRunAt?: string | null;
    /** 1.68.0: the session the last run opened, to open it. */
    lastSessionId?: string | null;
    /** How the last run ended. */
    lastStatus?: "ok" | "error" | "denied_by_timeout" | null;
    /** The job's meta; only the owner connection sees it. */
    meta?: Record<string, unknown> | null;
    /** Permission mode for the run. */
    mode?: "plan" | "accept" | "auto";
    /** UTC ISO-8601 time of the next firing. */
    nextRunAt?: string | null;
    /** TUI/chat session that also receives every result. */
    originSessionId?: string | null;
    /** True for a job with meta: only its owner may change, run or delete it. */
    owned?: boolean;
    /** The owning browser clientId; only the owner sees it. */
    ownerClientId?: string | null;
    /** Schedule as given. */
    spec: string;
    /** Current job state. */
    state?: "scheduled" | "running" | "cancelled";
    /** What runs it when not an ordinary scheduled session: 'jarvis-task' is a Jarvis mode assistant task (1.53.0, WP8): its own worker session, result handed to Jarvis. */
    target?: string | null;
    /** Prompt run on each firing. */
    task: string;
    /** IANA zone its cron clock times are read in; null is the daemon's (1.53.0). */
    timezone?: string | null;
    /** The job's short name, when it has one (1.33.0). */
    title?: string | null;
    /** 1.68.0: a run of it waits for a person now (the oldest such request). */
    waitingApproval?: {
      /** Answer it with approval.respond. */
      requestId: string;
      /** The run's session. */
      sessionId: string;
      /** The command, or the tool's arguments, shortened. */
      summary: string;
      /** How long the request waits in all. */
      timeoutSec: number;
      /** What it wants to run. */
      tool: string;
    } | null;
  })[];
}

/** `job.nextRunForClient` params. When a host should be awake for its routines (addendum 11). */
export interface JobNextRunForClientParams {
  /** A host's clientId (a browser profile). */
  clientId: string;
}

/** `job.nextRunForClient` result. */
export interface JobNextRunForClientResult {
  /** Earliest run that needs this client's host: a held (waiting_for_host) occurrence or the next firing of a job whose hostToolsFrom is this clientId; null when none. */
  nextRunAt?: string | null;
}

/** `job.preview` params. Read a schedule spec without saving anything (1.10.0): its kind and when a job with it would first fire. An unreadable spec is invalid_params with job.schedule's message. */
export interface JobPreviewParams {
  /** A schedule spec, read exactly as job.schedule reads it (1.10.0). */
  spec: string;
}

/** `job.preview` result. */
export interface JobPreviewResult {
  /** What the spec turned into. */
  kind: "cron" | "once" | "interval";
  /** UTC ISO-8601 time a job with this spec would first fire if saved now. A spec that would never fire is invalid_params, as for job.schedule. */
  nextRunAt?: string | null;
  /** The parsed schedule: the cron expression for 'cron', 'every <n>s' for 'interval', 'once at <UTC ISO>' for 'once'. */
  normalized?: string | null;
}

/** `job.runNow` params. Fire a scheduled job immediately. */
export interface JobRunNowParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Target job. */
  jobId: string;
}

/** `job.runNow` result. */
export interface JobRunNowResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `job.runs` params. A job's run history, newest first (1.33.0). */
export interface JobRunsParams {
  /** Job whose runs to list; an unknown one is invalid_params, as in job.update. */
  jobId: string;
  /** Newest runs to return. */
  limit?: number;
}

/** `job.runs` result. */
export interface JobRunsResult {
  /** Newest first. */
  runs?: ({
    /** UTC ISO time it finished; null while running or held. */
    endedAt?: string | null;
    /** Why a run that did not end 'ok' failed, clipped (runs recorded since 1.33.0). */
    error?: string | null;
    /** Stable id of the occurrence: '<jobId>@<scheduledAt>'. */
    runId: string;
    /** UTC ISO time the occurrence was due. */
    scheduledAt: string;
    /** Session the run opened, when it opened one. */
    sessionId?: string | null;
    /** UTC ISO time it was claimed. */
    startedAt: string;
    /** 'ok', 'error' or 'denied_by_timeout' once finished; 'running', 'waiting_for_host' or 'missed' otherwise. */
    status: string;
    /** What started it; null for a run an older core recorded. */
    trigger?: "schedule" | "runNow" | null;
  })[];
}

/** `job.schedule` params. Schedule a prompt to run unattended. */
export interface JobScheduleParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Named agent that runs the task. */
  agent?: string | null;
  /** 1.68.0: how long a run's approval waits; null: scheduler.approvalTimeoutSec. */
  approvalTimeoutSec?: number | null;
  /** Gateway channel that receives the output. One rule for job.schedule, /schedule and the schedule_create tool (1.55.0): a job made by a remote web login — or in a turn one prompted — is createdBy 'remote_login', reports in the app or the log only, and is never above settings web.remote.maxMode. */
  channel?: string | null;
  /** 1.68.0 (jobApprovals): what every run may do without asking. Only a person: a local IDE/TUI connection, or a local browser 0.4.0+ with actor 'person' and personConfirm 'window'; a remote web login, a connector and Jarvis are refused (jarvis_person_only). The security lists still apply to what a grant covers. */
  grants?: ({
    /** One exact command line. */
    line?: string | null;
    /** Allowlist regex for one plain command. */
    pattern?: string | null;
    /** The tool it allows ('shell' for commands). */
    tool?: string;
  })[] | null;
  /** Opaque data for the host, at most 4 KB of JSON (1.23.0). Only a connection whose system.hello said clientKind 'browser' with a clientId may set it; the job is then owned by that clientId: only it may update, cancel, delete or run it now, see its meta, and no agent tool can change or cancel it. */
  meta?: Record<string, unknown> | null;
  /** Permission mode for the unattended run. Omitted (1.68.0, jobApprovals; owner decision 2026-11-19): 'auto' while settings security.enabled is false and a person makes the routine directly (a local IDE/TUI connection, or a browser with actor 'person'); else 'accept', as before. A raise still needs a person (mode_guard). */
  mode?: "plan" | "accept" | "auto" | null;
  /** 1.68.0: a browser's own confirmation window confirmed the grants. */
  personConfirm?: "window" | null;
  /** Session setup for each run, incl. host tools (1.7.0). */
  sessionTemplate?: {
    /** Named agent that runs the task. */
    agent?: string | null;
    /** A firing whose host is not connected is held as waiting_for_host and starts when the host registers its tools; past this many minutes it is recorded as missed (addendum 11). */
    catchUpWindowMinutes?: number;
    /** Run with a connected client's host tools: a clientKind ("browser"), a clientId or a surface id. */
    hostToolsFrom?: string | null;
    /** How long a run that has started waits for the host's tools to appear; then it fails with host_unavailable (job.event). */
    hostWaitSec?: number;
    /** Permission mode for the run. */
    mode?: "plan" | "accept" | "auto" | null;
  } | null;
  /** Cron expression or natural-language schedule. */
  spec: string;
  /** Prompt run on each firing. */
  task: string;
  /** A short name for the job, shown instead of its task (1.33.0). */
  title?: string | null;
  /** Working directory for the run; defaults to the daemon's home. */
  workdir?: string | null;
}

/** `job.schedule` result. */
export interface JobScheduleResult {
  /** For a job with meta, the fingerprint its runs' tool.invoke job will carry (1.23.0). Seal this value; do not recompute it. */
  fingerprint?: string | null;
  /** Id of the scheduled job. */
  jobId: string;
  /** UTC ISO-8601 time of the first firing. */
  nextRunAt?: string | null;
}

/** `job.update` params. Change an existing job (addendum 12). */
export interface JobUpdateParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** 1.68.0: grants to add (as JobScheduleParams.grants; a person's only). */
  addGrants?: ({
    /** One exact command line. */
    line?: string | null;
    /** Allowlist regex for one plain command. */
    pattern?: string | null;
    /** The tool it allows ('shell' for commands). */
    tool?: string;
  })[] | null;
  /** 1.68.0: how long a run's approval waits; 0 goes back to the setting. */
  approvalTimeoutSec?: number | null;
  /** False pauses the job (no next firing); true resumes it from now on its schedule. */
  enabled?: boolean | null;
  /** Job to change. */
  jobId: string;
  /** 1.68.0 (jobApprovals): the permission mode later runs start in. A raise (e.g. to 'auto') is a person's, as at job.schedule (jarvis_person_only, mode_raise); a remote web login never above web.remote.maxMode. */
  mode?: "plan" | "accept" | "auto" | null;
  /** 1.68.0: a browser's own confirmation window confirmed addGrants. */
  personConfirm?: "window" | null;
  /** 1.68.0: grant ids to remove (JobInfo.grants); anyone who may update it. */
  removeGrants?: string[] | null;
  /** A new schedule spec, parsed like job.schedule's spec; the next run is recomputed. */
  schedule?: string | null;
  /** Template fields to change. */
  sessionTemplate?: {
    /** New catch-up window for held runs. */
    catchUpWindowMinutes?: number | null;
    /** New wait for a started run's host tools. */
    hostWaitSec?: number | null;
  } | null;
  /** A new prompt for every later run (1.33.0); it must not be blank. A job with meta gets a new fingerprint. */
  task?: string | null;
  /** A new short name (1.33.0); '' removes it, null or absent keeps it. */
  title?: string | null;
}

/** `job.update` result. */
export interface JobUpdateResult {
  /** 1.68.0: its own approval wait; null: settings scheduler.approvalTimeoutSec. */
  approvalTimeoutSec?: number | null;
  /** How long a held run waits for its host before it is missed. */
  catchUpWindowMinutes?: number;
  /** Channel that receives the output. */
  channel?: string | null;
  /** 'remote_login' when a remote web login (web.remote) scheduled the job over job.schedule; null for every other job (1.55.0). Show it: the job keeps running after that login ends. web.remote.status counts them (remoteJobs). */
  createdBy?: "remote_login" | null;
  /** 'rpc' for job.schedule, 'tool' for schedule_create or /schedule (1.23.0). */
  createdVia?: "rpc" | "tool";
  /** False once the job is cancelled or has run out. */
  enabled?: boolean;
  /** The fingerprint tool.invoke job carries; only the owner sees it. */
  fingerprint?: string | null;
  /** 1.68.0: what its runs may do without asking; job.update removeGrants. */
  grants?: ({
    /** 'approval': answered 'task' on a run's card; 'person': given with job.schedule / job.update. */
    by: "approval" | "person";
    /** UTC ISO time it was given. */
    createdAt?: string | null;
    /** The grant for people, e.g. 'git fetch …'. */
    display: string;
    /** Grant id, for job.update removeGrants. */
    id: string;
    /** 'rule': pattern matches one plain command; 'line': the exact line; 'tool': the tool itself (not a shell). */
    kind: "rule" | "line" | "tool";
    /** kind 'line': the line. */
    line?: string | null;
    /** kind 'rule': the regex. */
    pattern?: string | null;
    /** The tool it allows. */
    tool: string;
  })[];
  /** The newest occurrence when it is waiting for its host or was missed (addendum 12); null otherwise. */
  held?: {
    /** UTC ISO time the occurrence was due. */
    scheduledAt: string;
    /** Where it stands. */
    status: "waiting_for_host" | "missed";
  } | null;
  /** Job id. */
  jobId: string;
  /** How the spec repeats: a cron rule, a one-shot, or a fixed interval. */
  kind?: "cron" | "once" | "interval";
  /** 1.68.0 (jobApprovals): why the last run did not end 'ok' (as job.runs error). A run that waited for an approval nobody gave says 'approval needed: <tool> <command>'; null after an 'ok' run. 1.69.0 (jobMissedRuns): an occurrence missed past the catch-up window says 'missed: <reason>'. */
  lastError?: string | null;
  /** UTC ISO-8601 time of the last firing, null before the first. */
  lastRunAt?: string | null;
  /** 1.68.0: the session the last run opened, to open it. */
  lastSessionId?: string | null;
  /** How the last run ended. */
  lastStatus?: "ok" | "error" | "denied_by_timeout" | null;
  /** The job's meta; only the owner connection sees it. */
  meta?: Record<string, unknown> | null;
  /** Permission mode for the run. */
  mode?: "plan" | "accept" | "auto";
  /** UTC ISO-8601 time of the next firing. */
  nextRunAt?: string | null;
  /** TUI/chat session that also receives every result. */
  originSessionId?: string | null;
  /** True for a job with meta: only its owner may change, run or delete it. */
  owned?: boolean;
  /** The owning browser clientId; only the owner sees it. */
  ownerClientId?: string | null;
  /** Schedule as given. */
  spec: string;
  /** Current job state. */
  state?: "scheduled" | "running" | "cancelled";
  /** What runs it when not an ordinary scheduled session: 'jarvis-task' is a Jarvis mode assistant task (1.53.0, WP8): its own worker session, result handed to Jarvis. */
  target?: string | null;
  /** Prompt run on each firing. */
  task: string;
  /** IANA zone its cron clock times are read in; null is the daemon's (1.53.0). */
  timezone?: string | null;
  /** The job's short name, when it has one (1.33.0). */
  title?: string | null;
  /** 1.68.0: a run of it waits for a person now (the oldest such request). */
  waitingApproval?: {
    /** Answer it with approval.respond. */
    requestId: string;
    /** The run's session. */
    sessionId: string;
    /** The command, or the tool's arguments, shortened. */
    summary: string;
    /** How long the request waits in all. */
    timeoutSec: number;
    /** What it wants to run. */
    tool: string;
  } | null;
}

/** `llm.sample` params. One tool-less model call for a session's browser host (1.14.0): no tools, no history, nothing written to the transcript except a usage event. The session's host only ('unauthorized' otherwise); 'unavailable' when no model can answer; with schema, 'invalid_output' when the answer does not validate. */
export interface LlmSampleParams {
  /** 1.55.0: up to 4 images sent with the input (each at most 6 MB decoded, 12 MB together). A model known not to take images refuses the call with 'unavailable', details.reason 'model_cannot_see'; use modelCategory 'vision'. An image that does not decode is 'invalid_params'. */
  images?: ({
    /** The bytes, base64 (at most 6 MB decoded). */
    dataBase64: string;
    /** The image's type. */
    mime: "image/png" | "image/jpeg" | "image/webp" | "image/gif";
  })[] | null;
  /** Page-derived text; sent as the user message, fenced and marked untrusted. */
  input: string;
  /** Output token cap, at most 4096. */
  maxTokens?: number;
  /** 'fast' = browser.fastModel (then models.categories.fast, then the session's model); 'default' = the session's model; 'standard' (1.33.0) = models.categories.standard, then the session's model; 'deep' (1.33.0) = models.categories.deep, then .standard, then the session's model; 'vision' (1.55.0) = models.categories.vision only: with none configured the call is refused with 'unavailable', details.reason 'no_vision_model'. */
  modelCategory?: "fast" | "default" | "standard" | "deep" | "vision";
  /** JSON Schema the answer must match. With it the model is told to answer JSON only, and an answer that does not validate is 'invalid_output'. */
  schema?: Record<string, unknown> | null;
  /** Put the schema instruction after the fenced input (with task) instead of in the system message, for a schema that varies per call (1.21.0). */
  schemaAfterInput?: boolean;
  /** Session whose provider settings and bill this call uses; its host only. Omitted (1.40.0, capability 'llmSampleHost'): a host-level call for a connection that has registered host tools -- the default model of this daemon (models.default), with 'fast', 'standard' and 'deep' choosing browser.fastModel / models.categories as for a session. No session is billed and no usage event is written. */
  sessionId?: string | null;
  /** Instructions the host wrote. */
  system?: string | null;
  /** Trusted per-call instruction from the host, placed after the fenced input, so system + page stay a prefix several samples of one page share (1.21.0). */
  task?: string | null;
}

/** `llm.sample` result. */
export interface LlmSampleResult {
  /** The validated JSON value, when a schema was given. */
  json?: unknown;
  /** 'vendor:model' that answered. */
  model: string;
  /** The answer, when no schema was given. */
  text?: string | null;
  /** Tokens the call used. */
  usage: {
    inputTokens?: number;
    outputTokens?: number;
  };
}

/** `lsp.catalog` params. List every registered language server, regardless of whether it has started. */
export type LspCatalogParams = Record<string, unknown>;

/** `lsp.catalog` result. */
export interface LspCatalogResult {
  /** One row per registered server id. */
  servers?: ({
    /** True when its binary is found now, on PATH or under $SNOWPEA_HOME/lsp (1.29.0). A rustup proxy without the component does not count. */
    available?: boolean;
    /** True when settings (lsp.disabled, a default-off id, or an explicit lsp.servers override) keep this server from starting. */
    disabled: boolean;
    /** Extensions or whole filenames this server claims. */
    extensions?: string[];
    /** 1.68.0 (lspInstallReasons): one English line on how to get the toolchain. */
    hint?: string | null;
    /** Server id, e.g. 'pyright' or 'gopls'. */
    id: string;
    /** A command that installs it manually, e.g. 'pip install ty'. */
    installHint?: string | null;
    /** True when lsp.install or lsp.autoInstall could obtain it (npm/pip/go/dotnet/rustup); False means it must already be on PATH. */
    installable: boolean;
    /** LSP language ids this server's extensions map to. */
    languageIds?: string[];
    /** True when that binary is under $SNOWPEA_HOME/lsp. */
    managed?: boolean;
    /** While it is not available: what must be on PATH first, e.g. 'npm', 'go', 'dotnet', or for a PATH-only server the toolchain or command that provides it ('gem install ruby-lsp'). Null when lsp.install can do it as is. 1.68.0: '.NET SDK' for a .NET server while no SDK is found (dotnet on PATH with the runtime only counts as none). */
    needs?: string | null;
    /** 1.68.0 (lspToolchainInstall), with reason needs_toolchain and toolchainInstallable: what lsp.install {withToolchain: true} would download, as LspInstallItem.needsToolchain, so a client can offer the server together with the toolchain in one click. sizeMb is an estimate and version null when the release metadata could not be read in time. */
    needsToolchain?: {
      /** Toolchain name: 'dotnet-sdk'. */
      name: string;
      /** Download size in MB (an estimate when unknown). */
      sizeMb?: number | null;
      /** Where it comes from: the archive's https URL on Microsoft's host. */
      source?: string | null;
      /** The version that would be installed, when known. */
      version?: string | null;
    } | null;
    /** The binary found, when available. */
    path?: string | null;
    /** 1.68.0 (lspInstallReasons): 'needs_toolchain' while it is not available and its installer's toolchain is missing (see toolchain, hint, url). Null otherwise. */
    reason?: "needs_toolchain" | null;
    /** 1.68.0 (lspInstallReasons), with reason needs_toolchain: 'dotnet-sdk', 'go', 'rustup', 'node' or 'python'. */
    toolchain?: string | null;
    /** 1.68.0 (lspToolchainInstall), with reason needs_toolchain: true when lsp.install {withToolchain: true} can install that toolchain itself (dotnet-sdk today). Also set (true) with toolchainInstalled. */
    toolchainInstallable?: boolean | null;
    /** 1.68.0 (lspToolchainInstall): for a server whose installer uses a toolchain core can install (toolchain, e.g. 'dotnet-sdk', is then set too): true while core's own copy is installed (lsp.toolchain.remove deletes it), false while it is not. Null for other servers. A system-wide SDK does not count. */
    toolchainInstalled?: boolean | null;
    /** 1.68.0: with toolchainInstalled true, the MB core's own copy takes on disk (recorded at install; null for a copy installed before that). */
    toolchainSizeMb?: number | null;
    /** 1.68.0: with toolchainInstalled true, the version of core's own copy. */
    toolchainVersion?: string | null;
    /** 1.68.0 (lspInstallReasons): the toolchain's official download page. */
    url?: string | null;
  })[];
}

/** `lsp.install` params. Install language servers the user asked for, even with lsp.autoInstall off. */
export interface LspInstallParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Server ids to install. Null: every installable server that is enabled and not available. Runs even with lsp.autoInstall false: the request is the consent. */
  ids?: string[] | null;
  /** 1.68.0: a browser's 'window' — its person confirmed the toolchain download in the browser's own window (size and source shown). Needed with withToolchain. */
  personConfirm?: "window" | null;
  /** 1.68.0 (lspToolchainInstall): also install a missing toolchain the result offered as needsToolchain (the .NET SDK, from Microsoft, sha512-verified, into a per-user directory core owns), then the server. A person's only: a local IDE/TUI/CLI, or a local browser 0.4.0+ with actor 'person' and personConfirm 'window'; a remote web login, a connector, Jarvis or an in-process caller is refused (jarvis_person_only). */
  withToolchain?: boolean;
}

/** `lsp.install` result. */
export interface LspInstallResult {
  /** One per id. */
  results?: ({
    /** 1.68.0, with npm_failed: npm's last error lines (not the log-file line), at most 800 characters. */
    detail?: string | null;
    /** Why not, when not ok. */
    error?: string | null;
    /** 1.68.0: as LspCatalogEntry.hint. */
    hint?: string | null;
    /** Server id. */
    id: string;
    /** True when an installer ran (ok or not); false when it was already there. */
    installed?: boolean;
    /** 1.68.0 (lspToolchainInstall), with needs_toolchain: what lsp.install {withToolchain: true} would download — show it in the confirm. Absent when core cannot install that toolchain. */
    needsToolchain?: {
      /** Toolchain name: 'dotnet-sdk'. */
      name: string;
      /** Download size in MB (an estimate when unknown). */
      sizeMb?: number | null;
      /** Where it comes from: the archive's https URL on Microsoft's host. */
      source?: string | null;
      /** The version that would be installed, when known. */
      version?: string | null;
    } | null;
    /** 1.68.0, with npm_failed: npm's error code, e.g. 'ERESOLVE', 'EACCES', 'ENOTFOUND', 'E404'; null when npm printed none. */
    npmCode?: string | null;
    /** True when the server's binary is there now. */
    ok: boolean;
    /** The binary, when ok. */
    path?: string | null;
    /** 1.68.0 (lspInstallReasons), when not ok: 'needs_toolchain' (toolchain, hint, url; also when dotnet exits 2147516571 sdk-not-found), 'npm_failed' (npmCode, detail), 'toolchain_failed' (toolchainError: the withToolchain install failed). Null for any other failure. */
    reason?: "needs_toolchain" | "npm_failed" | "toolchain_failed" | null;
    /** 1.68.0: as LspCatalogEntry.toolchain. */
    toolchain?: string | null;
    /** 1.68.0, with toolchain_failed: busy, cancelled, network, metadata, source, checksum, disk_full, archive, io or unsupported. */
    toolchainError?: string | null;
    /** 1.68.0: as LspCatalogEntry.toolchainInstallable. */
    toolchainInstallable?: boolean | null;
    /** 1.68.0: as LspCatalogEntry.url. */
    url?: string | null;
  })[];
}

/** `lsp.restart` params. Stop a language server (or all) so it starts afresh; missing ones are re-probed. */
export interface LspRestartParams {
  /** Server id; null restarts every server and re-probes. */
  id?: string | null;
}

/** `lsp.restart` result. */
export interface LspRestartResult {
  /** Ids stopped or forgotten; each starts afresh on its next edit. */
  restarted?: string[];
}

/** `lsp.status` params. Report every language server the daemon has started and its state. */
export type LspStatusParams = Record<string, unknown>;

/** `lsp.status` result. */
export interface LspStatusResult {
  /** One row per (server, root) pair. */
  servers?: ({
    /** Server id, e.g. 'pyright' or 'gopls'. */
    id: string;
    /** LSP language id the server's first extension maps to. */
    languageId?: string;
    /** Process id while it is running. */
    pid?: number | null;
    /** Why it is not ready (1.29.0): 'not installed', 'not for this project', 'exited: code N', 'initialize failed: …', 'idle' (stopped by the idle sweep; the next edit restarts it). Null while it is fine. */
    reason?: string | null;
    /** Project root the server was started in. */
    root: string;
    /** starting, ready, broken or stopped. */
    state: "starting" | "ready" | "broken" | "stopped";
  })[];
}

/** `lsp.toolchain.cancel` params. Stop a running toolchain install (1.68.0). */
export interface LspToolchainCancelParams {
  /** Browser marker: see ActorParams. */
  actor?: "person" | null;
  /** Toolchain name: 'dotnet-sdk'. */
  name: string;
  /** A browser's 'window' (needed for remove, as for withToolchain). */
  personConfirm?: "window" | null;
}

/** `lsp.toolchain.cancel` result. */
export interface LspToolchainCancelResult {
  /** True when an install was running and was stopped; the lsp.install that ran it answers toolchain_failed / cancelled. */
  cancelled: boolean;
  /** Toolchain name. */
  name: string;
}

/** `lsp.toolchain.remove` params. Delete a toolchain core installed for language servers (1.68.0). */
export interface LspToolchainRemoveParams {
  /** Browser marker: see ActorParams. */
  actor?: "person" | null;
  /** Toolchain name: 'dotnet-sdk'. */
  name: string;
  /** A browser's 'window' (needed for remove, as for withToolchain). */
  personConfirm?: "window" | null;
}

/** `lsp.toolchain.remove` result. */
export interface LspToolchainRemoveResult {
  /** Toolchain name. */
  name: string;
  /** True when core's own copy was there and is gone (its downloads too). */
  removed: boolean;
}

/** `machine.add` params. Register an SSH target; a pasted key is stored locally only (1.76.0; auth since 1.84.0, machinePasswordAuth). */
export interface MachineAddParams {
  /** 1.84.0 (machinePasswordAuth): use password login instead of ssh keys. */
  auth?: "key" | "password";
  autoConnect?: boolean;
  /** Path to an existing private key file. */
  keyPath?: string | null;
  label?: string | null;
  /** A private key pasted here; stored under $SNOWPEA_HOME/machines/<id>/id_key. */
  pastedKey?: string | null;
  remoteCwd?: string | null;
  /** user@host[:port] */
  target: string;
}

/** `machine.add` result. */
export interface MachineAddResult {
  ask?: {
    fingerprint?: string | null;
    host?: string | null;
    id: string;
    keyType?: string | null;
    kind: "hostKey" | "install" | "password" | "passphrase";
    /** 1.81.0 (capability machinePassword): OpenSSH prompt text, sanitized. Clients must show it as "<host> (remote server) asks: …" (quoted), never as a snowpea message. */
    question?: string | null;
    /** 1.81.0 (capability machinePassword): ssh account for password asks. */
    user?: string | null;
    version?: string | null;
  } | null;
  /** 1.84.0 (machinePasswordAuth): ssh key vs password login; password machines skip stored keys. */
  auth?: "key" | "password";
  autoConnect?: boolean;
  error?: string | null;
  host: string;
  id: string;
  jarvisAllowed?: boolean;
  keyPath?: string | null;
  label: string;
  pastedKey?: boolean;
  port?: number | null;
  remoteCwd?: string | null;
  /** Per-machine override for how snowpea sessions open (1.77.0, jarvisRemote); null uses ui.remoteSessionView. */
  sessionView?: "chat" | "terminal" | null;
  status?: "off" | "connecting" | "connected" | "asking" | "error";
  user?: string | null;
}

/** `machine.answer` params. Answer a host-key or install ask from machine.connect (1.76.0). */
export interface MachineAnswerParams {
  answer: boolean;
  askId: string;
  id: string;
  /** 1.81.0 (capability machinePassword): password or key passphrase for a password ask when answer is true; never stored, logged or echoed. */
  secret?: string | null;
}

/** `machine.answer` result. */
export interface MachineAnswerResult {
  ask?: {
    fingerprint?: string | null;
    host?: string | null;
    id: string;
    keyType?: string | null;
    kind: "hostKey" | "install" | "password" | "passphrase";
    /** 1.81.0 (capability machinePassword): OpenSSH prompt text, sanitized. Clients must show it as "<host> (remote server) asks: …" (quoted), never as a snowpea message. */
    question?: string | null;
    /** 1.81.0 (capability machinePassword): ssh account for password asks. */
    user?: string | null;
    version?: string | null;
  } | null;
  error?: string | null;
  status: "connecting" | "connected" | "asking" | "error";
}

/** `machine.connect` params. Connect over ssh and open a tunnel to the remote daemon (1.76.0). */
export interface MachineConnectParams {
  id: string;
}

/** `machine.connect` result. */
export interface MachineConnectResult {
  ask?: {
    fingerprint?: string | null;
    host?: string | null;
    id: string;
    keyType?: string | null;
    kind: "hostKey" | "install" | "password" | "passphrase";
    /** 1.81.0 (capability machinePassword): OpenSSH prompt text, sanitized. Clients must show it as "<host> (remote server) asks: …" (quoted), never as a snowpea message. */
    question?: string | null;
    /** 1.81.0 (capability machinePassword): ssh account for password asks. */
    user?: string | null;
    version?: string | null;
  } | null;
  error?: string | null;
  status: "connecting" | "connected" | "asking" | "error";
}

/** `machine.disconnect` params. Close the tunnel; the remote daemon keeps running (1.76.0). */
export interface MachineDisconnectParams {
  id: string;
}

/** `machine.disconnect` result. */
export interface MachineDisconnectResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `machine.list` params. Remote machines registered on this computer (1.76.0, remoteMachines). */
export type MachineListParams = Record<string, unknown>;

/** `machine.list` result. */
export interface MachineListResult {
  machines?: ({
    ask?: {
      fingerprint?: string | null;
      host?: string | null;
      id: string;
      keyType?: string | null;
      kind: "hostKey" | "install" | "password" | "passphrase";
      /** 1.81.0 (capability machinePassword): OpenSSH prompt text, sanitized. Clients must show it as "<host> (remote server) asks: …" (quoted), never as a snowpea message. */
      question?: string | null;
      /** 1.81.0 (capability machinePassword): ssh account for password asks. */
      user?: string | null;
      version?: string | null;
    } | null;
    /** 1.84.0 (machinePasswordAuth): ssh key vs password login; password machines skip stored keys. */
    auth?: "key" | "password";
    autoConnect?: boolean;
    error?: string | null;
    host: string;
    id: string;
    jarvisAllowed?: boolean;
    keyPath?: string | null;
    label: string;
    pastedKey?: boolean;
    port?: number | null;
    remoteCwd?: string | null;
    /** Per-machine override for how snowpea sessions open (1.77.0, jarvisRemote); null uses ui.remoteSessionView. */
    sessionView?: "chat" | "terminal" | null;
    status?: "off" | "connecting" | "connected" | "asking" | "error";
    user?: string | null;
  })[];
}

/** `machine.remove` params. Forget a machine and disconnect it (1.76.0). */
export interface MachineRemoveParams {
  id: string;
}

/** `machine.remove` result. */
export interface MachineRemoveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `machine.sshHosts` params. Concrete ssh config host aliases on this computer (1.82.0, machineKeys). */
export type MachineSshHostsParams = Record<string, unknown>;

/** `machine.sshHosts` result. */
export interface MachineSshHostsResult {
  hosts?: ({
    alias: string;
    hostName?: string | null;
    identityFile?: string | null;
    port?: number | null;
    user?: string | null;
  })[];
}

/** `machine.sshKeys` params. Candidate private keys under this computer's ~/.ssh (1.82.0, machineKeys). */
export type MachineSshKeysParams = Record<string, unknown>;

/** `machine.sshKeys` result. */
export interface MachineSshKeysResult {
  keys?: ({
    comment?: string | null;
    /** True when group and other bits are off. */
    modeOk?: boolean;
    name: string;
    path: string;
    type?: string | null;
  })[];
}

/** `machine.update` params. Change label, connection fields, cwd, auto-connect or the per-machine Jarvis switch (1.76.0; host/user/port/keyPath since 1.82.0, machineKeys; auth since 1.84.0, machinePasswordAuth). */
export interface MachineUpdateParams {
  /** 1.84.0 (machinePasswordAuth): switch between key and password login. */
  auth?: "key" | "password" | null;
  autoConnect?: boolean | null;
  /** SSH host or config alias (1.82.0, machineKeys). */
  host?: string | null;
  id: string;
  jarvisAllowed?: boolean | null;
  /** Private key path; empty or null lets ssh choose (1.82.0, machineKeys). */
  keyPath?: string | null;
  label?: string | null;
  /** SSH port (1.82.0, machineKeys). */
  port?: number | null;
  remoteCwd?: string | null;
  sessionView?: "chat" | "terminal" | null;
  /** SSH user (1.82.0, machineKeys). */
  user?: string | null;
}

/** `machine.update` result. */
export interface MachineUpdateResult {
  ask?: {
    fingerprint?: string | null;
    host?: string | null;
    id: string;
    keyType?: string | null;
    kind: "hostKey" | "install" | "password" | "passphrase";
    /** 1.81.0 (capability machinePassword): OpenSSH prompt text, sanitized. Clients must show it as "<host> (remote server) asks: …" (quoted), never as a snowpea message. */
    question?: string | null;
    /** 1.81.0 (capability machinePassword): ssh account for password asks. */
    user?: string | null;
    version?: string | null;
  } | null;
  /** 1.84.0 (machinePasswordAuth): ssh key vs password login; password machines skip stored keys. */
  auth?: "key" | "password";
  autoConnect?: boolean;
  error?: string | null;
  host: string;
  id: string;
  jarvisAllowed?: boolean;
  keyPath?: string | null;
  label: string;
  pastedKey?: boolean;
  port?: number | null;
  remoteCwd?: string | null;
  /** Per-machine override for how snowpea sessions open (1.77.0, jarvisRemote); null uses ui.remoteSessionView. */
  sessionView?: "chat" | "terminal" | null;
  status?: "off" | "connecting" | "connected" | "asking" | "error";
  user?: string | null;
}

/** `mcp.add` params. Write an MCP server into the project or global .mcp.json and start it. */
export interface McpAddParams {
  /** Add the entry despite the security findings mcp_unsafe reported (1.33.0). Does not let it overwrite a name already declared in the file. */
  acceptFindings?: boolean;
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Arguments, argv style; never a shell string. */
  args?: string[] | null;
  /** Executable for a stdio server. */
  command?: string | null;
  /** Working directory for a stdio server. */
  cwd?: string | null;
  /** Keep the entry but never start the server. */
  disabled?: boolean | null;
  /** Environment for the child process. mcp.update, and mcp.test on a saved server, merge it key by key into the saved env (1.33.0); envRemove deletes keys. */
  env?: Record<string, string> | null;
  /** acceptFindings and replace together, as before 1.33.0. */
  force?: boolean;
  /** HTTP headers sent with every request. mcp.update, and mcp.test on a saved server, merge them key by key into the saved headers (1.33.0); headersRemove deletes keys. */
  headers?: Record<string, string> | null;
  /** Server name; ^[a-zA-Z0-9_-]{1,64}$. */
  name: string;
  /** OAuth client settings for an http/sse server (1.34.0); mcp.update merges them key by key. */
  oauth?: {
    /** Client ID registered with the server's authorization server; needed when it offers no dynamic client registration (RFC 7591). */
    clientId?: string | null;
    /** Secret of a confidential client; write it as ${NAME} to keep it in credentials.json. Never reported back. */
    clientSecret?: string | null;
    /** Scopes to ask for, space separated; default: what the server advertises. */
    scope?: string | null;
  } | null;
  /** Permission tag for the server's tools; stored in settings. */
  permission?: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside" | null;
  /** Catalog id copied before the explicit fields are applied. */
  preset?: string | null;
  /** Overwrite an entry already declared under this name in the target file instead of answering mcp_exists (1.33.0). Does not accept security findings. */
  replace?: boolean;
  /** Which file to write: $SNOWPEA_HOME/.mcp.json (global, the default since 1.23.0, so every project sees it) or the project's .mcp.json. */
  scope?: "project" | "global";
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Probe the server before saving; nothing is written if it fails. */
  test?: boolean;
  /** Startup cap, in seconds. */
  timeoutSec?: number | null;
  /** Per-call cap, in seconds. */
  toolTimeoutSec?: number | null;
  /** Never register these tools of the server. [] clears the filter; null or absent leaves it as saved. */
  toolsExclude?: string[] | null;
  /** Register only these tools of the server. [] clears the filter; null or absent leaves it as saved. */
  toolsInclude?: string[] | null;
  /** Force a transport instead of inferring it. */
  type?: "stdio" | "http" | "sse" | null;
  /** Endpoint for an http or sse server. From a remote web login (1.55.0): a NEW url server may be added in the global scope (the project .mcp.json is a control file: protected, details.reason local_only, for mcp.add, update and remove), without any ${VAR} in its fields (jarvis_person_only, details {reason: 'local_only', what: 'variable'}); the url, headers and oauth of a SAVED server are a local person's to change (what: 'target') — in mcp.add with replace, mcp.update, mcp.test with overrides and settings.set mcp.servers.*. An entry a remote login adds is saved with savedBy: 'remote_login' and never expands a credentials.json value. No entry expands a SNOWPEA_* environment variable. */
  url?: string | null;
  /** Project directory for scope=project. */
  workdir?: string | null;
}

/** `mcp.add` result. */
export interface McpAddResult {
  /** OAuth standing (1.34.0). A probe that met 401 still writes the entry, with state needs_auth, so the client can go on to mcp.authorize. */
  auth?: {
    /** The entry's configured oauth.clientId, when it has one. */
    clientId?: string | null;
    /** True when the server asked for authorization (answered 401) or a sign-in is stored for it. */
    required?: boolean;
    /** ok (tokens stored for this URL), needs_auth (the server answered 401 and a refresh did not help: call mcp.authorize) or none. */
    state?: "ok" | "needs_auth" | "none";
  };
  /** Why the server did not start. */
  error?: string | null;
  /** True when the entry was written. */
  ok?: boolean;
  /** File the entry was written to. */
  path: string;
  /** State of the server after the write. */
  state?: "stopped" | "starting" | "ready" | "error";
  /** Tools the probe found, so a client can offer a picker. */
  tools?: ({
    /** One-line description from the server. */
    description?: string;
    /** Tool name as the server reports it, without the mcp__ prefix. */
    name: string;
  })[];
  /** Security findings that --force accepted. */
  warnings?: string[];
}

/** `mcp.authorize` params. Start an OAuth sign-in for a remote MCP server; returns the consent URL (1.34.0). */
export interface McpAuthorizeParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Server name. */
  name: string;
  /** OAuth scopes to ask for; default: the entry's oauth.scope, then the server's WWW-Authenticate scope, then its advertised scopes_supported. */
  oauthScope?: string | null;
  /** Redirect URI the host catches itself (its own tab) and hands back with mcp.authorize.complete: http on 127.0.0.1, localhost or [::1] (any port), https, or a private-use scheme; never javascript:, data:, file: or a fragment (invalid_params). Omitted, the daemon listens on http://127.0.0.1:<random port>/callback and completes on its own. */
  redirectUri?: string | null;
  /** Which declaration signs in: the global or the project entry of this name. Omitted, the one in effect; but when a project or plugin entry shadows a global one with another URL, that is invalid_params and scope is required, so a cloned project cannot collect the sign-in meant for the global server. */
  scope?: "project" | "global" | null;
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Project directory that declares it. */
  workdir?: string | null;
}

/** `mcp.authorize` result. */
export interface McpAuthorizeResult {
  /** When the flow stops waiting, ISO-8601 UTC. */
  expiresAt: string;
  /** Redirect URI the consent URL carries: the given one or the loopback listener. */
  redirectUri: string;
  /** Canonical resource (RFC 8707) the token will be for; the host can check it matches serverUrl before opening url. */
  resource: string;
  /** Scope of the declaration signing in. */
  scope: "project" | "global" | "plugin" | "settings";
  /** URL of the entry signing in, for the host to show before opening url. */
  serverUrl: string;
  /** Opaque flow id; mcp.authorize.complete takes it back. */
  state: string;
  /** Consent URL to open in a browser. */
  url: string;
}

/** `mcp.authorize.complete` params. Finish an mcp.authorize flow with the code the host's own redirect caught. Not from a remote web login (1.55.0): jarvis_person_only, details.reason local_only. */
export interface McpAuthorizeCompleteParams {
  /** The redirect's ?code=. */
  code?: string | null;
  /** The redirect's ?error=, when the user or server refused. */
  error?: string | null;
  /** The redirect's ?iss= (RFC 9207). Checked against the authorization server's issuer; required when it advertises authorization_response_iss_parameter_supported. */
  iss?: string | null;
  /** The state mcp.authorize returned (the redirect's ?state=). */
  state: string;
}

/** `mcp.authorize.complete` result. */
export interface McpAuthorizeCompleteResult {
  /** Server the sign-in was for. */
  name: string;
  /** True when the tokens were stored. */
  ok?: boolean;
  /** Server state after the restart with the new token. */
  state?: "stopped" | "starting" | "ready" | "error";
}

/** `mcp.catalog` params. The curated MCP servers a client can offer as presets. */
export type McpCatalogParams = Record<string, unknown>;

/** `mcp.catalog` result. */
export interface McpCatalogResult {
  /** Curated servers, in display order. */
  entries?: ({
    /** How the server authenticates (1.34.0): oauth (sign in with mcp.authorize after adding it), token (a key listed in needs) or none. */
    auth?: "oauth" | "token" | "none";
    /** What the server does. */
    description?: string;
    /** The .mcp.json entry this preset writes. */
    entry?: Record<string, unknown>;
    /** Where the server is documented. */
    homepage?: string;
    /** Catalog id, e.g. 'github'. */
    id: string;
    /** Human name. */
    label: string;
    /** Variables the user must supply. The entry refers to them as ${NAME} (1.34.0), so the value can live in credentials.json or the daemon's environment, or a client may write it into the entry instead. */
    needs?: string[];
    /** stdio, http or sse. */
    transport: "stdio" | "http" | "sse";
  })[];
}

/** `mcp.deauthorize` params. Forget a remote MCP server's stored OAuth tokens (1.34.0). */
export interface McpDeauthorizeParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Server name. */
  name: string;
  /** Forget the sign-in of this scope's declaration; omitted, the one in effect, or every record of the name when none is declared. */
  scope?: "project" | "global" | null;
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Project directory that declares it. */
  workdir?: string | null;
}

/** `mcp.deauthorize` result. */
export interface McpDeauthorizeResult {
  /** True when the call ran. */
  ok?: boolean;
  /** True when a stored sign-in was deleted. */
  removed?: boolean;
}

/** `mcp.list` params. List every configured MCP server with its scope, state and tools. */
export interface McpListParams {
  /** Also list each declaration another scope overrides under the same name, marked shadowed: true (1.33.0). Off by default, so a client keyed by name keeps one row per server. */
  includeShadowed?: boolean;
  /** Session whose workdir to read. */
  sessionId?: string | null;
  /** Project directory; defaults to the session's, then the daemon's. */
  workdir?: string | null;
}

/** `mcp.list` result. */
export interface McpListResult {
  /** One row per configured server, project entries winning; with includeShadowed, each declaration that loses to another scope follows its winner with shadowed: true (1.33.0). */
  servers?: ({
    /** Arguments, argv style. */
    args?: string[];
    /** OAuth standing (1.34.0): needs_auth when the server answered 401, so a client can offer a sign-in instead of showing a generic error. */
    auth?: {
      /** The entry's configured oauth.clientId, when it has one. */
      clientId?: string | null;
      /** True when the server asked for authorization (answered 401) or a sign-in is stored for it. */
      required?: boolean;
      /** ok (tokens stored for this URL), needs_auth (the server answered 401 and a refresh did not help: call mcp.authorize) or none. */
      state?: "ok" | "needs_auth" | "none";
    };
    /** Executable, for a stdio server. */
    command?: string | null;
    /** Working directory for a stdio server. */
    cwd?: string | null;
    /** True when the entry is kept but never started. */
    disabled?: boolean;
    /** Names of the environment variables set for the server; never their values. */
    envKeys?: string[];
    /** Why the last start failed. */
    error?: string | null;
    /** Names of the HTTP headers sent to the server; never their values. */
    headerKeys?: string[];
    /** Server name; the key under mcpServers. */
    name: string;
    /** Permission tag every tool of this server is judged by. */
    permission?: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside";
    /** Plugin that brings a plugin-scoped entry. */
    plugin?: string | null;
    /** project, global, plugin or settings. */
    scope: "project" | "global" | "plugin" | "settings";
    /** True for a declaration another scope overrides under the same name (a global entry hidden by a project one, 1.33.0): listed so a client knows the name is taken there too, but never started. */
    shadowed?: boolean;
    /** stopped, starting, ready or error. */
    state?: "stopped" | "starting" | "ready" | "error";
    /** Startup cap override, in seconds. */
    timeoutSec?: number | null;
    /** Tools the server contributed after filtering. */
    toolCount?: number;
    /** Per-call cap override, in seconds. */
    toolTimeoutSec?: number | null;
    /** The tools themselves; filled once the server is ready. */
    tools?: ({
      /** One-line description from the server. */
      description?: string;
      /** Tool name as the server reports it, without the mcp__ prefix. */
      name: string;
    })[];
    /** These tools are never registered. */
    toolsExclude?: string[];
    /** Only these tools are registered, when set. */
    toolsInclude?: string[];
    /** stdio, http or sse. */
    transport: "stdio" | "http" | "sse";
    /** Endpoint, for an http or sse server. */
    url?: string | null;
  })[];
}

/** `mcp.preset.apply` params. Assistant presets (1.53.0, WP8): add the preset's MCP server with the given inputs and schedule the chosen recipes. */
export interface McpPresetApplyParams {
  /** Preset to apply. */
  id: string;
  /** Values for its inputs, by name. */
  inputs?: Record<string, string>;
  /** Server name; default the preset id. */
  name?: string | null;
  /** Recipe ids to schedule as jarvis-task jobs. */
  recipes?: string[];
  /** Where the server entry is written. */
  scope?: "project" | "global";
  /** Project folder for scope 'project'. */
  workdir?: string | null;
}

/** `mcp.preset.apply` result. */
export interface McpPresetApplyResult {
  /** What mcp.add reported for the first entry. */
  add: {
    /** OAuth standing (1.34.0). A probe that met 401 still writes the entry, with state needs_auth, so the client can go on to mcp.authorize. */
    auth?: {
      /** The entry's configured oauth.clientId, when it has one. */
      clientId?: string | null;
      /** True when the server asked for authorization (answered 401) or a sign-in is stored for it. */
      required?: boolean;
      /** ok (tokens stored for this URL), needs_auth (the server answered 401 and a refresh did not help: call mcp.authorize) or none. */
      state?: "ok" | "needs_auth" | "none";
    };
    /** Why the server did not start. */
    error?: string | null;
    /** True when the entry was written. */
    ok?: boolean;
    /** File the entry was written to. */
    path: string;
    /** State of the server after the write. */
    state?: "stopped" | "starting" | "ready" | "error";
    /** Tools the probe found, so a client can offer a picker. */
    tools?: ({
      /** One-line description from the server. */
      description?: string;
      /** Tool name as the server reports it, without the mcp__ prefix. */
      name: string;
    })[];
    /** Security findings that --force accepted. */
    warnings?: string[];
  };
  /** mcp.add's report for each, in the same order. */
  adds?: ({
    /** OAuth standing (1.34.0). A probe that met 401 still writes the entry, with state needs_auth, so the client can go on to mcp.authorize. */
    auth?: {
      /** The entry's configured oauth.clientId, when it has one. */
      clientId?: string | null;
      /** True when the server asked for authorization (answered 401) or a sign-in is stored for it. */
      required?: boolean;
      /** ok (tokens stored for this URL), needs_auth (the server answered 401 and a refresh did not help: call mcp.authorize) or none. */
      state?: "ok" | "needs_auth" | "none";
    };
    /** Why the server did not start. */
    error?: string | null;
    /** True when the entry was written. */
    ok?: boolean;
    /** File the entry was written to. */
    path: string;
    /** State of the server after the write. */
    state?: "stopped" | "starting" | "ready" | "error";
    /** Tools the probe found, so a client can offer a picker. */
    tools?: ({
      /** One-line description from the server. */
      description?: string;
      /** Tool name as the server reports it, without the mcp__ prefix. */
      name: string;
    })[];
    /** Security findings that --force accepted. */
    warnings?: string[];
  })[];
  /** Nothing changed: the preset was already applied the same way. */
  already?: boolean;
  /** Scheduler job ids created for recipes. */
  jobs?: string[];
  /** Call mcp.authorize next (auth 'oauth'). */
  needsAuth?: boolean;
  /** Name of the first configured MCP server. */
  server: string;
  /** Every server it configured (WP8), in order. */
  servers?: string[];
  /** What still needs a sign-in, per server. */
  signIn?: ({
    /** With deviceCode: run this once. */
    command?: string | null;
    /** How to sign in. */
    method: "oauth" | "deviceCode" | "none";
    /** What the person still has to do. */
    note?: string;
    /** Configured server name. */
    server: string;
  })[];
}

/** `mcp.preset.check` params. Assistant presets (1.53.0): whether each server of an applied preset is connected and still signed in (masked account; no tokens). */
export interface McpPresetCheckParams {
  /** An applied preset. */
  id: string;
}

/** `mcp.preset.check` result. */
export interface McpPresetCheckResult {
  /** False when the preset is not applied (servers empty). */
  applied: boolean;
  /** The preset. */
  id: string;
  servers?: ({
    /** The signed-in account, masked (e.g. 'j***@example.com'); never a token or a full account id. */
    account?: string | null;
    /** Whether the sign-in holds: OAuth servers by the stored sign-in, a device-code server (Microsoft 365) by asking its read-only verify tool; null when the server offers no way to tell (or is not connected to ask). */
    authenticated?: boolean | null;
    /** Its MCP connection is up. */
    connected: boolean;
    /** One line for the person. */
    detail?: string;
    /** Configured server name. */
    server: string;
  })[];
}

/** `mcp.preset.list` params. Assistant presets (1.53.0, WP8): mail, calendar and to-do MCP setups with recipes. */
export interface McpPresetListParams {
  /** Language of the human texts (title, description, input labels, server and recipe titles): 'en' (default) or 'ko'; any other value answers in English. Ids, tool names, entries and recipe prompts are never translated. */
  locale?: string | null;
}

/** `mcp.preset.list` result. */
export interface McpPresetListResult {
  /** The language the texts are in. */
  locale?: string;
  /** In display order. */
  presets?: ({
    /** A server from this preset is configured. */
    applied?: boolean;
    /** Names of the servers it configured, once applied. */
    appliedServers?: string[];
    /** As McpCatalogEntry.auth: oauth (mcp.authorize after apply), token (an input) or none. */
    auth: "oauth" | "token" | "none";
    /** Grouping. */
    category: "mail" | "calendar" | "todo" | "other";
    /** What it sets up. */
    description?: string;
    /** The .mcp.json entry it writes. */
    entry?: Record<string, unknown>;
    /** Where the server is documented. */
    homepage?: string;
    /** Preset id. v1 ships 'google' (Gmail and Google Calendar) and 'microsoft365' (Outlook mail and calendar). */
    id: string;
    /** Values the person supplies. */
    inputs?: ({
      /** Human label. */
      label: string;
      /** Variable the entry refers to as ${NAME} (as McpCatalogEntry.needs). */
      name: string;
      /** Example value. */
      placeholder?: string;
      /** mcp.preset.apply fails without it. */
      required?: boolean;
      /** Stored in credentials.json, never echoed. */
      secret?: boolean;
    })[];
    /** Tools that only read. */
    readTools?: string[];
    /** Schedule templates. */
    recipes?: ({
      /** Preselected in the apply dialog. */
      defaultEnabled?: boolean;
      /** Recipe id, unique within the preset. */
      id: string;
      /** Task the isolated jarvis-task worker runs; Jarvis receives only its digest. */
      prompt: string;
      /** Cron expression, daemon-local time. */
      schedule: string;
      /** e.g. 'Mail digest at 08:00'. */
      title: string;
    })[];
    /** Tools that send or change things; tagged 'send' (guarded secret_send). */
    sendTools?: string[];
    /** The servers it writes (1.53.0, WP8). entry, transport, auth, readTools and sendTools above describe the first one / the union. */
    servers?: ({
      /** As McpPresetInfo.auth, for this server. */
      auth: "oauth" | "token" | "none";
      /** The .mcp.json entry template. */
      entry?: Record<string, unknown>;
      /** 'mail', 'calendar' or 'mail+calendar'. */
      kind: string;
      /** With deviceCode: the command. */
      loginCommand?: string | null;
      /** Tagged 'read'. */
      readTools?: string[];
      /** Known send/modify tools. */
      sendTools?: string[];
      /** How the person signs in: oauth (mcp.authorize), deviceCode (a command run once on the daemon's machine, see loginCommand) or none. */
      signIn?: "oauth" | "deviceCode" | "none";
      /** Appended to the preset's server name ('' = the name alone). */
      suffix: string;
      /** Human name. */
      title: string;
      /** stdio, http or sse. */
      transport: "stdio" | "http" | "sse";
    })[];
    /** Human name. */
    title: string;
    /** stdio, http or sse. */
    transport: "stdio" | "http" | "sse";
  })[];
}

/** `mcp.preset.remove` params. Assistant presets (1.53.0, WP8): undo an applied preset: its servers, permission tags, stored client secret and recipe jobs go back to what they were before. */
export interface McpPresetRemoveParams {
  /** Preset to remove. */
  id: string;
}

/** `mcp.preset.remove` result. */
export interface McpPresetRemoveResult {
  /** Recipe jobs deleted. */
  jobs?: string[];
  /** What the person still has to do themselves, e.g. a device-code server's own sign-in that snowpea cannot clear (show it). Null when nothing is left. */
  notice?: string | null;
  /** False when the preset was not applied. */
  removed: boolean;
  /** Servers put back or removed. */
  servers?: string[];
}

/** `mcp.reload` params. Restart one MCP server, or every configured one. */
export interface McpReloadParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Server to restart; all of them when absent. */
  name?: string | null;
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Project directory to rediscover from. */
  workdir?: string | null;
}

/** `mcp.reload` result. */
export interface McpReloadResult {
  /** True when the reload ran. */
  ok?: boolean;
  /** Servers that were restarted. */
  servers?: string[];
}

/** `mcp.remove` params. Delete an MCP server entry and stop the server. */
export interface McpRemoveParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Server name. */
  name: string;
  /** Which file to rewrite; omitted, the one that declares it. */
  scope?: "project" | "global" | null;
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Project directory for scope=project. */
  workdir?: string | null;
}

/** `mcp.remove` result. */
export interface McpRemoveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `mcp.test` params. Probe a saved MCP server or an unsaved draft and report its tools. */
export interface McpTestParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Arguments, argv style; never a shell string. */
  args?: string[] | null;
  /** Executable for a stdio server. */
  command?: string | null;
  /** Working directory for a stdio server. */
  cwd?: string | null;
  /** Keep the entry but never start the server. */
  disabled?: boolean | null;
  /** Environment for the child process. mcp.update, and mcp.test on a saved server, merge it key by key into the saved env (1.33.0); envRemove deletes keys. */
  env?: Record<string, string> | null;
  /** Probe without these saved environment variables, as mcp.update would (1.33.0). */
  envRemove?: string[] | null;
  /** HTTP headers sent with every request. mcp.update, and mcp.test on a saved server, merge them key by key into the saved headers (1.33.0); headersRemove deletes keys. */
  headers?: Record<string, string> | null;
  /** Probe without these saved HTTP headers, as mcp.update would (1.33.0). */
  headersRemove?: string[] | null;
  /** Saved server to probe. */
  name?: string | null;
  /** OAuth client settings for an http/sse server (1.34.0); mcp.update merges them key by key. */
  oauth?: {
    /** Client ID registered with the server's authorization server; needed when it offers no dynamic client registration (RFC 7591). */
    clientId?: string | null;
    /** Secret of a confidential client; write it as ${NAME} to keep it in credentials.json. Never reported back. */
    clientSecret?: string | null;
    /** Scopes to ask for, space separated; default: what the server advertises. */
    scope?: string | null;
  } | null;
  /** Permission tag for the server's tools; stored in settings. */
  permission?: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside" | null;
  /** Scope of the saved server. Given, that scope's declaration is the one probed or merged onto, not whichever wins; when it has none the draft is probed on its own (1.33.0). */
  scope?: "project" | "global" | "plugin" | "settings" | null;
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Startup cap, in seconds. */
  timeoutSec?: number | null;
  /** Per-call cap, in seconds. */
  toolTimeoutSec?: number | null;
  /** Never register these tools of the server. [] clears the filter; null or absent leaves it as saved. */
  toolsExclude?: string[] | null;
  /** Register only these tools of the server. [] clears the filter; null or absent leaves it as saved. */
  toolsInclude?: string[] | null;
  /** Force a transport instead of inferring it. */
  type?: "stdio" | "http" | "sse" | null;
  /** Probe with these optional keys cleared, as mcp.update would (1.33.0). */
  unset?: ("args" | "cwd" | "disabled" | "env" | "headers" | "timeoutSec" | "toolTimeoutSec" | "toolsExclude" | "toolsInclude" | "type" | "oauth")[] | null;
  /** Endpoint for an http or sse server. From a remote web login (1.55.0): a NEW url server may be added in the global scope (the project .mcp.json is a control file: protected, details.reason local_only, for mcp.add, update and remove), without any ${VAR} in its fields (jarvis_person_only, details {reason: 'local_only', what: 'variable'}); the url, headers and oauth of a SAVED server are a local person's to change (what: 'target') — in mcp.add with replace, mcp.update, mcp.test with overrides and settings.set mcp.servers.*. An entry a remote login adds is saved with savedBy: 'remote_login' and never expands a credentials.json value. No entry expands a SNOWPEA_* environment variable. */
  url?: string | null;
  /** Project directory for scope=project. */
  workdir?: string | null;
}

/** `mcp.test` result. */
export interface McpTestResult {
  /** OAuth standing the probe found: needs_auth when it was refused with 401. */
  auth?: {
    /** The entry's configured oauth.clientId, when it has one. */
    clientId?: string | null;
    /** True when the server asked for authorization (answered 401) or a sign-in is stored for it. */
    required?: boolean;
    /** ok (tokens stored for this URL), needs_auth (the server answered 401 and a refresh did not help: call mcp.authorize) or none. */
    state?: "ok" | "needs_auth" | "none";
  };
  /** How long the probe took. */
  elapsedMs?: number;
  /** Spawn or protocol error, verbatim. */
  error?: string | null;
  /** True when the server answered tools/list. */
  ok: boolean;
  /** ready when the probe succeeded, error otherwise. */
  state: "stopped" | "starting" | "ready" | "error";
  /** What the server exposes. */
  tools?: ({
    /** One-line description from the server. */
    description?: string;
    /** Tool name as the server reports it, without the mcp__ prefix. */
    name: string;
  })[];
}

/** `mcp.update` params. Merge a patch into an existing MCP server entry. */
export interface McpUpdateParams {
  /** Save the entry although the patch brings in a security finding; without it that is mcp_unsafe, as in mcp.add (1.33.0). */
  acceptFindings?: boolean;
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Environment variables to delete from the saved entry (1.33.0). */
  envRemove?: string[] | null;
  /** Same as acceptFindings here (1.33.0). */
  force?: boolean;
  /** HTTP headers to delete from the saved entry (1.33.0). */
  headersRemove?: string[] | null;
  /** Server name. */
  name: string;
  /** Keys to change; anything absent or null is kept. env and headers merge key by key (1.33.0), except that a new url with no headers drops the saved headers; toolsInclude/toolsExclude [] clears that filter. */
  patch?: {
    /** Arguments, argv style; never a shell string. */
    args?: string[] | null;
    /** Executable for a stdio server. */
    command?: string | null;
    /** Working directory for a stdio server. */
    cwd?: string | null;
    /** Keep the entry but never start the server. */
    disabled?: boolean | null;
    /** Environment for the child process. mcp.update, and mcp.test on a saved server, merge it key by key into the saved env (1.33.0); envRemove deletes keys. */
    env?: Record<string, string> | null;
    /** HTTP headers sent with every request. mcp.update, and mcp.test on a saved server, merge them key by key into the saved headers (1.33.0); headersRemove deletes keys. */
    headers?: Record<string, string> | null;
    /** OAuth client settings for an http/sse server (1.34.0); mcp.update merges them key by key. */
    oauth?: {
      /** Client ID registered with the server's authorization server; needed when it offers no dynamic client registration (RFC 7591). */
      clientId?: string | null;
      /** Secret of a confidential client; write it as ${NAME} to keep it in credentials.json. Never reported back. */
      clientSecret?: string | null;
      /** Scopes to ask for, space separated; default: what the server advertises. */
      scope?: string | null;
    } | null;
    /** Permission tag for the server's tools; stored in settings. */
    permission?: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside" | null;
    /** Startup cap, in seconds. */
    timeoutSec?: number | null;
    /** Per-call cap, in seconds. */
    toolTimeoutSec?: number | null;
    /** Never register these tools of the server. [] clears the filter; null or absent leaves it as saved. */
    toolsExclude?: string[] | null;
    /** Register only these tools of the server. [] clears the filter; null or absent leaves it as saved. */
    toolsInclude?: string[] | null;
    /** Force a transport instead of inferring it. */
    type?: "stdio" | "http" | "sse" | null;
    /** Endpoint for an http or sse server. From a remote web login (1.55.0): a NEW url server may be added in the global scope (the project .mcp.json is a control file: protected, details.reason local_only, for mcp.add, update and remove), without any ${VAR} in its fields (jarvis_person_only, details {reason: 'local_only', what: 'variable'}); the url, headers and oauth of a SAVED server are a local person's to change (what: 'target') — in mcp.add with replace, mcp.update, mcp.test with overrides and settings.set mcp.servers.*. An entry a remote login adds is saved with savedBy: 'remote_login' and never expands a credentials.json value. No entry expands a SNOWPEA_* environment variable. */
    url?: string | null;
  };
  /** Which file to rewrite; omitted, the one that declares it. */
  scope?: "project" | "global" | null;
  /** Session whose workdir to use. */
  sessionId?: string | null;
  /** Optional entry keys to clear, e.g. ['cwd', 'timeoutSec'] (1.33.0). Applied after the patch, as envRemove and headersRemove are, so a key named here is gone even if the patch also set it. */
  unset?: ("args" | "cwd" | "disabled" | "env" | "headers" | "timeoutSec" | "toolTimeoutSec" | "toolsExclude" | "toolsInclude" | "type" | "oauth")[] | null;
  /** Project directory for scope=project. */
  workdir?: string | null;
}

/** `mcp.update` result. */
export interface McpUpdateResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `memory.confirm` params. Accept or drop a preference a memory.candidate event proposed (1.28.0). */
export interface MemoryConfirmParams {
  /** True saves it as a confirmed memory; false drops it. */
  accept: boolean;
  /** From the memory.candidate event. */
  candidateId: string;
}

/** `memory.confirm` result. */
export interface MemoryConfirmResult {
  /** The stored memory when accepted; None when dropped. */
  id?: string | null;
}

/** `memory.delete` params. Forget one stored memory. */
export interface MemoryDeleteParams {
  /** With source: UTC ISO time; forget visits before it. */
  before?: string | null;
  /** Memory id to forget. */
  id?: string | null;
  /** "browser" forgets browsing memories instead: those of url (a page, or a whole site when it has no path), those visited before `before`, or all (1.7.0). */
  source?: "browser" | null;
  /** With source: the page or site. */
  url?: string | null;
}

/** `memory.delete` result. */
export interface MemoryDeleteResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `memory.ingest` params. Remember visited pages in the browser namespace, once per url and text. */
export interface MemoryIngestParams {
  /** Visited pages to remember. */
  items: ({
    /** Page text (first 4000 chars are kept). */
    text?: string;
    /** Page title. */
    title?: string;
    /** Page address. */
    url: string;
    /** UTC ISO time of the visit. */
    visitedAt?: string | null;
  })[];
  /** Session they came from, if any. */
  sessionId?: string | null;
}

/** `memory.ingest` result. */
export interface MemoryIngestResult {
  /** Pages stored. */
  added?: number;
  /** For memory.delete by source: how many. */
  removed?: number;
  /** Pages already stored (same url and text). */
  skipped?: number;
}

/** `memory.list` params. List stored memories by scope, newest first. */
export interface MemoryListParams {
  /** Maximum number of entries. */
  limit?: number;
  /** "browser" lists visited-page memories (memory.ingest) instead, newest first; scope, sessionId and project are then ignored (1.27.0). */
  namespace?: "browser" | null;
  /** Project root to use instead of a session's, so a CLI in a checkout can list that project's memories without opening a session. */
  project?: string | null;
  /** Free-text filter; omit to list newest first. */
  query?: string | null;
  /** Which scopes to list: "project", "global", "agent" or "all" (default). */
  scope?: "project" | "global" | "agent" | "all" | null;
  /** Session whose project and agent scopes to resolve; omit for global only. */
  sessionId?: string | null;
}

/** `memory.list` result. */
export interface MemoryListResult {
  /** Matching memories, newest or best first. */
  entries?: ({
    /** True when the person wrote, edited or accepted it (1.28.0). */
    confirmed?: boolean;
    /** When it was written (ISO-8601, UTC). */
    createdAt?: string;
    /** Memory id. */
    id: string;
    /** Project root for a project memory; empty otherwise. */
    project?: string;
    /** Scope this memory is kept in. */
    scope?: "project" | "global" | "agent" | "all";
    /** True when memory.write would now refuse this text: it holds what looks like a credential, card or long number, phone number, email address or resident registration number (1.27.0). It was saved before the check; a settings page can offer to delete it. */
    sensitive?: boolean;
    /** Where it came from: "browser" for a visited-page memory (1.27.0); from 1.28.0 a user memory says who wrote it: "user-said" (memory.write), "model" (save_memory), "nudge" (the auto-remember of "remember …") or "auto-pref" (the preference extractor). memory.update keeps it and sets confirmed. None for a memory saved before 1.28.0. */
    source?: "browser" | "user-said" | "model" | "nudge" | "auto-pref" | null;
    /** The session that wrote it, if one did (1.28.0). */
    sourceSession?: string | null;
    /** Tags attached at write time. */
    tags?: string[];
    /** Stored text. */
    text: string;
    /** The visited page, for a browser memory. */
    url?: string;
    /** When the page was visited, for a browser memory, if known. */
    visitedAt?: string;
  })[];
}

/** `memory.search` params. Recall stored memories matching a query. */
export interface MemorySearchParams {
  /** Maximum number of hits. */
  limit?: number;
  /** Memory namespace to search; defaults to "default". Never crosses namespaces. */
  namespace?: string | null;
  /** Free-text query. */
  query: string;
}

/** `memory.search` result. */
export interface MemorySearchResult {
  /** Matches, best first. */
  hits?: ({
    /** Memory id. */
    id: string;
    /** Project root for a project memory; empty otherwise. */
    project?: string;
    /** Scope the hit came from. */
    scope?: "project" | "global" | "agent" | "all";
    /** Relevance score; higher is closer. */
    score?: number;
    /** Tags attached at write time. */
    tags?: string[];
    /** Stored text. */
    text: string;
  })[];
}

/** `memory.update` params. Edit one stored memory in place; it becomes confirmed (1.28.0). */
export interface MemoryUpdateParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Memory id. */
  id: string;
  /** The new text; refused like memory.write when it holds a value. */
  text: string;
}

/** `memory.update` result. */
export interface MemoryUpdateResult {
  /** The memory after the edit. */
  entry: {
    /** True when the person wrote, edited or accepted it (1.28.0). */
    confirmed?: boolean;
    /** When it was written (ISO-8601, UTC). */
    createdAt?: string;
    /** Memory id. */
    id: string;
    /** Project root for a project memory; empty otherwise. */
    project?: string;
    /** Scope this memory is kept in. */
    scope?: "project" | "global" | "agent" | "all";
    /** True when memory.write would now refuse this text: it holds what looks like a credential, card or long number, phone number, email address or resident registration number (1.27.0). It was saved before the check; a settings page can offer to delete it. */
    sensitive?: boolean;
    /** Where it came from: "browser" for a visited-page memory (1.27.0); from 1.28.0 a user memory says who wrote it: "user-said" (memory.write), "model" (save_memory), "nudge" (the auto-remember of "remember …") or "auto-pref" (the preference extractor). memory.update keeps it and sets confirmed. None for a memory saved before 1.28.0. */
    source?: "browser" | "user-said" | "model" | "nudge" | "auto-pref" | null;
    /** The session that wrote it, if one did (1.28.0). */
    sourceSession?: string | null;
    /** Tags attached at write time. */
    tags?: string[];
    /** Stored text. */
    text: string;
    /** The visited page, for a browser memory. */
    url?: string;
    /** When the page was visited, for a browser memory, if known. */
    visitedAt?: string;
  };
}

/** `memory.write` params. Store a memory with tags. */
export interface MemoryWriteParams {
  /** Memory namespace to write into; defaults to "default". */
  namespace?: string | null;
  /** Tags for later filtering. */
  tags?: string[];
  /** Text to remember. */
  text: string;
}

/** `memory.write` result. */
export interface MemoryWriteResult {
  /** Id of the stored memory. */
  id: string;
}

/** `permission.allowlist.add` params. Promote a pattern from ask to allow. */
export interface PermissionAllowlistAddParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Glob or command prefix promoted from ask to allow. */
  pattern: string;
  /** Where the pattern is stored. */
  scope?: "session" | "project" | "always";
  /** Absolute folder of the project to use (its .snowpea/settings.json). Default: the caller's most recent session's workdir (1.7.0). */
  workdir?: string | null;
}

/** `permission.allowlist.add` result. */
export interface PermissionAllowlistAddResult {
  /** Id used to remove the pattern later. */
  patternId: string;
}

/** `permission.allowlist.list` params. List stored allowlist patterns. */
export interface PermissionAllowlistListParams {
  /** Only this browser profile's global entries (plus project entries); omit for every entry (addendum 8). */
  hostToolsFrom?: string | null;
  /** Filter by scope; omit for all. */
  scope?: "session" | "project" | "always" | null;
  /** Absolute folder of the project to use (its .snowpea/settings.json). Default: the caller's most recent session's workdir (1.7.0). */
  workdir?: string | null;
}

/** `permission.allowlist.list` result. */
export interface PermissionAllowlistListResult {
  /** Stored allowlist entries. */
  patterns?: ({
    /** UTC ISO time it was stored; null for older entries. */
    createdAt?: string | null;
    /** 1.57.0, kind 'script': the grant for people, e.g. 'bash bin/run.sh (while bin/run.sh is unchanged)'. */
    display?: string | null;
    /** Browser profile (clientId) a global entry belongs to: stored from an approval in that profile's session and matched only there. Null for unscoped entries (IDE/CLI, project) (addendum 8). */
    hostToolsFrom?: string | null;
    /** 1.57.0: 'script' for a script grant: the exact command in pattern (e.g. 'bash bin/run.sh') may run unasked in this project while the files in scripts are unchanged. tool names the tool; scope is 'project' (kept in the owner's settings, never in the project's file). Removed with permission.allowlist.remove like any entry. Null for a rule. */
    kind?: "script" | null;
    /** Site the entry is limited to (a 'site'-scoped approval), else null. */
    origin?: string | null;
    /** The glob or command prefix. */
    pattern: string;
    /** Stable id of the pattern. */
    patternId: string;
    /** approval.ask args.reasonCode the entry is limited to, e.g. 'localDevServer' for a project rule on a loopback dev server origin; null for an entry that covers any call (1.7.0). */
    reasonCode?: string | null;
    /** Where it is stored. */
    scope: "session" | "project" | "always";
    /** 1.57.0, kind 'script': the script the command runs. */
    script?: {
      /** Absolute path of the file. */
      path: string;
      /** Hex SHA-256 of its bytes when the person allowed it. */
      sha256: string;
    } | null;
    /** 1.57.0, kind 'script': every file whose content the grant holds to. */
    scripts?: ({
      /** Absolute path of the file. */
      path: string;
      /** Hex SHA-256 of its bytes when the person allowed it. */
      sha256: string;
    })[] | null;
    /** Tool or dotted action the entry targets (e.g. 'repl.upload'); null for a shell command pattern (1.7.0). */
    tool?: string | null;
  })[];
}

/** `permission.allowlist.remove` params. Delete an allowlist pattern by id. */
export interface PermissionAllowlistRemoveParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** When given, a global entry is removed only if it belongs to this browser profile (addendum 8). */
  hostToolsFrom?: string | null;
  /** Pattern to delete. */
  patternId: string;
  /** Absolute folder of the project to use (its .snowpea/settings.json). Default: the caller's most recent session's workdir (1.7.0). */
  workdir?: string | null;
}

/** `permission.allowlist.remove` result. */
export interface PermissionAllowlistRemoveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `project.trust.revoke` params. Project trust (1.55.0): take scopes back (all when omitted). A local person only. */
export interface ProjectTrustRevokeParams {
  /** 1.62.0 (browserProjectTrust): as ProjectTrustSetParams.actor. */
  actor?: "person" | null;
  /** 1.62.0 (browserProjectTrust): as ProjectTrustSetParams.personConfirm — a browser revokes under the same rule as it trusts. */
  personConfirm?: "window" | null;
  /** Scopes to take back; omitted: all of them (from a browser, 1.62.0: hooks, mcp, commands, agents, prompts and settings — mode and externalCli stay a local person's). */
  scopes?: ("hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli")[] | null;
  /** A folder of the project. */
  workdir: string;
}

/** `project.trust.revoke` result. */
export interface ProjectTrustRevokeResult {
  /** When (UTC ISO). */
  at?: string | null;
  /** Who trusted it (ide, tui, cli, migration; 1.62.0: 'browser:<clientId>' for a browser's confirmed grant). */
  by?: string | null;
  /** Files of a trusted scope that are new or changed since the trust. */
  changed?: string[];
  /** The project file asks for defaultMode auto. */
  defaultModeAuto?: boolean;
  /** 1.55.0: what trusting the project now would pin, {path: 'sha256:<hex>'}. Send it back unchanged as project.trust.set {digests}. */
  digests?: Record<string, string>;
  files?: ({
    /** The commands it runs (hooks, MCP servers), for a card that shows each. */
    commands?: ({
      /** The whole command when it is short; else its first 120 characters. */
      head: string;
      /** The hook's event or the server's name. */
      label?: string;
      /** The command's full length in characters. */
      length: number;
      /** Empty for a short command; else its last 60 characters. A card shows head, an ellipsis and tail: the end of a command is never hidden. */
      tail?: string;
    })[];
    /** 'sha256:<hex>' of the file now ('missing' / 'unreadable' otherwise). */
    digest?: string;
    /** Relative to the project root. */
    path: string;
    /** What it makes snowpea do. */
    scope: "hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli";
    /** active: trusted and unchanged; untrusted: its scope is not trusted; new: added since the project was trusted; changed: its content differs from what was trusted. */
    state: "active" | "untrusted" | "new" | "changed";
    /** One line: hook commands, MCP servers, allowed-tools, … A long command is its head, ' … ', its tail and its length (1.55.0: the end is never cut off). */
    summary?: string;
  })[];
  /** Control files not active now (any reason). */
  inactive?: string[];
  /** 1.55.0 (security review 7): what a pin does not cover, as sentences for the card — only the files listed are pinned, not what one of them loads or runs in turn. */
  limits?: string[];
  /** …and the mode scope lets it apply (else accept). */
  modeActive?: boolean;
  /** 1.55.0: commands whose code cannot be pinned, each with a reason. Trust still covers the command line itself; the card should say that what it runs may change without asking again. */
  notPinned?: ({
    /** The command, as shown. */
    command: {
      /** The whole command when it is short; else its first 120 characters. */
      head: string;
      /** The hook's event or the server's name. */
      label?: string;
      /** The command's full length in characters. */
      length: number;
      /** Empty for a short command; else its last 60 characters. A card shows head, an ellipsis and tail: the end of a command is never hidden. */
      tail?: string;
    };
    /** computed: the command holds an expansion or substitution, so what runs is not known; project-script: npm/yarn/pnpm run, make, …: the project's own script table decides and may change; package-runner: npx/uvx/pipx run: a package resolved or fetched when it runs; module: python -m <module>; missing: it names a project file that is not there now; too-large / too-many: more than can be pinned; unreadable: the control file itself could not be read; outside-project (security review 7): it runs a file outside the project, which is not the project's to pin; symlink (security review 7): it runs a link inside the project that leads out of it. */
    reason: "computed" | "project-script" | "package-runner" | "module" | "missing" | "too-large" | "too-many" | "unreadable" | "outside-project" | "symlink";
    /** The control file (path) the command is in. */
    source: string;
  })[];
  /** 1.55.0 (security review 6): the project files the hooks, MCP servers and skills run — path-like words of a hook command or of a server's command and args that are files inside the project, and every other file in a skill's folder. Trusting pins them too; one that changes needs the project trusted again, like any pinned file. */
  runs?: ({
    /** The control files (paths) that run it. */
    by?: string[];
    /** 'sha256:<hex>' of the file now. */
    digest: string;
    /** Relative to the project root. */
    path: string;
    /** As for a control file. A changed or new one switches off every control file in by until the project is trusted again. */
    state: "active" | "untrusted" | "new" | "changed";
  })[];
  scopes?: ("hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli")[];
  /** Some scope is trusted. */
  trusted: boolean;
  /** The project root (real path). */
  workdir: string;
}

/** `project.trust.set` params. Project trust (1.55.0): trust the project for scopes, pinning every control file as it is now. A local person only. */
export interface ProjectTrustSetParams {
  /** 1.62.0 (browserProjectTrust): a browser host sets 'person'; with personConfirm 'window' it is part of what lets a browser trust a folder (see personConfirm). Ignored for other kinds. */
  actor?: "person" | null;
  /** Required (1.55.0, security review 6): project.trust.status's digests object, sent back exactly as it was returned — {path relative to the project: 'sha256:<hex>'} for every control file, every project file one of them runs and the project settings file. What is pinned is what the person was shown: when the project differs now (a digest differs, a file is on disk that is not in digests, a file in digests is gone) nothing is trusted and the call fails with trust_changed, details {changed: [path], added: [path], missing: [path]}. Read the status again, show it, and send the new digests. {} for a project that brings nothing. */
  digests: Record<string, string>;
  /** 1.62.0 (browserProjectTrust): 'window' when the person confirmed in the browser's own native window. A browser connection may call project.trust.set only when all hold: actor 'person' and personConfirm 'window'; clientVersion 0.4.0 or later; a local connection (not a remote login, a loopback peer); workdir is the workdir of a live session the browser owns, hosts or opened; scopes only of hooks, mcp, commands, agents, prompts, settings (never mode or externalCli). Else jarvis_person_only with details.reason browser_unconfirmed, browser_legacy, browser_remote, browser_not_owner or browser_not_allowed. digests as for any caller (trust_changed when stale). While the folder's mode scope is trusted, a browser grant keeps .snowpea/settings.json's pin as it was; a grant of settings that would need it pinned anew is refused with browser_not_allowed, details.what '.snowpea/settings.json'. */
  personConfirm?: "window" | null;
  /** Scopes to grant (added to what it has). Omitted: hooks, mcp, commands, agents, prompts, settings — not mode (defaultMode: auto from the project file) and not externalCli, which the person names explicitly. Every control file is pinned as digests says it is. */
  scopes?: ("hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli")[] | null;
  /** A folder of the project (its real path is the key). */
  workdir: string;
}

/** `project.trust.set` result. */
export interface ProjectTrustSetResult {
  /** When (UTC ISO). */
  at?: string | null;
  /** Who trusted it (ide, tui, cli, migration; 1.62.0: 'browser:<clientId>' for a browser's confirmed grant). */
  by?: string | null;
  /** Files of a trusted scope that are new or changed since the trust. */
  changed?: string[];
  /** The project file asks for defaultMode auto. */
  defaultModeAuto?: boolean;
  /** 1.55.0: what trusting the project now would pin, {path: 'sha256:<hex>'}. Send it back unchanged as project.trust.set {digests}. */
  digests?: Record<string, string>;
  files?: ({
    /** The commands it runs (hooks, MCP servers), for a card that shows each. */
    commands?: ({
      /** The whole command when it is short; else its first 120 characters. */
      head: string;
      /** The hook's event or the server's name. */
      label?: string;
      /** The command's full length in characters. */
      length: number;
      /** Empty for a short command; else its last 60 characters. A card shows head, an ellipsis and tail: the end of a command is never hidden. */
      tail?: string;
    })[];
    /** 'sha256:<hex>' of the file now ('missing' / 'unreadable' otherwise). */
    digest?: string;
    /** Relative to the project root. */
    path: string;
    /** What it makes snowpea do. */
    scope: "hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli";
    /** active: trusted and unchanged; untrusted: its scope is not trusted; new: added since the project was trusted; changed: its content differs from what was trusted. */
    state: "active" | "untrusted" | "new" | "changed";
    /** One line: hook commands, MCP servers, allowed-tools, … A long command is its head, ' … ', its tail and its length (1.55.0: the end is never cut off). */
    summary?: string;
  })[];
  /** Control files not active now (any reason). */
  inactive?: string[];
  /** 1.55.0 (security review 7): what a pin does not cover, as sentences for the card — only the files listed are pinned, not what one of them loads or runs in turn. */
  limits?: string[];
  /** …and the mode scope lets it apply (else accept). */
  modeActive?: boolean;
  /** 1.55.0: commands whose code cannot be pinned, each with a reason. Trust still covers the command line itself; the card should say that what it runs may change without asking again. */
  notPinned?: ({
    /** The command, as shown. */
    command: {
      /** The whole command when it is short; else its first 120 characters. */
      head: string;
      /** The hook's event or the server's name. */
      label?: string;
      /** The command's full length in characters. */
      length: number;
      /** Empty for a short command; else its last 60 characters. A card shows head, an ellipsis and tail: the end of a command is never hidden. */
      tail?: string;
    };
    /** computed: the command holds an expansion or substitution, so what runs is not known; project-script: npm/yarn/pnpm run, make, …: the project's own script table decides and may change; package-runner: npx/uvx/pipx run: a package resolved or fetched when it runs; module: python -m <module>; missing: it names a project file that is not there now; too-large / too-many: more than can be pinned; unreadable: the control file itself could not be read; outside-project (security review 7): it runs a file outside the project, which is not the project's to pin; symlink (security review 7): it runs a link inside the project that leads out of it. */
    reason: "computed" | "project-script" | "package-runner" | "module" | "missing" | "too-large" | "too-many" | "unreadable" | "outside-project" | "symlink";
    /** The control file (path) the command is in. */
    source: string;
  })[];
  /** 1.55.0 (security review 6): the project files the hooks, MCP servers and skills run — path-like words of a hook command or of a server's command and args that are files inside the project, and every other file in a skill's folder. Trusting pins them too; one that changes needs the project trusted again, like any pinned file. */
  runs?: ({
    /** The control files (paths) that run it. */
    by?: string[];
    /** 'sha256:<hex>' of the file now. */
    digest: string;
    /** Relative to the project root. */
    path: string;
    /** As for a control file. A changed or new one switches off every control file in by until the project is trusted again. */
    state: "active" | "untrusted" | "new" | "changed";
  })[];
  scopes?: ("hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli")[];
  /** Some scope is trusted. */
  trusted: boolean;
  /** The project root (real path). */
  workdir: string;
}

/** `project.trust.status` params. Project trust (1.55.0): what the project's own files would make snowpea do (hooks, MCP servers, commands with allowed-tools, agents with a permission, prompt overrides, widening settings, defaultMode auto), which are active, and what changed since it was trusted. People (a remote login too). */
export interface ProjectTrustStatusParams {
  /** A folder of the project (its real path is the key). */
  workdir: string;
}

/** `project.trust.status` result. */
export interface ProjectTrustStatusResult {
  /** When (UTC ISO). */
  at?: string | null;
  /** Who trusted it (ide, tui, cli, migration; 1.62.0: 'browser:<clientId>' for a browser's confirmed grant). */
  by?: string | null;
  /** Files of a trusted scope that are new or changed since the trust. */
  changed?: string[];
  /** The project file asks for defaultMode auto. */
  defaultModeAuto?: boolean;
  /** 1.55.0: what trusting the project now would pin, {path: 'sha256:<hex>'}. Send it back unchanged as project.trust.set {digests}. */
  digests?: Record<string, string>;
  files?: ({
    /** The commands it runs (hooks, MCP servers), for a card that shows each. */
    commands?: ({
      /** The whole command when it is short; else its first 120 characters. */
      head: string;
      /** The hook's event or the server's name. */
      label?: string;
      /** The command's full length in characters. */
      length: number;
      /** Empty for a short command; else its last 60 characters. A card shows head, an ellipsis and tail: the end of a command is never hidden. */
      tail?: string;
    })[];
    /** 'sha256:<hex>' of the file now ('missing' / 'unreadable' otherwise). */
    digest?: string;
    /** Relative to the project root. */
    path: string;
    /** What it makes snowpea do. */
    scope: "hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli";
    /** active: trusted and unchanged; untrusted: its scope is not trusted; new: added since the project was trusted; changed: its content differs from what was trusted. */
    state: "active" | "untrusted" | "new" | "changed";
    /** One line: hook commands, MCP servers, allowed-tools, … A long command is its head, ' … ', its tail and its length (1.55.0: the end is never cut off). */
    summary?: string;
  })[];
  /** Control files not active now (any reason). */
  inactive?: string[];
  /** 1.55.0 (security review 7): what a pin does not cover, as sentences for the card — only the files listed are pinned, not what one of them loads or runs in turn. */
  limits?: string[];
  /** …and the mode scope lets it apply (else accept). */
  modeActive?: boolean;
  /** 1.55.0: commands whose code cannot be pinned, each with a reason. Trust still covers the command line itself; the card should say that what it runs may change without asking again. */
  notPinned?: ({
    /** The command, as shown. */
    command: {
      /** The whole command when it is short; else its first 120 characters. */
      head: string;
      /** The hook's event or the server's name. */
      label?: string;
      /** The command's full length in characters. */
      length: number;
      /** Empty for a short command; else its last 60 characters. A card shows head, an ellipsis and tail: the end of a command is never hidden. */
      tail?: string;
    };
    /** computed: the command holds an expansion or substitution, so what runs is not known; project-script: npm/yarn/pnpm run, make, …: the project's own script table decides and may change; package-runner: npx/uvx/pipx run: a package resolved or fetched when it runs; module: python -m <module>; missing: it names a project file that is not there now; too-large / too-many: more than can be pinned; unreadable: the control file itself could not be read; outside-project (security review 7): it runs a file outside the project, which is not the project's to pin; symlink (security review 7): it runs a link inside the project that leads out of it. */
    reason: "computed" | "project-script" | "package-runner" | "module" | "missing" | "too-large" | "too-many" | "unreadable" | "outside-project" | "symlink";
    /** The control file (path) the command is in. */
    source: string;
  })[];
  /** 1.55.0 (security review 6): the project files the hooks, MCP servers and skills run — path-like words of a hook command or of a server's command and args that are files inside the project, and every other file in a skill's folder. Trusting pins them too; one that changes needs the project trusted again, like any pinned file. */
  runs?: ({
    /** The control files (paths) that run it. */
    by?: string[];
    /** 'sha256:<hex>' of the file now. */
    digest: string;
    /** Relative to the project root. */
    path: string;
    /** As for a control file. A changed or new one switches off every control file in by until the project is trusted again. */
    state: "active" | "untrusted" | "new" | "changed";
  })[];
  scopes?: ("hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli")[];
  /** Some scope is trusted. */
  trusted: boolean;
  /** The project root (real path). */
  workdir: string;
}

/** `provider.configure` params. Store settings and credentials for a provider. From a remote web login (1.55.0) no base_url and no credential (api_key, token, an OAuth record; clearing one stays open): jarvis_person_only, details {reason: local_only, what: 'base_url'|'credential'}. 1.75.0 (providerKeyVerify): a new API key, token or base URL is checked with the vendor first (about 8 s at most); a key the vendor refuses is not stored unless force is true: invalid_params, details {reason: invalid_key, vendor, verify}. This applies to every client, older ones included. The result carries verify. */
export interface ProviderConfigureParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Vendor-specific settings, including credentials. */
  config?: Record<string, unknown>;
  /** 1.75.0 (capability providerKeyVerify): store the key even though the vendor refused it ('Save anyway'). Without it a refused key is not stored: invalid_params with details {reason: 'invalid_key', vendor, verify}. */
  force?: boolean | null;
  /** Vendor to configure. */
  vendor: string;
}

/** `provider.configure` result. */
export interface ProviderConfigureResult {
  /** True when the call succeeded. */
  ok?: boolean;
  /** 1.75.0 (capability providerKeyVerify): what the vendor said about the key just stored. Present when the call set an API key, a token or a base URL of a vendor that authenticates with a key; 'unreachable' never blocks the save, 'invalid' is only stored with force. */
  verify?: {
    /** When the vendor was asked (ISO-8601 UTC); null if never. */
    checkedAt?: string | null;
    /** The vendor's own words for a refusal or a quota answer, with the key and anything that looks like part of it removed. Empty for a plain 'ok'. */
    message?: string;
    /** Finer cause: 'auth' (invalid), 'quota' (ok, out of credit or rate-limited), 'network' | 'timeout' | 'server' (unreachable), 'pending' (a check is running; provider.verified follows), 'disabled' (SNOWPEA_KEY_VERIFY=0), 'no_key'. */
    reason?: string | null;
    /** 'ok' the vendor accepted the key (also when it answered 402/429: the key is known, the account is out of credit or rate-limited; reason 'quota'); 'invalid' it refused the key (401, or a body that names a bad key); 'unreachable' no answer that says either way (network, timeout, 5xx; a save is never blocked by it); 'unchecked' not asked yet, or not applicable. */
    state: "ok" | "invalid" | "unreachable" | "unchecked";
  } | null;
}

/** `provider.contextWindow` params. Report a model's context window, its source and learned bounds (1.83.0, capability contextWindowControl). A local person only. */
export interface ProviderContextWindowParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Model id; null: the vendor's current model. */
  model?: string | null;
  /** Vendor to read; defaults to the configured one. */
  vendor?: string | null;
}

/** `provider.contextWindow` result. */
export interface ProviderContextWindowResult {
  /** Window in tokens; never unknown. */
  contextWindow: number;
  /** Learned bounds; absent until a request taught us any. */
  contextWindowBounds?: {
    /** Largest prompt, in tokens, that went through. */
    lower?: number | null;
    /** Smallest prompt, in tokens, refused for its length. */
    upper?: number | null;
  } | null;
  /** Which setting won when the source is 'settings': 'model' is providers.<v>.context_windows[<model>], 'vendor' is providers.<v>.context_window. */
  contextWindowScope?: "model" | "vendor" | null;
  /** Where contextWindow came from. */
  contextWindowSource: "settings" | "server" | "error" | "catalog" | "learned" | "assumed";
  /** Exact model id the window belongs to. */
  model: string;
  /** Vendor the window belongs to. */
  vendor: string;
}

/** `provider.list` params. List chat providers and whether they are configured. */
export type ProviderListParams = Record<string, unknown>;

/** `provider.list` result. */
export interface ProviderListResult {
  /** Known chat providers. */
  providers?: ({
    /** Login flows the vendor supports: 'api_key' everywhere, plus provider-specific device-code, PKCE, Google ADC, or direct OAuth-token authentication. */
    authMethods?: string[];
    /** State of the stored credential: 'unconfigured', 'active', or 'expired' when an OAuth session is past its expiry and needs refreshing or a new login. */
    authStatus?: "unconfigured" | "active" | "expired";
    /** Configured endpoint for a local-style vendor. Empty for hosted vendors whose URL is fixed by the preset. */
    baseUrl?: string;
    /** True when credentials are present. */
    configured?: boolean;
    /** True for a named OpenAI-compatible server the user added, not a built-in. */
    custom?: boolean;
    /** True for the vendor used when none is named. */
    default?: boolean;
    /** The preset's own endpoint, used when no base_url is configured (e.g. https://api.meta.ai/v1); empty for SDK-driven vendors. A settings form shows it as the default so the field reads as optional. */
    defaultBaseUrl?: string;
    /** Model used when the caller names none. */
    defaultModel?: string;
    /** 1.60.0: hidden models something still uses. Hiding never rewrites a setting or stops a run: these keep working, and a surface shows a warning. */
    hiddenInUse?: ({
      /** The hidden model id. */
      model: string;
      /** Who uses it: 'default' (models.default, or the vendor's own default model), 'category:<slot>' (models.categories), 'agent:<name>' (agents.models) and 'session:<sessionId>' (a session whose turn is running on it). */
      usedBy?: string[];
    })[];
    /** 1.60.0 (capability hiddenModels): settings providers.<vendor>.hiddenModels, the model ids the person removed from this vendor's pickers (exact ids as the vendor lists them; 'openai/gpt-4o' on OpenRouter is its own id). They are left out of models here, of provider.models and of every picker; provider.model.unhide brings one back. */
    hiddenModels?: string[];
    /** Human-readable vendor name for pickers. */
    label?: string;
    /** Model ids this vendor offers. */
    models?: string[];
    /** Preset this vendor follows: 'local' for the built-in local vendor and for every named OpenAI-compatible server, otherwise the vendor's own id. */
    preset?: string;
    /** True when this vendor accepts a reasoning-effort setting. False for a local-style server unless its block sets effort_param: true. */
    supportsEffort?: boolean;
    /** Server software hint for a local-style vendor: vllm, ollama, lmstudio, or generic. Empty for hosted vendors. */
    variant?: string;
    /** Vendor key, e.g. 'anthropic'. */
    vendor: string;
    /** 1.75.0 (capability providerKeyVerify): whether the vendor accepts the stored API key. Null for a vendor with no key (unconfigured, or signed in with OAuth). 'configured' still only means a credential is stored: a surface shows a provider whose verify.state is 'invalid' as not connected and its models as unusable. provider.list never waits more than about 2 s for a check; one still running reads 'unchecked' with reason 'pending' and provider.verified follows. */
    verify?: {
      /** When the vendor was asked (ISO-8601 UTC); null if never. */
      checkedAt?: string | null;
      /** The vendor's own words for a refusal or a quota answer, with the key and anything that looks like part of it removed. Empty for a plain 'ok'. */
      message?: string;
      /** Finer cause: 'auth' (invalid), 'quota' (ok, out of credit or rate-limited), 'network' | 'timeout' | 'server' (unreachable), 'pending' (a check is running; provider.verified follows), 'disabled' (SNOWPEA_KEY_VERIFY=0), 'no_key'. */
      reason?: string | null;
      /** 'ok' the vendor accepted the key (also when it answered 402/429: the key is known, the account is out of credit or rate-limited; reason 'quota'); 'invalid' it refused the key (401, or a body that names a bad key); 'unreachable' no answer that says either way (network, timeout, 5xx; a save is never blocked by it); 'unchecked' not asked yet, or not applicable. */
      state: "ok" | "invalid" | "unreachable" | "unchecked";
    } | null;
  })[];
}

/** `provider.loginWeb` params. Start a browser-based login flow for a provider. Not from a remote web login (1.55.0): jarvis_person_only, details.reason local_only. */
export interface ProviderLoginWebParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Login flow to start: 'browser_pkce' or 'google_oauth' (browser), 'device_code' or 'google_adc' (headless), 'oauth_pkce' (OpenRouter). 'web' or an empty value picks the best flow this machine can complete. */
  method: string;
  /** 1.71.0 (capability providerLoginOpenBrowser): false asks the daemon not to open the system browser for any login method; the client opens verificationUri / verificationUriComplete (in the result and in the loginProgress await_user event) itself. 'google_adc' (gcloud opens the browser on its own) is then refused with login_unsupported, and an automatic pick that would land on it uses 'google_oauth'. Absent or null keeps the default (the daemon opens it where it can). */
  openBrowser?: boolean | null;
  /** Vendor to log into. */
  vendor: string;
}

/** `provider.loginWeb` result. */
export interface ProviderLoginWebResult {
  /** Seconds until the code or session expires, when known. */
  expiresInSec?: number | null;
  /** True when the call succeeded. */
  ok?: boolean;
  /** 'await_user' once userCode/verificationUri are ready and polling has started in the background; 'done' or 'failed' if the flow finished synchronously before this response was sent. */
  status?: "await_user" | "done" | "failed";
  /** Short code the user types in, for device-code flows. */
  userCode?: string | null;
  /** URL to open to approve the login. */
  verificationUri?: string | null;
  /** verificationUri with the code already embedded, when known. */
  verificationUriComplete?: string | null;
}

/** `provider.model.remove` params. 1.60.0 (capability hiddenModels): take a model off a vendor's pickers. A hand-added id (providers.<vendor>.models or .oauth_models) is taken off that list ('unlisted'); any other id is added to providers.<vendor>.hiddenModels ('hidden'). Written through settings.set's path (settings.changed fires); nothing that uses the model is rewritten. A local person, a remote web login, or a browser 0.3.0+ with actor 'person'; never a connector, a legacy or unmarked browser, Jarvis or an in-process caller (jarvis_person_only). */
export interface ProviderModelRemoveParams {
  /** Browser marker: a browser connection needs actor 'person' and clientVersion 0.3.0 or later (a legacy browser is refused). */
  actor?: "person" | null;
  /** Exact model id as provider.models lists it. */
  model: string;
  /** Provider whose list the model belongs to. */
  vendor: string;
}

/** `provider.model.remove` result. */
export interface ProviderModelRemoveResult {
  /** 'unlisted': the id was hand-added (providers.<vendor>.models or .oauth_models) and was taken off that list; 'hidden': it was added to providers.<vendor>.hiddenModels. */
  action: "unlisted" | "hidden";
}

/** `provider.model.unhide` params. 1.60.0 (capability hiddenModels): take a model off providers.<vendor>.hiddenModels (ok when it was not hidden). Same callers as provider.model.remove. */
export interface ProviderModelUnhideParams {
  /** Browser marker: a browser connection needs actor 'person' and clientVersion 0.3.0 or later (a legacy browser is refused). */
  actor?: "person" | null;
  /** Exact model id as provider.models lists it. */
  model: string;
  /** Provider whose list the model belongs to. */
  vendor: string;
}

/** `provider.model.unhide` result. */
export interface ProviderModelUnhideResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `provider.models` params. Ask a vendor's endpoint which models it serves. */
export interface ProviderModelsParams {
  /** Extra model ids (hand-typed, or no longer listed) to include in contextWindows (1.42.0). The vendor's configured model and the models.default / models.categories.* that point at this vendor are always included. */
  models?: string[];
  /** Vendor to query; defaults to the configured one. */
  vendor?: string | null;
}

/** `provider.models` result. */
export interface ProviderModelsResult {
  /** 1.75.0: with usable false, the one line to show ('API key for Qwen was rejected — update it in Settings → Providers'), the vendor's words after it. */
  authError?: string | null;
  /** One record per listed model (1.42.0): its context window in tokens (never unknown), where that came from, and any bounds requests taught us. Covers the listed models, the configured one, models.default / models.categories.* that point at this vendor, and any ids passed in params.models. A model whose source is 'assumed' is worth a look. */
  contextWindows?: Record<string, {
    /** Window in tokens; never unknown. */
    contextWindow: number;
    /** Learned bounds; absent until a request taught us any. */
    contextWindowBounds?: {
      /** Largest prompt, in tokens, that went through. */
      lower?: number | null;
      /** Smallest prompt, in tokens, refused for its length. */
      upper?: number | null;
    } | null;
    /** Which setting won when the source is 'settings': 'model' is providers.<v>.context_windows[<model>], 'vendor' is providers.<v>.context_window. */
    contextWindowScope?: "model" | "vendor" | null;
    /** Where contextWindow came from. */
    contextWindowSource: "settings" | "server" | "error" | "catalog" | "learned" | "assumed";
  }>;
  /** Model this vendor uses today. */
  current?: string;
  /** One line naming the source, for a picker to show. */
  detail?: string;
  /** Why the live listing could not be used, when source is not 'live' (1.17.0); absent when the vendor answered or publishes no listing. */
  error?: string | null;
  /** Model ids the vendor's endpoint reports. Whatever the source, models[0] is the recommended default (a ChatGPT account's first-priority model, the newest chat model for an API key), so a picker can take current or models[0]. */
  models?: string[];
  /** Which rung answered: live (the vendor's endpoint), settings (providers.<vendor>.models), cache (the last good listing) or curated (this build's list, merged with models.dev). */
  source?: string;
  /** 1.75.0 (capability providerKeyVerify): false when the vendor refused the stored key (the live listing answered 401, or verify.state is 'invalid'). models is then a fallback nobody can run: a picker shows it disabled, with authError. */
  usable?: boolean;
  /** Vendor the listing came from. */
  vendor: string;
  /** Which of the listed models can be sent images, when that is known. A model missing from this map is unknown rather than text-only, so a picker draws no badge for it instead of a negative one. */
  vision?: Record<string, boolean>;
}

/** `provider.remove` params. Forget a configured provider, typically a named local server. */
export interface ProviderRemoveParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Provider to forget: its credentials, its model profiles and the agent assignments that used them. */
  vendor: string;
}

/** `provider.remove` result. */
export interface ProviderRemoveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `provider.resetContextWindow` params. Clear learned bounds, an error window and the server cache for a model, then probe a local server again when possible (1.83.0, capability contextWindowControl). A local person only. */
export interface ProviderResetContextWindowParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Model id; null: the vendor's current model. */
  model?: string | null;
  /** Vendor to read; defaults to the configured one. */
  vendor?: string | null;
}

/** `provider.resetContextWindow` result. */
export interface ProviderResetContextWindowResult {
  /** True when learned bounds, an error window or a server cache entry was removed. */
  cleared: boolean;
  /** Window in tokens; never unknown. */
  contextWindow: number;
  /** Learned bounds; absent until a request taught us any. */
  contextWindowBounds?: {
    /** Largest prompt, in tokens, that went through. */
    lower?: number | null;
    /** Smallest prompt, in tokens, refused for its length. */
    upper?: number | null;
  } | null;
  /** Which setting won when the source is 'settings': 'model' is providers.<v>.context_windows[<model>], 'vendor' is providers.<v>.context_window. */
  contextWindowScope?: "model" | "vendor" | null;
  /** Where contextWindow came from. */
  contextWindowSource: "settings" | "server" | "error" | "catalog" | "learned" | "assumed";
  /** Exact model id the window belongs to. */
  model: string;
  /** Vendor the window belongs to. */
  vendor: string;
}

/** `provider.test` params. Send one short completion to check a provider and model. */
export interface ProviderTestParams {
  /** Model; defaults to the vendor's default. */
  model?: string | null;
  /** Vendor to test. */
  provider: string;
}

/** `provider.test` result. */
export interface ProviderTestResult {
  /** Why it failed. */
  error?: string | null;
  /** Round-trip time of the test call. */
  latencyMs?: number;
  /** Model the request used. */
  model?: string;
  /** Model name the server reported, when it did. */
  modelEcho?: string | null;
  /** True when a one-line completion came back. */
  ok: boolean;
  /** Vendor tested. */
  provider: string;
  /** The model's reply, trimmed. */
  reply?: string | null;
}

/** `provider.verify` params. Check the stored key with the vendor again now (1.75.0, capability providerKeyVerify); provider.verified is sent as well. */
export interface ProviderVerifyParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Vendor whose stored key to check again now. */
  vendor: string;
}

/** `provider.verify` result. */
export interface ProviderVerifyResult {
  /** Vendor checked. */
  vendor: string;
  /** The fresh answer; 'unchecked' for a vendor with no key (or OAuth). */
  verify: {
    /** When the vendor was asked (ISO-8601 UTC); null if never. */
    checkedAt?: string | null;
    /** The vendor's own words for a refusal or a quota answer, with the key and anything that looks like part of it removed. Empty for a plain 'ok'. */
    message?: string;
    /** Finer cause: 'auth' (invalid), 'quota' (ok, out of credit or rate-limited), 'network' | 'timeout' | 'server' (unreachable), 'pending' (a check is running; provider.verified follows), 'disabled' (SNOWPEA_KEY_VERIFY=0), 'no_key'. */
    reason?: string | null;
    /** 'ok' the vendor accepted the key (also when it answered 402/429: the key is known, the account is out of credit or rate-limited; reason 'quota'); 'invalid' it refused the key (401, or a body that names a bad key); 'unreachable' no answer that says either way (network, timeout, 5xx; a save is never blocked by it); 'unchecked' not asked yet, or not applicable. */
    state: "ok" | "invalid" | "unreachable" | "unchecked";
  };
}

/** `provider.visionReset` params. Forget the learned vision answer for a model so the next picture is tried again (1.41.0, capability 'visionNotice'). A configured providers.<v>.vision wins as before. */
export interface ProviderVisionResetParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Model whose learned 'cannot see images' answer is forgotten; null: the vendor's current model. */
  model?: string | null;
  /** Vendor to reset; defaults to the configured one. */
  vendor?: string | null;
}

/** `provider.visionReset` result. */
export interface ProviderVisionResetResult {
  /** True when something had been learned and is now forgotten. */
  forgotten: boolean;
  /** Model that was reset. */
  model: string;
  /** Vendor that was reset. */
  vendor: string;
}

/** `question.list` params. List questions the agent is still waiting on. */
export interface QuestionListParams {
  /** Scope the listing to one session; omit for the global set. */
  sessionId?: string | null;
}

/** `question.list` result. */
export interface QuestionListResult {
  /** Questions still waiting for an answer. */
  requests?: ({
    /** Set when an external CLI session asks (1.53.0); see ApprovalRequest. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** As ApprovalRequest.jarvisRecommendation (M90, jarvisPrecedents). */
    jarvisRecommendation?: {
      /** UTC ISO time Jarvis wrote it. */
      at: string;
      /** What Jarvis recommends (at most 300 characters). */
      recommendation: string;
      /** Jarvis's one-paragraph summary (at most 600 characters). */
      summary: string;
      /** Why (at most 300 characters). */
      why?: string | null;
    } | null;
    /** What a personOnly question decides (1.54.0): 'mode' for a mode picker. Null for an ordinary question. */
    kind?: "mode" | null;
    /** True when only a person may decide this question (1.54.0): it is personOnly. Clients label it "always asks you". Null otherwise. */
    neverDelegable?: boolean | null;
    /** True when only a person may answer (1.54.0, security review 4 C1): the answer changes the session's permissions or raises its mode (set_mode, the plan-exit and plan-review pickers). Routed to the person; Jarvis's question_answer is refused (jarvis_person_only); a browser or connector may not answer it. Null otherwise. */
    personOnly?: boolean | null;
    /** The questions, in the order they were asked. */
    questions?: ({
      /** Offer a free-text '기타 / Other' row alongside the options. */
      allowOther?: boolean;
      /** Short chip naming the question, e.g. "Auth method". */
      header?: string;
      /** More than one option may be picked. */
      multi?: boolean;
      /** Closed set of answers; empty means free text. */
      options?: ({
        /** One dim line under the label. */
        description?: string;
        /** What the row says, and what comes back in selected[]. */
        label: string;
        /** Monospace block beside the list, for an option easier shown than told. */
        preview?: string;
      })[];
      /** The question, including why the answer matters. */
      question: string;
      /** The free-text answer is a credential. A surface MUST mask it while it is typed, MUST NOT echo it into the transcript, and MUST NOT log it. Set for API keys and tokens; a URL or a project id is asked in the clear. */
      secret?: boolean;
    })[];
    /** As ApprovalRequest.rememberable (M90, hotfix 0.2.113): whether a person's answer may also be remembered as a decision record (the same check respond's remember makes). False while Jarvis mode is off or the session is not shared with Jarvis, and for a person-only, guarded or secret request, a browser session's or Jarvis's own, an approval the engine does not judge 'risky', or one matching the person's alwaysAsk patterns: offer no "Remember" step then. Null from an older daemon or when it could not tell; a client then uses its own rules. */
    rememberable?: boolean | null;
    /** Id to answer with question.respond. */
    requestId: string;
    /** person or jarvis while Jarvis mode is on (1.53.0); null when it is off. A question is never 'auto'. */
    route?: "person" | "jarvis" | "auto" | null;
    /** Session whose turn is blocked. */
    sessionId: string;
    /** Seconds before the batch gives up; 0 means no limit (1.35.0: a TUI or desktop session waits for its person). */
    timeoutSec?: number;
  })[];
}

/** `question.request` params. Ask the client to put a question to the human. */
export interface QuestionRequestParams {
  /** Set when an external CLI session asks (1.53.0); see ApprovalRequest. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** As ApprovalRequest.jarvisRecommendation (M90, jarvisPrecedents). */
  jarvisRecommendation?: {
    /** UTC ISO time Jarvis wrote it. */
    at: string;
    /** What Jarvis recommends (at most 300 characters). */
    recommendation: string;
    /** Jarvis's one-paragraph summary (at most 600 characters). */
    summary: string;
    /** Why (at most 300 characters). */
    why?: string | null;
  } | null;
  /** What a personOnly question decides (1.54.0): 'mode' for a mode picker. Null for an ordinary question. */
  kind?: "mode" | null;
  /** True when only a person may decide this question (1.54.0): it is personOnly. Clients label it "always asks you". Null otherwise. */
  neverDelegable?: boolean | null;
  /** True when only a person may answer (1.54.0, security review 4 C1): the answer changes the session's permissions or raises its mode (set_mode, the plan-exit and plan-review pickers). Routed to the person; Jarvis's question_answer is refused (jarvis_person_only); a browser or connector may not answer it. Null otherwise. */
  personOnly?: boolean | null;
  /** The questions, in the order they were asked. */
  questions?: ({
    /** Offer a free-text '기타 / Other' row alongside the options. */
    allowOther?: boolean;
    /** Short chip naming the question, e.g. "Auth method". */
    header?: string;
    /** More than one option may be picked. */
    multi?: boolean;
    /** Closed set of answers; empty means free text. */
    options?: ({
      /** One dim line under the label. */
      description?: string;
      /** What the row says, and what comes back in selected[]. */
      label: string;
      /** Monospace block beside the list, for an option easier shown than told. */
      preview?: string;
    })[];
    /** The question, including why the answer matters. */
    question: string;
    /** The free-text answer is a credential. A surface MUST mask it while it is typed, MUST NOT echo it into the transcript, and MUST NOT log it. Set for API keys and tokens; a URL or a project id is asked in the clear. */
    secret?: boolean;
  })[];
  /** As ApprovalRequest.rememberable (M90, hotfix 0.2.113): whether a person's answer may also be remembered as a decision record (the same check respond's remember makes). False while Jarvis mode is off or the session is not shared with Jarvis, and for a person-only, guarded or secret request, a browser session's or Jarvis's own, an approval the engine does not judge 'risky', or one matching the person's alwaysAsk patterns: offer no "Remember" step then. Null from an older daemon or when it could not tell; a client then uses its own rules. */
  rememberable?: boolean | null;
  /** Id to answer with question.respond. */
  requestId: string;
  /** person or jarvis while Jarvis mode is on (1.53.0); null when it is off. A question is never 'auto'. */
  route?: "person" | "jarvis" | "auto" | null;
  /** Session whose turn is blocked. */
  sessionId: string;
  /** Seconds before the batch gives up; 0 means no limit (1.35.0: a TUI or desktop session waits for its person). */
  timeoutSec?: number;
}

/** `question.request` result. */
export interface QuestionRequestResult {
  /** One entry per question, in question order. */
  answers?: ({
    /** Labels the human picked, in the order offered. */
    selected?: string[];
    /** Free text, for 'Other' or no options. */
    text?: string | null;
  })[];
}

/** `question.respond` params. Answer a pending question and unblock the turn. */
export interface QuestionRespondParams {
  /** A browser host sets 'person' when a click answered another session's question (security review 3); a browser or connector otherwise answers only its own sessions' questions (not_found). Ignored for other kinds. */
  actor?: "person" | null;
  /** One entry per question, in question order; empty declines the batch. */
  answers?: ({
    /** Labels the human picked, in the order offered. */
    selected?: string[];
    /** Free text, for 'Other' or no options. */
    text?: string | null;
  })[];
  /** M90 (jarvisPrecedents): as ApprovalRespondParams.remember — the answer becomes a decision record Jarvis may cite when the same question comes again. Never kept for an empty answer, a secret question or one that mentions a guarded action; the answer is still applied and the result's rememberRefused says why (hotfix 0.2.113). */
  remember?: {
    /** UTC ISO expiry, at most 180 days ahead; null: 30 days (or never with never). */
    expiresAt?: string | null;
    /** No expiry, chosen explicitly by the person. */
    never?: boolean;
    /** session (this session), project (this project) or global (everywhere). */
    scope?: "session" | "project" | "global";
  } | null;
  /** Batch being answered. */
  requestId: string;
}

/** `question.respond` result. */
export interface QuestionRespondResult {
  /** True when the call succeeded. */
  ok?: boolean;
  /** Set when the call carried a remember the daemon did not keep; the answer was still applied. Null otherwise. */
  rememberRefused?: {
    /** Why the remember alone was skipped: 'jarvis_off' (Jarvis mode is not running), 'not_shared' (the session is not shared with Jarvis), 'invalid_params' (the request is never remembered) or 'jarvis_person_only' (the caller may not make this record). */
    code: string;
    /** Why no decision record was made, for the person. */
    reason: string;
  } | null;
}

/** `search.testModel` params. Check whether a configured provider's model can be the provider_model web search engine (1.88.0, searchModel): one built-in web search and, unless checkExtract is false, one page read, through the provider's saved key. Takes 5-60 s and bills that provider. Saves nothing. */
export interface SearchTestModelParams {
  /** Also try one page read with the model's extractor. */
  checkExtract?: boolean;
  /** The provider's model id. */
  model: string;
  /** A key under settings.providers, e.g. 'alibaba'. */
  provider: string;
}

/** `search.testModel` result. */
export interface SearchTestModelResult {
  /** UTC ISO time of the probe. */
  checkedAt: string;
  /** Why something did not work. */
  detail?: string | null;
  /** The model's page extractor returned page text. */
  extract: boolean;
  model: string;
  provider: string;
  /** Results the test search returned. */
  results?: number;
  /** The model called its built-in web search and found results. */
  search: boolean;
}

/** `security.check` params. Security lists (1.54.0): judge a command or a path against the lists (or an unsaved draft) without running anything — the 'try it' box. */
export interface SecurityCheckParams {
  /** With path: judge a change (default) or a read. */
  access?: "write" | "read";
  /** A shell line to judge. */
  command?: string | null;
  /** Unsaved lists to judge against instead of the saved global ones (the project's additions still apply). Invalid entries are invalid_params. */
  draft?: {
    blockedCommands?: {
      /** Command patterns (see docs/manual/en/security.md, 'Custom patterns'). */
      custom?: string[];
      presets?: string[];
    };
    protectedPaths?: {
      custom?: ({
        level?: "write" | "all";
        /** Absolute path, or one starting with ~/. */
        path: string;
      })[];
      presets?: string[];
    };
  } | null;
  /** Language of 'why'; default 'en'. */
  locale?: string | null;
  /** A path to judge. */
  path?: string | null;
  /** Where it would run (relative paths, project additions). */
  workdir?: string | null;
}

/** `security.check` result. */
export interface SecurityCheckResult {
  blocked: boolean;
  /** 'commands:<presetId>', 'paths:<presetId>', 'custom', or 'security' (an edit of the security lists themselves). */
  by?: string | null;
  /** For a protected path hit: the entry's level. */
  level?: "write" | "all" | null;
  /** The command or protected path hit. */
  match?: string | null;
  /** Not blocked, but part of it cannot be seen while a list is set: it would always be put to the person (reason). */
  opaque?: boolean;
  /** 'cannot be checked against your block list' when opaque. */
  reason?: string | null;
  /** Localized reason. */
  why?: string | null;
}

/** `security.get` params. Security lists (1.54.0): the stored global lists, a project's additions, the effective lists with presets expanded, and whether this connection may change them (settings.set {scope: 'global', patch: {security: …}}, a local person only; arrays replace). */
export interface SecurityGetParams {
  /** 1.64.0 (securityAllProjects): also list what every registered project adds (result projects, at most 200; truncated true past that). Read-only, the same gate as security.get. */
  allProjects?: boolean;
  /** For problems; default 'en'. */
  locale?: string | null;
  /** A project: adds its additions and resolves its presets. */
  workdir?: string | null;
}

/** `security.get` result. */
export interface SecurityGetResult {
  blockedCommands?: {
    /** Command patterns (see docs/manual/en/security.md, 'Custom patterns'). */
    custom?: string[];
    presets?: string[];
  };
  /** 1.66.0: SecuritySwitchState.byDefault. */
  byDefault?: boolean;
  /** 1.58.0: SecuritySwitchState.disabledAt. */
  disabledAt?: string | null;
  /** 1.58.0: SecuritySwitchState.disabledBy. */
  disabledBy?: string | null;
  /** What is in force; empty lists while enabled is false (1.58.0). */
  effective?: {
    blockedCommands?: {
      /** Command patterns (see docs/manual/en/security.md, 'Custom patterns'). */
      custom?: string[];
      presets?: string[];
    };
    /** Every command pattern in force, presets expanded. */
    commands?: ({
      /** 'commands:<presetId>' or 'custom'. */
      by: string;
      /** A pattern in force; for a preset rule the pattern language cannot spell (a download piped into a shell, rm -r of a folder holding the home) one of the preset's examples, for display. */
      pattern: string;
    })[];
    /** Every protected path, presets expanded for the given workdir. */
    paths?: ({
      /** 'paths:<presetId>' or 'custom'. */
      by: string;
      /** Folders below it that stay usable (the project). */
      exempt?: string[];
      level: "write" | "all";
      path: string;
      /** 'tree': the path and everything below it; 'self': the folder itself only (never deleted, moved or changed recursively, nor through a folder above it). */
      scope: "tree" | "self";
    })[];
    protectedPaths?: {
      custom?: ({
        level?: "write" | "all";
        /** Absolute path, or one starting with ~/. */
        path: string;
      })[];
      presets?: string[];
    };
  };
  /** 1.58.0 (securityMasterSwitch): security.enabled, the master switch (SecuritySwitchState.enabled). While false, problems starts with a line and problemItems with an item of code 'security-disabled'. Written with settings.set {scope: 'global', patch: {security: {enabled}}}; a project scope refuses it (invalid_params, details.reason 'global_only'). 1.66.0: false by default (byDefault); the line is then a neutral note. */
  enabled?: boolean;
  /** 1.55.0: the same problems, structured, in the same order. settings.set and security.check refuse a bad security value with invalid_params whose details carry both problems (text) and problemItems (this shape). */
  problemItems?: ({
    /** 1.58.0: a stable id for a problem that is not an unusable entry; 'security-disabled' while security.enabled is false (list and entry null). 1.66.0: off is the default; the item stays for older clients and its reason is a neutral note (the checks are off, how to turn them on), not an error. */
    code?: string | null;
    /** The entry as written (a pattern, path or preset id), if any. */
    entry?: string | null;
    /** The list it belongs to; null for the shape of the section itself. */
    list: "commands" | "paths" | null;
    /** Why it is unusable, one short line. */
    reason: string;
  })[];
  /** Entries skipped as unusable (a hand-edited file): unknown preset, bad pattern. */
  problems?: string[];
  /** What the workdir's .snowpea/settings.json adds; null without. */
  project?: {
    blockedCommands?: {
      /** Command patterns (see docs/manual/en/security.md, 'Custom patterns'). */
      custom?: string[];
      presets?: string[];
    };
    protectedPaths?: {
      custom?: ({
        level?: "write" | "all";
        /** Absolute path, or one starting with ~/. */
        path: string;
      })[];
      presets?: string[];
    };
  } | null;
  /** 1.64.0 (securityAllProjects): with allProjects true, what each registered project (the sidebar's workspaces, then live sessions' projects) adds, in the sidebar's order, at most 200; null without allProjects. */
  projects?: ({
    blockedCommands?: {
      /** Command patterns (see docs/manual/en/security.md, 'Custom patterns'). */
      custom?: string[];
      presets?: string[];
    };
    /** Its sidebar title, when it has one. */
    name?: string | null;
    /** Entries of that file skipped as unusable; absent when none. */
    problems?: string[] | null;
    protectedPaths?: {
      custom?: ({
        level?: "write" | "all";
        /** Absolute path, or one starting with ~/. */
        path: string;
      })[];
      presets?: string[];
    };
    /** The project's root. */
    workdir: string;
  })[] | null;
  protectedPaths?: {
    custom?: ({
      level?: "write" | "all";
      /** Absolute path, or one starting with ~/. */
      path: string;
    })[];
    presets?: string[];
  };
  /** 1.64.0: true when allProjects listed only the first 200 projects. */
  truncated?: boolean;
  /** security.unknownCode (1.55.0, security review 6; 'auto' 1.57.0): what happens to a command or script snowpea cannot tell the effect of before it runs — a write whose target is computed while it runs, a program named by a variable, a script it cannot read, code it cannot parse (ApprovalRequest.reason 'cannot be checked against your block list' or 'cannot tell what this code changes'). 'ask': put to the person in every mode. 'auto' (default since 1.57.0): let through unasked in a session in auto mode, asked in plan and accept. 'allow' (widened in 0.2.94): only known-dangerous patterns ask, in every mode — a line snowpea cannot parse or an eval runs unasked too. Still asked or refused under 'allow': blocked commands, protected paths, snowpea's own controls (its CLI, its files, a line naming snowpea next to something unreadable), a script the same line writes and then runs, anything piped into a shell or an interpreter (a script read from <(…) or /dev/stdin too), code handed to crontab/at/batch/launchctl, git told to run a program and writes where git or PATH finds programs, a change to HOME, PWD, PATH or a similar variable, an unseen part (a function, eval, source) that may change the shell's state next to a path that depends on it, control characters, and a reader failure. A line it could not read is judged on its raw text at its worst: a blocked command anywhere in it is refused; a path in it that (deleted with all below, from the project and from the home) reaches a protected path or snowpea's own files asks, and so do cd, pushd, popd, builtin, command, $IFS, a brace expansion, a text it cannot split and snowpea spelled in pieces. Under 'auto' and 'allow' alike, code that may be a download (a shell, eval or interpreter fed in a line that also fetches with curl, wget or another HTTP client) asks, and so does a program named by a variable in a line that sets IFS. What is let through is otherwise judged by what snowpea did see; a script or command whose target is computed at run time can then write to a protected folder without a prompt. Settings written by 0.2.88-0.2.89 hold 'ask' (the old default was written out): the first start of 0.2.90 changes a stored 'ask' to 'auto' once (marker $SNOWPEA_HOME/security/unknown-code-migrated.json; problems carries one line saying so until the value changes or the daemon restarts), never again after. Written with settings.set {scope: 'global', patch: {security: {unknownCode}}} by a local person (and, 1.58.0, a browser's Settings page with actor 'person'); a project scope refuses it (invalid_params, details.reason 'global_only'). Reported as stored: while enabled is false the check applies 'allow' whatever this says. */
  unknownCode?: "ask" | "auto" | "allow";
  /** True for a local person's connection, and (1.58.0) for a browser connection of version 0.3.0 or later: its Settings page may change security.enabled, security.unknownCode, security.blockedCommands and security.protectedPaths with settings.set {scope: 'global', patch: {security: {...}}, actor: 'person'} (no other security key, never without the marker). A remote web login or a connector reads only. */
  writable: boolean;
}

/** `security.presets.list` params. Security lists (1.54.0): the preset catalog of blocked commands and protected paths, localized (en, ko). People only (not a browser or connector). */
export interface SecurityPresetsListParams {
  /** 'en', 'ko', 'ja', 'es' or 'zh-CN' (ja/es/zh-CN since 1.64.0); a regional tag falls back to its language ('es-ES' -> 'es', 'zh-TW' -> 'zh'), anything else to English; default 'en'. */
  locale?: string | null;
}

/** `security.presets.list` result. */
export interface SecurityPresetsListResult {
  commands?: ({
    /** On in a fresh install (only 'essential'). */
    default: boolean;
    /** What it covers, in the requested locale. */
    description: string;
    /** Commands it blocks (commands) or paths it covers (paths), as typed. */
    examples?: string[];
    /** Stable id, e.g. 'essential', 'git-destructive', 'credentials'. */
    id: string;
    /** Paths only: 'write' (no changes) or 'all' (no access). */
    level?: "write" | "all" | null;
    /** Paths only: what it protects on this machine now, as shown (~/.ssh, /etc, the registered projects, the mounted disks); the session's own project is left out when a check runs. */
    paths?: string[];
    /** Short name in the requested locale. */
    title: string;
  })[];
  /** The locale the texts are in. */
  locale?: string;
  paths?: ({
    /** On in a fresh install (only 'essential'). */
    default: boolean;
    /** What it covers, in the requested locale. */
    description: string;
    /** Commands it blocks (commands) or paths it covers (paths), as typed. */
    examples?: string[];
    /** Stable id, e.g. 'essential', 'git-destructive', 'credentials'. */
    id: string;
    /** Paths only: 'write' (no changes) or 'all' (no access). */
    level?: "write" | "all" | null;
    /** Paths only: what it protects on this machine now, as shown (~/.ssh, /etc, the registered projects, the mounted disks); the session's own project is left out when a check runs. */
    paths?: string[];
    /** Short name in the requested locale. */
    title: string;
  })[];
}

/** `session.archive` params. Archive or restore a conversation; refused while it runs unless stop (1.47.0). */
export interface SessionArchiveParams {
  /** Conversation to flag. */
  sessionId: string;
  /** session.archive only: stop a running turn first instead of refusing. */
  stop?: boolean;
  /** True to pin (or archive), false to undo. */
  value: boolean;
}

/** `session.archive` result. */
export interface SessionArchiveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.artifacts` params. Files the session saved for the user under its workspace's artifacts/; with a project also those under <workdir>/.snowpea-downloads/ (1.72.0). */
export interface SessionArtifactsParams {
  /** Target session. */
  sessionId: string;
}

/** `session.artifacts` result. */
export interface SessionArtifactsResult {
  /** Files under artifacts/, newest first; with a project also those under <workdir>/.snowpea-downloads/ (1.72.0), its .gitignore left out. */
  artifacts?: ({
    /** Guessed from the name. */
    mimeType?: string | null;
    /** UTC ISO-8601 time of the last change. */
    modifiedAt: string;
    /** Path relative to artifacts/; a file in a project's downloads folder (1.72.0) is named .snowpea-downloads/<path>. */
    name: string;
    /** Absolute path. */
    path: string;
    /** Bytes. */
    size: number;
  })[];
  /** The session workspace. */
  workspaceDir: string;
}

/** `session.attach` params. Make this connection the origin of a session (approvals, host tools). */
export interface SessionAttachParams {
  /** Re-point the session's host tools to this clientId (or surface id). It must name an open connection whose clientKind is 'browser'. Persisted; emits sessions.changed (reason 'host'). */
  hostToolsFrom?: string | null;
  /** The client's UI language as a BCP 47 tag (1.7.0), as on session.create. Kept in memory only, so a client re-sends it after a daemon restart; omitted leaves the session's current locale. */
  locale?: string | null;
  /** Session this connection becomes the origin of (1.6.0). */
  sessionId: string;
}

/** `session.attach` result. */
export interface SessionAttachResult {
  /** Host tools the session now sees. */
  hostTools?: string[];
  /** The session's hostToolsFrom after the call; older cores omit it. */
  hostToolsFrom?: string | null;
  /** The attached session. */
  sessionId: string;
}

/** `session.attachments` params. Files the user attached in this session, with the path of the original bytes the agent may use (1.23.0). A delegated child reports its root's. */
export interface SessionAttachmentsParams {
  /** Target session. */
  sessionId: string;
}

/** `session.attachments` result. */
export interface SessionAttachmentsResult {
  /** This session's attachments, oldest first. */
  attachments?: ({
    /** True for a file the user attached by path, recorded where it is rather than copied: it can be anywhere on disk, so a host should not act on it unasked. False for bytes the user uploaded, kept under attachments/<session>/files/. */
    byPath?: boolean;
    /** The turn whose prompt brought it (its turnId). */
    messageId?: string | null;
    /** Sniffed media type. */
    mime: string;
    /** Sanitized original filename. */
    name: string;
    /** Absolute path of the original bytes: under $SNOWPEA_HOME/attachments/<session>/files/ for an upload, or the user's own file when they attached one by path. */
    path: string;
    /** Bytes. */
    size: number;
  })[];
}

/** `session.close` params. Close a session and release its resources. */
export interface SessionCloseParams {
  /** Target session. */
  sessionId: string;
}

/** `session.close` result. */
export interface SessionCloseResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.compact` params. Summarise the conversation so far and replace the history with it. */
export interface SessionCompactParams {
  /** Extra guidance for the summary, e.g. 'keep the API design decisions'. */
  instructions?: string | null;
  /** Session whose history to compact. */
  sessionId: string;
}

/** `session.compact` result. */
export interface SessionCompactResult {
  /** Estimated tokens the history holds now. */
  after?: number;
  /** Estimated tokens the history held before. */
  before?: number;
  /** Length of the summary in characters. */
  summaryChars?: number;
}

/** `session.continue` params. Continue a chat session on the system's behalf, e.g. after a human hand-back (1.8.0). A running turn gets the note at its next model call (like session.notice); otherwise a turn starts whose input is the [system] note, with turn.started initiator 'system' and no message.user. Same callers as session.setAgent; subagent and scheduled sessions are refused with 'invalid_params'. One system start per session per 10 s, and an idempotencyKey is honoured once; a call inside the 10 s window keeps its note as a notice (queued: true). */
export interface SessionContinueParams {
  /** The same key twice: the second call is a no-op. */
  idempotencyKey?: string | null;
  /** The [system] line the model sees, e.g. 'the tab is back'. */
  note: string;
  /** Why the session continues, e.g. 'handback'. */
  reason?: string;
  /** A chat session the caller may drive. */
  sessionId: string;
}

/** `session.continue` result. */
export interface SessionContinueResult {
  /** True when idempotencyKey was already used. */
  duplicate?: boolean | null;
  /** True when a turn was running and the note joins its next model call. */
  queued?: boolean | null;
  /** True when a new system-initiated turn started. */
  started: boolean;
  /** The turn that started, if any. */
  turnId?: string | null;
}

/** `session.create` params. Open a session rooted at a working directory. */
export interface SessionCreateParams {
  /** A browser (clientVersion 0.3.0+) sets 'person' when a click created the session with a mode wider than the default (1.54.0). */
  actor?: "person" | null;
  /** Named agent whose persona to load. */
  agent?: string | null;
  /** Recall also searches pages the browser ingested. Default: on when a browser client (clientKind 'browser') creates the session (1.7.0). */
  browserMemory?: boolean | null;
  /** When true, refuse exec-tagged tools without prompting (headless CI). */
  denyExec?: boolean | null;
  /** Reasoning effort for this session; null follows the settings. */
  effort?: "low" | "medium" | "high" | "max" | null;
  /** Whose host tools this session sees: a connection's clientId (or surface id). Default: the creating connection (1.6.0). */
  hostToolsFrom?: string | null;
  /** The client's UI language as a BCP 47 tag, e.g. 'ko-KR' (1.7.0). With agent.replyLanguage 'auto', text the core writes for this session (/init, /ralph and delegated briefs) is in this language before any guess from what the user typed. Ignored when not a language tag. */
  locale?: string | null;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Override for concurrent subagents. */
  maxConcurrent?: number | null;
  /** Long-term memory for this session only (1.27.0): false means no recall block, no digest, no auto-remember and save_memory/search_memory answer tool_inactive; true turns it on although memory.enabled is off. Omit to follow the setting. Kept with the session across a daemon restart (1.31.0); a delegated child follows its root conversation's. */
  memory?: boolean | null;
  /** Starting mode; defaults to the project setting (defaultMode, else 'accept'). A mode wider than that default (plan < accept < auto) needs a person (1.54.0): a local person, a remote web login, or a browser with actor 'person'; else jarvis_person_only with details.reason 'mode_raise'. */
  mode?: "plan" | "accept" | "auto" | null;
  /** Model id; defaults to the provider's default. */
  model?: string | null;
  /** 1.72.0 (capability sessionPaths): true when the workdir is not a project the person chose (a browser's default folder). Results then go to the session workspace's artifacts/ instead of the workdir; see session.paths. Absent means false. Kept with the session across a daemon restart, followed by its delegated children and forks. */
  noProject?: boolean | null;
  /** Surface that owns approvals for this session (TUI, gateway, ...). The server decides what is recorded (1.55.0): a browser connection's session is always 'browser'; a remote web login keeps one of ide/desktop/tui/cli/web/app and otherwise gets its connection's surface id; a local person's value is kept; the core's own surfaces (jarvis-task, jarvis, scheduler, skill, connector, gateway:*, agent:*) are invalid_params for every caller. The creating connection's clientId is recorded with the session: a browser's own session is one it hosts or created. */
  originSurface?: string | null;
  /** Chat provider vendor; defaults to configured. */
  provider?: string | null;
  /** Site memory for this session only (1.27.0): false makes site.get/put/mark/markPart called with this sessionId answer tool_inactive; true allows them although browser.siteMemory is off. Omit to follow the setting. Kept with the session across a daemon restart and followed by its delegated children (1.31.0); false does not stop host.turnContext (1.35.0): the request says siteMemory false, so the host leaves its site-memory part out. */
  siteMemory?: boolean | null;
  /** Absolute path the session operates in. */
  workdir: string;
}

/** `session.create` result. */
export interface SessionCreateResult {
  /** Whether the session starts in delegation mode (the lead hands the work to its team): the session pin, else agents.delegateByDefault. */
  delegation?: boolean;
  /** 1.72.0: where downloaded files go: <resultsDir>/.snowpea-downloads (made when used, with a .gitignore of '*'). */
  downloadsDir?: string | null;
  /** 1.72.0: false when session.create had noProject true. */
  hasProject?: boolean | null;
  /** As SessionSummary.jarvis (1.53.0); null while Jarvis mode is off. */
  jarvis?: {
    /** False when the session's project has jarvis.expose off: Jarvis neither sees nor decides for it. */
    exposed: boolean;
    /** The grant in force (jarvis.delegation.list id); null for the default. */
    grantId?: string | null;
    /** Delegation in force (the most specific grant: session, then project, then global, then jarvis.delegation.default); null while Jarvis mode is off. */
    level?: "staged" | "full" | null;
    /** Which scope supplied level: a session, project or global grant, or jarvis.delegation.default (no grant); null while level is null. */
    levelScope?: "session" | "project" | "global" | "default" | null;
    /** UTC ISO time Jarvis's authority returns: set when the person types into the session (now + jarvis.quietMinutes, extended by each input) or takes it over with a limit. Null when Jarvis may decide now, or while takenOver holds it. */
    pausedUntil?: string | null;
    /** True after jarvis.takeover without a limit, until jarvis.handback. */
    takenOver?: boolean;
  } | null;
  /** As SessionSummary.jarvisLocked (1.56.0, capability jarvisSessionSwitch). */
  jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
  /** As SessionSummary.jarvisOn (1.56.0, capability jarvisSessionSwitch). */
  jarvisOn?: boolean | null;
  /** 1.72.0 (capability sessionPaths): where reports, documents, exports and other results go: the workdir with a project, else <workspaceDir>/artifacts. */
  resultsDir?: string | null;
  /** As SessionSummary.role (1.53.0): 'jarvis' for the Jarvis session. */
  role?: "jarvis" | null;
  /** 1.72.0: throwaway files only: <workspaceDir>/tmp. */
  scratchDir?: string | null;
  /** Id of the new session. */
  sessionId: string;
  /** 1.72.0 (capability sessionPaths): the session's workdir, absolute. */
  workdir?: string | null;
  /** Session workspace with tmp/ and artifacts/ (1.7.0). */
  workspaceDir?: string | null;
}

/** `session.delete` params. Close a session if it is live, then delete its saved entry (session.close + session.deleteSaved). */
export interface SessionDeleteParams {
  /** Target session. */
  sessionId: string;
}

/** `session.delete` result. */
export interface SessionDeleteResult {
  /** Saved sessions removed (0 for an unknown id). */
  deleted?: number;
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.deleteSaved` params. Delete saved sessions. */
export interface SessionDeleteSavedParams {
  /** Delete saved sessions from every directory. */
  all?: boolean;
  /** Also delete each session's workspace ($SNOWPEA_HOME/sessions/<date>_<id>: tmp/, artifacts/, downloads) — it can hold page text the user deleted the chat to get rid of. false keeps it (1.7.0). */
  deleteWorkspace?: boolean;
  /** Delete one saved session. */
  sessionId?: string | null;
  /** Delete saved sessions rooted here. */
  workdir?: string | null;
}

/** `session.deleteSaved` result. */
export interface SessionDeleteSavedResult {
  deleted?: number;
}

/** `session.events` params. A session's saved events, read only (1.27.0): unlike session.resume it does not subscribe, attach, restore or take the session's approvals. */
export interface SessionEventsParams {
  /** Only events with a greater seq. */
  afterSeq?: number;
  /** Capability eventsBefore: read backwards. Returns the newest limit events with afterSeq < seq < beforeSeq, in seq order; more is true when older ones remain (then page again with beforeSeq set to the result's firstSeq). The log is read backwards only as far as those events reach. */
  beforeSeq?: number | null;
  /** Capability eventsBefore, with beforeSeq: fold each run of streaming fragments into one event, as session.resume does. */
  coalesce?: boolean;
  /** At most this many events, oldest first; with beforeSeq, the newest this many (counted after coalesce), in seq order. */
  limit?: number;
  /** Session whose saved events to read. */
  sessionId: string;
}

/** `session.events` result. */
export interface SessionEventsResult {
  /** Saved events after afterSeq, in seq order. */
  events?: ({
    /** Event kind; see sessionEventKinds in the schema dump. */
    kind: string;
    /** Kind-specific body. */
    payload?: Record<string, unknown>;
    /** Monotonic per-session sequence number; resume replays after it. */
    seq: number;
    /** Session the event belongs to. */
    sessionId: string;
    /** Model call within the turn, from 1 (1.44.0); 0 before the turn's first call, null outside a turn and before 1.44. */
    step?: number | null;
    /** UTC ISO-8601 timestamp. */
    ts: string;
    /** Turn the event happened in (1.44.0); null outside a turn and before 1.44. */
    turnId?: string | null;
  })[];
  /** Capability eventsBefore, with beforeSeq: the lowest stored seq the page covers (a coalesced event covers the seqs of the run it folds); null when it is empty. The next older page ends below it. */
  firstSeq?: number | null;
  /** The session's newest saved seq when the call was answered; with more false, the events returned reach it. */
  lastSeq?: number;
  /** True when events past the last one returned exist. */
  more?: boolean;
  /** The session. */
  sessionId: string;
}

/** `session.fork` params. Branch a session into a new one at the end of a finished turn; the source is not touched (1.46.0, capability 'fork'). Refusals carry error.data.code fork_after_compaction, fork_turn_not_found, fork_no_finished_turn, fork_child_session or fork_running (1.50.0). */
export interface SessionForkParams {
  /** Last turn to keep; omitted keeps everything up to the latest finished turn. A turn before the session's last compaction cannot be cut at. */
  atTurnId?: string | null;
  /** Session to fork (open or closed). */
  sessionId: string;
}

/** `session.fork` result. */
export interface SessionForkResult {
  /** Last inherited turn. */
  atTurnId?: string | null;
  /** The session it was forked from. */
  fromSessionId: string;
  /** Messages the new session starts with. */
  historyLen?: number;
  /** The new session. */
  sessionId: string;
}

/** `session.interrupt` params. Stop the running turn as soon as possible. */
export interface SessionInterruptParams {
  /** Target session. */
  sessionId: string;
}

/** `session.interrupt` result. */
export interface SessionInterruptResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.lineage` params. A session's ancestors (breadcrumbs) and delegated descendants as a tree (1.48.0, capability 'lineage'); 1.50.0 follows forks up the chain and lists direct forks. */
export interface SessionLineageParams {
  /** Session whose lineage is read. */
  sessionId: string;
}

/** `session.lineage` result. */
export interface SessionLineageResult {
  /** From the root down to the session's parent, following both delegation (parentSessionId) and fork (forkedFrom) links (1.50.0). */
  ancestors?: ({
    /** The agent it runs as. */
    agent?: string | null;
    /** Sessions it delegated to. */
    children?: ({
      /** The agent it runs as. */
      agent?: string | null;
      /** Sessions it delegated to. */
      children?: ({
        /** The agent it runs as. */
        agent?: string | null;
        /** Sessions it delegated to. */
        children?: ({
          /** The agent it runs as. */
          agent?: string | null;
          /** Sessions it delegated to. */
          children?: ({
            /** The agent it runs as. */
            agent?: string | null;
            /** Sessions it delegated to. */
            children?: ({
              /** The agent it runs as. */
              agent?: unknown;
              /** Sessions it delegated to. */
              children?: unknown;
              /** UTC ISO-8601. */
              createdAt?: unknown;
              /** chat, subagent, job, … */
              kind?: unknown;
              /** A turn is running in it now. */
              running?: unknown;
              /** The session. */
              sessionId: unknown;
              /** Its title, when it has one. */
              title?: unknown;
            })[];
            /** UTC ISO-8601. */
            createdAt?: string;
            /** chat, subagent, job, … */
            kind?: string;
            /** A turn is running in it now. */
            running?: boolean;
            /** The session. */
            sessionId: string;
            /** Its title, when it has one. */
            title?: string | null;
          })[];
          /** UTC ISO-8601. */
          createdAt?: string;
          /** chat, subagent, job, … */
          kind?: string;
          /** A turn is running in it now. */
          running?: boolean;
          /** The session. */
          sessionId: string;
          /** Its title, when it has one. */
          title?: string | null;
        })[];
        /** UTC ISO-8601. */
        createdAt?: string;
        /** chat, subagent, job, … */
        kind?: string;
        /** A turn is running in it now. */
        running?: boolean;
        /** The session. */
        sessionId: string;
        /** Its title, when it has one. */
        title?: string | null;
      })[];
      /** UTC ISO-8601. */
      createdAt?: string;
      /** chat, subagent, job, … */
      kind?: string;
      /** A turn is running in it now. */
      running?: boolean;
      /** The session. */
      sessionId: string;
      /** Its title, when it has one. */
      title?: string | null;
    })[];
    /** UTC ISO-8601. */
    createdAt?: string;
    /** How the session below this one in the chain came from it: forked from it (session.fork) or delegated by it (1.50.0; before, the session kind). */
    kind?: "fork" | "delegation";
    /** A turn is running in it now. */
    running?: boolean;
    /** The session. */
    sessionId: string;
    /** The ancestor's own session kind: chat, subagent, job, … */
    sessionKind?: string;
    /** Its title, when it has one. */
    title?: string | null;
  })[];
  /** Sessions it delegated to, as a tree. */
  descendants?: ({
    /** The agent it runs as. */
    agent?: string | null;
    /** Sessions it delegated to. */
    children?: ({
      /** The agent it runs as. */
      agent?: string | null;
      /** Sessions it delegated to. */
      children?: ({
        /** The agent it runs as. */
        agent?: string | null;
        /** Sessions it delegated to. */
        children?: ({
          /** The agent it runs as. */
          agent?: string | null;
          /** Sessions it delegated to. */
          children?: ({
            /** The agent it runs as. */
            agent?: string | null;
            /** Sessions it delegated to. */
            children?: ({
              /** The agent it runs as. */
              agent?: unknown;
              /** Sessions it delegated to. */
              children?: unknown;
              /** UTC ISO-8601. */
              createdAt?: unknown;
              /** chat, subagent, job, … */
              kind?: unknown;
              /** A turn is running in it now. */
              running?: unknown;
              /** The session. */
              sessionId: unknown;
              /** Its title, when it has one. */
              title?: unknown;
            })[];
            /** UTC ISO-8601. */
            createdAt?: string;
            /** chat, subagent, job, … */
            kind?: string;
            /** A turn is running in it now. */
            running?: boolean;
            /** The session. */
            sessionId: string;
            /** Its title, when it has one. */
            title?: string | null;
          })[];
          /** UTC ISO-8601. */
          createdAt?: string;
          /** chat, subagent, job, … */
          kind?: string;
          /** A turn is running in it now. */
          running?: boolean;
          /** The session. */
          sessionId: string;
          /** Its title, when it has one. */
          title?: string | null;
        })[];
        /** UTC ISO-8601. */
        createdAt?: string;
        /** chat, subagent, job, … */
        kind?: string;
        /** A turn is running in it now. */
        running?: boolean;
        /** The session. */
        sessionId: string;
        /** Its title, when it has one. */
        title?: string | null;
      })[];
      /** UTC ISO-8601. */
      createdAt?: string;
      /** chat, subagent, job, … */
      kind?: string;
      /** A turn is running in it now. */
      running?: boolean;
      /** The session. */
      sessionId: string;
      /** Its title, when it has one. */
      title?: string | null;
    })[];
    /** UTC ISO-8601. */
    createdAt?: string;
    /** chat, subagent, job, … */
    kind?: string;
    /** A turn is running in it now. */
    running?: boolean;
    /** The session. */
    sessionId: string;
    /** Its title, when it has one. */
    title?: string | null;
  })[];
  /** Direct forks of this session, oldest first (1.50.0). */
  forks?: ({
    /** Turn of this session it was forked at. */
    atTurnId?: string | null;
    /** UTC ISO-8601. */
    createdAt?: string;
    /** The fork. */
    sessionId: string;
    /** Its title; null when untitled. */
    title?: string | null;
  })[];
}

/** `session.list` params. List live or saved sessions. */
export interface SessionListParams {
  /** Only sessions owned by this client (a browser profile's clientId); omit for every session (addendum 8). */
  hostToolsFrom?: string | null;
  /** Include persisted closed sessions. Since 1.55.0 their rows carry running false, status 'idle', title (the stored title; for a scheduled run without one, the job's title or the first line of its task), lastActivityAt (time of the last stored event), lastUserAt and seq, like live rows. */
  includeClosed?: boolean;
  /** Capability sessionListSubagents: false leaves out kind 'subagent' rows (a delegated task's child session). A thread list that hides them anyway asks for false; on a long-used home they are most of the rows. Omitted: every kind, as before. */
  includeSubagents?: boolean;
  /** With hostToolsFrom: also return sessions with no host (IDE, TUI, CLI), which a browser shows in every profile. */
  includeUnhosted?: boolean;
  /** Only sessions of these kinds; omit for every kind. A surface that shows human threads asks for ["chat"] (CORE-session-kind). */
  kinds?: string[] | null;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Only sessions rooted here. */
  workdir?: string | null;
}

/** `session.list` result. */
export interface SessionListResult {
  /** True when the list is all there is for what was asked (1.27.0): the daemon's boot has restored the sessions it reopens, and with includeClosed the saved ones were read. Without includeClosed it covers live sessions only, which after a restart is usually none; ask with includeClosed before forgetting a closed chat. False (or absent, from an older daemon) means an empty or short list proves nothing, so a client must not forget its own records by it. */
  complete?: boolean;
  /** Every live session. */
  sessions?: ({
    /** Named agent the session belongs to, when it has one. */
    agent?: string | null;
    /** M90 §7.8 (capability agentBrowserDefault): which browser the session's browser_* tools drive, sticky for the session: 'own' (its own browser host), 'module' (the headless snowpea browser, a process for its profile key), 'chromium' (Playwright, after one notice); null before its first browser call. 'visible' is reserved (dropped by the owner, A1). */
    agentBrowser?: "own" | "module" | "visible" | "chromium" | null;
    /** Archived; hidden by default (1.47.0). */
    archived?: boolean;
    /** PLAN mode with every approval answered yes, switching to auto once the plan is done (1.32.0); false outside plan mode. */
    autoAfterPlan?: boolean;
    /** A browser session's browser: 'host' (Snowpea browser only) or 'local' (the user opted in to core's own browser); null for non-browser sessions. */
    browserProvider?: "host" | "local" | null;
    /** Tokens the session's current prompt occupies (CORE-context). */
    contextUsed?: number;
    /** Context window of the session's model; never null from 1.42.0 (null only before the session has reported one). */
    contextWindow?: number | null;
    /** Where contextWindow came from (1.42.0). */
    contextWindowSource?: "settings" | "server" | "error" | "catalog" | "learned" | "assumed" | null;
    /** UTC ISO-8601 creation timestamp. */
    createdAt: string;
    /** The effort in force (1.29.0): the pin, or what the settings give, clamped to what the model offers; null when the model has no effort setting or the session is closed. 'effort' stays the session's own pin. */
    effectiveEffort?: "low" | "medium" | "high" | "max" | null;
    /** Reasoning effort pinned to this session, or null when it follows agent.effortBy / agent.effort. */
    effort?: "low" | "medium" | "high" | "max" | null;
    /** Rule that decided effectiveEffort (1.29.0). */
    effortSource?: "session" | "model" | "vendor" | "default" | null;
    /** Tiers the session's model offers; [] means none (1.29.0). */
    efforts?: ("low" | "medium" | "high" | "max")[] | null;
    /** Turn of forkedFrom the fork was taken at; null for a non-fork (1.50.0). */
    forkedAtTurnId?: string | null;
    /** Session this one was forked from by session.fork; null otherwise (1.50.0). A fork keeps its source's title unchanged (1.53.0). */
    forkedFrom?: string | null;
    /** Client whose host tools the session uses (a browser profile's clientId); null for IDE, TUI and CLI sessions (addendum 8). */
    hostToolsFrom?: string | null;
    /** How Jarvis stands towards this session (1.53.0): exposed, delegation level and pause; null while Jarvis mode is off and on the Jarvis session itself. */
    jarvis?: {
      /** False when the session's project has jarvis.expose off: Jarvis neither sees nor decides for it. */
      exposed: boolean;
      /** The grant in force (jarvis.delegation.list id); null for the default. */
      grantId?: string | null;
      /** Delegation in force (the most specific grant: session, then project, then global, then jarvis.delegation.default); null while Jarvis mode is off. */
      level?: "staged" | "full" | null;
      /** Which scope supplied level: a session, project or global grant, or jarvis.delegation.default (no grant); null while level is null. */
      levelScope?: "session" | "project" | "global" | "default" | null;
      /** UTC ISO time Jarvis's authority returns: set when the person types into the session (now + jarvis.quietMinutes, extended by each input) or takes it over with a limit. Null when Jarvis may decide now, or while takenOver holds it. */
      pausedUntil?: string | null;
      /** True after jarvis.takeover without a limit, until jarvis.handback. */
      takenOver?: boolean;
    } | null;
    /** M90 §11 (capability jarvisBrowser): a Jarvis worker on Jarvis's own headless browser (hostToolsFrom 'jarvis-browser'). */
    jarvisBrowser?: boolean;
    /** Why the switch cannot be changed (1.56.0): project_hidden (its project has jarvis.expose off: hidden whatever the switch says), jarvis_session (Jarvis's own session, its children or task workers: always on), browser_hidden (a browser-host session while jarvis.exposeBrowser is off). Null when it can. */
    jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
    /** The session's Jarvis switch (1.56.0, capability jarvisSessionSwitch): true when Jarvis may see, read, steer and decide for it (within its grants); false (the default for a new session, jarvis.sessions.default) when, for Jarvis, it does not exist. Changed with jarvis.session.set. Kept while Jarvis mode is off. Null for a sub-agent row and from a daemon without the capability. */
    jarvisOn?: boolean | null;
    /** Scheduled job this run belongs to; null for other kinds. */
    jobId?: string | null;
    /** What opened the session: a human (chat), a scheduled job, a spawned subagent, or a persistent named agent (CORE-session-kind). */
    kind?: "chat" | "scheduled" | "subagent" | "agent";
    /** UTC ISO time of the last activity: while a turn runs, its latest stored event (tracked in memory); otherwise the last prompt or turn end. */
    lastActivityAt?: string | null;
    /** Latest prompt a person typed (a message.user whose origin is human, or one from before 1.53.0 without an origin); goal rounds, hand-backs, scheduled and delegation prompts never replace it (1.53.0). Falls back to the newest typed /command for a session that only ever ran commands. */
    lastPrompt?: string | null;
    /** UTC ISO time of the latest prompt a person sent (a message.user event); null when there is none. Goal rounds and other system turns do not move it (1.50.0); since 1.53.0 only a message.user whose origin is human (or has no origin) does. */
    lastUserAt?: string | null;
    /** The machine whose daemon listed the row (1.40.0): a client that caches rows from several daemons matches them by machine.id. */
    machine?: {
      /** True when the daemon runs inside Docker (or another Linux container). */
      container: boolean;
      /** socket.gethostname() of the daemon's machine. */
      hostname: string;
      /** UUID made once and kept in <home>/machine-id (mode 0600): stable for one machine and one state home, not derived from hardware. */
      id: string;
      /** The daemon machine's OS. */
      os: "linux" | "darwin" | "windows";
    } | null;
    /** Current permission mode. */
    mode: "plan" | "accept" | "auto";
    /** Model id in use. */
    model?: string | null;
    /** The connection that owns approvals now; null when none ever attached in this daemon run (saved rows, schedules) (1.26.0). */
    origin?: {
      /** The client's stable id from hello — only when it is the caller's own (mine); other clients' ids are not handed out. */
      clientId?: string | null;
      /** 'browser', 'ide', 'tui', ... as the client said in hello. */
      clientKind?: string | null;
      /** False once that connection has closed. */
      live: boolean;
      /** True when the caller is that connection, or has the same clientId. */
      mine?: boolean;
    } | null;
    /** Surface that owns approvals. */
    originSurface?: string | null;
    /** Session that caused this one: the thread that scheduled the job, or the parent that spawned the subagent. */
    parentSessionId?: string | null;
    /** Approvals waiting on a person. */
    pendingApprovals?: number;
    /** Questions waiting on a person. */
    pendingQuestions?: number;
    /** Pinned to the top of its workspace (1.47.0). */
    pinned?: boolean;
    /** Chat provider vendor in use. */
    provider?: string | null;
    /** 'jarvis' for the daemon's Jarvis session (1.53.0), a kind='agent' session a client without capability 'jarvis' shows as an ordinary named agent; null for every other session. */
    role?: "jarvis" | null;
    /** True while the daemon has a turn in flight for this session. Always false for a stored row, which by definition has no live turn — a client should trust this rather than infer a running turn from a replay that ends on turn.started (CORE-dangling-turns). */
    running?: boolean;
    /** Sequence number of the latest event. */
    seq?: number;
    /** Session id. */
    sessionId: string;
    /** What the session is doing now (1.7.0). */
    status?: "idle" | "running" | "awaiting_approval" | "awaiting_question" | "error";
    /** Short label (auto or renamed). */
    title?: string | null;
    /** UTC ISO start of the running turn. */
    turnStartedAt?: string | null;
    /** Absolute working directory. */
    workdir: string;
    /** Session workspace with tmp/ and artifacts/ (1.7.0). */
    workspaceDir?: string | null;
    /** Workspace the conversation's folder belongs to (1.47.0). */
    workspaceId?: string | null;
  })[];
}

/** `session.notice` params. Queue a [system] line for the model's next call. */
export interface SessionNoticeParams {
  /** Session to tell. */
  sessionId: string;
  /** Something that happened outside a tool call (a popup opened, a download finished). Reaches the model as a [system] line before its next call; it starts no turn (1.7.0). */
  text: string;
}

/** `session.notice` result. */
export interface SessionNoticeResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.paths` params. Where the session's files go (1.72.0, capability sessionPaths): results (reports, exports) in resultsDir, downloads in downloadsDir, throwaway files in scratchDir. resultsDir is the workdir unless session.create had noProject true. */
export interface SessionPathsParams {
  /** Target session. */
  sessionId: string;
}

/** `session.paths` result. */
export interface SessionPathsResult {
  /** Where downloaded files go: <resultsDir>/.snowpea-downloads, made when used with a .gitignore of '*' (a dot-folder the project's tools and globs skip). */
  downloadsDir: string;
  /** False when session.create had noProject true. */
  hasProject: boolean;
  /** Where reports, documents, exports and other results go: the workdir with a project, else <workspaceDir>/artifacts. */
  resultsDir: string;
  /** Throwaway files only: <workspaceDir>/tmp. */
  scratchDir?: string | null;
  /** The session's workdir, absolute. */
  workdir: string;
  /** The session workspace (tmp/, artifacts/). */
  workspaceDir?: string | null;
}

/** `session.pin` params. Pin or unpin a conversation (1.47.0). */
export interface SessionPinParams {
  /** Conversation to flag. */
  sessionId: string;
  /** session.archive only: stop a running turn first instead of refusing. */
  stop?: boolean;
  /** True to pin (or archive), false to undo. */
  value: boolean;
}

/** `session.pin` result. */
export interface SessionPinResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.prompt` params. Send user text to a session and start a turn. Events: turn.started {turnId, prompt, queued}, then message.user {text, attachments, refs, steered: false}, then the model's output. message.user.text is what the user typed; a page attachment is listed as {kind: page, name, url, title} and only the model sees the rendered page. A steered prompt emits message.user {steered: true} + turn.dequeued {reason: steered}; a queued one emits turn.queued first. */
export interface SessionPromptParams {
  /** Files or images to include. */
  attachments?: ({
    /** Base64 (or data-URI) content, for a pasted image. */
    data?: string | null;
    /** Attachment flavour. */
    kind?: "file" | "image" | "text" | "page";
    /** Media type when known. */
    mimeType?: string | null;
    /** Display name; defaults to the file's basename. */
    name?: string | null;
    /** Absolute path, for 'file' and 'image'. */
    path?: string | null;
    /** Text the user selected on the page, for 'page'. */
    selection?: string | null;
    /** Byte size the client measured. */
    size?: number | null;
    /** Page text or accessibility snapshot, for 'page'. */
    snapshot?: string | null;
    /** Inline content, for 'text'. */
    text?: string | null;
    /** Page title, for 'page'. */
    title?: string | null;
    /** Page address, for 'page'. */
    url?: string | null;
  })[] | null;
  /** Session to prompt. */
  sessionId: string;
  /** User text; a leading '/' is parsed as a slash command. */
  text: string;
  /** If a turn is running: 'queue' waits for it, 'steer' folds this prompt into it at the next tool round. Default: the agent.busy setting (1.7.0). */
  whenBusy?: "queue" | "steer" | null;
}

/** `session.prompt` result. */
export interface SessionPromptResult {
  /** 1.55.0: true when the slash command ran beside the running turn (an instant command); absent otherwise. */
  besideTurn?: boolean | null;
  /** Id of the started turn; turn.done carries it back. Since 1.55.0, for an instant slash command sent while a turn runs, the command's id ('c-…'): no turn starts and command.result carries it back instead (besideTurn true). */
  turnId: string;
}

/** `session.rename` params. Set a session's title. */
export interface SessionRenameParams {
  /** Session to rename. */
  sessionId: string;
  /** New title; empty clears it (1.7.0). */
  title: string;
}

/** `session.rename` result. */
export interface SessionRenameResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.resume` params. Replay the events a disconnected client missed. */
export interface SessionResumeParams {
  /** Replay only events with a greater seq. */
  afterSeq?: number | null;
  /** Capability resumeCoalesce: each run of consecutive message.delta (or message.reasoning) events of one finished turn and step is replayed as one event of that kind whose text is the run's text joined (reasoning keeps the run's last chars) and whose seq and ts are the run's last. The running turn's events are replayed as stored. A long session's replay shrinks from hundreds of thousands of events to a few thousand. */
  coalesce?: boolean;
  /** Capability resumeLimit: replay only the newest this many events after afterSeq (counted after coalesce). The result's more is true when older ones were left out; read them with session.events {beforeSeq: the result's firstSeq} (capability eventsBefore). Omitted replays every event after afterSeq. */
  limit?: number | null;
  /** The client's UI language as a BCP 47 tag (1.7.0), as on session.create. Kept in memory only, so a client re-sends it after a daemon restart; omitted leaves the session's current locale. */
  locale?: string | null;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Session to resume. */
  sessionId: string;
}

/** `session.resume` result. */
export interface SessionResumeResult {
  /** Plan-then-auto as restored with the mode (1.32.0). */
  autoAfterPlan?: boolean;
  /** Whether delegation mode is in force: the session pin, else the default. */
  delegation?: boolean;
  /** The effort in force (1.29.0): the pin, or what the settings give, clamped to what the model offers; null when the model has no effort setting or the session is closed. 'effort' stays the session's own pin. */
  effectiveEffort?: "low" | "medium" | "high" | "max" | null;
  /** Reasoning effort pinned on the session. */
  effort?: string | null;
  /** Rule that decided effectiveEffort (1.29.0). */
  effortSource?: "session" | "model" | "vendor" | "default" | null;
  /** Tiers the session's model offers; [] means none (1.29.0). */
  efforts?: ("low" | "medium" | "high" | "max")[] | null;
  /** Missed events in seq order. */
  events?: ({
    /** Event kind; see sessionEventKinds in the schema dump. */
    kind: string;
    /** Kind-specific body. */
    payload?: Record<string, unknown>;
    /** Monotonic per-session sequence number; resume replays after it. */
    seq: number;
    /** Session the event belongs to. */
    sessionId: string;
    /** Model call within the turn, from 1 (1.44.0); 0 before the turn's first call, null outside a turn and before 1.44. */
    step?: number | null;
    /** UTC ISO-8601 timestamp. */
    ts: string;
    /** Turn the event happened in (1.44.0); null outside a turn and before 1.44. */
    turnId?: string | null;
  })[];
  /** Capability resumeLimit: the lowest stored seq the replay covers (a coalesced event covers the seqs of the run it folds); null when nothing was replayed. Older events are those with afterSeq < seq < firstSeq. */
  firstSeq?: number | null;
  /** The session's permission mode as restored, so a surface that resumes adopts it instead of keeping the mode it launched with. */
  mode?: "plan" | "accept" | "auto" | null;
  /** Model id in use. */
  model?: string | null;
  /** Capability resumeLimit: true when limit left out events after afterSeq that are older than the ones replayed; always false without limit. */
  more?: boolean;
  /** Who owns the session's approvals after this resume (1.26.0). */
  origin?: {
    /** The client's stable id from hello — only when it is the caller's own (mine); other clients' ids are not handed out. */
    clientId?: string | null;
    /** 'browser', 'ide', 'tui', ... as the client said in hello. */
    clientKind?: string | null;
    /** False once that connection has closed. */
    live: boolean;
    /** True when the caller is that connection, or has the same clientId. */
    mine?: boolean;
  } | null;
  /** Chat provider vendor in use. */
  provider?: string | null;
  /** Session that was resumed. */
  sessionId: string;
}

/** `session.setActive` params. Mark the session the user is looking at as the active one: a messenger with gateway.<platform>.shareActive posts its questions and approvals to the owner's chat. session.prompt and session.steer from a client do the same. Subagent and scheduled sessions are refused with 'invalid_params'. */
export interface SessionSetActiveParams {
  /** Target session. */
  sessionId: string;
}

/** `session.setActive` result. */
export interface SessionSetActiveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `session.setAgent` params. Run a session as an agent definition, or as none (addendum 17). Only the session's origin connection, a browser session's hostToolsFrom host, or a non-browser surface (for a session it originated or that is not a browser session) may call it; others get 'unauthorized'. */
export interface SessionSetAgentParams {
  /** Agent definition to run as from the next model call: its prompt (persona layer), tools allowlist ('*' = all) and max_tool_rounds. null clears it. */
  agent?: string | null;
  /** Guard the running turn (1.24.0): from now on every call that is not a read (read-only web tools included) and every mcp__ call is asked with forceAsk semantics — plan still denies; no mode, allowlist or cached answer allows it; approval.ask answers come back as 'once'. It covers sessions delegated from this one (also ones started later), a steer, and turns the agent queues for itself, and ends when the person's own next prompt starts a turn. No turn running: no effect. */
  guardTurn?: boolean;
  /** Session to switch. */
  sessionId: string;
}

/** `session.setAgent` result. */
export interface SessionSetAgentResult {
  /** Agent now in force. */
  agent?: string | null;
  /** True when a running turn is now guarded (guardTurn). */
  guarded?: boolean;
  /** The session. */
  sessionId: string;
}

/** `session.setBrowserProvider` params. Per-session opt-in to core's own browser; never global (addendum 9). */
export interface SessionSetBrowserProviderParams {
  /** 'host': only the Snowpea browser (the default for browser sessions; with no browser attached, browser tools fail with host_unavailable). 'local': the user explicitly allows core's own browser for this session only. */
  provider: "host" | "local";
  /** Session whose browser tools to point (addendum 9). */
  sessionId: string;
}

/** `session.setBrowserProvider` result. */
export interface SessionSetBrowserProviderResult {
  /** What it uses now. */
  browserProvider: "host" | "local";
  /** The session. */
  sessionId: string;
}

/** `session.setEffort` params. Pin how hard a session's model may think, or clear the pin. */
export interface SessionSetEffortParams {
  /** One of 'low', 'medium', 'high', 'max'. Null clears the pin and lets agent.effortBy / agent.effort decide again. */
  effort?: "low" | "medium" | "high" | "max" | null;
  /** Session to pin. */
  sessionId: string;
}

/** `session.setEffort` result. */
export interface SessionSetEffortResult {
  /** Effective reasoning effort after the change, clamped to what the model offers; null when the model has no effort setting. */
  effort?: "low" | "medium" | "high" | "max" | null;
  /** Rule that decided it: the session pin, a model or vendor rule, or the default. */
  effortSource: "session" | "model" | "vendor" | "default";
  /** Tiers the session's model offers; [] means it has no effort setting. */
  efforts?: ("low" | "medium" | "high" | "max")[] | null;
  /** The session's own pin; null when it follows the settings. */
  pinned?: "low" | "medium" | "high" | "max" | null;
  /** Session that was pinned. */
  sessionId: string;
}

/** `session.setMode` params. Switch a session between plan, accept and auto. */
export interface SessionSetModeParams {
  /** A browser (0.3.0+) sets 'person' when a click raised the mode (1.54.0). */
  actor?: "person" | null;
  /** With mode 'plan' (1.32.0): true keeps planning but answers every approval 'allow' (a deny stays a deny), and set_mode then offers auto first; false clears it. Omitted keeps it while staying in plan and clears it when plan mode is entered afresh. Any other mode always clears it. */
  autoAfterPlan?: boolean | null;
  /** New permission mode. Raising it (plan < accept < auto) needs a person (1.54.0, security review 4 H2): a local person, a remote web login, or a browser for a session it hosts (or opened) with actor 'person'; never a connector. Else jarvis_person_only with details.reason 'mode_raise'. Lowering is free. */
  mode: "plan" | "accept" | "auto";
  /** Session to change. */
  sessionId: string;
}

/** `session.setMode` result. */
export interface SessionSetModeResult {
  /** Whether plan-then-auto is now in force (1.32.0). */
  autoAfterPlan?: boolean;
  /** Mode now in effect. */
  mode: "plan" | "accept" | "auto";
}

/** `session.setModel` params. Pin a session to a model profile, or clear the pin. */
export interface SessionSetModelParams {
  /** A models.profiles id, a 'vendor:model' pair, or a bare vendor name. Null or 'inherit' clears the pin and lets the configured routing decide. */
  model?: string | null;
  /** Session to pin. */
  sessionId: string;
}

/** `session.setModel` result. */
export interface SessionSetModelResult {
  /** Model id now in effect. */
  model?: string | null;
  /** False when the pin was cleared. */
  pinned?: boolean;
  /** Vendor now in effect. */
  provider?: string | null;
}

/** `session.steer` params. Inject a user message into a running turn at its next tool round; never a slash command (steer_slash_command, 1.50.0). */
export interface SessionSteerParams {
  /** Session with a running turn. */
  sessionId: string;
  /** User message injected at the running turn's next tool-round boundary; with no turn running it starts one like session.prompt (1.6.0). Text that starts with '/' once trimmed is refused with steer_slash_command (1.50.0). */
  text: string;
}

/** `session.steer` result. */
export interface SessionSteerResult {
  /** True when accepted. */
  ok?: boolean;
  /** True when no turn was running and a new one started. */
  started?: boolean;
}

/** `session.toolContent` params. A host tool result's content blocks with image bytes; results with images are kept on disk. */
export interface SessionToolContentParams {
  /** tool.result callId whose content to fetch. */
  callId: string;
  /** Session the tool ran in. */
  sessionId: string;
}

/** `session.toolContent` result. */
export interface SessionToolContentResult {
  /** The call. */
  callId: string;
  /** The content blocks, images with their bytes. */
  content?: ({
    /** In a tool.result event, an image is sent as a reference instead of its bytes; fetch them with session.toolContent (1.7.0). */
    contentRef?: string | null;
    /** Base64 bytes, for 'image'. */
    data?: string | null;
    /** For 'image' (1.37.0): a picture taken only to look at (a screenshot). The model sees it in the next request; after that it stays in the conversation as a one-line text stub, so the requests after it share a prefix and a long session does not carry old pictures. */
    ephemeral?: boolean | null;
    /** e.g. image/png, for 'image'. */
    mediaType?: string | null;
    /** Text, for 'text'. */
    text?: string | null;
    /** Block kind. */
    type: "text" | "image";
  })[];
}

/** `session.trajectory` params. The session's event log as turn-aware rows: turns, model calls with timing and usage, tool calls with results, delegations, compactions (1.45.0, capability 'trajectory'). */
export interface SessionTrajectoryParams {
  /** Only rows that started or finished after this seq; pass the last lastSeq to get what changed. Rows are keyed by seq: replace a row you have with a newer one. */
  afterSeq?: number;
  /** At most this many rows, the newest first kept. */
  limit?: number;
  /** Session to read (open or closed). */
  sessionId: string;
}

/** `session.trajectory` result. */
export interface SessionTrajectoryResult {
  /** Highest event seq folded; the next afterSeq. */
  lastSeq?: number;
  /** True when older rows were left out by limit. */
  more?: boolean;
  /** Rows in seq order. */
  rows?: ({
    /** Kind-specific facts: message — outcome, ttftMs, decodeMs, totalMs, inputTokens, cachedInputTokens, outputTokens, reasoningChars, toolCalls; tool — name, callId, paths; subagent — agentId, childSessionId, reason, rounds; turn — initiator, reason, outcome; compacted — before, after, summaryChars, auto, kept; user — steered, and origin {kind, surface} from message.user (1.53.0). Since 1.51.0 every context, system and compacted row has data.kind, a stable slug, plus that row's values: summary (chars); continued (hookKind, count, limit); host_note (chars); forked (fromSessionId, atTurnId); error (code); provider_retry (attempt, max — null for unreachable, reason, delaySec, waitLeftSec, error); model_changed (provider, model); mode_changed (mode); goal (goalId, phase, round, maxRounds, blockedCode, cleared); compaction (before, after, summaryChars, auto, kept). Titles stay for older clients. */
    data?: Record<string, unknown> | null;
    /** Event that finished it (result, done). */
    endSeq?: number | null;
    /** When it finished. */
    endTs?: string | null;
    /** What the row is. */
    kind: "turn" | "user" | "message" | "tool" | "subagent" | "compacted" | "context" | "system";
    /** Whether it succeeded, once finished. */
    ok?: boolean | null;
    /** Event the row comes from; the key to merge updates by. */
    seq: number;
    /** Model call within the turn. */
    step?: number | null;
    /** Text or result preview. */
    text?: string | null;
    /** One line for the row. */
    title?: string;
    /** When it started. */
    ts: string;
    /** Turn it belongs to. */
    turnId?: string | null;
  })[];
}

/** `settings.acceptDiskChange` params. 1.55.0 (security review 7): a LOCAL person accepts or discards the security, jarvis and web.remote settings that were edited in settings.json on disk while the daemon ran (settings.changed {waitingKeys}). */
export interface SettingsAcceptDiskChangeParams {
  /** true: apply what settings.json on disk says for the waiting sections; false: keep what the daemon holds and write it back to settings.json. */
  accept?: boolean;
}

/** `settings.acceptDiskChange` result. */
export interface SettingsAcceptDiskChangeResult {
  /** Waiting sections now taken from disk. */
  applied?: string[];
  /** Waiting sections whose disk value was overwritten with the daemon's. */
  discarded?: string[];
}

/** `settings.get` params. Read global or project settings, with secrets masked. */
export interface SettingsGetParams {
  /** "global" reads $SNOWPEA_HOME/settings.json; "project" reads <workdir>/.snowpea/settings.json. */
  scope?: "global" | "project";
  /** Project root; required when scope is "project". */
  workdir?: string | null;
}

/** `settings.get` result. */
export interface SettingsGetResult {
  /** The effective settings document. Fields named api_key, token, refresh_token or password are masked as '***'. */
  settings: Record<string, unknown>;
}

/** `settings.set` params. Deep-merge a patch into global or project settings and persist it. */
export interface SettingsSetParams {
  /** Set to 'person' by a browser host (clientKind 'browser') only for a call its own Settings page made under a user gesture (1.53.0). Without it a browser host's settings.set may change only its runtime keys (browser.siteMemory, browser.agentsMdUpdate) and provider.configure / mcp.add|update|remove are refused (jarvis_person_only). Ignored for every other connection kind. */
  actor?: "person" | null;
  /** Fields to deep-merge into the existing settings. */
  patch: Record<string, unknown>;
  /** "global" writes $SNOWPEA_HOME/settings.json; "project" writes <workdir>/.snowpea/settings.json. */
  scope?: "global" | "project";
  /** Project root; required when scope is "project". snowpea's own home, a folder inside it, and a folder whose .snowpea directory is the home (with the default home: the user's home directory) are not projects (1.55.0): invalid_params with details {reason: 'snowpea_home', field: 'workdir', what: 'home'|'parent'}, for every caller and every method that writes a project's .snowpea files (settings.set, permission.allowlist.add, skill.create|write|learn, team.guide.set|delete, project.trust.set); session.create, job.schedule, external.create and a project-scope mcp.add|update|remove refuse the home and folders inside it. A remote web login writes only defaultMode, agents.* and models.* in the project scope. */
  workdir?: string | null;
}

/** `settings.set` result. */
export interface SettingsSetResult {
  /** The effective settings document. Fields named api_key, token, refresh_token or password are masked as '***'. */
  settings: Record<string, unknown>;
}

/** `setup.applyDefaults` params. Apply the profile's defaults for everything optional; idempotent. */
export interface SetupApplyDefaultsParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Which defaults to apply. */
  profile?: "default" | "browser";
}

/** `setup.applyDefaults` result. */
export interface SetupApplyDefaultsResult {
  /** Setting keys this call filled in because they were unset (absent or null). */
  applied?: string[];
  /** Profile keys left alone because settings.json already holds a value. */
  skipped?: string[];
  /** setup.status after applying. */
  status: {
    /** Vendors with credentials or a local endpoint. */
    configuredProviders?: string[];
    /** True when this home already has a configured provider from an earlier setup. */
    existingInstall?: boolean;
    /** Items with a usable default. */
    optional?: ({
      /** For optional items: true when the value is the default. */
      defaultApplied?: boolean | null;
      /** True when the item is satisfied. */
      done: boolean;
      /** Stable item id, e.g. 'provider', 'search', 'memory'. */
      id: string;
      /** What the item is, for the wizard. */
      title: string;
    })[];
    /** Items that must be done before first use. */
    required?: ({
      /** For optional items: true when the value is the default. */
      defaultApplied?: boolean | null;
      /** True when the item is satisfied. */
      done: boolean;
      /** Stable item id, e.g. 'provider', 'search', 'memory'. */
      id: string;
      /** What the item is, for the wizard. */
      title: string;
    })[];
  };
}

/** `setup.catalog` params. The setup wizard's vendor, search, browser, tools and gateway catalogs. */
export type SetupCatalogParams = Record<string, unknown>;

/** `setup.catalog` result. */
export interface SetupCatalogResult {
  /** Browser-control providers. */
  browser?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
  /** Chat gateways (telegram, discord, slack), all off. */
  gateway?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
  /** Web-search providers, ddgs first. */
  search?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
  /** Speech-to-text choices; active reflects what is usable on this machine. */
  stt?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
  /** Tool categories and their default on/off state. */
  tools?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
  /** Text-to-speech choices; active reflects what is usable on this machine. */
  tts?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
  /** LLM vendors. */
  vendors?: ({
    /** False for items listed but not usable yet. */
    active?: boolean;
    /** Whether this is the screen's default pick. */
    default?: boolean;
    /** Model this vendor row would start a session with, resolved from the account's own catalog or models.dev rather than read off the build's preset. Only the vendor list sets it; empty elsewhere and on a self-hosted server, whose model is whatever was loaded into it. */
    defaultModel?: string;
    /** Where defaultModel came from: 'from your account', 'from models.dev' or 'built-in default'. Shown beside the id so a fallback never passes for the account's own answer. */
    defaultModelSource?: string;
    /** One-line description. */
    description?: string;
    /** Stable id, e.g. a vendor or provider name. */
    id: string;
    /** A command the user runs themselves, e.g. 'sudo apt install espeak-ng'. Set for a system package the daemon will not install, and as a fallback beside an Install button. */
    installHint?: string | null;
    /** True when audio.install can obtain this row without root, so a surface may draw an Install button next to it. Only the voice rows set it. */
    installable?: boolean;
    /** "no key", "key optional", "key required" or "self-hosted". */
    key: string;
    /** Display label. */
    label: string;
    /** True for the one row a screen should lead with and pre-select when nothing is configured yet. At most one row per list sets it. */
    recommended?: boolean;
    /** Display tags, e.g. ('free · no key', 'active'). */
    tags?: string[];
    /** "free", "paid" or "subscription". */
    tier: string;
  })[];
}

/** `setup.status` params. What setup still needs; for the browser profile only a tested provider is required. */
export interface SetupStatusParams {
  /** Which setup flow is asking (1.6.0). */
  profile?: "default" | "browser";
}

/** `setup.status` result. */
export interface SetupStatusResult {
  /** Vendors with credentials or a local endpoint. */
  configuredProviders?: string[];
  /** True when this home already has a configured provider from an earlier setup. */
  existingInstall?: boolean;
  /** Items with a usable default. */
  optional?: ({
    /** For optional items: true when the value is the default. */
    defaultApplied?: boolean | null;
    /** True when the item is satisfied. */
    done: boolean;
    /** Stable item id, e.g. 'provider', 'search', 'memory'. */
    id: string;
    /** What the item is, for the wizard. */
    title: string;
  })[];
  /** Items that must be done before first use. */
  required?: ({
    /** For optional items: true when the value is the default. */
    defaultApplied?: boolean | null;
    /** True when the item is satisfied. */
    done: boolean;
    /** Stable item id, e.g. 'provider', 'search', 'memory'. */
    id: string;
    /** What the item is, for the wizard. */
    title: string;
  })[];
}

/** `site.delete` params. Site memory (1.9.0): delete one entry, or every entry of an origin, in one browser profile. Same callers as site.list. */
export interface SiteDeleteParams {
  /** One entry; omitted = all of them. */
  entryId?: string | null;
  /** The browser profile (its clientId). Required from a UI client; a browser client may only name its own. */
  hostToolsFrom?: string | null;
  /** Origin. */
  origin: string;
}

/** `site.delete` result. */
export interface SiteDeleteResult {
  /** Entries removed. */
  deleted: number;
}

/** `site.get` params. Site memory (1.9.0): the entries stored for an origin in the caller's browser profile; with path, only those whose urlPattern matches it, most specific first; with pageType, only that one. Stale entries are included, flagged. Browser host clients only; entries are untrusted page-derived data and core never puts them in a prompt. */
export interface SiteGetParams {
  /** Origin, e.g. 'https://www.example.com'. */
  origin: string;
  /** Only this page type. */
  pageType?: string | null;
  /** Path (and query) on the origin: only entries whose urlPattern matches. */
  path?: string | null;
  /** The session the call is made for (1.27.0); its siteMemory override from session.create applies. */
  sessionId?: string | null;
}

/** `site.get` result. */
export interface SiteGetResult {
  /** Most specific urlPattern first; stale entries included, flagged. */
  entries?: ({
    /** At most 30. */
    actions?: ({
      /** Frames from the page down to the element, outermost first (1.16.0). */
      frames?: ({
        /** The frame document's canonical http(s) origin. */
        origin: string;
        /** Its path pattern, no query; '*' = any chars. */
        path: string;
        /** The frame element in its parent: '#id', or iframe/frame[name|title|data-testid="…"]. */
        selector: string;
      })[] | null;
      /** What the action does to its element. */
      kind: "click" | "fill" | "select" | "toggle" | "submit";
      /** At most 6, in the order to try; at least one is not 'css'. */
      locators: ({
        /** Locator kind (1.9.0). Never XPath. */
        by: "role" | "label" | "text" | "placeholder" | "testid" | "css";
        /** With by 'role': the accessible name. */
        name?: string | null;
        /** With by 'role': the ARIA role. */
        role?: string | null;
        /** With every other kind: the label, text, placeholder, test id or CSS. */
        value?: string | null;
      })[];
      /** A login name or password input: locators only, never a value. */
      loginField?: boolean;
      /** How often site.markPart part action said miss (1.27.0). */
      missCount?: number;
      /** Action name, [a-z0-9-]{1,40}. */
      name: string;
      /** Its locators last found nothing (1.27.0): set by site.markPart part action stale, cleared by ok. The entry's own stale is separate. */
      stale?: boolean;
    })[];
    /** UTC ISO time of the first put. */
    createdAt: string;
    /** Core-assigned id. */
    entryId: string;
    /** 'stale' marks. */
    failureCount?: number;
    /** Structural hash of the page's AX skeleton, e.g. 'ax1:3f9a…'. */
    fingerprint?: string | null;
    /** At most 10. */
    flows?: ({
      /** After the last step: 'page' = a new page loads, 'update' = this one changes. */
      expect?: "page" | "update" | null;
      /** Flow name. */
      name: string;
      /** Replay counts; site.markPart keeps them (1.15.0). */
      stats?: {
        /** UTC ISO time of the last ok run. */
        lastRun?: string | null;
        missed?: number;
        ok?: number;
      } | null;
      /** At most 16: a string of 120 chars (shown, never replayed) or a typed step (1.15.0). */
      steps?: (string | {
        /** An action name of the same entry; required for fill, click and select. Never a login field for fill or select. */
        action?: string | null;
        /** What the step is for, one line. */
        intent?: string | null;
        /** fill | click | select | enter. */
        verb: "fill" | "click" | "select" | "enter";
      })[];
    })[];
    /** At most 20 of 80 chars. */
    landmarks?: string[];
    /** UTC ISO time of the last put or 'ok' mark. */
    lastVerified: string;
    /** Origin, e.g. 'https://www.example.com'. */
    origin: string;
    /** The pack's version, for a pack or shared entry (1.28.0). */
    packVersion?: string | null;
    /** Page type, [a-z0-9-]{1,40}, e.g. 'login'. */
    pageType: string;
    /** At most 10 of 160 chars. */
    pitfalls?: string[];
    /** At most 8 readers (1.15.0). */
    recipes?: ({
      /** 1 to 12. */
      fields: ({
        /** Read this attribute instead of the text (href, src, data-*…; never value). */
        attr?: string | null;
        /** [A-Za-z][A-Za-z0-9_]{0,23}, unique. */
        name: string;
        /** CSS relative to the item; '' = the item itself. */
        selector: string;
      })[];
      /** What it reads. */
      intent?: string | null;
      /** CSS of the repeated element. */
      item: string;
      /** [a-z0-9][a-z0-9-]{0,31}, unique in the entry. */
      name: string;
      /** Its last use found nothing. */
      stale?: boolean;
      /** Use counts. */
      stats?: {
        /** Days since 1970-01-01 (UTC) of the last success or save. */
        day?: number | null;
        hits?: number;
        misses?: number;
      } | null;
    })[];
    /** learned (site.put), or read-only from a signed plugin pack: pack (curated) or shared (opt-in maps through the same channel) (1.28.0). A pack entry's id starts with p_; site.mark/markPart count it for site.stats and change nothing; site.put for its pageType makes a learned entry, which wins. */
    source?: "learned" | "pack" | "shared";
    /** Marked stale and not replaced since. */
    stale?: boolean;
    /** 'ok' marks. Before 1.27.0 every put counted as one too. */
    successCount?: number;
    /** What the page is. */
    summary?: string;
    /** Path glob on the origin, starting with '/'; '*' = any segment chars. */
    urlPattern: string;
  })[];
}

/** `site.list` params. Site memory (1.9.0): one browser profile's remembered sites, by origin, for a settings UI. A browser client sees its own profile; any other owner client names one with hostToolsFrom. */
export interface SiteListParams {
  /** From the previous page. */
  cursor?: string | null;
  /** The browser profile (its clientId). Required from a UI client; a browser client may only name its own. */
  hostToolsFrom?: string | null;
  /** Most sites per page. */
  limit?: number;
  /** Only this origin. */
  origin?: string | null;
}

/** `site.list` result. */
export interface SiteListResult {
  /** Pass back for the next page. */
  cursor?: string | null;
  /** Sites, by origin. */
  sites?: ({
    /** Entries stored for it. */
    entries: number;
    /** Sum over its entries (1.9.0). */
    failureCount?: number;
    /** Latest lastVerified of its entries. */
    lastVerified: string;
    /** Origin. */
    origin: string;
    /** Entries site.get adds from signed packs, those no learned entry shadows (1.28.0). An origin known only from a pack is not listed. */
    packEntries?: number;
    /** Distinct page types of its entries, sorted (1.9.0). */
    pageTypes?: string[];
    /** Typed playbooks stored for the origin (1.38.0). */
    playbooks?: number;
    /** How many of them are stale. */
    stale: number;
    /** Sum over its entries (1.9.0). */
    successCount?: number;
  })[];
}

/** `site.mark` params. Site memory (1.9.0): 'ok' counts a success, sets lastVerified and clears stale; 'stale' counts a failure and flags the entry until the next put. Browser host clients only. */
export interface SiteMarkParams {
  /** For the UI and log only. */
  detail?: string | null;
  /** The entry. */
  entryId: string;
  /** Origin of the entry. */
  origin: string;
  /** 'ok' = verified use; 'stale' = it failed. */
  outcome: "ok" | "stale";
  /** The session the call is made for (1.27.0); its siteMemory override from session.create applies. */
  sessionId?: string | null;
}

/** `site.mark` result. */
export interface SiteMarkResult {
  /** The entry after the mark. */
  entry: {
    /** At most 30. */
    actions?: ({
      /** Frames from the page down to the element, outermost first (1.16.0). */
      frames?: ({
        /** The frame document's canonical http(s) origin. */
        origin: string;
        /** Its path pattern, no query; '*' = any chars. */
        path: string;
        /** The frame element in its parent: '#id', or iframe/frame[name|title|data-testid="…"]. */
        selector: string;
      })[] | null;
      /** What the action does to its element. */
      kind: "click" | "fill" | "select" | "toggle" | "submit";
      /** At most 6, in the order to try; at least one is not 'css'. */
      locators: ({
        /** Locator kind (1.9.0). Never XPath. */
        by: "role" | "label" | "text" | "placeholder" | "testid" | "css";
        /** With by 'role': the accessible name. */
        name?: string | null;
        /** With by 'role': the ARIA role. */
        role?: string | null;
        /** With every other kind: the label, text, placeholder, test id or CSS. */
        value?: string | null;
      })[];
      /** A login name or password input: locators only, never a value. */
      loginField?: boolean;
      /** How often site.markPart part action said miss (1.27.0). */
      missCount?: number;
      /** Action name, [a-z0-9-]{1,40}. */
      name: string;
      /** Its locators last found nothing (1.27.0): set by site.markPart part action stale, cleared by ok. The entry's own stale is separate. */
      stale?: boolean;
    })[];
    /** UTC ISO time of the first put. */
    createdAt: string;
    /** Core-assigned id. */
    entryId: string;
    /** 'stale' marks. */
    failureCount?: number;
    /** Structural hash of the page's AX skeleton, e.g. 'ax1:3f9a…'. */
    fingerprint?: string | null;
    /** At most 10. */
    flows?: ({
      /** After the last step: 'page' = a new page loads, 'update' = this one changes. */
      expect?: "page" | "update" | null;
      /** Flow name. */
      name: string;
      /** Replay counts; site.markPart keeps them (1.15.0). */
      stats?: {
        /** UTC ISO time of the last ok run. */
        lastRun?: string | null;
        missed?: number;
        ok?: number;
      } | null;
      /** At most 16: a string of 120 chars (shown, never replayed) or a typed step (1.15.0). */
      steps?: (string | {
        /** An action name of the same entry; required for fill, click and select. Never a login field for fill or select. */
        action?: string | null;
        /** What the step is for, one line. */
        intent?: string | null;
        /** fill | click | select | enter. */
        verb: "fill" | "click" | "select" | "enter";
      })[];
    })[];
    /** At most 20 of 80 chars. */
    landmarks?: string[];
    /** UTC ISO time of the last put or 'ok' mark. */
    lastVerified: string;
    /** Origin, e.g. 'https://www.example.com'. */
    origin: string;
    /** The pack's version, for a pack or shared entry (1.28.0). */
    packVersion?: string | null;
    /** Page type, [a-z0-9-]{1,40}, e.g. 'login'. */
    pageType: string;
    /** At most 10 of 160 chars. */
    pitfalls?: string[];
    /** At most 8 readers (1.15.0). */
    recipes?: ({
      /** 1 to 12. */
      fields: ({
        /** Read this attribute instead of the text (href, src, data-*…; never value). */
        attr?: string | null;
        /** [A-Za-z][A-Za-z0-9_]{0,23}, unique. */
        name: string;
        /** CSS relative to the item; '' = the item itself. */
        selector: string;
      })[];
      /** What it reads. */
      intent?: string | null;
      /** CSS of the repeated element. */
      item: string;
      /** [a-z0-9][a-z0-9-]{0,31}, unique in the entry. */
      name: string;
      /** Its last use found nothing. */
      stale?: boolean;
      /** Use counts. */
      stats?: {
        /** Days since 1970-01-01 (UTC) of the last success or save. */
        day?: number | null;
        hits?: number;
        misses?: number;
      } | null;
    })[];
    /** learned (site.put), or read-only from a signed plugin pack: pack (curated) or shared (opt-in maps through the same channel) (1.28.0). A pack entry's id starts with p_; site.mark/markPart count it for site.stats and change nothing; site.put for its pageType makes a learned entry, which wins. */
    source?: "learned" | "pack" | "shared";
    /** Marked stale and not replaced since. */
    stale?: boolean;
    /** 'ok' marks. Before 1.27.0 every put counted as one too. */
    successCount?: number;
    /** What the page is. */
    summary?: string;
    /** Path glob on the origin, starting with '/'; '*' = any segment chars. */
    urlPattern: string;
  };
}

/** `site.markPart` params. Site memory (1.15.0): count one use of a flow or recipe of an entry without a put. The entry's successCount, failureCount, stale and lastVerified are untouched, so this never counts as verification. 'not_found' for an unknown entry, flow or recipe. Browser host clients only. */
export interface SiteMarkPartParams {
  /** The entry. */
  entryId: string;
  /** The flow's, recipe's or action's name. */
  name: string;
  /** Origin of the entry. */
  origin: string;
  /** flow: ok (stats.ok+1, lastRun) | miss (stats.missed+1). recipe: ok (hits+1, day, not stale) | miss (misses+1) | stale (misses+1, stale). action: ok (not stale) | miss (missCount+1) | stale (stale). */
  outcome: "ok" | "miss" | "stale";
  /** Which list the part is in; "action" from 1.27.0. */
  part: "flow" | "recipe" | "action";
  /** The session the call is made for (1.27.0); its siteMemory override from session.create applies. */
  sessionId?: string | null;
}

/** `site.markPart` result. */
export interface SiteMarkPartResult {
  /** The entry after the count. */
  entry: {
    /** At most 30. */
    actions?: ({
      /** Frames from the page down to the element, outermost first (1.16.0). */
      frames?: ({
        /** The frame document's canonical http(s) origin. */
        origin: string;
        /** Its path pattern, no query; '*' = any chars. */
        path: string;
        /** The frame element in its parent: '#id', or iframe/frame[name|title|data-testid="…"]. */
        selector: string;
      })[] | null;
      /** What the action does to its element. */
      kind: "click" | "fill" | "select" | "toggle" | "submit";
      /** At most 6, in the order to try; at least one is not 'css'. */
      locators: ({
        /** Locator kind (1.9.0). Never XPath. */
        by: "role" | "label" | "text" | "placeholder" | "testid" | "css";
        /** With by 'role': the accessible name. */
        name?: string | null;
        /** With by 'role': the ARIA role. */
        role?: string | null;
        /** With every other kind: the label, text, placeholder, test id or CSS. */
        value?: string | null;
      })[];
      /** A login name or password input: locators only, never a value. */
      loginField?: boolean;
      /** How often site.markPart part action said miss (1.27.0). */
      missCount?: number;
      /** Action name, [a-z0-9-]{1,40}. */
      name: string;
      /** Its locators last found nothing (1.27.0): set by site.markPart part action stale, cleared by ok. The entry's own stale is separate. */
      stale?: boolean;
    })[];
    /** UTC ISO time of the first put. */
    createdAt: string;
    /** Core-assigned id. */
    entryId: string;
    /** 'stale' marks. */
    failureCount?: number;
    /** Structural hash of the page's AX skeleton, e.g. 'ax1:3f9a…'. */
    fingerprint?: string | null;
    /** At most 10. */
    flows?: ({
      /** After the last step: 'page' = a new page loads, 'update' = this one changes. */
      expect?: "page" | "update" | null;
      /** Flow name. */
      name: string;
      /** Replay counts; site.markPart keeps them (1.15.0). */
      stats?: {
        /** UTC ISO time of the last ok run. */
        lastRun?: string | null;
        missed?: number;
        ok?: number;
      } | null;
      /** At most 16: a string of 120 chars (shown, never replayed) or a typed step (1.15.0). */
      steps?: (string | {
        /** An action name of the same entry; required for fill, click and select. Never a login field for fill or select. */
        action?: string | null;
        /** What the step is for, one line. */
        intent?: string | null;
        /** fill | click | select | enter. */
        verb: "fill" | "click" | "select" | "enter";
      })[];
    })[];
    /** At most 20 of 80 chars. */
    landmarks?: string[];
    /** UTC ISO time of the last put or 'ok' mark. */
    lastVerified: string;
    /** Origin, e.g. 'https://www.example.com'. */
    origin: string;
    /** The pack's version, for a pack or shared entry (1.28.0). */
    packVersion?: string | null;
    /** Page type, [a-z0-9-]{1,40}, e.g. 'login'. */
    pageType: string;
    /** At most 10 of 160 chars. */
    pitfalls?: string[];
    /** At most 8 readers (1.15.0). */
    recipes?: ({
      /** 1 to 12. */
      fields: ({
        /** Read this attribute instead of the text (href, src, data-*…; never value). */
        attr?: string | null;
        /** [A-Za-z][A-Za-z0-9_]{0,23}, unique. */
        name: string;
        /** CSS relative to the item; '' = the item itself. */
        selector: string;
      })[];
      /** What it reads. */
      intent?: string | null;
      /** CSS of the repeated element. */
      item: string;
      /** [a-z0-9][a-z0-9-]{0,31}, unique in the entry. */
      name: string;
      /** Its last use found nothing. */
      stale?: boolean;
      /** Use counts. */
      stats?: {
        /** Days since 1970-01-01 (UTC) of the last success or save. */
        day?: number | null;
        hits?: number;
        misses?: number;
      } | null;
    })[];
    /** learned (site.put), or read-only from a signed plugin pack: pack (curated) or shared (opt-in maps through the same channel) (1.28.0). A pack entry's id starts with p_; site.mark/markPart count it for site.stats and change nothing; site.put for its pageType makes a learned entry, which wins. */
    source?: "learned" | "pack" | "shared";
    /** Marked stale and not replaced since. */
    stale?: boolean;
    /** 'ok' marks. Before 1.27.0 every put counted as one too. */
    successCount?: number;
    /** What the page is. */
    summary?: string;
    /** Path glob on the origin, starting with '/'; '*' = any segment chars. */
    urlPattern: string;
  };
}

/** `site.playbook.delete` params. Site playbooks (1.38.0): delete one playbook, or every playbook of an origin. site.delete of a whole origin removes them too. */
export interface SitePlaybookDeleteParams {
  /** The browser profile (its clientId). Required from a UI client. */
  hostToolsFrom?: string | null;
  origin: string;
  /** One playbook; omitted = all. */
  playbookId?: string | null;
}

/** `site.playbook.delete` result. */
export interface SitePlaybookDeleteResult {
  deleted: number;
}

/** `site.playbook.edit` params. Site playbooks (1.38.0): one edit the user makes in settings: rename, alwaysAsk, retire, unretire, restore (swap with the previous version), acknowledge, removeSegment, removePitfall. A browser client edits its own profile; any other owner client names one with hostToolsFrom. */
export interface SitePlaybookEditParams {
  /** The browser profile (its clientId). Required from a UI client. */
  hostToolsFrom?: string | null;
  /** removePitfall: its index. */
  index?: number | null;
  /** rename: the new name. */
  name?: string | null;
  op: "rename" | "alwaysAsk" | "retire" | "unretire" | "restore" | "acknowledge" | "removeSegment" | "removePitfall";
  origin: string;
  playbookId: string;
  /** removeSegment: the segment's name. */
  segment?: string | null;
  /** alwaysAsk: on or off. */
  value?: boolean | null;
}

/** `site.playbook.edit` result. */
export interface SitePlaybookEditResult {
  /** A stored playbook: the input, plus what core owns. */
  playbook: {
    acked?: boolean;
    alwaysAsk?: boolean;
    createdAt: string;
    /** What the task achieves. */
    goal: string;
    /** When not empty it replaces the stored rows; when empty they stay. */
    history?: ({
      /** YYYY-MM-DD (UTC). */
      day: string;
      /** Segments done. */
      done: number;
      result: "ok" | "partial" | "failed";
      rounds?: number | null;
      /** Segments in the playbook. */
      total: number;
    })[];
    /** pb_..., assigned by core. */
    id: string;
    /** Words that match a prompt to this playbook, each up to 60 characters. */
    intents?: string[];
    /** The host's MAC over the playbook; opaque. */
    mac?: string | null;
    /** Unique per origin. */
    name: string;
    origin: string;
    pitfalls?: ({
      contradicted?: number;
      /** YYYY-MM-DD. */
      lastVerified?: string | null;
      seen?: number;
      source?: "host" | "agent" | "user" | null;
      /** What goes wrong. No values. */
      text: string;
    })[];
    /** The version before the last structural change, one deep. */
    prev?: {
      /** The user acknowledged it. Left out, the stored value stays. */
      acked?: boolean | null;
      /** Left out, the stored value stays (the user may have set it). */
      alwaysAsk?: boolean | null;
      /** What the task achieves. */
      goal: string;
      /** When not empty it replaces the stored rows; when empty they stay. */
      history?: ({
        /** YYYY-MM-DD (UTC). */
        day: string;
        /** Segments done. */
        done: number;
        result: "ok" | "partial" | "failed";
        rounds?: number | null;
        /** Segments in the playbook. */
        total: number;
      })[];
      /** Words that match a prompt to this playbook, each up to 60 characters. */
      intents?: string[];
      /** The host's MAC over the playbook; opaque. */
      mac?: string | null;
      /** Unique per origin. */
      name: string;
      pitfalls?: ({
        contradicted?: number;
        /** YYYY-MM-DD. */
        lastVerified?: string | null;
        seen?: number;
        source?: "host" | "agent" | "user" | null;
        /** What goes wrong. No values. */
        text: string;
      })[];
      segments?: ({
        checks?: ({
          action?: string | null;
          /** E.g. "len(images)". */
          atLeast?: string | null;
          /** present, fieldEquals, editorContains, ... */
          kind: string;
          measure?: string[];
          slot?: string | null;
        })[];
        name: string;
        /** A path pattern, '/...'. */
        page?: string | null;
        steps?: ({
          /** An action of this origin's entries. A login field is refused. */
          action?: string | null;
          /** Stops for the user's confirmation first. */
          ask?: boolean;
          /** Publishes, sends or pays: always asks. A short word names what. */
          consequential?: boolean | string;
          /** The verb: goto, click, fill, choose, ... */
          do: string;
          /** E.g. replace. */
          mode?: string | null;
          /** Skipped when the step has no target. */
          optional?: boolean;
          /** A slot of this playbook. */
          slot?: string | null;
          /** For goto: a path on the origin, '/...'. */
          url?: string | null;
          /** E.g. an action. */
          via?: string | null;
        })[];
      })[];
      /** Skills this playbook covers. */
      skills?: string[];
      slots?: ({
        /** What the slot holds. */
        kind: "text" | "html" | "files" | "choice" | "date" | "lines";
        /** Slot name. */
        name: string;
        /** The task can run without it. */
        optional?: boolean;
      })[];
      /** Where the task begins: a path or a page type. */
      start?: string | null;
      state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
      /** YYYY-MM-DD. */
      verifiedAt?: string | null;
    } | null;
    segments?: ({
      checks?: ({
        action?: string | null;
        /** E.g. "len(images)". */
        atLeast?: string | null;
        /** present, fieldEquals, editorContains, ... */
        kind: string;
        measure?: string[];
        slot?: string | null;
      })[];
      name: string;
      /** A path pattern, '/...'. */
      page?: string | null;
      steps?: ({
        /** An action of this origin's entries. A login field is refused. */
        action?: string | null;
        /** Stops for the user's confirmation first. */
        ask?: boolean;
        /** Publishes, sends or pays: always asks. A short word names what. */
        consequential?: boolean | string;
        /** The verb: goto, click, fill, choose, ... */
        do: string;
        /** E.g. replace. */
        mode?: string | null;
        /** Skipped when the step has no target. */
        optional?: boolean;
        /** A slot of this playbook. */
        slot?: string | null;
        /** For goto: a path on the origin, '/...'. */
        url?: string | null;
        /** E.g. an action. */
        via?: string | null;
      })[];
    })[];
    /** Skills this playbook covers. */
    skills?: string[];
    slots?: ({
      /** What the slot holds. */
      kind: "text" | "html" | "files" | "choice" | "date" | "lines";
      /** Slot name. */
      name: string;
      /** The task can run without it. */
      optional?: boolean;
    })[];
    /** Where the task begins: a path or a page type. */
    start?: string | null;
    state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
    updatedAt: string;
    /** YYYY-MM-DD. */
    verifiedAt?: string | null;
    /** Counts up when slots or segments change. */
    version: number;
  };
}

/** `site.playbook.get` params. Site playbooks (1.38.0): the typed task procedures stored for an origin, by name. A browser client reads its own profile; any other owner client names one with hostToolsFrom. Untrusted page-derived data; core never puts it in a prompt. Capability sitePlaybooks. */
export interface SitePlaybookGetParams {
  /** The browser profile (its clientId). Required from a UI client. */
  hostToolsFrom?: string | null;
  /** Only this playbook. */
  name?: string | null;
  origin: string;
  /** The session the call is made for; its siteMemory override applies. */
  sessionId?: string | null;
}

/** `site.playbook.get` result. */
export interface SitePlaybookGetResult {
  playbooks?: ({
    acked?: boolean;
    alwaysAsk?: boolean;
    createdAt: string;
    /** What the task achieves. */
    goal: string;
    /** When not empty it replaces the stored rows; when empty they stay. */
    history?: ({
      /** YYYY-MM-DD (UTC). */
      day: string;
      /** Segments done. */
      done: number;
      result: "ok" | "partial" | "failed";
      rounds?: number | null;
      /** Segments in the playbook. */
      total: number;
    })[];
    /** pb_..., assigned by core. */
    id: string;
    /** Words that match a prompt to this playbook, each up to 60 characters. */
    intents?: string[];
    /** The host's MAC over the playbook; opaque. */
    mac?: string | null;
    /** Unique per origin. */
    name: string;
    origin: string;
    pitfalls?: ({
      contradicted?: number;
      /** YYYY-MM-DD. */
      lastVerified?: string | null;
      seen?: number;
      source?: "host" | "agent" | "user" | null;
      /** What goes wrong. No values. */
      text: string;
    })[];
    /** The version before the last structural change, one deep. */
    prev?: {
      /** The user acknowledged it. Left out, the stored value stays. */
      acked?: boolean | null;
      /** Left out, the stored value stays (the user may have set it). */
      alwaysAsk?: boolean | null;
      /** What the task achieves. */
      goal: string;
      /** When not empty it replaces the stored rows; when empty they stay. */
      history?: ({
        /** YYYY-MM-DD (UTC). */
        day: string;
        /** Segments done. */
        done: number;
        result: "ok" | "partial" | "failed";
        rounds?: number | null;
        /** Segments in the playbook. */
        total: number;
      })[];
      /** Words that match a prompt to this playbook, each up to 60 characters. */
      intents?: string[];
      /** The host's MAC over the playbook; opaque. */
      mac?: string | null;
      /** Unique per origin. */
      name: string;
      pitfalls?: ({
        contradicted?: number;
        /** YYYY-MM-DD. */
        lastVerified?: string | null;
        seen?: number;
        source?: "host" | "agent" | "user" | null;
        /** What goes wrong. No values. */
        text: string;
      })[];
      segments?: ({
        checks?: ({
          action?: string | null;
          /** E.g. "len(images)". */
          atLeast?: string | null;
          /** present, fieldEquals, editorContains, ... */
          kind: string;
          measure?: string[];
          slot?: string | null;
        })[];
        name: string;
        /** A path pattern, '/...'. */
        page?: string | null;
        steps?: ({
          /** An action of this origin's entries. A login field is refused. */
          action?: string | null;
          /** Stops for the user's confirmation first. */
          ask?: boolean;
          /** Publishes, sends or pays: always asks. A short word names what. */
          consequential?: boolean | string;
          /** The verb: goto, click, fill, choose, ... */
          do: string;
          /** E.g. replace. */
          mode?: string | null;
          /** Skipped when the step has no target. */
          optional?: boolean;
          /** A slot of this playbook. */
          slot?: string | null;
          /** For goto: a path on the origin, '/...'. */
          url?: string | null;
          /** E.g. an action. */
          via?: string | null;
        })[];
      })[];
      /** Skills this playbook covers. */
      skills?: string[];
      slots?: ({
        /** What the slot holds. */
        kind: "text" | "html" | "files" | "choice" | "date" | "lines";
        /** Slot name. */
        name: string;
        /** The task can run without it. */
        optional?: boolean;
      })[];
      /** Where the task begins: a path or a page type. */
      start?: string | null;
      state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
      /** YYYY-MM-DD. */
      verifiedAt?: string | null;
    } | null;
    segments?: ({
      checks?: ({
        action?: string | null;
        /** E.g. "len(images)". */
        atLeast?: string | null;
        /** present, fieldEquals, editorContains, ... */
        kind: string;
        measure?: string[];
        slot?: string | null;
      })[];
      name: string;
      /** A path pattern, '/...'. */
      page?: string | null;
      steps?: ({
        /** An action of this origin's entries. A login field is refused. */
        action?: string | null;
        /** Stops for the user's confirmation first. */
        ask?: boolean;
        /** Publishes, sends or pays: always asks. A short word names what. */
        consequential?: boolean | string;
        /** The verb: goto, click, fill, choose, ... */
        do: string;
        /** E.g. replace. */
        mode?: string | null;
        /** Skipped when the step has no target. */
        optional?: boolean;
        /** A slot of this playbook. */
        slot?: string | null;
        /** For goto: a path on the origin, '/...'. */
        url?: string | null;
        /** E.g. an action. */
        via?: string | null;
      })[];
    })[];
    /** Skills this playbook covers. */
    skills?: string[];
    slots?: ({
      /** What the slot holds. */
      kind: "text" | "html" | "files" | "choice" | "date" | "lines";
      /** Slot name. */
      name: string;
      /** The task can run without it. */
      optional?: boolean;
    })[];
    /** Where the task begins: a path or a page type. */
    start?: string | null;
    state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
    updatedAt: string;
    /** YYYY-MM-DD. */
    verifiedAt?: string | null;
    /** Counts up when slots or segments change. */
    version: number;
  })[];
}

/** `site.playbook.mark` params. Site playbooks (1.38.0): append one run (day, result, segments done of total, rounds) to the history, keeping the last 10; an 'ok' run sets verifiedAt. Counts for site.stats. Browser host clients only. */
export interface SitePlaybookMarkParams {
  /** Segments done. */
  done: number;
  origin: string;
  outcome: "ok" | "partial" | "failed";
  playbookId: string;
  rounds?: number | null;
  sessionId?: string | null;
  /** Segments in the playbook. */
  total: number;
}

/** `site.playbook.mark` result. */
export interface SitePlaybookMarkResult {
  /** A stored playbook: the input, plus what core owns. */
  playbook: {
    acked?: boolean;
    alwaysAsk?: boolean;
    createdAt: string;
    /** What the task achieves. */
    goal: string;
    /** When not empty it replaces the stored rows; when empty they stay. */
    history?: ({
      /** YYYY-MM-DD (UTC). */
      day: string;
      /** Segments done. */
      done: number;
      result: "ok" | "partial" | "failed";
      rounds?: number | null;
      /** Segments in the playbook. */
      total: number;
    })[];
    /** pb_..., assigned by core. */
    id: string;
    /** Words that match a prompt to this playbook, each up to 60 characters. */
    intents?: string[];
    /** The host's MAC over the playbook; opaque. */
    mac?: string | null;
    /** Unique per origin. */
    name: string;
    origin: string;
    pitfalls?: ({
      contradicted?: number;
      /** YYYY-MM-DD. */
      lastVerified?: string | null;
      seen?: number;
      source?: "host" | "agent" | "user" | null;
      /** What goes wrong. No values. */
      text: string;
    })[];
    /** The version before the last structural change, one deep. */
    prev?: {
      /** The user acknowledged it. Left out, the stored value stays. */
      acked?: boolean | null;
      /** Left out, the stored value stays (the user may have set it). */
      alwaysAsk?: boolean | null;
      /** What the task achieves. */
      goal: string;
      /** When not empty it replaces the stored rows; when empty they stay. */
      history?: ({
        /** YYYY-MM-DD (UTC). */
        day: string;
        /** Segments done. */
        done: number;
        result: "ok" | "partial" | "failed";
        rounds?: number | null;
        /** Segments in the playbook. */
        total: number;
      })[];
      /** Words that match a prompt to this playbook, each up to 60 characters. */
      intents?: string[];
      /** The host's MAC over the playbook; opaque. */
      mac?: string | null;
      /** Unique per origin. */
      name: string;
      pitfalls?: ({
        contradicted?: number;
        /** YYYY-MM-DD. */
        lastVerified?: string | null;
        seen?: number;
        source?: "host" | "agent" | "user" | null;
        /** What goes wrong. No values. */
        text: string;
      })[];
      segments?: ({
        checks?: ({
          action?: string | null;
          /** E.g. "len(images)". */
          atLeast?: string | null;
          /** present, fieldEquals, editorContains, ... */
          kind: string;
          measure?: string[];
          slot?: string | null;
        })[];
        name: string;
        /** A path pattern, '/...'. */
        page?: string | null;
        steps?: ({
          /** An action of this origin's entries. A login field is refused. */
          action?: string | null;
          /** Stops for the user's confirmation first. */
          ask?: boolean;
          /** Publishes, sends or pays: always asks. A short word names what. */
          consequential?: boolean | string;
          /** The verb: goto, click, fill, choose, ... */
          do: string;
          /** E.g. replace. */
          mode?: string | null;
          /** Skipped when the step has no target. */
          optional?: boolean;
          /** A slot of this playbook. */
          slot?: string | null;
          /** For goto: a path on the origin, '/...'. */
          url?: string | null;
          /** E.g. an action. */
          via?: string | null;
        })[];
      })[];
      /** Skills this playbook covers. */
      skills?: string[];
      slots?: ({
        /** What the slot holds. */
        kind: "text" | "html" | "files" | "choice" | "date" | "lines";
        /** Slot name. */
        name: string;
        /** The task can run without it. */
        optional?: boolean;
      })[];
      /** Where the task begins: a path or a page type. */
      start?: string | null;
      state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
      /** YYYY-MM-DD. */
      verifiedAt?: string | null;
    } | null;
    segments?: ({
      checks?: ({
        action?: string | null;
        /** E.g. "len(images)". */
        atLeast?: string | null;
        /** present, fieldEquals, editorContains, ... */
        kind: string;
        measure?: string[];
        slot?: string | null;
      })[];
      name: string;
      /** A path pattern, '/...'. */
      page?: string | null;
      steps?: ({
        /** An action of this origin's entries. A login field is refused. */
        action?: string | null;
        /** Stops for the user's confirmation first. */
        ask?: boolean;
        /** Publishes, sends or pays: always asks. A short word names what. */
        consequential?: boolean | string;
        /** The verb: goto, click, fill, choose, ... */
        do: string;
        /** E.g. replace. */
        mode?: string | null;
        /** Skipped when the step has no target. */
        optional?: boolean;
        /** A slot of this playbook. */
        slot?: string | null;
        /** For goto: a path on the origin, '/...'. */
        url?: string | null;
        /** E.g. an action. */
        via?: string | null;
      })[];
    })[];
    /** Skills this playbook covers. */
    skills?: string[];
    slots?: ({
      /** What the slot holds. */
      kind: "text" | "html" | "files" | "choice" | "date" | "lines";
      /** Slot name. */
      name: string;
      /** The task can run without it. */
      optional?: boolean;
    })[];
    /** Where the task begins: a path or a page type. */
    start?: string | null;
    state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
    updatedAt: string;
    /** YYYY-MM-DD. */
    verifiedAt?: string | null;
    /** Counts up when slots or segments change. */
    version: number;
  };
}

/** `site.playbook.put` params. Site playbooks (1.38.0): upsert a playbook by (origin, name). Core refuses strings that look like personal data or credentials, a step that names a login field, a slot or a step the schema cannot express, and 16 KB per playbook or 10 per origin ('invalid_params' naming the field). Core owns id, version and prev: a change of slots or segments keeps the stored body one deep as prev and counts the version up. alwaysAsk, acked and an empty history keep their stored values. Browser host clients only. */
export interface SitePlaybookPutParams {
  origin: string;
  /** Upserted by (origin, name). */
  playbook: {
    /** The user acknowledged it. Left out, the stored value stays. */
    acked?: boolean | null;
    /** Left out, the stored value stays (the user may have set it). */
    alwaysAsk?: boolean | null;
    /** What the task achieves. */
    goal: string;
    /** When not empty it replaces the stored rows; when empty they stay. */
    history?: ({
      /** YYYY-MM-DD (UTC). */
      day: string;
      /** Segments done. */
      done: number;
      result: "ok" | "partial" | "failed";
      rounds?: number | null;
      /** Segments in the playbook. */
      total: number;
    })[];
    /** Words that match a prompt to this playbook, each up to 60 characters. */
    intents?: string[];
    /** The host's MAC over the playbook; opaque. */
    mac?: string | null;
    /** Unique per origin. */
    name: string;
    pitfalls?: ({
      contradicted?: number;
      /** YYYY-MM-DD. */
      lastVerified?: string | null;
      seen?: number;
      source?: "host" | "agent" | "user" | null;
      /** What goes wrong. No values. */
      text: string;
    })[];
    segments?: ({
      checks?: ({
        action?: string | null;
        /** E.g. "len(images)". */
        atLeast?: string | null;
        /** present, fieldEquals, editorContains, ... */
        kind: string;
        measure?: string[];
        slot?: string | null;
      })[];
      name: string;
      /** A path pattern, '/...'. */
      page?: string | null;
      steps?: ({
        /** An action of this origin's entries. A login field is refused. */
        action?: string | null;
        /** Stops for the user's confirmation first. */
        ask?: boolean;
        /** Publishes, sends or pays: always asks. A short word names what. */
        consequential?: boolean | string;
        /** The verb: goto, click, fill, choose, ... */
        do: string;
        /** E.g. replace. */
        mode?: string | null;
        /** Skipped when the step has no target. */
        optional?: boolean;
        /** A slot of this playbook. */
        slot?: string | null;
        /** For goto: a path on the origin, '/...'. */
        url?: string | null;
        /** E.g. an action. */
        via?: string | null;
      })[];
    })[];
    /** Skills this playbook covers. */
    skills?: string[];
    slots?: ({
      /** What the slot holds. */
      kind: "text" | "html" | "files" | "choice" | "date" | "lines";
      /** Slot name. */
      name: string;
      /** The task can run without it. */
      optional?: boolean;
    })[];
    /** Where the task begins: a path or a page type. */
    start?: string | null;
    state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
    /** YYYY-MM-DD. */
    verifiedAt?: string | null;
  };
  sessionId?: string | null;
}

/** `site.playbook.put` result. */
export interface SitePlaybookPutResult {
  created: boolean;
  /** As stored: id, version and prev are core's. */
  playbook: {
    acked?: boolean;
    alwaysAsk?: boolean;
    createdAt: string;
    /** What the task achieves. */
    goal: string;
    /** When not empty it replaces the stored rows; when empty they stay. */
    history?: ({
      /** YYYY-MM-DD (UTC). */
      day: string;
      /** Segments done. */
      done: number;
      result: "ok" | "partial" | "failed";
      rounds?: number | null;
      /** Segments in the playbook. */
      total: number;
    })[];
    /** pb_..., assigned by core. */
    id: string;
    /** Words that match a prompt to this playbook, each up to 60 characters. */
    intents?: string[];
    /** The host's MAC over the playbook; opaque. */
    mac?: string | null;
    /** Unique per origin. */
    name: string;
    origin: string;
    pitfalls?: ({
      contradicted?: number;
      /** YYYY-MM-DD. */
      lastVerified?: string | null;
      seen?: number;
      source?: "host" | "agent" | "user" | null;
      /** What goes wrong. No values. */
      text: string;
    })[];
    /** The version before the last structural change, one deep. */
    prev?: {
      /** The user acknowledged it. Left out, the stored value stays. */
      acked?: boolean | null;
      /** Left out, the stored value stays (the user may have set it). */
      alwaysAsk?: boolean | null;
      /** What the task achieves. */
      goal: string;
      /** When not empty it replaces the stored rows; when empty they stay. */
      history?: ({
        /** YYYY-MM-DD (UTC). */
        day: string;
        /** Segments done. */
        done: number;
        result: "ok" | "partial" | "failed";
        rounds?: number | null;
        /** Segments in the playbook. */
        total: number;
      })[];
      /** Words that match a prompt to this playbook, each up to 60 characters. */
      intents?: string[];
      /** The host's MAC over the playbook; opaque. */
      mac?: string | null;
      /** Unique per origin. */
      name: string;
      pitfalls?: ({
        contradicted?: number;
        /** YYYY-MM-DD. */
        lastVerified?: string | null;
        seen?: number;
        source?: "host" | "agent" | "user" | null;
        /** What goes wrong. No values. */
        text: string;
      })[];
      segments?: ({
        checks?: ({
          action?: string | null;
          /** E.g. "len(images)". */
          atLeast?: string | null;
          /** present, fieldEquals, editorContains, ... */
          kind: string;
          measure?: string[];
          slot?: string | null;
        })[];
        name: string;
        /** A path pattern, '/...'. */
        page?: string | null;
        steps?: ({
          /** An action of this origin's entries. A login field is refused. */
          action?: string | null;
          /** Stops for the user's confirmation first. */
          ask?: boolean;
          /** Publishes, sends or pays: always asks. A short word names what. */
          consequential?: boolean | string;
          /** The verb: goto, click, fill, choose, ... */
          do: string;
          /** E.g. replace. */
          mode?: string | null;
          /** Skipped when the step has no target. */
          optional?: boolean;
          /** A slot of this playbook. */
          slot?: string | null;
          /** For goto: a path on the origin, '/...'. */
          url?: string | null;
          /** E.g. an action. */
          via?: string | null;
        })[];
      })[];
      /** Skills this playbook covers. */
      skills?: string[];
      slots?: ({
        /** What the slot holds. */
        kind: "text" | "html" | "files" | "choice" | "date" | "lines";
        /** Slot name. */
        name: string;
        /** The task can run without it. */
        optional?: boolean;
      })[];
      /** Where the task begins: a path or a page type. */
      start?: string | null;
      state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
      /** YYYY-MM-DD. */
      verifiedAt?: string | null;
    } | null;
    segments?: ({
      checks?: ({
        action?: string | null;
        /** E.g. "len(images)". */
        atLeast?: string | null;
        /** present, fieldEquals, editorContains, ... */
        kind: string;
        measure?: string[];
        slot?: string | null;
      })[];
      name: string;
      /** A path pattern, '/...'. */
      page?: string | null;
      steps?: ({
        /** An action of this origin's entries. A login field is refused. */
        action?: string | null;
        /** Stops for the user's confirmation first. */
        ask?: boolean;
        /** Publishes, sends or pays: always asks. A short word names what. */
        consequential?: boolean | string;
        /** The verb: goto, click, fill, choose, ... */
        do: string;
        /** E.g. replace. */
        mode?: string | null;
        /** Skipped when the step has no target. */
        optional?: boolean;
        /** A slot of this playbook. */
        slot?: string | null;
        /** For goto: a path on the origin, '/...'. */
        url?: string | null;
        /** E.g. an action. */
        via?: string | null;
      })[];
    })[];
    /** Skills this playbook covers. */
    skills?: string[];
    slots?: ({
      /** What the slot holds. */
      kind: "text" | "html" | "files" | "choice" | "date" | "lines";
      /** Slot name. */
      name: string;
      /** The task can run without it. */
      optional?: boolean;
    })[];
    /** Where the task begins: a path or a page type. */
    start?: string | null;
    state?: "candidate" | "verified" | "trusted" | "healing" | "retired";
    updatedAt: string;
    /** YYYY-MM-DD. */
    verifiedAt?: string | null;
    /** Counts up when slots or segments change. */
    version: number;
  };
}

/** `site.put` params. Site memory (1.9.0): upsert an entry by (origin, pageType). Core checks the schema, refuses XPath, values on login fields and strings that look like personal data or credentials, and enforces 24 KB per entry (16 KB before 1.15.0) and 30 entries per origin ('invalid_params' naming the field); past 1,000 origins the least recently verified origin is dropped. A put clears stale and counts as a success. Browser host clients only. */
export interface SitePutParams {
  /** The entry; upserted by (origin, pageType). */
  entry: {
    /** At most 30. */
    actions?: ({
      /** Frames from the page down to the element, outermost first (1.16.0). */
      frames?: ({
        /** The frame document's canonical http(s) origin. */
        origin: string;
        /** Its path pattern, no query; '*' = any chars. */
        path: string;
        /** The frame element in its parent: '#id', or iframe/frame[name|title|data-testid="…"]. */
        selector: string;
      })[] | null;
      /** What the action does to its element. */
      kind: "click" | "fill" | "select" | "toggle" | "submit";
      /** At most 6, in the order to try; at least one is not 'css'. */
      locators: ({
        /** Locator kind (1.9.0). Never XPath. */
        by: "role" | "label" | "text" | "placeholder" | "testid" | "css";
        /** With by 'role': the accessible name. */
        name?: string | null;
        /** With by 'role': the ARIA role. */
        role?: string | null;
        /** With every other kind: the label, text, placeholder, test id or CSS. */
        value?: string | null;
      })[];
      /** A login name or password input: locators only, never a value. */
      loginField?: boolean;
      /** How often site.markPart part action said miss (1.27.0). */
      missCount?: number;
      /** Action name, [a-z0-9-]{1,40}. */
      name: string;
      /** Its locators last found nothing (1.27.0): set by site.markPart part action stale, cleared by ok. The entry's own stale is separate. */
      stale?: boolean;
    })[];
    /** Structural hash of the page's AX skeleton, e.g. 'ax1:3f9a…'. */
    fingerprint?: string | null;
    /** At most 10. */
    flows?: ({
      /** After the last step: 'page' = a new page loads, 'update' = this one changes. */
      expect?: "page" | "update" | null;
      /** Flow name. */
      name: string;
      /** Replay counts; site.markPart keeps them (1.15.0). */
      stats?: {
        /** UTC ISO time of the last ok run. */
        lastRun?: string | null;
        missed?: number;
        ok?: number;
      } | null;
      /** At most 16: a string of 120 chars (shown, never replayed) or a typed step (1.15.0). */
      steps?: (string | {
        /** An action name of the same entry; required for fill, click and select. Never a login field for fill or select. */
        action?: string | null;
        /** What the step is for, one line. */
        intent?: string | null;
        /** fill | click | select | enter. */
        verb: "fill" | "click" | "select" | "enter";
      })[];
    })[];
    /** At most 20 of 80 chars. */
    landmarks?: string[];
    /** UTC ISO time the host last verified it; default now. */
    lastVerified?: string | null;
    /** Page type, [a-z0-9-]{1,40}, e.g. 'login'. */
    pageType: string;
    /** At most 10 of 160 chars. */
    pitfalls?: string[];
    /** At most 8 readers (1.15.0). */
    recipes?: ({
      /** 1 to 12. */
      fields: ({
        /** Read this attribute instead of the text (href, src, data-*…; never value). */
        attr?: string | null;
        /** [A-Za-z][A-Za-z0-9_]{0,23}, unique. */
        name: string;
        /** CSS relative to the item; '' = the item itself. */
        selector: string;
      })[];
      /** What it reads. */
      intent?: string | null;
      /** CSS of the repeated element. */
      item: string;
      /** [a-z0-9][a-z0-9-]{0,31}, unique in the entry. */
      name: string;
      /** Its last use found nothing. */
      stale?: boolean;
      /** Use counts. */
      stats?: {
        /** Days since 1970-01-01 (UTC) of the last success or save. */
        day?: number | null;
        hits?: number;
        misses?: number;
      } | null;
    })[];
    /** What the page is. */
    summary?: string;
    /** Path glob on the origin, starting with '/'; '*' = any segment chars. */
    urlPattern: string;
  };
  /** Origin the entry belongs to. */
  origin: string;
  /** The session the call is made for (1.27.0); its siteMemory override from session.create applies. */
  sessionId?: string | null;
}

/** `site.put` result. */
export interface SitePutResult {
  /** True when no entry for (origin, pageType) existed. */
  created: boolean;
  /** The entry's id. */
  entryId: string;
}

/** `site.stats` params. Site memory (1.27.0): per-origin counts of the profile's site.put, site.mark and site.markPart calls over the last days. Browser clients only, for their own profile; nothing page-derived is in it. */
export interface SiteStatsParams {
  /** Days back, today included. */
  days?: number;
  /** Only this origin. */
  origin?: string | null;
}

/** `site.stats` result. */
export interface SiteStatsResult {
  /** Origins with any count in the window, by origin. */
  origins?: ({
    /** site.mark stale. */
    locateMiss?: number;
    /** site.mark ok. */
    locateOk?: number;
    /** Origin. */
    origin: string;
    /** site.playbook.mark partial or failed (1.38.0). */
    playbookMiss?: number;
    /** site.playbook.mark ok (1.38.0). */
    playbookOk?: number;
    /** site.playbook.put (1.38.0). */
    playbookPuts?: number;
    /** site.put. */
    puts?: number;
    /** site.markPart recipe miss or stale. */
    readMiss?: number;
    /** site.markPart recipe ok. */
    readOk?: number;
    /** site.markPart flow miss. */
    runMiss?: number;
    /** site.markPart flow ok. */
    runOk?: number;
    /** Marks that flagged an entry or recipe stale. */
    staleMarks?: number;
  })[];
}

/** `skill.create` params. Write a new SKILL.md, generated from a brief or supplied verbatim. */
export interface SkillCreateParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** A complete SKILL.md body. When given, it is validated and written directly — no model turn runs. */
  content?: string | null;
  /** Natural-language brief. Used only when 'content' is omitted: the daemon starts the same generating turn '/skill create' runs and answers with a turnId rather than waiting for it. */
  description?: string | null;
  /** Overwrite an existing SKILL.md at the target; without it an existing one answers skill_exists (1.33.0), in draft mode before any turn starts. */
  force?: boolean;
  /** Skill name; also its directory and the future /<name>. */
  name: string;
  /** Where to write the skill. */
  scope?: "project" | "global";
  /** Draft mode only ('content' omitted): run the generating turn on this existing session instead of creating a headless one. Must be rooted at 'workdir'; invalid_params otherwise. Ignored when 'content' is given. */
  sessionId?: string | null;
  /** Project directory the skill is written under (or read/create a session from). */
  workdir: string;
}

/** `skill.create` result. */
export interface SkillCreateResult {
  /** Skill name, once known. */
  name?: string | null;
  /** Where the SKILL.md was written. */
  path?: string | null;
  /** Set alongside turnId: the session the turn ran on — the caller's own 'sessionId', or a new headless one created for 'workdir'. */
  sessionId?: string | null;
  /** Set instead of name/path when generation was started as a turn. */
  turnId?: string | null;
}

/** `skill.install` params. Install a skill from a path, URL or registry. */
export interface SkillInstallParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Local plugin directory only: install it as a symlink instead of a copy, so edits are live after skill.reload (development). skill.remove drops the link and leaves the directory alone. */
  link?: boolean;
  /** Path, URL or registry name to install from. */
  source: string;
}

/** `skill.install` result. */
export interface SkillInstallResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `skill.learn` params. Turn a session's history into a SKILL.md, as /skill learn does, in the project or the user's skills (1.28.0). Answers when it is written and loaded. */
export interface SkillLearnParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Overwrite a SKILL.md already at the target; otherwise that is refused. */
  force?: boolean;
  /** Skill name; omit to let the model name it. */
  name?: string | null;
  /** "global" writes it to the user's skills under the snowpea home, so every later session loads it; "project" under the session workdir's .snowpea/skills. */
  scope?: "project" | "global";
  /** The session whose history becomes the skill. */
  sessionId: string;
}

/** `skill.learn` result. */
export interface SkillLearnResult {
  /** The skill's name, also its /<name> command. */
  name: string;
  /** Where the SKILL.md was written. */
  path: string;
}

/** `skill.list` params. List installed skills. */
export interface SkillListParams {
  /** List this project's skills, agents and commands beside the global, built-in and plugin ones (1.33.0). Omitted, the project rows are those of every project the daemon has loaded. */
  workdir?: string | null;
}

/** `skill.list` result. */
export interface SkillListResult {
  /** Installed skills. */
  skills?: ({
    /** Download count, when the source publishes one; 0 means unknown. */
    downloads?: number;
    /** False for an installed skill or command settings.skills.disabled names (1.34.0): kept out of the prompt index, the slash commands and auto-injection, but still readable and removable. */
    enabled?: boolean;
    /** The layout it was written for (1.52.0): snowpea, claude (Claude Code format) or codex (Codex format). */
    format?: "snowpea" | "claude" | "codex";
    /** Registry id; empty for local entries. */
    id?: string;
    /** What to pass to skill.install to get this entry. */
    installSpec?: string;
    /** True when present locally. */
    installed?: boolean;
    /** What kind of entry this is. */
    kind?: "skill" | "agent" | "command" | "plugin";
    /** Skill name. */
    name: string;
    /** What of a plugin does not work here (1.52.0), e.g. 'needs Codex apps' for a Codex plugin with app connectors (.app.json): its skills load, its apps do not. */
    note?: string;
    /** Average rating, when the source publishes one; 0 means unrated. */
    rating?: number;
    /** Where it came from: builtin, global, project, plugin:<name> for an installed entry; claude-global, claude-project or claude-plugin for one read from Claude Code; codex-global, codex-project or codex-plugin (1.52.0) for one read from Codex; or the marketplace that offered it. */
    source?: string;
    /** What the skill does. */
    summary?: string;
    /** A plugin's display name (Codex interface.displayName, 1.52.0); may be empty. */
    title?: string;
  })[];
}

/** `skill.read` params. Read a skill's SKILL.md. */
export interface SkillReadParams {
  /** Read an agent or a command instead of a skill (1.36.0): the file is agents/<name>.md or commands/<name>.md in the same places a skill's directory would be. Omitted or 'skill', the SKILL.md as before. */
  kind?: "skill" | "agent" | "command" | null;
  /** Skill to read. */
  name: string;
  /** Read this plugin's copy, by its manifest or directory name, when several plugins ship the same skill (1.33.0). Implies scope 'plugin'; any other scope with it is invalid_params. */
  plugin?: string | null;
  /** Look only in this scope (1.33.0); 'project' needs workdir. Omitted: the project (with a workdir), then global, then any other loaded skill. */
  scope?: "project" | "global" | "builtin" | "plugin" | null;
  /** Absolute project directory to resolve a project-scoped skill in; optional since 1.33.0, an empty string means none (never the daemon's directory) and a relative one is invalid_params. */
  workdir?: string | null;
}

/** `skill.read` result. */
export interface SkillReadResult {
  /** Its full text. */
  content: string;
  /** The layout it was written for (1.52.0): snowpea, claude (Claude Code format) or codex (Codex format). */
  format?: "snowpea" | "claude" | "codex";
  /** Where the SKILL.md was found. */
  path: string;
  /** True when skill.write cannot save this file (1.33.0): a built-in or plugin skill, or one under Claude Code's or (1.52.0) Codex's own directories. */
  readOnly?: boolean;
  /** 'project' or 'global', or (1.33.0) 'builtin' for a skill that ships with the engine and 'plugin' for one a plugin brings. */
  scope: "project" | "global" | "builtin" | "plugin";
}

/** `skill.reload` params. Reload skills from disk without restarting. */
export interface SkillReloadParams {
  /** 'person' when a browser host (clientKind 'browser', clientVersion 0.3.0 or later; capability 'browserActor') makes the call from its own Settings page under a user gesture. Required from such a browser on the marker methods (jarvis_person_only otherwise); accepted and ignored from every other connection. Any other value is invalid_params. */
  actor?: "person" | null;
}

/** `skill.reload` result. */
export interface SkillReloadResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `skill.remove` params. Delete a plugin, or a global or project skill, agent or command (1.33.0). */
export interface SkillRemoveParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Only this kind of entry (1.33.0): a skill directory, an agent or command .md file, or a plugin. */
  kind?: "skill" | "agent" | "command" | "plugin" | null;
  /** Entry to delete: a skill, agent or command name, or a plugin's directory or manifest name as skill.list shows it (1.33.0). */
  name: string;
  /** Look only here (1.33.0): 'plugin' ($SNOWPEA_HOME/plugins), 'global' ($SNOWPEA_HOME skills/, agents/, commands/) or 'project' (the workdir's .snowpea, then .claude). Omitted, the copy in effect goes: the project (with a workdir), then global, then plugins, so a skill wins over a plugin of the same name. Within a scope a skill, then an agent, then a command. */
  scope?: "project" | "global" | "plugin" | null;
  /** Absolute project directory; needed for scope 'project', and with no scope it puts the project's copies first (1.33.0). */
  workdir?: string | null;
}

/** `skill.remove` result. */
export interface SkillRemoveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `skill.search` params. Search available skills. */
export interface SkillSearchParams {
  /** Free-text query over skill names and summaries. */
  query: string;
}

/** `skill.search` result. */
export interface SkillSearchResult {
  /** Hubs the registry has deliberately switched off (not failures). Clients should mention them quietly, never as an outage. */
  notIncluded?: ({
    /** Human name of the hub, e.g. 'Hermes Hub'. */
    label: string;
    /** Why it is switched off on the registry. */
    reason?: string;
  })[];
  /** Matching skills. */
  skills?: ({
    /** Download count, when the source publishes one; 0 means unknown. */
    downloads?: number;
    /** False for an installed skill or command settings.skills.disabled names (1.34.0): kept out of the prompt index, the slash commands and auto-injection, but still readable and removable. */
    enabled?: boolean;
    /** The layout it was written for (1.52.0): snowpea, claude (Claude Code format) or codex (Codex format). */
    format?: "snowpea" | "claude" | "codex";
    /** Registry id; empty for local entries. */
    id?: string;
    /** What to pass to skill.install to get this entry. */
    installSpec?: string;
    /** True when present locally. */
    installed?: boolean;
    /** What kind of entry this is. */
    kind?: "skill" | "agent" | "command" | "plugin";
    /** Skill name. */
    name: string;
    /** What of a plugin does not work here (1.52.0), e.g. 'needs Codex apps' for a Codex plugin with app connectors (.app.json): its skills load, its apps do not. */
    note?: string;
    /** Average rating, when the source publishes one; 0 means unrated. */
    rating?: number;
    /** Where it came from: builtin, global, project, plugin:<name> for an installed entry; claude-global, claude-project or claude-plugin for one read from Claude Code; codex-global, codex-project or codex-plugin (1.52.0) for one read from Codex; or the marketplace that offered it. */
    source?: string;
    /** What the skill does. */
    summary?: string;
    /** A plugin's display name (Codex interface.displayName, 1.52.0); may be empty. */
    title?: string;
  })[];
  /** Sources that could not be reached, as '<source>: <reason>'. Empty skills with a non-empty list means offline, not no match. */
  unavailable?: string[];
}

/** `skill.write` params. Save a skill's SKILL.md verbatim; says where, and whether it is in effect. */
export interface SkillWriteParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** Full SKILL.md text to save. From a remote web login (1.55.0, also skill.create and skill.learn): only a global skill; the project scope is 'protected' (a control file, details.reason 'local_only'), a global agent or command, a name a built-in uses, and front matter with allowed-tools, autoInject, permission(s), hooks, model or tools are jarvis_person_only (details {reason: 'local_only', what: 'agent'|'command'|'builtin_name'|'front_matter', keys?}). */
  content: string;
  /** Write an agent or a command instead of a skill (1.36.0): the file is agents/<name>.md or commands/<name>.md in the same places a skill's directory would be. Omitted or 'skill', the SKILL.md as before. */
  kind?: "skill" | "agent" | "command" | null;
  /** Skill to write. */
  name: string;
  /** Where to write the skill. */
  scope?: "project" | "global";
  /** Project directory, when scope is 'project'; optional for 'global' (1.33.0), where it decides which project's skills may shadow the written copy (active). An empty string is no directory, never the daemon's; a relative one is refused. */
  workdir?: string | null;
}

/** `skill.write` result. */
export interface SkillWriteResult {
  /** Whether that copy is the one in effect (1.33.0): false when a project skill or a Claude Code global skill of the same name shadows it. */
  active: boolean;
  /** True when the file was written. */
  ok?: boolean;
  /** Where the SKILL.md was written (1.33.0). */
  path: string;
}

/** `storage.compact` params. Fold old streaming fragments and compact old subagent sessions (capability storageMaintenance); dryRun (the default) only reports. Open sessions are left alone; what a coalesced replay shows does not change. invalid_params when neither is asked for nor set in storage.*. A local person only. */
export interface StorageCompactParams {
  /** Only report what would be removed (the default). */
  dryRun?: boolean;
  /** Fold the streaming fragments of turns finished more than this many days ago into one event per run (what session.resume {coalesce} shows). Omitted: storage.fragmentRetentionDays; 0: not this time. */
  fragmentDays?: number | null;
  /** Fold and drop the provider history of subagent sessions closed more than this many days ago (their transcript stays). Omitted: storage.subagentCompactionDays; 0: not this time. */
  subagentDays?: number | null;
}

/** `storage.compact` result. */
export interface StorageCompactResult {
  /** Event payload bytes freed inside state.db (about; storage.vacuum gives them back to the disk). */
  bytesFreed?: number;
  /** True when nothing was changed. */
  dryRun: boolean;
  /** Events removed. */
  eventsRemoved?: number;
  /** Their bytes. */
  messageBytesFreed?: number;
  /** Provider-history rows removed. */
  messagesRemoved?: number;
  /** Runs of fragments folded. */
  runs?: number;
  /** How long it took. */
  seconds?: number;
  /** Up to 50 of the sessions changed. */
  sessionIds?: string[];
  /** Sessions changed (or that would be). */
  sessions?: number;
  /** Sessions left alone because they are open. */
  skippedLive?: number;
}

/** `storage.stats` params. state.db size, free pages, disk space and row counts, and the growth settings in force (capability storageMaintenance). A local person only. */
export type StorageStatsParams = Record<string, unknown>;

/** `storage.stats` result. */
export interface StorageStatsResult {
  /** Size of state.db on disk. */
  dbBytes: number;
  /** Free space on the disk that holds it. */
  diskFreeBytes?: number;
  /** Stored events. */
  events?: number;
  /** storage.fragmentRetentionDays in force (null: off). */
  fragmentRetentionDays?: number | null;
  /** Free pages inside state.db: what storage.vacuum would give back. */
  freeBytes?: number;
  /** Stored provider-history rows. */
  messages?: number;
  /** state.db's absolute path. */
  path: string;
  /** Stored sessions. */
  sessions?: number;
  /** storage.subagentCompactionDays in force (null: off). */
  subagentCompactionDays?: number | null;
  /** Of those, subagent sessions. */
  subagentSessions?: number;
  /** Size of its write-ahead log. */
  walBytes?: number;
}

/** `storage.vacuum` params. VACUUM state.db, giving its free pages back to the disk (capability storageMaintenance); dryRun (the default) only reports. session_busy while a turn runs; ran false with reason not_enough_disk without room for the copy. Every store call waits while it runs. A local person only. */
export interface StorageVacuumParams {
  /** Only report sizes and whether there is room (the default). */
  dryRun?: boolean;
}

/** `storage.vacuum` result. */
export interface StorageVacuumResult {
  /** state.db's size after. */
  afterBytes?: number | null;
  /** Disk space there is. */
  availableBytes?: number;
  /** state.db's size before. */
  dbBytes?: number;
  /** True when nothing was changed. */
  dryRun: boolean;
  /** Free pages inside it before. */
  freeBytes?: number;
  /** Disk space VACUUM needs. */
  neededBytes?: number;
  /** Whether VACUUM ran. */
  ran?: boolean;
  /** Why it did not run, when it was asked to. */
  reason?: "not_enough_disk" | null;
  /** How long it took. */
  seconds?: number | null;
  /** Its write-ahead log's size before. */
  walBytes?: number;
}

/** `system.checkUpdate` params. Report whether a newer snowpea release exists; cached for 24h. */
export interface SystemCheckUpdateParams {
  /** Ignore the 24h cache and ask the network right now. */
  force?: boolean;
}

/** `system.checkUpdate` result. */
export interface SystemCheckUpdateResult {
  /** True when latest is strictly newer than current. */
  available: boolean;
  /** True when this came from $SNOWPEA_HOME/update-check.json. */
  cached?: boolean;
  /** Where the answer came from: 'pypi' or 'git'. */
  channel: "git" | "pypi";
  /** UTC ISO-8601 timestamp of the answer. */
  checkedAt: string;
  /** Version of the running daemon (snowpea_core.__version__). */
  current: string;
  /** Why the check could not complete; available is false whenever it is set. */
  error?: string | null;
  /** Newest version found; equal to current when nothing is known. */
  latest: string;
  /** Human page for the release, when one exists. */
  releaseUrl?: string | null;
  /** What an installer would be handed to get 'latest'. */
  source: string;
}

/** `system.health` params. Liveness probe; answers as long as the daemon serves requests. */
export type SystemHealthParams = Record<string, unknown>;

/** `system.health` result. */
export interface SystemHealthResult {
  /** Always 'ok' when the daemon answers. */
  status?: "ok";
}

/** `system.hello` params. Authenticate a connection and agree on the protocol version. */
export interface SystemHelloParams {
  /** Id stable across restarts of this client install (1.6.0). Sessions a previous connection with the same clientId started re-bind to this one. */
  clientId?: string | null;
  /** What the client is, e.g. "tui", "desktop", "browser" (1.6.0). */
  clientKind?: string | null;
  /** Version string of the connecting client. */
  clientVersion: string;
  /** A connector-held client (1.40.0, capability 'holdSec'): once nothing but loaded, idle sessions is left, the daemon exits this many seconds after the last connection goes instead of after daemon.idleTimeoutSec. A running turn, job, gateway binding, named agent or keep-alive client still keeps it up. Clamped to 30..3600; a later hello from a tui/desktop/ide client without it restores the ordinary timeout. */
  holdSec?: number | null;
  /** M90 (P3): which browser instance a browser host is (§7.3). 'person' (the default when absent) is the person's own browser; 'jarvis' the headless instance core launched for Jarvis; 'agents' a per-session-key instance core launched for agents. A 'jarvis' or 'agents' claim is granted only with the launchNonce of a browser process core launched that still runs (and its client id), and only the role core recorded for it; otherwise the connection stays a person browser. Ignored for clients other than clientKind 'browser'. */
  hostRole?: "person" | "jarvis" | "agents" | null;
  /** Id of this run of the client (1.6.0). */
  instanceId?: string | null;
  /** Keep the daemon from its idle shutdown while this client is connected (1.6.0). */
  keepAlive?: boolean;
  /** M90 (P3): the nonce core put in SNOWPEA_LAUNCH_NONCE when it launched this browser process, echoed back with hostRole on every connect. Valid for that process's whole life (reconnects, host restarts, core restarts) and revoked when it stops. Never logged or returned. */
  launchNonce?: string | null;
  /** 1.65.0 (capability 'clientLocale'): the person's language as a BCP 47 tag, e.g. 'ko', 'ko-KR', 'ja', 'es-ES', 'zh-CN'. Clients should send it: validation problems and refusals (RPC error messages, details.problems, security.get problems) then come back in that language: 'en', 'ko', 'ja', 'es' or 'zh-CN', a regional tag falling back to its language, anything else to English. A method's own locale param still wins for that call. At most 35 characters of letters, digits, '-' and '_'; normalised ('ko_kr' -> 'ko-KR'). A value that is not a language tag is ignored, never refused. Machine codes (details.reason, problemItems[].reason/code) are never translated. */
  locale?: string | null;
  /** Protocol semver the client speaks; major must match. */
  protocolVersion: string;
  /** Shared secret read from $SNOWPEA_HOME/token or daemon.json. */
  token: string;
}

/** `system.hello` result. */
export interface SystemHelloResult {
  /** Feature flags this daemon supports. */
  capabilities?: string[];
  /** M90 (P3 review): to a browser host granted its role with launchNonce only: the nonce to send on its NEXT connect. Once that one is used, the previous one grants nothing (a nonce read by another process stops working). A host that ignores it keeps using its old nonce. Never logged. */
  launchNonceNext?: string | null;
  /** The machine this daemon runs on (1.40.0); absent from an older daemon. */
  machine?: {
    /** True when the daemon runs inside Docker (or another Linux container). */
    container: boolean;
    /** socket.gethostname() of the daemon's machine. */
    hostname: string;
    /** UUID made once and kept in <home>/machine-id (mode 0600): stable for one machine and one state home, not derived from hardware. */
    id: string;
    /** The daemon machine's OS. */
    os: "linux" | "darwin" | "windows";
  } | null;
  /** The models.categories slots this daemon routes by (1.33.0, capability 'modelCategories'); empty from an older daemon. */
  modelCategories?: ("fast" | "standard" | "deep" | "vision")[];
  /** Protocol semver the daemon speaks. */
  protocolVersion: string;
  /** Version of the running daemon. */
  serverVersion: string;
  /** 1.55.0, to a local person's connection only: as system.info settingsDegraded (settings.json sections that did not validate); show it when not empty. */
  settingsDegraded?: string[];
}

/** `system.info` params. Report the daemon's version, pid, port, start time and home. */
export type SystemInfoParams = Record<string, unknown>;

/** `system.info` result. */
export interface SystemInfoResult {
  /** M90 §16 (capability browserModule): the headless browser module core installed (snowpea install browser); null when none is. */
  browserModule?: {
    /** This core may launch it. */
    compatible: boolean;
    /** The installed module version. */
    version: string;
  } | null;
  /** Every authenticated connection, the caller included (1.26.0): an app that would restart a shared daemon checks that no other client is using it. */
  clients?: ({
    /** The caller's own stable id; null for the other clients. */
    clientId?: string | null;
    /** As the client said in hello. */
    clientKind?: string | null;
    /** As the client said in hello. */
    clientVersion?: string | null;
    /** True for the connection that asked. */
    you?: boolean;
  })[];
  /** Lifecycle counters: sessions, jobs, gateway_bindings, named_agents. */
  counters?: Record<string, number>;
  /** Resolved SNOWPEA_HOME directory. */
  home: string;
  /** Idle-shutdown status, omitted by older daemons. */
  lifecycle?: {
    /** Why the daemon will or will not exit. */
    reason?: string;
    /** Why the daemon is staying up, e.g. ['2 gateway bindings', '1 job']. */
    reasons?: string[];
    /** Seconds left before the idle shutdown, null while busy. */
    secondsUntilExit?: number | null;
    /** One line for humans: 'will exit in 120s' or 'will not exit: 1 job'. */
    summary?: string | null;
    /** True while the idle timer is running. */
    willExit?: boolean;
  } | null;
  /** Process id of the daemon. */
  pid: number;
  /** The daemon machine's sys.platform (darwin, linux, win32), for engine and permission guidance that depends on where the core runs. */
  platform?: string | null;
  /** TCP port the daemon is listening on (127.0.0.1 only). */
  port: number;
  /** Protocol semver the daemon speaks. */
  protocolVersion: string;
  /** True once system.update finished; the daemon runs the old code until restarted. */
  restartRequired?: boolean;
  /** 1.55.0: top-level sections of settings.json that did not validate when it was read and are NOT what the file says (empty: none). 'security' runs fail-closed (the last valid lists, or the default lists with unknownCode 'ask'); 'web' keeps remote access off; any other section is at its defaults. The file as it was is kept beside it as settings.json.invalid. '*': the whole file could not be read, and settings.set is refused (invalid_params, details.reason 'settings_unreadable') until it is fixed and reloaded. Show it and offer to fix the file. */
  settingsDegraded?: string[];
  /** UTC ISO-8601 timestamp of daemon start. */
  startedAt: string;
  /** Daemon version. */
  version: string;
}

/** `system.reloadSettings` params. Re-read settings.json and rebind the daemon's in-memory state. */
export interface SystemReloadSettingsParams {
  /** 'person' when a browser host (clientKind 'browser', clientVersion 0.3.0 or later; capability 'browserActor') makes the call from its own Settings page under a user gesture. Required from such a browser on the marker methods (jarvis_person_only otherwise); accepted and ignored from every other connection. Any other value is invalid_params. */
  actor?: "person" | null;
}

/** `system.reloadSettings` result. */
export interface SystemReloadSettingsResult {
  /** Top-level settings sections that changed, e.g. ['providers']. */
  changedKeys?: string[];
  /** True when settings.json differed from what the daemon held and the in-memory state was rebound; false when it was already current. */
  reloaded: boolean;
  /** 1.55.0 (security reviews 7 and 8): settings paths that can run programs or widen access ('security', 'jarvis', 'web.remote', 'allowlist', 'mcp.permissions', and every program, endpoint or daemon leaf of the settings table as a dotted path, e.g. 'mcp.servers.foo.command', 'providers.openai.base_url', 'audio.tts.command') whose value in settings.json on disk differs from what the daemon holds. A change that arrives by file edit while the daemon runs is NOT applied: it waits for a local person (settings.acceptDiskChange). */
  waitingKeys?: string[];
}

/** `system.restart` params. Shut the daemon down so the next launch runs the newly installed version. */
export type SystemRestartParams = Record<string, unknown>;

/** `system.restart` result. */
export interface SystemRestartResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `system.shutdown` params. Ask the daemon to shut down gracefully. */
export type SystemShutdownParams = Record<string, unknown>;

/** `system.shutdown` result. */
export interface SystemShutdownResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `system.update` params. Upgrade snowpea in a detached subprocess and report progress. */
export type SystemUpdateParams = Record<string, unknown>;

/** `system.update` result. */
export interface SystemUpdateResult {
  /** The command line that runs, or that has to be run by hand. */
  command: string;
  /** Why nothing was started; null on the happy path. */
  error?: string | null;
  /** Absolute path of the file the upgrade writes its output to. */
  log: string;
  /** True when the daemon stops and comes back by itself on the same port (Windows, uv-installed core): do not restart or spawn a core, wait for daemon.json to drop 'restarting' and name a healthy daemon (1.26.0). */
  selfRestart?: boolean;
  /** True when the upgrade subprocess was spawned. */
  started: boolean;
}

/** `team.guide.delete` params. Delete a team guide from the project or global home. As team.guide.set (1.55.0): a local person, or a browser with actor 'person'; not a remote web login. */
export interface TeamGuideDeleteParams {
  /** Which copy to delete. */
  scope: "project" | "global";
  /** Session whose workdir to use when workdir is omitted. */
  sessionId?: string | null;
  /** Team name, or 'default'. */
  team: string;
  /** Project directory. */
  workdir?: string | null;
}

/** `team.guide.delete` result. */
export interface TeamGuideDeleteResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `team.guide.get` params. Read a team guide for a project or session. */
export interface TeamGuideGetParams {
  /** Session whose workdir to use when workdir is omitted. */
  sessionId?: string | null;
  /** Team to read; omit to use the effective team for this session. */
  team?: string | null;
  /** Project directory. */
  workdir?: string | null;
}

/** `team.guide.get` result. */
export interface TeamGuideGetResult {
  /** Team name the guide lookup used. */
  effectiveTeam: string;
  /** The guide, if one exists. */
  guide?: {
    /** One-line summary from the guide frontmatter. */
    description?: string;
    /** Absolute path to the guide file. */
    path?: string | null;
    /** Persona and house rules from the guide body. */
    persona?: string;
    /** Routing rules from the guide. */
    routing?: ({
      /** Agent name to delegate to. */
      agent: string;
      /** False when the agent is unknown or outside the team roster. */
      known?: boolean;
      /** When to delegate to this agent. */
      when: string;
    })[];
    /** Where the guide was read from. */
    source: "project" | "global";
    /** Team name this guide applies to. */
    team: string;
  } | null;
}

/** `team.guide.list` params. List every team guide visible in a project. */
export interface TeamGuideListParams {
  /** Session whose workdir to use when workdir is omitted. */
  sessionId?: string | null;
  /** Project directory. */
  workdir?: string | null;
}

/** `team.guide.list` result. */
export interface TeamGuideListResult {
  /** Every visible guide. */
  guides?: ({
    /** One-line summary from the guide frontmatter. */
    description?: string;
    /** Absolute path to the guide file. */
    path?: string | null;
    /** Persona and house rules from the guide body. */
    persona?: string;
    /** Routing rules from the guide. */
    routing?: ({
      /** Agent name to delegate to. */
      agent: string;
      /** False when the agent is unknown or outside the team roster. */
      known?: boolean;
      /** When to delegate to this agent. */
      when: string;
    })[];
    /** Where the guide was read from. */
    source: "project" | "global";
    /** Team name this guide applies to. */
    team: string;
  })[];
}

/** `team.guide.set` params. Write a team guide to the project or global home. */
export interface TeamGuideSetParams {
  /** Browser marker (security review 3): see ActorParams. */
  actor?: "person" | null;
  /** One-line summary. */
  description?: string | null;
  /** Persona body to store. */
  persona: string;
  /** Routing rules to store. */
  routing?: ({
    /** Agent name to delegate to. */
    agent: string;
    /** When to delegate to this agent. */
    when: string;
  })[];
  /** Where to write the guide. */
  scope: "project" | "global";
  /** Session whose workdir to use when workdir is omitted. */
  sessionId?: string | null;
  /** Team name, or 'default' for sessions with no active team. */
  team: string;
  /** Project directory. */
  workdir?: string | null;
}

/** `team.guide.set` result. */
export interface TeamGuideSetResult {
  /** The guide that was written. */
  guide: {
    /** One-line summary from the guide frontmatter. */
    description?: string;
    /** Absolute path to the guide file. */
    path?: string | null;
    /** Persona and house rules from the guide body. */
    persona?: string;
    /** Routing rules from the guide. */
    routing?: ({
      /** Agent name to delegate to. */
      agent: string;
      /** False when the agent is unknown or outside the team roster. */
      known?: boolean;
      /** When to delegate to this agent. */
      when: string;
    })[];
    /** Where the guide was read from. */
    source: "project" | "global";
    /** Team name this guide applies to. */
    team: string;
  };
}

/** `team.start` params. Split a task across parallel workers. */
export interface TeamStartParams {
  /** Number of workers to run in parallel. */
  n: number;
  /** Session the team works under. */
  sessionId: string;
  /** Task the team splits between workers. */
  task: string;
}

/** `team.start` result. */
export interface TeamStartResult {
  /** Id to poll with team.status. */
  teamId: string;
}

/** `team.status` params. Inspect a team's task board. */
export interface TeamStatusParams {
  /** Team to inspect; empty means the most recent one. */
  teamId?: string;
}

/** `team.status` result. */
export interface TeamStatusResult {
  /** Overall state. */
  state?: "running" | "done" | "failed" | "interrupted";
  /** The task the team was given. */
  task?: string;
  /** Task board contents. */
  tasks?: ({
    /** 1-based worker index that owns the task. */
    agentN?: number | null;
    /** Worker that owns the task. */
    assignee?: string | null;
    /** Branch the worker commits the task on. */
    branch?: string;
    /** Conflicted diff captured before git merge --abort. */
    conflictHunks?: string;
    /** One line naming the conflicted files. */
    conflictSummary?: string;
    /** Task ids that must merge before this one runs. */
    dependsOn?: string[];
    /** Why the task is in this state. */
    note?: string;
    /** How many times a merge conflict re-queued it. */
    retries?: number;
    /** Current state. */
    status?: "pending" | "queued" | "claimed" | "running" | "done" | "conflict" | "merged" | "failed";
    /** Task id, stable for the run. */
    taskId: string;
    /** Short task description. */
    title: string;
  })[];
  /** Team that was inspected. */
  teamId: string;
  /** How many workers the run was started with. */
  workers?: number;
  /** Worker worktrees that exist right now. */
  worktrees?: string[];
}

/** `terminal.ack` params. Replenish a viewer's flow-control credit (1.73.0). */
export interface TerminalAckParams {
  /** Bytes the viewer has processed (replenishes credit). */
  bytes: number;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  terminalId: string;
}

/** `terminal.ack` result. */
export interface TerminalAckResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.attach` params. Attach this connection as a viewer; terminal.data then goes to it alone (1.73.0). */
export interface TerminalAttachParams {
  cols?: number | null;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** observe never resizes and never writes. */
  mode?: "interactive" | "observe";
  rows?: number | null;
  terminalId: string;
}

/** `terminal.attach` result. */
export interface TerminalAttachResult {
  cols: number;
  info: {
    /** The holder and its program are running. */
    alive: boolean;
    cols?: number;
    /** ISO time. */
    createdAt?: string;
    /** Working folder. */
    cwd?: string;
    /** Started with a dangerous option. */
    dangerous?: boolean;
    /** Exit code once it ended. */
    exitCode?: number | null;
    external?: {
      /** The external CLI running in the terminal. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** Its own session id, once known. */
      sessionId?: string | null;
    } | null;
    /** The terminal's Jarvis switch (1.77.0, jarvisRemote): true when Jarvis may manage it; false by default except terminals Jarvis started (parent jarvis). */
    jarvisOn?: boolean | null;
    /** As SessionJarvisState.pausedUntil when Jarvis manages this terminal (1.77.0). */
    jarvisPausedUntil?: string | null;
    labels?: Record<string, string>;
    /** The holder is gone with no exit record (a reboot): only the entry is left; an external CLI terminal can be resumed from its session id. */
    lost?: boolean;
    /** Option ids it was started with. */
    options?: string[];
    /** Who started it, e.g. 'jarvis'. */
    parent?: string | null;
    /** The program's pid, when alive. */
    pid?: number | null;
    /** Profile it was started with. */
    profile: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
    rows?: number;
    /** The snowpea session a 'snowpea' profile terminal is attached to. */
    snowpeaSessionId?: string | null;
    /** Current status. */
    status: {
      /** Why it is blocked (permission, question, auth). */
      kind?: "permission" | "question" | "auth" | null;
      /** A person has looked since the last done (done/blocked rows). */
      seen?: boolean;
      /** osc (7501), screen (rules or a visible blocker), hook, rules. */
      source?: "osc" | "screen" | "hook" | "rules" | "none";
      /** What the program in the terminal is doing. */
      state: "idle" | "working" | "done" | "blocked" | "error";
      /** Set on entering blocked or error. */
      stuck?: boolean;
      /** Incremented when the root record leaves working. */
      turn?: number;
    };
    /** Terminal id (stable across daemon restarts). */
    terminalId: string;
    /** Program title (OSC 0/2) or the profile label. */
    title?: string;
  };
  /** base64 ANSI that rebuilds the screen in a fresh viewer. */
  repaint: string;
  rows: number;
  /** Sequence of the last byte included; terminal.data follows. */
  seq: number;
  status: {
    /** Why it is blocked (permission, question, auth). */
    kind?: "permission" | "question" | "auth" | null;
    /** A person has looked since the last done (done/blocked rows). */
    seen?: boolean;
    /** osc (7501), screen (rules or a visible blocker), hook, rules. */
    source?: "osc" | "screen" | "hook" | "rules" | "none";
    /** What the program in the terminal is doing. */
    state: "idle" | "working" | "done" | "blocked" | "error";
    /** Set on entering blocked or error. */
    stuck?: boolean;
    /** Incremented when the root record leaves working. */
    turn?: number;
  };
  title?: string;
}

/** `terminal.close` params. Kill the terminal (HUP, TERM, KILL) and forget it (1.73.0). */
export interface TerminalCloseParams {
  /** Skip the HUP step. */
  force?: boolean;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  terminalId: string;
}

/** `terminal.close` result. */
export interface TerminalCloseResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.create` params. Start a terminal in a registered project; dangerous options need confirmDangerous from a human connection (1.73.0). */
export interface TerminalCreateParams {
  cols?: number | null;
  /** Required for a dangerous option; human connections only, set after the person confirmed. Refused from Jarvis or any tool. */
  confirmDangerous?: boolean;
  /** A registered project root; with noProject: the workspace. */
  cwd?: string | null;
  labels?: Record<string, string>;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Use the session workspace, no project. */
  noProject?: boolean;
  /** Ids from terminal.profiles. */
  options?: string[];
  /** Who starts it (Jarvis sets 'jarvis'). */
  parent?: string | null;
  /** Which profile to start. */
  profile: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
  /** First input, through the input gate. */
  prompt?: string | null;
  /** The CLI's own session id to resume (claude/codex/agy/cursor). */
  resumeSessionId?: string | null;
  rows?: number | null;
  /** Profile 'snowpea': the session to attach to. */
  snowpeaSessionId?: string | null;
  title?: string | null;
  /** As ExternalOpenParams.trust, for a CLI profile: the person's one-time confirmation that external CLIs may run in this project (else external_unavailable with details.reason 'untrusted_project'). */
  trust?: boolean;
}

/** `terminal.create` result. */
export interface TerminalCreateResult {
  terminal: {
    /** The holder and its program are running. */
    alive: boolean;
    cols?: number;
    /** ISO time. */
    createdAt?: string;
    /** Working folder. */
    cwd?: string;
    /** Started with a dangerous option. */
    dangerous?: boolean;
    /** Exit code once it ended. */
    exitCode?: number | null;
    external?: {
      /** The external CLI running in the terminal. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** Its own session id, once known. */
      sessionId?: string | null;
    } | null;
    /** The terminal's Jarvis switch (1.77.0, jarvisRemote): true when Jarvis may manage it; false by default except terminals Jarvis started (parent jarvis). */
    jarvisOn?: boolean | null;
    /** As SessionJarvisState.pausedUntil when Jarvis manages this terminal (1.77.0). */
    jarvisPausedUntil?: string | null;
    labels?: Record<string, string>;
    /** The holder is gone with no exit record (a reboot): only the entry is left; an external CLI terminal can be resumed from its session id. */
    lost?: boolean;
    /** Option ids it was started with. */
    options?: string[];
    /** Who started it, e.g. 'jarvis'. */
    parent?: string | null;
    /** The program's pid, when alive. */
    pid?: number | null;
    /** Profile it was started with. */
    profile: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
    rows?: number;
    /** The snowpea session a 'snowpea' profile terminal is attached to. */
    snowpeaSessionId?: string | null;
    /** Current status. */
    status: {
      /** Why it is blocked (permission, question, auth). */
      kind?: "permission" | "question" | "auth" | null;
      /** A person has looked since the last done (done/blocked rows). */
      seen?: boolean;
      /** osc (7501), screen (rules or a visible blocker), hook, rules. */
      source?: "osc" | "screen" | "hook" | "rules" | "none";
      /** What the program in the terminal is doing. */
      state: "idle" | "working" | "done" | "blocked" | "error";
      /** Set on entering blocked or error. */
      stuck?: boolean;
      /** Incremented when the root record leaves working. */
      turn?: number;
    };
    /** Terminal id (stable across daemon restarts). */
    terminalId: string;
    /** Program title (OSC 0/2) or the profile label. */
    title?: string;
  };
}

/** `terminal.detach` params. Stop viewing; the terminal keeps running (1.73.0). */
export interface TerminalDetachParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Terminal id. */
  terminalId: string;
}

/** `terminal.detach` result. */
export interface TerminalDetachResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.interrupt` params. Interrupt the program (Esc if it reports status, else Ctrl-C) (1.73.0). */
export interface TerminalInterruptParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Terminal id. */
  terminalId: string;
}

/** `terminal.interrupt` result. */
export interface TerminalInterruptResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.keys` params. Send named keys 30 ms apart (1.73.0). */
export interface TerminalKeysParams {
  /** When set, refuse if the terminal's state differs (1.79.0, atomic gate). */
  expectState?: "idle" | "running" | "blocked" | null;
  /** Named keys, e.g. 'Enter'. */
  keys: string[];
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  terminalId: string;
}

/** `terminal.keys` result. */
export interface TerminalKeysResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.list` params. Terminals the daemon holds (1.73.0, terminalSessions). */
export interface TerminalListParams {
  aliveOnly?: boolean;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Only terminals started by this parent. */
  parent?: string | null;
}

/** `terminal.list` result. */
export interface TerminalListResult {
  terminals?: ({
    /** The holder and its program are running. */
    alive: boolean;
    cols?: number;
    /** ISO time. */
    createdAt?: string;
    /** Working folder. */
    cwd?: string;
    /** Started with a dangerous option. */
    dangerous?: boolean;
    /** Exit code once it ended. */
    exitCode?: number | null;
    external?: {
      /** The external CLI running in the terminal. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** Its own session id, once known. */
      sessionId?: string | null;
    } | null;
    /** The terminal's Jarvis switch (1.77.0, jarvisRemote): true when Jarvis may manage it; false by default except terminals Jarvis started (parent jarvis). */
    jarvisOn?: boolean | null;
    /** As SessionJarvisState.pausedUntil when Jarvis manages this terminal (1.77.0). */
    jarvisPausedUntil?: string | null;
    labels?: Record<string, string>;
    /** The holder is gone with no exit record (a reboot): only the entry is left; an external CLI terminal can be resumed from its session id. */
    lost?: boolean;
    /** Option ids it was started with. */
    options?: string[];
    /** Who started it, e.g. 'jarvis'. */
    parent?: string | null;
    /** The program's pid, when alive. */
    pid?: number | null;
    /** Profile it was started with. */
    profile: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
    rows?: number;
    /** The snowpea session a 'snowpea' profile terminal is attached to. */
    snowpeaSessionId?: string | null;
    /** Current status. */
    status: {
      /** Why it is blocked (permission, question, auth). */
      kind?: "permission" | "question" | "auth" | null;
      /** A person has looked since the last done (done/blocked rows). */
      seen?: boolean;
      /** osc (7501), screen (rules or a visible blocker), hook, rules. */
      source?: "osc" | "screen" | "hook" | "rules" | "none";
      /** What the program in the terminal is doing. */
      state: "idle" | "working" | "done" | "blocked" | "error";
      /** Set on entering blocked or error. */
      stuck?: boolean;
      /** Incremented when the root record leaves working. */
      turn?: number;
    };
    /** Terminal id (stable across daemon restarts). */
    terminalId: string;
    /** Program title (OSC 0/2) or the profile label. */
    title?: string;
  })[];
}

/** `terminal.profiles` params. Terminal profiles, permission options and which CLIs are installed (1.73.0). */
export interface TerminalProfilesParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
}

/** `terminal.profiles` result. */
export interface TerminalProfilesResult {
  profiles?: ({
    /** Why this connection cannot use dangerous options now: max_mode (web.remote.maxMode is below auto), terminal_locked (tunnel connection, web.tunnel.unlock first) or person_only (not a person's local connection: a remote web login, a browser, Jarvis). null: allowed (still needs confirmDangerous). Set only on profiles that have a dangerous option. */
    dangerousRefusal?: "max_mode" | "terminal_locked" | "person_only" | null;
    /** Profile id. */
    id: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
    /** The CLI (or shell) was found on this machine. */
    installed: boolean;
    /** Hook integration id of this CLI, if it has one. */
    integration?: "claude" | "codex" | "cursor" | "agy" | null;
    /** Display name. */
    label: string;
    /** Permission options the launch dialog offers. */
    options?: ({
      /** argv appended for this option. */
      args?: string[];
      /** Skips the CLI's permission prompts or sandbox. Needs terminal.create confirmDangerous from a human connection. */
      dangerous?: boolean;
      /** Option id, e.g. 'acceptEdits', 'bypass', 'yolo'. */
      id: string;
      /** Short label for a checkbox. */
      label: string;
    })[];
    /** Resolved executable, when installed. */
    path?: string | null;
    /** Why this connection cannot start the profile at all: remote_snowpea (the snowpea TUI would act as the local person; a remote web login opens the session's chat or terminal view instead). null: it can. */
    refusal?: "remote_snowpea" | null;
    /** It can start from an existing session id. */
    resumable?: boolean;
  })[];
}

/** `terminal.read` params. Plain-text screen and history, status and title (1.73.0). */
export interface TerminalReadParams {
  /** Screen plus this many history lines. */
  lines?: number;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  terminalId: string;
}

/** `terminal.read` result. */
export interface TerminalReadResult {
  alive?: boolean;
  exitCode?: number | null;
  status: {
    /** Why it is blocked (permission, question, auth). */
    kind?: "permission" | "question" | "auth" | null;
    /** A person has looked since the last done (done/blocked rows). */
    seen?: boolean;
    /** osc (7501), screen (rules or a visible blocker), hook, rules. */
    source?: "osc" | "screen" | "hook" | "rules" | "none";
    /** What the program in the terminal is doing. */
    state: "idle" | "working" | "done" | "blocked" | "error";
    /** Set on entering blocked or error. */
    stuck?: boolean;
    /** Incremented when the root record leaves working. */
    turn?: number;
  };
  /** Plain text, no ANSI. */
  text: string;
  title?: string;
}

/** `terminal.report` params. Hook report from a CLI inside a terminal; per-terminal token only (1.73.0). */
export interface TerminalReportParams {
  /** With state 'blocked' (permission): the command the permission hook names. Jarvis answers a prompt only when it matches the command shown on screen. */
  command?: string | null;
  /** The CLI's hook event name. */
  event: string;
  /** With state 'blocked': permission, question or auth. */
  kind?: "permission" | "question" | "auth" | null;
  message?: string | null;
  sessionId?: string | null;
  state?: "idle" | "working" | "done" | "blocked" | "error" | null;
  terminalId: string;
  /** SNOWPEA_TERMINAL_TOKEN of that terminal. */
  token: string;
  transcriptPath?: string | null;
}

/** `terminal.report` result. */
export interface TerminalReportResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.resize` params. Resize from the most recent interactive viewer (1.73.0). */
export interface TerminalResizeParams {
  cols: number;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  rows: number;
  terminalId: string;
}

/** `terminal.resize` result. */
export interface TerminalResizeResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.seen` params. A person looked at the terminal: clears its done/blocked attention (1.73.0). */
export interface TerminalSeenParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Terminal id. */
  terminalId: string;
}

/** `terminal.seen` result. */
export interface TerminalSeenResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `terminal.send` params. Send text through the input gate (waits for the person to be quiet) (1.73.0). */
export interface TerminalSendParams {
  /** Send into a blocked terminal; not Jarvis. */
  force?: boolean;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** Press the profile's submit key after pasting. */
  submit?: boolean;
  terminalId: string;
  text: string;
}

/** `terminal.send` result. */
export interface TerminalSendResult {
  /** The program went to working within 5 s. */
  accepted: boolean;
  reason?: string | null;
  sent?: boolean;
}

/** `terminal.setJarvis` params. Turn a terminal's Jarvis switch on or off (1.77.0, jarvisRemote); a person only. */
export interface TerminalSetJarvisParams {
  /** Turn the terminal's Jarvis switch on or off; a person only. */
  enabled: boolean;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  terminalId: string;
}

/** `terminal.setJarvis` result. */
export interface TerminalSetJarvisResult {
  enabled: boolean;
  jarvisOn: boolean;
  terminalId: string;
}

/** `terminal.unlock` params. Over the tunnel: enter the web password again to use terminals (1.73.0). */
export interface TerminalUnlockParams {
  /** The web password, entered again. */
  password: string;
}

/** `terminal.unlock` result. */
export interface TerminalUnlockResult {
  unlocked: boolean;
  /** This connection came over the tunnel. */
  viaTunnel?: boolean;
}

/** `terminal.wait` params. Wait for the program to leave working, exit or print a match (1.73.0). */
export interface TerminalWaitParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  /** End when this literal text appears in new output (not a pattern). */
  output?: string | null;
  terminalId: string;
  timeout?: number;
}

/** `terminal.wait` result. */
export interface TerminalWaitResult {
  reason: "left_working" | "exit" | "match" | "timeout" | "blocked";
  status: {
    /** Why it is blocked (permission, question, auth). */
    kind?: "permission" | "question" | "auth" | null;
    /** A person has looked since the last done (done/blocked rows). */
    seen?: boolean;
    /** osc (7501), screen (rules or a visible blocker), hook, rules. */
    source?: "osc" | "screen" | "hook" | "rules" | "none";
    /** What the program in the terminal is doing. */
    state: "idle" | "working" | "done" | "blocked" | "error";
    /** Set on entering blocked or error. */
    stuck?: boolean;
    /** Incremented when the root record leaves working. */
    turn?: number;
  };
  text?: string;
}

/** `terminal.write` params. Send bytes to the PTY (a viewer's typing) (1.73.0). */
export interface TerminalWriteParams {
  /** base64 bytes for the PTY. */
  data: string;
  /** Typed by a person (updates the input gate). */
  human?: boolean;
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
  terminalId: string;
}

/** `terminal.write` result. */
export interface TerminalWriteResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `tool.invoke` params. Ask the client to run one of its host tools. */
export interface ToolInvokeParams {
  /** Arguments from the model. */
  args?: Record<string, unknown>;
  /** Files the user attached in the root conversation (1.23.0), as session.attachments lists them: the paths a host may hand to a page upload. */
  attachments?: ({
    /** True for a file the user attached by path, recorded where it is rather than copied: it can be anywhere on disk, so a host should not act on it unasked. False for bytes the user uploaded, kept under attachments/<session>/files/. */
    byPath?: boolean;
    /** The turn whose prompt brought it (its turnId). */
    messageId?: string | null;
    /** Sniffed media type. */
    mime: string;
    /** Sanitized original filename. */
    name: string;
    /** Absolute path of the original bytes: under $SNOWPEA_HOME/attachments/<session>/files/ for an upload, or the user's own file when they attached one by path. */
    path: string;
    /** Bytes. */
    size: number;
  })[];
  /** Id of the tool call; tool.progress refers to it. */
  callId: string;
  /** 1.72.0: where downloaded files go: <resultsDir>/.snowpea-downloads (made when used, with a .gitignore of '*'). */
  downloadsDir?: string | null;
  /** 'agent-switch' while session.setAgent {guardTurn} guards this session or one it was delegated from (1.25.0): a host asks before its own acting tools, whatever tag they were registered with. */
  guard?: string | null;
  /** 1.72.0: false when session.create had noProject true. */
  hasProject?: boolean | null;
  /** M90 §9 (capability hostHumanSteps): to a core-launched browser only, the lifetime of a human step this call opens (jarvis.browser.loginTimeoutMinutes, default 20 minutes). */
  humanStepTtlMs?: number | null;
  /** The scheduled run behind the root's running turn (1.23.0); set only when origin is 'schedule'. A delegated child reports its root's. */
  job?: {
    /** 'tool' when an agent's schedule_create or a /schedule command made it; 'rpc' when a client holding the daemon token called job.schedule. Not proof that a person made it: anchor trust in the host's own record of the job. */
    createdVia: "rpc" | "tool";
    /** 'sha256:' over the canonical JSON of {task, spec, agent, mode, workdir, hostToolsFrom, hostWaitSec, catchUpWindowMinutes, channel, meta}: any change to the job changes it. It does not cover the named agent's definition or memory, the workdir's files, or global settings (approval rules, providers, models). Compare it with the value job.schedule returned; do not recompute it. */
    fingerprint: string;
    /** The job. */
    id: string;
    /** The opaque meta its owner stored, as stored. */
    meta?: Record<string, unknown> | null;
    /** The browser clientId that owns a job with meta. */
    ownerClientId?: string | null;
    /** Unique per firing; a host acts on one at most once. */
    runId: string;
    /** UTC ISO-8601 occurrence this run is for. */
    scheduledAt: string;
    /** 'schedule' for a firing of its schedule, 'runNow' for job.runNow. */
    trigger: "schedule" | "runNow";
  } | null;
  /** The session's mode. A code-running tool registered as 'read' must refuse mutations in plan mode itself and escalate the rest with approval.ask. */
  mode?: "plan" | "accept" | "auto";
  /** 1.55.0: the session's current model, so a host can shape what it returns (a screenshot only for a model that can see, a shorter snapshot for a small window). Absent from older daemons. */
  model?: {
    /** True when an image in the result reaches the model as an image (the model takes image input, or is a local server's model not known to be blind). */
    canSee: boolean;
    /** The model's context window in tokens; null when unknown. */
    contextWindow?: number | null;
    /** True for a llama.cpp / vLLM / Ollama-style server. Tool descriptions in the system prompt stay stable between compactions, and loaded tool schemas are sent with model requests. */
    localStyle: boolean;
  } | null;
  /** Host tool name. */
  name: string;
  /** Who started the root conversation's running turn (1.23.0): the session's own person, the agent, a schedule, another gateway group member or the system. A delegated child reports its root's. */
  origin?: "human" | "agent" | "member" | "schedule" | "system" | "jarvis" | null;
  /** The session that spawned this one (a subagent's parent); null for a root session. A browser host shares the parent's agent tabs with it. */
  parentSessionId?: string | null;
  /** 1.72.0 (capability sessionPaths): where reports, documents, exports and other results go: the workdir with a project, else <workspaceDir>/artifacts. */
  resultsDir?: string | null;
  /** 1.72.0: throwaway files only: <workspaceDir>/tmp. */
  scratchDir?: string | null;
  /** Session whose turn called the tool. */
  sessionId: string;
  /** Turn the call belongs to. */
  turnId?: string;
  /** The root conversation's latest message the user typed, trusted (1.22.0); 'current' says whether it started the running turn. For a delegated child it is the root's, never the parent agent's task text; only the session's own person's words count (not an agent's, a schedule's or another group member's), and null until the person has typed one. */
  userTurn?: {
    /** True when this message started the root's running turn. False when the agent (queue_command, a delegation's announce turn, a queued /ralplan), a schedule, another gateway group member or the system started it: the text is then the user's last message, not a request made in this turn. */
    current?: boolean;
    /** The turn the message started. */
    messageId: string;
    /** Messages the user sent into the turn while it ran, in order. */
    steers?: string[];
    /** What the user wrote, as they wrote it. */
    text: string;
  } | null;
  /** The session's project folder, absolute (Projects, 1.7.0). */
  workdir?: string;
  /** The session workspace (tmp/, artifacts/); the workdir when it has none. */
  workspaceDir?: string;
}

/** `tool.invoke` result. */
export interface ToolInvokeResult {
  /** Rich result blocks. Images reach vision models as image input; text blocks are appended to output. */
  content?: ({
    /** In a tool.result event, an image is sent as a reference instead of its bytes; fetch them with session.toolContent (1.7.0). */
    contentRef?: string | null;
    /** Base64 bytes, for 'image'. */
    data?: string | null;
    /** For 'image' (1.37.0): a picture taken only to look at (a screenshot). The model sees it in the next request; after that it stays in the conversation as a one-line text stub, so the requests after it share a prefix and a long session does not carry old pictures. */
    ephemeral?: boolean | null;
    /** e.g. image/png, for 'image'. */
    mediaType?: string | null;
    /** Text, for 'text'. */
    text?: string | null;
    /** Block kind. */
    type: "text" | "image";
  })[] | null;
  /** Error text when ok is false. */
  error?: string | null;
  /** Extra facts. meta.sensitive=true keeps the output out of the session store ([redacted]), memory and compaction summaries. meta.kind='snapshot' with meta.tab marks the result as that tab's snapshot (addendum 23); since 1.55.0 this also covers its image blocks, whatever text the result carries, so a newer view of the tab stubs older ones in a long request. meta.helpSection (1.55.0) on a failed result names a section of the tool's manual to append, once per session. */
  meta?: Record<string, unknown> | null;
  /** False reports the call as a tool error. */
  ok: boolean;
  /** Text result the model reads. */
  output?: string;
}

/** `tool.list` params. List the tools registered for a session. */
export interface ToolListParams {
  /** Scope the listing to one session; omit for the global set. */
  sessionId?: string | null;
}

/** `tool.list` result. */
export interface ToolListResult {
  /** Registered tools. */
  tools?: ({
    /** Grouping used by the UI. */
    category: string;
    /** True when the model is told the tool's name but not its schema until it calls tool_search; the tool is still listed and still callable. */
    deferred?: boolean;
    /** Text shown to the model. */
    description?: string;
    /** Tool name as the model calls it. */
    name: string;
    /** Permission class checked against the mode. */
    permissionTag: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside";
    /** Backing provider for tools that have one, e.g. the web-search provider id; reads "configured → answering" when the configured one cannot run. */
    provider?: string;
    /** Why an inactive tool is inactive, e.g. "lsp.enabled is false". */
    reason?: string;
    /** MCP server this tool came from; empty for everything else (M14 §3). */
    server?: string;
    /** builtin, skill, plugin or MCP server name. */
    source?: string;
    /** Inactive tools are hidden from the model. */
    state?: "active" | "inactive";
  })[];
}

/** `tool.progress` params. Notification: progress of a running tool.invoke, re-emitted as tool.progress. */
export interface ToolProgressParams {
  /** The tool.invoke callId this progress belongs to. */
  callId: string;
  /** Progress text; re-emitted as session.event tool.progress. Any tool.progress, an empty keepalive included, restarts the call's deadline (addendum 15). At most 65536 characters; only the connection the call was sent to may report. */
  message?: string;
  /** 1.55.0: what it waits for, one short line ('waiting for the page'). */
  note?: string | null;
  /** 1.55.0: 'waiting' = the call is waiting on something outside it (a page loading, a download); 'running' = it is working again. Forwarded on the session event tool.progress as state, so a tool card can say so. Restarts the deadline like any progress. */
  state?: "running" | "waiting" | null;
}

/** `tool.progress` result. */
export interface ToolProgressResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `tool.register` params. Register tools this connection runs itself (host tools). */
export interface ToolRegisterParams {
  /** What this connection answers besides its tools (1.31.0): 'turnContext' opts in to host.turnContext for the sessions whose host tools it serves (a browser host only); 'turnContextCompaction' (1.37.0) also asks it again after each compaction. A list replaces the connection's earlier one; omitted keeps it. Unknown names are ignored. */
  capabilities?: string[] | null;
  /** Tools to add or replace for this connection; all-or-nothing. */
  tools: ({
    /** Only sessions running as one of these agent definitions see it (1.24.0); null: every session of this host. */
    agents?: string[] | null;
    /** 1.80.0 (capability toolAsksUser): whether this tool asks the person before acting — always, on first use per site or conversation, on some calls, or never. Omitted or unknown becomes never. Core appends a fixed tag to the description the model sees. */
    asksUser?: "always" | "first_use" | "sometimes" | "never" | null;
    /** UI grouping; defaults to "host". */
    category?: string | null;
    /** Name it in the prompt and send its schema only after tool_search loads it, when the daemon has tools.agentDeferred on for a local-style provider (1.21.0). Calling it by name still works. */
    deferred?: boolean;
    /** What the model reads about the tool (at most 65536 characters). */
    description: string;
    /** A description for the sessions of one agent definition (1.35.0), by agent name: a tool a coding agent uses a little can carry a short manual while the browsing agent keeps the long one in description. Other agents read description. At most 50 entries, names up to 64 characters, each text up to 65536. */
    descriptionBy?: Record<string, string> | null;
    /** 1.55.0: a short description the model gets in the tool schema instead of description; core adds one line pointing at tool_help. description stays the full manual, which tool_help returns. */
    descriptionShort?: string | null;
    /** 1.55.0: names that exist inside this tool, not as tools (a REPL's globals such as snapshot or click). A call to one of them as a tool, or a tool_search for it, is answered '<name> is not a tool: it is a helper inside <tool>; call it in that tool's code'. Each is an identifier, dotted or not (page.goto): letters, digits, _ and $, up to 64 characters; anything else is invalid_params. */
    helpers?: string[] | null;
    /** JSON Schema of the arguments. */
    inputSchema?: Record<string, unknown>;
    /** 1.69.0 (capability hostToolKind): 'act' when a call can change something outside the conversation (a click, a form fill, a repl that acts on a page) even though permission stays read because the host gates it itself; 'read' when it only looks. Absent: unknown, judged from permission (a repl or a browser-category host tool counts as acting). The answer-now note never fires in a turn that called an acting tool. */
    kind?: "act" | "read" | null;
    /** A successful call shows the rendered page (a snapshot or screenshot), which verify-on-stop counts as looking at a UI change (1.29.0). A result can also say so itself with meta look: true; repl code calling snapshot(, annotatedScreenshot(, snapshotTabs(, display( or .screenshot( counts too. */
    look?: boolean;
    /** Tool name, [A-Za-z][A-Za-z0-9_-]{0,63}. May not collide with a daemon tool except the built-in browser_* tools, which it shadows for the sessions that see this connection's tools. */
    name: string;
    /** 'safe': several calls of it in one model response may run at once, like the built-in readers (1.18.0). Only for permission read or network; 'never' (the default) keeps it in order. */
    parallel?: "safe" | "never";
    /** Permission class checked against the mode. */
    permission: "read" | "write" | "exec" | "network" | "send" | "config" | "delegate" | "secret" | "outside";
    /** 1.55.0: named parts of the manual (name -> text, names up to 64 chars, at most 50; a text is kept up to 20000 characters and refused over 65536). tool_help {tool, section} returns one; tool_help {tool} lists them. A failed result whose meta carries helpSection: '<name>' gets that section appended, once per session. */
    sections?: Record<string, string> | null;
    /** How long tool.invoke may stay silent; default 120000. tool.progress restarts it, and it is paused while the session waits on an approval or a question. */
    timeoutMs?: number | null;
  })[];
}

/** `tool.register` result. */
export interface ToolRegisterResult {
  /** Names now registered. */
  registered?: string[];
}

/** `tool.unregister` params. Remove some of this connection's host tools. */
export interface ToolUnregisterParams {
  /** This connection's tools to remove. */
  names: string[];
}

/** `tool.unregister` result. */
export interface ToolUnregisterResult {
  /** Names actually removed. */
  removed?: string[];
}

/** `turn.outcome` params. Record whether a turn did what was asked (1.27.0): a browser client, for its own sessions. Stored as a turn.outcome session event. */
export interface TurnOutcomeParams {
  /** user, host or judge. */
  by: "user" | "host" | "judge";
  /** ok | failed | corrected | abandoned. */
  outcome: "ok" | "failed" | "corrected" | "abandoned";
  /** Why, at most 200 characters. Refused when it holds what memory.write refuses (a phone number, a card number, a credential, ...). */
  reason?: string | null;
  /** The browser client's own session: one it created or whose hostToolsFrom it is; once the session is closed, only its hostToolsFrom. */
  sessionId: string;
  /** The turn judged. */
  turnId: string;
}

/** `turn.outcome` result. */
export interface TurnOutcomeResult {
  /** The seq of the stored turn.outcome event. */
  seq: number;
}

/** `usage.summary` params. Token totals from stored usage events, grouped by provider, model, session or day. */
export interface UsageSummaryParams {
  /** How to group the totals. */
  groupBy?: "provider" | "model" | "session" | "day";
  /** UTC ISO start (inclusive). */
  since?: string | null;
  /** UTC ISO end (exclusive). */
  until?: string | null;
}

/** `usage.summary` result. */
export interface UsageSummaryResult {
  /** The grouping used. */
  groupBy: string;
  /** Sum over all rows. */
  inputTokens?: number;
  /** Sum over all rows. */
  outputTokens?: number;
  /** Totals, largest first. */
  rows?: ({
    /** Provider calls counted. */
    calls?: number;
    /** Prompt tokens. */
    inputTokens?: number;
    /** Group value: vendor, vendor:model, session id or YYYY-MM-DD. */
    key: string;
    /** Completion tokens. */
    outputTokens?: number;
  })[];
}

/** `web.remote.clearPassword` params. Remote web access (1.54.0): remove the password (back to the access link); every open session ends. */
export type WebRemoteClearPasswordParams = Record<string, unknown>;

/** `web.remote.clearPassword` result. */
export interface WebRemoteClearPasswordResult {
  /** The access link with its token (token mode, listening). Treat it like a password: anyone with it drives this machine; rotate it with web.remote.rotateToken. */
  accessUrl?: string | null;
  /** web.remote.enabled: the listener opens at daemon start. */
  enabled: boolean;
  /** Why it is not listening, if it should. */
  error?: string | null;
  /** Bound address (or the configured one when not listening). */
  host: string;
  /** Addresses other machines open (http://<lan-ip>:<port>/web/). */
  listenUrls?: string[];
  /** The external listener is open now. */
  listening: boolean;
  /** settings web.remote.maxMode (1.55.0): the widest mode a remote web login may use. It cannot raise a session or a job above it, nor create, prompt, steer or run one already above it: jarvis_person_only with details {reason: 'mode_raise', max: <this value>}. 'auto' is no limit. A local person changes it with settings.set; it applies at once. It stops unattended runs, not the holder of the link, who still answers each approval. */
  maxMode?: "plan" | "accept" | "auto";
  /** 'token': the access link (a web access token in ?t=, traded for a cookie on the first request) opens the page; 'password': a username and password are set and the login page is required — the link alone is not enough. */
  mode: "token" | "password";
  /** settings.json says otherwise than what runs (enabled/host/port/username): the next daemon start will differ. web.remote.listen applies at once and can save. */
  needsRestart?: boolean;
  /** A password is stored (scrypt hash, credentials.json). */
  passwordSet: boolean;
  /** The listener speaks plain HTTP. */
  plainHttp?: boolean;
  /** Bound port (or the configured one). */
  port: number;
  /** Scheduled jobs a remote web login created and that still exist (job.list rows with createdBy 'remote_login', 1.55.0): they keep running after the login ends. */
  remoteJobs?: number;
  /** 1.55.0: what remote web logins left that keeps acting after the login ends: jobs, MCP servers and skills marked as theirs. The marks are inside files the agent's shell could rewrite: a count, not a guarantee. */
  remoteLeft?: {
    /** Scheduled jobs with createdBy 'remote_login' (as remoteJobs). */
    jobs?: number;
    /** MCP server entries marked savedBy 'remote_login' (mcp.add, mcp.update, settings.set mcp.servers), in the global .mcp.json and settings mcp.servers. */
    mcpServers?: number;
    /** Global skills a remote web login saved (skill.write, skill.create, skill.learn, /skill create|learn). Memory entries are not counted (they carry no such mark). */
    skills?: number;
  };
  /** Open browser sessions through the listener. */
  sessions?: number;
  /** 1.55.0: as system.info settingsDegraded. */
  settingsDegraded?: string[];
  /** Turns running now (a stop or restart would cut their watchers). */
  turnsRunning?: number;
  /** Login name; empty in access-link mode. */
  username?: string;
  /** The plain-HTTP warning to show. */
  warning?: string | null;
}

/** `web.remote.listen` params. Remote web access (1.54.0): open (or move) the external listener now, without a daemon restart; save also writes web.remote.*. Every connection through it is a remote web login. A local person only. */
export interface WebRemoteListenParams {
  /** Address to bind (0.0.0.0, a LAN address, ::). */
  host: string;
  /** Port 0-65535; 0 picks a free one. Failures (1.55.0) carry details {field: 'host'|'port'|'username', reason: 'in_use'|'bad_address'|'permission'|'out_of_range'|'required'}: in_use and permission answer 'unavailable', the others 'invalid_params'. A failed move keeps the listener where it was. */
  port: number;
  /** Also write web.remote.{enabled,host,port,username} for the next start. */
  save?: boolean;
  /** Login name for password mode; omitted keeps the configured one. */
  username?: string | null;
}

/** `web.remote.listen` result. */
export interface WebRemoteListenResult {
  /** The access link with its token (token mode, listening). Treat it like a password: anyone with it drives this machine; rotate it with web.remote.rotateToken. */
  accessUrl?: string | null;
  /** web.remote.enabled: the listener opens at daemon start. */
  enabled: boolean;
  /** Why it is not listening, if it should. */
  error?: string | null;
  /** Bound address (or the configured one when not listening). */
  host: string;
  /** Addresses other machines open (http://<lan-ip>:<port>/web/). */
  listenUrls?: string[];
  /** The external listener is open now. */
  listening: boolean;
  /** settings web.remote.maxMode (1.55.0): the widest mode a remote web login may use. It cannot raise a session or a job above it, nor create, prompt, steer or run one already above it: jarvis_person_only with details {reason: 'mode_raise', max: <this value>}. 'auto' is no limit. A local person changes it with settings.set; it applies at once. It stops unattended runs, not the holder of the link, who still answers each approval. */
  maxMode?: "plan" | "accept" | "auto";
  /** 'token': the access link (a web access token in ?t=, traded for a cookie on the first request) opens the page; 'password': a username and password are set and the login page is required — the link alone is not enough. */
  mode: "token" | "password";
  /** settings.json says otherwise than what runs (enabled/host/port/username): the next daemon start will differ. web.remote.listen applies at once and can save. */
  needsRestart?: boolean;
  /** A password is stored (scrypt hash, credentials.json). */
  passwordSet: boolean;
  /** The listener speaks plain HTTP. */
  plainHttp?: boolean;
  /** Bound port (or the configured one). */
  port: number;
  /** Scheduled jobs a remote web login created and that still exist (job.list rows with createdBy 'remote_login', 1.55.0): they keep running after the login ends. */
  remoteJobs?: number;
  /** 1.55.0: what remote web logins left that keeps acting after the login ends: jobs, MCP servers and skills marked as theirs. The marks are inside files the agent's shell could rewrite: a count, not a guarantee. */
  remoteLeft?: {
    /** Scheduled jobs with createdBy 'remote_login' (as remoteJobs). */
    jobs?: number;
    /** MCP server entries marked savedBy 'remote_login' (mcp.add, mcp.update, settings.set mcp.servers), in the global .mcp.json and settings mcp.servers. */
    mcpServers?: number;
    /** Global skills a remote web login saved (skill.write, skill.create, skill.learn, /skill create|learn). Memory entries are not counted (they carry no such mark). */
    skills?: number;
  };
  /** Open browser sessions through the listener. */
  sessions?: number;
  /** 1.55.0: as system.info settingsDegraded. */
  settingsDegraded?: string[];
  /** Turns running now (a stop or restart would cut their watchers). */
  turnsRunning?: number;
  /** Login name; empty in access-link mode. */
  username?: string;
  /** The plain-HTTP warning to show. */
  warning?: string | null;
}

/** `web.remote.rotateToken` params. Remote web access (1.54.0): a new web access token; the old link stops working and every open session ends. */
export type WebRemoteRotateTokenParams = Record<string, unknown>;

/** `web.remote.rotateToken` result. */
export interface WebRemoteRotateTokenResult {
  /** The new access link (when listening in token mode). */
  accessUrl?: string | null;
}

/** `web.remote.setPassword` params. Remote web access (1.54.0): store a password (scrypt hash) — password mode: the login page is required; every open session ends. A local person only. */
export interface WebRemoteSetPasswordParams {
  /** At least 8 characters. */
  password: string;
  /** Set web.remote.username too (saved). */
  username?: string | null;
}

/** `web.remote.setPassword` result. */
export interface WebRemoteSetPasswordResult {
  /** The access link with its token (token mode, listening). Treat it like a password: anyone with it drives this machine; rotate it with web.remote.rotateToken. */
  accessUrl?: string | null;
  /** web.remote.enabled: the listener opens at daemon start. */
  enabled: boolean;
  /** Why it is not listening, if it should. */
  error?: string | null;
  /** Bound address (or the configured one when not listening). */
  host: string;
  /** Addresses other machines open (http://<lan-ip>:<port>/web/). */
  listenUrls?: string[];
  /** The external listener is open now. */
  listening: boolean;
  /** settings web.remote.maxMode (1.55.0): the widest mode a remote web login may use. It cannot raise a session or a job above it, nor create, prompt, steer or run one already above it: jarvis_person_only with details {reason: 'mode_raise', max: <this value>}. 'auto' is no limit. A local person changes it with settings.set; it applies at once. It stops unattended runs, not the holder of the link, who still answers each approval. */
  maxMode?: "plan" | "accept" | "auto";
  /** 'token': the access link (a web access token in ?t=, traded for a cookie on the first request) opens the page; 'password': a username and password are set and the login page is required — the link alone is not enough. */
  mode: "token" | "password";
  /** settings.json says otherwise than what runs (enabled/host/port/username): the next daemon start will differ. web.remote.listen applies at once and can save. */
  needsRestart?: boolean;
  /** A password is stored (scrypt hash, credentials.json). */
  passwordSet: boolean;
  /** The listener speaks plain HTTP. */
  plainHttp?: boolean;
  /** Bound port (or the configured one). */
  port: number;
  /** Scheduled jobs a remote web login created and that still exist (job.list rows with createdBy 'remote_login', 1.55.0): they keep running after the login ends. */
  remoteJobs?: number;
  /** 1.55.0: what remote web logins left that keeps acting after the login ends: jobs, MCP servers and skills marked as theirs. The marks are inside files the agent's shell could rewrite: a count, not a guarantee. */
  remoteLeft?: {
    /** Scheduled jobs with createdBy 'remote_login' (as remoteJobs). */
    jobs?: number;
    /** MCP server entries marked savedBy 'remote_login' (mcp.add, mcp.update, settings.set mcp.servers), in the global .mcp.json and settings mcp.servers. */
    mcpServers?: number;
    /** Global skills a remote web login saved (skill.write, skill.create, skill.learn, /skill create|learn). Memory entries are not counted (they carry no such mark). */
    skills?: number;
  };
  /** Open browser sessions through the listener. */
  sessions?: number;
  /** 1.55.0: as system.info settingsDegraded. */
  settingsDegraded?: string[];
  /** Turns running now (a stop or restart would cut their watchers). */
  turnsRunning?: number;
  /** Login name; empty in access-link mode. */
  username?: string;
  /** The plain-HTTP warning to show. */
  warning?: string | null;
}

/** `web.remote.status` params. Remote web access (1.54.0): the external listener, its mode, the addresses and the access link. A local person only (never a remote login, browser or connector). */
export type WebRemoteStatusParams = Record<string, unknown>;

/** `web.remote.status` result. */
export interface WebRemoteStatusResult {
  /** The access link with its token (token mode, listening). Treat it like a password: anyone with it drives this machine; rotate it with web.remote.rotateToken. */
  accessUrl?: string | null;
  /** web.remote.enabled: the listener opens at daemon start. */
  enabled: boolean;
  /** Why it is not listening, if it should. */
  error?: string | null;
  /** Bound address (or the configured one when not listening). */
  host: string;
  /** Addresses other machines open (http://<lan-ip>:<port>/web/). */
  listenUrls?: string[];
  /** The external listener is open now. */
  listening: boolean;
  /** settings web.remote.maxMode (1.55.0): the widest mode a remote web login may use. It cannot raise a session or a job above it, nor create, prompt, steer or run one already above it: jarvis_person_only with details {reason: 'mode_raise', max: <this value>}. 'auto' is no limit. A local person changes it with settings.set; it applies at once. It stops unattended runs, not the holder of the link, who still answers each approval. */
  maxMode?: "plan" | "accept" | "auto";
  /** 'token': the access link (a web access token in ?t=, traded for a cookie on the first request) opens the page; 'password': a username and password are set and the login page is required — the link alone is not enough. */
  mode: "token" | "password";
  /** settings.json says otherwise than what runs (enabled/host/port/username): the next daemon start will differ. web.remote.listen applies at once and can save. */
  needsRestart?: boolean;
  /** A password is stored (scrypt hash, credentials.json). */
  passwordSet: boolean;
  /** The listener speaks plain HTTP. */
  plainHttp?: boolean;
  /** Bound port (or the configured one). */
  port: number;
  /** Scheduled jobs a remote web login created and that still exist (job.list rows with createdBy 'remote_login', 1.55.0): they keep running after the login ends. */
  remoteJobs?: number;
  /** 1.55.0: what remote web logins left that keeps acting after the login ends: jobs, MCP servers and skills marked as theirs. The marks are inside files the agent's shell could rewrite: a count, not a guarantee. */
  remoteLeft?: {
    /** Scheduled jobs with createdBy 'remote_login' (as remoteJobs). */
    jobs?: number;
    /** MCP server entries marked savedBy 'remote_login' (mcp.add, mcp.update, settings.set mcp.servers), in the global .mcp.json and settings mcp.servers. */
    mcpServers?: number;
    /** Global skills a remote web login saved (skill.write, skill.create, skill.learn, /skill create|learn). Memory entries are not counted (they carry no such mark). */
    skills?: number;
  };
  /** Open browser sessions through the listener. */
  sessions?: number;
  /** 1.55.0: as system.info settingsDegraded. */
  settingsDegraded?: string[];
  /** Turns running now (a stop or restart would cut their watchers). */
  turnsRunning?: number;
  /** Login name; empty in access-link mode. */
  username?: string;
  /** The plain-HTTP warning to show. */
  warning?: string | null;
}

/** `web.remote.stop` params. Remote web access (1.54.0): close the external listener; its sessions end. */
export interface WebRemoteStopParams {
  /** Also set web.remote.enabled false. */
  save?: boolean;
}

/** `web.remote.stop` result. */
export interface WebRemoteStopResult {
  /** The access link with its token (token mode, listening). Treat it like a password: anyone with it drives this machine; rotate it with web.remote.rotateToken. */
  accessUrl?: string | null;
  /** web.remote.enabled: the listener opens at daemon start. */
  enabled: boolean;
  /** Why it is not listening, if it should. */
  error?: string | null;
  /** Bound address (or the configured one when not listening). */
  host: string;
  /** Addresses other machines open (http://<lan-ip>:<port>/web/). */
  listenUrls?: string[];
  /** The external listener is open now. */
  listening: boolean;
  /** settings web.remote.maxMode (1.55.0): the widest mode a remote web login may use. It cannot raise a session or a job above it, nor create, prompt, steer or run one already above it: jarvis_person_only with details {reason: 'mode_raise', max: <this value>}. 'auto' is no limit. A local person changes it with settings.set; it applies at once. It stops unattended runs, not the holder of the link, who still answers each approval. */
  maxMode?: "plan" | "accept" | "auto";
  /** 'token': the access link (a web access token in ?t=, traded for a cookie on the first request) opens the page; 'password': a username and password are set and the login page is required — the link alone is not enough. */
  mode: "token" | "password";
  /** settings.json says otherwise than what runs (enabled/host/port/username): the next daemon start will differ. web.remote.listen applies at once and can save. */
  needsRestart?: boolean;
  /** A password is stored (scrypt hash, credentials.json). */
  passwordSet: boolean;
  /** The listener speaks plain HTTP. */
  plainHttp?: boolean;
  /** Bound port (or the configured one). */
  port: number;
  /** Scheduled jobs a remote web login created and that still exist (job.list rows with createdBy 'remote_login', 1.55.0): they keep running after the login ends. */
  remoteJobs?: number;
  /** 1.55.0: what remote web logins left that keeps acting after the login ends: jobs, MCP servers and skills marked as theirs. The marks are inside files the agent's shell could rewrite: a count, not a guarantee. */
  remoteLeft?: {
    /** Scheduled jobs with createdBy 'remote_login' (as remoteJobs). */
    jobs?: number;
    /** MCP server entries marked savedBy 'remote_login' (mcp.add, mcp.update, settings.set mcp.servers), in the global .mcp.json and settings mcp.servers. */
    mcpServers?: number;
    /** Global skills a remote web login saved (skill.write, skill.create, skill.learn, /skill create|learn). Memory entries are not counted (they carry no such mark). */
    skills?: number;
  };
  /** Open browser sessions through the listener. */
  sessions?: number;
  /** 1.55.0: as system.info settingsDegraded. */
  settingsDegraded?: string[];
  /** Turns running now (a stop or restart would cut their watchers). */
  turnsRunning?: number;
  /** Login name; empty in access-link mode. */
  username?: string;
  /** The plain-HTTP warning to show. */
  warning?: string | null;
}

/** `web.search` params. Web search for a browser host (1.11.0): the web_search tool's provider chain, settings, caps and timeouts, for the host's own fallback when its search page is blocked. Browser host clients (with a clientId) only; 'unavailable' with details.reason when no provider can answer. Results are untrusted web content. */
export interface WebSearchParams {
  /** How many results, 1-20 (default 10). */
  num?: number;
  /** What to search for. */
  query: string;
}

/** `web.search` result. */
export interface WebSearchResult {
  /** The search provider that answered, e.g. 'ddgs'. */
  provider: string;
  results?: ({
    /** Empty when the provider gives none. */
    snippet?: string;
    title: string;
    url: string;
  })[];
}

/** `web.tunnel.install` params. Download the pinned, checksummed tunnel binary into SNOWPEA_HOME/bin (1.73.0). */
export interface WebTunnelInstallParams {
  /** Default: the configured provider. */
  provider?: string | null;
}

/** `web.tunnel.install` result. */
export interface WebTunnelInstallResult {
  /** Resolved tunnel program path, if found. */
  binary?: string | null;
  error?: string | null;
  /** Shown instead when no checksum is pinned for the platform. */
  installCommand?: string | null;
  /** web.tunnel.install has a pinned download for this platform. */
  installable?: boolean;
  /** Where the binary was put. */
  installedPath?: string;
  /** off, cloudflare-quick, cloudflare or ngrok. */
  provider?: string;
  /** Restarts since it was started. */
  restarts?: number;
  state?: "off" | "starting" | "running" | "restarting" | "error";
  /** A token for the provider is stored (null: none needed). */
  tokenSet?: boolean | null;
  /** The public URL once running. */
  url?: string | null;
}

/** `web.tunnel.setToken` params. Store the ngrok authtoken or Cloudflare tunnel token; local human only (1.73.0). */
export interface WebTunnelSetTokenParams {
  provider: "cloudflare" | "ngrok";
  /** Never echoed; dropped from validation error details. */
  token: string;
}

/** `web.tunnel.setToken` result. */
export interface WebTunnelSetTokenResult {
  /** Resolved tunnel program path, if found. */
  binary?: string | null;
  error?: string | null;
  /** Shown instead when no checksum is pinned for the platform. */
  installCommand?: string | null;
  /** web.tunnel.install has a pinned download for this platform. */
  installable?: boolean;
  /** off, cloudflare-quick, cloudflare or ngrok. */
  provider?: string;
  /** Restarts since it was started. */
  restarts?: number;
  state?: "off" | "starting" | "running" | "restarting" | "error";
  /** A token for the provider is stored (null: none needed). */
  tokenSet?: boolean | null;
  /** The public URL once running. */
  url?: string | null;
}

/** `web.tunnel.start` params. Start the tunnel; needs web.remote.enabled and a web password (1.73.0). */
export interface WebTunnelStartParams {
  /** Override web.remote.tunnel.provider for this start. */
  provider?: "cloudflare-quick" | "cloudflare" | "ngrok" | null;
  /** Also store it as the provider setting. */
  save?: boolean;
}

/** `web.tunnel.start` result. */
export interface WebTunnelStartResult {
  /** Resolved tunnel program path, if found. */
  binary?: string | null;
  error?: string | null;
  /** Shown instead when no checksum is pinned for the platform. */
  installCommand?: string | null;
  /** web.tunnel.install has a pinned download for this platform. */
  installable?: boolean;
  /** off, cloudflare-quick, cloudflare or ngrok. */
  provider?: string;
  /** Restarts since it was started. */
  restarts?: number;
  state?: "off" | "starting" | "running" | "restarting" | "error";
  /** A token for the provider is stored (null: none needed). */
  tokenSet?: boolean | null;
  /** The public URL once running. */
  url?: string | null;
}

/** `web.tunnel.status` params. Tunnel provider, state and public URL (1.73.0, webTunnel). */
export type WebTunnelStatusParams = Record<string, unknown>;

/** `web.tunnel.status` result. */
export interface WebTunnelStatusResult {
  /** Resolved tunnel program path, if found. */
  binary?: string | null;
  error?: string | null;
  /** Shown instead when no checksum is pinned for the platform. */
  installCommand?: string | null;
  /** web.tunnel.install has a pinned download for this platform. */
  installable?: boolean;
  /** off, cloudflare-quick, cloudflare or ngrok. */
  provider?: string;
  /** Restarts since it was started. */
  restarts?: number;
  state?: "off" | "starting" | "running" | "restarting" | "error";
  /** A token for the provider is stored (null: none needed). */
  tokenSet?: boolean | null;
  /** The public URL once running. */
  url?: string | null;
}

/** `web.tunnel.stop` params. Stop the tunnel (1.73.0). */
export interface WebTunnelStopParams {
  /** Also store provider 'off' / autoStart false. */
  save?: boolean;
}

/** `web.tunnel.stop` result. */
export interface WebTunnelStopResult {
  /** Resolved tunnel program path, if found. */
  binary?: string | null;
  error?: string | null;
  /** Shown instead when no checksum is pinned for the platform. */
  installCommand?: string | null;
  /** web.tunnel.install has a pinned download for this platform. */
  installable?: boolean;
  /** off, cloudflare-quick, cloudflare or ngrok. */
  provider?: string;
  /** Restarts since it was started. */
  restarts?: number;
  state?: "off" | "starting" | "running" | "restarting" | "error";
  /** A token for the provider is stored (null: none needed). */
  tokenSet?: boolean | null;
  /** The public URL once running. */
  url?: string | null;
}

/** `web.tunnel.unlock` params. Re-enter the web password to unlock terminals on a tunnel connection (1.73.0). */
export interface WebTunnelUnlockParams {
  password: string;
}

/** `web.tunnel.unlock` result. */
export interface WebTunnelUnlockResult {
  unlocked?: boolean;
}

/** `workspace.add` params. Add a project folder (1.47.0). */
export interface WorkspaceAddParams {
  /** Folder to add; an existing workspace for it is returned. */
  path: string;
  /** Name; the folder's name when omitted. */
  title?: string | null;
}

/** `workspace.add` result. */
export interface WorkspaceAddResult {
  /** The workspace now. */
  workspace?: {
    /** UTC ISO-8601. */
    createdAt: string;
    /** Workspace id. */
    id: string;
    /** Canonical folder path; sessions whose workdir resolves here belong. */
    path: string;
    /** Order in the sidebar, 0 first. */
    position?: number;
    /** Conversations in it, archived ones not counted. */
    sessions?: number;
    /** Name shown in the sidebar. */
    title: string;
  } | null;
}

/** `workspace.list` params. Project folders in sidebar order, each with its conversation count (1.47.0, capability 'workspaces'). */
export interface WorkspaceListParams {
  /** Registered remote machine id (1.76.0, remoteMachines); omit for this computer. */
  machine?: string | null;
}

/** `workspace.list` result. */
export interface WorkspaceListResult {
  /** In sidebar order. */
  workspaces?: ({
    /** UTC ISO-8601. */
    createdAt: string;
    /** Workspace id. */
    id: string;
    /** Canonical folder path; sessions whose workdir resolves here belong. */
    path: string;
    /** Order in the sidebar, 0 first. */
    position?: number;
    /** Conversations in it, archived ones not counted. */
    sessions?: number;
    /** Name shown in the sidebar. */
    title: string;
  })[];
}

/** `workspace.remove` params. Remove a folder from the sidebar; its conversations stay (1.47.0). */
export interface WorkspaceRemoveParams {
  /** Workspace id. */
  id: string;
}

/** `workspace.remove` result. */
export interface WorkspaceRemoveResult {
  /** True when the call succeeded. */
  ok?: boolean;
}

/** `workspace.rename` params. Rename one (1.47.0). */
export interface WorkspaceRenameParams {
  /** Workspace to rename. */
  id: string;
  /** New name. */
  title: string;
}

/** `workspace.rename` result. */
export interface WorkspaceRenameResult {
  /** The workspace now. */
  workspace?: {
    /** UTC ISO-8601. */
    createdAt: string;
    /** Workspace id. */
    id: string;
    /** Canonical folder path; sessions whose workdir resolves here belong. */
    path: string;
    /** Order in the sidebar, 0 first. */
    position?: number;
    /** Conversations in it, archived ones not counted. */
    sessions?: number;
    /** Name shown in the sidebar. */
    title: string;
  } | null;
}

/** `workspace.reorder` params. Set the sidebar order (1.47.0). */
export interface WorkspaceReorderParams {
  /** Workspace ids in the order wanted; the rest follow. */
  ids: string[];
}

/** `workspace.reorder` result. */
export interface WorkspaceReorderResult {
  /** In sidebar order. */
  workspaces?: ({
    /** UTC ISO-8601. */
    createdAt: string;
    /** Workspace id. */
    id: string;
    /** Canonical folder path; sessions whose workdir resolves here belong. */
    path: string;
    /** Order in the sidebar, 0 first. */
    position?: number;
    /** Conversations in it, archived ones not counted. */
    sessions?: number;
    /** Name shown in the sidebar. */
    title: string;
  })[];
}

// ---------------------------------------------------------------------------
// Event payloads
// ---------------------------------------------------------------------------

/** `approval.pending` notification payload. */
export interface ApprovalPendingPayload {
  /** The session's owning client (addendum 8). A browser profile shows only its own cards and those with null. */
  hostToolsFrom?: string | null;
  /** 1.55.0: set only on the re-announcement to the asking connection after its reply was refused; the request is still open. */
  refused?: {
    /** The error code the reply earned: 'jarvis_person_only'. */
    code: string;
    /** Human-readable detail. */
    message: string;
    /** As the RPC error's details.reason: 'person_only', or 'mode_raise' for a question of kind 'mode'. 1.61.0 (browserPersonApprovals), a browser's allow of a person-only approval: 'browser_unconfirmed' (not actor 'person' with personConfirm 'window'), 'browser_legacy' (clientVersion before 0.4.0), 'browser_remote' (a remote web login or a peer that is not this machine), 'browser_not_owner' (not a session it owns, hosts or opened, nor its asker; a subagent's counts by its parents) or 'browser_not_allowed' (not a security ask: delegation_set, a mode raise, a schedule, tmux.adopt, an external CLI's or a Jarvis-routed request). */
    reason: string;
  } | null;
  /** The request now in the shared queue. */
  request: {
    /** Arguments it wants to use. */
    args?: Record<string, unknown>;
    /** True when the call's arguments held characters a surface would strip or that change how text reads (C0/C1 controls, escape sequences, NUL, bidi and invisible format characters) (1.53.0). args then shows them written out (a backslash escape such as x9d or u202e); what runs is the raw text. Such a request is never remembered or cached, and the delegation engine reports it in every guarded class (rule exec:opaque:control-chars). */
    argsEscaped?: boolean | null;
    /** 1.61.0: the call is blocked (on the block list, a protected path, snowpea's own controls or the security lists) and core puts it to the person instead of refusing it outright. Such a request is personOnly and neverDelegable, routed to the person, never cached or remembered: an allow applies to this call only (scope 'once'). reason is then 'on your block list', 'touches a protected folder' or "touches snowpea's own controls" and note carries the sentence. Not asked (refused with security_blocked as before) in a run with nobody present (a scheduled job, a Jarvis task) and for a read of the daemon's token or address or of saved logins (credentials, MCP logins, external CLI logins). Null otherwise. */
    blocked?: {
      /** What blocked it: 'commands:<preset>', 'paths:<preset>', 'custom' (your own pattern or path) or 'security' (snowpea's own controls or the security lists). */
      by: string;
      /** 'command' (a blocked command), 'path' (a protected path), 'control' (snowpea's own control files) or 'settings' (the security lists themselves). */
      kind?: string | null;
      /** What matched: the command text or the path. */
      match?: string | null;
      /** Why, in plain words, in the session's language. */
      why: string;
    } | null;
    /** For patch and write_file: the unified diff the call would write, computed without writing (1.29.0). Null for other tools, for a call that would fail, or when the diff is over 200 KB. */
    diff?: string | null;
    /** Set when the call comes from an external CLI session snowpea hosts (1.53.0); sessionId is then 'ext:<cli>:<id>' and the answer goes back to that CLI. Such a request is never sent as approval.request to a connection: it waits in the shared queue and is announced as approval.pending (with route) to every authenticated surface, listed by approval.list and answered with approval.respond. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Set when the prompt was read off the person's tmux pane (1.56.0, externalTmux): the CLI asked in its terminal, not on a wire. An answer is sent there as the CLI's own key, and only while the same prompt is still on screen; tool/args are the pending call the CLI's transcript names, or tool 'terminal.prompt' with args {question} (then personOnly). */
    externalTerminal?: {
      /** tmux pane id the answer key is sent to. */
      pane: string;
      /** The prompt as shown: plain, clipped, untrusted text. */
      text: string;
    } | null;
    /** For 'outside_project': the folder a 'project' or 'always' answer allows writes into from then on (kept with the owner's global rules, never in the project), and a 'session' answer for this session (1.30.0). Null when that folder would be too wide (a filesystem root, the home folder, or above the project): every answer then covers this call only. */
    folder?: string | null;
    /** Why this is asked whatever the mode (1.24.0): 'agent-switch' for a call in the rest of a turn session.setAgent {guardTurn} guarded. Such an answer is never remembered. */
    guard?: string | null;
    /** M90 (jarvisPrecedents): Jarvis handed this request to the person with its summary and recommendation (request_escalate). Show it labelled as Jarvis's beside the unchanged request; the person's answer goes to the agent as theirs. Null otherwise. */
    jarvisRecommendation?: {
      /** UTC ISO time Jarvis wrote it. */
      at: string;
      /** What Jarvis recommends (at most 300 characters). */
      recommendation: string;
      /** Jarvis's one-paragraph summary (at most 600 characters). */
      summary: string;
      /** Why (at most 300 characters). */
      why?: string | null;
    } | null;
    /** 1.68.0 (jobApprovals): the request comes from a run of this scheduled job (a routine), with nobody watching: it is in the shared queue (approval.pending to every surface, the messenger's private chat when one is bound) and waits settings scheduler.approvalTimeoutSec (or the job's approvalTimeoutSec). The card may offer scope 'task': remembered for this job across its runs (JobInfo.grants). Null otherwise. */
    job?: {
      /** The job's id (job.list jobId). */
      id: string;
      /** Its short name, else the start of its task. */
      title?: string | null;
    } | null;
    /** True when only a person may decide this request (1.54.0): it is personOnly, or the delegation engine classifies it 'never' (snowpea's own settings and secrets, the snowpea CLI, delegation changes, …), or the security lists cannot check it. Clients label it "always asks you". Null otherwise; additive and informational: core enforces it whatever the client shows. */
    neverDelegable?: boolean | null;
    /** Extra warning shown with the prompt, e.g. "modifies snowpea configuration". */
    note?: string;
    /** With reasonCode: the resolved absolute paths concerned (1.30.0). */
    paths?: string[] | null;
    /** True on a request only a person may answer (1.53.0): Jarvis's delegation_set proposal (tool 'delegation_set', args {scope, target, level, allow, expiresAt, note}, from the Jarvis session). Answered with approval.respond {decision, scope: 'once'}: 'allow' only from a person's connection (else jarvis_person_only); 'deny' from anyone who sees it. 1.61.0: also a blocked call put to the person (blocked); a local browser 0.4.0+ may allow a security ask (blocked or reason set) of its own session with actor 'person' and personConfirm 'window' (capability browserPersonApprovals). */
    personOnly?: boolean | null;
    /** M90 (jarvisProposals): the request is a Jarvis proposal (tool 'proposal', personOnly true); draw its card from this. A client that does not know it shows the generic person-only card, which still confirms or declines it. Null otherwise. */
    proposal?: {
      /** The card's buttons, in order. */
      actions?: ({
        /** 'confirm' (approval.respond decision 'allow'), 'decline' (decision 'deny'), 'later' (decision 'deny' with action 'later': not a decline, the proposal may come back), 'open_window' / 'open_remote' (decision 'allow' with that action; the browser login hand-off, P3). */
        id: "confirm" | "decline" | "later" | "open_window" | "open_remote";
        /** Button text, server-written in ApprovalProposal.locale. */
        label: string;
        /** True for a confirm-like action (only a person: the bound person on a messenger); false for decline and later, which anyone who sees the card may press. */
        personOnly: boolean;
      })[];
      /** When it lapses unanswered (UTC ISO; 24 h after it was made). An expired proposal is neither declined nor confirmed. */
      expiresAt: string;
      /** The proposal's id (jarvis.proposal.list), 'pp-…'. */
      id: string;
      /** What the proposal changes. */
      kind: "preset_connect" | "project_expose" | "briefing" | "browser_login" | "onboarding_notify" | "browser_private_host" | "credential_confirm" | "credential_request" | "mcp_probe" | "decision_record" | "mcp_action" | "standing_order";
      /** Server-written facts: what changes, where. */
      lines?: string[];
      /** Only a person at this machine confirms it (an app, the TUI or the local web page): a remote web login and a messenger may decline or press 'later' only (jarvis_person_only, details.reason 'local_only'). */
      localOnly?: boolean;
      /** The language of title, lines and labels. */
      locale?: string;
      /** Jarvis's own words (at most 300 characters): show as 'Jarvis says: …', quoted, never as markup. */
      note?: string | null;
      /** A picker: confirm applies the rows given by approval.respond choices (indexes into this list), or the picked ones when choices is left out. Null: no picker. */
      options?: ({
        /** A second, smaller line. */
        detail?: string | null;
        /** Server-written row text. */
        label: string;
        /** Picked when the card opens; a confirm without choices takes these. */
        picked?: boolean;
      })[] | null;
      /** Where secrets are entered; never in a chat. */
      secureLink?: {
        /** Desktop deep link, e.g. snowpea://settings/jarvis/connect/google. */
        deepLink?: string | null;
        /** 'settings': a settings page; 'remoteView': the login hand-off view (P3). */
        kind: "settings" | "remoteView";
        /** The step can only be finished at the PC. */
        localOnly?: boolean;
        /** Web path, e.g. /web/#/settings/jarvis/connect/google; a client prefixes its own origin (the tunnel URL for a remote login). */
        webPath?: string | null;
      } | null;
      /** Server-written heading, in locale. */
      title: string;
    } | null;
    /** Why core put this request to the person whatever the mode (1.54.0): 'cannot be checked against your block list' when the security lists are set and part of the call cannot be seen (a program only the shell knows, eval of a variable, a pipe into a shell, a path only the shell knows). Such a request is personOnly, routed to the person, never cached or remembered. Null otherwise. 1.55.0 (security review 6) adds two values: 'acts on snowpea's own controls' (the line runs snowpea's own CLI or code, or changes snowpea's own hooks, plugins, skills, commands or agents: asked in every mode, whatever the lists and settings say) and 'cannot tell what this code changes' (only code the check cannot resolve is in the way; security.unknownCode: 'allow' switches this one off). note carries the sentence for the person. */
    reason?: string | null;
    /** Why a call is asked by what it touches (1.30.0): 'config' (snowpea settings), 'secret' (a credential or key file), 'outside_project' (a write outside the session's project). 1.61.0, with blocked: 'blocked_command' (a command on the block list, the person's own patterns included), 'blocked_path' (a protected path) or 'blocked_control' (snowpea's own control files or the security lists themselves). Null for an ordinary ask. */
    reasonCode?: string | null;
    /** For a shell command (1.34.0, capability 'shellRemember'): the rule a 'project' or 'always' answer would store. Null when only 'once' (or 'session') can be given: a compound or complex line (; && || | & backticks $ redirects, heredocs, an env-var prefix, unquoted subshells or globs), a program named by a path or with non-ASCII letters, an argument that runs a command (--upload-pack, -c, --exec, rg --pre, …), sudo/su/doas, rm/dd/chmod/kill and the like, shells, interpreters and editors, network tools, npx-style package runners, git push/reset/clean/rm/fetch/pull/clone and other history rewrites, onceOnly args, an agent-switch guard, any reasonCode, and every non-shell call. Core keeps a 'project'/'always' answer to a shell request with a null remember to 'once'. Stored shell rules only ever match one such plain command. */
    remember?: {
      /** The same rule for people, e.g. 'git status …'. */
      display: string;
      /** 1.57.0: true for a compound line (one holding ; & | < > ` $( or a newline): 'allow for this session' remembers only this exact line (whitespace normalised) run in this folder, for this session, in memory; 'project'/'always' answers apply as 'session'. pattern is then the escaped line, display the line itself. Null for every other request: a plain command's session answer is unchanged. */
      exactLine?: boolean | null;
      /** 1.57.0: 'script' on a person-only request that asks only because of what the content of script files it runs does (a script grant): a person's allow ('session', or 'project' to keep it; 'always' is kept for the project) is remembered for this exact command (display) and these files as they are now (scripts), and asked again, saying the script changed, as soon as one changes. Never offered to, nor stored from, a remote login, a connector, Jarvis or a messenger. Null otherwise. */
      kind?: "script" | null;
      /** A warning to show with the rule, or null: 'scripts in this project decide what runs' for go run/test, cargo run/test/build, make <target>, npm/pnpm/yarn/bun run <script> (and test/start), uv/poetry/pdm run, pytest, gradle and mvn. Such rules are offered for the project only. */
      note?: string | null;
      /** The allowlist regex a 'project' or 'always' answer stores, e.g. '^git status( .*)?$': the program, its subcommand for subcommand tools, then any arguments. */
      pattern: string;
      /** The remembered answers the card may offer: ['project'], or ['project', 'always'] when the rule cannot write or run anything whatever arguments follow. An 'always' answer to a ['project'] offer is stored for the project. [] for an exact compound line (exactLine): nothing is stored. */
      scopes: ("project" | "always")[];
      /** 1.57.0, kind 'script': the script the command runs. */
      script?: {
        /** Absolute path of the file. */
        path: string;
        /** Hex SHA-256 of its bytes when the person allowed it. */
        sha256: string;
      } | null;
      /** 1.57.0, kind 'script': every file whose content the grant holds to (the script, files it imports, the package.json or Makefile it runs a line of). */
      scripts?: ({
        /** Absolute path of the file. */
        path: string;
        /** Hex SHA-256 of its bytes when the person allowed it. */
        sha256: string;
      })[] | null;
    } | null;
    /** M90 (jarvisPrecedents, hotfix 0.2.113): whether a person's answer may also be remembered as a decision record (the same check respond's remember makes). False while Jarvis mode is off or the session is not shared with Jarvis (Jarvis could not use the record), and for a person-only, guarded or secret request, a browser session's or Jarvis's own, an approval the engine does not judge 'risky', or one matching the person's alwaysAsk patterns: offer no "Remember" step then. Kept current while the request waits (approval.list / question.list work it out when listed). Null from an older daemon or when it could not tell; a client then uses its own rules and Jarvis's state. */
    rememberable?: boolean | null;
    /** Id to answer with approval.respond. */
    requestId: string;
    /** Risk hint for the UI. */
    risk?: string;
    /** Who the delegation engine routed it to while Jarvis mode is on (1.53.0): person (wait for a human, as before), jarvis (the Jarvis session decides; a person may still answer first) or auto (allowed by the engine, shown for the record). Null when Jarvis mode is off. */
    route?: "person" | "jarvis" | "auto" | null;
    /** Scope the UI should preselect. */
    scopeHint?: "once" | "session" | "project" | "always" | "site" | "task";
    /** Session whose turn is blocked. */
    sessionId: string;
    /** Origin (scheme://host) a 'site' scope would store the answer for (1.6.0). */
    site?: string | null;
    /** Seconds before the request is dropped as unanswered; 0 means no limit (1.35.0: a TUI or desktop session waits for its person). */
    timeoutSec?: number;
    /** Tool the model wants to run. */
    tool: string;
    /** With reason (1.57.0, m21): what snowpea could not check, part by part — which simple command of the line, in which script file and line when the cause is inside a script, the reason id and a sentence for the person in the session's language. Null on an ordinary ask. Additive and informational. */
    uncheckedWhy?: ({
      /** The script file it is in; absent when on the line itself. */
      file?: string | null;
      /** 1-based line in that file, when known. */
      line?: number | null;
      /** The simple command it is about, as written (clipped). */
      part: string;
      /** The reason id (unknown-path, dynamic-program, env-code:NAME, snowpea-cli, script-missing, code:…). */
      reason: string;
      /** Why, in plain words, in the session's language. */
      text: string;
    })[] | null;
  };
}

/** `approval.resolved` notification payload. */
export interface ApprovalResolvedPayload {
  /** M90 (jarvisProposals): the proposal card's action that settled it ('later', 'open_window', 'open_remote'); null for a plain confirm or decline. */
  action?: "confirm" | "decline" | "later" | "open_window" | "open_remote" | null;
  /** Surface or user that answered. Since 1.53.0 also 'jarvis' (the Jarvis session decided within its delegation), 'jarvis:auto' (the delegation engine allowed a safe request without a model call) and 'rerouted' (with outcome 'withdrawn'). */
  by: string;
  /** The decision that was recorded; null only with outcome 'withdrawn' (1.53.0). */
  decision?: "allow" | "deny" | null;
  /** 'withdrawn' (1.53.0, security review 3): the request is no longer this connection's to show — sent only to a browser connection when a request it showed was routed to Jarvis. Nothing was decided; stop showing it. If it is routed back to the person the browser gets approval.pending again. */
  outcome?: "withdrawn" | null;
  /** Request that was resolved. */
  requestId: string;
  /** The scope actually applied (1.54.0): once, session, project, always or site — after core's rules (a browser's unmarked widening reply, a person-only request, a shell line with no safe rule are kept to 'once'). Null for a deny and with outcome 'withdrawn'. */
  scope?: "once" | "session" | "project" | "always" | "site" | "task" | null;
}

/** `approval.route.changed` notification payload. */
export interface ApprovalRouteChangedPayload {
  /** As ApprovalPendingNotification.hostToolsFrom. */
  hostToolsFrom?: string | null;
  /** With reason 'escalated': Jarvis's summary and recommendation (M90). */
  jarvisRecommendation?: {
    /** UTC ISO time Jarvis wrote it. */
    at: string;
    /** What Jarvis recommends (at most 300 characters). */
    recommendation: string;
    /** Jarvis's one-paragraph summary (at most 600 characters). */
    summary: string;
    /** Why (at most 300 characters). */
    why?: string | null;
  } | null;
  /** jarvis_enabled (it was waiting when Jarvis mode came on and has just been routed), jarvis_disabled (routing ended), paused (the person took the session back or typed in it: Jarvis's requests there are the person's), resumed (handed back, or the quiet time ran out: routed again), budget (Jarvis's allowance ran out), declined (Jarvis's turn ended without deciding it), refused (the engine refused Jarvis's or its own decision, e.g. on a re-check). 1.56.0 (jarvisSessionSwitch): session_on (the session's Jarvis switch was turned on while it waited: routed as if it had just been asked), session_off (the switch was turned off: route null, the person's as with Jarvis mode off). M90 (jarvisPrecedents): escalated (Jarvis handed it to the person with jarvisRecommendation). */
  reason: "jarvis_enabled" | "jarvis_disabled" | "paused" | "resumed" | "budget" | "declined" | "refused" | "session_on" | "session_off" | "escalated";
  /** The waiting request. */
  requestId: string;
  /** The new route; null when Jarvis mode went off (no routing). */
  route: "person" | "jarvis" | "auto" | null;
  /** Its session; 'ext:<cli>:<id>' for an external session's approval. */
  sessionId: string;
}

/** `audio.install.progress` notification payload. */
export interface AudioInstallProgressPayload {
  /** Bytes transferred so far. */
  bytesDone?: number | null;
  /** Total bytes, from Content-Length when the server sends one. */
  bytesTotal?: number | null;
  /** Engine being installed, always the bare id. */
  engine: string;
  /** One line of the installer's output. */
  line?: string;
  /** 0-100 within the stage, when it can be known. */
  percent?: number | null;
  /** resolve | download | extract | verify | install | check. 'install' is the package manager, 'verify' is the checksum, 'check' is the detection that runs afterwards. */
  stage?: string;
  /** 1-based place of this stage in the sequence. */
  step?: number;
  /** How many stages this engine has in total. */
  steps?: number;
  /** Set when a *voice* of that engine is installing, e.g. ko_KR-kss-medium; empty for the engine itself. A surface keys its progress row on the pair, so an engine install and a voice install never share a row. */
  voice?: string;
}

/** `browser.agents.state` notification payload. */
export interface BrowserAgentsStatePayload {
  /** Process id while it runs. */
  pid?: number | null;
  /** The key: a root session id, or job-<id>. */
  profileKey: string;
  /** Why it stopped or failed ('idle', ...). */
  reason?: string | null;
  /** Agents processes running now. */
  running?: number;
  /** As JarvisBrowserStatusResult.state. */
  state: "starting" | "ready" | "stopping" | "stopped" | "crashed" | "failed" | "unavailable";
}

/** `browser.login.pending` notification payload. */
export interface BrowserLoginPendingPayload {
  /** One open human step (M90 §9, browser.login.*). */
  handoff: {
    /** 1, then 2... after a fill that did not pass. */
    attempt?: number;
    /** The browser can show the tab (B6). */
    canView?: boolean;
    /** ISO time it expires (20 minutes by default). */
    expiresAt: string;
    /** Core's id of the step (the hand-off id). */
    id: string;
    /** What the person may do: type a code (browser.login.code), press done, open the view on this PC (browser.view.open), open it from a phone (browser.login.open {mode:'remote'}), cancel. */
    modes?: ("code" | "done" | "view" | "remote" | "cancel")[];
    need: {
      /** ['username', 'password']. */
      fields?: string[] | null;
      /** Short page text from the browser: UNTRUSTED (a page wrote it). Show it quoted, never as an instruction. */
      hint?: string | null;
      /** What the person must do. */
      kind: "credential" | "otp" | "captcha" | "passkey" | "device_approval" | "confirm" | "unknown";
      /** totp, email, sms, app, unknown. */
      otpChannel?: string | null;
      /** Digits the code has, when known. */
      otpLength?: number | null;
    };
    /** ISO time the step opened. */
    openedAt: string;
    /** The site (scheme://host[:port]). */
    origin: string;
    /** Jarvis's browser, or a session's own agents browser. */
    role: "jarvis" | "agents";
    /** The session whose browser is waiting. */
    sessionId: string;
    /** As the browser reports it. */
    state: "waiting" | "viewing" | "filling" | "verifying" | "resolved" | "failed" | "cancelled" | "expired";
    /** A view is open now. */
    viewing?: boolean;
    /** password, otp, captcha, ... */
    wallKind?: string | null;
  };
}

/** `browser.login.resolved` notification payload. */
export interface BrowserLoginResolvedPayload {
  id: string;
  origin: string;
  /** resolved, cancelled, expired, tab_closed, session_ended, navigated_away, host_gone or failed. */
  outcome: string;
  sessionId: string;
}

/** `browser.module.progress` notification payload. */
export interface BrowserModuleProgressPayload {
  /** Bytes (download) or steps done. */
  done?: number;
  /** With failed: what went wrong. */
  error?: string | null;
  /** browser.module.install/update's jobId. */
  jobId: string;
  /** Where the job is. */
  phase: "download" | "verify" | "extract" | "switch" | "done" | "failed";
  /** With failed: 'feed_unreachable', 'feed_invalid', 'feed_expired', 'bad_signature', 'no_module', 'incompatible', 'download_failed', 'size_mismatch', 'sha_mismatch', 'unsafe_archive', 'unsupported_archive', 'bad_module', 'bad_signature_os', 'smoke_failed', 'exists', 'unsafe_path', 'busy', 'not_installed'. */
  reason?: string | null;
  /** With done: 'installed', 'pending_restart_of_browser' (switches when no module process runs), 'staged' (switches at the next daemon start), 'already', 'current'. */
  result?: string | null;
  /** With done: --version-json's sandbox. */
  sandbox?: string | null;
  /** Of this many. */
  total?: number;
  /** The module version. */
  version?: string | null;
}

/** `browser.view.ended` notification payload. */
export interface BrowserViewEndedPayload {
  /** stopped, idle, step_closed, tab_closed, navigation_refused (the step stays open), pay_quiet (a payment page), answered (an answer to the step ended it), replaced, host_gone or closed. */
  reason: string;
  viewId: string;
}

/** `browser.view.frame` notification payload. */
export interface BrowserViewFramePayload {
  /** Base64 JPEG (at most 200 KB decoded). */
  data: string;
  height: number;
  seq: number;
  viewId: string;
  width: number;
}

/** `commands.changed` notification payload. */
export interface CommandsChangedPayload {
  /** The command table as it stands now. */
  commands?: ({
    /** JSON Schema for the argument string. */
    argsSchema?: Record<string, unknown>;
    /** The layout it was written for (1.52.0): snowpea, claude (Claude Code format) or codex (Codex format). */
    format?: "snowpea" | "claude" | "codex";
    /** Command name without the leading slash. */
    name: string;
    /** Where the command came from. */
    source?: string;
    /** One-line description shown in /help. */
    summary: string;
  })[];
  /** Why the table changed. */
  reason?: string;
}

/** `external.clis.changed` notification payload. */
export interface ExternalClisChangedPayload {
  /** All four, as external.clis would answer now. */
  clis?: ({
    /** agy only: what the CLI's own settings say, which snowpea cannot change per session — asks (prompts are bridged) or auto (it runs without asking; edit work then needs mode 'unrestricted', confirmed by the person). Null for the others. */
    approvalPolicy?: "asks" | "auto" | null;
    /** What works with this version; null when not installed. */
    capabilities?: {
      /** bridged: the CLI's permission prompts become snowpea approvals; degraded: edits are auto-allowed and everything else is blocked (Cursor). */
      approvals: "bridged" | "degraded";
      /** A session open in another terminal can be followed live (else on refresh). */
      liveView: boolean;
      /** Modes it offers. agy has no 'readonly' (its plan mode still writes files); cursor offers readonly (its default), default (edits and sandboxed shell with no prompt: approvals 'degraded') and unrestricted. */
      modes?: ("default" | "readonly" | "unrestricted")[];
      /** external.send during a running turn adds the text to that turn (Codex turn/steer) instead of answering session_busy; the same turnId comes back. */
      steer?: boolean;
      /** Replies stream as message.delta while the CLI writes. */
      streaming: boolean;
      /** external.create {transport: 'tmux'} works: Claude Code only, on Linux/macOS with tmux installed (beta). */
      tmux?: boolean;
    } | null;
    /** jarvis.external.clis.<id>.defaultMode: the mode a new or continued session gets unless one is chosen ('readonly' for cursor). Set only by the person; never 'unrestricted' (that mode comes only from an explicit mode in the person's request). */
    defaultMode?: "default" | "readonly" | "unrestricted";
    /** 1.67.0 (externalModelSwitch): the entry of models the CLI uses when none is chosen, when it says (Codex); null when unknown. */
    defaultModel?: string | null;
    /** The native mode id a new or continued session gets unless one is chosen (defaultMode's mode; never a personOnly one). */
    defaultNativeMode?: string;
    /** jarvis.external.clis.<id>.enabled. */
    enabled?: boolean;
    /** claude, codex, agy or cursor. */
    id: "claude" | "codex" | "agy" | "cursor";
    /** An executable was found (jarvis.external.clis.<id>.path or PATH). */
    installed: boolean;
    /** Model ids external.create {model} accepts, as the CLI lists them without spending tokens. Filled in the background: empty until the CLI answered (then external.clis.changed goes out); empty when it cannot list them. */
    models?: string[];
    /** True once the CLI answered the model listing (models may still be empty: it lists none); false while it has not answered yet, or the CLI is not usable. */
    modelsLoaded?: boolean;
    /** Modes this CLI offers, also when it is not installed (as capabilities.modes): claude and codex all three, agy default|unrestricted, cursor all three. */
    modes?: ("default" | "readonly" | "unrestricted")[];
    /** The CLI's own modes (1.56.0), in the CLI's order: what its installed version offers (discovery decides; a mode its version lacks is not listed). Before discovery or when not installed, the modes every supported version has. */
    nativeModes?: ({
      /** bridged: what it still asks becomes a snowpea approval; none: nothing is. */
      approvals: "bridged" | "none";
      /** Does the CLI stop and ask the person: always (whenever a permission is needed), sometimes (it proceeds alone and asks when unsure), never. */
      asks: "always" | "sometimes" | "never";
      /** The CLI's own id: claude default|acceptEdits|plan|auto|dontAsk|bypassPermissions; codex untrusted|read-only|default|full-access; agy default|accept-edits|auto|plan|dangerously-skip-permissions; cursor ask|plan|agent|yolo. */
      id: string;
      /** The CLI's own name for it, short, not translated. */
      label: string;
      /** What an old client sees in 'mode' for a session in this mode. */
      legacy: "default" | "readonly" | "unrestricted";
      /** Only a person may choose it, with the same gate and ledger entry as 'unrestricted' (a remote web login may not); Jarvis may only ask the person. */
      personOnly: boolean;
      /** How a session in the person's tmux pane (externalTmux) is switched to it: slash (the CLI's slash command), keys (its mode key, Shift+Tab, until the pane shows it), picker (a slash command that opens a list, navigated entry by entry); null: not from snowpea there (grey it out). */
      terminal?: "slash" | "keys" | "picker" | null;
      /** What it may write without asking first or after the person allowed it: none, plan (only its plan or notes file), workspace (the project), anywhere. */
      writes: "none" | "plan" | "workspace" | "anywhere";
    })[];
    /** Absolute executable path pinned at discovery. */
    path?: string | null;
    /** The resolved real path of a jarvis.external.clis.<id>.path override the person has not confirmed yet: it is not run (not even --version) and the CLI shows as not installed until external.clis.confirmPath {cli, path: pendingPath}. Null when there is no override or it is confirmed. */
    pendingPath?: string | null;
    /** Why something does not work, e.g. 'not logged in', 'unsupported version 0.9'. */
    problems?: string[];
    /** Display name, e.g. 'Claude Code'. */
    title: string;
    /** Its --version, when it answered. */
    version?: string | null;
  })[];
}

/** `external.event` notification payload. */
export interface ExternalEventPayload {
  /** A session event kind. */
  kind: string;
  /** Same payload as in session.event. */
  payload?: Record<string, unknown>;
  /** Session it belongs to. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
  /** Its own monotonic sequence. */
  seq: number;
  /** UTC ISO time. */
  ts: string;
  /** Turn it belongs to, when known. */
  turnId?: string | null;
}

/** `external.state` notification payload. */
export interface ExternalStatePayload {
  /** As ExternalSessionRow.approvals, now. */
  approvals: "bridged" | "person" | "degraded" | "none";
  /** As ExternalSessionRow.canSend, now. */
  canSend: boolean;
  /** As ExternalSessionRow.controllable, now (1.56.0). */
  controllable?: "tmux" | null;
  /** As ExternalSessionRow.controlled, now. */
  controlled?: boolean;
  /** With status 'error': why. */
  error?: string | null;
  /** Where its live process is now. */
  host: "none" | "terminal" | "tmux" | "snowpea";
  /** As ExternalSessionRow.mode, now. */
  mode?: "default" | "readonly" | "unrestricted" | null;
  /** As ExternalSessionRow.model, now (1.67.0, externalModelSwitch). */
  model?: string | null;
  /** As ExternalSessionRow.nativeMode, now (1.56.0). */
  nativeMode?: string | null;
  /** Status before. */
  previous?: "idle" | "running" | "error" | null;
  /** Host before. */
  previousHost?: "none" | "terminal" | "tmux" | "snowpea" | null;
  /** Which session. */
  ref: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  };
  /** Status now. */
  status: "idle" | "running" | "error";
  /** As ExternalSessionRow.terminal, now (1.56.0). */
  terminal?: {
    /** tmux: a pane of the person's tmux. pty (1.73.0, externalPty): a terminal session snowpea runs itself (terminalId); pane, session and window are then empty. */
    kind: "tmux" | "pty";
    /** confirmed: the pane shows nativeMode; unconfirmed: snowpea switched it but the pane did not show the new mode; unknown: the pane shows no mode snowpea recognises (mode and nativeMode are then null). */
    modeState?: "confirmed" | "unconfirmed" | "unknown";
    /** tmux pane id, e.g. '%12' (kind tmux). */
    pane?: string;
    /** A permission prompt waiting in the pane, or null. */
    prompt?: {
      /** true: snowpea read it with the CLI's own pattern and asked it as an approval (ApprovalRequest.externalTerminal); false: something waits in the terminal that snowpea does not recognise — nothing is answered for it, the person answers there (external.terminalSnapshot shows the pane). */
      recognised: boolean;
      /** The prompt as shown (recognised only): plain, clipped, untrusted text. */
      text?: string | null;
    } | null;
    /** tmux session name (kind tmux). */
    session?: string;
    /** kind pty: its status. */
    status?: {
      /** Why it is blocked (permission, question, auth). */
      kind?: "permission" | "question" | "auth" | null;
      /** A person has looked since the last done (done/blocked rows). */
      seen?: boolean;
      /** osc (7501), screen (rules or a visible blocker), hook, rules. */
      source?: "osc" | "screen" | "hook" | "rules" | "none";
      /** What the program in the terminal is doing. */
      state: "idle" | "working" | "done" | "blocked" | "error";
      /** Set on entering blocked or error. */
      stuck?: boolean;
      /** Incremented when the root record leaves working. */
      turn?: number;
    } | null;
    /** kind pty: the terminal's id. */
    terminalId?: string | null;
    /** tmux window index (kind tmux). */
    window?: string;
  } | null;
  /** Title, when known. */
  title?: string | null;
  /** With host 'tmux': where. */
  tmux?: {
    /** tmux pane id, e.g. '%3'. */
    pane: string;
    /** tmux session name. */
    session: string;
  } | null;
}

/** `gateway.event` notification payload. */
export interface GatewayEventPayload {
  /** Binding the event belongs to. */
  bindingId: string;
  /** Event kind, e.g. 'message' or 'error'. */
  kind: string;
  /** Kind-specific body. */
  payload?: Record<string, unknown>;
}

/** `guidelines.changed` notification payload. */
export interface GuidelinesChangedPayload {
  /** 'set' (guidelines.set) or 'outside' (an editor outside snowpea). */
  by: "set" | "outside";
  /** SHA-256 of the file now. */
  sha256: string;
}

/** `integration.changed` notification payload. */
export interface IntegrationChangedPayload {
  integrations?: ({
    cli: "claude" | "codex" | "cursor" | "agy";
    /** The CLI itself is on this machine. */
    cliInstalled?: boolean;
    /** Why modified/outdated, one line. */
    detail?: string | null;
    files?: ({
      exists?: boolean;
      /** A file the integration edits. */
      path: string;
    })[];
    label: string;
    /** not-installed, current, outdated or modified. */
    state: "not-installed" | "current" | "outdated" | "modified";
    /** Installed hook version, if any. */
    version?: string | null;
  })[];
}

/** `jarvis.access` notification payload. */
export interface JarvisAccessPayload {
  /** read (transcript or digest), prompt, steer, interrupt, create (a new session), approval or question (answered one). M90 (sessionAside): ask — Jarvis asked the session a status question (session_ask); the summary is 'Jarvis asked: …'. */
  action: "read" | "prompt" | "steer" | "interrupt" | "create" | "approval" | "question" | "ask";
  /** The external session, when it was one. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** The session's owning client (browser host), when it has one. */
  hostToolsFrom?: string | null;
  /** Ledger record id. */
  id: string;
  /** Its project root. */
  project?: string | null;
  /** Session Jarvis read or instructed; 'ext:<cli>:<id>' for an external session (see external). */
  sessionId: string;
  /** One short line: what was read or sent. */
  summary?: string;
  /** UTC ISO time. */
  ts: string;
}

/** `jarvis.agenda.changed` notification payload. */
export interface JarvisAgendaChangedPayload {
  by: "person" | "jarvis";
  id: string;
  operation: "create" | "update" | "close";
}

/** `jarvis.browser.state` notification payload. */
export interface JarvisBrowserStatePayload {
  /** Process id while it runs. */
  pid?: number | null;
  provider?: "snowpea" | "chromium" | "none";
  /** Why it stopped or failed. */
  reason?: string | null;
  /** As JarvisBrowserStatusResult.state. */
  state: "starting" | "ready" | "stopping" | "stopped" | "crashed" | "failed" | "unavailable";
}

/** `jarvis.credential.used` notification payload. */
export interface JarvisCredentialUsedPayload {
  at: string;
  handle: string;
  id: string;
  origin?: string | null;
  /** 'filled', 'submitted', an outcome ('ok', 'wrong_password', 'locked', 'captcha', 'otp_required', 'unknown') or a refusal code (credential_origin_mismatch, insecure, not_password_field, no_field, rate_limited, origin_changed, ...). */
  result: string;
  sessionId: string;
  /** 'username', 'password', 'otp', 'submit' or 'outcome'. */
  step: string;
}

/** `jarvis.decision` notification payload. */
export interface JarvisDecisionPayload {
  /** The decision. */
  entry: {
    /** Engine verdict for an approval. 'never' means never delegable: always the person's to answer (they may still allow it), not blocked. */
    classification?: "safe" | "risky" | "guarded" | "never" | null;
    /** M90: a direct answer by Jarvis (an approval or question it decided): offer 'Correct this' (jarvis.decision.correct). Null otherwise. */
    correctable?: boolean | null;
    /** M90: the person's latest correction of it, when one. */
    correction?: {
      /** UTC ISO time. */
      at: string;
      /** The person's surface. */
      by: string;
      /** The correction's ledger id. */
      id: string;
      /** What the person did with the cited decision record, if any. */
      precedentAction?: "revoke" | "narrow" | "keep" | null;
    } | null;
    /** jarvis (the model, within the engine's options), person, or auto (the engine alone). */
    decidedBy: "jarvis" | "person" | "auto";
    /** 'allow' or 'deny' for an approval; null for other kinds. */
    decision?: string | null;
    /** External session it was for. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** Grant that allowed it, when one did. */
    grantId?: string | null;
    /** With classification 'guarded'. */
    guardedClass?: "deploy" | "outside_destructive" | "secret_send" | null;
    /** Ledger id. */
    id: string;
    /** How prominently clients show it (badge / OS / messenger). */
    importance?: "low" | "normal" | "high" | "urgent";
    /** approval or question answered; continue (a stopped or incomplete turn was resumed); prompt or interrupt sent to the session; escalate (handed to the person); unrestricted (an external session was created, opened or switched to mode 'unrestricted' or, since 1.56.0, another personOnly native mode named in summary — always decidedBy 'person', with external and project). */
    kind: "approval" | "question" | "continue" | "prompt" | "interrupt" | "escalate" | "unrestricted";
    /** M90 (jarvisPrecedents): the decision record ('dr-…') Jarvis cited and the server matched; null when none was cited. */
    precedentId?: string | null;
    /** Project root of that session. */
    project?: string | null;
    /** True on a 'risky' approval the engine judged read-only but would not allow alone (rule 'exec:read-like', 1.53.0): a read-only git form at the project's top level, an inspection from an external CLI's shell, or one with a glob, a recursive or symlink-following option or an expansion. Jarvis decides these at either level, once. */
    readOnly?: boolean | null;
    /** Why, as Jarvis or the engine stated it. */
    reason?: string;
    /** Approval or question id, when one. */
    requestId?: string | null;
    /** The engine rule that matched, e.g. 'exec:git-push' or 'tag:read'. */
    rule?: string | null;
    /** snowpea session it was for. */
    sessionId?: string | null;
    /** What was decided, one short line (fits an OS notification, ~120 chars). */
    summary: string;
    /** Tool of an approval. */
    tool?: string | null;
    /** UTC ISO time it was decided. */
    ts: string;
    /** M90: Jarvis's reason for citing the precedent. */
    why?: string | null;
  };
}

/** `jarvis.decision.corrected` notification payload. */
export interface JarvisDecisionCorrectedPayload {
  correctionId: string;
  ledgerId: string;
  precedentId?: string | null;
  sessionId?: string | null;
}

/** `jarvis.decisions.changed` notification payload. */
export interface JarvisDecisionsChangedPayload {
  /** person, jarvis (a use) or system (auto-disable). */
  by: string;
  id: string;
  operation: "created" | "used" | "revoked" | "updated" | "disabled" | "corrected";
}

/** `jarvis.delegation.changed` notification payload. */
export interface JarvisDelegationChangedPayload {
  /** The grant as it is now. */
  grant: {
    /** Guarded classes Jarvis may decide under this grant; never on a global grant in v1. */
    allow?: ("deploy" | "outside_destructive" | "secret_send")[];
    /** UTC ISO expiry; null means until revoked (a session grant also ends with its session). */
    expiresAt?: string | null;
    /** UTC ISO time. */
    grantedAt: string;
    /** Surface of the person who confirmed it ('ide', 'tui', 'web', 'telegram', ...). */
    grantedBy: string;
    /** Grant id. */
    id: string;
    /** staged or full. */
    level: "staged" | "full";
    /** Free text the person or proposal gave. */
    note?: string;
    /** jarvis when it came from Jarvis's delegation_set proposal. */
    proposedBy?: "person" | "jarvis";
    /** 1.56.0: given from a remote web login (re-authenticated with the remote password, settings jarvis.delegation.remoteGrant on): session or project, no guarded classes, ends within 24 h. */
    remoteLogin?: boolean;
    /** global, project or session; the most specific wins. */
    scope: "session" | "project" | "global";
    /** Project root for 'project'; session id (or 'ext:<cli>:<id>') for 'session'; null for 'global'. */
    target?: string | null;
  };
  /** What happened. */
  reason: "set" | "revoked" | "expired";
}

/** `jarvis.escalation` notification payload. */
export interface JarvisEscalationPayload {
  /** External session concerned. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** With reason 'guarded'. */
  guardedClass?: "deploy" | "outside_destructive" | "secret_send" | null;
  /** Escalation id (repeats of the same need keep it). */
  id: string;
  /** How prominently to show it: in-app badge always, OS notification from normal (jarvis.notify.os), messenger from high (jarvis.notify.messenger). */
  importance?: "low" | "normal" | "high" | "urgent";
  /** 1.55.0 (additive): 'tamper' when something outside snowpea changed Jarvis's delegation rules on disk and snowpea kept its own (reason stays 'error'); a machine-readable marker so clients need not match the wording. Absent from the event otherwise (null in jarvis.escalations.list rows). M90 (jarvisLoop): 'loop' for what Jarvis's periodic review tells the person (a loop_report, a catch-up after quiet hours, a review that keeps failing); open the Loop tab. */
  kind?: "tamper" | "loop" | null;
  /** Its project root. */
  project?: string | null;
  /** guarded/risky/never: an approval the engine routed to the person ('never': never delegable, the person may still allow it); question: a question routed to the person; finished/error/stalled: a turn ended that way in a fully delegated session; budget: Jarvis is out of allowance; jarvis: Jarvis chose to ask the person. */
  reason: "guarded" | "risky" | "never" | "question" | "finished" | "error" | "stalled" | "budget" | "jarvis";
  /** Its id, to answer with approval.respond / question.respond. */
  requestId?: string | null;
  /** Kind of the waiting request, when one. */
  requestKind?: "approval" | "question" | null;
  /** snowpea session concerned. */
  sessionId?: string | null;
  /** One short line for the person (fits an OS notification, ~120 chars). */
  summary: string;
  /** Its title. */
  title?: string | null;
  /** UTC ISO time. */
  ts: string;
}

/** `jarvis.escalation.dismissed` notification payload. */
export interface JarvisEscalationDismissedPayload {
  /** Dismissed escalation ids. */
  ids: string[];
}

/** `jarvis.loop.report` notification payload. */
export interface JarvisLoopReportPayload {
  /** UTC ISO time it was written. */
  at: string;
  /** Held by quiet hours; sent in one catch-up summary after them. */
  held?: boolean;
  /** lr-… id. */
  id: string;
  /** low: stored only (Loop tab); normal: in-app and the next briefing; high and urgent: also OS notifications and the messenger. Only urgent passes quiet hours. */
  importance: "low" | "normal" | "high" | "urgent";
  /** The review's report file in Jarvis's folder, when written. */
  path?: string | null;
  /** Jarvis's words for the person (at most 2,000 characters). */
  text: string;
}

/** `jarvis.loop.tick` notification payload. */
export interface JarvisLoopTickPayload {
  /** UTC ISO time the tick started. */
  at: string;
  /** The review wake ended in an error. */
  failed?: boolean | null;
  /** Nothing changed or was due: no model call. */
  quiet: boolean;
  /** What started it: the schedule, an early trigger, or a person (run). */
  reason: "regular" | "early" | "person";
  /** Something changed but Jarvis was not woken (budget or token share spent). */
  tableOnly?: boolean | null;
  /** The review wake hit jarvis.loop.maxTokensPerTick. */
  truncated?: boolean | null;
}

/** `jarvis.onboarding.changed` notification payload. */
export interface JarvisOnboardingChangedPayload {
  /** Setup as it stands now. */
  onboarding: {
    /** 'later' steps whose remindAfter has passed (Jarvis may bring them up). */
    due?: ("projects" | "messenger" | "google" | "briefing" | "browser" | "notify")[];
    /** When no step was pending any more (UTC ISO); null while open. */
    finishedAt?: string | null;
    /** The step Jarvis asks about next; null when none is pending. */
    next?: "projects" | "messenger" | "google" | "briefing" | "browser" | "notify" | null;
    /** When setup first started (UTC ISO). */
    startedAt?: string | null;
    /** Step name -> its state, in setup order. */
    steps?: Record<string, {
      /** When the state last changed (UTC ISO). */
      at?: string | null;
      /** 'done' by itself: the step's condition already held (e.g. a messenger is bound, Google is applied and signed in). */
      auto?: boolean;
      /** With 'later': when the step may come back as a reminder (UTC ISO). */
      remindAfter?: string | null;
      /** The step's condition as checked now (messenger bound, Google signed in, a briefing on, a browser available; projects (M90 WP4): the person exposed a project, which does not keep 'done' from the person); null for a step that is the person's call only (notify). */
      satisfied?: boolean | null;
      /** Where the step stands. */
      state: "pending" | "done" | "skipped" | "later";
    }>;
  };
}

/** `jarvis.orders.changed` notification payload. */
export interface JarvisOrdersChangedPayload {
  /** person, worker (a call) or system. */
  by: string;
  id: string;
  operation: "created" | "used" | "revoked" | "refused";
}

/** `jarvis.project.changed` notification payload. */
export interface JarvisProjectChangedPayload {
  /** The project as it is now. */
  project: {
    /** Other names Jarvis and clients accept for it. */
    aliases?: string[];
    /** Jarvis may see the project. M90 (jarvisProjectExposure): the person exposed it ($SNOWPEA_HOME/jarvis/exposure.json, jarvis.project.expose or Jarvis's project_expose proposal), its own jarvis.expose is not false, and no project above it is hidden. New projects are hidden. Before M90: the project setting jarvis.expose. */
    exposed?: boolean;
    /** M90 (jarvisProjectExposure): who exposed it — the person, or the one-time migration that kept what Jarvis saw before M90. Null when not exposed. */
    exposedBy?: "person" | "migration" | null;
    /** M90 (jarvisProjectExposure): why Jarvis does not see it — 'not_exposed' (the person has not exposed it), 'project_settings' (its own .snowpea/settings.json says jarvis.expose false, or is unreadable), or the root of the hidden project above it. Null when visible. */
    hiddenBy?: string | null;
    /** Display name: as renamed, else the workspace title, else the folder name. */
    name: string;
    /** True when the name was set with jarvis.project.rename. */
    named?: boolean;
    /** Absolute project root. */
    root: string;
  };
  /** What the person did. */
  reason: "exposed" | "hidden";
}

/** `jarvis.proposal.changed` notification payload. */
export interface JarvisProposalChangedPayload {
  /** The proposal as it stands now. */
  proposal: {
    /** The card's action that settled it, if not plain confirm/decline. */
    action?: "confirm" | "decline" | "later" | "open_window" | "open_remote" | null;
    /** When the state last changed (UTC ISO). */
    at: string;
    /** Who settled it: the answering surface ('telegram', 'desktop', …), 'system' for an expiry or a cancel. Null while open. */
    by?: string | null;
    /** The picker rows the person confirmed (confirmed only). */
    choices?: number[] | null;
    /** When Jarvis made it (UTC ISO). */
    createdAt: string;
    /** With 'failed': why. */
    error?: string | null;
    /** When it lapses unanswered (UTC ISO). */
    expiresAt: string;
    /** 'pp-…'; ApprovalProposal.id. */
    id: string;
    /** What it changes. */
    kind: "preset_connect" | "project_expose" | "briefing" | "browser_login" | "onboarding_notify" | "browser_private_host" | "credential_confirm" | "credential_request" | "mcp_probe" | "decision_record" | "mcp_action" | "standing_order";
    /** Made outside the person's own turn (a wake): the proactive rate limits apply. */
    proactive?: boolean;
    /** The approval request carrying the card while it is open. */
    requestId?: string | null;
    /** Where it stands now. */
    state: "open" | "confirmed" | "declined" | "later" | "expired" | "cancelled" | "failed";
    /** What it changes, as the rate limits key it (e.g. 'notify', a project root). */
    target: string;
    /** The card's heading. */
    title: string;
  };
}

/** `jarvis.session.changed` notification payload. */
export interface JarvisSessionChangedPayload {
  /** person (jarvis.session.set), grant (a session grant the person confirmed turned it on), jarvis (a session Jarvis created starts on). */
  by: "person" | "grant" | "jarvis";
  /** The switch now. */
  enabled: boolean;
  /** Or the external session. */
  external?: {
    /** claude, codex, agy or cursor. */
    cli: "claude" | "codex" | "agy" | "cursor";
    /** The CLI's own session (thread, chat) id. */
    id: string;
  } | null;
  /** The snowpea session. */
  sessionId?: string | null;
}

/** `jarvis.state` notification payload. */
export interface JarvisStatePayload {
  /** What changed. */
  reason: "enabled" | "disabled" | "started" | "stopped" | "budget" | "paused" | "resumed" | "settings";
  /** jarvis.status after the change. */
  status: {
    /** Allowance; null while not running. */
    budget?: {
      /** jarvis.budget.dailyTokens; 0 means no cap. */
      dailyTokens: number;
      /** True while either limit is reached: nothing is routed to Jarvis. */
      exhausted?: boolean;
      /** Tokens the Jarvis session used today (local). */
      tokensToday?: number;
      /** jarvis.budget.wakesPerHour. */
      wakesPerHour: number;
      /** Wakes in the current rolling hour. */
      wakesThisHour?: number;
    } | null;
    /** jarvis.delegation.default: the level with no grant. */
    delegationDefault?: "staged" | "full";
    /** settings jarvis.enabled. */
    enabled: boolean;
    /** Jarvis's working folder (jarvis.folder, expanded); its only write root. */
    folder: string;
    /** Project roots with jarvis.expose off. */
    hiddenProjects?: string[];
    /** Model profile Jarvis runs on (jarvis.model); null follows models.default. */
    model?: string | null;
    /** Sessions where the person has taken back authority. */
    paused?: ({
      /** External session, or null. */
      external?: {
        /** claude, codex, agy or cursor. */
        cli: "claude" | "codex" | "agy" | "cursor";
        /** The CLI's own session (thread, chat) id. */
        id: string;
      } | null;
      /** Project root of the session. */
      project?: string | null;
      /** typing: the person sent input (returns after jarvis.quietMinutes without any); takeover: jarvis.takeover (returns at its limit or on jarvis.handback). */
      reason: "typing" | "takeover";
      /** snowpea session, or null. */
      sessionId?: string | null;
      /** UTC ISO time authority returns; null for a takeover without a limit. */
      until?: string | null;
    })[];
    /** Why it is not running as configured, e.g. an unknown model profile. */
    problems?: string[];
    /** True when the Jarvis service is up and watching sessions (enabled and started). */
    running?: boolean;
    /** The Jarvis session (SessionSummary.role 'jarvis'); null before it was first created. */
    sessionId?: string | null;
  };
}

/** `jarvis.vault.changed` notification payload. */
export interface JarvisVaultChangedPayload {
  /** 'added', 'replaced', 'updated', 'revoked', 'state' or 'notice'. */
  action: string;
  credential?: {
    /** M90 §7.8.5: project sessions that may use it: false (Jarvis's only), 'all', or project roots. Each session still asks the person once. */
    allowSessions?: boolean | "all" | string[];
    /** R4 opt-in: the mail worker answers code steps from emailCodeFrom senders. */
    autoEmailCode?: boolean;
    /** Ask the person before each use. */
    confirmEachUse?: boolean;
    createdAt?: string | null;
    /** R4: sender domains whose mail may answer this login's code steps. */
    emailCodeFrom?: string[];
    /** When it stops being used (ISO). */
    expiresAt?: string | null;
    /** Wrong passwords in the last 24 h. */
    failures?: number;
    /** The name Jarvis and workers use (e.g. github-com). */
    handle: string;
    /** Stable id (cred-...). */
    id: string;
    /** The person's own label. */
    label?: string | null;
    lastUsedAt?: string | null;
    /** Exact https origins (https://host[:port]) it is filled on; at most 5. */
    origins: string[];
    /** 'login' only in M90. */
    purpose?: "login";
    /** 'suspect' after two wrong passwords in 24 h or a locked signal: no fill until the person replaces or re-confirms it. */
    state?: "active" | "suspect" | "revoked";
    /** The masked username (ab***@gmail.com). */
    userHint: string;
  } | null;
  /** With 'notice': text for the person. */
  message?: string | null;
}

/** `job.event` notification payload. */
export interface JobEventPayload {
  /** Job the event belongs to. */
  jobId: string;
  /** Where the run got to. 'notify' (1.23.0) follows the finish of a job with meta, payload {status, sessionId, text}: its host shows the user a notification. 'approval_needed' (1.68.0, jobApprovals): a run waits for a person, payload {requestId, sessionId, tool, summary, title, timeoutSec}: show a notification that names the job; the request itself is in approval.pending. 'missed' payload {scheduledAt}; 1.69.0 (jobMissedRuns) adds reason ('daemon_down': the daemon started past the catch-up window; 'host_absent': the browser host never came), error, title and nextRunAt, and a daemon that started too late now sends it too (with a job.runs row of status 'missed'). */
  kind: "started" | "finished" | "failed" | "denied" | "deleted" | "updated" | "waiting_for_host" | "missed" | "notify" | "approval_needed";
  /** Kind-specific body. */
  payload?: Record<string, unknown>;
}

/** `lsp.changed` notification payload. */
export interface LspChangedPayload {
  /** Server id, or null for 'everything'. */
  id?: string | null;
  /** As LspServerStatus.reason. */
  reason?: string | null;
  /** Project root of that server. */
  root?: string | null;
  /** Its new state. */
  state?: "starting" | "ready" | "broken" | "stopped" | null;
}

/** `lsp.install.progress` notification payload. */
export interface LspInstallProgressPayload {
  /** For done and not ok: why. */
  error?: string | null;
  /** Server being installed. */
  id: string;
  /** The output line, or the command. */
  line?: string | null;
  /** For done: whether it worked. */
  ok?: boolean | null;
  /** 1.68.0: 0-100 while a toolchain downloads, else null. */
  percent?: number | null;
  /** 1.68.0 (lspToolchainInstall): resolve, download, verify, extract (a toolchain install, stage 'output'), toolchain (its end), server (the server's own installer). Absent from older cores. */
  phase?: "resolve" | "download" | "verify" | "extract" | "toolchain" | "server" | null;
  /** start (the installer runs), output (a line it printed), done. */
  stage: "start" | "output" | "done";
  /** 1.68.0: the toolchain being installed, e.g. 'dotnet-sdk'. */
  toolchain?: string | null;
}

/** `machine.changed` notification payload. */
export interface MachineChangedPayload {
  machines?: ({
    ask?: {
      fingerprint?: string | null;
      host?: string | null;
      id: string;
      keyType?: string | null;
      kind: "hostKey" | "install" | "password" | "passphrase";
      /** 1.81.0 (capability machinePassword): OpenSSH prompt text, sanitized. Clients must show it as "<host> (remote server) asks: …" (quoted), never as a snowpea message. */
      question?: string | null;
      /** 1.81.0 (capability machinePassword): ssh account for password asks. */
      user?: string | null;
      version?: string | null;
    } | null;
    /** 1.84.0 (machinePasswordAuth): ssh key vs password login; password machines skip stored keys. */
    auth?: "key" | "password";
    autoConnect?: boolean;
    error?: string | null;
    host: string;
    id: string;
    jarvisAllowed?: boolean;
    keyPath?: string | null;
    label: string;
    pastedKey?: boolean;
    port?: number | null;
    remoteCwd?: string | null;
    /** Per-machine override for how snowpea sessions open (1.77.0, jarvisRemote); null uses ui.remoteSessionView. */
    sessionView?: "chat" | "terminal" | null;
    status?: "off" | "connecting" | "connected" | "asking" | "error";
    user?: string | null;
  })[];
}

/** `mcp.auth.done` notification payload. */
export interface McpAuthDonePayload {
  /** Why it failed: refused, timed out, the exchange failed, or 'cancelled' when the connection that started it closed. */
  error?: string | null;
  /** Server name. */
  name: string;
  /** True when tokens were stored and the server restarted. */
  ok: boolean;
  /** Scope of the declaration that signed in. */
  scope: "project" | "global" | "plugin" | "settings";
  /** The flow's state, as mcp.authorize returned it; a flow another authorize replaced reports nothing, so a host matches on this. */
  state: string;
}

/** `mcp.changed` notification payload. */
export interface McpChangedPayload {
  /** OAuth standing after the transition (1.34.0). */
  auth?: {
    /** The entry's configured oauth.clientId, when it has one. */
    clientId?: string | null;
    /** True when the server asked for authorization (answered 401) or a sign-in is stored for it. */
    required?: boolean;
    /** ok (tokens stored for this URL), needs_auth (the server answered 401 and a refresh did not help: call mcp.authorize) or none. */
    state?: "ok" | "needs_auth" | "none";
  } | null;
  /** Why the server is in the error state. */
  error?: string | null;
  /** Server name. */
  name: string;
  /** True when the entry itself is gone. */
  removed?: boolean;
  /** Scope the server is declared in. */
  scope?: "project" | "global" | "plugin" | "settings";
  /** stopped, starting, ready or error. */
  state: "stopped" | "starting" | "ready" | "error";
  /** Tools the server currently contributes. */
  toolCount?: number;
}

/** `project.trust.changed` notification payload. */
export interface ProjectTrustChangedPayload {
  by?: string | null;
  /** migration: every project trusted as it was. */
  projects?: string[];
  /** store_lost (1.55.0, security review 6): the trusted-projects record is missing or unreadable, so no project is trusted until the person trusts it again; security.get.problems carries the sentence. tamper (1.55.0, security review 7): something outside snowpea changed the record (or its marker) while the daemon was running; the change was NOT applied and the file was put back — nothing about any project's trust changed, the person is only told; security.get.problems carries the sentence. */
  reason?: "set" | "revoke" | "migration" | "store_lost" | "tamper";
  scopes?: ("hooks" | "mcp" | "commands" | "agents" | "prompts" | "settings" | "mode" | "externalCli")[];
  /** The project root ('' for the migration, for store_lost and for tamper). */
  workdir?: string;
}

/** `provider.loginProgress` notification payload. */
export interface ProviderLoginProgressPayload {
  /** Seconds until the code or session expires, when known. */
  expiresInSec?: number | null;
  /** One line for humans. */
  message?: string | null;
  /** Login flow in progress, e.g. 'device_code' or 'oauth_pkce'. */
  method: string;
  /** Where the login got to. */
  phase: "started" | "await_user" | "polling" | "done" | "failed";
  /** Short code the user types in, for device-code flows. */
  userCode?: string | null;
  /** Vendor being logged into. */
  vendor: string;
  /** URL to open to approve the login. */
  verificationUri?: string | null;
  /** verificationUri with the code already embedded, when known. */
  verificationUriComplete?: string | null;
}

/** `provider.verified` notification payload. */
export interface ProviderVerifiedPayload {
  /** Vendor the check was for. */
  vendor: string;
  /** The answer. */
  verify: {
    /** When the vendor was asked (ISO-8601 UTC); null if never. */
    checkedAt?: string | null;
    /** The vendor's own words for a refusal or a quota answer, with the key and anything that looks like part of it removed. Empty for a plain 'ok'. */
    message?: string;
    /** Finer cause: 'auth' (invalid), 'quota' (ok, out of credit or rate-limited), 'network' | 'timeout' | 'server' (unreachable), 'pending' (a check is running; provider.verified follows), 'disabled' (SNOWPEA_KEY_VERIFY=0), 'no_key'. */
    reason?: string | null;
    /** 'ok' the vendor accepted the key (also when it answered 402/429: the key is known, the account is out of credit or rate-limited; reason 'quota'); 'invalid' it refused the key (401, or a body that names a bad key); 'unreachable' no answer that says either way (network, timeout, 5xx; a save is never blocked by it); 'unchecked' not asked yet, or not applicable. */
    state: "ok" | "invalid" | "unreachable" | "unchecked";
  };
}

/** `question.pending` notification payload. */
export interface QuestionPendingPayload {
  /** The session's owning client (addendum 8). A browser profile shows only its own cards and those with null. */
  hostToolsFrom?: string | null;
  /** 1.55.0: set only on the re-announcement to the asking connection after its reply was refused; the question is still open. */
  refused?: {
    /** The error code the reply earned: 'jarvis_person_only'. */
    code: string;
    /** Human-readable detail. */
    message: string;
    /** As the RPC error's details.reason: 'person_only', or 'mode_raise' for a question of kind 'mode'. 1.61.0 (browserPersonApprovals), a browser's allow of a person-only approval: 'browser_unconfirmed' (not actor 'person' with personConfirm 'window'), 'browser_legacy' (clientVersion before 0.4.0), 'browser_remote' (a remote web login or a peer that is not this machine), 'browser_not_owner' (not a session it owns, hosts or opened, nor its asker; a subagent's counts by its parents) or 'browser_not_allowed' (not a security ask: delegation_set, a mode raise, a schedule, tmux.adopt, an external CLI's or a Jarvis-routed request). */
    reason: string;
  } | null;
  /** The question now in the shared queue. */
  request: {
    /** Set when an external CLI session asks (1.53.0); see ApprovalRequest. */
    external?: {
      /** claude, codex, agy or cursor. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** The CLI's own session (thread, chat) id. */
      id: string;
    } | null;
    /** As ApprovalRequest.jarvisRecommendation (M90, jarvisPrecedents). */
    jarvisRecommendation?: {
      /** UTC ISO time Jarvis wrote it. */
      at: string;
      /** What Jarvis recommends (at most 300 characters). */
      recommendation: string;
      /** Jarvis's one-paragraph summary (at most 600 characters). */
      summary: string;
      /** Why (at most 300 characters). */
      why?: string | null;
    } | null;
    /** What a personOnly question decides (1.54.0): 'mode' for a mode picker. Null for an ordinary question. */
    kind?: "mode" | null;
    /** True when only a person may decide this question (1.54.0): it is personOnly. Clients label it "always asks you". Null otherwise. */
    neverDelegable?: boolean | null;
    /** True when only a person may answer (1.54.0, security review 4 C1): the answer changes the session's permissions or raises its mode (set_mode, the plan-exit and plan-review pickers). Routed to the person; Jarvis's question_answer is refused (jarvis_person_only); a browser or connector may not answer it. Null otherwise. */
    personOnly?: boolean | null;
    /** The questions, in the order they were asked. */
    questions?: ({
      /** Offer a free-text '기타 / Other' row alongside the options. */
      allowOther?: boolean;
      /** Short chip naming the question, e.g. "Auth method". */
      header?: string;
      /** More than one option may be picked. */
      multi?: boolean;
      /** Closed set of answers; empty means free text. */
      options?: ({
        /** One dim line under the label. */
        description?: string;
        /** What the row says, and what comes back in selected[]. */
        label: string;
        /** Monospace block beside the list, for an option easier shown than told. */
        preview?: string;
      })[];
      /** The question, including why the answer matters. */
      question: string;
      /** The free-text answer is a credential. A surface MUST mask it while it is typed, MUST NOT echo it into the transcript, and MUST NOT log it. Set for API keys and tokens; a URL or a project id is asked in the clear. */
      secret?: boolean;
    })[];
    /** As ApprovalRequest.rememberable (M90, hotfix 0.2.113): whether a person's answer may also be remembered as a decision record (the same check respond's remember makes). False while Jarvis mode is off or the session is not shared with Jarvis, and for a person-only, guarded or secret request, a browser session's or Jarvis's own, an approval the engine does not judge 'risky', or one matching the person's alwaysAsk patterns: offer no "Remember" step then. Null from an older daemon or when it could not tell; a client then uses its own rules. */
    rememberable?: boolean | null;
    /** Id to answer with question.respond. */
    requestId: string;
    /** person or jarvis while Jarvis mode is on (1.53.0); null when it is off. A question is never 'auto'. */
    route?: "person" | "jarvis" | "auto" | null;
    /** Session whose turn is blocked. */
    sessionId: string;
    /** Seconds before the batch gives up; 0 means no limit (1.35.0: a TUI or desktop session waits for its person). */
    timeoutSec?: number;
  };
}

/** `question.resolved` notification payload. */
export interface QuestionResolvedPayload {
  /** Surface or user that answered. Since 1.53.0 also 'jarvis' (the Jarvis session answered within its delegation) and 'rerouted' (with outcome 'withdrawn'). */
  by: string;
  /** 'withdrawn' (1.53.0, security review 3): sent only to a browser connection when a question it showed was routed to Jarvis; nothing was answered. */
  outcome?: "withdrawn" | null;
  /** Question that was resolved. */
  requestId: string;
}

/** `question.route.changed` notification payload. */
export interface QuestionRouteChangedPayload {
  /** With reason 'escalated': Jarvis's summary and recommendation (M90). */
  jarvisRecommendation?: {
    /** UTC ISO time Jarvis wrote it. */
    at: string;
    /** What Jarvis recommends (at most 300 characters). */
    recommendation: string;
    /** Jarvis's one-paragraph summary (at most 600 characters). */
    summary: string;
    /** Why (at most 300 characters). */
    why?: string | null;
  } | null;
  /** jarvis_enabled (it was waiting when Jarvis mode came on and has just been routed), jarvis_disabled (routing ended), paused (the person took the session back or typed in it: Jarvis's requests there are the person's), resumed (handed back, or the quiet time ran out: routed again), budget (Jarvis's allowance ran out), declined (Jarvis's turn ended without deciding it), refused (the engine refused Jarvis's or its own decision, e.g. on a re-check). 1.56.0 (jarvisSessionSwitch): session_on (the session's Jarvis switch was turned on while it waited: routed as if it had just been asked), session_off (the switch was turned off: route null, the person's as with Jarvis mode off). M90 (jarvisPrecedents): escalated (Jarvis handed it to the person with jarvisRecommendation). */
  reason: "jarvis_enabled" | "jarvis_disabled" | "paused" | "resumed" | "budget" | "declined" | "refused" | "session_on" | "session_off" | "escalated";
  /** The waiting request. */
  requestId: string;
  /** The new route; null when Jarvis mode went off (no routing). */
  route: "person" | "jarvis" | "auto" | null;
  /** Its session; 'ext:<cli>:<id>' for an external session's approval. */
  sessionId: string;
}

/** `security.blocked` notification payload. */
export interface SecurityBlockedPayload {
  /** As SecurityCheckResult.by. */
  by: string;
  /** The session ('ext:<cli>:<id>' for an external session's request). */
  sessionId: string;
  /** The command line or the call, shortened. */
  summary: string;
  /** Where it was stopped: snowpea's own tool execution, the approval queue, or an external CLI's bridged approval. */
  surface?: "agent" | "approval" | "external";
  /** The tool the model called. */
  tool: string;
  /** The reason in English, as the model read it. */
  why?: string;
}

/** `session.event` notification payload. */
export interface SessionEventPayload {
  /** The session's owning client (addendum 8); null for unhosted sessions. */
  hostToolsFrom?: string | null;
  /** Event kind; see sessionEventKinds for the payload schema. */
  kind: string;
  /** Kind-specific body. */
  payload?: Record<string, unknown>;
  /** Monotonic per-session sequence number. */
  seq: number;
  /** Session the event belongs to. */
  sessionId: string;
  /** UTC ISO-8601 timestamp. */
  ts: string;
}

/** `sessions.changed` notification payload. */
export interface SessionsChangedPayload {
  /** M90 §7.8 (capability agentBrowserDefault): which browser the session's browser_* tools drive, sticky for the session: 'own' (its own browser host), 'module' (the headless snowpea browser, a process for its profile key), 'chromium' (Playwright, after one notice); null before its first browser call. 'visible' is reserved (dropped by the owner, A1). */
  agentBrowser?: "own" | "module" | "visible" | "chromium" | null;
  /** A browser session's browser: 'host' (Snowpea browser only) or 'local' (the user opted in to core's own browser); null for non-browser sessions. */
  browserProvider?: "host" | "local" | null;
  /** The session's owning client (addendum 8); null for unhosted sessions. */
  hostToolsFrom?: string | null;
  /** As SessionSummary.jarvis (1.53.0); null while Jarvis mode is off. */
  jarvis?: {
    /** False when the session's project has jarvis.expose off: Jarvis neither sees nor decides for it. */
    exposed: boolean;
    /** The grant in force (jarvis.delegation.list id); null for the default. */
    grantId?: string | null;
    /** Delegation in force (the most specific grant: session, then project, then global, then jarvis.delegation.default); null while Jarvis mode is off. */
    level?: "staged" | "full" | null;
    /** Which scope supplied level: a session, project or global grant, or jarvis.delegation.default (no grant); null while level is null. */
    levelScope?: "session" | "project" | "global" | "default" | null;
    /** UTC ISO time Jarvis's authority returns: set when the person types into the session (now + jarvis.quietMinutes, extended by each input) or takes it over with a limit. Null when Jarvis may decide now, or while takenOver holds it. */
    pausedUntil?: string | null;
    /** True after jarvis.takeover without a limit, until jarvis.handback. */
    takenOver?: boolean;
  } | null;
  /** M90 §11 (capability jarvisBrowser): a Jarvis worker on Jarvis's own headless browser (hostToolsFrom 'jarvis-browser'). */
  jarvisBrowser?: boolean;
  /** As SessionSummary.jarvisLocked (1.56.0, capability jarvisSessionSwitch). */
  jarvisLocked?: "project_hidden" | "jarvis_session" | "browser_hidden" | null;
  /** As SessionSummary.jarvisOn (1.56.0, capability jarvisSessionSwitch). */
  jarvisOn?: boolean | null;
  /** As SessionSummary.kind: what opened the session (chat, agent, a delegated child, a routine run), so a client can tell a child from a new chat. */
  kind?: "chat" | "scheduled" | "subagent" | "agent" | null;
  /** As SessionSummary.parentSessionId: the delegating session; null for a root. */
  parentSessionId?: string | null;
  /** create, prompt, turn, renamed, close, ... */
  reason: string;
  /** As SessionSummary.role (1.53.0): 'jarvis' for the Jarvis session. */
  role?: "jarvis" | null;
  /** Session that changed. */
  sessionId: string;
  /** Its status now, when known. */
  status?: string | null;
  /** Its title, when it has one. */
  title?: string | null;
}

/** `settings.changed` notification payload. */
export interface SettingsChangedPayload {
  /** Top-level settings sections that changed, e.g. ['providers']. */
  keys?: string[];
  /** Which document was reloaded; "global" for $SNOWPEA_HOME/settings.json. */
  scope?: "global" | "project";
  /** 1.58.0 (securityMasterSwitch): the security master switch as it is now, sent whenever keys holds 'security' (a change of security.enabled included), so every surface can show that security checks are off and who turned them off. Absent otherwise. */
  security?: {
    /** 1.66.0 (capability 'securityDefaultOff'): true while off only because nobody turned the checks off — no record of a switch to off (disabledBy and disabledAt are then null). The default state, not a problem: a surface shows it neutrally. False while on, and while off by someone's choice. */
    byDefault?: boolean;
    /** While off: when it was turned off (ISO 8601 UTC), or null. */
    disabledAt?: string | null;
    /** While off: the client kind of the connection that turned it off ('desktop', 'tui', 'ide', 'browser', ...), as recorded in $SNOWPEA_HOME/security/switch.json. A hand edit of settings.json reads 'settings.json' (found at the daemon's start) or 'settings.json (accepted by <kind>)' (settings.acceptDiskChange). Null while on or when not recorded. */
    disabledBy?: string | null;
    /** security.enabled: false while the security checks are off — the blocked-command and protected-path lists (presets, custom, project additions) are not applied and code snowpea cannot read ahead runs as under unknownCode 'allow'. The stored lists and unknownCode are kept, so switching it on restores them. snowpea's own controls and the mode rules apply either way. 1.66.0 (capability 'securityDefaultOff'): off by default — true only when settings.json says security.enabled: true; while off, reads of the daemon's token and address, saved logins and other CLIs' logins are not blocked either and follow the mode rules like any other read (a 'secret' read: asked in plan and accept, not in auto). The default of this field stays true: a core before 1.58.0 omits it and always checked. */
    enabled?: boolean;
  } | null;
  /** 1.55.0 (security reviews 7 and 8): the settings paths that can run programs or widen access ('security', 'jarvis', 'web.remote', 'allowlist', 'mcp.permissions', or a dotted program/endpoint/daemon leaf such as 'mcp.servers.foo.command' or 'providers.openai.base_url') when settings.json was edited on disk while the daemon runs and that path differs: the edit is not applied until a local person accepts it (settings.acceptDiskChange). Sent with keys possibly empty; an empty list after a non-empty one means nothing waits any more. */
  waitingKeys?: string[];
}

/** `system.updateProgress` notification payload. */
export interface SystemUpdateProgressPayload {
  /** One line for humans. */
  message?: string;
  /** Where the upgrade got to. */
  phase: "started" | "done" | "failed";
  /** On 'done': the daemon restarts by itself, so the client waits for it instead of restarting the core (1.26.0). */
  selfRestart?: boolean;
}

/** `teams.changed` notification payload. */
export interface TeamsChangedPayload {
  /** Why the guide list changed. */
  reason: string;
  /** Team that changed, when known. */
  team?: string | null;
}

/** `terminal.closed` notification payload. */
export interface TerminalClosedPayload {
  terminalId: string;
}

/** `terminal.created` notification payload. */
export interface TerminalCreatedPayload {
  terminal: {
    /** The holder and its program are running. */
    alive: boolean;
    cols?: number;
    /** ISO time. */
    createdAt?: string;
    /** Working folder. */
    cwd?: string;
    /** Started with a dangerous option. */
    dangerous?: boolean;
    /** Exit code once it ended. */
    exitCode?: number | null;
    external?: {
      /** The external CLI running in the terminal. */
      cli: "claude" | "codex" | "agy" | "cursor";
      /** Its own session id, once known. */
      sessionId?: string | null;
    } | null;
    /** The terminal's Jarvis switch (1.77.0, jarvisRemote): true when Jarvis may manage it; false by default except terminals Jarvis started (parent jarvis). */
    jarvisOn?: boolean | null;
    /** As SessionJarvisState.pausedUntil when Jarvis manages this terminal (1.77.0). */
    jarvisPausedUntil?: string | null;
    labels?: Record<string, string>;
    /** The holder is gone with no exit record (a reboot): only the entry is left; an external CLI terminal can be resumed from its session id. */
    lost?: boolean;
    /** Option ids it was started with. */
    options?: string[];
    /** Who started it, e.g. 'jarvis'. */
    parent?: string | null;
    /** The program's pid, when alive. */
    pid?: number | null;
    /** Profile it was started with. */
    profile: "shell" | "snowpea" | "claude" | "codex" | "agy" | "cursor";
    rows?: number;
    /** The snowpea session a 'snowpea' profile terminal is attached to. */
    snowpeaSessionId?: string | null;
    /** Current status. */
    status: {
      /** Why it is blocked (permission, question, auth). */
      kind?: "permission" | "question" | "auth" | null;
      /** A person has looked since the last done (done/blocked rows). */
      seen?: boolean;
      /** osc (7501), screen (rules or a visible blocker), hook, rules. */
      source?: "osc" | "screen" | "hook" | "rules" | "none";
      /** What the program in the terminal is doing. */
      state: "idle" | "working" | "done" | "blocked" | "error";
      /** Set on entering blocked or error. */
      stuck?: boolean;
      /** Incremented when the root record leaves working. */
      turn?: number;
    };
    /** Terminal id (stable across daemon restarts). */
    terminalId: string;
    /** Program title (OSC 0/2) or the profile label. */
    title?: string;
  };
}

/** `terminal.data` notification payload. */
export interface TerminalDataPayload {
  /** base64 PTY output. */
  data?: string;
  /** Remote machine id when relayed through the proxy (1.76.0). */
  machine?: string | null;
  /** data is a full repaint (the viewer fell too far behind). */
  repaint?: boolean;
  /** Output bytes so far, through this chunk. */
  seq: number;
  terminalId: string;
}

/** `terminal.exit` notification payload. */
export interface TerminalExitPayload {
  exitCode?: number | null;
  signal?: string | null;
  terminalId: string;
}

/** `terminal.status` notification payload. */
export interface TerminalStatusPayload {
  /** Remote machine id when relayed through the proxy (1.76.0). */
  machine?: string | null;
  status: {
    /** Why it is blocked (permission, question, auth). */
    kind?: "permission" | "question" | "auth" | null;
    /** A person has looked since the last done (done/blocked rows). */
    seen?: boolean;
    /** osc (7501), screen (rules or a visible blocker), hook, rules. */
    source?: "osc" | "screen" | "hook" | "rules" | "none";
    /** What the program in the terminal is doing. */
    state: "idle" | "working" | "done" | "blocked" | "error";
    /** Set on entering blocked or error. */
    stuck?: boolean;
    /** Incremented when the root record leaves working. */
    turn?: number;
  };
  terminalId: string;
}

/** `terminal.title` notification payload. */
export interface TerminalTitlePayload {
  terminalId: string;
  title: string;
}

/** `tool.cancel` notification payload. */
export interface ToolCancelPayload {
  /** The tool.invoke callId to stop. */
  callId: string;
  /** Session whose turn was interrupted. */
  sessionId: string;
}

/** `web.tunnel.changed` notification payload. */
export interface WebTunnelChangedPayload {
  error?: string | null;
  provider?: string;
  state: "off" | "starting" | "running" | "restarting" | "error";
  url?: string | null;
}

// ---------------------------------------------------------------------------
// session.event payloads by kind
// ---------------------------------------------------------------------------

/** Payload of `session.event` with kind `agent.changed`. */
export interface AgentChangedEventPayload {
  /** Agent definition now in force (prompt, tools, rounds); null for none. */
  agent?: string | null;
  kind?: "agent.changed";
}

/** Payload of `session.event` with kind `approval.answered`. */
export interface ApprovalAnsweredEventPayload {
  /** Who or what ended it: origin (the asked surface's person), origin-timeout (that surface's own card timed out), origin-no-answer, origin-unreachable, client (approval.respond from a surface), gateway:<platform>:<user>, jarvis, jarvis:auto, timeout, interrupted, security, error. */
  by: string;
  /** allow | deny. */
  decision: "allow" | "deny";
  kind?: "approval.answered";
  /** The reason given or recorded, at most 300 characters. */
  reason?: string | null;
  /** The approval request. */
  requestId: string;
  /** The scope applied; null for a deny. */
  scope?: string | null;
  /** The tool the call was for. */
  tool: string;
  /** Milliseconds from asked to answered. */
  waitedMs?: number;
}

/** Payload of `session.event` with kind `approval.asked`. */
export interface ApprovalAskedEventPayload {
  /** True when the arguments were kept out. */
  argsWithheld?: boolean;
  /** Where it was asked: the person's surface (ide, desktop, app, tui, cli, web, person), remote (a remote web login), browser, connector, or none (the shared queue: every surface could answer). */
  askedConn: string;
  kind?: "approval.asked";
  /** Only a person could answer it. */
  personOnly?: boolean;
  /** ApprovalRequest.reasonCode. */
  reasonCode?: string | null;
  /** The approval request. */
  requestId: string;
  /** low | medium | high, as on the card. */
  risk?: string | null;
  /** ApprovalRequest.route when it was asked. */
  route?: string | null;
  /** What the card showed of the call, at most 240 characters: the command line, the path or URL, else the arguments as JSON; 'arguments withheld' for a secret or config call. */
  summary?: string;
  /** The tool the call was for. */
  tool: string;
  /** True when the card said snowpea could not check the call (uncheckedWhy). */
  unchecked?: boolean;
}

/** Payload of `session.event` with kind `audio.spoken`. */
export interface AudioSpokenEventPayload {
  kind?: "audio.spoken";
  /** Media type of that file. */
  mime?: string;
  /** Audio file the speech was written to. */
  path: string;
  /** True when the daemon played it. */
  played?: boolean;
  /** Backend that synthesised it. */
  provider?: string;
  /** reply = the turn's answer; ack = the opening acknowledgement the agent writes before its first tool call. A surface may label or skip an ack; one that does not know the field treats everything as a reply. */
  utterance?: string;
  /** Voice that was used. */
  voice?: string | null;
}

/** Payload of `session.event` with kind `checkpoint.restored`. */
export interface CheckpointRestoredEventPayload {
  /** Undo checkpoint for the restore, null when none was written. */
  checkpointId?: string | null;
  kind?: "checkpoint.restored";
  /** Paths restored. */
  restored?: string[];
  /** Paths skipped and their reasons. */
  skipped?: ({
    /** Relative file path. */
    path: string;
    /** Why the file was not restored. */
    reason: "changed_since" | "not_restorable" | "missing_blob" | "excluded";
  })[];
}

/** Payload of `session.event` with kind `checkpoint.updated`. */
export interface CheckpointUpdatedEventPayload {
  /** The whole checkpoint manifest so far. */
  checkpoint: {
    /** UTC ISO-8601 timestamp. */
    createdAt: string;
    /** Files in the manifest. */
    files?: ({
      /** Content-addressed blob sha after the turn, null for deleted files. */
      afterSha?: string | null;
      /** Content-addressed blob sha before the turn, null for created files. */
      beforeSha?: string | null;
      /** Path relative to the session workdir. */
      path: string;
      /** False when the daemon cannot safely restore this file. */
      restorable?: boolean;
      /** Size in bytes of the saved before-state. */
      size?: number;
      /** Why bytes were not captured, null when captured. */
      skipped?: "too_large" | "excluded" | "unreadable" | null;
      /** 'tool' or 'shell'. */
      source: "tool" | "shell";
      /** How the turn changed the file. */
      status: "modified" | "created" | "deleted";
    })[];
    /** Checkpoint id. */
    id: string;
    /** 'turn' for agent work, 'restore' for undoable restore. */
    kind: "turn" | "restore";
    /** Prompt text, truncated to 200 chars. */
    prompt?: string;
    /** Session this checkpoint belongs to. */
    sessionId: string;
    /** Turn id this checkpoint belongs to, when different clients need it. */
    turnId?: string | null;
    /** Workdir the paths are relative to. */
    workdir: string;
  };
  kind?: "checkpoint.updated";
}

/** Payload of `session.event` with kind `command.progress`. */
export interface CommandProgressEventPayload {
  /** Command reporting. */
  command: "ralph" | "ultrawork";
  /** 0 for the plan, then 1, 2, …. */
  iteration?: number;
  kind?: "command.progress";
  /** Set on the last event only: ralph 'complete', 'rejected', 'stopped', 'max_iterations' or 'error'; ultrawork 'complete' or 'partial'. */
  outcome?: string | null;
  /** Every story, in plan order. */
  stories?: ({
    /** Story (or subtask) id, e.g. S1. */
    id: string;
    /** Why it passed or failed; empty while pending. */
    note?: string;
    /** Where the story stands. */
    status: "pass" | "fail" | "pending";
    /** What the story delivers. */
    title: string;
  })[];
}

/** Payload of `session.event` with kind `command.result`. */
export interface CommandResultEventPayload {
  /** For a setting change: when the running turn sees it (next_tool_call for the mode, rules and vision model; next_request for MCP servers; next_turn for the model, effort, busy handling and delegation). Null for a read. */
  appliesFrom?: "now" | "next_tool_call" | "next_request" | "next_turn" | null;
  /** The line as typed, e.g. '/model gpt-5'. */
  command: string;
  /** Id of this command run (what session.prompt / command.run returned). */
  commandId: string;
  kind?: "command.result";
  /** False when the command failed or was unknown. */
  ok: boolean;
  /** The turn that was running and still is. */
  runningTurnId?: string | null;
  /** What the command said (its replies, joined). */
  text?: string;
}

/** Payload of `session.event` with kind `compaction`. */
export interface CompactionEventPayload {
  /** Estimated tokens the history holds now. */
  after?: number;
  /** True when core started it (reason auto or overflow), false for manual. */
  auto?: boolean;
  /** Estimated tokens the history held before. */
  before?: number;
  /** Messages kept verbatim after the summary. */
  kept?: number;
  kind?: "compaction";
  /** 1.55.0: overflow (the server refused the request for its length; the turn retries once after it), auto (the threshold, before a turn) or manual. */
  reason?: "overflow" | "auto" | "manual";
  /** Length of the summary in characters. */
  summaryChars?: number;
}

/** Payload of `session.event` with kind `compaction.started`. */
export interface CompactionStartedEventPayload {
  /** Estimated tokens the history holds now. */
  before?: number;
  kind?: "compaction.started";
  /** auto = the auto-compaction threshold triggered it; overflow (1.55.0) = the server refused the request for its length; manual = asked for. */
  reason?: "overflow" | "auto" | "manual";
}

/** Payload of `session.event` with kind `context`. */
export interface ContextEventPayload {
  /** 1.55.0: the 'used' value at which the next turn compacts first (context.autoCompactPercent of the window, less the room kept for the reply); null when auto-compaction is off or the window is unknown. Many short messages can also trigger it earlier (the history's message cap). */
  autoCompactAt?: number | null;
  /** Where 'window' came from (1.42.0): settings, server, error (named by a refusal), catalog, learned (moved by what requests taught us) or assumed (131072, nothing named one). 'window' itself is never null from 1.42.0. */
  contextWindowSource?: "settings" | "server" | "error" | "catalog" | "learned" | "assumed" | null;
  /** True while 'used' is a local estimate; false once the provider reported it. */
  estimated?: boolean;
  kind?: "context";
  /** Model the window belongs to. */
  model?: string | null;
  /** used/window as a percentage, null when the window is unknown. */
  percent?: number | null;
  /** Vendor serving that model. */
  provider?: string | null;
  /** Tokens the current prompt occupies. */
  used?: number;
  /** Context window of the model in tokens; null when unknown. */
  window?: number | null;
}

/** Payload of `session.event` with kind `context.host`. */
export interface ContextHostEventPayload {
  /** Characters of host text kept, after the cap. */
  chars?: number;
  kind?: "context.host";
  /** The turn the note was added to. */
  turnId: string;
}

/** Payload of `session.event` with kind `diff`. */
export interface DiffEventPayload {
  /** The tool call that made the change (1.29.0). */
  callId?: string | null;
  kind?: "diff";
  /** Unified diff of the change. */
  patch: string;
  /** File that changed. */
  path: string;
}

/** Payload of `session.event` with kind `error`. */
export interface ErrorEventPayload {
  /** One of the protocol error codes. */
  code: string;
  /** Machine-readable facts for the code (1.55.0); absent when the code has none. hook_failed: {plugin, hook (the hook's command line), event (PreToolUse, PostToolUse or Stop), reason (one line), exitCode? (absent when it could not start or timed out), timedOut? (true when it timed out)}. context_window_too_small: {windowTokens, neededTokens}. project_untrusted (1.62.0, browserProjectTrust): {workdir, scopes (the inactive files' scopes), changed (paths new or changed since the trust), browserScopes (of scopes, those a browser may grant), canTrustHere (browserScopes is not empty: a local browser 0.4.0+ that owns the session may trust the folder itself with project.trust.set), browserText (the line for such a browser), legacyBrowserText (the line for a browser that cannot)}; message stays the TUI/IDE line. */
  details?: Record<string, unknown> | null;
  kind?: "error";
  /** Human-readable detail. */
  message: string;
}

/** Payload of `session.event` with kind `goal.changed`. */
export interface GoalChangedEventPayload {
  /** The goal now; null once cleared. */
  goal?: {
    /** Rounds start by themselves only while armed; never after a restart or resume. */
    armed?: boolean;
    /** Set when blocked. */
    blockedReason?: {
      /** Condition code, a closed set (1.51.0): 'round-limit' — the round cap was reached (set by the core); the rest come from the model's goal_update: 'needs-input' — a decision, an answer or an approval from the person; 'no-credentials' — a key, a login or a token is missing or refused; 'no-access' — a permission, a file or a resource it may not reach; 'external' — a service, a tool or the environment outside its control is down or missing; 'other' — anything else (a free-form code the model gave is mapped onto this set, 'other' when nothing fits). Clients localise by this code. */
      code: "round-limit" | "needs-input" | "no-credentials" | "no-access" | "external" | "other";
      /** What is needed to go on, in English as the model (or the core, for round-limit) wrote it: a fallback to show when a client has no text for 'code'. The core does not translate it. */
      message?: string;
    } | null;
    /** UTC ISO-8601. */
    createdAt: string;
    /** What showed it complete. */
    evidence?: string | null;
    /** Goal id. */
    id: string;
    /** Round cap; reaching it blocks with 'round-limit'. */
    maxRounds: number;
    /** What the goal is. */
    objective: string;
    /** active runs rounds while armed; paused, blocked and complete do not. */
    phase: "active" | "paused" | "blocked" | "complete";
    /** Bumped on every change; goal_update must name it. */
    revision: number;
    /** Rounds started so far. */
    rounds?: number;
    /** UTC ISO-8601. */
    updatedAt: string;
  } | null;
  kind?: "goal.changed";
}

/** Payload of `session.event` with kind `hook.continue`. */
export interface HookContinueEventPayload {
  /** The producer's own count so far this turn: Stop-hook continuations (stop_hook), unfinished-work continuations, verify-gate nudges, the retry attempt (provider_retry), budget continuations (budget), empty-answer nudges (other). Before 1.51.0 always the Stop-hook count (0 for other producers). */
  count?: number | null;
  /** Who kept the turn going, inside the payload as 'kind' (1.51.0; the way message.done carries its 'kind'): unfinished_work (the answer listed work it could still do), verify_gate (no fresh check after edits, open to-dos, a deliverable in tmp/), stop_hook (a Stop hook), provider_retry (a failed model call is tried again), overflow (the context overflowed and is summarised), handback (a delegated child handed back), budget (the round budget's probe or automatic continuation), goal (a goal round), other (anything else: an empty answer nudged, a plugin's turn.stopping listener). */
  hookKind?: "unfinished_work" | "verify_gate" | "stop_hook" | "provider_retry" | "overflow" | "handback" | "budget" | "goal" | "other";
  kind?: "hook.continue";
  /** The cap 'count' runs up to, when there is one (1.51.0): unfinished-work continuations (agent.unfinished_continue), verify-gate nudges, Stop-hook continuations, agent.provider_retries (null for a retry of an unreachable server, whose limit is time), agent.auto_budget_continuations, 1 for overflow. */
  limit?: number | null;
  /** What it said, in English (the instruction or the notice); clients that localise build their own line from 'kind', 'count' and 'limit' (1.51.0). */
  reason: string;
}

/** Payload of `session.event` with kind `job.done`. */
export interface JobDoneEventPayload {
  /** Job that ran. */
  jobId: string;
  kind?: "job.done";
  /** Session the run used. */
  sessionId?: string | null;
  /** Job status as the scheduler recorded it. */
  status?: string;
  /** What the run reported. */
  text?: string;
}

/** Payload of `session.event` with kind `job.failed`. */
export interface JobFailedEventPayload {
  /** Job that ran. */
  jobId: string;
  kind?: "job.failed";
  /** Session the run used. */
  sessionId?: string | null;
  /** Job status as the scheduler recorded it. */
  status?: string;
  /** What the run reported, or the error. */
  text?: string;
}

/** Payload of `session.event` with kind `loop.suspected`. */
export interface LoopSuspectedEventPayload {
  /** Repeats seen in the last 20 tool calls. */
  count?: number;
  kind?: "loop.suspected";
  /** Tool whose call repeated. */
  tool: string;
}

/** Payload of `session.event` with kind `lsp.diagnostics`. */
export interface LspDiagnosticsEventPayload {
  /** The tool call whose edit or check produced them, when one did (1.29.0). */
  callId?: string | null;
  /** Diagnostics of every severity. */
  count?: number;
  /** How many of them are errors. */
  errors?: number;
  kind?: "lsp.diagnostics";
  /** File the diagnostics are about. */
  path: string;
  /** How many of them are warnings. */
  warnings?: number;
}

/** Payload of `session.event` with kind `memory.candidate`. */
export interface MemoryCandidateEventPayload {
  /** Pass to memory.confirm. */
  candidateId: string;
  /** shopping | output | site. */
  category: "shopping" | "output" | "site";
  kind?: "memory.candidate";
  /** The preference as it would be stored. */
  text: string;
}

/** Payload of `session.event` with kind `message.delta`. */
export interface MessageDeltaEventPayload {
  kind?: "message.delta";
  /** Text fragment to append to the current message. */
  text: string;
}

/** Payload of `session.event` with kind `message.done`. */
export interface MessageDoneEventPayload {
  /** How many times the turn was resumed after hitting the output limit. */
  continuations?: number;
  /** M90: set on a scheduled reminder the scheduler delivers to the session that created the job (the job's id). It is not a reply of the turn that may be running at that moment; a messenger chat routed to Jarvis does not relay it. Absent otherwise. */
  jobId?: string | null;
  kind?: "message.done";
  /** Optional message classification inside the message.done payload, for example 'interrupted' for the post-stop system note, or 'plan' (1.32.0) for the plan set_mode puts up for review just before its question; it arrives while that set_mode call is still running. */
  messageKind?: "" | "interrupted" | "plan";
  /** 1.70.0 (capability reasoningOnlyFallback): true when the model wrote its answer only in its reasoning, also after being asked again, and this text is that reasoning shown under a marker line instead of an empty_response error. Absent otherwise. */
  reasoningFallback?: boolean | null;
  /** Who produced the message. */
  role?: "assistant" | "user" | "system";
  /** Full message text. */
  text: string;
  /** The answer still hit the output limit and is incomplete. */
  truncated?: boolean;
}

/** Payload of `session.event` with kind `message.reasoning`. */
export interface MessageReasoningEventPayload {
  /** Characters of reasoning so far in this turn. */
  chars?: number;
  kind?: "message.reasoning";
  /** Reasoning fragment; not part of the answer. */
  text?: string;
}

/** Payload of `session.event` with kind `message.user`. */
export interface MessageUserEventPayload {
  /** Files sent along with the prompt. */
  attachments?: ({
    /** Attachment flavour. */
    kind?: "file" | "image" | "text" | "page";
    /** Display name shown under the prompt. */
    name?: string;
    /** Page title, for 'page' (1.7.0). */
    title?: string | null;
    /** Page address, for 'page' (1.7.0). */
    url?: string | null;
  })[];
  /** Set when `text` is a skill command: the skill body the model was given instead. Surfaces show it folded, like a tool call, not inline. */
  expansion?: {
    /** 'skill' for a skill command, 'command' for a built-in such as /init. */
    kind?: "skill" | "command";
    /** The skill or command that ran, e.g. `ralph` or `init`. */
    name: string;
    /** The full instruction the model received. */
    text: string;
  } | null;
  kind?: "message.user";
  /** Whose words these are (1.53.0, capability 'messageOrigin'). Only kind 'human' moves lastPrompt/lastUserAt and pauses Jarvis in a managed session. Null on events stored before 1.53.0; read those as human. A Jarvis wake (the turn's turn.started reason 'jarvis-intake') is kind 'system', surface null: core's text, verbatim with its 'untrusted' fences, never the person's. */
  origin?: {
    /** human (the session's own person), jarvis (reserved for the Jarvis session), schedule, gateway (another member of a messenger chat), subagent (delegation traffic) or system (text core or a model wrote: queued commands, Jarvis wakes). */
    kind: "human" | "jarvis" | "schedule" | "gateway" | "subagent" | "system";
    /** Where it was typed, when known: the client kind from system.hello ('ide', 'tui', 'cli', 'web', 'browser', ...) or the messenger platform ('telegram', 'slack', ...) for human and gateway; null otherwise. */
    surface?: string | null;
  } | null;
  /** Resolved @ references (path, kind, lines, truncated). */
  refs?: (Record<string, unknown>)[];
  /** True when this prompt was queued behind a running turn and then folded into that same turn before its next model call. */
  steered?: boolean;
  /** Prompt text as the user typed it. */
  text: string;
}

/** Payload of `session.event` with kind `mode.changed`. */
export interface ModeChangedEventPayload {
  /** Whether plan-then-auto is in force after this change (1.32.0); absent from an event that only reports delegation. */
  autoAfterPlan?: boolean | null;
  /** Whether delegation mode is now in force, sent when /delegation changes it; absent when only the permission mode moved. */
  delegation?: boolean | null;
  kind?: "mode.changed";
  /** Mode now in effect. */
  mode: "plan" | "accept" | "auto";
}

/** Payload of `session.event` with kind `model.changed`. */
export interface ModelChangedEventPayload {
  /** Effective reasoning effort for the session (CORE-effort). */
  effort?: "low" | "medium" | "high" | "max" | null;
  /** Rule that decided the effort: 'session', 'model', 'vendor' or 'default'. */
  effortSource?: "session" | "model" | "vendor" | "default" | null;
  /** Tiers this model offers, weakest first; [] means it has no effort setting (effort is then null). E.g. Qwen3.8 Flash Next offers low, medium, high. */
  efforts?: ("low" | "medium" | "high" | "max")[] | null;
  kind?: "model.changed";
  /** Model id now in effect. */
  model?: string | null;
  /** Vendor now in effect. */
  provider?: string | null;
}

/** Payload of `session.event` with kind `plan.updated`. */
export interface PlanUpdatedEventPayload {
  /** Steps marked done. */
  done?: number;
  kind?: "plan.updated";
  /** The next pending step as 'S3 <title>'; null when none is left. */
  next?: string | null;
  /** The plan file, relative to the workdir. */
  path: string;
  /** Where the plan stands. */
  status: "active" | "done" | "archived";
  /** The plan's title. */
  title: string;
  /** Steps in the plan. */
  total?: number;
}

/** Payload of `session.event` with kind `provider.retry`. */
export interface ProviderRetryEventPayload {
  /** The retry about to run, 1-based; for 'unreachable', the retries of the unreachable server so far in this call (1.51.0; before, the next charged retry). */
  attempt: number;
  /** Seconds before it runs. */
  delaySec: number;
  /** Short class of the failure, e.g. ReadTimeout. */
  error: string;
  kind?: "provider.retry";
  /** Retries allowed (agent.provider_retries); null for an 'unreachable' retry, whose limit is time (see waitLeftSec), not a count (1.51.0). */
  max?: number | null;
  /** Why (1.51.0): 'unreachable' — the call never reached the server (DNS, refused, unreachable, connect timeout) and is retried until agent.provider_connect_wait_sec has passed; 'silent' — the server sent no first token, or nothing between events, for agent.provider_first_token_sec / provider_idle_sec; 'transient' — anything else worth another try (429, 5xx, a reset connection, a read timeout). */
  reason?: "unreachable" | "silent" | "transient";
  /** Seconds left of the agent.provider_connect_wait_sec budget for an 'unreachable' retry; null for the others (1.51.0). */
  waitLeftSec?: number | null;
}

/** Payload of `session.event` with kind `provider.waiting`. */
export interface ProviderWaitingEventPayload {
  kind?: "provider.waiting";
  /** 'first_token' before the call's first event, 'idle' between events. */
  phase: "first_token" | "idle";
  /** Seconds of silence so far. */
  sinceSec: number;
}

/** Payload of `session.event` with kind `question.answered`. */
export interface QuestionAnsweredEventPayload {
  /** One per question. */
  answers?: ({
    /** Declined (Esc, or no way to ask). */
    declined?: boolean;
    /** Picked option labels. */
    selected?: string[];
    /** Typed text; null when withheld. */
    text?: string | null;
    /** Nobody answered. */
    timedOut?: boolean;
    /** A secret question: nothing kept. */
    withheld?: boolean;
  })[];
  /** Who or what ended it: origin, origin-timeout, origin-unreachable, client, jarvis, timeout, interrupted, error, unknown. */
  by: string;
  kind?: "question.answered";
  /** The question request. */
  requestId: string;
  /** Milliseconds from asked to answered. */
  waitedMs?: number;
}

/** Payload of `session.event` with kind `question.asked`. */
export interface QuestionAskedEventPayload {
  /** As approval.asked.askedConn. */
  askedConn: string;
  kind?: "question.asked";
  /** Only a person could answer it. */
  personOnly?: boolean;
  /** QuestionRequest.kind ('mode'). */
  questionKind?: string | null;
  /** The batch. */
  questions?: ({
    /** The tab title. */
    header?: string | null;
    /** The option labels. */
    options?: string[];
    /** The question. */
    question: string;
    /** Its answer is never stored. */
    secret?: boolean;
  })[];
  /** The question request. */
  requestId: string;
  /** QuestionRequest.route when asked. */
  route?: string | null;
}

/** Payload of `session.event` with kind `session.forked`. */
export interface SessionForkedEventPayload {
  /** Last inherited turn. */
  atTurnId?: string | null;
  /** Session the history came from. */
  fromSessionId: string;
  /** Messages inherited. */
  historyLen?: number;
  kind?: "session.forked";
}

/** Payload of `session.event` with kind `step.done`. */
export interface StepDoneEventPayload {
  /** Of those, served from cache. */
  cachedInputTokens?: number | null;
  /** Time from the first token to the end, ms. */
  decodeMs?: number;
  /** Why the call failed, when it did. */
  error?: string | null;
  /** The failure's code (1.51.0), the one the turn's 'error' event carries: the provider's ProviderError code (internal, timeout, invalid_params, auth_expired, image_rejected, model_not_configured, not_found, …), 'internal' for anything else, 'interrupted' for a call Stop cut short; null for a call that ended normally. */
  errorCode?: string | null;
  /** Prompt tokens the provider reported. */
  inputTokens?: number;
  kind?: "step.done";
  /** end_turn, tool_use, max_tokens, interrupted, error, … as the call ended. */
  outcome: string;
  /** Completion tokens reported. */
  outputTokens?: number;
  /** Everything the call thought, settled, as message.reasoning streamed; partial for an errored or interrupted call (1.50.0). */
  reasoning?: string;
  /** Thinking tokens (estimated when unsplit). */
  reasoningTokens?: number;
  /** Model call number within the turn, from 1. */
  step: number;
  /** Everything the call wrote, settled (1.44.0): the same text its message.delta events streamed, stored once. An errored or interrupted call carries what streamed before it stopped (1.50.0). */
  text?: string;
  /** Tool calls the call asked for. */
  toolCalls?: number;
  /** Whole call, ms. */
  totalMs?: number;
  /** Time to the first streamed token, ms. */
  ttftMs?: number;
  /** Turn the call belongs to. */
  turnId?: string | null;
}

/** Payload of `session.event` with kind `step.started`. */
export interface StepStartedEventPayload {
  kind?: "step.started";
  /** Model called. */
  model?: string | null;
  /** Vendor called. */
  provider?: string | null;
  /** Model call number within the turn, from 1. */
  step: number;
  /** Turn the call belongs to. */
  turnId?: string | null;
}

/** Payload of `session.event` with kind `subagent.done`. */
export interface SubagentDoneEventPayload {
  /** Subagent that finished. */
  agentId: string;
  /** Tool-round budget cap. */
  budget?: number;
  /** How many child tool calls were denied in this run. */
  deniedCalls?: number;
  /** Unique names of tools whose calls were denied. */
  deniedTools?: string[];
  kind?: "subagent.done";
  /** Named agent that ran, when there was one. */
  name?: string;
  /** False when it failed. */
  ok?: boolean;
  /** Why it ended: complete, budget, timeout, error, interrupted or denied. */
  reason?: string;
  /** Final report. */
  result?: string;
  /** Tool rounds used by the subagent. */
  rounds?: number;
  /** The subagent's own session. */
  sessionId?: string | null;
  /** Terminal state: done, error or interrupted. */
  status?: "queued" | "running" | "done" | "error" | "interrupted";
  /** The subagent's final answer. */
  summary?: string;
  /** One-line label for the delegation, written by the delegating model in the user's language; empty when it wrote none. */
  title?: string;
  /** Tokens the subagent consumed. */
  usage?: {
    /** Prompt tokens the subagent used. */
    inputTokens?: number;
    /** Completion tokens the subagent used. */
    outputTokens?: number;
  };
}

/** Payload of `session.event` with kind `subagent.spawn`. */
export interface SubagentSpawnEventPayload {
  /** Id correlating this subagent's events. */
  agentId: string;
  kind?: "subagent.spawn";
  /** Named agent that was spawned. */
  name?: string;
  /** The subagent's own session, once it has one. */
  sessionId?: string | null;
  /** State at spawn: queued until a concurrency slot frees up. */
  status?: "queued" | "running" | "done" | "error" | "interrupted";
  /** Task it was given. */
  task?: string;
  /** One-line label for the delegation, written by the delegating model in the user's language; empty when it wrote none. */
  title?: string;
}

/** Payload of `session.event` with kind `subagent.update`. */
export interface SubagentUpdateEventPayload {
  /** Subagent reporting progress. */
  agentId: string;
  kind?: "subagent.update";
  /** Most recent text the subagent produced. */
  lastText?: string;
  /** Named agent that is running, when there is one. */
  name?: string;
  /** The subagent's own session. */
  sessionId?: string | null;
  /** Lifecycle state. */
  status?: "queued" | "running" | "done" | "error" | "interrupted";
  /** Human-readable progress text. */
  text?: string;
  /** One-line label for the delegation, written by the delegating model in the user's language; empty when it wrote none. */
  title?: string;
  /** Tokens the subagent has used so far, cumulative; sent with every update so a surface can show a long delegation is still moving. */
  usage?: {
    /** Prompt tokens the subagent used. */
    inputTokens?: number;
    /** Completion tokens the subagent used. */
    outputTokens?: number;
  } | null;
}

/** Payload of `session.event` with kind `team.task.update`. */
export interface TeamTaskUpdateEventPayload {
  /** 1-based worker index that owns the task. */
  agentN?: number | null;
  /** Worker that owns the task. */
  assignee?: string | null;
  kind?: "team.task.update";
  /** How many times a merge conflict re-queued it. */
  retries?: number;
  /** New state. */
  status?: "pending" | "queued" | "claimed" | "running" | "done" | "conflict" | "merged" | "failed";
  /** Task that changed. */
  taskId: string;
  /** Team the task belongs to. */
  teamId: string;
}

/** Payload of `session.event` with kind `todos.updated`. */
export interface TodosUpdatedEventPayload {
  kind?: "todos.updated";
  /** The whole list, in order. */
  todos?: ({
    /** What the step is. */
    content: string;
    /** Stable id within the list. */
    id: string;
    /** Progress. */
    status: "pending" | "in_progress" | "completed";
  })[];
}

/** Payload of `session.event` with kind `tool.call`. */
export interface ToolCallEventPayload {
  /** Arguments supplied. */
  args?: Record<string, unknown>;
  /** Id pairing this call with its tool.result. */
  callId: string;
  kind?: "tool.call";
  /** Tool being called. */
  name: string;
}

/** Payload of `session.event` with kind `tool.progress`. */
export interface ToolProgressEventPayload {
  /** Id of the tool.call this output belongs to. */
  callId: string;
  /** Raw output fragment, in order. */
  chunk?: string;
  kind?: "tool.progress";
  /** Tool that is running. */
  name: string;
  /** 1.55.0: the host's line for the state, e.g. 'waiting for the page'. */
  note?: string | null;
  /** 0-based index of this progress within the call. */
  seq?: number;
  /** 1.55.0, host tools: set when the host reported a state with tool.progress (chunk is then usually empty): 'waiting' shows the card as waiting (with note), 'running' clears it. Absent on ordinary output chunks. */
  state?: "running" | "waiting" | null;
  /** Which stream the chunk came from. */
  stream?: "stdout" | "stderr";
  /** True on the final progress when the byte cap stopped the tail. */
  truncated?: boolean;
}

/** Payload of `session.event` with kind `tool.result`. */
export interface ToolResultEventPayload {
  /** Id of the matching tool.call. */
  callId: string;
  /** A host tool's content blocks: text inline, images as contentRef (session.toolContent). Absent for sensitive results (1.7.0). */
  content?: ({
    /** In a tool.result event, an image is sent as a reference instead of its bytes; fetch them with session.toolContent (1.7.0). */
    contentRef?: string | null;
    /** Base64 bytes, for 'image'. */
    data?: string | null;
    /** For 'image' (1.37.0): a picture taken only to look at (a screenshot). The model sees it in the next request; after that it stays in the conversation as a one-line text stub, so the requests after it share a prefix and a long session does not carry old pictures. */
    ephemeral?: boolean | null;
    /** e.g. image/png, for 'image'. */
    mediaType?: string | null;
    /** Text, for 'text'. */
    text?: string | null;
    /** Block kind. */
    type: "text" | "image";
  })[] | null;
  /** Failure detail when ok is false. */
  error?: string | null;
  kind?: "tool.result";
  /** Host-tool facts for surfaces (e.g. pages for page preview cards); not shown to the model. Forwarded as the host gave it, also for sensitive results; dropped above 16 KB (addendum 13). */
  meta?: Record<string, unknown> | null;
  /** Tool that ran. */
  name: string;
  /** False when the tool failed. */
  ok: boolean;
  /** Output handed back to the model. */
  output?: string;
}

/** Payload of `session.event` with kind `turn.dequeued`. */
export interface TurnDequeuedEventPayload {
  kind?: "turn.dequeued";
  /** Prompts still waiting after this one left. */
  queued?: number;
  /** started = it is now running, dropped = it was discarded, steered = it was merged into the running turn. */
  reason?: "started" | "dropped" | "steered";
  /** Turn id that left the queue. */
  turnId: string;
}

/** Payload of `session.event` with kind `turn.done`. */
export interface TurnDoneEventPayload {
  /** Compactions so far when the turn ended (1.46.0); a later one moves the cut. */
  compactions?: number | null;
  /** Stored history length when the turn ended (1.46.0); where a fork cuts. */
  historyLen?: number | null;
  kind?: "turn.done";
  /** Why the turn ended. budget = the tool-round budget ran out; the turn reported what it had done before ending. stalled = consecutive rounds made no new tool or file progress. empty_response = the model ended with no text and no tool call, again after one nudge (1.23.0); an error event with code empty_response precedes it. */
  reason?: "complete" | "interrupted" | "error" | "denied" | "timeout" | "budget" | "stalled" | "empty_response";
  /** True when the daemon wrote this event itself to close a turn a crash left open, rather than the turn reporting its own end (CORE-dangling-turns). The turn produced no further output after the events already stored. */
  synthetic?: boolean;
  /** Turn that ended. */
  turnId: string;
}

/** Payload of `session.event` with kind `turn.outcome`. */
export interface TurnOutcomeEventPayload {
  /** user (a 👍/👎), host, or judge (a detector). */
  by: "user" | "host" | "judge";
  kind?: "turn.outcome";
  /** ok | failed | corrected | abandoned. */
  outcome: "ok" | "failed" | "corrected" | "abandoned";
  /** Why, at most 200 characters. */
  reason?: string | null;
  /** The turn judged. */
  turnId: string;
}

/** Payload of `session.event` with kind `turn.queued`. */
export interface TurnQueuedEventPayload {
  /** How many files or images the queued prompt carries. */
  attachments?: number | null;
  kind?: "turn.queued";
  /** 1-based place in the queue behind the running turn. */
  position: number;
  /** Prompts waiting in the queue after this one was added. */
  queued: number;
  /** The queued prompt's own text, cut to 300 characters, so a surface that did not send it (another client, a reconnect) can still list it. Absent from older cores: show a placeholder then. */
  text?: string | null;
  /** Turn id assigned to the queued prompt. */
  turnId: string;
}

/** Payload of `session.event` with kind `turn.started`. */
export interface TurnStartedEventPayload {
  /** The goal the round works on (1.50.0); absent otherwise. */
  goalId?: string | null;
  /** A goal round's number, from 1 (reason 'goal', 1.50.0); absent on every other turn. */
  goalRound?: number | null;
  /** Who started the turn (1.8.0). 'system' = session.continue: the input is a [system] note, no message.user is emitted, and surfaces show a status line instead of a user bubble. Exception (1.53.0): a Jarvis wake (reason 'jarvis-intake') emits its text as message.user with origin {kind: 'system', surface: null} right after this event; prompt stays null. */
  initiator?: "user" | "system";
  kind?: "turn.started";
  /** True for a Jarvis status turn (M90 sessionAside, session_ask modes idle/queue): the turn was offered no tools and ran none, so it could not start or change work. Null on every other turn. */
  noTools?: boolean | null;
  /** The prompt that opened it; null when there is none. */
  prompt?: string | null;
  /** True when this turn waited in the prompt queue first. */
  queued?: boolean;
  /** Why a system turn started, e.g. 'handback' (1.8.0), 'goal' (1.50.0), 'jarvis-intake' (a Jarvis wake, 1.53.0). */
  reason?: string | null;
  /** Turn that is now running. */
  turnId: string;
}

/** Payload of `session.event` with kind `usage`. */
export interface UsageEventPayload {
  /** Of inputTokens, how many the server answered from its prompt cache, when it reports that (1.20.0). */
  cachedInputTokens?: number | null;
  /** Prompt tokens consumed. */
  inputTokens?: number;
  kind?: "usage";
  /** Model that served the call (1.7.0). */
  model?: string | null;
  /** Completion tokens produced. */
  outputTokens?: number;
  /** Vendor that served the call (1.7.0). */
  provider?: string | null;
  /** llama.cpp's own timings when the server sends them (1.25.0): prompt_n, prompt_ms, cache_n, predicted_n, predicted_ms. A first token much later than prompt_ms was spent waiting for a slot. */
  timings?: Record<string, number> | null;
}

/** Payload of `session.event` with kind `vision.unavailable`. */
export interface VisionUnavailableEventPayload {
  /** How many images went unseen in this report. */
  count?: number;
  /** Short text of why the vision slot failed ('describe_failed' only). */
  error?: string | null;
  kind?: "vision.unavailable";
  /** The session's model that could not see. */
  model?: string | null;
  /** The session's provider. */
  provider?: string | null;
  /** 'no_vision_model': the session's model cannot see images and models.categories.vision is not set (or does not resolve to a model that can). 'describe_failed': the vision slot is set but did not describe the image (see 'error'). */
  reason: "no_vision_model" | "describe_failed";
  /** 'attachment': the user's message; 'tool': a tool result (view_image, a screenshot). */
  source: "attachment" | "tool";
  /** models.categories.vision as configured ('vendor:model' or a profile id); null if unset. */
  visionModel?: string | null;
}

/** Maps every `session.event` kind to its payload type. */
export interface SessionEventKindMap {
  "agent.changed": AgentChangedEventPayload;
  "approval.answered": ApprovalAnsweredEventPayload;
  "approval.asked": ApprovalAskedEventPayload;
  "audio.spoken": AudioSpokenEventPayload;
  "checkpoint.restored": CheckpointRestoredEventPayload;
  "checkpoint.updated": CheckpointUpdatedEventPayload;
  "command.progress": CommandProgressEventPayload;
  "command.result": CommandResultEventPayload;
  "compaction": CompactionEventPayload;
  "compaction.started": CompactionStartedEventPayload;
  "context": ContextEventPayload;
  "context.host": ContextHostEventPayload;
  "diff": DiffEventPayload;
  "error": ErrorEventPayload;
  "goal.changed": GoalChangedEventPayload;
  "hook.continue": HookContinueEventPayload;
  "job.done": JobDoneEventPayload;
  "job.failed": JobFailedEventPayload;
  "loop.suspected": LoopSuspectedEventPayload;
  "lsp.diagnostics": LspDiagnosticsEventPayload;
  "memory.candidate": MemoryCandidateEventPayload;
  "message.delta": MessageDeltaEventPayload;
  "message.done": MessageDoneEventPayload;
  "message.reasoning": MessageReasoningEventPayload;
  "message.user": MessageUserEventPayload;
  "mode.changed": ModeChangedEventPayload;
  "model.changed": ModelChangedEventPayload;
  "plan.updated": PlanUpdatedEventPayload;
  "provider.retry": ProviderRetryEventPayload;
  "provider.waiting": ProviderWaitingEventPayload;
  "question.answered": QuestionAnsweredEventPayload;
  "question.asked": QuestionAskedEventPayload;
  "session.forked": SessionForkedEventPayload;
  "step.done": StepDoneEventPayload;
  "step.started": StepStartedEventPayload;
  "subagent.done": SubagentDoneEventPayload;
  "subagent.spawn": SubagentSpawnEventPayload;
  "subagent.update": SubagentUpdateEventPayload;
  "team.task.update": TeamTaskUpdateEventPayload;
  "todos.updated": TodosUpdatedEventPayload;
  "tool.call": ToolCallEventPayload;
  "tool.progress": ToolProgressEventPayload;
  "tool.result": ToolResultEventPayload;
  "turn.dequeued": TurnDequeuedEventPayload;
  "turn.done": TurnDoneEventPayload;
  "turn.outcome": TurnOutcomeEventPayload;
  "turn.queued": TurnQueuedEventPayload;
  "turn.started": TurnStartedEventPayload;
  "usage": UsageEventPayload;
  "vision.unavailable": VisionUnavailableEventPayload;
}

export type SessionEventKind = keyof SessionEventKindMap;
export const SESSION_EVENT_KINDS: readonly SessionEventKind[] = [
  "agent.changed",
  "approval.answered",
  "approval.asked",
  "audio.spoken",
  "checkpoint.restored",
  "checkpoint.updated",
  "command.progress",
  "command.result",
  "compaction",
  "compaction.started",
  "context",
  "context.host",
  "diff",
  "error",
  "goal.changed",
  "hook.continue",
  "job.done",
  "job.failed",
  "loop.suspected",
  "lsp.diagnostics",
  "memory.candidate",
  "message.delta",
  "message.done",
  "message.reasoning",
  "message.user",
  "mode.changed",
  "model.changed",
  "plan.updated",
  "provider.retry",
  "provider.waiting",
  "question.answered",
  "question.asked",
  "session.forked",
  "step.done",
  "step.started",
  "subagent.done",
  "subagent.spawn",
  "subagent.update",
  "team.task.update",
  "todos.updated",
  "tool.call",
  "tool.progress",
  "tool.result",
  "turn.dequeued",
  "turn.done",
  "turn.outcome",
  "turn.queued",
  "turn.started",
  "usage",
  "vision.unavailable",
];

// ---------------------------------------------------------------------------
// Maps
// ---------------------------------------------------------------------------

/** Every JSON-RPC method, with its params and result types. */
export interface MethodMap {
  "agent.bindChannel": { params: AgentBindChannelParams; result: AgentBindChannelResult };
  "agent.create": { params: AgentCreateParams; result: AgentCreateResult };
  "agent.delete": { params: AgentDeleteParams; result: AgentDeleteResult };
  "agent.list": { params: AgentListParams; result: AgentListResult };
  "agent.spawn": { params: AgentSpawnParams; result: AgentSpawnResult };
  "approval.ask": { params: ApprovalAskParams; result: ApprovalAskResult };
  "approval.evaluate": { params: ApprovalEvaluateParams; result: ApprovalEvaluateResult };
  "approval.list": { params: ApprovalListParams; result: ApprovalListResult };
  "approval.request": { params: ApprovalRequestParams; result: ApprovalRequestResult };
  "approval.respond": { params: ApprovalRespondParams; result: ApprovalRespondResult };
  "audio.capabilities": { params: AudioCapabilitiesParams; result: AudioCapabilitiesResult };
  "audio.install": { params: AudioInstallParams; result: AudioInstallResult };
  "audio.record.start": { params: AudioRecordStartParams; result: AudioRecordStartResult };
  "audio.record.stop": { params: AudioRecordStopParams; result: AudioRecordStopResult };
  "audio.speak": { params: AudioSpeakParams; result: AudioSpeakResult };
  "audio.transcribe": { params: AudioTranscribeParams; result: AudioTranscribeResult };
  "audio.voices": { params: AudioVoicesParams; result: AudioVoicesResult };
  "browser.login.cancel": { params: BrowserLoginCancelParams; result: BrowserLoginCancelResult };
  "browser.login.code": { params: BrowserLoginCodeParams; result: BrowserLoginCodeResult };
  "browser.login.done": { params: BrowserLoginDoneParams; result: BrowserLoginDoneResult };
  "browser.login.list": { params: BrowserLoginListParams; result: BrowserLoginListResult };
  "browser.login.open": { params: BrowserLoginOpenParams; result: BrowserLoginOpenResult };
  "browser.module.apparmor": { params: BrowserModuleApparmorParams; result: BrowserModuleApparmorResult };
  "browser.module.install": { params: BrowserModuleInstallParams; result: BrowserModuleInstallResult };
  "browser.module.status": { params: BrowserModuleStatusParams; result: BrowserModuleStatusResult };
  "browser.module.uninstall": { params: BrowserModuleUninstallParams; result: BrowserModuleUninstallResult };
  "browser.module.update": { params: BrowserModuleUpdateParams; result: BrowserModuleUpdateResult };
  "browser.profile.clear": { params: BrowserProfileClearParams; result: BrowserProfileClearResult };
  "browser.view.ack": { params: BrowserViewAckParams; result: BrowserViewAckResult };
  "browser.view.close": { params: BrowserViewCloseParams; result: BrowserViewCloseResult };
  "browser.view.input": { params: BrowserViewInputParams; result: BrowserViewInputResult };
  "browser.view.open": { params: BrowserViewOpenParams; result: BrowserViewOpenResult };
  "checkpoint.delete": { params: CheckpointDeleteParams; result: CheckpointDeleteResult };
  "checkpoint.diff": { params: CheckpointDiffParams; result: CheckpointDiffResult };
  "checkpoint.list": { params: CheckpointListParams; result: CheckpointListResult };
  "checkpoint.restore": { params: CheckpointRestoreParams; result: CheckpointRestoreResult };
  "command.list": { params: CommandListParams; result: CommandListResult };
  "command.run": { params: CommandRunParams; result: CommandRunResult };
  "extension.configure": { params: ExtensionConfigureParams; result: ExtensionConfigureResult };
  "extension.disable": { params: ExtensionDisableParams; result: ExtensionDisableResult };
  "extension.enable": { params: ExtensionEnableParams; result: ExtensionEnableResult };
  "extension.list": { params: ExtensionListParams; result: ExtensionListResult };
  "extension.reload": { params: ExtensionReloadParams; result: ExtensionReloadResult };
  "external.clis": { params: ExternalClisParams; result: ExternalClisResult };
  "external.clis.confirmPath": { params: ExternalClisConfirmPathParams; result: ExternalClisConfirmPathResult };
  "external.close": { params: ExternalCloseParams; result: ExternalCloseResult };
  "external.create": { params: ExternalCreateParams; result: ExternalCreateResult };
  "external.get": { params: ExternalGetParams; result: ExternalGetResult };
  "external.interrupt": { params: ExternalInterruptParams; result: ExternalInterruptResult };
  "external.list": { params: ExternalListParams; result: ExternalListResult };
  "external.open": { params: ExternalOpenParams; result: ExternalOpenResult };
  "external.read": { params: ExternalReadParams; result: ExternalReadResult };
  "external.send": { params: ExternalSendParams; result: ExternalSendResult };
  "external.setMode": { params: ExternalSetModeParams; result: ExternalSetModeResult };
  "external.setModel": { params: ExternalSetModelParams; result: ExternalSetModelResult };
  "external.terminalSnapshot": { params: ExternalTerminalSnapshotParams; result: ExternalTerminalSnapshotResult };
  "external.unwatch": { params: ExternalUnwatchParams; result: ExternalUnwatchResult };
  "feedback.preview": { params: FeedbackPreviewParams; result: FeedbackPreviewResult };
  "feedback.send": { params: FeedbackSendParams; result: FeedbackSendResult };
  "file.complete": { params: FileCompleteParams; result: FileCompleteResult };
  "fs.glob": { params: FsGlobParams; result: FsGlobResult };
  "fs.hash": { params: FsHashParams; result: FsHashResult };
  "fs.list": { params: FsListParams; result: FsListResult };
  "fs.read": { params: FsReadParams; result: FsReadResult };
  "fs.stat": { params: FsStatParams; result: FsStatResult };
  "fs.write": { params: FsWriteParams; result: FsWriteResult };
  "gateway.bind": { params: GatewayBindParams; result: GatewayBindResult };
  "gateway.list": { params: GatewayListParams; result: GatewayListResult };
  "gateway.sync": { params: GatewaySyncParams; result: GatewaySyncResult };
  "gateway.unbind": { params: GatewayUnbindParams; result: GatewayUnbindResult };
  "goal.clear": { params: GoalClearParams; result: GoalClearResult };
  "goal.get": { params: GoalGetParams; result: GoalGetResult };
  "goal.pause": { params: GoalPauseParams; result: GoalPauseResult };
  "goal.resume": { params: GoalResumeParams; result: GoalResumeResult };
  "goal.set": { params: GoalSetParams; result: GoalSetResult };
  "guidelines.get": { params: GuidelinesGetParams; result: GuidelinesGetResult };
  "guidelines.set": { params: GuidelinesSetParams; result: GuidelinesSetResult };
  "host.human.answer": { params: HostHumanAnswerParams; result: HostHumanAnswerResult };
  "host.human.ended": { params: HostHumanEndedParams; result: HostHumanEndedResult };
  "host.human.needed": { params: HostHumanNeededParams; result: HostHumanNeededResult };
  "host.human.status": { params: HostHumanStatusParams; result: HostHumanStatusResult };
  "host.turnContext": { params: HostTurnContextParams; result: HostTurnContextResult };
  "host.view.ack": { params: HostViewAckParams; result: HostViewAckResult };
  "host.view.ended": { params: HostViewEndedParams; result: HostViewEndedResult };
  "host.view.frame": { params: HostViewFrameParams; result: HostViewFrameResult };
  "host.view.input": { params: HostViewInputParams; result: HostViewInputResult };
  "host.view.start": { params: HostViewStartParams; result: HostViewStartResult };
  "host.view.stop": { params: HostViewStopParams; result: HostViewStopResult };
  "integration.install": { params: IntegrationInstallParams; result: IntegrationInstallResult };
  "integration.list": { params: IntegrationListParams; result: IntegrationListResult };
  "integration.uninstall": { params: IntegrationUninstallParams; result: IntegrationUninstallResult };
  "jarvis.agenda.close": { params: JarvisAgendaCloseParams; result: JarvisAgendaCloseResult };
  "jarvis.agenda.create": { params: JarvisAgendaCreateParams; result: JarvisAgendaCreateResult };
  "jarvis.agenda.get": { params: JarvisAgendaGetParams; result: JarvisAgendaGetResult };
  "jarvis.agenda.list": { params: JarvisAgendaListParams; result: JarvisAgendaListResult };
  "jarvis.agenda.update": { params: JarvisAgendaUpdateParams; result: JarvisAgendaUpdateResult };
  "jarvis.briefing.get": { params: JarvisBriefingGetParams; result: JarvisBriefingGetResult };
  "jarvis.briefing.set": { params: JarvisBriefingSetParams; result: JarvisBriefingSetResult };
  "jarvis.browser.clearProfile": { params: JarvisBrowserClearProfileParams; result: JarvisBrowserClearProfileResult };
  "jarvis.browser.start": { params: JarvisBrowserStartParams; result: JarvisBrowserStartResult };
  "jarvis.browser.status": { params: JarvisBrowserStatusParams; result: JarvisBrowserStatusResult };
  "jarvis.browser.stop": { params: JarvisBrowserStopParams; result: JarvisBrowserStopResult };
  "jarvis.decision.correct": { params: JarvisDecisionCorrectParams; result: JarvisDecisionCorrectResult };
  "jarvis.decisions.list": { params: JarvisDecisionsListParams; result: JarvisDecisionsListResult };
  "jarvis.decisions.revoke": { params: JarvisDecisionsRevokeParams; result: JarvisDecisionsRevokeResult };
  "jarvis.decisions.update": { params: JarvisDecisionsUpdateParams; result: JarvisDecisionsUpdateResult };
  "jarvis.delegation.list": { params: JarvisDelegationListParams; result: JarvisDelegationListResult };
  "jarvis.delegation.revoke": { params: JarvisDelegationRevokeParams; result: JarvisDelegationRevokeResult };
  "jarvis.delegation.set": { params: JarvisDelegationSetParams; result: JarvisDelegationSetResult };
  "jarvis.disable": { params: JarvisDisableParams; result: JarvisDisableResult };
  "jarvis.enable": { params: JarvisEnableParams; result: JarvisEnableResult };
  "jarvis.escalations.dismiss": { params: JarvisEscalationsDismissParams; result: JarvisEscalationsDismissResult };
  "jarvis.escalations.list": { params: JarvisEscalationsListParams; result: JarvisEscalationsListResult };
  "jarvis.handback": { params: JarvisHandbackParams; result: JarvisHandbackResult };
  "jarvis.ledger": { params: JarvisLedgerParams; result: JarvisLedgerResult };
  "jarvis.loop.pause": { params: JarvisLoopPauseParams; result: JarvisLoopPauseResult };
  "jarvis.loop.reports": { params: JarvisLoopReportsParams; result: JarvisLoopReportsResult };
  "jarvis.loop.resume": { params: JarvisLoopResumeParams; result: JarvisLoopResumeResult };
  "jarvis.loop.run": { params: JarvisLoopRunParams; result: JarvisLoopRunResult };
  "jarvis.loop.status": { params: JarvisLoopStatusParams; result: JarvisLoopStatusResult };
  "jarvis.onboarding.get": { params: JarvisOnboardingGetParams; result: JarvisOnboardingGetResult };
  "jarvis.onboarding.restart": { params: JarvisOnboardingRestartParams; result: JarvisOnboardingRestartResult };
  "jarvis.onboarding.set": { params: JarvisOnboardingSetParams; result: JarvisOnboardingSetResult };
  "jarvis.orders.list": { params: JarvisOrdersListParams; result: JarvisOrdersListResult };
  "jarvis.orders.revoke": { params: JarvisOrdersRevokeParams; result: JarvisOrdersRevokeResult };
  "jarvis.overview": { params: JarvisOverviewParams; result: JarvisOverviewResult };
  "jarvis.project.alias": { params: JarvisProjectAliasParams; result: JarvisProjectAliasResult };
  "jarvis.project.expose": { params: JarvisProjectExposeParams; result: JarvisProjectExposeResult };
  "jarvis.project.list": { params: JarvisProjectListParams; result: JarvisProjectListResult };
  "jarvis.project.rename": { params: JarvisProjectRenameParams; result: JarvisProjectRenameResult };
  "jarvis.proposal.list": { params: JarvisProposalListParams; result: JarvisProposalListResult };
  "jarvis.session.set": { params: JarvisSessionSetParams; result: JarvisSessionSetResult };
  "jarvis.status": { params: JarvisStatusParams; result: JarvisStatusResult };
  "jarvis.takeover": { params: JarvisTakeoverParams; result: JarvisTakeoverResult };
  "jarvis.vault.add": { params: JarvisVaultAddParams; result: JarvisVaultAddResult };
  "jarvis.vault.fillStep": { params: JarvisVaultFillStepParams; result: JarvisVaultFillStepResult };
  "jarvis.vault.list": { params: JarvisVaultListParams; result: JarvisVaultListResult };
  "jarvis.vault.replace": { params: JarvisVaultReplaceParams; result: JarvisVaultReplaceResult };
  "jarvis.vault.revoke": { params: JarvisVaultRevokeParams; result: JarvisVaultRevokeResult };
  "jarvis.vault.update": { params: JarvisVaultUpdateParams; result: JarvisVaultUpdateResult };
  "jarvis.vault.uses": { params: JarvisVaultUsesParams; result: JarvisVaultUsesResult };
  "job.cancel": { params: JobCancelParams; result: JobCancelResult };
  "job.delete": { params: JobDeleteParams; result: JobDeleteResult };
  "job.list": { params: JobListParams; result: JobListResult };
  "job.nextRunForClient": { params: JobNextRunForClientParams; result: JobNextRunForClientResult };
  "job.preview": { params: JobPreviewParams; result: JobPreviewResult };
  "job.runNow": { params: JobRunNowParams; result: JobRunNowResult };
  "job.runs": { params: JobRunsParams; result: JobRunsResult };
  "job.schedule": { params: JobScheduleParams; result: JobScheduleResult };
  "job.update": { params: JobUpdateParams; result: JobUpdateResult };
  "llm.sample": { params: LlmSampleParams; result: LlmSampleResult };
  "lsp.catalog": { params: LspCatalogParams; result: LspCatalogResult };
  "lsp.install": { params: LspInstallParams; result: LspInstallResult };
  "lsp.restart": { params: LspRestartParams; result: LspRestartResult };
  "lsp.status": { params: LspStatusParams; result: LspStatusResult };
  "lsp.toolchain.cancel": { params: LspToolchainCancelParams; result: LspToolchainCancelResult };
  "lsp.toolchain.remove": { params: LspToolchainRemoveParams; result: LspToolchainRemoveResult };
  "machine.add": { params: MachineAddParams; result: MachineAddResult };
  "machine.answer": { params: MachineAnswerParams; result: MachineAnswerResult };
  "machine.connect": { params: MachineConnectParams; result: MachineConnectResult };
  "machine.disconnect": { params: MachineDisconnectParams; result: MachineDisconnectResult };
  "machine.list": { params: MachineListParams; result: MachineListResult };
  "machine.remove": { params: MachineRemoveParams; result: MachineRemoveResult };
  "machine.sshHosts": { params: MachineSshHostsParams; result: MachineSshHostsResult };
  "machine.sshKeys": { params: MachineSshKeysParams; result: MachineSshKeysResult };
  "machine.update": { params: MachineUpdateParams; result: MachineUpdateResult };
  "mcp.add": { params: McpAddParams; result: McpAddResult };
  "mcp.authorize": { params: McpAuthorizeParams; result: McpAuthorizeResult };
  "mcp.authorize.complete": { params: McpAuthorizeCompleteParams; result: McpAuthorizeCompleteResult };
  "mcp.catalog": { params: McpCatalogParams; result: McpCatalogResult };
  "mcp.deauthorize": { params: McpDeauthorizeParams; result: McpDeauthorizeResult };
  "mcp.list": { params: McpListParams; result: McpListResult };
  "mcp.preset.apply": { params: McpPresetApplyParams; result: McpPresetApplyResult };
  "mcp.preset.check": { params: McpPresetCheckParams; result: McpPresetCheckResult };
  "mcp.preset.list": { params: McpPresetListParams; result: McpPresetListResult };
  "mcp.preset.remove": { params: McpPresetRemoveParams; result: McpPresetRemoveResult };
  "mcp.reload": { params: McpReloadParams; result: McpReloadResult };
  "mcp.remove": { params: McpRemoveParams; result: McpRemoveResult };
  "mcp.test": { params: McpTestParams; result: McpTestResult };
  "mcp.update": { params: McpUpdateParams; result: McpUpdateResult };
  "memory.confirm": { params: MemoryConfirmParams; result: MemoryConfirmResult };
  "memory.delete": { params: MemoryDeleteParams; result: MemoryDeleteResult };
  "memory.ingest": { params: MemoryIngestParams; result: MemoryIngestResult };
  "memory.list": { params: MemoryListParams; result: MemoryListResult };
  "memory.search": { params: MemorySearchParams; result: MemorySearchResult };
  "memory.update": { params: MemoryUpdateParams; result: MemoryUpdateResult };
  "memory.write": { params: MemoryWriteParams; result: MemoryWriteResult };
  "permission.allowlist.add": { params: PermissionAllowlistAddParams; result: PermissionAllowlistAddResult };
  "permission.allowlist.list": { params: PermissionAllowlistListParams; result: PermissionAllowlistListResult };
  "permission.allowlist.remove": { params: PermissionAllowlistRemoveParams; result: PermissionAllowlistRemoveResult };
  "project.trust.revoke": { params: ProjectTrustRevokeParams; result: ProjectTrustRevokeResult };
  "project.trust.set": { params: ProjectTrustSetParams; result: ProjectTrustSetResult };
  "project.trust.status": { params: ProjectTrustStatusParams; result: ProjectTrustStatusResult };
  "provider.configure": { params: ProviderConfigureParams; result: ProviderConfigureResult };
  "provider.contextWindow": { params: ProviderContextWindowParams; result: ProviderContextWindowResult };
  "provider.list": { params: ProviderListParams; result: ProviderListResult };
  "provider.loginWeb": { params: ProviderLoginWebParams; result: ProviderLoginWebResult };
  "provider.model.remove": { params: ProviderModelRemoveParams; result: ProviderModelRemoveResult };
  "provider.model.unhide": { params: ProviderModelUnhideParams; result: ProviderModelUnhideResult };
  "provider.models": { params: ProviderModelsParams; result: ProviderModelsResult };
  "provider.remove": { params: ProviderRemoveParams; result: ProviderRemoveResult };
  "provider.resetContextWindow": { params: ProviderResetContextWindowParams; result: ProviderResetContextWindowResult };
  "provider.test": { params: ProviderTestParams; result: ProviderTestResult };
  "provider.verify": { params: ProviderVerifyParams; result: ProviderVerifyResult };
  "provider.visionReset": { params: ProviderVisionResetParams; result: ProviderVisionResetResult };
  "question.list": { params: QuestionListParams; result: QuestionListResult };
  "question.request": { params: QuestionRequestParams; result: QuestionRequestResult };
  "question.respond": { params: QuestionRespondParams; result: QuestionRespondResult };
  "search.testModel": { params: SearchTestModelParams; result: SearchTestModelResult };
  "security.check": { params: SecurityCheckParams; result: SecurityCheckResult };
  "security.get": { params: SecurityGetParams; result: SecurityGetResult };
  "security.presets.list": { params: SecurityPresetsListParams; result: SecurityPresetsListResult };
  "session.archive": { params: SessionArchiveParams; result: SessionArchiveResult };
  "session.artifacts": { params: SessionArtifactsParams; result: SessionArtifactsResult };
  "session.attach": { params: SessionAttachParams; result: SessionAttachResult };
  "session.attachments": { params: SessionAttachmentsParams; result: SessionAttachmentsResult };
  "session.close": { params: SessionCloseParams; result: SessionCloseResult };
  "session.compact": { params: SessionCompactParams; result: SessionCompactResult };
  "session.continue": { params: SessionContinueParams; result: SessionContinueResult };
  "session.create": { params: SessionCreateParams; result: SessionCreateResult };
  "session.delete": { params: SessionDeleteParams; result: SessionDeleteResult };
  "session.deleteSaved": { params: SessionDeleteSavedParams; result: SessionDeleteSavedResult };
  "session.events": { params: SessionEventsParams; result: SessionEventsResult };
  "session.fork": { params: SessionForkParams; result: SessionForkResult };
  "session.interrupt": { params: SessionInterruptParams; result: SessionInterruptResult };
  "session.lineage": { params: SessionLineageParams; result: SessionLineageResult };
  "session.list": { params: SessionListParams; result: SessionListResult };
  "session.notice": { params: SessionNoticeParams; result: SessionNoticeResult };
  "session.paths": { params: SessionPathsParams; result: SessionPathsResult };
  "session.pin": { params: SessionPinParams; result: SessionPinResult };
  "session.prompt": { params: SessionPromptParams; result: SessionPromptResult };
  "session.rename": { params: SessionRenameParams; result: SessionRenameResult };
  "session.resume": { params: SessionResumeParams; result: SessionResumeResult };
  "session.setActive": { params: SessionSetActiveParams; result: SessionSetActiveResult };
  "session.setAgent": { params: SessionSetAgentParams; result: SessionSetAgentResult };
  "session.setBrowserProvider": { params: SessionSetBrowserProviderParams; result: SessionSetBrowserProviderResult };
  "session.setEffort": { params: SessionSetEffortParams; result: SessionSetEffortResult };
  "session.setMode": { params: SessionSetModeParams; result: SessionSetModeResult };
  "session.setModel": { params: SessionSetModelParams; result: SessionSetModelResult };
  "session.steer": { params: SessionSteerParams; result: SessionSteerResult };
  "session.toolContent": { params: SessionToolContentParams; result: SessionToolContentResult };
  "session.trajectory": { params: SessionTrajectoryParams; result: SessionTrajectoryResult };
  "settings.acceptDiskChange": { params: SettingsAcceptDiskChangeParams; result: SettingsAcceptDiskChangeResult };
  "settings.get": { params: SettingsGetParams; result: SettingsGetResult };
  "settings.set": { params: SettingsSetParams; result: SettingsSetResult };
  "setup.applyDefaults": { params: SetupApplyDefaultsParams; result: SetupApplyDefaultsResult };
  "setup.catalog": { params: SetupCatalogParams; result: SetupCatalogResult };
  "setup.status": { params: SetupStatusParams; result: SetupStatusResult };
  "site.delete": { params: SiteDeleteParams; result: SiteDeleteResult };
  "site.get": { params: SiteGetParams; result: SiteGetResult };
  "site.list": { params: SiteListParams; result: SiteListResult };
  "site.mark": { params: SiteMarkParams; result: SiteMarkResult };
  "site.markPart": { params: SiteMarkPartParams; result: SiteMarkPartResult };
  "site.playbook.delete": { params: SitePlaybookDeleteParams; result: SitePlaybookDeleteResult };
  "site.playbook.edit": { params: SitePlaybookEditParams; result: SitePlaybookEditResult };
  "site.playbook.get": { params: SitePlaybookGetParams; result: SitePlaybookGetResult };
  "site.playbook.mark": { params: SitePlaybookMarkParams; result: SitePlaybookMarkResult };
  "site.playbook.put": { params: SitePlaybookPutParams; result: SitePlaybookPutResult };
  "site.put": { params: SitePutParams; result: SitePutResult };
  "site.stats": { params: SiteStatsParams; result: SiteStatsResult };
  "skill.create": { params: SkillCreateParams; result: SkillCreateResult };
  "skill.install": { params: SkillInstallParams; result: SkillInstallResult };
  "skill.learn": { params: SkillLearnParams; result: SkillLearnResult };
  "skill.list": { params: SkillListParams; result: SkillListResult };
  "skill.read": { params: SkillReadParams; result: SkillReadResult };
  "skill.reload": { params: SkillReloadParams; result: SkillReloadResult };
  "skill.remove": { params: SkillRemoveParams; result: SkillRemoveResult };
  "skill.search": { params: SkillSearchParams; result: SkillSearchResult };
  "skill.write": { params: SkillWriteParams; result: SkillWriteResult };
  "storage.compact": { params: StorageCompactParams; result: StorageCompactResult };
  "storage.stats": { params: StorageStatsParams; result: StorageStatsResult };
  "storage.vacuum": { params: StorageVacuumParams; result: StorageVacuumResult };
  "system.checkUpdate": { params: SystemCheckUpdateParams; result: SystemCheckUpdateResult };
  "system.health": { params: SystemHealthParams; result: SystemHealthResult };
  "system.hello": { params: SystemHelloParams; result: SystemHelloResult };
  "system.info": { params: SystemInfoParams; result: SystemInfoResult };
  "system.reloadSettings": { params: SystemReloadSettingsParams; result: SystemReloadSettingsResult };
  "system.restart": { params: SystemRestartParams; result: SystemRestartResult };
  "system.shutdown": { params: SystemShutdownParams; result: SystemShutdownResult };
  "system.update": { params: SystemUpdateParams; result: SystemUpdateResult };
  "team.guide.delete": { params: TeamGuideDeleteParams; result: TeamGuideDeleteResult };
  "team.guide.get": { params: TeamGuideGetParams; result: TeamGuideGetResult };
  "team.guide.list": { params: TeamGuideListParams; result: TeamGuideListResult };
  "team.guide.set": { params: TeamGuideSetParams; result: TeamGuideSetResult };
  "team.start": { params: TeamStartParams; result: TeamStartResult };
  "team.status": { params: TeamStatusParams; result: TeamStatusResult };
  "terminal.ack": { params: TerminalAckParams; result: TerminalAckResult };
  "terminal.attach": { params: TerminalAttachParams; result: TerminalAttachResult };
  "terminal.close": { params: TerminalCloseParams; result: TerminalCloseResult };
  "terminal.create": { params: TerminalCreateParams; result: TerminalCreateResult };
  "terminal.detach": { params: TerminalDetachParams; result: TerminalDetachResult };
  "terminal.interrupt": { params: TerminalInterruptParams; result: TerminalInterruptResult };
  "terminal.keys": { params: TerminalKeysParams; result: TerminalKeysResult };
  "terminal.list": { params: TerminalListParams; result: TerminalListResult };
  "terminal.profiles": { params: TerminalProfilesParams; result: TerminalProfilesResult };
  "terminal.read": { params: TerminalReadParams; result: TerminalReadResult };
  "terminal.report": { params: TerminalReportParams; result: TerminalReportResult };
  "terminal.resize": { params: TerminalResizeParams; result: TerminalResizeResult };
  "terminal.seen": { params: TerminalSeenParams; result: TerminalSeenResult };
  "terminal.send": { params: TerminalSendParams; result: TerminalSendResult };
  "terminal.setJarvis": { params: TerminalSetJarvisParams; result: TerminalSetJarvisResult };
  "terminal.unlock": { params: TerminalUnlockParams; result: TerminalUnlockResult };
  "terminal.wait": { params: TerminalWaitParams; result: TerminalWaitResult };
  "terminal.write": { params: TerminalWriteParams; result: TerminalWriteResult };
  "tool.invoke": { params: ToolInvokeParams; result: ToolInvokeResult };
  "tool.list": { params: ToolListParams; result: ToolListResult };
  "tool.progress": { params: ToolProgressParams; result: ToolProgressResult };
  "tool.register": { params: ToolRegisterParams; result: ToolRegisterResult };
  "tool.unregister": { params: ToolUnregisterParams; result: ToolUnregisterResult };
  "turn.outcome": { params: TurnOutcomeParams; result: TurnOutcomeResult };
  "usage.summary": { params: UsageSummaryParams; result: UsageSummaryResult };
  "web.remote.clearPassword": { params: WebRemoteClearPasswordParams; result: WebRemoteClearPasswordResult };
  "web.remote.listen": { params: WebRemoteListenParams; result: WebRemoteListenResult };
  "web.remote.rotateToken": { params: WebRemoteRotateTokenParams; result: WebRemoteRotateTokenResult };
  "web.remote.setPassword": { params: WebRemoteSetPasswordParams; result: WebRemoteSetPasswordResult };
  "web.remote.status": { params: WebRemoteStatusParams; result: WebRemoteStatusResult };
  "web.remote.stop": { params: WebRemoteStopParams; result: WebRemoteStopResult };
  "web.search": { params: WebSearchParams; result: WebSearchResult };
  "web.tunnel.install": { params: WebTunnelInstallParams; result: WebTunnelInstallResult };
  "web.tunnel.setToken": { params: WebTunnelSetTokenParams; result: WebTunnelSetTokenResult };
  "web.tunnel.start": { params: WebTunnelStartParams; result: WebTunnelStartResult };
  "web.tunnel.status": { params: WebTunnelStatusParams; result: WebTunnelStatusResult };
  "web.tunnel.stop": { params: WebTunnelStopParams; result: WebTunnelStopResult };
  "web.tunnel.unlock": { params: WebTunnelUnlockParams; result: WebTunnelUnlockResult };
  "workspace.add": { params: WorkspaceAddParams; result: WorkspaceAddResult };
  "workspace.list": { params: WorkspaceListParams; result: WorkspaceListResult };
  "workspace.remove": { params: WorkspaceRemoveParams; result: WorkspaceRemoveResult };
  "workspace.rename": { params: WorkspaceRenameParams; result: WorkspaceRenameResult };
  "workspace.reorder": { params: WorkspaceReorderParams; result: WorkspaceReorderResult };
}

export type MethodName = keyof MethodMap;
export type MethodParams<M extends MethodName> = MethodMap[M]["params"];
export type MethodResult<M extends MethodName> = MethodMap[M]["result"];

/** Methods the client calls on the server. */
export type ClientMethod =
  | "agent.bindChannel"
  | "agent.create"
  | "agent.delete"
  | "agent.list"
  | "agent.spawn"
  | "approval.ask"
  | "approval.evaluate"
  | "approval.list"
  | "approval.respond"
  | "audio.capabilities"
  | "audio.install"
  | "audio.record.start"
  | "audio.record.stop"
  | "audio.speak"
  | "audio.transcribe"
  | "audio.voices"
  | "browser.login.cancel"
  | "browser.login.code"
  | "browser.login.done"
  | "browser.login.list"
  | "browser.login.open"
  | "browser.module.apparmor"
  | "browser.module.install"
  | "browser.module.status"
  | "browser.module.uninstall"
  | "browser.module.update"
  | "browser.profile.clear"
  | "browser.view.ack"
  | "browser.view.close"
  | "browser.view.input"
  | "browser.view.open"
  | "checkpoint.delete"
  | "checkpoint.diff"
  | "checkpoint.list"
  | "checkpoint.restore"
  | "command.list"
  | "command.run"
  | "extension.configure"
  | "extension.disable"
  | "extension.enable"
  | "extension.list"
  | "extension.reload"
  | "external.clis"
  | "external.clis.confirmPath"
  | "external.close"
  | "external.create"
  | "external.get"
  | "external.interrupt"
  | "external.list"
  | "external.open"
  | "external.read"
  | "external.send"
  | "external.setMode"
  | "external.setModel"
  | "external.terminalSnapshot"
  | "external.unwatch"
  | "feedback.preview"
  | "feedback.send"
  | "file.complete"
  | "fs.glob"
  | "fs.hash"
  | "fs.list"
  | "fs.read"
  | "fs.stat"
  | "fs.write"
  | "gateway.bind"
  | "gateway.list"
  | "gateway.sync"
  | "gateway.unbind"
  | "goal.clear"
  | "goal.get"
  | "goal.pause"
  | "goal.resume"
  | "goal.set"
  | "guidelines.get"
  | "guidelines.set"
  | "host.human.ended"
  | "host.human.needed"
  | "host.view.ended"
  | "host.view.frame"
  | "integration.install"
  | "integration.list"
  | "integration.uninstall"
  | "jarvis.agenda.close"
  | "jarvis.agenda.create"
  | "jarvis.agenda.get"
  | "jarvis.agenda.list"
  | "jarvis.agenda.update"
  | "jarvis.briefing.get"
  | "jarvis.briefing.set"
  | "jarvis.browser.clearProfile"
  | "jarvis.browser.start"
  | "jarvis.browser.status"
  | "jarvis.browser.stop"
  | "jarvis.decision.correct"
  | "jarvis.decisions.list"
  | "jarvis.decisions.revoke"
  | "jarvis.decisions.update"
  | "jarvis.delegation.list"
  | "jarvis.delegation.revoke"
  | "jarvis.delegation.set"
  | "jarvis.disable"
  | "jarvis.enable"
  | "jarvis.escalations.dismiss"
  | "jarvis.escalations.list"
  | "jarvis.handback"
  | "jarvis.ledger"
  | "jarvis.loop.pause"
  | "jarvis.loop.reports"
  | "jarvis.loop.resume"
  | "jarvis.loop.run"
  | "jarvis.loop.status"
  | "jarvis.onboarding.get"
  | "jarvis.onboarding.restart"
  | "jarvis.onboarding.set"
  | "jarvis.orders.list"
  | "jarvis.orders.revoke"
  | "jarvis.overview"
  | "jarvis.project.alias"
  | "jarvis.project.expose"
  | "jarvis.project.list"
  | "jarvis.project.rename"
  | "jarvis.proposal.list"
  | "jarvis.session.set"
  | "jarvis.status"
  | "jarvis.takeover"
  | "jarvis.vault.add"
  | "jarvis.vault.fillStep"
  | "jarvis.vault.list"
  | "jarvis.vault.replace"
  | "jarvis.vault.revoke"
  | "jarvis.vault.update"
  | "jarvis.vault.uses"
  | "job.cancel"
  | "job.delete"
  | "job.list"
  | "job.nextRunForClient"
  | "job.preview"
  | "job.runNow"
  | "job.runs"
  | "job.schedule"
  | "job.update"
  | "llm.sample"
  | "lsp.catalog"
  | "lsp.install"
  | "lsp.restart"
  | "lsp.status"
  | "lsp.toolchain.cancel"
  | "lsp.toolchain.remove"
  | "machine.add"
  | "machine.answer"
  | "machine.connect"
  | "machine.disconnect"
  | "machine.list"
  | "machine.remove"
  | "machine.sshHosts"
  | "machine.sshKeys"
  | "machine.update"
  | "mcp.add"
  | "mcp.authorize"
  | "mcp.authorize.complete"
  | "mcp.catalog"
  | "mcp.deauthorize"
  | "mcp.list"
  | "mcp.preset.apply"
  | "mcp.preset.check"
  | "mcp.preset.list"
  | "mcp.preset.remove"
  | "mcp.reload"
  | "mcp.remove"
  | "mcp.test"
  | "mcp.update"
  | "memory.confirm"
  | "memory.delete"
  | "memory.ingest"
  | "memory.list"
  | "memory.search"
  | "memory.update"
  | "memory.write"
  | "permission.allowlist.add"
  | "permission.allowlist.list"
  | "permission.allowlist.remove"
  | "project.trust.revoke"
  | "project.trust.set"
  | "project.trust.status"
  | "provider.configure"
  | "provider.contextWindow"
  | "provider.list"
  | "provider.loginWeb"
  | "provider.model.remove"
  | "provider.model.unhide"
  | "provider.models"
  | "provider.remove"
  | "provider.resetContextWindow"
  | "provider.test"
  | "provider.verify"
  | "provider.visionReset"
  | "question.list"
  | "question.respond"
  | "search.testModel"
  | "security.check"
  | "security.get"
  | "security.presets.list"
  | "session.archive"
  | "session.artifacts"
  | "session.attach"
  | "session.attachments"
  | "session.close"
  | "session.compact"
  | "session.continue"
  | "session.create"
  | "session.delete"
  | "session.deleteSaved"
  | "session.events"
  | "session.fork"
  | "session.interrupt"
  | "session.lineage"
  | "session.list"
  | "session.notice"
  | "session.paths"
  | "session.pin"
  | "session.prompt"
  | "session.rename"
  | "session.resume"
  | "session.setActive"
  | "session.setAgent"
  | "session.setBrowserProvider"
  | "session.setEffort"
  | "session.setMode"
  | "session.setModel"
  | "session.steer"
  | "session.toolContent"
  | "session.trajectory"
  | "settings.acceptDiskChange"
  | "settings.get"
  | "settings.set"
  | "setup.applyDefaults"
  | "setup.catalog"
  | "setup.status"
  | "site.delete"
  | "site.get"
  | "site.list"
  | "site.mark"
  | "site.markPart"
  | "site.playbook.delete"
  | "site.playbook.edit"
  | "site.playbook.get"
  | "site.playbook.mark"
  | "site.playbook.put"
  | "site.put"
  | "site.stats"
  | "skill.create"
  | "skill.install"
  | "skill.learn"
  | "skill.list"
  | "skill.read"
  | "skill.reload"
  | "skill.remove"
  | "skill.search"
  | "skill.write"
  | "storage.compact"
  | "storage.stats"
  | "storage.vacuum"
  | "system.checkUpdate"
  | "system.health"
  | "system.hello"
  | "system.info"
  | "system.reloadSettings"
  | "system.restart"
  | "system.shutdown"
  | "system.update"
  | "team.guide.delete"
  | "team.guide.get"
  | "team.guide.list"
  | "team.guide.set"
  | "team.start"
  | "team.status"
  | "terminal.ack"
  | "terminal.attach"
  | "terminal.close"
  | "terminal.create"
  | "terminal.detach"
  | "terminal.interrupt"
  | "terminal.keys"
  | "terminal.list"
  | "terminal.profiles"
  | "terminal.read"
  | "terminal.report"
  | "terminal.resize"
  | "terminal.seen"
  | "terminal.send"
  | "terminal.setJarvis"
  | "terminal.unlock"
  | "terminal.wait"
  | "terminal.write"
  | "tool.list"
  | "tool.progress"
  | "tool.register"
  | "tool.unregister"
  | "turn.outcome"
  | "usage.summary"
  | "web.remote.clearPassword"
  | "web.remote.listen"
  | "web.remote.rotateToken"
  | "web.remote.setPassword"
  | "web.remote.status"
  | "web.remote.stop"
  | "web.search"
  | "web.tunnel.install"
  | "web.tunnel.setToken"
  | "web.tunnel.start"
  | "web.tunnel.status"
  | "web.tunnel.stop"
  | "web.tunnel.unlock"
  | "workspace.add"
  | "workspace.list"
  | "workspace.remove"
  | "workspace.rename"
  | "workspace.reorder";
/** Methods the server calls on the client (bidirectional JSON-RPC). */
export type ServerMethod =
  | "approval.request"
  | "host.human.answer"
  | "host.human.status"
  | "host.turnContext"
  | "host.view.ack"
  | "host.view.input"
  | "host.view.start"
  | "host.view.stop"
  | "question.request"
  | "tool.invoke";

/** Every server→client notification, with its payload type. */
export interface EventMap {
  "approval.pending": ApprovalPendingPayload;
  "approval.resolved": ApprovalResolvedPayload;
  "approval.route.changed": ApprovalRouteChangedPayload;
  "audio.install.progress": AudioInstallProgressPayload;
  "browser.agents.state": BrowserAgentsStatePayload;
  "browser.login.pending": BrowserLoginPendingPayload;
  "browser.login.resolved": BrowserLoginResolvedPayload;
  "browser.module.progress": BrowserModuleProgressPayload;
  "browser.view.ended": BrowserViewEndedPayload;
  "browser.view.frame": BrowserViewFramePayload;
  "commands.changed": CommandsChangedPayload;
  "external.clis.changed": ExternalClisChangedPayload;
  "external.event": ExternalEventPayload;
  "external.state": ExternalStatePayload;
  "gateway.event": GatewayEventPayload;
  "guidelines.changed": GuidelinesChangedPayload;
  "integration.changed": IntegrationChangedPayload;
  "jarvis.access": JarvisAccessPayload;
  "jarvis.agenda.changed": JarvisAgendaChangedPayload;
  "jarvis.browser.state": JarvisBrowserStatePayload;
  "jarvis.credential.used": JarvisCredentialUsedPayload;
  "jarvis.decision": JarvisDecisionPayload;
  "jarvis.decision.corrected": JarvisDecisionCorrectedPayload;
  "jarvis.decisions.changed": JarvisDecisionsChangedPayload;
  "jarvis.delegation.changed": JarvisDelegationChangedPayload;
  "jarvis.escalation": JarvisEscalationPayload;
  "jarvis.escalation.dismissed": JarvisEscalationDismissedPayload;
  "jarvis.loop.report": JarvisLoopReportPayload;
  "jarvis.loop.tick": JarvisLoopTickPayload;
  "jarvis.onboarding.changed": JarvisOnboardingChangedPayload;
  "jarvis.orders.changed": JarvisOrdersChangedPayload;
  "jarvis.project.changed": JarvisProjectChangedPayload;
  "jarvis.proposal.changed": JarvisProposalChangedPayload;
  "jarvis.session.changed": JarvisSessionChangedPayload;
  "jarvis.state": JarvisStatePayload;
  "jarvis.vault.changed": JarvisVaultChangedPayload;
  "job.event": JobEventPayload;
  "lsp.changed": LspChangedPayload;
  "lsp.install.progress": LspInstallProgressPayload;
  "machine.changed": MachineChangedPayload;
  "mcp.auth.done": McpAuthDonePayload;
  "mcp.changed": McpChangedPayload;
  "project.trust.changed": ProjectTrustChangedPayload;
  "provider.loginProgress": ProviderLoginProgressPayload;
  "provider.verified": ProviderVerifiedPayload;
  "question.pending": QuestionPendingPayload;
  "question.resolved": QuestionResolvedPayload;
  "question.route.changed": QuestionRouteChangedPayload;
  "security.blocked": SecurityBlockedPayload;
  "session.event": SessionEventPayload;
  "sessions.changed": SessionsChangedPayload;
  "settings.changed": SettingsChangedPayload;
  "system.updateProgress": SystemUpdateProgressPayload;
  "teams.changed": TeamsChangedPayload;
  "terminal.closed": TerminalClosedPayload;
  "terminal.created": TerminalCreatedPayload;
  "terminal.data": TerminalDataPayload;
  "terminal.exit": TerminalExitPayload;
  "terminal.status": TerminalStatusPayload;
  "terminal.title": TerminalTitlePayload;
  "tool.cancel": ToolCancelPayload;
  "web.tunnel.changed": WebTunnelChangedPayload;
}

export type EventName = keyof EventMap;
export const EVENT_NAMES: readonly EventName[] = [
  "approval.pending",
  "approval.resolved",
  "approval.route.changed",
  "audio.install.progress",
  "browser.agents.state",
  "browser.login.pending",
  "browser.login.resolved",
  "browser.module.progress",
  "browser.view.ended",
  "browser.view.frame",
  "commands.changed",
  "external.clis.changed",
  "external.event",
  "external.state",
  "gateway.event",
  "guidelines.changed",
  "integration.changed",
  "jarvis.access",
  "jarvis.agenda.changed",
  "jarvis.browser.state",
  "jarvis.credential.used",
  "jarvis.decision",
  "jarvis.decision.corrected",
  "jarvis.decisions.changed",
  "jarvis.delegation.changed",
  "jarvis.escalation",
  "jarvis.escalation.dismissed",
  "jarvis.loop.report",
  "jarvis.loop.tick",
  "jarvis.onboarding.changed",
  "jarvis.orders.changed",
  "jarvis.project.changed",
  "jarvis.proposal.changed",
  "jarvis.session.changed",
  "jarvis.state",
  "jarvis.vault.changed",
  "job.event",
  "lsp.changed",
  "lsp.install.progress",
  "machine.changed",
  "mcp.auth.done",
  "mcp.changed",
  "project.trust.changed",
  "provider.loginProgress",
  "provider.verified",
  "question.pending",
  "question.resolved",
  "question.route.changed",
  "security.blocked",
  "session.event",
  "sessions.changed",
  "settings.changed",
  "system.updateProgress",
  "teams.changed",
  "terminal.closed",
  "terminal.created",
  "terminal.data",
  "terminal.exit",
  "terminal.status",
  "terminal.title",
  "tool.cancel",
  "web.tunnel.changed",
];
