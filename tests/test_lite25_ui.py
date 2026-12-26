"""The JARVIS 2.5 Lite mode in the window (15.1.0): the picker, the sidebar, and what happens when access goes.

A fake account answers like the jarvis25 function; the live beta is never called.
"""

from __future__ import annotations

import tkinter

import pytest

from jarvis import account, beta25, modes
from tests.test_gui import _display_available

pytestmark = pytest.mark.skipif(not _display_available(), reason="no display")


class FakeAccount:
    def __init__(self):
        self.allowed, self.sent = True, None

    @property
    def beta25_allowed(self):
        return self.allowed

    def ask_beta25(self, messages):
        self.sent = messages
        return {"reply": "Hello from the fake 2.5 Lite.", "remaining": 1, "resets_at": "2026-12-14T12:00:00Z"}


POPUPS: list = []


class RecMenu(tkinter.Menu):
    def tk_popup(self, x, y, entry=""):
        last = self.index("end")
        POPUPS.append(["---" if self.type(i) == "separator" else self.entrycget(i, "label")
                       for i in range(0, (last or 0) + 1)])

    def grab_release(self):
        pass


@pytest.fixture
def app(base, allow, monkeypatch):
    import ui.app as ui_app

    monkeypatch.setattr(ui_app.updater, "get_update_url", lambda: "")
    monkeypatch.setattr(ui_app.tkinter, "Menu", RecMenu)
    fake = FakeAccount()
    monkeypatch.setattr(account, "Account", lambda *a, **k: fake)
    beta25.LAST.clear()
    window = ui_app.JarvisApp()
    window.update()
    window._fake = fake
    yield window
    beta25.LAST.clear()
    try:
        window.destroy()
    except Exception:
        pass


def test_the_picker_offers_it_and_ticks_it(app):
    POPUPS.clear()
    app._mode_menu()
    assert POPUPS[-1][-1].strip().startswith("✦ JARVIS 2.5 Lite")
    app._pick_mode("lite25")
    app._mode_menu()
    labels = POPUPS[-1]
    assert labels[-1].startswith("✓ ✦") and not any(l.startswith("✓") for l in labels[:-1])
    assert app.mode_pick.cget("text").startswith("✦ JARVIS 2.5 Lite")


def test_locked_without_access(app):
    app._fake.allowed = False
    POPUPS.clear()
    app._mode_menu()
    assert POPUPS[-1][-1].strip().startswith("🔒")


def test_the_sidebar_names_our_model_not_not_connected(app):
    app._pick_mode("lite25")
    text = app._provider_text()
    assert text.startswith("Brain: JARVIS 2.5 Lite") and "not connected" not in text
    app._pick_mode("mid")
    assert "not connected" not in app._provider_text()


def test_it_sits_outside_the_mode_scale(app):
    app._pick_mode("lite25")
    lit = [p.cget("fg_color") for p in app._pip_widgets]
    assert len(set(map(str, lit))) == 1          # no pip lit: it isn't a step above Security


def test_cycling_leaves_it_for_mid(app):
    app._pick_mode("lite25")
    app._cycle_mode()
    assert app.jarvis.brain.mode.name == modes.DEFAULT.name


def test_losing_access_drops_back_to_mid(app):
    from jarvis import history

    history.save([{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}], mode="lite25")
    app._fake.allowed = False
    app.jarvis.restore_history()
    app.refresh_mode()
    assert app.jarvis.brain.mode.name == modes.DEFAULT.name


def test_slash_mode_needs_access(app):
    app._fake.allowed = False
    assert app.jarvis.set_mode("lite25") == beta25.NOT_ALLOWED
    assert app.jarvis.brain.mode.name != "lite25"


def test_no_side_calls_to_other_providers_after_a_lite_reply(app, monkeypatch):
    monkeypatch.setenv("JARVIS_SUGGEST", "on")
    app._pick_mode("lite25")
    sent = []
    monkeypatch.setattr(app.jarvis.brain, "ask_once", lambda prompt, **k: sent.append(prompt) or "A?\nB?\nC?")
    reply = app.jarvis.brain.chat("Tell me about the moon")
    app._after_reply("Tell me about the moon", reply)
    app.update()
    assert sent == []
