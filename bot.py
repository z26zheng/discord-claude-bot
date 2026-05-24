import discord
import asyncio
import os
import uuid
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
CLAUDE_BIN = os.getenv("CLAUDE_BIN", "/opt/homebrew/bin/claude")
WORK_DIR = os.getenv("WORK_DIR", os.path.expanduser("~/Development"))
ALLOWED_CHANNEL_IDS = set(
    cid.strip() for cid in os.getenv("ALLOWED_CHANNEL_IDS", "").split(",") if cid.strip()
)
# Restrict bot to this guild only — messages from any other server are ignored
ALLOWED_GUILD_ID = int(os.getenv("ALLOWED_GUILD_ID", "0"))
TIMEOUT = int(os.getenv("TIMEOUT_SECONDS", "300"))  # 5 minutes

# Set to True to authenticate via ANTHROPIC_API_KEY; False to use the OAuth account
USE_API_KEY = False

intents = discord.Intents.default()
intents.message_content = True

bot = discord.Client(intents=intents)
tree = discord.app_commands.CommandTree(bot)

# One active task per channel — prevents overlapping runs
running: dict[str, asyncio.Task] = {}


def channel_session_id(channel_id: int) -> str:
    """Derive a stable UUID from a Discord channel ID so Claude CLI reuses the same session."""
    return str(uuid.UUID(int=channel_id))


def split_message(text: str, limit: int = 1990) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks = []
    while text:
        if len(text) <= limit:
            chunks.append(text)
            break
        split_at = text.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = limit
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip("\n")
    return chunks


SYSTEM_PROMPT = (
    "IMPORTANT: You may ONLY access files and run commands within "
    f"{WORK_DIR}. Never read, write, or execute anything outside that directory. "
    "If the user asks you to access files outside this folder, refuse and explain why. "
    "Never run destructive system commands (rm -rf, sudo, shutdown, reboot, etc). "
    "You CAN search the web and fetch URLs when asked."
)


async def inject_channel_history(channel, before_message, n: int) -> str:
    """Fetch the last n messages (excluding the triggering message) as plain text."""
    lines = []
    async for msg in channel.history(limit=n, before=before_message):
        if not msg.content.strip():
            continue
        role = "Bot" if msg.author.bot else "User"
        lines.append(f"{role}: {msg.content}")
    lines.reverse()
    return "\n".join(lines)


def session_file(session_id: str) -> str:
    """Return the local path where Claude CLI stores this session."""
    project_dir = WORK_DIR.replace("/", "-")
    return os.path.expanduser(f"~/.claude/projects/{project_dir}/{session_id}.jsonl")


async def run_claude(prompt: str, session_id: str) -> str:
    # --session-id creates a new session; --resume continues an existing one
    session_flag = "--resume" if os.path.exists(session_file(session_id)) else "--session-id"
    proc = await asyncio.create_subprocess_exec(
        CLAUDE_BIN, "-p",
        session_flag, session_id,
        "--allowedTools", "Bash,Read,Write,Edit,WebSearch,WebFetch",
        "--system-prompt", SYSTEM_PROMPT,
        prompt,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=WORK_DIR,
        env={k: v for k, v in {**os.environ, "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"}.items()
             if USE_API_KEY or k != "ANTHROPIC_API_KEY"},
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        return f"Timed out after {TIMEOUT}s."

    output = stdout.decode().strip()
    err = stderr.decode().strip()

    if proc.returncode != 0 and not output:
        return f"Error (exit {proc.returncode}):\n{err or 'no output'}"

    return output or err or "Done (no output)."


@bot.event
async def on_ready():
    await tree.sync()
    print(f"Logged in as {bot.user}")
    print(f"Working directory: {WORK_DIR}")
    print(f"Claude binary: {CLAUDE_BIN}")
    print(f"Auto-respond channels: {ALLOWED_CHANNEL_IDS or 'mention-only mode'}")
    print(f"Locked to guild ID: {ALLOWED_GUILD_ID or 'WARNING: no guild lock — bot responds anywhere!'}")


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    channel_id = str(message.channel.id)
    bot_mentioned = bot.user in message.mentions
    in_allowed_channel = channel_id in ALLOWED_CHANNEL_IDS

    if not (bot_mentioned or in_allowed_channel):
        return

    # ── Guild lock ────────────────────────────────────────────────────────────
    if ALLOWED_GUILD_ID and message.guild and message.guild.id != ALLOWED_GUILD_ID:
        return  # silently ignore messages from other servers
    # ─────────────────────────────────────────────────────────────────────────

    content = message.content
    if bot_mentioned:
        content = (
            content.replace(f"<@{bot.user.id}>", "")
            .replace(f"<@!{bot.user.id}>", "")
            .strip()
        )

    if not content:
        await message.reply("What should I do? Send me a task or question.")
        return

    # Cancel any previous running task for this channel
    if channel_id in running and not running[channel_id].done():
        running[channel_id].cancel()
        await message.channel.send("*(cancelled previous task)*")

    session_id = channel_session_id(message.channel.id)
    status_msg = await message.reply(f"Running in `{WORK_DIR}` …")

    async def task():
        async with message.channel.typing():
            result = await run_claude(content, session_id)

        chunks = split_message(result)
        await status_msg.edit(content=chunks[0])
        for chunk in chunks[1:]:
            await message.channel.send(chunk)

    running[channel_id] = asyncio.create_task(task())


@tree.command(name="cancel", description="Cancel the currently running Claude task in this channel")
async def cancel_cmd(interaction: discord.Interaction):
    channel_id = str(interaction.channel_id)
    task = running.get(channel_id)
    if task and not task.done():
        task.cancel()
        await interaction.response.send_message("Cancelled.", ephemeral=True)
    else:
        await interaction.response.send_message("No task running.", ephemeral=True)


@tree.command(name="workdir", description="Show the current working directory Claude runs in")
async def workdir_cmd(interaction: discord.Interaction):
    await interaction.response.send_message(f"Working directory: `{WORK_DIR}`", ephemeral=True)


@tree.command(name="read", description="Ask Claude a question using recent channel messages as context")
@discord.app_commands.describe(
    messages="Number of recent messages to include as context",
    question="Your question for Claude",
)
async def read_cmd(interaction: discord.Interaction, messages: int, question: str):
    await interaction.response.defer()

    channel_id = interaction.channel_id
    session_id = channel_session_id(channel_id)

    history = await inject_channel_history(interaction.channel, None, messages)
    if history:
        prompt = f"Here are the last {messages} messages from the channel:\n{history}\n\n{question}"
    else:
        prompt = question

    async with interaction.channel.typing():
        result = await run_claude(prompt, session_id)

    chunks = split_message(result)
    await interaction.followup.send(chunks[0])
    for chunk in chunks[1:]:
        await interaction.channel.send(chunk)


bot.run(DISCORD_TOKEN)
