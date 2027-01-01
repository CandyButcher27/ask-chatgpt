import json

import gpt_bridge
from stop_hook import final_text


def test_message_in_the_payload_wins(tmp_path):
    assert final_text({"last_assistant_message": " done ", "transcript_path": str(tmp_path / "none")}) == "done"


def test_claude_transcript_is_the_fallback(tmp_path):
    log = tmp_path / "t.jsonl"
    log.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "old way"}]}}), encoding="utf-8")
    assert final_text({"transcript_path": str(log)}) == "old way"


def test_nothing_to_send():
    assert final_text({"last_assistant_message": None, "transcript_path": None}) == ""


def test_each_codex_thread_has_its_own_chat(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "abc")
    assert gpt_bridge.pin_file("gpt").name == "gpt-abc.txt"
