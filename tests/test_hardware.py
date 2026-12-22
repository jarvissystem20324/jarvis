"""Checked PC-parts facts: which questions get them, how big they are, and that chat sends them."""

import datetime

import pytest

from jarvis import hardware, redact
from jarvis.brain import Brain

RELEVANT = {
    "RTX 5070 or RX 9070 XT, which is better for 1440p?": {"geforce", "radeon", "gpu_speed"},
    "rtx5070 vs rx9070xt": {"geforce", "radeon"},
    "What's the best graphics card?": {"geforce", "radeon", "arc", "gpu_speed"},
    "is the arc b580 any good": {"arc", "gpu_speed"},
    "Which CPU is best for gaming right now?": {"ryzen", "intel", "cpu_speed"},
    "9800X3D or i9-14900K?": {"ryzen", "intel", "cpu_speed"},
    "Core i9-15900K specs": {"intel"},
    "Ryzen 9000 anakartında DDR4 RAM kullanabilir miyim?": {"ryzen", "boards", "memory"},
    "En iyi ekran kartı hangisi?": {"geforce", "radeon", "gpu_speed"},
    "İşlemcim yeterli mi?": {"ryzen", "intel"},
    "how much ram do i need": {"memory"},
    "do I need an NVMe SSD": {"storage"},
    "what power supply for an RTX 5080": {"geforce", "power"},
    "best laptop for school": {"laptop"},
    "which macbook should I get": {"apple"},
    "help me build a gaming PC": {"gpu_speed", "cpu_speed", "boards", "memory", "power"},
    "How much memory does the MI300X have?": {"server"},
}
IRRELEVANT = [
    "What's the capital of France?", "tell me the story arc of Naruto", "who is Ram in the Ramayana?",
    "my laptop is slow", "recommend a food processor", "what's the best word processor", "thanks",
    "the core of the problem is time", "M4 motorway traffic", "bana bir şiir yaz", "write an essay about memory", "",
]


@pytest.mark.parametrize("text,wanted", RELEVANT.items())
def test_hardware_questions_get_the_right_parts(text, wanted):
    assert wanted <= set(hardware.topics(text)), hardware.topics(text)


@pytest.mark.parametrize("text", IRRELEVANT)
def test_other_messages_get_nothing(text):
    assert hardware.facts_for(text) == ""


def test_one_brand_does_not_bring_the_other():
    assert "radeon" not in hardware.topics("how much VRAM does the RTX 5060 have")
    assert "ryzen" not in hardware.topics("is Intel Arc good?")


def test_a_follow_up_keeps_the_subject_and_a_new_subject_drops_it():
    before = ["RTX 5070 or RX 9070 XT?"]
    assert "RX 9070 XT" in hardware.facts_for("and which is cheaper?", before)
    assert "RX 9070 XT" in hardware.facts_for("peki hangisi daha ucuz", before)
    assert hardware.facts_for("thanks", before) == ""
    assert hardware.facts_for("write a poem about spring", before) == ""
    assert hardware.facts_for("which is cheaper?", before + ["a", "b", "c"]) == ""


def test_a_pasted_document_is_left_alone():
    assert hardware.facts_for("RTX 5070 " + "x" * hardware.MAX_CHARS) == ""


def test_facts_stay_small_enough_for_the_free_tiers():
    # Groq's free tier allows 8,000 tokens a minute; about four characters each.
    for text in RELEVANT:
        assert len(hardware.facts_for(text)) < 9000, text


def test_masking_private_data_leaves_the_facts_whole():
    everything = "\n\n".join([hardware.RULES, *hardware.SECTIONS.values()])
    masked = redact.Redactor().mask_messages([{"role": "system", "content": everything}])
    assert masked[0]["content"] == everything


@pytest.mark.parametrize("text", [
    "how much is an RTX 5070?", "RTX 5070 fiyatı ne kadar", "is the RTX 5080 Super out?", "when does Zen 6 come out?",
    "is the RTX 6090 good?", "is the RX 9080 XT good?", "Ryzen 7 10800X3D specs?",
])
def test_things_that_change_are_looked_up(text):
    assert hardware.needs_web(text, hardware.CHECKED)


@pytest.mark.parametrize("text", [
    "RTX 5070 or RX 9070 XT?", "is the RTX 4080 Super good?", "what's the best CPU?", "is the GTX 1660 Super ok?",
    "how much is a train to Ankara?", "I bought an RTX 5070 at a good price", "is the Ryzen 7 9800X3D good?",
])
def test_settled_facts_are_not_looked_up(text):
    assert not hardware.needs_web(text, hardware.CHECKED)


def test_best_is_looked_up_once_the_sheet_is_old():
    later = hardware.CHECKED + datetime.timedelta(days=hardware.FRESH_DAYS + 1)
    assert hardware.needs_web("what's the best CPU?", later)


def _sent(monkeypatch, *messages):
    brain, seen = Brain(), []
    monkeypatch.setattr(brain, "_chat_over_chain", lambda msgs, **kw: (seen.append(msgs) or "ok", None))
    for text in messages:
        brain.chat(text)
    return brain, seen


def test_chat_sends_the_facts_but_does_not_remember_them(monkeypatch):
    brain, seen = _sent(monkeypatch, "RTX 5070 or RX 9070 XT?", "and which is cheaper?", "tell me a joke")
    assert "RX 9070 XT 16 GB" in seen[0][0]["content"] and "RX 9070 XT 16 GB" in seen[1][0]["content"]
    assert "Computer hardware facts" not in seen[2][0]["content"]
    assert seen[0][-1]["content"] == "RTX 5070 or RX 9070 XT?"
    assert "hardware facts" not in str(brain.history)


def test_the_phone_has_the_same_facts():
    """After editing jarvis/hardware.py, run mobile/hardware_dart.py."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "mobile" / "hardware_dart.py"
    spec = importlib.util.spec_from_file_location("hardware_dart", path)
    phone = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(phone)
    assert phone.DART.read_text(encoding="utf-8") == phone.dart()
    assert phone.CASES.read_text(encoding="utf-8") == phone.cases()
