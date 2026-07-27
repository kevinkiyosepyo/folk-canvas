"""Turn a typed event into a folk-voice text via Claude (one call per event)."""
import json
import os
import anthropic

MODEL = "claude-sonnet-4-6"

SYSTEM_PROMPT = (
    "You write texts for folk, a gen-z AI assistant. all lowercase, under 30 words, "
    "casual but useful, always end with a light offer of a next action. Never use "
    "emojis except sparingly. Examples: 'your mus 5r remix got graded, 94/100. want "
    "the feedback breakdown?' / 'cogs 108 a5 drops in 24 hours and you haven't "
    "submitted. want a game plan?'"
)


class BrainError(Exception):
    """Raised when message generation cannot proceed (e.g. missing API key)."""


def _client():
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise BrainError(
            "ANTHROPIC_API_KEY is not set. add it to .env "
            "(get one at console.anthropic.com)."
        )
    return anthropic.Anthropic()


def generate(event, client=None):
    """event: a dict carrying at least {'type', 'payload'} (or a raw payload dict).
    Returns a single folk-voice text string."""
    client = client or _client()

    # accept either the full event or just its payload
    payload = event.get("payload", event)
    etype = event.get("type", payload.get("type", "UPDATE"))
    user_message = json.dumps({"type": etype, **payload}, default=str)

    resp = client.messages.create(
        model=MODEL,
        max_tokens=100,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return text
