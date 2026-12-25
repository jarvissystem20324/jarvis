"""JARVIS 2.5 Lite beta: our own model, reached through the JARVIS account server.

The app never talks to the model directly. It sends the conversation to the Supabase function
jarvis25 with the user's session; the server checks the account (signed in, email verified,
usage sharing on) and the questions left in these 2 hours (it sets how many: Free or Pro), and keeps
the model's key. A failed answer isn't counted. Not for Code mode: the coding agent has its own
models, see coder25.py.
"""

from __future__ import annotations

import re
from datetime import datetime

from . import account

LIMIT = 2            # what Free gets, until the server says what this account gets
NOT_ALLOWED = ("JARVIS 2.5 Lite is a beta for JARVIS accounts. Sign in, then turn on usage sharing in "
               "Settings › Account, and it appears in the mode picker.")
NO_CODE = "JARVIS 2.5 Lite (beta) is for chat. Code mode works with the other modes: pick Mid or Max."
SIGN_IN_AGAIN = "Your JARVIS account sign-in has run out. Sign in again in Settings › Account."
TOO_SLOW = "JARVIS 2.5 Lite didn't answer in time. Try again in a few minutes, or ask for something shorter."
NO_ANSWER = "JARVIS 2.5 Lite didn't answer. Your question wasn't counted."

# Same limits as the server (jarvis25 MAX_MESSAGES / MAX_CHARS): no point sending more.
MAX_MESSAGES = 12
MAX_CHARS = 12000

# What the server said last, for the mode picker:
# {"remaining": int, "limit": int, "resets_at": "iso" or None, "admin": bool}.
LAST: dict = {}


def limit() -> int:
    """Questions per 2 hours for this account."""
    return int(LAST.get("limit") or LIMIT)


_CODE = re.compile(r"^(.*) \((\d{3})\)$", re.S)


def _split(error: str) -> tuple[str, int]:
    """'words (429)' → ('words', 429); anything else → (error, 0). Only a real HTTP status is cut off."""
    found = _CODE.match(error)
    return (found.group(1), int(found.group(2))) if found else (error, 0)


def _text(content) -> str:
    """A message's words: plain text, or the text parts of a message that also carried a picture."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content
                         if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))
    return ""


def conversation(history: list[dict], message: str) -> list[dict]:
    """What goes to the server: the recent user/assistant turns (never system or tool messages),
    starting on a user turn, then the new message. Extra context sits before the question, so a
    message that is too long loses its beginning, never the question."""
    turns = [{"role": m["role"], "content": _text(m.get("content")).strip()} for m in history
             if m.get("role") in ("user", "assistant") and not m.get("tool_calls")]
    turns = [t for t in turns if t["content"]][-(MAX_MESSAGES - 1):]
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    return turns + [{"role": "user", "content": message.strip()[-MAX_CHARS:]}]


def allowed() -> bool:
    try:
        return account.Account().beta25_allowed
    except Exception:
        return False


def resets_at_local(iso: str | None) -> str:
    """'14:32' in the computer's time zone, or '' when unknown."""
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return ""


def status_line() -> str:
    """'1 of 2 left · more at 14:32', or the plain blurb when nothing is known yet."""
    if LAST.get("admin"):
        return "Our own model · beta · admin, not counted"
    if "remaining" not in LAST:
        return f"Our own model · beta · {limit()} questions every 2 hours"
    left, iso = LAST["remaining"], LAST.get("resets_at")
    try:
        over = bool(iso) and datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() <= datetime.now().timestamp()
    except ValueError:
        over = False
    if over:                                   # the window has ended since the server said so
        return f"Our own model · beta · {limit()} of {limit()} left"
    when = resets_at_local(iso)
    line = f"Our own model · beta · {left} of {limit()} left"
    return line + (f" · more at {when}" if when and left < limit() else "")


def _remember(answer: dict) -> None:
    if answer.get("limit"):
        LAST["limit"] = max(int(answer["limit"]), 1)
    if "remaining" in answer:
        LAST.update({"remaining": max(int(answer.get("remaining") or 0), 0),
                     "resets_at": answer.get("resets_at"), "admin": bool(answer.get("admin"))})


def refresh_status() -> str:
    """Ask the server what's left (no request used, no model). Network: call it off the UI thread.
    Returns the new status line; on any failure the old one."""
    try:
        acct = account.Account()
        if acct.beta25_allowed:
            _remember(acct.beta25_status())
    except Exception:
        pass
    return status_line()


def ask(history: list[dict], message: str, code_mode: bool = False) -> tuple[str | None, str]:
    """(reply, '') on success, or (None, a message for the user).
    Asking for code in plain chat is fine; only Code mode (and the agent, which never comes here) is refused."""
    if code_mode:
        return None, NO_CODE
    acct = account.Account()
    if not acct.beta25_allowed:
        return None, NOT_ALLOWED
    try:
        answer = acct.ask_beta25(conversation(history, message))
    except account.AccountError as exc:
        text, status = _split(str(exc))
        if status == 401:
            return None, SIGN_IN_AGAIN
        if status == 429:
            LAST.update({"remaining": 0, "admin": False})
            try:                                # the refusal doesn't say when more come; the status does
                _remember(acct.beta25_status())
            except Exception:
                pass
        if (status >= 500 and status != 503) or (not status and "timed out" in text.lower()):
            return None, TOO_SLOW               # the platform cut the call off, or the wait ran out here
        return None, text
    if not isinstance(answer, dict):
        return None, NO_ANSWER
    _remember(answer)
    reply = str(answer.get("reply") or "").strip()
    return (reply, "") if reply else (None, NO_ANSWER)
