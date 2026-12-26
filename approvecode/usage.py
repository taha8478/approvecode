"""Token accounting based on what the API reports (no local tokenizer needed)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int


class UsageTracker:
    """Adds up reported usage and learns how far our character-based estimate is off."""

    def __init__(self) -> None:
        self.total_prompt = 0
        self.total_completion = 0
        self.turn_prompt = 0
        self.turn_completion = 0
        self.last_prompt: int | None = None
        self.calibration = 1.0  # actual tokens / estimated tokens

    def begin_turn(self) -> None:
        self.turn_prompt = self.turn_completion = 0

    @property
    def turn_has_usage(self) -> bool:
        return self.turn_prompt > 0 or self.turn_completion > 0

    def record(self, usage: Usage | None, estimated_prompt: int) -> None:
        if usage is None:
            return
        self.total_prompt += usage.prompt_tokens
        self.total_completion += usage.completion_tokens
        self.turn_prompt += usage.prompt_tokens
        self.turn_completion += usage.completion_tokens
        self.last_prompt = usage.prompt_tokens
        if estimated_prompt > 0 and usage.prompt_tokens > 0:
            ratio = usage.prompt_tokens / estimated_prompt  # includes tool-schema overhead
            self.calibration = min(4.0, max(0.5, ratio))
