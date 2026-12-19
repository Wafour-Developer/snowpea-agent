"""Tool descriptions for the six load-bearing tools.

A tool description is prompt text the model reads on every turn, and one-liners
spend that budget saying nothing.  These say what the tool is *not* for as well,
which is where the tool-selection wins are: the model reaching for ``shell`` to
cat a file is the single most common waste of a turn.

They live here rather than inline in ``tools/*.py`` so that prompt review sees
every change to them in one place.  ``tools/*.py`` imports them by name.
"""

from __future__ import annotations

VIEW_IMAGE = (
    "Look at an image file (png/jpg/webp/gif). Use it to inspect screenshots, "
    "diagrams and generated pictures before describing or editing them."
)

READ_FILE = (
    "Read UTF-8 text files relative to the session working directory. Use this "
    "rather than cat, head or tail in shell. To read several files, pass them all "
    "in `paths` (up to 10) in one call — each comes back under a '==> path <==' "
    "header — instead of one call per file. Optional offset (1-based first line) "
    "and limit (line count) read a window of a single `path`. Long files "
    "are truncated; the result says so when it happens. A windowed or truncated "
    "read does not satisfy the read-before-write rule: read the whole file before "
    "you write it."
)

WRITE_FILE = (
    "Create a file, or replace an existing file's contents entirely. Use patch "
    "for a targeted change; this tool destroys everything the file currently holds. "
    "Prefer it over an echo or heredoc in shell. `path` and `content` are both "
    "required. Read an existing file before you overwrite it. Keep one call under "
    "roughly 20,000 characters: a longer file can be cut off by the output limit, "
    "which leaves its arguments unreadable and writes nothing. Write a long file in "
    "parts instead: the first part with write_file, then the rest appended in "
    "further steps."
)

PATCH = (
    "Targeted find-and-replace edits in files. Use this instead of sed or awk in "
    "shell. Uses fuzzy matching so minor whitespace or indentation differences will "
    "not break it. Returns a unified diff. Finds a unique string and replaces it "
    "unless replace_all is true. Include a line or two of surrounding context to make "
    "the match unique. If it fails, re-read the file rather than retrying the same "
    "text. old_string must be copied from the file as it is now, so read the file "
    "first unless you wrote it this turn. To make several changes — in one file or "
    "across files — pass them in `edits` (up to 10, applied in order; an edit "
    "without `path` uses the call's) instead of one call per change; it stops at the "
    "first edit that fails and reports which ones were applied."
)

SHELL = (
    "Run a shell command in the session working directory. Do not use it to read "
    "files (use read_file), to search (use grep or glob), or to edit (use patch). "
    "Reserve it for builds, installs, git, tests, package managers and scripts. The "
    "working directory and exported environment persist between calls, so activate a "
    "virtualenv once rather than before every command. Set `timeout` generously for "
    "long builds; a foreground command still returns the moment it finishes. Use "
    "`background: true` for servers and daemons, then check readiness with a separate "
    "command rather than sleeping."
)

#: Appended to :data:`SHELL` when the daemon runs on Windows.
SHELL_WINDOWS = (
    " On Windows commands run in cmd.exe with no console window: never use start, "
    "Start-Process, cmd /k or -NoExit (they open windows that stay open); use "
    "`background: true` for servers."
)


def shell_description(platform: str | None = None) -> str:
    """:data:`SHELL`, plus :data:`SHELL_WINDOWS` on Windows; POSIX text unchanged."""
    import sys

    return SHELL + (SHELL_WINDOWS if (platform or sys.platform) == "win32" else "")

EXECUTE_CODE = (
    "Run a short Python program in the project and return what it printed. Use it to "
    "check behaviour without leaving files behind: build inputs in memory or in a temp "
    "dir, call the code under test, print the results, and let the snippet clean up. "
    "Prefer it over writing a test file when the task did not ask for tests. Relative "
    "paths resolve against the working directory. Use shell for builds, installs, git "
    "and existing test suites."
)

GREP = (
    "Search file contents by regular expression. Use this rather than grep, rg or "
    "find in shell. Prefer it over reading whole files when you are looking for one "
    "symbol. `path` may be a directory or a single file and defaults to the working "
    "directory; narrow by extension with `glob` (for example `*.py`). A path that "
    "does not exist is an error, so glob for the file first when you are unsure."
)

GLOB = (
    "Find files by path pattern, newest first. Use this rather than find or ls in "
    "shell when you are looking for files by name or extension. Pair it with grep: "
    "glob narrows to the files, grep finds the line."
)

DELEGATE_TASK = (
    "Hand a self-contained task to a subagent and return its report. The child sees "
    "nothing of this conversation, so put everything it needs in the task; say whether "
    "it must write code or only research, how to verify the result, and exactly what "
    "its report must contain (files changed, commands run and their results, what is "
    "left). Pass title as a "
    "one-line description in the user's language — it is what the user sees while it "
    "runs.\n"
    "USE FOR: reasoning-heavy subtasks, work that would flood this context with "
    "intermediate output, and independent parallel workstreams. NOT FOR: a single tool "
    "call, mechanical steps you can do yourself, or anything needing the user's answer — "
    "a subagent cannot ask questions.\n"
    "One task, one agent. After delegating, do not do that work here as well, and do not "
    "give the same task to a second agent while the first is running. Call it several "
    "times in one turn only for subtasks that own disjoint files or areas; sequence "
    "dependent steps (implement, then review, then fix) instead of sending identical "
    "briefs in parallel. When this call returns a task_id, collect its report with "
    "subagent_wait when needed or after the completion notice. A wait timeout leaves "
    "the child running. Avoid polling and wait for required reports before claiming "
    "the work is done. If you are a delegated child, collect your reports before your "
    "turn ends and closes your session.\n"
    "Its reply is a self-report, not a verified fact: for anything with an external "
    "effect, make it return a handle (path, URL, id) and check that yourself before "
    "telling the user it worked. Relay what it found in your own words; never paste its "
    "report. The result starts with status / reason / roundsUsed: reason 'budget' or "
    "'timeout' means the child stopped early, so the report is partial — take what is "
    "done and delegate only what is left, never the same task again."
)

LSP_DIAGNOSTICS = (
    "Ask the language server what is wrong with a file: type errors, undefined names, "
    "unused imports, each with a line and column. Use it after an edit whose "
    "Diagnostics block was empty because the server was still starting, or before you "
    "hand work back, rather than running the whole test suite to find a typo. Omit "
    "path for everything the servers have seen so far."
)

LSP_DEFINITION = (
    "Jump to where a symbol is defined, given a file and the zero-based line and "
    "character of a use of it. Use this rather than grepping for the name: it follows "
    "imports and re-exports, and it cannot be fooled by a comment or a string that "
    "happens to spell the same word."
)

LSP_REFERENCES = (
    "List every use of the symbol at a position, across the whole project. Run it "
    "before you rename anything, change a function's signature, or delete something "
    "you believe is dead. grep finds the spelling; this finds the symbol."
)

LSP_SYMBOLS = (
    "Outline one file: its classes, functions and methods, with the line each starts "
    "on. Use it to find your way around a long file before reading it, rather than "
    "pulling the whole thing into context."
)

LSP_WORKSPACE_SYMBOLS = (
    "Find a class, function or constant by name anywhere in the project when you do "
    "not know which file holds it. Reach for it before glob and grep when you are "
    "looking for a definition rather than for text."
)

ASK_USER = (
    "Ask the user a question and wait for the answer. Use it whenever the answer is a "
    "choice out of a closed set — a library, a strategy, a scope — instead of writing "
    "\"(a) … (b) … (c) …\" into the transcript and hoping they type a letter back: the "
    "client draws the options as a list the user moves through with the arrow keys. Give "
    "2-8 options, each with a label of a few words and one line saying what choosing it "
    "costs or buys; put the one you recommend first and mark it \"(추천)\" / "
    "\"(recommended)\". Put the reason the answer matters in the question itself. Leave "
    "options out for a genuinely open question. Set multiSelect when several answers can "
    "be true at once. A free-text \"Other\" row is added for you. Several related questions "
    "belong in one call: the client shows them as tabs the user can walk back through and "
    "change their mind in before confirming, and you get every answer at once. The tool "
    "blocks, so ask only what you cannot work out yourself — facts in the code you can; "
    "what the user wants (scope, priorities, which approach) you cannot — and read the "
    "result: a declined "
    "or timed-out question is not agreement. Don't use it to ask permission for a call "
    "whose description says it asks the user itself: that prompt is the question, and "
    "asking first makes the user answer twice. Ask only for what the request leaves open."
)

TOOL_SEARCH = (
    "Load the schema of a tool your tool list only names. The list ends with the "
    "deferred groups — browser, media, git, an MCP server — and their tools are "
    "callable only once you have their input schemas. Pass \"select:name,name\" when "
    "you know the names, or a few keywords (\"+browser click\") when you do not; at "
    "most five come back. What it returns stays in your tool list for the rest of "
    "the session, so search once per capability, not once per call."
)

SKILL_VIEW = (
    "Read one installed skill: its SKILL.md body plus the names of the reference, "
    "template and script files that ship with it. Call it the moment a skill in the "
    "index looks relevant — before you plan the work, not after — and follow what it "
    "says; the skill is how this kind of task is done here. Read a listed sibling file "
    "with read_file when the body points you at it. Viewing the same unchanged skill "
    "twice returns a one-line stub, because the body is already in this conversation; "
    "a body replaced by a [SKILL_PRUNED] marker is not, and must be viewed again."
)

MEMORY_WRITE = (
    "Save one fact to long-term memory so you still know it in later sessions — a user "
    "preference, a deploy target, a convention they had to explain once. Not for notes "
    "about the current task (use todos or the plan) and not for anything the repository "
    "already says. One fact per call, in the user's own words, with tags (e.g. "
    "profile:deploy_target) so search_memory finds it. scope: \"project\" = only this "
    "repository, \"global\" = every project. Pass scope ONLY when the user said which "
    "(\"프로젝트에 기억해\", \"이 레포에만\", \"remember globally\"); after a plain "
    "\"기억해\" / \"remember this\" leave it out: it is kept for this project at once, "
    "and if it may apply everywhere, say so in your answer and save it with scope "
    "\"global\" only when the user agrees."
)

MEMORY_SEARCH = (
    "Search long-term memory (facts saved with save_memory in this or earlier sessions) "
    "and return the matching notes, best first. Use it when the user refers to something "
    "they told you before and the recall block at the top of the prompt does not have "
    "it. Each hit is labelled [project] (this repository), [global] (every project) or "
    "[agent] (this agent's own memory); the label is not part of the fact. Cite a memory "
    "you rely on as [mem:<id>]."
)

SET_MODE = (
    "Ask the user to leave plan mode, and switch to what they pick. Call it the moment a "
    "plan is finished with mode=\"accept\" (or \"auto\" when nothing needs watching) instead "
    "of writing \"exit plan mode to start\" into your reply: the client draws a picker with "
    "the mode you asked for first, and the user answers with one keypress. If they choose a "
    "new mode it takes effect immediately, so keep going in the same turn and start "
    "implementing the plan. If they stay in plan mode, or answer nothing, leave the plan as "
    "your reply and change nothing. Never ask the user in prose to switch modes themselves."
)

QUEUE_COMMAND = (
    "Queue a slash command the user has just chosen, e.g. \"/ralph fix the flaky test\". "
    "It does not run inline: it starts as its own turn the moment this one ends, with its "
    "own history. Only queue what the user picked — never a command you decided on "
    "yourself — and say in your reply what you queued."
)

PLAN_SAVE = (
    "Save a finished plan or spec as the project's current plan "
    "(.snowpea/plans/current.md; the one it replaces is archived). /ralph, /team and "
    "/ultrawork run it when the user just says to go ahead, and its next step is shown "
    "to you every turn. Call it once with the final version, not with drafts."
)

PLAN_UPDATE_STEP = (
    "Mark a step of the current plan pending, in_progress, done or blocked, with a note "
    "(the check that passed, or the blocker). Mark done only after its verification passed."
)

LSP_HOVER = (
    "The type and documentation the language server has for the symbol at a position: "
    "signature, inferred type, docstring. Use it to confirm what a function actually "
    "takes before you call it, instead of inferring it from nearby call sites."
)

LSP_RENAME = (
    "Rename the symbol at a position everywhere it is used, through the language "
    "server, and write the result to disk. Prefer it over patch when the symbol graph "
    "matters; patch cannot tell a symbol from a string that spells it the same way. "
    "Read the list of changed files it returns. If the server declines, do the rename "
    "by hand with patch and lsp_references as the checklist."
)

__all__ = [
    "ASK_USER",
    "DELEGATE_TASK",
    "PATCH",
    "PLAN_SAVE",
    "PLAN_UPDATE_STEP",
    "GLOB",
    "GREP",
    "LSP_DEFINITION",
    "LSP_DIAGNOSTICS",
    "LSP_HOVER",
    "LSP_REFERENCES",
    "LSP_RENAME",
    "LSP_SYMBOLS",
    "LSP_WORKSPACE_SYMBOLS",
    "MEMORY_SEARCH",
    "MEMORY_WRITE",
    "QUEUE_COMMAND",
    "READ_FILE",
    "SET_MODE",
    "SHELL",
    "TOOL_SEARCH",
    "VIEW_IMAGE",
    "WRITE_FILE",
]
