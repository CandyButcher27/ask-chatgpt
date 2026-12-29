import json

import anyio
import pytest
from mcp import Client

import mcp_server

STUB = """
import json, os, sys, time
from pathlib import Path
here = Path(__file__).parent
prompt = sys.stdin.buffer.read().decode("utf-8")
with open(here / "calls", "a", encoding="utf-8") as f:
    f.write(json.dumps([sys.argv[1:], prompt, os.environ["CLAUDE_CODE_SESSION_ID"]]) + "\\n")
if prompt == "hang":
    time.sleep(1.5)
    (here / "survived").touch()
if prompt == "fail":
    print("attempt 1 failed", file=sys.stderr)
    sys.exit("error: bridge refused")
print(json.dumps({"reply": prompt, "chat": "https://chatgpt.com/c/1", "files": []}, ensure_ascii=False))
"""


@pytest.fixture
def call(tmp_path, monkeypatch):
    stub = tmp_path / "stub.py"
    stub.write_text(STUB, encoding="utf-8")
    monkeypatch.setattr(mcp_server, "BRIDGE", stub)

    def run(tool, timeout=30, **arguments):
        async def go():
            async with Client(mcp_server.server) as client:
                with anyio.move_on_after(timeout):
                    return await client.call_tool(tool, arguments)

        return anyio.run(go)

    run.calls = lambda: [json.loads(x) for x in (tmp_path / "calls").read_text(encoding="utf-8").splitlines()]
    run.dir = tmp_path
    return run


def test_arguments_reach_the_bridge(call):
    prompt = "--read\nnaïve 🌱"
    result = call("ask_chatgpt", prompt=prompt, files=["C:\\a b.txt"], new_chat=True, think=True)
    assert result.structured_content == {"reply": prompt, "chat": "https://chatgpt.com/c/1"}
    call("ask_chatgpt", prompt="next")
    call("read_chatgpt", chat="6a91-c1c4")
    calls = call.calls()
    assert [c[0] for c in calls] == [
        ["--json", "--file", "C:\\a b.txt", "--new", "--think"],
        ["--json"],
        ["--json", "--read", "--target", "6a91-c1c4"],
    ]
    assert calls[0][1] == prompt
    assert {c[2] for c in calls} == {mcp_server.SESSION_ID}


def test_gemini_tools_use_gemini(call):
    call("ask_gemini", prompt="hi", files=["C:\\a.txt"], new_chat=True)
    call("read_gemini", chat="https://gemini.google.com/app/4c4b")
    assert [c[0] for c in call.calls()] == [
        ["--json", "--file", "C:\\a.txt", "--new", "--gemini"],
        ["--json", "--read", "--gemini", "--target", "https://gemini.google.com/app/4c4b"],
    ]


def test_gemini_refuses_other_sites(call):
    assert call("ask_gemini", prompt="x", chat="https://chatgpt.com/c/1").is_error
    assert not (call.dir / "calls").exists()


def test_bridge_error_becomes_tool_error(call):
    result = call("ask_chatgpt", prompt="fail")
    assert result.is_error
    assert result.content[0].text.endswith("bridge refused")
    assert "attempt 1" not in result.content[0].text


@pytest.mark.parametrize(
    "arguments",
    [
        {"prompt": " "},
        {"prompt": "x", "new_chat": True, "chat": "1"},
        {"prompt": "x", "files": ["a.txt"]},
        {"prompt": "x", "chat": "--new"},
        {"prompt": "x", "chat": "https://chatgpt.com.evil.example/c/1"},
    ],
)
def test_bad_input_starts_no_bridge(call, arguments):
    assert call("ask_chatgpt", **arguments).is_error
    assert not (call.dir / "calls").exists()


def test_cancelled_call_kills_the_bridge(call):
    async def wait():
        await anyio.sleep(1.5)

    assert call("ask_chatgpt", timeout=1, prompt="hang") is None
    assert call.calls()
    anyio.run(wait)
    assert not (call.dir / "survived").exists()
