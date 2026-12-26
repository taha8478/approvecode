"""Which arguments the model may pass to the allowlisted test commands.

Allowing "any extra arguments" for ``pytest`` or ``cargo test`` is not safe: many options load
code (``pytest -p``, ``cargo --config``), change what runs (``-c``, ``-o addopts=...``) or write
and even delete files (``--junitxml=src/app.py``, ``--basetemp=src``) without any diff for you
to approve. So every argument must be known: a flag from the table below, with a value of the
expected shape, or a plain test path / name. Anything else is rejected with a clear message.

Unknown options are rejected even if they look harmless; abbreviations such as ``--basetem`` are
unknown too, so the tool's own prefix matching can never turn them into a dangerous option.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# A kind is None (flag without value), a regular expression name, or a tuple of allowed values.
Kind = str | tuple[str, ...] | None

_PATH_CHARS = r"[\w.\\/\-]+"
VALUE_PATTERNS: dict[str, re.Pattern[str]] = {
    "int": re.compile(r"\d{1,4}"),
    "intauto": re.compile(r"\d{1,3}|auto|logical"),
    "word": re.compile(r"\w[\w.\-]*"),
    "csv": re.compile(r"\w[\w.\-]*(,\w[\w.\-]*)*"),
    "filter": re.compile(r"\w[\w:.\-]*"),  # cargo/vitest test-name filters
    "noplugin": re.compile(r"no:\w[\w.\-]*"),  # pytest -p no:cacheprovider (disabling only)
    "rchars": re.compile(r"[A-Za-z]{1,12}"),  # pytest -rA / -rfE
    "dotnetfilter": re.compile(r"\w[\w.~=]*"),
    "path": re.compile(rf"(?!-){_PATH_CHARS}"),
    # a test file/directory, optionally with ::function[param-id] parts
    "nodeid": re.compile(rf"(?!-){_PATH_CHARS}(::[\w.\[\]\-,=+]+)*"),
}


@dataclass(frozen=True)
class Policy:
    flags: dict[str, Kind]  # exact option name -> kind of value
    short_bool: str = ""  # letters that may be combined, like -xvs
    short_attached: dict[str, Kind] = field(default_factory=dict)  # -n4, -rA, -kname
    positional: str = "nodeid"
    passthrough: Policy | None = None  # what is allowed after a bare "--"
    optional_value: frozenset[str] = frozenset()  # flags whose value may only be given as --flag=value


def _value_ok(kind: Kind, value: str) -> bool:
    if kind is None:
        return False
    if isinstance(kind, tuple):
        return value in kind
    if ".." in re.split(r"[\\/]", value):
        return False  # no path may climb out of the project
    return VALUE_PATTERNS[kind].fullmatch(value) is not None


def validate_args(policy: Policy, args: list[str]) -> None:
    """Raise ValueError naming the first argument the policy does not allow."""
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--" and policy.passthrough is not None:
            validate_args(policy.passthrough, args[i:])
            return
        if not arg.startswith("-") or arg == "-":
            if not _value_ok(policy.positional, arg):
                raise ValueError(f"Argument not allowed: {arg}")
            continue

        name, eq, inline = arg.partition("=") if arg.startswith("--") else (arg, "", "")
        if name in policy.flags:
            kind = policy.flags[name]
            if kind is None:
                if eq:
                    raise ValueError(f"Option {name} does not take a value.")
                continue
            if not eq and name in policy.optional_value:
                continue  # bare flag such as --cov; a separate word is then just a positional
            if eq:
                value = inline
            elif i < len(args):
                value, i = args[i], i + 1
            else:
                raise ValueError(f"Option {name} needs a value.")
            if not _value_ok(kind, value):
                raise ValueError(f"Value not allowed for {name}: {value}")
            continue
        if policy.short_bool and re.fullmatch(f"-[{re.escape(policy.short_bool)}]+", arg):
            continue
        if any(
            arg.startswith(prefix) and len(arg) > len(prefix) and _value_ok(kind, arg[len(prefix) :])
            for prefix, kind in policy.short_attached.items()
        ):
            continue
        raise ValueError(f"Option not allowed: {arg}")


PYTEST = Policy(
    flags={
        **dict.fromkeys(
            (
                "--exitfirst", "--quiet", "--verbose", "--showlocals", "--last-failed", "--lf",
                "--failed-first", "--ff", "--new-first", "--nf", "--stepwise", "--sw",
                "--collect-only", "--co", "--no-header", "--no-summary", "--disable-warnings",
                "--strict-markers", "--strict-config", "--setup-show", "--doctest-modules",
                "--no-cov",
            )
        ),
        "--tb": ("auto", "long", "short", "line", "native", "no"),
        "--color": ("yes", "no", "auto"),
        "--capture": ("fd", "sys", "no", "tee-sys"),
        "--maxfail": "int",
        "--durations": "int",
        "--timeout": "int",
        "--numprocesses": "intauto",
        "-n": "intauto",
        "-k": "word",
        "-m": "word",
        "-p": "noplugin",
        "--ignore": "path",
        "--deselect": "nodeid",
        "--cov": "word",  # report formats that write files (html, xml) are not allowed below
        "--cov-report": ("term", "term-missing"),
        "--cov-fail-under": "int",
    },
    short_bool="xqvsl",
    short_attached={"-r": "rchars", "-n": "intauto", "-k": "word", "-m": "word"},
    optional_value=frozenset({"--cov"}),
)  # fmt: skip

VITEST = Policy(
    flags={
        **dict.fromkeys(("--coverage", "--passWithNoTests", "--no-color", "--silent")),
        "--reporter": ("default", "verbose", "dot", "basic", "tap"),
        "--bail": "int",
        "--testNamePattern": "word",
        "-t": "word",
    },
    positional="path",  # test file filters such as src/utils.test.ts
)

CARGO_HARNESS = Policy(
    flags={
        **dict.fromkeys(("--nocapture", "--show-output", "--ignored", "--include-ignored", "--exact")),
        "--test-threads": "int",
    },
    short_bool="q",
    positional="filter",
)
CARGO = Policy(
    flags={
        **dict.fromkeys(
            (
                "--release", "--lib", "--bins", "--doc", "--all", "--workspace", "--no-fail-fast",
                "--quiet", "--verbose", "--locked", "--frozen", "--offline", "--all-features",
                "--no-default-features", "--all-targets", "--tests",
            )
        ),
        "--package": "word",
        "-p": "word",
        "--test": "word",
        "--bin": "word",
        "--features": "csv",
        "--jobs": "int",
        "-j": "int",
        "--color": ("auto", "always", "never"),
    },
    short_bool="qv",
    positional="filter",
    passthrough=CARGO_HARNESS,
)  # fmt: skip

DOTNET = Policy(
    flags={
        **dict.fromkeys(("--no-build", "--no-restore", "--nologo")),
        "--verbosity": ("q", "quiet", "m", "minimal", "n", "normal", "d", "detailed", "diag", "diagnostic"),
        "-v": ("q", "quiet", "m", "minimal", "n", "normal", "d", "detailed", "diag", "diagnostic"),
        "--configuration": ("Debug", "Release"),
        "-c": ("Debug", "Release"),
        "--filter": "dotnetfilter",
    },
    positional="path",
)  # fmt: skip

# command prefix (lower case) -> policy for the arguments that follow it
POLICIES: dict[tuple[str, ...], Policy] = {
    ("pytest",): PYTEST,
    ("python", "-m", "pytest"): PYTEST,
    ("npx", "vitest"): VITEST,
    ("cargo", "test"): CARGO,
    ("dotnet", "test"): DOTNET,
}
