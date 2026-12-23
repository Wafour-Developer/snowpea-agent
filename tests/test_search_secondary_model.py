"""Primary → secondary → built-in chain, and the ``provider_model`` engine.

No network: the provider model's Responses calls go through a stubbed
``model_search._responses`` and the direct page fetch through a stubbed
``web._fetch_page``.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from snowpea_core.cli import commands
from snowpea_core.config.paths import Paths
from snowpea_core.config.settings import SearchModelSettings, Settings
from snowpea_core.tools import search_providers, web
from snowpea_core.tools.registry import ToolResult
from snowpea_core.tools.search_providers import model_search
from snowpea_core.tools.search_providers.base import SearchHit, SearchProviderUnavailable

MODEL = "deepseek-v4.1-flash-1214"


def _settings(*, probed: bool = True, extract: bool = True) -> Settings:
    settings = Settings()
    settings.providers = {
        "alibaba": {"base_url": "https://maas.example/compatible-mode/v1", "api_key": "sk-test"}
    }
    settings.search.provider = "brave_free"  # needs a key this test never gives
    settings.search.secondary = model_search.PROVIDER_ID
    settings.search.model = SearchModelSettings(
        provider="alibaba", model=MODEL, search=probed, extract=extract
    )
    return settings


def _search_payload(rows: list[dict] | None = None, *, searched: bool = True) -> dict:
    rows = (
        rows
        if rows is not None
        else [{"title": "Snowpea", "url": "https://agent.snowpea.ai/", "snippet": "a coding agent"}]
    )
    output: list[dict] = []
    if searched:
        output.append(
            {
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "search",
                    "query": "q",
                    "sources": [
                        {"type": "url", "url": "https://agent.snowpea.ai/"},
                        {"type": "url", "url": "https://github.com/x/y"},
                    ],
                },
            }
        )
    output.append(
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(rows)}]}
    )
    return {"output": output, "usage": {"x_tools": {"web_search": {"count": 1 if searched else 0}}}}


def _extract_payload(text: str) -> dict:
    return {
        "output": [
            {"type": "web_extractor_call", "urls": ["u"], "goal": "g", "output": text},
            {"type": "message", "content": [{"type": "output_text", "text": "done"}]},
        ]
    }


@pytest.fixture
def calls(monkeypatch):
    seen: list[dict] = []
    replies: dict[str, list[dict]] = {"search": [], "extract": []}

    async def fake(target, body, timeout):
        assert target.base_url == "https://maas.example/compatible-mode/v1"
        assert target.api_key == "sk-test" and target.model == MODEL
        kinds = [tool["type"] for tool in body["tools"]]
        kind = "extract" if "web_extractor" in kinds else "search"
        seen.append({"kind": kind, **body})
        queue = replies[kind]
        if not queue:
            raise SearchProviderUnavailable("no stubbed reply")
        return queue.pop(0)

    monkeypatch.setattr(model_search, "_responses", fake)
    # The SSRF pre-check resolves DNS; these tests never touch the network.
    monkeypatch.setattr(web.http_util, "is_safe_url", lambda url: True)
    return SimpleNamespace(seen=seen, replies=replies)


def test_chain_order_is_primary_then_secondary_then_the_builtin_chain() -> None:
    ids = [p.meta.id for p in search_providers.chain("exa_free", model_search.PROVIDER_ID)]
    assert ids[:3] == ["exa_free", model_search.PROVIDER_ID, "ddgs"]
    assert len(ids) == len(set(ids))
    # No secondary, or the same id twice: unchanged from before.
    assert [p.meta.id for p in search_providers.chain("exa_free")][:2] == ["exa_free", "ddgs"]
    assert [p.meta.id for p in search_providers.chain("ddgs", "ddgs")].count("ddgs") == 1


def test_provider_model_is_registered_but_not_listed_in_the_setup_catalog() -> None:
    assert search_providers.get(model_search.PROVIDER_ID) is not None
    assert model_search.PROVIDER_ID not in [m.id for m in search_providers.metas()]


async def test_a_failing_primary_falls_back_to_the_provider_model(calls) -> None:
    calls.replies["search"].append(_search_payload())
    outcome = await web.search_chain(_settings(), "snowpea agent", 5)
    assert outcome.provider == model_search.PROVIDER_ID
    assert outcome.fallback_from == "brave_free"
    assert outcome.hits == [SearchHit("Snowpea", "https://agent.snowpea.ai/", "a coding agent")]
    body = calls.seen[0]
    assert body["input"] == "snowpea agent" and body["tools"] == [{"type": "web_search"}]
    assert body["max_tool_calls"] == 1


async def test_a_forced_provider_skips_the_secondary(calls, monkeypatch) -> None:
    async def ddgs_search(query, *, limit):
        return [SearchHit("d", "https://d.example/")]

    monkeypatch.setattr(search_providers.get("ddgs"), "search", ddgs_search)
    outcome = await web.search_chain(_settings(), "q", 5, forced="brave_free")
    assert outcome.provider == "ddgs"
    assert calls.seen == []


async def test_an_unprobed_model_is_skipped_with_its_reason(calls, monkeypatch) -> None:
    async def ddgs_search(query, *, limit):
        return [SearchHit("d", "https://d.example/")]

    monkeypatch.setattr(search_providers.get("ddgs"), "search", ddgs_search)
    settings = _settings(probed=False)
    settings.search.model.detail = "the model answered without calling its built-in web search"
    outcome = await web.search_chain(settings, "q", 5)
    assert outcome.provider == "ddgs"
    assert calls.seen == []
    reason = next(s for s in outcome.skipped if s.startswith(model_search.PROVIDER_ID))
    assert "did not pass the web search check" in reason and "without calling" in reason


async def test_a_missing_provider_or_key_is_the_reason(calls) -> None:
    settings = _settings()
    settings.providers = {"alibaba": {"base_url": "https://maas.example/v1"}}
    provider = search_providers.get(model_search.PROVIDER_ID)
    assert "has no API key" in web.unavailable_reason(provider, settings)
    settings.providers = {}
    assert "is not configured" in web.unavailable_reason(provider, settings)


def test_hits_fall_back_to_source_urls_and_accept_a_fenced_array() -> None:
    bare = _search_payload()
    bare["output"][-1]["content"][0]["text"] = "sorry, here is prose"
    assert [h.url for h in model_search.hits_from(bare, 5)] == [
        "https://agent.snowpea.ai/",
        "https://github.com/x/y",
    ]
    fenced = _search_payload()
    fenced["output"][-1]["content"][0]["text"] = (
        '```json\n[{"title": "T", "url": "https://t.example/", "snippet": "s"},'
        ' {"title": "bad", "url": "javascript:alert(1)"}]\n```'
    )
    assert model_search.hits_from(fenced, 5) == [SearchHit("T", "https://t.example/", "s")]


async def test_probe_records_search_and_extract(calls) -> None:
    calls.replies["search"].append(_search_payload())
    calls.replies["extract"].append(_extract_payload("Evidence in page: Python 3.15.3 Dec. 8"))
    result = await model_search.probe(_settings(probed=False), "alibaba", MODEL)
    assert (result.search, result.extract, result.detail) == (True, True, "")
    assert result.as_settings()["checkedAt"]


async def test_probe_fails_when_the_model_did_not_search(calls) -> None:
    calls.replies["search"].append(_search_payload(searched=False))
    result = await model_search.probe(_settings(probed=False), "alibaba", MODEL)
    assert result.search is False and "without calling" in result.detail
    assert [c["kind"] for c in calls.seen] == ["search"]


async def test_probe_keeps_search_when_extraction_cannot_read_pages(calls) -> None:
    calls.replies["search"].append(_search_payload())
    failed = "Evidence in page: The provided webpage content could not be accessed."
    calls.replies["extract"].extend([_extract_payload(failed), _extract_payload(failed)])
    result = await model_search.probe(_settings(probed=False), "alibaba", MODEL)
    assert result.search is True and result.extract is False
    assert "fetches pages directly" in result.detail


def _ctx(settings: Settings) -> SimpleNamespace:
    return SimpleNamespace(core=SimpleNamespace(settings=settings), session=None)


async def test_extract_uses_the_secondary_reader_only_after_a_direct_fetch_fails(
    calls, monkeypatch
) -> None:
    settings = _settings()
    settings.search.provider = "ddgs"
    fetched: list[str] = []

    async def fetch_fails(ctx, url):
        fetched.append(url)
        return ToolResult(ok=False, error="fetch failed: HTTP 403")

    monkeypatch.setattr(web, "_fetch_page", fetch_fails)
    calls.replies["extract"].append(_extract_payload("Evidence in page: the page text"))
    result = await web.web_extract(_ctx(settings), {"url": "https://example.com/a"})
    assert result.ok and "the page text" in result.output
    assert fetched == ["https://example.com/a"]
    assert [c["kind"] for c in calls.seen] == ["extract"]
    assert calls.seen[0]["tools"] == [{"type": "web_search"}, {"type": "web_extractor"}]


async def test_extract_does_not_bill_the_model_when_the_direct_fetch_works(
    calls, monkeypatch
) -> None:
    settings = _settings()
    settings.search.provider = "ddgs"

    async def fetch_ok(ctx, url):
        return ToolResult(ok=True, output="page", path=url)

    monkeypatch.setattr(web, "_fetch_page", fetch_ok)
    result = await web.web_extract(_ctx(settings), {"url": "https://example.com/a"})
    assert result.ok and result.output == "page"
    assert calls.seen == []


async def test_extract_tries_the_model_for_a_page_with_no_readable_text(calls, monkeypatch) -> None:
    settings = _settings()
    settings.search.provider = "ddgs"

    async def fetch_empty(ctx, url):
        return ToolResult(ok=True, output=f"{url} {web.NO_READABLE_TEXT}", path=url)

    monkeypatch.setattr(web, "_fetch_page", fetch_empty)
    calls.replies["extract"].append(_extract_payload("Evidence in page: rendered text"))
    result = await web.web_extract(_ctx(settings), {"url": "https://app.example/"})
    assert result.ok and "rendered text" in result.output


async def test_extract_is_not_used_when_the_probe_saw_no_page_text(calls, monkeypatch) -> None:
    settings = _settings(extract=False)
    settings.search.provider = "ddgs"

    async def fetch_fails(ctx, url):
        return ToolResult(ok=False, error="fetch failed: HTTP 403")

    monkeypatch.setattr(web, "_fetch_page", fetch_fails)
    result = await web.web_extract(_ctx(settings), {"url": "https://example.com/a"})
    assert not result.ok and result.error == "fetch failed: HTTP 403"
    assert calls.seen == []


async def test_cli_search_model_probes_saves_and_sets_the_slot(tmp_path, monkeypatch) -> None:
    paths = Paths.create(tmp_path)
    settings = Settings.load(paths)
    settings.providers = _settings().providers
    settings.search.provider = "exa_free"
    settings.save(paths)

    async def fake_probe(settings, provider, model, *, check_extract=True):
        assert (provider, model, check_extract) == ("alibaba", MODEL, True)
        return model_search.ProbeResult(
            provider,
            model,
            search=True,
            extract=False,
            detail="no page text",
            hits=5,
            checked_at="t",
        )

    monkeypatch.setattr(model_search, "probe", fake_probe)
    code = await commands.search_model(tmp_path, f"alibaba/{MODEL}", slot="secondary", as_json=True)
    assert code == commands.EXIT_OK
    saved = Settings.load(paths).search
    assert saved.provider == "exa_free"
    assert saved.secondary == model_search.PROVIDER_ID
    assert (saved.model.provider, saved.model.model, saved.model.search, saved.model.extract) == (
        "alibaba",
        MODEL,
        True,
        False,
    )


async def test_cli_search_model_does_not_take_a_slot_when_the_check_fails(
    tmp_path, monkeypatch
) -> None:
    paths = Paths.create(tmp_path)
    Settings.load(paths).save(paths)

    async def fake_probe(settings, provider, model, *, check_extract=True):
        return model_search.ProbeResult(provider, model, detail="nope", checked_at="t")

    monkeypatch.setattr(model_search, "probe", fake_probe)
    code = await commands.search_model(tmp_path, "alibaba/m", slot="primary", as_json=True)
    assert code == commands.EXIT_USAGE
    saved = Settings.load(paths).search
    assert saved.provider != model_search.PROVIDER_ID
    assert saved.model is not None and saved.model.search is False


async def test_cli_search_set_primary_and_clear_secondary(tmp_path) -> None:
    paths = Paths.create(tmp_path)
    Settings.load(paths).save(paths)
    assert (
        await commands.search_set(
            tmp_path, primary="exa_free", secondary="provider_model", as_json=True
        )
        == commands.EXIT_OK
    )
    saved = Settings.load(paths).search
    assert (saved.provider, saved.secondary) == ("exa_free", "provider_model")
    assert (
        await commands.search_set(tmp_path, primary=None, secondary="none", as_json=True)
        == commands.EXIT_OK
    )
    assert Settings.load(paths).search.secondary is None
    assert (
        await commands.search_set(tmp_path, primary="nope", secondary=None) == commands.EXIT_USAGE
    )


# -- /search (TUI, desktop IDE and web all run it in core) ---------------------


def _slash_ctx(tmp_path):
    paths = Paths.create(tmp_path)
    settings = Settings.load(paths)
    settings.providers = _settings().providers
    said: list[str] = []
    saved: list[bool] = []

    async def say(text):
        said.append(text)

    core = SimpleNamespace(
        settings=settings, paths=paths, mark_settings_saved=lambda: saved.append(True)
    )
    return SimpleNamespace(core=core, session=SimpleNamespace(id="s"), say=say), said, saved


async def test_slash_search_sets_primary_and_secondary_and_saves(tmp_path) -> None:
    from snowpea_core.commands.search_cmd import cmd_search

    ctx, said, saved = _slash_ctx(tmp_path)
    await cmd_search(ctx, "primary exa_free")
    await cmd_search(ctx, "secondary provider_model")
    on_disk = Settings.load(ctx.core.paths).search
    assert (on_disk.provider, on_disk.secondary) == ("exa_free", "provider_model")
    assert saved == [True, True]
    await cmd_search(ctx, "secondary none")
    assert Settings.load(ctx.core.paths).search.secondary is None
    await cmd_search(ctx, "primary nope")
    assert "unknown search provider: nope" in said[-1] and "provider_model" in said[-1]
    await cmd_search(ctx, "")
    assert "primary:   exa_free" in said[-1] and "usage: /search" in said[-1]


async def test_slash_search_model_probes_and_takes_the_slot(tmp_path, monkeypatch) -> None:
    from snowpea_core.commands.search_cmd import cmd_search

    async def fake_probe(settings, provider, model, *, check_extract=True):
        return model_search.ProbeResult(
            provider, model, search=True, extract=True, hits=5, checked_at="t"
        )

    monkeypatch.setattr(model_search, "probe", fake_probe)
    ctx, said, _saved = _slash_ctx(tmp_path)
    await cmd_search(ctx, f"model alibaba/{MODEL} secondary")
    saved = Settings.load(ctx.core.paths).search
    assert saved.secondary == model_search.PROVIDER_ID and saved.model.model == MODEL
    assert "web search ok" in said[-1] and "set as secondary" in said[-1]
    await cmd_search(ctx, "model alibaba-only")
    assert said[-1].startswith("usage: /search")


def test_slash_search_kind_and_what_it_persists() -> None:
    from snowpea_core.commands import kinds, persists

    assert kinds.command_kind("search", "") == kinds.INSTANT
    assert kinds.command_kind("search", "primary exa_free") == kinds.INSTANT
    assert kinds.command_kind("search", "model a/b") == kinds.TURN
    assert persists.persists("search", "").level == "session"
    assert persists.persists("search", "test q").level == "session"
    assert persists.persists("search", "secondary provider_model").level == "person"


# -- search.testModel (1.88.0, the IDE / web settings screen) -------------------


async def test_search_test_model_rpc_probes_and_saves_nothing(monkeypatch) -> None:
    from snowpea_core.server import protocol
    from snowpea_core.server.search_handlers import search_test_model_handler

    async def fake_probe(settings, provider, model, *, check_extract=True):
        assert (provider, model, check_extract) == ("alibaba", MODEL, False)
        return model_search.ProbeResult(
            provider,
            model,
            search=True,
            extract=False,
            hits=4,
            checked_at="2026-12-23T00:00:00+00:00",
        )

    monkeypatch.setattr(model_search, "probe", fake_probe)
    settings = _settings(probed=False)
    settings.search.secondary = None
    core = SimpleNamespace(settings=settings)
    params = protocol.SearchTestModelParams(provider=" alibaba ", model=MODEL, checkExtract=False)
    result = await search_test_model_handler(SimpleNamespace(), params, core)
    assert (result.search, result.extract, result.results, result.detail) == (True, False, 4, None)
    assert result.checkedAt == "2026-12-23T00:00:00+00:00"
    assert settings.search.secondary is None and settings.search.model.search is False
    assert "searchModel" in protocol.CAPABILITIES
    assert "search.testModel" in protocol.IMPLEMENTED_METHODS
