"""Tools the model can call. Edits and commands always need interactive approval."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import ui
from .commands import CommandResult, parse_test_command, run_command_result
from .editing import Editor
from .i18n import t
from .project import read_project_file, scan_project, search_project
from .projectconfig import ProjectConfig, load_project_config
from .redact import redact
from .repomap import build_repo_map
from .safety import Rules


@dataclass
class ToolContext:
    """Everything the tools need for one project and one session."""

    rules: Rules
    config: ProjectConfig
    editor: Editor
    sandbox: str = "none"  # "none" or "docker"
    sandbox_image: str | None = None
    redact: bool = True
    read_only: bool = False

    @property
    def root(self) -> Path:
        return self.rules.root

    @classmethod
    def create(
        cls,
        root: Path,
        *,
        sandbox: str = "none",
        sandbox_image: str | None = None,
        redact: bool = True,
        read_only: bool = False,
    ) -> ToolContext:
        config = load_project_config(root.resolve())
        rules = Rules(
            root,
            ignore_dirs=config.ignore_dirs,
            ignore_globs=config.ignore_globs,
            sensitive_names=config.sensitive_names,
            respect_gitignore=config.respect_gitignore,
        )
        image = sandbox_image or config.sandbox_image
        return cls(rules, config, Editor(rules), sandbox, image, redact, read_only)


WRITE_TOOLS = frozenset({"edit_file", "write_file", "run_tests"})
EDIT_TOOLS = frozenset({"edit_file", "write_file"})


def tool_specs(read_only: bool = False) -> list[dict[str, Any]]:
    def spec(name: str, description: str, properties: dict, required: list[str]) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {"type": "object", "properties": properties, "required": required},
            },
        }

    text = {"type": "string"}
    integer = {"type": "integer"}
    boolean = {"type": "boolean"}
    specs = [
        spec(
            "list_project_files",
            "List source files in the selected project. Ignored, sensitive and dependency "
            "files are excluded.",
            {},
            [],
        ),
        spec(
            "repo_map",
            "Show the classes and functions of every source file with line numbers. Use it "
            "first on larger projects to find where things are, then read_file the relevant "
            "parts. Optional path limits the map to a folder or file.",
            {"path": text},
            [],
        ),
        spec(
            "read_file",
            "Read a UTF-8 text file by path relative to the project root. Output has line "
            "numbers ('  12<TAB>code'); never include that prefix in edit_file. Large files "
            "must be read in pieces with start_line and end_line (1-based, inclusive).",
            {"path": text, "start_line": integer, "end_line": integer},
            ["path"],
        ),
        spec(
            "search_code",
            "Search source files. Literal and case-insensitive by default. Set regex=true for "
            "a regular expression, context_lines (0-5) for surrounding lines, and path to "
            "limit the search to a file or folder.",
            {
                "query": text,
                "regex": boolean,
                "case_sensitive": boolean,
                "context_lines": integer,
                "path": text,
            },
            ["query"],
        ),
        spec(
            "edit_file",
            "Preferred way to change an existing file: replace old_str with new_str. old_str "
            "must match the file exactly (whitespace included) and be unique, unless "
            "replace_all is true. The user sees a diff and must approve.",
            {"path": text, "old_str": text, "new_str": text, "replace_all": boolean},
            ["path", "old_str", "new_str"],
        ),
        spec(
            "write_file",
            "Create a new file, or completely replace a small one. For changes to existing "
            "files use edit_file. The user sees a diff and must approve.",
            {"path": text, "content": text},
            ["path", "content"],
        ),
        spec(
            "run_tests",
            "Run a test/build command from the safe allowlist (pytest, npm test, cargo test, "
            "go test ./..., dotnet test, plus any the project allows). User approval is "
            "required. Not for arbitrary shell commands.",
            {"command": text},
            ["command"],
        ),
    ]
    if read_only:
        specs = [s for s in specs if s["function"]["name"] not in WRITE_TOOLS]
    return specs


def _require_str(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise ValueError(f"Missing or invalid argument: {key!r} must be a string.")
    return value


def _opt_int(args: dict, key: str) -> int | None:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Argument {key!r} must be an integer.")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"Argument {key!r} must be an integer.") from None


def _opt_bool(args: dict, key: str) -> bool:
    value = args.get(key, False)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


def _mask(ctx: ToolContext, text: str) -> str:
    """Hide likely secrets before text goes back to the model."""
    if not ctx.redact:
        return text
    masked, count = redact(text)
    if count:
        ui.warn(t("masked_note", count=count))
        masked += f"\n[note: {count} possible secret value(s) were masked]"
    return masked


def run_allowed_command(command: str, ctx: ToolContext, *, ask: bool = True) -> CommandResult | str:
    """Validate and run a command. Returns a rejection message (str) or the result."""
    try:
        argv = parse_test_command(command, ctx.config.extra_test_commands)
    except ValueError as exc:
        return f"Rejected: {exc}"
    where = (
        t("where_docker", image=ctx.sandbox_image, network=ctx.config.sandbox_network)
        if ctx.sandbox == "docker"
        else t("where_local")
    )
    ui.say("\n" + t("requested_command", command=command.strip(), where=where))
    ui.say(t("runs_code"))
    if ask and not ui.confirm(t("confirm_run")):
        return "User declined command execution."
    return run_command_result(
        argv,
        ctx.root,
        sandbox=ctx.sandbox,
        image=ctx.sandbox_image,
        network=ctx.config.sandbox_network,
    )


def _run_tests(args: dict, ctx: ToolContext) -> str:
    outcome = run_allowed_command(_require_str(args, "command"), ctx)
    return outcome if isinstance(outcome, str) else _mask(ctx, outcome.report)


def execute_tool(name: str, args: dict, ctx: ToolContext) -> str:
    if ctx.read_only and name in WRITE_TOOLS:
        return "Not available: the agent is in read-only mode. Describe the change in text instead."
    if name == "list_project_files":
        return scan_project(ctx.rules)
    if name == "repo_map":
        path = args.get("path")
        return build_repo_map(ctx.rules, path if isinstance(path, str) and path else None)
    if name == "read_file":
        text = read_project_file(
            ctx.rules, _require_str(args, "path"), _opt_int(args, "start_line"), _opt_int(args, "end_line")
        )
        return _mask(ctx, text)
    if name == "search_code":
        path = args.get("path")
        text = search_project(
            ctx.rules,
            _require_str(args, "query"),
            use_regex=_opt_bool(args, "regex"),
            case_sensitive=_opt_bool(args, "case_sensitive"),
            context_lines=_opt_int(args, "context_lines") or 0,
            path=path if isinstance(path, str) and path else None,
        )
        return _mask(ctx, text)
    if name == "edit_file":
        return ctx.editor.edit(
            _require_str(args, "path"),
            _require_str(args, "old_str"),
            _require_str(args, "new_str"),
            _opt_bool(args, "replace_all"),
        )
    if name == "write_file":
        return ctx.editor.write(_require_str(args, "path"), _require_str(args, "content"))
    if name == "run_tests":
        return _run_tests(args, ctx)
    return "Unknown tool."
