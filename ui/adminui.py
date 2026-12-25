"""The JARVIS admin dashboard (15.0) — admin accounts only.

Shows usage from accounts that chose to share it (hours, continent, platform,
never chats or files or exact location), downloads from GitHub's public release
counts, and the JARVIS Spark Lite servers' status. The server decides who is an
admin; a non-admin calling it gets nothing.
"""

from __future__ import annotations

import json
import threading
import urllib.request

import customtkinter as ctk

from ui.accountui import pro_badge

# How long a Pro gift lasts: what the menu shows → days (None: no end date).
GIFTS = {"1 month": 30, "3 months": 90, "1 year": 365, "No end date": None}

RELEASES = "https://api.github.com/repos/jarvissystem20324/jarvis/releases?per_page=40"


def github_downloads(fetch=None) -> list[dict]:
    """[{tag, downloads, date}] newest first, from GitHub's public counts."""
    if fetch is not None:
        data = fetch()
    else:
        from jarvis import net

        request = urllib.request.Request(RELEASES, headers={"User-Agent": "JARVIS",
                                                            "Accept": "application/vnd.github+json"})
        with net.urlopen(request, timeout=15) as reply:
            data = json.loads(reply.read().decode("utf-8"))
    rows = []
    for release in data or []:
        count = sum(int(a.get("download_count") or 0) for a in release.get("assets") or []
                    if str(a.get("name", "")).lower().endswith(".exe"))
        rows.append({"tag": release.get("tag_name", ""), "downloads": count,
                     "date": str(release.get("published_at") or "")[:10]})
    return rows


class AdminWindow(ctk.CTkToplevel):
    def __init__(self, parent, colors: dict, acct):
        super().__init__(parent)
        self.colors = colors
        self.acct = acct
        self.title("JARVIS admin dashboard")
        self.geometry("760x640")
        self.configure(fg_color=colors["bg"])
        self.days = 30
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 6))
        ctk.CTkLabel(head, text="📊  JARVIS admin dashboard", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color=colors["accent"]).pack(side="left")
        self.period = ctk.CTkSegmentedButton(head, values=["7 days", "30 days", "90 days"], command=self._period)
        self.period.set("30 days")
        self.period.pack(side="right")
        ctk.CTkLabel(self, text="Usage comes only from accounts that chose to share it: hours, continent and "
                                "platform. Never chats, files or exact locations.",
                     font=ctk.CTkFont(size=11), text_color=colors["muted"], anchor="w", wraplength=700,
                     justify="left").pack(fill="x", padx=20)
        self.body = ctk.CTkScrollableFrame(self, fg_color=colors["panel"])
        self.body.pack(fill="both", expand=True, padx=20, pady=12)
        self.after(200, self.lift)
        self.load()

    def _period(self, value: str) -> None:
        self.days = int(value.split()[0])
        self.load()

    def load(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self._text("Loading…", muted=True)

        def run():
            from jarvis import spark

            result = {"usage": None, "downloads": None, "servers": spark.describe(spark.status()), "error": "",
                      "pro": None, "pro_error": ""}
            try:
                result["pro"] = self.acct.pro_list()
            except Exception as exc:
                result["pro_error"] = str(exc)
            try:
                result["usage"] = self.acct.admin_usage(self.days)
            except Exception as exc:
                result["error"] = str(exc)
            try:
                result["downloads"] = github_downloads()
            except Exception:
                result["downloads"] = None
            try:
                self.after(0, lambda: self.show(result))
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    # --- drawing -----------------------------------------------------------------------------
    def _text(self, text: str, size: int = 12, bold: bool = False, muted: bool = False, pad=(4, 2)) -> None:
        ctk.CTkLabel(self.body, text=text, anchor="w", justify="left", wraplength=680,
                     font=ctk.CTkFont(size=size, weight="bold" if bold else "normal"),
                     text_color=self.colors["muted"] if muted else self.colors["text"]).pack(fill="x", padx=10,
                                                                                            pady=pad)

    def _bars(self, rows: list[tuple[str, float, str]]) -> None:
        top = max([value for _n, value, _t in rows] + [0.0001])
        for name, value, text in rows:
            line = ctk.CTkFrame(self.body, fg_color="transparent")
            line.pack(fill="x", padx=10, pady=2)
            ctk.CTkLabel(line, text=name, width=150, anchor="w", text_color=self.colors["text"]).pack(side="left")
            bar = ctk.CTkProgressBar(line, height=12, progress_color=self.colors["accent"])
            bar.set(value / top)
            bar.pack(side="left", fill="x", expand=True, padx=8)
            ctk.CTkLabel(line, text=text, width=120, anchor="e", text_color=self.colors["muted"]).pack(side="left")

    # --- Pro gifts ---------------------------------------------------------------------------
    def _pro_section(self, gifts: list[dict] | None, error: str) -> None:
        """Gift Pro to an account's email, see who has it, and take it back. Pro is never sold."""
        from jarvis import coder25

        self._text("Pro (gifts)", size=14, bold=True, pad=(10, 4))
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=2)
        self.pro_email = ctk.CTkEntry(row, height=32, placeholder_text="Email of a JARVIS account")
        self.pro_email.pack(side="left", fill="x", expand=True)
        self.pro_length = ctk.CTkOptionMenu(row, values=list(GIFTS), width=120, height=32)
        self.pro_length.set("1 month")
        self.pro_length.pack(side="left", padx=8)
        self.pro_button = ctk.CTkButton(row, text="Gift Pro", width=90, height=32, command=self._gift)
        self.pro_button.pack(side="left")
        self.pro_note = ctk.CTkLabel(self.body, text="", anchor="w", justify="left", wraplength=680,
                                     font=ctk.CTkFont(size=12), text_color=self.colors["muted"])
        self.pro_note.pack(fill="x", padx=10, pady=(2, 4))
        if gifts is None:
            self.pro_note.configure(text=f"Couldn't load the Pro list: {error or 'no answer'}")
            return
        if not gifts:
            self.pro_note.configure(text="Nobody has Pro yet.")
        for gift in gifts:
            until = coder25.day(gift.get("expires_at"))
            state = f"until {until}" if until else "no end date"
            if not gift.get("active", True):
                state = f"ended {until}"
            line = ctk.CTkFrame(self.body, fg_color="transparent")
            line.pack(fill="x", padx=10, pady=2)
            if gift.get("active", True):
                pro_badge(line).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(line, text=f"{gift.get('email', '')}   ·   {state}", anchor="w",
                         text_color=self.colors["text"]).pack(side="left", fill="x", expand=True)
            if not gift.get("active", True):
                continue
            ctk.CTkButton(line, text="Take back", width=90, height=26, fg_color="transparent", border_width=1,
                          border_color=self.colors["muted"], text_color=self.colors["text"],
                          command=lambda e=gift.get("email", ""): self._end(e)).pack(side="right")

    def _gift(self) -> None:
        email, length = self.pro_email.get().strip(), self.pro_length.get()
        if "@" not in email:
            self.pro_note.configure(text="Type the email of the account to gift Pro to.")
            return
        self._pro_work(lambda: self.acct.gift_pro(email, GIFTS[length]),
                       lambda _r: f"{email} has Pro now ({length.lower()}).")

    def _end(self, email: str) -> None:
        from tkinter import messagebox

        if messagebox.askyesno("Take back Pro", f"Take Pro back from {email}?\nThey go back to Free straight away.",
                               parent=self):
            self._pro_work(lambda: self.acct.end_pro(email),
                           lambda ended: f"{email} is on Free again." if ended else f"{email} didn't have Pro.")

    def _pro_work(self, job, said) -> None:
        """Run one change off the UI thread, then show the new list with what happened."""
        import re

        self.pro_button.configure(state="disabled")
        self.pro_note.configure(text="One moment…")

        def run():
            gifts, error = None, ""
            try:
                note = said(job())
            except Exception as exc:
                note = re.sub(r" \(\d{3}\)$", "", str(exc))
            try:
                gifts = self.acct.pro_list()
            except Exception as exc:
                error = str(exc)

            def show():
                if not self.winfo_exists():
                    return
                self.last["pro"], self.last["pro_error"] = gifts, error
                self.show(self.last)
                self.pro_note.configure(text=note)
            try:
                self.after(0, show)
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def show(self, result: dict) -> None:
        self.last = result
        if not self.winfo_exists():
            return
        for child in self.body.winfo_children():
            child.destroy()
        usage, downloads = result.get("usage"), result.get("downloads")
        if usage is None:
            self._text(f"Couldn't load usage: {result.get('error') or 'no answer'}", muted=True)
            usage = {}
        total_downloads = sum(r["downloads"] for r in downloads) if downloads else None
        cards = ctk.CTkFrame(self.body, fg_color="transparent")
        cards.pack(fill="x", padx=6, pady=(6, 10))
        for label, value in (("Accounts", usage.get("accounts", "—")), ("Sharing usage", usage.get("sharing", "—")),
                             (f"Hours ({self.days} days)", usage.get("hours", "—")),
                             ("Downloads, incl. updates", "—" if total_downloads is None else f"{total_downloads:,}")):
            card = ctk.CTkFrame(cards, fg_color=self.colors["bg"], corner_radius=12)
            card.pack(side="left", expand=True, fill="x", padx=4)
            ctk.CTkLabel(card, text=str(value), font=ctk.CTkFont(size=22, weight="bold"),
                         text_color=self.colors["accent"]).pack(pady=(10, 0))
            ctk.CTkLabel(card, text=label, font=ctk.CTkFont(size=11), text_color=self.colors["muted"]).pack(pady=(0, 10))

        self._pro_section(result.get("pro"), result.get("pro_error", ""))

        self._text("Where JARVIS is used (by continent)", size=14, bold=True, pad=(10, 4))
        continents = usage.get("by_continent") or []
        if continents:
            self._bars([(c["continent"], float(c["hours"]), f"{c['hours']} h · {c['users']} user(s)")
                        for c in continents])
        else:
            self._text("No shared usage yet in this period.", muted=True)

        platforms = usage.get("by_platform") or []
        if platforms:
            self._text("Platforms", size=14, bold=True, pad=(10, 4))
            self._bars([(p["platform"].title(), float(p["hours"]), f"{p['hours']} h") for p in platforms])

        users = usage.get("users") or []
        self._text(f"Users who share usage ({len(users)})", size=14, bold=True, pad=(10, 4))
        pro = {str(g.get("email", "")).lower() for g in result.get("pro") or [] if g.get("active", True)}
        for u in users[:100]:
            line = ctk.CTkFrame(self.body, fg_color="transparent")
            line.pack(fill="x", padx=10, pady=(4, 2))
            if str(u["email"]).lower() in pro:
                pro_badge(line).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(line, text=f"{u['email']}   ·   {u['hours']} h   ·   {u.get('continent') or '—'}   ·   "
                                    f"last {u['last_day']}", anchor="w", font=ctk.CTkFont(size=12),
                         text_color=self.colors["text"]).pack(side="left")

        daily = usage.get("daily") or []
        if daily:
            self._text("Active users per day", size=14, bold=True, pad=(10, 4))
            self._bars([(d["day"], float(d["users"]), f"{d['users']} · {d['hours']} h") for d in daily[-14:]])

        self._text("Downloads per release (GitHub)", size=14, bold=True, pad=(10, 4))
        if downloads:
            self._bars([(f"{r['tag']}  {r['date']}", float(r["downloads"]), f"{r['downloads']:,}")
                        for r in downloads[:12]])
        else:
            self._text("Couldn't reach GitHub just now.", muted=True)

        self._text(result.get("servers", ""), size=12, muted=True, pad=(14, 8))
