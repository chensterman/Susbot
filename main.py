import asyncio
import os
from datetime import datetime

import nextcord
from dotenv import load_dotenv
from compositeai.drivers import OpenAIDriver
from compositeai.agents import AgentResult
from compositeai.tools import GoogleSerperApiTool, WebScrapeTool
from agent import Agent

# Bot constants
TRIGGER_PHRASE = "hey susbot"

# Load environment variables
load_dotenv()
TOKEN = os.getenv('DISCORD_TOKEN')

# Discord client init
intents = nextcord.Intents.all()
client = nextcord.Client(intents=intents)

AGENT_DESCRIPTION = """
    You are a helpful Discord chat bot named Susbot.
    You can use Google and scrape websites to help answer questions.
    """

# Per-user rate limit parameters
rate_limit_period = 5  # Seconds between allowed command executions for each user
user_last_command_time = {}  # Dictionary to track the last command time for each user
user_agents = {}
_reset_task = None


def create_agent():
    return Agent(
        driver=OpenAIDriver(model="gpt-4o-mini"),
        description=AGENT_DESCRIPTION,
        tools=[GoogleSerperApiTool(), WebScrapeTool()],
        max_iterations=10,
    )


def get_agent(user_id):
    agent = user_agents.get(user_id)
    if agent is None:
        agent = create_agent()
        user_agents[user_id] = agent
    return agent


async def rate_limiter(message):
    user_id = message.author.id
    current_time = datetime.now()

    # Check if the user has executed a command before
    if user_id in user_last_command_time:
        time_since_last_command = (current_time - user_last_command_time[user_id]).total_seconds()

        if time_since_last_command < rate_limit_period:
            remaining_time = rate_limit_period - time_since_last_command
            await message.channel.send(f"<@{user_id}>, please wait {remaining_time:.1f} seconds before using another command.")
            return False

    # Update the last command time for this user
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


# Discord on message event
@client.event
async def on_message(message):
    if message.content.lower().startswith(TRIGGER_PHRASE) and not message.author.bot:
        if await rate_limiter(message):
            await chat(message)


# Function for chat completion
async def chat(message):
    agent = get_agent(message.author.id)
    async with message.channel.typing():
        try:
            for chunk in agent.execute(message.content, stream=True):
                if isinstance(chunk, AgentResult):
                    await message.channel.send(chunk.content)
        except Exception as e:
            await message.channel.send(f"Sorry, I ran into the following error: {e}")

client.run(TOKEN)
