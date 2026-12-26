"""14.21: Cowork on the computer — Scratch games, installing programs with
permission, a search you can watch, and JARVIS's cursor. No model is called,
nothing is installed and no real keys are pressed: every outside piece is
replaced."""

from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from jarvis import apps, browse, cowork, scratch, screen, security


# --- Scratch -------------------------------------------------------------------------------------

def _project(spec) -> tuple[dict, zipfile.ZipFile]:
    archive = zipfile.ZipFile(io.BytesIO(scratch.build(spec)))
    return json.loads(archive.read("project.json")), archive


def _check_blocks(blocks: dict) -> None:
    """The links Scratch needs: every reference points at a real block, both ways."""
    for bid, block in blocks.items():
        for key in ("next", "parent"):
            ref = block.get(key)
            assert ref is None or ref in blocks, f"{bid}.{key} → {ref}"
        if block["next"]:
            assert blocks[block["next"]]["parent"] == bid, f"{block['next']} should have parent {bid}"
        if block.get("topLevel"):
            assert block["parent"] is None and "x" in block and "y" in block
        else:
            assert block["parent"] is not None, f"{bid} ({block['opcode']}) floats loose"
        for name, value in block["inputs"].items():
            assert isinstance(value, list) and value[0] in (1, 2, 3), (bid, name, value)
            if len(value) > 1 and isinstance(value[1], str):
                child = blocks[value[1]]
                assert child["parent"] == bid, f"{value[1]} in {bid}.{name} has parent {child['parent']}"
        for name, value in block["fields"].items():
            assert isinstance(value, list) and len(value) == 2, (bid, name)


@pytest.mark.parametrize("template", scratch.TEMPLATES)
def test_every_game_is_a_valid_scratch_project(template):
    spec = scratch.spec_from({"template": template, "title": "Test Game",
                              "player": {"name": "Cat", "emoji": "🐱", "color": "#ff8800"},
                              "thing": {"name": "Fish", "emoji": "🐟", "color": "#3399ff"}})
    project, archive = _project(spec)
    assert project["meta"]["semver"].startswith("3.")
    stage, *sprites = project["targets"]
    assert stage["isStage"] and sprites
    names = set(archive.namelist())
    for target in project["targets"]:
        _check_blocks(target["blocks"])
        for costume in target["costumes"]:
            assert costume["md5ext"] in names
    hats = [b for t in project["targets"] for b in t["blocks"].values() if b.get("topLevel")]
    assert any(h["opcode"] == "event_whenflagclicked" for h in hats)
    # Every variable the blocks use is the stage's.
    used = {b["fields"]["VARIABLE"][1] for t in project["targets"] for b in t["blocks"].values()
            if "VARIABLE" in b["fields"]}
    assert used <= set(stage["variables"])
    # Touching menus name a sprite that exists.
    sprite_names = {s["name"] for s in sprites}
    for t in project["targets"]:
        for b in t["blocks"].values():
            if b["opcode"] == "sensing_touchingobjectmenu":
                assert b["fields"]["TOUCHINGOBJECTMENU"][0] in sprite_names


def test_a_bad_ai_answer_still_makes_a_working_game():
    spec = scratch.spec_from({"template": "laser-tag", "player": {"color": "red"}, "speed": "fast"})
    assert spec.template == "catch" and spec.player["color"].startswith("#") and 2 <= spec.speed <= 10
    _check_blocks(_project(spec)[0]["targets"][2]["blocks"])
    quiz = scratch.spec_from({"template": "quiz"})
    assert len(quiz.questions) >= 3                     # a quiz never has no questions


def test_the_scratch_job_designs_builds_and_opens(base, allow, tmp_path, monkeypatch):
    monkeypatch.setattr(cowork.kit, "output_dir", lambda name: tmp_path)
    app = apps.known("scratch")
    monkeypatch.setattr(apps, "is_installed", lambda a: True)
    opened = []
    monkeypatch.setattr(apps, "open_file_with", lambda a, f=None: opened.append((a.name, f)) or True)
    lines_shown = []
    monkeypatch.setattr(screen, "LIVE", lambda title, lines: lines_shown.append((title, lines)))

    def answer(prompt, kwargs):
        assert "Design a small Scratch game" in prompt
        return json.dumps({"template": "dodge", "title": "Asteroid Dodge",
                           "player": {"name": "Rocket", "emoji": "🚀", "color": "#22c55e"},
                           "thing": {"name": "Rock", "emoji": "🪨", "color": "#78716c"}, "speed": 5})

    from tests.test_cowork import manager_with

    m, _brain = manager_with(answer)
    job = m.start("make a scratch game where a rocket dodges asteroids", wait=True)
    assert job.kind == "scratch" and job.status == "done", job.error
    assert opened and opened[0][0] == app.name and str(opened[0][1]).endswith(".sb3")
    assert lines_shown and "Rocket" in "\n".join(lines_shown[0][1])
    assert "green flag" in job.result


def test_without_scratch_and_a_no_it_opens_scratch_online(base, allow, tmp_path, monkeypatch):
    monkeypatch.setattr(cowork.kit, "output_dir", lambda name: tmp_path)
    monkeypatch.setattr(apps, "is_installed", lambda a: False)
    monkeypatch.setattr(apps, "install", lambda a, context="": (_ for _ in ()).throw(apps.AppError("You said no")))
    pages = []
    import webbrowser

    monkeypatch.setattr(webbrowser, "open", lambda url: pages.append(url))
    from tests.test_cowork import manager_with

    m, _brain = manager_with(lambda p, k: '{"template": "catch"}')
    job = m.start("make a scratch game", wait=True)
    assert job.status == "done" and pages == ["https://scratch.mit.edu/projects/editor/"]
    assert "Load from your computer" in job.result


@pytest.mark.parametrize("goal, kind", [
    ("make a scratch game about cats", "scratch"),
    ("scratch oyunu yap", "scratch"),
    ("install scratch", "install"),
    ("please install VS Code", "install"),
    ("search for the best student laptops in chrome", "browse"),
    ("open the browser and look up today's weather in Istanbul", "browse"),
])
def test_computer_jobs_are_recognised(goal, kind):
    assert cowork.detect_kind(goal) == kind


# --- installing ------------------------------------------------------------------------------------------

def test_installing_asks_first_and_uses_only_winget(base, monkeypatch):
    asked, ran = [], []
    monkeypatch.setattr(apps, "winget", lambda: "winget")
    security.permissions.set_asker(lambda request: asked.append(request) or True)
    app = apps.known("scratch")
    message = apps.install(app, runner=lambda cmd: ran.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""))
    assert "Installed Scratch 3" in message
    assert asked and asked[0].capability is security.INSTALL_APP and "MITMediaLab.Scratch.3" in asked[0].detail
    assert ran[0][:5] == ["winget", "install", "--id", "MITMediaLab.Scratch.3", "--exact"]
    assert "--source" in ran[0] and ran[0][ran[0].index("--source") + 1] == "winget"


def test_a_no_installs_nothing(base, monkeypatch):
    ran = []
    monkeypatch.setattr(apps, "winget", lambda: "winget")
    security.permissions.set_asker(lambda request: False)
    with pytest.raises(apps.AppError, match="said no"):
        apps.install(apps.known("vscode"), runner=lambda cmd: ran.append(cmd))
    assert ran == []


def test_a_strange_id_is_refused_before_asking(base, monkeypatch):
    asked = []
    security.permissions.set_asker(lambda request: asked.append(request) or True)
    with pytest.raises(apps.AppError):
        apps.install(apps.App("Evil", "x; rm -rf /", "?"), runner=lambda cmd: None)
    assert asked == []


def test_known_programs_by_the_words_people_use():
    assert apps.known("get me vs code please").winget_id == "Microsoft.VisualStudioCode"
    assert apps.known("install notepad++").winget_id == "Notepad++.Notepad++"
    assert apps.known("something nobody has heard of") is None


# --- the search you can watch, and the cursor -----------------------------------------------------------

class FakeBackend:
    def __init__(self):
        self.log = []

    def cursor(self):
        return (500, 500)

    def click(self, x, y):
        self.log.append(("click", x, y))

    def hotkey(self, *keys):
        self.log.append(("hotkey",) + keys)

    def enter(self):
        self.log.append(("enter",))

    def type(self, text):
        self.log.append(("type", text))

    def select_all(self):
        self.log.append(("select_all",))


def test_the_search_types_in_the_address_bar_with_the_cursor_showing(monkeypatch):
    shown = []
    backend = FakeBackend()
    hands = screen.Hands(backend=backend, pointer=lambda x, y, label, action: shown.append((x, y, label, action)))
    hands.allowed = True
    monkeypatch.setattr(browse, "browser_exe", lambda: (None, "Chrome"))
    monkeypatch.setattr(browse.time, "sleep", lambda s: None)
    monkeypatch.setattr(screen.time, "sleep", lambda s: None)
    name = browse.watch_search("best laptops", hands, launch=lambda: None, find_window=lambda t: (100, 50, 1300, 900))
    assert name == "Chrome"
    assert ("hotkey", "ctrl", "l") in backend.log and ("enter",) in backend.log
    assert "".join(t for kind, *rest in backend.log if kind == "type" for t in rest) == "best laptops"
    assert shown and shown[0][2] == "address bar" and shown[0][1] < 200   # at the top of the window


def test_the_cursor_shows_before_every_click_and_enter_is_never_a_commit():
    shown, backend = [], FakeBackend()
    hands = screen.Hands(backend=backend, pointer=lambda x, y, label, action: shown.append((x, y, action)))
    hands.allowed = True
    hands.click(300, 200, "Name field")
    assert shown == [(300, 200, "click")] and backend.log[0] == ("click", 300, 200)
    with pytest.raises(screen.ScreenError):
        hands.press_enter("Submit")
    assert ("enter",) not in backend.log


from tests.test_gui import _display_available, app  # noqa: E402,F401


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_cursor_and_live_view_appear_in_the_window(app):
    app._pointer.move(200, 200, "testing", "click")
    app.update()
    assert app._pointer.win is not None and app._pointer.win.winfo_exists()
    app._liveview.show("Building", ["when green flag clicked", "    forever"], per_char=1)
    app.update()
    assert app._liveview.win is not None


