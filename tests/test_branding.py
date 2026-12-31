"""What JARVIS says about himself: his own words, and honest about how he was made."""

from pathlib import Path

import pytest

from jarvis import personality

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = {"chat": personality.JARVIS_SYSTEM_PROMPT, "code": personality.JARVIS_IDENTITY}


@pytest.mark.parametrize("path", ["jarvis/__init__.py", "jarvis/personality.py", "ui/app.py", "installer.py",
                                  "docs/GUIDE.md", "README.md"])
def test_the_film_wording_is_gone(path):
    assert "Rather Very Intelligent" not in (ROOT / path).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", PROMPTS)
def test_he_does_not_say_he_comes_from_a_film(name):
    assert "iron man" not in PROMPTS[name].lower()


@pytest.mark.parametrize("name", PROMPTS)
def test_he_names_his_creator_and_is_honest_about_ai_tools(name):
    text = PROMPTS[name]
    assert "created by Ahmed Zahid Dilmen" in text
    assert "AI tools helped write" in text
    assert "never say you were built from scratch" in text.lower()
    assert "JARVIS website" in text


def test_no_theme_is_named_after_a_film():
    from ui import theme

    assert theme.THEMES["hud"]["label"] == "HUD"
    assert theme.THEMES["ironman"]["label"] == "Red and gold"
    assert not [t["label"] for t in theme.THEMES.values() if "iron man" in t["label"].lower()]


@pytest.mark.parametrize("step", ["pip install", "python app.py", "python main.py", "python build.py", "git tag"])
def test_the_guide_does_not_explain_what_the_licence_forbids(step):
    # The licence allows reading the code and using the official app, not running or building from the source.
    assert step not in (ROOT / "docs/GUIDE.md").read_text(encoding="utf-8")
