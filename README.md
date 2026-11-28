# Susland Bot

Discord bot that answers when a message starts with `hey susbot`.
It uses the OpenAI Agents SDK for tool calling, with Google search and public-page reading.
Conversation history is stored per Discord user in `conversations.db`.

Currently hosted using a Google Cloud VM.

## Setup

1. Copy `.env.example` to `.env` and fill in the keys.
2. Install dependencies with `pip install -r requirements.txt`.
3. Run `python main.py`.

`OPENAI_MODEL` defaults to `gpt-6-luna`. `gpt-4o-mini` shuts down on January 14, 2027.

## Capabilities

1. General chatting, with per-user memory that survives restarts
2. Google search
3. Reading public web pages
