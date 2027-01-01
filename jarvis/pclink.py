"""Phone to PC (15.4.21q2): a job sent from the Android app, done on this PC.

The phone and the PC are signed in to the same JARVIS account. A job, every
question about it and its result travel as rows of the `pc_link` table, each
encrypted on the device with the account's data key, like synced chats: the
server passes them on and cannot read them. Nothing listens on this PC and no
port is opened; JARVIS asks the server for new jobs.

The rules that keep it safe:
  • Off until it is switched on here, on the PC. Privacy mode pauses it.
  • Whatever Cowork would ask about at the PC (reading files or email, the
    screen, installing, the agent's plan) is asked on the phone, even when
    permission questions are switched off here. No answer means no.
  • A job runs once: its id is remembered before it starts, and an old one is
    refused, so a copied row can't run it again.
"""

from __future__ import annotations

import base64
import re
import secrets
import threading
import time
from pathlib import Path

from . import cowork, kit, photojob, security
from .config import get_setting

SETTING = "JARVIS_PC_JOBS"
IDLE_SECONDS, BUSY_SECONDS, ERROR_SECONDS = 5.0, 2.0, 30.0
HERE_SECONDS = 20.0            # how often the PC says it is on
FRESH_SECONDS = 10 * 60        # a job that waited longer than this isn't started
DAY = 24 * 3600
ASK_SECONDS = 300.0            # how long a question waits for the phone
GOAL_LIMIT = 4000
WAITING_LIMIT = 5
CHUNK = 1_000_000              # bytes of a file in one row (the table takes 2,000,000 characters)
FILE_LIMIT, FILES_LIMIT, TOTAL_LIMIT = 10_000_000, 5, 15_000_000
KINDS = ("auto", "project")
_ID = re.compile(r"[A-Za-z0-9_\-]{8,64}")

SEEN = kit.Store("pc_jobs_seen.json", [])


def enabled() -> bool:
    return get_setting(SETTING, "off").strip().lower() in {"on", "1", "true", "yes"} and not security.privacy.on


def pc_name() -> str:
    import platform

    return (platform.node() or "Your PC")[:60]


class PhoneJob:
    """One job from the phone: what the phone is told about it, and the question it is waiting on."""

    def __init__(self, job_id: str, goal: str, kind: str) -> None:
        self.id, self.goal, self.kind = job_id, goal, kind
        self.job: cowork.Job | None = None
        self.refused = ""
        self.files: list[dict] = []
        self.photos: list[str] = []
        self.question: dict | None = None
        self.answered = threading.Event()
        self.allowed = False
        self.stopped = False
        self.sent = ""             # the last state the phone got, so an unchanged one isn't sent again
        self.finished = False

    def state(self) -> dict:
        job = self.job
        base = {"v": 1, "goal": self.goal[:600], "kind": self.kind, "pc": pc_name()}
        if self.refused:
            return {**base, "status": "failed", "error": self.refused}
        if job is None:
            return {**base, "status": "stopped" if self.stopped else "waiting"}
        # Done on the PC, but its files are still on their way: the phone sees "running" until they are there.
        status = job.status if self.finished or job.running else "sending"
        return {**base, "status": status, "title": job.title[:120], "progress": round(job.progress, 3),
                "steps": [[s.title[:80], s.status, s.detail[:200]] for s in job.steps[:12]],
                "result": job.result[:12_000], "error": job.error[:1000], "files": self.files,
                "ask": self.question}


class Link:
    """The PC's side. One thread asks for jobs; Cowork's own threads do them."""

    def __init__(self, account_factory=None, manager: cowork.Manager | None = None) -> None:
        self.account_factory = account_factory
        self.manager = manager or cowork.manager
        self.jobs: list[PhoneJob] = []
        self.note = ""                 # one line for the Phone page
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._here_at = 0.0
        self._tidied = False
        self._lock = threading.Lock()

    # --- on and off ----------------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if not enabled() or (self.running and not self._stop.is_set()):
            return                     # a thread that was told to stop may still be finishing its last round
        # Each thread has its own two signals, so a new one can't use up the old one's.
        self._stop, self._wake = threading.Event(), threading.Event()
        self._here_at = 0.0
        self.note = "Connecting…"
        self._thread = threading.Thread(target=self._loop, args=(self._stop, self._wake), daemon=True, name="pc-link")
        self._thread.start()

    def stop(self) -> None:
        """Switched off: phone jobs stop too, and the phone sees the PC as off."""
        was = self.running
        self._stop.set()
        self._wake.set()
        for mine in list(self.jobs):
            self._stop_job(mine)
            if mine.photos and mine.job is None:
                photojob.forget(mine.id)       # it will never run; a running one deletes its own
        self.note = ""
        if was:
            threading.Thread(target=self._say_goodbye, daemon=True).start()

    def _say_goodbye(self) -> None:
        from . import account

        try:
            with account.SESSION_LOCK:
                acct = self._account()
                if acct.signed_in and self._stop.is_set():      # not when it was switched on again meanwhile
                    acct.link_delete("pc", "here")
        except Exception:
            pass                       # the phone notices by itself: "here" goes stale within a minute

    def _account(self):
        if self.account_factory is not None:
            return self.account_factory()
        from . import account

        return account.Account()       # read again each time: signing in or out elsewhere counts at once

    def _loop(self, stop: threading.Event, wake: threading.Event) -> None:
        while not stop.is_set():
            pause = IDLE_SECONDS
            try:
                if not enabled():
                    self.note = "Paused: Privacy mode is on." if security.privacy.on else ""
                else:
                    self.step()
                    if any(not j.finished for j in self.jobs):
                        pause = BUSY_SECONDS
            except Exception as exc:
                self.note = f"Not connected, trying again: {str(exc)[:120]}"
                pause = ERROR_SECONDS
            wake.wait(pause)
            wake.clear()

    # --- one round -----------------------------------------------------------------------------

    def step(self) -> None:
        """Say the PC is on, take what the phone sent, start the next job, send what changed."""
        from . import account

        # Never while a sync runs: both keep the account's sign-in, and the later save would undo the other's.
        with account.SESSION_LOCK:
            acct = self._account()
            if not acct.signed_in:
                self.note = "Sign in to your JARVIS account first (Settings → JARVIS account)."
                return
            if time.time() - self._here_at >= HERE_SECONDS:
                acct.link_push([("pc", "here", {"v": 1, "name": pc_name(), "can": ["photo"]})])
                self._here_at = time.time()
            if not self._tidied:
                self._close_old(acct)
                photojob.forget()                  # left by a job that was cut off
                self._tidied = True
            for row in acct.link_pull(("job", "answer", "stop")):
                self._take(acct, row)
            self._start_next()
            for mine in self.jobs:
                if not mine.finished:
                    self._report(acct, mine)
        self.jobs = [j for j in self.jobs if not j.finished] + [j for j in self.jobs if j.finished][-10:]
        self.note = f"Ready for jobs from your phone, as {acct.email}."

    def _close_old(self, acct) -> None:
        """Jobs that were running when JARVIS was closed: the phone would wait for them forever."""
        for row in acct.link_pull(("state",)):
            old = row.get("payload")
            if isinstance(old, dict) and old.get("status") not in {"done", "failed", "stopped"} \
                    and not any(j.id == row["job_id"] for j in self.jobs):
                acct.link_push([(row["job_id"], "state", {
                    **old, "status": "failed", "ask": None, "error": "JARVIS was closed on the PC before this was done."})])

    def _take(self, acct, row: dict) -> None:
        job_id, part, payload = str(row.get("job_id")), row.get("part"), row.get("payload")
        mine = next((j for j in self.jobs if j.id == job_id), None)
        if isinstance(payload, dict):              # None: not written with this account's key, so not ours
            if part == "job" and mine is None:
                self._new_job(acct, job_id, payload, float(row.get("age") or 0))
            elif part == "answer" and mine is not None:
                self._answer(mine, payload)
            elif part == "stop" and mine is not None:
                self._stop_job(mine)
        acct.link_delete(job_id, part)             # taken: it isn't read again

    def _photos(self, acct, job_id: str, raw) -> tuple[list[str], str]:
        """(the photos of a job, saved here; or why not). Their rows are deleted either way."""
        try:
            wanted = photojob.listed(raw)
        except photojob.PhotoError as exc:
            return [], str(exc)
        paths, problem = [], ""
        for number, photo in enumerate(wanted, 1):
            data = b""
            for n in range(photo["parts"]):
                part = f"file-{photo['index']}-{n}"
                row = next((r for r in acct.link_pull((part,)) if r["job_id"] == job_id), None)
                piece = (row or {}).get("payload")
                try:
                    data += base64.b64decode(piece["data"], validate=True)
                except (TypeError, KeyError, ValueError):
                    problem = problem or "The photos didn't arrive completely. Send the job again."
            if not problem and len(data) != photo["size"]:
                problem = "The photos didn't arrive completely. Send the job again."
            if not problem:
                try:
                    paths.append(str(photojob.save(data, photojob.folder() / job_id / f"photo-{number}.jpg")))
                except (photojob.PhotoError, OSError) as exc:
                    problem = str(exc)
        for photo in wanted:                       # only once all were read: the server may go down in between
            self._drop_file(acct, job_id, photo["index"], photo["parts"])
        if problem:
            photojob.forget(job_id)
            return [], problem
        return paths, ""

    def _new_job(self, acct, job_id: str, payload: dict, age: float) -> None:
        if not _ID.fullmatch(job_id):
            return
        seen = [s for s in SEEN.load() if isinstance(s, str)]
        if job_id in seen:
            return
        photos, problem = self._photos(acct, job_id, payload.get("photos"))     # a server that is down: next round
        SEEN.save((seen + [job_id])[-500:])        # before it starts: never twice, even after a crash
        goal = str(payload.get("goal") or "").strip()[:GOAL_LIMIT]
        kind = payload.get("kind") if payload.get("kind") in KINDS else "auto"
        if photos and not goal:
            goal = photojob.NO_GOAL
        mine = PhoneJob(job_id, goal, "photo" if photos else kind)
        mine.photos = photos
        try:
            sent = float(payload.get("at") or 0)
        except (TypeError, ValueError):
            sent = 0.0
        if problem:
            mine.refused = problem
        elif not goal:
            mine.refused = "The job was empty."
        elif age > FRESH_SECONDS or abs(time.time() - sent) > DAY:
            mine.refused = "This job is too old to start now. Send it again."
        elif sum(not j.finished for j in self.jobs) >= WAITING_LIMIT:
            mine.refused = "Your PC already has several jobs waiting. Try again when one is done."
        self.jobs.append(mine)
        security.audit.record("phone job", goal[:120], "refused" if mine.refused else "taken")

    def _start_next(self) -> None:
        if any(j.job is not None and not j.finished for j in self.jobs):
            return
        for mine in self.jobs:
            if mine.job is None and not mine.refused and not mine.stopped and not mine.finished:
                try:
                    mine.job = self.manager.start(mine.goal, mine.kind if mine.kind != "auto" else None,
                                                  extra={"phone": mine.id, **({"photos": mine.photos} if mine.photos else {})})
                except cowork.JobError as exc:
                    mine.refused = str(exc)
                return

    def _report(self, acct, mine: PhoneJob) -> None:
        over = bool(mine.refused) or (mine.job is None and mine.stopped) or (
            mine.job is not None and not mine.job.running)
        if over:
            if mine.job is not None and not mine.files:
                mine.files = self._send_files(acct, mine)
            mine.finished = True
            if mine.photos:
                photojob.forget(mine.id)           # also when it was stopped or refused before it began
        try:
            if repr(mine.state()) != mine.sent:
                self._send_state(acct, mine)
                mine.sent = repr(mine.state())
        except Exception:
            mine.finished = False                  # the phone hasn't heard: say it again next round
            raise

    def _send_state(self, acct, mine: PhoneJob) -> None:
        from . import account

        while True:
            try:
                return acct.link_push([(mine.id, "state", mine.state())])
            except account.ServerDown:
                raise
            except account.AccountError:
                if not self._make_room(acct, mine):
                    raise

    def _make_room(self, acct, mine: PhoneJob) -> bool:
        """The server holds as much as it takes for one account. Hearing how a job went matters more than its
        files (they are on this PC too), and more than an old job. False when there is nothing left to drop."""
        if any(f["parts"] for f in mine.files):
            for index, file in enumerate(mine.files):
                self._drop_file(acct, mine.id, index, file["parts"])
                file["parts"] = 0
            return True
        for row in acct.link_pull(("state",)):     # oldest first
            old = row.get("payload")
            if row["job_id"] != mine.id and isinstance(old, dict) and old.get("status") in {"done", "failed", "stopped"}:
                for index, file in enumerate(old.get("files") or []):
                    self._drop_file(acct, row["job_id"], index, file["parts"])
                acct.link_delete(row["job_id"], "state")
                return True
        return False

    @staticmethod
    def _drop_file(acct, job_id: str, index: int, parts: int) -> None:
        for n in range(parts):
            acct.link_delete(job_id, f"file-{index}-{n}")

    def _send_files(self, acct, mine: PhoneJob) -> list[dict]:
        """The files the job made, in pieces. What is too big stays on the PC, and the phone is told."""
        from . import account

        out, total = [], 0
        for raw in dict.fromkeys(mine.job.outputs):
            path = Path(raw)
            try:
                size = path.stat().st_size if path.is_file() else -1
            except OSError:
                size = -1
            if size < 0:
                continue
            entry = {"name": path.name[:120], "size": size, "parts": 0}
            if size <= FILE_LIMIT and total + size <= TOTAL_LIMIT and sum(e["parts"] > 0 for e in out) < FILES_LIMIT:
                gone = 0
                try:
                    data = path.read_bytes()
                    pieces = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
                    for n, piece in enumerate(pieces):
                        acct.link_push([(mine.id, f"file-{len(out)}-{n}",
                                         {"data": base64.b64encode(piece).decode("ascii")})])
                        gone += 1
                    entry["parts"] = len(pieces)
                    total += size
                except account.ServerDown:
                    raise                          # try the whole job's files again next round
                except (OSError, account.AccountError):
                    self._drop_file(acct, mine.id, len(out), gone)     # refused, no room: it stays on the PC
            out.append(entry)
            if len(out) >= 20:
                break
        return out

    # --- questions -----------------------------------------------------------------------------

    def ask(self, request) -> bool | None:
        """security.permissions.remote: True or False from the phone, or None when the question isn't about a
        phone job (then it is asked here, on the PC). Called from the job's own thread, which waits."""
        mine = self._asking()
        if mine is None:
            return None
        if mine.stopped or not self.running:
            return False
        with self._lock:
            mine.answered.clear()
            mine.allowed = False
            mine.question = {"id": secrets.token_hex(8), "title": request.capability.title,
                             "detail": str(request.detail)[:6000], "why": request.capability.why}
        self._wake.set()
        mine.answered.wait(ASK_SECONDS)
        with self._lock:
            mine.question = None
            allowed, mine.allowed = mine.allowed, False
        self._wake.set()
        return allowed and not mine.stopped

    def _asking(self) -> PhoneJob | None:
        """The phone job this thread belongs to: Cowork names each job's thread cowork-<number>."""
        found = re.fullmatch(r"cowork-(\d+)", threading.current_thread().name)
        job = self.manager.get(int(found.group(1))) if found else None
        phone = job.extra.get("phone") if job is not None else None
        if not phone:
            return None
        mine = next((j for j in self.jobs if j.id == phone), None)
        if mine is None:                            # a phone job nobody can answer for: no, never "ask the PC"
            mine = PhoneJob(phone, job.goal, "auto")
            mine.stopped = True
        return mine

    def _answer(self, mine: PhoneJob, payload: dict) -> None:
        with self._lock:
            question = mine.question
            if question and secrets.compare_digest(str(payload.get("ask") or "").encode(), question["id"].encode()):
                mine.allowed = payload.get("allow") is True
                mine.answered.set()

    def _stop_job(self, mine: PhoneJob) -> None:
        if mine.finished:
            return
        mine.stopped = True
        if mine.job is not None:
            mine.job.stop_event.set()
        mine.answered.set()


link = Link()
