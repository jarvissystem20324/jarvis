"""15.2: Can my PC run it? Reading part names, comparing them, and the advice."""

import pytest

from jarvis import canrun, intents, kit, security
from jarvis.canrun import BELOW, CLOSE, GOOD, MET, OK, PC, UNKNOWN, Game, Needs

LAPTOP = PC("Intel(R) Core(TM) i7-7500U CPU @ 2.70GHz",
            [("Radeon 500 Series", 2.0), ("Intel(R) HD Graphics 620", 0.0)], 16, 19, laptop=True)
DESKTOP = PC("AMD Ryzen 5 3600 6-Core Processor", [("NVIDIA GeForce GTX 1660 SUPER", 6)], 16, 300)
STRONG = PC("AMD Ryzen 7 9800X3D 8-Core Processor", [("NVIDIA GeForce RTX 5080", 16)], 32, 900)
CYBERPUNK = Game("Cyberpunk 2077",
                 Needs("GeForce GTX 1060 6GB or Radeon RX 580 8GB or Arc A380", "Core i7-6700 or Ryzen 5 1600", 12, 70, 6),
                 Needs("GeForce RTX 2060 SUPER or Radeon RX 5700 XT", "Core i7-12700 or Ryzen 7 7800X3D", 16, 70, 8))


def gpu(name):
    return canrun.graphics_cards(name)[0].score


def cpu(name):
    return canrun.processors(name)[0].score


@pytest.mark.parametrize("name", [
    "NVIDIA GeForce RTX 4060 Laptop GPU", "NVIDIA® GeForce® GTX 1060 6GB", "GeForce 1080 Ti", "RX 6600XT", "GTX1650",
    "AMD Radeon(TM) Graphics", "Intel(R) UHD Graphics 630", "Intel(R) Iris(R) Xe Graphics", "AMD Radeon RX Vega 8",
    "Radeon R9 280", "Intel HD 4000", "Intel Arc A380", "Intel(R) Arc(TM) B580 Graphics", "AMD Radeon 780M Graphics",
])
def test_graphics_cards_are_recognised(name):
    assert canrun.graphics_cards(name), name


@pytest.mark.parametrize("name", [
    "Intel(R) Core(TM) i5-12400F", "INTEL CORE I5-8400", "Core i3-540", "Intel(R) Core(TM) Ultra 7 265K",
    "AMD Ryzen 5 5600X 6-Core Processor", "AMD Ryzen 7 7840HS w/ Radeon 780M Graphics", "AMD FX-8350", "Athlon 200GE",
    "11th Gen Intel(R) Core(TM) i7-1165G7 @ 2.80GHz", "Intel(R) N100", "AMD Ryzen AI 9 HX 370 w/ Radeon 890M",
])
def test_processors_are_recognised(name):
    assert canrun.processors(name), name


def test_parts_come_out_in_the_right_order():
    cards = ["GeForce GTX 1050 Ti", "GeForce GTX 1060", "GeForce RTX 3060", "GeForce RTX 5060", "Radeon RX 9070 XT",
             "GeForce RTX 5090"]
    assert [gpu(c) for c in cards] == sorted(gpu(c) for c in cards)
    chips = ["Core i7-7500U", "Core i5-1235U", "Ryzen 5 5600X", "Core i5-14600K", "Ryzen 7 9800X3D"]
    assert [cpu(c) for c in chips] == sorted(cpu(c) for c in chips)
    assert gpu("GeForce RTX 4070 Laptop GPU") < gpu("GeForce RTX 4070")
    # The 12th generation's laptop chips have four digits; they aren't first-generation parts.
    assert cpu("Core i5-1235U") > cpu("Core i5-8250U") > cpu("Core i5-750")


def test_unknown_parts_are_not_guessed():
    assert canrun.graphics_cards("NVIDIA GeForce RTX 7095") == []
    assert canrun.processors("Zhaoxin KX-7000") == []
    parts = canrun.compare(PC("Zhaoxin KX-7000", [("Moore Threads S80", 16)], 16, 300), CYBERPUNK)
    assert parts["gpu"] == parts["cpu"] == UNKNOWN
    assert canrun.verdict(parts).startswith("❔")


def test_the_faster_of_two_graphics_cards_counts():
    part, memory = LAPTOP.gpu_part
    assert part.name == "Radeon 500 Series" and part.vague and memory == 2.0


def test_verdicts():
    assert canrun.verdict(canrun.compare(STRONG, CYBERPUNK)).startswith("✅ Yes, at the level")
    assert canrun.verdict(canrun.compare(DESKTOP, CYBERPUNK)).startswith("🟡 Yes")
    assert canrun.verdict(canrun.compare(LAPTOP, CYBERPUNK)).startswith("❌")


def test_one_weak_part_is_enough_to_fail():
    little = PC(STRONG.cpu, STRONG.gpus, 8, 900)
    parts = canrun.compare(little, CYBERPUNK)
    assert parts["ram"] == BELOW or parts["ram"] == CLOSE
    assert not canrun.verdict(parts).startswith("✅")
    assert "16 GB of RAM" in canrun.upgrade(little, parts, CYBERPUNK)


def test_memory_that_windows_reports_a_little_low_still_counts():
    assert canrun.compare(PC(DESKTOP.cpu, DESKTOP.gpus, 15.6, 300), CYBERPUNK)["ram"] == GOOD


def test_a_game_with_only_a_minimum_is_not_said_to_meet_the_recommended_level():
    game = Game("Old", Needs("GTX 460", "Core i3-530", 4))
    parts = canrun.compare(DESKTOP, game)
    assert set(parts.values()) == {MET}
    text = canrun.report(DESKTOP, game)
    assert "recommend" not in text and "none needed" in text


def test_a_card_described_by_memory_only_is_compared_by_memory():
    minecraft, _ = canrun.find_game("minecraft")
    assert canrun.compare(DESKTOP, minecraft)["gpu"] == GOOD
    assert canrun.compare(LAPTOP, minecraft)["gpu"] == OK
    built_in = PC("Core i5-8250U", [("Intel(R) UHD Graphics 620", 0)], 16, 300)
    assert canrun.compare(built_in, minecraft)["gpu"] == UNKNOWN


def test_a_laptop_is_never_told_to_buy_a_graphics_card():
    for game in (CYBERPUNK, canrun.find_game("valorant")[0]):
        text = canrun.report(LAPTOP, game)
        assert "can't be swapped" in text and "$" not in text
    assert "none needed to play" in canrun.report(LAPTOP, canrun.find_game("valorant")[0])
    assert "$" not in canrun.overview(LAPTOP)


def test_a_desktop_is_told_a_card_that_reaches_the_recommended_level():
    tip = canrun.upgrade(DESKTOP, canrun.compare(DESKTOP, CYBERPUNK), CYBERPUNK)
    assert "W power supply" in tip and "launch price" in tip
    for name, score, *_ in canrun.CARDS:
        assert score == gpu(name), name


@pytest.mark.parametrize("chip,fits", [
    ("AMD Ryzen 5 3600", "AM4"), ("AMD Ryzen 5 7600", "AM5"), ("Intel Core i5-12400F", "LGA1700"),
    ("Intel Core i7-7700K", "motherboard and DDR5"), ("Intel Core Ultra 5 245K", "LGA1851"),
])
def test_a_processor_upgrade_fits_the_motherboard(chip, fits):
    assert fits in canrun.pick_processor(chip)


def test_full_disk_is_mentioned_but_does_not_decide():
    text = canrun.report(PC(STRONG.cpu, STRONG.gpus, 32, 10), CYBERPUNK)
    assert "✅ Yes" in text and "10 GB free" in text and "already installed" in text


STEAM = """<strong>Minimum:</strong><br><ul class="bb_ul"><li>Requires a 64-bit processor and operating system<br></li>
<li><strong>OS *:</strong> Windows 10<br></li><li><strong>Processor:</strong> INTEL CORE I5-8400 or AMD RYZEN 3 3300X<br></li>
<li><strong>Memory:</strong> 12 GB RAM<br></li><li><strong>Graphics:</strong> NVIDIA GEFORCE GTX 1060 3 GB or AMD RADEON RX 580 4 GB
<br></li><li><strong>Storage:</strong> 60 GB available space<br></li></ul>"""


def _steam(monkeypatch, items, details=None):
    asked = []

    def get_json(url, params=None, **_):
        asked.append(params)
        if url == canrun.SEARCH:
            return {"items": items}
        name = next(i["name"] for i in items if i["id"] == params["appids"])
        return {str(params["appids"]): {"data": {"type": (details or {}).get(name, "game"), "name": name,
                                                 "pc_requirements": {"minimum": STEAM}}}}
    monkeypatch.setattr(kit, "get_json", get_json)
    return asked


def test_steam_requirements_are_read():
    needs = canrun.parse_requirements(STEAM)
    assert (needs.ram, needs.disk, needs.vram) == (12, 60, 3)
    assert needs.gpu_score == min(gpu("GTX 1060"), gpu("RX 580")) and needs.cpu_score
    assert not canrun.parse_requirements("")


def test_the_right_game_is_picked(monkeypatch):
    names = ["DOOM Eternal", "DOOM Soundtrack", "DOOM", "DOOM 64"]
    _steam(monkeypatch, [{"id": i, "name": n, "type": "app"} for i, n in enumerate(names)])
    assert canrun.find_game("doom")[0].name == "DOOM"
    _steam(monkeypatch, [{"id": 1, "name": "The Witcher 3: Wild Hunt — Remastered", "type": "app"},
                         {"id": 2, "name": "The Witcher 3 REDkit", "type": "app"}])
    assert canrun.find_game("witcher 3")[0].name.startswith("The Witcher 3: Wild Hunt")


def test_a_soundtrack_is_not_the_game(monkeypatch):
    _steam(monkeypatch, [{"id": 1, "name": "Hades II Soundtrack", "type": "app"}, {"id": 2, "name": "Hades II", "type": "app"}],
           {"Hades II Soundtrack": "music"})
    assert canrun.find_game("hades 2")[0].name == "Hades II"


def test_other_games_are_offered_not_answered(monkeypatch):
    _steam(monkeypatch, [{"id": 1, "name": "Some Other Thing", "type": "app"}])
    assert canrun.find_game("gta 6") == (None, ["Some Other Thing"])


def test_plain_words_need_a_closer_match_than_the_command(monkeypatch):
    _steam(monkeypatch, [{"id": 1, "name": "PYTHON: Kingdom Wars", "type": "app"}])
    assert canrun.find_game("python", sure=True)[0] is None
    assert canrun.find_game("python")[0]


@pytest.mark.parametrize("text,command", [
    ("can my pc run cyberpunk 2077?", "/canrun cyberpunk 2077"), ("Can this laptop handle Elden Ring", "/canrun Elden Ring"),
    ("is my computer good enough for Valorant?", "/canrun Valorant"), ("can i play gta 5 on my laptop", "/canrun gta 5"),
    ("bilgisayarım GTA 5 kaldırır mı?", "/canrun GTA 5"), ("bilgisayarım Valorant'ı çalıştırır mı", "/canrun Valorant"),
    ("what should I upgrade in my pc?", "/canrun"), ("report a bug", "/report"), ("hata bildir", "/report"),
])
def test_plain_words_reach_the_commands(text, command):
    found = intents.route(text)
    assert found and (found[0] if isinstance(found, tuple) else found) == command


@pytest.mark.parametrize("text", ["will my pc explode", "can my pc play music", "is my computer slow", "can I run on my leg"])
def test_other_questions_stay_in_the_chat(text):
    assert "canrun" not in str(intents.route(text))


def test_the_command_falls_back_to_the_chat_only_when_routed(monkeypatch):
    from jarvis.assistant import Jarvis

    jarvis = Jarvis(voice_enabled=False)
    monkeypatch.setattr(canrun, "read_pc", lambda: DESKTOP)
    _steam(monkeypatch, [])
    assert jarvis.canrun_cmd("linux", routed=True) is None
    assert "couldn't find" in jarvis.canrun_cmd("linux")
    assert "GTX 1660 SUPER" in jarvis.canrun_cmd("")

    def down(*a, **k):
        raise kit.KitError("Couldn't reach store.steampowered.com")
    monkeypatch.setattr(kit, "get_json", down)
    assert "Couldn't reach" in jarvis.canrun_cmd("doom") and jarvis.canrun_cmd("doom", routed=True) is None


def test_privacy_mode_asks_steam_nothing(monkeypatch):
    from jarvis.assistant import Jarvis

    asked = _steam(monkeypatch, [])
    jarvis = Jarvis(voice_enabled=False)
    monkeypatch.setattr(security.privacy, "on", True, raising=False)
    assert "Privacy mode" in jarvis.canrun_cmd("doom") and not asked
