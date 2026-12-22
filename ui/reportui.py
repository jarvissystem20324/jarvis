"""The Report a bug window (15.2): say what happened, read the report, open it on GitHub.

Nothing leaves the PC from here. The button opens GitHub's own form in the
browser with the text below filled in; it is sent only by pressing Submit there.
"""

from __future__ import annotations

import webbrowser

import customtkinter as ctk

from jarvis import i18n, report

READY = "Nothing is sent until you press Submit on GitHub. You need a free GitHub account."


class ReportWindow(ctk.CTkToplevel):
    def __init__(self, parent, colors: dict, mode: str = "", what: str = ""):
        super().__init__(parent)
        self.colors, self.mode = colors, mode
        self.errors = report.recent_errors()
        self.title(i18n.t("Report a bug"))
        self.geometry(f"600x{min(600, self.winfo_screenheight() - 140)}")
        self.configure(fg_color=colors["bg"])
        self.transient(parent)

        ctk.CTkLabel(self, text=f"🐞 {i18n.t('Report a bug')}", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color=colors["accent"]).pack(anchor="w", padx=24, pady=(18, 2))
        self._note("What did you do, and what went wrong?")
        self.what = self._box(90)
        self.what.insert("1.0", what)
        self.what.bind("<KeyRelease>", lambda e: self._refresh())
        self._note("This is the whole report. Keys, emails, phone numbers and your name are taken out, but read it "
                   "through and delete anything private: reports on GitHub are public.")
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=24, pady=(4, 18))
        self.message = self._note(READY, side="bottom")
        self.body = self._box(200, expand=True)
        # Once the report itself has been edited, typing above no longer rewrites it.
        self._edited = False
        self.body.bind("<KeyRelease>", self._body_typed)

        self.open_btn = ctk.CTkButton(footer, text=i18n.t("Open on GitHub"), width=150, fg_color=colors["accent_dim"],
                                      hover_color=colors["accent"], command=self.open_issue)
        self.open_btn.pack(side="right")
        ctk.CTkButton(footer, text=i18n.t("Copy"), width=90, fg_color="transparent", border_width=1,
                      hover_color=colors["accent_dim"], command=self.copy).pack(side="right", padx=8)
        ctk.CTkButton(footer, text=i18n.t("Close"), width=90, fg_color="transparent", hover_color=colors["accent_dim"],
                      command=self.destroy).pack(side="left")
        self._refresh()
        self.after(220, self.lift)
        self.after(240, self.what.focus_set)

    def _note(self, text: str, side: str = "top"):
        label = ctk.CTkLabel(self, text=i18n.t(text), font=ctk.CTkFont(size=12), text_color=self.colors["muted"],
                             anchor="w", justify="left", wraplength=545)
        label.pack(side=side, anchor="w", fill="x", padx=24, pady=(4, 4))
        return label

    def _box(self, height: int, expand: bool = False):
        box = ctk.CTkTextbox(self, height=height, wrap="word", font=ctk.CTkFont(size=12),
                             fg_color=self.colors["panel"], text_color=self.colors["text"])
        box.pack(fill="both" if expand else "x", expand=expand, padx=24, pady=(0, 6))
        return box

    def _body_typed(self, event=None) -> None:
        # Arrow keys, Ctrl+A and Ctrl+C read the report; they don't change it.
        if self.body.get("1.0", "end").strip() != self._written.strip():
            self._edited = True

    def _refresh(self) -> None:
        if self.what.get("1.0", "end").strip():         # "Write a line…" has been answered
            self.message.configure(text=i18n.t(READY), text_color=self.colors["muted"])
        if getattr(self, "_edited", False):
            return
        self._written = report.build(self.what.get("1.0", "end"), self.mode, self.errors)
        self.body.delete("1.0", "end")
        self.body.insert("1.0", self._written)

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(report.clean(self.body.get("1.0", "end").strip()))
        self.message.configure(text=i18n.t("Copied."))

    def open_issue(self) -> None:
        what = self.what.get("1.0", "end").strip()
        body = self.body.get("1.0", "end").strip()
        if not what and not self._edited:
            self.message.configure(text=i18n.t("Write a line about what went wrong first."),
                                   text_color=self.colors["error"])
            self.what.focus_set()
            return
        url, paste = report.issue_url(what, body)
        self.copy()
        webbrowser.open(url)
        self.message.configure(text_color=self.colors["text"], text=i18n.t(
            "GitHub is open in your browser. The report was too long to fill in, so paste it there with Ctrl+V, then "
            "press Submit." if paste else
            "GitHub is open in your browser with the report filled in. Check it, then press Submit there."))
