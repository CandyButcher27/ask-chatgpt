from types import SimpleNamespace

import pytest

import gpt_bridge


@pytest.mark.parametrize("keep_open, fails, kept", [(True, False, True), (False, False, False), (True, True, False)])
def test_tab_stays_open_only_after_a_finished_reply(tmp_path, monkeypatch, keep_open, fails, kept):
    closed = []
    url = "https://chatgpt.com/c/1"
    page = SimpleNamespace(url=url, locator=lambda s: SimpleNamespace(first=SimpleNamespace(click=lambda timeout: None)))

    class FakePlaywright:
        __enter__ = __exit__ = lambda self, *a: None

    def open_tab(tab, url):
        tab.id, tab.page, tab.owner = "t", page, gpt_bridge.try_lock("tab-t")

    def wait_reply(*args):
        if fails:
            raise gpt_bridge.BridgeError("limit")
        return "reply"

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "test")
    for name, value in {
        "PINS": tmp_path / "pins", "LOCKS": tmp_path / "locks", "sync_playwright": FakePlaywright, "load": lambda *a: None,
        "prepare": lambda *a: None, "wait_reply": wait_reply, "as_markdown": lambda page, cfg, text: text,
        "pin": lambda *a: None, "close_target": closed.append,
    }.items():
        monkeypatch.setattr(gpt_bridge, name, value)
    monkeypatch.setattr(gpt_bridge.Tab, "open", open_tab)

    if fails:
        with pytest.raises(gpt_bridge.BridgeError):
            gpt_bridge.ask("hi", target=url, keep_open=keep_open)
    else:
        assert gpt_bridge.ask("hi", target=url, keep_open=keep_open) == "reply"
    assert closed == ([] if kept else ["t"])
    # A leftover lock would make the next run close the tab.
    assert not (tmp_path / "locks/tab-t.lock").exists()
