# ask-chatgpt

<!-- mcp-name: io.github.CandyButcher27/ask-chatgpt -->

**Ask ChatGPT from your terminal, Claude Code, or any MCP client, through your own signed-in Chrome. No API key.**

[![CI](https://github.com/CandyButcher27/ask-chatgpt/actions/workflows/ci.yml/badge.svg)](https://github.com/CandyButcher27/ask-chatgpt/actions/workflows/ci.yml)
[![npm](https://img.shields.io/npm/v/ask-chatgpt-cli)](https://www.npmjs.com/package/ask-chatgpt-cli)
[![PyPI](https://img.shields.io/pypi/v/ask-chatgpt)](https://pypi.org/project/ask-chatgpt/)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Windows](https://img.shields.io/badge/platform-Windows-0078D4)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/CandyButcher27/ask-chatgpt/blob/main/LICENSE)

![A file is sent to ChatGPT from the terminal, then a follow-up question continues the same chat](https://raw.githubusercontent.com/CandyButcher27/ask-chatgpt/main/assets/demo.gif)

<sub>Real replies, replayed. The waits (104 s with a cold Chrome start, then 66 s) are shortened and the output is lightly trimmed.</sub>

ask-chatgpt types your prompt into the ChatGPT web app, waits for the finished reply, and prints it as Markdown. It drives a separate Chrome profile over the Chrome DevTools Protocol, so your normal browser stays untouched.

## Features

- **MCP server.** Agents get `ask_chatgpt` and `read_chatgpt` as tools, and `ask_gemini` and `read_gemini` for Google Gemini.
- **Follow-ups work.** The last chat is remembered, one per Claude Code session, so the next prompt continues it.
- **File uploads.** Attach one or more files with `--file`.
- **Markdown replies.** Code blocks and lists survive, and your clipboard is not touched.
- **Parallel runs.** Each run gets its own background tab, guarded by file locks.
- **Recovery.** Frozen tabs are closed. If a tab dies after sending, the chat is reopened and read; the prompt is never sent twice.
- **Early errors.** Limit and error notices end the wait instead of running into the timeout.
- **Claude Code hook.** Optionally relay every Claude reply to ChatGPT and bring the answer back.

## Install

You need Windows, Google Chrome, a ChatGPT account, and [uv](https://docs.astral.sh/uv/getting-started/installation/). The package is on PyPI and npm. Both run the same program and share one login, so use whichever you prefer:

| | Run without installing | Install the `ask-chatgpt` command |
| --- | --- | --- |
| npm | `npx ask-chatgpt-cli` | `npm install -g ask-chatgpt-cli` |
| PyPI | `uvx ask-chatgpt` | `uv tool install ask-chatgpt` |

The npm package starts the PyPI one through uv, so it needs uv too. The examples below use `uvx ask-chatgpt`; with npm, write `npx ask-chatgpt-cli` instead.

Sign in once. This opens Chrome with its own profile:

```powershell
uvx ask-chatgpt --login
```

This profile is separate from your normal Chrome, so it does not list your Google accounts: type your address the first time. Wait until ChatGPT shows its message box before you ask anything.

Then add the MCP server to your agent, or use the command line:

```powershell
claude mcp add --scope user chatgpt -- uvx ask-chatgpt --mcp
uvx ask-chatgpt --new "Give me three edge cases for a date parser"
```

After that, Chrome is started for you when it is not running. The login and saved chats are kept in `%LOCALAPPDATA%\ask-chatgpt`.

To update, run `uvx ask-chatgpt@latest --help` or `npx ask-chatgpt-cli@latest --help` once. Your login is kept.

<details>
<summary>Install from source</summary>

You need this for the `gpt.ps1` wrapper and the Claude Code hook. A checkout keeps its own login and chats in its folder.

```powershell
git clone https://github.com/CandyButcher27/ask-chatgpt.git
cd ask-chatgpt
uv sync
.\gpt.ps1 -Chrome    # sign in once
```

To run the latest commit without cloning: `uvx --from git+https://github.com/CandyButcher27/ask-chatgpt ask-chatgpt --login`.

</details>

## Quick start

These use the installed `ask-chatgpt` command. Without it, put `uvx` in front.

```powershell
# New chat
ask-chatgpt --new "Give me three edge cases for a date parser"

# Continue the same chat
ask-chatgpt "Write a test for the second one"

# Send a file and use ChatGPT's Think mode
ask-chatgpt --new --think --file .\app.py "Review this for bugs"

# Leave the chat open in Chrome after the reply
ask-chatgpt --keep-open "Explain that in more detail"

# Print the last reply again without sending anything
ask-chatgpt --read
```

Input can also come from a pipe: `git diff | ask-chatgpt --new`.

From a checkout, use `.\gpt.ps1` or `uv run gpt_bridge.py` in place of `ask-chatgpt`.

## Options

| `ask-chatgpt` | `gpt.ps1` | What it does |
| --- | --- | --- |
| `--new` | `-New` | Start a new chat |
| `--target <url or id>` | `-Project <url or id>` | Use a specific chat or ChatGPT project |
| `--file <path>` | `-File <path>` | Attach a file; repeat the flag, or pass a list in PowerShell |
| `--think` | `-Think` | Turn on ChatGPT's Think toggle |
| `--keep-open` | | Leave the chat's tab open after the reply |
| `--read` | `-Read` | Print the last reply of the chat, send nothing |
| `--json` | | Print one JSON object with `reply`, `chat` (URL), and `files` |
| `--selftest` | | Run the offline checks |
| | `-Where`, `-Unpin` | Show or forget the last chat |
| `--login` | `-Chrome` | Open the bridge's Chrome window to sign in |
| `--mcp` | | Run the MCP server |

## MCP server

Sign in first with `uvx ask-chatgpt --login`. Then add the server to Claude Code:

```powershell
claude mcp add --scope user chatgpt -- uvx ask-chatgpt --mcp
```

With npm, the server command is `npx -y ask-chatgpt-cli --mcp`.

For Codex, add this to `~/.codex/config.toml`. Codex stops tool calls after 60 seconds by default, which is too short here:

```toml
[mcp_servers.chatgpt]
command = "uvx"
args = ["ask-chatgpt", "--mcp"]
tool_timeout_sec = 900
```

For clients that use a JSON file, such as Claude Desktop or Cursor:

```json
{
  "mcpServers": {
    "chatgpt": { "command": "uvx", "args": ["ask-chatgpt", "--mcp"] }
  }
}
```

| Tool | Arguments | What it does |
| --- | --- | --- |
| `ask_chatgpt` | `prompt`, `files`, `new_chat`, `chat`, `think` | Sends a prompt and returns the reply and the chat URL. Continues the session's last chat unless told otherwise. |
| `read_chatgpt` | `chat` | Returns the last reply without sending anything. Use it when a call timed out. |
| `ask_gemini` | `prompt`, `files`, `new_chat`, `chat` | The same for Gemini. Always picks the strongest model your account offers, at the highest thinking level. |
| `read_gemini` | `chat` | The same as `read_chatgpt`, for Gemini. |

The Gemini tools are newer than release 0.1.1. They need a Google sign-in at gemini.google.com in the bridge's Chrome window.

The server reports progress every 15 seconds while it waits. `files` takes absolute paths, and an agent that can call the tool can upload any file you can read, so review calls before you approve them.

## Relay with the Claude Code hook

To send Claude's replies to ChatGPT automatically, use the Stop hook. It needs an install from source:

1. Copy the `hooks` block from [`hook-snippet.json`](https://github.com/CandyButcher27/ask-chatgpt/blob/main/hook-snippet.json) into `~/.claude/settings.json` and fix the two paths.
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
4. Read the reply through the page's own Copy button, and close the tab unless `--keep-open` is set.

## Limits

- **Gemini covers prompts and files only.** `--gemini` sends a prompt with files, continues a chat and reads replies (newer than release 0.1.1). When Gemini answers with an error sentence or with nothing for 7 minutes, the bridge asks again, up to 5 tries, so a call can take over 20 minutes. `--tool` picks a tool from Gemini's input menu; saving what it makes is not ported to Google's new page yet. `--drive` was removed: download the file and use `--file`.
- **Windows only.** File locks and window handling use Windows APIs.
- **It depends on the ChatGPT page.** A redesign can break it until the selectors in `PROVIDERS` are updated.

## Before you use it

- Port 9222 gives any program on your computer control of the bridge's Chrome window while it is open, including the account signed in there. Close that window when you are done.
- `chrome-cdp-profile` holds your login. It is in `%LOCALAPPDATA%\ask-chatgpt`, or in the checkout, where git ignores it. Never share it.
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

[MIT](https://github.com/CandyButcher27/ask-chatgpt/blob/main/LICENSE)
