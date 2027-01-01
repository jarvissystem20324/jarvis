"""17.0: the Live interpreter — hold Space and speak; the other language appears large and is read out."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from jarvis import i18n, interpreter, voice as voice_mod
from jarvis.interpreter import Line
from tests.test_gui import _display_available, app  # noqa: F401


class Brain:
    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def ask_once(self, prompt, **_kwargs):
        self.prompts.append(prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_each_language_goes_to_the_other():
    assert interpreter.translate(Brain("en|Good evening"), "İyi akşamlar") == Line("İyi akşamlar", "Good evening", "tr", "en")
    assert interpreter.translate(Brain("tr|İyi akşamlar"), "Good evening") == Line("Good evening", "İyi akşamlar", "en", "tr")


def test_an_answer_without_the_code_still_works():
    line = interpreter.translate(Brain("Good evening"), "İyi akşamlar")
    assert (line.translation, line.target) == ("Good evening", "en")
    assert interpreter.translate(Brain("İyi akşamlar"), "Good evening").target == "tr"     # Turkish letters say so


def test_a_bar_inside_the_text_is_kept():
    assert interpreter.translate(Brain("en|A | B"), "A | B").translation == "A | B"


def test_a_question_is_translated_not_answered():
    brain = Brain("en|What time is it?")
    interpreter.translate(brain, "Saat kaç?")
    assert "never answer it" in brain.prompts[0] and "Saat kaç?" in brain.prompts[0]


def test_silence_is_not_sent_to_be_written_down(monkeypatch):
    """Whisper invents sentences when it is given silence; on stage that would be read out loud."""
    voice = voice_mod.Voice.__new__(voice_mod.Voice)
    sent = []
    monkeypatch.setattr(voice, "_transcribe", lambda pcm: sent.append(pcm) or "Thank you for watching.", raising=False)
    import threading

    def hold(samples):
        voice._ptt_stop, voice._ptt_thread, voice._ptt_chunks = threading.Event(), None, [samples.astype(np.int16).tobytes()]
        return voice.stop_push_to_talk()

    assert hold(np.random.default_rng(1).normal(0, 20, 32000)) is None and sent == []
    speech = np.sin(np.arange(32000) / 8) * 4000
    assert hold(speech) == "Thank you for watching."


def test_the_command_opens_the_window(base, monkeypatch):
    from jarvis.assistant import Jarvis

    assert Jarvis().process("/interpreter").open_page == "interpreter"


class Voice:
    def __init__(self):
        self.heard, self.log, self.mic, self.error = "İyi akşamlar", [], True, None

    def start_push_to_talk(self):
        self.log.append("record")
        return self.mic

    def stop_push_to_talk(self):
        if self.error:
            raise self.error
        return self.heard

    def speak(self, text, block=False, language=None):
        self.log.append(("say", text, language))

    def stop(self, wait=True):
        self.log.append("quiet")

    def tts_available(self):
        return True


@pytest.fixture
def window(app, monkeypatch):  # noqa: F811
    from ui import interpreter as ui_interpreter

    # Without a mainloop a worker's result never reaches the window: run it on the spot (as in tests/test_gui.py).
    class Now:
        def __init__(self, target=None, args=(), **_):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(ui_interpreter, "threading", SimpleNamespace(Thread=Now))
    monkeypatch.setattr(ui_interpreter, "safe_after", lambda widget, callback: callback())
    monkeypatch.setattr(app.jarvis, "voice", Voice())
    monkeypatch.setattr(app.jarvis, "brain", Brain("en|Good evening"))
    win = ui_interpreter.InterpreterWindow(app)
    win.update()                                     # it gets its real size, then draws
    yield win
    win.close()


def speak(window):
    window.press()
    window.release()
    assert not window.busy


needs_display = pytest.mark.skipif(not _display_available(), reason="no display")


@needs_display
def test_what_was_said_appears_and_is_read_in_the_other_language(window):
    speak(window)
    assert window.lines == [Line("İyi akşamlar", "Good evening", "tr", "en")]
    assert window.shown("translation") == "Good evening" and window.shown("said") == "İyi akşamlar"
    assert window.app.jarvis.voice.log[-1] == ("say", "Good evening", "en")


@needs_display
@pytest.mark.parametrize("heard", [None, "", "   "])
def test_nothing_said_shows_a_hint_and_asks_no_ai(window, heard):
    window.app.jarvis.voice.heard = heard
    speak(window)
    assert "didn't hear" in window.status and window.app.jarvis.brain.prompts == [] and window.lines == []


@needs_display
def test_no_microphone_and_no_connection_say_so(window):
    window.app.jarvis.voice.mic = False
    window.press()
    assert "microphone" in window.status and not window.recording
    window.app.jarvis.voice.mic = True
    window.app.jarvis.brain.answer = RuntimeError("no connection")
    speak(window)
    assert "couldn't translate" in window.status and not window.busy


@needs_display
def test_space_held_down_records_once(window):
    for _ in range(5):
        window.press()
    assert window.app.jarvis.voice.log.count("record") == 1


@needs_display
def test_it_never_listens_while_it_speaks(window):
    speak(window)
    window.press()
    assert window.app.jarvis.voice.log[-2:] == ["quiet", "record"]


@needs_display
def test_the_voice_can_be_switched_off(window):
    window.toggle_voice()
    speak(window)
    assert not [x for x in window.app.jarvis.voice.log if x[0] == "say"]


@needs_display
def test_a_very_long_subtitle_still_fits(window):
    window.show(Line("a", "Bu çok uzun bir cümle ve hiç bitmiyor gibi görünüyor. " * 14, "en", "tr"))
    window.update()
    top, bottom = window.box("translation")
    assert top >= window.box("said")[1] and bottom <= window.box("hint")[0]


@needs_display
def test_closing_in_the_middle_is_quiet(window):
    window.press()
    window.close()
    window.release()
    assert window.app.jarvis.voice.log[-1] == "quiet"


@needs_display
def test_the_texts_are_turkish_in_the_turkish_window(window, monkeypatch):
    monkeypatch.setattr(i18n, "_current", "tr")
    window.app.jarvis.voice.heard = ""
    speak(window)
    assert "duyamadım" in window.status


@needs_display
def test_the_chat_opens_it_once(app):  # noqa: F811
    app.follow_page(SimpleNamespace(open_page="interpreter"))
    first = app.interpreter
    app.follow_page(SimpleNamespace(open_page="interpreter"))
    assert app.interpreter is first and first.winfo_exists()
    first.close()


def _silent_brain(monkeypatch):
    from jarvis.brain import Brain as RealBrain

    brain = RealBrain()
    monkeypatch.setattr(brain, "_chat_over_chain", lambda *a, **k: (None, "Every provider is busy."))
    return brain


def test_no_answer_is_an_error_and_never_a_translation(base, monkeypatch):
    from jarvis.brain import NoAnswer

    brain = _silent_brain(monkeypatch)
    with pytest.raises(NoAnswer, match="Every provider is busy"):
        interpreter.translate(brain, "Merhaba")
    assert brain.ask_once("hi") == "Every provider is busy."            # as before, for everyone else


def test_translate_in_the_chat_says_what_went_wrong_and_reads_nothing(base, monkeypatch):
    from jarvis.assistant import Jarvis

    jarvis = Jarvis()
    said = []
    monkeypatch.setattr(jarvis, "brain", _silent_brain(monkeypatch))
    monkeypatch.setattr(jarvis.voice, "speak", lambda *a, **k: said.append(a))
    jarvis._translate_to = "tr"
    assert jarvis.translate_line("Hello") == "Every provider is busy." and said == []


@needs_display
def test_the_window_never_reads_an_error_out(window, monkeypatch):
    window.app.jarvis.brain = _silent_brain(monkeypatch)
    speak(window)
    assert "couldn't translate" in window.status and window.lines == []
    assert not [x for x in window.app.jarvis.voice.log if x[0] == "say"]


# --- found by the review --------------------------------------------------------------------------------------------

def test_the_wrong_language_code_is_put_right():
    """Some models answer with the code of what was said; the wrong voice would read it."""
    assert interpreter.translate(Brain("tr|Good evening"), "İyi akşamlar").target == "en"
    assert interpreter.translate(Brain("en|İyi akşamlar"), "Good evening").target == "tr"
    brain = Brain("en|x")
    interpreter.translate(brain, "y")
    assert "the language you translated into" in brain.prompts[0]


class _Stream:
    """A microphone: `fails` can't be opened; otherwise endless quiet noise."""
    fails = False

    def __init__(self, **_):
        if self.fails:
            raise OSError("Error opening InputStream: access denied")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, n):
        import time
        time.sleep(0.01)
        return np.full((n, 1), 3000, dtype=np.int16), False


@pytest.fixture
def real_voice(base, monkeypatch):
    monkeypatch.setattr(voice_mod, "sd", SimpleNamespace(InputStream=_Stream, stop=lambda: None), raising=False)   # no sound on CI
    voice = voice_mod.Voice()
    voice._mic_ok = True
    monkeypatch.setattr(voice, "_transcribe", lambda pcm: "heard", raising=False)
    return voice


def test_a_microphone_that_is_not_allowed_is_an_error_and_not_silence(real_voice, monkeypatch):
    import time

    monkeypatch.setattr(_Stream, "fails", True)
    assert real_voice.start_push_to_talk()
    time.sleep(0.1)
    with pytest.raises(voice_mod.MicrophoneError):
        real_voice.stop_push_to_talk()
    monkeypatch.setattr(_Stream, "fails", False)
    assert real_voice.start_push_to_talk()                              # and the next press works
    time.sleep(0.6)
    assert real_voice.stop_push_to_talk() == "heard"


def test_a_microphone_connected_later_is_found(real_voice, monkeypatch):
    real_voice._mic_ok = False
    monkeypatch.setattr(real_voice, "_probe_mic", lambda: True, raising=False)
    monkeypatch.setattr(voice_mod, "_refresh_devices", lambda: None, raising=False)
    assert real_voice.start_push_to_talk()
    real_voice.cancel_push_to_talk()


def test_recording_starts_at_once_while_a_sentence_is_still_being_fetched(real_voice, monkeypatch):
    import threading
    import time

    gate, played = threading.Event(), []
    monkeypatch.setattr(real_voice, "_speak_neural", lambda text, language=None: gate.wait(5) and False, raising=False)
    monkeypatch.setattr(real_voice, "_speak_offline", lambda text: played.append(text), raising=False)
    real_voice._openai_tts_ok = real_voice._pollinations_tts_ok = False
    real_voice.speak("old sentence")
    began = time.time()
    assert real_voice.start_push_to_talk()
    assert time.time() - began < 0.3
    real_voice.cancel_push_to_talk()
    real_voice.speak("new sentence")
    gate.set()
    time.sleep(0.4)
    assert played == ["new sentence"]                                   # the old one never comes back


@needs_display
def test_the_window_names_the_microphone_when_it_is_not_allowed(window):
    window.app.jarvis.voice.error = voice_mod.MicrophoneError("access denied")
    speak(window)
    assert "microphone" in window.status and window.lines == []


@needs_display
def test_hands_free_is_switched_off_first(app):  # noqa: F811
    switched = []
    app._handsfree_on = True
    app._set_handsfree = lambda on: switched.append(on) or setattr(app, "_handsfree_on", on)
    app.open_interpreter()
    assert switched == [False]
    app.interpreter.close()


@needs_display
def test_a_slow_answer_can_be_left_behind(window, monkeypatch):
    from ui import interpreter as ui_interpreter

    started = []

    class Later:
        def __init__(self, target=None, args=(), **_):
            self.run = lambda: target(*args)

        def start(self):
            started.append(self.run)

    monkeypatch.setattr(ui_interpreter, "threading", SimpleNamespace(Thread=Later))
    window.press()
    window.release()
    window.press()
    assert not window.recording and "Translating" in window.status      # a second press right away changes nothing
    window._slow(window.turn)
    assert "Hold Space" in window.status
    window.press()
    assert window.recording
    started[0]()                                                        # the old answer arrives now
    assert window.lines == [] and window.recording
    window.release()
    started[-1]()
    assert [line.translation for line in window.lines] == ["Good evening"]


@needs_display
def test_a_very_long_sentence_is_sent_and_not_cut_off_silently(window):
    window.press()
    window._full(window.turn)
    assert not window.recording and window.lines and window.lines[0].translation == "Good evening"
