import ipaddress
import json
import os
import socket
from urllib.parse import urlparse

import requests
from agents import Agent, function_tool
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from messenger import MessengerError, draft_message

load_dotenv()

MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
MAX_TURNS = 10
SEARCH_RESULT_LIMIT = 5
SCRAPE_CHAR_LIMIT = 4000
REQUEST_TIMEOUT = 15

AGENT_INSTRUCTIONS = """
You are a helpful Discord chat bot named Susbot. Speak as Susbot. Never speak as Leon or as anyone else, and never pretend a message came from another person.
Use google_search when a question needs current information or sources.
Use scrape_website when a search result or a URL the user shared needs to be read.
If Leon asks you to message someone, call draft_direct_message with one person and the message. Show him the draft. Do not say the message was sent. It is sent only after Leon confirms.
Never message more than one person, and never offer to contact people who did not ask to hear from Susbot.
Keep replies concise enough for Discord. Cite links when you used search or a page.
If a tool fails, say what failed and answer with what you still know.
""".strip()


def _is_public_http_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    try:
        addresses = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            return False
    return True


@function_tool
def google_search(query: str) -> str:
    """Search Google and return the top organic results.

    Args:
        query: The search query.
    """
    api_key = os.getenv("SERP_API_KEY")
    if not api_key:
        return "Search is unavailable because SERP_API_KEY is not set."

    try:
        response = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            data=json.dumps({"q": query}),
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        organic = response.json().get("organic") or []
    except Exception as exc:
        return f"Google search failed: {exc}"

    if not organic:
        return "No search results found."

    lines = []
    for item in organic[:SEARCH_RESULT_LIMIT]:
        title = item.get("title") or "Untitled"
        link = item.get("link") or ""
        snippet = item.get("snippet") or ""
        lines.append(f"{title}\n{link}\n{snippet}".strip())
    return "\n\n".join(lines)


@function_tool
def scrape_website(url: str) -> str:
    """Fetch a public web page and return its visible text.

    Args:
        url: The http or https URL to read.
    """
    if not _is_public_http_url(url):
        return "Only public http and https pages can be scraped."

    try:
        response = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": "Susbot/1.0"},
        )
        response.raise_for_status()
    except Exception as exc:
        return f"Could not fetch {url}: {exc}"

    content_type = response.headers.get("Content-Type", "")
    if "html" not in content_type and "text" not in content_type and content_type:
        return f"Skipped {url} because it is not a text page ({content_type})."

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    if not text:
        return f"No readable text found at {url}."
    if len(text) > SCRAPE_CHAR_LIMIT:
        text = text[:SCRAPE_CHAR_LIMIT] + "..."
    return text


@function_tool
async def draft_direct_message(recipient: str, message: str) -> str:
    """Prepare one direct message for Leon to review. This never sends the message.

    Args:
        recipient: One person's name, mention, or Discord user ID.
        message: The message Leon wants Susbot to pass along.
    """
    try:
        return await draft_message(recipient, message)
    except MessengerError as exc:
        return str(exc)


def create_agent() -> Agent:
    return Agent(
        name="Susbot",
        instructions=AGENT_INSTRUCTIONS,
        model=MODEL,
        tools=[google_search, scrape_website, draft_direct_message],
    )
