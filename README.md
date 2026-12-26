# Susland Bot

Discord bot that answers when someone talks to Susbot.
It uses the OpenAI Agents SDK for tool calling, with Google search and public-page reading.
Conversation history is stored per Discord user in `conversations.db`.

Currently hosted using a Google Cloud VM.

## When it replies

Susbot always answers when a message:

1. Starts with `hey susbot`
2. Mentions the bot
3. Replies to one of the bot's messages

Other messages are checked with Jev, a decision model on OpenRouter. Susbot answers only when Jev's probability that the message is addressed to it is at least `REPLY_THRESHOLD`. The default is `0.8`. If `OPENROUTER_API_KEY` is missing, those other messages are ignored.

## Setup

1. Copy `.env.example` to `.env` and fill in the keys.
2. Install dependencies with `pip install -r requirements.txt`.
3. Run `python main.py`.

`OPENAI_MODEL` defaults to `gpt-6-luna`. `gpt-4o-mini` shuts down on January 14, 2027.

## Capabilities

1. General chatting, with per-user memory that survives restarts
2. Google search
3. Reading public web pages
