"""Take a snapshot before every agent turn."""

import json
import sys

from .gitio import Repo
from .snapshot import save

COMMAND = "coding-agent-undo hook"
_EVENTS = {
    "claude": ("UserPromptSubmit", ".claude/settings.json or ~/.claude/settings.json"),
    "codex": ("UserPromptSubmit", "~/.codex/hooks.json, then trust it once with /hooks"),
    "gemini": ("BeforeAgent", ".gemini/settings.json or ~/.gemini/settings.json"),
}
AGENTS = tuple(_EVENTS)
_SECONDS = 8  # per Git command


def config(agent: str) -> tuple[str, str]:
    """Return the JSON to add, and the file it belongs in."""
    event, place = _EVENTS[agent]
    # Gemini CLI counts milliseconds, the others count seconds
    timeout = 20_000 if agent == "gemini" else 20
    hook = {"type": "command", "command": f"{COMMAND} {agent}", "timeout": timeout}
    return json.dumps({"hooks": {event: [{"hooks": [hook]}]}}, indent=2), place


def run(agent: str, text: str) -> None:
    """Never stops the agent: problems go to stderr, and stdout stays empty.

    Agents may add a hook's stdout to the conversation.
    """
    try:
        data = json.loads(text) if text.strip() else {}
        folder = data.get("cwd") if isinstance(data, dict) else None
        save(Repo(folder or ".", timeout=_SECONDS), "turn", agent)
    except Exception as error:
        print(f"coding-agent-undo: no snapshot: {error}", file=sys.stderr)
