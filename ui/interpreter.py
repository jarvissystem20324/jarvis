"""17.0: the Live interpreter's window. Hold Space (or the button) and speak Turkish or English; the other
language appears large, for a whole room to read, and is read out loud.

Everything slow — writing down, translating, speaking — runs off the window's thread.
"""

from __future__ import annotations

import threading
import tkinter
import tkinter.font

from jarvis import interpreter
from jarvis.i18n import t
from jarvis.voice import MAX_RECORD_SECONDS, MicrophoneError
from ui.pages.base import safe_after

BG, SAID, DIM, HINT, ACCENT, LIVE = "#000000", "#9ca3af", "#4b5563", "#6b7280", "#22d3ee", "#ef4444"
KEEP = 3                 # earlier lines still shown, dimmed
BIGGEST, SMALLEST = 84, 20
SLOW_MS = 8000           # then a new press may leave the old one behind

NO_MICROPHONE = "No microphone is available. Connect one, or allow it in Windows settings."


class InterpreterWindow(tkinter.Toplevel):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app
        self.lines: list[interpreter.Line] = []
        self.recording = self.busy = self.slow = self.closed = False
        self.turn = 0                                # which press an answer belongs to
        self.voice_on, self.status = True, ""
        self.title("JARVIS — " + t("Live interpreter"))
        self.configure(bg=BG)
        width, height = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{width}x{height}+0+0")
        try:
            self.attributes("-fullscreen", True)
        except tkinter.TclError:
            pass
        self.canvas = tkinter.Canvas(self, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.tag_bind("button", "<ButtonPress-1>", lambda _e: self.press())
        self.bind("<ButtonRelease-1>", lambda _e: self.release())
        self.bind("<KeyPress-space>", lambda _e: self.press())
        self.bind("<KeyRelease-space>", lambda _e: self.release())
        self.bind("<v>", lambda _e: self.toggle_voice())
        self.bind("<V>", lambda _e: self.toggle_voice())
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<FocusOut>", lambda _e: self.release())       # a key let go in another window is never heard here
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.canvas.bind("<Configure>", lambda _e: self._draw())
        self.update_idletasks()
        self.say(t("Hold Space and speak Turkish or English."))
        self.focus_force()

    # --- speaking --------------------------------------------------------------------------------

    def press(self) -> None:
        if self.recording or self.closed or (self.busy and not self.slow):
            return                                   # Windows repeats a key that is held down
        voice = self.app.jarvis.voice
        voice.stop(wait=False)                       # never record our own voice
        if not voice.start_push_to_talk():
            self.say(t(NO_MICROPHONE))
            return
        self.turn += 1                               # an answer still on its way is for an older press now
        self.recording, self.busy, self.slow = True, False, False
        self.after(int(MAX_RECORD_SECONDS * 1000) - 300, lambda turn=self.turn: self._full(turn))
        self.say(t("Listening… let go when you're done."))

    def release(self) -> None:
        if not self.recording or self.closed:
            return
        self.recording, self.busy = False, True
        self.say(t("Translating…"))
        turn = self.turn
        self.after(SLOW_MS, lambda: self._slow(turn))
        voice, brain = self.app.jarvis.voice, self.app.jarvis.brain

        def work():
            line, problem = None, ""
            try:
                heard = (voice.stop_push_to_talk() or "").strip()
                if heard:
                    line = interpreter.translate(brain, heard)
                else:
                    problem = t("I didn't hear anything. Hold Space while you speak.")
            except MicrophoneError:
                problem = t(NO_MICROPHONE)
            except Exception:
                problem = t("I couldn't translate that. Check the connection and try again.")
            if line is not None and not line.translation:
                line, problem = None, t("I couldn't translate that. Check the connection and try again.")
            safe_after(self, lambda: self._done(line, problem, turn))

        threading.Thread(target=work, daemon=True, name="interpreter").start()

    def _full(self, turn: int) -> None:
        """The recording is as long as it can be: translate it, before words are lost without a sign."""
        if self.recording and turn == self.turn:
            self.release()

    def _slow(self, turn: int) -> None:
        if self.busy and turn == self.turn and not self.closed:
            self.slow = True
            self.say(t("This is taking long. Hold Space to try again."))

    def _done(self, line, problem: str, turn: int) -> None:
        if self.closed or turn != self.turn:
            return
        self.busy = self.slow = False
        if line is None:
            self.say(problem)
            return
        self.show(line)
        if self.voice_on and self.app.jarvis.voice.tts_available():
            # Off the window's thread: it waits for the last sentence to fall silent.
            threading.Thread(target=self.app.jarvis.voice.speak, args=(line.translation, False, line.target),
                             daemon=True).start()

    def toggle_voice(self) -> None:
        self.voice_on = not self.voice_on
        if not self.voice_on:
            self.app.jarvis.voice.stop(wait=False)
        self.say(t("Voice on.") if self.voice_on else t("Voice off: subtitles only."))

    # --- what is on the screen -------------------------------------------------------------------

    def show(self, line: interpreter.Line) -> None:
        self.lines.append(line)
        self.say("")

    def say(self, status: str) -> None:
        self.status = status
        self._draw()

    def shown(self, tag: str) -> str:
        return self.canvas.itemcget(tag, "text")

    def box(self, tag: str) -> tuple[int, int]:
        """(top, bottom) of one text."""
        found = self.canvas.bbox(tag)
        return (found[1], found[3]) if found else (0, 0)

    def _text(self, tag: str, text: str, y: int, size: int, colour: str, anchor: str = "n", bold: bool = False) -> int:
        width = self.canvas.winfo_width()
        self.canvas.create_text(width // 2, y, text=text, fill=colour, anchor=anchor, justify="center",
                                width=int(width * 0.86), tags=(tag,),
                                font=("Segoe UI", size, "bold" if bold else "normal"))
        return self.box(tag)[1]

    def _draw(self) -> None:
        if self.closed:
            return
        c = self.canvas
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        if width < 50 or height < 50:
            return
        self._text("hint", "Space · V " + t("voice") + " · Esc " + t("close"), height - 14, 12, HINT, anchor="s")
        r, cy = 26, self.box("hint")[0] - 44
        c.create_oval(width // 2 - r, cy - r, width // 2 + r, cy + r, fill=LIVE if self.recording else ACCENT,
                      outline="", tags=("button",))
        c.create_text(width // 2, cy, text="🎤", font=("Segoe UI Emoji", 18), tags=("button",))
        floor = cy - r - 12
        if self.status:
            self._text("status", self.status, floor, 18, LIVE if self.recording else SAID, anchor="s")
        floor -= 44
        y = 24
        for n, old in enumerate(self.lines[:-1][-KEEP:]):
            if y > height * 0.25:
                break
            y = self._text(f"old{n}", old.translation if len(old.translation) < 120 else old.translation[:119] + "…",
                           y, 16, DIM) + 6
        if not self.lines:
            return
        line = self.lines[-1]
        said = line.said if len(line.said) < 240 else line.said[:239] + "…"
        y = self._text("said", said, y + 10, 20, SAID) + 16
        # The largest size that fits between what was said and the microphone.
        for size in range(BIGGEST, SMALLEST - 1, -4):
            c.delete("translation")
            bottom = self._text("translation", line.translation, y, size, "#ffffff", bold=True)
            if bottom <= floor:
                break
        else:
            size = SMALLEST
            while bottom > floor and size > 9:       # an endless sentence: small, but all of it
                size -= 1
                c.delete("translation")
                bottom = self._text("translation", line.translation, y, size, "#ffffff", bold=True)

    def close(self) -> None:
        if self.closed:
            return
        was_recording, self.closed, self.recording = self.recording, True, False
        voice = self.app.jarvis.voice
        if was_recording:
            threading.Thread(target=self._drop_recording, args=(voice,), daemon=True).start()
        voice.stop(wait=False)
        try:
            self.destroy()
        except tkinter.TclError:
            pass

    @staticmethod
    def _drop_recording(voice) -> None:
        try:
            voice.cancel_push_to_talk() if hasattr(voice, "cancel_push_to_talk") else None
        except Exception:
            pass
