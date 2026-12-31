"""The JARVIS account window (15.0): sign up, sign in, forgot password, sync.

Optional by design: JARVIS works fully without an account; this only adds
syncing chats and API keys to your other devices, end-to-end encrypted.

Sign up:   email → "Send code" → the 6-digit code → a password → your recovery code (shown once)
Sign in:   email + password
Forgot:    email → code → recovery code + new password → a new recovery code
Signed in: Sync now · Sign out (your chats and keys stay on this PC) · Delete my account

Every server call runs on a worker thread; the window never freezes.
"""

from __future__ import annotations

import threading
import time
import webbrowser

import customtkinter as ctk

from jarvis import account


PRIVACY_URL = "https://jarvissystem.42web.io/privacy.html"


def pro_badge(parent) -> ctk.CTkLabel:
    """The gold PRO mark shown next to a Pro account."""
    return ctk.CTkLabel(parent, text="PRO", width=42, height=20, corner_radius=8, fg_color="#f5b301",
                        text_color="#1a1200", font=ctk.CTkFont(size=11, weight="bold"))


class AccountWindow(ctk.CTkToplevel):
    def __init__(self, parent, colors: dict, on_change=None):
        super().__init__(parent)
        self.colors = colors
        self.on_change = on_change
        self.title("JARVIS account")
        self.geometry("460x520")
        self.configure(fg_color=colors["bg"])
        self.transient(parent)
        self.acct = account.Account()
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=26, pady=22)
        self.home()
        self.after(200, self.lift)

    # --- building blocks -----------------------------------------------------------------------
    def _clear(self, title: str, note: str = "") -> None:
        for child in self.body.winfo_children():
            child.destroy()
        ctk.CTkLabel(self.body, text=title, font=ctk.CTkFont(size=20, weight="bold"),
                     text_color=self.colors["accent"], anchor="w").pack(fill="x")
        if note:
            ctk.CTkLabel(self.body, text=note, font=ctk.CTkFont(size=12), text_color=self.colors["muted"],
                         anchor="w", justify="left", wraplength=400).pack(fill="x", pady=(4, 14))
        self.message = None

    def _entry(self, placeholder: str, secret: bool = False) -> ctk.CTkEntry:
        entry = ctk.CTkEntry(self.body, height=40, placeholder_text=placeholder, show="•" if secret else "")
        entry.pack(fill="x", pady=5)
        return entry

    def _button(self, text: str, command, primary: bool = True) -> ctk.CTkButton:
        button = ctk.CTkButton(self.body, text=text, height=40, command=command,
                               fg_color=self.colors["accent_dim"] if primary else "transparent",
                               hover_color=self.colors["accent"] if primary else self.colors["accent_dim"],
                               text_color=self.colors["text"])
        button.pack(fill="x", pady=5)
        return button

    def _say(self, text: str, bad: bool = False) -> None:
        if self.message is None or not self.message.winfo_exists():
            self.message = ctk.CTkLabel(self.body, text="", font=ctk.CTkFont(size=12), anchor="w",
                                        justify="left", wraplength=400)
            self.message.pack(fill="x", pady=(8, 0))
        self.message.configure(text=text, text_color=self.colors["error"] if bad else self.colors["muted"])

    def _work(self, job, done, button=None) -> None:
        """Run `job` off the Tk thread; `done(result)` back on it."""
        if button is not None:
            button.configure(state="disabled")
        self._say("Working…")

        def run():
            try:
                result, error = job(), None
            except account.AccountError as exc:
                result, error = None, str(exc)
            except Exception as exc:      # never a crash in the window
                result, error = None, f"Something went wrong: {exc}"

            def back():
                if not self.winfo_exists():
                    return
                if button is not None and button.winfo_exists():
                    button.configure(state="normal")
                if error:
                    self._say(error, bad=True)
                else:
                    done(result)
            try:
                self.after(0, back)
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    # --- screens ----------------------------------------------------------------------------------
    def home(self) -> None:
        self.acct = account.Account()
        if self.acct.signed_in:
            self.signed_in()
            return
        self._clear("JARVIS account", "Optional. JARVIS works fully without one. An account syncs your chats and "
                                      "API keys to your other devices, like the Android app — encrypted on this PC "
                                      "first, so not even the JARVIS server can read them.")
        self._button("Create an account", self.sign_up_email)
        self._button("I have an account — sign in", self.sign_in, primary=False)
        self._button("Forgot my password", self.reset_email, primary=False)
        self._privacy_link()
        self._servers_line()

    def _share_box(self, value: bool) -> ctk.CTkCheckBox:
        box = ctk.CTkCheckBox(self.body, text="Share my usage time and continent with the JARVIS team\n"
                                              "(never chats, files or exact location; change it any time)",
                              text_color=self.colors["text"], font=ctk.CTkFont(size=12))
        if value:
            box.select()
        box.pack(anchor="w", pady=(8, 4))
        return box

    def _privacy_link(self) -> None:
        link = ctk.CTkLabel(self.body, text="Privacy Policy", cursor="hand2", anchor="w",
                            font=ctk.CTkFont(size=12, underline=True), text_color=self.colors["accent"])
        link.pack(anchor="w", pady=(6, 0))
        link.bind("<Button-1>", lambda _e: webbrowser.open(PRIVACY_URL))

    def _servers_line(self) -> None:
        """JARVIS Spark Lite servers: running or not, and planned maintenance."""
        line = ctk.CTkLabel(self.body, text="JARVIS Spark Lite servers: checking…", font=ctk.CTkFont(size=11),
                            text_color=self.colors["muted"], anchor="w", justify="left", wraplength=400)
        line.pack(fill="x", side="bottom", pady=(10, 0))

        def run():
            from jarvis import spark

            text = spark.describe(spark.status())
            try:
                self.after(0, lambda: line.winfo_exists() and line.configure(text=text))
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def sign_up_email(self) -> None:
        self._clear("Create your account", "Step 1 of 3: we'll email you a 6-digit code.")
        email = self._entry("Email address")
        # Unticked unless the user ticks it: usage is shared only with consent.
        self.share_choice = self._share_box(False)
        def go():
            # Remembered now: the box is gone once the window moves on to the code.
            self.share_choice_value = bool(self.share_choice.get())
            self._work(lambda: self.acct.start_sign_up(email.get()), lambda _r: self.code_screen("sign_up"), send)

        send = self._button("Send code", go)
        self._button("Back", self.home, primary=False)
        self._privacy_link()
        email.focus_set()

    def code_screen(self, purpose: str) -> None:
        self._clear("Check your email", f"Step 2 of 3: enter the 6-digit code we sent to {self.acct.email}. "
                                        "It can take a minute; check spam too.")
        code = self._entry("123456")
        then = self.password_screen if purpose == "sign_up" else self.reset_finish
        go = self._button("Continue", lambda: self._work(lambda: self.acct.confirm_code(code.get()),
                                                         lambda _r: then(), go))
        self._button("Back", self.home, primary=False)
        code.focus_set()

    def password_screen(self) -> None:
        self._clear("Create a password", "Step 3 of 3: at least 10 characters. It never leaves this PC — it "
                                         "unlocks your encrypted data, so pick one you'll remember.")
        first = self._entry("Password", secret=True)
        again = self._entry("Password again", secret=True)

        def create():
            if first.get() != again.get():
                self._say("The two passwords don't match.", bad=True)
                return
            share = bool(getattr(self, "share_choice_value", False))
            self._work(lambda: self.acct.create_password(first.get(), share_usage=share), self.recovery_screen,
                       button)

        button = self._button("Create account", create)
        first.focus_set()

    def recovery_screen(self, code: str) -> None:
        self._clear("Save your recovery code", "If you ever forget your password, this code is the only way to "
                                               "open your synced data. Write it down or keep it in a password "
                                               "manager. It's shown only now.")
        box = ctk.CTkEntry(self.body, height=48, font=ctk.CTkFont(family="Consolas", size=18), justify="center")
        box.insert(0, code)
        box.configure(state="readonly")
        box.pack(fill="x", pady=8)

        def copy():
            self.clipboard_clear()
            self.clipboard_append(code)
            self._say("Copied. Paste it somewhere safe, then clear your clipboard.")

        self._button("Copy", copy, primary=False)
        saved = ctk.CTkCheckBox(self.body, text="I've saved my recovery code", text_color=self.colors["text"])
        saved.pack(anchor="w", pady=8)

        def finish():
            if not saved.get():
                self._say("Tick the box once the code is saved somewhere.", bad=True)
                return
            self._changed()
            self.signed_in()

        self._button("Done", finish)

    def sign_in(self) -> None:
        self._clear("Sign in", "Your chats and keys from your other devices come here, encrypted.")
        email = self._entry("Email address")
        password = self._entry("Password", secret=True)
        go = self._button("Sign in", lambda: self._work(lambda: self.acct.sign_in(email.get(), password.get()),
                                                        lambda _r: (self._changed(), self.signed_in()), go))
        self._button("Back", self.home, primary=False)
        email.focus_set()

    def reset_email(self) -> None:
        self._clear("Forgot your password", "We'll email a code, then your recovery code unlocks your data and "
                                            "you choose a new password.")
        email = self._entry("Email address")
        send = self._button("Send code", lambda: self._work(lambda: self.acct.start_reset(email.get()),
                                                            lambda _r: self.code_screen("reset"), send))
        self._button("Back", self.home, primary=False)

    def reset_finish(self) -> None:
        self._clear("New password", "Enter your recovery code and a new password. You'll get a new recovery code.")
        code = self._entry("Recovery code (XXXX-XXXX-…)")
        first = self._entry("New password", secret=True)
        again = self._entry("New password again", secret=True)

        def go():
            if first.get() != again.get():
                self._say("The two passwords don't match.", bad=True)
                return
            self._work(lambda: self.acct.finish_reset(code.get(), first.get()), self.recovery_screen, button)

        button = self._button("Set new password", go)

    def signed_in(self) -> None:
        last = self.acct.state.get("last_sync_at")
        when = time.strftime("%d %b %H:%M", time.localtime(last)) if last else "not yet"
        self._clear("JARVIS account", f"Signed in as {self.acct.email}\nLast sync: {when}\n"
                                      f"{self.acct.backup_text}")
        sync = self._button("Sync now", lambda: self._work(self._sync, self._synced, sync))
        self._button("Sign out", self._sign_out, primary=False)
        # The usage-sharing choice, changeable any time.
        share = self._share_box(self.acct.share_usage)

        def changed():
            wanted = bool(share.get())
            self._work(lambda: self.acct.set_share_usage(wanted),
                       lambda _r: self._say("Usage sharing is on. Thank you!" if wanted else
                                            "Usage sharing is off: nothing more is recorded."))

        share.configure(command=changed)
        self._plan_line()
        self._account_links()
        self._servers_line()
        self._admin_button()

    def _account_links(self) -> None:
        """Privacy Policy on the left, Delete my account on the right: small, so neither is hit by accident."""
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(8, 0))
        for side, text, color, command in (
                ("left", "Privacy Policy", self.colors["accent"], lambda: webbrowser.open(PRIVACY_URL)),
                ("right", "Delete my account…", self.colors["error"], self.delete_screen)):
            ctk.CTkButton(row, text=text, width=10, height=28, fg_color="transparent", text_color=color,
                          hover_color=self.colors["accent_dim"], font=ctk.CTkFont(size=12),
                          command=command).pack(side=side)

    def delete_screen(self) -> None:
        self._clear("Delete your account?",
                    f"This deletes {self.acct.email} from the JARVIS servers for good: your synced chats and "
                    "keys, your usage and your plan, Pro included. It can't be undone.\n\n"
                    "The chats and keys on this PC and your other devices stay there.\n\n"
                    "To confirm, type your JARVIS password.")
        password = self._entry("Your JARVIS password", secret=True)

        def go():
            if not password.get():
                self._say("Enter your password to delete the account.", bad=True)
                return
            self._work(lambda: self.acct.delete_account(password.get()), self._deleted, button)

        button = self._button("Delete my account", go)
        button.configure(fg_color="#b91c1c", hover_color="#991b1b", text_color="#ffffff")
        self._button("Keep my account", self.signed_in, primary=False)
        password.focus_set()

    def _deleted(self, _result) -> None:
        self._changed()
        self.home()
        self._say("Your account is deleted. The chats and keys on this PC are still here.")

    def _plan_line(self) -> None:
        """Free or Pro and what's left today, asked of the server."""
        from jarvis import coder25

        line = ctk.CTkLabel(self.body, text="", justify="left", anchor="w", wraplength=400,
                            font=ctk.CTkFont(size=12), text_color=self.colors["text"])
        line.pack(fill="x", padx=6, pady=(8, 2))

        def run():
            status = coder25.refresh()
            text = coder25.plan_text(status)

            def show():
                if line.winfo_exists():
                    line.configure(text=text or "Plan: couldn't ask the server just now")
                    if status.get("tier") == "pro":
                        pro_badge(self.body).place(relx=1.0, y=4, anchor="ne")
            try:
                self.after(0, show)
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _admin_button(self) -> None:
        """Admins only: asked of the server, which is what decides."""
        def run():
            admin = self.acct.is_admin()

            def show():
                if admin and self.body.winfo_exists():
                    self._button("📊  Admin dashboard", self._open_admin, primary=False)
            try:
                self.after(0, show)
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _open_admin(self) -> None:
        from ui.adminui import AdminWindow

        AdminWindow(self, self.colors, self.acct)

    def _sync(self):
        result = self.acct.sync(account.LocalData())
        self.acct.state["last_sync_at"] = time.time()
        account.STATE.save(self.acct.state)
        return result

    def _synced(self, result: dict) -> None:
        self.signed_in()
        self._say(f"Synced: {result['pulled']} came in, {result['pushed']} went up.")
        self._changed()

    def _sign_out(self) -> None:
        self.acct.sign_out()
        self._changed()
        self.home()
        self._say("Signed out. Your chats and keys are still on this PC.")

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                pass
