"""``/search`` — choose the web-search engines from any surface.

The TUI, the desktop IDE and the web UI all run slash commands in core, so
this one command sets the order everywhere::

    /search                                  show the order in force
    /search primary exa_free                 the engine asked first
    /search secondary provider_model         asked when the primary fails
    /search secondary none                   no secondary
    /search model alibaba/deepseek-v4.1-flash-1214 secondary
                                             check the model's built-in web
                                             search, save it, take the slot
    /search test <query>                     one real search: who answered

It writes the global settings file, like ``snowpea search set|model``
(:mod:`snowpea_core.tools.search_config`).
"""

from __future__ import annotations

import shlex

from snowpea_core.commands.registry import Command, CommandContext
from snowpea_core.tools import search_config, web

USAGE = (
    "usage: /search [primary <id> | secondary <id|none> | "
    "model <provider>/<model> [primary|secondary] | test <query>]"
)

ARGS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["primary", "secondary", "model", "test"],
            "description": "Omit to show the engines in force.",
        },
        "value": {
            "type": "string",
            "description": (
                "An engine id for primary/secondary ('none' clears the secondary), "
                "<provider>/<model> for model, the query for test."
            ),
        },
    },
}


def _words(args: str) -> list[str]:
    try:
        return shlex.split(args or "")
    except ValueError:
        return (args or "").split()


def _save(ctx: CommandContext) -> None:
    settings = ctx.core.settings
    settings.set_section("search")
    settings.save(ctx.core.paths)
    ctx.core.mark_settings_saved()


async def cmd_search(ctx: CommandContext, args: str) -> None:
    words = _words(args)
    action = words[0].lower() if words else ""
    settings = ctx.core.settings

    if action in ("", "show", "list"):
        engines = ", ".join(search_config.engine_ids())
        await ctx.say("\n".join([*search_config.describe(settings), f"engines: {engines}", USAGE]))
        return

    if action in search_config.SLOTS:
        if len(words) != 2:
            await ctx.say(USAGE)
            return
        kwargs = {action: words[1]}
        error = search_config.set_order(settings, **kwargs)
        if error:
            await ctx.say(f"{error}\nengines: {', '.join(search_config.engine_ids())}")
            return
        _save(ctx)
        await ctx.say("\n".join(search_config.describe(settings)))
        return

    if action == "model":
        parts = search_config.split_target(words[1]) if len(words) >= 2 else None
        slot = words[2].lower() if len(words) >= 3 else None
        if parts is None or (slot is not None and slot not in search_config.SLOTS):
            await ctx.say(USAGE)
            return
        provider, model = parts
        await ctx.say(f"checking {provider}/{model}: one web search and one page read …")
        result = await search_config.probe_and_apply(settings, provider, model, slot=slot)
        _save(ctx)
        lines = [*search_config.describe_probe(result, slot), *search_config.describe(settings)]
        await ctx.say("\n".join(lines))
        return

    if action == "test":
        query = " ".join(words[1:]).strip()
        if not query:
            await ctx.say("usage: /search test <query>")
            return
        outcome = await web.search_chain(settings, query, 5)
        lines = [f"skipped {entry}" for entry in outcome.skipped]
        if not outcome.provider:
            lines.append("no engine could answer")
        else:
            via = f" (fallback from {outcome.fallback_from})" if outcome.fallback_from else ""
            lines.append(f"answered by {outcome.provider}{via}")
            lines.extend(f"  {hit.title}\n    {hit.url}" for hit in outcome.hits)
        await ctx.say("\n".join(lines))
        return

    await ctx.say(USAGE)


SEARCH_COMMAND = Command(
    name="search",
    summary=(
        "Show or choose the web-search engines: /search [primary <id> | secondary <id|none> | "
        "model <provider>/<model> [primary|secondary] | test <query>]."
    ),
    run=cmd_search,
    args_schema=ARGS_SCHEMA,
)

COMMANDS: tuple[Command, ...] = (SEARCH_COMMAND,)

__all__ = ["ARGS_SCHEMA", "COMMANDS", "SEARCH_COMMAND", "USAGE", "cmd_search"]
