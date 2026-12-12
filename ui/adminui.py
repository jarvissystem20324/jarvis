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

            result = {"usage": None, "downloads": None, "servers": spark.describe(spark.status()), "error": ""}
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

    def show(self, result: dict) -> None:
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
        for u in users[:100]:
            self._text(f"{u['email']}   ·   {u['hours']} h   ·   {u.get('continent') or '—'}   ·   last {u['last_day']}",
                       size=12)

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
