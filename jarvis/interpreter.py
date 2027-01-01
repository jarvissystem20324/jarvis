"""17.0: the Live interpreter — one line said in one of two languages, and what it means in the other.

The window is ui/interpreter.py; /translate in the chat uses the same function.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import kit, neural

_TURKISH = re.compile(r"[çğıöşüÇĞİÖŞÜ]")


@dataclass
class Line:
    said: str
    translation: str
    source: str
    target: str


def _name(code: str) -> str:
    from .everyday import NAMES

    return NAMES.get(code, code)


def translate(brain, text: str, pair: tuple[str, str] = ("tr", "en")) -> Line:
    """Translate `text` into whichever language of `pair` it isn't in. brain.NoAnswer when no model answered."""
    home, other = pair
    answer = kit.ask(
        brain,
        "You are a live interpreter. If the text is in "
        f"{_name(home)}, translate it into {_name(other)}; "
        f"otherwise translate it into {_name(home)}. Keep the tone and "
        "meaning, sound natural, and translate only — never answer it. "
        "Reply exactly as: <code of the language you translated into>|<translation>\n\n"
        f"Text: {text}"
    )
    code, sep, translation = answer.partition("|")
    code = code.strip().lower()[:2]
    if not sep or code not in neural.BY_LANGUAGE:
        translation = answer
        # No code: in Turkish and something else, the letters of the answer tell.
        code = "tr" if "tr" in pair and _TURKISH.search(answer) else (other if other != "tr" else home)
    elif "tr" in pair:
        # Some models answer with the code of what was said, and the wrong voice would read it out.
        if code != "tr" and _TURKISH.search(translation) and not _TURKISH.search(text):
            code = "tr"
        elif code == "tr" and _TURKISH.search(text) and not _TURKISH.search(translation):
            code = other if other != "tr" else home
    return Line(text, translation.strip(), other if code == home else home, code)
