import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
CDP_URL = "http://127.0.0.1:9222"
PROFILE = HERE / "chrome-cdp-profile"
CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
DOWNLOADS = HERE / "downloads"
SETTLE_ROUNDS = 3
SETTLE_INTERVAL = 1.5
REPLY_TIMEOUT = 300
TOOL_TIMEOUT = 600
RESEARCH_TIMEOUT = 3600
COLD_START_WAIT = 6

PROVIDERS = {
    "gpt": {
        "hosts": ("chatgpt.com", "chat.openai.com"),
        "new_chat": "https://chatgpt.com/",
        "chat_marker": "/c/",
        "target_file": HERE / "target.txt",
        "composer": '#prompt-textarea, div.ProseMirror[contenteditable="true"]',
        "send": '[data-testid="send-button"], button[aria-label="Send"]',
        "stop": '[data-testid="stop-button"]',
        "done": None,
        "confirm": None,
        "assistant": '[data-dil-message-id], [data-message-author-role="assistant"]',
        "text": None,
        "media_download": None,
        "tools_button": None,
    },
    "gemini": {
        "hosts": ("gemini.google.com",),
        "new_chat": "https://gemini.google.com/app",
        "chat_marker": "/app/",
        "target_file": HERE / "target_gemini.txt",
        "composer": "rich-textarea .ql-editor",
        "send": 'button[aria-label="Send message"]',
        "stop": 'button[aria-label="Stop response"]',
        "done": "message-actions",
        "confirm": "Start research",
        "assistant": "model-response",
        "text": "message-content",
        "media_download": 'button[aria-label="Download full size image"], button[aria-label="Download video"], button[aria-label="Download track"]',
        "tools_button": 'button[aria-label="Upload & tools"]',
    },
}
NEW_CHAT = PROVIDERS["gpt"]["new_chat"]


def settled(history, baseline=None):
    if len(history) < SETTLE_ROUNDS:
        return False
    tail = history[-SETTLE_ROUNDS:]
    if not tail[0] or tail[0] == baseline:
        return False
    return all(x == tail[0] for x in tail)


def pick_page(context_pages, hosts):
    for page in context_pages:
        if any(host in (page.url or "") for host in hosts):
            return page
    return None


def normalize_target(value, provider="gpt"):
    value = (value or "").strip()
    if not value:
        return None
    if value.startswith("http"):
        return value
    if provider == "gemini":
        return f"https://gemini.google.com/app/{value}"
    if value.startswith("g-p-"):
        return f"https://chatgpt.com/g/{value}/project"
    return f"https://chatgpt.com/c/{value}"


def pinned(provider="gpt"):
    f = PROVIDERS[provider]["target_file"]
    if f.exists():
        return f.read_text(encoding="utf-8").strip() or None
    return None


def pin(url, provider="gpt"):
    cfg = PROVIDERS[provider]
    if url and cfg["chat_marker"] in url:
        cfg["target_file"].write_text(url, encoding="utf-8")


def cdp_up():
    try:
        urllib.request.urlopen(CDP_URL + "/json/version", timeout=2)
        return True
    except OSError:
        return False


def ensure_chrome(start_url):
    if cdp_up():
        return False
    chrome = next((c for c in CHROME_PATHS if Path(c).exists()), None)
    if chrome is None:
        raise RuntimeError("Chrome not found; start it with start-chrome-cdp.bat")
    subprocess.Popen(
        [chrome, "--remote-debugging-port=9222", f"--user-data-dir={PROFILE}", start_url],
        creationflags=subprocess.DETACHED_PROCESS,
    )
    deadline = time.time() + 30
    while time.time() < deadline:
        if cdp_up():
            return True
        time.sleep(0.5)
    raise RuntimeError("CDP Chrome did not come up on 127.0.0.1:9222")


def type_multiline(page, text):
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if i:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def last_reply(page, cfg):
    turns = page.locator(cfg["assistant"])
    if turns.count() == 0:
        return ""
    last = turns.last.locator(cfg["text"]).first if cfg["text"] else turns.last
    return last.inner_text().strip() if not cfg["text"] or last.count() else ""


def snapshot(page, cfg):
    turns = page.locator(cfg["assistant"])
    if cfg["done"]:
        if not turns.count() or not turns.last.locator(cfg["done"]).count():
            return ""
    elif page.locator(cfg["stop"]).count():
        return ""
    text = last_reply(page, cfg)
    if cfg["media_download"]:
        n = turns.last.locator(cfg["media_download"]).count() if turns.count() else 0
        if n:
            text = f"{text}\n[{n} file(s)]".strip()
    return text


def pick_tool(page, cfg, tool):
    if not cfg["tools_button"]:
        raise RuntimeError("--tool is only supported for gemini")
    page.locator(cfg["tools_button"]).click()
    item = page.locator(".cdk-overlay-container button", has_text=tool).first
    if not item.is_visible():
        page.locator(".cdk-overlay-container button", has_text="More tools").first.click()
        item.wait_for(state="visible", timeout=5000)
    item.click()
    page.wait_for_timeout(1500)
    intro = page.locator(".cdk-overlay-container mat-dialog-container")
    if intro.count():
        intro.locator("button").last.click()
        page.wait_for_timeout(800)


def attach(page, cfg, files):
    if not cfg["tools_button"]:
        raise RuntimeError("--file is only supported for gemini")
    page.locator(cfg["tools_button"]).click()
    with page.expect_file_chooser(timeout=15000) as fc:
        page.locator(".cdk-overlay-container button", has_text="Upload files").first.click()
    fc.value.set_files([str(f) for f in files])
    page.wait_for_timeout(3000)


def attach_drive(page, cfg, names):
    if not cfg["tools_button"]:
        raise RuntimeError("--drive is only supported for gemini")
    for name in names:
        page.locator(cfg["tools_button"]).click()
        page.get_by_text("Add from Drive").first.click()
        picker = page.frame_locator('iframe[src*="docs.google.com/picker"]')
        box = picker.get_by_placeholder("Search in Drive or paste URL")
        box.fill(name)
        box.press("Enter")
        page.wait_for_timeout(4000)
        picker.locator('[role="option"][data-target="doc"]').first.click(position={"x": 5, "y": 5})
        picker.get_by_role("button", name=re.compile(r"^Insert")).click()
        page.wait_for_timeout(3000)


def keep(download, saved):
    DOWNLOADS.mkdir(exist_ok=True)
    dest = DOWNLOADS / download.suggested_filename
    download.save_as(dest)
    saved.append(dest)


def save_media(page, cfg):
    saved = []
    if not cfg["media_download"] or page.locator(cfg["assistant"]).count() == 0:
        return saved
    last = page.locator(cfg["assistant"]).last
    buttons = last.locator(cfg["media_download"])
    for i in range(buttons.count()):
        button = buttons.nth(i)
        with page.expect_download(timeout=60000) as d:
            button.click()
            if button.get_attribute("aria-label") == "Download track":
                page.locator(".cdk-overlay-container button", has_text="Audio only").first.click()
        keep(d.value, saved)
    export = page.locator("button:visible", has_text="Export")
    if last.locator("immersive-entry-chip").count() and export.count():
        export.first.click()
        page.wait_for_timeout(1000)
        item = page.get_by_text("Download code")
        if item.count() and item.last.is_visible():
            with page.expect_download(timeout=60000) as d:
                item.last.click()
            keep(d.value, saved)
        else:
            page.keyboard.press("Escape")
    return saved


def ask(text, timeout=None, target=None, provider="gpt", files=(), tool=None, images=None, drive=()):
    cfg = PROVIDERS[provider]
    if timeout is None:
        timeout = RESEARCH_TIMEOUT if tool and "research" in tool.lower() else TOOL_TIMEOUT if tool else REPLY_TIMEOUT
    launched = ensure_chrome(cfg["new_chat"])
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
        pages = [pg for ctx in browser.contexts for pg in ctx.pages]
        page = pick_page(pages, cfg["hosts"])
        if page is None:
            page = browser.contexts[0].new_page()
            page.goto(cfg["new_chat"], wait_until="domcontentloaded")

        page.bring_to_front()
        destination = normalize_target(target, provider) or pinned(provider)
        if destination and destination.split("?")[0].rstrip("/") != page.url.split("?")[0].rstrip("/"):
            page.goto(destination, wait_until="domcontentloaded")
            page.wait_for_selector(cfg["composer"], timeout=30000)
            if cfg["chat_marker"] in destination:
                try:
                    page.wait_for_selector(cfg["assistant"], timeout=30000)
                except Exception:
                    pass
            page.wait_for_timeout(1500)

        if launched:
            page.wait_for_timeout(COLD_START_WAIT * 1000)
        baseline = snapshot(page, cfg)

        page.wait_for_selector(cfg["composer"], timeout=30000)
        if tool:
            pick_tool(page, cfg, tool)
        if files:
            attach(page, cfg, files)
        if drive:
            attach_drive(page, cfg, drive)
        page.locator(cfg["composer"]).focus()
        type_multiline(page, text)
        page.wait_for_selector(cfg["send"], timeout=15000)
        page.click(cfg["send"])

        deadline = time.time() + timeout
        history = []
        while time.time() < deadline:
            page.wait_for_timeout(int(SETTLE_INTERVAL * 1000))
            if cfg["confirm"]:
                start = page.locator(cfg["assistant"]).last.get_by_role("button", name=cfg["confirm"])
                if start.count() and start.first.is_visible():
                    start.first.click()
                    history.clear()
                    continue
            history.append(snapshot(page, cfg))
            if settled(history, baseline):
                break

        reply = history[-1] if history else ""
        if not reply:
            raise RuntimeError(f"timed out waiting for a {provider} reply")
        pin(page.url, provider)
        if images is not None:
            images.extend(save_media(page, cfg))
        return reply


def selftest():
    assert not settled([])
    assert not settled(["a", "a"])
    assert not settled(["", "", ""])
    assert not settled(["a", "ab", "abc"])
    assert settled(["a", "abc", "abc", "abc"])
    assert not settled(["old", "old", "old"], "old")
    assert settled(["old", "new", "new", "new"], "old")
    assert normalize_target(None) is None
    assert normalize_target("  ") is None
    assert normalize_target("https://chatgpt.com/") == "https://chatgpt.com/"
    assert normalize_target("g-p-abc123") == "https://chatgpt.com/g/g-p-abc123/project"
    assert normalize_target("6a91-c1c4") == "https://chatgpt.com/c/6a91-c1c4"
    assert normalize_target("4c4bf4f26b71b7db", "gemini") == "https://gemini.google.com/app/4c4bf4f26b71b7db"
    print("ok")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if getattr(stream, "reconfigure", None):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = [a for a in sys.argv[1:]]
    if "--selftest" in args:
        selftest()
        sys.exit(0)

    provider = "gpt"
    if "--gemini" in args:
        args.remove("--gemini")
        provider = "gemini"

    def take(flag):
        values = []
        while flag in args:
            i = args.index(flag)
            values.append(args[i + 1])
            del args[i : i + 2]
        return values

    files = [Path(f).resolve() for f in take("--file")]
    drive = take("--drive")
    tool = (take("--tool") or [None])[0]
    target = (take("--target") or [None])[0]
    if "--new" in args:
        args.remove("--new")
        target = PROVIDERS[provider]["new_chat"]

    prompt = " ".join(args).strip() or sys.stdin.read().strip()
    if not prompt:
        print("usage: gpt_bridge.py [--gemini] [--new | --target <url|chatid>] [--file <path>]... [--drive <name|url>]... [--tool <name>] <text>")
        sys.exit(1)
    images = []
    print(ask(prompt, target=target, provider=provider, files=files, tool=tool, images=images, drive=drive))
    for f in images:
        print(f"saved: {f}")
