# Messenger gateway

The gateway connects a chat platform to a session or a named agent. Messages in that chat become prompts; the agent's answers come back as messages; approvals arrive as buttons. Telegram is the fully supported platform in v0.1. Discord and Slack implement the same interface and work for delivery, with less field time behind them.

## The short way

```bash
snowpea setup --gateway telegram --token 123456:ABC-your-bot-token --user-id 987654
snowpea            # or: snowpea daemon start
```

That is the whole setup. The wizard records the messenger in `settings.json`, and the daemon turns it into a *catch-all* binding when it starts: any chat that messages the bot gets its own session, in `$HOME` unless you set `gateway.telegram.workdir`. `snowpea daemon status` says `messengers   telegram (listening)` once it is up. The token itself is copied into `$SNOWPEA_HOME/credentials.json` with mode `0600` and referred to by name everywhere else, so it never appears in `state.db`, in an RPC result, or in a log line. Saving a token (in the wizard, `settings.set` or the Settings screen) starts the messenger at once, so snowpea calls that platform right away (for Telegram, `getUpdates`): an outbound request you should expect, not a leak.

`--user-id` is your own numeric account id on that platform, and it is the only account allowed to answer an approval from chat. Telegram tells you yours if you send `/start` to [@userinfobot](https://t.me/userinfobot). Leave it out and the messenger still talks, but every approval button press is refused, including your own.

Turning the messenger off in the wizard (or with `settings.set`) removes that binding again. Bindings you made by hand are never touched by this.

## Binding by hand

Use this when you want something other than one catch-all session: a named agent, one specific chat, or two accounts on one platform.

```bash
snowpea gateway bind telegram TELEGRAM_BOT_TOKEN agent:scribe --user 987654
snowpea gateway bind telegram TELEGRAM_BOT_TOKEN new:~/src/api --channel 123456 --user 987654
snowpea gateway list --json
snowpea gateway unbind <binding-id>
```

The three positional arguments are the platform, the credentials reference (a key in `credentials.json` or the name of an environment variable), and the target:

| Target | Meaning |
|---|---|
| `agent:<name>` | a named persistent agent, with its own memory namespace |
| `session:<id>` | an existing session |
| `new:<workdir>` | create a session in that directory on the first message |

`--channel` restricts the binding to one chat id. `--user` names the platform user allowed to approve things. Set both. Without `--user` there is nobody authorised to answer an approval, and the gateway will ignore button presses from anyone.

## Getting a bot

**Telegram.** Talk to [@BotFather](https://t.me/BotFather), `/newbot`, keep the token. Your chat id is the number the bot sees when you message it, visible in the daemon log on the first inbound message. Long polling is used, so no public URL and no webhook.

**Discord.** Create an application, add a bot user, enable the message content intent, invite it to your server, keep the bot token. Invite it with both the `bot` and the `applications.commands` scopes — the OAuth2 URL generator in the developer portal builds that link — because the second scope is what lets the chat commands appear in Discord's `/` picker. Snowpea registers them when the binding starts, so `/sessions`, `/resume`, `/new`, `/projects`, `/status`, `/stop`, `/help`, `/mode`, `/model` and `/effort` are listed there with a free-text `args` field; a command answered this way replies inside the command itself. Without that scope nothing breaks: typing `/sessions` as ordinary text still works as long as the message content intent is on. The channel id is the last path segment of a channel URL.

**Slack.** Slack takes its slash commands from the app manifest and from nowhere else, so print one and paste it in:

```bash
snowpea gateway slack-manifest
```

At [api.slack.com/apps](https://api.slack.com/apps) choose **Create from manifest** for a new app, or **App Manifest** on an existing one, and paste the JSON. It declares the bot user, the scopes (`chat:write`, `commands`, the history scopes), the message events, Socket Mode, and `/sessions`, `/resume`, `/new`, `/projects`, `/status`, `/stop`, `/help`, `/mode`, `/model` and `/effort` as real slash commands. This matters more than it looks: Slack intercepts *any* message beginning with `/` before your app sees it, so an undeclared `/sessions` is answered by Slack with "unknown command" and never reaches snowpea. A declared one arrives as a Socket Mode slash command, and the answer is posted back into the channel where it was typed.

Then install the app and keep the bot token (`xoxb-…`, under **OAuth & Permissions**). Slack needs a second one to receive: under **Basic Information → App-Level Tokens**, generate an app-level token (`xapp-…`) with the `connections:write` scope for Socket Mode. With only the bot token the messenger still delivers scheduled messages but cannot listen, and the daemon log says it is send-only.

Give snowpea both tokens in any of three ways:

```bash
snowpea setup --gateway slack --token xoxb-… --app-token xapp-… --user-id U0123ABCD
```

The interactive wizard asks for the app-level token right after the bot token when Slack is picked, and the desktop app has an **App-level token** field next to the bot token under Settings → Messengers. Either way the pair lands in `credentials.json` as one object:

```json
{"slack": {"token": "xoxb-…", "app_token": "xapp-…"}}
```

You can also write that object yourself, under any key, and bind by hand with the key as the credentials reference. A later wizard or desktop save that only changes the bot token keeps the `app_token` already stored there, and a changed token restarts the Slack connection without losing the chats' sessions. If Slack drops the socket (it refreshes it every few hours) the gateway reconnects on its own. Use the channel name or id as the target.

## Talking to it

Send the bot a message and you are in a session. Slash commands work exactly as they do in the terminal, because the command registry lives in the core:

```
/mode
/ralph fix the failing integration test
/schedule "매일 09:00" "어제 커밋 요약" --channel telegram:123456
```

Sessions created by a gateway show up in `session.list` with their origin, so a TUI attached to the same daemon can see what the chat is doing.

With [Jarvis mode](jarvis.md#messengers) on, a bound chat talks to Jarvis instead, and Jarvis sends its notices, briefings and confirmations only to the bound person's private chat, never to a group. While Jarvis routes the chats, routine output and missed-run notices go through Jarvis too. In a routed group, only the bound person can answer Jarvis's questions. The messengers also accept `/jarvis setup`, `/jarvis browser` and `/jarvis login`; they are placeholders until a later update.

## Chat commands

A terminal answers "which conversation am I in, what else is open, put me in another one" with its own window. A chat has no window, so seven commands answer it instead. They are handled by the gateway itself, before the command registry, and they never reach the model.

| Command | What it does |
|---|---|
| `/sessions [page] [text]` | Conversations, last used first, ten per page; the one this chat is in is pinned on top with `★`, and each row shows how long ago it was used. Rows are numbered across pages (page 2 is 11–20), with ◀/▶ page buttons; `/sessions 2` opens page 2. `/sessions <text>` searches the project folder, title, last prompt or id prefix. Each row is also a button; a bare number right after the list picks that row. |
| `/resume <n \| id \| prefix \| text>` | Point this chat at another session: its number in `/sessions`, its id, or text that matches exactly one session. A closed one is reopened. |
| `/new [path \| project \| n]` | Start a session: in a path you type, in a project from `/projects`, or — with no argument — in the binding's own workdir. |
| `/projects` | Known projects: the IDE's `ide.projects` list merged with the workdirs of recent sessions, pinned first. Each row starts a session there. |
| `/status` | Session id, workdir, mode, model, effort, whether a turn is running, what is queued, context used. |
| `/stop` | Interrupt the running turn and drop whatever was queued behind it. The same Stop the TUI has. |
| `/help` | These, plus the session commands worth typing on a phone. |

Telegram publishes them as its `/` menu when the bot starts, so they are offered rather than memorised.

`/resume`, `/new`, `/stop` and the row buttons are accepted only from the bound `--user`, for the same reason approvals are: they choose what the next message will run and where. `/sessions`, `/projects`, `/status` and `/help` are open to anyone in the conversation.

Which session a chat is in survives a daemon restart. The choice is one line in `$SNOWPEA_HOME/gateway-chats.json`; delete the file and every chat falls back to its binding's own target.

## Typing and progress

While a turn runs the chat shows the platform's "typing…" hint, refreshed every few seconds and paused whenever an approval or a question is waiting on you — the agent is not working while you decide. On the turn's first tool call one message goes out (`⏳ shell npm test`), and every later tool call *edits* that same message rather than sending another. At the end it settles on `✓ 4 tool calls · 1m 12s`, or `✗` when the turn failed or was stopped. Updates are coalesced about once per second, including a trailing refresh for fast results. The same progress message retains recent structured tool inputs/results and subagent activity, including child tool calls/results, agent identity and terminal reports. Long output is bounded and credentials/sensitive results are hidden; the complete transcript remains in the session.

A platform that cannot edit a message gets no progress message at all, because without editing the feature is a stream of chat spam. Slack shows no typing hint either: bot tokens cannot send one, so a Slack chat gets the progress message and nothing else. The progress message still edits itself in place there.

Two settings turn them off:

```json
{ "gateway": { "typing": false, "progress": false } }
```

Both default to `true`. They sit beside the per-platform blocks in `settings.gateway` and are switches, not messengers.

## Unattended approvals

An approval raised by a gateway or scheduler session is unattended, and behaves differently from one you triggered by typing:

- It is broadcast as an `approval.pending` notification to every attached client, so the TUI approval queue shows it.
- It is sent to the bound chat with allow and deny buttons.
- The first answer from either side wins. Everyone else receives `approval.resolved` naming the decision and who made it.
- Only the bound `--user` may answer from chat. Presses from anyone else are ignored and logged.
- After `approvals.timeoutSec` (300 seconds by default) with no answer, it is denied.

Approvals you raise by typing in the TUI stay on that surface and never enter the shared queue. That boundary is the point: your own terminal prompts do not leak into a group chat, and a chat approval cannot be answered by a stranger.

Everything decided is appended to `$SNOWPEA_HOME/logs/approvals.jsonl` with the request id, tool, decision, who decided, scope, and whether it was unattended.

## Questions from the agent

The `ask_user` tool is the agent asking *you* something, and a bound chat gets it as a message with one button per option:

```text
❓ Renderer
What should the renderer be? This decides how much engine control you keep.
1. three.js (recommended) — fast start, little control over the engine
2. Raw WebGL2 — more work, complete control
(reply with the number, or type your own answer)
[1. three.js (recommended)] [2. Raw WebGL2] [✏️ 기타 / Other]
```

Unlike an approval, anyone in the conversation may answer: a question grants no permission, so there is nothing for a stranger to abuse. Press a button, or type the number — `2`, or `1,3` when the question takes several answers. Anything that is not a number is taken as a free-text answer, which is also what the "Other" button asks you for.

On Telegram, Discord and Slack, a multi-select question works with buttons too. Each press toggles an option with a check mark, and the **Done** button sends the chosen answers.

When one `ask_user` call carries several questions, the terminal shows them as tabs; a chat has no tabs, so the gateway posts them one at a time — the header line counts them (`❓ Storage (2/3)`) and the next question only appears once the current one is answered. All the answers go back together when the last one is in. After `questions.timeoutSec` (600 seconds by default) the agent is told nobody answered.

## Proposal cards

Jarvis's proposals (see [Jarvis mode](jarvis.md#proposals-beta)) reach a messenger as cards with buttons.

- A card goes only to the bound person's private chat, never to a group. If snowpea does not know that private chat yet, the card is not sent.
- Picker rows work as toggles. Each press ticks or unticks an option, and **Confirm** applies the rows that are still ticked.
- If you press a button on an old copy of a card that has since changed, snowpea answers **this card changed** and does nothing. Use the newest card.
- A card marked **Open on this PC** cannot be finished from a chat. Finish it on the PC.

## Chats the platform cannot reach

Telegram answers "chat not found" when the person has never opened the bot. snowpea then stops sending to that chat for a while, and tells the person once.

- The chat is paused for 10 minutes. Each retry that fails again doubles the pause, up to 6 hours.
- The person is told once. The `problem` field in the bindings list (`snowpea gateway list --json`) names the problem. While Jarvis runs, Jarvis also raises an escalation.
- Writing to the bot clears the pause at once.

## Your active session, on your phone

The session you last prompted from the TUI, the IDE or the CLI is your *active* session. (The IDE can also mark the thread you are looking at with `session.setActive`. Subagent and scheduled sessions never count.) Its questions and approvals are posted to your own chat as well, with the same buttons, under a line naming the session (`[renderer pick · s-7c68c2]`), so you can answer from your phone. This includes approvals the terminal would otherwise keep to itself. Only the active session is shared, and only the binding's `--user` / `allowed_user_id` can answer. On Telegram the post goes to your private chat with the bot. Other platforms use the chat you last wrote from. Whichever side answers first wins, and the other side is told. Text you type still goes to the chat's own session. The exception is a shared question where you pressed "Other": your next line is the answer. It is on for every messenger with an approver. To turn it off for one platform, set `{ "gateway": { "telegram": { "shareActive": false } } }`.

## Named agents

A named agent survives daemon restarts with its own session, its own memory namespace, its own channels and its own jobs. Two named agents cannot read each other's memories, which is what makes it reasonable to give one a work channel and another a personal one.

```bash
snowpea agents --json
```

Create one with `/agent create "<description>"`, bind a channel to it with `gateway bind ... agent:<name>`, and it will be restored on the next daemon start along with its bindings. Named agents are the fourth keepalive counter, so a daemon with one never idles out.

## Security

The gateway is a remote execution path. Treat it that way.

- Bind `--user`. Always.
- Prefer plan mode for anything reachable from a chat you do not fully control.
- Approval requests are single-use and tied to one request id; a replayed button press does nothing.
- Credentials live in a `0600` file, and the OS keychain is used where available.
- Read `approvals.jsonl` occasionally. It is the record of what was allowed while you were not looking.

