"""Terminal UI helpers: colored diffs, input with history, approval prompts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.text import Text

from . import rtl
from .i18n import t

console = Console(highlight=False)


def _out(text: Text) -> None:
    """Print without inserting line breaks: the terminal itself wraps long lines."""
    console.print(text, soft_wrap=True)


_session: Any = None
YES_ANSWERS = {"y", "yes", "ب", "بله", "آره"}


def say(message: str = "") -> None:
    """Print a message (RTL-shaped when --rtl is on)."""
    print(rtl.shape_text(message))


def print_diff(diff_text: str, title: str | None = None) -> None:
    """Print a unified diff with colors (plain text when output is not a terminal)."""
    _out(Text("=" * 72, style="dim"))
    _out(Text(rtl.shape_text(title or t("diff_header")), style="bold"))
    for line in diff_text.splitlines():
        if line.startswith(("+++", "---")):
            style = "bold"
        elif line.startswith("@@"):
            style = "cyan"
        elif line.startswith("+"):
            style = "green"
        elif line.startswith("-"):
            style = "red"
        else:
            style = ""
        _out(Text(line, style=style))
    _out(Text("=" * 72, style="dim"))


def info(message: str) -> None:
    _out(Text(rtl.shape_text(message), style="dim"))


def warn(message: str) -> None:
    _out(Text(rtl.shape_text(message), style="yellow"))


def error(message: str) -> None:
    _out(Text(rtl.shape_text(message), style="bold red"))


def ask(prompt: str) -> str:
    """Ask a free-form question; returns an empty string at end of input."""
    try:
        return input(rtl.shape_text(prompt)).strip()
    except EOFError:
        return ""


def confirm(prompt: str) -> bool:
    return ask(prompt).lower() in YES_ANSWERS


def read_line(prompt: str, history_file: Path | None = None) -> str:
    """Read one line. Uses prompt_toolkit (history, line editing) on a real terminal."""
    global _session
    if sys.stdin.isatty() and sys.stdout.isatty():
        try:
            if _session is None:
                from prompt_toolkit import PromptSession
                from prompt_toolkit.history import FileHistory, InMemoryHistory

                if history_file is not None:
                    history_file.parent.mkdir(parents=True, exist_ok=True)
                _session = PromptSession(
                    history=FileHistory(str(history_file)) if history_file else InMemoryHistory()
                )
            return _session.prompt(prompt)
        except ImportError:
            pass
    return input(prompt)
