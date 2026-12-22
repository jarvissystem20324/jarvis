"""Report a bug (15.2): what went wrong, written up for GitHub with private details removed.

JARVIS sends nothing itself. It fills in a new issue on the project's GitHub
page and opens it in the browser; the person reads it there and presses
Submit, or doesn't. Issues are public, so everything goes through clean()
first, and the window shows exactly the text that will be filled in.
"""

from __future__ import annotations

import os
import platform
import re
import sys
import urllib.parse
from pathlib import Path

ISSUES = "https://github.com/jarvissystem20324/jarvis/issues/new"
# Windows hands a web address to the browser reliably up to about 2,000
# characters. A longer report is pasted from the clipboard instead.
URL_LIMIT = 1950
ERRORS = 3
PASTE = "(The report is on your clipboard. Click here, press Ctrl+A, then Ctrl+V.)"


def clean(text: str) -> str:
    """Keys, passwords, emails, phone and card numbers, and this PC's and person's names, taken out."""
    from . import redact

    text = redact.Redactor().mask(text or "")
    home = str(Path.home())
    for path in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        text = re.sub(re.escape(path), "~", text, flags=re.I)
    text = re.sub(r"(?i)([a-z]:[\\/]+users[\\/]+)[^\\/\s\"']+", r"\1[user]", text)
    names = {os.environ.get("USERNAME", ""), os.environ.get("USER", ""), Path.home().name, platform.node()}
    for name in sorted(names, key=len, reverse=True):
        if len(name) >= 3:
            text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "[user]", text, flags=re.I)
    return text


def recent_errors(limit: int = ERRORS) -> list[str]:
    """The newest errors of this version, newest first: where, and the last lines of the details."""
    from . import __version__, errorlog

    try:
        raw = errorlog.log_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found: list[str] = []
    for block in reversed(re.split(r"(?m)^=== ", raw)):
        head, _, body = block.strip().partition("\n")
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d  JARVIS (\S+)  (.+)", head)
        if not m or m.group(2) != __version__:
            continue
        where = m.group(3)
        if where.startswith("/"):
            where = where.split()[0]        # what was typed after a command is the person's own
        lines = [line.strip() for line in body.strip().splitlines() if line.strip()]
        # The last place in JARVIS's own code, and the error itself.
        spots = [l for l in lines if l.startswith("File ") and "site-packages" not in l]
        spot = re.sub(r'File ".*?([^\\/"]+)", (line \d+).*', r"\1 \2", spots[-1]) if spots else ""
        text = f"{m.group(1)} · {where}: {lines[-1][:220] if lines else 'no details'}" + (f" ({spot})" if spot else "")
        if not any(text[16:] == other[16:] for other in found):
            found.append(text)
        if len(found) >= limit:
            break
    return found


def windows_name() -> str:
    if sys.platform != "win32":
        return platform.platform()
    build = platform.version().rsplit(".", 1)[-1]
    return f"Windows {'11' if build.isdigit() and int(build) >= 22000 else platform.release()} (build {build})"


def build(what: str = "", mode: str = "", errors: list[str] | None = None) -> str:
    """The report's text, already cleaned."""
    from . import __version__

    errors = recent_errors() if errors is None else errors
    parts = ["**What happened**", what.strip() or "(write it here: what you did, and what went wrong)", "",
             "**JARVIS**", f"Version {__version__}, {windows_name()}" + (f", {mode} mode" if mode else "")]
    if errors:
        parts += ["", "**Latest errors in the log**", *(f"- {e}" for e in errors)]
    return clean("\n".join(parts))


def title(what: str) -> str:
    first = next((l.strip() for l in clean(what).splitlines() if l.strip()), "")
    return first if len(first) <= 80 else first[:77].rstrip() + "…"


def issue_url(what: str, body: str) -> tuple[str, bool]:
    """(the address to open, True when the report must be pasted because it's too long for one)."""
    def address(text: str) -> str:
        return ISSUES + "?" + urllib.parse.urlencode({"title": title(what) or "Bug report", "body": text},
                                                     quote_via=urllib.parse.quote)

    url = address(clean(body))
    return (url, False) if len(url) <= URL_LIMIT else (address(PASTE), True)
