"""Read-only project inspection: listing, reading (with line ranges) and searching."""

from __future__ import annotations

import os
import re
import stat
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import regex

from .config import (
    MAX_FILE_BYTES,
    MAX_LIST_FILES,
    MAX_RANGE_FILE_BYTES,
    MAX_READ_LINES,
    MAX_SEARCH_FILES,
    MAX_SEARCH_HITS,
    REGEX_TIMEOUT_SECONDS,
    SEARCH_TIME_LIMIT_SECONDS,
)
from .safety import SOURCE_SUFFIXES, Rules

# Windows reparse-point tags. (The names in the stat module exist only on Windows, so they are
# spelled out here.) Only these two redirect to another place; other reparse points, such as the
# cloud placeholders of OneDrive, are ordinary files and folders and must keep working.
_REPARSE_SYMLINK = 0xA000000C
_REPARSE_JUNCTION = 0xA0000003


def _is_link(path: Path) -> bool:
    """A symlink, or a Windows directory junction, which os.walk() and DirEntry.is_symlink() do
    NOT report as links: such a folder would list and search files outside the project."""
    try:
        info = os.lstat(path)
    except OSError:
        return True  # cannot be inspected: do not follow it
    if stat.S_ISLNK(info.st_mode):
        return True
    return getattr(info, "st_reparse_tag", 0) in (_REPARSE_SYMLINK, _REPARSE_JUNCTION)


def iter_source_files(rules: Rules) -> Iterator[Path]:
    """Yield source files in a stable order, pruning ignored folders *before* descending.

    Symlinks and junctions (files and folders) are skipped so a link cannot expose files outside
    the project.
    """
    root = rules.root
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        rel_base = base.relative_to(root)
        dirnames[:] = sorted(
            d for d in dirnames if not rules.is_ignored(rel_base / d, is_dir=True) and not _is_link(base / d)
        )
        for name in sorted(filenames):
            path = base / name
            if path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            if rules.is_sensitive(path) or _is_link(path) or rules.is_ignored(rel_base / name):
                continue
            yield path


def scan_project(rules: Rules) -> str:
    lines: list[str] = []
    for path in iter_source_files(rules):
        if len(lines) >= MAX_LIST_FILES:
            lines.append("... listing truncated at file limit; use search_code to find files ...")
            break
        lines.append(path.relative_to(rules.root).as_posix())
    return "\n".join(lines) if lines else "(No source files found.)"


def read_project_file(
    rules: Rules, relative: str, start_line: int | None = None, end_line: int | None = None
) -> str:
    """Return numbered lines of a file. Big files must be read in ranges."""
    path = rules.resolve(relative)
    if not path.is_file():
        raise ValueError("File does not exist.")
    size = path.stat().st_size
    ranged = start_line is not None or end_line is not None
    if size > MAX_RANGE_FILE_BYTES:
        raise ValueError(f"File is too large to read (limit {MAX_RANGE_FILE_BYTES} bytes).")
    if size > MAX_FILE_BYTES and not ranged:
        raise ValueError(
            f"File is large ({size} bytes). Read it in pieces with start_line and end_line, "
            "or use search_code to locate what you need."
        )
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        raise ValueError("File is not valid UTF-8 text.") from None

    total = len(lines)
    if total == 0:
        return f"# {relative} (empty file)"
    start = max(1, start_line or 1)
    end = min(total, end_line or total)
    if start > total:
        raise ValueError(f"start_line {start} is past the end of the file ({total} lines).")
    if end < start:
        raise ValueError("end_line must be greater than or equal to start_line.")
    truncated = end - start + 1 > MAX_READ_LINES
    if truncated:
        end = start + MAX_READ_LINES - 1

    body = "\n".join(f"{n:>6}\t{lines[n - 1]}" for n in range(start, end + 1))
    result = f"# {relative} (lines {start}-{end} of {total})\n{body}"
    if truncated:
        result += f"\n# ... truncated; continue with start_line={end + 1}"
    return result


def _found(pattern: Any, text: str, user_regex: bool) -> bool:
    if user_regex:  # a `regex` pattern: raises TimeoutError when it backtracks too much
        return pattern.search(text, timeout=REGEX_TIMEOUT_SECONDS) is not None
    return pattern.search(text) is not None


def search_project(
    rules: Rules,
    query: str,
    *,
    use_regex: bool = False,
    case_sensitive: bool = False,
    context_lines: int = 0,
    path: str | None = None,
) -> str:
    """Search source files. Match lines are ``file:line: text``; context lines use ``-``."""
    if not query.strip():
        return "Search query is empty."
    flags = 0 if case_sensitive else re.I
    try:
        # Patterns written by the model run with the `regex` module so that a pattern with
        # catastrophic backtracking is stopped (re has no timeout) instead of freezing the agent.
        pattern: Any = regex.compile(query, flags) if use_regex else re.compile(re.escape(query), flags)
    except (re.error, regex.error) as exc:
        raise ValueError(f"Invalid regular expression: {exc}") from None
    deadline = time.monotonic() + SEARCH_TIME_LIMIT_SECONDS
    ctx = max(0, min(context_lines, 5))
    scope = rules.resolve(path) if path else None
    if scope is not None and not scope.exists():
        raise ValueError("The given path does not exist.")

    out: list[str] = []
    hits = scanned = 0
    truncated = False
    for fpath in iter_source_files(rules):
        if scope is not None and scope != fpath and scope not in fpath.parents:
            continue
        scanned += 1
        if scanned > MAX_SEARCH_FILES:
            truncated = True
            break
        try:
            if fpath.stat().st_size > MAX_FILE_BYTES:
                continue
            lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        if time.monotonic() > deadline:
            truncated = True
            break
        try:
            matches = [i for i, line in enumerate(lines) if _found(pattern, line[:2000], use_regex)]
        except TimeoutError:
            raise ValueError(
                "The regular expression is too slow (probably catastrophic backtracking). "
                "Use a simpler pattern or a literal search."
            ) from None
        if not matches:
            continue
        room = MAX_SEARCH_HITS - hits
        if len(matches) > room:
            matches, truncated = matches[:room], True
        hits += len(matches)

        ranges: list[list[int]] = []  # merged [lo, hi] windows around matches
        for i in matches:
            lo, hi = max(0, i - ctx), min(len(lines) - 1, i + ctx)
            if ranges and lo <= ranges[-1][1] + 1:
                ranges[-1][1] = hi
            else:
                ranges.append([lo, hi])
        match_set = set(matches)
        rel = fpath.relative_to(rules.root).as_posix()
        for n, (lo, hi) in enumerate(ranges):
            if ctx and (n or out):
                out.append("--")
            for i in range(lo, hi + 1):
                sep = ":" if i in match_set else "-"
                out.append(f"{rel}:{i + 1}{sep} {lines[i][:240]}")
        if truncated:
            break
    if not out:
        if truncated:  # do not claim "no matches" when the search was cut short
            return (
                "No matches found in the files searched; the search stopped at a limit (time or file count)."
            )
        return "No matches found."
    return "\n".join(out) + ("\n... results truncated ..." if truncated else "")
