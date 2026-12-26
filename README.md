# Susland Bot

Discord bot that answers when someone talks to Susbot, and answers every direct message.
It uses the OpenAI Agents SDK for tool calling, with Google search and public-page reading.
Conversation history is stored per Discord user in `conversations.db`.

Currently hosted using a Google Cloud VM.

The Discord token stays in the bot process environment as `DISCORD_TOKEN`. It is not stored in a MIRA app.

## When it replies

In a server, Susbot always answers when a message:

1. Starts with `hey susbot`
2. Mentions the bot
3. Replies to one of the bot's messages

Other server messages are checked with Jev, a decision model on OpenRouter. Susbot answers only when Jev's probability that the message is addressed to it is at least `REPLY_THRESHOLD`. The default is `0.8`. If `OPENROUTER_API_KEY` is missing, those other messages are ignored.

## Direct messages

Susbot replies when someone messages it directly. No wake phrase is required in a DM.

Leon can ask Susbot to message one other person. Susbot shows the draft and sends it only after Leon replies `yes`. Reply `no` to cancel.

Susbot speaks as itself. A delivered message says that Susbot is passing along Leon's note.

Susbot will message someone only when:

1. They share a server with the bot and allow direct messages, or
2. They have messaged the bot first

It messages one person at a time. It does not send unsolicited or mass messages.

## Setup

1. Copy `.env.example` to `.env` and fill in the keys.
2. Set `LEON_USER_ID` to Leon's Discord user ID. Only that account can ask Susbot to message someone else.
3. In the Discord developer portal, enable the Message Content Intent and the Server Members Intent.
4. Install dependencies with `pip install -r requirements.txt`.
5. Run `python main.py`.

`OPENAI_MODEL` defaults to `gpt-6-luna`. `gpt-4o-mini` shuts down on January 14, 2027.

## Capabilities

1. General chatting, with per-user memory that survives restarts
2. Replies to direct messages
3. Confirmed direct messages to one eligible person
4. Google search
5. Reading public web pages
