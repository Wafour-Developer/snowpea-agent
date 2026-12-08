# Global guidelines

Global guidelines are one file of instructions that snowpea gives to the agent in every session. Use them for rules you want everywhere: how to write commits, which tools to prefer, what to ask before doing. You write them once, and every project and every session gets them.

Other languages: [한국어](../ko/guidelines.md) · [all pages](../README.md)

Related: [Setup](setup.md) · [Modes](modes.md) · [Security lists](security.md) · [Jarvis mode (beta)](jarvis.md) · [Commands](commands.md)

## Where the file is

The file is `$SNOWPEA_HOME/AGENTS.md`. By default that is `~/.snowpea/AGENTS.md`.

- It applies to every project and every session.
- It also applies to Jarvis, its routines and its subagents. See [Jarvis mode](jarvis.md#global-guidelines).
- It does not apply to external Claude Code, Codex, agy or Cursor sessions. Those tools read their own instruction files.

Run `snowpea guidelines path` to print the exact path on your machine.

snowpea does not follow a symbolic link at that path. The file is then not used, and a notice says why. Put the real file at the path instead. A link somewhere else that points to the file is fine.

## How it combines with project files

snowpea puts the global file first, then the project's own instruction files.

- If a global rule and a project rule conflict, the project rule wins for that project. Everything else in the global file still holds.
- If a project file contains exactly the same text as the global file, that text appears only once.

## Size

The file may be at most 10000 characters by default. snowpea checks the size when you save. You can raise the limit with `agent.globalGuidelinesMaxChars`, up to 200000 characters. Only you can change this setting, on this computer: an agent, a remote web login or the browser cannot. If an agent writes `settings.json` in a way that changes this value or `agent.globalGuidelines`, snowpea always asks you first.

If you edit the file by hand and it is larger than the limit, snowpea still loads all of it and prints a warning. The text is never cut in the prompt.

If the guidelines alone are larger than the model's context window, the turn stops with a clear error. Nothing is sent. Shorten the file, or use a model with a larger window.

## How to edit it

| Where | How |
|---|---|
| Desktop app | Settings › Global guidelines (AGENTS.md) |
| Command line | `snowpea guidelines show`, `snowpea guidelines edit`, `snowpea guidelines path` |
| Terminal UI | `/guidelines` opens the file in your editor. When you close the editor, snowpea shows the diff and asks you to confirm before it saves. `/guidelines show` prints the file. `/guidelines diff` shows what you changed. |

`snowpea guidelines edit` opens `$EDITOR` and saves the result through the daemon.

You can also edit the file in your own editor. The change takes effect at the next turn. snowpea then shows "changed outside snowpea" with a diff, so you can see what changed.

## Saving and conflicts

A save is refused if the file changed after you opened it. This protects a change made by someone else, or by you in another window.

- The command line and the terminal UI keep your text and print where they put it.
- The desktop app shows a dialog with a diff and three choices:
  - **Reload** discards your text and loads the current file.
  - **Overwrite with mine** replaces the file with your text.
  - **Keep editing** returns to your text without saving.

## Turning it off

Set `agent.globalGuidelines` to `false` in `settings.json`. In the desktop app, use the switch in the Global guidelines section.

`ignoreContextFiles` does not turn the global file off. It only affects the project's own instruction files.

## Safety

- Agents cannot write the file with their file tools, in any mode.
- A shell command that names the file always asks you first. Jarvis cannot answer that question for you.
- A program that works out the path while it runs is not caught by these checks. You will see such a change through the "changed outside snowpea" notice.

Write only rules you want the agent to follow every time. The file is a prompt, not a permission setting. To block commands or protect folders, use [Security lists](security.md).

## Remote web sign-ins

A remote web sign-in can read the file, but it cannot save it. Saving needs the local app or the command line. See [snowpea web](web.md).

## For clients (protocol)

Clients find the feature by the capability `globalGuidelines`. They use the methods `guidelines.get` and `guidelines.set`, and they receive the event `guidelines.changed`. A save against an old copy fails with the error `guidelines_stale`. See the [protocol reference](protocol.md).
