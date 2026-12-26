import os
import re
import sqlite3
import time
from contextvars import ContextVar

import nextcord

DISCORD_MESSAGE_LIMIT = 2000
DRAFT_TTL_SECONDS = 10 * 60
SEND_COOLDOWN_SECONDS = 20
MENTION_RE = re.compile(r"<@!?(\d+)>")
CONFIRM_PHRASES = {
    "yes",
    "y",
    "confirm",
    "send",
    "send it",
    "do it",
    "yes send",
    "yes, send it",
    "yes send it",
}
CANCEL_PHRASES = {
    "no",
    "n",
    "cancel",
    "stop",
    "don't send",
    "do not send",
    "dont send",
}

_client = None
_request = ContextVar("messenger_request", default=None)
_pending = {}
_last_send_at = 0.0


class MessengerError(Exception):
    pass


def bind_client(client):
    global _client
    _client = client


def contacts_db_path():
    return os.getenv("DM_CONTACTS_DB_PATH", "dm_contacts.db")


def leon_user_id():
    raw = os.getenv("LEON_USER_ID", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def set_request(author_id, channel_id):
    return _request.set({"author_id": int(author_id), "channel_id": int(channel_id)})


def reset_request(token):
    _request.reset(token)


def _connect():
    connection = sqlite3.connect(contacts_db_path())
    connection.execute(
        "CREATE TABLE IF NOT EXISTS dm_contacts (user_id INTEGER PRIMARY KEY, first_seen REAL NOT NULL)"
    )
    return connection


def remember_dm_contact(user_id):
    with _connect() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO dm_contacts (user_id, first_seen) VALUES (?, ?)",
            (int(user_id), time.time()),
        )


def has_messaged_bot(user_id):
    with _connect() as connection:
        row = connection.execute(
            "SELECT 1 FROM dm_contacts WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
    return row is not None


def normalize_reply(text):
    cleaned = " ".join(text.strip().lower().split())
    if cleaned.startswith("hey susbot"):
        cleaned = cleaned[len("hey susbot"):].strip(" ,.")
    return cleaned.strip(" .!")


def confirmation_action(text):
    cleaned = normalize_reply(text)
    if cleaned in CONFIRM_PHRASES:
        return "confirm"
    if cleaned in CANCEL_PHRASES:
        return "cancel"
    return None


def compose_outbound(message):
    body = message.strip()
    if not body:
        raise MessengerError("The message is empty.")
    text = (
        "Hi, I'm Susbot. Leon asked me to pass along this message:\n\n"
        f"{body}"
    )
    if len(text) > DISCORD_MESSAGE_LIMIT:
        raise MessengerError("That message is too long for Discord.")
    return text


def _require_client():
    if _client is None:
        raise MessengerError("Discord is not connected.")
    return _client


def _current_request():
    request = _request.get()
    if request is None:
        raise MessengerError("No active Discord request.")
    return request


def pending_for(author_id, channel_id=None):
    draft = _pending.get(int(author_id))
    if draft is None:
        return None
    if time.time() - draft["created_at"] > DRAFT_TTL_SECONDS:
        _pending.pop(int(author_id), None)
        return None
    if channel_id is not None and draft["channel_id"] != int(channel_id):
        return None
    return draft


def pending_summary(author_id, channel_id):
    draft = pending_for(author_id, channel_id)
    if draft is None:
        return None
    return (
        f"To: {draft['recipient_name']} ({draft['recipient_id']})\n"
        f"{draft['outbound']}"
    )


def clear_pending(author_id):
    _pending.pop(int(author_id), None)


def _looks_like_multiple_people(recipient):
    mentions = MENTION_RE.findall(recipient)
    if len(mentions) > 1:
        return True
    if "," in recipient or ";" in recipient:
        return True
    lowered = f" {recipient.casefold()} "
    return " and " in lowered or " everyone " in lowered or " @everyone " in lowered


def _member_names(member):
    names = {member.name, getattr(member, "display_name", None), getattr(member, "global_name", None)}
    nick = getattr(member, "nick", None)
    if nick:
        names.add(nick)
    return {name.casefold() for name in names if name}


async def _shared_member(user_id):
    client = _require_client()
    for guild in client.guilds:
        member = guild.get_member(user_id)
        if member is not None:
            return member
        try:
            return await guild.fetch_member(user_id)
        except nextcord.NotFound:
            continue
        except nextcord.HTTPException:
            continue
    return None


async def resolve_recipient(recipient):
    client = _require_client()
    query = recipient.strip()
    if not query:
        raise MessengerError("Name one person to message.")
    if _looks_like_multiple_people(query):
        raise MessengerError("I can message one person at a time.")

    mention = MENTION_RE.search(query)
    user_id = None
    if mention:
        user_id = int(mention.group(1))
    elif query.isdigit():
        user_id = int(query)

    if user_id is not None:
        member = await _shared_member(user_id)
        if member is not None:
            return member
        if has_messaged_bot(user_id):
            try:
                return await client.fetch_user(user_id)
            except nextcord.HTTPException as exc:
                raise MessengerError("I could not find that person.") from exc
        raise MessengerError(
            "I can only message someone who shares a server with me, or who has messaged me first."
        )

    matches = []
    seen = set()
    needle = query.casefold()
    for guild in client.guilds:
        if not guild.chunked:
            try:
                await guild.chunk()
            except nextcord.HTTPException:
                pass
        for member in guild.members:
            if member.id in seen or member.bot:
                continue
            if needle in _member_names(member):
                matches.append(member)
                seen.add(member.id)

    if not matches:
        raise MessengerError(
            "I could not find that person. Mention them, or use their Discord user ID."
        )
    if len(matches) > 1:
        names = ", ".join(f"{member.display_name} ({member.id})" for member in matches[:5])
        raise MessengerError(f"Several people match that name: {names}. Mention the one you mean.")
    return matches[0]


async def eligible_to_message(user):
    if getattr(user, "bot", False):
        return False, "I don't message other bots."
    if has_messaged_bot(user.id):
        return True, None
    member = await _shared_member(user.id)
    if member is None:
        return False, "I can only message someone who shares a server with me, or who has messaged me first."
    return True, None


async def draft_message(recipient, message):
    request = _current_request()
    owner_id = leon_user_id()
    if owner_id is None:
        raise MessengerError("Direct messages are not configured. LEON_USER_ID is missing.")
    if request["author_id"] != owner_id:
        raise MessengerError("Only Leon can ask me to message someone else.")

    user = await resolve_recipient(recipient)
    allowed, reason = await eligible_to_message(user)
    if not allowed:
        raise MessengerError(reason)

    outbound = compose_outbound(message)
    display_name = getattr(user, "display_name", None) or user.name
    _pending[owner_id] = {
        "recipient_id": user.id,
        "recipient_name": display_name,
        "outbound": outbound,
        "channel_id": request["channel_id"],
        "created_at": time.time(),
    }
    return (
        "Draft, not sent:\n"
        f"To: {display_name}\n"
        f"{outbound}\n\n"
        "Ask Leon to reply yes to send this, or no to cancel. "
        "I will send it only after he confirms, and only if that person allows DMs."
    )


async def confirm_pending(author_id, channel_id):
    global _last_send_at
    owner_id = leon_user_id()
    if owner_id is None or int(author_id) != owner_id:
        return None
    draft = pending_for(author_id, channel_id)
    if draft is None:
        return None

    now = time.time()
    if now - _last_send_at < SEND_COOLDOWN_SECONDS:
        wait = SEND_COOLDOWN_SECONDS - (now - _last_send_at)
        return f"Please wait {wait:.0f} seconds before I send another direct message."

    client = _require_client()
    user = await _shared_member(draft["recipient_id"])
    if user is None:
        if not has_messaged_bot(draft["recipient_id"]):
            clear_pending(author_id)
            return "I can't send that. They no longer share a server with me, and they have not messaged me."
        try:
            user = await client.fetch_user(draft["recipient_id"])
        except nextcord.HTTPException:
            clear_pending(author_id)
            return "I could not find that person, so I did not send the message."

    allowed, reason = await eligible_to_message(user)
    if not allowed:
        clear_pending(author_id)
        return reason

    try:
        await user.send(draft["outbound"])
    except nextcord.Forbidden:
        clear_pending(author_id)
        return (
            f"I couldn't message {draft['recipient_name']}. "
            "They may have direct messages turned off."
        )
    except nextcord.HTTPException:
        return "Discord did not accept that message. The draft is still waiting if you want to try again."

    _last_send_at = time.time()
    clear_pending(author_id)
    return f"Sent. I messaged {draft['recipient_name']} as Susbot."


def cancel_pending(author_id, channel_id):
    draft = pending_for(author_id, channel_id)
    if draft is None:
        return None
    clear_pending(author_id)
    return f"Cancelled. I did not message {draft['recipient_name']}."
