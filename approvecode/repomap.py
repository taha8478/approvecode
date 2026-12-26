"""A compact map of classes and functions per file, so large projects can be understood
without reading every file. Python uses the real parser; other languages use simple
line patterns (good enough for orientation, not for refactoring)."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable

from .config import MAX_FILE_BYTES, MAX_MAP_CHARS
from .project import iter_source_files
from .safety import Rules

Symbol = tuple[int, str, int]  # (indent level, label, line number)


def _py_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    a = node.args
    names = [x.arg for x in a.posonlyargs + a.args]
    if a.vararg:
        names.append("*" + a.vararg.arg)
    names += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        names.append("**" + a.kwarg.arg)
    text = ", ".join(names)
    return text if len(text) <= 60 else text[:57] + "..."


def _py_symbols(source: str) -> list[Symbol]:
    out: list[Symbol] = []
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            out.append((0, f"class {node.name}", node.lineno))
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                    out.append((1, f"def {item.name}({_py_signature(item)})", item.lineno))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            out.append((0, f"def {node.name}({_py_signature(node)})", node.lineno))
    return out


def _regex_symbols(patterns: list[tuple[re.Pattern[str], str]]) -> Callable[[str], list[Symbol]]:
    def extract(source: str) -> list[Symbol]:
        out: list[Symbol] = []
        for number, line in enumerate(source.splitlines(), 1):
            for pattern, label in patterns:
                match = pattern.match(line)
                if match:
                    out.append((0, label.format(*match.groups()), number))
                    break
        return out

    return extract


def _compile(*items: tuple[str, str]) -> list[tuple[re.Pattern[str], str]]:
    return [(re.compile(p), label) for p, label in items]


_JS = _regex_symbols(
    _compile(
        (r"(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)", "function {}"),
        (r"(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)", "class {}"),
        (r"(?:export\s+)?(interface|enum|type)\s+(\w+)", "{} {}"),
        (r"(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>", "function {}"),
    )
)
_GO = _regex_symbols(
    _compile(
        (r"func\s+\((?:\w+\s+)?\*?(\w+)\)\s*(\w+)", "func ({}) {}"),
        (r"func\s+(\w+)", "func {}"),
        (r"type\s+(\w+)\s+(struct|interface)", "type {} ({})"),
    )
)
_RUST = _regex_symbols(
    _compile(
        (r"\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+(\w+)", "fn {}"),
        (r"(?:pub(?:\([^)]*\))?\s+)?(struct|enum|trait)\s+(\w+)", "{} {}"),
        (r"impl(?:<[^>]*>)?\s+(?:[\w:<>]+\s+for\s+)?(\w+)", "impl {}"),
    )
)
_RUBY = _regex_symbols(
    _compile(
        (r"\s*(class|module)\s+([\w:]+)", "{} {}"),
        (r"\s*def\s+((?:self\.)?\w+[?!=]?)", "def {}"),
    )
)
_CLIKE = _regex_symbols(
    _compile(
        (
            r"\s{0,4}(?:[\w@\[\]]+\s+){0,4}(class|interface|enum|struct|trait|object|protocol)\s+(\w+)",
            "{} {}",
        ),
    )
)
_SHELL = _regex_symbols(_compile((r"(?:function\s+)?(\w+)\s*\(\)\s*\{", "function {}")))

_BY_SUFFIX: dict[str, Callable[[str], list[Symbol]]] = {
    ".py": _py_symbols,
    **dict.fromkeys((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"), _JS),
    ".go": _GO,
    ".rs": _RUST,
    ".rb": _RUBY,
    **dict.fromkeys((".java", ".kt", ".cs", ".swift", ".dart", ".php"), _CLIKE),
    ".sh": _SHELL,
}


def build_repo_map(rules: Rules, path: str | None = None, max_chars: int = MAX_MAP_CHARS) -> str:
    """Return ``file`` headings with their classes and functions (and line numbers)."""
    scope = rules.resolve(path) if path else None
    if scope is not None and not scope.exists():
        raise ValueError("The given path does not exist.")

    blocks: list[str] = []
    used = skipped = files = symbols = 0
    for fpath in iter_source_files(rules):
        if scope is not None and scope != fpath and scope not in fpath.parents:
            continue
        files += 1
        extractor = _BY_SUFFIX.get(fpath.suffix.lower())
        found: list[Symbol] = []
        note = ""
        if extractor is not None:
            try:
                if fpath.stat().st_size > MAX_FILE_BYTES:
                    note = "  (too large to map)"
                else:
                    found = extractor(fpath.read_text(encoding="utf-8", errors="ignore"))
            except SyntaxError:
                note = "  (could not be parsed)"
            except OSError:
                continue
        symbols += len(found)
        lines = [fpath.relative_to(rules.root).as_posix() + note]
        lines += [f"{'  ' * (level + 1)}{label}  (L{line})" for level, label, line in found]
        block = "\n".join(lines)
        if used + len(block) + 1 > max_chars:
            skipped += 1
            continue
        blocks.append(block)
        used += len(block) + 1

    if not blocks and not skipped:
        return "(No source files found.)"
    header = f"# repo map: {files} files, {symbols} symbols"
    footer = (
        f"\n# ... {skipped} more file(s) not shown; pass a folder as `path` to map a smaller part"
        if skipped
        else ""
    )
    return header + "\n" + "\n".join(blocks) + footer
