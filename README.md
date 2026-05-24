u# discord-claude-bot

A Discord bot that connects to [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code), letting your server chat with Claude directly from Discord. Messages are anonymous — Claude never sees who sent them.

## Features

- **@mention or auto-respond** — mention the bot or configure channels where it responds to every message
- **Persistent sessions** — each Discord channel maps to its own Claude CLI session, so Claude remembers the conversation
- **Channel history** — `/read` slash command lets Claude read the last N messages from the channel for context
- **Sandboxed** — Claude is restricted to a configurable working directory and a limited set of tools
- **Guild lock** — optionally restrict the bot to a single Discord server
- **Task management** — one task per channel at a time; new messages cancel the previous task; `/cancel` to stop manually

## Slash Commands

| Command | Description |
|---|---|
| `/read messages:<n> question:<text>` | Feed the last N channel messages to Claude as context |
| `/cancel` | Cancel the currently running task in this channel |
| `/workdir` | Show the working directory Claude runs in |

## Setup

### Prerequisites

- Python 3.9+
- [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code) installed and authenticated
- A [Discord bot token](https://discord.com/developers/applications) with the **Message Content** privileged intent enabled

### Install

```bash
git clone https://github.com/z26zheng/discord-claude-bot.git
cd discord-claude-bot
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` with your Discord token and preferred settings.

### Run

```bash
python3 -u bot.py
```

### Run as a persistent service (macOS)

To keep the bot running across restarts, create a Launch Agent:

```bash
cp com.example.discord-claude-bot.plist ~/Library/LaunchAgents/
# Edit the plist to match your paths
launchctl load ~/Library/LaunchAgents/com.example.discord-claude-bot.plist
```

## Configuration

All configuration is via environment variables in `.env`:

| Variable | Required | Description |
|---|---|---|
| `DISCORD_TOKEN` | Yes | Discord bot token |
| `ANTHROPIC_API_KEY` | No | If set, Claude CLI authenticates via API key instead of OAuth |
| `CLAUDE_BIN` | No | Path to Claude CLI binary (default: `/opt/homebrew/bin/claude`) |
| `WORK_DIR` | No | Directory Claude operates in (default: `~/Development`) |
| `ALLOWED_CHANNEL_IDS` | No | Comma-separated channel IDs for auto-respond mode |
| `ALLOWED_GUILD_ID` | No | Lock bot to a single Discord server |
| `TIMEOUT_SECONDS` | No | Max seconds per task (default: `300`) |

There is also a `USE_API_KEY` flag in `bot.py` that controls whether the `ANTHROPIC_API_KEY` from `.env` is passed to the CLI. Set it to `True` to use the API key, or `False` (default) to use OAuth.

## How It Works

1. User sends a message mentioning the bot (or in an auto-respond channel)
2. Bot posts a "Running…" status reply
3. Claude CLI runs in `WORK_DIR` with a sandboxing system prompt and limited tools (`Bash`, `Read`, `Write`, `Edit`, `WebSearch`, `WebFetch`)
4. Each channel gets a deterministic session ID (derived from the channel ID), so Claude resumes the same conversation on every message
5. The response is edited back into the status message, split across multiple messages if it exceeds Discord's 2000-character limit
