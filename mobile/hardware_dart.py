"""Writes the phone's PC hardware facts from the desktop's (15.2).

    venv/Scripts/python.exe mobile/hardware_dart.py

jarvis/hardware.py is the only place the facts are edited. This turns it into
mobile/jarvis_app/lib/core/hardware.dart, plus the questions and expected
sections the Dart test checks. tests/test_hardware.py fails when the files on
disk aren't what this would write, so the two apps can't drift apart.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis import hardware  # noqa: E402

DART = ROOT / "mobile" / "jarvis_app" / "lib" / "core" / "hardware.dart"
CASES = ROOT / "mobile" / "jarvis_app" / "test" / "hardware_cases.json"

PATTERNS = ("_GEFORCE", "_RADEON", "_ARC", "_GPU", "_RYZEN", "_INTEL", "_CPU", "_BOARD", "_DDR", "_RAM", "_RAM_NEAR",
            "_STORAGE", "_POWER", "_LAPTOP", "_SHOPPING", "_APPLE", "_SERVER", "_BUILD", "_FOLLOW_UP")

# (message, the user's earlier messages)
QUESTIONS = (
    ("how much vram does the rtx 5090 have", []), ("RTX5070 vs RX9070XT", []), ("is the rx 9060 xt any good?", []),
    ("which gpu should I buy", []), ("en iyi ekran kartı hangisi", []), ("ekran kartım yavaş", []),
    ("Ryzen 7 9850X3D mi 9800X3D mi", []), ("işlemcim i5-12400F, hangi anakart", []), ("İşlemci önerir misin", []),
    ("does DDR4 fit AM5", []), ("how much ram do I need for my pc", []), ("16 GB RAM yeterli mi", []),
    ("a ram is a male sheep", []), ("is an nvme ssd worth it", []), ("sabit diskim doldu", []),
    ("what power supply for a 5080, güç kaynağı kaç watt", []), ("güç kaynağım yeter mi", []),
    ("my laptop is slow", []), ("best laptop for school", []), ("okul için dizüstü öner", []),
    ("is the m6 macbook pro out", []), ("H100 or MI300X", []), ("build me a gaming pc", []),
    ("oyun bilgisayarı topla", []), ("intel arc b580", []), ("intel cpu or amd", []), ("darboğaz olur mu", []),
    ("what's the capital of France", []), ("food processor recipes", []), ("tell me a joke", []), ("", []),
    ("and which is cheaper?", ["rtx 5070 or rx 9070 xt"]), ("peki hangisi daha ucuz", ["rtx 5070 mi rx 9070 xt mi"]),
    ("thanks", ["rtx 5070 or rx 9070 xt"]), ("which one is better", ["hi", "tell me about whales"]),
    ("why?", ["best cpu for gaming", "ok", "nice", "cool"]), ("rtx 5090 " + "x" * 2100, []),
)

_WORD = r"[\wçğıöşüÇĞİÖŞÜâîûÂÎÛ]"


def dart_pattern(pattern: str) -> str:
    r"""In Dart \w and \b only know English letters; spell out the Turkish ones."""
    out, i = [], 0
    while i < len(pattern):
        pair = pattern[i:i + 2]
        if pair == r"\w":
            out.append(_WORD)
        elif pair == r"\b":
            out.append(f"(?:(?<={_WORD})(?!{_WORD})|(?<!{_WORD})(?={_WORD}))")
        elif pair[0] == "\\":
            out.append(pair)
        else:
            out.append(pattern[i])
            i += 1
            continue
        i += 2
    return "".join(out)


def raw(text: str) -> str:
    assert '"""' not in text and not text.endswith('"')
    return f'r"""{text}"""'


def name(python_name: str) -> str:
    first, *rest = python_name.strip("_").lower().split("_")
    return "_" + first + "".join(part.title() for part in rest)


def dart() -> str:
    rules = hardware.RULES.format(when=f"{hardware.CHECKED:%B %Y}")
    lines = [
        "// PC hardware facts for the chat, the same as the desktop app's.",
        "// Written by mobile/hardware_dart.py from jarvis/hardware.py: edit that file, then run it.",
        "",
        f"const hardwareRules = {raw(rules)};",
        "",
        "const hardwareSections = {",
        *(f"  '{key}': {raw(text)}," for key, text in hardware.SECTIONS.items()),
        "};",
        "",
    ]
    for python_name in PATTERNS:
        pattern = getattr(hardware, python_name)
        sensitive = "true" if not pattern.flags & re.IGNORECASE else "false"
        lines.append(f"final {name(python_name)} = RegExp({raw(dart_pattern(pattern.pattern))}, "
                     f"caseSensitive: {sensitive}, unicode: true);")
    lines.append(f"""
/// The sections a message needs, in the order they are sent.
List<String> hardwareTopics(String message) {{
  if (message.trim().isEmpty || message.length > {hardware.MAX_CHARS}) return [];
  // "İşlemci": Dart doesn't see İ as a capital i.
  final text = message.replaceAll('İ', 'i');
  bool has(RegExp pattern) => pattern.hasMatch(text);
  final want = <String>{{}};
  final brands = {{if (has(_geforce)) 'geforce', if (has(_radeon)) 'radeon', if (has(_arc)) 'arc'}};
  final server = has(_server);
  if (server) want.add('server');
  if (brands.isNotEmpty) {{
    want.addAll({{...brands, 'gpu_speed'}});
  }} else if (has(_gpu) && !server) {{
    want.addAll(['geforce', 'radeon', 'arc', 'gpu_speed']);
  }}
  final chips = {{if (has(_ryzen)) 'ryzen', if (has(_intel)) 'intel'}};
  // "Intel Arc" is a graphics card.
  if (chips.length == 1 && chips.contains('intel') && brands.contains('arc') && !has(_cpu)) chips.clear();
  if (chips.isNotEmpty) {{
    want.addAll({{...chips, 'cpu_speed'}});
  }} else if (has(_cpu)) {{
    want.addAll(['ryzen', 'intel', 'cpu_speed']);
  }}
  if (has(_board)) want.add('boards');
  if (has(_ddr) || has(_ram) || has(_ramNear)) want.addAll(['memory', 'boards']);
  if (has(_storage)) want.add('storage');
  if (has(_power)) want.add('power');
  if (has(_apple)) want.add('apple');
  if (has(_laptop) && (want.isNotEmpty || has(_shopping))) want.add('laptop');
  if (has(_build)) want.addAll(['gpu_speed', 'cpu_speed', 'boards', 'memory', 'power']);
  return [for (final name in hardwareSections.keys) if (want.contains(name)) name];
}}

/// The same, where "and which is cheaper?" is about the parts in an earlier message.
List<String> hardwareTopicsWithHistory(String message, List<String> earlier) {{
  final found = hardwareTopics(message);
  if (found.isNotEmpty || message.length > {hardware.FOLLOW_UP_CHARS} || !_followUp.hasMatch(message)) return found;
  for (final before in earlier.reversed.take({hardware.LOOK_BACK})) {{
    final topics = hardwareTopics(before);
    if (topics.isNotEmpty) return topics;
  }}
  return [];
}}

/// The facts to add for this message, or '' when it isn't about hardware.
String hardwareFacts(String message, List<String> earlier) {{
  final names = hardwareTopicsWithHistory(message, earlier);
  if (names.isEmpty) return '';
  return [hardwareRules, for (final name in names) hardwareSections[name]!].join('\\n\\n');
}}
""")
    return "\n".join(lines)


def cases() -> str:
    rows = [{"text": text, "earlier": earlier, "topics": hardware._topics_with_history(text, earlier)}
            for text, earlier in QUESTIONS]
    return json.dumps(rows, ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    for path, text in ((DART, dart()), (CASES, cases())):
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path.relative_to(ROOT), len(text))
