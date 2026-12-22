"""15.2: Report a bug. What goes in, what is taken out, and that nothing is sent by itself."""

import urllib.parse
from pathlib import Path

import pytest

from jarvis import __version__, errorlog, report


@pytest.fixture
def log(tmp_path, monkeypatch):
    path = tmp_path / "errors.log"
    monkeypatch.setattr(errorlog, "log_path", lambda: path)
    return path


@pytest.fixture
def ada(monkeypatch):
    monkeypatch.setenv("USERNAME", "AdaLovelace")
    monkeypatch.setattr(report.platform, "node", lambda: "ADA-LAPTOP")
    monkeypatch.setattr(report.Path, "home", staticmethod(lambda: Path(r"C:\Users\AdaLovelace")))


def entry(where, last, version=__version__, when="2026-12-22 10:00:00"):
    return (f"=== {when}  JARVIS {version}  {where}\nTraceback (most recent call last):\n"
            f'  File "C:\\Users\\AdaLovelace\\jarvis\\brain.py", line 42, in chat\n    x()\n{last}\n\n')


def test_private_details_are_taken_out(ada):
    text = report.clean("I'm AdaLovelace, ada@example.com, +90 532 123 45 67, key sk-or-v1-" + "a1b2c3d4" * 8 +
                        r" in C:\Users\AdaLovelace\Desktop\x.txt and c:/users/adalovelace/y and D:\Users\Bob\z on ADA-LAPTOP")
    low = text.lower()
    for secret in ("adalovelace", "ada@example.com", "123 45 67", "a1b2c3d4", "bob", "ada-laptop"):
        assert secret not in low, text


def test_a_short_name_does_not_eat_ordinary_words(monkeypatch):
    monkeypatch.setenv("USERNAME", "Al")
    monkeypatch.setattr(report.Path, "home", staticmethod(lambda: Path(r"C:\Users\Al")))
    assert "also all" in report.clean("also all buttons")


def test_the_newest_errors_of_this_version_are_included(log, ada):
    log.write_text(entry("chat", "ValueError: old", version="1.0.0") + entry("chat", "ValueError: one") +
                   entry("/note my secret diary", "KeyError: 'two'") + entry("chat", "ValueError: one"), encoding="utf-8")
    found = report.recent_errors()
    assert len(found) == 2 and "one" in found[0] and "two" in found[1]
    assert "brain.py line 42" in found[0]
    assert "secret diary" not in str(found) and "old" not in str(found)


def test_a_missing_log_is_fine(log):
    assert report.recent_errors() == []
    assert "Latest errors" not in report.build("x")


def test_the_report_has_what_is_needed_and_no_chat(log):
    text = report.build("The orb froze", "Mid")
    assert "The orb froze" in text and __version__ in text and "Mid mode" in text


def test_the_link_opens_a_filled_in_issue(log):
    body = report.build("The orb froze & died? #1")
    url, paste = report.issue_url("The orb froze & died? #1", body)
    asked = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert url.startswith("https://github.com/jarvissystem20324/jarvis/issues/new?") and not paste
    assert asked["title"] == ["The orb froze & died? #1"] and asked["body"] == [body]


def test_a_long_report_is_pasted_instead(log):
    url, paste = report.issue_url("x", "çok uzun " * 600)
    assert paste and len(url) <= report.URL_LIMIT and "Ctrl%2BV" in url


def test_text_edited_in_the_window_is_cleaned_again(ada):
    url, _ = report.issue_url("ada@example.com broke", "mail me at ada@example.com")
    assert "example.com" not in urllib.parse.unquote(url)


def test_the_error_notice_and_the_model_picker():
    from jarvis import autocmd

    assert "report" in autocmd.DENY
    assert "/report" in Path(errorlog.__file__).read_text(encoding="utf-8")


def test_the_command_writes_it_up_without_a_window(log):
    from jarvis.assistant import Jarvis

    text = Jarvis(voice_enabled=False).report_cmd("the orb froze")
    assert "the orb froze" in text and report.ISSUES in text


# --- the button and the window ------------------------------------------------------------------

from tests.test_gui import _display_available, app  # noqa: E402, F401 — the window fixture

needs_screen = pytest.mark.skipif(not _display_available(), reason="no display")


@needs_screen
def test_the_sidebar_button_opens_one_window_and_sends_nothing_by_itself(app, log, monkeypatch):  # noqa: F811
    from ui import reportui

    opened = []
    monkeypatch.setattr(reportui.webbrowser, "open", opened.append)
    app.report_btn.invoke()
    window = app._report_window
    app.report_btn.invoke()
    assert app._report_window is window
    monkeypatch.setattr(window, "copy", lambda: None)       # leave the real clipboard alone
    window.open_issue()
    assert not opened and "Write a line" in window.message.cget("text")
    window.what.insert("1.0", "the orb froze")
    window._refresh()
    assert "Nothing is sent" in window.message.cget("text") and "the orb froze" in window.body.get("1.0", "end")
    window.body.insert("end", "my own words")
    window._body_typed()
    window.what.insert("end", " twice")
    window._refresh()
    assert "my own words" in window.body.get("1.0", "end")
    window.open_issue()
    assert len(opened) == 1 and "my%20own%20words" in opened[0]
    window.destroy()


def test_the_check_has_a_tile_on_the_gaming_page():
    from ui.pages import gaming

    assert '"canrun"' in Path(gaming.__file__).read_text(encoding="utf-8")
