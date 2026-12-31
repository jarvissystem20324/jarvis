"""Delete my account: on both servers or not at all, with the password, and never written back."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis import account
from tests.test_account import FakeLocal
from tests.test_failover import PASSWORD, Server, device, servers, sign_up  # noqa: F401
from tests.test_gui import _display_available, app  # noqa: F401

EMAIL = "ada@example.com"


@pytest.fixture(autouse=True)
def deletable(monkeypatch):
    """The fake servers learn delete_my_account(); user ids are reused between tests, so forget the old ones."""
    monkeypatch.setattr(account, "_DELETED", set())

    def delete_account(self):
        if self.down or getattr(self, "fails", False):
            raise account.ServerDown(f"{self.name} is down (503)")
        email = self.token.removeprefix("tok-")
        user = self.real.users[email]
        if user["id"] in self.real.admins:
            raise account.AccountError("This is an admin account, so it can't be deleted from the app. (400)")
        del self.real.users[email]
        self.real.profiles.pop(user["id"], None)
        self.real.items = {k: v for k, v in self.real.items.items() if k[0] != user["id"]}
        if getattr(self, "lost_answer", False):
            raise account.ServerDown("timed out")
    monkeypatch.setattr(Server, "delete_account", delete_account, raising=False)


def test_deleting_removes_everything_on_both_servers_and_keeps_this_pc(device, servers):  # noqa: F811
    pc, local = device("pc"), FakeLocal(chats={"c1": {"name": "Hi"}}, keys={"GROQ_API_KEY": "x"})
    sign_up(pc)
    pc.sync(local)
    assert all(s.real.items for s in servers.values())
    pc.delete_account(PASSWORD)
    for s in servers.values():
        assert not s.real.users and not s.real.profiles and not s.real.items
    assert not pc.signed_in and account.STATE.load() == {}
    assert local.chats and local.keys


def test_a_wrong_password_deletes_nothing(device, servers):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    with pytest.raises(account.AccountError, match="Wrong password. Nothing was deleted"):
        pc.delete_account("Not-The-One-1")
    assert pc.signed_in and all(EMAIL in s.real.users for s in servers.values())


@pytest.mark.parametrize("down", ["tokyo", "ohio"])
def test_with_a_server_down_nothing_is_deleted(device, servers, down):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    servers[down].down = True
    with pytest.raises(account.AccountError, match="Nothing was deleted"):
        pc.delete_account(PASSWORD)
    assert pc.signed_in and all(EMAIL in s.real.users for s in servers.values())


def test_a_backup_with_an_older_password_is_deleted_too(device, servers):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    servers["ohio"].real.users[EMAIL]["secret"] = "older"
    pc.delete_account(PASSWORD)
    assert not servers["tokyo"].real.users and not servers["ohio"].real.users


def test_stopping_halfway_says_so_and_deleting_again_finishes(device, servers):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    servers["tokyo"].fails = True
    with pytest.raises(account.AccountError, match="only partly deleted"):
        pc.delete_account(PASSWORD)
    assert pc.signed_in and EMAIL not in servers["ohio"].real.users
    servers["tokyo"].fails = False
    pc.delete_account(PASSWORD)
    assert not pc.signed_in and not any(s.real.users for s in servers.values())


@pytest.mark.parametrize("name", ["tokyo", "ohio"])
def test_a_lost_answer_after_deleting_counts_as_deleted(device, servers, name):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    servers[name].lost_answer = True
    pc.delete_account(PASSWORD)
    assert not pc.signed_in and not any(s.real.users for s in servers.values())


def test_an_admin_account_is_refused_with_the_reason(device, servers):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    for s in servers.values():
        s.real.admins.add(s.real.users[EMAIL]["id"])
    with pytest.raises(account.AccountError, match="admin account"):
        pc.delete_account(PASSWORD)
    assert pc.signed_in and all(EMAIL in s.real.users for s in servers.values())


def test_a_sync_that_was_waiting_does_not_write_the_sign_in_back(device):  # noqa: F811
    pc = device("pc")
    sign_up(pc)
    waiting = account.Account(backends=pc.backends)
    pc.delete_account(PASSWORD)
    waiting._save()
    assert account.STATE.load() == {} and not waiting.signed_in


def test_the_server_rule_needs_a_fresh_sign_in_and_only_deletes_the_caller():
    sql = (Path(__file__).parent.parent / "supabase" / "delete_account.sql").read_text(encoding="utf-8")
    assert "delete from auth.users u where u.id = v_user" in sql and "auth.uid()" in sql
    assert "- 600" in sql and "'amr'" in sql and "public.admins" in sql
    assert "revoke all on function public.delete_my_account() from public, anon" in sql


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_window_asks_for_the_password_first(app, device, servers, monkeypatch):  # noqa: F811
    from ui.accountui import AccountWindow
    from ui.app import COLORS

    pc = device("pc")
    sign_up(pc)
    monkeypatch.setattr(account, "server", lambda name="tokyo": servers[name])
    monkeypatch.setattr(account, "server_names", lambda: ("tokyo", "ohio"))
    window = AccountWindow(app, COLORS)
    try:
        app.update()

        def widgets(parent):
            for w in parent.winfo_children():
                yield w
                yield from widgets(w)

        def button(text):
            return next(w for w in widgets(window.body) if hasattr(w, "invoke") and w.cget("text") == text)

        button("Delete my account…").invoke()
        button("Delete my account").invoke()                     # no password typed
        assert "Enter your password" in window.message.cget("text")
        assert EMAIL in servers["tokyo"].real.users
        button("Keep my account").invoke()
        assert window.acct.signed_in
        button("Delete my account…").invoke()
        monkeypatch.setattr(window, "_work", lambda job, done, _b=None: done(job()))
        entry = next(w for w in window.body.winfo_children() if type(w).__name__ == "CTkEntry")
        entry.insert(0, PASSWORD)
        button("Delete my account").invoke()
        assert not servers["tokyo"].real.users and "Your account is deleted" in window.message.cget("text")
    finally:
        window.destroy()
