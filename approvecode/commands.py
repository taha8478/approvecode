"""Allowlisted test/build commands, run locally or inside a Docker sandbox."""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from .argpolicy import POLICIES, validate_args
from .config import SECRET_ENV_VARS, TEST_TIMEOUT_SECONDS

# Commands are validated token by token and run WITHOUT a shell, so `pytest; rm -rf .`
# or `pytest && curl ...` cannot sneak through.
FORBIDDEN_CHARS = set(";&|<>`$()\"'^%!\n\r\0")
EXACT_COMMANDS: list[tuple[str, ...]] = [
    ("npm", "test"),
    ("npm", "run", "test"),
    ("npm", "run", "build"),
    ("go", "test", "./..."),
    ("go", "test", "..."),
]


def _escapes_project(token: str) -> bool:
    value = token.split("=", 1)[-1]  # also catches --opt=../x
    win = PureWindowsPath(value)
    if win.is_absolute() or win.drive or PurePosixPath(value).is_absolute():
        return True
    return ".." in value.replace("\\", "/").split("/")


def parse_test_command(command: str, extra: tuple[str, ...] = ()) -> list[str]:
    """Return the token list of an allowed command, or raise ValueError explaining why not.

    ``extra`` are whole commands the project owner allowed in .approvecode.toml (exact match).
    """
    command = command.strip()
    if not command:
        raise ValueError("Empty command.")
    if any(ch in FORBIDDEN_CHARS for ch in command):
        raise ValueError("Shell metacharacters and quotes are not allowed.")
    tokens = command.split()
    lowered = tuple(t.lower() for t in tokens)
    extra_exact = {tuple(c.lower().split()) for c in extra}
    if lowered in EXACT_COMMANDS or lowered in extra_exact:
        pass  # whole command is on the allowlist (or declared by the project owner)
    else:
        for prefix, policy in POLICIES.items():
            if lowered[: len(prefix)] == prefix:
                validate_args(policy, tokens[len(prefix) :])
                break
        else:
            raise ValueError("Command is not in the test-command allowlist.")
    if any(_escapes_project(t) for t in tokens[1:]):
        raise ValueError("Arguments may not point outside the project folder.")
    return tokens


def build_docker_argv(
    docker: str, image: str, root: Path, argv: list[str], network: str, name: str
) -> list[str]:
    return [
        docker, "run", "--rm", "--name", name,
        "--network", network,
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "512", "--memory", "2g", "--cpus", "2",
        "-v", f"{root}:/work", "-w", "/work",
        image, *argv,
    ]  # fmt: skip


def _is_vitest(argv: list[str]) -> bool:
    return len(argv) >= 2 and argv[0].lower() == "npx" and argv[1].lower() == "vitest"


def _with_run(args: list[str]) -> list[str]:
    """vitest without `run` may start watch mode and never finish; always run once."""
    return args if args[:1] == ["run"] else ["run", *args]


def _local_vitest(argv: list[str], root: Path) -> list[str] | None:
    """The project's own vitest (never `npx`, which would download and run it from the internet)."""
    exe = shutil.which("vitest", path=str(root / "node_modules" / ".bin"))
    return [exe, *_with_run(argv[2:])] if exe else None


@dataclass(frozen=True)
class CommandResult:
    """``exit_code`` is None when the command could not be started or timed out."""

    exit_code: int | None
    report: str


def run_command_result(
    argv: list[str],
    root: Path,
    *,
    sandbox: str = "none",
    image: str | None = None,
    network: str = "none",
) -> CommandResult:
    """Run an already-validated command and return its exit code and a text report."""
    if sandbox == "docker":
        docker = shutil.which("docker")
        if docker is None or not image:
            return CommandResult(
                None, "Rejected: Docker sandbox is enabled but docker or the sandbox image is missing."
            )
        name = f"approvecode-{uuid.uuid4().hex[:12]}"
        if _is_vitest(argv):
            argv = [*argv[:2], *_with_run(argv[2:])]
        final = build_docker_argv(docker, image, root, argv, network, name)
        env = None  # nothing from the host environment reaches the container anyway
    elif _is_vitest(argv):
        local = _local_vitest(argv, root)
        if local is None:
            return CommandResult(
                None,
                "Rejected: vitest is not installed in this project (node_modules/.bin). "
                "Running it through npx would download it from the internet, which is not allowed.",
            )
        final = local
        env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS}
        name = ""
    else:
        exe = shutil.which(argv[0])  # resolves npm.cmd etc. on Windows
        if exe is None:
            return CommandResult(None, f"Rejected: '{argv[0]}' was not found on PATH.")
        final = [exe, *argv[1:]]
        env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS}
        name = ""

    try:
        result = subprocess.run(
            final,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TEST_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        if name:  # killing the docker client does not stop the container
            subprocess.run([final[0], "kill", name], capture_output=True, check=False)
        return CommandResult(None, f"Command timed out after {TEST_TIMEOUT_SECONDS} seconds.")
    except OSError as exc:
        return CommandResult(None, f"Could not start command: {exc}")
    output = (result.stdout or "") + (result.stderr or "")
    return CommandResult(result.returncode, f"Exit code: {result.returncode}\n{output[-12000:]}")


def run_command(argv: list[str], root: Path, **kwargs: object) -> str:
    """Like run_command_result but returns only the text report (for the model)."""
    return run_command_result(argv, root, **kwargs).report  # type: ignore[arg-type]
