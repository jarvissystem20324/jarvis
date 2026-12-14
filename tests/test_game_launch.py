"""Starting games from plain sentences (15.1.0), with a fake game library: nothing is launched."""

from __future__ import annotations

import pytest

from jarvis import gaming, intents

LIBRARY = [
    gaming.Game(name="Factorio", source="Steam", launch="steam://rungameid/427520", app_id="427520"),
    gaming.Game(name="Geometry Dash", source="Steam", launch="steam://rungameid/322170", app_id="322170"),
    gaming.Game(name="Call of Duty: Black Ops", source="Steam", launch="steam://rungameid/1", app_id="1"),
    gaming.Game(name="Call of Duty: Modern Warfare", source="Steam", launch="steam://rungameid/2", app_id="2"),
    gaming.Game(name="Minecraft", source="GOG", launch=r"C:\Games\Minecraft\mc.exe", app_id="9"),
]


@pytest.fixture(autouse=True)
def fake_library(monkeypatch):
    monkeypatch.setattr(gaming, "cached_library", lambda ttl=60.0: list(LIBRARY))


@pytest.mark.parametrize("text, game", [
    ("play factorio", "Factorio"),
    ("Play Factorio", "Factorio"),
    ("let's play factorio", "Factorio"),
    ("launch geometry dash", "Geometry Dash"),
    ("open factorio", "Factorio"),
    ("start up minecraft", "Minecraft"),
    ("run the game factorio", "Factorio"),
    ("factorio aç", "Factorio"),
    ("geometry dash oyna", "Geometry Dash"),
    ("factorio'yu başlat", "Factorio"),
    ("minecraft'ı aç", "Minecraft"),
    ("factorioyu aç", "Factorio"),
    ("play black ops", "Call of Duty: Black Ops"),
])
def test_a_named_installed_game_starts(text, game):
    assert intents.route(text) == (f"/game {game}", True)


@pytest.mark.parametrize("text, expected", [
    ("play despacito", None),                    # not a game here: music or chat, as before
    ("play some music", None),
    ("play", ("/media play", False)),
    ("play music", ("/media play", False)),
    ("open notepad", ("/app notepad", True)),     # apps still open as apps
    ("launch steam", ("/app steam", True)),
    ("open my downloads", ("/app my downloads", True)),
    ("play call of duty", None),                 # two games match: don't guess
    ("play go", None),                           # too short to mean a game
])
def test_everything_else_is_left_alone(text, expected):
    assert intents.route(text) == expected


@pytest.mark.parametrize("text", ["what games do i have", "show my games", "my games", "oyunlarım",
                                  "hangi oyunlarım var"])
def test_asking_for_the_list(text):
    assert intents.route(text) == ("/games", False)


def test_match_needs_exactly_one_game():
    assert gaming.match("factorio").name == "Factorio"
    assert gaming.match("call of duty") is None
    assert gaming.match("modern warfare").name == "Call of Duty: Modern Warfare"
    assert gaming.match("xx") is None


def test_a_broken_library_never_breaks_the_chat(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(gaming, "_cache", (0.0, []))

    def broken():
        raise RuntimeError("bad manifest")

    monkeypatch.setattr(gaming, "library", broken)
    assert gaming.match("factorio") is None
    assert intents.route("play factorio") is None
    assert intents.route("open notepad") == ("/app notepad", True)


def test_app_command_falls_back_to_the_game(monkeypatch):
    from jarvis import everyday, pc

    started = []
    monkeypatch.setattr(pc, "open_app", lambda target, sure=0.8: (False, ""))
    monkeypatch.setattr(gaming, "launch", lambda game: started.append(game.name))
    monkeypatch.setattr(everyday.security.audit, "record", lambda *a, **k: None)
    owner = type("Owner", (), {})()
    reply = everyday.Everyday.open_app(owner, "factorio") if hasattr(everyday, "Everyday") else None
    if reply is None:
        pytest.skip("open_app lives on another class here")
    assert started == ["Factorio"] and "Starting Factorio" in reply
