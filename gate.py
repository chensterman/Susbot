import os

import requests

# TypeSafe's Noul starting point is 0.7 for yes. A false reply interrupts a
# channel conversation, so this gate uses the stricter published yes band.
DEFAULT_REPLY_THRESHOLD = 0.8
JEV_MODEL = os.getenv("JEV_MODEL", "typesafe/jev-1.14")
DECISIONS_URL = "https://openrouter.ai/api/v1/decisions"
REQUEST_TIMEOUT = 15


def reply_threshold() -> float:
    raw = os.getenv("REPLY_THRESHOLD", str(DEFAULT_REPLY_THRESHOLD))
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_REPLY_THRESHOLD
    if 0.0 <= value <= 1.0:
        return value
    return DEFAULT_REPLY_THRESHOLD


def addressed_probability(state: dict) -> float:
    """Return Jev's probability that the message is asking Susbot to respond."""
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set")

    response = requests.post(
        DECISIONS_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": JEV_MODEL,
            "state": state,
            "questions": {
                "addressed_to_susbot": {
                    "type": "noul",
                    "instructions": (
                        "Is the writer addressing Susbot, or asking Susbot to answer or do something?"
                    ),
                    "criteria": {
                        "true": (
                            "The message is directed at Susbot, continues a conversation with Susbot, "
                            "or asks Susbot for help."
                        ),
                        "false": (
                            "The message is aimed at other people in the channel, or is not asking "
                            "Susbot to respond."
                        ),
                    },
                }
            },
        },
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    answer = response.json()["answers"]["addressed_to_susbot"]
    if answer.get("type") != "noul":
        raise RuntimeError("Jev returned an unexpected answer type")
    probability = float(answer["noul"])
    if not 0.0 <= probability <= 1.0:
        raise RuntimeError("Jev returned a probability outside 0 to 1")
    return probability


def should_reply_from_probability(probability: float, threshold: float | None = None) -> bool:
    cutoff = DEFAULT_REPLY_THRESHOLD if threshold is None else threshold
    return probability >= cutoff
