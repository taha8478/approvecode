"""Optional display support for right-to-left text (Persian, Arabic) in terminals.

Most terminals (including Windows Terminal and the classic console) do not reorder or join
Persian letters. With ``--rtl`` each line containing RTL text is reshaped and reordered so it
looks right on such terminals. It needs the optional packages ``arabic-reshaper`` and
``python-bidi`` (``pip install "approvecode[rtl]"``). Do not enable it on terminals
that already support RTL, or the text would be reversed twice.
"""

from __future__ import annotations

import re
import shutil
import textwrap
from typing import Any

_RTL_CHARS = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]")
_enabled = False
_reshape: Any = None
_get_display: Any = None


def enable() -> None:
    """Turn RTL display on. Raises RuntimeError with install instructions if unavailable."""
    global _enabled, _reshape, _get_display
    try:
        import arabic_reshaper
        from bidi import get_display
    except ImportError:
        raise RuntimeError(
            'RTL display needs extra packages: pip install "approvecode[rtl]" '
            "(or: pip install arabic-reshaper python-bidi)"
        ) from None
    _reshape, _get_display, _enabled = arabic_reshaper.reshape, get_display, True


def disable() -> None:
    global _enabled
    _enabled = False


def is_enabled() -> bool:
    return _enabled


def has_rtl(text: str) -> bool:
    return bool(_RTL_CHARS.search(text))


def shape_line(line: str, width: int | None = None) -> str:
    """Return ``line`` ready for display. Lines without RTL characters are untouched."""
    if not _enabled or not has_rtl(line):
        return line
    width = width or shutil.get_terminal_size((100, 24)).columns
    indent = len(line) - len(line.lstrip())
    pieces = textwrap.wrap(line.strip(), width=max(20, width - 2 - indent)) or [""]
    shaped = []
    for piece in pieces:
        visual = _get_display(_reshape(piece), base_dir="R")
        shaped.append(visual.rjust(width - 1))  # right-align like RTL text
    return "\n".join(shaped)


def shape_text(text: str) -> str:
    if not _enabled:
        return text
    return "\n".join(shape_line(line) for line in text.split("\n"))
