"""The live build view (14.21): what JARVIS is building, typed out in front
of you — a Scratch game's blocks before Scratch opens, line by line. A small
panel in the bottom-right corner that closes itself a few seconds after it
finishes, and never takes the keyboard.
"""

from __future__ import annotations

import tkinter

import customtkinter as ctk


class LiveView:
    def __init__(self, root, colors: dict):
        self.root = root
        self.colors = colors
        self.win = None
        self.text = None
        self.title = None
        self._job = None

    def _build(self) -> None:
        c = self.colors
        win = ctk.CTkToplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(fg_color=c["panel"])
        width, height = 520, 300
        x = win.winfo_screenwidth() - width - 24
        y = win.winfo_screenheight() - height - 72
        win.geometry(f"{width}x{height}+{x}+{y}")
        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(10, 4))
        self.dot = ctk.CTkLabel(head, text="●", text_color=c["accent"], font=ctk.CTkFont(size=14))
        self.dot.pack(side="left")
        self.title = ctk.CTkLabel(head, text="", text_color=c["text"], font=ctk.CTkFont(size=13, weight="bold"))
        self.title.pack(side="left", padx=6)
        self.text = ctk.CTkTextbox(win, fg_color=c["bg"], text_color=c["text"], wrap="none",
                                   font=ctk.CTkFont(family="Consolas", size=13))
        self.text.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        box = getattr(self.text, "_textbox", self.text)
        box.tag_config("hat", foreground=c["accent"])
        self.win = win

    def show(self, title: str, lines: list[str], per_char: int = 12) -> None:
        """Type `lines` out. Runs on the Tk thread."""
        try:
            if self.win is None or not self.win.winfo_exists():
                self._build()
            self.win.deiconify()
        except tkinter.TclError:
            return
        if self._job:
            try:
                self.root.after_cancel(self._job)
            except tkinter.TclError:
                pass
        self.title.configure(text=title)
        box = getattr(self.text, "_textbox", self.text)
        self.text.configure(state="normal")
        box.delete("1.0", "end")
        full = "\n".join(lines) + "\n"
        hats = {i for i, line in enumerate(lines) if not line.startswith(" ")}

        def step(i: int, line_no: int = 0) -> None:
            try:
                if i >= len(full):
                    self.text.configure(state="disabled")
                    self.dot.configure(text="✓")
                    self._job = self.root.after(6000, self.hide)
                    return
                ch = full[i]
                box.insert("end", ch, "hat" if line_no in hats else "")
                box.see("end")
                self._job = self.root.after(per_char if ch != "\n" else per_char * 6,
                                            lambda: step(i + 1, line_no + (ch == "\n")))
            except tkinter.TclError:
                pass

        self.dot.configure(text="●")
        step(0)

    def hide(self) -> None:
        self._job = None
        try:
            if self.win is not None and self.win.winfo_exists():
                self.win.withdraw()
        except tkinter.TclError:
            pass
