"""Keep the conversation within a token budget."""

from __future__ import annotations

from typing import Any

from .config import MAX_CONTEXT_TOKENS

Message = dict[str, Any]
PLACEHOLDER = "[tool output omitted to save context: {n} characters]"


def _chars(message: Message) -> int:
    total = len(message.get("content") or "")
    for call in message.get("tool_calls") or []:
        function = call.get("function", {})
        total += len(function.get("name", "")) + len(function.get("arguments", ""))
    return total


def estimate_tokens(messages: list[Message]) -> int:
    """Rough estimate (about 4 characters per token). Good enough for budgeting."""
    return sum(_chars(m) // 4 + 4 for m in messages)


def compact_old_tool_outputs(messages: list[Message], keep_turns: int = 2) -> int:
    """Replace big tool results from older turns with a short placeholder."""
    users = [i for i, m in enumerate(messages) if m["role"] == "user"]
    if len(users) <= keep_turns:
        return 0
    boundary = users[-keep_turns]
    changed = 0
    for i in range(boundary):
        m = messages[i]
        if m["role"] == "tool" and len(m.get("content") or "") > 200:
            m["content"] = PLACEHOLDER.format(n=len(m["content"]))
            changed += 1
    return changed


def fit_context(
    messages: list[Message], max_tokens: int = MAX_CONTEXT_TOKENS, calibration: float = 1.0
) -> None:
    """Shrink history until it fits: first old tool outputs, then whole old turns.

    ``calibration`` scales our rough estimate to the real usage reported by the API.

    Turns are dropped at user-message boundaries so tool calls never lose their results.
    The system message and the latest turn are always kept.
    """

    def size() -> float:
        return estimate_tokens(messages) * calibration  # calibration comes from real API usage

    if size() <= max_tokens:
        return
    compact_old_tool_outputs(messages)
    while size() > max_tokens:
        users = [i for i, m in enumerate(messages) if m["role"] == "user"]
        if len(users) <= 1:
            break
        del messages[1 : users[1]]
