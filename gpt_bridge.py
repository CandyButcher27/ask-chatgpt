import json
import msvcrt
import os
import re
import runpy
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
# A checkout keeps its login and state next to the code. An installed package cannot: uvx replaces its folder.
DATA = HERE if (HERE / "pyproject.toml").exists() else Path.home() / "AppData/Local/ask-chatgpt"
CDP_PORT = 9222
CDP_URL = f"http://127.0.0.1:{CDP_PORT}"
PROFILE = DATA / "chrome-cdp-profile"
CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
# Chrome exits when its last tab closes, so this tab stays open between runs.
KEEP_ALIVE = "data:text/html,<title>GPT%20bridge</title><h2>GPT%20bridge:%20keep%20this%20tab%20open</h2>"
DOWNLOADS = DATA / "downloads"
LOCKS = DATA / "locks"
PINS = DATA / "pins"
SETTLE_ROUNDS = 3
SETTLE_INTERVAL = 1.5
REPLY_TIMEOUT = 600
TOOL_TIMEOUT = 600
RESEARCH_TIMEOUT = 3600
COLD_START_WAIT = 6
# A loaded machine needs 30-75 s to show the ChatGPT composer.
LOAD_TIMEOUT = 90
SIGNED_OUT_GRACE = 10
PROBE_TIMEOUT = 20
QUEUE_TIMEOUT = 300
UPLOAD_TIMEOUT = 180
ATTEMPTS = 3
# With little free memory, connections to the local Chrome time out for a minute or so.
# Quick retries all fall into the same bad spell, so each wait is longer than the one before.
OPEN_WAITS = (5, 15, 30, 60)
# ChatGPT shows this button inside a reply it has not managed to render yet.
RENDER_STALLED = "Reload response"
STALLED_ROUNDS = 15
# Gemini often answers with one of these sentences, or with nothing at all, and the same prompt then works.
FAILED_REPLY = re.compile(
    r"(sorry, )?(i'm having a hard time fulfilling|i (seem to be encountering|encountered|am encountering) an error|something went wrong)", re.I
)
SILENCE_TIMEOUT = 420
# 3 of 9 long prompts failed on 2026-12-31, so three tries would still lose about one call in 27.
SENDS = 5
ASK_AGAIN_FOR = 1500

PROVIDERS = {
    "gpt": {
        "new_chat": "https://chatgpt.com/",
        "chat_marker": "/c/",
        "target_file": DATA / "target.txt",
        "composer": '#prompt-textarea, div.ProseMirror[contenteditable="true"]',
        "send": '[data-testid="send-button"], button[aria-label="Send"]',
        "stop": '[data-testid="stop-button"], button[aria-label^="Stop"]',
        "done": None,
        "confirm": None,
        "assistant": '[data-dil-message-id], [data-message-author-role="assistant"]',
        "text": None,
        "media_download": None,
        "tools_button": None,
        "file_input": 'input[type="file"][aria-label="Attach files"]',
        "copy": 'button[aria-label="Copy"]',
        "user": 'button[aria-label="Copy message"]',
        "think": 'button[aria-pressed]:has-text("Think")',
        "models": None,
        "login": 'button:visible:text-is("Log in")',
    },
    "gemini": {
        "new_chat": "https://gemini.google.com/app",
        "chat_marker": "/app/",
        "target_file": DATA / "target_gemini.txt",
        "composer": '[data-test-id="prompt-input"]',
        "send": 'button[aria-label="Send message"]',
        "stop": 'button[aria-label="Stop response"]',
        "done": '[data-turn-status="settled"] [data-model-response-turn-id]',
        "confirm": "Start research",
        "assistant": 'section[data-test-id="model-response"]',
        "text": "[data-model-response-turn-id]",
        "media_download": 'button[aria-label="Download full size image"], button[aria-label="Download video"], button[aria-label="Download track"]',
        "tools_button": 'button[aria-label^="Open input menu"]',
        "file_input": 'input[type="file"][multiple]',
        "copy": 'button[aria-label="Copy response"]',
        "user": None,
        "think": None,
        "models": '[data-test-id="bard-mode-menu-button"]',
        "login": None,
    },
}

SNAPSHOT_JS = """cfg => {
    const turns = document.querySelectorAll(cfg.assistant);
    const last = turns[turns.length - 1];
    const failed = /too many requests|too quickly|rate limit|limit reached|reached (your|our) .*limit|temporarily unavailable|something went wrong|failed to generate|try again later|unusual activity|verify you are human|network error/i;
    const after = el => !last || (last.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
    const retries = [...document.querySelectorAll("button")]
        .filter(b => after(b) && /^(retry|try again)$/i.test(b.innerText.trim())).map(b => b.parentElement);
    const problem = [...document.querySelectorAll('[role="alert"], [role="dialog"]'), ...retries]
        .filter(el => el.checkVisibility() && !(last && last.contains(el)))
        .map(el => el.innerText.replace(/\\s+/g, " ").trim()).find(t => failed.test(t)) || null;
    if (!last) return {id: null, text: "", busy: true, problem};
    const unanswered = cfg.user && [...document.querySelectorAll(cfg.user)].some(after);
    const body = cfg.text ? last.querySelector(cfg.text) : last;
    const media = cfg.media_download ? last.querySelectorAll(cfg.media_download).length : 0;
    let text = body ? body.innerText.trim() : "";
    if (media) text = `${text}\\n[${media} file(s)]`.trim();
    return {
        id: last.dataset.dilMessageId || last.dataset.messageId || body?.dataset.modelResponseTurnId || String(turns.length),
        text,
        busy: unanswered || (cfg.done ? !last.querySelector(cfg.done) : !!document.querySelector(cfg.stop)),
        problem,
    };
}"""

# Presses the reply's Copy button with the clipboard calls swapped out, which yields Markdown
# without touching the real clipboard.
COPY_JS = """async cfg => {
    const last = [...document.querySelectorAll(cfg.assistant)].pop();
    // Gemini keeps the button inside the reply; in ChatGPT the ones inside belong to code blocks.
    const button = (cfg.text && last.querySelector(cfg.copy)) || [...document.querySelectorAll(cfg.copy)]
        .find(b => !last.contains(b) && last.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    if (!button) return "";
    let copied = "";
    const clipboard = navigator.clipboard;
    clipboard.writeText = async text => { copied = text; };
    clipboard.write = async items => {
        for (const item of items)
            if (item.types.includes("text/plain")) copied = await (await item.getType("text/plain")).text();
    };
    document.execCommand = () => false;
    button.click();
    for (let i = 0; i < 50 && !copied; i++) await new Promise(r => setTimeout(r, 100));
    return copied.trim();
}"""


USAGE = """usage: ask-chatgpt [--gemini] [--json] [--new | --target <url|chatid>] [--file <path>]... [--tool <name>] [--think] [--keep-open] <text>
       ask-chatgpt --read [--target <url|chatid>]
       ask-chatgpt --login    sign in to ChatGPT once
       ask-chatgpt --mcp      run the MCP server on stdio"""


class BridgeError(RuntimeError):
    pass


class ChatMissing(BridgeError):
    pass


class SignedOut(BridgeError):
    pass


class NotOffered(BridgeError):
    pass


class ReplyFailed(BridgeError):
    pass


def try_lock(name):
    LOCKS.mkdir(parents=True, exist_ok=True)
    f = open(LOCKS / f"{name}.lock", "a+b")
    f.seek(0)
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def wait_lock(name, timeout=QUEUE_TIMEOUT):
    deadline = time.time() + timeout
    while True:
        f = try_lock(name)
        if f:
            return f
        if time.time() > deadline:
            raise BridgeError(f"another bridge run held '{name}' for over {timeout}s")
        time.sleep(0.5)


def settled(history):
    tail = history[-SETTLE_ROUNDS:]
    return len(tail) == SETTLE_ROUNDS and bool(tail[0]) and all(x == tail[0] for x in tail)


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


def pin_file(provider):
    session = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")
    if session:
        return PINS / f"{provider}-{session}.txt"
    return PROVIDERS[provider]["target_file"]


def is_chat(url, cfg):
    # ChatGPT shows a temporary /c/local-chatgpt... URL until the server assigns the real one.
    return cfg["chat_marker"] in url and "/c/local-" not in url


def pinned(provider="gpt"):
    f = pin_file(provider)
    if f.exists():
        return f.read_text(encoding="utf-8").strip() or None
    return None


def pin(url, provider="gpt"):
    if is_chat(url, PROVIDERS[provider]):
        PINS.mkdir(exist_ok=True)
        for f in {pin_file(provider), PROVIDERS[provider]["target_file"]}:
            f.write_text(url, encoding="utf-8")


def cdp(path, method="GET"):
    request = urllib.request.Request(CDP_URL + path, method=method)
    with urllib.request.urlopen(request, timeout=10) as r:
        return r.read().decode("utf-8")


def cdp_up():
    try:
        cdp("/json/version")
        return True
    except OSError:
        return False


def ensure_chrome():
    if cdp_up():
        return False
    chrome = next((c for c in CHROME_PATHS if Path(c).exists()), None)
    if chrome is None:
        raise BridgeError("Chrome not found; install Google Chrome")
    subprocess.Popen(
        [
            chrome,
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={PROFILE}",
            # A new profile otherwise opens on Chrome's own sign-in page, which ChatGPT does not need.
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling",
            KEEP_ALIVE,
        ],
        creationflags=subprocess.DETACHED_PROCESS,
    )
    deadline = time.time() + LOAD_TIMEOUT
    while time.time() < deadline:
        if cdp_up():
            return True
        time.sleep(0.5)
    raise BridgeError(f"CDP Chrome did not come up on 127.0.0.1:{CDP_PORT}")


def close_target(target_id):
    try:
        cdp(f"/json/close/{target_id}")
    except OSError:
        pass


def responds(target_id):
    # Raw socket on purpose: Playwright calls on a frozen renderer can block forever.
    payload = b'{"id":1,"method":"Runtime.evaluate","params":{"expression":"1"}}'
    try:
        with socket.create_connection(("127.0.0.1", CDP_PORT), timeout=PROBE_TIMEOUT) as s:
            s.sendall(
                f"GET /devtools/page/{target_id} HTTP/1.1\r\nHost: 127.0.0.1:{CDP_PORT}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
            )
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    return False
                buf += chunk
            s.sendall(bytes([0x81, 0x80 | len(payload)]) + bytes(4) + payload)
            while b'"id":1' not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    return False
                buf += chunk
            return True
    except OSError:
        return False


def drop_lock(target_id):
    try:
        (LOCKS / f"tab-{target_id}.lock").unlink(missing_ok=True)
    except PermissionError:
        pass  # another run is checking it and removes it itself


def open_pages():
    return [t for t in json.loads(cdp("/json/list")) if t["type"] == "page"]


def clean_tabs():
    for f in LOCKS.glob("tab-*.lock"):
        held = try_lock(f.stem)
        if held:
            target_id = f.stem.removeprefix("tab-")
            close_target(target_id)
            held.close()
            drop_lock(target_id)

    pages = open_pages()
    idle = [t for t in pages if not (LOCKS / f"tab-{t['id']}.lock").exists()]
    blank = [t for t in idle if t["url"] == "about:blank"]
    if len(blank) == len(idle):
        cdp("/json/new?" + urllib.parse.quote(KEEP_ALIVE), "PUT")
    for t in blank:
        close_target(t["id"])
    if pages:
        # Playwright attaches to every tab on connect, so one frozen tab blocks every run.
        with ThreadPoolExecutor(len(pages)) as pool:
            alive = list(pool.map(lambda t: responds(t["id"]), pages))
        if not all(alive):
            still_open = {t["id"] for t in open_pages()}
            for t, ok in zip(pages, alive):
                if not ok and t["id"] in still_open:
                    print(f"closing frozen tab {t['url']}", file=sys.stderr)
                    close_target(t["id"])


class Tab:
    def __init__(self, playwright, url):
        self.playwright = playwright
        self.id = self.owner = None
        self.open(url)

    def open(self, url):
        startup = wait_lock("browser")
        try:
            self.launched = ensure_chrome()
            clean_tabs()
            browser = self.playwright.chromium.connect_over_cdp(CDP_URL, timeout=60000)
            session = browser.new_browser_cdp_session()
            with browser.contexts[0].expect_page(timeout=LOAD_TIMEOUT * 1000) as opened:
                # new_page() would show a blank tab and pull Chrome to the front.
                self.id = session.send("Target.createTarget", {"url": url, "background": True})["targetId"]
            self.page = opened.value
            self.owner = wait_lock(f"tab-{self.id}")
        finally:
            startup.close()

    def close(self, keep_open=False):
        if self.owner:
            if not keep_open:
                close_target(self.id)
            self.owner.close()
            self.owner = None
            drop_lock(self.id)


def snapshot(page, cfg):
    return page.evaluate(SNAPSHOT_JS, {k: cfg[k] for k in ("assistant", "text", "media_download", "done", "stop", "user")})


def as_markdown(page, cfg, text):
    if not cfg["copy"]:
        return text
    try:
        return page.evaluate(COPY_JS, {k: cfg[k] for k in ("assistant", "copy", "text")}) or text
    except PlaywrightError:
        return text


def load(tab, cfg, url):
    page = tab.page
    try:
        page.wait_for_selector(", ".join(filter(None, (cfg["composer"], cfg["login"]))), timeout=LOAD_TIMEOUT * 1000)
        signed_out = cfg["login"] and page.locator(cfg["login"]).count()
        page.wait_for_selector(cfg["composer"], timeout=(SIGNED_OUT_GRACE if signed_out else LOAD_TIMEOUT) * 1000)
    except PlaywrightError:
        if cfg["login"] and page.locator(cfg["login"]).count():
            raise SignedOut(f"not signed in to ChatGPT; run ask-chatgpt with --login, sign in, then ask again (profile: {PROFILE})") from None
        seen = " ".join(page.locator("body").inner_text(timeout=5000).split())[:300]
        raise BridgeError(f"no message box at {page.url}; page shows: {seen!r}") from None
    if is_chat(url, cfg):
        deadline = time.time() + LOAD_TIMEOUT
        while not page.locator(cfg["assistant"]).count():
            if not is_chat(page.url, cfg):
                raise ChatMissing(f"chat {url} does not exist or is not yours; use --new or another --target")
            if time.time() > deadline:
                raise BridgeError(f"messages of {url} did not load in {LOAD_TIMEOUT}s")
            page.wait_for_timeout(500)
    page.wait_for_timeout((COLD_START_WAIT if tab.launched else 1.5) * 1000)


def type_multiline(page, text):
    for i, line in enumerate(text.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def write_prompt(page, cfg, text):
    composer = page.locator(cfg["composer"]).first
    composer.focus()
    # Sites restore unsent drafts, which would otherwise be sent along with this prompt.
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    type_multiline(page, text)
    page.wait_for_timeout(500)
    typed = len("".join(composer.inner_text().split()))
    expected = len("".join(text.split()))
    if typed < expected * 0.9:
        raise BridgeError(f"message box holds {typed} of {expected} characters")


def pick_tool(page, cfg, tool):
    if not cfg["tools_button"]:
        raise NotOffered("--tool is only supported for gemini")
    page.locator(cfg["tools_button"]).first.click()
    items = page.locator('[role="menuitemcheckbox"]:visible')
    items.first.wait_for(timeout=10000)
    if not items.filter(has_text=tool).count():
        # Script clicks, because the submenu closes under a real mouse pointer.
        page.locator('[role="menuitem"]:visible', has_text="More tools").first.evaluate("item => item.click()")
        page.wait_for_timeout(1500)
    if not items.filter(has_text=tool).count():
        # Each label starts with its icon's name.
        names = [" ".join(label.split()[1:]) for label in items.all_inner_texts()]
        raise NotOffered(f"Gemini offers no tool {tool!r}, only: {', '.join(names)}")
    items.filter(has_text=tool).first.evaluate("item => item.click()")
    page.wait_for_timeout(1500)


def attach(page, cfg, files):
    chips = page.locator('button[aria-label^="Remove "]')
    page.locator(cfg["file_input"]).first.set_input_files([str(f) for f in files])
    deadline = time.time() + UPLOAD_TIMEOUT
    while chips.count() < len(files) or page.locator('[aria-label^="Uploading"]').count():
        if time.time() > deadline:
            problem = snapshot(page, cfg)["problem"]
            raise BridgeError(f"upload not finished in {UPLOAD_TIMEOUT}s" + (f": {problem}" if problem else ""))
        page.wait_for_timeout(500)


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


def turn_on_thinking(page, cfg):
    if not cfg["think"]:
        raise BridgeError("--think is only supported for ChatGPT")
    button = page.locator(cfg["think"]).first
    if button.get_attribute("aria-pressed", timeout=15000) != "true":
        button.click(timeout=10000)
        page.locator(cfg["think"] + '[aria-pressed="true"]').first.wait_for(timeout=10000)


def pick_strongest_model(page, cfg):
    # Gemini lists models and thinking levels from weakest to strongest. Models the account cannot
    # use are not radio items, so the last radio item is the strongest one available.
    menus = page.locator('[role="menu"]:visible')
    models = page.locator('[role="menuitemradio"][data-test-id^="bard-mode-option-"]')
    levels = page.locator('[role="menu"][data-nested] [role="menuitemradio"]')
    # Each choice closes the menu, so reopen it until both are seen to be set.
    # Script clicks, because the submenu moves and closes under a real mouse pointer.
    for _ in range(4):
        page.locator(cfg["models"]).first.click(timeout=15000)
        models.first.wait_for(timeout=10000)
        choice = models.last
        if choice.get_attribute("aria-checked") == "true":
            submenu = page.locator('[role="menu"] [role="menuitem"][aria-haspopup="menu"]')
            if submenu.count():
                submenu.last.evaluate("item => item.click()")
                levels.first.wait_for(timeout=10000)
                choice = levels.last
        chosen = choice.get_attribute("aria-checked") == "true"
        if not chosen:
            choice.evaluate("item => item.click()")
        for _ in range(5):
            page.wait_for_timeout(400)
            if not menus.count():
                break
            page.keyboard.press("Escape")
        if chosen:
            return
    raise BridgeError("could not select Gemini's strongest model")


def prepare(page, cfg, text, files, tool, think):
    if cfg["models"]:
        pick_strongest_model(page, cfg)
    if think:
        turn_on_thinking(page, cfg)
    if tool:
        pick_tool(page, cfg, tool)
    if files:
        attach(page, cfg, files)
    write_prompt(page, cfg, text)
    page.wait_for_selector(cfg["send"], timeout=LOAD_TIMEOUT * 1000)
    return snapshot(page, cfg)["id"]


def wait_reply(tab, cfg, baseline, timeout, on_chat=lambda url: None):
    deadline = time.time() + timeout
    history = []
    url = tab.page.url
    recoveries = stalled = problems = 0
    silent_until = time.time() + SILENCE_TIMEOUT if cfg["models"] else None
    while time.time() < deadline:
        time.sleep(SETTLE_INTERVAL)
        try:
            if not responds(tab.id):
                raise PlaywrightError("tab stopped responding")
            if cfg["confirm"]:
                start = tab.page.locator(cfg["assistant"]).last.get_by_role("button", name=cfg["confirm"])
                if start.count() and start.first.is_visible():
                    start.first.click(timeout=10000)
                    history.clear()
                    continue
            now = snapshot(tab.page, cfg)
            url = tab.page.url
            on_chat(url)
            stalled = stalled + 1 if now["text"].endswith(RENDER_STALLED) else 0
            if stalled > STALLED_ROUNDS:
                raise PlaywrightError("reply did not render")
        except PlaywrightError as e:
            # The prompt is already sent, so reopen the chat and read; never send twice.
            recoveries += 1
            if not is_chat(url, cfg) or recoveries > ATTEMPTS:
                raise BridgeError(f"lost the tab after sending ({e.message.splitlines()[0]}); chat: {url}") from None
            print(f"tab lost after sending, reopening {url}", file=sys.stderr)
            tab.close()
            time.sleep(OPEN_WAITS[recoveries - 1])
            try:
                tab.open(url)
                load(tab, cfg, url)
            except (PlaywrightError, BridgeError):
                pass
            history.clear()
            stalled = 0
            continue
        fresh = now["text"] and not stalled and now["id"] != baseline and not now["busy"]
        history.append(now["text"] if fresh else None)
        if settled(history):
            if cfg["models"] and len(now["text"]) < 300 and FAILED_REPLY.match(now["text"]):
                raise ReplyFailed(f"{now['text']!r} instead of an answer; chat: {url}")
            return now["text"]
        if now["text"] and now["id"] != baseline:
            silent_until = None
        if silent_until and time.time() > silent_until:
            raise ReplyFailed(f"no word of a reply within {SILENCE_TIMEOUT}s; chat: {url}")
        problems = problems + 1 if now["problem"] and not fresh else 0
        if problems >= SETTLE_ROUNDS:
            raise BridgeError(f"site reported: {now['problem'][:300]}; chat: {url}")
    raise BridgeError(f"no finished reply within {timeout}s; fetch it later with: --read --target {url}")


def watchdog(seconds):
    def expire():
        print(f"error: bridge stuck for {seconds}s, giving up", file=sys.stderr, flush=True)
        os._exit(1)

    timer = threading.Timer(seconds, expire)
    timer.daemon = True
    timer.start()
    return timer


def ask(text, timeout=None, target=None, provider="gpt", files=(), tool=None, images=None, read=False, think=False, chat_url=None, keep_open=False):
    cfg = PROVIDERS[provider]
    for f in files:
        if not Path(f).is_file():
            raise BridgeError(f"no such file: {f}")
    if timeout is None:
        timeout = RESEARCH_TIMEOUT if tool and "research" in tool.lower() else TOOL_TIMEOUT if tool else REPLY_TIMEOUT
    url = normalize_target(target, provider) or pinned(provider) or cfg["new_chat"]
    if read and not is_chat(url, cfg):
        raise BridgeError("no chat to read yet: pass --target <url|chatid>")
    if url == cfg["new_chat"]:
        # If this run is cut off, --read must find no chat rather than the previous one's reply.
        pin_file(provider).unlink(missing_ok=True)
    chat = wait_lock("chat-" + re.sub(r"\W+", "-", url.split("?")[0])[-80:], timeout) if is_chat(url, cfg) else None
    tab = None
    finished = False
    # Playwright calls on a renderer that freezes mid-call never return, so cap the whole run.
    guard = watchdog(SENDS * (timeout + (len(OPEN_WAITS) + 1) * (QUEUE_TIMEOUT + 3 * LOAD_TIMEOUT)))
    try:
        with sync_playwright() as p:
            try:
                started = time.monotonic()
                for sends in range(1, SENDS + 1):
                    for attempt in range(1, len(OPEN_WAITS) + 2):
                        try:
                            tab = Tab(p, url)
                            load(tab, cfg, url)
                            baseline = None if read else prepare(tab.page, cfg, text, files, tool, think)
                            break
                        except (PlaywrightError, BridgeError) as e:
                            if tab:
                                tab.close()
                                tab = None
                            if attempt > len(OPEN_WAITS) or isinstance(e, (ChatMissing, SignedOut, NotOffered)):
                                raise
                            print(f"attempt {attempt} failed before sending: {str(e).splitlines()[0]}", file=sys.stderr)
                            time.sleep(OPEN_WAITS[attempt - 1])
                    if not read:
                        tab.page.locator(cfg["send"]).first.click(timeout=30000)
                    try:
                        # Pinned while waiting, so --read finds the right chat after a timeout or a kill.
                        reply = wait_reply(tab, cfg, baseline, timeout, lambda url: url == pinned(provider) or pin(url, provider))
                        break
                    except ReplyFailed as e:
                        # Asking twice is safe here: the site gave up on this prompt.
                        if read or sends == SENDS or time.monotonic() - started > ASK_AGAIN_FOR:
                            raise
                        print(f"{provider} failed, asking again ({sends + 1} of {SENDS}): {e}", file=sys.stderr)
                        tab.close()
                        tab = None
                reply = as_markdown(tab.page, cfg, reply)
                pin(tab.page.url, provider)
                if chat_url is not None:
                    chat_url.append(tab.page.url)
                if images is not None:
                    images.extend(save_media(tab.page, cfg))
                finished = True
                return reply
            finally:
                if tab:
                    tab.close(keep_open and finished)
    finally:
        guard.cancel()
        if chat:
            chat.close()


def check_wait_reply(rounds, baseline=None, url="https://chatgpt.com/c/6a91-c1c4", on_chat=lambda url: None):
    # Feeds wait_reply scripted snapshots: (id, text, busy), or None for a dead tab.
    from types import SimpleNamespace
    from unittest.mock import patch

    feed = iter(rounds)
    opened = []
    tab = SimpleNamespace(
        id="t", page=SimpleNamespace(url=url), close=lambda: None, open=lambda url: opened.append(1)
    )

    def fake_snapshot(page, cfg):
        item = next(feed)
        if item is None:
            raise PlaywrightError("dead")
        return dict(zip(("id", "text", "busy", "problem"), (*item, None)))

    with patch.multiple(
        sys.modules[__name__], snapshot=fake_snapshot, responds=lambda t: True, load=lambda *a: None, SETTLE_INTERVAL=0, OPEN_WAITS=(0,) * 4
    ):
        return wait_reply(tab, PROVIDERS["gpt"], baseline, 5, on_chat), len(opened)


def login():
    ensure_chrome()
    cdp("/json/new?" + urllib.parse.quote(PROVIDERS["gpt"]["new_chat"]), "PUT")
    print("Sign in to ChatGPT in the Chrome window that opened. The login is kept for later runs.")


def selftest():
    done = [("n", "new", False)] * 3
    assert check_wait_reply([("n", "ne", True), *done]) == ("new", 0)
    assert check_wait_reply([("old", "same", False)] * 5 + [("n", "same", False)] * 3, "old") == ("same", 0)
    urls = []
    assert check_wait_reply(done, on_chat=urls.append) == ("new", 0) and urls
    assert check_wait_reply([("n", "new", False), None, *done]) == ("new", 1)
    assert check_wait_reply([("n", "new\n\nReload response", False)] * 5 + done) == ("new", 0)
    assert check_wait_reply([("n", "Reload response", False)] * (STALLED_ROUNDS + 1) + done) == ("new", 1)
    limit = ("old", "previous", False, "Too many requests")
    assert check_wait_reply([limit, limit, *done], "old") == ("new", 0)
    for dead, url in (([limit] * 3, "https://chatgpt.com/c/6a91-c1c4"), ([None] * 9, "https://chatgpt.com/c/6a91-c1c4"), ([None], "https://chatgpt.com/")):
        try:
            check_wait_reply(dead, "old", url=url)
            raise AssertionError("expected BridgeError")
        except BridgeError:
            pass
    assert not settled([])
    assert not settled(["a", "a"])
    assert not settled(["", "", ""])
    assert not settled(["a", "ab", "abc"])
    assert settled(["a", "abc", "abc", "abc"])
    assert not settled(["a", None, "a", "a"])
    assert is_chat("https://chatgpt.com/c/6a91-c1c4", PROVIDERS["gpt"])
    assert not is_chat("https://chatgpt.com/c/local-chatgpt%3Aeb67", PROVIDERS["gpt"])
    held = try_lock("selftest")
    assert held and try_lock("selftest") is None
    held.close()
    try_lock("selftest").close()
    assert normalize_target(None) is None
    assert normalize_target("  ") is None
    assert normalize_target("https://chatgpt.com/") == "https://chatgpt.com/"
    assert normalize_target("g-p-abc123") == "https://chatgpt.com/g/g-p-abc123/project"
    assert normalize_target("6a91-c1c4") == "https://chatgpt.com/c/6a91-c1c4"
    assert normalize_target("4c4bf4f26b71b7db", "gemini") == "https://gemini.google.com/app/4c4bf4f26b71b7db"
    print("ok")


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if getattr(stream, "reconfigure", None):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = [a for a in sys.argv[1:]]
    if "--selftest" in args:
        selftest()
        sys.exit(0)
    if args in (["--help"], ["-h"]):
        print(USAGE)
        sys.exit(0)
    if args == ["--mcp"]:
        runpy.run_path(str(HERE / "mcp_server.py"), run_name="__main__")
        sys.exit(0)
    if args == ["--login"]:
        try:
            login()
        except (BridgeError, OSError) as e:
            sys.exit(f"error: {e}")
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
    if take("--drive"):
        sys.exit("error: --drive does not work since Google replaced the Gemini page; download the file and pass --file")
    tool = (take("--tool") or [None])[0]
    target = (take("--target") or [None])[0]
    if "--new" in args:
        args.remove("--new")
        target = PROVIDERS[provider]["new_chat"]

    read = "--read" in args
    if read:
        args.remove("--read")

    think = "--think" in args
    if think:
        args.remove("--think")

    keep_open = "--keep-open" in args
    if keep_open:
        args.remove("--keep-open")

    as_json = "--json" in args
    if as_json:
        args.remove("--json")

    prompt = "" if read else " ".join(args).strip() or sys.stdin.read().strip()
    if not prompt and not read:
        print(USAGE)
        sys.exit(1)
    images = []
    chat_url = []
    try:
        reply = ask(
            prompt, target=target, provider=provider, files=files, tool=tool,
            images=images, read=read, think=think, chat_url=chat_url, keep_open=keep_open,
        )
        if as_json:
            print(json.dumps({"reply": reply, "chat": chat_url[0], "files": [str(f) for f in images]}, ensure_ascii=False))
        else:
            print(reply)
    except (PlaywrightError, BridgeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
    for f in images if not as_json else ():
        print(f"saved: {f}")


if __name__ == "__main__":
    main()
