"""Copy code: the last fenced block, even when the reply was cut off mid-code."""

from __future__ import annotations

from ui import render


class _FakeText:
    """Just enough of a Tk text widget for render.insert."""

    def __init__(self):
        self.parts: list[str] = []

    def insert(self, _index, text, *_tags):
        self.parts.append(text)


COLORS = {}


def test_a_closed_block():
    blocks, cut_off = render.code_blocks("Here:\n```python\nprint('hi')\n```\nDone.")
    assert blocks == ["print('hi')"] and not cut_off


def test_two_blocks_the_last_is_copied():
    text = "One:\n```\na = 1\n```\nTwo:\n```js\nlet b = 2;\nb++;\n```"
    blocks, cut_off = render.code_blocks(text)
    assert blocks == ["a = 1", "let b = 2;\nb++;"] and not cut_off
    assert blocks[-1] == "let b = 2;\nb++;"


def test_an_unclosed_final_block_still_counts():
    text = "A snake game:\n```html\n<canvas id=\"c\"></canvas>\n<script>\nlet snake = [\n"
    blocks, cut_off = render.code_blocks(text)
    assert cut_off
    assert blocks == ['<canvas id="c"></canvas>\n<script>\nlet snake = [']


def test_closed_then_unclosed():
    text = "```\nfirst\n```\nthen\n```py\nsecond\n"
    blocks, cut_off = render.code_blocks(text)
    assert blocks == ["first", "second"] and cut_off


def test_no_fence_at_all():
    assert render.code_blocks("Just words, `inline` code only.") == ([], False)
    assert render.code_blocks("") == ([], False)


def test_an_empty_cut_off_fence_is_not_a_block():
    assert render.code_blocks("Sure:\n```html\n") == ([], False)


def test_the_language_tag_line_is_not_copied():
    blocks, _ = render.code_blocks("```html\n<p>hi</p>\n```")
    assert blocks == ["<p>hi</p>"]
    assert "html" not in blocks[0] and "```" not in blocks[0]


def test_crlf_replies():
    blocks, cut_off = render.code_blocks("```py\r\nx = 1\r\n```\r\n")
    assert blocks == ["x = 1"] and not cut_off


def test_the_renderer_gives_a_cut_off_block_copy_buttons():
    found = []
    box = _FakeText()
    render.insert(box, "Game:\n```html\n<canvas></canvas>\n<script>\n", COLORS,
                  on_code=lambda _tb, code, lang, label: found.append((code, lang, label)))
    assert found == [("<canvas></canvas>\n<script>", "html", "html")]
    assert "<canvas></canvas>" in "".join(box.parts)


def test_the_renderer_and_copy_agree_on_closed_blocks():
    found = []
    text = "```py\na = 1\n```\nand\n```\nb = 2\n```"
    render.insert(_FakeText(), text, COLORS, on_code=lambda _tb, code, *_: found.append(code))
    assert found == render.code_blocks(text)[0]


class _FakeApp:
    def __init__(self, reply: str):
        self._last_reply = reply
        self.clipboard = None

    def clipboard_clear(self):
        self.clipboard = ""

    def clipboard_append(self, text):
        self.clipboard += text

    def update_idletasks(self):
        pass


def _copy(reply: str, args: str = "code"):
    from ui.app import JarvisApp

    app = _FakeApp(reply)
    message = JarvisApp._copy_last(app, args)
    return message, app.clipboard


def test_copy_code_takes_the_last_closed_block():
    message, clip = _copy("```\na\n```\n```py\nb = 2\nc = 3\n```")
    assert clip == "b = 2\nc = 3"
    assert message.startswith("Copied the last code block —") and "cut off" not in message


def test_copy_code_takes_a_cut_off_block_and_says_so():
    message, clip = _copy("Snake:\n```html\n<!DOCTYPE html>\n<html>\n<body>\n")
    assert clip == "<!DOCTYPE html>\n<html>\n<body>"
    assert "cut off" in message and "3 lines" in message


def test_copy_code_with_no_block():
    message, clip = _copy("No code here.")
    assert message == "There's no code block in my last reply." and clip is None


def test_copy_reply_is_unchanged():
    message, clip = _copy("```py\nx\n", args="")
    assert clip == "```py\nx\n" and "last reply" in message
