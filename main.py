import asyncio
import os
from datetime import datetime

import nextcord
from agents import Runner, SQLiteSession
from dotenv import load_dotenv

from agent import MAX_TURNS, create_agent
from gate import addressed_probability, reply_threshold, should_reply_from_probability
from messenger import (
    bind_client,
    cancel_pending,
    confirmation_action,
    confirm_pending,
    pending_for,
    pending_summary,
    remember_dm_contact,
    reset_request,
    set_request,
)

TRIGGER_PHRASE = "hey susbot"
DISCORD_MESSAGE_LIMIT = 2000

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
SESSION_DB_PATH = os.getenv("SESSION_DB_PATH", "conversations.db")

intents = nextcord.Intents.default()
intents.message_content = True
intents.members = True
client = nextcord.Client(intents=intents)
bind_client(client)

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


def is_direct_message(message):
    return message.guild is None


@client.event
async def on_ready():
    global _reset_task
    if _reset_task is None or _reset_task.done():
        _reset_task = asyncio.create_task(reset_rate_limit())


def mentions_bot(message):
    return client.user is not None and client.user in message.mentions


async def replied_to_bot(message):
    if message.reference is None or client.user is None:
        return False
    replied = message.reference.resolved
    if replied is None and message.reference.message_id:
        try:
            replied = await message.channel.fetch_message(message.reference.message_id)
        except nextcord.HTTPException:
            return False
    return replied is not None and getattr(replied, "author", None) is not None and replied.author.id == client.user.id


def prompt_from(message):
    text = message.content.strip()
    if text.lower().startswith(TRIGGER_PHRASE):
        text = text[len(TRIGGER_PHRASE):].strip()
    if client.user is not None:
        text = text.replace(client.user.mention, " ")
        text = text.replace(f"<@!{client.user.id}>", " ")
    return " ".join(text.split())


async def should_answer(message):
    if message.content.lower().startswith(TRIGGER_PHRASE) or mentions_bot(message):
        return True
    if await replied_to_bot(message):
        return True
    if not os.getenv("OPENROUTER_API_KEY"):
        return False

    replied_text = None
    replied = message.reference.resolved if message.reference else None
    if replied is not None and getattr(replied, "content", None):
        replied_text = replied.content

    state = {
        "bot_name": "Susbot",
        "message": message.content,
        "replying_to": replied_text,
    }
    try:
        probability = await asyncio.to_thread(addressed_probability, state)
    except Exception:
        return False
    return should_reply_from_probability(probability, reply_threshold())


@client.event
async def on_message(message):
    if message.author.bot or not message.content.strip():
        return

    if is_direct_message(message):
        remember_dm_contact(message.author.id)

    action = confirmation_action(message.content)
    if action and pending_for(message.author.id, message.channel.id):
        if action == "confirm":
            reply = await confirm_pending(message.author.id, message.channel.id)
        else:
            reply = cancel_pending(message.author.id, message.channel.id)
        if reply:
            await message.channel.send(reply)
        return

    if not is_direct_message(message) and not await should_answer(message):
        return
    if await rate_limiter(message):
        await chat(message)


async def chat(message):
    prompt = prompt_from(message)
    if not prompt:
        if is_direct_message(message):
            await message.channel.send("What can I help you with?")
        else:
            await message.channel.send("Ask me something after `hey susbot`, or mention me with a question.")
        return

    pending = pending_summary(message.author.id, message.channel.id)
    if pending:
        prompt = (
            f"{prompt}\n\nThere is a pending direct-message draft. Do not send it.\n{pending}\n"
            "Ask Leon to reply yes to send it, or no to cancel."
        )

    token = set_request(message.author.id, message.channel.id)
    try:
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
    finally:
        reset_request(token)

    for chunk in split_message(reply):
        await message.channel.send(chunk)


if __name__ == "__main__":
    client.run(TOKEN)
