/**
 * Slash command registry — deliberately table-free (plan §3.2).
 *
 * Most commands come from `command.list`. Surface-only commands are merged in
 * here as well so autocomplete describes everything the input can execute.
 */

import { RECORD_KEY } from "../state/voice.js";
import type { CommandInfo } from "../rpc/sdk.js";
import { rankCommandMatches } from "../state/slash-completion.js";
import { SECURITY_REQUIRES_SUMMARY } from "../state/security.js";
import { WEB_REQUIRES_SUMMARY } from "../state/web-remote.js";
import { TRUST_REQUIRES_SUMMARY } from "../state/trust.js";
import { FEEDBACK_COMMAND } from "../state/feedback.js";
import { PROVIDERS_COMMAND } from "../state/providers.js";
import { GUIDELINES_SUMMARY } from "./guidelines.js";
import { BROWSER_SUMMARY } from "./browser.js";

const SURFACE_COMMANDS: CommandInfo[] = [
  {
    name: "new",
    summary: "Open a fresh session in this directory (/session new); /resume brings the old one back.",
    source: "tui",
  },
  {
    name: "resume",
    summary: "Resume the last session in this directory, or /resume <sessionId>.",
    source: "tui",
  },
  {
    name: "session",
    summary: "Open a new session or delete saved ones: /session new | delete <id> | clear [--all].",
    source: "tui",
  },
  {
    name: "sessions",
    summary: "List saved sessions and choose one to resume.",
    source: "tui",
  },
  {
    name: "voice",
    summary: `Voice input: /voice toggles, /voice on|off; then ${RECORD_KEY} (or /rec) records.`,
    source: "tui",
  },
  { name: "rec", summary: "Start or stop a recording.", source: "tui" },
  {
    name: "tts",
    summary: "Spoken replies: /tts on|off, /tts voices, /tts voice <id> [lang].",
    source: "tui",
  },
  {
    name: "mouse",
    summary: "Mouse on|off: click ◯ rows to open an agent (Shift+drag selects while on).",
    source: "tui",
  },
  {
    name: "jarvis",
    summary: "Jarvis mode (beta): /jarvis, /jarvis on|off|back|sessions|waiting|handback|takeover.",
    source: "tui",
  },
  {
    name: "security",
    summary: "Blocked commands and protected folders: /security, /security status|check <command>|check-path <path>.",
    source: "tui",
  },
  {
    name: "external",
    summary: "Claude Code, Codex, agy and Cursor sessions (beta): pick one, or /external new.",
    source: "tui",
  },
  {
    name: "web",
    summary: "Remote web access: listen for other machines, the access link, password: /web, /web status.",
    source: "tui",
  },
  {
    name: "trust",
    summary: "Trust this project's own hooks, MCP servers and commands: /trust, /trust status.",
    source: "tui",
  },
  {
    name: "settings",
    summary: "Settings edited in settings.json while snowpea ran: /settings disk applies or discards them.",
    source: "tui",
  },
  { name: "guidelines", summary: GUIDELINES_SUMMARY, source: "tui" },
  // M90 §16: only offered by a daemon with the browser module (hidden otherwise).
  { name: "browser", summary: BROWSER_SUMMARY, source: "tui" },
  FEEDBACK_COMMAND,
  PROVIDERS_COMMAND,
];

/** What an older daemon gets in place of the two beta commands' summaries. */
export const REQUIRES_CORE_SUMMARY = "requires core 1.53 — this daemon is older (/update)";

let unsupportedSurface = new Set<string>();
let hiddenSurface = new Set<string>();

/**
 * Tell the palette which of the 1.53.0 commands this daemon cannot run. They
 * stay listed — a missing command is harder to explain than a disabled one —
 * and say why in place of their usual summary.
 */
export function setSurfaceSupport(unsupported: Iterable<string>): void {
  unsupportedSurface = new Set(unsupported);
}

/** Surface commands this daemon cannot run that are left out of the palette (`/feedback`, 1.59.0). */
export function setSurfaceHidden(hidden: Iterable<string>): void {
  hiddenSurface = new Set(hidden);
}

/** The words `/tts` takes, offered as completions after the command. */
export const TTS_ACTIONS: ReadonlyArray<{ action: string; summary: string }> = [
  { action: "on", summary: "Read every finished reply aloud." },
  { action: "off", summary: "Stop reading replies." },
  { action: "voices", summary: "List the pinned engine's voices." },
  { action: "voice", summary: "/tts voice <id> [lang] — pick a voice." },
];

export function ttsSubCommands(draft: string): CommandInfo[] {
  return subCommands(draft, "tts", TTS_ACTIONS);
}

/** `/voice on|off` completes too; a bare `/voice` toggles. */
export const VOICE_ACTIONS: ReadonlyArray<{ action: string; summary: string }> = [
  { action: "on", summary: `Arm voice input; ${RECORD_KEY} records.` },
  { action: "off", summary: "Disarm voice input." },
];

export function voiceSubCommands(draft: string): CommandInfo[] {
  return subCommands(draft, "voice", VOICE_ACTIONS);
}

function subCommands(
  draft: string,
  command: string,
  actions: ReadonlyArray<{ action: string; summary: string }>,
): CommandInfo[] {
  const match = new RegExp(`^\\/${command}(?:\\s+([^\\s]*))?$`).exec(draft);
  if (!match) return [];
  const typed = match[1] ?? "";
  // `/tts ` with nothing after it is the bare command, ready to run on Enter;
  // the sub-actions appear once a letter of one is typed.
  if (typed === "" && /\s$/.test(draft)) return [];
  return actions
    .filter((entry) => entry.action.startsWith(typed))
    .map((entry) => ({ name: `${command} ${entry.action}`, summary: entry.summary, source: "tui" }));
}

function withSurfaceCommands(commands: CommandInfo[]): CommandInfo[] {
  const names = new Set(commands.map((command) => command.name));
  return [
    ...commands,
    ...SURFACE_COMMANDS.filter((command) => !names.has(command.name) && !hiddenSurface.has(command.name)).map((command) =>
      unsupportedSurface.has(command.name)
        ? {
            ...command,
            summary:
              command.name === "security"
                ? SECURITY_REQUIRES_SUMMARY
                : command.name === "web"
                  ? WEB_REQUIRES_SUMMARY
                  : command.name === "trust"
                    ? TRUST_REQUIRES_SUMMARY
                    : REQUIRES_CORE_SUMMARY,
          }
        : command,
    ),
  ];
}

/** Structural subset of `TuiClient` the registry needs; keeps tests trivial. */
export interface RegistryClient {
  call(method: string, params?: Record<string, unknown>): Promise<any>;
}

export interface ParsedCommand {
  name: string;
  /** Everything after the command name, untouched. */
  args: string;
}

/**
 * Split only the leading `/name`. The remainder is passed through raw, because
 * argument parsing belongs to the server-side command (`argsSchema`).
 */
export function parse(input: string): ParsedCommand | null {
  if (!input.startsWith("/")) return null;
  const body = input.slice(1);
  const match = /^([^\s]+)\s*([\s\S]*)$/.exec(body);
  if (!match) return null;
  const name = match[1];
  if (name.length === 0) return null;
  return { name, args: match[2] ?? "" };
}

export class SlashRegistry {
  private commands: CommandInfo[] = [];

  constructor(
    private readonly client: RegistryClient,
    private readonly sessionId: string | null = null,
  ) {}

  /** Fetch the command table from the daemon. Also used by `refresh()`. */
  async load(): Promise<CommandInfo[]> {
    const params = this.sessionId ? { sessionId: this.sessionId } : {};
    const result = await this.client.call("command.list", params);
    const commands = Array.isArray(result?.commands) ? (result.commands as CommandInfo[]) : [];
    this.commands = withSurfaceCommands(commands);
    return this.commands;
  }

  /**
   * Re-fetch after anything that can change the server-side table
   * (`skill.reload`, plugin install, or a `commands.changed` event).
   */
  refresh(): Promise<CommandInfo[]> {
    return this.load();
  }

  list(): CommandInfo[] {
    return this.commands;
  }

  /** Autocomplete candidates for a typed prefix, with or without the slash. */
  complete(prefix: string): CommandInfo[] {
    const body = prefix.startsWith("/") ? prefix.slice(1) : prefix;
    // Multi-word commands are completed by the TUI (`/skill`, `/mcp`, …).
    // Once a space appears, the registry must not offer the bare first token again.
    if (body.includes(" ")) return [];
    const needle = body.split(/\s/)[0] ?? "";
    if (needle.length === 0) return this.commands;
    return rankCommandMatches(this.commands, needle);
  }

  /**
   * Run a `/...` line. Returns null when the input is not a slash command, so
   * the caller falls back to `session.prompt`.
   */
  async dispatch(input: string): Promise<{ turnId: string } | null> {
    const parsed = parse(input);
    if (!parsed) return null;
    return (await this.client.call("command.run", {
      sessionId: this.sessionId,
      name: parsed.name,
      args: parsed.args,
    })) as { turnId: string };
  }
}

/** Convenience factory mirroring the `load(client)` shape from the story. */
export async function load(
  client: RegistryClient,
  sessionId: string | null = null,
): Promise<SlashRegistry> {
  const registry = new SlashRegistry(client, sessionId);
  await registry.load();
  return registry;
}
