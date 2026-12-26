#!/usr/bin/env python3
"""Fill in the placeholders in this repository before publishing, or check that none are left.

    python scripts/prepare_release.py --github-user your-name --author "Your Full Name"
    python scripts/prepare_release.py --check        # used by the release workflow

The placeholders are the author name in LICENSE and the GitHub user name in the project URLs
and README links. Publishing with them still in place would put broken links on PyPI.

Safe to run on a repository that is already filled in (it then changes nothing). Invalid input is
refused before any file is touched, and if writing fails half way every file is restored.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_PLACEHOLDER = "YOUR_USERNAME"
AUTHOR_PLACEHOLDER = "YOUR NAME"
FILES = [
    "pyproject.toml", "README.md", "README.fa.md", "LICENSE", "SECURITY.md", "CONTRIBUTING.md",
    "CHANGELOG.md", "docs/RELEASING.md",
]  # fmt: skip
USER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
MAX_AUTHOR_LENGTH = 100


def target_files(root: Path) -> list[Path]:
    return [root / name for name in FILES if (root / name).is_file()]


def _read(path: Path) -> str:
    """Read without translating line endings, so a CRLF checkout stays CRLF."""
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write(path: Path, text: str) -> None:
    """Replace the file atomically (no half-written file if the process dies)."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def find_placeholders(root: Path | None = None) -> list[str]:
    """Return 'file: placeholder' for every placeholder still present."""
    root = ROOT if root is None else root  # looked up at call time, not when the function is defined
    found = []
    for path in target_files(root):
        text = _read(path)
        for placeholder in (USER_PLACEHOLDER, AUTHOR_PLACEHOLDER):
            if placeholder in text:
                found.append(f"{path.relative_to(root).as_posix()}: {placeholder}")
    return found


def validate(github_user: str, author: str) -> str:
    """Return the cleaned author name, or raise ValueError. Nothing is touched here."""
    if not USER_RE.fullmatch(github_user):
        raise ValueError("The GitHub user name may only contain letters, digits and single hyphens.")
    author = author.strip()
    if not author or len(author) > MAX_AUTHOR_LENGTH or any(ord(ch) < 32 for ch in author):
        raise ValueError(
            f"The author name must be one non-empty line of at most {MAX_AUTHOR_LENGTH} characters."
        )
    if author == AUTHOR_PLACEHOLDER:
        raise ValueError("The author name is still the placeholder; give your real name.")
    return author


def fill_placeholders(root: Path, github_user: str, author: str) -> list[str]:
    """Replace the placeholders; returns the files that changed.

    All input is validated and every new text is computed before the first write. If a write
    fails, the files already written are restored and the error is raised.
    """
    author = validate(github_user, author)
    pending: list[tuple[Path, str, str]] = []  # (path, old text, new text)
    for path in target_files(root):
        old = _read(path)
        new = old.replace(USER_PLACEHOLDER, github_user).replace(AUTHOR_PLACEHOLDER, author)
        if new != old:
            pending.append((path, old, new))

    done: list[tuple[Path, str]] = []
    try:
        for path, old, new in pending:
            _write(path, new)
            done.append((path, old))
    except OSError:
        for path, old in reversed(done):
            _write(path, old)  # best effort to put every file back
        raise
    return [path.relative_to(root).as_posix() for path, _, _ in pending]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--github-user", help="your GitHub user or organisation name")
    parser.add_argument("--author", help="the name for the license, e.g. 'Taha Example'")
    parser.add_argument("--check", action="store_true", help="only verify that no placeholder is left")
    parser.add_argument(
        "--root", type=Path, default=None, help="repository folder (default: this repository)"
    )
    args = parser.parse_args(argv)
    root = (args.root or ROOT).resolve()

    if args.check:
        left = find_placeholders(root)
        for item in left:
            print(f"placeholder still present -> {item}")
        if left:
            print("Run scripts/prepare_release.py --github-user NAME --author 'Full Name' first.")
            return 1
        print("No placeholders left.")
        return 0
    if not args.github_user or not args.author:
        parser.error("--github-user and --author are required (or use --check)")
    try:
        changed = fill_placeholders(root, args.github_user, args.author)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}")
        return 1
    print("Updated:", ", ".join(changed) if changed else "nothing (already filled in)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
