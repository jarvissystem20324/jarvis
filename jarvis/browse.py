"""A web search you can watch (14.21): Chrome opens, JARVIS's cursor goes to
the address bar, the search is typed in front of you, and Enter runs it.

Keyboard only, so no screenshots and no vision model: it works with just a
Groq key. Chrome is used when it's installed, otherwise Microsoft Edge, which
every Windows PC has. The window is found through Windows itself, so the
cursor lands on the real address bar.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from . import apps


class BrowseError(Exception):
    pass


def browser_exe() -> tuple[Path | None, str]:
    chrome = apps.known("chrome")
    exe = apps.exe_for(chrome) if chrome else None
    if exe:
        return exe, "Chrome"
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            edge = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if edge.is_file():
                return edge, "Edge"
    return None, ""


def search_url(query: str) -> str:
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(query.strip())


def _foreground_rect(title_part: str, timeout: float = 8.0):  # pragma: no cover - real windows
    """(left, top, right, bottom) of the newest window whose title has `title_part`."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    deadline = time.time() + timeout
    while time.time() < deadline:
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title_part.lower() in buffer.value.lower():
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return rect.left, rect.top, rect.right, rect.bottom
        time.sleep(0.25)
    return None


def watch_search(query: str, hands, launch=None, find_window=None) -> str:
    """Open the browser and type `query` into its address bar, visibly.
    `hands` must already be allowed. Returns the browser's name."""
    exe, name = browser_exe()
    if exe is None and launch is None:
        raise BrowseError("Neither Chrome nor Edge is installed, so there's no browser to search in.")
    start = launch or (lambda: subprocess.Popen([str(exe), "--new-window", "about:blank"]))
    start()
    rect = (find_window or _foreground_rect)(name or "Chrome")
    time.sleep(0.6)
    if rect:
        left, top, right, _bottom = rect
        hands.show(left + min(360, (right - left) // 3), top + 56, "address bar", "type")
    hands.hotkey("ctrl", "l", label="address bar")
    hands.type_visibly(query, label="search")
    hands.press_enter("search the web")
    return name or "the browser"
