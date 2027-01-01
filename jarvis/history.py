"""Conversation persistence and export.

Until now a conversation existed only in memory: closing the window threw away
whatever you had worked out. This keeps the last session on disk and hands it
back on the next start, and can write a transcript out as Markdown.

Only the visible turns are stored — the system prompt, the mode's thinking
instruction and any context addons injected are all rebuilt at send time, so
nothing here needs to hold them. That also means a saved history is readable
and safe to hand to someone else.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path

from . import vault
from .config import get_data_dir, get_output_dir

HISTORY_FILE = "conversation.json"
# Plenty for continuity, small enough that loading is instant.
MAX_SAVED_MESSAGES = 60


CHATS_DIR = "chats"
CURRENT_FILE = "current.txt"
DEFAULT_CHAT = "main"
# 16.0.3: chats deleted on purpose, so the next sync deletes their copies too. Outside chats/, or it would look like one.
DELETED_FILE = "deleted-chats.json"
MAX_DELETED = 1000
# Chats another device deleted while they were open here: {slug: messages}. Closing the window must not bring them back.
_REMOVED: dict[str, list] = {}
# 16.0.4: the open chat got messages from another device, and the window hasn't taken them yet: {slug}.
_SYNCED: set[str] = set()
_LOCK = threading.RLock()                      # the sync thread and the window write the same files


def _chats_dir() -> Path:
    path = get_data_dir() / CHATS_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def _slug(name: str) -> str:
    """A filename that is safe on every platform and still recognisable."""
    cleaned = "".join(
        c if (c.isalnum() or c in " -_") else "-" for c in (name or "").strip()
    )
    cleaned = "-".join(cleaned.split()).strip("-").lower()
    return cleaned[:48] or DEFAULT_CHAT


def current_name() -> str:
    """Which conversation is open. Creates the default on first use."""
    marker = _chats_dir() / CURRENT_FILE
    try:
        name = marker.read_text(encoding="utf-8").strip()
        if name:
            return name
    except OSError:
        pass
    return DEFAULT_CHAT


def set_current(name: str) -> None:
    try:
        (_chats_dir() / CURRENT_FILE).write_text(name.strip(), encoding="utf-8")
    except OSError:
        pass
    _SYNCED.intersection_update({_path(name).stem})       # the mark is only about the open chat


def _path(name: str | None = None) -> Path:
    """Where a conversation lives.

    The pre-3.3 single file is migrated into the new folder the first time
    this runs, so updating does not appear to lose the conversation you had
    open. The old file is left alone rather than deleted.
    """
    chats = _chats_dir()
    target = chats / f"{_slug(name or current_name())}.json"

    legacy = get_data_dir() / HISTORY_FILE
    if not target.exists() and legacy.is_file() and not any(chats.glob("*.json")):
        try:
            vault.write_bytes(target, legacy.read_bytes())
        except OSError:
            pass
    if not target.exists():
        # A chat from the phone or the website: its file has an id, not its name ("phone-1767…").
        wanted = name or current_name()
        known = _by_name()
        return known.get(wanted) or next((p for n, p in known.items() if _slug(n) == _slug(wanted)), target)
    return target


def _by_name(files: dict | None = None) -> dict[str, Path]:
    """{the name a chat is listed under: its file}. Two chats with the same name become "Trip" and "Trip 2"."""
    if files is None:
        files = {}
        for item in _chats_dir().glob("*.json"):
            try:
                files[item] = vault.read_json(item)
            except (OSError, ValueError):
                continue
    named = [(p, str(d.get("name") or p.stem)) for p, d in files.items() if isinstance(d, dict)]
    named.sort(key=lambda pair: (pair[0].stem != _slug(pair[1]), pair[0].stem))   # a file named after its chat is first
    out: dict[str, Path] = {}
    taken: set[str] = set()
    for path, name in named:
        unique, number = name, 2
        while _slug(unique) in taken or (_slug(unique) != path.stem and (_chats_dir() / f"{_slug(unique)}.json").exists()):
            unique, number = f"{name[:40]} {number}", number + 1
        taken.add(_slug(unique))
        out[unique] = path
    return out


def deleted_chats() -> dict[str, dict]:
    """{slug: {"digest", "saved", "at"}} for every chat deleted on purpose. Never guessed from a missing file:
    a lost data folder must not empty the account."""
    try:
        data = vault.read_json(get_data_dir() / DELETED_FILE)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _note_deleted(slug: str, payload, at: str = "") -> None:
    """Remember a deletion. `at`: the server's time for it, when another device deleted the chat."""
    from .account import _digest

    notes = deleted_chats()
    note = notes.pop(slug, None) or {}         # back to the end: the oldest are dropped first
    if payload is not None:
        note["digest"] = _digest(payload)
        note["saved"] = str(payload.get("saved") or "") if isinstance(payload, dict) else ""
    note["at"] = max(at, str(note.get("at") or ""))
    notes[slug] = note
    try:
        vault.write_json(get_data_dir() / DELETED_FILE, dict(list(notes.items())[-MAX_DELETED:]))
    except (OSError, TypeError, ValueError):
        pass


def _remove(path: Path, at: str = "") -> None:
    """Delete a chat's file and remember it. Raises OSError when the file can't be deleted."""
    try:
        payload = vault.read_json(path)
    except (OSError, ValueError):
        payload = None
    path.unlink(missing_ok=True)
    _note_deleted(path.stem, payload, at)


def removed_elsewhere(slug: str, at: str) -> None:
    """Another device deleted this chat."""
    path = _chats_dir() / f"{slug}.json"
    try:
        data = vault.read_json(path)
        _REMOVED[slug] = data.get("messages") if isinstance(data, dict) else None
    except (OSError, ValueError):
        pass
    _remove(path, at)


def list_chats() -> list[dict]:
    """Every saved conversation, newest first."""
    _path()  # triggers the one-time migration
    out: list[dict] = []
    files: dict[Path, dict] = {}
    for item in _chats_dir().glob("*.json"):
        try:
            data = vault.read_json(item)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            files[item] = data
    for name, item in _by_name(files).items():
        data = files[item]
        messages = data.get("messages")
        out.append({
            "name": name,
            "slug": item.stem,
            "saved": str(data.get("saved") or ""),
            "exchanges": len(messages) // 2 if isinstance(messages, list) else 0,
        })
    out.sort(key=lambda c: c["saved"], reverse=True)
    return out


def rename_chat(old: str, new: str) -> str:
    """Rename a saved conversation. Returns '' on success, else the reason."""
    with _LOCK:                                # never while a sync writes the same chat
        return _rename_chat(old, new)


def _rename_chat(old: str, new: str) -> str:
    new = (new or "").strip()
    if not new:
        return "A conversation needs a name."
    source = _path(old)
    target = _chats_dir() / f"{_slug(new)}.json"
    if target.exists() and target != source:
        return f"There is already a conversation called '{new}'."
    if source.exists():
        try:
            data = vault.read_json(source)
            if isinstance(data, dict):
                data["name"] = new
                vault.write_json(target, data)
                if target != source:
                    if source.stem in _SYNCED:
                        _SYNCED.add(target.stem)   # the window still has to take what came
                    _remove(source)            # the copy under the old name goes from the account too
        except (OSError, ValueError) as exc:
            return f"Could not rename it: {exc}"
    if current_name() == old:
        set_current(new)
    return ""


def chat_exists(name: str) -> bool:
    """Is there a saved conversation with this name (or one that shares its file)?"""
    return _path(name).exists()


def free_name(name: str) -> str:
    """`name`, or `name 2`, `name 3`… — whichever has no saved conversation yet."""
    candidate, number = name, 2
    while chat_exists(candidate):
        candidate, number = f"{name} {number}", number + 1
    return candidate


def delete_chat(name: str) -> bool:
    path = _path(name)
    if not path.exists():
        return False
    try:
        _remove(path)
    except OSError:
        return False
    return True


def _same_chat(path: Path, payload: dict) -> bool:
    try:
        old = vault.read_json(path)
    except (OSError, ValueError):
        return False
    return isinstance(old, dict) and {**old, "saved": ""} == {**payload, "saved": ""}


# --- 16.0.4: the same chat continued on more than one device -------------------------------------------

def _turns(messages) -> list[list[dict]]:
    """A question with its answer is one turn: they stay together when two devices' messages are joined."""
    turns: list[list[dict]] = []
    for message in messages if isinstance(messages, list) else []:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "user" or not turns:
            turns.append([])
        turns[-1].append(message)
    return turns


def _key(turn: list[dict]) -> tuple:
    return tuple((str(m.get("role")), str(m.get("content"))) for m in turn)


def _flat(turns) -> list[dict]:
    return [message for turn in turns for message in turn]


def join(mine: list[dict], theirs: list[dict]) -> list[dict]:
    """Every turn of both, once. Theirs first; mine that they don't have go where they were, or at the end."""
    a, b = _turns(mine), _turns(theirs)
    left = [_key(t) for t in b]
    out, run, at = list(b), [], 0
    for turn in a:
        key = _key(turn)
        if key not in left:
            run.append(turn)
            continue
        left.remove(key)
        where = next((i for i in range(at, len(out)) if _key(out[i]) == key), None)
        if where is None:
            continue                           # both have it, in another order
        out[where:where] = run
        at, run = where + len(run) + 1, []
    return _flat(out + run)


def follow(mine: list[dict], theirs: list[dict]) -> list[dict]:
    """Nothing changed here: take theirs, which may end differently (/retry). Only keep the old beginning that
    Windows leaves out of long chats."""
    a, b = _turns(mine), _turns(theirs)
    keys = [_key(t) for t in a]
    if not b:
        return list(mine)
    if _key(b[0]) in keys:
        return _flat(a[:keys.index(_key(b[0]))] + b)
    return join(mine, theirs) if {_key(t) for t in b} & set(keys) else _flat(a + b)


def receive(slug: str, remote: dict, synced: str | None) -> str:
    """Bring a chat from the account into this device's copy without losing a message.

    `synced`: the digest of this chat when it was last the same here and there. Returns the digest to remember;
    when it isn't this device's own, the sync sends the joined chat back up."""
    from .account import _digest

    with _LOCK:
        path = _chats_dir() / f"{slug}.json"
        try:
            local = vault.read_json(path) if path.exists() else None
        except (OSError, ValueError):
            local = None
        theirs_digest = _digest(remote)
        mine = local.get("messages") if isinstance(local, dict) else None
        if not isinstance(mine, list) or not mine:
            result = remote
        elif theirs_digest in (_digest(local), synced):
            return theirs_digest               # the same, or nothing new there: what changed here goes up
        else:
            theirs = remote.get("messages") if isinstance(remote.get("messages"), list) else []
            if _digest(local) == synced:
                messages, newer = follow(mine, theirs), remote
            elif theirs and not {_key(t) for t in _turns(mine)} & {_key(t) for t in _turns(theirs)}:
                _set_apart(path, local)        # two different chats that happen to share a name, like "main"
                messages, newer = theirs, remote
            else:
                messages = join(mine, theirs)
                newer = local if str(local.get("saved") or "") > str(remote.get("saved") or "") else remote
            older = remote if newer is local else local
            result = {**newer, "messages": messages}
            if newer is remote and path.exists():
                for field in ("summary", "instructions"):
                    result[field] = newer.get(field) or older.get(field) or ""
        if result != local or not path.exists():
            vault.write_json(path, result)
            if _path().stem == slug:
                _SYNCED.add(slug)
        # Nothing here that they don't have, apart from the old beginning: no need to send it back.
        theirs = remote.get("messages") if isinstance(remote.get("messages"), list) else []
        known = result.get("messages") or []
        same = all(result.get(k) == remote.get(k) for k in set(result) | set(remote) if k != "messages")
        return _digest(result) if same and theirs and known[-len(theirs):] == theirs else theirs_digest


def _set_apart(path: Path, local: dict) -> None:
    """Keep this device's chat under a name of its own."""
    was_open = _path() == path
    name = free_name(f"{str(local.get('name') or path.stem)[:36]} (this PC)")
    vault.write_json(_chats_dir() / f"{_slug(name)}.json", {**local, "name": name})
    path.unlink(missing_ok=True)
    if was_open:
        set_current(name)


def changed_elsewhere() -> bool:
    """Did the open chat get messages from another device that the window doesn't show yet?"""
    return bool(_SYNCED) and _path().stem in _SYNCED


def taken() -> None:
    """The window now has what is on disk."""
    _SYNCED.discard(_path().stem)


def save(messages: list[dict], mode: str = "", code_mode: bool = False,
         name: str | None = None, summary: str = "", instructions: str = "") -> None:
    """Write the conversation. Best effort — never interrupts the app."""
    locked = False
    try:
        payload = {
            "name": name or current_name(),
            "saved": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "code_mode": code_mode,
            # What trimmed-away turns said, so a restart does not lose it.
            "summary": summary,
            # Standing instructions for this conversation only (/instructions).
            "instructions": instructions,
            "messages": messages[-MAX_SAVED_MESSAGES:],
        }
        _LOCK.acquire()
        locked = True
        path = _path(name)
        if path.stem in _SYNCED and path.exists():
            # Another device added messages that this window hasn't taken yet.
            disk = vault.read_json(path)
            payload["messages"] = join(payload["messages"], disk.get("messages"))[-MAX_SAVED_MESSAGES:]
            payload["summary"] = payload["summary"] or str(disk.get("summary") or "")
        if path.stem in _REMOVED:
            if _REMOVED[path.stem] == payload["messages"]:
                return                          # deleted on another device, and nothing new was said here
            del _REMOVED[path.stem]
        if _same_chat(path, payload):
            return                              # only the time would change; that isn't an edit
        # Sealed with the Windows login when encryption is on (the default).
        vault.write_json(path, payload)
    except (OSError, TypeError, ValueError):
        pass
    finally:
        if locked:
            _LOCK.release()


def load(name: str | None = None) -> tuple[list[dict], str, bool]:
    """Return (messages, mode, code_mode) from a saved conversation."""
    path = _path(name)
    if not path.exists():
        return [], "", False
    try:
        data = vault.read_json(path)
    except (OSError, ValueError):
        return [], "", False
    if not isinstance(data, dict):
        return [], "", False

    messages = data.get("messages")
    if not isinstance(messages, list):
        return [], "", False

    # Only keep well-formed turns; a corrupt file should degrade to "no
    # history" rather than poison the next request.
    clean = [
        m for m in messages
        if isinstance(m, dict)
        and m.get("role") in {"user", "assistant"}
        and isinstance(m.get("content"), str)
    ]
    return clean, str(data.get("mode") or ""), bool(data.get("code_mode"))


def load_summary(name: str | None = None) -> str:
    """The running summary saved with a conversation, or ''."""
    path = _path(name)
    try:
        data = vault.read_json(path)
    except (OSError, ValueError):
        return ""
    return str(data.get("summary") or "") if isinstance(data, dict) else ""


def load_instructions(name: str | None = None) -> str:
    """This conversation's standing instructions, or ''."""
    try:
        data = vault.read_json(_path(name))
    except (OSError, ValueError):
        return ""
    return str(data.get("instructions") or "") if isinstance(data, dict) else ""


def needs_title(name: str) -> bool:
    """Unnamed conversations get a title from their first exchange."""
    return bool(re.fullmatch(r"chat-\d+", name or ""))


def search_all(needle: str, limit: int = 30) -> list[tuple[str, str, str]]:
    """Every saved conversation's matches: (conversation, who, snippet).

    /find only ever searched the conversation on screen. The answer you want
    is usually in another one — which is exactly when you cannot remember
    which.
    """
    needle = needle.strip().lower()
    if not needle:
        return []
    hits: list[tuple[str, str, str]] = []
    for chat in list_chats():
        messages, _mode, _code = load(chat["name"])
        sources = [("summary", load_summary(chat["name"]))] + [
            ("You" if m["role"] == "user" else "JARVIS", m["content"]) for m in messages
        ]
        for who, text in sources:
            low = text.lower()
            at = low.find(needle)
            if at == -1:
                continue
            start = max(0, at - 60)
            snippet = " ".join(text[start:at + len(needle) + 90].split())
            prefix = "…" if start else ""
            hits.append((chat["name"], who, prefix + snippet))
            if len(hits) >= limit:
                return hits
    return hits


def clear(name: str | None = None) -> None:
    path = _path(name)
    try:
        if path.exists():
            _remove(path)
    except OSError:
        pass


def describe_saved(name: str | None = None) -> str:
    """One line about what is on disk, for the startup notice."""
    messages, _mode, _code = load(name)
    if not messages:
        return ""
    exchanges = len(messages) // 2
    where = name or current_name()
    plural = "s" if exchanges != 1 else ""
    return f"{exchanges} earlier exchange{plural} restored from '{where}'"


def export_markdown(messages: list[dict], title: str = "") -> Path:
    """Write the conversation to a Markdown file and return its path."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = get_output_dir().parent / f"jarvis_chat_{stamp}.md"
    path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        f"# {title or 'JARVIS conversation'}",
        "",
        f"*Exported {datetime.now():%d %B %Y at %H:%M}*",
        "",
    ]
    for message in messages:
        who = "You" if message.get("role") == "user" else "JARVIS"
        lines.append(f"### {who}")
        lines.append("")
        lines.append((message.get("content") or "").strip())
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path
