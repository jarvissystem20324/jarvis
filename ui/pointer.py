"""JARVIS's own cursor (14.21): when Cowork clicks or types, a glowing cursor
glides to the spot first, with a label saying what it's doing, and a ripple
marks each click. It floats above everything and lets clicks pass through,
so it never gets in the way of your own mouse.
"""

from __future__ import annotations

import math
import sys
import tkinter

KEY = "#010203"          # the see-through colour
SIZE = (190, 64)


class Pointer:
    def __init__(self, root, accent: str = "#00d4ff"):
        self.root = root
        self.accent = accent
        self.win = None
        self.canvas = None
        self.pos = None
        self._hide_job = None
        self._anim = None

    def _build(self) -> None:
        win = tkinter.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", KEY)
        except tkinter.TclError:
            pass
        win.configure(bg=KEY)
        canvas = tkinter.Canvas(win, width=SIZE[0], height=SIZE[1], bg=KEY, highlightthickness=0, bd=0)
        canvas.pack()
        self.win, self.canvas = win, canvas
        win.update_idletasks()
        _click_through(win)

    def _draw(self, label: str, ripple: float = 0.0) -> None:
        c = self.canvas
        c.delete("all")
        if ripple:
            r = 6 + ripple * 22
            c.create_oval(4 - r, 4 - r, 4 + r, 4 + r, outline=self.accent, width=2)
        # The arrow: JARVIS cyan with a dark edge, readable on any background.
        arrow = (4, 4, 4, 30, 11, 23, 16, 35, 21, 33, 16, 21, 26, 21)
        c.create_polygon(*[v + 1.5 for v in arrow], fill="#000000", outline="")
        c.create_polygon(*arrow, fill=self.accent, outline="#0b1220", width=1.5)
        if label:
            text = f"JARVIS · {label}"[:28]
            width = 8 + 7 * len(text)
            c.create_rectangle(26, 32, 26 + width, 54, fill="#0b1220", outline=self.accent)
            c.create_text(30, 43, text=text, anchor="w", fill="#e5f9ff", font=("Segoe UI", 9, "bold"))

    def move(self, x: int, y: int, label: str = "", action: str = "point") -> None:
        """Glide to (x, y) and, for a click, ripple. Runs on the Tk thread."""
        try:
            if self.win is None or not self.win.winfo_exists():
                self._build()
            self.win.deiconify()
            self.win.lift()
        except tkinter.TclError:
            return
        start = self.pos or (x - 120, y - 80)
        steps = 14
        if self._anim:
            try:
                self.root.after_cancel(self._anim)
            except tkinter.TclError:
                pass

        def frame(i: int) -> None:
            t = i / steps
            ease = 1 - (1 - t) ** 3
            px = round(start[0] + (x - start[0]) * ease)
            py = round(start[1] + (y - start[1]) * ease)
            try:
                self.win.geometry(f"{SIZE[0]}x{SIZE[1]}+{px - 4}+{py - 4}")
                if i < steps:
                    self._draw(label)
                    self._anim = self.root.after(22, lambda: frame(i + 1))
                else:
                    self.pos = (x, y)
                    self._anim = None
                    if action == "click":
                        self._ripple(label, 0)
                    else:
                        self._draw(label)
            except tkinter.TclError:
                pass

        frame(0)
        self._schedule_hide()

    def _ripple(self, label: str, i: int) -> None:
        if i > 8:
            self._draw(label)
            return
        try:
            self._draw(label, ripple=math.sin(i / 8 * math.pi / 2))
            self.root.after(30, lambda: self._ripple(label, i + 1))
        except tkinter.TclError:
            pass

    def _schedule_hide(self) -> None:
        if self._hide_job:
            try:
                self.root.after_cancel(self._hide_job)
            except tkinter.TclError:
                pass
        self._hide_job = self.root.after(4000, self.hide)

    def hide(self) -> None:
        self._hide_job = None
        try:
            if self.win is not None and self.win.winfo_exists():
                self.win.withdraw()
        except tkinter.TclError:
            pass


def _click_through(win) -> None:  # pragma: no cover - Windows only
    """Clicks go straight through to whatever is underneath."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        style = user32.GetWindowLongW(hwnd, -20)                  # GWL_EXSTYLE
        user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x08000000)   # layered, transparent, no-activate
    except Exception:
        pass
