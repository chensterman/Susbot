import asyncio
import os
from datetime import datetime

import nextcord
from agents import Runner, SQLiteSession
from dotenv import load_dotenv

from agent import MAX_TURNS, create_agent

TRIGGER_PHRASE = "hey susbot"
DISCORD_MESSAGE_LIMIT = 2000

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
SESSION_DB_PATH = os.getenv("SESSION_DB_PATH", "conversations.db")

intents = nextcord.Intents.default()
intents.message_content = True
client = nextcord.Client(intents=intents)

agent = create_agent()
rate_limit_period = 5
user_last_command_time = {}
user_locks = {}
_reset_task = None


def session_for(user_id):
    return SQLiteSession(f"user-{user_id}", SESSION_DB_PATH)


def lock_for(user_id):
    lock = user_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        user_locks[user_id] = lock
    return lock


def split_message(text):
    text = text.strip() or "I don't have a reply for that."
    chunks = []
    while text:
        if len(text) <= DISCORD_MESSAGE_LIMIT:
            chunks.append(text)
            break
        split_at = text.rfind("\n", 0, DISCORD_MESSAGE_LIMIT)
        if split_at < DISCORD_MESSAGE_LIMIT // 2:
            split_at = DISCORD_MESSAGE_LIMIT
        chunks.append(text[:split_at].rstrip())
        text = text[split_at:].lstrip()
    return chunks


async def rate_limiter(message):
    user_id = message.author.id
    current_time = datetime.now()

    if user_id in user_last_command_time:
        time_since_last_command = (current_time - user_last_command_time[user_id]).total_seconds()
        if time_since_last_command < rate_limit_period:
            remaining_time = rate_limit_period - time_since_last_command
            await message.channel.send(
                f"<@{user_id}>, please wait {remaining_time:.1f} seconds before using another command."
            )
            return False

    user_last_command_time[user_id] = current_time
    return True


async def reset_rate_limit():
    while True:
        await asyncio.sleep(3600)
        user_last_command_time.clear()


@client.event
async def on_ready():
    global _reset_task
    if _reset_task is None or _reset_task.done():
        _reset_task = asyncio.create_task(reset_rate_limit())


@client.event
async def on_message(message):
    if message.author.bot:
        return
    if not message.content.lower().startswith(TRIGGER_PHRASE):
        return
    if await rate_limiter(message):
        await chat(message)


async def chat(message):
    prompt = message.content[len(TRIGGER_PHRASE):].strip()
    if not prompt:
        await message.channel.send("Ask me something after `hey susbot`.")
        return

    async with lock_for(message.author.id):
        async with message.channel.typing():
            try:
                result = await Runner.run(
                    agent,
                    f"{message.author.display_name}: {prompt}",
                    session=session_for(message.author.id),
                    max_turns=MAX_TURNS,
                )
                reply = result.final_output
                if not isinstance(reply, str):
                    reply = str(reply)
            except Exception as exc:
                reply = f"Sorry, I ran into the following error: {exc}"

    for chunk in split_message(reply):
        await message.channel.send(chunk)


if __name__ == "__main__":
    client.run(TOKEN)
