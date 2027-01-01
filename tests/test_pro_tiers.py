"""Free and Pro (December 2026): our coding model in the agent, the normal models behind it, and Pro
as an admin's gift. No network: the account server is a stand-in. The limits themselves live in
supabase/tiers.sql and are tested against a real Postgres when that file changes."""

from __future__ import annotations

import json
import urllib.error
from io import BytesIO
from types import SimpleNamespace

import pytest

from jarvis import account, agent, coder25, config, modes
from tests.test_account import FakeSupabase, device, sign_up  # noqa: F401
from tests.test_gui import _display_available, app  # noqa: F401

PLAN = json.dumps({"goal": "Make a page", "steps": [{"action": "write", "target": "index.html"}], "risk": ""})


class FakeAccount:
    def __init__(self, answer=None, error=None, allowed=True):
        self.answer, self.error, self.beta25_allowed, self.sent = answer, error, allowed, []
        self.signed_in, self.state = True, {"user_id": "u1"}

    def ask_coder(self, prompt, kind):
        self.sent.append(prompt)
        self.kind = kind
        if self.error:
            raise self.error
        return self.answer


def refused(code, **more):
    return account.ServerRefused("no (503)", {"error": code, **more})


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    config.load_config()             # first, or the developer's own .env is read after the lines below
    coder25.reset()
    monkeypatch.delenv("LLMSRELAY_API_KEY", raising=False)
    monkeypatch.delenv(modes.AGENT_ENV, raising=False)
    monkeypatch.delenv(coder25.SETTING, raising=False)
    yield
    coder25.reset()


def use(monkeypatch, fake):
    monkeypatch.setattr(account, "Account", lambda *a, **k: fake)
    return fake


def make_agent(calls):
    def ask_once(prompt, **k):
        calls.append(prompt)
        return PLAN

    brain = SimpleNamespace(ask_once=ask_once, last_answered=lambda: "Groq · gpt-oss-120b", mode=modes.MID)
    return agent.Agent(SimpleNamespace(brain=brain, addons=SimpleNamespace(loaded=[])))


# --- which model does the work --------------------------------------------------------------------

def test_our_model_does_the_work_and_is_named(base, monkeypatch):
    use(monkeypatch, FakeAccount({"reply": PLAN, "model": "Qwen2.5 Coder on Cloudflare", "remaining": 19000, "limit": 20000}))
    normal = []
    a = make_agent(normal)
    assert a._ask("Task: make a page") == PLAN
    assert a.models_used == ["Qwen2.5 Coder on Cloudflare"] and normal == [] and a.fallback_note == ""


@pytest.mark.parametrize("error, words", [
    (refused("out_of_gpu"), "free GPU time is used up"), (refused("limit", limit=20000, remaining=0,
     resets_at="2099-01-01T00:00:00Z"), "allowance is used up"), (refused("not_ready"), "isn't switched on yet"),
    (refused("cut_off"), "too long"), (refused("something new"), "couldn't be reached"),
    (account.ServerDown("down"), "couldn't be reached"), (ValueError("odd answer"), "couldn't be reached")])
def test_the_normal_models_carry_on_and_the_report_says_why(base, monkeypatch, error, words):
    use(monkeypatch, FakeAccount(error=error))
    normal = []
    a = make_agent(normal)
    assert a._ask("Task: make a page") == PLAN
    assert len(normal) == 1 and a.models_used == ["Groq · gpt-oss-120b"] and words in a.fallback_note


def test_an_answer_that_cant_be_used_goes_to_the_normal_models(base, monkeypatch):
    use(monkeypatch, FakeAccount({"reply": "Sure! I would start with a page.", "model": "Qwen2.5 Coder on Cloudflare"}))
    normal = []
    a = make_agent(normal)
    assert a._ask("Task: make a page", kind="plan", check=agent.parse_plan) == PLAN
    assert a.models_used == ["Groq · gpt-oss-120b"] and "couldn't be used" in a.fallback_note


def test_a_whole_job_runs_on_our_model(base, monkeypatch, tmp_path):
    """Plan and file through /agent's own path, with a real project folder."""
    from jarvis.assistant import Jarvis
    from jarvis import security

    fake = use(monkeypatch, FakeAccount())
    kinds = []

    def answer(prompt, kind):
        kinds.append(kind)
        return {"model": "Qwen2.5 Coder on Cloudflare",
                "reply": PLAN if kind == "plan" else "```index.html\n<h1>Hi</h1>\n```"}

    fake.ask_coder = answer
    monkeypatch.setattr(security.permissions, "ask", lambda *a, **k: True)
    jarvis = Jarvis()
    folder = tmp_path / "site"
    folder.mkdir()
    jarvis._project_addon().root = folder
    a = agent.Agent(jarvis)
    a.make_plan("make a page")
    report = a.run()
    assert (folder / "index.html").read_text(encoding="utf-8").strip() == "<h1>Hi</h1>"
    assert kinds == ["plan", "file"] and "Model: Qwen2.5 Coder on Cloudflare" in report


def test_after_a_refusal_our_model_is_left_alone_for_a_while(base, monkeypatch):
    fake = use(monkeypatch, FakeAccount(error=refused("out_of_gpu")))
    assert coder25.ask("one")[0] is None and coder25.ask("two")[2] == "today's free GPU time is used up"
    assert fake.sent == ["one"]
    fake.state = {"user_id": "someone-else"}                 # another account starts fresh
    coder25.ask("three")
    assert fake.sent == ["one", "three"]


def test_one_file_that_is_too_long_doesnt_stop_the_next(base, monkeypatch):
    fake = use(monkeypatch, FakeAccount(error=refused("cut_off")))
    coder25.ask("big file")
    fake.error, fake.answer = None, {"reply": "ok", "model": "JARVIS 2.5 Coder"}
    assert coder25.ask("small file") == ("ok", "JARVIS 2.5 Coder", "")
    assert coder25.ask("x" * (coder25.MAX_PROMPT + 1))[0] is None and len(fake.sent) == 2      # never sent


def test_an_empty_answer_is_not_an_answer(base, monkeypatch):
    use(monkeypatch, FakeAccount({"reply": "  "}))
    assert coder25.ask("hi")[0] is None


@pytest.mark.parametrize("setting, key, allowed, expected", [
    ("", "", True, True), ("", "", False, False),            # signed out or sharing off: as before
    ("", "their-own-key", True, False),                       # they set up the usual agent model themselves
    ("jarvis", "their-own-key", True, True), ("mode", "", True, False), ("groq:some-model", "", True, False)])
def test_a_users_own_choice_of_agent_model_wins(base, monkeypatch, setting, key, allowed, expected):
    use(monkeypatch, FakeAccount(allowed=allowed))
    monkeypatch.setenv(modes.AGENT_ENV, setting)
    monkeypatch.setenv("LLMSRELAY_API_KEY", key)
    assert coder25.wanted() is expected


def test_agent_teams_keep_their_own_lead(base, monkeypatch):
    from jarvis import teams

    fake = use(monkeypatch, FakeAccount({"reply": PLAN}))
    monkeypatch.setattr(teams, "enabled", lambda: True)
    make_agent([])._ask("Task: x")
    assert fake.sent == []


@pytest.mark.parametrize("button, allowed, expected", [("on", True, True), ("off", True, False), ("on", False, False)])
def test_the_engine_button_wins_over_the_other_settings(base, monkeypatch, button, allowed, expected):
    use(monkeypatch, FakeAccount(allowed=allowed))
    monkeypatch.setenv(coder25.SETTING, button)
    monkeypatch.setenv("LLMSRELAY_API_KEY", "their-own-key" if button == "on" else "")
    monkeypatch.setenv(modes.AGENT_ENV, "groq:some-model" if button == "on" else "jarvis")
    assert coder25.wanted() is expected


def test_the_button_also_leads_an_agent_team(base, monkeypatch):
    from jarvis import teams

    fake = use(monkeypatch, FakeAccount({"reply": PLAN, "model": "JARVIS 2.5 Coder"}))
    monkeypatch.setattr(teams, "enabled", lambda: True)
    monkeypatch.setenv(coder25.SETTING, "on")
    a = make_agent([])
    a._ask("Task: x")
    assert fake.sent and a.models_used == ["JARVIS 2.5 Coder"]


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_engine_button_on_the_coding_page(app, monkeypatch):
    import ui.settings

    fake = use(monkeypatch, FakeAccount(allowed=False))
    saved = []
    monkeypatch.setattr(ui.settings, "write_env", saved.append)
    monkeypatch.setenv(coder25.SETTING, "")
    monkeypatch.setenv("JARVIS_ADVANCED", "off")
    app._show_tab("code")
    page = app.pages["code"]
    page.run = lambda work, done=None, error=None: done(work())
    assert page.engine_btn.cget("text").endswith("Off")
    page.engine_btn.invoke()
    assert saved == [] and "Sign in" in page.log.get("1.0", "end")
    fake.beta25_allowed = True
    fake.coder_status = lambda: {"tier": "free", "model": "Qwen2.5 Coder on Cloudflare", "ready": False, "sharing": True}
    page.on_show()
    assert page.engine_btn.cget("text").endswith("On")               # automatic: an account and no model of their own
    page.engine_btn.invoke()
    assert saved == [{coder25.SETTING: "off"}] and page.engine_btn.cget("text").endswith("Off")
    page.engine_btn.invoke()
    assert saved[-1] == {coder25.SETTING: "on"} and page.engine_btn.cget("text").endswith("On")
    assert "coming soon" in page.log.get("1.0", "end")


@pytest.mark.skipif(not _display_available(), reason="no display")
@pytest.mark.parametrize("tier, shown", [("pro", True), ("free", False)])
def test_pro_shows_next_to_a_pro_account_only(app, monkeypatch, tier, shown):
    from ui.adminui import AdminWindow
    from ui.app import COLORS

    monkeypatch.setattr(AdminWindow, "load", lambda self: None)
    window = AdminWindow(app, COLORS, None)
    user = {"email": "Ada@example.com", "hours": 1, "continent": "Europe", "last_day": "2026-12-25"}
    gifts = [{"email": "ada@example.com", "expires_at": None if shown else "2026-12-20T00:00:00Z", "active": shown}]
    window.show({"usage": {"users": [user]}, "downloads": [], "pro": gifts})
    # in the gift list and the users list; each label is read twice (the widget and the Tk label inside it)
    assert _texts(window.body).count("PRO") == (4 if shown else 0)
    window.destroy()


def test_private_keys_in_files_leave_masked_and_come_back(base, monkeypatch):
    secret = "sk-proj-" + "A1b2C3d4" * 5
    fake = use(monkeypatch, FakeAccount())
    fake.ask_coder = lambda prompt, kind: fake.sent.append(prompt) or {"reply": prompt.split("KEY = ")[1]}
    reply, _model, _why = coder25.ask(f'--- config.py ---\nKEY = "{secret}"')
    assert secret not in fake.sent[0] and secret in reply


# --- the account client -----------------------------------------------------------------------------

def test_a_refusal_keeps_the_servers_code_and_numbers(monkeypatch):
    from jarvis import net

    body = json.dumps({"error": "limit", "remaining": 0, "limit": 20000, "message": "You've used today's allowance."})

    def fail(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "x", {}, BytesIO(body.encode()))

    monkeypatch.setattr(net, "urlopen", fail)
    with pytest.raises(account.ServerRefused) as caught:
        account.Supabase("https://example.test", "k").coder({"prompt": "x"})
    assert caught.value.error == "limit" and caught.value.body["limit"] == 20000
    assert str(caught.value) == "You've used today's allowance. (429)"


def test_a_slow_coder_never_switches_the_accounts_server(device, monkeypatch):
    server = FakeSupabase()
    acct, _ = sign_up(server, device)

    def down(body, timeout):
        raise account.ServerDown("timed out")

    server.coder = down
    monkeypatch.setattr(acct, "switch_server", lambda: pytest.fail("must not switch"))
    with pytest.raises(account.ServerDown):
        acct.ask_coder("x")


# --- what the account window says -------------------------------------------------------------------

def test_the_plan_in_words():
    base = {"model": "Qwen2.5 Coder on Cloudflare", "ready": True, "sharing": True, "limit": 20000, "remaining": 12500}
    free = coder25.plan_text({**base, "tier": "free", "chat_limit": 4, "boost_until": "2027-01-15T21:00:00+00:00"})
    assert free.startswith("Plan: Free · double usage until 15 January") and "4 questions" in free
    assert "12,500 of 20,000 tokens left today" in free
    pro = coder25.plan_text({**base, "tier": "pro", "chat_limit": 10, "model": "JARVIS 2.5 Coder", "pro_until": None})
    assert pro.startswith("Plan: Pro, a gift\n") and "10 questions" in pro
    assert "Deep Dive: 2 a day" in pro and "Deep Dive" not in free
    assert "coming soon" in coder25.plan_text({**base, "tier": "free", "ready": False})
    assert "turn on usage sharing" in coder25.plan_text({**base, "tier": "free", "sharing": False})
    assert coder25.plan_text({}) == ""


def test_the_mode_picker_shows_this_accounts_limit():
    from jarvis import beta25

    beta25.LAST.clear()
    try:
        beta25._remember({"remaining": 7, "limit": 10, "resets_at": "2099-01-01T12:00:00Z"})
        assert "7 of 10 left" in beta25.status_line()
    finally:
        beta25.LAST.clear()


# --- the admin dashboard ----------------------------------------------------------------------------

def _texts(widget):
    out = []
    for child in widget.winfo_children():
        out += _texts(child)
        try:
            out.append(str(child.cget("text")))
        except Exception:
            pass
    return out


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_admin_can_gift_pro_and_take_it_back(app, monkeypatch):
    import threading
    from tkinter import messagebox

    from ui import adminui
    from ui.app import COLORS

    class FakeAdmin:
        gifts, calls = [], []

        def admin_usage(self, days):
            return {}

        def pro_list(self):
            return list(self.gifts)

        def gift_pro(self, email, days):
            self.calls.append((email, days))
            if email.startswith("nobody"):
                raise account.AccountError("No JARVIS account uses that email. (400)")
            self.gifts.append({"email": email, "expires_at": None, "active": True})

        def end_pro(self, email):
            self.gifts.clear()
            return True

    class Now:                                   # background work done at once, so the test can look at it
        def __init__(self, target, daemon=True):
            self.target = target

        def start(self):
            self.target()

    acct = FakeAdmin()
    monkeypatch.setattr(adminui.AdminWindow, "load", lambda self: None)
    window = adminui.AdminWindow(app, COLORS, acct)
    monkeypatch.setattr(adminui.threading, "Thread", Now)
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    try:
        window.show({"usage": {}, "downloads": [], "pro": []})
        assert "Nobody has Pro yet." in _texts(window.body)
        window._gift()
        assert acct.calls == []                                   # no email typed
        window.pro_email.insert(0, "nobody@example.com")
        window._gift()
        window.update()
        assert window.pro_note.cget("text") == "No JARVIS account uses that email."
        window.pro_email.insert(0, "ada@example.com")
        window.pro_length.set("No end date")
        window._gift()
        window.update()
        assert acct.calls[-1] == ("ada@example.com", None)
        assert any("ada@example.com" in t and "no end date" in t for t in _texts(window.body))
        window._end("ada@example.com")
        window.update()
        assert acct.gifts == [] and "Free again" in window.pro_note.cget("text")
    finally:
        window.destroy()
