"""JARVIS 2.5 Lite beta: the mode, who gets it, and what the chat does with the server's answers.

No network: the account is replaced with a fake that answers like the jarvis25 function.
"""

from __future__ import annotations

import pytest

from jarvis import account, beta25, modes
from jarvis.brain import Brain


class FakeAccount:
    def __init__(self, signed_in=True, share=True, answer=None, error=None):
        self.signed_in, self.share_usage = signed_in, share
        self.answer, self.error, self.sent = answer, error, None

    @property
    def beta25_allowed(self):
        return self.signed_in and self.share_usage

    def ask_beta25(self, messages):
        self.sent = messages
        if self.error:
            raise account.AccountError(self.error)
        return self.answer


@pytest.fixture(autouse=True)
def fresh_status():
    beta25.LAST.clear()
    yield
    beta25.LAST.clear()


def use(monkeypatch, fake):
    monkeypatch.setattr(account, "Account", lambda *a, **k: fake)
    return fake


def test_the_mode_exists_but_is_not_in_the_cycle():
    assert modes.get("lite25") is modes.LITE25
    assert modes.LITE25 not in modes.ALL
    assert modes.next_mode("lite25") is modes.DEFAULT          # cycling from it goes back to Mid


def test_only_signed_in_accounts_with_usage_sharing_get_it(monkeypatch):
    use(monkeypatch, FakeAccount(signed_in=True, share=True))
    assert beta25.allowed()
    use(monkeypatch, FakeAccount(signed_in=True, share=False))
    assert not beta25.allowed()
    use(monkeypatch, FakeAccount(signed_in=False, share=True))
    assert not beta25.allowed()


def test_without_access_it_explains_and_sends_nothing(monkeypatch):
    fake = use(monkeypatch, FakeAccount(share=False))
    reply, problem = beta25.ask([], "hi")
    assert reply is None and "usage sharing" in problem and fake.sent is None


def test_code_mode_is_refused_before_anything_is_sent(monkeypatch):
    fake = use(monkeypatch, FakeAccount(answer={"reply": "x"}))
    reply, problem = beta25.ask([], "write code", code_mode=True)
    assert reply is None and "Code mode" in problem and fake.sent is None


def test_an_answer_updates_what_is_left(monkeypatch):
    fake = use(monkeypatch, FakeAccount(answer={"reply": "Merhaba!", "remaining": 1,
                                                 "resets_at": "2099-12-14T12:00:00Z"}))
    history = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
               {"role": "system", "content": "never sent"}]
    reply, problem = beta25.ask(history, "Selam")
    assert (reply, problem) == ("Merhaba!", "")
    assert fake.sent[-1] == {"role": "user", "content": "Selam"}
    assert all(m["role"] in ("user", "assistant") for m in fake.sent)
    assert "1 of 2 left" in beta25.status_line() and "more at" in beta25.status_line()


def test_the_limit_message_comes_from_the_server(monkeypatch):
    use(monkeypatch, FakeAccount(error="You've used your 2 JARVIS 2.5 Lite requests. More in 2 hours. (429)"))
    reply, problem = beta25.ask([], "hi")
    assert reply is None
    assert problem == "You've used your 2 JARVIS 2.5 Lite requests. More in 2 hours."
    assert beta25.LAST["remaining"] == 0


def test_brain_routes_the_beta_mode_to_the_server_and_keeps_history(monkeypatch):
    use(monkeypatch, FakeAccount(answer={"reply": "I'm JARVIS 2.5 Lite.", "remaining": 1, "resets_at": None}))
    brain = Brain()
    brain.set_mode("lite25")
    monkeypatch.setattr(brain, "_chat_over_chain",
                        lambda *a, **k: pytest.fail("the beta must not use the provider chain"))
    assert brain.chat("Who are you?") == "I'm JARVIS 2.5 Lite."
    assert brain.history[-2:] == [{"role": "user", "content": "Who are you?"},
                                  {"role": "assistant", "content": "I'm JARVIS 2.5 Lite."}]


def test_a_refusal_is_shown_but_not_kept_in_history(monkeypatch):
    use(monkeypatch, FakeAccount(error="JARVIS 2.5 Lite is waking up or resting. (503)"))
    brain = Brain()
    brain.set_mode("lite25")
    before = list(brain.history)
    assert "waking up" in brain.chat("hi")
    assert brain.history == before


# --- 15.0.3 fixes -------------------------------------------------------------------------------

def test_long_answers_are_allowed_so_code_is_not_cut_off():
    # A snake game in HTML is ~1500 tokens; 500 cut it off mid-code.
    assert modes.LITE25.max_tokens >= 1500


def test_only_a_real_status_code_is_cut_from_the_message():
    assert beta25._split("Limit reached. (429)") == ("Limit reached.", 429)
    text = "Couldn't reach the JARVIS account server: [Errno 11001] getaddrinfo failed (see logs)"
    assert beta25._split(text) == (text, 0)


def test_the_conversation_sent_is_recent_clean_and_starts_with_the_user():
    history = [{"role": "system", "content": "summary"},
               {"role": "assistant", "content": "orphan answer"},
               {"role": "user", "content": [{"type": "text", "text": "what is this?"},
                                            {"type": "image_url", "image_url": {"url": "data:..."}}]},
               {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
               {"role": "tool", "content": "tool output"},
               {"role": "assistant", "content": "A cat."}]
    sent = beta25.conversation(history, "Thanks")
    assert sent == [{"role": "user", "content": "what is this?"},
                    {"role": "assistant", "content": "A cat."},
                    {"role": "user", "content": "Thanks"}]
    many = [{"role": r, "content": str(i)} for i in range(40) for r in ("user", "assistant")]
    sent = beta25.conversation(many, "last")
    assert len(sent) <= beta25.MAX_MESSAGES and sent[0]["role"] == "user" and sent[-1]["content"] == "last"


def test_a_long_message_keeps_the_question_at_its_end():
    message = "context " * 5000 + "THE QUESTION?"
    sent = beta25.conversation([], message)
    assert len(sent[-1]["content"]) <= beta25.MAX_CHARS and sent[-1]["content"].endswith("THE QUESTION?")


def test_plain_chat_may_ask_for_code(monkeypatch):
    fake = use(monkeypatch, FakeAccount(answer={"reply": "<html>...</html>", "remaining": 1}))
    reply, problem = beta25.ask([], "Write a snake game in HTML", code_mode=False)
    assert reply == "<html>...</html>" and problem == "" and fake.sent


def test_an_ended_session_says_sign_in_again(monkeypatch):
    use(monkeypatch, FakeAccount(error="Invalid JWT (401)"))
    reply, problem = beta25.ask([], "hi")
    assert reply is None and problem == beta25.SIGN_IN_AGAIN


@pytest.mark.parametrize("error", ["Function timed out (504)", "WORKER_LIMIT (546)",
                                   "Couldn't reach the JARVIS account server: The read operation timed out"])
def test_a_cut_off_call_says_it_took_too_long(monkeypatch, error):
    use(monkeypatch, FakeAccount(error=error))
    assert beta25.ask([], "hi") == (None, beta25.TOO_SLOW)


def test_the_limit_refusal_learns_when_more_come(monkeypatch):
    fake = use(monkeypatch, FakeAccount(error="You've used your 2 JARVIS 2.5 Lite requests. More in 2 hours. (429)"))
    fake.beta25_status = lambda: {"remaining": 0, "resets_at": "2099-01-01T12:00:00Z", "admin": False}
    beta25.ask([], "hi")
    assert "0 of 2 left" in beta25.status_line() and "more at" in beta25.status_line()


def test_status_before_any_question_and_for_admins(monkeypatch):
    assert "2 questions every 2 hours" in beta25.status_line()
    fake = use(monkeypatch, FakeAccount())
    fake.beta25_status = lambda: {"remaining": 1, "resets_at": "2099-01-01T12:00:00Z", "admin": False}
    assert "1 of 2 left" in beta25.refresh_status()
    fake.beta25_status = lambda: {"remaining": 2, "resets_at": None, "admin": True}
    assert "admin" in beta25.refresh_status()


def test_status_refresh_never_raises(monkeypatch):
    fake = use(monkeypatch, FakeAccount())

    def broken():
        raise account.AccountError("Couldn't reach the JARVIS account server: offline")

    fake.beta25_status = broken
    assert beta25.refresh_status() == beta25.status_line()


def test_a_window_that_has_ended_shows_the_full_allowance():
    beta25.LAST.update({"remaining": 0, "resets_at": "2000-01-01T00:00:00Z"})
    assert "2 of 2 left" in beta25.status_line()


class FakeServer:
    """Answers like Supabase: the first jarvis25 call says the token is dead, the refresh works."""

    def __init__(self, dead_first=True, refresh_error=None):
        self.token, self.calls, self.dead_first, self.refresh_error = "", [], dead_first, refresh_error

    def refresh(self, refresh_token):
        if self.refresh_error:
            raise account.AccountError(self.refresh_error)
        return {"access_token": "new", "refresh_token": "r2", "expires_in": 3600}

    def beta25(self, body, timeout=170):
        self.calls.append((self.token, body))
        if self.dead_first and len(self.calls) == 1:
            raise account.AccountError("Invalid JWT (401)")
        return {"reply": "ok", "remaining": 1}


def signed_in_account(monkeypatch, server):
    monkeypatch.setattr(account, "STATE", account.kit.Store("account-beta-test.json", {}))
    acct = account.Account(server)
    acct.state.update({"user_id": "u1", "data_key": "k", "share_usage": True, "access_token": "old",
                       "refresh_token": "r1", "expires_at": 9e12})
    return acct


def test_a_rejected_token_is_refreshed_and_tried_once_more(monkeypatch):
    server = FakeServer()
    acct = signed_in_account(monkeypatch, server)
    assert acct.ask_beta25([{"role": "user", "content": "hi"}])["reply"] == "ok"
    assert [token for token, _ in server.calls] == ["old", "new"]


def test_a_revoked_refresh_token_asks_to_sign_in_again(monkeypatch):
    server = FakeServer(refresh_error="Invalid Refresh Token: Refresh Token Not Found (400)")
    acct = signed_in_account(monkeypatch, server)
    with pytest.raises(account.AccountError) as caught:
        acct.ask_beta25([{"role": "user", "content": "hi"}])
    assert beta25._split(str(caught.value))[1] == 401


def test_chain_calls_in_lite25_use_mids_settings():
    brain = Brain()
    brain.set_mode("lite25")
    assert brain._chain_mode is modes.DEFAULT
    brain.set_mode("high")
    assert brain._chain_mode is modes.get("high")
