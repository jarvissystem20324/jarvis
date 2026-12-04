"""Scratch games, made by JARVIS (14.21).

"Make a Scratch game where a cat catches falling fish" → a real Scratch 3
project (.sb3) with real, editable blocks, opened in Scratch.

Why a file and not mouse clicks: dragging blocks by hand-eye would break on
every screen size and Scratch update. Writing the project is exact, works
with only a Groq key (no screen reading), and the result is the same thing a
person would have built: open any sprite and every block is there to change.

The AI picks one of the game shapes below and fills in the theme — names,
emoji, colours, speed, instructions, quiz questions. The blocks themselves
come from tested templates, so the game always runs.

    catch    the player follows the mouse and catches falling things
    dodge    arrow keys; dodge what falls, survive as long as you can
    clicker  click the target before the timer runs out
    quiz     a host asks questions and keeps score
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

TEMPLATES = ("catch", "dodge", "clicker", "quiz")

SPEC_PROMPT = """Design a small Scratch game for this request: “{request}”.
Pick the game shape that fits best:
  catch   - the player follows the mouse at the bottom and catches things that fall
  dodge   - the player moves with the arrow keys and dodges things that fall
  clicker - the player clicks a target that jumps around, against a timer
  quiz    - a host asks questions; typing the right answer scores a point
Reply with JSON only:
{{"template": "catch|dodge|clicker|quiz",
  "title": "short game title",
  "player": {{"name": "one word", "emoji": "one emoji", "color": "#rrggbb"}},
  "thing": {{"name": "one word", "emoji": "one emoji", "color": "#rrggbb"}},
  "background": ["#rrggbb top", "#rrggbb bottom"],
  "instructions": "one short line telling the player what to do",
  "speed": 3-9,
  "questions": [{{"q": "question", "a": "short answer"}}]}}
Only a quiz needs questions (5 of them, answers one or two words). Keep it fun
and suitable for everyone."""


@dataclass
class Spec:
    template: str = "catch"
    title: str = "Catch!"
    player: dict = field(default_factory=lambda: {"name": "Player", "emoji": "🐱", "color": "#f59e0b"})
    thing: dict = field(default_factory=lambda: {"name": "Star", "emoji": "⭐", "color": "#facc15"})
    background: tuple[str, str] = ("#0ea5e9", "#1e3a8a")
    instructions: str = "Move the mouse to catch the falling stars!"
    speed: int = 5
    questions: list = field(default_factory=list)


def _color(value, default: str) -> str:
    text = str(value or "").strip()
    return text if len(text) == 7 and text.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in text[1:]) \
        else default


def _word(value, default: str) -> str:
    text = "".join(ch for ch in str(value or "") if ch.isalnum() or ch in " -_")[:20].strip()
    return text or default


def spec_from(data) -> Spec:
    """A Spec from the AI's JSON, with every field checked and defaulted."""
    spec = Spec()
    if not isinstance(data, dict):
        return spec
    template = str(data.get("template") or "").strip().lower()
    spec.template = template if template in TEMPLATES else "catch"
    spec.title = str(data.get("title") or spec.title).strip()[:40] or spec.title
    for key in ("player", "thing"):
        given = data.get(key) if isinstance(data.get(key), dict) else {}
        base = getattr(spec, key)
        setattr(spec, key, {"name": _word(given.get("name"), base["name"]),
                            "emoji": str(given.get("emoji") or base["emoji"]).strip()[:4] or base["emoji"],
                            "color": _color(given.get("color"), base["color"])})
    if spec.player["name"].lower() == spec.thing["name"].lower():
        spec.thing["name"] += "2"
    bg = data.get("background") if isinstance(data.get("background"), (list, tuple)) else []
    spec.background = (_color(bg[0] if len(bg) > 0 else "", spec.background[0]),
                       _color(bg[1] if len(bg) > 1 else "", spec.background[1]))
    spec.instructions = str(data.get("instructions") or spec.instructions).strip()[:80] or spec.instructions
    try:
        spec.speed = max(2, min(10, int(float(data.get("speed") or spec.speed))))
    except (TypeError, ValueError):
        pass
    questions = []
    for item in data.get("questions") or []:
        if isinstance(item, dict) and str(item.get("q") or "").strip() and str(item.get("a") or "").strip():
            questions.append({"q": str(item["q"]).strip()[:120], "a": str(item["a"]).strip()[:40]})
    spec.questions = questions[:8]
    if spec.template == "quiz" and not spec.questions:
        spec.questions = [{"q": "What is 7 × 8?", "a": "56"}, {"q": "What is the capital of Türkiye?", "a": "Ankara"},
                          {"q": "How many sides does a hexagon have?", "a": "6"},
                          {"q": "What planet is known as the Red Planet?", "a": "Mars"},
                          {"q": "What is H2O?", "a": "water"}]
    return spec


def design(brain, request: str, targets=()) -> Spec:
    """Ask the AI for a Spec; any failure gives a working default game."""
    from . import kit

    try:
        data = kit.ask_json(brain, SPEC_PROMPT.format(request=request.strip()[:300]), targets=targets) \
            if targets else kit.ask_json(brain, SPEC_PROMPT.format(request=request.strip()[:300]))
    except Exception:
        data = {}
    return spec_from(data)


# --- costumes -------------------------------------------------------------------------------------

def _svg_sprite(emoji: str, color: str, size: int = 64) -> str:
    r = size // 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
            f'<circle cx="{r}" cy="{r}" r="{r - 2}" fill="{color}" stroke="#ffffff" stroke-width="3"/>'
            f'<text x="{r}" y="{r + size * 0.16:.0f}" font-size="{size * 0.5:.0f}" text-anchor="middle" '
            f'font-family="Segoe UI Emoji, Apple Color Emoji, sans-serif">{html.escape(emoji)}</text></svg>')


def _svg_backdrop(spec: Spec) -> str:
    top, bottom = spec.background
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="480" height="360" viewBox="0 0 480 360">'
            '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient></defs>'
            '<rect width="480" height="360" fill="url(#g)"/>'
            f'<text x="240" y="40" font-size="26" font-weight="bold" fill="#ffffff" text-anchor="middle" '
            f'font-family="Segoe UI, Arial, sans-serif">{html.escape(spec.title)}</text>'
            f'<text x="240" y="64" font-size="14" fill="#e0f2fe" text-anchor="middle" '
            f'font-family="Segoe UI, Arial, sans-serif">{html.escape(spec.instructions)}</text>'
            '<text x="240" y="352" font-size="10" fill="#ffffff" fill-opacity="0.6" text-anchor="middle" '
            'font-family="Segoe UI, Arial, sans-serif">Made with JARVIS · press the green flag</text></svg>')


# --- blocks ------------------------------------------------------------------------------------------

class Blocks:
    """Builds a sprite's blocks dictionary the way Scratch 3 stores it."""

    def __init__(self, prefix: str):
        self.prefix = prefix
        self.blocks: dict[str, dict] = {}
        self.count = 0
        self.tops = 0

    def _id(self) -> str:
        self.count += 1
        return f"{self.prefix}{self.count}"

    def _add(self, opcode, inputs=None, fields=None, shadow=False, mutation=None) -> str:
        bid = self._id()
        block = {"opcode": opcode, "next": None, "parent": None, "inputs": inputs or {}, "fields": fields or {},
                 "shadow": shadow, "topLevel": False}
        if mutation is not None:
            block["mutation"] = mutation
        self.blocks[bid] = block
        return bid

    # inputs
    @staticmethod
    def num(value) -> list:
        return [1, [4, str(value)]]

    @staticmethod
    def text(value) -> list:
        return [1, [10, str(value)]]

    def reporter(self, rid: str, kind: str = "num") -> list:
        self.blocks[rid]["parent"] = None   # set by the caller's _own
        return [3, rid, [4, "0"] if kind == "num" else [10, ""]]

    def var(self, name: str, vid: str) -> list:
        return [3, [12, name, vid], [10, ""]]

    def _own(self, parent: str, inputs: dict) -> None:
        for value in inputs.values():
            if isinstance(value, list) and len(value) >= 2 and isinstance(value[1], str) and value[1] in self.blocks:
                self.blocks[value[1]]["parent"] = parent

    def op(self, opcode, inputs=None, fields=None, mutation=None) -> str:
        bid = self._add(opcode, inputs, fields, mutation=mutation)
        self._own(bid, inputs or {})
        return bid

    def menu(self, opcode: str, field_name: str, value: str) -> list:
        mid = self._add(opcode, fields={field_name: [value, None]}, shadow=True)
        return [1, mid]

    def chain(self, ids: list[str]) -> str | None:
        """Link statements in order; return the first."""
        ids = [i for i in ids if i]
        for a, b in zip(ids, ids[1:]):
            self.blocks[a]["next"] = b
            self.blocks[b]["parent"] = a
        return ids[0] if ids else None

    def substack(self, ids: list[str]) -> list:
        first = self.chain(ids)
        return [2, first] if first else [1, None]

    def c_block(self, opcode, body: list[str], inputs=None, body2: list[str] | None = None) -> str:
        inputs = dict(inputs or {})
        inputs["SUBSTACK"] = self.substack(body)
        if body2 is not None:
            inputs["SUBSTACK2"] = self.substack(body2)
        bid = self.op(opcode, inputs)
        for key in ("SUBSTACK", "SUBSTACK2"):
            ref = inputs.get(key)
            if ref and ref[1]:
                self.blocks[ref[1]]["parent"] = bid
        return bid

    def hat(self, opcode, body: list[str], fields=None, inputs=None) -> str:
        bid = self._add(opcode, inputs, fields)
        self.blocks[bid].update({"topLevel": True, "x": 40, "y": 40 + self.tops * 260})
        self.tops += 1
        first = self.chain(body)
        if first:
            self.blocks[bid]["next"] = first
            self.blocks[first]["parent"] = bid
        return bid

    # common blocks
    def goto_xy(self, x, y) -> str:
        return self.op("motion_gotoxy", {"X": x if isinstance(x, list) else self.num(x),
                                         "Y": y if isinstance(y, list) else self.num(y)})

    def random(self, low, high) -> list:
        return self.reporter(self.op("operator_random", {"FROM": self.num(low), "TO": self.num(high)}))

    def touching(self, sprite: str) -> list:
        tid = self.op("sensing_touchingobject",
                      {"TOUCHINGOBJECTMENU": self.menu("sensing_touchingobjectmenu", "TOUCHINGOBJECTMENU", sprite)})
        self.blocks[self.blocks[tid]["inputs"]["TOUCHINGOBJECTMENU"][1]]["parent"] = tid
        return [2, tid]

    def key_pressed(self, key: str) -> list:
        kid = self.op("sensing_keypressed", {"KEY_OPTION": self.menu("sensing_keyoptions", "KEY_OPTION", key)})
        self.blocks[self.blocks[kid]["inputs"]["KEY_OPTION"][1]]["parent"] = kid
        return [2, kid]

    def compare(self, opcode: str, left: list, right: list) -> list:
        return [2, self.op(opcode, {"OPERAND1": left, "OPERAND2": right})]

    def join(self, a: list, b: list) -> list:
        return self.reporter(self.op("operator_join", {"STRING1": a, "STRING2": b}), "text")

    def set_var(self, name, vid, value) -> str:
        return self.op("data_setvariableto", {"VALUE": value if isinstance(value, list) else self.text(value)},
                       {"VARIABLE": [name, vid]})

    def change_var(self, name, vid, by) -> str:
        return self.op("data_changevariableby", {"VALUE": by if isinstance(by, list) else self.num(by)},
                       {"VARIABLE": [name, vid]})

    def say_for(self, message: list, secs=2) -> str:
        return self.op("looks_sayforsecs", {"MESSAGE": message, "SECS": self.num(secs)})

    def stop_all(self) -> str:
        return self.op("control_stop", fields={"STOP_OPTION": ["all", None]},
                       mutation={"tagName": "mutation", "children": [], "hasnext": "false"})

    def ypos(self) -> list:
        return self.reporter(self.op("motion_yposition"))


# --- the games ------------------------------------------------------------------------------------------

VARS = {"Score": "var_score", "Lives": "var_lives", "Speed": "var_speed", "Time": "var_time"}


def _player_and_thing(spec: Spec, player_blocks: dict, thing_blocks: dict, thing_y: int = 180) -> list[dict]:
    return [
        _sprite(spec.player["name"], player_blocks, _svg_sprite(spec.player["emoji"], spec.player["color"], 72),
                0, -140, 1),
        _sprite(spec.thing["name"], thing_blocks, _svg_sprite(spec.thing["emoji"], spec.thing["color"], 56),
                0, thing_y, 2),
    ]


def _catch(spec: Spec) -> tuple[list[dict], list[str]]:
    p = Blocks("p")
    p.hat("event_whenflagclicked", [p.goto_xy(0, -140), p.c_block("control_forever", [
        p.op("motion_setx", {"X": p.reporter(p.op("sensing_mousex"))})])])
    t = Blocks("t")
    S, L, V = ("Score", VARS["Score"]), ("Lives", VARS["Lives"]), ("Speed", VARS["Speed"])

    def respawn():
        return t.goto_xy(t.random(-220, 220), 180)

    t.hat("event_whenflagclicked", [
        t.set_var(*S, 0), t.set_var(*L, 3), t.set_var(*V, spec.speed), respawn(),
        t.c_block("control_forever", [
            t.op("motion_changeyby", {"DY": t.reporter(t.op("operator_subtract", {
                "NUM1": t.num(0), "NUM2": t.var(*V)}))}),
            t.c_block("control_if", [t.change_var(*S, 1), t.change_var(*V, 0.3), respawn()],
                      {"CONDITION": t.touching(spec.player["name"])}),
            t.c_block("control_if", [t.change_var(*L, -1), respawn()],
                      {"CONDITION": t.compare("operator_lt", t.ypos(), t.num(-170))}),
            t.c_block("control_if", [t.say_for(t.join(t.text("Game over! Score: "), t.var(*S)), 3), t.stop_all()],
                      {"CONDITION": t.compare("operator_lt", t.var(*L), t.num(1))}),
        ]),
    ])
    return _player_and_thing(spec, p.blocks, t.blocks), ["Score", "Lives"]


def _dodge(spec: Spec) -> tuple[list[dict], list[str]]:
    p = Blocks("p")
    p.hat("event_whenflagclicked", [p.goto_xy(0, -140), p.c_block("control_forever", [
        p.c_block("control_if", [p.op("motion_changexby", {"DX": p.num(-9)})],
                  {"CONDITION": p.key_pressed("left arrow")}),
        p.c_block("control_if", [p.op("motion_changexby", {"DX": p.num(9)})],
                  {"CONDITION": p.key_pressed("right arrow")}),
    ])])
    t = Blocks("t")
    S, V = ("Score", VARS["Score"]), ("Speed", VARS["Speed"])

    def respawn():
        return t.goto_xy(t.random(-220, 220), 180)

    t.hat("event_whenflagclicked", [
        t.set_var(*S, 0), t.set_var(*V, spec.speed), respawn(),
        t.c_block("control_forever", [
            t.op("motion_changeyby", {"DY": t.reporter(t.op("operator_subtract", {
                "NUM1": t.num(0), "NUM2": t.var(*V)}))}),
            t.c_block("control_if", [t.change_var(*S, 1), t.change_var(*V, 0.25), respawn()],
                      {"CONDITION": t.compare("operator_lt", t.ypos(), t.num(-170))}),
            t.c_block("control_if", [
                t.say_for(t.join(t.text("Ouch! You dodged "), t.var(*S)), 3), t.stop_all()],
                {"CONDITION": t.touching(spec.player["name"])}),
        ]),
    ])
    return _player_and_thing(spec, p.blocks, t.blocks), ["Score"]


def _clicker(spec: Spec) -> tuple[list[dict], list[str]]:
    t = Blocks("t")
    S = ("Score", VARS["Score"])
    t.hat("event_whenflagclicked", [t.set_var(*S, 0), t.goto_xy(t.random(-200, 200), t.random(-130, 110))])
    t.hat("event_whenthisspriteclicked", [t.change_var(*S, 1),
                                          t.goto_xy(t.random(-200, 200), t.random(-130, 110))])
    stage = Blocks("s")
    T = ("Time", VARS["Time"])
    stage.hat("event_whenflagclicked", [
        stage.set_var(*T, 30),
        stage.c_block("control_repeat", [stage.op("control_wait", {"DURATION": stage.num(1)}),
                                         stage.change_var(*T, -1)], {"TIMES": stage.num(30)}),
        stage.stop_all(),
    ])
    sprites = [_sprite(spec.thing["name"], t.blocks, _svg_sprite(spec.thing["emoji"], spec.thing["color"], 64),
                       0, 0, 1)]
    return sprites, ["Score", "Time"], stage.blocks


def _quiz(spec: Spec) -> tuple[list[dict], list[str]]:
    h = Blocks("h")
    S = ("Score", VARS["Score"])
    body = [h.set_var(*S, 0), h.say_for(h.text(f"Welcome to {spec.title}!"), 2)]
    for item in spec.questions:
        ask = h.op("sensing_askandwait", {"QUESTION": h.text(item["q"])})
        right = h.compare("operator_equals", h.reporter(h.op("sensing_answer"), "text"), h.text(item["a"]))
        check = h.c_block("control_if_else", [h.say_for(h.text("Correct! 🎉"), 1.5), h.change_var(*S, 1)],
                          {"CONDITION": right},
                          body2=[h.say_for(h.text(f"Not quite — it's {item['a']}"), 2)])
        body += [ask, check]
    body.append(h.say_for(h.join(h.text("You scored "),
                                 h.join(h.var(*S), h.text(f" out of {len(spec.questions)}!"))), 4))
    h.hat("event_whenflagclicked", body)
    sprites = [_sprite(spec.player["name"], h.blocks, _svg_sprite(spec.player["emoji"], spec.player["color"], 96),
                       0, -60, 1)]
    return sprites, ["Score"]


# --- the project file -----------------------------------------------------------------------------------

_ASSETS: dict[str, bytes] = {}


def _costume(svg: str, name: str) -> dict:
    data = svg.encode("utf-8")
    digest = hashlib.md5(data).hexdigest()  # noqa: S324 — Scratch names assets by MD5; not used for security
    _ASSETS[f"{digest}.svg"] = data
    import re

    width = int(re.search(r'width="(\d+)"', svg).group(1))
    height = int(re.search(r'height="(\d+)"', svg).group(1))
    return {"name": name, "bitmapResolution": 1, "dataFormat": "svg", "assetId": digest, "md5ext": f"{digest}.svg",
            "rotationCenterX": width // 2, "rotationCenterY": height // 2}


def _sprite(name: str, blocks: dict, svg: str, x: int, y: int, layer: int) -> dict:
    return {"isStage": False, "name": name, "variables": {}, "lists": {}, "broadcasts": {}, "blocks": blocks,
            "comments": {}, "currentCostume": 0, "costumes": [_costume(svg, name.lower())], "sounds": [],
            "volume": 100, "layerOrder": layer, "visible": True, "x": x, "y": y, "size": 100, "direction": 90,
            "draggable": False, "rotationStyle": "all around"}


def build(spec: Spec) -> bytes:
    """The .sb3 file's bytes for this game."""
    _ASSETS.clear()
    stage_blocks: dict = {}
    made = {"catch": _catch, "dodge": _dodge, "clicker": _clicker, "quiz": _quiz}[spec.template](spec)
    sprites, shown = made[0], made[1]
    if len(made) > 2:
        stage_blocks = made[2]
    stage = {"isStage": True, "name": "Stage",
             "variables": {vid: [name, 0] for name, vid in VARS.items()},
             "lists": {}, "broadcasts": {}, "blocks": stage_blocks, "comments": {}, "currentCostume": 0,
             "costumes": [_costume(_svg_backdrop(spec), "backdrop")], "sounds": [], "volume": 100,
             "layerOrder": 0, "tempo": 60, "videoTransparency": 50, "videoState": "on",
             "textToSpeechLanguage": None}
    monitors = [{"id": VARS[name], "mode": "large", "opcode": "data_variable", "params": {"VARIABLE": name},
                 "spriteName": None, "value": 0, "width": 0, "height": 0, "x": 5 + 90 * i, "y": 5, "visible": True,
                 "sliderMin": 0, "sliderMax": 100, "isDiscrete": True} for i, name in enumerate(shown)]
    project = {"targets": [stage, *sprites], "monitors": monitors, "extensions": [],
               "meta": {"semver": "3.0.0", "vm": "0.2.0", "agent": "JARVIS"}}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", json.dumps(project, ensure_ascii=False))
        for name, data in _ASSETS.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def describe_blocks(spec: Spec) -> list[str]:
    """The game's scripts in words, line by line, for the live build view."""
    p, t = spec.player["name"], spec.thing["name"]
    lines = {
        "catch": [f"{p}: when green flag clicked", "    go to x: 0  y: -140", "    forever", "        set x to (mouse x)",
                  f"{t}: when green flag clicked", "    set Score to 0 · set Lives to 3", f"    set Speed to {spec.speed}",
                  "    go to x: (pick random -220 to 220)  y: 180", "    forever", "        change y by (0 − Speed)",
                  f"        if touching {p}? then change Score by 1, go back to the top",
                  "        if y position < −170 then change Lives by −1",
                  "        if Lives < 1 then say “Game over!” and stop all"],
        "dodge": [f"{p}: when green flag clicked", "    forever",
                  "        if key ← pressed? change x by −9", "        if key → pressed? change x by 9",
                  f"{t}: when green flag clicked", f"    set Score to 0 · set Speed to {spec.speed}", "    forever",
                  "        change y by (0 − Speed)", "        if y position < −170 then change Score by 1, faster",
                  f"        if touching {p}? then say “Ouch!” and stop all"],
        "clicker": [f"{t}: when green flag clicked", "    set Score to 0 · go to a random spot",
                    f"{t}: when this sprite clicked", "    change Score by 1 · jump to a random spot",
                    "Stage: when green flag clicked", "    set Time to 30", "    repeat 30: wait 1 · change Time by −1",
                    "    stop all"],
        "quiz": [f"{p}: when green flag clicked", "    set Score to 0", f"    say “Welcome to {spec.title}!”"]
        + [f"    ask “{q['q']}” and wait → if answer = {q['a']} then Score + 1" for q in spec.questions]
        + ["    say “You scored (Score)!”"],
    }
    return lines[spec.template]


def save(spec: Spec, folder: Path) -> Path:
    from . import kit

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kit.slug(spec.title, 40) or 'scratch-game'}_{kit.stamp()}.sb3"
    path.write_bytes(build(spec))
    return path
