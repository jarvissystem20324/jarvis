"""Artifacts (15.4): everything JARVIS has made for you, in one place.

Files JARVIS makes land in its own output folder, so that folder is simply
read each time: nothing has to be registered, and files from before this
page existed are there too. A small list on top of that remembers two things
the folder can't say: which agent finished a file, and files an agent wrote
somewhere else (the coding agent works in your project's folder).

Only the list is stored here, never a copy: deleting a file takes it off the
page, and Cowork's Undo needs no extra step.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import config, security, vault

KINDS: dict[str, tuple[str, str, frozenset[str]]] = {
    "documents": ("📄", "Documents", frozenset({".docx", ".pdf", ".md", ".txt", ".rtf", ".ics"})),
    "slides": ("📽", "Slides", frozenset({".pptx"})),
    "sheets": ("📊", "Sheets", frozenset({".xlsx", ".csv"})),
    "web": ("🌐", "Web pages", frozenset({".html", ".htm"})),
    "designs": ("🖌", "Designs", frozenset({".jdesign"})),
    "images": ("🎨", "Pictures", frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"})),
    "audio": ("🎵", "Audio", frozenset({".mp3", ".wav", ".ogg", ".m4a"})),
}
KEEP = 500               # how many entries the list remembers
SCAN_LIMIT = 5000        # files looked at in the output folder

_lock = threading.Lock()
# The open window: called with the new artifacts when an agent finishes. May run on any thread.
on_added = None


@dataclass
class Artifact:
    path: Path
    kind: str
    title: str
    source: str = ""     # "Cowork", "Coding agent"; empty for files made from the chat or a page
    made: float = 0.0
    size: int = 0

    @property
    def icon(self) -> str:
        return KINDS[self.kind][0]

    @property
    def inside(self) -> bool:
        """In JARVIS's own output folder, rather than in a project of yours."""
        return _is_inside(self.path)


def kind_of(path) -> str:
    suffix = Path(path).suffix.lower()
    return next((kind for kind, (_i, _l, suffixes) in KINDS.items() if suffix in suffixes), "")


def root() -> Path:
    return config.get_output_dir().parent


def _is_inside(path: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(root().resolve())
    except OSError:
        return False


def _list_path() -> Path:
    return config.get_data_dir() / "artifacts.json"


def _key(path) -> str:
    try:
        return str(Path(path).resolve()).lower()
    except OSError:
        return str(path).lower()


def _load() -> list[dict]:
    try:
        rows = vault.read_json(_list_path())
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("path")] if isinstance(rows, list) else []


def add(paths, source: str, title: str = "") -> list[Artifact]:
    """An agent finished these files. Returns the ones that belong on the page.

    In Privacy mode nothing is written down; files in the output folder still
    show, because they are on the disk either way.
    """
    fresh: dict[str, Path] = {}
    for path in paths:
        path = Path(path)
        if kind_of(path) and path.is_file():
            fresh[_key(path)] = path
    if not fresh:
        return []
    now = time.time()
    if not security.privacy.on:
        with _lock:
            rows = [r for r in _load() if _key(r["path"]) not in fresh]
            rows += [{"path": str(p), "source": source, "title": title[:120], "at": now} for p in fresh.values()]
            try:
                vault.write_json(_list_path(), rows[-KEEP:])
            except (OSError, TypeError, ValueError):
                pass
    made = [a for a in (_artifact(p, source, title) for p in fresh.values()) if a is not None]
    if made and on_added is not None:
        try:
            on_added(made)
        except Exception:      # a closing window must never break the job that just finished
            pass
    return made


def _artifact(path: Path, source: str = "", title: str = "") -> Artifact | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return Artifact(path, kind_of(path), title or path.stem, source, info.st_mtime, info.st_size)


def _scan() -> list[Path]:
    found: list[Path] = []
    try:
        for path in root().rglob("*"):
            parts = path.relative_to(root()).parts
            if any(part.startswith(".") for part in parts) or not kind_of(path) or not path.is_file():
                continue
            # A design's own preview picture isn't a second artifact.
            if path.suffix.lower() == ".png" and path.with_suffix(".jdesign").is_file():
                continue
            found.append(path)
            if len(found) >= SCAN_LIMIT:
                break
    except OSError:
        pass
    return found


def items(kind: str = "", search: str = "") -> list[Artifact]:
    """Newest first. Files that have been deleted are simply not there."""
    listed = {_key(r["path"]): r for r in _load()}
    paths = {_key(p): p for p in _scan()}
    for key, row in listed.items():
        path = Path(row["path"])
        if key not in paths and kind_of(path) and path.is_file():
            paths[key] = path
    out = []
    words = search.lower().split()
    for key, path in paths.items():
        row = listed.get(key, {})
        item = _artifact(path, str(row.get("source", "")), "")
        if item is None or (kind and item.kind != kind):
            continue
        about = f"{path.name} {row.get('title', '')} {item.source} {KINDS[item.kind][1]}".lower()
        if all(word in about for word in words):
            out.append(item)
    return sorted(out, key=lambda a: a.made, reverse=True)


# Files every project has that nobody opens to look at.
_PLUMBING = {"readme.md", "requirements.txt", "changelog.md", "license.md", "license.txt", "robots.txt"}


def from_project(paths) -> list[Path]:
    """What to show out of everything the coding agent wrote: pages, documents and pictures, not code."""
    return [Path(p) for p in paths if kind_of(p) and Path(p).name.lower() not in _PLUMBING]


def describe(made: list[Artifact]) -> str:
    names = ", ".join(a.path.name for a in made[:3])
    return names + (f" and {len(made) - 3} more" if len(made) > 3 else "")
