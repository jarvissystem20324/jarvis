"""15.0: JARVIS accounts and end-to-end encrypted sync. A fake Supabase stands
in for the real one, so nothing leaves the machine — and the tests check what
the server would see: never the password, never a readable chat or key."""

from __future__ import annotations

import itertools
import json

import pytest

from jarvis import account


class FakeSupabase:
    """Just enough of Supabase: codes, password sign-in, profiles, vault rows."""

    def __init__(self):
        self.token = ""
        self.users: dict[str, dict] = {}     # email → {id, secret}
        self.codes: dict[str, str] = {}
        self.profiles: dict[str, dict] = {}
        self.items: dict[tuple, dict] = {}
        self.clock = itertools.count(1)
        self.signed: str = ""

    def _session(self, email):
        self.signed = email
        return {"access_token": f"tok-{email}", "refresh_token": f"ref-{email}", "expires_in": 3600,
                "user": {"id": self.users[email]["id"]}}

    def send_code(self, email, create):
        if email not in self.users:
            if not create:
                raise account.AccountError("no such user (400)")
            self.users[email] = {"id": f"user-{len(self.users) + 1}", "secret": None}
        self.codes[email] = "123456"

    def verify_code(self, email, code):
        if self.codes.get(email) != code:
            raise account.AccountError("Token has expired or is invalid (403)")
        return self._session(email)

    def set_password(self, secret):
        self.users[self.signed]["secret"] = secret

    def sign_in(self, email, secret):
        user = self.users.get(email)
        if not user or user["secret"] != secret:
            raise account.AccountError("Invalid login credentials (400)")
        return self._session(email)

    def refresh(self, token):
        return self._session(token.removeprefix("ref-"))

    def get_profile(self, user_id):
        return self.profiles.get(user_id)

    def put_profile(self, row):
        self.profiles[row["user_id"]] = dict(row)

    # 15.0: like the real database functions — consent checked on the server.
    admins: set = set()

    def _me(self):
        return self.users[self.signed]["id"]

    def set_share_usage(self, user_id, share):
        assert user_id == self._me()                       # row policy: only your own profile
        self.profiles[user_id]["share_usage"] = bool(share)

    def log_usage(self, minutes, continent, platform, version):
        self.usage = getattr(self, "usage", [])
        if not self.profiles.get(self._me(), {}).get("share_usage"):
            return                                           # log_usage(): no consent, nothing recorded
        self.usage.append({"user": self._me(), "minutes": min(max(minutes, 0), 10), "continent": continent,
                           "platform": platform, "version": version})

    def is_admin(self):
        return self._me() in self.admins

    def admin_usage(self, days=30):
        if self._me() not in self.admins:
            raise account.AccountError("admins only (400)")
        usage = getattr(self, "usage", [])
        return {"accounts": len(self.users), "hours": round(sum(u["minutes"] for u in usage) / 60, 1),
                "by_continent": [{"continent": c, "hours": round(sum(u["minutes"] for u in usage
                                                                   if u["continent"] == c) / 60, 1), "users": 1}
                                 for c in sorted({u["continent"] for u in usage})]}

    def pull(self, since):
        return sorted((dict(r) for r in self.items.values() if r["updated_at"] > since),
                      key=lambda r: r["updated_at"])

    def push_deleted(self, user_id, kind, item_id):
        self.items.pop((user_id, kind, item_id), None)
        return self.push([{"user_id": user_id, "kind": kind, "item_id": item_id, "ciphertext": "", "nonce": "",
                           "deleted": True}])

    def push_new(self, rows):
        return self.push([r for r in rows if (r["user_id"], r["kind"], r["item_id"]) not in self.items])

    def push_edit(self, row, seen):
        there = self.items.get((row["user_id"], row["kind"], row["item_id"]))
        return self.push([row]) if there and there["updated_at"] == seen else []

    def push(self, rows):
        out = []
        for row in rows:
            row = dict(row, updated_at=f"2026-12-08T00:00:{next(self.clock):04d}")
            self.items[(row["user_id"], row["kind"], row["item_id"])] = row
            out.append(row)
        return out


class FakeLocal:
    def __init__(self, chats=None, keys=None):
        self.chats = dict(chats or {})
        self.keys = dict(keys or {})

    def items(self):
        for name, data in sorted(self.chats.items()):
            yield "chat", name, data
        if self.keys:
            yield "keys", "keys", dict(self.keys)

    def merge_keys(self, remote):
        return {**remote, **self.keys}

    def deleted(self):
        return {}

    def delete(self, kind, item_id, at):
        self.chats.pop(item_id, None)

    def receive(self, item_id, payload, synced):
        self.chats[item_id] = payload
        return account._digest(payload)

    def write(self, kind, item_id, payload):
        if kind == "chat":
            self.chats[item_id] = payload
        elif kind == "keys":
            self.keys.update(payload)


@pytest.fixture
def device(base, monkeypatch):
    """Each call is a separate device with its own local account state."""
    stores = {}

    def make(name, server):
        stores[name] = account.kit.Store(f"account-{name}.json", {})
        monkeypatch.setattr(account, "STATE", stores[name])
        return account.Account(server)

    return make


def sign_up(server, device_factory, name="pc", email="ada@example.com", password="Correct-Horse-9"):
    acct = device_factory(name, server)
    acct.start_sign_up(email)
    acct.confirm_code("123 456")
    recovery = acct.create_password(password)
    return acct, recovery


def test_sign_up_is_email_then_code_then_password(device):
    server = FakeSupabase()
    acct, recovery = sign_up(server, device)
    assert acct.signed_in and acct.email == "ada@example.com"
    assert len(recovery.replace("-", "")) == 24
    stored = server.users["ada@example.com"]["secret"]
    assert stored and stored != "Correct-Horse-9"           # the server never sees the password
    profile = server.profiles["user-1"]
    assert "Correct-Horse-9" not in json.dumps(profile)


def test_the_wrong_code_is_refused(device):
    server = FakeSupabase()
    acct = device("pc", server)
    acct.start_sign_up("ada@example.com")
    with pytest.raises(account.AccountError):
        acct.confirm_code("000000")


def test_weak_passwords_and_bad_emails_are_refused(device):
    server = FakeSupabase()
    acct = device("pc", server)
    with pytest.raises(account.AccountError, match="email"):
        acct.start_sign_up("not-an-email")
    acct.start_sign_up("ada@example.com")
    acct.confirm_code("123456")
    with pytest.raises(account.AccountError, match="10 characters"):
        acct.create_password("short")


def test_chats_and_keys_sync_encrypted_to_another_device(device):
    server = FakeSupabase()
    pc, _ = sign_up(server, device)
    pc_data = FakeLocal(chats={"main": {"messages": [{"role": "user", "content": "secret plans"}]}},
                        keys={"GROQ_API_KEY": "gsk_example_value"})
    assert pc.sync(pc_data) == {"pulled": 0, "pushed": 2}
    on_server = json.dumps(list(server.items.values()))
    assert "secret plans" not in on_server and "gsk_example_value" not in on_server   # ciphertext only

    phone = device("phone", server)
    phone.sign_in("ada@example.com", "Correct-Horse-9")
    phone_data = FakeLocal()
    result = phone.sync(phone_data)
    assert result["pulled"] == 2
    assert phone_data.chats["main"]["messages"][0]["content"] == "secret plans"
    assert phone_data.keys["GROQ_API_KEY"] == "gsk_example_value"


def test_a_key_set_on_this_device_is_never_replaced(device):
    server = FakeSupabase()
    pc, _ = sign_up(server, device)
    pc.sync(FakeLocal(keys={"GROQ_API_KEY": "from-the-pc"}))
    phone = device("phone", server)
    phone.sign_in("ada@example.com", "Correct-Horse-9")
    phone_data = FakeLocal(keys={"GROQ_API_KEY": "set-on-the-phone"})
    phone.sync(phone_data)
    assert phone_data.keys["GROQ_API_KEY"] == "set-on-the-phone"


def test_a_wrong_password_signs_nothing_in(device):
    server = FakeSupabase()
    sign_up(server, device)
    other = device("phone", server)
    with pytest.raises(account.AccountError, match="Wrong email or password"):
        other.sign_in("ada@example.com", "Wrong-Password-1")
    assert not other.signed_in


def test_forgot_password_with_the_recovery_code_keeps_the_data(device):
    server = FakeSupabase()
    pc, recovery = sign_up(server, device)
    pc.sync(FakeLocal(chats={"main": {"messages": [{"role": "user", "content": "hello"}]}}))

    phone = device("phone", server)
    phone.start_reset("ada@example.com")
    phone.confirm_code("123456")
    with pytest.raises(account.AccountError, match="recovery code"):
        phone.finish_reset("AAAA-BBBB-CCCC-DDDD-EEEE-FFFF", "New-Password-22")
    new_recovery = phone.finish_reset(recovery, "New-Password-22")
    assert new_recovery != recovery
    data = FakeLocal()
    phone.sync(data)
    assert data.chats["main"]["messages"][0]["content"] == "hello"

    third = device("laptop", server)
    with pytest.raises(account.AccountError):
        third.sign_in("ada@example.com", "Correct-Horse-9")        # the old password no longer works
    third.sign_in("ada@example.com", "New-Password-22")
    assert third.signed_in


def test_a_tampered_item_is_skipped_not_trusted(device):
    server = FakeSupabase()
    pc, _ = sign_up(server, device)
    pc.sync(FakeLocal(chats={"main": {"messages": []}}))
    row = next(iter(server.items.values()))
    row["ciphertext"] = account.b64(b"x" * 40)
    phone = device("phone", server)
    phone.sign_in("ada@example.com", "Correct-Horse-9")
    data = FakeLocal()
    assert phone.sync(data)["pulled"] == 0 and data.chats == {}


def test_both_devices_derive_the_same_keys_from_email_and_password():
    a = account.derive("Ada@Example.com ", "Correct-Horse-9")
    b = account.derive("ada@example.com", "Correct-Horse-9")
    assert a == b and a.auth and len(a.enc) == 32
    assert account.derive("ada@example.com", "Other-Pass-99") != a


def test_without_supabase_set_up_it_says_so():
    with pytest.raises(account.AccountError, match="aren't set up"):
        account.Supabase("", "")


def test_the_built_in_server_is_public_values_only():
    assert account.DEFAULT_URL.startswith("https://") and account.DEFAULT_KEY.startswith("sb_publishable_")
    assert "service_role" not in account.DEFAULT_KEY and "secret" not in account.DEFAULT_KEY


def test_local_data_lists_the_real_key_names(base):
    names = account.LocalData().key_names()
    assert "GROQ_API_KEY" in names and "OPENROUTER_API_KEY" in names and "FIRECRAWL_API_KEY" in names


# --- the window -------------------------------------------------------------------------------------

from tests.test_gui import _display_available, app  # noqa: E402,F401


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_account_window_walks_through_sign_up(app, device, monkeypatch):
    from ui.accountui import AccountWindow
    from ui.app import COLORS

    server = FakeSupabase()
    device("pc", server)
    monkeypatch.setattr(account, "server", lambda *a: server)
    window = AccountWindow(app, COLORS)
    app.update()
    def texts():
        out = []
        for w in window.body.winfo_children():
            try:
                out.append(str(w.cget("text")))
            except Exception:
                pass
        return " ".join(out)
    assert "Create an account" in texts()
    window.sign_up_email()
    assert "Send code" in texts()
    window.acct.start_sign_up("ada@example.com")
    window.code_screen("sign_up")
    assert "ada@example.com" in texts()
    window.acct.confirm_code("123456")
    window.password_screen()
    code = window.acct.create_password("Correct-Horse-9")
    window.recovery_screen(code)
    assert "recovery code" in texts().lower()
    window.signed_in()
    assert "Signed in as ada@example.com" in texts() and "Sync now" in texts()
    window.destroy()


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_settings_offers_the_account(app):
    from ui.app import COLORS
    from ui.settings import SettingsWindow

    window = SettingsWindow(app, COLORS)
    app.update()
    assert "JARVIS account" in window.account_label.cget("text")
    window.destroy()


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_auto_sync_runs_only_when_signed_in(app, monkeypatch):
    calls = []
    monkeypatch.setattr(account.Account, "sync", lambda self, local: calls.append(1) or {"pulled": 0, "pushed": 0})
    monkeypatch.setattr(account.Account, "signed_in", property(lambda self: False))
    app._auto_sync()
    assert calls == []                                    # no account: nothing happens
    monkeypatch.setattr(account.Account, "signed_in", property(lambda self: True))
    app._syncing = False
    app._auto_sync()
    import time as _t

    for _ in range(50):
        if calls:
            break
        _t.sleep(0.05)
    assert calls == [1]
