"""15.1.1: two JARVIS account servers (Tokyo and Ohio) and switching between them.

Two fake servers stand in for the real ones; "taking Tokyo down" makes every call to it fail the way
a real outage does (ServerDown). Nothing leaves the machine.
"""

from __future__ import annotations

import io
import urllib.error

import pytest

from jarvis import account
from tests.test_account import FakeLocal, FakeSupabase

PASSWORD = "Correct-Horse-9"


class Server:
    """A fake server that can be taken down, with the mirror function of the real ones."""

    def __init__(self, name):
        self.name, self.real, self.down, self.peer = name, FakeSupabase(), False, None
        self.real.admins = set()

    def __getattr__(self, attr):
        target = getattr(self.real, attr)
        if not callable(target):
            return target

        def call(*args, **kwargs):
            if self.down:
                raise account.ServerDown(f"{self.name} is down (503)")
            return target(*args, **kwargs)
        return call

    def mirror(self, token, secret):
        """Like supabase/functions/mirror: ask the peer who the token is, then copy the account here."""
        if self.down:
            raise account.ServerDown(f"{self.name} is down (503)")
        if self.peer.down:
            raise account.AccountError("The other JARVIS server didn't answer. (502)")
        email = token.removeprefix("tok-")
        theirs = self.peer.real.users.get(email)
        if not theirs:
            raise account.AccountError("That sign-in isn't valid on the other server. (401)")
        mine = self.real.users.setdefault(email, {"id": f"{self.name}-user-{len(self.real.users) + 1}"})
        mine["secret"] = secret
        profile = self.peer.real.profiles.get(theirs["id"])
        if profile:
            self.real.profiles[mine["id"]] = dict(profile, user_id=mine["id"])
        if theirs["id"] in self.peer.real.admins:
            self.real.admins.add(mine["id"])
        return {"ok": True}


@pytest.fixture
def servers():
    tokyo, ohio = Server("tokyo"), Server("ohio")
    tokyo.peer, ohio.peer = ohio, tokyo
    return {"tokyo": tokyo, "ohio": ohio}


@pytest.fixture
def device(base, monkeypatch, servers):
    def make(name):
        monkeypatch.setattr(account, "STATE", account.kit.Store(f"account-{name}.json", {}))
        return account.Account(backends=servers)
    return make


def sign_up(acct, email="ada@example.com", share=False):
    acct.start_sign_up(email)
    acct.confirm_code("123456")
    return acct.create_password(PASSWORD, share_usage=share)


def test_signing_up_puts_the_account_on_both_servers(device, servers):
    pc = device("pc")
    sign_up(pc)
    assert pc.server_name == "tokyo" and pc.backup_ready
    assert "ada@example.com" in servers["ohio"].real.users
    assert servers["ohio"].real.profiles                        # the encrypted key blobs went with it


def test_sync_carries_on_through_an_outage_and_reaches_both(device, servers):
    pc = device("pc")
    sign_up(pc)
    local = FakeLocal(chats={"first": {"text": "hello"}}, keys={"GROQ_API_KEY": "gsk_test"})
    pc.sync(local)
    assert servers["tokyo"].real.items and servers["ohio"].real.items      # both servers have it

    servers["tokyo"].down = True
    local.chats["during"] = {"text": "written while Tokyo was down"}
    pc.sync(local)                                              # no error: it switched
    assert pc.server_name == "ohio"
    assert any(k[2] == "during" for k in servers["ohio"].real.items)


def test_a_new_device_signs_in_on_the_backup_and_reads_everything(device, servers):
    pc = device("pc")
    sign_up(pc)
    pc.sync(FakeLocal(chats={"plan": {"text": "the fest demo"}}))
    servers["tokyo"].down = True

    phone = device("phone")
    phone.sign_in("ada@example.com", PASSWORD)
    assert phone.server_name == "ohio"
    got = FakeLocal()
    phone.sync(got)
    assert got.chats["plan"] == {"text": "the fest demo"}       # same data key, so it decrypts


def test_signing_up_while_the_main_server_is_down(device, servers):
    servers["tokyo"].down = True
    pc = device("pc")
    sign_up(pc, email="new@example.com")
    assert pc.server_name == "ohio" and pc.signed_in
    assert not pc.backup_ready                                  # Tokyo couldn't take the copy yet

    servers["tokyo"].down = False
    pc.state["mirror_tried"] = 0                                # an hour later
    pc.sync(FakeLocal(chats={"a": {"text": "x"}}))
    assert pc.backup_ready and "new@example.com" in servers["tokyo"].real.users


def test_an_account_only_on_the_backup_still_signs_in(device, servers):
    servers["tokyo"].down = True
    sign_up(device("pc"), email="late@example.com")
    servers["tokyo"].down = False                               # Tokyo is back, but hasn't got the copy
    laptop = device("laptop")
    laptop.sign_in("late@example.com", PASSWORD)
    assert laptop.server_name == "ohio"


def test_a_wrong_password_is_still_wrong(device, servers):
    sign_up(device("pc"))
    other = device("other")
    with pytest.raises(account.AccountError, match="Wrong email or password"):
        other.sign_in("ada@example.com", "Not-The-Password-1")


def test_both_servers_down_says_so(device, servers):
    sign_up(device("pc"))
    servers["tokyo"].down = servers["ohio"].down = True
    with pytest.raises(account.ServerDown, match="No JARVIS account server"):
        device("new").sign_in("ada@example.com", PASSWORD)


def test_usage_sharing_and_admin_follow_the_switch(device, servers):
    pc = device("pc")
    sign_up(pc, share=True)
    servers["tokyo"].down = True
    pc.set_share_usage(False)
    assert pc.server_name == "ohio" and pc.share_usage is False


def test_the_mirror_failing_never_breaks_signing_in(device, servers):
    servers["ohio"].down = True
    pc = device("pc")
    sign_up(pc)
    assert pc.signed_in and pc.server_name == "tokyo" and not pc.backup_ready
    assert "mirror_error" in pc.state


def test_signing_out_forgets_both_sessions(device, servers):
    pc = device("pc")
    sign_up(pc)
    pc.sign_out()
    assert not pc.signed_in and not pc.backup_ready and "auth_key" not in pc.state


# --- what counts as "down" -------------------------------------------------------------------------

def _http_error(code, body):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body.encode()))


@pytest.mark.parametrize("path, code, body, down", [
    ("/auth/v1/token?grant_type=password", 503, "upstream connect error", True),
    ("/rest/v1/vault_items", 502, "<html>Bad gateway</html>", True),
    ("/rest/v1/vault_items", 540, '{"message": "project paused"}', True),
    ("/auth/v1/token?grant_type=password", 400, '{"msg": "Invalid login credentials"}', False),
    ("/functions/v1/jarvis25", 503, '{"error": "resting", "message": "waking up"}', False),   # an answer
    ("/functions/v1/jarvis25", 429, '{"error": "limit", "message": "used"}', False),
    ("/functions/v1/jarvis25", 503, "Service Unavailable", True),                              # the platform
])
def test_down_versus_an_answer(monkeypatch, path, code, body, down):
    from jarvis import net

    def fail(request, timeout=30):
        raise _http_error(code, body)

    monkeypatch.setattr(net, "urlopen", fail)
    with pytest.raises(account.AccountError) as caught:
        account.Supabase("https://x.supabase.co", "sb_publishable_x")._call("POST", path, {})
    assert isinstance(caught.value, account.ServerDown) is down


def test_no_internet_counts_as_down(monkeypatch):
    from jarvis import net

    def fail(request, timeout=30):
        raise OSError("getaddrinfo failed")

    monkeypatch.setattr(net, "urlopen", fail)
    with pytest.raises(account.ServerDown):
        account.Supabase("https://x.supabase.co", "sb_publishable_x")._call("GET", "/rest/v1/profiles")


def test_a_custom_server_means_no_switching(base, monkeypatch):
    from jarvis import config

    monkeypatch.setattr(config, "get_setting",
                        lambda name, default="": "https://mine.example.com" if name == "SUPABASE_URL" else default)
    assert account.server_names() == ("custom",)
    assert account.server().url == "https://mine.example.com"


def test_the_two_servers_are_public_values_only():
    for url, key in account.SERVERS.values():
        assert url.startswith("https://") and url.endswith(".supabase.co")
        assert key.startswith("sb_publishable_") and "secret" not in key and "service_role" not in key
