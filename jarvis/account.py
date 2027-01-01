"""JARVIS accounts and end-to-end encrypted sync (15.0).

JARVIS works fully without an account. An account only adds one thing:
your chats and API keys follow you to your other devices (another PC, the
Android app).

Signing up: your email → a 6-digit code sent to it → you create a password.
Signing in elsewhere: email and password.

What the server sees: nothing it can read. Your password never leaves the
device. It is stretched with Argon2id (with your email as the salt, so any
device can do it) into a master key, and two keys are derived from that:

    auth key        what is sent to the server as the "password"
    encryption key  locks a random data key, which encrypts every chat and key

The data key is stored twice on the server, once locked with the encryption
key and once with a recovery code shown to you once at sign-up. Forget the
password and the recovery code still opens everything; lose both and the
synced copy is gone (your local data on each device is untouched).

The Android app does exactly the same steps with the same parameters, so
both read each other's data. The server is Supabase (see supabase/schema.sql).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import functools
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import kit

# Argon2id: 64 MiB, 3 passes, 4 lanes — strong on a PC, still under a second on a phone.
ARGON = {"iterations": 3, "lanes": 4, "memory_cost": 65536}
KDF_NAME = "argon2id-v1"
STATE = kit.Store("account.json", {})
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(Exception):
    """Something the user should read."""


class ServerRefused(AccountError):
    """One of JARVIS's own functions said no: `error` is its code ("limit", "out_of_gpu", …)."""

    def __init__(self, text: str, body: dict):
        super().__init__(text)
        self.body = body
        self.error = str(body.get("error") or "")


class ServerDown(AccountError):
    """The account server didn't answer, or answered that it's down (maintenance, overload).
    Not a refusal: the other JARVIS server can be tried instead (15.1.1)."""


# Statuses that mean the server itself is down. 500 counts for sign-in and the database (a broken
# server); a function's own 503 ({"error": "resting"} from jarvis25) is an answer, not an outage.
_DOWN = {500, 502, 503, 504} | set(range(520, 547))


SESSION_ENDED = "Your JARVIS account sign-in has run out. Sign in again in Settings › Account. (401)"


# --- keys -------------------------------------------------------------------------------------

def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _argon(secret: str, salt: bytes) -> bytes:
    return Argon2id(salt=salt, length=32, **ARGON).derive(secret.encode("utf-8"))


def _hkdf(master: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(master)


def email_salt(email: str) -> bytes:
    """The salt is the email, so every device derives the same keys."""
    return hashlib.sha256(f"jarvis-account-v1|{email.strip().lower()}".encode()).digest()[:16]


@dataclass(frozen=True)
class Keys:
    auth: str          # sent to the server in place of the password
    enc: bytes         # never leaves the device


def derive(email: str, password: str) -> Keys:
    master = _argon(password, email_salt(email))
    return Keys(auth=b64(_hkdf(master, b"jarvis-auth-v1")), enc=_hkdf(master, b"jarvis-enc-v1"))


def wrap(key: bytes, secret: bytes, label: bytes) -> str:
    nonce = os.urandom(12)
    return b64(nonce + AESGCM(key).encrypt(nonce, secret, label))


def unwrap(key: bytes, blob: str, label: bytes) -> bytes:
    raw = unb64(blob)
    return AESGCM(key).decrypt(raw[:12], raw[12:], label)


def new_recovery_code() -> str:
    """24 letters and digits in groups of four, easy to write down."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"         # no 0/O or 1/I to confuse
    raw = "".join(secrets.choice(alphabet) for _ in range(24))
    return "-".join(raw[i:i + 4] for i in range(0, 24, 4))


def _recovery_key(code: str, salt: bytes) -> bytes:
    return _argon(code.replace("-", "").strip().upper(), salt)


def seal_item(data_key: bytes, kind: str, item_id: str, payload) -> tuple[str, str]:
    """(ciphertext, nonce) for one synced thing, bound to its kind and id."""
    nonce = os.urandom(12)
    plain = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return b64(AESGCM(data_key).encrypt(nonce, plain, f"{kind}:{item_id}".encode())), b64(nonce)


def open_item(data_key: bytes, kind: str, item_id: str, ciphertext: str, nonce: str):
    plain = AESGCM(data_key).decrypt(unb64(nonce), unb64(ciphertext), f"{kind}:{item_id}".encode())
    return json.loads(plain.decode("utf-8"))


# --- the server ---------------------------------------------------------------------------------

class Supabase:
    """Supabase's sign-in (GoTrue) and database (PostgREST) over plain HTTPS."""

    def __init__(self, url: str, anon_key: str):
        if not url or not anon_key:
            raise AccountError("JARVIS accounts aren't set up in this copy yet (no Supabase address).")
        self.url = url.rstrip("/")
        self.anon = anon_key
        self.token = ""

    def _call(self, method: str, path: str, body=None, prefer: str = "", timeout: float = 30):
        from . import net

        headers = {"apikey": self.anon, "Content-Type": "application/json"}
        if self.token:                       # a signed-in user's session; the publishable key goes in apikey only
            headers["Authorization"] = f"Bearer {self.token}"
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with net.urlopen(request, timeout=timeout) as reply:
                text = reply.read().decode("utf-8") or "null"
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1000]
            ours = False                     # one of JARVIS's own functions answering with {"error": ...}
            try:
                parsed = json.loads(detail)
                ours = path.startswith("/functions/") and isinstance(parsed, dict) and "error" in parsed
                detail = parsed.get("msg") or parsed.get("message") or parsed.get("error_description") or detail
            except (ValueError, AttributeError):
                pass
            if exc.code in _DOWN and not ours:
                raise ServerDown(f"The JARVIS account server is down right now ({exc.code})") from None
            detail = str(detail)[:300]
            if ours:
                raise ServerRefused(f"{detail} ({exc.code})", parsed) from None
            raise AccountError(f"{detail} ({exc.code})") from None
        except OSError as exc:
            raise ServerDown(f"Couldn't reach the JARVIS account server: {exc}") from None
        return json.loads(text)

    # sign-in
    def send_code(self, email: str, create: bool) -> None:
        self._call("POST", "/auth/v1/otp", {"email": email, "create_user": create})

    def verify_code(self, email: str, code: str) -> dict:
        return self._call("POST", "/auth/v1/verify", {"type": "email", "email": email, "token": code})

    def set_password(self, secret: str) -> None:
        self._call("PUT", "/auth/v1/user", {"password": secret})

    def sign_in(self, email: str, secret: str) -> dict:
        return self._call("POST", "/auth/v1/token?grant_type=password", {"email": email, "password": secret})

    def refresh(self, refresh_token: str) -> dict:
        return self._call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh_token})

    # data
    def get_profile(self, user_id: str) -> dict | None:
        rows = self._call("GET", f"/rest/v1/profiles?user_id=eq.{user_id}&select=*")
        return rows[0] if rows else None

    def put_profile(self, row: dict) -> None:
        self._call("POST", "/rest/v1/profiles", row, prefer="resolution=merge-duplicates")

    # usage sharing (only for accounts that agreed) and the admin dashboard
    def set_share_usage(self, user_id: str, share: bool) -> None:
        self._call("PATCH", f"/rest/v1/profiles?user_id=eq.{user_id}", {"share_usage": bool(share)})

    def log_usage(self, minutes: int, continent: str, platform: str, version: str) -> None:
        self._call("POST", "/rest/v1/rpc/log_usage",
                   {"p_minutes": minutes, "p_continent": continent, "p_platform": platform, "p_version": version})

    def is_admin(self) -> bool:
        return bool(self._call("POST", "/rest/v1/rpc/is_admin", {}))

    def admin_usage(self, days: int = 30) -> dict:
        return self._call("POST", "/rest/v1/rpc/admin_usage", {"p_days": days}) or {}

    # JARVIS 2.5 Lite beta: the jarvis25 function checks the account and the limit, then asks the model.
    def beta25(self, body: dict, timeout: float = 170) -> dict:
        return self._call("POST", "/functions/v1/jarvis25", body, timeout=timeout) or {}

    # The JARVIS engine for the coding agent: a Cloudflare model (Free) or 2.5 Coder (Pro). The server picks.
    def coder(self, body: dict, timeout: float = 170) -> dict:
        return self._call("POST", "/functions/v1/coder", body, timeout=timeout) or {}

    # Pro is only ever a gift from an admin; the server refuses everyone else.
    def gift_pro(self, email: str, days: int | None) -> str | None:
        return self._call("POST", "/rest/v1/rpc/gift_pro", {"p_email": email, "p_days": days})

    def end_pro(self, email: str) -> bool:
        return bool(self._call("POST", "/rest/v1/rpc/end_pro", {"p_email": email}))

    def pro_list(self) -> list[dict]:
        return self._call("POST", "/rest/v1/rpc/pro_list", {}) or []

    # 15.1.1: copy this account onto this server from the other one (see supabase/functions/mirror).
    def mirror(self, token_elsewhere: str, secret: str) -> dict:
        return self._call("POST", "/functions/v1/mirror", {"token": token_elsewhere, "password": secret},
                          timeout=40) or {}

    # Delete this account on this server (supabase/delete_account.sql). Needs a sign-in from the last minutes.
    def delete_account(self) -> None:
        self._call("POST", "/rest/v1/rpc/delete_my_account", {})

    def pull(self, since: str) -> list[dict]:
        query = "/rest/v1/vault_items?select=*&order=updated_at.asc"
        if since:
            query += "&updated_at=gt." + urllib.request.quote(since)
        return self._call("GET", query) or []

    def push_deleted(self, user_id: str, kind: str, item_id: str) -> list[dict]:
        """Delete an item's copy and leave an empty marker, so the other devices delete theirs.
        Two steps on purpose: only a new row gets a new updated_at, and devices pull by updated_at."""
        self._call("DELETE", f"/rest/v1/vault_items?user_id=eq.{user_id}&kind=eq.{kind}&item_id=eq."
                             + urllib.request.quote(item_id, safe=""))
        return self.push([{"user_id": user_id, "kind": kind, "item_id": item_id, "ciphertext": "", "nonce": "",
                           "deleted": True}])

    def push_new(self, rows: list[dict]) -> list[dict]:
        """Add rows that aren't there yet. Returns only the ones that were added."""
        return self._call("POST", "/rest/v1/vault_items", rows,
                          prefer="resolution=ignore-duplicates,return=representation") or [] if rows else []

    def push_edit(self, row: dict, seen: str) -> list[dict]:
        """Change a row, but only the version this device has read. [] when another device was faster."""
        quote = lambda value: urllib.request.quote(value, safe="")      # noqa: E731
        return self._call("PATCH", f"/rest/v1/vault_items?user_id=eq.{row['user_id']}&kind=eq.{row['kind']}"
                          f"&item_id=eq.{quote(row['item_id'])}&updated_at=eq.{quote(seen)}",
                          {k: row[k] for k in ("ciphertext", "nonce", "deleted")},
                          prefer="return=representation") or []

    def push(self, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        return self._call("POST", "/rest/v1/vault_items", rows,
                          prefer="resolution=merge-duplicates,return=representation") or []

    # 15.4.21q2: jobs from the phone (supabase/pclink.sql). Rows are encrypted like vault_items.
    def link_pull(self, parts: tuple[str, ...]) -> list[dict]:
        return self._call("GET", "/rest/v1/pc_link?select=*,age_seconds&order=updated_at.asc&part=in.("
                          + ",".join(parts) + ")", timeout=15) or []

    def link_push(self, rows: list[dict]) -> None:
        self._call("POST", "/rest/v1/pc_link", rows, prefer="resolution=merge-duplicates", timeout=60)

    def link_delete(self, job_id: str, part: str) -> None:
        self._call("DELETE", f"/rest/v1/pc_link?job_id=eq.{urllib.request.quote(job_id)}"
                             f"&part=eq.{urllib.request.quote(part)}", timeout=15)


# The JARVIS account servers. Both values are public by design (they are in
# every copy of the app); row-level security on the server is what keeps each
# user's rows theirs. The secret service_role key is never in JARVIS.
DEFAULT_URL = "https://frjrcfzrqmheuhihfpmx.supabase.co"
DEFAULT_KEY = "sb_publishable_HQ0QeXySV1VVSvneMB6kPw_fsq_2JmK"
# 15.1.1: two servers with the same setup, Tokyo (main) and Ohio (backup). Every account is kept on
# both (the mirror function), and the app switches to the other one when a server is down.
SERVERS = {
    "tokyo": (DEFAULT_URL, DEFAULT_KEY),
    "ohio": ("https://uaxzwhxdeatpderxnhug.supabase.co", "sb_publishable_ZhQs_ijMsvxIx0-IKWXHFQ_6HW3gOk5"),
}
PRIMARY = "tokyo"
LABELS = {"tokyo": "Tokyo", "ohio": "Ohio (backup)", "custom": "your own server"}
# What one server's session is made of; the other server's is kept in state["mirror"].
SESSION_FIELDS = ("user_id", "access_token", "refresh_token", "expires_at", "last_pull", "hashes", "seen", "resynced")
MIRROR_RETRY_SECONDS = 3600


def _custom() -> tuple[str, str] | None:
    """A server set in .env (SUPABASE_URL): that one only, no switching."""
    from .config import get_setting

    url = get_setting("SUPABASE_URL", "").strip()
    if not url or url.rstrip("/") == DEFAULT_URL:
        return None
    return url, get_setting("SUPABASE_ANON_KEY", DEFAULT_KEY).strip()


def server(name: str = PRIMARY) -> Supabase:
    custom = _custom()
    if custom is not None:
        return Supabase(*custom)
    return Supabase(*SERVERS.get(name, SERVERS[PRIMARY]))


def server_names() -> tuple[str, ...]:
    """The servers to try, main first; one name when a custom server is set."""
    return ("custom",) if _custom() is not None else tuple(SERVERS)


def _failover(method):
    """Run an account call; if its server is down and the account is on the other one too,
    switch to that one and run the call once more."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except ServerDown:
            self.state.setdefault("down", {})[self.server_name] = time.time()
            if not self.switch_server():
                raise
            return method(self, *args, **kwargs)
    return wrapper


# One thing at a time uses the saved sign-in: a sync, or the link to the phone. Two at once could
# each renew it, and the one that saved last would keep a sign-in the server had already replaced.
SESSION_LOCK = threading.RLock()
# User ids deleted while JARVIS is running: a sync that was already waiting must not write that sign-in back.
_DELETED: set[str] = set()
DELETE_NOT_NOW = ("Nothing was deleted: your account is on two JARVIS servers and one of them isn't answering. "
                  "Try again in a few minutes.")
DELETE_UNFINISHED = ("Your account is only partly deleted: one JARVIS server stopped answering. "
                     "Delete it again in a few minutes to finish.")
DOWN_SKIP_SECONDS = 300      # a server that just failed isn't asked again for 5 minutes by background sync


# --- the account ------------------------------------------------------------------------------------

class Account:
    """Signed-in state on this device. Works with any object shaped like Supabase."""

    def __init__(self, backend=None, backends: dict | None = None):
        # `backend`: one server, no switching (tests, a custom server). `backends`: {name: server}.
        self.backend = backend
        self.backends = dict(backends or {})
        self.state = STATE.load()

    # --- which server (15.1.1) -----------------------------------------------------------------

    def _names(self) -> tuple[str, ...]:
        if self.backends:
            return tuple(self.backends)
        if self.backend is not None:
            return ("custom",)
        return server_names()

    @property
    def server_name(self) -> str:
        names = self._names()
        name = self.state.get("server") or names[0]
        return name if name in names else names[0]

    def _api(self, name: str | None = None):
        name = name or self.server_name
        if self.backend is not None and not self.backends:
            return self.backend
        if name not in self.backends:
            self.backends[name] = server(name)
        return self.backends[name]

    def _other(self) -> str | None:
        others = [n for n in self._names() if n != self.server_name]
        return others[0] if others else None

    @property
    def server_label(self) -> str:
        return LABELS.get(self.server_name, self.server_name)

    @property
    def backup_ready(self) -> bool:
        """Signed in on both servers, so a server going down switches instead of stopping."""
        return bool((self.state.get("mirror") or {}).get("refresh_token"))

    @property
    def backup_text(self) -> str:
        """One line for the account window: where the account is, and whether the backup is ready."""
        if self._other() is None:
            return f"Server: {self.server_label}"
        other = LABELS.get(self._other(), self._other())
        if self.backup_ready:
            return f"Server: {self.server_label} · backup on {other}, ready"
        if not self.state.get("auth_key"):
            return (f"Server: {self.server_label} · to turn on the backup server, sign out and sign in "
                    "once more")
        return f"Server: {self.server_label} · backup on {other} not reached yet, trying again later"

    def switch_server(self) -> bool:
        """Make the other server's session the active one. False when there is none."""
        mirror = self.state.get("mirror") or {}
        if not mirror.get("refresh_token") or mirror.get("server") not in self._names():
            return False
        current = {f: self.state.get(f) for f in SESSION_FIELDS if f in self.state}
        current["server"] = self.server_name
        for field in SESSION_FIELDS:
            self.state.pop(field, None)
        self.state.update({f: mirror[f] for f in SESSION_FIELDS if f in mirror})
        self.state["server"] = mirror["server"]
        self.state["mirror"] = current
        self.state["switched_at"] = time.time()
        self._save()
        return True

    def _first_answering(self, call):
        """Before signing in: run call(server) on the main server, or on the next one if it's down.
        Remembers which server answered."""
        last: ServerDown | None = None
        for name in self._names():
            try:
                result = call(self._api(name))
            except ServerDown as exc:
                last = exc
                continue
            self.state["server"] = name
            return result
        raise ServerDown("No JARVIS account server is answering right now. Check your internet, "
                         "or try again in a few minutes.") from last

    def mirror_now(self) -> bool:
        """Put this account on the other server too and sign in there. Best effort: never raises."""
        other = self._other()
        secret = self.state.get("auth_key", "")
        self.state["mirror_tried"] = time.time()
        if not other or not secret or not self.signed_in:
            return False
        try:
            self.ensure_fresh()
            self._api(other).mirror(self.state.get("access_token", ""), secret)
            session = self._api(other).sign_in(self.email, secret)
        except Exception as exc:     # noqa: BLE001 — the backup must never break the main sign-in
            self.state["mirror_error"] = str(exc)[:200]
            self._save()
            return False
        old = self.state.get("mirror") or {}
        same = old.get("server") == other
        self.state["mirror"] = {
            "server": other, "user_id": (session.get("user") or {}).get("id", ""),
            "access_token": session.get("access_token", ""), "refresh_token": session.get("refresh_token", ""),
            "expires_at": time.time() + float(session.get("expires_in") or 3600) - 60,
            "last_pull": old.get("last_pull", "") if same else "", "hashes": old.get("hashes", {}) if same else {}}
        self.state.pop("mirror_error", None)
        self._save()
        return True

    def ensure_mirror(self) -> None:
        """Retry the backup now and then when it isn't set up yet (the other server was down)."""
        if self.backup_ready or not self.state.get("auth_key") or not self._other():
            return
        if time.time() - float(self.state.get("mirror_tried", 0)) >= MIRROR_RETRY_SECONDS:
            self.mirror_now()

    @property
    def signed_in(self) -> bool:
        return bool(self.state.get("user_id") and self.state.get("data_key"))

    @property
    def email(self) -> str:
        return self.state.get("email", "")

    def _save(self) -> None:
        if self.state.get("user_id") in _DELETED:
            self.state = {}
        STATE.save(self.state)

    def _session(self, session: dict) -> None:
        user = session.get("user") or {}
        self.state.update({"user_id": user.get("id", self.state.get("user_id", "")),
                           "access_token": session.get("access_token", ""),
                           "refresh_token": session.get("refresh_token", ""),
                           "expires_at": time.time() + float(session.get("expires_in") or 3600) - 60})
        self._api().token = self.state["access_token"]

    # sign up: email → code → password
    def start_sign_up(self, email: str) -> None:
        email = email.strip().lower()
        if not EMAIL.match(email):
            raise AccountError("That doesn't look like an email address.")
        self.state = {"email": email, "pending": "sign_up"}
        self._first_answering(lambda api: api.send_code(email, create=True))
        self._save()

    def confirm_code(self, code: str) -> None:
        code = re.sub(r"\D", "", code or "")
        if len(code) < 6:
            raise AccountError("The code is the 6 digits in the email.")
        self._session(self._api().verify_code(self.email, code))
        self._save()

    def create_password(self, password: str, share_usage: bool = False) -> str:
        """Finish signing up. Returns the recovery code — show it once.
        `share_usage` is the sign-up tick box: off unless the user ticked it."""
        check_password(password)
        keys = derive(self.email, password)
        self._api().set_password(keys.auth)
        self.state["auth_key"] = keys.auth
        data_key = os.urandom(32)
        recovery = new_recovery_code()
        salt = os.urandom(16)
        self._api().put_profile({
            "user_id": self.state["user_id"], "kdf": KDF_NAME,
            "wrapped_key_password": wrap(keys.enc, data_key, b"jarvis-data-key-v1"),
            "wrapped_key_recovery": wrap(_recovery_key(recovery, salt), data_key, b"jarvis-data-key-v1"),
            "recovery_salt": b64(salt), "share_usage": bool(share_usage)})
        self.state.update({"data_key": b64(data_key), "pending": "", "share_usage": bool(share_usage)})
        self._save()
        self.mirror_now()
        return recovery

    # sign in on another device
    def sign_in(self, email: str, password: str) -> None:
        email = email.strip().lower()
        keys = derive(email, password)
        self.state = {"email": email}
        # Each server in turn: one that's down is skipped, and a "wrong password" from one is checked
        # on the other too (an account made while the main server was down lives on the backup first).
        session, wrong, down, other_error = None, False, [], None
        for name in self._names():
            try:
                session = self._api(name).sign_in(email, keys.auth)
            except ServerDown:
                down.append(name)
                continue
            except AccountError as exc:
                if "400" in str(exc):
                    wrong = True
                else:
                    other_error = other_error or exc
                continue
            self.state["server"] = name
            break
        if session is None:
            if wrong and down:
                raise AccountError("Wrong email or password — or this account is on the JARVIS server that's "
                                   "down right now. Try again in a few minutes.")
            if wrong:
                raise AccountError("Wrong email or password.")
            if other_error is not None:
                raise AccountError(str(other_error))
            raise ServerDown("No JARVIS account server is answering right now. Check your internet, "
                             "or try again in a few minutes.")
        self._session(session)
        profile = self._api().get_profile(self.state["user_id"])
        if not profile:
            raise AccountError("This account has no sync data yet. Finish signing up on the first device.")
        try:
            data_key = unwrap(keys.enc, profile["wrapped_key_password"], b"jarvis-data-key-v1")
        except Exception:
            raise AccountError("The password opened the account but not its data. Use your recovery code.") \
                from None
        self.state["data_key"] = b64(data_key)
        self.state["share_usage"] = bool(profile.get("share_usage", False))
        self.state["auth_key"] = keys.auth
        self._save()
        self.mirror_now()

    # forgot password: email code → recovery code → new password
    def start_reset(self, email: str) -> None:
        email = email.strip().lower()
        self.state = {"email": email, "pending": "reset"}
        self._first_answering(lambda api: api.send_code(email, create=False))
        self._save()

    def finish_reset(self, recovery_code: str, new_password: str) -> str:
        """After confirm_code(): unlock with the recovery code, set a new password.
        Returns a NEW recovery code (the old one stops working)."""
        check_password(new_password)
        profile = self._api().get_profile(self.state["user_id"])
        if not profile:
            raise AccountError("No sync data on this account.")
        try:
            data_key = unwrap(_recovery_key(recovery_code, unb64(profile["recovery_salt"])),
                              profile["wrapped_key_recovery"], b"jarvis-data-key-v1")
        except Exception:
            raise AccountError("That recovery code doesn't match.") from None
        keys = derive(self.email, new_password)
        self._api().set_password(keys.auth)
        recovery, salt = new_recovery_code(), os.urandom(16)
        share = bool(profile.get("share_usage", False))       # a password reset never changes the choice
        self._api().put_profile({
            "user_id": self.state["user_id"], "kdf": KDF_NAME,
            "wrapped_key_password": wrap(keys.enc, data_key, b"jarvis-data-key-v1"),
            "wrapped_key_recovery": wrap(_recovery_key(recovery, salt), data_key, b"jarvis-data-key-v1"),
            "recovery_salt": b64(salt), "share_usage": share})
        self.state.update({"data_key": b64(data_key), "pending": "", "share_usage": share, "auth_key": keys.auth})
        self._save()
        self.mirror_now()            # the backup gets the new password too
        return recovery

    # --- usage sharing and admins (15.0) ---------------------------------------

    @property
    def share_usage(self) -> bool:
        return bool(self.state.get("share_usage", False))

    @_failover
    def set_share_usage(self, share: bool) -> None:
        """The user's choice, changeable any time; the server only counts when it's on."""
        self.ensure_fresh()
        self._api().set_share_usage(self.state["user_id"], share)
        self.state["share_usage"] = bool(share)
        self._save()

    @_failover
    def log_usage(self, minutes: int, platform: str = "windows") -> bool:
        """Add `minutes` to today's total — only if signed in and the user agreed.
        Sends minutes, continent (from the time zone), platform and version: nothing else."""
        if not (self.signed_in and self.share_usage):
            return False
        from . import __version__, geo

        self.ensure_fresh()
        self._api().log_usage(int(minutes), geo.continent(), platform, __version__)
        return True

    def is_admin(self) -> bool:
        if not self.signed_in:
            return False
        try:
            return self._is_admin()
        except AccountError:
            return False

    @_failover
    def _is_admin(self) -> bool:
        self.ensure_fresh()
        return self._api().is_admin()

    @_failover
    def admin_usage(self, days: int = 30) -> dict:
        self.ensure_fresh()
        return self._api().admin_usage(days)

    # Pro gifts (admins). No switching to the other server here: a gift belongs on the server that is
    # shown, so if it's down the admin sees that instead.
    def gift_pro(self, email: str, days: int | None) -> str | None:
        """Give `email` Pro for `days` (None: no end date). Returns when it ends, or None."""
        self.ensure_fresh()
        return self._api().gift_pro(email.strip(), days)

    def end_pro(self, email: str) -> bool:
        self.ensure_fresh()
        return self._api().end_pro(email.strip())

    def pro_list(self) -> list[dict]:
        self.ensure_fresh()
        return self._api().pro_list()

    # --- JARVIS's own models (December 2026) -------------------------------------------------

    @property
    def beta25_allowed(self) -> bool:
        """Signed in (email verified by its sign-in code) and usage sharing on. The server checks again."""
        return self.signed_in and self.share_usage

    def ask_beta25(self, messages: list[dict]) -> dict:
        """{'reply', 'remaining', 'limit', 'resets_at'}; a refusal raises AccountError with the server's words."""
        return self._beta25_call({"messages": messages, "mode": "chat"})

    def beta25_status(self) -> dict:
        """{'remaining', 'limit', 'resets_at', 'admin'} without using a request (and without the model)."""
        return self._beta25_call({"action": "status"}, timeout=20)

    def ask_deepdive(self, step: str, dive: str, messages: list[dict]) -> dict:
        """17.0: one of the two steps our model does in a Deep Dive ("plan" or "report"): {'reply', 'remaining',
        'limit'}. The free models can do them too, so this doesn't switch servers either."""
        return self._model_call("beta25", {"mode": "deepdive", "step": step, "dive": dive, "messages": messages}, 170)

    # The coding agent has the normal models behind it, so a slow answer here must not make the whole
    # account switch servers: these two calls don't fail over.
    def ask_coder(self, prompt: str, kind: str = "file") -> dict:
        """{'reply', 'model', 'tokens', 'remaining', 'limit', …}; a refusal raises ServerRefused."""
        return self._model_call("coder", {"prompt": prompt, "kind": kind}, 170)

    def coder_status(self) -> dict:
        """{'tier', 'model', 'ready', 'limit', 'remaining', 'chat_limit', 'pro_until', 'boost_until', …}"""
        return self._model_call("coder", {"action": "status"}, 20)

    @_failover
    def _beta25_call(self, body: dict, timeout: float = 170) -> dict:
        return self._model_call("beta25", body, timeout)

    def _model_call(self, which: str, body: dict, timeout: float) -> dict:
        """One call to jarvis25 or coder. A session the server no longer accepts (401) is refreshed and the call
        tried once more: that happens before the server counts anything, so it can't cost a request."""
        if not self.signed_in:
            raise AccountError("Sign in to your JARVIS account to use JARVIS's own models.")
        for attempt in (1, 2):
            try:
                self.ensure_fresh()
            except AccountError as exc:
                if re.search(r"\((400|401|403)\)$", str(exc)) or not self.state.get("refresh_token"):
                    raise AccountError(SESSION_ENDED) from None       # the refresh token is gone or revoked
                raise
            try:
                return getattr(self._api(), which)(body, timeout=timeout)
            except AccountError as exc:
                if attempt == 1 and str(exc).endswith("(401)"):
                    self.state["expires_at"] = 0                       # this token is dead whatever the clock says
                    continue
                raise
        raise AccountError(SESSION_ENDED)

    def sign_out(self) -> None:
        """Forget the account on this device. Local chats and keys stay."""
        self.state = {}
        self._save()

    def delete_account(self, password: str) -> None:
        """Delete this account on every JARVIS server, for good, then forget it here.
        Local chats and keys stay, as after signing out. Nothing is deleted unless every server answers."""
        with SESSION_LOCK:
            if not self.signed_in:
                raise AccountError("Sign in first.")
            email, secret, current = self.email, derive(self.email, password).auth, self.server_name
            try:
                sessions = {current: self._api(current).sign_in(email, secret)}
            except ServerDown:
                raise AccountError(DELETE_NOT_NOW) from None
            except AccountError as exc:
                if "400" in str(exc):
                    raise AccountError("Wrong password. Nothing was deleted.") from None
                raise
            for name in self._names():
                if name != current:
                    sessions[name] = self._session_for_delete(name, email, secret,
                                                              sessions[current].get("access_token", ""))
            # The server this device is on goes last: if something stops halfway, the password still
            # works here and deleting again finishes the job.
            order = [n for n in self._names() if n != current] + [current]
            for position, name in enumerate(order):
                api = self._api(name)
                api.token = sessions[name].get("access_token", "")
                try:
                    api.delete_account()
                except AccountError as exc:
                    if self._gone(api, email, secret):          # it was deleted, only the answer got lost
                        continue
                    if position:
                        raise AccountError(DELETE_UNFINISHED) from None
                    if isinstance(exc, ServerDown):
                        raise AccountError(DELETE_NOT_NOW) from None
                    raise                                       # the server's own reason (an admin account)
            _DELETED.update(filter(None, ((s.get("user") or {}).get("id") for s in sessions.values())))
            self.state = {}
            self._save()

    def _session_for_delete(self, name: str, email: str, secret: str, token: str) -> dict:
        """A fresh sign-in on the other server. If the account isn't there, or still has an older password,
        the mirror first copies the account over; a copy left behind would be worse than one deleted twice."""
        api = self._api(name)
        try:
            return api.sign_in(email, secret)
        except ServerDown:
            raise AccountError(DELETE_NOT_NOW) from None
        except AccountError as exc:
            if "400" not in str(exc):
                raise
        try:
            api.mirror(token, secret)
            return api.sign_in(email, secret)
        except AccountError:
            raise AccountError(DELETE_NOT_NOW) from None

    @staticmethod
    def _gone(api, email: str, secret: str) -> bool:
        try:
            api.sign_in(email, secret)
        except ServerDown:
            return False
        except AccountError as exc:
            return "400" in str(exc)
        return False

    def ensure_fresh(self) -> None:
        if self.state.get("expires_at", 0) > time.time():
            self._api().token = self.state.get("access_token", "")
            return
        if not self.state.get("refresh_token"):
            raise AccountError("Signed out: sign in again.")
        self._session(self._api().refresh(self.state["refresh_token"]))
        self._save()

    # --- sync ----------------------------------------------------------------------------------

    def sync(self, local: "LocalData") -> dict:
        """Pull what changed elsewhere, then push what changed here. Newest wins.
        15.1.1: on both servers, so whichever one the next device reaches has everything."""
        with SESSION_LOCK:
            return self._sync(local)

    def _sync(self, local: "LocalData") -> dict:
        result = self._sync_active(local)
        self.ensure_mirror()
        other = (self.state.get("mirror") or {}).get("server", "")
        recently_down = time.time() - float((self.state.get("down") or {}).get(other, 0)) < DOWN_SKIP_SECONDS
        if self.backup_ready and not recently_down:
            switched = False
            try:
                switched = self.switch_server()
                if switched:
                    self._sync_one(local)
            except AccountError as exc:
                self.state["mirror_error"] = str(exc)[:200]
                if isinstance(exc, ServerDown):
                    self.state.setdefault("down", {})[self.server_name] = time.time()
            finally:
                if switched:
                    self.switch_server()          # back to the server we were on
                self._save()
        return result

    # --- jobs from the phone (jarvis/pclink.py) ------------------------------------------------

    @_failover
    def link_push(self, rows: list[tuple[str, str, object]]) -> None:
        """(job id, part, payload) rows, each encrypted and bound to its job and part."""
        self.ensure_fresh()
        key, out = unb64(self.state["data_key"]), []
        for job_id, part, payload in rows:
            ciphertext, nonce = seal_item(key, f"pc-{part}", job_id, payload)
            out.append({"user_id": self.state["user_id"], "job_id": job_id, "part": part,
                        "ciphertext": ciphertext, "nonce": nonce})
        self._api().link_push(out)

    @_failover
    def link_pull(self, parts: tuple[str, ...]) -> list[dict]:
        """{'job_id', 'part', 'age', 'payload'}; payload is None when it wasn't written with this account's key."""
        self.ensure_fresh()
        key, out = unb64(self.state["data_key"]), []
        for row in self._api().link_pull(parts):
            try:
                payload = open_item(key, f"pc-{row['part']}", row["job_id"], row["ciphertext"], row["nonce"])
            except Exception:
                payload = None
            out.append({"job_id": row["job_id"], "part": row["part"], "age": row.get("age_seconds") or 0,
                        "payload": payload})
        return out

    @_failover
    def link_delete(self, job_id: str, part: str) -> None:
        self.ensure_fresh()
        self._api().link_delete(job_id, part)

    @_failover
    def _sync_active(self, local: "LocalData") -> dict:
        return self._sync_one(local)

    def _sync_one(self, local: "LocalData") -> dict:
        if not self.signed_in:
            raise AccountError("Sign in to sync.")
        self.ensure_fresh()
        pulled = pushed = 0
        for _ in range(3):
            got, sent, clash = self._round(local)
            pulled, pushed = pulled + got, pushed + sent
            if not clash:
                break                                 # else another device saved the same chat just now: join and retry
        return {"pulled": pulled, "pushed": pushed}

    def _round(self, local) -> tuple[int, int, bool]:
        key = unb64(self.state["data_key"])
        hashes, seen = self.state.setdefault("hashes", {}), self.state.setdefault("seen", {})
        pulled = pushed = 0
        # 16.0.4: once, everything. Before, edits of a chat never showed up as new here.
        incoming = self._api().pull(self.state.get("last_pull", "") if self.state.get("resynced") else "")
        gone = local.deleted()
        here = {f"{k}:{i}": _digest(p) for k, i, p in local.items()} if any(r.get("deleted") for r in incoming) else {}
        for row in incoming:
            slot, at = f"{row['kind']}:{row['item_id']}", row.get("updated_at", "")
            seen[slot], before = at, hashes.get(slot)
            try:
                payload = None if row.get("deleted") else open_item(key, row["kind"], row["item_id"],
                                                                    row["ciphertext"], row["nonce"])
            except Exception:
                continue                              # not ours to read (corrupt or a different key)
            if payload is None:
                # Deleted on another device. A chat changed here since the last sync stays, and goes back up.
                if slot not in here or here[slot] == before:
                    local.delete(row["kind"], row["item_id"], at)
                hashes[slot] = _digest(None)
            elif row["kind"] == "chat":
                digest = _digest(payload)
                if not (row["item_id"] in gone and _stays_deleted(gone[row["item_id"]], payload, digest, before, at)):
                    digest = local.receive(row["item_id"], payload, before)
                hashes[slot] = digest
            else:
                if row["kind"] == "keys":
                    payload = local.merge_keys(payload)
                local.write(row["kind"], row["item_id"], payload)
                hashes[slot] = _digest(payload)
            self.state["last_pull"] = max(self.state.get("last_pull", ""), at)
            pulled += hashes[slot] != before
        self.state["resynced"] = True
        new, edits, digests, present, clash = [], [], {}, set(), False
        for kind, item_id, payload in local.items():
            slot = f"{kind}:{item_id}"
            digests[slot] = _digest(payload)
            present.add(slot)
            if hashes.get(slot) == digests[slot]:
                continue
            ciphertext, nonce = seal_item(key, kind, item_id, payload)
            (edits if slot in seen else new).append(
                {"user_id": self.state["user_id"], "kind": kind, "item_id": item_id,
                 "ciphertext": ciphertext, "nonce": nonce, "deleted": False})
        # Never over something this device hasn't read: a new row only if there is none, an edit only of the version
        # seen. last_pull doesn't move here, or a change another device made in between would be skipped.
        saved = {f"{r['kind']}:{r['item_id']}": r for r in self._api().push_new(new)}
        for row in edits:
            slot = f"{row['kind']}:{row['item_id']}"
            for back in self._api().push_edit(row, seen[slot]):
                saved[slot] = back
        for row in new + edits:
            slot = f"{row['kind']}:{row['item_id']}"
            if slot in saved:
                hashes[slot], seen[slot] = digests[slot], saved[slot].get("updated_at", "")
                pushed += 1
            else:
                seen.pop(slot, None)
                clash = True
        nothing = _digest(None)
        for item_id in local.deleted():               # read again: this includes what another device deleted
            slot = f"chat:{item_id}"
            if slot in present or hashes.get(slot, nothing) == nothing:
                continue                              # it's back on this device, or this server has no copy
            for row in self._api().push_deleted(self.state["user_id"], "chat", item_id):
                seen[slot] = row.get("updated_at", "")
            hashes[slot] = nothing
            pushed += 1
        self._save()
        return pulled, pushed, clash


def _digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _stays_deleted(note: dict, payload, digest: str, synced: str | None, updated_at: str) -> bool:
    """Is this server copy the chat that was deleted, and not one somebody continued on another device since?"""
    if digest in (note.get("digest"), synced):
        return True
    if note.get("at") and updated_at and updated_at <= note["at"]:
        return True
    saved = str(payload.get("saved") or "") if isinstance(payload, dict) else ""
    return bool(note.get("saved")) and saved <= note["saved"]


def check_password(password: str) -> None:
    if len(password or "") < 10:
        raise AccountError("Use at least 10 characters for your JARVIS password.")
    if password.lower() == password and password.isalpha():
        raise AccountError("Mix in a capital letter, a number or a symbol.")


# --- what syncs on this device ------------------------------------------------------------------------

class LocalData:
    """Chats (data/chats/*.json) and the API keys in .env, as sync items."""

    def key_names(self) -> list[str]:
        from . import providers

        names = {getattr(value, "key_env", "") for value in vars(providers).values()}
        names = {n for n in names if isinstance(n, str) and n}
        names.add("FIRECRAWL_API_KEY")
        names.add("CLOUDFLARE_ACCOUNT_ID")      # 15.0.2: with the token, the phone's pictures use Cloudflare FLUX
        return sorted(names)

    def items(self):
        from . import history, vault

        for path in sorted(history._chats_dir().glob("*.json")):
            try:
                yield "chat", path.stem, vault.read_json(path)
            except (OSError, ValueError):
                continue
        from .config import get_setting

        keys = {name: get_setting(name, "").strip() for name in self.key_names()}
        keys = {k: v for k, v in keys.items() if v}
        if keys:
            yield "keys", "keys", keys

    def merge_keys(self, remote: dict) -> dict:
        """Keys from elsewhere fill gaps; a key set on this device is never replaced."""
        from .config import get_setting

        merged = dict(remote)
        for name in self.key_names():
            mine = get_setting(name, "").strip()
            if mine:
                merged[name] = mine
        return merged

    def deleted(self) -> dict[str, dict]:
        """Chats deleted on this device, or on another one that told us: {item id: note}."""
        from . import history

        return history.deleted_chats()

    def receive(self, item_id: str, payload, synced: str | None) -> str:
        """A chat from the account, joined with this device's copy. Returns the digest to remember."""
        from . import history

        if not re.fullmatch(r"[\w\-]{1,120}", item_id) or not isinstance(payload, dict):
            return _digest(payload)
        return history.receive(item_id, payload, synced)

    def delete(self, kind: str, item_id: str, at: str) -> None:
        from . import history

        if kind == "chat" and re.fullmatch(r"[\w\-]{1,120}", item_id):
            history.removed_elsewhere(item_id, at)

    def write(self, kind: str, item_id: str, payload) -> None:
        from . import history, vault

        if kind == "chat" and re.fullmatch(r"[\w\-]{1,120}", item_id):
            vault.write_json(history._chats_dir() / f"{item_id}.json", payload)
        elif kind == "keys" and isinstance(payload, dict):
            allowed = set(self.key_names())
            updates = {k: str(v) for k, v in payload.items() if k in allowed and str(v).strip()}
            if updates:
                from ui.settings import write_env

                write_env(updates)
                os.environ.update(updates)
