"""17.0: Deep Dive, for Pro accounts — a question split into parts, up to 18 web pages read, and a long report with
numbered sources.

JARVIS 2.5 Lite, our own model, does two steps: the plan and the conclusion. Its free GPU time is shared by every
user, so the server counts those steps (supabase/deepdive.sql), and the free models do all the reading. When our
model can't answer, they do its step too, and the report says so.
"""

from __future__ import annotations

import re
import uuid
from urllib.parse import urlsplit

from . import account, beta25, cowork, kit, shield
from .brain import NoAnswer

MOST_PAGES, PER_SITE, PER_SEARCH = 18, 3, 5
PAGE_CHARS, NOTE_CHARS = 5000, 500
NOTES_FOR_OURS = 10_000          # the server takes 12,000 characters in all
SIGN_IN = "Deep Dive is for JARVIS Pro accounts. Sign in first: Settings › JARVIS account."
PAUSE, MOST_PAUSES = 80, 3       # a busy provider rests for 75 seconds (brain.COOLDOWN); wait it out, but not for ever
NOT_NOW = {"out_of_gpu", "too_slow", "resting", "server"}
_WORDS = re.compile(r"^\s*(/?deepdive\b[\s:,-]*|deep[\s-]dive\s*:\s*)", re.I)


def question(goal: str) -> str:
    return _WORDS.sub("", goal or "").strip() or (goal or "").strip()


def ours(step: str, dive: str, prompt: str) -> str | None:
    """Our model's answer, or None when the free models have to do this step. A refusal before anything was done
    (not Pro, today's dives used) stops the job; at the end nothing may cost the report."""
    acct = account.Account()
    if not acct.signed_in:
        if step == "plan":
            raise cowork.JobError(SIGN_IN)
        return None
    try:
        answer = acct.ask_deepdive(step, dive, [{"role": "user", "content": prompt}])
    except account.AccountError as exc:
        if step != "plan" or getattr(exc, "error", "") in NOT_NOW:
            return None
        raise cowork.JobError(beta25._split(str(exc))[0]) from None
    return str((answer or {}).get("reply") or "").strip() or None


def _plan_prompt(goal: str) -> str:
    return ("Plan a research report. Split the request into 3 to 5 sub-questions that together answer it, each with one "
            "short web search. Reply with JSON only, as short as possible: {\"title\": \"…\", \"parts\": [{\"question\": "
            f"\"…\", \"search\": \"…\"}}]}}. Use the language of the request.\n\nRequest: {goal[:2000]}")


def read_plan(text: str | None) -> tuple[str, list[tuple[str, str]]]:
    """(title, [(question, search)]), or ("", []) when it can't be used."""
    try:
        plan = kit.parse_json(text or "")
    except kit.KitError:
        return "", []
    parts = []
    for part in (plan.get("parts") if isinstance(plan, dict) else None) or []:
        if isinstance(part, dict) and str(part.get("question") or "").strip():
            asked = str(part["question"]).strip()[:200]
            parts.append((asked, str(part.get("search") or asked).strip()[:200]))
    return (str(plan.get("title") or "").strip()[:80], parts[:6]) if len(parts) >= 2 else ("", [])


class _Patient:
    """Asks the free models, and waits once when none of them answers: eighteen pages in a row can tire a free key."""

    def __init__(self, ctx) -> None:
        self.ctx, self.pauses = ctx, 0

    def ask(self, prompt: str) -> str:
        self.ctx.check()
        try:
            return kit.ask(self.ctx.brain, prompt)
        except NoAnswer:
            if self.pauses >= MOST_PAUSES:
                raise
        self.pauses += 1
        self.ctx.wait(PAUSE)                          # Stop ends it at once
        return kit.ask(self.ctx.brain, prompt)


def _site(url: str) -> str:
    return (urlsplit(url).hostname or url).lower().removeprefix("www.")


def run(ctx: "cowork.Context") -> str:
    from . import websearch

    goal, dive, patient = question(ctx.job.goal), str(uuid.uuid4()), _Patient(ctx)
    ctx.plan("Plan", "Search", "Read and take notes", "Write", "Conclude")

    ctx.step(0)
    title, parts = read_plan(ours("plan", dive, _plan_prompt(goal)))
    planned = bool(parts)
    if not planned:
        title, parts = read_plan(ctx.ask(_plan_prompt(goal), targets=cowork.PLANNER))
    if not parts:
        parts = [(goal[:200], goal[:200])]
    title = title or goal[:80]
    ctx.job.title = title
    ctx.step(0, "done", f"{len(parts)} question(s)")

    ctx.step(1)
    found: list[list] = []
    for number, (_asked, query) in enumerate(parts):
        ctx.note(1, f"“{query}”", number / len(parts))
        ctx.check()
        try:
            found.append(list(websearch.search(query, limit=PER_SEARCH)))
        except Exception:
            found.append([])
    pages, seen, sites = [], set(), {}
    # A page for every question in turn, so the last question isn't left with what the first ones didn't take.
    for rank in range(max((len(f) for f in found), default=0)):
        for part, results in enumerate(found):
            if rank >= len(results) or len(pages) >= MOST_PAGES:
                continue
            url = results[rank].url
            key, site = url.split("#")[0].rstrip("/"), _site(url)
            if key in seen or sites.get(site, 0) >= PER_SITE:
                continue
            seen.add(key)
            sites[site] = sites.get(site, 0) + 1
            pages.append((part, results[rank]))
    if not pages:
        raise cowork.JobError("The web search found nothing. Check the connection, or word the question differently.")
    ctx.step(1, "done", f"{len(pages)} page(s)")

    ctx.step(2)
    sources: list[dict] = []
    problem = ""
    for number, (part, item) in enumerate(pages):
        ctx.note(2, item.url[:80], number / len(pages))
        ctx.check()
        try:
            page_title, text = websearch.fetch(item.url)
        except Exception:
            continue
        if len(text.strip()) < 200:
            continue
        try:
            note = patient.ask((
                f"{shield.RULE}\nFrom this page, note the facts, numbers and dates that help answer: “{parts[part][0]}” "
                f"(for a report on: “{goal[:500]}”). At most {NOTE_CHARS} characters, no opinions of your own. If the "
                f"page doesn't help, answer only SKIP.\n\n{shield.wrap(text[:PAGE_CHARS], item.url)[0]}")).strip()
        except NoAnswer as exc:
            problem = str(exc)
            continue
        if note and not re.fullmatch(r"\W*skip\W*", note, re.I):
            sources.append({"part": part, "title": (page_title or item.title or item.url)[:120], "url": item.url,
                            "note": note[:NOTE_CHARS]})
    if not sources:
        raise cowork.JobError(problem or "None of the pages could be read, or they didn't help. Word the question differently.")
    sources.sort(key=lambda s: s["part"])             # numbered in the order the report uses them
    ctx.step(2, "done", f"{len(sources)} source(s)")

    def notes(part: int | None = None) -> str:
        return "\n".join(f"[{n}] {s['note']}" for n, s in enumerate(sources, 1) if part is None or s["part"] == part)

    ctx.step(3)
    sections = []
    for part, (asked, _query) in enumerate(parts):
        ctx.note(3, asked, part / len(parts))
        mine = notes(part)
        if not mine:
            sections.append(f"## {asked}\n\nNo good source was found for this part.")
            continue
        try:
            text = patient.ask(
                f"{shield.RULE}\nWrite one section of a report on “{goal[:500]}”, answering: “{asked}”. 2 to 4 paragraphs, or "
                "a list or table where that is clearer, in Markdown without headings. Cite every fact with its note's "
                "number like [2]. Use only these notes; say where they disagree. Same language as the question.\n\n"
                + shield.wrap(mine, "notes from web pages")[0])
        except NoAnswer:
            # The pages were read; what they said is worth more than nothing.
            text = ("The AI services were busy and couldn't write this part. These are the notes from the pages:\n\n"
                    + "\n".join(f"- {line}" for line in mine.splitlines()))
        sections.append(f"## {asked}\n\n" + re.sub(r"^#{1,2}\s", "### ", text.strip(), flags=re.M))
    ctx.step(3, "done", f"{len(sections)} section(s)")

    ctx.step(4)
    conclude = (f"{shield.RULE}\nConclude a research report that answers: “{goal[:1000]}”. From the notes only, write "
                "'## Summary' (one paragraph) and then '## Bottom line' (2 or 3 sentences: the answer, and how sure it "
                "is). Every number needs its note's number like [2]. If a note is about another kind of building, person or place "
                "than the question, say so or leave it out. Same language as the request, and keep these two "
                "headings as they are.\n\n")
    conclusion = ours("report", dive, conclude + shield.wrap(
        notes()[:NOTES_FOR_OURS - len(conclude)], "notes from web pages")[0])
    concluded = conclusion is not None
    nobody = False
    if not concluded:
        try:
            conclusion = patient.ask(conclude + shield.wrap(notes(), "notes from web pages")[0])
        except NoAnswer:
            conclusion, nobody = "No model could write a conclusion this time. The sections below are complete.", True
    halves = re.split(r"^[\s#*]*Bottom line\b[\s:*]*", re.sub(r"^\s*#+\s*Summary\s*:?\s*", "", conclusion, flags=re.I),
                      maxsplit=1, flags=re.I | re.M)
    summary, bottom = halves[0], halves[1] if len(halves) > 1 else ""
    ctx.step(4, "done")

    who = {(True, True): "JARVIS 2.5 Lite planned this Deep Dive and wrote its conclusion.",
           (True, False): "JARVIS 2.5 Lite planned this Deep Dive. The free models wrote the conclusion, because our model "
                          "couldn't answer then.",
           (False, True): "The free models planned this Deep Dive, because our model couldn't then. JARVIS 2.5 Lite wrote "
                          "its conclusion.",
           (False, False): "The free models planned this Deep Dive. The free models wrote the conclusion too, because our "
                           "model couldn't answer then."}[planned, concluded]
    if nobody:
        who = ("JARVIS 2.5 Lite planned this Deep Dive." if planned else "The free models planned this Deep Dive.") + \
            " No model answered when the conclusion was due."
    report = "\n\n".join(
        [f"# {title}", "## Summary", summary.strip(), *sections]
        + (["## Bottom line", bottom.strip()] if bottom.strip() else [])
        # Not a numbered list: Word would carry on counting from a list inside the report, and [2] would be wrong.
        + ["## Sources", *(f"[{n}] {s['title']} — {s['url']}" for n, s in enumerate(sources, 1)),
           f"{who} An AI wrote this report from web pages: check anything important at its source."])
    for path in cowork.save_markdown(report, title, ("docx", "pdf")):
        ctx.output(path)
    first = re.sub(r"\s+", " ", summary).strip()
    return f"{first[:600]}{'…' if len(first) > 600 else ''}\n\n{len(sources)} source(s), cited in the report. {who}"
