"""M90 WP7 (§7.4, §7.6, §9.1): the Playwright Chromium fallback of the snowpea browser.

* the action policy in Python (``action_policy``) against the shared vectors
  (``tests/fixtures/browser_action_vectors.json``; its ``label`` section is the
  browser's own ``plugin/policy/vectors.json`` copy);
* the gate core puts on ``browser_click/type/press`` when Chromium stands in for
  the snowpea browser: send asks (Jarvis's work: the person only), payment is
  denied, no typing into password / one-time-code / card fields;
* Jarvis's persistent Chromium profile, and the login-wall check.

The real-browser tests run core's own Playwright Chromium (as
``test_browser_vision`` does) against a local fixture server on 127.0.0.1, and
are skipped when Chromium is not downloaded.  Every test address and password
below is a Python literal; nothing runs through a shell.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import test_m90_agent_browser as base
from _support import Daemon
from test_m90_agent_browser import _ctx, _session

from snowpea_core import browser_agents
from snowpea_core.jarvis.ports import TASK_WORKER_SURFACE
from snowpea_core.permissions.approval_queue import Decision
from snowpea_core.tools import browser, browser_providers
from snowpea_core.tools.browser_providers import action_policy as ap
from snowpea_core.tools.browser_providers import snowpea, url_policy
from snowpea_core.tools.browser_providers.base import ActionRefused, BrowserNotInstalled, PageState
from snowpea_core.tools.browser_providers.local_chromium import LocalChromiumProvider

daemon = base.daemon

VECTORS = Path(__file__).parent / "fixtures" / "browser_action_vectors.json"


def _vectors() -> dict[str, Any]:
    return json.loads(VECTORS.read_text(encoding="utf-8"))


def _facts(row: Any, base_facts: dict[str, Any]) -> Any:
    if row is None:
        return None
    if row == "unknown":
        return ap.UNKNOWN
    return ap.ElementFacts.from_dict({**base_facts, **row})


# ---------------------------------------------------------------------------
# the shared vectors
# ---------------------------------------------------------------------------


def test_label_vectors() -> None:
    rows = _vectors()["label"]
    assert len(rows) >= 80
    wrong = [(r["label"], r["expect"], ap.classify_label(r["label"]))
             for r in rows if ap.classify_label(r["label"]) != r["expect"]]
    assert wrong == []
    # One vector file for both: the ``label`` rows are the browser's, verbatim
    # (checked when the snowpea-browser checkout is next to this one).
    source = _browser_vectors()
    if source is not None:
        assert rows == json.loads(source.read_text(encoding="utf-8"))["label"]


def test_activation_vectors() -> None:
    data = _vectors()
    wrong = []
    for row in data["activation"]:
        got = ap.classify_activation(_facts(row["facts"], data["base"])).cls
        if got != row["expect"]:
            wrong.append((row["facts"], row["expect"], got))
    assert wrong == []


def test_key_vectors() -> None:
    data = _vectors()
    wrong = []
    for row in data["key"]:
        got = ap.classify_key(_facts(row["facts"], data["base"]), ap.KeyInfo(**row["key"])).cls
        if got != row["expect"]:
            wrong.append((row["facts"], row["key"], row["expect"], got))
    assert wrong == []


def test_typing_vectors() -> None:
    data = _vectors()
    wrong = [(r["facts"], r["expect"]) for r in data["typing"]
             if ap.secret_field(_facts(r["facts"], data["base"])) != r["expect"]]
    assert wrong == []


def _browser_vectors() -> Path | None:
    env = os.environ.get("SNOWPEA_BROWSER_SRC")
    repo = Path(__file__).resolve().parents[1]
    for root in ([Path(env)] if env else []) + [repo.parent / "snowpea-browser",
                                                repo.parent.parent / "snowpea-browser"]:
        candidate = root / "plugin" / "policy" / "vectors.json"
        if candidate.is_file():
            return candidate
    return None


def test_judges() -> None:
    password = ap.ElementFacts(role="textbox", tag="input", input_type="password",
                               editable=True, origin="https://login.example")
    otp = ap.ElementFacts(role="textbox", tag="input", autocomplete="one-time-code",
                          editable=True)
    text = ap.ElementFacts(role="textbox", tag="input", input_type="text", name="Search",
                           editable=True, in_form=True, form_has_search=True)
    # Typing, whatever the tool: browser_type, a character, a paste, Backspace.
    assert ap.judge_type(password, submit=False).cls == "secret"
    assert ap.judge_type(otp, submit=False).secret == "otp"
    for key in ("a", "Shift+A", "Control+v", "Meta+v", "Backspace", "Delete", "1"):
        assert ap.judge_press(password, key).cls == "secret", key
    # Moving around a secret field is not typing; Enter is judged as a submit.
    for key in ("Tab", "Shift+Tab", "Escape", "ArrowLeft"):
        assert ap.judge_press(password, key).cls == "none", key
    in_form = ap.ElementFacts(role="textbox", tag="input", input_type="password", editable=True,
                              in_form=True, submitter_name="Sign in")
    assert ap.judge_press(in_form, "Enter").cls == "send"
    # An element the page could not identify: no typing into it (fail closed).
    assert ap.judge_press(ap.UNKNOWN, "a").cls == "secret"
    assert ap.judge_type(ap.UNKNOWN, submit=False).cls == "secret"
    # A search field: typing and Enter are fine.
    assert ap.judge_type(text, submit=True).cls == "none"
    assert ap.judge_press(text, "w").cls == "none"
    # Keys: ``Shift++`` is the plus key; Control+Enter sends.
    assert ap.key_parts("Shift++") == (["Shift"], "+")
    assert ap.key_info("Control+Enter") == ap.KeyInfo(enter=True, space=False, command=True)
    assert ap.key_info("w") is None


# ---------------------------------------------------------------------------
# the gate in tools/browser (a fake Chromium that reads given facts)
# ---------------------------------------------------------------------------


class GatedChromium:
    """A fake Chromium with the gate interface of ``LocalChromiumProvider``."""

    meta = base.FakeChromium.meta

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.facts: dict[str, Any] = {}
        self.focused: Any = None
        self.guards: dict[str, Any] = {}
        self.profiles: dict[str, Path] = {}
        self.walls: set[str] = set()
        self.wall: dict[str, Any] | None = None

    def available(self, settings: Any = None) -> bool:
        return True

    def set_guard(self, session_id: str, guard: Any) -> None:
        self.guards[session_id] = guard

    def use_profile(self, session_id: str, folder: Path) -> None:
        self.profiles[session_id] = folder

    def profile_of(self, session_id: str) -> Path | None:
        return self.profiles.get(session_id)

    def has_page(self, session_id: str) -> bool:
        return False

    def watch_login_walls(self, session_id: str) -> None:
        self.walls.add(session_id)

    def _state(self, session_id: str) -> PageState:
        wall = self.wall if session_id in self.walls else None
        return PageState(url="https://shop.example/cart", title="t", text="ok", login_wall=wall)

    async def navigate(self, session_id: str, url: str) -> PageState:
        self.calls.append(f"navigate {url}")
        return self._state(session_id)

    async def click(self, session_id: str, selector: str, *, gate: Any = None) -> PageState:
        if gate is not None:
            await gate("click", self.facts.get(selector), {})
        self.calls.append(f"click {selector}")
        return self._state(session_id)

    async def type_text(self, session_id: str, selector: str, text: str, *,
                        submit: bool = False, gate: Any = None) -> PageState:
        if gate is not None:
            await gate("type", self.facts.get(selector), {"submit": submit})
        self.calls.append(f"type {selector}")
        return self._state(session_id)

    async def press(self, session_id: str, key: str, *, hold_ms: int = 0,
                    gate: Any = None) -> PageState:
        if gate is not None:
            await gate("press", self.focused, {"key": key})
        self.calls.append(f"press {key}")
        return self._state(session_id)

    async def close_session(self, session_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


SHOP = {"origin": "https://shop.example", "url": "https://shop.example/cart",
        "inForm": False, "isSubmit": False, "hasClickListener": True, "editable": False,
        "multiline": False}
PAGE = {
    "#send": {**SHOP, "role": "button", "tag": "button", "name": "Send"},
    "#pay": {**SHOP, "role": "button", "tag": "button", "name": "Place order"},
    "#next": {**SHOP, "role": "link", "tag": "a", "name": "Next page"},
    "#pw": {**SHOP, "role": "textbox", "tag": "input", "inputType": "password",
            "name": "Password", "editable": True, "hasClickListener": False},
    "#card": {**SHOP, "role": "textbox", "tag": "input", "autocomplete": "cc-number",
              "name": "Card number", "editable": True, "hasClickListener": False},
}


class Asks:
    """Stands in for ``core.approvals.request``: records each ask, answers ``answer``."""

    def __init__(self, answer: str = "allow") -> None:
        self.answer = answer
        self.seen: list[dict[str, Any]] = []

    async def __call__(self, session: Any, tool: str, args: dict[str, Any],
                       **kwargs: Any) -> Decision:
        self.seen.append({"tool": tool, "args": args, **kwargs})
        return Decision(self.answer, "once", "user")


@pytest.fixture
def gated(monkeypatch: pytest.MonkeyPatch) -> GatedChromium:
    fake = GatedChromium()
    fake.facts = dict(PAGE)
    monkeypatch.setitem(browser_providers._REGISTRY, "local_chromium", fake)
    return fake


def _asks(daemon: Daemon, monkeypatch: pytest.MonkeyPatch, answer: str = "allow") -> Asks:
    asks = Asks(answer)
    monkeypatch.setattr(daemon.core.approvals, "request", asks)
    return asks


async def _jarvis_worker(daemon: Daemon, tmp_path: Path) -> Any:
    daemon.core.settings.jarvis.browser.provider = "chromium"
    return await _session(daemon, tmp_path, origin_surface=TASK_WORKER_SURFACE)


async def test_jarvis_send_asks_the_person_and_a_decline_stops_it(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = await _jarvis_worker(daemon, tmp_path)
    worker.mode = "auto"  # the mode never answers a send of Jarvis's work (Q8)
    asks = _asks(daemon, monkeypatch)
    ok = await browser.browser_click(_ctx(daemon, worker), {"selector": "#send"})
    assert ok.ok, ok.error
    assert gated.calls == ["click #send"]
    [ask] = asks.seen
    assert ask["person_only"] is True and ask["cacheable"] is False
    assert ask["tool"] == "browser_click" and ask["tags"] == ("send",)
    assert ask["site"] == "https://shop.example" and 'button "Send"' in ask["args"]["action"]

    asks.answer = "deny"
    no = await browser.browser_click(_ctx(daemon, worker, "c2"), {"selector": "#send"})
    assert not no.ok and "SensitiveActionDenied" in (no.error or "")
    assert (no.meta or {}).get("code") == "send_denied"
    assert gated.calls == ["click #send"]


async def test_jarvis_payment_is_denied_without_asking(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = await _jarvis_worker(daemon, tmp_path)
    asks = _asks(daemon, monkeypatch)
    result = await browser.browser_click(_ctx(daemon, worker), {"selector": "#pay"})
    assert not result.ok and (result.meta or {}).get("code") == "payment_denied"
    card = await browser.browser_type(_ctx(daemon, worker, "c2"),
                                      {"selector": "#card", "text": "4242424242424242"})
    assert not card.ok and (card.meta or {}).get("code") == "payment_denied"
    assert asks.seen == [] and gated.calls == []


async def test_jarvis_never_types_into_a_password_field(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = await _jarvis_worker(daemon, tmp_path)
    asks = _asks(daemon, monkeypatch)
    typed = await browser.browser_type(_ctx(daemon, worker),
                                       {"selector": "#pw", "text": "hunter2-sentinel"})
    assert not typed.ok and "LoginHandoffNeeded" in (typed.error or "")
    assert (typed.meta or {})["loginWall"] == {"origin": "https://shop.example", "tabId": None,
                                                "kind": "password"}
    assert "hunter2-sentinel" not in json.dumps([typed.error, typed.meta])
    gated.focused = PAGE["#pw"]
    pressed = await browser.browser_press(_ctx(daemon, worker, "c2"), {"key": "h"})
    assert not pressed.ok and (pressed.meta or {}).get("code") == "login_handoff_needed"
    tab = await browser.browser_press(_ctx(daemon, worker, "c3"), {"key": "Tab"})
    assert tab.ok
    assert asks.seen == [] and gated.calls == ["press Tab"]


async def test_jarvis_on_chromium_is_no_longer_read_only(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP6 review #1 kept Jarvis's work on Chromium read only until this policy."""
    worker = await _jarvis_worker(daemon, tmp_path)
    asks = _asks(daemon, monkeypatch)
    link = await browser.browser_click(_ctx(daemon, worker), {"selector": "#next"})
    typed = await browser.browser_type(_ctx(daemon, worker, "c2"),
                                       {"selector": "#q", "text": "weather"})
    gated.focused = {**SHOP, "role": "searchbox", "tag": "input", "inputType": "search",
                     "name": "Search", "editable": True}
    enter = await browser.browser_press(_ctx(daemon, worker, "c3"), {"key": "Enter"})
    assert link.ok and typed.ok and enter.ok, (link.error, typed.error, enter.error)
    assert asks.seen == []
    assert gated.calls == ["click #next", "type #q", "press Enter"]


async def test_jarvis_uses_its_own_persistent_chromium_profile(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = await _jarvis_worker(daemon, tmp_path)
    project = await _session(daemon, tmp_path)
    for session in (worker, project):
        result = await browser.browser_navigate(_ctx(daemon, session), {"url": "https://a.test"})
        assert result.ok, result.error
        if session is worker:  # the person's choice, said as such (not "not offered yet")
            assert (result.meta or {}).get("notice") == snowpea.NOTICE_JARVIS_CHROMIUM
    folder = Path(daemon.core.paths.home) / "jarvis" / "browser" / "chromium-profile"
    assert gated.profiles == {worker.id: folder}
    assert folder == browser_agents.chromium_profile_dir(daemon.core.paths.home)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    # Both are checked for login walls; only Jarvis's has the persistent profile.
    assert gated.walls == {worker.id, project.id}


async def test_a_linked_profile_folder_is_refused(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium
) -> None:
    home = Path(daemon.core.paths.home)
    (home / "jarvis" / "browser").mkdir(parents=True, exist_ok=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / "jarvis" / "browser" / "chromium-profile").symlink_to(elsewhere)
    worker = await _jarvis_worker(daemon, tmp_path)
    result = await browser.browser_navigate(_ctx(daemon, worker), {"url": "https://a.test"})
    assert not result.ok and "profile" in (result.error or "")
    assert gated.calls == [] and gated.profiles == {}


async def test_a_project_session_asks_by_its_own_routing(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.8.4: approvals follow the session's normal routing; payment is denied."""
    session = await _session(daemon, tmp_path)
    asks = _asks(daemon, monkeypatch)
    session.mode = "accept"
    asked = await browser.browser_click(_ctx(daemon, session), {"selector": "#send"})
    assert asked.ok
    [ask] = asks.seen
    assert not ask.get("person_only")
    assert ask["scope_hint"] == "site" and ask["tags"] == ("send",)

    session.mode = "auto"
    unasked = await browser.browser_click(_ctx(daemon, session, "c2"), {"selector": "#send"})
    assert unasked.ok and len(asks.seen) == 1

    session.mode = "plan"
    refused = await browser.browser_click(_ctx(daemon, session, "c3"), {"selector": "#send"})
    assert not refused.ok and (refused.meta or {}).get("code") == "send_denied"

    session.mode = "auto"
    pay = await browser.browser_click(_ctx(daemon, session, "c4"), {"selector": "#pay"})
    assert not pay.ok and (pay.meta or {}).get("code") == "payment_denied"
    assert gated.calls == ["click #send", "click #send"]


async def test_a_login_wall_reaches_the_result(
    daemon: Daemon, tmp_path: Path, gated: GatedChromium
) -> None:
    worker = await _jarvis_worker(daemon, tmp_path)
    gated.wall = {"origin": "https://login.example", "tabId": None, "kind": "password"}
    result = await browser.browser_navigate(_ctx(daemon, worker), {"url": "https://a.test"})
    assert result.ok
    assert (result.meta or {})["loginWall"] == gated.wall
    assert "[login wall]" in result.output


# ---------------------------------------------------------------------------
# real Playwright Chromium (skipped when it is not downloaded)
# ---------------------------------------------------------------------------

FORM_PAGE = """<!doctype html><html><head><title>fixture</title></head><body>
<form id="f" method="post" action="/done">
  <label for="user">Email</label><input id="user" name="user" autocomplete="username">
  <label for="pw">Password</label><input id="pw" name="pw" type="password">
  <button id="send" type="submit"><span id="inner">Send</span></button>
</form>
<button id="pay" onclick="document.title='paid'">Place order</button>
<button id="icon" onclick="document.title='icon'"></button>
<a id="next" href="/two">Next page</a>
<input id="q" type="search" aria-label="Search">
<iframe id="frame" src="/frame"></iframe>
</body></html>"""

FRAME_PAGE = """<!doctype html><html><body>
<input id="code" autocomplete="one-time-code" aria-label="Code">
</body></html>"""

PLAIN_PAGE = "<!doctype html><html><head><title>two</title></head><body>no form</body></html>"


class _Fixture(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        if self.path == "/set":
            body, extra = PLAIN_PAGE, [("Set-Cookie", "kept=yes; Max-Age=3600; Path=/")]
        elif self.path == "/frame":
            body, extra = FRAME_PAGE, []
        elif self.path == "/two":
            body, extra = PLAIN_PAGE, []
        elif self.path == "/cookie":
            body, extra = f"<html><body>{self.headers.get('Cookie') or 'none'}</body></html>", []
        else:
            body, extra = FORM_PAGE, []
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:
        return None


@pytest.fixture
def fixture_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _real_browser() -> None:
    if os.environ.get("SNOWPEA_SKIP_BROWSER_TESTS") == "1":
        pytest.skip("SNOWPEA_SKIP_BROWSER_TESTS=1")
    pytest.importorskip("playwright.async_api")


class Recorder:
    """A gate that records what it was shown and answers like the policy would."""

    def __init__(self, asked: bool = False, then: Any = None) -> None:
        self.seen: list[tuple[str, Any, dict[str, Any]]] = []
        self.asked = asked
        self.then = then

    async def __call__(self, kind: str, facts: Any, detail: dict[str, Any]) -> bool:
        self.seen.append((kind, facts, detail))
        if self.then is not None:
            await self.then()
        return self.asked


async def _open(provider: LocalChromiumProvider, sid: str, url: str) -> PageState:
    try:
        return await provider.navigate(sid, url)
    except BrowserNotInstalled:
        pytest.skip("run `uv run playwright install chromium` first")


@pytest.mark.timeout(120)
async def test_real_persistent_profile_keeps_a_cookie_across_launches(
    tmp_path: Path, fixture_server: str
) -> None:
    _real_browser()
    folder = tmp_path / "chromium-profile"
    folder.mkdir(mode=0o700)
    for _launch in range(2):
        provider = LocalChromiumProvider()
        try:
            for sid in ("w1", "w2"):  # two Jarvis workers share the one context
                provider.use_profile(sid, folder)
                provider.set_guard(sid, lambda url: None)  # test-only: the fixture server
            if _launch == 0:
                await _open(provider, "w1", f"{fixture_server}/set")
            state = await _open(provider, "w2", f"{fixture_server}/cookie")
            assert "kept=yes" in state.text
            await provider.close_session("w1")
            # The context outlives one session's page; the other still browses.
            again = await provider.snapshot("w2")
            assert "kept=yes" in again.text
        finally:
            await provider.close()
    # A throwaway context (no profile) never sees it.
    plain = LocalChromiumProvider()
    try:
        state = await _open(plain, "p1", f"{fixture_server}/cookie")
        assert "kept=yes" not in state.text
    finally:
        await plain.close()


@pytest.mark.timeout(120)
async def test_real_persistent_profile_refuses_without_a_policy(
    tmp_path: Path, fixture_server: str
) -> None:
    """A request no session's policy covers is not made (fail closed)."""
    _real_browser()
    provider = LocalChromiumProvider()
    try:
        provider.use_profile("w1", tmp_path / "p")
        try:
            await provider.navigate("w1", f"{fixture_server}/cookie")
        except BrowserNotInstalled:
            pytest.skip("run `uv run playwright install chromium` first")
        except Exception as exc:  # noqa: BLE001 - playwright's Error
            assert "ERR_BLOCKED_BY_CLIENT" in str(exc)
        else:
            raise AssertionError("the navigation should have been blocked")
    finally:
        await provider.close()


@pytest.mark.timeout(120)
async def test_real_facts_focus_and_login_wall(tmp_path: Path, fixture_server: str) -> None:
    _real_browser()
    provider = LocalChromiumProvider()
    try:
        provider.watch_login_walls("s1")
        state = await _open(provider, "s1", fixture_server)
        assert state.login_wall == {"origin": fixture_server, "tabId": None, "kind": "password"}

        gate = Recorder()
        # "#inner" is a span inside the submit button: the button is the element.
        for selector in ("#inner", "#pay", "#icon", "#next"):
            await _open(provider, "s1", fixture_server)  # a click may leave the page
            await provider.click("s1", selector, gate=gate)
        clicks = [ap.facts_of(facts) for _kind, facts, _detail in gate.seen]
        send, pay, icon, link = clicks
        assert isinstance(send, ap.ElementFacts) and send.name == "Send" and send.is_submit
        assert ap.classify_activation(send).cls == "send"
        assert ap.classify_activation(pay).cls == "pay"
        assert ap.classify_activation(icon).cls == "send"  # unnamed with a click handler
        assert ap.classify_activation(link).cls == "none" and link.role == "link"

        back = await _open(provider, "s1", fixture_server)
        assert back.login_wall is not None
        gate = Recorder()
        await provider.type_text("s1", "label[for=pw]", "x", gate=gate)  # a label: its field
        await provider.type_text("s1", "#user", "ab@example.test", submit=False, gate=gate)
        pw, user = (ap.facts_of(f) for _k, f, _d in gate.seen)
        assert ap.secret_field(pw) == "password" and ap.secret_field(user) is None
        assert ap.judge_type(user, submit=True).cls == "send"  # Enter submits via "Send"

        focus = Recorder()
        await provider.press("s1", "Tab", gate=focus)
        # Focus inside a cross-origin-free child frame is found in that frame.
        page = await provider._page("s1")
        await page.frame_locator("#frame").locator("#code").focus()
        await provider.press("s1", "Tab", gate=focus)
        await page.locator("#q").focus()
        await provider.press("s1", "Enter", gate=focus)
        frame_code, search = (ap.facts_of(f) for _k, f, _d in focus.seen[1:])
        assert ap.secret_field(frame_code) == "otp"
        assert ap.judge_press(frame_code, "1").cls == "secret"
        assert ap.judge_press(search, "Enter").cls == "none"
    finally:
        await provider.close()


@pytest.mark.timeout(120)
async def test_real_a_control_changed_while_asked_is_not_clicked(
    tmp_path: Path, fixture_server: str
) -> None:
    _real_browser()
    provider = LocalChromiumProvider()
    try:
        await _open(provider, "s1", fixture_server)
        page = await provider._page("s1")

        async def relabel() -> None:
            await page.evaluate("document.getElementById('pay').textContent = 'Continue'")

        with pytest.raises(ActionRefused) as info:
            await provider.click("s1", "#pay", gate=Recorder(asked=True, then=relabel))
        assert info.value.code == "control_changed"
        assert await page.title() == "fixture"
    finally:
        await provider.close()


@pytest.mark.timeout(120)
async def test_real_jarvis_worker_end_to_end(
    daemon: Daemon, tmp_path: Path, fixture_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the tools: Jarvis's worker on real Chromium (the fixture server let
    through the url policy for this test only)."""
    _real_browser()
    real_refusal = url_policy.agent_refusal

    def allow_fixture(url: str, *args: Any) -> str | None:
        return None if url.startswith(fixture_server) else real_refusal(url, *args)

    monkeypatch.setattr(url_policy, "agent_refusal", allow_fixture)
    provider = LocalChromiumProvider()
    monkeypatch.setitem(browser_providers._REGISTRY, "local_chromium", provider)
    asks = _asks(daemon, monkeypatch, answer="deny")
    worker = await _jarvis_worker(daemon, tmp_path)
    try:
        opened = await browser.browser_navigate(_ctx(daemon, worker), {"url": fixture_server})
        if not opened.ok and "chromium is not downloaded" in (opened.error or ""):
            pytest.skip("run `uv run playwright install chromium` first")
        assert opened.ok, opened.error
        assert (opened.meta or {}).get("loginWall", {}).get("kind") == "password"
        folder = browser_agents.chromium_profile_dir(daemon.core.paths.home)
        assert provider.profile_of(worker.id) == folder

        typed = await browser.browser_type(_ctx(daemon, worker, "c2"),
                                           {"selector": "#pw", "text": "hunter2-sentinel"})
        assert not typed.ok and (typed.meta or {}).get("code") == "login_handoff_needed"
        page = await provider._page(worker.id)
        assert await page.input_value("#pw") == ""

        sent = await browser.browser_click(_ctx(daemon, worker, "c3"), {"selector": "#send"})
        assert not sent.ok and "SensitiveActionDenied" in (sent.error or "")
        [ask] = asks.seen
        assert ask["person_only"] is True and 'button "Send"' in ask["args"]["action"]
        paid = await browser.browser_click(_ctx(daemon, worker, "c4"), {"selector": "#pay"})
        assert not paid.ok and (paid.meta or {}).get("code") == "payment_denied"
        assert await page.title() == "fixture" and page.url.rstrip("/") == fixture_server
        assert len(asks.seen) == 1

        moved = await browser.browser_click(_ctx(daemon, worker, "c5"), {"selector": "#next"})
        assert moved.ok and "no form" in moved.output
        assert "loginWall" not in (moved.meta or {})
    finally:
        await provider.close()
