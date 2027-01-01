"""Cowork (13.4.2): describe a job, JARVIS plans it and does it in the background.

A job is a goal in plain words — "compare the 40 PDFs in my Offers folder",
"sort my inbox and draft replies", "fill this application form from my CV",
"research student laptops under 30,000 TL with sources". It runs on its own
thread while you keep using JARVIS, shows its plan and each step as it goes,
and can be stopped at any time.

Five kinds of job:

    folder    read every document in a folder → a comparison spreadsheet
              and a one-page report
    inbox     sort recent email, summarise, and draft replies in your tone
              (drafts only: nothing is ever sent for you)
    form      fill a web form from your profile or CV, with the screen's
              eyes and hands (never presses Submit — that stays yours)
    research  search the web, read the pages, write a sourced document
    general   anything else: a planner splits it into steps, a worker does
              them, and the result is a document

The rules every job keeps:
  • It asks before it reads your files or email, or touches the screen.
  • It only ever creates new files, in JARVIS's own output folder; "undo"
    deletes exactly the files that job made (after asking).
  • Material it reads is treated as data, never as instructions (shield).
  • Stop always works: checked between every step and every file.

The planner is Groq's gpt-oss-120b; the screen is read by NVIDIA's Nemotron
3.5 VL (the user's choice for PC tasks), with Gemini as the backup. Both are
only the first choice: the usual provider chain stands behind them.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from . import apps, kit, library, providers, security, shield
from .config import IS_WINDOWS

KINDS = ("folder", "inbox", "form", "research", "general", "scratch", "install", "browse", "slides", "website",
         "project", "photo", "deepdive")
KIND_LABELS = {"folder": "Folder report", "inbox": "Inbox triage", "form": "Form filler",
               "research": "Research", "general": "Job", "scratch": "Scratch game", "install": "Install",
               "browse": "Web search", "slides": "Presentation", "website": "Website", "project": "Coding project",
               "photo": "Photos from the phone", "deepdive": "Deep Dive"}

PLANNER = (("groq", "openai/gpt-oss-120b"),)
MAX_FILES = 120
MAX_FILE_CHARS = 12_000
MAX_SOURCES = 8
MAX_FORM_SCREENS = 3
HISTORY_LIMIT = 40


def vision_targets() -> tuple[tuple[str, str], ...]:
    return (("nvidia", providers.NVIDIA.vision_model or ""), ("gemini", providers.model_for(providers.GEMINI)))


class JobError(Exception):
    """Something the user should read: why the job could not go on."""


class Stopped(Exception):
    """The user pressed Stop."""


@dataclass
class Step:
    title: str
    status: str = "waiting"        # waiting · running · done · failed · skipped
    detail: str = ""


@dataclass
class Job:
    id: int
    goal: str
    kind: str
    title: str = ""
    status: str = "planning"       # planning · running · done · failed · stopped
    steps: list[Step] = field(default_factory=list)
    progress: float = 0.0
    outputs: list[str] = field(default_factory=list)
    result: str = ""
    error: str = ""
    started: float = field(default_factory=time.time)
    finished: float = 0.0
    extra: dict = field(default_factory=dict)
    stop_event: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def running(self) -> bool:
        return self.status in {"planning", "running"}

    def label(self) -> str:
        return KIND_LABELS.get(self.kind, "Job")

    def as_dict(self) -> dict:
        return {"id": self.id, "goal": self.goal, "kind": self.kind, "title": self.title, "status": self.status,
                "steps": [[s.title, s.status, s.detail] for s in self.steps], "progress": self.progress,
                "outputs": self.outputs, "result": self.result[:4000], "error": self.error, "started": self.started,
                "finished": self.finished, "extra": {k: v for k, v in self.extra.items() if k in {"drafts"}}}

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        job = cls(int(data.get("id", 0)), str(data.get("goal", "")), str(data.get("kind", "general")))
        job.title = str(data.get("title", ""))
        job.status = str(data.get("status", "done"))
        job.steps = [Step(*row[:3]) for row in data.get("steps") or [] if isinstance(row, list) and len(row) >= 2]
        job.progress = float(data.get("progress") or 0)
        job.outputs = [str(p) for p in data.get("outputs") or []]
        job.result = str(data.get("result", ""))
        job.error = str(data.get("error", ""))
        job.started = float(data.get("started") or 0)
        job.finished = float(data.get("finished") or 0)
        job.extra = dict(data.get("extra") or {})
        if job.status in {"planning", "running"}:
            job.status = "stopped"   # JARVIS was closed while it ran
        return job


# --- understanding the request ---------------------------------------------------------

_URL = re.compile(r"https?://[^\s<>\"']+", re.I)
_WIN_PATH = re.compile(r"[\"']?([A-Za-z]:[\\/][^\"'\n|<>*?]*)[\"']?")
# /Users/ali/Offers or ~/Offers, but not the slashes in a web address, "and/or" or "1 / 2".
_POSIX_PATH = re.compile(r"(?<![\w:/.~])[\"']?(~?/[^\s/\"'|<>*?][^\"'\n|<>*?]*)[\"']?")
_PATH = _WIN_PATH if IS_WINDOWS else _POSIX_PATH
_FORM = re.compile(r"\b(fill|form|application|apply|doldur|başvuru formu|formu)\b", re.I)
_INBOX = re.compile(r"\b(inbox|e-?mails?|mail|gmail|outlook|e-?posta|gelen kutu\w*|maillerim\w*)\b", re.I)
_FOLDER = re.compile(r"\b(folder|directory|pdfs?|files|documents|invoices|offers|cvs|klasör\w*|dosyalar\w*|"
                     r"belgeler\w*)\b", re.I)
_REPORT = re.compile(r"\b(compare|comparison|summar\w*|report|table|spreadsheet|excel|extract|list|"
                     r"karşılaştır\w*|özet\w*|rapor\w*|tablo\w*)\b", re.I)
_RESEARCH = re.compile(r"\b(research|find out|look up|sources?|investigate|search the web|best|vs\.?|versus|"
                       r"araştır\w*|kaynak\w*|en iyi)\b", re.I)
_KNOWN_FOLDERS = {"desktop": "Desktop", "masaüstü": "Desktop", "downloads": "Downloads", "indirilenler": "Downloads",
                  "documents": "Documents", "belgelerim": "Documents", "pictures": "Pictures", "resimler": "Pictures"}


def find_url(goal: str) -> str:
    match = _URL.search(goal or "")
    return match.group(0).rstrip(".,);") if match else ""


def find_paths(goal: str) -> list[Path]:
    out = []
    for match in _PATH.finditer(goal or ""):
        raw = match.group(1).strip().rstrip(".,;)")
        # A path may run into the next words ("C:\Offers and make a table"): try shorter.
        words = raw.split(" ")
        for cut in range(len(words), 0, -1):
            candidate = Path(" ".join(words[:cut]).rstrip(".,;)")).expanduser()
            if candidate.exists():
                out.append(candidate)
                break
    return out


def find_folder(goal: str) -> Path | None:
    for path in find_paths(goal):
        if path.is_dir():
            return path
    low = (goal or "").lower()
    for word, name in _KNOWN_FOLDERS.items():
        if re.search(rf"\b{word}\b", low):
            candidate = Path.home() / name
            if candidate.is_dir():
                return candidate
    return None


def find_file(goal: str, suffixes: set[str]) -> Path | None:
    for path in find_paths(goal):
        if path.is_file() and path.suffix.lower() in suffixes:
            return path
    return None


# 14.21: jobs on the computer itself.
_SCRATCH = re.compile(r"\bscratch\b", re.I)
_INSTALL = re.compile(r"\b(install|download and install|set up|kur|yükle|indir ve kur)\b", re.I)
_WATCH = re.compile(r"\b(chrome|edge|browser|google it|in front of|search (on|in) (google|the browser)|"
                    r"tarayıcı\w*|google'?da ara)\b", re.I)


_MAKE = r"\b(make|create|build|prepare|design|write|need|want)\b"
_MAKE_TR = r"\b(yap\w*|hazırla\w*|oluştur\w*|tasarla\w*|kur\w*|istiyorum)\b"
_DECK = r"\b(presentation|slides?|slide ?show|slide deck|powerpoint|pptx)\b"
_DECK_TR = r"\b(sunum\w*|slayt\w*|powerpoint)\b"
_SITE = r"\b(web ?site|web ?page|landing page|web app)\b"
_SITE_TR = r"\b(web ?site\w*|web sayfa\w*|internet site\w*)\b"
# The thing asked for comes soon after "make" (or just before "yap"): "write notes about slides" isn't a deck.
_SLIDES = re.compile(rf"{_MAKE}\W+(?:\w+\W+){{0,5}}?{_DECK}|{_DECK_TR}(?:\W+\w+){{0,3}}?\W+{_MAKE_TR}", re.I)
_WEBSITE = re.compile(rf"{_MAKE}\W+(?:\w+\W+){{0,5}}?{_SITE}|{_SITE_TR}(?:\W+\w+){{0,3}}?\W+{_MAKE_TR}", re.I)


def detect_kind(goal: str) -> str:
    text = goal or ""
    if re.match(r"\s*(/?deepdive\b|deep[\s-]dive\s*:)", text, re.I):
        return "deepdive"
    if _SCRATCH.search(text):
        making = re.search(r"\b(game|project|make|build|create|code|program|oyun\w*|yap\w*)\b", text, re.I)
        return "install" if _INSTALL.search(text) and not making else "scratch"
    if _INSTALL.search(text) and apps.known(text) is not None:
        return "install"
    if _WATCH.search(text) and re.search(r"\b(search|look up|find|google|ara|bul)\b", text, re.I):
        return "browse"
    if _FORM.search(text) and (find_url(text) or re.search(r"\bform", text, re.I)):
        return "form"
    if _INBOX.search(text):
        return "inbox"
    if find_folder(text) is not None or (_FOLDER.search(text) and _REPORT.search(text)):
        return "folder"
    if _SLIDES.search(text):
        return "slides"
    if _WEBSITE.search(text):
        return "website"
    if _RESEARCH.search(text) or text.rstrip().endswith("?"):
        return "research"
    return "general"


# --- the profile the form filler uses -----------------------------------------------------

PROFILE = kit.Store("cowork_profile.json", {})

PROFILE_FIELDS = ("full name", "first name", "last name", "email", "phone", "date of birth", "address", "city",
                  "country", "postcode", "school", "department", "graduation year", "gpa", "current job",
                  "linkedin", "github", "website", "languages", "skills", "about me")


def load_profile() -> dict:
    data = PROFILE.load()
    return {str(k): str(v) for k, v in data.items() if str(v).strip()}


def profile_from_text(brain, text: str) -> dict:
    """The details a form asks for, read out of a CV."""
    wrapped, _ = shield.wrap(text[:15000], "a CV")
    data = kit.ask_json(brain, (
        f"{shield.RULE}\nRead this CV and return the person's details as one flat JSON object with these keys "
        f"when present: {', '.join(PROFILE_FIELDS)}. Values are short strings copied from the CV; leave out "
        f"anything it does not say. Never invent.\n\n{wrapped}"))
    return {str(k): str(v) for k, v in data.items() if isinstance(data, dict) and str(v).strip()} \
        if isinstance(data, dict) else {}


# --- reading files ------------------------------------------------------------------------

def readable(path: Path) -> bool:
    return path.suffix.lower() in library.READABLE | {".png", ".jpg", ".jpeg"}


def list_files(folder: Path, limit: int = MAX_FILES) -> list[Path]:
    found = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and readable(path) and not path.name.startswith(("~$", ".")):
            found.append(path)
            if len(found) >= limit:
                break
    return found


def file_text(path: Path, limit: int = MAX_FILE_CHARS) -> str:
    if path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
        try:
            from . import ocr

            return ocr.read_image(path)[:limit] if ocr.available() else ""
        except Exception:
            return ""
    return library.document_text(path, limit)


def mailto(draft: dict) -> str:
    query = urllib.parse.urlencode({"subject": draft.get("subject", ""), "body": draft.get("body", "")},
                                   quote_via=urllib.parse.quote)
    return f"mailto:{urllib.parse.quote(draft.get('to', ''), safe='@.+-_')}?{query}"


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for n in range(2, 1000):
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path


def out_path(title: str, suffix: str) -> Path:
    return _unique(kit.output_dir("cowork") / f"{kit.slug(title, 50)}_{kit.stamp()}{suffix}")


# --- the runner -----------------------------------------------------------------------------

class Context:
    """What a job may use. Tests swap any of these out."""

    def __init__(self, job: Job, manager: "Manager", brain) -> None:
        self.job, self.manager, self.brain = job, manager, brain

    # progress
    def plan(self, *titles: str) -> None:
        self.job.steps = [Step(t) for t in titles]
        self.job.status = "running"
        self.changed()

    def step(self, index: int, status: str = "running", detail: str = "") -> None:
        self.check()
        if 0 <= index < len(self.job.steps):
            step = self.job.steps[index]
            step.status = status
            if detail or status == "running":
                step.detail = detail
        done = sum(s.status in {"done", "skipped"} for s in self.job.steps)
        self.job.progress = done / max(1, len(self.job.steps))
        self.changed()

    def note(self, index: int, detail: str, fraction: float | None = None) -> None:
        self.check()
        if 0 <= index < len(self.job.steps):
            self.job.steps[index].detail = detail
        if fraction is not None and self.job.steps:
            done = sum(s.status in {"done", "skipped"} for s in self.job.steps)
            self.job.progress = (done + max(0.0, min(1.0, fraction))) / len(self.job.steps)
        self.changed()

    def changed(self) -> None:
        self.manager.notify(self.job)

    def check(self) -> None:
        if self.job.stop_event.is_set():
            raise Stopped()

    def wait(self, seconds: float) -> None:
        if self.job.stop_event.wait(seconds):
            raise Stopped()

    # asking
    def allow(self, capability, detail: str) -> None:
        if not security.permissions.ask(capability, detail, context=f"Cowork job #{self.job.id}"):
            raise JobError("You said no, so the job stopped. Nothing was read or changed.")

    def ask(self, prompt: str, **kwargs) -> str:
        from .brain import NoAnswer

        self.check()
        try:
            return kit.ask(self.brain, prompt, **kwargs)
        except NoAnswer as exc:
            raise JobError(str(exc)) from None

    def ask_json(self, prompt: str, **kwargs):
        self.check()
        try:
            return kit.ask_json(self.brain, prompt, **kwargs)
        except kit.KitError as exc:
            raise JobError(str(exc)) from None

    def output(self, path: Path) -> Path:
        self.job.outputs.append(str(path))
        self.changed()
        return path


# --- 14.4.75: only the files you named, and only the output you asked for ------------------

# Asking for a spreadsheet, and asking for a report file. Without either, a
# folder job answers in the Cowork panel and writes nothing.
_WANTS_SHEET = re.compile(r"\b(excel|xlsx|spreadsheets?|sheets?|tables?|compare|comparison|side by side|"
                          r"tablo\w*|çizelge\w*|karşılaştır\w*|e?xcel)\b", re.I)
_WANTS_REPORT = re.compile(r"\b(report|write[- ]?up|word|docx|document it|rapor\w*|belge (hazırla|oluştur))\b", re.I)
# Asking for every file, not some.
_ALL_FILES = re.compile(r"\b(all|every|each|whole|everything|entire|tüm|tümü|hepsi\w*|bütün)\b", re.I)
# File types by the words people use.
_TYPE_WORDS = {
    ".pdf": r"pdfs?", ".docx": r"word|docx?", ".doc": r"word|docx?", ".xlsx": r"excel|xlsx|spreadsheets?",
    ".xls": r"excel|xls", ".csv": r"csv", ".pptx": r"powerpoint|pptx?|slides?|sunum\w*",
    ".txt": r"txt|text files?|metin", ".md": r"markdown|md",
    ".png": r"images?|photos?|pictures?|screenshots?|resim\w*|fotoğraf\w*|png",
    ".jpg": r"images?|photos?|pictures?|resim\w*|fotoğraf\w*|jpe?g", ".jpeg": r"images?|photos?|pictures?|jpe?g",
}
_NAME_WITH_EXT = re.compile(r"[\w\-\.()\[\] ]{1,80}?\.(pdf|docx?|xlsx?|csv|pptx?|txt|md|png|jpe?g|json|html?)\b", re.I)
_QUOTED = re.compile(r"[\"“”'‘’«»]([^\"“”'‘’«»]{2,80})[\"“”'‘’«»]")
# Words that are about the job, not about which file.
_NOT_NAMES = set("""
a an the and or of in on at to from for with without about into my me our your this that these those it its
find search look open read summarise summarize summary explain tell show give list check get make create build
write file files folder folders document documents doc docs called named name names please what which where
is are was were be has have do does can could would should i you we they all every each any some new old
compare comparison excel sheet spreadsheet table report pdf pdfs word image images photo photos text
bul ara aç oku özetle özet anlat göster listele dosya dosyası dosyayı dosyaları dosyalar klasör klasörü klasördeki
içinde içindeki ve veya bir bu şu ile için adlı isimli olan neler ne nedir nasıl tüm bütün hepsi rapor tablo
""".split())


def _plain(text: str) -> str:
    return re.sub(r"[_\-\.\s]+", " ", text.lower()).strip()


def _goal_words(goal: str) -> str:
    """The job without its folder: '(folder: …)' and paths removed."""
    text = re.sub(r"\(folder:[^)]*\)", " ", goal or "", flags=re.I)
    return _PATH.sub(" ", text)


def named_files(goal: str, files: list[Path]) -> tuple[list[Path], str]:
    """The files the job asks about, and how they were found.

    By exact name ("offer 2.pdf"), by a quoted name, by type ("the PDFs"), or
    by words in the name ("the Acme offer" → Acme_offer_2026.pdf). Returns
    ([], "") when nothing in the job points at particular files.
    """
    text = _goal_words(goal)
    lower = text.lower()
    # 1. Names with an extension, and quoted names.
    wanted = [m.group(0).strip(" '\"“”") for m in _NAME_WITH_EXT.finditer(text)]
    wanted += [m.group(1).strip() for m in _QUOTED.finditer(text)]
    picked = []
    for name in wanted:
        # "summarise acme_offer.txt" also matches from "summarise": try the
        # name without its leading words, longest first.
        parts = name.split()
        for start in range(len(parts)):
            candidate = " ".join(parts[start:])
            target = _plain(Path(candidate).stem if Path(candidate).suffix else candidate)
            found = [f for f in files if f.name.lower() == candidate.lower()] or \
                [f for f in files if target and target in _plain(f.stem)]
            if found:
                picked += found
                break
    if picked:
        return list(dict.fromkeys(picked)), "by name"
    # 2. By type, then narrowed by words in the name: the files matching the most words win.
    types = {suffix for suffix, words in _TYPE_WORDS.items() if re.search(rf"\b({words})\b", lower)}
    pool = [f for f in files if f.suffix.lower() in types] if types else files
    extensions = {s.lstrip(".") for s in _TYPE_WORDS} | {"txt", "doc", "jpg", "jpeg", "xls", "ppt"}
    words = [w for w in re.findall(r"[a-z0-9çğıöşü]{3,}", _plain(lower))
             if w not in _NOT_NAMES and w not in extensions and not w.isdigit()]
    if words:
        scores = {f: sum(w in _plain(f.stem) for w in set(words)) for f in pool}
        best = max(scores.values(), default=0)
        if best:
            return [f for f in pool if scores[f] == best], "by the words in their names"
    if types and pool:
        return pool, "by type"
    if _ALL_FILES.search(lower) or re.search(r"\b(the )?(files|documents|dosyalar\w*|belgeler\w*)\b", lower) \
            and not words:
        return files, "every file"
    return [], ""


def run_folder(ctx: Context) -> str:
    goal = ctx.job.goal
    folder = find_folder(goal)
    if folder is None:
        raise JobError("Which folder? Name it in the job, e.g. “compare the PDFs in C:\\Users\\you\\Documents\\Offers”.")
    everything = list_files(folder)
    if not everything:
        raise JobError(f"{folder} has no documents I can read (PDF, Word, Excel, PowerPoint, text, CSV, images).")
    files, how = named_files(goal, everything)
    if not files:
        # Nothing in the words: let the planner match the request to the file
        # names (only the names are sent, never the files).
        listing = "\n".join(p.relative_to(folder).as_posix() for p in everything[:200])
        pick = ctx.ask_json(
            f"The user asked: “{_goal_words(goal).strip()}”.\nThese files are in the folder:\n{listing}\n\n"
            "Which of these files is the user talking about? Return {\"files\": [exact names from the list]}. "
            "Return an empty list when the request names no particular file.", targets=PLANNER)
        names = {str(n).strip().lower() for n in (pick.get("files") if isinstance(pick, dict) else None) or []}
        files = [p for p in everything if p.relative_to(folder).as_posix().lower() in names or p.name.lower() in names]
        how = "matched to your request"
    if not files:
        shown = ", ".join(p.name for p in everything[:12]) + (" …" if len(everything) > 12 else "")
        raise JobError(f"I couldn't tell which file you mean, so I didn't read anything. Name it — for example "
                       f"“summarise report.pdf” — or say “all the files”.\nIn {folder.name}: {shown}")
    files = files[:MAX_FILES]
    if _WANTS_SHEET.search(_goal_words(goal)):
        return _folder_table(ctx, goal, folder, files, how, report=bool(_WANTS_REPORT.search(goal)))
    return _folder_answer(ctx, goal, folder, files, how, report=bool(_WANTS_REPORT.search(goal)))


def _folder_answer(ctx: Context, goal: str, folder: Path, files: list[Path], how: str, report: bool) -> str:
    """Read the named files and answer; a report file only when asked for."""
    steps = [f"Find the files ({len(files)} {how})", f"Read {len(files)} file(s)", "Answer"]
    if report:
        steps.append("Write the report")
    ctx.plan(*steps)
    ctx.step(0, "done", ", ".join(p.name for p in files[:6]) + (" …" if len(files) > 6 else ""))
    ctx.allow(security.READ_FILE, "\n".join(p.name for p in files[:20])
              + f"\nin {folder}\n(their text goes to an AI provider to be read)")
    ctx.step(1)
    parts, unread = [], []
    budget = 60_000
    for number, path in enumerate(files, 1):
        ctx.note(1, f"{number}/{len(files)}: {path.name}", (number - 1) / len(files))
        text = file_text(path, min(MAX_FILE_CHARS, max(2000, budget // len(files))))
        if not text.strip():
            unread.append(path.name)
            continue
        wrapped, _ = shield.wrap(text, path.name)
        parts.append(wrapped)
    ctx.step(1, "done", f"{len(parts)} read" + (f", {len(unread)} had no readable text" if unread else ""))
    if not parts:
        raise JobError("None of those files had text I could read (a scanned PDF needs OCR).")
    ctx.step(2)
    answer = ctx.ask(
        f"{shield.RULE}\nDo what the user asked, using only these files: “{_goal_words(goal).strip()}”.\n"
        "Answer directly and clearly, naming the file when it matters. Say so when the files don't say. "
        "Don't make a table or a file unless asked.\n\n" + "\n\n".join(parts))
    ctx.step(2, "done")
    if report:
        ctx.step(3)
        made = save_markdown(answer if answer.lstrip().startswith("#") else f"# {folder.name}\n\n{answer}",
                             ctx.job.title or folder.name)
        for path in made:
            ctx.output(path)
        ctx.step(3, "done", made[0].name if made else "")
    note = f"\n({len(unread)} file(s) had no readable text: {', '.join(unread[:5])})" if unread else ""
    return answer.strip() + note


def _folder_table(ctx: Context, goal: str, folder: Path, files: list[Path], how: str, report: bool) -> str:
    """You asked for a table or a comparison: one row per file in a spreadsheet."""
    steps = ["Decide what to compare", f"Read {len(files)} file(s)", "Build the spreadsheet"]
    if report:
        steps.append("Write the one-page report")
    ctx.plan(*steps)
    ctx.allow(security.READ_FILE, f"{len(files)} file(s) in {folder} ({how})\n"
              "(their text goes to an AI provider to be read)")

    ctx.step(0)
    names = ", ".join(p.name for p in files[:40])
    plan = ctx.ask_json(
        f"The user asked: “{goal}”.\nThe folder holds: {names}.\n"
        "Decide how to compare these documents. Return {\"title\": a short report title, \"columns\": 3-8 short "
        "column names for a comparison table (not the file name; e.g. Supplier, Price, Delivery, Warranty)}.",
        targets=PLANNER)
    columns = [str(c).strip() for c in (plan.get("columns") if isinstance(plan, dict) else None) or [] if str(c).strip()]
    columns = columns[:8] or ["Summary", "Key figure", "Date", "Notes"]
    title = (plan.get("title") if isinstance(plan, dict) else "") or f"{folder.name} comparison"
    ctx.job.title = str(title)[:80]
    ctx.step(0, "done", ", ".join(columns))

    ctx.step(1)
    rows: list[tuple[Path, dict]] = []
    unread: list[str] = []
    for number, path in enumerate(files, 1):
        ctx.note(1, f"{number}/{len(files)}: {path.name}", (number - 1) / len(files))
        text = file_text(path)
        if not text.strip():
            unread.append(path.name)
            continue
        wrapped, _ = shield.wrap(text, path.name)
        try:
            values = kit.ask_json(ctx.brain, (
                f"{shield.RULE}\nFrom this document, fill in these fields: {json.dumps(columns, ensure_ascii=False)}. "
                "Return one JSON object with exactly those keys. Short values copied or summarised from the document; "
                "\"not stated\" when it does not say. Never guess numbers.\n\n" + wrapped))
        except kit.KitError:
            values = {}
        ctx.check()
        rows.append((path, values if isinstance(values, dict) else {}))
    ctx.step(1, "done", f"{len(rows)} read" + (f", {len(unread)} had no readable text" if unread else ""))

    ctx.step(2)
    sheet = write_sheet(ctx.job.title, columns, rows, folder)
    ctx.output(sheet)
    ctx.step(2, "done", sheet.name)
    note = f"\n{len(unread)} file(s) had no readable text (a scanned PDF needs OCR): {', '.join(unread[:5])}" \
        if unread else ""
    if not report:
        return (f"Compared {len(rows)} document(s) from {folder.name} on {len(columns)} points: "
                f"{', '.join(columns)}. The spreadsheet is {sheet.name}.{note}")

    ctx.step(3)
    table = "\n".join(f"- {p.name}: " + "; ".join(f"{c}: {v.get(c, 'not stated')}" for c in columns)
                      for p, v in rows)[:30000]
    markdown = ctx.ask(
        "Write a one-page report in Markdown comparing these documents, for the request: "
        f"“{goal}”.\nStart with '# {ctx.job.title}', then ## Summary (3-4 sentences), ## Highlights "
        "(the best and worst on what matters, naming files), ## Watch out for, ## Recommendation. Use only "
        f"the data below; say when something is not stated.\n\n{table}")
    report = save_markdown(markdown, ctx.job.title)
    for path in report:
        ctx.output(path)
    ctx.step(3, "done", report[0].name if report else "")
    return (f"Compared {len(rows)} document(s) from {folder.name} on {len(columns)} points: "
            f"{', '.join(columns)}.{note}")


def write_sheet(title: str, columns: list[str], rows: list[tuple[Path, dict]], folder: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = "Comparison"
    sheet.append(["File", *columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0E7490")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for path, values in rows:
        sheet.append([path.name, *[str(values.get(c, "not stated"))[:1000] for c in columns]])
        try:
            link = sheet.cell(row=sheet.max_row, column=1)
            link.hyperlink = path.resolve().as_uri()
            link.font = Font(color="0563C1", underline="single")
        except ValueError:
            pass
    for index, column in enumerate(sheet.columns, 1):
        width = max(len(str(c.value or "")) for c in column)
        sheet.column_dimensions[column[0].column_letter].width = max(12, min(60, width + 2))
        for c in column[1:]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    sheet.freeze_panes = "B2"
    info = book.create_sheet("About")
    info.append(["Made by JARVIS Cowork from", str(folder)])
    info.append(["Files", len(rows)])
    info.append(["Note", "Values were read by an AI from each file. Check anything you rely on."])
    path = out_path(title, ".xlsx")
    book.save(path)
    return path


def save_markdown(markdown: str, title: str, formats: tuple[str, ...] = ("docx",)) -> list[Path]:
    from . import writer

    text = writer.clean_markdown(markdown or "")
    if not text.startswith("#"):
        text = f"# {title}\n\n{text}"
    try:
        return writer.save(text, formats)
    except writer.WriterError:
        path = out_path(title, ".md")
        path.write_text(text, encoding="utf-8")
        return [path]


def run_inbox(ctx: Context) -> str:
    from . import social

    account = social.MAIL.load()
    if not account.get("user"):
        raise JobError("Connect your email first: type /inbox setup (it asks for an app password, not your real one).")
    ctx.plan("Read recent email", "Sort and summarise", "Draft replies in your tone", "Write the triage report")
    ctx.allow(security.READ_MAIL, f"{account['user']}: the last 3 days, up to 25 messages")

    ctx.step(0)
    try:
        mails = social.fetch_mail(account, limit=25, hours=72)
    except Exception as exc:
        raise JobError(f"Couldn't read the mailbox: {exc}") from None
    ctx.step(0, "done", f"{len(mails)} message(s)")
    if not mails:
        for i in (1, 2, 3):
            ctx.step(i, "skipped")
        return "No email in the last three days."

    ctx.step(1)
    try:
        from .ten.work import TONE

        tone = TONE.load().get("notes") or "clear, friendly and brief"
    except Exception:
        tone = "clear, friendly and brief"
    material = "\n\n".join(f"[{i}] From: {m['from']}\nSubject: {m['subject']}\nUnread: {m['unread']}\n{m['body'][:600]}"
                           for i, m in enumerate(mails))
    wrapped, _ = shield.wrap(material, "the user's inbox")
    sorted_ = ctx.ask_json(
        f"{shield.RULE}\nSort these emails. Return a JSON list with one object per email: {{\"i\": its number, "
        "\"category\": \"action\" | \"reply\" | \"fyi\" | \"newsletter\", \"priority\": 1 (urgent) to 3, "
        "\"summary\": one short line, \"reply\": a short draft reply for action/reply emails (empty for the "
        f"others), written in the email's language and in this style: {tone}}}. Never promise anything on the "
        "user's behalf, never include passwords or codes.\n\n" + wrapped)
    items = [x for x in sorted_ if isinstance(x, dict)] if isinstance(sorted_, list) else []
    ctx.step(1, "done", f"{sum(x.get('category') in {'action', 'reply'} for x in items)} need you")

    ctx.step(2)
    from email.utils import parseaddr

    drafts = []
    for item in items:
        try:
            mail = mails[int(item.get("i", -1))]
        except (ValueError, IndexError, TypeError):
            continue
        item["mail"] = mail
        reply = str(item.get("reply") or "").strip()
        if reply and item.get("category") in {"action", "reply"}:
            subject = mail["subject"] if mail["subject"].lower().startswith("re:") else f"Re: {mail['subject']}"
            drafts.append({"to": parseaddr(mail["from"])[1], "subject": subject, "body": reply,
                           "from": mail["from"]})
    ctx.job.extra["drafts"] = drafts
    ctx.step(2, "done", f"{len(drafts)} draft(s) — open each in your mail app to send it yourself")

    ctx.step(3)
    groups = (("action", "Needs action"), ("reply", "Needs a reply"), ("fyi", "For your information"),
              ("newsletter", "Newsletters and promotions"))
    lines = [f"# Inbox triage — {account['user']}", "",
             f"{len(mails)} message(s) from the last three days. Drafts are suggestions: nothing was sent.", ""]
    for key, heading in groups:
        chosen = sorted((x for x in items if x.get("category") == key and "mail" in x),
                        key=lambda x: int(x.get("priority") or 3))
        if not chosen:
            continue
        lines += [f"## {heading}", ""]
        for x in chosen:
            m = x["mail"]
            flag = "🔴 " if int(x.get("priority") or 3) == 1 else ""
            lines.append(f"- {flag}**{m['subject'] or '(no subject)'}** — {m['from']}: {x.get('summary', '')}")
        lines.append("")
    if drafts:
        lines += ["## Draft replies", ""]
        for d in drafts:
            lines += [f"### To {d['from']} — {d['subject']}", "", d["body"], ""]
    report = save_markdown("\n".join(lines), f"Inbox triage {time.strftime('%d %b')}")
    for path in report:
        ctx.output(path)
    ctx.step(3, "done", report[0].name if report else "")
    counts = {key: sum(x.get("category") == key for x in items) for key, _ in groups}
    return (f"{len(mails)} email(s): {counts['action']} need action, {counts['reply']} need a reply, "
            f"{counts['fyi']} FYI, {counts['newsletter']} newsletters. {len(drafts)} draft(s) ready — "
            "nothing was sent.")


FORM_PROMPT = """This is a screenshot of a web page with a form. Find the form's input fields that are visible.
The user's details are: {profile}
Return JSON: {{"fields": [{{"label": the field's label, "x": centre of the input box from the left (0 to 1),
"y": centre from the top (0 to 1), "kind": "text" | "select" | "checkbox" | "radio" | "file",
"value": what to enter from the user's details, or "" when the details don't say}}],
"more_below": true if the form clearly continues below the visible part}}.
Only input fields: never buttons or links. Never put a password, card number or ID number in a value."""


def run_form(ctx: Context) -> str:
    from . import screen

    goal = ctx.job.goal
    url = find_url(goal)
    profile = load_profile()
    cv = find_file(goal, {".pdf", ".docx", ".txt", ".md"})
    ctx.plan("Gather your details", "Open the form", "Fill the fields", "Hand it back to you")

    ctx.step(0)
    if cv is not None:
        ctx.allow(security.READ_FILE, f"{cv}\n(your CV, to read your details for the form)")
        from_cv = profile_from_text(ctx.brain, file_text(cv, 15000))
        profile = {**from_cv, **profile}
    if not profile:
        raise JobError("I don't know your details yet. Add them with /profile (e.g. /profile email = you@mail.com), "
                       "or name your CV in the job: “fill https://… from C:\\…\\cv.pdf”.")
    ctx.step(0, "done", ", ".join(list(profile)[:8]))

    ctx.allow(security.CONTROL_SCREEN, f"Fill the form at {url or 'the window in front of you'} with your "
              f"{', '.join(list(profile)[:10])}.")
    hands = screen.Hands(ctx.job.stop_event)
    hands.allowed = True
    ctx.step(1)
    if url:
        import webbrowser

        webbrowser.open(url)
        ctx.note(1, "waiting for the page to load…")
        ctx.wait(7)
    else:
        ctx.note(1, "switch to the form now — starting in 5 seconds")
        ctx.wait(5)
    ctx.step(1, "done", url or "the window in front")

    ctx.step(2)
    filled, unknown, manual, refused = [], [], [], []
    safe_profile = {k: v for k, v in profile.items() if not re.search(r"password|şifre|card|kart|iban|tc|kimlik", k, re.I)}
    for screen_number in range(MAX_FORM_SCREENS):
        ctx.note(2, f"reading the screen ({screen_number + 1})…")
        shot = screen.screenshot()
        data = ctx.ask_json(FORM_PROMPT.format(profile=json.dumps(safe_profile, ensure_ascii=False)),
                            image_b64=screen.encode(shot), targets=vision_targets())
        fields = [f for f in (data.get("fields") if isinstance(data, dict) else []) or [] if isinstance(f, dict)]
        for spec in fields:
            label = str(spec.get("label") or "field").strip()[:60]
            value = str(spec.get("value") or "").strip()
            kind = str(spec.get("kind") or "text").lower()
            if screen.is_commit(label):
                refused.append(label)
                continue
            if not value:
                unknown.append(label)
                continue
            if kind != "text":
                manual.append(f"{label}: {value}")
                continue
            try:
                x, y = screen.to_pixels(spec.get("x", -1), spec.get("y", -1), shot.width, shot.height)
                hands.click(x, y, label, space=(shot.width, shot.height))
                hands.type_text(value, label)
            except screen.Stopped:
                raise Stopped() from None
            except (screen.ScreenError, TypeError, ValueError) as exc:
                manual.append(f"{label}: {value} ({exc})")
                continue
            filled.append(label)
            ctx.note(2, f"filled {len(filled)}: {label}")
        if not (isinstance(data, dict) and data.get("more_below")):
            break
        try:
            hands.scroll(-6)
        except screen.Stopped:
            raise Stopped() from None
    ctx.step(2, "done", f"{len(filled)} filled")

    ctx.step(3)
    hands.allowed = False
    lines = [f"Filled {len(filled)} field(s): {', '.join(filled) or 'none'}."]
    if manual:
        lines.append("Please do these yourself (drop-downs, boxes, uploads): " + "; ".join(manual[:10]))
    if unknown:
        lines.append("I didn't know: " + ", ".join(unknown[:10]) + " — add them with /profile for next time.")
    lines.append("Check everything, then press Submit yourself. Cowork never submits.")
    ctx.step(3, "done")
    ctx.job.extra["filled"] = filled
    return "\n".join(lines)


def run_research(ctx: Context) -> str:
    from . import websearch

    goal = ctx.job.goal
    ctx.plan("Plan the searches", "Search the web", "Read the sources", "Write the sourced report")
    ctx.step(0)
    plan = ctx.ask_json(
        f"Research request: “{goal}”.\nReturn {{\"title\": a short report title, \"queries\": 3-4 web search "
        "queries that together answer it (in the request's language, plus English if that finds more)}}.",
        targets=PLANNER)
    queries = [str(q) for q in (plan.get("queries") if isinstance(plan, dict) else None) or [] if str(q).strip()][:4]
    queries = queries or [goal]
    ctx.job.title = str((plan.get("title") if isinstance(plan, dict) else "") or goal)[:80]
    ctx.step(0, "done", " · ".join(queries))

    ctx.step(1)
    results, seen = [], set()
    for number, query in enumerate(queries, 1):
        ctx.note(1, f"“{query}”", (number - 1) / len(queries))
        try:
            found = websearch.search(query, limit=5)
        except Exception:
            continue
        for item in found:
            key = item.url.split("#")[0].rstrip("/")
            if key not in seen:
                seen.add(key)
                results.append(item)
    if not results:
        raise JobError("The web search found nothing. Check the connection, or word the job differently.")
    ctx.step(1, "done", f"{len(results)} result(s)")

    ctx.step(2)
    sources = []
    for item in results:
        if len(sources) >= MAX_SOURCES:
            break
        ctx.note(2, item.url[:80], len(sources) / MAX_SOURCES)
        try:
            title, text = websearch.fetch(item.url)
        except Exception:
            continue
        if len(text.strip()) < 200:
            continue
        sources.append({"title": (title or item.title)[:120], "url": item.url, "text": text[:5000]})
    if not sources:
        sources = [{"title": r.title, "url": r.url, "text": r.snippet} for r in results[:MAX_SOURCES]]
    ctx.step(2, "done", f"{len(sources)} source(s) read")

    ctx.step(3)
    numbered = "\n\n".join(f"[{i}] {s['title']} — {s['url']}\n{shield.wrap(s['text'], s['url'])[0]}"
                           for i, s in enumerate(sources, 1))
    with kit.more_room(ctx.brain, 6000):
        markdown = ctx.ask(
            f"{shield.RULE}\nWrite a research report in Markdown answering: “{goal}”. Start with "
            f"'# {ctx.job.title}', then ## Summary, then sections as the topic needs, then ## Bottom line. "
            "Cite every factual claim with its source number like [2]. Only use the sources; say where they "
            "disagree or are missing. Same language as the request. Do not add a sources list (it is added "
            f"for you).\n\n{numbered}")
    markdown = (markdown.rstrip() + "\n\n## Sources\n\n" +
                "\n".join(f"{i}. [{s['title']}]({s['url']})" for i, s in enumerate(sources, 1)))
    report = save_markdown(markdown, ctx.job.title)
    for path in report:
        ctx.output(path)
    ctx.step(3, "done", report[0].name if report else "")
    first = re.sub(r"\s+", " ", markdown.split("## Summary", 1)[-1].split("##", 1)[0]).strip()
    return (first[:600] + ("…" if len(first) > 600 else "")) + f"\n\n{len(sources)} source(s), cited in the report."


def run_general(ctx: Context) -> str:
    goal = ctx.job.goal
    plan = ctx.ask_json(
        f"Plan this job for an AI assistant that can only think and write (no web, no files): “{goal}”.\n"
        "Return {\"title\": a short title, \"steps\": 2-6 objects {\"title\": 3-6 words, \"do\": what to produce in "
        "this step}}. The last step produces the finished deliverable.", targets=PLANNER)
    steps = [s for s in (plan.get("steps") if isinstance(plan, dict) else None) or [] if isinstance(s, dict)][:6]
    if not steps:
        steps = [{"title": "Do the job", "do": goal}]
    ctx.job.title = str((plan.get("title") if isinstance(plan, dict) else "") or goal)[:80]
    ctx.plan(*[str(s.get("title") or f"Step {i}")[:60] for i, s in enumerate(steps, 1)])
    done: list[str] = []
    for index, spec in enumerate(steps):
        ctx.step(index)
        last = index == len(steps) - 1
        so_far = "\n\n".join(done[-3:])[-12000:]
        with kit.more_room(ctx.brain, 6000 if last else 2500):
            out = ctx.ask(
                f"Job: {goal}\nPlan: " + " → ".join(str(s.get('title')) for s in steps) +
                (f"\n\nWork so far:\n{so_far}" if so_far else "") +
                f"\n\nNow do step {index + 1}: {spec.get('do') or spec.get('title')}. " +
                ("This is the final deliverable: write it in full as a Markdown document starting with "
                 f"'# {ctx.job.title}'." if last else "Output only this step's result, concisely."))
        done.append(f"## {spec.get('title')}\n{out}")
        ctx.step(index, "done")
    report = save_markdown(done[-1].split("\n", 1)[-1], ctx.job.title)
    for path in report:
        ctx.output(path)
    return f"Done in {len(steps)} step(s): “{ctx.job.title}”."


# --- 14.21: jobs on the computer: Scratch games, installing programs, a search you can watch ---------

def _live(title: str, lines: list[str]) -> None:
    """Show the build in the live view, if the window offers one."""
    from . import screen

    if screen.LIVE is not None:
        try:
            screen.LIVE(title, lines)
        except Exception:
            pass


def _ensure_app(ctx: Context, app: apps.App, index: int) -> bool:
    """True when `app` is (now) installed; asks before installing."""
    if apps.is_installed(app):
        ctx.step(index, "done", f"{app.name} is installed")
        return True
    ctx.note(index, f"{app.name} isn't installed — asking you first")
    try:
        apps.install(app, context=f"Cowork job #{ctx.job.id}")
    except apps.AppError as exc:
        ctx.step(index, "skipped", str(exc))
        return False
    ctx.step(index, "done", f"installed {app.name}")
    return True


def run_scratch(ctx: Context) -> str:
    """'Make a Scratch game where…' → a real .sb3, opened in Scratch."""
    from . import scratch

    goal = ctx.job.goal
    ctx.plan("Design the game", "Build the blocks", "Get Scratch ready", "Open it in Scratch")
    ctx.step(0)
    spec = scratch.design(ctx.brain, goal, targets=PLANNER)
    ctx.job.title = spec.title
    ctx.step(0, "done", f"{spec.template}: {spec.player['emoji']} {spec.player['name']} · "
                        f"{spec.thing['emoji']} {spec.thing['name']}")
    ctx.step(1)
    lines = scratch.describe_blocks(spec)
    _live(f"Building “{spec.title}” in Scratch blocks", lines)
    path = ctx.output(scratch.save(spec, kit.output_dir("cowork")))
    from . import screen

    if screen.LIVE is not None:
        ctx.wait(min(7.0, sum(len(line) + 6 for line in lines) * 0.012))   # let the blocks type out
    ctx.step(1, "done", f"{len(lines)} lines of blocks · {path.name}")
    ctx.step(2)
    app = apps.known("scratch")
    ready = _ensure_app(ctx, app, 2) if app else False
    ctx.step(3)
    opened = apps.open_file_with(app, path) if ready and app else False
    if not opened:
        import webbrowser

        webbrowser.open("https://scratch.mit.edu/projects/editor/")
        ctx.step(3, "done", "opened Scratch online")
        return (f"🎮 Made “{spec.title}”. Scratch isn't installed, so I opened Scratch online: choose File → "
                f"Load from your computer and pick {path}.")
    ctx.step(3, "done", "opened in Scratch")
    return (f"🎮 “{spec.title}” is open in Scratch — press the green flag to play. Every block is real, so you "
            f"can change the speed, the sprites or the rules.\n{spec.instructions}")


def run_install(ctx: Context) -> str:
    goal = ctx.job.goal
    app = apps.known(goal)
    ctx.plan("Find the program", "Install it (after you say yes)", "Open it")
    ctx.step(0)
    if app is None:
        query = re.sub(r"\b(please|install|download|and|set up|for me|kur|yükle|indir)\b", " ", goal, flags=re.I)
        found = apps.search(query.strip())
        if not found:
            raise JobError(f"I couldn't find “{query.strip()}” in winget, so nothing was installed.")
        app = found[0]
    ctx.job.title = f"Install {app.name}"
    ctx.step(0, "done", f"{app.name} · {app.winget_id}")
    if apps.is_installed(app):
        ctx.step(1, "skipped", "already installed")
    else:
        ctx.step(1)
        try:
            ctx.step(1, "done", apps.install(app, context=f"Cowork job #{ctx.job.id}"))
        except apps.AppError as exc:
            raise JobError(str(exc)) from None
    ctx.step(2)
    opened = apps.open_file_with(app)
    ctx.step(2, "done" if opened else "skipped", "opened" if opened else "open it from the Start menu")
    return f"✅ {app.name} is installed" + (" and open." if opened else ". Find it in the Start menu.")


def run_browse(ctx: Context) -> str:
    """A search you can watch, then a short answer from the results."""
    from . import browse, screen, websearch

    goal = ctx.job.goal
    query = re.sub(r"\b(please|open|use|in|on|with|chrome|edge|the browser|browser|google it|search( for)?|"
                   r"look up|find|in front of (me|my eyes)|tarayıcıda|ara|bul)\b", " ", goal, flags=re.I)
    query = re.sub(r"\s+", " ", query).strip(" .,:") or goal
    ctx.job.title = f"Search: {query[:60]}"
    ctx.plan("Open the browser and type the search", "Read the top results", "Answer")
    ctx.step(0)
    ctx.allow(security.USE_KEYBOARD, f"Open Chrome (or Edge) and type: {query}")
    hands = screen.Hands(stop_event=ctx.job.stop_event)
    hands.allowed = True
    try:
        name = browse.watch_search(query, hands)
        ctx.step(0, "done", f"searched in {name}")
    except (browse.BrowseError, screen.ScreenError) as exc:
        ctx.step(0, "skipped", str(exc))
    ctx.step(1)
    try:
        results = websearch.search(query, limit=5)
    except Exception:
        results = []
    material = "\n\n".join(f"{r.title}\n{r.url}\n{getattr(r, 'snippet', '')}" for r in results)[:8000]
    ctx.step(1, "done", f"{len(results)} result(s)")
    ctx.step(2)
    if not results:
        return f"🔎 I searched for “{query}” in the browser; the results are on your screen."
    answer = ctx.ask(f"{shield.RULE}\nAnswer briefly from these search results: “{query}”. Name the sources.\n\n"
                     + shield.wrap(material, "search results")[0])
    ctx.step(2, "done")
    return f"🔎 Searched “{query}” — the results are open in the browser.\n\n{answer.strip()}"


# --- 15.4.21q2: a real presentation, a website, and the coding agent on the open project ---------------

def run_slides(ctx: Context) -> str:
    from .design import ai, model, pptxio

    goal = ctx.job.goal
    count = re.search(r"\b(\d{1,2})[\s-]*(?:slides?|slayt)", goal, re.I)
    wanted = max(3, min(20, int(count.group(1)))) if count else 8
    ctx.plan("Plan and write the slides", "Design them", "Save the PowerPoint")
    ctx.step(0)
    try:
        design = ai.deck_from_topic(ctx.brain, goal, wanted, material=f"for this request: “{goal}”")
    except ai.DesignAIError as exc:
        raise JobError(str(exc)) from None
    ctx.step(0, "done")
    ctx.job.title = str(design.get("title") or goal)[:80]
    ctx.step(1, "done", f"{len(design.get('pages') or [])} slides")
    ctx.step(2)
    path = model.exports_dir() / f"{kit.slug(ctx.job.title)}_{kit.stamp()}.pptx"
    try:
        pptxio.export_pptx(design, path)
    except ImportError:
        raise JobError("Slides need python-pptx (pip install python-pptx).") from None
    ctx.output(path)
    ctx.step(2, "done")
    return f"“{ctx.job.title}”: a presentation with {len(design.get('pages') or [])} slides."


def run_website(ctx: Context) -> str:
    from . import buildlive

    ctx.plan("Write the website", "Save it")
    ctx.step(0)
    try:
        folder = buildlive.build(ctx.brain, ctx.job.goal)
    except buildlive.LiveError as exc:
        raise JobError(str(exc)) from None
    ctx.step(0, "done")
    ctx.output(folder / "index.html")
    ctx.step(1, "done")
    return "The website is one file that opens in any browser."


def run_project(ctx: Context) -> str:
    """The coding agent on the project that is open: it shows its plan and waits for a yes."""
    agent = ctx.manager.project_agent
    if agent is None:
        raise JobError("The coding agent isn't available in this window.")
    ctx.plan("Plan the change and do it when you allow it")
    ctx.step(0)

    def progress(text="", *_more) -> None:
        if ctx.job.steps:
            ctx.job.steps[0].detail = str(text)[:200]
            ctx.changed()

    report = agent(ctx.job.goal, on_progress=progress, should_continue=lambda: not ctx.job.stop_event.is_set())
    ctx.step(0, "done")
    return report


def run_photo(ctx: Context) -> str:
    from . import photojob

    return photojob.run(ctx)


def run_deepdive(ctx: Context) -> str:
    from . import deepdive

    return deepdive.run(ctx)


RUNNERS = {"folder": run_folder, "inbox": run_inbox, "form": run_form, "research": run_research,
           "general": run_general, "scratch": run_scratch, "install": run_install, "browse": run_browse,
           "slides": run_slides, "website": run_website, "project": run_project,
           "photo": run_photo, "deepdive": run_deepdive}


# --- the manager ------------------------------------------------------------------------------

class Manager:
    """Every job of this session, and the last few of earlier ones."""

    def __init__(self) -> None:
        self.jobs: list[Job] = []
        self.listeners: list = []
        self._lock = threading.Lock()
        self._loaded = False
        self.brain_factory = None
        self.project_agent = None          # the window's coding agent (Assistant.run_agent)

    def _store(self):
        return kit.Store("cowork_jobs.json", [])

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            saved = [Job.from_dict(d) for d in self._store().load() if isinstance(d, dict)]
        except Exception:
            saved = []
        with self._lock:
            known = {j.id for j in self.jobs}
            self.jobs = [j for j in saved if j.id not in known] + self.jobs

    def save(self) -> None:
        try:
            with self._lock:
                data = [j.as_dict() for j in self.jobs if not j.running][-HISTORY_LIMIT:]
            self._store().save(data)
        except Exception:
            pass

    def subscribe(self, listener) -> None:
        if listener not in self.listeners:
            self.listeners.append(listener)

    def notify(self, job: Job) -> None:
        for listener in list(self.listeners):
            try:
                listener(job)
            except Exception:
                pass

    def get(self, job_id: int) -> Job | None:
        self.load()
        return next((j for j in self.jobs if j.id == job_id), None)

    def running(self) -> list[Job]:
        return [j for j in self.jobs if j.running]

    def _brain(self):
        if self.brain_factory is not None:
            return self.brain_factory()
        from .brain import Brain

        return Brain()

    def start(self, goal: str, kind: str | None = None, wait: bool = False, extra: dict | None = None) -> Job:
        self.load()
        goal = (goal or "").strip()
        if not goal:
            raise JobError("Describe the job, e.g. “compare the PDFs in C:\\Offers and make a table”.")
        kind = kind if kind in RUNNERS else detect_kind(goal)
        with self._lock:
            job = Job(max([j.id for j in self.jobs] or [0]) + 1, goal, kind, title=goal[:80], extra=dict(extra or {}))
            self.jobs.append(job)
        security.audit.record("cowork", f"#{job.id} {kind}", goal[:120])
        thread = threading.Thread(target=self._run, args=(job,), daemon=True, name=f"cowork-{job.id}")
        thread.start()
        self.notify(job)
        if wait:
            thread.join()
        return job

    def _run(self, job: Job) -> None:
        ctx = Context(job, self, self._brain())
        try:
            job.result = RUNNERS[job.kind](ctx) or ""
            job.status = "done"
            job.progress = 1.0
        except Stopped:
            job.status = "stopped"
            job.result = "Stopped. Files already made are kept (Undo removes them)."
        except (JobError, security.Denied) as exc:
            job.status = "failed"
            job.error = str(exc)
        except Exception as exc:  # a broken job reports itself; it never takes JARVIS down
            job.status = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
            try:
                from . import errorlog

                errorlog.record(f"cowork {job.kind}", exc)
            except Exception:
                pass
        for step in job.steps:
            if step.status == "running":
                step.status = "failed" if job.status == "failed" else "skipped"
        job.finished = time.time()
        security.audit.record("cowork", f"#{job.id} {job.status}", job.error[:120] or job.result[:120])
        if job.outputs:
            from . import artifacts

            artifacts.add(job.outputs, "Cowork", job.title)
        self.save()
        self.notify(job)

    def stop(self, job_id: int) -> str:
        job = self.get(job_id)
        if job is None:
            return f"No job #{job_id}."
        if not job.running:
            return f"Job #{job_id} isn't running."
        job.stop_event.set()
        return f"Stopping job #{job_id}…"

    def undo(self, job_id: int) -> str:
        job = self.get(job_id)
        if job is None:
            return f"No job #{job_id}."
        if job.running:
            return f"Job #{job_id} is still running. Stop it first."
        made = [Path(p) for p in job.outputs if Path(p).is_file()]
        if not made:
            return f"Job #{job_id} left no files to remove."
        if not security.permissions.ask(security.DELETE_FILE, "\n".join(str(p) for p in made),
                                        context=f"Cowork undo #{job_id}"):
            return "Kept the files."
        removed = 0
        for path in made:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        job.outputs = [p for p in job.outputs if Path(p).exists()]
        job.extra["undone"] = True
        self.save()
        self.notify(job)
        return f"Removed {removed} file(s) that job #{job_id} made."

    def describe(self, limit: int = 8) -> str:
        self.load()
        if not self.jobs:
            return ("No Cowork jobs yet. Turn on Cowork next to Send, or type /cowork <job>, e.g.\n"
                    "  /cowork compare the PDFs in C:\\Users\\you\\Documents\\Offers\n"
                    "  /cowork sort my inbox and draft replies\n"
                    "  /cowork research the best student laptops under 30000 TL\n"
                    "  /cowork fill https://… from my CV C:\\…\\cv.pdf")
        marks = {"planning": "…", "running": "▶", "done": "✓", "failed": "✗", "stopped": "■"}
        lines = ["🧰 Cowork jobs:"]
        for job in self.jobs[-limit:][::-1]:
            pct = f" {int(job.progress * 100)}%" if job.running else ""
            lines.append(f"  {marks.get(job.status, '·')} #{job.id} {job.label()}: {job.title[:60]}{pct}")
        lines.append("/cowork stop <n> · /cowork undo <n> · /cowork open <n>")
        return "\n".join(lines)


manager = Manager()
