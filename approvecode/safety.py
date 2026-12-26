"""Path rules: what the agent may see and touch."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath

import pathspec

DEFAULT_IGNORED_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
        ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", ".next",
        ".nuxt", ".turbo", ".agent_backups",
    }
)  # fmt: skip
DEFAULT_SENSITIVE_NAMES = frozenset(
    {
        ".env", ".env.local", ".env.production", "id_rsa", "id_dsa", "id_ecdsa",
        "id_ed25519", "credentials.json", "secrets.json", ".npmrc", ".pypirc",
        ".netrc", ".git-credentials",
    }
)  # fmt: skip
SENSITIVE_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".keystore"})
SOURCE_SUFFIXES = frozenset(
    {
        ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".md", ".txt",
        ".toml", ".yaml", ".yml", ".ini", ".cfg", ".html", ".css", ".scss", ".sql",
        ".sh", ".ps1", ".bat", ".xml", ".java", ".kt", ".cs", ".cpp", ".c", ".h",
        ".hpp", ".go", ".rs", ".php", ".rb", ".swift", ".dart", ".vue", ".svelte",
    }
)  # fmt: skip
# Readable, but the agent may never modify it (it controls what the agent is allowed to run).
PROTECTED_FILES = frozenset({".approvecode.toml"})


def is_sensitive_name(name: str, extra: frozenset[str] = frozenset()) -> bool:
    lowered = name.lower()
    return (
        lowered in DEFAULT_SENSITIVE_NAMES
        or lowered in extra
        or Path(lowered).suffix in SENSITIVE_SUFFIXES
        or lowered.startswith(".env")
    )


OUTSIDE = "Path is outside the selected project."


def _looks_absolute(text: str) -> bool:
    """True for every spelling that is not a plain relative path, in Windows or POSIX style, on
    any system: drive paths (with or without a slash after the colon), UNC shares, device paths,
    paths that start with a slash, and Windows paths that start with a lone backslash."""
    win = PureWindowsPath(text)
    return bool(win.drive or win.root or PurePosixPath(text).is_absolute())


def _check_components(relative: str) -> None:
    """Reject spellings that name a different file than they look like (``relative`` uses ``/``).

    Windows drops trailing dots and spaces (``.env.`` and ``.env `` open ``.env``) and treats
    ``name:stream`` as an alternate data stream of ``name``. Such a name would slip past the
    lists of hidden and protected files, most dangerously when *creating* a file.
    """
    for part in relative.split("/"):
        if part in ("", ".", ".."):
            continue
        if ":" in part or part.endswith((" ", ".")) or any(ord(ch) < 32 for ch in part):
            raise ValueError(
                "Path has a character or ending that is not allowed (':', control, trailing dot/space)."
            )


class Rules:
    """Decides which paths inside one project folder are visible to the agent."""

    def __init__(
        self,
        root: Path,
        *,
        ignore_dirs: tuple[str, ...] = (),
        ignore_globs: tuple[str, ...] = (),
        sensitive_names: tuple[str, ...] = (),
        respect_gitignore: bool = True,
    ) -> None:
        self.root = root.resolve()
        self.ignored_dirs = DEFAULT_IGNORED_DIRS | {d.lower() for d in ignore_dirs}
        self.sensitive_names = frozenset(n.lower() for n in sensitive_names)
        lines: list[str] = []
        gitignore = self.root / ".gitignore"
        if respect_gitignore and gitignore.is_file():
            lines += gitignore.read_text(encoding="utf-8", errors="ignore").splitlines()
        lines += list(ignore_globs)
        self._spec = pathspec.GitIgnoreSpec.from_lines(lines) if lines else None

    def is_sensitive(self, path: Path) -> bool:
        return is_sensitive_name(path.name, self.sensitive_names)

    def is_ignored(self, rel: Path, *, is_dir: bool = False) -> bool:
        """``rel`` is relative to the project root (only the part inside the project is checked,
        so a project that lives under e.g. ``C:\\build\\app`` still works)."""
        if any(part.lower() in self.ignored_dirs for part in rel.parts):
            return True
        if self._spec is None:
            return False
        posix = rel.as_posix() + ("/" if is_dir else "")
        return self._spec.match_file(posix)

    def _relative_from_absolute(self, text: str) -> str:
        """Turn an absolute path that lies inside the project into a relative one.

        Everything else is "outside the project". This is decided *before* any other check, so the
        answer is always clear (the colon of a drive letter must not look like an alternate data
        stream), and without touching the file system whenever possible: on Windows, resolving a
        UNC path (a network share) would open a network connection and can leak credentials.
        """
        if PureWindowsPath(text).drive.startswith("\\\\"):  # UNC share or a device path (two backslashes)
            raise ValueError(OUTSIDE)
        native = Path(text)
        if not native.is_absolute():  # C:name, \name without a drive, or a Windows path on POSIX
            raise ValueError(OUTSIDE)
        try:  # purely lexical: no file system access
            return Path(os.path.normpath(native)).relative_to(self.root).as_posix()
        except ValueError:
            pass
        try:  # the project may be reached through an alias (symlinked folder, 8.3 name)
            return native.resolve().relative_to(self.root).as_posix()
        except (ValueError, OSError, RuntimeError):
            raise ValueError(OUTSIDE) from None

    def _check_for_loops(self, candidate: Path) -> None:
        """stat() every existing part of the path, from the project folder downwards.

        Since Python 3.13 ``resolve()`` returns a symlink loop unresolved instead of raising, so a
        loop has to be found by following the links. Looking only at the final path is not enough:
        on Windows ``stat("loop")`` fails with a loop error but ``stat("loop/x.py")`` just reports
        "not found", which would pass for a new file. A part that does not exist yet ends the walk
        (new files and folders are fine); any other error propagates to the caller.
        """
        try:
            parts = candidate.relative_to(self.root).parts
        except ValueError:
            return  # outside the project: the caller rejects it with a clearer message
        current = self.root
        for part in parts:
            current = current / part
            try:
                os.stat(current)
            except (FileNotFoundError, NotADirectoryError):
                return

    def resolve(self, relative: str, *, for_write: bool = False) -> Path:
        """Resolve ``relative`` inside the project or raise ValueError."""
        text = relative.replace("\\", "/")  # a backslash separates folders on every system
        if _looks_absolute(text):
            text = self._relative_from_absolute(text)
        _check_components(text)
        try:
            candidate = (self.root / text).resolve()
            self._check_for_loops(candidate)
        except (OSError, RuntimeError, ValueError):  # symlink loops, over-long names, NUL bytes
            raise ValueError("Invalid path (symlink loop, over-long name or inaccessible).") from None
        try:
            inside = candidate.relative_to(self.root)
        except ValueError:
            raise ValueError(OUTSIDE) from None
        if self.is_ignored(inside) or any(
            is_sensitive_name(part, self.sensitive_names) for part in inside.parts
        ):
            raise ValueError("This path is excluded for safety.")
        if for_write and inside.as_posix().lower() in PROTECTED_FILES:
            raise ValueError("This file is protected and can only be edited by the user.")
        return candidate
