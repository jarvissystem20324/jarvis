"""Installing and opening programs for Cowork (14.21).

"Install Scratch", "get me VS Code", "make a Scratch game" (when Scratch is
missing): JARVIS finds the program in winget — Microsoft's own package source,
built into Windows 10 and 11 — shows you the name, publisher and id, and
installs it only after you say yes. Nothing else installs anything.

Only the "winget" source is used (not the Microsoft Store source and never a
download link from a web page), and only ids that winget itself returns or
that are in the table below, so a job cannot be talked into installing
something with a look-alike name.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import security

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INSTALL_TIMEOUT = 900


@dataclass(frozen=True)
class App:
    name: str
    winget_id: str
    publisher: str
    # Where the program usually lands, to open it without asking winget.
    exe_paths: tuple[str, ...] = ()
    # Words people use for it.
    words: tuple[str, ...] = ()


def _env_path(*parts: str) -> str:
    return str(Path(*parts))


KNOWN: tuple[App, ...] = (
    App("Scratch 3", "MITMediaLab.Scratch.3", "MIT Media Lab",
        ("%LOCALAPPDATA%\\Programs\\Scratch 3\\Scratch 3.exe", "%ProgramFiles(x86)%\\Scratch 3\\Scratch 3.exe",
         "%ProgramFiles%\\Scratch 3\\Scratch 3.exe"), ("scratch",)),
    App("Visual Studio Code", "Microsoft.VisualStudioCode", "Microsoft",
        ("%LOCALAPPDATA%\\Programs\\Microsoft VS Code\\Code.exe", "%ProgramFiles%\\Microsoft VS Code\\Code.exe"),
        ("vs code", "vscode", "visual studio code")),
    App("Python 3.13", "Python.Python.3.13", "Python Software Foundation",
        ("%LOCALAPPDATA%\\Programs\\Python\\Python313\\python.exe",), ("python",)),
    App("Blender", "BlenderFoundation.Blender", "Blender Foundation",
        ("%ProgramFiles%\\Blender Foundation\\Blender\\blender.exe",), ("blender",)),
    App("GIMP", "GIMP.GIMP.3", "The GIMP Team", (), ("gimp",)),
    App("Krita", "KDE.Krita", "KDE", ("%ProgramFiles%\\Krita (x64)\\bin\\krita.exe",), ("krita",)),
    App("Inkscape", "Inkscape.Inkscape", "Inkscape", ("%ProgramFiles%\\Inkscape\\bin\\inkscape.exe",),
        ("inkscape",)),
    App("Audacity", "Audacity.Audacity", "Audacity", ("%ProgramFiles%\\Audacity\\Audacity.exe",), ("audacity",)),
    App("MuseScore", "Musescore.Musescore", "MuseScore", (), ("musescore", "muse score")),
    App("VLC", "VideoLAN.VLC", "VideoLAN", ("%ProgramFiles%\\VideoLAN\\VLC\\vlc.exe",), ("vlc",)),
    App("OBS Studio", "OBSProject.OBSStudio", "OBS Project",
        ("%ProgramFiles%\\obs-studio\\bin\\64bit\\obs64.exe",), ("obs",)),
    App("Godot", "GodotEngine.GodotEngine", "Godot Engine", (), ("godot",)),
    App("Arduino IDE", "ArduinoSA.IDE.stable", "Arduino", (), ("arduino",)),
    App("Git", "Git.Git", "Git", ("%ProgramFiles%\\Git\\cmd\\git.exe",), ("git",)),
    App("Node.js", "OpenJS.NodeJS.LTS", "OpenJS Foundation", ("%ProgramFiles%\\nodejs\\node.exe",),
        ("node", "nodejs", "node.js")),
    App("LibreOffice", "TheDocumentFoundation.LibreOffice", "The Document Foundation", (),
        ("libreoffice", "libre office")),
    App("Google Chrome", "Google.Chrome", "Google",
        ("%ProgramFiles%\\Google\\Chrome\\Application\\chrome.exe",
         "%ProgramFiles(x86)%\\Google\\Chrome\\Application\\chrome.exe",
         "%LOCALAPPDATA%\\Google\\Chrome\\Application\\chrome.exe"), ("chrome", "google chrome")),
    App("Mozilla Firefox", "Mozilla.Firefox", "Mozilla", ("%ProgramFiles%\\Mozilla Firefox\\firefox.exe",),
        ("firefox",)),
    App("7-Zip", "7zip.7zip", "Igor Pavlov", ("%ProgramFiles%\\7-Zip\\7zFM.exe",), ("7zip", "7-zip")),
    App("Notepad++", "Notepad++.Notepad++", "Notepad++", ("%ProgramFiles%\\Notepad++\\notepad++.exe",),
        ("notepad++", "notepad plus")),
    App("Discord", "Discord.Discord", "Discord", (), ("discord",)),
    App("Spotify", "Spotify.Spotify", "Spotify", (), ("spotify",)),
    App("Zoom", "Zoom.Zoom", "Zoom", (), ("zoom",)),
    App("Steam", "Valve.Steam", "Valve", ("%ProgramFiles(x86)%\\Steam\\steam.exe",), ("steam",)),
)

# A winget id: Publisher.Name, letters, digits, dots, dashes, pluses.
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+\-_]{2,100}$")


class AppError(Exception):
    """Something the user should read."""


def known(name: str) -> App | None:
    """The program a phrase means, from the table: 'scratch' → Scratch 3."""
    low = f" {(name or '').lower()} "
    best = None
    for app in KNOWN:
        for word in (app.name.lower(), *app.words):
            if re.search(rf"(?<![\w+]){re.escape(word)}(?![\w+])", low):
                if best is None or len(word) > best[1]:
                    best = (app, len(word))
    return best[0] if best else None


def winget() -> str | None:
    return shutil.which("winget")


def exe_for(app: App) -> Path | None:
    """The program's .exe if it is installed in one of its usual places."""
    for raw in app.exe_paths:
        path = Path(os.path.expandvars(raw))
        if path.is_file():
            return path
    return None


def is_installed(app: App) -> bool:
    if exe_for(app) is not None:
        return True
    tool = winget()
    if not tool:
        return False
    try:
        out = subprocess.run([tool, "list", "--id", app.winget_id, "--exact", "--accept-source-agreements"],
                             capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
                             creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return app.winget_id.lower() in (out.stdout or "").lower()


def search(query: str, limit: int = 5) -> list[App]:
    """winget's own search, for programs that aren't in the table."""
    tool = winget()
    if not tool or not query.strip():
        return []
    try:
        out = subprocess.run([tool, "search", query.strip()[:60], "--source", "winget",
                              "--accept-source-agreements"], capture_output=True, text=True, timeout=60,
                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.splitlines():
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 3 and _ID.match(parts[1]) and "." in parts[1] and parts[0] not in {"Name"}:
            found.append(App(parts[0], parts[1], parts[1].split(".")[0]))
        if len(found) >= limit:
            break
    return found


def install(app: App, context: str = "Cowork", runner=None) -> str:
    """Install `app` from winget, after asking. Returns what happened."""
    if not _ID.match(app.winget_id):
        raise AppError(f"'{app.winget_id}' doesn't look like a winget id, so I won't install it.")
    tool = winget()
    if not tool and runner is None:
        raise AppError("winget isn't on this PC (it comes with Windows' App Installer from the Microsoft Store), "
                       f"so I can't install {app.name} for you.")
    allowed = security.permissions.ask(
        security.INSTALL_APP, f"{app.name}\nPublisher: {app.publisher}\nwinget id: {app.winget_id}", context=context)
    if not allowed:
        raise AppError(f"You said no, so {app.name} was not installed.")
    command = [tool or "winget", "install", "--id", app.winget_id, "--exact", "--source", "winget",
               "--accept-package-agreements", "--accept-source-agreements", "--silent"]
    security.audit.record("install app", app.winget_id, app.name)
    run = runner or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=INSTALL_TIMEOUT,
                                                encoding="utf-8", errors="replace", creationflags=NO_WINDOW))
    try:
        result = run(command)
    except subprocess.TimeoutExpired:
        raise AppError(f"Installing {app.name} was still going after {INSTALL_TIMEOUT // 60} minutes.") from None
    except OSError as exc:
        raise AppError(f"Couldn't start winget: {exc}") from None
    text = ((getattr(result, "stdout", "") or "") + (getattr(result, "stderr", "") or "")).lower()
    if getattr(result, "returncode", 1) == 0 or "already installed" in text or "successfully installed" in text:
        return f"Installed {app.name}."
    raise AppError(f"winget couldn't install {app.name} (exit {getattr(result, 'returncode', '?')}).")


def open_file_with(app: App, file: Path | None = None) -> bool:
    """Open the program (with a file). True when something was launched."""
    exe = exe_for(app)
    try:
        if exe is not None:
            subprocess.Popen([str(exe), *([str(file)] if file else [])])
            return True
        if file is not None:
            os.startfile(str(file))  # noqa: S606 — a file JARVIS just made, opened with its own program
            return True
    except OSError:
        return False
    return False
