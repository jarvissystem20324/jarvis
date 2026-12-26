"""15.4: Artifacts — what JARVIS and its agents made, in one place."""

from __future__ import annotations

import os
import time
from datetime import date, datetime

import pytest

from test_eight import jarvis  # noqa: F401 — fixture
from test_gui import _display_available, app, inline_workers  # noqa: F401 — fixtures

from jarvis import artifacts, config, security

needs_window = pytest.mark.skipif(not _display_available(), reason="no display")


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(artifacts, "on_added", None)


def put(base, name, text="x", age=0):
    path = base / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    moment = time.time() - age
    os.utime(path, (moment, moment))
    return path


def names(**kw):
    return [a.path.name for a in artifacts.items(**kw)]


def test_everything_in_the_output_folder_is_there_newest_first(base):
    put(base, "output/documents/essay.docx", age=300)
    put(base, "output/documents/moon.pptx", age=100)
    put(base, "output/websites/site.html", age=200)
    put(base, "output/documents/data.xlsx", age=400)
    assert names() == ["moon.pptx", "site.html", "essay.docx", "data.xlsx"]
    assert [a.kind for a in artifacts.items()] == ["slides", "web", "documents", "sheets"]
    assert names(kind="web") == ["site.html"]
    assert names(search="slides MOON") == ["moon.pptx"]


def test_scratch_files_and_design_previews_are_left_out(base):
    put(base, "output/documents/.pages/1/page.png")
    put(base, "output/documents/.handout_1.docx")
    put(base, "output/code/tool.min.js")
    put(base, "output/designs/poster.jdesign")
    put(base, "output/designs/poster.png")
    put(base, "output/designs/export.png")
    assert sorted(names()) == ["export.png", "poster.jdesign"]


def test_an_agents_files_say_who_made_them_even_outside_the_folder(base):
    page = put(base, "my-project/index.html")
    report = put(base, "output/cowork/offers.xlsx")
    assert [a.path for a in artifacts.add([page, base / "gone.pdf", put(base, "my-project/app.js")], "Coding agent")] == [page]
    artifacts.add([str(report)], "Cowork", "Compare the offers")
    found = {a.path.name: a for a in artifacts.items()}
    assert found["index.html"].source == "Coding agent" and not found["index.html"].inside
    assert found["offers.xlsx"].source == "Cowork" and found["offers.xlsx"].inside
    assert names(search="compare") == ["offers.xlsx"]
    artifacts.add([page], "Coding agent")              # made again: still one entry
    assert sorted(names()) == ["index.html", "offers.xlsx"]
    page.unlink()                                      # undone or deleted: off the page
    assert names() == ["offers.xlsx"]


def test_privacy_mode_writes_nothing_down(base, monkeypatch):
    monkeypatch.setattr(security.privacy, "on", True)
    page = put(base, "my-project/index.html")
    assert len(artifacts.add([page], "Coding agent")) == 1
    assert not (config.get_data_dir() / "artifacts.json").exists() and names() == []


def test_a_damaged_list_is_not_the_end(base):
    put(base, "data/artifacts.json", "{not json")
    put(base, "output/documents/essay.docx")
    assert names() == ["essay.docx"]
    put(base, "data/artifacts.json", '[1, {"x": 2}]')
    assert names() == ["essay.docx"]


def test_the_projects_plumbing_is_not_an_artifact(base):
    wrote = ["index.html", "about.html", "README.md", "requirements.txt", "app.py", "style.css", "logo.svg"]
    assert [p.name for p in artifacts.from_project(wrote)] == ["index.html", "about.html", "logo.svg"]


def test_a_finished_cowork_job_lands_in_artifacts(base, monkeypatch):
    from jarvis import cowork

    told = []
    monkeypatch.setattr(artifacts, "on_added", told.append)
    manager = cowork.Manager() if hasattr(cowork, "Manager") else type(cowork.manager)()
    monkeypatch.setattr(manager, "save", lambda: None)
    monkeypatch.setattr(manager, "load", lambda: None)
    manager.brain_factory = lambda: None

    def runner(ctx):
        ctx.output(put(base, "output/cowork/report.docx"))
        return "ok"

    monkeypatch.setitem(cowork.RUNNERS, "general", runner)
    job = manager.start("write a report", kind="general", wait=True)
    assert job.status == "done"
    assert [(a.path.name, a.source) for a in artifacts.items()] == [("report.docx", "Cowork")]
    assert told[0][0].path.name == "report.docx"


def test_the_coding_agents_page_lands_in_artifacts(jarvis, base, monkeypatch):
    from jarvis import agent

    page = put(base, "shop/index.html")

    class Plan:
        def summary(self): return "1 step"
        def describe(self): return "write index.html"

    class Agent:
        def __init__(self, owner): self.written = []
        def make_plan(self, goal): return Plan()
        def run(self, **kw):
            self.written = [(page, None), (put(base, "shop/app.js"), None)]
            return "All done."

    monkeypatch.setattr(agent, "Agent", Agent)
    monkeypatch.setattr(security.permissions, "ask", lambda *a, **k: True)
    jarvis._agent = None
    assert jarvis.run_agent("make a shop page").endswith("In Artifacts: index.html")
    assert [(a.path.name, a.source) for a in artifacts.items()] == [("index.html", "Coding agent")]


def test_dates_read_naturally():
    from ui.pages.artifacts import when

    today = date(2026, 12, 26)
    assert when(datetime(2026, 12, 26, 9, 5).timestamp(), today) == "today 09:05"
    assert when(datetime(2026, 12, 25, 23, 0).timestamp(), today) == "yesterday 23:00"
    assert when(datetime(2026, 10, 3, 1, 0).timestamp(), today) == "03 Oct 2026"


def wait_for(app, test, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        if test():
            return
        time.sleep(0.02)
    raise AssertionError("it never happened")


@needs_window
def test_the_page_lists_filters_and_opens(app, base, inline_workers, monkeypatch):
    from jarvis.design import model, templates
    from ui import preview
    from ui.pages import artifacts as page_module

    put(base, "output/documents/essay.docx", age=50)
    inside = put(base, "output/websites/site.html", "<h1>hi</h1>", age=40)
    outside = put(base, "shop/index.html", "<h1>shop</h1>", age=30)
    artifacts.add([outside], "Coding agent", "make a shop")
    design = model.save(templates.blank("a4") if "a4" in model.FORMATS else templates.blank(next(iter(model.FORMATS))))
    app._show_tab("artifacts")
    page = app.page("artifacts")
    wait_for(app, lambda: len(page.found) == 4)
    assert len(page.rows.winfo_children()) == 4 and page.note.cget("text") == "4 of 4"

    opened, windows = [], []
    monkeypatch.setattr(page_module, "open_path", opened.append)
    monkeypatch.setattr(preview, "open_window", windows.append)
    monkeypatch.setattr(preview, "url_for", lambda folder, page: f"http://127.0.0.1:1/{folder.name}/{page.name}")
    by_name = {a.path.name: a for a in page.found}
    page.open(by_name["essay.docx"])
    page.open(by_name["site.html"])
    page.open(by_name["index.html"])
    assert opened == [by_name["essay.docx"].path]
    # JARVIS's own page is a plain file (it can't read its neighbours); a project's page is served.
    assert windows[0] == inside.resolve().as_uri() and windows[1] == "http://127.0.0.1:1/shop/index.html"

    page.filter.set("Slides")
    page.set_kind("Slides")
    wait_for(app, lambda: page.note.cget("text") == "Nothing matches.")
    page.set_kind("Designs")
    wait_for(app, lambda: len(page.found) == 1)
    page.open(page.found[0])
    app.update()
    assert app.active_tab == "design" and app.design_page().path == page.found[0].path
    assert design is not None


@needs_window
def test_a_long_list_comes_in_parts(app, base, inline_workers):
    for n in range(30):
        put(base, f"output/documents/file{n:02d}.docx", age=n)
    app._show_tab("artifacts")
    page = app.page("artifacts")
    wait_for(app, lambda: page.shown == 24)
    assert page.more.winfo_manager() == "grid"
    page.show_more()
    assert page.shown == 30 and len(page.rows.winfo_children()) == 30 and not page.more.winfo_manager()


@needs_window
def test_a_finished_agent_shows_a_card_that_opens_the_page(app, base, inline_workers, monkeypatch):
    cards = []
    monkeypatch.setattr(app, "toast", lambda title, body="", **kw: cards.append((title, body, kw["page"])))
    app._show_tab("chat")
    artifacts.add([put(base, "shop/index.html")], "Coding agent")
    assert cards == [("🗂 Coding agent finished", "index.html — click to see it in Artifacts", "artifacts")]
    app._show_tab("artifacts")                 # already looking at it: the list refreshes instead
    page = app.page("artifacts")
    wait_for(app, lambda: len(page.found) == 1)
    artifacts.add([put(base, "shop/about.html")], "Coding agent")
    wait_for(app, lambda: len(page.found) == 2)
    assert len(cards) == 1
