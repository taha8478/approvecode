"""Approval-gated file changes with backups, undo and all-at-once batches."""

from __future__ import annotations

import difflib
import hashlib
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import ui
from .config import MAX_WRITE_BYTES
from .i18n import t
from .redact import MARK
from .safety import Rules

PENDING_PREFIX = "\x00pending:"


@dataclass
class UndoEntry:
    rel: str
    backup: Path | None  # None means the file was newly created
    written_sha: str


@dataclass
class PendingChange:
    rel: str
    path: Path
    new: str  # LF-normalised content


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_text_raw(path: Path) -> str:
    """Read UTF-8 text without translating line endings."""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read()
    except UnicodeDecodeError:
        raise ValueError("Existing file is not valid UTF-8 text; refusing to modify it.") from None


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".agent-tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def resolve_pending(result: str, outcomes: list[str]) -> str:
    """Replace a queued-change marker with the real outcome of its batch."""
    if result.startswith(PENDING_PREFIX):
        return outcomes[int(result[len(PENDING_PREFIX) :])]
    return result


class Editor:
    def __init__(self, rules: Rules) -> None:
        self.rules = rules
        self.undo_stack: list[UndoEntry] = []
        self.change_count = 0  # number of files written by this session
        self.touched: set[str] = set()  # relative paths the agent changed (for /commit)
        self._queue: list[PendingChange] | None = None
        self._virtual: dict[Path, str] = {}  # content after queued (not yet applied) changes

    # --- batches: show every diff first, then ask once ---------------------------------

    def start_batch(self) -> None:
        self._queue, self._virtual = [], {}

    def cancel_batch(self) -> None:
        """Drop queued changes without applying them (e.g. after Ctrl+C)."""
        self._queue, self._virtual = None, {}

    def finish_batch(self) -> list[str]:
        """Ask once for everything queued and apply it. Returns one result per queued change."""
        queue, self._queue, self._virtual = self._queue or [], None, {}
        if not queue:
            return []
        prompt = (
            t("confirm_apply")
            if len(queue) == 1
            else t("confirm_batch", count=len(queue), files=len({c.rel for c in queue}))
        )
        if not ui.confirm(prompt):
            return ["User declined the edit. No file was changed."] * len(queue)
        results = []
        for change in queue:
            try:
                results.append(self._apply(change.rel, change.path, change.new))
            except (OSError, ValueError) as exc:
                results.append(f"Error while writing {change.rel}: {exc}")
        return results

    # --- public API used by tools / CLI ------------------------------------------------

    def write(self, rel: str, content: str) -> str:
        """Create a file or replace it completely."""
        path = self.rules.resolve(rel, for_write=True)
        if path.is_dir():
            raise ValueError("Path is a directory.")
        if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
            return f"Rejected: content is larger than {MAX_WRITE_BYTES} bytes."
        existed, old_raw = self._current(path)
        return self._commit(rel, path, existed, old_raw, content.replace("\r\n", "\n"))

    def edit(self, rel: str, old_str: str, new_str: str, replace_all: bool = False) -> str:
        """Replace ``old_str`` (must be unique unless ``replace_all``) with ``new_str``."""
        path = self.rules.resolve(rel, for_write=True)
        if path not in self._virtual and not path.is_file():
            raise ValueError("File does not exist. Use write_file to create a new file.")
        if not old_str:
            raise ValueError("old_str must not be empty.")
        _, old_raw = self._current(path)
        old = old_raw.replace("\r\n", "\n")
        old_str, new_str = old_str.replace("\r\n", "\n"), new_str.replace("\r\n", "\n")
        count = old.count(old_str)
        if count == 0:
            hint = (
                " Text shown as [REDACTED:...] is masked and cannot be edited; edit around it."
                if MARK in old_str
                else " Check whitespace and do not include the line-number prefix from read_file."
            )
            return "Rejected: old_str was not found in the file." + hint
        if count > 1 and not replace_all:
            return (
                f"Rejected: old_str matches {count} places. Include more surrounding lines "
                "to make it unique, or set replace_all to true."
            )
        new = old.replace(old_str, new_str) if replace_all else old.replace(old_str, new_str, 1)
        return self._commit(rel, path, True, old_raw, new)

    def undo(self) -> str:
        """Revert the most recent change made by this session (asks for confirmation)."""
        if not self.undo_stack:
            return t("undo_nothing")
        entry = self.undo_stack.pop()
        path = self.rules.resolve(entry.rel, for_write=True)
        warning = t("undo_warning") if path.exists() and _sha(path) != entry.written_sha else ""
        action = t("undo_restore") if entry.backup else t("undo_delete")
        if not ui.confirm(t("undo_prompt", action=action, path=entry.rel, warning=warning)):
            self.undo_stack.append(entry)
            return t("undo_cancelled")
        if entry.backup is not None:
            _atomic_write(path, read_text_raw(entry.backup))
            return t("undo_restored", path=entry.rel, backup=entry.backup.name)
        path.unlink(missing_ok=True)
        return t("undo_deleted", path=entry.rel)

    # --- internals ----------------------------------------------------------------------

    def _current(self, path: Path) -> tuple[bool, str]:
        """Content as the agent should see it: includes changes queued in the open batch."""
        if path in self._virtual:
            return True, self._virtual[path]
        if path.exists():
            return True, read_text_raw(path)
        return False, ""

    def _commit(self, rel: str, path: Path, existed: bool, old_raw: str, new: str) -> str:
        old = old_raw.replace("\r\n", "\n")
        if new.count(MARK) > old.count(MARK):
            raise ValueError(
                "The new content contains a [REDACTED:...] placeholder that is not in the file. "
                "Masked secrets must never be written back; leave those lines untouched."
            )
        diff_text = "".join(
            difflib.unified_diff(
                old.splitlines(True),
                new.splitlines(True),
                fromfile=f"a/{rel}" if existed else "/dev/null",
                tofile=f"b/{rel}",
            )
        )
        if not diff_text:
            return "No changes needed; file is already identical."

        ui.print_diff(diff_text)  # the WHOLE diff is shown; approval covers all of it
        if self._queue is not None:
            self._queue.append(PendingChange(rel, path, new))
            self._virtual[path] = new
            return f"{PENDING_PREFIX}{len(self._queue) - 1}"
        if not ui.confirm(t("confirm_apply")):
            return "User declined the edit. No file was changed."
        return self._apply(rel, path, new)

    def _apply(self, rel: str, path: Path, new: str) -> str:
        existed = path.exists()
        old_raw = read_text_raw(path) if existed else ""
        backup: Path | None = None
        note = ""
        if existed:
            backup_dir = self.rules.root / ".agent_backups"
            backup_dir.mkdir(exist_ok=True)
            marker = backup_dir / ".gitignore"
            if not marker.exists():
                marker.write_text("*\n", encoding="utf-8")  # keeps backups out of git status
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            backup = backup_dir / f"{stamp}_{path.name}.bak"
            shutil.copy2(path, backup)
            note = f" Backup: {backup.relative_to(self.rules.root).as_posix()}."
        else:
            path.parent.mkdir(parents=True, exist_ok=True)

        use_crlf = "\r\n" in old_raw  # keep the file's existing line endings
        _atomic_write(path, new.replace("\n", "\r\n") if use_crlf else new)
        self.undo_stack.append(UndoEntry(rel, backup, _sha(path)))
        self.change_count += 1
        self.touched.add(rel)
        return f"File updated: {rel}.{note}"
