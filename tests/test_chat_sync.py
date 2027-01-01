"""16.0.4: a chat continued on one device reaches the others, and no message is ever overwritten.

Real chat files (jarvis/history.py) and a pretend pair of servers, with the new server rule on: a changed row gets a
new updated_at. tests/test_chat_delete.py runs the same code against servers without the rule.
"""

from __future__ import annotations

import random

import pytest

from jarvis import account, history
from tests.test_account import FakeSupabase
from tests.test_chat_delete import Device, PASSWORD
from tests.test_failover import Server, sign_up
from tests.test_gui import _display_available, app  # noqa: F401


def turn(question, answer=None):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": answer or f"re: {question}"}]


def chat(*questions):
    return [m for q in questions for m in turn(q)]


@pytest.fixture
def devices(base, tmp_path, monkeypatch):
    monkeypatch.setattr(account.LocalData, "key_names", lambda self: [])
    tokyo, ohio = Server("tokyo"), Server("ohio")
    tokyo.real, ohio.real = FakeSupabase(), FakeSupabase()
    tokyo.peer, ohio.peer = ohio, tokyo
    servers = {"tokyo": tokyo, "ohio": ohio}
    pc, laptop = (Device(tmp_path, n, servers, monkeypatch) for n in ("pc", "laptop"))
    sign_up(pc.on())
    laptop.on().sign_in("ada@example.com", PASSWORD)
    return pc, laptop, servers


def write(device, messages, name="Trip", **more):
    device.on()
    history.save(messages, name=name, **more)


def read(device, name="Trip"):
    device.on()
    return history.load(name)[0]


def settle(*all_devices, rounds=3):
    for _ in range(rounds):
        for device in all_devices:
            device.sync()


def same_everywhere(*all_devices, name="Trip"):
    first = read(all_devices[0], name)
    return all(read(d, name) == first for d in all_devices)


def test_new_messages_reach_the_other_device_and_come_back(devices):
    pc, laptop, _ = devices
    write(pc, chat("one"))
    settle(pc, laptop)
    write(laptop, chat("one", "two"))
    settle(laptop, pc)
    assert read(pc) == chat("one", "two")
    write(pc, chat("one", "two", "three"))
    settle(pc, laptop)
    assert read(laptop) == chat("one", "two", "three")


def test_continued_on_both_before_syncing_keeps_everything(devices):
    pc, laptop, servers = devices
    write(pc, chat("one"))
    settle(pc, laptop)
    write(pc, chat("one", "from pc"))
    write(laptop, chat("one", "from laptop"))
    settle(pc, laptop)
    assert read(pc) == chat("one", "from pc", "from laptop") and same_everywhere(pc, laptop)
    rows = [r["updated_at"] for s in servers.values() for r in s.real.items.values()]
    settle(pc, laptop)
    assert rows == [r["updated_at"] for s in servers.values() for r in s.real.items.values()]      # and then it's quiet


def test_another_device_saves_between_reading_and_writing(devices):
    pc, laptop, servers = devices
    write(pc, chat("one"))
    settle(pc, laptop)
    write(pc, chat("one", "from pc"))
    write(laptop, chat("one", "from laptop"))
    real = servers["tokyo"].real
    edit = real.push_edit

    def slow(row, seen):
        real.push_edit = edit
        laptop.sync()                       # the laptop is faster, just now
        pc.on()
        return edit(row, seen)

    real.push_edit = slow
    acct = pc.on()
    acct.sync(pc.local)
    settle(laptop, pc)
    assert sorted(m["content"] for m in read(pc)) == sorted(m["content"] for m in chat("one", "from pc", "from laptop"))
    assert same_everywhere(pc, laptop)


def test_a_retried_answer_replaces_the_old_one_everywhere(devices):
    pc, laptop, _ = devices
    write(pc, chat("one") + turn("two", "bad answer"))
    settle(pc, laptop)
    write(pc, chat("one") + turn("two", "good answer"))
    settle(pc, laptop)
    assert read(laptop) == chat("one") + turn("two", "good answer") == read(pc)


def test_a_long_chat_shortened_on_windows_stays_whole_elsewhere(devices):
    pc, laptop, _ = devices
    long = [f"q{i}" for i in range(20)]
    write(laptop, chat(*long))
    settle(laptop, pc)
    write(pc, chat(*long[12:], "new"), summary="what came before")      # brain._trim folds the start into a summary
    settle(pc, laptop)
    assert read(laptop) == chat(*long, "new")
    laptop.on()
    assert history.load_summary("Trip") == "what came before"


def test_the_open_chat_is_joined_not_overwritten(devices):
    pc, laptop, _ = devices
    write(pc, chat("one"))
    settle(pc, laptop)
    laptop.on()
    history.set_current("Trip")
    write(pc, chat("one", "from pc"))
    pc.sync()
    laptop.sync()
    assert history.changed_elsewhere()
    history.save(chat("one", "typed here meanwhile"))                   # the window still has the old messages
    assert read(laptop) == chat("one", "from pc", "typed here meanwhile")


def test_two_different_chats_called_main_are_both_kept(devices):
    pc, laptop, _ = devices
    write(pc, chat("on the pc"), name="main")
    write(laptop, chat("on the laptop"), name="main")
    settle(pc, laptop)
    assert read(laptop, "main") == chat("on the pc") == read(pc, "main")
    assert read(laptop, "main (this PC)") == chat("on the laptop") == read(pc, "main (this PC)")


def test_edits_from_before_this_version_arrive_once_updated(devices):
    pc, laptop, servers = devices
    write(pc, chat("one"))
    settle(pc, laptop)
    write(pc, chat("one", "never arrived"))
    pc.sync()
    for server in servers.values():                                     # an edit that didn't look new to the laptop
        for row in server.real.items.values():
            row["updated_at"] = "2026-12-01T00:00:00"
    state = laptop.store.load()
    for part in (state, state["mirror"]):
        part.pop("resynced", None)
        part.pop("seen", None)
    laptop.store.save(state)
    laptop.sync()
    assert read(laptop) == chat("one", "never arrived")


def test_one_server_down_then_back(devices):
    pc, laptop, servers = devices
    write(pc, chat("one"))
    settle(pc, laptop)
    servers["tokyo"].down = True
    write(laptop, chat("one", "two"))
    laptop.sync()
    servers["tokyo"].down = False
    for d in (pc, laptop):
        d.store.save({**d.store.load(), "down": {}})
    settle(pc, laptop)
    assert read(pc) == chat("one", "two") and same_everywhere(pc, laptop)


def test_phone_chats_open_rename_and_delete_on_the_pc(devices):
    pc, laptop, servers = devices
    pc.on()
    for n, words in (("phone-1", "hi"), ("web-2", "hey")):
        account.LocalData().write("chat", n, {"name": "hello", "saved": "2027-01-01T10:00:00", "messages": chat(words)})
    names = {c["name"]: c["slug"] for c in history.list_chats()}
    assert names == {"hello": "phone-1", "hello 2": "web-2"}
    assert read(pc, "hello") == chat("hi") and read(pc, "hello 2") == chat("hey")
    write(pc, chat("hi", "more"), name="hello")
    assert sorted(p.name for p in history._chats_dir().glob("*.json")) == ["phone-1.json", "web-2.json"]
    assert history.rename_chat("hello 2", "Plans") == "" and read(pc, "Plans") == chat("hey")
    pc.sync()
    pc.on()
    assert history.delete_chat("hello")
    pc.sync()
    settle(laptop, pc)
    assert pc.names() == laptop.names() == ["plans"]


@pytest.mark.parametrize("seed", range(25))
def test_any_order_of_writing_and_syncing_loses_nothing(devices, seed):
    """Two devices, random order; whatever anybody said is there at the end, once, on both."""
    pc, laptop, servers = devices
    dice, said = random.Random(seed), ["start"]
    write(pc, chat("start"))
    settle(pc, laptop)
    for step in range(12):
        device = dice.choice((pc, laptop))
        if dice.random() < .5:
            said.append(f"s{step}")
            write(device, read(device) + turn(f"s{step}"))
        elif dice.random() < .2:
            server = dice.choice(list(servers.values()))
            server.down = not server.down and not any(s.down for s in servers.values())
        else:
            device.sync()
    for server in servers.values():
        server.down = False
    for d in (pc, laptop):
        d.store.save({**d.store.load(), "down": {}})
    settle(pc, laptop, rounds=4)
    assert sorted(m["content"] for m in read(pc) if m["role"] == "user") == sorted(said)
    assert same_everywhere(pc, laptop)


def test_what_is_sent_to_the_server(monkeypatch):
    calls = []
    api = account.Supabase("https://example.test", "key")
    monkeypatch.setattr(api, "_call", lambda method, path, body=None, prefer="", **k: calls.append((method, path, body, prefer)) or [])
    row = {"user_id": "u", "kind": "chat", "item_id": "gezi-planı", "ciphertext": "c", "nonce": "n", "deleted": False}
    api.push_edit(row, "2027-01-01T10:00:00.5+00:00")
    assert calls[0][:2] == ("PATCH", "/rest/v1/vault_items?user_id=eq.u&kind=eq.chat&item_id=eq.gezi-plan%C4%B1"
                                     "&updated_at=eq.2027-01-01T10%3A00%3A00.5%2B00%3A00")
    assert calls[0][2] == {"ciphertext": "c", "nonce": "n", "deleted": False}
    api.push_new([row])
    assert calls[1][0] == "POST" and "ignore-duplicates" in calls[1][3]
    assert api.push_new([]) == [] and len(calls) == 2


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_window_shows_what_came_but_never_during_an_answer(app, monkeypatch):
    history.save(chat("one"), name="Trip")
    app.jarvis.switch_chat("Trip")
    app._render_conversation()
    history.receive("trip", {**history.vault.read_json(history._path("Trip")), "messages": chat("one", "from phone")}, None)
    app._busy = True
    app._show_synced()
    assert "from phone" not in app.chat_log.get("1.0", "end")
    app._busy = False
    app._show_synced()
    assert "from phone" in app.chat_log.get("1.0", "end")
    assert app.jarvis.brain.history == chat("one", "from phone") and not history.changed_elsewhere()


def test_a_retry_right_after_one_sync(devices):
    """A device reads its own copy back at the next sync: that is no news, and must not bring the old answer back."""
    pc, laptop, _ = devices
    write(pc, turn("two", "bad answer"))
    pc.sync()
    write(pc, turn("two", "good answer"))
    pc.sync()
    laptop.sync()
    assert read(pc) == turn("two", "good answer") == read(laptop)


def test_renaming_the_open_chat_keeps_what_just_arrived(base):
    """JARVIS gives a chat its title by itself, maybe right after messages came from the phone."""
    history.save(chat("one"), name="chat-1")
    history.set_current("chat-1")
    history.receive("chat-1", {**history.vault.read_json(history._path()), "messages": chat("one", "from phone")}, None)
    assert history.rename_chat("chat-1", "Trip") == "" and history.current_name() == "Trip"
    assert history.changed_elsewhere()
    history.save(chat("one", "typed here"))                             # the window still has the old messages
    assert history.load()[0] == chat("one", "from phone", "typed here")


def test_the_mark_is_gone_when_another_chat_is_opened(base):
    history.save(chat("one"), name="Trip")
    history.set_current("Trip")
    history.receive("trip", {**history.vault.read_json(history._path()), "messages": chat("one", "from phone")}, None)
    history.set_current("Homework")
    assert not history._SYNCED
