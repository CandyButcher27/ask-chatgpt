# gpt-automation

**Ask ChatGPT from your terminal, Claude Code, or any MCP client, through your own signed-in Chrome. No API key.**

[![CI](https://github.com/CandyButcher27/gpt-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/CandyButcher27/gpt-automation/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Windows](https://img.shields.io/badge/platform-Windows-0078D4)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

![A file is sent to ChatGPT from the terminal, then a follow-up question continues the same chat](assets/demo.gif)

<sub>Real replies, replayed. The waits (104 s with a cold Chrome start, then 66 s) are shortened and the output is lightly trimmed.</sub>

gpt-automation types your prompt into the ChatGPT web app, waits for the finished reply, and prints it as Markdown. It drives a separate Chrome profile over the Chrome DevTools Protocol, so your normal browser stays untouched.

## Features

- **MCP server.** Agents get `ask_chatgpt` and `read_chatgpt` as tools.
- **Follow-ups work.** The last chat is remembered, one per Claude Code session, so the next prompt continues it.
- **File uploads.** Attach one or more files with `--file`.
- **Markdown replies.** Code blocks and lists survive, and your clipboard is not touched.
- **Parallel runs.** Each run gets its own background tab, guarded by file locks.
- **Recovery.** Frozen tabs are closed. If a tab dies after sending, the chat is reopened and read; the prompt is never sent twice.
- **Early errors.** Limit and error notices end the wait instead of running into the timeout.
- **Claude Code hook.** Optionally relay every Claude reply to ChatGPT and bring the answer back.

## Install

You need Windows, Google Chrome, Python 3.11 or newer, and a ChatGPT account.

```powershell
git clone https://github.com/CandyButcher27/gpt-automation.git
cd gpt-automation
pip install uv
uv sync
```

Sign in once. This opens Chrome with its own profile, stored in `chrome-cdp-profile/`:

```powershell
.\gpt.ps1 -Chrome
```

After that, the bridge starts Chrome by itself when it is not running.

## Quick start

```powershell
# New chat
.\gpt.ps1 -New "Give me three edge cases for a date parser"

# Continue the same chat
.\gpt.ps1 "Write a test for the second one"

# Send a file and use ChatGPT's Think mode
.\gpt.ps1 -New -Think -File .\stop_hook.py "Review this for bugs"

# Print the last reply again without sending anything
.\gpt.ps1 -Read
```

`gpt.ps1` wraps `gpt_bridge.py`. Call the Python script directly from other shells and tools:

```bash
uv run gpt_bridge.py --new --file notes.md "Summarise this"
git diff | uv run gpt_bridge.py --new
```

## Options

| `gpt_bridge.py` | `gpt.ps1` | What it does |
| --- | --- | --- |
| `--new` | `-New` | Start a new chat |
| `--target <url or id>` | `-Project <url or id>` | Use a specific chat or ChatGPT project |
| `--file <path>` | `-File <path>` | Attach a file; repeat the flag, or pass a list in PowerShell |
| `--think` | `-Think` | Turn on ChatGPT's Think toggle |
| `--read` | `-Read` | Print the last reply of the chat, send nothing |
| `--json` | | Print one JSON object with `reply`, `chat` (URL), and `files` |
| `--selftest` | | Run the offline checks |
| | `-Where`, `-Unpin` | Show or forget the last chat |
| | `-Chrome` | Open the bridge's Chrome window |

## MCP server

Complete the install and sign-in above first. Then add the server to Claude Code, with your own path:

```powershell
claude mcp add --scope user chatgpt -- uv run --directory C:\path\to\gpt-automation mcp_server.py
```

For Codex, add this to `~/.codex/config.toml`. Codex stops tool calls after 60 seconds by default, which is too short here:

```toml
[mcp_servers.chatgpt]
command = "uv"
args = ["run", "--directory", 'C:\path\to\gpt-automation', "mcp_server.py"]
tool_timeout_sec = 900
```

Other clients that start stdio servers can use the same command and arguments.

| Tool | Arguments | What it does |
| --- | --- | --- |
| `ask_chatgpt` | `prompt`, `files`, `new_chat`, `chat`, `think` | Sends a prompt and returns the reply and the chat URL. Continues the session's last chat unless told otherwise. |
| `read_chatgpt` | `chat` | Returns the last reply without sending anything. Use it when a call timed out. |

The server reports progress every 15 seconds while it waits. `files` takes absolute paths, and an agent that can call the tool can upload any file you can read, so review calls before you approve them.

## Relay with the Claude Code hook

To send Claude's replies to ChatGPT automatically, use the Stop hook:

1. Copy the `hooks` block from [`hook-snippet.json`](hook-snippet.json) into `~/.claude/settings.json` and fix the two paths.
2. Turn the relay on with `.\gpt.ps1 -On`, and off with `.\gpt.ps1 -Off`. It is off by default.

While it is on, each Claude reply of 40 characters or more goes to ChatGPT, and the answer is pasted into the window that was active. Set `GPT_BRIDGE_AUTOCONTINUE=1` to hand the answer straight back to Claude instead.

To relay only the latest Claude reply once, run `.\gpt.ps1` with no text from the project folder.

## How it works

```mermaid
flowchart LR
    A[Terminal, MCP client,<br/>or Claude Code hook] -->|prompt, files| B[gpt_bridge.py]
    B -->|DevTools Protocol<br/>127.0.0.1:9222| C[Chrome<br/>separate profile]
    C --> D[chatgpt.com]
    D -->|finished reply| B
    B -->|Markdown| A
```

1. Start Chrome if port 9222 is closed, and clear any frozen or orphaned tabs.
2. Open a background tab on the chat, attach the files, and type the prompt.
3. Send once, then poll until a new message stops changing.
4. Read the reply through the page's own Copy button, and close the tab.

## Limits

- **Gemini is currently broken.** The code has a `--gemini` mode with `--tool` and `--drive`, but Google replaced the Gemini web app in December 2026 and the selectors no longer match.
- **Windows only.** File locks and window handling use Windows APIs.
- **It depends on the ChatGPT page.** A redesign can break it until the selectors in `PROVIDERS` are updated.

## Before you use it

- Port 9222 gives any program on your computer control of the bridge's Chrome window while it is open, including the account signed in there. Close that window when you are done.
- `chrome-cdp-profile/` holds your login. It is ignored by git; never share it.
- Automating a web app may conflict with the provider's terms of use, and your plan's message limits still apply. Use your own account, at your own risk.

This project is not affiliated with OpenAI, Google, or Anthropic.

## Development

```powershell
uv sync
uv run gpt_bridge.py --selftest
uv run pytest
```

Both run without a browser or a login. CI runs them on every pull request.

## Credits

File upload, Markdown replies, and `--read` were inspired by [steipete/oracle](https://github.com/steipete/oracle), which is worth a look if you want API access or more platforms.

## License

[MIT](LICENSE)
