"""The JARVIS engine: the coding models behind the coding agent (/agent, /fix, the Code tab).

Signed-in accounts with usage sharing on get a coding model on Cloudflare; Pro accounts, which only an
admin can gift, get JARVIS 2.5 Coder when it's switched on. The answer always names the model. The server (Supabase function coder) decides which one, keeps
the daily limit and holds the model's key. Whenever ours can't do a step (limit reached, today's
free GPU time used up, not switched on, too long, no internet), ask() says why and the agent
carries on with the normal free models, so nobody is ever blocked.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from . import account, redact

MAX_PROMPT = 24_000          # characters, as on the server: longer steps go straight to the normal models
ALWAYS = "jarvis"            # JARVIS_AGENT_MODEL=jarvis: our model first, whatever else is set up
SETTING = "JARVIS_OWN_CODER" # the "JARVIS engine" button: on, off, or blank for automatic

# The server's refusals in the words shown after a job, and how long to leave our model alone after one.
_WHY = {
    "limit": ("today's allowance is used up", 0),                    # until resets_at
    "out_of_gpu": ("today's free GPU time is used up", 30 * 60),
    "not_ready": ("it isn't switched on yet", 60 * 60),
    "resting": ("it didn't answer", 5 * 60),
    "too_long": ("this step was too long for it", 0),
    "cut_off": ("the file was too long for it", 0),
    "share_usage": ("usage sharing is off", 10 * 60),
}
_OTHER = ("it couldn't be reached", 5 * 60)

STATUS: dict = {}            # what the server said last (see account.coder_status)
_skip = {"until": 0.0, "why": "", "account": ""}
_lock = threading.Lock()


def reset() -> None:
    """Forget what the server said (tests, signing in or out)."""
    with _lock:
        STATUS.clear()
        _skip.update(until=0.0, why="", account="")


def _setting() -> str:
    from .config import get_setting

    return get_setting(SETTING, "").strip().lower()


def chosen() -> bool:
    """The user pressed the button themselves: our engine comes before their own model and an agent team's lead."""
    return _setting() == "on"


def retry() -> None:
    """Forget a refusal, so the next step asks our model again."""
    with _lock:
        _skip.update(until=0.0, why="", account="")


def wanted() -> bool:
    """Should the agent try our model first? What the button says; untouched, yes for accounts that may
    use it, unless the user picked another model for the agent or has their own key for the usual one."""
    from . import modes, providers
    from .config import get_setting

    try:
        if not account.Account().beta25_allowed:
            return False
    except Exception:
        return False
    if _setting() in {"on", "off"}:
        return _setting() == "on"
    picked = get_setting(modes.AGENT_ENV, "").strip().lower()
    if picked:
        return picked == ALWAYS
    usual = modes.parse_targets(modes.AGENT_DEFAULT)
    return not any(name in providers.BY_NAME and providers.has_key(providers.BY_NAME[name]) for name, _m in usual)


def name() -> str:
    """The model this account gets, as far as we know yet."""
    return str(STATUS.get("model") or "The JARVIS engine")


def _seconds_until(iso) -> float:
    try:
        return max(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() - time.time(), 60.0)
    except ValueError:
        return 30 * 60.0


def _pause(why: str, seconds: float, who: str) -> None:
    if seconds > 0:
        with _lock:
            _skip.update(until=time.monotonic() + seconds, why=why, account=who)


def ask(prompt: str, kind: str = "file") -> tuple[str | None, str, str]:
    """`kind`: "plan" for a short answer, "file" for a whole file.
    (answer, 'Qwen2.5 Coder on Cloudflare', '') or (None, model name, why not). Never raises."""
    if len(prompt) > MAX_PROMPT:
        return None, name(), _WHY["too_long"][0]
    who = ""
    try:
        acct = account.Account()
        who = str(acct.state.get("user_id", ""))
        with _lock:
            if _skip["account"] == who and time.monotonic() < _skip["until"]:
                return None, name(), _skip["why"]
        # Keys, passwords, emails and phone numbers leave as placeholders, as for every other model.
        redactor = redact.Redactor() if redact.enabled() else None
        sent = redactor.mask(prompt) if redactor else prompt
        if redactor and redactor.total:
            sent = f"{redact.NOTE}\n\n{sent}"
        if len(sent) > MAX_PROMPT:
            return None, name(), _WHY["too_long"][0]
        answer = acct.ask_coder(sent, kind)
    except account.ServerRefused as exc:
        if exc.body.get("limit"):
            STATUS.update({k: exc.body[k] for k in ("limit", "remaining", "resets_at") if k in exc.body})
        why, pause = _WHY.get(exc.error, _OTHER)
        _pause(why, _seconds_until(exc.body.get("resets_at")) if exc.error == "limit" else pause, who)
        return None, name(), why
    except Exception:
        _pause(*_OTHER, who)
        return None, name(), _OTHER[0]
    reply = str(answer.get("reply") or "").strip() if isinstance(answer, dict) else ""
    if not reply:
        return None, name(), _WHY["resting"][0]
    STATUS.update({k: answer[k] for k in ("model", "tier", "limit", "remaining", "resets_at") if k in answer})
    return (redactor.restore(reply) if redactor else reply), name(), ""


def refresh() -> dict:
    """Ask the server for this account's plan (no tokens used). Network: off the UI thread. {} if it can't."""
    try:
        acct = account.Account()
        if not acct.signed_in:
            reset()
            return {}
        answer = acct.coder_status()
    except Exception:
        return {}
    if isinstance(answer, dict) and answer.get("tier"):
        STATUS.clear()
        STATUS.update(answer)
        return dict(answer)
    return {}


def day(iso) -> str:
    """'15 January' (with the year when it isn't this one) in local time, or ''."""
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    text = f"{when.day} {when.strftime('%B')}"
    return text if when.year == datetime.now().year else f"{text} {when.year}"


def plan_text(status: dict) -> str:
    """The account window's lines about the plan."""
    tier = status.get("tier")
    if not tier:
        return ""
    if tier == "admin":
        head = "Plan: Admin (nothing is counted)"
    elif tier == "pro":
        until = day(status.get("pro_until"))
        head = "Plan: Pro, a gift" + (f" until {until}" if until else "")
    else:
        head = "Plan: Free"
        if status.get("boost_until"):
            # The doubling ends as this moment begins, so the last day is the one before it.
            last = datetime.fromisoformat(str(status["boost_until"]).replace("Z", "+00:00")).timestamp() - 60
            head += f" · double usage until {day(datetime.fromtimestamp(last).astimezone().isoformat())}"
    lines = [head, f"JARVIS 2.5 Lite: {status.get('chat_limit', 2)} questions every 2 hours"]
    if tier in {"pro", "admin"}:
        lines.append("Deep Dive: 2 a day")
    limit, left = int(status.get("limit") or 0), int(status.get("remaining") or 0)
    if not status.get("ready"):
        lines.append(f"Coding agent: {status.get('model')} is coming soon; the normal free models do the work for now")
    elif not status.get("sharing"):
        lines.append(f"Coding agent: turn on usage sharing below to use {status.get('model')}")
    elif tier == "admin":
        lines.append(f"Coding agent: {status.get('model')}")
    else:
        lines.append(f"Coding agent: {status.get('model')} · {left:,} of {limit:,} tokens left today")
    return "\n".join(lines)
