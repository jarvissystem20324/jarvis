"""JARVIS desktop UI built with CustomTkinter."""

from __future__ import annotations

import os
import subprocess
import sys
import re
import threading
import time
import tkinter
import traceback
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

from jarvis import __version__, modes, security
from jarvis.brain import Cancelled
from jarvis.assistant import Jarvis, JarvisResponse
from jarvis.config import get_output_dir
from jarvis.images import DEFAULT_QUALITY, QUALITIES, SIZES
from jarvis import applock, artifacts, cowork, i18n, intents, reminders, schedule, updater
from ui import notify, render, theme
from ui.sliders import SlidingTabs
from ui.eightui import FIRE_KINDS, EightUI
from ui.tenui import TenUI, seq_label

ctk.set_default_color_theme("blue")

PALETTE, THEME_NAME, FONT_SIZE = theme.from_env()
# Kept as COLORS so every existing reference keeps working; it is now
# whichever palette the user picked rather than one hardcoded set.
COLORS = dict(PALETTE)
ctk.set_appearance_mode(PALETTE["appearance"])
# customtkinter's buttons default to white text, which disappears on a light
# theme's pale buttons and sidebar (White, Daylight). Dark text there instead.
if PALETTE["appearance"] == "light":
    try:
        ctk.ThemeManager.theme["CTkButton"]["text_color"] = [PALETTE["text"], PALETTE["text"]]
        ctk.ThemeManager.theme["CTkButton"]["text_color_disabled"] = [PALETTE["muted"], PALETTE["muted"]]
        ctk.ThemeManager.theme["CTkOptionMenu"]["text_color"] = [PALETTE["text"], PALETTE["text"]]
        ctk.ThemeManager.theme["CTkOptionMenu"]["fg_color"] = [PALETTE["panel"], PALETTE["panel"]]
        ctk.ThemeManager.theme["CTkOptionMenu"]["button_color"] = [PALETTE["accent_dim"], PALETTE["accent_dim"]]
        ctk.ThemeManager.theme["CTkOptionMenu"]["button_hover_color"] = [PALETTE["accent"], PALETTE["accent"]]
    except (KeyError, AttributeError):
        pass
# White is black on white: keep every button's text readable on hover.
theme.patch_monochrome_buttons(ctk, PALETTE)
# 14.3: round buttons and soft corners everywhere.
theme.round_everything(ctk)

PREVIEW_MAX = 420
# An answer that took longer than this, while you were in another window,
# earns a notification. Anything quicker you were almost certainly watching.
NOTIFY_AFTER_SECONDS = 8.0


def safe_after(widget, callback) -> None:
    """Marshal `callback` onto the Tk thread, tolerating a closed window.

    Worker threads outlive the window if the user quits mid-request; without
    this the thread dies on an unhandled TclError nobody ever sees.
    """
    try:
        widget.after(0, callback)
    except (RuntimeError, tkinter.TclError):
        pass


def _make_placeholder_logo(size: int = 96) -> Image.Image:
    """Simple ring-and-J mark, drawn at runtime so no asset file is needed."""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    inset = size // 12
    draw.ellipse(
        [inset, inset, size - inset, size - inset],
        outline=COLORS["accent"],
        width=max(2, size // 24),
    )
    try:
        font = ImageFont.truetype("arial.ttf", int(size * 0.45))
    except OSError:
        font = ImageFont.load_default()
    draw.text((size / 2, size / 2), "J", fill=COLORS["accent"], font=font, anchor="mm")
    return image


class JarvisApp(EightUI, TenUI, ctk.CTk):
    def __init__(self):
        super().__init__()
        # 10.0.1: a windowed EXE has no console, so errors in callbacks and threads
        # are logged (and noticed) instead of silently doing nothing.
        from jarvis import errorlog

        errorlog.install(self)
        # 10.0.1: animations (the orbs, the avatar ring) pause while the window is being
        # dragged or resized. The floating orb is a see-through, always-on-top window; its
        # 20 redraws a second held a window drag to 20 frames a second.
        self._settle_at = 0.0
        self._last_geometry = None
        self.bind("<Configure>", self._window_changed, add="+")
        from ui import orb as orb_module

        orb_module.PAUSED = lambda: not self.window_settled()

        self.title(f"JARVIS {__version__}")
        # 14.3: our logo in the title bar and taskbar, not customtkinter's.
        try:
            from ui import logo

            if logo.ico_path().exists():
                self.iconbitmap(str(logo.ico_path()))
        except Exception:
            pass
        # Never taller or wider than the screen less the taskbar: on a
        # 1366×768 laptop, 720 high put the message box under the taskbar.
        width = min(1100, self.winfo_screenwidth() - 40)
        height = min(720, self.winfo_screenheight() - 110)
        self.geometry(f"{width}x{height}")
        self.minsize(min(900, width), min(600, height))
        self.configure(fg_color=COLORS["bg"])

        self.jarvis = Jarvis()
        # The global-hotkey addon reaches back through this to raise the window.
        self.jarvis.window = self
        self.current_image: Path | None = None
        self.active_tab = "chat"
        self._busy = False
        self._request_id = 0
        # The most recent thing JARVIS said, for /copy and the Copy button.
        self._last_reply = ""
        self._find_needle = ""
        self._streaming = False
        self._held_messages: list[tuple] = []
        self._recording = False
        self._gallery_images: list = []

        # Anything sensitive asks before it happens, and the question has to
        # reach the Tk thread from whichever worker raised it.
        security.permissions.set_asker(self._ask_permission)
        # The chain reports what it is doing; show it instead of "Thinking...".
        self.jarvis.brain.status_callback = (
            lambda text: safe_after(self, lambda t=text: self._show_progress(t))
        )
        self._inline_images: list = []
        self._request_started = time.monotonic()
        self._font_size = FONT_SIZE
        self._last_input = ""
        self._locked = False
        self._mini = False
        self._last_activity = time.monotonic()
        self._suggestion_widgets: list = []

        self._build_layout()
        self.refresh_mode()
        self.refresh_code_mode()
        self._show_tab("chat")
        # Cowork jobs report from their own threads; every update comes back here.
        cowork.manager.subscribe(lambda job: safe_after(self, lambda j=job: self._cowork_update(j)))
        # 15.4.21q2: jobs sent from the phone, when it is switched on (Phone page).
        from jarvis import pclink

        cowork.manager.project_agent = self.jarvis.run_agent
        security.permissions.remote = pclink.link.ask
        pclink.link.start()
        artifacts.on_added = lambda made: safe_after(self, lambda: self._artifacts_ready(made))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # 14.4: minimize to the system tray.
        from ui.tray import Tray

        self._tray = Tray(self)
        self.bind("<Unmap>", self._maybe_to_tray, add="+")
        # 14.21: JARVIS's cursor, the live build view, and live coding in the Code tab.
        self._install_live_hooks()
        # 15.0: with a JARVIS account, chats and keys sync on their own.
        self.after(8000, self._auto_sync)
        # 15.0: usage time, only for accounts that ticked "share my usage".
        self.after(self.USAGE_EVERY_MS, self._log_usage)
        self._bind_shortcuts()
        self._append_message("JARVIS", self.jarvis.greet(), is_user=False)
        self._report_env_migration()
        self._restore_history()
        try:
            from jarvis import history

            # Which conversation the log is showing, so a typed /chat that
            # switches to another one redraws the window.
            self._shown_chat = history.current_name()
        except Exception:
            pass
        self._first_run()
        self.chat_input.focus_set()

        self._enable_drag_and_drop()
        # App lock: straight to the PIN screen if one is set, and again
        # whenever the window has sat idle for too long.
        for sequence in ("<Any-KeyPress>", "<Motion>", "<Button>"):
            self.bind_all(sequence, self._touch, add="+")
        if applock.enabled():
            self.after(50, self._lock_now)
        self.after(30_000, self._check_idle)
        # Scheduled tasks run only while this window is open, by design.
        schedule.scheduler.start(self._run_scheduled)
        reminders.board.start(self._reminder_fired)
        self.after(1500, self._report_missed)
        self._eight_init()
        self._ten_init()

        updater.cleanup_previous_update()
        # Quietly look for a new version a moment after the window settles.
        if updater.get_update_url():
            self.after(2500, lambda: self._check_updates(silent=True))

    # --- layout -----------------------------------------------------------

    def _build_layout(self) -> None:
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        # Sidebar
        sidebar = ctk.CTkFrame(self, fg_color=COLORS["panel"], width=220, corner_radius=0)
        self.sidebar_frame = sidebar
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)

        header = ctk.CTkFrame(sidebar, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(24, 8))

        self.logo_image = ctk.CTkImage(_make_placeholder_logo(64), size=(48, 48))
        # 8.0: an animated orb (idle, listening, thinking, speaking) instead of the still logo.
        self._avatar_build(header)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(
            title_box,
            text="JARVIS",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=COLORS["accent"],
        ).pack(anchor="w")
        self.version_label = ctk.CTkLabel(
            title_box,
            text=f"v{__version__}",
            font=ctk.CTkFont(size=11),
            text_color="#475569",
        )
        self.version_label.pack(anchor="w")

        ctk.CTkLabel(
            sidebar,
            text="Just say it. JARVIS does it.",
            font=ctk.CTkFont(size=10),
            text_color="#64748b",
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 6))

        # Packed before the page list so the list, not these, gives way on a
        # short screen.
        bottom = ctk.CTkFrame(sidebar, fg_color="transparent")
        bottom.pack(side="bottom", fill="x")

        ctk.CTkFrame(bottom, height=1, fg_color=COLORS["accent_dim"]).pack(fill="x", padx=16, pady=(4, 6))
        self._mode_heading = ctk.CTkLabel(
            bottom,
            text="THINKING MODE",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=COLORS["muted"],
            anchor="w",
        )
        self._mode_heading.pack(fill="x", padx=18)

        self.mode_btn = ctk.CTkButton(
            bottom,
            text="",
            anchor="w",
            height=36,
            fg_color=COLORS["bg"],
            hover_color=COLORS["accent_dim"],
            command=self._cycle_mode,
        )
        self.mode_btn.pack(fill="x", padx=16, pady=(4, 2))

        self.mode_blurb = ctk.CTkLabel(
            bottom,
            text="",
            font=ctk.CTkFont(size=10),
            text_color=COLORS["muted"],
            anchor="w",
            wraplength=186,
            justify="left",
        )
        self.mode_blurb.pack(fill="x", padx=18, pady=(0, 4))

        # Five pips showing where this mode sits on the scale.
        self.mode_pips = ctk.CTkFrame(bottom, fg_color="transparent", height=6)
        self.mode_pips.pack(fill="x", padx=18, pady=(0, 6))
        self._pip_widgets = []
        for _ in modes.ALL:
            pip = ctk.CTkFrame(self.mode_pips, height=4, width=30,
                               fg_color=COLORS["panel"], corner_radius=2)
            pip.pack(side="left", padx=2)
            self._pip_widgets.append(pip)

        self.voice_btn = ctk.CTkButton(
            bottom,
            text=self._voice_label(),
            anchor="w",
            height=30,
            fg_color="transparent",
            hover_color=COLORS["accent_dim"],
            command=self._toggle_voice,
        )
        self.voice_btn.pack(fill="x", padx=16, pady=1)

        self.settings_btn = ctk.CTkButton(
            bottom,
            text="⚙  Settings",
            anchor="w",
            height=30,
            fg_color="transparent",
            hover_color=COLORS["accent_dim"],
            command=self._open_settings,
        )
        self.settings_btn.pack(fill="x", padx=16, pady=1)

        self.update_btn = ctk.CTkButton(
            bottom,
            text="⟳  Check for Updates",
            anchor="w",
            height=30,
            fg_color="transparent",
            hover_color=COLORS["accent_dim"],
            command=lambda: self._check_updates(silent=False),
        )
        self.update_btn.pack(fill="x", padx=16, pady=1)

        self.report_btn = ctk.CTkButton(
            bottom,
            text="🐞  Report a bug",
            anchor="w",
            height=30,
            fg_color="transparent",
            hover_color=COLORS["accent_dim"],
            command=self.report_bug,
        )
        self.report_btn.pack(fill="x", padx=16, pady=1)

        # Which backend is answering — matters now that JARVIS can fall back
        # between providers without saying so.
        self.provider_label = ctk.CTkLabel(
            bottom,
            text=self._provider_text(),
            font=ctk.CTkFont(size=10),
            text_color="#475569",
            wraplength=190,
        )
        self.provider_label.pack(fill="x", padx=16, pady=(6, 0))

        self.status_label = ctk.CTkLabel(
            bottom,
            text="Ready",
            font=ctk.CTkFont(size=11),
            text_color="#64748b",
            wraplength=190,
        )
        self.status_label.pack(fill="x", padx=16, pady=(2, 12))

        # 10.0: every page in one scrolling list, in sections that fold away,
        # so thirty pages fit a sidebar that was drawn for four.
        self.nav = ctk.CTkScrollableFrame(sidebar, fg_color="transparent")
        self.nav.pack(fill="both", expand=True, padx=4, pady=(0, 2))
        self._build_nav()

        # 13.4.2: Chat and Code are one switch at the top, like Claude's,
        # instead of two pages in the sidebar. Every page still draws into
        # self.content exactly as before; the bar sits above it.
        main = ctk.CTkFrame(self, fg_color=COLORS["bg"], corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)
        self.main_area = main
        top = ctk.CTkFrame(main, fg_color=COLORS["bg"], corner_radius=0)
        top.grid(row=0, column=0, sticky="ew")
        self.top_bar = top
        # Icon-only, as the user drew it: a speech bubble for Chat, </> for Code.
        self.top_tabs = SlidingTabs(top, (("chat", "", "chat"), ("code", "", "code")),
                                    command=self._top_tab, colors=COLORS, bg=COLORS["bg"], height=34,
                                    min_width=44, value="chat",
                                    tips={"chat": i18n.t("Chat"), "code": i18n.t("Code")})
        self.top_tabs.pack(pady=(10, 0))

        # Main content area
        self.content = ctk.CTkFrame(main, fg_color=COLORS["bg"], corner_radius=0)
        self.content.grid(row=1, column=0, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self._build_chat_tab()
        self._build_image_tab()

    def _build_chat_tab(self) -> None:
        self.chat_frame = ctk.CTkFrame(self.content, fg_color=COLORS["bg"])
        self.chat_frame.grid_rowconfigure(0, weight=1)
        self.chat_frame.grid_columnconfigure(1, weight=1)
        self._build_chat_list()

        # 14.3: the Modern look has no card around the chat, like Claude's;
        # the text sits straight on the window in a centred column.
        modern = self.chat_style() == "claude"
        self.chat_log = ctk.CTkTextbox(
            self.chat_frame,
            wrap="word",
            font=ctk.CTkFont(size=FONT_SIZE),
            fg_color=COLORS["bg"] if modern else COLORS["panel"],
            text_color=COLORS["text"],
            activate_scrollbars=True,
            border_spacing=10 if modern else 3,
        )
        self.chat_log.grid(row=0, column=1, sticky="nsew", padx=16, pady=(16, 8))
        self._configure_tags()
        self.chat_log.configure(state="disabled")
        _box = getattr(self.chat_log, "_textbox", self.chat_log)
        _box.bind("<Configure>", lambda e, b=_box: self._chat_resized(b), add="+")

        input_row = ctk.CTkFrame(self.chat_frame, fg_color="transparent")
        input_row.grid(row=1, column=1, sticky="ew", padx=16, pady=(0, 16))
        input_row.grid_columnconfigure(0, weight=1)

        # 14.1: a "+" beside the box, like Claude's — a picture is analysed, any other file opened.
        entry_box = ctk.CTkFrame(input_row, fg_color="transparent")
        entry_box.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.plus_btn = ctk.CTkButton(entry_box, text="+", width=44, height=44, font=ctk.CTkFont(size=20),
                                      fg_color=COLORS["panel"], hover_color=COLORS["accent_dim"],
                                      text_color=COLORS["text"], command=self._choose_file)
        self.plus_btn.pack(side="left", padx=(0, 6))
        self.chat_input = ctk.CTkEntry(
            entry_box,
            placeholder_text="Ask JARVIS anything... (/image prompt to generate)",
            height=44,
            font=ctk.CTkFont(size=14),
        )
        self.chat_input.pack(side="left", fill="x", expand=True)
        # 14.3: the thinking mode is a small picker by the box, like Claude's
        # model picker, instead of a block in the sidebar.
        self.mode_pick = ctk.CTkButton(
            entry_box, text="⚡ Mid  ▾", width=0, height=44, font=ctk.CTkFont(size=13),
            fg_color=COLORS["panel"], hover_color=COLORS["accent_dim"], text_color=COLORS["text"],
            command=self._mode_menu)
        self.mode_pick.pack(side="right", padx=(6, 0), before=self.chat_input)
        for widget in (self._mode_heading, self.mode_btn, self.mode_blurb, self.mode_pips):
            widget.pack_forget()

        # Cowork's folder: the job works on it (shown while Cowork is on).
        self._cowork_folder = ""
        self.cowork_bar = ctk.CTkFrame(input_row, fg_color="transparent")
        self.cowork_bar.grid(row=2, column=0, columnspan=5, sticky="w", pady=(6, 0))
        self.cowork_folder_btn = ctk.CTkButton(
            self.cowork_bar, text="📁  Choose a folder  ▾", height=28, width=0, font=ctk.CTkFont(size=12),
            fg_color="transparent", border_width=1, border_color=COLORS["accent_dim"], text_color=COLORS["text"],
            hover_color=COLORS["accent_dim"], command=self._choose_cowork_folder)
        self.cowork_folder_btn.pack(side="left")
        ctk.CTkLabel(self.cowork_bar, text="  💻 This computer", font=ctk.CTkFont(size=12),
                     text_color=COLORS["muted"]).pack(side="left", padx=(8, 0))
        self.cowork_bar.grid_remove()
        self.chat_input.bind("<Return>", lambda e: self._send_chat())
        self.chat_input.bind("<Up>", self._recall_last)

        self.mic_btn = ctk.CTkButton(
            input_row,
            text="🎤",
            width=44,
            height=44,
            fg_color=COLORS["accent_dim"],
            hover_color=COLORS["accent"],
            command=self._listen,
        )
        self.mic_btn.grid(row=0, column=1, padx=(0, 8))

        # 13.4.2: Cowork lives next to Send, the same sliding switch as the
        # Chat / Code bar. On "Cowork", what you send becomes a background job.
        self._cowork_on = False
        self.cowork_switch = SlidingTabs(input_row, (("ask", i18n.t("Ask")), ("cowork", "Cowork")),
                                         command=self._set_cowork, colors=COLORS, bg=COLORS["bg"], height=44,
                                         min_width=52, font_size=13, value="ask")
        self.cowork_switch.grid(row=0, column=2, padx=(0, 8))

        self.send_btn = ctk.CTkButton(
            input_row,
            text="Send",
            width=88,
            height=44,
            fg_color=COLORS["accent_dim"],
            hover_color=COLORS["accent"],
            command=self._send_chat,
        )
        self.send_btn.grid(row=0, column=3)

        # Shown only while something is in flight. Max and Hyperdrive can take
        # minutes, and before this there was no way out but killing the app.
        self.stop_btn = ctk.CTkButton(
            input_row,
            text="Stop",
            width=70,
            height=44,
            fg_color=COLORS["error"],
            hover_color="#b91c1c",
            command=self._stop,
        )
        self.stop_btn.grid(row=0, column=4, padx=(8, 0))
        self.stop_btn.grid_remove()

        # 10.0: tools that match what is being typed, so nobody has to
        # remember a command to find one.
        self.chips_row = ctk.CTkFrame(input_row, fg_color="transparent")
        self.chips_row.grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        self.chips_row.grid_remove()
        self.chat_input.bind("<KeyRelease>", self._chips_later, add="+")

        # A row of things you otherwise have to remember a command for.
        quick = ctk.CTkFrame(self.chat_frame, fg_color="transparent")
        self.quick_row = quick
        quick.grid(row=2, column=1, sticky="ew", padx=16, pady=(0, 10))
        for label, command in (
            ("☰ Chats", self._toggle_chat_list),
            ("📌 Pin", lambda: self._run_text("/pin")),
            ("⧉ Copy reply", lambda: self._quick(self._copy_last(""))),
            ("⧉ Copy code", lambda: self._quick(self._copy_last("code"))),
            ("⌕ Find", self._prompt_find),
            ("↧ Export", lambda: self._run_text("/export")),
            ("⌨ Shortcuts", lambda: self._quick(self._ui_command("/keys") or "")),
            ("📎 Attach", self._choose_file),
            ("✂ Snip", lambda: self._run_text("/snip")),
            ("🗑 Clear", self._clear_chat),
        ):
            ctk.CTkButton(
                quick, text=label, height=26, width=0, corner_radius=10,
                font=ctk.CTkFont(size=11),
                fg_color="transparent", hover_color=COLORS["accent_dim"],
                text_color=COLORS["muted"], command=command,
            ).pack(side="left", padx=(0, 2))
        self._handsfree_button = ctk.CTkButton(
            quick, text="🎧 Hands-free", height=26, width=0, corner_radius=10, font=ctk.CTkFont(size=11),
            fg_color="transparent", hover_color=COLORS["accent_dim"], text_color=COLORS["muted"],
            command=lambda: self._quick(self._set_handsfree(not self._handsfree_on)),
        )
        self._handsfree_button.pack(side="left", padx=(0, 6))

    # --- 13.4.2: the Chat / Code bar and Cowork -----------------------------

    def _top_tab(self, value: str) -> None:
        self._show_tab(value)

    def _sync_top_tabs(self, tab: str) -> None:
        try:
            self.top_tabs.set(tab if tab in {"chat", "code"} else None)
        except Exception:
            pass

    def _set_cowork(self, value: str) -> None:
        self._cowork_on = value == "cowork"
        try:
            self.chat_input.configure(placeholder_text=(
                "Describe a job for Cowork — e.g. compare the PDFs in C:\\…\\Offers and make a table"
                if self._cowork_on else "Ask JARVIS anything... (/image prompt to generate)"))
            self.send_btn.configure(text="Start" if self._cowork_on else i18n.t("Send"))
        except Exception:
            pass
        if self._cowork_on:
            self.show_cowork_panel(True)
            self.cowork_bar.grid()
        else:
            self.cowork_bar.grid_remove()
        self.chat_input.focus_set()

    def _choose_cowork_folder(self) -> None:
        """File Explorer's folder picker; the next Cowork jobs work on that folder."""
        from tkinter import filedialog

        chosen = filedialog.askdirectory(title="Choose the folder Cowork works on", parent=self)
        if chosen:
            self._cowork_folder = str(Path(chosen))
            self.cowork_folder_btn.configure(text=f"📁  {Path(chosen).name or chosen}  ▾")

    def show_cowork_panel(self, show: bool = True) -> None:
        panel = getattr(self, "cowork_panel", None)
        if show:
            if self._mini:
                return
            if panel is None:
                from ui.cowork_panel import CoworkPanel

                panel = self.cowork_panel = CoworkPanel(self.chat_frame, self, COLORS)
            if not panel.winfo_ismapped() and getattr(self, "_chat_list_shown", False):
                # Room for the message box: the conversation list folds away
                # while Cowork is open, and comes back when it closes.
                self._toggle_chat_list()
                self._list_folded_for_cowork = True
            panel.grid(row=0, column=2, rowspan=3, sticky="nsew", padx=(0, 12), pady=0)
        elif panel is not None:
            panel.grid_remove()
            if getattr(self, "_list_folded_for_cowork", False) and not self._chat_list_shown and not self._mini:
                self._toggle_chat_list()
            self._list_folded_for_cowork = False

    def start_cowork(self, goal: str) -> None:
        """Start a job from the window: the switch, the panel's Retry, or a command."""
        folder = getattr(self, "_cowork_folder", "")
        if folder and folder.lower() not in goal.lower():
            goal = f"{goal} (folder: {folder})"
        try:
            job = cowork.manager.start(goal)
        except cowork.JobError as exc:
            self._append_message("JARVIS", str(exc), is_user=False, record=False)
            return
        self.show_cowork_panel(True)
        self._append_message(
            "JARVIS", f"🧰 On it — Cowork job #{job.id} ({job.label()}). It runs in the background, so keep "
                      "chatting; its plan and progress are on the right, and Stop works at any time.",
            is_user=False, record=False)

    def _cowork_update(self, job) -> None:
        """Every change to a job, on the Tk thread."""
        panel = getattr(self, "cowork_panel", None)
        if panel is None and job.running:
            self.show_cowork_panel(True)      # a job started from a typed /cowork or a schedule
            panel = getattr(self, "cowork_panel", None)
        if panel is not None:
            panel.update_job(job)
        announced = self.__dict__.setdefault("_cowork_announced", set())
        if not job.running and job.id not in announced and job.finished:
            announced.add(job.id)
            files = "\n".join(f"  {p}" for p in job.outputs)
            if job.status == "done":
                text = f"🧰 Job #{job.id} done — {job.title}\n\n{job.result}" + (f"\n\nFiles:\n{files}" if files else "")
            elif job.status == "stopped":
                text = f"🧰 Job #{job.id} stopped." + (f" Files it made so far:\n{files}" if files else "")
            else:
                text = f"🧰 Job #{job.id} couldn't finish: {job.error}"
            self._append_message("JARVIS", text, is_user=False, record=False)
            try:
                if self.focus_displayof() is None:      # you were in another window
                    notify.flash(self)
                    notify.toast(f"JARVIS — Cowork job #{job.id}", text.splitlines()[0][:120])
            except Exception:
                pass

    def run_tool_text(self, work) -> None:
        """Run work() off the Tk thread and show what it returns in the chat."""
        def run():
            try:
                result = work()
            except Exception as exc:
                result = f"Something went wrong: {exc}"
            safe_after(self, lambda r=result: self._quick(r))

        threading.Thread(target=run, daemon=True).start()

    # --- conversation list ------------------------------------------------

    def _build_chat_list(self) -> None:
        """Saved conversations down the left of the chat. Ctrl+B hides it."""
        panel = ctk.CTkFrame(self.chat_frame, fg_color=COLORS["panel"], width=190, corner_radius=8)
        panel.grid(row=0, column=0, rowspan=3, sticky="nsw", padx=(16, 0), pady=16)
        panel.grid_propagate(False)
        self.chat_list_panel = panel

        head = ctk.CTkFrame(panel, fg_color="transparent")
        head.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(head, text="CONVERSATIONS", font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=COLORS["muted"]).pack(side="left")
        ctk.CTkButton(head, text="+ New", width=54, height=24, font=ctk.CTkFont(size=11),
                      fg_color=COLORS["accent_dim"], hover_color=COLORS["accent"],
                      command=self._new_chat).pack(side="right")
        self.chat_list = ctk.CTkScrollableFrame(panel, fg_color="transparent")
        self.chat_list.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        self._chat_list_shown = True
        self._shown_chat = ""
        self.after(50, self._refresh_chat_list)

    def _refresh_chat_list(self) -> None:
        try:
            from jarvis import history

            chats = history.list_chats()
            here = history.current_name()
        except Exception:
            return
        if here not in {c["name"] for c in chats}:
            chats.insert(0, {"name": here, "saved": "", "exchanges": len(self.jarvis.brain.history) // 2})
        for child in self.chat_list.winfo_children():
            child.destroy()
        for chat in chats[:60]:
            name = chat["name"]
            active = name == here
            button = ctk.CTkButton(
                self.chat_list, text=name if len(name) <= 22 else name[:21] + "…",
                anchor="w", height=30, font=ctk.CTkFont(size=12, weight="bold" if active else "normal"),
                fg_color=COLORS["accent_dim"] if active else "transparent",
                hover_color=COLORS["accent_dim"], text_color=COLORS["text"],
                command=lambda n=name: self._switch_chat(n),
            )
            button.pack(fill="x", pady=1)
            button.bind("<Button-3>", lambda e, n=name: self._chat_menu(e, n))

    def _toggle_chat_list(self) -> None:
        if self._chat_list_shown:
            self.chat_list_panel.grid_remove()
        else:
            self.chat_list_panel.grid()
            self._refresh_chat_list()
        self._chat_list_shown = not self._chat_list_shown

    def _switch_chat(self, name: str) -> None:
        if self._busy:
            return
        from jarvis import history

        if name == history.current_name():
            return
        self.jarvis.switch_chat(name)
        self._render_conversation()

    def _new_chat(self) -> None:
        if self._busy:
            return
        dialog = ctk.CTkInputDialog(text="Name for the new conversation\n(leave empty and JARVIS names it):",
                                    title="New conversation")
        name = dialog.get_input()
        if name is None:
            return          # cancelled
        self.jarvis.chats(f"new {name.strip()}".strip())
        self._render_conversation()

    def _chat_menu(self, event, name: str) -> None:
        menu = tkinter.Menu(self, tearoff=0)
        menu.add_command(label="Rename…", command=lambda: self._rename_chat(name))
        menu.add_command(label="Delete", command=lambda: self._delete_chat(name))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _rename_chat(self, name: str) -> None:
        from jarvis import history

        dialog = ctk.CTkInputDialog(text=f"Rename '{name}' to:", title="Rename conversation")
        new = (dialog.get_input() or "").strip()
        if not new or new == name:
            return
        if name == history.current_name():
            self.jarvis.save_history()
        problem = history.rename_chat(name, new)
        if problem:
            self._quick(problem)
        self._refresh_chat_list()

    def _delete_chat(self, name: str) -> None:
        from tkinter import messagebox

        from jarvis import account

        try:
            synced = account.Account().signed_in
        except Exception:
            synced = False
        also = " It's also deleted from your JARVIS account and your other devices." if synced else ""
        if not messagebox.askyesno("Delete conversation", f"Delete '{name}'?{also} This cannot be undone.",
                                   parent=self):
            return
        self._quick(self.jarvis.chats(f"delete {name}"))
        self._refresh_chat_list()
        if synced:
            self._sync_quietly()                 # now, not at the next 10-minute round

    def _render_conversation(self) -> None:
        """Show the conversation that is now current, from its saved turns."""
        from jarvis import history

        self.chat_log.configure(state="normal")
        self.chat_log.delete("1.0", "end")
        self.chat_log.configure(state="disabled")
        self._inline_images.clear()
        here = history.current_name()
        self._shown_chat = here
        self._append_message("JARVIS", f"— {here} —", is_user=False, record=False)
        if self.jarvis.brain.summary:
            self._append_message("JARVIS", "(Earlier turns are summarised and still remembered.)",
                                 is_user=False, record=False)
        for message in self.jarvis.brain.history:
            is_user = message.get("role") == "user"
            self._append_message("You" if is_user else "JARVIS", message.get("content") or "",
                                 is_user=is_user)
        self.refresh_mode()
        self.refresh_code_mode()
        self._refresh_chat_list()

    # --- reminders ----------------------------------------------------------

    def _reminder_fired(self, item) -> None:
        """Called on the reminder thread when something comes due."""
        if item.kind in FIRE_KINDS:
            # A price watch, the next prayer time: work first, and only a
            # result worth telling makes a sound.
            self._fire_eight(item)
            return
        safe_after(self, lambda: self._show_reminder(item))
        threading.Thread(target=reminders.ring, args=(item.kind,), daemon=True).start()

    def _show_reminder(self, item) -> None:
        if item.kind == "briefing":
            # Daily: give it now, and book tomorrow's.
            reminders.board.add("briefing", "Morning briefing", item.due + 86400)

            def work():
                text = self.jarvis.briefing("")
                safe_after(self, lambda: self._append_message("JARVIS", text, is_user=False, record=False))
                if self.jarvis.voice_enabled:
                    self.jarvis.voice.speak(text)

            threading.Thread(target=work, daemon=True).start()
            notify.toast("JARVIS — Good morning", "Your briefing is ready.")
            return
        if item.kind == "sleep":
            # Asked for and approved when it was booked (/power sleep in …).
            from jarvis import power

            self._append_message("JARVIS", "💤 Going to sleep now, as asked.", is_user=False, record=False)
            power._pending.clear()
            self.after(3000, self.jarvis._sleep_safely)
            return
        icon = {"timer": "⏱", "alarm": "⏰", "meds": "💊", "task": "✅", "event": "📅"}.get(item.kind, "🔔")
        title = {"timer": "Timer done", "alarm": "Alarm", "meds": "Medicine", "task": "To do",
                 "event": "Coming up"}.get(item.kind, "Reminder")
        text = item.text or title
        self._append_message("JARVIS", f"{icon} {title}: {text}", is_user=False, record=False)
        if os.environ.get("JARVIS_QUIET"):
            return          # do not disturb: shown here, no banner, no voice
        notify.flash(self)
        notify.toast(f"JARVIS — {title}", text)
        if self.jarvis.voice_enabled:
            self.jarvis.voice.speak(f"{title}. {text}")

    def _report_missed(self) -> None:
        missed = reminders.board.missed
        if not missed:
            return
        lines = "\n".join(f"  • {r.text or r.kind} (was due {time.strftime('%d %b %H:%M', time.localtime(r.due))})"
                          for r in missed)
        self._append_message("JARVIS", f"While I was closed, these came due:\n{lines}",
                             is_user=False, record=False)
        reminders.board.missed = []

    # --- 7.0: editing, suggestions, titles ---------------------------------

    def _recall_last(self, _event=None):
        """Up in an empty box brings back the last thing you sent."""
        if self.chat_input.get().strip():
            return None
        last = next((m["content"] for m in reversed(self.jarvis.brain.history)
                     if m.get("role") == "user"), self._last_input)
        if last:
            self.chat_input.insert(0, last)
            self.chat_input.icursor("end")
        return "break"

    def _edit_last(self) -> str:
        question = self.jarvis.forget_last_exchange()
        if not question:
            return "There's nothing to edit yet."
        self.jarvis.save_history()
        self.chat_input.delete(0, "end")
        self.chat_input.insert(0, question)
        self.chat_input.icursor("end")
        self.chat_input.focus_set()
        return "Your last question is back in the box — change it and press Enter. The old answer was dropped."

    def _clear_suggestions(self) -> None:
        for widget in self._suggestion_widgets:
            try:
                widget.destroy()
            except Exception:
                pass
        self._suggestion_widgets = []

    def _after_reply(self, question: str, reply: str) -> None:
        if self.jarvis.brain.mode.name == modes.LITE25.name:
            return      # 2.5 Lite: the exchange stays with our model, no follow-up or title calls elsewhere
        token = self._request_id

        def work():
            suggestions = []
            try:
                suggestions = self.jarvis.follow_ups(question, reply)
            except Exception:
                pass
            if suggestions:
                safe_after(self, lambda: self._request_id == token and self._show_suggestions(suggestions))
            try:
                title = self.jarvis.title_conversation()
            except Exception:
                title = ""
            if title:
                safe_after(self, self._refresh_chat_list)

        threading.Thread(target=work, daemon=True).start()

    def _show_suggestions(self, suggestions: list[str]) -> None:
        if self._busy:
            return
        self._clear_suggestions()
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        bar = tkinter.Frame(textbox, bg=COLORS["panel"])
        for text in suggestions:
            tkinter.Button(bar, text=text, command=lambda t=text: self._run_text(t), relief="flat", bd=0,
                           bg=COLORS["bg"], fg=COLORS["accent"], activebackground=COLORS["accent_dim"],
                           font=("Segoe UI", 10), padx=10, pady=3, cursor="hand2",
                           wraplength=520, justify="left").pack(anchor="w", pady=2)
        self.chat_log.configure(state="normal")
        textbox.window_create("end", window=bar, padx=4)
        textbox.insert("end", "\n\n")
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")
        self._suggestion_widgets = [bar]

    # --- 7.0: zoom, mini mode ------------------------------------------------

    def _zoom(self, step: int, reset: bool = False) -> None:
        from ui import theme as _theme

        size = FONT_SIZE if reset else self._font_size + 2 * step
        size = max(_theme.MIN_FONT, min(_theme.MAX_FONT + 8, size))
        self._font_size = size
        try:
            self.chat_log.configure(font=ctk.CTkFont(size=size))
        except Exception:
            pass
        self._configure_tags()
        self.status_label.configure(text=f"Text size {size}")

    def _toggle_mini(self) -> None:
        """A small window that stays on top of whatever you are doing."""
        self._mini = not self._mini
        if self._mini:
            self._normal_geometry = self.geometry()
            self.sidebar_frame.grid_remove()
            self.chat_list_panel.grid_remove()
            self.quick_row.grid_remove()
            self.top_bar.grid_remove()
            self.show_cowork_panel(False)
            self.minsize(360, 420)
            self.geometry("440x620")
            self.attributes("-topmost", True)
        else:
            self.attributes("-topmost", False)
            self.sidebar_frame.grid()
            self.top_bar.grid()
            if self._chat_list_shown:
                self.chat_list_panel.grid()
            self.quick_row.grid()
            self.minsize(900, 600)
            self.geometry(getattr(self, "_normal_geometry", "1100x720"))

    # --- 7.0: quick ask -------------------------------------------------------

    def quick_ask(self) -> None:
        """A small box over whatever you are doing. Called by the hotkey addon."""
        if self._locked:
            self.summon()
            return
        existing = getattr(self, "_quick_popup", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        popup = ctk.CTkToplevel(self)
        self._quick_popup = popup
        popup.title("Ask JARVIS")
        popup.attributes("-topmost", True)
        width = 560
        x = (popup.winfo_screenwidth() - width) // 2
        popup.geometry(f"{width}x96+{x}+140")
        popup.configure(fg_color=COLORS["panel"])
        entry = ctk.CTkEntry(popup, height=40, font=ctk.CTkFont(size=15),
                             placeholder_text="Ask JARVIS…  (Enter to ask, Esc to close)")
        entry.pack(fill="x", padx=12, pady=(12, 6))
        answer = ctk.CTkTextbox(popup, height=10, wrap="word", fg_color=COLORS["bg"],
                                font=ctk.CTkFont(size=13))

        def ask(_event=None):
            question = entry.get().strip()
            if not question:
                return
            entry.configure(state="disabled")
            popup.geometry(f"{width}x380+{x}+140")
            answer.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            answer.delete("1.0", "end")
            answer.insert("end", "Thinking…")

            def work():
                try:
                    reply = self.jarvis.process(question).text
                except Exception as exc:
                    reply = f"Error: {exc}"

                def show():
                    if not popup.winfo_exists():
                        return
                    answer.delete("1.0", "end")
                    answer.insert("end", reply)
                    entry.configure(state="normal")
                    entry.delete(0, "end")
                    # Also in the main window, so the exchange is not lost.
                    self._append_message("You", question, is_user=True)
                    self._append_message("JARVIS", reply, is_user=False)
                    try:
                        self.jarvis.save_history()
                    except Exception:
                        pass

                safe_after(self, show)

            threading.Thread(target=work, daemon=True).start()

        entry.bind("<Return>", ask)
        popup.bind("<Escape>", lambda _e: popup.destroy())
        popup.after(120, lambda: (popup.lift(), popup.focus_force(), entry.focus_set()))

    # --- 7.0: text from the screen ----------------------------------------------

    def _ocr_region(self) -> None:
        """Hide, take a screenshot, let a box be dragged over it, read the box."""
        from PIL import ImageGrab, ImageTk

        from jarvis import ocr

        if not ocr.available():
            self._append_message("JARVIS", "Reading text from the screen needs Windows' built-in OCR.",
                                 is_user=False, record=False)
            return
        self.withdraw()
        self.update()
        time.sleep(0.25)
        shot = ImageGrab.grab(all_screens=True)
        try:
            import ctypes

            metrics = ctypes.windll.user32.GetSystemMetrics
            left, top = metrics(76), metrics(77)          # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
        except Exception:
            left, top = 0, 0
        overlay = tkinter.Toplevel(self)
        overlay.overrideredirect(True)
        overlay.attributes("-topmost", True)
        overlay.geometry(f"{shot.width}x{shot.height}+{left}+{top}")
        dimmed = shot.point(lambda v: int(v * 0.6))
        photo = ImageTk.PhotoImage(dimmed)
        canvas = tkinter.Canvas(overlay, width=shot.width, height=shot.height, highlightthickness=0,
                                cursor="crosshair")
        canvas.pack()
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.image = photo
        canvas.create_text(shot.width // 2, 40, text="Drag a box around the text  ·  Esc cancels",
                           fill="white", font=("Segoe UI", 16, "bold"))
        state = {"start": None, "rect": None}

        def finish(box=None):
            overlay.destroy()
            self.deiconify()
            self.lift()
            if box is None:
                return
            self._set_busy(True, "Reading the text…")

            def work():
                try:
                    text = ocr.read_image_from(shot.crop(box))
                except Exception as exc:
                    text, error = "", str(exc)
                else:
                    error = ""

                def show():
                    self._set_busy(False)
                    if error:
                        self._append_message("JARVIS", error, is_user=False, record=False)
                    elif not text:
                        self._append_message("JARVIS", "I couldn't find any text in that box.",
                                             is_user=False, record=False)
                    else:
                        self.clipboard_clear()
                        self.clipboard_append(text)
                        self._append_message("JARVIS", f"Copied to your clipboard (read on this PC):\n\n{text}",
                                             is_user=False)

                safe_after(self, show)

            threading.Thread(target=work, daemon=True).start()

        def press(event):
            state["start"] = (event.x, event.y)
            state["rect"] = canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                                    outline="#22d3ee", width=2)

        def drag(event):
            if state["rect"] is not None:
                x0, y0 = state["start"]
                canvas.coords(state["rect"], x0, y0, event.x, event.y)

        def release(event):
            if state["start"] is None:
                return finish()
            x0, y0 = state["start"]
            box = (min(x0, event.x), min(y0, event.y), max(x0, event.x), max(y0, event.y))
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                return finish()
            finish(box)

        canvas.bind("<ButtonPress-1>", press)
        canvas.bind("<B1-Motion>", drag)
        canvas.bind("<ButtonRelease-1>", release)
        overlay.bind("<Escape>", lambda _e: finish())
        overlay.after(50, overlay.focus_force)

    # --- 7.0: memory manager ------------------------------------------------------

    def _open_memory_manager(self) -> None:
        entry = next((e for e in self.jarvis.addons.loaded if e.addon.name == "memory"), None)
        if entry is None:
            self._quick("The memory addon isn't loaded.")
            return
        addon, ctx = entry.addon, self.jarvis.addons.ctx
        window = ctk.CTkToplevel(self)
        window.title("What JARVIS remembers")
        window.geometry("620x560")
        window.configure(fg_color=COLORS["bg"])
        window.transient(self)
        ctk.CTkLabel(window, text="What JARVIS remembers about you", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=COLORS["accent"]).pack(anchor="w", padx=18, pady=(16, 2))
        ctk.CTkLabel(window, text="Sent as context with your messages (never in Privacy mode). "
                                  "Encrypted with your Windows login.",
                     font=ctk.CTkFont(size=11), text_color=COLORS["muted"]).pack(anchor="w", padx=18)
        body = ctk.CTkScrollableFrame(window, fg_color=COLORS["panel"])
        body.pack(fill="both", expand=True, padx=16, pady=10)
        add_row = ctk.CTkFrame(window, fg_color="transparent")
        add_row.pack(fill="x", padx=16, pady=(0, 14))
        new_fact = ctk.CTkEntry(add_row, height=34, placeholder_text="Add a fact, e.g. I prefer short answers")
        new_fact.pack(side="left", fill="x", expand=True, padx=(0, 8))

        def refresh():
            for child in body.winfo_children():
                child.destroy()
            facts = addon._load(ctx)
            if not facts:
                ctk.CTkLabel(body, text="Nothing yet.", text_color=COLORS["muted"]).pack(pady=20)
            for number, fact in enumerate(facts, 1):
                row = ctk.CTkFrame(body, fg_color="transparent")
                row.pack(fill="x", pady=2)
                ctk.CTkLabel(row, text=str(fact.get("fact") or fact.get("text") or fact), anchor="w",
                             justify="left", wraplength=470, text_color=COLORS["text"]).pack(
                    side="left", fill="x", expand=True, padx=6)
                ctk.CTkButton(row, text="Forget", width=64, height=26, fg_color="transparent",
                              hover_color=COLORS["error"],
                              command=lambda n=number: (addon.forget(ctx, str(n)), refresh())).pack(side="right")

        def add(_event=None):
            text = new_fact.get().strip()
            if text:
                message = addon.remember(ctx, text)
                new_fact.delete(0, "end")
                if "stored" not in message.lower() and "remember" not in message.lower():
                    self._quick(message)
                refresh()

        ctk.CTkButton(add_row, text="Remember", width=100, height=34, fg_color=COLORS["accent_dim"],
                      hover_color=COLORS["accent"], command=add).pack(side="right")
        new_fact.bind("<Return>", add)
        refresh()
        window.after(200, window.lift)

    # --- 7.0: passwords -----------------------------------------------------------

    def _make_password(self, args: str) -> str:
        """Straight to the clipboard: never shown, saved, or sent to an AI."""
        import secrets
        import string

        words = args.lower().split()
        length = next((int(w) for w in words if w.isdigit()), 20)
        length = max(8, min(128, length))
        symbols = "no symbols" not in args.lower() and "nosymbols" not in words
        pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits]
        if symbols:
            pools.append("!@#$%^&*-_=+?")
        alphabet = "".join(pools)
        while True:
            password = "".join(secrets.choice(alphabet) for _ in range(length))
            if all(any(c in pool for c in password) for pool in pools):
                break
        self.clipboard_clear()
        self.clipboard_append(password)

        def forget():
            try:
                if self.clipboard_get() == password:
                    self.clipboard_clear()
            except tkinter.TclError:
                pass

        self.after(60_000, forget)
        bits = int(length * __import__("math").log2(len(alphabet)))
        return (f"A {length}-character password ({bits} bits) is on your clipboard — paste it now.\n"
                "It was not shown, saved or sent anywhere, and the clipboard is cleared in 60 seconds.")

    # --- 7.0: app lock ------------------------------------------------------------

    def _touch(self, _event=None) -> None:
        self._last_activity = time.monotonic()

    def _check_idle(self) -> None:
        try:
            if (applock.enabled() and not self._locked
                    and time.monotonic() - self._last_activity > applock.idle_minutes() * 60):
                self._lock_now()
        finally:
            self.after(30_000, self._check_idle)

    def _lock_command(self, args: str) -> str:
        verb = args.strip().lower()
        if verb in {"set", "change", "pin"}:
            self.after(50, self._set_pin_dialog)
            return "Choose a PIN in the window that opened."
        if verb in {"off", "remove"}:
            if not applock.enabled():
                return "There is no PIN set."
            self.after(50, lambda: self._pin_dialog("Current PIN to remove the lock:", self._remove_lock))
            return "Enter your current PIN to remove it."
        if not applock.enabled():
            self.after(50, self._set_pin_dialog)
            return "Set a PIN first — then /lock (or Ctrl+Shift+L) locks JARVIS."
        self._lock_now()
        return "Locked."

    def _pin_dialog(self, prompt: str, on_pin) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("JARVIS")
        dialog.geometry("320x150")
        dialog.transient(self)
        dialog.configure(fg_color=COLORS["panel"])
        ctk.CTkLabel(dialog, text=prompt, text_color=COLORS["text"]).pack(pady=(16, 6))
        entry = ctk.CTkEntry(dialog, show="•", width=180, justify="center")
        entry.pack()

        def done(_event=None):
            value = entry.get()
            dialog.destroy()
            on_pin(value)

        entry.bind("<Return>", done)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.after(150, lambda: (dialog.lift(), dialog.grab_set(), entry.focus_set()))

    def _set_pin_dialog(self) -> None:
        def second(first: str):
            def confirm(again: str):
                if first != again:
                    self._append_message("JARVIS", "The two PINs didn't match. Nothing changed.",
                                         is_user=False, record=False)
                    return
                self._append_message("JARVIS", applock.set_pin(first), is_user=False, record=False)

            self._pin_dialog("The same PIN again:", confirm)

        self._pin_dialog(f"New PIN ({applock.MIN_LENGTH}+ digits):", second)

    def _remove_lock(self, pin: str) -> None:
        if applock.check(pin):
            applock.remove()
            self._append_message("JARVIS", "App lock removed.", is_user=False, record=False)
        else:
            self._append_message("JARVIS", "That PIN is wrong. The lock stays.", is_user=False, record=False)

    def _lock_now(self) -> None:
        if self._locked or not applock.enabled():
            return
        self._locked = True
        try:
            self.jarvis.voice.stop()
        except Exception:
            pass
        cover = ctk.CTkFrame(self, fg_color=COLORS["bg"], corner_radius=0)
        cover.place(relx=0, rely=0, relwidth=1, relheight=1)
        cover.lift()
        box = ctk.CTkFrame(cover, fg_color=COLORS["panel"], corner_radius=12)
        box.place(relx=0.5, rely=0.45, anchor="center")
        ctk.CTkLabel(box, text="🔒  JARVIS is locked", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color=COLORS["accent"]).pack(padx=40, pady=(24, 6))
        message = ctk.CTkLabel(box, text="Enter your PIN", text_color=COLORS["muted"])
        message.pack()
        entry = ctk.CTkEntry(box, show="•", width=200, height=38, justify="center",
                             font=ctk.CTkFont(size=18))
        entry.pack(padx=40, pady=(10, 24))

        def attempt(_event=None):
            wait = applock.wait_seconds()
            if wait > 0:
                message.configure(text=f"Too many tries — wait {int(wait) + 1}s", text_color=COLORS["error"])
                return
            if applock.check(entry.get()):
                self._locked = False
                self._last_activity = time.monotonic()
                cover.destroy()
                self.chat_input.focus_set()
            else:
                entry.delete(0, "end")
                wait = applock.wait_seconds()
                message.configure(text=f"Wrong PIN — wait {int(wait) + 1}s" if wait else "Wrong PIN",
                                  text_color=COLORS["error"])

        entry.bind("<Return>", attempt)
        self._lock_cover = cover
        self._lock_entry, self._lock_attempt = entry, attempt
        self.after(100, entry.focus_set)

    def _quick(self, message: str) -> None:
        """Report the result of a toolbar button without cluttering the chat."""
        if message:
            self.status_label.configure(text=message.splitlines()[0][:90])
            if message.count("\n") > 1:
                self._append_message("JARVIS", message, is_user=False)

    def _build_image_tab(self) -> None:
        self.image_frame = ctk.CTkFrame(self.content, fg_color=COLORS["bg"])
        self.image_frame.grid_rowconfigure(1, weight=1)
        self.image_frame.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(self.image_frame, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        ctk.CTkLabel(
            head,
            text="Image Generation",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=COLORS["accent"],
        ).pack(anchor="w")
        self.image_model_label = ctk.CTkLabel(
            head,
            text=f"Powered by {self.jarvis.images.model}",
            font=ctk.CTkFont(size=11),
            text_color="#64748b",
        )
        self.image_model_label.pack(anchor="w")

        body = ctk.CTkFrame(self.image_frame, fg_color=COLORS["panel"])
        body.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        body.grid_rowconfigure(3, weight=1)
        body.grid_columnconfigure(0, weight=1)

        self.image_prompt = ctk.CTkTextbox(
            body,
            height=90,
            wrap="word",
            font=ctk.CTkFont(size=13),
            fg_color="#0f172a",
            text_color=COLORS["text"],
        )
        self.image_prompt.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        self.image_prompt.insert(
            "1.0",
            "A futuristic JARVIS AI interface, holographic blue glow, dark lab",
        )

        controls = ctk.CTkFrame(body, fg_color="transparent")
        controls.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))

        ctk.CTkLabel(controls, text="Size:", text_color=COLORS["text"]).pack(
            side="left", padx=(0, 8)
        )
        self.size_menu = ctk.CTkOptionMenu(controls, values=list(SIZES.keys()), width=190)
        self.size_menu.set(next(iter(SIZES)))
        self.size_menu.pack(side="left", padx=(0, 16))

        ctk.CTkLabel(controls, text="Quality:", text_color=COLORS["text"]).pack(
            side="left", padx=(0, 8)
        )
        self.quality_menu = ctk.CTkOptionMenu(
            controls, values=[q.capitalize() for q in QUALITIES], width=110
        )
        self.quality_menu.set(DEFAULT_QUALITY.capitalize())
        self.quality_menu.pack(side="left")

        self.generate_btn = ctk.CTkButton(
            controls,
            text="Generate Image",
            width=150,
            height=36,
            fg_color=COLORS["accent_dim"],
            hover_color=COLORS["accent"],
            command=self._generate_image,
        )
        self.generate_btn.pack(side="right")

        # Bounty update: Image Studio 2.0 — pick the engine, a style, upscale, variations.
        from jarvis.ten.aihelp import IMAGE_STYLES

        studio = ctk.CTkFrame(body, fg_color="transparent")
        studio.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))
        self._engines = {"Auto (best free)": "auto", "Cloudflare FLUX": "cloudflare", "NVIDIA FLUX": "nvidia",
                         "Pollinations": "pollinations", "OpenAI (paid)": "openai"}
        ctk.CTkLabel(studio, text="Engine:", text_color=COLORS["text"]).pack(side="left", padx=(0, 8))
        self.engine_menu = ctk.CTkOptionMenu(studio, values=list(self._engines), width=160,
                                             command=self._set_image_engine)
        from jarvis.config import get_image_provider

        current = get_image_provider()
        self.engine_menu.set(next((k for k, v in self._engines.items() if v == current), "Auto (best free)"))
        self.engine_menu.pack(side="left", padx=(0, 16))
        ctk.CTkLabel(studio, text="Style:", text_color=COLORS["text"]).pack(side="left", padx=(0, 8))
        self._styles = {"None": "", **{name.title(): text for name, text in IMAGE_STYLES.items()}}
        self.style_menu = ctk.CTkOptionMenu(studio, values=list(self._styles), width=130)
        self.style_menu.set("None")
        self.style_menu.pack(side="left", padx=(0, 16))
        for text, command in (("Upscale 2×", lambda: self._upscale(2)), ("Upscale 4×", lambda: self._upscale(4)),
                              ("Variations", lambda: self.run_in_chat("/vary 3"))):
            ctk.CTkButton(studio, text=text, width=96, height=30, fg_color="transparent", border_width=1,
                          command=command).pack(side="left", padx=3)

        self.preview_label = ctk.CTkLabel(
            body,
            text="Generated image will appear here",
            text_color="#64748b",
        )
        self.preview_label.grid(row=3, column=0, sticky="nsew", padx=16, pady=8)

        footer = ctk.CTkFrame(body, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 16))

        ctk.CTkButton(
            footer,
            text="Open Folder",
            width=120,
            fg_color="transparent",
            border_width=1,
            command=self._open_output_folder,
        ).pack(side="left")

        self.open_image_btn = ctk.CTkButton(
            footer,
            text="Open Image",
            width=120,
            state="disabled",
            command=self._open_current_image,
        )
        self.open_image_btn.pack(side="left", padx=8)

        ctk.CTkButton(
            footer, text="Refresh gallery", width=130, fg_color="transparent",
            border_width=1, command=self._load_gallery,
        ).pack(side="right")

        # Everything generated so far. The files were always being saved;
        # there was simply no way to look back through them.
        self.gallery = ctk.CTkScrollableFrame(
            body, fg_color=COLORS["bg"], height=130,
            label_text="Earlier images", label_text_color=COLORS["muted"],
        )
        self.gallery.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 14))
        self.after(600, self._load_gallery)

    def _set_image_engine(self, label: str) -> None:
        self.jarvis._write_setting("JARVIS_IMAGE_PROVIDER", self._engines.get(label, "auto"))

    def _upscale(self, factor: int) -> None:
        """Upscale the current picture on this PC (Lanczos plus a light sharpen); nothing is uploaded."""
        source = self.current_image
        if source is None or not Path(source).exists():
            self.status_label.configure(text="Generate or open a picture first.")
            return

        def work():
            from jarvis import images

            return images.upscale(Path(source), factor)

        def done(path):
            self.current_image = path
            self._show_image_preview(path)
            self._load_gallery()
            self.status_label.configure(text=f"Upscaled {factor}× → {path.name}")

        def failed(message):
            self.status_label.configure(text=f"Upscale failed: {message}"[:90])

        def run():
            try:
                path = work()
                safe_after(self, lambda: done(path))
            except Exception as exc:
                safe_after(self, lambda m=str(exc): failed(m))

        self.status_label.configure(text=f"Upscaling {factor}×…")
        threading.Thread(target=run, daemon=True).start()

    def _configure_tags(self) -> None:
        """Define every text tag. CTkTextbox wraps a tk.Text underneath."""
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        render.configure_tags(textbox, COLORS, getattr(self, "_font_size", FONT_SIZE))
        self._style_tags(textbox)

    def _window_changed(self, event) -> None:
        """The window moved or changed size (child widgets' Configure events land here too; skip those)."""
        if event.widget is not self:
            return
        geometry = (event.x, event.y, event.width, event.height)
        if self._last_geometry is not None and geometry != self._last_geometry:
            self._settle_at = time.monotonic() + 0.4
        self._last_geometry = geometry

    def window_settled(self) -> bool:
        """False while the window is being dragged or resized (and for a moment after)."""
        return time.monotonic() >= self._settle_at

    def design_page(self):
        """The Design page, built on first use: most sessions never open it."""
        page = getattr(self, "_design", None)
        if page is None:
            from ui.designui import DesignPage

            page = self._design = DesignPage(self.content, self)
        return page

    # --- 10.0: pages ---------------------------------------------------------

    def _build_nav(self) -> None:
        from ui import prefs
        from ui.pages import PAGES, SECTIONS

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self._nav_sections: dict[str, tuple] = {}
        self.pages: dict = {}
        opened = set(prefs.get("nav_open", ["Main", "Work"]))
        for section in SECTIONS:
            header = ctk.CTkButton(
                self.nav, text="", anchor="w", height=22, fg_color="transparent",
                hover_color=COLORS["panel"], text_color=COLORS["muted"],
                font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda s=section: self._toggle_section(s),
            )
            header.pack(fill="x", pady=(6, 0))
            frame = ctk.CTkFrame(self.nav, fg_color="transparent")
            for page in PAGES:
                if page.section != section or not page.nav:
                    continue
                b = ctk.CTkButton(
                    frame, text=f"{page.icon}  {i18n.t(page.label)}", anchor="w", height=32,
                    fg_color="transparent", hover_color=COLORS["accent_dim"],
                    command=lambda k=page.key: self._show_tab(k),
                )
                b.pack(fill="x", padx=6, pady=1)
                self.nav_buttons[page.key] = b
            self._nav_sections[section] = (header, frame)
            self._set_section(section, section in opened, save=False)
        # Chat and Code are on the top bar now (13.4.2).
        self.chat_tab_btn = self.nav_buttons.get("chat")
        self.image_tab_btn = self.nav_buttons.get("image")
        self.code_tab_btn = self.nav_buttons.get("code")
        self.design_tab_btn = self.nav_buttons.get("design")

    def _set_section(self, section: str, open_: bool, save: bool = True) -> None:
        header, frame = self._nav_sections[section]
        header.configure(text=f"{'▾' if open_ else '▸'}  {i18n.t(section).upper()}")
        if open_ and not frame.winfo_ismapped():
            frame.pack(fill="x", after=header)
        elif not open_:
            frame.pack_forget()
        if save:
            self.after_idle(self._settle_nav)
            from ui import prefs

            prefs.set("nav_open", [s for s, (_, f) in self._nav_sections.items()
                                   if (f.winfo_ismapped() if s != section else open_)])

    def _settle_nav(self) -> None:
        """15.1.2 (GitHub issue #2): folding a section while the sidebar was scrolled down left the
        list scrolled past its own end: blank, or old copies of the headings ("LIFE LIFE LIFE") where
        Windows didn't repaint. The scroll area follows the list again, back at the top when it fits."""
        try:
            canvas = self.nav._parent_canvas
            self.nav.update_idletasks()
            canvas.configure(scrollregion=canvas.bbox("all"))
            if self.nav.winfo_reqheight() <= canvas.winfo_height():
                canvas.yview_moveto(0)
        except (AttributeError, tkinter.TclError):
            pass

    def _toggle_section(self, section: str) -> None:
        _, frame = self._nav_sections[section]
        self._set_section(section, not frame.winfo_ismapped())

    def page(self, key: str):
        """A 10.0 page, created the first time it is asked for."""
        page = self.pages.get(key)
        if page is not None and key == "code":
            # Advanced mode changed in Settings: draw the other Code tab.
            from ui.pages import page_class

            if type(page) is not page_class("code"):
                page.destroy()
                page = self.pages[key] = None
        if page is None:
            from ui.pages import make

            page = self.pages[key] = make(key, self.content, self)
        return page

    def _show_tab(self, tab: str) -> None:
        from ui.pages import BY_KEY

        if tab not in BY_KEY:
            tab = "chat"
        previous = getattr(self, "active_tab", "")
        self.active_tab = tab
        self.chat_frame.grid_forget()
        self.image_frame.grid_forget()
        if getattr(self, "_design", None) is not None:
            self._design.grid_forget()
        for key, page in getattr(self, "pages", {}).items():
            if key != tab:
                page.grid_forget()
                if key == previous:
                    try:
                        page.on_hide()
                    except Exception:
                        pass

        for name, button in self.nav_buttons.items():
            button.configure(
                fg_color=COLORS["accent_dim"] if name == tab else "transparent"
            )
        self._sync_top_tabs(tab)
        section = BY_KEY[tab].section
        if BY_KEY[tab].nav and not self._nav_sections[section][1].winfo_ismapped():
            self._set_section(section, True)

        if tab == "image":
            self.image_frame.grid(row=0, column=0, sticky="nsew")
        elif tab == "design":
            page = self.design_page()
            page.grid(row=0, column=0, sticky="nsew")
            page.after(30, page.redraw)
            page.after(60, page.take_keyboard)
            return
        elif tab == "chat":
            self.chat_frame.grid(row=0, column=0, sticky="nsew")
        else:
            page = self.page(tab)
            page.grid(row=0, column=0, sticky="nsew")
            page.show()

        # The Coding page's agent and the chat share one conversation; the
        # page switches the engineer persona on, the chat switches it off.
        if tab == "code" and not self.jarvis.brain.code_mode:
            self.jarvis.toggle_code_mode()
        elif tab == "chat" and self.jarvis.brain.code_mode:
            # Silently: switching tabs is not something to announce in the chat.
            self.jarvis.toggle_code_mode()
        self.refresh_code_mode()

    def open_interpreter(self) -> None:
        from ui.interpreter import InterpreterWindow

        if self._handsfree_on:
            self._set_handsfree(False)           # or the chat would hear, and answer, everything said to the interpreter
        window = getattr(self, "interpreter", None)
        if window is not None and not window.closed:
            window.lift()
            window.focus_force()
            return
        self.interpreter = InterpreterWindow(self)

    def follow_page(self, response) -> None:
        """Open the page a reply asked for ("arcade:chess"), from the chat or a tool form."""
        target = getattr(response, "open_page", "") or ""
        key, _, part = target.partition(":")
        from ui.pages import BY_KEY

        if key == "design":
            # The Design page isn't a hub: "design:present" starts the slideshow, and so on.
            try:
                self._show_tab("design")
                if part:
                    self.design_page().open_target(part)
            except Exception:
                pass
            return
        if key == "interpreter":
            self.open_interpreter()
            return
        if key not in BY_KEY:
            return
        try:
            self._show_tab(key)
            page = self.pages.get(key)
            if part and page is not None and hasattr(page, "open_target"):
                page.open_target(part)
        except Exception:
            pass

    def tool(self, name: str):
        from jarvis import catalog

        found = catalog.tools(getattr(self.jarvis, "addons", None))
        tool = found.get(name)
        if tool is None:
            tool = next((t for t in found.values() if name in t.names), None)
        return tool

    def open_tool(self, name: str, prefill: dict | None = None) -> None:
        """A command's form in its own window (Tools page, Ctrl+K, chips)."""
        from jarvis import catalog
        from ui.pages.base import ToolDialog

        tool = self.tool(name)
        if tool is None:
            return
        catalog.used(tool.name)
        if tool.chat and not any(not f.optional for f in tool.fields):
            self.prefill_chat(f"/{tool.name} ")
            return
        ToolDialog(self, tool, prefill)

    def run_tool(self, text: str, done, name: str = "") -> None:
        """Run a command for a page or a form, off the Tk thread.

        Forms do not write into the conversation: the answer is shown where
        the button was pressed. One at a time, so two forms cannot race on
        the same document or the same provider quota.
        """
        from jarvis import catalog
        from ui.pages.base import background

        if name:
            catalog.used(name)
        lock = getattr(self, "_tool_lock", None)
        if lock is None:
            lock = self._tool_lock = threading.Lock()

        def work():
            with lock:
                return self.jarvis.process(text)

        background(self, work, done)

    def run_in_chat(self, text: str) -> None:
        self._show_tab("chat")
        if self._busy:
            self.prefill_chat(text)
        else:
            self._run_text(text)

    def prefill_chat(self, text: str) -> None:
        self._show_tab("chat")
        if self._busy:
            # The box is disabled while a reply runs: insert() did nothing and
            # the placeholder was left behind as real text. Kept for later.
            self._pending_prefill = text
            return
        self.chat_input.delete(0, "end")
        self.chat_input.insert(0, text)
        self.chat_input.icursor("end")
        self.chat_input.focus_set()

    def open_design(self, path: Path) -> None:
        try:
            self.design_page().open_path(path)
            self._show_tab("design")
        except Exception:
            pass

    def open_palette(self) -> None:
        from ui.pages.tools import Palette

        existing = getattr(self, "_palette", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.destroy()
        except tkinter.TclError:
            pass
        self._palette = Palette(self)

    # --- 10.0: tool chips under the chat box ----------------------------------

    def _chips_later(self, event=None) -> None:
        if event is not None and event.keysym in {"Return", "Up", "Down", "Escape"}:
            return
        job = getattr(self, "_chips_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._chips_job = self.after(260, self._update_chips)

    def _update_chips(self) -> None:
        from jarvis import catalog
        from ui.tenui import setting_on

        self._chips_job = None
        text = self.chat_input.get()
        tools = catalog.suggest(text) if setting_on("JARVIS_CHIPS") and not self._busy else []
        for child in self.chips_row.winfo_children():
            child.destroy()
        if not tools:
            self.chips_row.grid_remove()
            return
        ctk.CTkLabel(self.chips_row, text="🧰", text_color=COLORS["muted"]).pack(side="left", padx=(2, 4))
        for tool in tools:
            ctk.CTkButton(
                self.chips_row, text=f"{tool.icon} {tool.label()}", height=24, width=0,
                font=ctk.CTkFont(size=11), fg_color=COLORS["panel"], hover_color=COLORS["accent_dim"],
                text_color=COLORS["text"], command=lambda t=tool: self._chip(t),
            ).pack(side="left", padx=2)
        self.chips_row.grid()

    def _chip(self, tool) -> None:
        text = self.chat_input.get().strip()
        self._hide_chips()
        if text.startswith("/"):
            self.prefill_chat(f"/{tool.name} ")
        else:
            self.open_tool(tool.name)

    def _hide_chips(self) -> None:
        row = getattr(self, "chips_row", None)
        if row is None:
            return
        for child in row.winfo_children():
            child.destroy()
        row.grid_remove()

    # --- modes ------------------------------------------------------------

    def _cycle_mode(self) -> None:
        """Click to step Low -> Mid -> High -> Max -> Hyperdrive -> Low."""
        nxt = modes.next_mode(self.jarvis.brain.mode.name)
        self.jarvis.brain.set_mode(nxt.name)
        self.refresh_mode()
        if nxt.name == "hyperdrive":
            self._append_message(
                "JARVIS",
                "Hyperdrive engaged. I'll reach for kimi-k3 first and wait up "
                "to 200 seconds; if it stays quiet I drop back to Max rather "
                "than leave you hanging.",
                is_user=False,
            )

    def _mode_menu(self) -> None:
        """The picker's list: every mode with a line on what it's for."""
        menu = tkinter.Menu(self, tearoff=0, bg=COLORS["panel"], fg=COLORS["text"],
                            activebackground=COLORS["accent_dim"], activeforeground=COLORS["text"],
                            font=("Segoe UI", 10), bd=0)
        current = self.jarvis.brain.mode.name
        for mode in modes.ALL:
            mark = "✓ " if mode.name == current else "    "
            menu.add_command(label=f"{mark}{mode.label}  —  {mode.blurb}",
                             command=lambda n=mode.name: self._pick_mode(n))
        # JARVIS 2.5 Lite beta: for JARVIS accounts with usage sharing on (the server checks again).
        from jarvis import beta25

        menu.add_separator()
        lite = modes.LITE25
        if beta25.allowed():
            mark = "✓ " if lite.name == current else "    "
            menu.add_command(label=f"{mark}✦ {lite.label}  —  {beta25.status_line()}",
                             command=lambda: self._pick_mode(lite.name))
        else:
            menu.add_command(label=f"    🔒 {lite.label} (beta)  —  sign in and turn on usage sharing to unlock",
                             command=self._explain_beta25)
        button = self.mode_pick
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() - 26 * (len(modes.ALL) + 1) - 16)
        finally:
            menu.grab_release()

    def _explain_beta25(self) -> None:
        from jarvis import beta25

        self._append_message("JARVIS", beta25.NOT_ALLOWED, is_user=False, record=False)

    def _pick_mode(self, name: str) -> None:
        self.jarvis.brain.set_mode(name)
        self.refresh_mode()
        if name == modes.LITE25.name:
            self._append_message(
                "JARVIS",
                "JARVIS 2.5 Lite (beta) is on: our own model. You get a few questions every 2 hours (the mode "
                "picker shows how many are left), and a question that fails isn't counted. The first answer can "
                "take a minute while it wakes up.",
                is_user=False, record=False,
            )

            def fetch_status():          # "x of 2 left" before the first question (network: off the UI thread)
                from jarvis import beta25

                beta25.refresh_status()
                try:
                    self.after(0, self.refresh_mode)
                except Exception:
                    pass

            threading.Thread(target=fetch_status, daemon=True).start()
        if name == "hyperdrive":
            self._append_message(
                "JARVIS",
                "Hyperdrive engaged. I'll reach for kimi-k3 first and wait up "
                "to 200 seconds; if it stays quiet I drop back to Max rather "
                "than leave you hanging.",
                is_user=False,
            )

    def refresh_mode(self) -> None:
        mode = self.jarvis.brain.mode
        if mode.name == modes.LITE25.name:
            from jarvis import beta25

            if not beta25.allowed():        # signed out or sharing off since it was picked (or a restored chat)
                mode = self.jarvis.brain.set_mode(modes.DEFAULT.name)
        # A monochrome theme (White: black on white) keeps the modes black too.
        colour = COLORS["accent"] if COLORS["accent"] == COLORS["text"] else mode.accent
        icon = "✦" if mode.name == modes.LITE25.name else "⚡"
        try:
            self.mode_pick.configure(text=f"{icon} {mode.label}  ▾", text_color=colour)
        except Exception:
            pass
        try:
            self.mode_btn.configure(text=f"{icon}  {mode.label}", text_color=colour)
            blurb = mode.blurb
            if mode.name == modes.LITE25.name:
                from jarvis import beta25

                blurb = beta25.status_line()
            self.mode_blurb.configure(text=blurb)
            names = [m.name for m in modes.ALL]
            active = names.index(mode.name) if mode.name in names else -1     # 2.5 Lite isn't on the scale
            for i, pip in enumerate(self._pip_widgets):
                pip.configure(fg_color=colour if i <= active else (
                    COLORS["accent_dim"] if colour == COLORS["text"] else COLORS["panel"]))
        except Exception:
            pass
        self._refresh_provider()

    def refresh_code_mode(self) -> None:
        """Keep the sidebar honest when /code is typed instead of clicked."""
        try:
            on = self.jarvis.brain.code_mode
            if self.code_tab_btn is not None:
                self.code_tab_btn.configure(
                    text=f"⌨  {i18n.t('Coding')}  ●" if on else f"⌨  {i18n.t('Coding')}",
                    fg_color=COLORS["accent_dim"] if on else (
                        COLORS["accent_dim"] if self.active_tab == "code" else "transparent"
                    ),
                )
            self.title(f"JARVIS {__version__}{'  —  code mode' if on else ''}")
        except Exception:
            pass

    # --- chat -------------------------------------------------------------

    def _append_message(
        self, sender: str, text: str, is_user: bool, record: bool = True
    ) -> None:
        """Put a message on screen. `record=False` for the window's own
        notices, so /copy still means JARVIS's last real answer."""
        if self._streaming:
            # A reminder, a price alert or a scheduled task while an answer is
            # still arriving. Written now, it sat inside the streamed part and
            # was wiped when the answer was finalised; it is shown just after.
            self._held_messages.append((sender, text, is_user, record))
            return
        if not is_user and record:
            self._last_reply = text
        self.chat_log.configure(state="normal")
        tag = "user" if is_user else "jarvis"
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        if self.chat_style() == "claude":
            self._append_modern(textbox, text, is_user)
            self.chat_log.configure(state="disabled")
            self.chat_log.see("end")
            return
        if is_user:
            avatar = self._avatar_image()
            if avatar is not None:
                textbox.image_create("end", image=avatar, padx=4)
            if sender == "You":
                sender = self._user_name()
        textbox.insert("end", f"{sender}:\n", tag)
        start = textbox.index("end-1c")
        if is_user:
            # What you typed is shown exactly as you typed it — markdown in a
            # question is usually punctuation, not formatting.
            textbox.insert("end", f"{text}\n\n")
        else:
            render.insert(textbox, text, COLORS, on_code=self._code_buttons)
            textbox.insert("end", "\n")
        # 10.0: the chat style (bubbles, compact, terminal) is a tag over the body.
        textbox.tag_add("ubody" if is_user else "jbody", start, "end-1c")
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")

    # --- 14.3: the Modern look -----------------------------------------------

    def _append_modern(self, textbox, text: str, is_user: bool) -> None:
        """Your words in a rounded bubble on the right; JARVIS's as clean text."""
        if textbox.index("end-1c") != "1.0" and textbox.get("end-2c", "end-1c") != "\n":
            textbox.insert("end", "\n")
        if is_user:
            line = textbox.index("end-1c")
            textbox.window_create("end", window=self._bubble(textbox, text), align="top")
            textbox.insert("end", "\n")
            textbox.tag_add("ububble", line, "end-1c")
            # The words are kept in the text too, hidden, so Find, Export and
            # copying the whole chat still see what you typed.
            textbox.insert("end", f"{text}\n", ("uhidden", "ubody"))
            return
        start = textbox.index("end-1c")
        render.insert(textbox, text, COLORS, on_code=self._code_buttons)
        textbox.insert("end", "\n")
        textbox.tag_add("jbody", start, "end-1c")
        self._fade_in(textbox, start, "end-1c")

    def _bubble(self, textbox, text: str):
        """A rounded bubble for one of your messages."""
        from ui.orb import _mix

        background = str(textbox.cget("bg"))
        width = textbox.winfo_width() if textbox.winfo_width() > 50 else 900
        column = width - 2 * self.chat_margin(textbox)
        size = getattr(self, "_font_size", FONT_SIZE)
        fill = _mix(background, COLORS["text"], 0.09)
        bubble = ctk.CTkLabel(textbox, text=text, wraplength=int(max(220, min(560, column * 0.78))),
                              justify="left", anchor="w", fg_color=fill, bg_color=background,
                              text_color=_mix(fill, COLORS["text"], 0.15), corner_radius=18,
                              font=ctk.CTkFont(size=size), padx=14, pady=9)

        def scroll(event):
            textbox.yview_scroll(int(-event.delta / 120), "units")
            return "break"

        def copy(_event=None):
            self.clipboard_clear()
            self.clipboard_append(text)
            self._quick("Copied your message")

        bubble.bind("<MouseWheel>", scroll)
        bubble.bind("<Button-3>", copy)
        # The text fades in from the bubble's colour, like the replies do.
        steps = 6
        for i in range(1, steps + 1):
            self.after(i * 30, lambda k=i / steps: bubble.winfo_exists()
                       and bubble.configure(text_color=_mix(fill, COLORS["text"], k)))
        return bubble

    def _fade_in(self, textbox, start: str, end: str) -> None:
        """New text arrives from the background colour instead of popping in."""
        from ui.orb import _mix

        self._fade_count = getattr(self, "_fade_count", 0) + 1
        tag = f"fade{self._fade_count}"
        background = str(textbox.cget("bg"))
        try:
            textbox.tag_add(tag, start, end)
            textbox.tag_raise(tag)
        except tkinter.TclError:
            return
        steps = 7

        def step(i: int) -> None:
            try:
                if i > steps:
                    textbox.tag_delete(tag)
                    return
                textbox.tag_config(tag, foreground=_mix(background, COLORS["text"], i / steps))
                self.after(26, lambda: step(i + 1))
            except tkinter.TclError:
                pass

        step(1)

    # Three dots that pulse while JARVIS thinks, until the first words arrive.
    _TYPING = ("●  ○  ○", "○  ●  ○", "○  ○  ●", "○  ●  ○")

    def _show_typing(self, textbox) -> None:
        textbox.insert("end", self._TYPING[0], "typing")
        self._typing_frame = 0
        self.after(260, lambda: self._typing_tick(textbox))

    def _typing_tick(self, textbox) -> None:
        try:
            ranges = textbox.tag_ranges("typing")
            if not ranges:
                return
            self._typing_frame = (getattr(self, "_typing_frame", 0) + 1) % len(self._TYPING)
            state = str(textbox.cget("state"))
            textbox.configure(state="normal")
            textbox.delete(ranges[0], ranges[1])
            textbox.insert(ranges[0], self._TYPING[self._typing_frame], "typing")
            textbox.configure(state=state)
            self.after(260, lambda: self._typing_tick(textbox))
        except tkinter.TclError:
            pass

    def _clear_typing(self, textbox) -> None:
        ranges = textbox.tag_ranges("typing")
        if ranges:
            try:
                textbox.delete(ranges[0], ranges[-1])
            except tkinter.TclError:
                pass

    def _code_buttons(self, textbox, code: str, language: str, label: str) -> None:
        """Copy and Save under every code block."""
        background = str(textbox.cget("bg"))
        bar = tkinter.Frame(textbox, bg=background)

        def pill(text, command):
            return ctk.CTkButton(bar, text=text, command=command, height=24, width=0, corner_radius=999,
                                 font=ctk.CTkFont(size=11), fg_color=COLORS["accent_dim"],
                                 hover_color=COLORS["accent"], text_color=COLORS["text"], bg_color=background)

        def copy() -> None:
            self.clipboard_clear()
            self.clipboard_append(code)
            copy_btn.configure(text="Copied ✓")
            self.after(1500, lambda: copy_btn.winfo_exists() and copy_btn.configure(text="Copy"))

        def save() -> None:
            from tkinter import filedialog

            suffix = {"python": ".py", "py": ".py", "javascript": ".js", "js": ".js", "ts": ".ts",
                      "typescript": ".ts", "html": ".html", "css": ".css", "json": ".json",
                      "bash": ".sh", "sh": ".sh", "powershell": ".ps1", "ps1": ".ps1", "sql": ".sql",
                      "java": ".java", "c": ".c", "cpp": ".cpp", "cs": ".cs", "go": ".go",
                      "rust": ".rs", "yaml": ".yml", "markdown": ".md"}.get(language, ".txt")
            initial = Path(label).name if "." in Path(label).name else f"snippet{suffix}"
            chosen = filedialog.asksaveasfilename(parent=self, initialfile=initial,
                                                  defaultextension=Path(initial).suffix or suffix)
            if chosen:
                Path(chosen).write_text(code + "\n", encoding="utf-8")
                self._quick(f"Saved {Path(chosen).name}")

        copy_btn = pill("Copy", copy)
        copy_btn.pack(side="left", padx=(0, 6))
        pill("Save…", save).pack(side="left")
        modern = self.chat_style() == "claude"
        textbox.window_create("end", window=bar, padx=4 if modern else 18, pady=4)
        textbox.insert("end", "\n")

    def _report_env_migration(self) -> None:
        """Say so when the update brought an older settings file forward."""
        from jarvis import config

        changes = getattr(config, "last_env_changes", None)
        if not changes:
            return
        body = "\n".join(f"  • {c}" for c in changes)
        self._append_message(
            "JARVIS",
            "Your settings file was from an older version, so I updated it:\n"
            + body
            + "\n\nAdd at least two API keys to it — the free ones are "
              "listed in the file with links.",
            is_user=False,
        )

    def report_bug(self, what: str = "") -> None:
        """Write up a problem for GitHub; the person checks it and sends it there."""
        existing = getattr(self, "_report_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        from ui.reportui import ReportWindow

        self._report_window = ReportWindow(self, COLORS, self.jarvis.brain.mode.label, what)

    def _open_settings(self) -> None:
        """Manage provider keys without leaving the app."""
        existing = getattr(self, "_settings_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        from ui.settings import SettingsWindow

        self._settings_window = SettingsWindow(self, COLORS)

    def _setup_text(self) -> str:
        from jarvis import providers

        keyed = [p.label for p in providers.chat_chain()]
        if keyed:
            have = f"You have {len(keyed)} key(s): {', '.join(keyed)}."
            advice = ("That's enough to work. A second or third free key keeps "
                      "JARVIS answering when one is rate limited."
                      if len(keyed) >= 2 else
                      "Add one more free key — with a single provider, one rate "
                      "limit stops everything.")
        else:
            have = "No keys yet, so chat won't answer — but images already work."
            advice = "Two free keys, about two minutes each, no card:"
        return (
            "Welcome to JARVIS.\n\n"
            f"{have} {advice}\n\n"
            "Fastest to get:\n"
            "  • Groq — console.groq.com/keys (sign in with Google)\n"
            "  • Gemini — aistudio.google.com/apikey (also lets JARVIS see images)\n"
            "Paste them into Settings (Ctrl+,). Each has a Test button.\n\n"
            "Worth knowing:\n"
            "  • The mode button picks how hard it thinks — Low is fastest\n"
            "  • /help lists every command, /keys the shortcuts\n"
            "  • Anything that touches your files asks first\n"
            "  • Optional: a free JARVIS account syncs your chats and keys to your other devices, "
            "encrypted on this PC first (Settings → JARVIS account). JARVIS works fully without one.\n\n"
            "/setup shows this again."
        )

    def _first_run(self) -> None:
        """One message on first launch. Not a wizard — a wizard is a thing
        people click through without reading."""
        from jarvis import providers
        from jarvis.config import get_data_dir

        marker = get_data_dir() / ".welcomed"
        if marker.exists():
            return
        self._append_message("JARVIS", self._setup_text(), is_user=False, record=False)
        try:
            marker.write_text(__version__, encoding="utf-8")
        except OSError:
            pass
        if not providers.chat_chain():
            # With no keys at all, the next thing they need is the key form.
            self.after(900, self._open_settings)

    def _restore_history(self) -> None:
        """Bring back the last conversation, and put it back on screen.

        Restoring it silently was worse than not restoring it: the window
        looked empty while JARVIS quietly remembered everything, so a reply
        referring to "the file we discussed" came out of nowhere.
        """
        try:
            note = self.jarvis.restore_history()
        except Exception:
            return
        if not note:
            return

        self._append_message("JARVIS", f"— {note} —", is_user=False, record=False)
        for message in self.jarvis.brain.history:
            is_user = message.get("role") == "user"
            self._append_message(
                "You" if is_user else "JARVIS",
                message.get("content") or "",
                is_user=is_user,
            )
        self._append_message(
            "JARVIS", "— end of restored conversation —", is_user=False, record=False
        )
        self.refresh_mode()
        self.refresh_code_mode()

    def retranslate(self) -> None:
        """Relabel what can be relabelled without rebuilding the window.

        Buttons and static labels are re-read from the translation table.
        Text already in the chat log is left alone — it is a transcript of
        what was said, and rewriting history would be worse than a mixed
        window for one session.
        """
        from ui.pages import PAGES

        pairs = tuple((self.nav_buttons[p.key], f"{p.icon}  ", p.label) for p in PAGES
                      if p.key in self.nav_buttons) + (
            (self.settings_btn, "⚙  ", "Settings"),
            (self.update_btn, "⟳  ", "Check for Updates"),
            (self.report_btn, "🐞  ", "Report a bug"),
            (self.send_btn, "", "Send"),
            (self.stop_btn, "", "Stop"),
        )
        for widget, prefix, text in pairs:
            try:
                widget.configure(text=prefix + i18n.t(text))
            except Exception:
                continue
        try:
            self.status_label.configure(text=i18n.t("Ready"))
            if not getattr(self, "_cowork_on", False):
                self.chat_input.configure(
                    placeholder_text=i18n.t(
                        "Ask JARVIS anything... (/image prompt to generate)"
                    )
                )
            # The sliding switches redraw their labels in the new language.
            self.top_tabs.tips = {"chat": i18n.t("Chat"), "code": i18n.t("Code")}
            self.cowork_switch.options = [("ask", i18n.t("Ask")), ("cowork", "Cowork")]
            self.cowork_switch.draw()
        except Exception:
            pass
        self.refresh_mode()

    # --- dropped files, scheduled tasks -----------------------------------

    def _enable_drag_and_drop(self) -> None:
        """Let a file be dropped onto the window.

        tkinterdnd2 is optional: if it is not installed the Attach button
        still works, so this degrades to one extra click rather than to a
        missing feature.
        """
        try:
            from tkinterdnd2 import DND_FILES, TkinterDnD

            # _require registers tkdnd's library path with this interpreter.
            # Calling `package require tkdnd` first fails, because Tcl has not
            # been told where to find it yet.
            self.TkdndVersion = TkinterDnD._require(self)

            # CTkTextbox is a frame wrapping a tk.Text; the drop has to be
            # registered on the real widget, and the methods come from the
            # tkdnd extension rather than from the class.
            target = getattr(self.chat_log, "_textbox", self.chat_log)
            target.tk.call("tkdnd::drop_target", "register", target._w, DND_FILES)
            target.bind("<<Drop>>", self._on_drop)
            self._dnd = True
        except Exception as exc:
            # Optional: the Attach button covers the same ground.
            self._dnd = False
            self._dnd_error = str(exc)

    def _on_drop(self, event) -> None:
        # Tk hands over a brace-quoted list when a path contains spaces.
        raw = str(getattr(event, "data", "") or "")
        paths = re.findall(r"\{([^}]*)\}|(\S+)", raw)
        files = [a or b for a, b in paths if (a or b)]
        for path in files[:4]:
            self._attach(Path(path))

    def _attach(self, path: Path) -> None:
        """Open a dropped or chosen file with whichever command suits it."""
        if not path.exists():
            self._append_message("JARVIS", f"{path} no longer exists.",
                                 is_user=False, record=False)
            return
        if path.is_dir():
            self._run_text(f"/project {path}")
            return

        suffix = path.suffix.lower()
        if self.active_tab == "design" and self.design_page().drop_file(path):
            return
        if suffix == ".jdesign":
            self.design_page().open_path(path)
            self._show_tab("design")
            return
        if suffix in {".pdf", ".docx", ".txt", ".md"}:
            self._run_text(f"/doc {path}")
        elif suffix in {".csv", ".tsv", ".xlsx", ".xlsm"}:
            self._run_text(f"/data {path}")
        elif suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"} and self.active_tab == "chat":
            # 14.1: a picture sent to the chat is analysed there.
            self.current_image = path
            self.jarvis.current_image = path
            self._run_text(f"/analyze {path}")
        elif suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
            self.current_image = path
            self.jarvis.current_image = path
            self._show_image_preview(path)
            self._show_tab("image")
            self._quick(f"Opened {path.name}")
        else:
            self._run_text(f"/show {path}")

    def _choose_file(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askopenfilename(title="Send a file or picture to JARVIS", parent=self, filetypes=[
            ("Pictures and files", "*.png *.jpg *.jpeg *.webp *.gif *.bmp *.pdf *.docx *.txt *.md *.csv *.xlsx"),
            ("All files", "*.*")])
        if chosen:
            self._attach(Path(chosen))

    def _run_scheduled(self, task) -> None:
        """A scheduled task came due. Runs on the scheduler thread."""
        def work():
            try:
                response = self.jarvis.process(task.command)
                text = response.text
            except Exception as exc:
                text = f"Scheduled task '{task.name}' failed: {exc}"
            safe_after(self, lambda: self._append_message(
                "JARVIS", f"[{task.name}] {text}", is_user=False, record=False
            ))

        threading.Thread(target=work, daemon=True).start()

    # --- push to talk -----------------------------------------------------

    def _ptt_down(self, _event=None) -> None:
        if self._recording or self._busy or self._locked:
            return
        if not self.jarvis.voice.start_push_to_talk():
            self._quick("No microphone is available.")
            return
        self._recording = True
        self.status_label.configure(text="Recording — release to send")
        try:
            self.mic_btn.configure(fg_color=COLORS["error"])
        except Exception:
            pass

    def _ptt_up(self, _event=None) -> None:
        if not self._recording:
            return
        self._recording = False
        try:
            self.mic_btn.configure(fg_color=COLORS["accent_dim"])
        except Exception:
            pass
        self.status_label.configure(text="Transcribing…")

        def work():
            try:
                heard = self.jarvis.voice.stop_push_to_talk()
            except Exception as exc:
                heard, error = None, str(exc)
            else:
                error = ""

            def done():
                self.status_label.configure(text="Ready")
                if error:
                    self._quick(f"Microphone error: {error}")
                elif not heard:
                    self._quick("Nothing was picked up — hold the key while speaking.")
                else:
                    self.chat_input.delete(0, "end")
                    self.chat_input.insert(0, heard)
                    self._send_chat()

            safe_after(self, done)

        threading.Thread(target=work, daemon=True).start()

    # --- security prompts -------------------------------------------------

    def _ask_permission(self, request) -> bool:
        """Put a permission request to the user. Called from a worker thread.

        The worker blocks here until the dialog is answered, which is the
        point: the action must not start while the question is open. A window
        that has gone away, or an unanswered prompt, both mean no.
        """
        answer = {"allowed": False}
        done = threading.Event()

        if threading.current_thread() is threading.main_thread():
            # Asked from the window's own thread (▶ Run on the Coding page,
            # saving an automation): queueing the dialog and then waiting would
            # block the very thread that has to show it, freezing JARVIS for
            # two minutes before "Not run.". wait_window keeps events flowing.
            try:
                dialog = PermissionDialog(self, request)
                dialog.wait_window()
                return bool(dialog.allowed)
            except Exception:
                return False

        def show():
            try:
                dialog = PermissionDialog(self, request)
                dialog.wait_window()
                answer["allowed"] = dialog.allowed
            except Exception:
                answer["allowed"] = False
            finally:
                done.set()

        try:
            self.after(0, show)
        except (RuntimeError, tkinter.TclError):
            return False

        if not done.wait(timeout=security.ASK_TIMEOUT):
            return False
        return answer["allowed"]

    # --- keyboard and UI-only commands ------------------------------------

    SHORTCUTS: tuple[tuple[str, str], ...] = (
        ("Enter", "Send the message"),
        ("Ctrl+F", "Find text in the conversation"),
        ("Ctrl+L", "Jump to the message box"),
        ("Ctrl+K", "Go to any page or tool — type a few letters"),
        ("Ctrl+Shift+K", "Clear the conversation"),
        ("Ctrl+M", "Next thinking mode"),
        ("Ctrl+D", "Toggle code mode"),
        ("Ctrl+E", "Export the conversation to Markdown"),
        ("Ctrl+Shift+C", "Copy JARVIS's last reply"),
        ("Ctrl+,", "Open settings"),
        ("Escape", "Stop the request in flight"),
        ("Hold F9", "Push to talk — speak, then release"),
        ("Ctrl+O", "Attach a file"),
        ("Ctrl+B", "Show or hide the conversation list"),
        ("Up", "In an empty box: bring back your last message"),
        ("Ctrl+= / Ctrl+-", "Bigger / smaller text (Ctrl+0 resets)"),
        ("Ctrl+Shift+M", "Mini mode — small, always on top"),
        ("Ctrl+Shift+L", "Lock JARVIS (needs a PIN: /lock set)"),
        ("Ctrl+Alt+Space", "Quick question from anywhere"),
        ("Ctrl+Alt+J", "Bring JARVIS to the front, from anywhere"),
        ("Hold Ctrl+Alt+D", "Dictate into any app — speak, release, it types"),
    )

    def _bind_shortcuts(self) -> None:
        """Bind every window shortcut, with the user's own keys (10.0).

        Called again by the shortcut editor, so the old keys are unbound first.
        """
        for sequence in getattr(self, "_bound_shortcuts", []):
            try:
                self.unbind_all(sequence)
            except tkinter.TclError:
                pass
        self._bound_shortcuts = []
        # Push-to-talk is a press/release pair rather than a toggle, so it
        # cannot be expressed in the table.
        try:
            self.bind_all("<KeyPress-F9>", self._ptt_down)
            self.bind_all("<KeyRelease-F9>", self._ptt_up)
        except tkinter.TclError:
            pass

        table = [(aid, seq, handler) for aid, seq, _text, handler in self.shortcut_bindings()]
        table.append(("bigger2", "<Control-plus>", lambda e: self._zoom(1)))
        by_seq = {seq: (aid, handler) for aid, seq, handler in table}

        def letter(seq: str):
            m = re.fullmatch(r"<((?:\w+-)*)([A-Za-z])>", seq)
            return (m.group(1), m.group(2)) if m else None

        def run(event, seq: str):
            # Tk tells a letter's case by its keysym, so with Caps Lock on a
            # plain Ctrl+K arrived as "K" and cleared the conversation. Both
            # cases come here, and the Shift key itself decides.
            parts = letter(seq)
            if parts:
                mods, key = parts
                seq = f"<{mods}{key.upper() if event.state & 0x1 else key.lower()}>"
            found = by_seq.get(seq)
            if found is None:
                return None              # not ours: Ctrl+C still copies in a box
            aid, handler = found
            if aid == "stop":
                # Escape closes the palette, a tool window or a prompt; only in
                # the main window does it also abandon the answer in flight.
                try:
                    if event.widget.winfo_toplevel() is not self:
                        return None
                except (AttributeError, tkinter.TclError):
                    return None
            # "break" stops Tk also inserting the character into the entry.
            # Locked means locked: Ctrl+Shift+C would otherwise copy the
            # last answer out from behind the PIN screen.
            if not self._locked:
                handler(event)
            return "break"

        sequences = set(by_seq)
        for seq in list(sequences):
            parts = letter(seq)
            if parts:
                sequences |= {f"<{parts[0]}{parts[1].lower()}>", f"<{parts[0]}{parts[1].upper()}>"}
        for sequence in sequences:
            try:
                self.bind_all(sequence, lambda e, s=sequence: run(e, s))
                self._bound_shortcuts.append(sequence)
            except tkinter.TclError:
                pass

    def shortcut_lines(self) -> list[tuple[str, str]]:
        fixed = [("Enter", "Send the message"), ("Hold F9", "Push to talk — speak, then release"),
                 ("Up", "In an empty box: bring back your last message"),
                 ("Ctrl+Alt+Space", "Quick question from anywhere"),
                 ("Ctrl+Alt+J", "Bring JARVIS to the front, from anywhere"),
                 ("Hold Ctrl+Alt+D", "Dictate into any app — speak, release, it types")]
        return [(seq_label(seq), text) for _aid, seq, text, _h in self.shortcut_bindings()] + fixed

    def _run_text(self, text: str) -> None:
        """Fire a command as though it had been typed."""
        if self._busy:
            return
        self.chat_input.delete(0, "end")
        self.chat_input.insert(0, text)
        self._send_chat()

    # Commands the UI answers itself, because they act on the window rather
    # than on the conversation. Checked before anything is sent anywhere.
    def _ui_command(self, text: str) -> str | None:
        if not text.startswith("/"):
            return None
        name, _, args = text[1:].strip().partition(" ")
        name = name.lower()
        if name == "find":
            return self._find_in_chat(args)
        if name == "copy":
            return self._copy_last(args)
        if name == "setup":
            return self._setup_text()
        if name == "edit":
            return self._edit_last()
        if name == "password":
            return self._make_password(args)
        if name == "lock":
            return self._lock_command(args)
        if name == "memory":
            self._open_memory_manager()
            return "Opened the memory manager."
        if name == "mini":
            self._toggle_mini()
            return "Mini mode " + ("on — Ctrl+Shift+M to leave." if self._mini else "off.")
        if name == "zoom":
            step = {"in": 1, "+": 1, "out": -1, "-": -1}.get(args.strip().lower(), 0)
            self._zoom(step)
            return f"Text size {self._font_size}."
        if name == "ocr" and not args.strip():
            self.after(50, self._ocr_region)
            return "Drag a box around the text you want. Escape cancels."
        if name in {"design", "tasarla"} and not args.strip():
            self._show_tab("design")
            return ("The Design page: start from ＋ New, ▦ Templates or AI → “Describe it”. "
                    "Or here: /design a poster for… · /logo … · /orgchart … · /slides …")
        if name in {"keys", "shortcuts"} and args.strip().lower() not in {"edit", "change"}:
            return "Keyboard shortcuts:\n" + "\n".join(
                f"  {key:<16} {what}" for key, what in self.shortcut_lines()
            ) + "\n\n/shortcuts edit — change any of them."
        reply = self._eight_ui_command(name, args)
        if reply is None:
            reply = self._ten_ui_command(name, args)
        return reply

    def _prompt_find(self) -> None:
        self.chat_input.delete(0, "end")
        self.chat_input.insert(0, "/find ")
        self.chat_input.icursor("end")
        self.chat_input.focus_set()

    def _find_in_chat(self, needle: str) -> str:
        """Highlight every occurrence and scroll to the first."""
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        textbox.tag_remove("found", "1.0", "end")

        needle = needle.strip()
        if not needle:
            self._find_needle = ""
            return "Usage: /find <text>   (Ctrl+F does the same)"

        textbox.tag_config("found", background=COLORS["accent"], foreground=COLORS["bg"])
        index = "1.0"
        hits = 0
        first = None
        while True:
            index = textbox.search(needle, index, nocase=True, stopindex="end")
            if not index:
                break
            end = f"{index}+{len(needle)}c"
            textbox.tag_add("found", index, end)
            first = first or index
            index = end
            hits += 1

        self._find_needle = needle
        if not hits:
            return f"'{needle}' doesn't appear in this conversation."
        if first:
            self.chat_log.see(first)
        return (
            f"{hits} match{'es' if hits != 1 else ''} for '{needle}', highlighted. "
            "/find with nothing clears it."
        )

    def _copy_last(self, args: str) -> str:
        """Copy JARVIS's last reply, or just the code in it."""
        if not self._last_reply:
            return "I haven't said anything to copy yet."

        text = self._last_reply
        what = "last reply"
        if args.strip().lower() in {"code", "block"}:
            # Same fence rules as the chat renderer, and a reply cut off by the
            # token limit (no closing ```) still counts: its code is the last block.
            blocks, cut_off = render.code_blocks(text)
            if not blocks:
                return "There's no code block in my last reply."
            text = blocks[-1]
            what = "last code block (it looks cut off)" if cut_off else "last code block"

        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except tkinter.TclError as exc:
            return f"Couldn't reach the clipboard: {exc}"
        lines = len(text.splitlines())
        return f"Copied the {what} — {lines} line{'s' if lines != 1 else ''}, {len(text):,} characters."

    def _provider_text(self) -> str:
        from jarvis import providers

        if self.jarvis.brain.mode.name == modes.LITE25.name:
            # 2.5 Lite answers through the JARVIS account server, not the provider chain.
            from jarvis import beta25

            return f"Brain: JARVIS 2.5 Lite (beta) · our own model\n{beta25.status_line()}"
        configured = [p.label for p in providers.chat_chain()]
        if not configured:
            return "No AI provider — add a free key (see README)"
        active = self.jarvis.brain.active_label()
        if active.startswith("not connected"):      # "not connected · Mid" before the first answer
            active = "ready" + active[len("not connected"):]
        head = f"Brain: {active}"

        # One glance at every provider. A key that stopped working, or a
        # provider being throttled, used to be invisible until an answer
        # came back slower or from somewhere unexpected.
        symbol = {"ok": "●", "ready": "○", "cooling": "◐", "dead": "✕"}
        health = "  ".join(
            f"{symbol[state]} {label.split()[0]}"
            for label, state in self.jarvis.brain.health()
        )
        return f"{head}\n{health}"

    def _show_progress(self, text: str) -> None:
        """What the chain is doing right now, while a request is running."""
        if self._busy:
            try:
                self.status_label.configure(text=text)
            except Exception:
                pass

    def _insert_images(self, paths) -> None:
        """Put generated images into the conversation itself.

        They used to appear only in the Image tab, so a chat that produced
        images read as a list of file paths.
        """
        try:
            from PIL import ImageTk
        except ImportError:
            return
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        self.chat_log.configure(state="normal")
        for path in paths:
            try:
                with Image.open(path) as raw:
                    thumb = raw.copy()
                thumb.thumbnail((320, 320))
                photo = ImageTk.PhotoImage(thumb)
            except Exception:
                continue
            # Tk forgets an image nothing references, leaving a blank gap.
            self._inline_images.append(photo)
            textbox.image_create("end", image=photo, padx=4, pady=4)
        textbox.insert("end", "\n\n")
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")

    def _refresh_provider(self) -> None:
        try:
            self.provider_label.configure(text=self._provider_text())
        except Exception:
            pass

    def summon(self) -> None:
        """Raise and focus the window — called by the global-hotkey addon."""
        try:
            tray_icon = getattr(self, "_tray", None)
            if tray_icon is not None:
                tray_icon.hide_icon()      # back from the tray
            self.deiconify()
            self.lift()
            self.focus_force()
            # Topmost briefly, or Windows may refuse focus to a background app.
            self.attributes("-topmost", True)
            self.after(300, lambda: self.attributes("-topmost", False))
            self.chat_input.focus_set()
        except Exception:
            pass

    def _set_busy(self, busy: bool, status: str = "Ready") -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for widget in (self.send_btn, self.mic_btn, self.generate_btn, self.chat_input):
            widget.configure(state=state)
        self.status_label.configure(text=status)
        try:
            self.stop_btn.grid() if busy else self.stop_btn.grid_remove()
        except Exception:
            pass
        pending = getattr(self, "_pending_prefill", None)
        if not busy and pending:
            self._pending_prefill = None
            self.prefill_chat(pending)

    def _run_worker(self, work, status: str) -> None:
        """Run `work()` off-thread, marshalling results back to the Tk loop."""
        self._request_id += 1
        self._request_started = time.monotonic()
        self._set_busy(True, status)
        try:
            self.stop_btn.grid()
        except Exception:
            pass
        threading.Thread(target=work, daemon=True).start()

    def _current(self, token: int) -> bool:
        """False once Stop was pressed, so a late reply is discarded.

        The HTTP call itself cannot be torn down mid-flight, but the user does
        not need to care about that — what they need is the window back.
        """
        return token == self._request_id

    def _stop(self) -> None:
        """Abandon whatever is in flight and give the window back."""
        if not self._busy:
            # Nothing in flight: Escape stops JARVIS talking instead.
            try:
                self.jarvis.voice.stop()
            except Exception:
                pass
            return
        self._request_id += 1          # invalidates any reply still coming
        if self._streaming:
            # Close off the half-written message rather than leaving the next
            # one to run straight into it.
            self._streaming = False
            self.chat_log.configure(state="normal")
            self._clear_typing(getattr(self.chat_log, "_textbox", self.chat_log))
            getattr(self.chat_log, "_textbox", self.chat_log).insert("end", "\n\n")
            self.chat_log.configure(state="disabled")
        self._set_busy(False, "Stopped")
        self._append_message(
            "JARVIS",
            "Stopped. Whatever came back after that is discarded — ask again, "
            "or try a faster mode.",
            is_user=False,
        )
        self._show_held()

    # --- streaming --------------------------------------------------------

    def _begin_stream(self) -> None:
        """Open an empty JARVIS message that chunks will be written into."""
        self.chat_log.configure(state="normal")
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        if self.chat_style() == "claude":
            if textbox.index("end-1c") != "1.0" and textbox.get("end-2c", "end-1c") != "\n":
                textbox.insert("end", "\n")
        else:
            textbox.insert("end", "JARVIS:\n", "jarvis")
        # A mark rather than an index: the text before it can change length
        # (an error appended, the log trimmed) and a mark moves with it.
        textbox.mark_set("stream_start", "end-1c")
        textbox.mark_gravity("stream_start", "left")
        self._streaming = True
        # 14.3: dots that pulse until the first words arrive.
        self._show_typing(textbox)
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")

    def _append_stream(self, piece: str) -> None:
        if not self._streaming:
            return
        self.chat_log.configure(state="normal")
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        self._clear_typing(textbox)
        start = textbox.index("end-1c")
        textbox.insert("end", piece)
        if self.chat_style() == "claude":
            textbox.tag_add("jbody", start, "end-1c")
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")

    def _reset_stream(self) -> None:
        """Throw away a partial answer, because another provider is taking over."""
        if not self._streaming:
            return
        self.chat_log.configure(state="normal")
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        try:
            textbox.delete("stream_start", "end-1c")
        except tkinter.TclError:
            pass
        self.chat_log.configure(state="disabled")

    def _end_stream(self, text: str) -> None:
        """Finish the streamed message, or write it whole if nothing streamed."""
        streamed = self._streaming
        self._streaming = False
        if not streamed:
            self._append_message("JARVIS", text, is_user=False)
            return

        self.chat_log.configure(state="normal")
        textbox = getattr(self.chat_log, "_textbox", self.chat_log)
        # What arrived in pieces and what Brain finally returned can differ:
        # code mode trims a leading pleasantry off the finished text. Replace
        # the streamed body with the real one so the two never disagree.
        try:
            textbox.delete("stream_start", "end-1c")
        except tkinter.TclError:
            pass
        # Rendered, not inserted raw. 4.0 said streamed replies were
        # formatted; only restored history ever was, because this line wrote
        # the finished text as plain characters over the streamed body.
        render.insert(textbox, text, COLORS, on_code=self._code_buttons)
        textbox.insert("end", "\n")
        try:
            textbox.tag_add("jbody", "stream_start", "end-1c")
        except tkinter.TclError:
            pass
        self.chat_log.configure(state="disabled")
        self.chat_log.see("end")
        self._last_reply = text
        self._show_held()

    def _show_held(self) -> None:
        """Messages that arrived while an answer was streaming, now it has ended."""
        held, self._held_messages = self._held_messages, []
        for sender, text, is_user, record in held:
            self._append_message(sender, text, is_user, record)

    def _send_chat(self) -> None:
        if self._busy or self._locked:
            return
        text = self.chat_input.get().strip()
        if not text:
            return
        self.chat_input.delete(0, "end")
        self._hide_chips()
        # 13.4.2: with Cowork switched on, what you send is a job, not a question.
        # A typed /command still runs as one.
        if getattr(self, "_cowork_on", False) and not text.startswith("/"):
            self._append_message("You", self.jarvis.mask(text), is_user=True)
            self._last_input = text
            self.start_cowork(text)
            return
        # 8.0: a password to check, a 2FA secret, an app password: asked for
        # in a hidden box and handed straight to the function, never kept in
        # the chat, the history or a prompt.
        routed_secret = intents.route(text) if not text.startswith("/") else None
        if routed_secret and routed_secret[0] in {"/passcheck", "/pwned"}:
            text = routed_secret[0]
        secret = self.jarvis.secret_request(text)
        self._append_message("You", self.jarvis.mask(text), is_user=True, record=secret is None)
        if secret is not None:
            self._last_input = ""
            self._secret_flow(*secret)
            return

        # /find, /copy and /keys act on this window, so they are answered
        # here rather than sent to a provider.
        # A traceback is many lines and the message box holds one, so a bare
        # /trace reads it off the clipboard. Done here, on the Tk thread,
        # because the clipboard is not safe to touch from a worker.
        self._last_input = text
        self._clear_suggestions()
        # Plain words for things only the window can do ("copy text from the
        # screen", "generate a password", "lock") become their command.
        routed = intents.route(text) if not text.startswith("/") else None
        if routed and routed[0].split()[0] in {"/ocr", "/password", "/lock", "/snip", "/handsfree", "/tour"}:
            text = routed[0]
        # /clip works on whatever is on the clipboard; only the window can read it.
        if text.lower().startswith("/clip"):
            try:
                clipped = self.clipboard_get()
            except tkinter.TclError:
                clipped = ""
            text = f"{text}\n{clipped}"
        if text.strip().lower() == "/trace":
            try:
                pasted = self.clipboard_get()
            except tkinter.TclError:
                pasted = ""
            if pasted.strip():
                text = "/trace " + pasted

        local = self._ui_command(text)
        if local is not None:
            self._append_message("JARVIS", local, is_user=False, record=False)
            return

        token = self._request_id + 1
        self._begin_stream()

        def on_chunk(piece):
            # Checked on the worker thread so the stream stops as soon as
            # Stop is pressed, rather than after the model finishes.
            if not self._current(token):
                raise Cancelled()
            if piece is None:
                safe_after(self, self._reset_stream)
            else:
                safe_after(self, lambda p=piece: self._append_stream(p))

        def work():
            try:
                response = self.jarvis.process(
                    text,
                    should_commit=lambda: self._current(token),
                    on_chunk=on_chunk,
                )
                safe_after(self, lambda: self._current(token) and self._handle_response(response))
            except Cancelled:
                pass  # Stop already tidied the window up.
            except Exception as exc:
                message = f"Error: {exc}"
                traceback.print_exc()
                safe_after(self, lambda: self._current(token) and self._handle_error(message))

        self._run_worker(work, "Thinking...")

    def _handle_response(self, response: JarvisResponse) -> None:
        self._set_busy(False)
        self._refresh_provider()
        try:
            self.jarvis.save_history()
        except Exception:
            pass
        self._sync_soon()
        self.refresh_code_mode()
        self._end_stream(response.text)
        try:
            from jarvis import history

            if self._shown_chat and history.current_name() != self._shown_chat:
                self._render_conversation()
            else:
                self._refresh_chat_list()
        except Exception:
            pass
        paths = response.image_paths or ([response.image_path] if response.image_path else [])
        if paths:
            # Shown in the conversation, and kept current in the Image tab,
            # without yanking you out of the chat you were in.
            self._insert_images(paths)
            self.current_image = paths[0]
            self._show_image_preview(paths[0])
            self._load_gallery()

        if getattr(response, "design_path", None):
            # A design made in the chat opens on the Design page, ready to edit.
            try:
                self.design_page().open_path(response.design_path)
                if response.show_design:
                    self._show_tab("design")
            except Exception:
                pass
        self.follow_page(response)

        self._after_reply(self._last_input, response.text)
        if self.jarvis.brain.mode.name == modes.LITE25.name:
            self.refresh_mode()                      # "1 of 2 left · more at 14:32"
        elapsed = time.monotonic() - getattr(self, "_request_started", time.monotonic())
        if elapsed > NOTIFY_AFTER_SECONDS and self.focus_displayof() is None:
            notify.answer_ready(self, self.jarvis.brain.mode.label, elapsed)

        if response.should_quit:
            self._on_close()

    def _handle_error(self, message: str) -> None:
        self._set_busy(False)
        self._reset_stream()
        self._streaming = False
        self._append_message("JARVIS", message, is_user=False)
        self._show_held()

    def _listen(self) -> None:
        if self._busy:
            return

        token = self._request_id + 1

        def work():
            try:
                response = self.jarvis.listen_and_respond()
                safe_after(self, lambda: self._current(token) and self._handle_voice(response))
            except Exception as exc:
                message = f"Voice error: {exc}"
                traceback.print_exc()
                safe_after(self, lambda: self._current(token) and self._handle_error(message))

        self._run_worker(work, "Listening...")

    def _handle_voice(self, response: JarvisResponse | None) -> None:
        self._set_busy(False)
        self.refresh_mode()                  # 2.5 Lite: "x of 2 left" after a spoken question too
        if response is None:
            self._append_message("JARVIS", "No speech detected.", is_user=False)
            return
        self._append_message("JARVIS", response.text, is_user=False)
        if response.image_path:
            self.current_image = response.image_path
            self._show_image_preview(response.image_path)

    # --- images -----------------------------------------------------------

    def _generate_image(self) -> None:
        if self._busy:
            return
        prompt = self.image_prompt.get("1.0", "end").strip()
        if not prompt:
            self.status_label.configure(text="Enter a prompt first.")
            return
        style = getattr(self, "_styles", {}).get(self.style_menu.get(), "") if hasattr(self, "style_menu") else ""
        if style:
            prompt = f"{prompt}, {style}"

        size = SIZES[self.size_menu.get()]
        quality = self.quality_menu.get().lower()

        token = self._request_id + 1

        def work():
            try:
                response = self.jarvis.generate_image(prompt, size=size, quality=quality)
                safe_after(self, lambda: self._current(token) and self._on_image_generated(response))
            except Exception as exc:
                message = str(exc)
                traceback.print_exc()
                safe_after(self, lambda: self._current(token) and self._on_image_error(message))

        self._run_worker(work, "Generating image...")

    def _on_image_generated(self, response: JarvisResponse) -> None:
        self._set_busy(False)
        if response.image_path:
            self.current_image = response.image_path
            self._show_image_preview(response.image_path)
            self._load_gallery()
            self.status_label.configure(text="Image saved.")
        else:
            self._on_image_error(response.text)

    def _on_image_error(self, error: str) -> None:
        self._set_busy(False)
        self.preview_label.configure(image=None, text=f"Error: {error}")
        self.status_label.configure(text="Generation failed.")

    def _load_gallery(self, limit: int = 24) -> None:
        """Show thumbnails of previously generated images, newest first."""
        try:
            folder = get_output_dir()
            files = sorted(
                (p for p in folder.glob("*")
                 if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}),
                key=lambda p: p.stat().st_mtime, reverse=True,
            )[:limit]
        except OSError:
            files = []

        for child in self.gallery.winfo_children():
            child.destroy()
        # Tk drops an image the moment nothing references it, so the thumbnails
        # have to be kept alive explicitly or the row renders empty.
        self._gallery_images = []

        if not files:
            ctk.CTkLabel(
                self.gallery, text="Nothing generated yet.",
                text_color=COLORS["muted"], font=ctk.CTkFont(size=11),
            ).pack(pady=8)
            return

        row = ctk.CTkFrame(self.gallery, fg_color="transparent")
        row.pack(fill="x")
        for path in files:
            try:
                with Image.open(path) as raw:
                    thumb = raw.copy()
                thumb.thumbnail((96, 96))
                image = ctk.CTkImage(thumb, size=thumb.size)
            except Exception:
                continue
            self._gallery_images.append(image)
            ctk.CTkButton(
                row, image=image, text="", width=100, height=100,
                fg_color="transparent", hover_color=COLORS["accent_dim"],
                command=lambda p=path: self._open_from_gallery(p),
            ).pack(side="left", padx=4, pady=4)

    def _open_from_gallery(self, path: Path) -> None:
        self.current_image = path
        self._show_image_preview(path)
        self.status_label.configure(text=path.name)

    def _show_image_preview(self, path: Path) -> None:
        try:
            image = Image.open(path)
        except OSError as exc:
            self.preview_label.configure(image=None, text=f"Could not open image: {exc}")
            return

        width, height = image.size
        scale = min(PREVIEW_MAX / width, PREVIEW_MAX / height, 1.0)
        display = ctk.CTkImage(image, size=(int(width * scale), int(height * scale)))
        # Keep a reference or Tk will garbage-collect the image.
        self.preview_image = display
        self.preview_label.configure(image=display, text="")
        self.open_image_btn.configure(state="normal")

    def _open_path(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606 - user-initiated
            elif sys.platform == "darwin":
                subprocess.run(["open", str(path)], check=False)
            else:
                subprocess.run(["xdg-open", str(path)], check=False)
        except Exception as exc:
            self.status_label.configure(text=f"Could not open: {exc}")

    def _open_output_folder(self) -> None:
        self._open_path(get_output_dir())

    def _open_current_image(self) -> None:
        if self.current_image and self.current_image.exists():
            self._open_path(self.current_image)

    # --- misc -------------------------------------------------------------

    def _voice_label(self) -> str:
        return "🔊  Voice: ON" if self.jarvis.voice_enabled else "🔇  Voice: OFF"

    def _toggle_voice(self) -> None:
        message = self.jarvis.toggle_voice()
        self.voice_btn.configure(text=self._voice_label())
        self._append_message("JARVIS", message, is_user=False)

    def _clear_chat(self) -> None:
        self.jarvis.brain.clear_history()
        self.chat_log.configure(state="normal")
        self.chat_log.delete("1.0", "end")
        self.chat_log.configure(state="disabled")
        self._append_message("JARVIS", "Conversation cleared.", is_user=False)

    # --- updates ----------------------------------------------------------

    def _check_updates(self, silent: bool = False) -> None:
        """Look for a newer release. `silent` suppresses 'nothing new' noise."""
        if not silent:
            self.update_btn.configure(state="disabled", text="⟳  Checking...")

        token = self._request_id + 1

        def work():
            try:
                info = updater.check_for_update()
                safe_after(self, lambda: self._on_update_result(info, None, silent))
            except updater.UpdateError as exc:
                message = str(exc)
                safe_after(self, lambda: self._on_update_result(None, message, silent))
            except Exception as exc:
                # Anything unexpected would otherwise vanish into a daemon
                # thread, leaving the button stuck on "Checking..." for ever.
                traceback.print_exc()
                message = f"Update check failed: {type(exc).__name__}: {exc}"
                safe_after(self, lambda: self._on_update_result(None, message, silent))

        threading.Thread(target=work, daemon=True).start()

    def _on_update_result(self, info, error: str | None, silent: bool) -> None:
        self.update_btn.configure(state="normal", text="⟳  Check for Updates")

        if error:
            if not silent:
                self._append_message("JARVIS", f"Update check failed. {error}", is_user=False)
            return

        if info is None:
            if not silent:
                self._append_message(
                    "JARVIS", f"You're on the latest version (v{__version__}).", is_user=False
                )
            return

        self.version_label.configure(text=f"v{__version__} → v{info.version}")

        if not silent:
            UpdateDialog(self, info)
            return

        # Found by the quiet start-up check: fetch it while you keep working,
        # verify the checksum, and only then interrupt — with a restart that
        # takes seconds instead of a 44 MB progress bar.
        self.status_label.configure(text=f"Downloading v{info.version} in the background…")

        def fetch():
            try:
                path = updater.download_update(info)
            except Exception as exc:
                # Fall back to the ordinary dialog, which downloads on click.
                safe_after(self, lambda: UpdateDialog(self, info))
                return
            safe_after(self, lambda: self._update_ready(info, path))

        threading.Thread(target=fetch, daemon=True).start()

    def _update_ready(self, info, path: Path) -> None:
        self.status_label.configure(text=f"v{info.version} is ready to install.")
        UpdateDialog(self, info, downloaded=path)

    # --- 15.0: automatic sync ------------------------------------------------------

    AUTO_SYNC_EVERY_MS = 10 * 60 * 1000
    SYNC_AFTER_REPLY_MS = 15_000
    USAGE_EVERY_MS = 5 * 60 * 1000

    def _log_usage(self) -> None:
        """Every 5 minutes JARVIS is open, add 5 minutes to today's total — only for a
        signed-in account that agreed. Minutes, continent, platform, version: nothing else."""
        from jarvis import account

        try:
            self.after(self.USAGE_EVERY_MS, self._log_usage)
        except tkinter.TclError:
            return

        def work():
            try:
                acct = account.Account()
                if acct.signed_in and acct.share_usage:
                    acct.log_usage(self.USAGE_EVERY_MS // 60000)
            except Exception:
                pass            # quietly: the next round tries again

        threading.Thread(target=work, daemon=True).start()

    def _auto_sync(self) -> None:
        """Sync quietly when signed in: a few seconds after start, then every 10 minutes."""
        try:
            self.after(self.AUTO_SYNC_EVERY_MS, self._auto_sync)
        except tkinter.TclError:
            return
        self._sync_quietly()

    def _sync_soon(self) -> None:
        """After an answer: send the chat to the other devices once things are quiet for a moment."""
        try:
            if getattr(self, "_sync_timer", None):
                self.after_cancel(self._sync_timer)
            self._sync_timer = self.after(self.SYNC_AFTER_REPLY_MS, self._sync_quietly)
        except tkinter.TclError:
            pass

    def _show_synced(self) -> None:
        """Show what another device added to the open chat — never in the middle of an answer."""
        from jarvis import history

        try:
            if self._busy or self._streaming:
                return                           # kept: the next sync, soon after the answer, shows it
            if self.jarvis.take_synced() or (self._shown_chat and history.current_name() != self._shown_chat):
                self._render_conversation()
        except Exception:
            pass

    def _sync_quietly(self) -> None:
        """Never a dialog: a failure only shows on the status line, and the next round tries again."""
        from jarvis import account

        try:
            acct = account.Account()
        except Exception:
            return
        if not acct.signed_in:
            return
        if getattr(self, "_syncing", False):
            self._sync_soon()                    # one is running: what changed just now goes with the next
            return
        self._syncing = True

        def work():
            try:
                result = acct.sync(account.LocalData())
                acct.state["last_sync_at"] = time.time()
                account.STATE.save(acct.state)
                text = f"Synced ({result['pulled']} in, {result['pushed']} up)" if any(result.values()) else ""
            except Exception as exc:
                text = f"Sync didn't work this time: {str(exc)[:80]}"
            finally:
                self._syncing = False

            def show():
                if text:
                    try:
                        self.status_label.configure(text=text)
                    except tkinter.TclError:
                        pass
                if text.startswith("Synced") and "in," in text and not text.startswith("Synced (0 in"):
                    try:
                        self._refresh_chat_list()
                    except Exception:
                        pass
                self._show_synced()
            safe_after(self, show)

        threading.Thread(target=work, daemon=True).start()

    # --- 14.21: watching JARVIS work --------------------------------------------

    def _install_live_hooks(self) -> None:
        """Cowork and the coding agent run on worker threads; these hand what
        they do to the Tk thread: the cursor, the live view, live coding."""
        from jarvis import agent as agent_module, screen
        from ui.liveview import LiveView
        from ui.pointer import Pointer

        self._pointer = Pointer(self, COLORS["accent"])
        self._liveview = LiveView(self, COLORS)

        def pointer(x, y, label="", action="point"):
            safe_after(self, lambda: self._pointer.move(x, y, label, action))
            if threading.current_thread() is not threading.main_thread():
                time.sleep(0.5)        # let the cursor arrive before the click or the typing

        def live(title, lines):
            safe_after(self, lambda: self._liveview.show(title, list(lines)))

        def wrote(target, body):
            def show():
                page = getattr(self, "pages", {}).get("code")
                if page is not None and hasattr(page, "live_type"):
                    page.live_type(target, body)
            safe_after(self, show)

        screen.POINTER = pointer
        screen.LIVE = live
        agent_module.ON_WRITE = wrote

    # --- 14.4: minimize to tray ------------------------------------------------

    def _maybe_to_tray(self, event) -> None:
        """The window was minimized: go to the tray instead of the taskbar."""
        if event.widget is not self:
            return
        from ui import tray

        if not tray.enabled() or not self._tray.available():
            return
        self.after(30, self._to_tray)

    def _to_tray(self) -> None:
        try:
            if self.state() != "iconic":
                return
        except tkinter.TclError:
            return
        if self._tray.show_icon():
            self.withdraw()

    def restore_from_tray(self) -> None:
        self._tray.hide_icon()
        try:
            self.deiconify()
            self.state("normal")
            self.lift()
            self.focus_force()
        except tkinter.TclError:
            pass

    def quit_from_tray(self) -> None:
        self._tray.hide_icon()
        self._on_close()

    def _on_close(self) -> None:
        try:
            self._tray.hide_icon()
        except Exception:
            pass
        self._eight_close()
        try:
            self._ten_close()
        except Exception:
            pass
        for page in list(getattr(self, "pages", {}).values()):
            try:
                page.close()
            except Exception:
                pass
        if getattr(self, "_design", None) is not None:
            try:
                self._design.close()
            except Exception:
                pass
        try:
            self.jarvis.save_history()
        except Exception:
            pass
        try:
            self.jarvis.voice.stop()
        except Exception:
            pass
        self.destroy()


class PermissionDialog(ctk.CTkToplevel):
    """Asks before JARVIS does something outside the conversation.

    Deny is the default everywhere: it is what the buttons focus, what Escape
    does, and what closing the window does. A prompt you dismiss without
    reading should never be the same as saying yes.
    """

    def __init__(self, parent, request):
        super().__init__(parent)
        self.allowed = False

        self.title("JARVIS needs permission")
        self.geometry("520x270")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg"])
        self.transient(parent)
        self.after(80, self._take_over)

        ctk.CTkLabel(
            self, text="Allow this?", font=ctk.CTkFont(size=13),
            text_color=COLORS["muted"],
        ).pack(anchor="w", padx=24, pady=(18, 0))
        ctk.CTkLabel(
            self, text=request.capability.title,
            font=ctk.CTkFont(size=19, weight="bold"),
            text_color=COLORS["accent"], anchor="w", justify="left",
            wraplength=470,
        ).pack(anchor="w", padx=24, pady=(2, 8))

        if request.detail:
            box = ctk.CTkTextbox(
                self, height=62, wrap="word", fg_color=COLORS["panel"],
                text_color=COLORS["text"], font=ctk.CTkFont(size=12),
            )
            box.pack(fill="x", padx=24)
            box.insert("1.0", request.detail)
            box.configure(state="disabled")

        ctk.CTkLabel(
            self, text=request.capability.why, font=ctk.CTkFont(size=11),
            text_color=COLORS["muted"], anchor="w", justify="left",
            wraplength=470,
        ).pack(anchor="w", padx=24, pady=(10, 0))

        if request.context:
            ctk.CTkLabel(
                self, text=f"Asked by {request.context}",
                font=ctk.CTkFont(size=10), text_color="#475569", anchor="w",
            ).pack(anchor="w", padx=24, pady=(2, 0))

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(14, 18))
        allow = ctk.CTkButton(
            row, text="Allow once", width=130, fg_color=COLORS["accent_dim"],
            hover_color=COLORS["accent"], command=self._allow,
        )
        allow.pack(side="right")
        deny = ctk.CTkButton(
            row, text="Deny", width=100, fg_color="transparent", border_width=1,
            hover_color=COLORS["error"], command=self._deny,
        )
        deny.pack(side="right", padx=(0, 8))
        self._deny_btn = deny

        self.protocol("WM_DELETE_WINDOW", self._deny)
        self.bind("<Escape>", lambda e: self._deny())
        self.bind("<Return>", lambda e: self._deny())

    def _take_over(self) -> None:
        try:
            self.grab_set()
            self.lift()
            self.focus_force()
            self._deny_btn.focus_set()
        except tkinter.TclError:
            pass

    def _allow(self) -> None:
        self.allowed = True
        self.destroy()

    def _deny(self) -> None:
        self.allowed = False
        self.destroy()


class UpdateDialog(ctk.CTkToplevel):
    """Shows the release notes, then downloads and installs on confirmation."""

    def __init__(self, parent: JarvisApp, info, downloaded: Path | None = None):
        super().__init__(parent)
        self.info = info
        # Set when the update was already fetched and verified in the
        # background, in which case "Update now" is just a restart.
        self.downloaded: Path | None = downloaded

        self.title("Update available")
        self.geometry("460x340")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg"])
        self.transient(parent)
        self.after(100, self.grab_set)  # wait for the window to exist

        ctk.CTkLabel(
            self,
            text=f"JARVIS {info.version} is available",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=COLORS["accent"],
        ).pack(pady=(20, 2), padx=20)
        ctk.CTkLabel(
            self,
            text=f"You have {__version__}",
            font=ctk.CTkFont(size=11),
            text_color="#64748b",
        ).pack()

        notes = ctk.CTkTextbox(
            self,
            height=120,
            wrap="word",
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["panel"],
            text_color=COLORS["text"],
        )
        notes.pack(fill="both", expand=True, padx=20, pady=12)
        notes.insert("1.0", info.notes or "No release notes provided.")
        notes.configure(state="disabled")

        self.progress = ctk.CTkProgressBar(self)
        self.progress.set(0)
        self.status = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=11), text_color="#64748b"
        )
        self.status.pack()

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(4, 18))
        self.later_btn = ctk.CTkButton(
            row, text="Later", width=100, fg_color="transparent",
            border_width=1, command=self.destroy,
        )
        self.later_btn.pack(side="right", padx=(8, 0))
        self.install_btn = ctk.CTkButton(
            row, text="Restart to update" if downloaded else "Update now", width=150,
            fg_color=COLORS["accent_dim"], hover_color=COLORS["accent"],
            command=self._install,
        )
        self.install_btn.pack(side="right")
        if downloaded:
            self.status.configure(text="Already downloaded and verified.")

    def _install(self) -> None:
        self.install_btn.configure(state="disabled")
        self.later_btn.configure(state="disabled")

        if self.downloaded is not None and self.downloaded.exists():
            # Fetched and checksum-verified in the background already.
            self.status.configure(text="Restarting...")
            path = self.downloaded

            def apply():
                try:
                    updater.apply_update(path)
                except Exception as exc:
                    traceback.print_exc()
                    message = f"Update failed: {type(exc).__name__}: {exc}"
                    safe_after(self, lambda: self._failed(message))

            threading.Thread(target=apply, daemon=True).start()
            return

        self.progress.pack(fill="x", padx=20, pady=(0, 4), before=self.status)
        self.status.configure(text="Downloading...")

        def progress(done: int, total: int) -> None:
            if total:
                safe_after(self, lambda: self.progress.set(done / total))
                mb = f"{done/1048576:.1f} / {total/1048576:.1f} MB"
            else:
                mb = f"{done/1048576:.1f} MB"
            safe_after(self, lambda: self.status.configure(text=f"Downloading... {mb}"))

        def work():
            try:
                path = updater.download_update(self.info, progress)
                safe_after(self, lambda: self.status.configure(text="Verified. Restarting..."))
                updater.apply_update(path)  # replaces the EXE and relaunches
            except updater.UpdateError as exc:
                message = str(exc)
                safe_after(self, lambda: self._failed(message))
            except Exception as exc:
                # A swap that fails in an unforeseen way must still be shown.
                # Silently dying here leaves the dialog on "Restarting..."
                # while the app may have been renamed aside on disk.
                traceback.print_exc()
                message = f"Update failed: {type(exc).__name__}: {exc}"
                safe_after(self, lambda: self._failed(message))

        threading.Thread(target=work, daemon=True).start()

    def _failed(self, message: str) -> None:
        self.progress.pack_forget()
        self.status.configure(text=message, text_color=COLORS["error"])
        self.install_btn.configure(state="normal", text="Retry")
        self.later_btn.configure(state="normal", text="Close")


def main() -> None:
    app = JarvisApp()
    app.after(0, _close_splash)          # the window is drawn: the start-up picture goes (15.1.2)
    app.mainloop()


def _close_splash() -> None:
    try:
        import pyi_splash  # only inside the exe

        if pyi_splash.is_alive():
            pyi_splash.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
