"""Artifacts (15.4): what JARVIS and its agents made, newest first, one click to open."""

from __future__ import annotations

import time
import tkinter
from datetime import date, datetime
from pathlib import Path

import customtkinter as ctk

from jarvis import artifacts, kit
from ui.pages.base import Hub, background, button, label, open_path, plain, show_in_folder

STEP = 24                 # rows drawn at a time; each has a few widgets
THUMB = (72, 54)
_CAN_THUMB = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def when(moment: float, today: date | None = None) -> str:
    made = datetime.fromtimestamp(moment)
    days = ((today or date.today()) - made.date()).days
    if days == 0:
        return f"today {made:%H:%M}"
    return f"yesterday {made:%H:%M}" if days == 1 else f"{made:%d %b %Y}"


def picture_for(item: artifacts.Artifact) -> Path | None:
    """The image that stands for an artifact, if it has one."""
    if item.kind == "designs":
        preview = item.path.with_suffix(".png")
        return preview if preview.is_file() else None
    return item.path if item.path.suffix.lower() in _CAN_THUMB else None


def _thumbnail(path: Path):
    from PIL import Image

    with Image.open(path) as image:
        image.draft("RGB", (THUMB[0] * 3, THUMB[1] * 3))      # a large photo is read small, so it's quick
        image = image.convert("RGBA")
        image.thumbnail((THUMB[0] * 2, THUMB[1] * 2))
        return image


class ArtifactsPage(Hub):
    key = "artifacts"
    title = "Artifacts"
    icon = "🗂"
    subtitle = "Everything JARVIS made: documents, slides, web pages, designs and more. Finished agent work lands here."

    def build_body(self) -> None:
        c = self.colors
        self.kind = ""
        self.found: list[artifacts.Artifact] = []
        self.shown = 0
        self._ticket = 0          # which load is current; older ones are dropped
        self._images: list = []   # pictures must stay referenced
        self._search_job = None
        bar = plain(self.header)
        bar.pack(fill="x", pady=(8, 0))
        self._kinds = {"All": "", **{name: kind for kind, (_i, name, _s) in artifacts.KINDS.items()}}
        self.filter = ctk.CTkSegmentedButton(bar, values=list(self._kinds), command=self.set_kind,
                                             selected_color=c["accent_dim"])
        self.filter.set("All")
        self.filter.pack(side="left")
        button(bar, "📂 Folder", lambda: open_path(artifacts.root()), height=28).pack(side="right")
        self.search = ctk.CTkEntry(bar, placeholder_text="Search…", width=150, height=28, fg_color=c["bg"])
        self.search.pack(side="right", padx=8)
        self.search.bind("<KeyRelease>", self._typed)
        self.rows = plain(self.body)
        self.place(self.rows, self.columns)
        self.note = label(self.body, "", size=12, muted=True, wrap=700)
        self.place(self.note, self.columns)
        self.more = button(self.body, "Show more", self.show_more, height=28)

    def on_show(self) -> None:
        self.load()

    def set_kind(self, name: str) -> None:
        self.kind = self._kinds.get(name, "")
        self.load()

    def _typed(self, _event=None) -> None:
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        self._search_job = self.after(250, self.load)

    def load(self) -> None:
        """Read the folder on a worker, then draw the first rows."""
        self._search_job = None
        self._ticket += 1
        ticket, kind, words = self._ticket, self.kind, self.search.get()

        def found(items) -> None:
            if ticket != self._ticket:
                return
            if not isinstance(items, list):
                self.note.configure(text=str(items))
                return
            for child in self.rows.winfo_children():
                child.destroy()
            self._images, self.found, self.shown = [], items, 0
            self.show_more()

        self.run(lambda: artifacts.items(kind, words), found)

    def show_more(self) -> None:
        for item in self.found[self.shown:self.shown + STEP]:
            self._row_for(item)
        self.shown = min(len(self.found), self.shown + STEP)
        if self.found:
            text = f"{self.shown} of {len(self.found)}"
        elif self.kind or self.search.get().strip():
            text = "Nothing matches."
        else:
            text = ("Nothing here yet. Ask for something, like “make a presentation about the Moon”, or give "
                    "Cowork a job. What it makes will show up here.")
        self.note.configure(text=text)
        if self.shown < len(self.found):
            self.more.grid(row=99, column=0, columnspan=self.columns, pady=8)
        else:
            self.more.grid_remove()

    def _row_for(self, item: artifacts.Artifact) -> None:
        c = self.colors
        row = tkinter.Frame(self.rows, bg=c["panel"])
        row.pack(fill="x", pady=3)
        face = tkinter.Label(row, text=item.icon, bg=c["panel"], fg=c["accent"], font=("Segoe UI Emoji", 20), width=3)
        face.pack(side="left", padx=(10, 6), pady=8)
        button(row, "📂", lambda: show_in_folder(item.path), width=34).pack(side="right", padx=(4, 10))
        button(row, "Edit" if item.kind == "designs" else "Open", lambda: self.open(item), width=70,
               accent=True).pack(side="right")
        middle = tkinter.Frame(row, bg=c["panel"])
        middle.pack(side="left", fill="x", expand=True, pady=4)
        name = item.path.name if len(item.path.name) <= 70 else item.path.name[:60] + "…" + item.path.suffix
        label(middle, name, size=13, bold=True).pack(anchor="w")
        about = [artifacts.KINDS[item.kind][1], item.source, when(item.made), kit.size(item.size)]
        if not item.inside:
            about.append(f"in {item.path.parent.name}")
        label(middle, " · ".join(a for a in about if a), size=11, muted=True).pack(anchor="w")
        for widget in (row, face, middle):
            widget.bind("<Double-Button-1>", lambda e: self.open(item))
        picture = picture_for(item)
        if picture is not None:
            self._show_picture(face, picture)

    def _show_picture(self, face, path: Path) -> None:
        ticket = self._ticket

        def drawn(image) -> None:
            if ticket != self._ticket or not face.winfo_exists():
                return
            from PIL import ImageTk

            image.thumbnail(THUMB)
            photo = ImageTk.PhotoImage(image, master=self)
            self._images.append(photo)
            face.configure(image=photo, text="", width=THUMB[0], height=THUMB[1])

        background(self, lambda: _thumbnail(path), drawn, lambda _exc: None)

    def open(self, item: artifacts.Artifact) -> None:
        if not item.path.is_file():
            self.load()            # deleted since the page was drawn
            return
        if item.kind == "designs":
            self.app._show_tab("design")
            self.app.design_page().open_path(item.path)
        elif item.kind == "web":
            self._open_web(item)
        else:
            open_path(item.path)

    def _open_web(self, item: artifacts.Artifact) -> None:
        """In the built-in browser. A page in JARVIS's own folder is opened as a
        plain file, so it can't read the other documents lying next to it; a
        project's page is served like the Code tab does, so its parts load."""
        from ui import preview

        try:
            url = item.path.resolve().as_uri() if item.inside else preview.url_for(item.path.parent, item.path)
        except (OSError, ValueError) as exc:
            self.note.configure(text=f"Couldn't open {item.path.name}: {exc}")
            return
        preview.open_window(url)
