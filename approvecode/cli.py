"""Interactive command-line interface."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__, gitops, i18n, rtl, ui
from .commands import parse_test_command
from .config import (
    AGENT_HOME,
    DEFAULT_FIX_ATTEMPTS,
    MAX_CONTEXT_TOKENS,
    MAX_TOOL_OUTPUT_CHARS,
    MAX_TOOL_ROUNDS,
    default_model,
)
from .context import estimate_tokens, fit_context
from .editing import resolve_pending
from .i18n import t
from .llm import Completion, ToolCall, complete, create_client, describe_error
from .project import scan_project
from .projectconfig import ConfigError
from .redact import redact
from .repomap import build_repo_map
from .session import find_latest, load_session, new_session_path, save_session
from .tools import EDIT_TOOLS, ToolContext, execute_tool, run_allowed_command, tool_specs
from .transcript import Transcript, open_transcript
from .usage import UsageTracker

SYSTEM_PROMPT = """You are a careful senior software engineer working on the user's local project.
The user expects you to understand the existing code before proposing changes.
Rules:
- Reply in the same language the user writes in.
- A filtered file list is included below. On larger projects call repo_map first to see
  where things are, then read only the relevant files or line ranges.
- Never assume a framework, dependency, file, or behavior without evidence.
- Explain your plan briefly before making changes.
- Prefer edit_file for changes to existing files; use write_file only for new or tiny files.
- When several files must change, send all edit_file/write_file calls in ONE message so the
  user can review every diff and approve them together.
- Use tools to inspect and edit files. Never claim an edit or test happened unless the tool confirms it.
- File edits and test commands require user approval in the local CLI. Respect declined actions.
- Text shown as [REDACTED:...] is a masked secret. Never try to recover, guess or rewrite it.
- Make focused, minimal changes. Preserve existing conventions and avoid unrelated refactors.
- Never request, read, print, or modify secrets, credentials, private keys, or .env files.
- Do not deploy, publish, push, delete project files, or run arbitrary shell commands.
- If the task is unclear or important information is missing, ask one concise question.
- After changes, summarize files changed, tests run, and anything not verified.
"""

READ_ONLY_PROMPT = """READ-ONLY MODE: you cannot edit files or run commands in this session.
Analyze, explain and review the code. When a change would help, show it as a diff or code block
in your answer instead of trying to apply it.
"""

HISTORY_FILE = AGENT_HOME / "input_history"
NO_ANSWERS = {"", "n", "no", "ن", "نه", "خیر"}


def build_messages(ctx: ToolContext) -> list[dict[str, Any]]:
    parts = [SYSTEM_PROMPT]
    if ctx.read_only:
        parts.append(READ_ONLY_PROMPT)
    if ctx.config.instructions:
        parts.append(f"Project-specific instructions from the project owner:\n{ctx.config.instructions}\n")
    parts.append(
        f"Selected project root: {ctx.root}\nProject file list (filtered):\n{scan_project(ctx.rules)}"
    )
    return [{"role": "system", "content": "\n".join(parts)}]


def assistant_message(completion: Completion) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": completion.content,
        "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
            for c in completion.tool_calls
        ],
    }


class _StreamPrinter:
    """Prints 'Agent:' once, then text as it arrives (line by line in RTL mode)."""

    def __init__(self) -> None:
        self.started = False
        self.buffer = ""

    def write(self, text: str) -> None:
        if not self.started:
            sys.stdout.write("\nAgent:\n" if rtl.is_enabled() else "\nAgent: ")
            self.started = True
        if rtl.is_enabled():  # reshaping needs whole lines
            self.buffer += text
            while "\n" in self.buffer:
                line, self.buffer = self.buffer.split("\n", 1)
                sys.stdout.write(rtl.shape_line(line) + "\n")
        else:
            sys.stdout.write(text)
        sys.stdout.flush()

    def retry(self, attempt: int) -> None:
        """Close the partial reply; the next attempt prints it again from the start."""
        self.finish()
        self.started = False
        ui.warn(t("stream_retry", attempt=attempt))

    def finish(self) -> None:
        if self.buffer:
            sys.stdout.write(rtl.shape_line(self.buffer))
            self.buffer = ""
        if self.started:
            sys.stdout.write("\n\n")
            sys.stdout.flush()


def _clean_message(text: str) -> str:
    lines = [ln for ln in text.strip().splitlines() if not ln.strip().startswith("```")]
    return "\n".join(lines).strip().strip('"').strip()


@dataclass
class Agent:
    """One conversation with the model about one project."""

    client: Any
    model: str
    ctx: ToolContext
    transcript: Transcript
    stream: bool = True
    verify_command: str | None = None
    max_fix_attempts: int = DEFAULT_FIX_ATTEMPTS
    session_path: Path | None = None
    tracker: UsageTracker = field(default_factory=UsageTracker)
    messages: list[dict[str, Any]] = field(default_factory=list)
    verify_always: bool = False
    verified_changes: int = 0

    def __post_init__(self) -> None:
        if not self.messages:
            self.messages = build_messages(self.ctx)

    # --- persistence ----------------------------------------------------------------------

    def save(self) -> None:
        if self.session_path is not None:
            save_session(self.session_path, self.ctx.root, self.model, self.messages)

    # --- one user turn ----------------------------------------------------------------------

    def handle_input(self, text: str) -> None:
        if self.turn(text):
            self.verify_loop()
        self.save()

    def turn(self, text: str, kind: str = "user") -> bool:
        """Send ``text`` and run tool rounds until the model answers. False if it failed."""
        start = len(self.messages)
        self.messages.append({"role": "user", "content": text})
        self.transcript.log(kind, content=text)
        self.tracker.begin_turn()
        try:
            self._rounds()
        except KeyboardInterrupt:
            del self.messages[start:]  # never leave tool calls without tool results
            ui.say("\n" + t("interrupted") + "\n")
            return False
        except Exception as exc:
            del self.messages[start:]
            ui.error("\n" + describe_error(exc))
            ui.say(t("discarded") + "\n")
            self.transcript.log("error", message=describe_error(exc))
            return False
        if self.tracker.turn_has_usage:
            tr = self.tracker
            ui.info(
                t(
                    "tokens_line",
                    prompt=tr.turn_prompt,
                    completion=tr.turn_completion,
                    total_prompt=tr.total_prompt,
                    total_completion=tr.total_completion,
                )
            )
        return True

    def _rounds(self) -> None:
        for _ in range(MAX_TOOL_ROUNDS):
            fit_context(self.messages, calibration=self.tracker.calibration)
            estimate = estimate_tokens(self.messages)
            printer = _StreamPrinter()
            completion = complete(
                self.client,
                model=self.model,
                messages=self.messages,
                tools=tool_specs(self.ctx.read_only),
                stream=self.stream,
                on_text=printer.write,
                on_retry=printer.retry,
            )
            printer.finish()
            self.tracker.record(completion.usage, estimate)
            if completion.finish_reason == "length":
                ui.warn(t("length_warning"))
            self.transcript.log(
                "assistant",
                content=completion.content,
                tool_calls=[{"name": c.name, "arguments": c.arguments} for c in completion.tool_calls],
            )
            if not completion.tool_calls:
                self.messages.append({"role": "assistant", "content": completion.content})
                return
            self.messages.append(assistant_message(completion))
            for call, result in zip(
                completion.tool_calls, self._execute_calls(completion.tool_calls), strict=True
            ):
                result = result[:MAX_TOOL_OUTPUT_CHARS]
                self.transcript.log("tool_result", name=call.name, result=result)
                self.messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        ui.warn(t("round_limit"))

    def _execute_calls(self, calls: list[ToolCall]) -> list[str]:
        """Run tool calls in order. Consecutive edits are reviewed together, approved once."""
        results = [""] * len(calls)
        editor = self.ctx.editor
        i = 0
        while i < len(calls):
            j = i
            while j < len(calls) and calls[j].name in EDIT_TOOLS:
                j += 1
            if j - i >= 2:
                editor.start_batch()
                try:
                    raw = [self._call(c) for c in calls[i:j]]
                except BaseException:
                    editor.cancel_batch()
                    raise
                outcomes = editor.finish_batch()
                for k, r in enumerate(raw):
                    results[i + k] = resolve_pending(r, outcomes)
                i = j
            else:
                results[i] = self._call(calls[i])
                i += 1
        return results

    def _call(self, call: ToolCall) -> str:
        try:
            args = json.loads(call.arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError("Tool arguments must be a JSON object.")
            shown = ", ".join(
                f"{k}={str(v)[:60]!r}" for k, v in args.items() if k not in {"content", "new_str"}
            )
            ui.info(f"  [tool] {call.name}({shown})")
            self.transcript.log("tool_call", name=call.name, arguments=args)
            return execute_tool(call.name, args, self.ctx)
        except Exception as exc:  # report to the model so it can recover
            return f"Tool error: {type(exc).__name__}: {exc}"

    # --- automatic verification (tests after changes, fix on failure) -------------------------

    def verify_loop(self) -> None:
        command = self.verify_command
        editor = self.ctx.editor
        if not command or self.ctx.read_only:
            return
        failures = 0
        while editor.change_count > self.verified_changes:
            if not self.verify_always:
                answer = ui.ask(t("verify_prompt", command=command)).lower()
                if answer in {"a", "always"}:
                    self.verify_always = True
                elif answer not in ui.YES_ANSWERS:
                    self.verified_changes = editor.change_count  # skipped: do not nag again
                    return
            self.verified_changes = editor.change_count
            outcome = run_allowed_command(command, self.ctx, ask=False)
            if isinstance(outcome, str):
                ui.warn(t("verify_not_run", reason=outcome))
                return
            ui.say("\n".join(outcome.report.splitlines()[-25:]))
            if outcome.exit_code == 0:
                ui.say(t("verify_passed") + "\n")
                return
            if outcome.exit_code is None:
                ui.warn(t("verify_not_run", reason=outcome.report))
                return
            failures += 1
            if failures > self.max_fix_attempts:
                ui.warn(t("verify_gave_up", max=self.max_fix_attempts))
                return
            ui.warn(t("verify_failed", code=outcome.exit_code, n=failures, max=self.max_fix_attempts))
            report = outcome.report[-8000:]
            if self.ctx.redact:
                report = redact(report)[0]
            prompt = (
                f"Automatic verification `{command}` failed with exit code {outcome.exit_code}.\n"
                f"Output:\n{report}\n\nFind the cause and fix it with minimal changes."
            )
            if not self.turn(prompt, kind="verify_failed"):
                return

    # --- slash commands ---------------------------------------------------------------------

    def handle_slash(self, line: str) -> bool:
        """Run a slash command. Returns False if ``line`` is not one (it goes to the model)."""
        name, _, arg = line.partition(" ")
        handlers = {
            "/help": lambda: ui.say(t("help") + "\n"),
            "/tree": lambda: ui.say("\n" + scan_project(self.ctx.rules) + "\n"),
            "/map": lambda: self._map(arg.strip()),
            "/diff": self._diff,
            "/commit": lambda: self._commit(arg.strip()),
            "/branch": lambda: self._branch(arg.strip()),
            "/undo": self._undo,
            "/context": self._context,
            "/clear": self._clear,
        }
        handler = handlers.get(name)
        if handler is None:
            return False
        handler()
        return True

    def _map(self, path: str) -> None:
        try:
            ui.say("\n" + build_repo_map(self.ctx.rules, path or None) + "\n")
        except ValueError as exc:
            ui.error(str(exc))

    def _diff(self) -> None:
        try:
            if not gitops.is_repo(self.ctx.root):
                ui.error(t("err_not_git"))
                return
            text = gitops.diff(self.ctx.root)
        except gitops.GitError as exc:
            ui.error(t("err_git", reason=str(exc)))
            return
        if text.strip():
            ui.print_diff(text, t("git_diff_title"))
        else:
            ui.say(t("git_no_changes"))

    def _draft_commit_message(self, files: list[str]) -> str:
        try:
            diff = gitops.diff(self.ctx.root, files)
            if self.ctx.redact:
                diff = redact(diff)[0]
            completion = complete(
                self.client,
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "You write git commit messages. Reply with ONLY the message: a subject "
                        "line in the imperative mood (max 72 characters), optionally followed by a blank "
                        "line and a short body. No quotes, no code fences.",
                    },
                    {"role": "user", "content": diff[:20_000]},
                ],
                tools=[],
                stream=False,
                max_tokens=300,
            )
            self.tracker.record(completion.usage, 0)
            message = _clean_message(completion.content)
            if not message:
                raise ValueError("the model returned an empty message")
            return message
        except Exception as exc:
            return ui.ask(t("commit_draft_failed", reason=describe_error(exc)))

    def _commit(self, message: str) -> None:
        if self.ctx.read_only:
            ui.warn(t("readonly_blocked"))
            return
        root = self.ctx.root
        try:
            if not gitops.is_repo(root):
                ui.error(t("err_not_git"))
                return
            files = gitops.changed_files(root, sorted(self.ctx.editor.touched))
            if not files:
                ui.say(t("commit_none"))
                return
            message = message or self._draft_commit_message(files)
            while message:
                answer = ui.ask(
                    t(
                        "commit_confirm",
                        count=len(files),
                        files="\n".join(f"  {f}" for f in files),
                        message=message,
                    )
                )
                if answer.lower() in ui.YES_ANSWERS:
                    ui.say(t("commit_done", summary=gitops.commit(root, files, message)))
                    return
                if answer.lower() in NO_ANSWERS:
                    break
                message = answer  # a different message was typed; confirm it again
            ui.say(t("commit_cancelled"))
        except gitops.GitError as exc:
            ui.error(t("err_git", reason=str(exc)))

    def _branch(self, name: str) -> None:
        if self.ctx.read_only:
            ui.warn(t("readonly_blocked"))
            return
        name = name or default_branch_name()
        try:
            if not gitops.is_repo(self.ctx.root):
                ui.error(t("err_not_git"))
                return
            if not ui.confirm(t("branch_confirm", name=name)):
                ui.say(t("branch_cancelled"))
                return
            gitops.create_branch(self.ctx.root, name)
            ui.say(t("branch_done", name=name))
        except gitops.GitError as exc:
            ui.error(t("err_git", reason=str(exc)))

    def _undo(self) -> None:
        if self.ctx.read_only:
            ui.warn(t("readonly_blocked"))
            return
        try:
            ui.say(self.ctx.editor.undo() + "\n")
        except Exception as exc:
            ui.error(f"Undo failed: {exc}\n")

    def _context(self) -> None:
        used = int(estimate_tokens(self.messages) * self.tracker.calibration)
        ui.say(t("context_estimate", used=used, messages=len(self.messages), budget=MAX_CONTEXT_TOKENS))
        if self.tracker.last_prompt:
            ui.say(t("context_actual", prompt=self.tracker.last_prompt))
        ui.say("")

    def _clear(self) -> None:
        self.messages = build_messages(self.ctx)  # keeps project context
        self.save()
        ui.say(t("cleared") + "\n")


def default_branch_name() -> str:
    return "agent/" + datetime.now().strftime("%Y%m%d-%H%M%S")


def _configure_console() -> None:
    """Avoid UnicodeEncodeError on Windows consoles (e.g. Persian text in model replies)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="approvecode",
        description="Approval-gated coding assistant for a local project (models hosted on NVIDIA's API).",
    )
    add = parser.add_argument
    add("project", nargs="?", help="path to the project folder the agent may work on")
    add("--init", action="store_true", help="save your NVIDIA API key for future runs and exit")
    add("--model", help="model ID (else: .approvecode.toml, then NVIDIA_MODEL as saved by --init)")
    add("--lang", choices=i18n.LANGUAGES, help="language of the CLI messages (default: en)")
    add("--rtl", action="store_true", help="reshape Persian/Arabic text for terminals without RTL support")
    add("--read-only", action="store_true", help="the agent may only read: no edits, no commands")
    add(
        "--verify",
        metavar="CMD",
        help="test command to offer after changes; failures are sent back to the agent",
    )
    add(
        "--max-fix-attempts",
        type=int,
        default=DEFAULT_FIX_ATTEMPTS,
        help="automatic fix rounds after a failed --verify",
    )
    add(
        "--git-branch",
        nargs="?",
        const="auto",
        metavar="NAME",
        help="create and switch to a new git branch first",
    )
    add(
        "--resume",
        nargs="?",
        const="latest",
        metavar="SESSION",
        help="continue the latest (or the given) saved session",
    )
    add("--no-stream", action="store_true", help="wait for complete replies instead of streaming")
    add("--no-redact", action="store_true", help="do NOT mask likely secrets in file contents")
    add("--no-transcript", action="store_true", help="do not save a transcript or a resumable session")
    add("--sandbox", choices=["none", "docker"], default="none", help="where approved test commands run")
    add("--sandbox-image", help="Docker image for --sandbox docker (must contain your test tools)")
    add("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


_ENV_VALUE = re.compile(r"[^\s#'\"\\]+")


def init_config() -> int:
    """Ask for the API key (hidden) and store it where pip/pipx installs can find it."""
    key = getpass.getpass(t("init_prompt")).strip()
    if not key:
        return _fail(t("init_empty"))
    model = ui.ask(t("init_model_prompt")).strip()
    # Values end up on a line of a .env file: no whitespace, quotes or '#', or a pasted newline
    # could add settings of its own.
    if not _ENV_VALUE.fullmatch(key) or (model and not _ENV_VALUE.fullmatch(model)):
        return _fail(t("init_invalid"))
    path = AGENT_HOME / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    had_model = any(ln.strip().startswith("NVIDIA_MODEL=") for ln in lines)
    lines = [ln for ln in lines if not ln.strip().startswith("NVIDIA_API_KEY=")]
    lines.append(f"NVIDIA_API_KEY={key}")
    if model:
        lines = [ln for ln in lines if not ln.strip().startswith("NVIDIA_MODEL=")]
        lines.append(f"NVIDIA_MODEL={model}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # private from the first byte
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    if not key.startswith("nvapi-"):
        ui.warn(t("init_odd_key"))
    ui.say(t("init_saved", path=path))
    if not model and not had_model and not default_model():
        ui.warn(t("init_no_model"))
    return 0


def _fail(message: str) -> int:
    ui.error(message)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    i18n.set_language(args.lang or os.getenv("APPROVECODE_LANG", "en"))
    _configure_console()
    if args.init:
        return init_config()
    if not args.project:
        parser.error("the following arguments are required: project")
    if args.rtl or os.getenv("APPROVECODE_RTL", "").lower() in {"1", "true", "yes"}:
        try:
            rtl.enable()
        except RuntimeError as exc:
            return _fail(str(exc))

    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key or api_key == "replace_with_your_api_key":
        return _fail(t("err_no_key"))
    root = Path(args.project).expanduser().resolve()
    if not root.is_dir():
        return _fail(t("err_no_project", root=root))
    try:
        ctx = ToolContext.create(
            root,
            sandbox=args.sandbox,
            sandbox_image=args.sandbox_image,
            redact=not args.no_redact,
            read_only=args.read_only,
        )
    except ConfigError as exc:
        return _fail(str(exc))
    if ctx.sandbox == "docker" and (shutil.which("docker") is None or not ctx.sandbox_image):
        return _fail(t("err_docker"))
    model = args.model or ctx.config.model or default_model()
    if not model:  # checked early: nothing (git branch, session files) may happen without a model
        return _fail(t("err_no_model"))

    verify_command = args.verify or ctx.config.verify_command
    if verify_command:
        if ctx.read_only:
            return _fail(t("err_readonly_conflict"))
        try:
            parse_test_command(verify_command, ctx.config.extra_test_commands)
        except ValueError as exc:
            return _fail(t("err_verify_invalid", reason=exc))

    if args.git_branch is not None:
        name = default_branch_name() if args.git_branch == "auto" else args.git_branch
        try:
            if not gitops.is_repo(root):
                return _fail(t("err_not_git"))
            gitops.create_branch(root, name)
        except gitops.GitError as exc:
            return _fail(t("err_git", reason=str(exc)))

    save_enabled = not args.no_transcript
    session_path: Path | None = None
    loaded: list[dict[str, Any]] = []
    if args.resume:
        found = find_latest(root) if args.resume == "latest" else Path(args.resume).expanduser()
        if found is None or not found.is_file():
            return _fail(t("err_no_session"))
        try:
            loaded = load_session(found)
        except ValueError as exc:
            return _fail(t("err_session_load", reason=exc))
        session_path = found if save_enabled else None
    elif save_enabled:
        session_path = new_session_path(root)

    transcript = open_transcript(root, enabled=save_enabled)
    agent = Agent(
        client=create_client(api_key),
        model=model,
        ctx=ctx,
        transcript=transcript,
        stream=not args.no_stream,
        verify_command=verify_command,
        max_fix_attempts=args.max_fix_attempts,
        session_path=session_path,
        messages=build_messages(ctx) + loaded,
    )

    ui.say(t("banner_title", version=__version__, model=model))
    ui.say(t("banner_project", root=root))
    if gitops.is_repo(root):
        ui.say(t("banner_branch", branch=gitops.current_branch(root)))
    if ctx.config.instructions or ctx.config.extra_test_commands:
        ui.say(t("banner_settings"))
    if ctx.read_only:
        ui.warn(t("banner_readonly"))
    if ctx.sandbox == "docker":
        ui.say(t("banner_docker", image=ctx.sandbox_image))
    if verify_command:
        ui.say(t("banner_verify", command=verify_command))
    if not ctx.redact:
        ui.warn(t("banner_redact_off"))
    if transcript.path:
        ui.say(t("banner_transcript", path=transcript.path))
    if loaded:
        ui.say(t("banner_resumed", count=len(loaded)))
    ui.say(t("banner_help"))
    transcript.log("session_start", project=str(root), model=model, version=__version__)

    while True:
        try:
            user_text = ui.read_line("You: ", HISTORY_FILE).strip()
        except (EOFError, KeyboardInterrupt):
            ui.say("\n" + t("goodbye"))
            return 0
        if not user_text:
            continue
        if user_text == "/exit":
            ui.say(t("goodbye"))
            return 0
        if agent.handle_slash(user_text):
            continue
        agent.handle_input(user_text)


if __name__ == "__main__":
    raise SystemExit(main())
