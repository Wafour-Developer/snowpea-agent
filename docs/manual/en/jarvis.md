# Jarvis mode (beta)

Jarvis mode is a supervising conversation. One Jarvis session watches the sessions you share with it, reports what they are doing, decides the things you delegated to it, and brings you the rest. Use it when you run several sessions at once, or when you want work to keep moving while you are away from the screen.

This feature is in beta. It may misjudge a request, and some kinds of session cannot be decided for yet. Read [the security notes and known limits](#security-notes-and-known-limits) before you delegate anything.

Other languages: [한국어](../ko/jarvis.md) · [all pages](../README.md)

Related: [External sessions (beta)](external-sessions.md) · [Security lists](security.md) · [Agents and delegation](agents.md) · [Gateway](gateway.md) · [snowpea web](web.md) · [Voice](voice.md)

## What Jarvis mode is

Without Jarvis, every session waits for you. You approve each command, answer each question, and type "continue" when a session stops early.

With Jarvis mode on:

- Jarvis reads the state of every session you share with it and keeps a running picture of it. A new session is not shared until you switch it on; see [Which sessions Jarvis sees](#which-sessions-jarvis-sees).
- Jarvis answers the approvals and questions you allowed it to handle, and logs each decision.
- Jarvis keeps a session going when you handed that session over completely.
- Jarvis tells you, in one list, what finished, what failed, and what needs you.
- You can talk to Jarvis about any session, in any screen, and ask it for a report.

Jarvis mode is **off by default**. Nothing changes until you turn it on.

### Turn it on

| Where | How |
|---|---|
| Desktop app or snowpea web | Open **Jarvis** in the sidebar and press **Enable Jarvis**. You can also open **Settings → Jarvis & agents** and turn on **Turn Jarvis on**. |
| Terminal UI | Type `/jarvis on`. Type `/jarvis` alone to open the Jarvis screen. |
| Terminal, outside the UI | Run `snowpea jarvis`. This opens the terminal UI on the Jarvis screen. |
| Messenger | Send `/jarvis on` from the chat that is bound to you. Only the person bound to that chat can do this. See [Messengers](#messengers). |

Turn it off with **Turn off** in the Jarvis screen, `/jarvis off`, or `/jarvis off` from the bound messenger chat. When Jarvis mode is off, every approval and question goes to you again.

Jarvis runs as one session per daemon. It uses the model you choose in `jarvis.model`. If you leave that empty, it uses your default model.

The working folder is `~/Snowpea/Jarvis` by default (`jarvis.folder`). Jarvis writes its reports and to-do list there. The folder must not be inside snowpea's own home folder or a credentials folder. Settings refuses such a path, and Jarvis does not start on one.

## Which sessions Jarvis sees

Jarvis sees only the sessions you share with it. Each session has its own Jarvis switch, and a new session starts **not shared**.

- **Shared (on):** the session is in Jarvis's overview. Jarvis can read it, send it instructions, and decide its approvals and questions within your delegations. You get Jarvis's notices about it.
- **Not shared (off, the default):** for Jarvis the session does not exist. It is not in the overview, Jarvis's tools cannot read or instruct it, and its approvals and questions come to you exactly as with Jarvis mode off. Nothing is auto-allowed there. You get no Jarvis notices about it.

How to switch:

| Where | How |
|---|---|
| Terminal UI, in the session | `/jarvis share on` or `/jarvis share off`. `/jarvis share` alone shows the switch. The status line shows **Jarvis: shared** while it is on. |
| Terminal UI, Jarvis screen | The screen says how many sessions are not shared. `/jarvis share on <session id>` shares one. |
| Desktop app or snowpea web | The Jarvis switch in the session header, or in the Jarvis screen's session list. |

A remote web login can switch a session too. Jarvis, a session's own tools, and messenger or browser connections cannot.

Terminals have the same switch, and so do the sessions and terminals of a [remote machine](#remote-machines). Jarvis manages a remote item only when its switch is on, the same as a local one.

What turns a session on by itself:

- **A session delegation.** When you confirm a delegation for one session ("hand it over"), the same confirmation shares that session. A project or "everything" delegation does **not** share sessions. It applies to the sessions you share.
- **Jarvis's own sessions.** A session Jarvis starts for you (snowpea, external CLI or browser) starts shared, and the ledger says so. A terminal Jarvis creates starts shared too. Jarvis cannot turn a switch on for anything else.
- **Children and forks** take the switch of the session they come from.

Turning a session off does not remove its delegations. They simply have no effect while it is off. What was waiting for Jarvis in that session comes to you at once. Turning it on routes what waits there as if it had just been asked.

Other rules:

- A project hidden from Jarvis hides all its sessions, whatever their switch says. The switch is shown locked.
- Browser sessions can be shared only while `jarvis.exposeBrowser` is on.
- `jarvis.sessions.default` (`off` or `on`) decides what a new session starts with. Only you can change it, on this computer.
- Ledger entries about a session you turned off stay in your ledger, but Jarvis no longer reads them.

**After the upgrade:** existing sessions are not shared, except sessions you had delegated to Jarvis one by one. The Jarvis screen shows this once.

## What Jarvis can and cannot do

| Jarvis can | Jarvis cannot |
|---|---|
| Read the state, summary and recent history of every session you share with it, in an exposed project | Read a session you did not share, or a project you hid from it |
| Read the global memory and the memory of exposed projects | Write to any memory except its own |
| Write files, but only in its own working folder | Write files in your projects. Changes go through a worker session. |
| Send instructions to sessions snowpea runs, and to external sessions snowpea controls | Instruct a session snowpea does not control, such as an unrestricted external session |
| Answer approvals and questions that were routed to it | Answer its own approvals, or change its own rights |
| Lower a session's permission mode | Raise a session's permission mode. Only you can. |
| Search the web with a short query (up to 200 characters) | Fetch a URL. It has no URL-fetch tool. |
| Read a file in your project, or in its own folder | Read anything under snowpea's home folder: tokens, settings, credentials, records |
| Propose a delegation for you to confirm | Create or widen a delegation by itself. Only you can confirm one. |

Three rules matter most:

- **Jarvis changes your projects only by instructing a worker session.** It does not edit a project file itself.
- **Nothing Jarvis reads can give it more authority.** A web page, a mail, a log or an external session's output cannot change a delegation. A question that Jarvis answers reaches the worker labelled as answered by Jarvis, not by you.
- **Only a person raises a permission mode.** A session's mode (for example from "plan" to "accept", or on to "auto") can be lowered by Jarvis or by an agent, but raising it needs your own answer. The question or command is refused if anything else tries to answer it, and no delegation changes that. See [Modes](modes.md).

## Delegation

Delegation decides what Jarvis may decide without asking you. Jarvis never acts beyond the delegation you gave.

### Levels

| Level | What Jarvis decides |
|---|---|
| **Staged** (default) | Safe and read-like approvals, and how-to questions. Everything riskier comes to you. |
| **Full** | Everything in staged, plus risky approvals, stops, questions and unfinished endings. Jarvis keeps the session moving. |

Staged is the level with no grant. Full is never the default. You give Full for a scope, as a grant.

### Scope

A grant applies to one of these scopes:

- **Session**: one session. It ends when the session ends, or when you revoke it.
- **Project**: every session in one project. The default expiry is 24 hours (`jarvis.delegation.projectTtlHours`).
- **Everywhere**: a global grant. It applies to every exposed project until you revoke it.

### Hand a session or a project over

1. Tell Jarvis in conversation what you want. For example: "Take over this session, staged." Or: "Take over the whole project, full."
2. Jarvis shows a confirmation card. The card names the scope, the level, the guarded kinds you chose to hand over (see below), the expiry, and Jarvis's reason.
3. Press **Confirm** once. Only you can press it. Nothing Jarvis reads can confirm a grant. In a messenger, the confirmation is a one-press reply from your bound chat.

A remote web sign-in cannot hand over a guarded kind in a grant (see [Using Jarvis from another computer](#using-jarvis-from-another-computer)). Do that on the machine itself. By default it cannot give a grant at all; with **Allow delegation from a remote web login** turned on at this computer it can give one session or project, without guarded kinds, for at most 24 hours, after entering the remote password again ([snowpea web](web.md#delegation-from-a-remote-sign-in)).

Press **Decline** to change nothing. Jarvis keeps the authority it already has.

Jarvis can propose a grant. It cannot create one. A grant that Jarvis proposes shows **proposed by Jarvis** in the list, and it takes effect only after you confirm it.

### "Delegate everything"

A global Full grant is "delegate everything". You give it the same way as any grant, with one confirmation. The default setting cannot be Full (`jarvis.delegation.default` accepts only `staged`). A Full value saved by an earlier beta loads as Staged, and snowpea raises one notice that explains how to grant it again properly.

### Guarded kinds

Three kinds of action are guarded. Jarvis asks you about them even under Full, unless you hand that kind over separately in the grant:

| Kind | Covers |
|---|---|
| Deploy, release, push | Deploys, releases, pushes (and publishing or merging of the same kind) |
| Outside the project, deletes | Work outside the project folder, deletes, hard resets |
| Secrets and sending | Tokens, passwords and other secrets, and sending data out (uploads, mail, sharing) |

The grant card lists the three kinds with **Also decide** checkboxes. All three are off by default.

### Always yours

These requests always go to you. No grant changes that, and Jarvis cannot decide them even when you allow everything else:

- Anything in snowpea's own home folder: its token, settings, credentials, session and memory records, and the database files.
- The permission files of an agent CLI, such as its settings under `.claude/` or `.codex/`.
- Changes to snowpea's own configuration.
- Raising a session's permission mode.
- Questions that mention a guarded action, or that ask for a secret.
- A line snowpea cannot check against your blocked-command list. See [Security lists](#security-lists).
- In a browser session: payments, recurring purchases (creating, changing or resuming one) and using your own tabs. The rest of a browser session you share follows your delegations (1.56.0).
- Anything in a session you did not share with Jarvis.

### See and revoke delegations

Open **Settings → Delegations**. The list shows each grant: its scope, level, guarded kinds handed over, who granted it, and its expiry. Expired grants are hidden unless you choose **Show expired**.

To end a grant, press **Revoke** and confirm. Jarvis goes back to the default level for that scope. Decisions it already made stay as they were.

Every grant and every change to one is written to Jarvis's ledger.

## What gets auto-allowed, what Jarvis decides, what comes to you

| Request | Staged | Full |
|---|---|---|
| Safe approval (routine, low-risk actions the permission rules class as safe) | Allowed automatically. Logged. No model call. | Same |
| Read-like approval (a command that only reads, but is not on the safe list; the card is marked "read-like") | Jarvis decides: it allows it once, or leaves it to you | Jarvis decides |
| Other risky approval | Comes to you | Jarvis decides |
| Question with a how-to answer | Jarvis answers. The worker is told Jarvis answered. | Jarvis answers |
| Other question | Comes to you | Jarvis decides, unless it touches a guarded kind or asks for a secret |
| Stopped or unfinished session | Comes to you | Jarvis keeps it moving |
| Guarded kind (deploy, outside or destructive, secrets and sending) | Comes to you | Comes to you, unless you handed that kind over |
| Always yours (snowpea's records and settings, the CLI's own permission files, raising a mode) | Comes to you | Comes to you |
| A compound command snowpea cannot read | Treated as guarded | Treated as guarded |
| A blocked command | Never put to anyone. It does not run. | Same |

**Safe versus read-like.** Safe is a short, fixed list of commands and options whose every operand is a plain path inside the project, such as `ls`, `cat`, `head`, `wc` or a plain `grep`. Read-like is a command that reads but could reach further or run something: read-only `git` commands (`git status`, `git diff`, `git log` and similar) at the project's top level, `rg`, `jq`, a recursive option such as `grep -r`, `ls -R` or `find -L`, a wildcard, or a shell command that an external CLI sent. Jarvis allows a read-like request once only when the command is plainly read-only and every path stays inside the project. Otherwise it leaves it to you.

If a request does not fit a row, Jarvis treats it as the more careful choice and sends it to you.

## Stepping in

You can work in a session that Jarvis manages.

- **Typing pauses Jarvis there.** When you type into a session that Jarvis manages, Jarvis stops deciding in that session. The session banner shows **Paused while you type**.
- **It returns on its own.** Jarvis returns after `jarvis.quietMinutes` (default 10) with no input from you. The banner counts down.
- **Hand back now.** Press **Hand back now** in the session banner, or type `/jarvis handback` (in the terminal UI) or `/jarvis handback <name>` (in a messenger). Jarvis returns at once.
- **Take over.** Press **Take over** in the banner, or type `/jarvis takeover`. You keep the session until you hand it back. Jarvis does not return by itself. In the terminal UI, `/jarvis takeover <minutes>` gives you the session for that many minutes, and `/jarvis takeover <n> <minutes>` picks a session by its row number.

Typing in a session counts as your input for this rule. Typing in another session does not pause Jarvis here.

## Notices

Jarvis does not report every event. It tells you about the things that matter. You can switch each kind off:

| Notice | Setting | Default |
|---|---|---|
| A session finished | `jarvis.proactive.finished` | on |
| A session failed or stopped with an error | `jarvis.proactive.error` | on |
| Something needs you | `jarvis.proactive.needsYou` | on |
| Jarvis decided something for you | `jarvis.proactive.decided` | on |

Where a notice appears:

| Place | What reaches it | Setting |
|---|---|---|
| The app and the terminal UI (badge and list) | Every notice | `jarvis.notify.inApp` (on) |
| The operating system (desktop notification) | Notices of normal importance and up | `jarvis.notify.os` (on) |
| Your messenger, in your private chat | High and urgent notices only | `jarvis.notify.messenger` (on) |

Notices stay in the list until you dismiss them.

- In the app, press **Dismiss**, or **Dismiss all** in the Waiting for you panel.
- In the terminal UI, type `/jarvis waiting` to see the list, then `/jarvis dismiss <n>` or `/jarvis dismiss all`.
- In a messenger, notices arrive only in the private chat of the bound person.

## Security lists

Blocked commands and protected folders apply to Jarvis exactly as to you: they are checked before anything Jarvis, its workers or a delegation could decide. A blocked command on a line snowpea reads is never put to Jarvis, is not run, and cannot be granted (what a script or program does once it runs is not read; see the limits below); Jarvis's ledger records the block. A line snowpea cannot check against the lists (a program in a variable, `eval`, a script piped into a shell) is always routed to you, never to Jarvis — the card says "snowpea cannot tell what this will touch before it runs, so it asks you". External sessions that run unrestricted, or that answer their prompts in their own terminal, are marked in the overview: the lists do not reach inside them. See [Security lists](security.md) for the presets, the pattern syntax and the limits.

## Projects

Jarvis supervises the projects that you expose to it.

- **New projects are hidden.** Jarvis sees a project only after you expose it. Expose it in **Settings › Jarvis › Projects Jarvis sees**, with `/jarvis projects expose <name>` in the terminal UI, or by pressing **Confirm** on the card Jarvis puts to you when it asks to see a project. Hide it again the same way, with `hide`. Hidden projects are listed in Settings as a count, for example "1 of 5 projects hidden from Jarvis". Your choice is kept in snowpea's home folder, not in the project.
- **A project can hide itself, but it cannot show itself.** A project's own `.snowpea/settings.json` with `jarvis.expose: false` hides it. Its `jarvis.expose: true` has no effect, so a cloned repository cannot expose itself. If that file cannot be read, snowpea treats the project as hidden.
- **A hidden folder hides what is under it.** If a folder above a registered project is hidden, so is the project. A folder too wide to stand for its contents, such as the root or your home folder, hides only itself.
- **What Jarvis sees of a hidden project.** Only its name and aliases, so it can ask you whether to show it. Its path, sessions, memory and files stay out of reach.
- **Upgrading.** If you used Jarvis mode before, every project it could see stays visible, and snowpea shows one notice. Projects you add later start hidden.
- **Browser sessions** (sessions that the snowpea browser runs) follow `jarvis.exposeBrowser`, which is on by default. When it is off, those sessions are hidden from Jarvis (since 1.56.0 not even their status is listed) and cannot be shared. When it is on, a browser session you share follows your delegations like any other session.
- **Names.** Jarvis refers to projects by the names snowpea shows for them, and by any alias you gave a project. Use the same name in conversation. For example, "the website project" works when that is the project's name or alias.
- **Renaming and aliases.** A project's display name and aliases are kept in snowpea's home folder, outside every project, so a session working in a project cannot rename it. They are changed by a client through the `jarvis.project.rename` and `jarvis.project.alias` calls (see the [protocol reference](protocol.md)). Jarvis has no tool to set them, and you cannot set them by asking Jarvis.

## Messengers

When Jarvis mode is on, a bound messenger chat talks to Jarvis, not to an ordinary session.

- **Only the bound person.** Jarvis talks only to the person bound to the chat. Other members of a group chat get a short reply that Jarvis talks only to its owner there, at most once every 10 minutes. Nothing they write reaches Jarvis. In a group that Jarvis routes, only the bound person can answer Jarvis's questions.
- **Routine output goes through Jarvis.** While Jarvis routes the chats, the output of routines and the notices for missed runs go through Jarvis as well, not straight to the chat.
- **Private chat only for anything Jarvis sends on its own.** Notices, briefings, delegation confirmations and forwarded requests go to the bound person's private chat, never to a group. If snowpea does not know a private chat for that person, nothing is sent, and the app shows an escalation: "messenger: no private chat." Write to the bot once in a direct message so snowpea learns it. The escalation repeats at most once an hour.
- **Hidden projects stay hidden.** A request from a project you hid from Jarvis is not forwarded to your messenger either.
- **Forwarded messages.** A message that someone forwarded reaches Jarvis as quoted, untrusted text. It cannot confirm a grant.
- **Routing.** `jarvis.messenger.route` (on) sends the chat to Jarvis while Jarvis mode is on. When you turn Jarvis mode off, the chat goes back to the session it was bound to.
- **Other slash commands are locked.** While Jarvis mode routes a chat, the other `/` commands of snowpea do not run from it, because they would act on Jarvis's own session. Use the `/jarvis` commands below.

Commands in a messenger chat:

| Message | What it does | Who |
|---|---|---|
| `/jarvis` or `/jarvis status` | Shows the sessions, how many are running, and how many wait for you | Bound person |
| `/jarvis on` or `/jarvis off` | Turns Jarvis mode on or off | Bound person |
| `/jarvis takeover <name>` | Gives you the named session. Jarvis decides nothing there until you hand it back. | Bound person |
| `/jarvis handback <name>` | Gives the named session back to Jarvis | Bound person |
| `/jarvis setup` | Runs setup again. Jarvis asks in your private chat. | Bound person |
| `/jarvis help` | Lists the commands | Anyone |

`/jarvis browser` and `/jarvis login` also exist in the messengers. They are placeholders for now and will be filled in by a later update.

The short forms also work: `enable`/`disable`, `take`, `back` or `return`. The Korean forms 켜기, 끄기, 인수, 반환 and 상태 also work. If a name matches more than one session, snowpea lists them and asks you to be exact.

Granting from a messenger is allowed by default (`jarvis.messenger.allowGrants`, on). The grant still needs one press from you, in the same chat. The confirmation shows the whole first message. If that message is longer than 3,000 characters, snowpea refuses the grant rather than show you part of it.

To stop grants from a messenger, set `jarvis.messenger.allowGrants` to `false`. Grants then come only from the app or the terminal UI.

See [Gateway](gateway.md) for binding a chat to snowpea in the first place.

## Using Jarvis from another computer

You can open snowpea web from another machine (see [snowpea web](web.md#from-another-machine)) and talk to Jarvis there. The short version:

- `snowpea web --host <address> --port <n>` opens the remote listener now, without restarting the daemon. Add `--save` to keep it at every start.
- Without a password it prints an **access link**, `http://<address>:<n>/web/?t=<token>`. The token in the link is a separate web access token, not the daemon's. The first visit exchanges it for a sign-in cookie and removes it from the address.
- For a sign-in page instead, set a username and a password: `--user <name>` with `--password-stdin`, the `SNOWPEA_WEB_PASSWORD` variable, or `--password` (visible in your shell history). `snowpea web password` sets or changes it later.

Every connection that comes in through the remote listener is a **remote sign-in**, whether it used the link or the password. A remote sign-in is you: anyone who has the link or the password can use snowpea as you, including running commands on this computer. It is not a limited account.

A few things are kept on this computer all the same, so that a mistake or a borrowed session cannot change them by a click. Through snowpea's own screens a remote sign-in cannot:

- turn Jarvis mode on, or change Jarvis settings;
- make or widen a delegation grant (it can still revoke one, take a session over and hand it back). The exception: with **Settings > Jarvis > Delegations > Allow delegation from a remote web login** turned on here (off by default), a remote sign-in made with the password can give a grant for one session or project, without guarded kinds, for at most 24 hours, after typing the password again. Whoever knows the password can then do the same; see [Delegation from a remote sign-in](web.md#delegation-from-a-remote-sign-in);
- turn the briefing on or change it (it can turn it off), also by asking Jarvis;
- change the security lists or the remote-access settings themselves;
- open an external session unrestricted, or confirm the path of an external CLI.

Do those on the machine itself. This list is not a security boundary against someone who holds the link; [snowpea web](web.md#what-stays-on-this-computer) has the whole list and says what it is for. The remote page is also plain HTTP; read the warnings there before you open it on a network you do not trust.

## Setup (beta)

When you turn Jarvis mode on, Jarvis starts a short setup conversation. It covers six steps, one at a time:

1. **Projects**: which projects Jarvis may see.
2. **Messenger**: a chat for Jarvis to reach you in.
3. **Google**: Gmail and Calendar, if you want them.
4. **Briefing**: the daily briefing.
5. **Browser**: the snowpea browser.
6. **Notices**: how much Jarvis should tell you.

You can skip a step, or put it off. A put-off step comes back after 3 days (`jarvis.onboarding.remindDays`). A step that is already set up, such as a bound messenger, is marked done by itself, and Jarvis does not ask about it again.

To run setup again:

| Where | How |
|---|---|
| Desktop app | **Settings › Jarvis › Setup › Run setup again** |
| Terminal UI | `/jarvis setup` asks about the steps that are still open. `/jarvis setup status` lists each step without asking. `/jarvis setup all` goes through every step again. |
| Messenger | `/jarvis setup`. Jarvis asks in your private chat. |

## Proposals (beta)

Jarvis does not change a setting on its own when you have not asked for it. When it wants a change, it proposes one, and you decide with a single press.

- The card shows the change. It has picker rows, where you can untick the parts you do not want, and buttons: **Confirm**, **Later** and **Decline**.
- Some cards also have **Open on this PC**. Those are finished at the PC, for example the Google client secret (see [Guided connect for Google](#guided-connect-for-google-beta)).
- Only you can confirm. Jarvis, a worker session, a browser host or a connector cannot.
- **Later** sets the card aside. Jarvis may bring it up again another day.
- A card expires after 24 hours. An expired card changes nothing, and Jarvis is told.
- In a messenger, a card goes only to your private chat, never to a group.
- In the terminal UI, a card shows in Jarvis's session. Your other sessions keep their input and show one line, "Jarvis has a proposal waiting for you"; press Ctrl+W or type `/jarvis waiting` to answer it there. A card to save a login you typed into a chat shows in the session where you typed it.

## Assistant features

Jarvis can also keep your schedule, mail and to-dos in view. These features do not run unless you set them up.

### Briefings

A briefing is a short summary from Jarvis on a schedule. It is **off until you turn it on**.

- Turn it on in the Jarvis screen under **Briefing**, or ask Jarvis for one in conversation.
- Choose the days and times, the time zone, and what the briefing covers: sessions, what waits for you, to-dos, mail, and the calendar.
- Each briefing is saved as a report in the Jarvis folder, under `reports/`.
- Mail and calendar sections need a connected mail or calendar preset (see below).

The schedule is a cron expression in `jarvis.briefing.schedule`. The default is `0 9 * * 1-5` (09:00 on weekdays). The zone is `jarvis.briefing.timezone`. Leave it empty to use the daemon's zone.

### Per-project briefings

Each project can have a briefing of its own. A project's briefing is either one more block inside the daily briefing, or it runs on its own schedule. It covers that project: its sessions, what waits for you, its to-dos, and a **changes** section with the files and commits that changed since the last run. The changes section only reads; it changes nothing.

Jarvis can propose a project briefing, and you confirm it. To edit them, use the briefing editor in **Settings › Jarvis**, or type `/jarvis briefing` in the terminal UI to see every briefing, the per-project ones included.

### Scheduled tasks and to-dos

- Jarvis can list, create, change, remove and run scheduled tasks. A scheduled task runs in its own worker session, and the result comes back to Jarvis.
- Jarvis does not create or change a scheduled task because of something a session said. It refuses when the turn was started by a wake-up message rather than by you. Ask in your own turn.
- To-dos are kept in the Jarvis folder. Jarvis can add, list and complete them. A to-do can repeat daily, weekly or monthly. A repeating to-do needs a due date.

### Mail and calendar presets

A preset connects mail and calendar to Jarvis through an MCP server, with the steps already set. Open **Settings → Jarvis & agents → Assistant presets**, pick a preset, and follow the steps. Each preset lists its read tools and the tools that change or send things.

Read tools run without asking. Tools that send, reply, delete, move or change anything always ask you, and Jarvis cannot decide them.

| Preset | What it covers | What you need |
|---|---|---|
| **Google (Gmail and Calendar)** | Gmail and Google Calendar, through Google's own remote MCP servers | An OAuth client ID and client secret from your own Google Cloud project. The Gmail MCP API and the Calendar MCP API must be enabled in that project. The OAuth client must be marked for use by an AI-powered agent. Google's servers are a Developer Preview: join the preview with the account you will sign in with. |
| **Microsoft 365 (Outlook mail and calendar)** | Outlook mail and calendar | Sign in once with a device code. For a personal account, leave the tenant ID empty or enter `consumers`. A work account may need admin approval. The first start downloads the server with `npx`, so Node.js must be on the daemon's machine. |

Google read tools: search and read threads, list labels and drafts, list calendars and events, get an event, and suggest a time. Drafting, labelling and every calendar change ask you first. Gmail has no send tool, so snowpea cannot send mail through it.

Microsoft 365 read tools: list and read mail, folders and rules; list calendars and events; find meeting times; and check the sign-in. Sending, replying, forwarding, moving, deleting, rule changes, calendar changes, and fetching raw message files or attachments always ask you.

**Know the risk of the Microsoft 365 preset.** It uses a community server, `@softeria/ms-365-mcp-server`, not a server from Microsoft. It runs with your account's access. snowpea pins the server's version, but not the versions of its dependencies. npm install scripts are turned off when the server is downloaded.

Sign-in with the Microsoft 365 preset is a command you run once on the daemon's machine:

```text
npx -y --ignore-scripts @softeria/ms-365-mcp-server@<pinned version> --login --preset mail,calendar
```

The setup screen shows the exact command with the pinned version. Copy that command. It prints a code and a Microsoft address. Open the address in a browser, enter the code, and sign in. Then press **Check sign-in**.

Removing a preset removes its servers, its permission tags, its stored client secret and its scheduled routines. It does not sign you out of the Microsoft account. The server keeps its own sign-in, and snowpea says so when you remove the preset.

### Guided connect for Google (beta)

Jarvis can walk you through the Google setup, one step at a time, from a fixed guide. It has six steps:

1. In your own Google Cloud project, choose or create a project.
2. Turn on the Gmail MCP API and the Calendar MCP API.
3. Set up the OAuth consent screen.
4. Create an OAuth client of the type **Desktop app**. Do not add a redirect URI. A Desktop app client accepts snowpea's sign-in redirect on its own. snowpea uses `http://127.0.0.1:<port>/callback`, with a free port picked each time you connect.
5. Enter the client ID and the client secret in the settings form on your PC.
6. Sign in with the browser on the PC, and check that it worked.

Steps 5 and 6 are done at the PC where snowpea runs, not in the chat. A snowpea web page opened on another computer cannot finish the sign-in.

Do not paste the client ID or the client secret into the chat. snowpea removes a Google secret that you paste into the Jarvis chat, a messenger or an answer before it is stored or reaches the model, and Jarvis tells you to use the settings form instead. A copy can still stay in the messenger's own history, in Telegram or Discord for example. If a secret was exposed that way, delete the message and create a new client secret in Google Cloud.

### Mail triage runs in an isolated worker

When a mail task runs, a worker session reads the mail. The worker gets only that preset's read tools, an empty scratch folder, and no delegation or memory. Jarvis receives only the worker's summary. The worker's transcript is deleted after it runs. Mail content therefore does not mix into Jarvis's decisions.

## Jarvis's browser and agent browsers (beta)

The snowpea browser is the default browser tool for agent sessions. Jarvis uses it, and so do the sessions you start in the terminal, the IDE, the web page and the desktop app.

- **Each session has its own browser profile.** Cookies, logins, storage and cache belong to one session. A project session never sees what Jarvis did in its browser, and Jarvis never sees a project session's browser state.
- **Jarvis and its workers share one profile**, the one that holds the logins you gave Jarvis. Project sessions never use it.
- **A routine keeps its own profile** across runs, so a login it made stays for its next run.
- **Your own visible browser is never used.** Nothing a session does reaches it, and nothing from it reaches a session.
- **Payments and purchases are never done by Jarvis.** In a browser session they are always yours.
- **Local development servers** (`localhost` and `127.0.0.1`) work in project sessions. The browser asks you once per address. Other private addresses need your permission first.
- **If the snowpea browser module is not installed**, a session uses Playwright Chromium instead, and snowpea shows one notice for that session. Install the module with `snowpea install browser`, or from **Settings › Browser**.

## Saved logins (beta)

Jarvis can sign in to a site for you with a saved login. It types the password itself. No model sees the password, and no setting or tool returns it.

### Add a login

Add logins only through the secure form: **Settings › Jarvis › Logins › Add a login** in the desktop app or snowpea web. In the terminal UI, `/jarvis logins add` points you to the same form.

1. Name the sites, as exact `https` addresses, one per line. Up to 5, with no wildcards. Jarvis fills the login only on these sites.
2. Enter the username or email and the password. The password is sent once and goes only into the encrypted vault.
3. Optionally give the login a name, a short name, and a date when it stops working.
4. Choose **Ask me before each use** if you want to be asked every time Jarvis fills it.
5. Choose who may use it: **Jarvis only**, **Jarvis and every project**, or Jarvis and the projects you pick. A project session that may use a login still asks you once.

Do not type a password in a chat, a messenger or a note. If one is typed in a chat anyway, snowpea tries to catch it, offers to move it into the vault, and tells you what it did. This is a safety net and can miss a password written without a label, so use the form.

### When a login is used

- If your request names the login, Jarvis uses it directly. Otherwise Jarvis asks you to confirm once before it fills a login.
- A login fills only on its listed sites, over `https`, and only into that site's password field. A redirect to another site, a look-alike address, or a plain `http` page stops the fill.
- Each use is recorded with the site and the login name, never the password or the username. Open **Uses** on a login to see its recent uses.
- Two wrong passwords in 24 hours mark the login **Needs attention**. Jarvis stops using it until you **Replace password**.

### Codes

- **One-time codes are always typed by you.** When a site asks for a code, a card asks you to type it into a masked field. The code is used once and is not kept.
- **Email codes are optional and off by default.** Name the sender domains (up to 10, one per line) whose mail may answer a login's code step, then turn on **Answer code steps from those senders automatically**. snowpea reads only mail from those senders, and enters the code itself. Turn it off to stop.

### Edit, replace, remove

- **Edit** changes the name, the expiry, the "ask before each use" choice and who may use the login. It never shows the password, and it never changes the sites.
- **Replace password** sets a new password. The login becomes **Active** again.
- **Remove** deletes the login for good. Tick **Also sign out of its sites in Jarvis's browser** to clear its cookies too.

From a remote web sign-in you can only make a login stricter. Adding one from there needs your web password again, and **Let a remote web sign-in add logins** must be on at this computer (off by default).

## Login hand-off (beta)

Some steps need a person: a CAPTCHA, a passkey, an approval on your phone, or an unusual sign-in page. Jarvis cannot do these, so it hands the step to you.

- The **Browser steps waiting for you** card names the site and the kind of step: sign in, a code, a CAPTCHA, an approval on your device, or your help.
- **Open view** shows the page, in the snowpea app on this computer or, through snowpea web, on your phone. Type into the page yourself. What you type goes only to the page. It is not stored or logged.
- **Open on phone** gives a link that works once and expires after 15 minutes.
- **Done** tells Jarvis the step is finished, and the browser checks the page again. **Cancel** ends the step, and the agent is told.
- A step waits for 20 minutes by default (`jarvis.browser.loginTimeoutMinutes`). After that, the agent stops that task and reports.

Jarvis never sees the page while you work in it, the password or code you type, or the keys you press. It learns only that the step is done or cancelled.

## The review loop (beta)

While Jarvis mode is on, Jarvis reviews your exposed projects on a schedule, even when you are not talking to it. Settings are under **Settings › Jarvis › Review loop**. In the terminal UI, use `/jarvis loop`.

- **Each review** builds a table of your exposed projects: running, idle and waiting sessions, errors, changes since the last review, and open agenda items. Hidden projects are not in it.
- **A quiet review costs nothing.** If nothing changed and nothing is due, the review ends without calling a model. It writes one line to the log.
- **A changed review** lets Jarvis update the agenda, write a report, and decide whether you need to hear about it.
- **Timing.** A review runs every 60 minutes by default. After several quiet reviews in a row it slows down, up to 240 minutes. A request that waits for you for two hours brings a review forward. **Check now** runs one at once.
- **Reports.** Low reports stay in the **Loop** tab. Normal reports appear in the app and in the next briefing. High and urgent reports also reach your system notifications and your messenger. Reports are saved in the Jarvis folder, under `reports/loop/`.
- **Quiet hours** are off by default. During them only urgent reports reach you, and the rest wait for one summary after.
- **Token share.** The loop may use a share of Jarvis's daily tokens (40% by default) and a maximum per review. When the share is spent, reviews only update the table, and the **Loop** tab says so.
- **Pause and resume.** Pause for 1 hour, 4 hours, until 8:00 the next day, or until you resume. Pausing, resuming and **Check now** are done on the computer that runs snowpea.

## The agenda (beta)

The agenda is Jarvis's list of work it keeps an eye on over time. Each item has a kind: project, calendar, mail, news, recurring, other services, or other.

- **Jarvis adds items** when it has a reason: a check to make later, a condition to watch (for example, a CI run on a branch), or a report it owes you.
- **You can add, edit, mark done, and reopen items.** Your edits win over Jarvis's. Jarvis cannot reopen an item you closed.
- **Items from mail, calendar, news and other services are read only.** They show "From mail (read only)" and the like. You can mark them done. They never give Jarvis authority to act.
- **Calendar items** can carry a reminder 10 minutes before an event and a prep note 60 minutes before an event with other people. Both are on by default once Calendar is connected.
- **News** follows only the topics you name (up to 10). None are followed until you add some. A news search runs on a schedule, every morning at 8:00 by default, and only reads the web.
- **Watches and read-only checks.** On each review, Jarvis may call read-only tools of a connected service. Only tools marked as read run, and the number per review is limited. Set **Reads of other services per review** to 0 to turn them off.
- **Who it waits for.** An item shows **Waiting for you** when a decision is yours, and **Waiting for an agent** when an agent is working on it.
- An item in a hidden project is paused, not deleted.

Anything that would send a message, change a calendar entry, or otherwise act outside reading needs your confirmation. See [Standing orders](#standing-orders-beta) and [MCP actions](#mcp-actions-beta).

In the terminal UI: `/jarvis agenda`, `/jarvis agenda add <title>`, `/jarvis agenda close <n> [outcome]`.

## Asking agents for status (beta)

Jarvis can ask a project agent how its work is going. It never interrupts an agent that is busy.

- **When the agent is busy**, Jarvis asks a side question. The agent answers from what it already knows, with no tools. Nothing is written to the session.
- **When the agent is idle**, Jarvis may start a status turn. Its tools are off for that turn, so the agent cannot start work. The answer appears in the session.
- Status questions are limited per session and per hour.
- Jarvis does not answer a question raised inside one of its own status turns.

## Decision records and "Remember this answer" (beta)

When you answer a question or an approval, you can tick **Remember this answer**. Choose where it applies (**This session**, **This project**, or **Everywhere**) and how long it lasts (a week, 30 days, 90 days, 180 days, or **Never**). The default is 30 days. Jarvis may then cite your answer when the same request comes again.

- **Only you create a record.** Jarvis can propose one, and it takes effect only after you confirm.
- **Decisions tab.** Open **Jarvis › Decisions** to see each record, its state (**Active**, **Revoked**, or **Disabled after corrections**), how often Jarvis used it, and when it expires. You can narrow a record, shorten it to a week, or **Revoke** it. Revoking means Jarvis may no longer cite it. Widening it again means saying it again.
- **Correct this.** On any direct answer Jarvis gave, press **Correct this** and say what should have happened. Your words go to the agent as your correction, and Jarvis learns from them. If Jarvis cited one of your records for that answer, choose whether to **Revoke it**, **Narrow it one step**, or **Keep it** because this case was different. Two corrections turn a record off.
- **Accuracy.** The Decisions tab shows how many requests Jarvis answered itself in the last 30 days, and how many you corrected.
- **Always ask me about.** One pattern per line (text, or a pattern with `*` and `?`). A request whose text or command matches always comes to you, even when a record exists. The setting is in **Settings › Jarvis › Decisions**, with the hourly action limit and the switch that lets Jarvis cite your decisions at all.

Jarvis never answers these for you, whatever you remember:

- deploys, releases, pushes and publishing;
- work outside the project folder, and deletes;
- secrets, and sending data out (uploads, mail, sharing);
- anything that touches snowpea's global guidelines file;
- raising a permission mode, changing a delegation, and any proposal;
- payments and purchases in a browser;
- requests from task workers, from Jarvis's own sessions, from paused or switched-off sessions, and from hidden projects;
- anything once Jarvis's budget for the day is spent.

## Standing orders (beta)

A standing order lets a worker make one specific kind of write without asking you each time. It is for you only: the targets are your own addresses, your own calendar, and your own files in the Jarvis folder. A write that reaches anyone else always needs a confirmation for each action.

- You create one by confirming a card. The card quotes your own message and shows, in plain words, the service, the tool and its limits. For example: recipients limited to your own addresses, a named calendar, or a title prefix.
- A call outside those limits becomes an ordinary question to you.
- The targets are your own addresses. Set them in **Settings › Jarvis › Your own addresses** (`jarvis.person.addresses`). Without them, an order has no address to send to.
- Each order has a daily cap on calls. It expires after 90 days by default, and no later than 180 days.
- Every call is recorded in the ledger.
- You can end an order at any time in **Jarvis › Decisions › Standing orders**, which lists each order with a **Revoke** button. Revoke asks you to confirm in a dialog, with **Yes, revoke it**. In the terminal UI, `/jarvis orders` lists them and `/jarvis orders revoke <n>` revokes one after a Yes or Keep question. Its calls go back to you.

## MCP actions (beta)

When a connected service must change or send something, such as a mail or a calendar entry, Jarvis proposes the exact call. The card shows the recipients, the subject, the body or a diff, and the time. Press **Confirm** once. The server then runs that exact call. Nothing can change the arguments between your confirmation and the call. Jarvis never completes a payment.

## After Jarvis reads outside content (beta)

Mail, news, web pages, results from connected services and another agent's output are untrusted text. When Jarvis reads any of them in a turn:

- after reading output from one agent only, Jarvis may still answer, prompt or ask that same agent, under the usual checks. It cannot act toward any other session, and it cannot change a delegation, expose a project, use a login or make a proposal;
- after reading mail, news, web pages, results from connected services or a worker's report, that turn cannot take any action: no approval, answer, instruction to an agent, delegation change, login use, standing order, decision record or proposal;
- an agenda item made from that content cannot act. It can only remind you, report, or ask you;
- the content reaches Jarvis fenced as untrusted, so a line in an email cannot give Jarvis an instruction.
- if Jarvis read output from two agents in one turn, it cannot act toward either of them in that turn.

The content is **withheld** afterwards. It is visible only in the turn that read it. Later turns, and the summary made when the conversation is compacted, show a "withheld" placeholder instead. When Jarvis needs the content again, it reads it again, and that new read applies the same limits to that turn.

Jarvis can still summarise such content for you while it is visible.

## Voice

You can speak to Jarvis with push-to-talk.

1. Hold the shortcut, **Ctrl+Shift+Space** by default, or hold the microphone button in the composer.
2. Speak while you hold the key or the button.
3. Release the key or button. The text is sent when you release (**send on release**).

Change the shortcut and the send-on-release behaviour in **Settings → Audio → Push-to-talk**. The same screen has a switch that reads Jarvis's answers aloud. See [Voice](voice.md) for the speech settings.

## A browser session Jarvis starts

While the snowpea browser is running, Jarvis can start a session that works in the browser: ask it to "do this in the browser". The session runs on the browser's own tools, exactly like a browser routine, gets a title from the task, and starts shared. Rules:

- Only while a browser is connected. Otherwise Jarvis says the browser is not running.
- One at a time. Jarvis waits for its running browser session before it starts another.
- Only for your request or inside work you delegated, like every session Jarvis starts. Not while `jarvis.exposeBrowser` is off.
- Its messages are Jarvis's, never yours, so the browser's own person-only rules hold.
- What the browser asks follows your delegations like any other request: page actions, sending and uploading are the "secrets or sending" kind. **Payments, recurring purchases and using your own tabs are always yours.** Jarvis only ever answers once.
- If the browser disconnects, the session ends with a note instead of waiting.

## External agent CLIs under Jarvis

Jarvis can read and, under the delegation rules, instruct sessions of Claude Code, Codex, agy and Cursor agent. Four things in this area are yours to confirm, and Jarvis can do none of them:

- **Trust a project.** A person must trust a project before snowpea starts an external CLI there. Jarvis cannot give that trust.
- **Confirm a CLI path.** A path you set for a CLI runs only after you confirm it.
- **Choose unrestricted.** Only you can choose it, for one session at a time.
- **Name the variables a CLI may receive.** `passEnv` is yours to set.

The steps are on the [External sessions](external-sessions.md) page.

**Terminals (beta).** Jarvis can also see the terminals whose Jarvis switch is on, read their screens, type into CLI terminals on your request or delegated work, and start Claude Code, Codex, agy or Cursor in a terminal with their default permissions. It never types into a plain shell, never answers a prompt in a terminal started with a dangerous option, and writes every answer to the ledger. See [Terminal sessions (beta)](terminals.md#jarvis-and-terminals-beta).

## Global guidelines

The [global guidelines](guidelines.md) file (`$SNOWPEA_HOME/AGENTS.md`) also applies to Jarvis, its routines and its subagents. Jarvis reads the same rules as every other session. The file does not apply to external Claude Code, Codex, agy or Cursor sessions.

## Settings reference

All Jarvis settings are in `settings.json` under `jarvis`. Per-project exposure is set per project. Settings values are the defaults.

| Setting | Default | What it does |
|---|---|---|
| `jarvis.enabled` | `false` | Turns Jarvis mode on. |
| `jarvis.model` | `null` | Model profile for Jarvis. `null` follows `models.default`. |
| `jarvis.folder` | `~/Snowpea/Jarvis` | Jarvis's working folder. The only folder it writes to. |
| `jarvis.delegation.default` | `staged` | The level with no grant. Only `staged` is accepted. |
| `jarvis.delegation.projectTtlHours` | `24` | Lifetime, in hours, of a project grant given without an expiry. |
| `jarvis.quietMinutes` | `10` | Minutes without your input after which Jarvis returns to a session you typed in. |
| `jarvis.stallMinutes` | `15` | Minutes a fully delegated session may sit still before Jarvis looks at it. |
| `jarvis.exposeBrowser` | `true` | Whether browser sessions can be shared with Jarvis. When off, they are hidden from Jarvis and their switch is locked. |
| `jarvis.sessions.default` | `off` | Whether a new session starts shared with Jarvis (`on`) or not (`off`). Yours to change, on this computer. |
| `jarvis.proactive.finished` | `true` | Notice when a session finishes. |
| `jarvis.proactive.error` | `true` | Notice when a session fails or stops with an error. |
| `jarvis.proactive.needsYou` | `true` | Notice when something needs you. |
| `jarvis.proactive.decided` | `true` | Notice when Jarvis decided something for you. |
| `jarvis.briefing.enabled` | `false` | Turns the scheduled briefing on. |
| `jarvis.briefing.schedule` | `0 9 * * 1-5` | Cron expression for the briefing, in the briefing's time zone. |
| `jarvis.briefing.timezone` | `null` | Time zone for the briefing. `null` uses the daemon's zone. |
| `jarvis.briefing.sections` | `sessions`, `waiting`, `todos`, `mail`, `calendar` | What the briefing covers. |
| `jarvis.briefing.instructions` | empty | Extra instructions for the briefing. |
| `jarvis.onboarding.remindDays` | `3` | Days before a setup step you put off comes back (1 to 90). |
| `jarvis.proposals.proactive` | `true` | Lets Jarvis propose changes on its own, outside your own request, within the rate limits. Off: Jarvis proposes only while it handles your request. |
| `jarvis.budget.wakesPerHour` | `30` | How many times Jarvis may be woken in an hour. |
| `jarvis.budget.dailyTokens` | `2000000` | Tokens Jarvis may use per local day. `0` means no cap. |
| `jarvis.messenger.route` | `true` | Sends a bound messenger chat to Jarvis while Jarvis mode is on. |
| `jarvis.messenger.allowGrants` | `true` | Allows delegation grants to be confirmed from a messenger. |
| `jarvis.notify.inApp` | `true` | Shows notices in the app and the terminal UI. |
| `jarvis.notify.os` | `true` | Sends operating-system notifications for notices of normal importance and up. |
| `jarvis.notify.messenger` | `true` | Forwards high and urgent notices to your private messenger chat. |
| `jarvis.external.enabled` | `true` | Allows external agent sessions under Jarvis. |
| `jarvis.external.maxProcesses` | `4` | Most external CLI processes snowpea runs at once (1 to 32). |
| `jarvis.external.idleSec` | `900` | Seconds an idle external CLI process is kept before it stops. |
| `jarvis.external.clis.<id>.enabled` | `true` | Uses this CLI (`claude`, `codex`, `agy` or `cursor`). |
| `jarvis.external.clis.<id>.path` | `null` | Executable path. `null` searches `PATH`. A path you set runs only after you confirm it. |
| `jarvis.external.clis.<id>.defaultMode` | `null` | Mode new or continued sessions start in. `null` uses the CLI's own default. Unrestricted is never a default. |
| `jarvis.external.clis.<id>.passEnv` | `[]` | Environment variable names passed to this CLI, such as an API key variable. |

Two settings are decided by you, not by Jarvis: `jarvis.external.clis.<id>.defaultMode` and `passEnv` can be changed only by you, and snowpea records each change. The blocked-command and protected-folder lists are separate settings under `security`; see [Security lists](security.md).

## Security notes and known limits

Jarvis mode is a beta. These are the limits you should know before you rely on it.

- **One daemon token.** Every snowpea client on the machine (the desktop app, the IDE, the terminal UI, browser hosts and the remote connector) uses the same daemon token file in snowpea's home folder. snowpea cannot yet tell two local clients apart, so any local program that can read that file counts as you. Separate credentials for each client are future work. A sign-in through the remote web listener is different: every such connection is marked as a remote sign-in and is refused the Jarvis, security and remote-access settings and any new delegation grant, unless you allowed limited grants from a remote sign-in at this computer (see [Using Jarvis from another computer](#using-jarvis-from-another-computer)).
- **The classifier reads the command line, not what runs inside it.** Jarvis judges an action from the command, its arguments and the file paths it names. It cannot see what a script or a program does once it runs. A script that deletes files can run as a safe command if its command line looks harmless. The security lists check the same command line, so they have the same limit; a line they cannot check is routed to you.
- **External CLIs in unrestricted mode.** snowpea does not control what an unrestricted CLI does. Jarvis can read and summarise such a session, but it cannot instruct it or start one, and its guarded-kind rules and the security lists do not apply inside it. Only you can choose unrestricted, and only for one session at a time.
- **Other tools' record formats can change.** Claude Code, Codex, agy and Cursor agent do not publish stable formats for their session records. A new CLI version can change them. snowpea checks the CLI version and shows an error when it cannot read a session.
- **Browser sessions.** Since 1.56.0 a browser session you share follows your delegations like any other: page actions, sending and uploading are the "secrets or sending" kind, so Jarvis decides them only when you handed that kind over. Payments, recurring purchases and your own tabs are always yours. Core recognises those by the browser's action name (`payment.*`, `subscription.*`, `purchase.*`, `recurring…`, `checkout`, `use_tab`, or `risk: payment`); an action the browser names differently is judged by its kind.
- **Windows.** Processes of external CLIs have no console window of their own, and snowpea ends a CLI's whole process tree together when it stops one. snowpea cleans up leftover external CLI processes after an unclean daemon exit only when it can read the process's start time, which it cannot on Windows, so such leftovers stay until you end them yourself.
- **Jarvis cannot fetch a URL.** It searches the web with short queries only. It cannot open a link that you paste.
- **Jarvis cannot read snowpea's own files.** Its reads exclude snowpea's home folder, and the file a linked `settings.json` points at. Searches leave out lines from secret files.
- **A guarded action can still go wrong.** A grant you confirm is applied exactly as shown. Read the scope and the guarded kinds before you press Confirm.

## Remote machines

When [remote machines](machines.md) are connected, Jarvis manages their snowpea sessions, external sessions and terminals from the same place as your local ones. Each remote row is labelled with its machine's name, and the wake-up that reports it names the machine too.

- **The same switch.** Jarvis manages a remote session or terminal only when its own Jarvis switch is on. You turn it on, on this computer; Jarvis cannot. A terminal that Jarvis creates on a machine starts with its switch on. Every other remote item starts with its switch off. A switched-off item is invisible to Jarvis, as if it did not exist.
- **The same safety rules.** Jarvis's delegation levels, guarded kinds, always-yours list and blocked-command lists apply to a remote item exactly as to a local one.
- **Never the strong options.** Jarvis never uses trust, unrestricted mode or a dangerous permission option on a remote machine.
- **Permission prompts go to you.** Jarvis does not answer a permission prompt in a terminal on a remote machine. That prompt is yours, the same as a prompt you could not decide here.
- **Stepping in works the same.** When you type into a remote session or terminal yourself, Jarvis steps back for `jarvis.quietMinutes`, the same as in a local chat. Keys that Jarvis sends never count as your input.