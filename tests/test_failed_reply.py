from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import gpt_bridge

NEW = gpt_bridge.PROVIDERS["gemini"]["new_chat"]
ERROR = "I'm having a hard time fulfilling your request. Can I help you with something else instead?"


@pytest.fixture
def gemini(tmp_path, monkeypatch):
    """Runs ask() against scripted replies: one text for each time the prompt is sent, "" for silence."""
    sent = []

    def run(*replies, **options):
        page = SimpleNamespace(
            url=f"{NEW}/abc", locator=lambda selector: SimpleNamespace(first=SimpleNamespace(click=lambda timeout: sent.append(selector)))
        )
        tab = SimpleNamespace(id="t", page=page, close=lambda *a: None)
        monkeypatch.setattr(gpt_bridge, "Tab", lambda p, url: tab)
        monkeypatch.setattr(
            gpt_bridge, "snapshot",
            lambda page, cfg: {"id": "1", "text": replies[max(0, len(sent) - 1)], "busy": not replies[max(0, len(sent) - 1)], "problem": None},
        )
        return gpt_bridge.ask("hi", provider="gemini", **{"target": NEW, **options})

    monkeypatch.setattr(gpt_bridge, "PINS", tmp_path)
    monkeypatch.setitem(gpt_bridge.PROVIDERS["gemini"], "target_file", tmp_path / "target.txt")
    monkeypatch.setattr(gpt_bridge, "LOCKS", tmp_path / "locks")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "test")
    monkeypatch.setattr(gpt_bridge, "sync_playwright", lambda: nullcontext())
    monkeypatch.setattr(gpt_bridge, "load", lambda *a: None)
    monkeypatch.setattr(gpt_bridge, "prepare", lambda *a: None)
    monkeypatch.setattr(gpt_bridge, "responds", lambda tab_id: True)
    monkeypatch.setattr(gpt_bridge, "as_markdown", lambda page, cfg, text: text)
    monkeypatch.setattr(gpt_bridge, "wait_reply", _without_confirm(gpt_bridge.wait_reply))
    monkeypatch.setattr(gpt_bridge, "SETTLE_INTERVAL", 0)
    monkeypatch.setattr(gpt_bridge, "SILENCE_TIMEOUT", 0.05)
    run.sent = sent
    return run


def _without_confirm(wait_reply):
    return lambda tab, cfg, *rest: wait_reply(tab, {**cfg, "confirm": None}, *rest)


def test_error_text_and_silence_are_asked_again(gemini):
    assert gemini(ERROR, "", "a real answer") == "a real answer"
    assert len(gemini.sent) == 3


def test_only_failures_are_an_error_and_never_a_reply(gemini):
    with pytest.raises(gpt_bridge.ReplyFailed, match="hard time"):
        gemini(*[ERROR] * gpt_bridge.SENDS)
    assert len(gemini.sent) == gpt_bridge.SENDS


def test_a_long_answer_that_starts_like_an_error_is_kept(gemini):
    answer = "Something went wrong in line 3: " + "the loop never ends. " * 20
    assert gemini(answer) == answer
    assert len(gemini.sent) == 1


def test_reading_never_sends(gemini):
    with pytest.raises(gpt_bridge.ReplyFailed):
        gemini(ERROR, read=True, target=f"{NEW}/abc")
    assert not gemini.sent


def test_a_busy_computer_is_waited_out_before_sending(gemini, monkeypatch):
    waits, working = [], gpt_bridge.prepare
    monkeypatch.setattr(gpt_bridge.time, "sleep", waits.append)

    def prepare(*args):
        if len([w for w in waits if w]) < 4:
            raise gpt_bridge.PlaywrightError("connect ETIMEDOUT 127.0.0.1:9222")
        return working(*args)

    monkeypatch.setattr(gpt_bridge, "prepare", prepare)
    assert gemini("a real answer") == "a real answer"
    assert [w for w in waits if w] == [5, 15, 30, 60]
    assert len(gemini.sent) == 1
