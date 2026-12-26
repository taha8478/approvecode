"""Saving and resuming conversations (``--resume``)."""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import AGENT_HOME, MAX_SAVED_SESSIONS
from .redact import redact

VERSION = 1
ROLES = {"system", "user", "assistant", "tool"}


def sessions_dir() -> Path:
    return AGENT_HOME / "sessions"


_last_ns = 0


def _next_ns() -> int:
    """Wall-clock nanoseconds that never repeat or go backwards inside this process.

    Windows clocks and file times tick in steps of up to ~16 ms, so several saves in a row can
    carry the same timestamp. Order must not depend on it.
    """
    global _last_ns
    now = time.time_ns()
    _last_ns = now if now > _last_ns else _last_ns + 1
    return _last_ns


def new_session_path(root: Path) -> Path | None:
    try:
        sessions_dir().mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    # A random part keeps names unique even when the clock has not moved between two calls
    # (equal names would make two sessions overwrite each other).
    while True:
        path = sessions_dir() / f"{stamp}-{uuid.uuid4().hex[:8]}-{root.name or 'project'}.json"
        if not path.exists():
            return path


def _project_key(path: str | Path, flavour: Any = os.path) -> str:
    """Identity of a project folder: case-insensitive on Windows, tolerant of ``/`` vs ``\\``.

    ``flavour`` is ``os.path`` (the current system) or ``ntpath``/``posixpath``; tests pass one
    explicitly instead of patching ``os.path``, which on Windows is ``ntpath`` itself.
    """
    return flavour.normcase(flavour.normpath(str(path)))


def _mask(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)[0]
    if isinstance(value, dict):
        return {k: _mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def save_session(path: Path, root: Path, model: str, messages: list[dict]) -> bool:
    """Write the conversation atomically (secrets masked). Returns False if it could not be saved."""
    data = {
        "version": VERSION,
        "project": str(root),
        "model": model,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "saved_ns": _next_ns(),  # what "latest" means; file times are too coarse to rely on
        "messages": _mask(messages),
    }
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        _prune(keep=path)
    except OSError:
        tmp.unlink(missing_ok=True)
        return False
    return True


def _prune(keep: Path) -> None:
    """Delete the oldest sessions beyond the limit; the session just saved is never deleted."""
    entries = []
    for path in sessions_dir().glob("*.json"):
        if path == keep:
            continue
        try:
            entries.append((path.stat().st_mtime_ns, path.name, path))
        except OSError:
            continue  # vanished meanwhile
    entries.sort(reverse=True)
    for _, _, old in entries[MAX_SAVED_SESSIONS - 1 :]:
        old.unlink(missing_ok=True)


def find_latest(root: Path) -> Path | None:
    """The most recently saved session of exactly this project folder.

    "Most recent" is the ``saved_ns`` stored inside the file. Older files without it fall back to
    their modification time; ties are broken by modification time and then by name, so the result
    is the same on every run and never depends on directory listing order.
    """
    wanted = _project_key(root)
    best: tuple[tuple[int, int, str], Path] | None = None
    for path in sessions_dir().glob("*.json"):
        try:
            mtime = path.stat().st_mtime_ns
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("project"), str):
            continue
        if _project_key(data["project"]) != wanted:
            continue
        saved = data.get("saved_ns")
        key = (saved if isinstance(saved, int) and not isinstance(saved, bool) else mtime, mtime, path.name)
        if best is None or key > best[0]:
            best = (key, path)
    return best[1] if best else None


def _valid_message(m: object) -> bool:
    if not isinstance(m, dict) or m.get("role") not in ROLES:
        return False
    if not isinstance(m.get("content") or "", str):
        return False
    if not isinstance(m.get("tool_call_id", ""), str):
        return False
    calls = m.get("tool_calls") or []
    return isinstance(calls, list) and all(
        isinstance(c, dict) and isinstance(c.get("id", ""), str) for c in calls
    )


def is_consistent(messages: list[dict]) -> bool:
    """Every assistant tool call must be answered by exactly its tool results, in order."""
    pending: set[str] = set()
    for m in messages:
        role = m.get("role")
        if role == "tool":
            if m.get("tool_call_id") not in pending:
                return False
            pending.discard(m["tool_call_id"])
        elif pending:
            return False
        elif role == "assistant":
            pending = {c.get("id", "") for c in m.get("tool_calls") or []}
    return not pending


def load_session(path: Path) -> list[dict]:
    """Load and sanity-check saved messages (without the system message)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(str(exc)) from None
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError("unsupported session file")
    messages = data.get("messages")
    if not isinstance(messages, list):
        raise ValueError("unsupported session file")
    if not all(_valid_message(m) for m in messages):
        raise ValueError("session file contains invalid messages")
    messages = [m for m in messages if m["role"] != "system"]
    while messages and not is_consistent(messages):  # cut back to before the broken turn
        last_user = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
        messages = messages[:last_user]
    return messages
