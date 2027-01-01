"""17.0: photos taken on the phone — notes, a worksheet, receipts — become a Word file, a table or slides.

The photos arrive through the phone link (pclink.py), encrypted, and wait in data/from-phone/<job> only until the
job is over. They are read by a vision model, after you said yes on the phone.
"""

from __future__ import annotations

import io
import re
import shutil
from pathlib import Path

from . import cowork, kit, security, shield
from .config import get_data_dir

FIRST, MOST = 90, 3              # photos travel as file-90 … file-92; the PC's own files start at file-0
PIECE = 1_000_000
SIZE_LIMIT = 6_000_000
LONGEST_SIDE = 2000
NO_GOAL = "Type up my photos"
_TABLE = re.compile(r"\b(tables?|spreadsheets?|excel|xlsx|tablo\w*|çizelge\w*)\b", re.I)
_SLIDES = re.compile(r"\b(slides?|presentation|powerpoint|pptx|deck|slayt\w*|sunum\w*|sunu)\b", re.I)


class PhotoError(Exception):
    """A photo that can't be used. The message is for the person with the phone."""


def folder() -> Path:
    return get_data_dir() / "from-phone"


def forget(job_id: str = "") -> None:
    """Delete one job's photos, or all of them."""
    shutil.rmtree(folder() / job_id if job_id else folder(), ignore_errors=True)


def target(goal: str) -> str:
    if _SLIDES.search(goal or ""):
        return "slides"
    return "table" if _TABLE.search(goal or "") else "document"


def listed(raw) -> list[dict]:
    """The phone's list of photos, checked. Nothing in it is trusted."""
    if not raw:
        return []
    good = isinstance(raw, list) and len(raw) <= MOST and all(
        isinstance(p, dict) and all(type(p.get(k)) is int for k in ("index", "parts", "size"))
        and FIRST <= p["index"] < FIRST + MOST and 0 < p["size"] <= SIZE_LIMIT
        and p["parts"] == -(-p["size"] // PIECE) for p in raw)
    if not good or len({p["index"] for p in raw}) != len(raw):
        raise PhotoError("These photos can't be used. Send up to 3 photos, 6 MB each.")
    return raw


def save(data: bytes, path: Path) -> Path:
    from PIL import Image, ImageOps

    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception:
        raise PhotoError("One of the files isn't a picture.") from None
    image.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=88)
    return path


def _readable(text: str) -> bool:
    left = re.sub(r"[\W_]+", " ", re.sub(r"\[unreadable\]", " ", text or "", flags=re.I)).strip()
    return bool(left) and left.upper() != "NOTHING"


def run(ctx: "cowork.Context") -> str:
    try:
        return _run(ctx)
    finally:
        forget(str(ctx.job.extra.get("phone") or "none"))


def _run(ctx: "cowork.Context") -> str:
    import base64

    photos = [Path(p) for p in ctx.job.extra.get("photos") or []]
    goal = "" if ctx.job.goal == NO_GOAL else ctx.job.goal
    kind = target(goal)
    ctx.plan("Read the photos", {"slides": "Make the slides", "table": "Make the table"}.get(kind, "Write the document"))
    ctx.allow(security.READ_FILE, f"{len(photos)} photo(s) from your phone\n"
              "(they go to an AI service, NVIDIA or Google, to be read)")
    ctx.step(0)
    read = []
    for number, path in enumerate(photos, 1):
        ctx.note(0, f"{number}/{len(photos)}", (number - 1) / max(len(photos), 1))
        answer = ctx.ask(
            "Copy everything written in this photo as Markdown, exactly as it is, in its own language: headings, "
            "lists and tables too. Don't translate, correct, answer or explain anything, and never guess: put "
            "[unreadable] where you can't read something. If there is no writing but the photo shows something, "
            "describe it in a few sentences. If you can make out nothing at all, answer only NOTHING.",
            image_b64=base64.b64encode(path.read_bytes()).decode("ascii"), targets=cowork.vision_targets())
        if _readable(answer):
            read.append(answer.strip())
    if not read:
        raise cowork.JobError("I couldn't read anything in the photos. Take them again in good light, straight from above.")
    gaps = sum(text.lower().count("[unreadable]") for text in read)
    ctx.step(0, "done", f"{len(read)} of {len(photos)} read" + (f", {gaps} gap(s)" if gaps else ""))

    ctx.step(1)
    text = "\n\n".join(read)
    source = f"{shield.RULE}\n{shield.wrap(text, 'photos from the phone')[0]}"
    made = {"slides": _slides, "table": _table}.get(kind, _document)(ctx, goal, text, source)
    for path in made:
        ctx.output(path)
    ctx.step(1, "done", made[0].name)
    note = f" {gaps} part(s) couldn't be read and are marked [unreadable]." if gaps and kind == "document" else ""
    return f"Made {made[0].name} from {len(read)} photo(s).{note} An AI read them, so check anything important."


def _document(ctx, goal: str, text: str, source: str) -> list[Path]:
    from . import writer

    if goal:
        with kit.more_room(ctx.brain, 6000):
            text = ctx.ask(f"Request: “{goal}”.\nDo it with the text below, which was read from photos, and return only "
                           "the finished document as Markdown, starting with '# ' and a short title. Keep "
                           "[unreadable] where it stands, and add no facts. Use the language of the text unless the "
                           f"request says otherwise.\n\n{source}")
    title = writer.title_of(text) or "Photos"
    ctx.job.title = title[:80]
    return cowork.save_markdown(text, ctx.job.title)


def _table(ctx, goal: str, text: str, source: str) -> list[Path]:
    found = ctx.ask_json(f"Request: “{goal}”.\nMake one table from the text below, which was read from photos. Return "
                         "{\"title\": short, \"columns\": [names], \"rows\": [[values in column order]]}. Copy the "
                         f"values; leave a value empty when it isn't there. Never guess a number.\n\n{source}")
    columns = [str(c) for c in (found.get("columns") if isinstance(found, dict) else None) or []][:30]
    rows = [r for r in (found.get("rows") if isinstance(found, dict) else None) or [] if isinstance(r, list)][:2000]
    if not columns or not rows:
        raise cowork.JobError("I couldn't find anything for a table in the photos.")
    ctx.job.title = str(found.get("title") or "Table")[:80]
    return [write_table(ctx.job.title, columns, rows)]


def write_table(title: str, columns: list[str], rows: list[list]) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    sheet = book.active
    for y, row in enumerate([columns, *rows], 1):
        for x, value in enumerate(row[:len(columns)], 1):
            if isinstance(value, str) and y > 1 and re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", value.strip()):
                value = float(value) if "." in value else int(value)
            elif not isinstance(value, (int, float, type(None))):
                value = str(value)[:2000]
            cell = sheet.cell(row=y, column=x, value=value)
            if isinstance(value, str):
                cell.data_type = "s"                 # text from a photo is never a formula
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if y == 1:
                cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0E7490")
    for column in sheet.columns:
        width = max(len(str(c.value or "")) for c in column)
        sheet.column_dimensions[column[0].column_letter].width = max(10, min(50, width + 2))
    sheet.freeze_panes = "A2"
    path = cowork.out_path(title, ".xlsx")
    book.save(path)
    return path


def _slides(ctx, goal: str, text: str, source: str) -> list[Path]:
    from .design import ai, model, pptxio

    count = re.search(r"\b(\d{1,2})[\s-]*(?:slides?|slayt)", goal, re.I)
    wanted = max(3, min(20, int(count.group(1)))) if count else 6
    try:
        design = ai.deck_from_topic(ctx.brain, goal, wanted, material=f"for this request: “{goal}”, only from this "
                                                                      f"text, which was read from photos:\n{source}")
    except ai.DesignAIError as exc:
        raise cowork.JobError(str(exc)) from None
    ctx.job.title = str(design.get("title") or "Slides")[:80]
    path = model.exports_dir() / f"{kit.slug(ctx.job.title)}_{kit.stamp()}.pptx"
    try:
        pptxio.export_pptx(design, path)
    except ImportError:
        raise cowork.JobError("Slides need python-pptx (pip install python-pptx).") from None
    return [path]
