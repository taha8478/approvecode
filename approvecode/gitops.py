"""Small, safe wrappers around the git command line. Never pushes or touches remotes."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .config import SECRET_ENV_VARS

MAX_DIFF_CHARS = 60_000


class GitError(RuntimeError):
    """A git command failed or git is not available."""


def _git(root: Path, *args: str, check: bool = True, timeout: int = 60) -> str:
    exe = shutil.which("git")
    if exe is None:
        raise GitError("git was not found on PATH.")
    env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        proc = subprocess.run(
            [exe, "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} timed out.") from None
    except OSError as exc:
        raise GitError(str(exc)) from None
    if check and proc.returncode != 0:
        raise GitError((proc.stderr or proc.stdout).strip() or f"git {args[0]} failed")
    return proc.stdout


def is_repo(root: Path) -> bool:
    try:
        return _git(root, "rev-parse", "--is-inside-work-tree").strip() == "true"
    except GitError:
        return False


def current_branch(root: Path) -> str:
    return _git(root, "branch", "--show-current").strip() or "(detached HEAD)"


def diff(root: Path, files: list[str] | None = None) -> str:
    """Uncommitted changes (tracked files) plus the names of new untracked files."""
    spec = ["--", *files] if files else []
    text = _git(root, "diff", "--no-color", "HEAD", *spec, check=False)
    if not text and not _has_head(root):
        text = _git(root, "diff", "--no-color", "--cached", *spec, check=False)
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", *spec).split("\n")
    names = [n for n in untracked if n]
    if names:
        text += "\n# untracked files:\n" + "\n".join(f"#   {n}" for n in names) + "\n"
    if len(text) > MAX_DIFF_CHARS:
        text = text[:MAX_DIFF_CHARS] + "\n# ... diff truncated ...\n"
    return text


def _has_head(root: Path) -> bool:
    return bool(_git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False).strip())


def changed_files(root: Path, files: list[str]) -> list[str]:
    """Which of ``files`` actually differ from the last commit (or are new)."""
    if not files:
        return []
    out = _git(root, "status", "--porcelain", "-z", "--", *files)
    return sorted({entry[3:] for entry in out.split("\0") if len(entry) > 3})


def create_branch(root: Path, name: str) -> None:
    _git(root, "check-ref-format", "--branch", name)
    _git(root, "switch", "-c", name)


def commit(root: Path, files: list[str], message: str) -> str:
    """Commit exactly ``files`` (other staged changes are left alone). Returns 'hash subject'."""
    if not message.strip():
        raise GitError("Commit message is empty.")
    _git(root, "add", "-A", "--", *files)
    _git(root, "commit", "-m", message, "--", *files)
    return _git(root, "log", "-1", "--format=%h %s").strip()
