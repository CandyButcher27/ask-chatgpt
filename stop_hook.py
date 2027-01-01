import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
FLAG = HERE / "enabled.flag"
LOG = HERE / "last_reply.txt"
MIN_CHARS = 40


def last_assistant_text(transcript_path):
    text = ""
    with open(transcript_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") != "assistant":
                continue
            content = entry.get("message", {}).get("content", [])
            parts = [c.get("text", "") for c in content if c.get("type") == "text"]
            joined = "\n".join(p for p in parts if p.strip())
            if joined.strip():
                text = joined.strip()
    return text


def final_text(payload):
    # Codex and current Claude Code send the message itself; a Codex transcript has another format.
    if payload.get("last_assistant_message"):
        return payload["last_assistant_message"].strip()
    transcript = payload.get("transcript_path")
    if not transcript or not os.path.exists(transcript):
        return ""
    return last_assistant_text(transcript)


def newest_transcript(cwd):
    slug = str(Path(cwd).resolve()).replace(":", "-").replace("\\", "-")
    proj = Path.home() / ".claude" / "projects" / slug
    files = sorted(proj.glob("*.jsonl"), key=lambda f: f.stat().st_mtime)
    if not files:
        raise RuntimeError(f"no transcripts in {proj}")
    return files[-1]


def relay(cwd, target=None, provider="gpt"):
    import pyperclip

    from gpt_bridge import ask

    text = last_assistant_text(newest_transcript(cwd))
    if not text:
        raise RuntimeError("no assistant message found in transcript")
    reply = ask(text, target=target, provider=provider)
    LOG.write_text(reply, encoding="utf-8")
    pyperclip.copy(reply)
    return reply


def paste_into(window, reply):
    import pyautogui
    import pyperclip

    pyperclip.copy(reply)
    if window is not None:
        if window.isMinimized:
            window.restore()
        try:
            window.activate()
        except Exception:
            window.minimize()
            window.restore()
        time.sleep(0.8)
    pyautogui.hotkey("ctrl", "v")


def main():
    payload = json.loads(sys.stdin.read() or "{}")
    if payload.get("stop_hook_active"):
        return
    if not FLAG.exists():
        return

    text = final_text(payload)
    if len(text) < MIN_CHARS:
        return

    import pygetwindow as gw

    from gpt_bridge import ask

    origin = gw.getActiveWindow()
    reply = ask(text, timeout=240)
    LOG.write_text(reply, encoding="utf-8")

    if os.environ.get("GPT_BRIDGE_AUTOCONTINUE") == "1":
        print(json.dumps({"decision": "block", "reason": f"ChatGPT replied:\n\n{reply}"}))
        return

    paste_into(origin, f"ChatGPT replied:\n\n{reply}")


if __name__ == "__main__":
    if "--on" in sys.argv:
        FLAG.write_text("on", encoding="utf-8")
        print("gpt bridge ON")
    elif "--off" in sys.argv:
        FLAG.unlink(missing_ok=True)
        print("gpt bridge OFF")
    elif "--status" in sys.argv:
        print("ON" if FLAG.exists() else "OFF")
    elif "--relay" in sys.argv:
        from gpt_bridge import PROVIDERS

        provider = "gemini" if "--gemini" in sys.argv else "gpt"
        target = None
        if "--new" in sys.argv:
            target = PROVIDERS[provider]["new_chat"]
        elif "--target" in sys.argv:
            target = sys.argv[sys.argv.index("--target") + 1]
        print(relay(os.getcwd(), target, provider))
    else:
        try:
            main()
        except Exception as e:
            print(f"gpt bridge: {e}", file=sys.stderr)
            sys.exit(0)
