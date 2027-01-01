"""16.0.3: deleting a chat also deletes its copy in the JARVIS account, on both servers and on the other devices.

Real chat files (jarvis/history.py) and a pretend pair of servers. The pretend servers behave like the real ones:
changing a row does NOT move its updated_at; only a new row gets a new one.
"""

from __future__ import annotations

import shutil

import pytest

from jarvis import account, history
from tests.test_account import FakeSupabase
from tests.test_failover import Server, sign_up
from tests.test_gui import _display_available, app  # noqa: F401

PASSWORD = "Correct-Horse-9"


class Rows(FakeSupabase):
    def push(self, rows):
        out = []
        for row in rows:
            key = (row["user_id"], row["kind"], row["item_id"])
            kept = self.items.get(key, {}).get("updated_at")
            row = dict(row, updated_at=kept or f"2026-12-31T00:00:{next(self.clock):04d}")
            self.items[key] = row
            out.append(row)
        return out


class Device:
    """One PC or phone: its own chat files and its own saved sign-in."""

    def __init__(self, folder, name, servers, monkeypatch):
        self.folder, self.servers, self.patch = folder / name, servers, monkeypatch
        self.folder.mkdir()
        self.store = account.kit.Store(f"account-{name}.json", {})
        self.local = account.LocalData()

    def on(self):
        self.patch.setattr(history, "get_data_dir", lambda: self.folder)
        self.patch.setattr(account, "STATE", self.store)
        history._REMOVED.clear()
        history._SYNCED.clear()                  # another device is another program
        return account.Account(backends=self.servers)

    def sync(self):
        return self.on().sync(self.local)

    def say(self, name, *words):
        self.on()
        history.save([{"role": "user", "content": w} for w in words], name=name)

    def names(self):
        self.on()
        return sorted(c["slug"] for c in history.list_chats())


@pytest.fixture
def two(base, tmp_path, monkeypatch):
    monkeypatch.setattr(account.LocalData, "key_names", lambda self: [])
    tokyo, ohio = Server("tokyo"), Server("ohio")
    tokyo.real, ohio.real = Rows(), Rows()
    tokyo.peer, ohio.peer = ohio, tokyo
    servers = {"tokyo": tokyo, "ohio": ohio}
    pc, laptop = (Device(tmp_path, n, servers, monkeypatch) for n in ("pc", "laptop"))
    sign_up(pc.on())
    laptop.on().sign_in("ada@example.com", PASSWORD)
    return pc, laptop, servers


def copies(server, slug):
    return [r for (_, kind, item), r in server.real.items.items() if kind == "chat" and item == slug]


def empty(server, slug):
    rows = copies(server, slug)
    return all(r["deleted"] and r["ciphertext"] == "" and r["nonce"] == "" for r in rows)


def test_a_deleted_chat_goes_from_both_servers_and_the_other_device(two):
    pc, laptop, servers = two
    pc.say("Trip", "hello")
    pc.say("Homework", "maths")
    pc.sync()
    laptop.sync()
    assert laptop.names() == ["homework", "trip"]
    assert all(copies(s, "trip")[0]["ciphertext"] for s in servers.values())

    pc.on()
    assert history.delete_chat("Trip")
    pc.sync()
    assert all(empty(s, "trip") for s in servers.values())
    laptop.sync()
    assert laptop.names() == ["homework"] and pc.names() == ["homework"]
    for device in (pc, laptop, pc, laptop):                 # and it never comes back
        device.sync()
    assert all(empty(s, "trip") for s in servers.values())
    assert laptop.names() == pc.names() == ["homework"]


def test_a_missing_folder_never_empties_the_account(two):
    pc, _, servers = two
    pc.say("Trip", "hello")
    pc.sync()
    shutil.rmtree(pc.folder / "chats")                      # lost, not deleted by the user
    pc.sync()
    assert all(copies(s, "trip")[0]["ciphertext"] for s in servers.values())


def test_deleted_while_signed_out_stays_deleted_after_signing_in(two):
    pc, _, servers = two
    pc.say("Trip", "hello")
    pc.sync()
    pc.on().sign_out()
    pc.on()
    history.delete_chat("Trip")
    pc.on().sign_in("ada@example.com", PASSWORD)
    pc.sync()
    assert pc.names() == [] and all(empty(s, "trip") for s in servers.values())


def test_one_server_down_then_back(two):
    pc, laptop, servers = two
    pc.say("Trip", "hello")
    pc.sync()
    laptop.sync()
    pc.on()
    history.delete_chat("Trip")
    servers["ohio"].down = True
    pc.sync()
    assert empty(servers["tokyo"], "trip") and not empty(servers["ohio"], "trip")
    servers["ohio"].down = False
    pc.store.save({**pc.store.load(), "down": {}})          # the wait before trying it again is over
    pc.sync()
    assert empty(servers["ohio"], "trip")
    laptop.sync()
    assert laptop.names() == []


def test_deleted_on_one_server_only_as_the_website_does(two):
    pc, laptop, servers = two
    pc.say("Trip", "hello")
    pc.sync()
    user = copies(servers["tokyo"], "trip")[0]["user_id"]
    servers["tokyo"].real.push_deleted(user, "chat", "trip")
    laptop.sync()                                           # a device that never had the chat
    assert laptop.names() == [] and empty(servers["ohio"], "trip")
    pc.sync()
    assert pc.names() == [] and all(empty(s, "trip") for s in servers.values())


def test_a_chat_continued_here_survives_a_deletion_elsewhere(two):
    pc, laptop, servers = two
    pc.say("Trip", "hello")
    pc.sync()
    laptop.sync()
    laptop.say("Trip", "hello", "one more thing")
    pc.on()
    history.delete_chat("Trip")
    pc.sync()
    laptop.sync()
    assert laptop.names() == ["trip"] and not empty(servers["tokyo"], "trip")


def test_an_open_chat_deleted_elsewhere_isnt_saved_again_on_closing(two):
    pc, laptop, _ = two
    pc.say("Trip", "hello")
    pc.sync()
    laptop.sync()
    laptop.on()
    history.set_current("Trip")
    history.delete_chat("Trip")
    laptop.sync()
    acct = pc.on()
    acct.sync(pc.local)
    history.save([{"role": "user", "content": "hello"}], name="Trip")          # what closing the window does
    assert history.list_chats() == []
    history.save([{"role": "user", "content": "hello"}, {"role": "user", "content": "new"}], name="Trip")
    assert len(history.list_chats()) == 1                   # something new was said: that is a chat again


def test_a_new_chat_with_the_old_name_is_kept(two):
    pc, _, servers = two
    pc.say("Trip", "hello")
    pc.sync()
    pc.on()
    history.delete_chat("Trip")
    pc.say("Trip", "a different trip")
    pc.sync()
    pc.sync()
    assert pc.names() == ["trip"] and not empty(servers["tokyo"], "trip") and not empty(servers["ohio"], "trip")


def test_renaming_leaves_no_copy_under_the_old_name(two):
    pc, laptop, servers = two
    pc.say("chat-1", "hello")
    pc.sync()
    laptop.sync()
    pc.on()
    assert history.rename_chat("chat-1", "Trip") == ""
    pc.sync()
    laptop.sync()
    assert laptop.names() == ["trip"] and all(empty(s, "chat-1") for s in servers.values())


def test_saving_without_changes_isnt_an_edit(base):
    history.save([{"role": "user", "content": "hello"}], name="Trip")
    path = history._chats_dir() / "trip.json"
    before = path.read_bytes()
    history.save([{"role": "user", "content": "hello"}], name="Trip")
    assert path.read_bytes() == before


def test_a_push_that_failed_is_sent_again(two):
    pc, _, servers = two
    pc.say("Trip", "hello")
    real = servers["ohio"].real
    push, real.push = real.push, lambda rows: (_ for _ in ()).throw(account.ServerDown("down (503)"))
    pc.sync()
    real.push = push
    pc.store.save({**pc.store.load(), "down": {}})
    pc.sync()
    assert copies(servers["ohio"], "trip")


def test_what_is_sent_to_the_server(monkeypatch):
    calls = []
    api = account.Supabase("https://example.test", "key")
    monkeypatch.setattr(api, "_call", lambda method, path, body=None, **k: calls.append((method, path, body)) or [])
    api.push_deleted("user-1", "chat", "gezi-planı")
    assert calls[0][:2] == ("DELETE", "/rest/v1/vault_items?user_id=eq.user-1&kind=eq.chat&item_id=eq.gezi-plan%C4%B1")
    assert calls[1][0] == "POST" and calls[1][2][0]["deleted"] is True and calls[1][2][0]["ciphertext"] == ""


@pytest.mark.skipif(not _display_available(), reason="no display")
@pytest.mark.parametrize("signed_in", [True, False])
def test_the_delete_button_says_so_and_syncs_at_once(app, monkeypatch, signed_in):
    from tkinter import messagebox
    from types import SimpleNamespace

    asked, synced = [], []
    monkeypatch.setattr(account, "Account", lambda *a, **k: SimpleNamespace(signed_in=signed_in))
    monkeypatch.setattr(messagebox, "askyesno", lambda title, text, **k: asked.append(text) or True)
    monkeypatch.setattr(app, "_sync_quietly", lambda: synced.append(1))
    history.save([{"role": "user", "content": "hello"}], name="Trip")
    app._delete_chat("Trip")
    assert "trip" in history.deleted_chats()
    assert ("your JARVIS account" in asked[0]) is signed_in and bool(synced) is signed_in
