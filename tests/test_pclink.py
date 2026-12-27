"""15.4.21q2: jobs from the phone. The server here is a dictionary; the encryption and Cowork are real."""

from __future__ import annotations

import base64
import os
import threading
import time

import pytest

from jarvis import account, cowork, pclink, security


class Server:
    def __init__(self):
        self.token, self.rows, self.clock, self.down, self.refuse_files = "", {}, 0, False, False
        self.room, self.most = 10 ** 9, 10 ** 9            # the table's own limits: characters and rows

    def _up(self):
        if self.down:
            raise account.ServerDown("down (503)")

    def link_push(self, rows):
        self._up()
        for row in rows:
            if self.refuse_files and row["part"].startswith("file-"):
                raise account.AccountError("Too much waiting (400)")
            size = sum(len(r["ciphertext"]) for r in self.rows.values())
            if row["part"] != "here" and (size > self.room or len(self.rows) >= self.most):
                raise account.AccountError("Too much waiting (400)")      # also when the row exists already
            assert len(row["ciphertext"]) < 2_000_000
            self.clock += 1
            self.rows[(row["job_id"], row["part"])] = dict(row, age_seconds=0, updated_at=self.clock)

    def link_pull(self, parts):
        self._up()
        return sorted((dict(r) for (_, p), r in self.rows.items() if p in parts), key=lambda r: r["updated_at"])

    def link_delete(self, job_id, part):
        self._up()
        self.rows.pop((job_id, part), None)


class World:
    def __init__(self):
        self.server = Server()
        self.key = os.urandom(32)
        self.manager = cowork.Manager()
        self.manager.brain_factory = lambda: None
        self.link = pclink.Link(self.account, self.manager)
        self.link._thread = threading.current_thread()          # "running", with the rounds made by hand
        security.permissions.remote = self.link.ask

    def account(self):
        acct = account.Account(self.server)
        acct.state = {"user_id": "u1", "data_key": account.b64(self.key), "email": "ada@example.com",
                      "access_token": "t", "refresh_token": "r", "expires_at": time.time() + 3600}
        return acct

    def send(self, part, payload, job="job-00000001"):          # what the phone does
        self.account().link_push([(job, part, payload)])

    def job(self, goal="write a poem", job="job-00000001", **more):
        self.send("job", {"goal": goal, "at": time.time(), **more}, job)

    def state(self, job="job-00000001"):
        return next((r["payload"] for r in self.account().link_pull(("state",)) if r["job_id"] == job), None)

    def until(self, wanted, job="job-00000001", seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            self.link.step()
            state = self.state(job)
            if state and wanted(state):
                return state
            time.sleep(0.03)
        raise AssertionError(f"never happened; last state: {self.state(job)}")


@pytest.fixture
def world(base, monkeypatch):
    monkeypatch.setenv(pclink.SETTING, "on")
    asked = []
    security.permissions.set_asker(lambda request: asked.append(request) or True)
    w = World()
    w.asked_here = asked
    yield w
    for mine in w.link.jobs:
        w.link._stop_job(mine)
    security.permissions.remote = None
    security.permissions.enabled = True


def runner(monkeypatch, work):
    monkeypatch.setitem(cowork.RUNNERS, "general", work)


def test_off_until_switched_on(base, monkeypatch):
    monkeypatch.delenv(pclink.SETTING, raising=False)
    assert not pclink.enabled()
    link = pclink.Link(lambda: pytest.fail("asked the server while off"))
    link.start()
    assert not link.running
    monkeypatch.setenv(pclink.SETTING, "on")
    assert pclink.enabled()
    security.privacy.on = True
    assert not pclink.enabled()


def test_a_job_is_done_and_the_file_comes_back(world, monkeypatch, tmp_path):
    data = os.urandom(2_300_000)                                 # three pieces

    def work(ctx):
        ctx.plan("Write it")
        path = tmp_path / "poem.txt"
        path.write_bytes(data)
        ctx.output(path)
        ctx.step(0, "done")
        return "Here is your poem."

    runner(monkeypatch, work)
    world.job()
    state = world.until(lambda s: s["status"] == "done")
    assert state["result"] == "Here is your poem." and state["goal"] == "write a poem"
    assert state["files"] == [{"name": "poem.txt", "size": len(data), "parts": 3}]
    rows = {r["part"]: r["payload"] for r in world.account().link_pull(("file-0-0", "file-0-1", "file-0-2"))}
    assert b"".join(base64.b64decode(rows[f"file-0-{n}"]["data"]) for n in range(3)) == data
    assert ("job-00000001", "job") not in world.server.rows      # taken


def test_the_server_only_sees_ciphertext(world, monkeypatch):
    runner(monkeypatch, lambda ctx: "secret answer")
    world.job("my secret plan")
    world.until(lambda s: s["status"] == "done")
    assert "secret" not in repr(world.server.rows)


@pytest.mark.parametrize("allow", [True, False])
def test_the_phone_is_asked_and_not_the_pc(world, monkeypatch, allow):
    def work(ctx):
        ctx.allow(security.READ_FILE, "cv.pdf")
        return "read it"

    runner(monkeypatch, work)
    world.job()
    ask = world.until(lambda s: s.get("ask"))["ask"]
    assert ask["title"] == security.READ_FILE.title and ask["detail"] == "cv.pdf"
    world.send("answer", {"ask": "some-other-question", "allow": True})
    world.link.step()
    assert world.link.jobs[0].question is not None               # an answer to another question counts for nothing
    world.send("answer", {"ask": ask["id"], "allow": allow})
    state = world.until(lambda s: s["status"] in {"done", "failed"})
    assert state["status"] == ("done" if allow else "failed") and state["ask"] is None
    assert world.asked_here == []


def test_questions_switched_off_at_the_pc_still_ask_the_phone(world, monkeypatch):
    security.permissions.enabled = False
    runner(monkeypatch, lambda ctx: ctx.allow(security.READ_MAIL, "inbox") or "ok")
    world.job()
    ask = world.until(lambda s: s.get("ask"))["ask"]
    world.send("answer", {"ask": ask["id"], "allow": "yes"})     # only a real true is a yes
    assert world.until(lambda s: s["status"] in {"done", "failed"})["status"] == "failed"


def test_no_answer_means_no(world, monkeypatch):
    monkeypatch.setattr(pclink, "ASK_SECONDS", 0.3)
    runner(monkeypatch, lambda ctx: ctx.allow(security.INSTALL_APP, "x") or "installed")
    world.job()
    assert world.until(lambda s: s["status"] in {"done", "failed"})["status"] == "failed"


def test_a_job_started_at_the_pc_is_asked_at_the_pc(world, monkeypatch):
    runner(monkeypatch, lambda ctx: ctx.allow(security.READ_FILE, "a.txt") or "ok")
    job = world.manager.start("write a poem", "general", wait=True)
    assert job.status == "done" and len(world.asked_here) == 1


def test_a_job_never_runs_twice(world, monkeypatch):
    ran = []
    runner(monkeypatch, lambda ctx: ran.append(1) or "ok")
    world.job()
    copy = dict(world.server.rows[("job-00000001", "job")])
    world.until(lambda s: s["status"] == "done")
    world.server.rows[("job-00000001", "job")] = dict(copy)      # the server sends the old row again
    world.link.step()
    again = pclink.Link(world.account, world.manager)            # and once more after a restart
    world.server.rows[("job-00000001", "job")] = dict(copy)
    again.step()
    time.sleep(0.1)
    assert ran == [1]


def test_a_row_moved_to_another_job_is_not_accepted(world, monkeypatch):
    runner(monkeypatch, lambda ctx: pytest.fail("ran"))
    world.job()
    row = world.server.rows.pop(("job-00000001", "job"))
    world.server.rows[("job-00000002", "job")] = dict(row, job_id="job-00000002")
    world.link.step()
    assert world.link.jobs == [] and world.server.rows.keys() == {("pc", "here")}


def test_an_old_job_is_refused(world, monkeypatch):
    runner(monkeypatch, lambda ctx: pytest.fail("ran"))
    world.job()
    world.server.rows[("job-00000001", "job")]["age_seconds"] = pclink.FRESH_SECONDS + 1
    assert "too old" in world.until(lambda s: s["status"] == "failed")["error"]


def test_stop_from_the_phone(world, monkeypatch):
    runner(monkeypatch, lambda ctx: ctx.wait(30) or "never")
    world.job()
    world.until(lambda s: s["status"] in {"planning", "running"})
    world.send("stop", {})
    assert world.until(lambda s: s["status"] == "stopped")


def test_switching_off_stops_the_job_and_says_no(world, monkeypatch):
    runner(monkeypatch, lambda ctx: ctx.allow(security.READ_FILE, "a") or "ok")
    world.job()
    world.until(lambda s: s.get("ask"))
    world.link.stop()
    end = time.time() + 5
    while world.manager.running() and time.time() < end:
        time.sleep(0.02)
    assert world.manager.jobs[-1].status != "done" and world.asked_here == []


def test_two_jobs_run_one_after_the_other(world, monkeypatch):
    gate = threading.Event()
    runner(monkeypatch, lambda ctx: (gate.wait(8), "ok")[1])
    world.job()
    world.job(job="job-00000002")
    world.until(lambda s: s["status"] == "waiting", "job-00000002")
    assert len(world.manager.running()) == 1
    gate.set()
    world.until(lambda s: s["status"] == "done", "job-00000002")


def test_a_file_that_is_too_big_or_refused_stays_on_the_pc(world, monkeypatch, tmp_path):
    monkeypatch.setattr(pclink, "FILE_LIMIT", 10)
    (tmp_path / "big.bin").write_bytes(b"x" * 11)
    (tmp_path / "small.txt").write_bytes(b"x")
    world.server.refuse_files = True

    def work(ctx):
        ctx.output(tmp_path / "big.bin")
        ctx.output(tmp_path / "small.txt")
        return "ok"

    runner(monkeypatch, work)
    world.job()
    state = world.until(lambda s: s["status"] == "done")
    assert [(f["name"], f["parts"]) for f in state["files"]] == [("big.bin", 0), ("small.txt", 0)]


def test_the_result_arrives_after_the_server_was_down(world, monkeypatch):
    gate = threading.Event()
    runner(monkeypatch, lambda ctx: (gate.wait(8), "ok")[1])
    world.job()
    world.link.step()
    world.server.down = True
    gate.set()
    while world.manager.running():
        time.sleep(0.02)
    with pytest.raises(account.ServerDown):
        world.link.step()
    world.server.down = False
    assert world.until(lambda s: s["status"] == "done")["result"] == "ok"


def test_a_job_cut_off_by_closing_jarvis_is_reported(world):
    world.send("state", {"status": "running", "goal": "x", "ask": {"id": "1"}}, "job-0000000a")
    world.link.step()
    state = world.state("job-0000000a")
    assert state["status"] == "failed" and state["ask"] is None and "closed" in state["error"]


def test_signed_out_says_so(base, monkeypatch):
    monkeypatch.setenv(pclink.SETTING, "on")
    link = pclink.Link(lambda: account.Account(Server()))
    link.step()
    assert "Sign in" in link.note


@pytest.mark.parametrize("goal, kind", [
    ("make a presentation about volcanoes", "slides"),
    ("create a 6 slide powerpoint on renewable energy", "slides"),
    ("volkanlar hakkında bir sunum hazırla", "slides"),
    ("build a website for our robotics team", "website"),
    ("okul kulübümüz için bir web sitesi yap", "website"),
    ("research the best student laptops", "research"),
    ("write a letter to my teacher", "general"),
    ("summarise my notes about website design", "general"),
    ("find out which website is the best for maps", "research"),
])
def test_cowork_knows_slides_and_websites(goal, kind):
    assert cowork.detect_kind(goal) == kind


def test_cowork_makes_a_real_powerpoint(base, monkeypatch):
    from pptx import Presentation

    class Brain:
        def ask_once(self, prompt, **kwargs):
            return ('{"title": "Volcanoes", "subtitle": "s", "slides": ['
                    '{"title": "What they are", "bullets": ["Hot", "Loud"], "notes": "n"},'
                    '{"title": "Where", "bullets": ["Iceland"], "notes": "n"}]}')

    manager = cowork.Manager()
    manager.brain_factory = Brain
    job = manager.start("make a 3 slide presentation about volcanoes", wait=True)
    assert job.status == "done", job.error
    assert job.outputs[0].endswith(".pptx") and len(Presentation(job.outputs[0]).slides) >= 2


def test_the_coding_agent_runs_only_when_the_phone_asked_for_it(world):
    seen = []
    world.manager.project_agent = lambda goal, on_progress=None, should_continue=None: (
        seen.append(goal) or on_progress("reading") or "Changed 2 files.")
    world.job("fix the login page", kind="project")
    assert world.until(lambda s: s["status"] == "done")["result"] == "Changed 2 files."
    assert seen == ["fix the login page"]


def _makes_a_file(tmp_path, size):
    def work(ctx):
        ctx.plan("Write it")
        path = tmp_path / f"big{ctx.job.id}.bin"
        path.write_bytes(os.urandom(size))
        ctx.output(path)
        ctx.step(0, "done")
        return "Done."
    return work


def test_a_full_server_never_keeps_the_phone_waiting(world, monkeypatch, tmp_path):
    """The files of this job fill the last room: it is still reported as done, and the files stay on the PC."""
    runner(monkeypatch, _makes_a_file(tmp_path, 2_500_000))
    world.server.room = 4_000_000                                # the last piece fits, then nothing does
    world.job()
    state = world.until(lambda s: s["status"] == "done")
    assert state["result"] == "Done." and state["files"][0]["parts"] == 0
    assert not [part for _, part in world.server.rows if part.startswith("file-")]


def test_half_a_file_is_not_left_on_the_server(world, monkeypatch, tmp_path):
    runner(monkeypatch, _makes_a_file(tmp_path, 2_500_000))
    world.server.room = 1_000_000                                # one piece goes, the second is refused
    world.job()
    state = world.until(lambda s: s["status"] == "done")
    assert state["files"][0]["parts"] == 0
    assert not [part for _, part in world.server.rows if part.startswith("file-")]


def test_too_many_rows_drops_the_oldest_finished_job(world, monkeypatch):
    runner(monkeypatch, lambda ctx: "Done.")
    for n in (1, 2):
        world.job(job=f"job-0000000{n}")
        world.until(lambda s: s["status"] == "done", job=f"job-0000000{n}")
    world.job(job="job-00000003")
    world.server.most = len(world.server.rows) - 1               # taking the job frees its row, and that's all
    world.until(lambda s: s["status"] == "done", job="job-00000003")
    assert world.state("job-00000001") is None and world.state("job-00000002")["status"] == "done"


def test_off_and_on_again_quickly_really_is_on(world, monkeypatch):
    link = pclink.Link(world.account, world.manager)
    inside, go = threading.Event(), threading.Event()
    rounds = []

    def step():
        rounds.append(threading.current_thread())
        inside.set()
        go.wait(5)

    monkeypatch.setattr(link, "step", step)
    link.start()
    assert inside.wait(5)
    first = link._thread
    link.stop()                                                  # its round is still waiting for the server
    link.start()
    try:
        assert link._thread is not first and link.running
        go.set()
        first.join(5)
        assert not first.is_alive() and link.running
    finally:
        go.set()
        link.stop()
        link._thread.join(5)
