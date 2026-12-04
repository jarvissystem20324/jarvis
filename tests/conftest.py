"""Shared fixtures.

Every test runs against a temporary base directory. That is not tidiness: the
modules here read and write .env, conversations, the audit log and the memory
file by absolute path, and a test that forgets to redirect one of those edits
the developer's real install. It has already happened once — a test fixture
wrote two junk facts into the real memory.json.

Redirecting is fiddlier than it looks, because several modules do
`from .config import get_data_dir`, which binds the function at import time.
Patching `config.get_data_dir` alone leaves those modules pointing at the real
folder, so each importer is patched by name below.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Set for the whole run, fixture or not: a routing test that reaches
# /power by mistake must log "shutdown /s", not shut the developer's PC down.
os.environ["JARVIS_POWER_DRYRUN"] = "1"
# Paid per call, and the developer's real .env loads underneath the tests.
# Set before it loads (load_dotenv never overrides), so no test can spend
# Firecrawl credit, Claude Opus tokens or Pollinations pollen (12.6.2: it is
# in the chat chain now); tests that need a key set a fake.
os.environ["FIRECRAWL_API_KEY"] = ""
os.environ["LLMSRELAY_API_KEY"] = ""
os.environ["POLLINATIONS_API_KEY"] = ""
# Since 10.0.2 a blank address means GitHub's; no window a test opens should
# go looking for an update.
os.environ["JARVIS_UPDATE_URL"] = "off"
# 10.5.2's plain-words commands ask a model which command was meant; tests
# that stub only brain.chat would otherwise reach a real provider.
os.environ["JARVIS_AUTO_COMMANDS"] = "off"


@pytest.fixture(autouse=True)
def _no_live_hooks_between_tests():
    """14.21: a window installs the cursor, live view and live-coding hooks;
    they must not outlive its test."""
    yield
    from jarvis import agent, screen

    screen.POINTER = None
    screen.LIVE = None
    agent.ON_WRITE = None


@pytest.fixture(autouse=True)
def _windows_stay_out_of_sight(monkeypatch):
    """Test windows are real windows; they must never appear over the developer's work.

    Every window a test makes is fully transparent (which also lets clicks pass
    through), kept far off-screen, and may not take the keyboard from whatever
    the developer is typing in. Their sizes and contents are unchanged, so the
    tests still measure and drive them exactly as before.
    """
    import re
    import tkinter

    hidden = "+-32000+-32000"

    def hide(window) -> None:
        try:
            window.wm_attributes("-alpha", 0.0)
            window.wm_geometry(hidden)
        except tkinter.TclError:
            pass

    def wrap_init(cls):
        original = cls.__init__

        def __init__(self, *args, **kwargs):
            original(self, *args, **kwargs)
            hide(self)

        monkeypatch.setattr(cls, "__init__", __init__)

    wrap_init(tkinter.Tk)
    wrap_init(tkinter.Toplevel)
    original_geometry = tkinter.Wm.wm_geometry

    def wm_geometry(self, new=None):
        if new:
            size = re.match(r"^\d+x\d+", str(new))
            new = (size.group(0) if size else "") + hidden
        return original_geometry(self, new)

    monkeypatch.setattr(tkinter.Wm, "wm_geometry", wm_geometry)
    monkeypatch.setattr(tkinter.Wm, "geometry", wm_geometry)
    original_attributes = tkinter.Wm.wm_attributes

    def wm_attributes(self, *args, **kwargs):
        # A test can't make a window opaque or always-on-top.
        args = list(args)
        for i, value in enumerate(args[:-1]):
            if value in ("-alpha", "-topmost"):
                args[i + 1] = 0.0 if value == "-alpha" else False
        return original_attributes(self, *args, **kwargs)

    monkeypatch.setattr(tkinter.Wm, "wm_attributes", wm_attributes)
    monkeypatch.setattr(tkinter.Wm, "attributes", wm_attributes)
    monkeypatch.setattr(tkinter.Misc, "focus_force", tkinter.Misc.focus_set)
    yield


def fake_key(prefix: str, body: str = "AbCdEf0123456789AbCdEf0123456789") -> str:
    """A credential-shaped string that is obviously not a credential.

    Assembled at runtime on purpose. Written out literally, these fixtures
    are flagged by JARVIS's own /scan and can trip GitHub's push protection,
    which pattern-matches keys in pushed code — the tests for the secret
    scanner must not themselves look like leaked secrets.
    """
    return prefix + body


FAKE_OPENAI_KEY = fake_key("sk-" + "proj-")


@pytest.fixture
def base(tmp_path, monkeypatch):
    """A throwaway JARVIS installation. Yields its root."""
    (tmp_path / "data").mkdir()
    (tmp_path / "output" / "images").mkdir(parents=True)

    from jarvis import addons as addons_mod
    from jarvis import config, history, security

    data = tmp_path / "data"
    monkeypatch.setattr(config, "get_base_dir", lambda: tmp_path)
    monkeypatch.setattr(config, "get_data_dir", lambda: data)
    monkeypatch.setattr(config, "get_output_dir", lambda: tmp_path / "output" / "images")
    # Bound at import time in each of these, so patching config is not enough.
    monkeypatch.setattr(history, "get_data_dir", lambda: data)
    monkeypatch.setattr(history, "get_output_dir", lambda: tmp_path / "output" / "images")
    monkeypatch.setattr(addons_mod, "get_data_dir", lambda: data)
    monkeypatch.setattr(addons_mod, "get_addons_dir", lambda: ROOT / "addons")
    monkeypatch.setattr(security, "get_data_dir", lambda: data)
    from jarvis import library, schedule

    monkeypatch.setattr(schedule, "get_data_dir", lambda: data)
    monkeypatch.setattr(library, "get_data_dir", lambda: data)
    monkeypatch.setattr(schedule.scheduler, "tasks", [])

    # The developer's real .env still loads underneath these, and it may have
    # voice on: a GUI test once greeted the room out loud through the
    # speakers. Nothing in a test run should speak, search the web on its
    # own, or register a system-wide dictation shortcut.
    monkeypatch.setenv("JARVIS_VOICE", "false")
    monkeypatch.setenv("JARVIS_TTS", "offline")
    monkeypatch.setenv("JARVIS_AUTO_WEB", "off")
    monkeypatch.setenv("JARVIS_DICTATE_HOTKEY", "off")
    monkeypatch.setenv("JARVIS_QUICKASK_HOTKEY", "off")
    monkeypatch.setenv("JARVIS_SUGGEST", "off")
    from jarvis import notes, reminders

    monkeypatch.setattr(notes, "get_data_dir", lambda: data)
    monkeypatch.setattr(reminders, "get_data_dir", lambda: data)
    monkeypatch.setattr(reminders.board, "items", [])
    monkeypatch.setattr(reminders.board, "missed", [])
    from jarvis import applock, kit, power, quiz, spending, writer

    # The lock test sets a PIN. Before 8.0 that PIN went into the real data
    # folder for the rest of the run, so every later window opened locked —
    # the quick-ask test was "flaky" because of it.
    monkeypatch.setattr(applock, "get_data_dir", lambda: data)
    # The same gap, found at the same time: these two also bound the real
    # folder (the code index, /tidy's undo log).
    from jarvis import index, tidy

    for module in (index, tidy):
        monkeypatch.setattr(module, "get_data_dir", lambda: data)

    monkeypatch.setattr(spending, "get_data_dir", lambda: data)
    # 8.0 keeps every store through kit, and writes files through kit/writer/quiz.
    monkeypatch.setattr(kit, "get_data_dir", lambda: data)
    monkeypatch.setattr(kit, "get_output_dir", lambda: tmp_path / "output" / "images")
    monkeypatch.setattr(writer, "get_output_dir", lambda: tmp_path / "output" / "images")
    monkeypatch.setattr(quiz, "get_output_dir", lambda: tmp_path / "output" / "images")
    monkeypatch.setenv("JARVIS_EXPAND_HOTKEY", "off")
    monkeypatch.setenv("JARVIS_SCREENTIME", "off")
    monkeypatch.setenv("JARVIS_TOUR", "off")
    monkeypatch.delenv("JARVIS_QUIET", raising=False)
    monkeypatch.delenv("JARVIS_CURRENCY", raising=False)
    monkeypatch.delenv("JARVIS_BUDGET", raising=False)
    power._pending.clear()
    power.dry_log.clear()

    # 10.0: the window's own preferences are cached once read, and the
    # background watchers (automations, alerts, the phone link) must not
    # start in a test run at all.
    from jarvis import prefs

    prefs.reset_cache()
    monkeypatch.setenv("JARVIS_WATCHERS", "off")
    monkeypatch.setenv("JARVIS_PHONE_LINK", "off")
    monkeypatch.setenv("JARVIS_SELECT_HOTKEY", "off")
    monkeypatch.setenv("JARVIS_PTT_HOTKEY", "off")
    monkeypatch.setenv("JARVIS_SCREENSHOT_HOTKEY", "off")
    monkeypatch.setenv("JARVIS_NUDGES", "off")
    monkeypatch.setenv("JARVIS_START_PAGE", "chat")
    monkeypatch.setenv("JARVIS_ORB", "off")

    security.privacy.on = False
    security.permissions.set_asker(None)
    yield tmp_path
    prefs.reset_cache()
    security.permissions.set_asker(None)
    security.privacy.on = False


@pytest.fixture
def allow(monkeypatch):
    """Answer every permission prompt with yes, and record what was asked."""
    from jarvis import security

    asked: list = []
    security.permissions.set_asker(lambda request: (asked.append(request), True)[1])
    return asked


@pytest.fixture
def deny():
    """Answer every permission prompt with no."""
    from jarvis import security

    asked: list = []
    security.permissions.set_asker(lambda request: (asked.append(request), False)[1])
    return asked


@pytest.fixture
def project(tmp_path):
    """A tiny Python project with one real bug and a test that catches it."""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "calc.py").write_text(
        "def add(a, b):\n    return a - b\n\n\ndef multiply(a, b):\n    return a * b\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_calc.py").write_text(
        "import sys\nimport unittest\nfrom pathlib import Path\n\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent))\n"
        "from src.calc import add\n\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 2), 4)\n",
        encoding="utf-8",
    )
    return root
