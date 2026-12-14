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
import time
import urllib.error
import urllib.request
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
            detail = exc.read().decode("utf-8", "replace")[:300]
            try:
                parsed = json.loads(detail)
                detail = parsed.get("msg") or parsed.get("message") or parsed.get("error_description") or detail
            except (ValueError, AttributeError):
                pass
            raise AccountError(f"{detail} ({exc.code})") from None
        except OSError as exc:
            raise AccountError(f"Couldn't reach the JARVIS account server: {exc}") from None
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

    def pull(self, since: str) -> list[dict]:
        query = "/rest/v1/vault_items?select=*&order=updated_at.asc"
        if since:
            query += "&updated_at=gt." + urllib.request.quote(since)
        return self._call("GET", query) or []

    def push(self, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        return self._call("POST", "/rest/v1/vault_items", rows,
                          prefer="resolution=merge-duplicates,return=representation") or []


# The JARVIS account server. Both values are public by design (they are in
# every copy of the app); row-level security on the server is what keeps each
# user's rows theirs. The secret service_role key is never in JARVIS.
DEFAULT_URL = "https://frjrcfzrqmheuhihfpmx.supabase.co"
DEFAULT_KEY = "sb_publishable_HQ0QeXySV1VVSvneMB6kPw_fsq_2JmK"


def server() -> Supabase:
    from .config import get_setting

    return Supabase(get_setting("SUPABASE_URL", DEFAULT_URL).strip(),
                    get_setting("SUPABASE_ANON_KEY", DEFAULT_KEY).strip())


# --- the account ------------------------------------------------------------------------------------

class Account:
    """Signed-in state on this device. Works with any object shaped like Supabase."""

    def __init__(self, backend=None):
        self.backend = backend
        self.state = STATE.load()

    def _api(self):
        if self.backend is None:
            self.backend = server()
        return self.backend

    @property
    def signed_in(self) -> bool:
        return bool(self.state.get("user_id") and self.state.get("data_key"))

    @property
    def email(self) -> str:
        return self.state.get("email", "")

    def _save(self) -> None:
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
        self._api().send_code(email, create=True)
        self.state = {"email": email, "pending": "sign_up"}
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
        return recovery

    # sign in on another device
    def sign_in(self, email: str, password: str) -> None:
        email = email.strip().lower()
        keys = derive(email, password)
        self.state = {"email": email}
        try:
            self._session(self._api().sign_in(email, keys.auth))
        except AccountError as exc:
            raise AccountError("Wrong email or password." if "400" in str(exc) else str(exc)) from None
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
        self._save()

    # forgot password: email code → recovery code → new password
    def start_reset(self, email: str) -> None:
        email = email.strip().lower()
        self._api().send_code(email, create=False)
        self.state = {"email": email, "pending": "reset"}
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
        self.state.update({"data_key": b64(data_key), "pending": "", "share_usage": share})
        self._save()
        return recovery

    # --- usage sharing and admins (15.0) ---------------------------------------

    @property
    def share_usage(self) -> bool:
        return bool(self.state.get("share_usage", False))

    def set_share_usage(self, share: bool) -> None:
        """The user's choice, changeable any time; the server only counts when it's on."""
        self.ensure_fresh()
        self._api().set_share_usage(self.state["user_id"], share)
        self.state["share_usage"] = bool(share)
        self._save()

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
        self.ensure_fresh()
        try:
            return self._api().is_admin()
        except AccountError:
            return False

    def admin_usage(self, days: int = 30) -> dict:
        self.ensure_fresh()
        return self._api().admin_usage(days)

    # --- JARVIS 2.5 Lite beta (December 2026) ------------------------------------------------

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

    def _beta25_call(self, body: dict, timeout: float = 170) -> dict:
        """One call to jarvis25. A session the server no longer accepts (401) is refreshed and the call
        tried once more: that happens before the server counts anything, so it can't cost a request."""
        if not self.signed_in:
            raise AccountError("Sign in to your JARVIS account to use JARVIS 2.5 Lite.")
        for attempt in (1, 2):
            try:
                self.ensure_fresh()
            except AccountError as exc:
                if re.search(r"\((400|401|403)\)$", str(exc)) or not self.state.get("refresh_token"):
                    raise AccountError(SESSION_ENDED) from None       # the refresh token is gone or revoked
                raise
            try:
                return self._api().beta25(body, timeout=timeout)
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
        """Pull what changed elsewhere, then push what changed here. Newest wins."""
        if not self.signed_in:
            raise AccountError("Sign in to sync.")
        self.ensure_fresh()
        key = unb64(self.state["data_key"])
        hashes = self.state.setdefault("hashes", {})
        pulled = pushed = 0
        for row in self._api().pull(self.state.get("last_pull", "")):
            slot = f"{row['kind']}:{row['item_id']}"
            try:
                payload = None if row.get("deleted") else open_item(key, row["kind"], row["item_id"],
                                                                     row["ciphertext"], row["nonce"])
            except Exception:
                continue                              # not ours to read (corrupt or a different key)
            if row["kind"] == "keys" and payload is not None:
                payload = local.merge_keys(payload)
            local.write(row["kind"], row["item_id"], payload)
            hashes[slot] = _digest(payload)
            self.state["last_pull"] = max(self.state.get("last_pull", ""), row.get("updated_at", ""))
            pulled += 1
        rows = []
        for kind, item_id, payload in local.items():
            slot = f"{kind}:{item_id}"
            digest = _digest(payload)
            if hashes.get(slot) == digest:
                continue
            ciphertext, nonce = seal_item(key, kind, item_id, payload)
            rows.append({"user_id": self.state["user_id"], "kind": kind, "item_id": item_id,
                         "ciphertext": ciphertext, "nonce": nonce, "deleted": False})
            hashes[slot] = digest
        for row in self._api().push(rows):
            self.state["last_pull"] = max(self.state.get("last_pull", ""), row.get("updated_at", ""))
        pushed = len(rows)
        self._save()
        return {"pulled": pulled, "pushed": pushed}


def _digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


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

    def write(self, kind: str, item_id: str, payload) -> None:
        from . import history, vault

        if kind == "chat" and re.fullmatch(r"[\w\-]{1,120}", item_id):
            path = history._chats_dir() / f"{item_id}.json"
            if payload is None:
                path.unlink(missing_ok=True)
            else:
                vault.write_json(path, payload)
        elif kind == "keys" and isinstance(payload, dict):
            allowed = set(self.key_names())
            updates = {k: str(v) for k, v in payload.items() if k in allowed and str(v).strip()}
            if updates:
                from ui.settings import write_env

                write_env(updates)
                os.environ.update(updates)
