from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import gpt_bridge


def test_signed_out_is_reported_without_retrying(tmp_path, monkeypatch):
    cfg = gpt_bridge.PROVIDERS["gpt"]
    opened = []

    def wait_for_selector(selector, timeout):
        if selector == cfg["composer"]:
            raise gpt_bridge.PlaywrightError("timeout")

    page = SimpleNamespace(
        url="https://chatgpt.com/",
        wait_for_selector=wait_for_selector,
        locator=lambda selector: SimpleNamespace(count=lambda: int(selector == cfg["login"])),
    )

    def tab(playwright, url):
        opened.append(url)
        return SimpleNamespace(page=page, launched=False, close=lambda: None)

    monkeypatch.setattr(gpt_bridge, "PINS", tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "test")
    monkeypatch.setattr(gpt_bridge, "sync_playwright", lambda: nullcontext())
    monkeypatch.setattr(gpt_bridge, "Tab", tab)

    with pytest.raises(gpt_bridge.SignedOut, match="--login"):
        gpt_bridge.ask("hi", target="https://chatgpt.com/")
    assert len(opened) == 1
