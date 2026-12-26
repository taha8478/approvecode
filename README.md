# ApproveCode

**English** | [فارسی](https://github.com/taha8478/approvecode/blob/main/README.fa.md)

> **Unofficial community project.** Not affiliated with, endorsed or sponsored by NVIDIA. "NVIDIA" is a trademark of NVIDIA Corporation.

A command-line coding assistant for **local projects**, powered by NVIDIA's OpenAI-compatible API
(you choose the model: any chat model with tool calling from [build.nvidia.com](https://build.nvidia.com); there is no built-in default).

It explores a project, searches code, proposes precise edits, runs allowlisted test commands and
fixes what the tests find. **Every edit and every command needs your explicit approval.**

![Demo: the agent edits two files with one approval, then pytest verifies the result](https://raw.githubusercontent.com/taha8478/approvecode/main/docs/demo.gif)

*The demo is a real run of the program, driven by a scripted stand-in for the model so it is reproducible. Tests are run by a real `pytest`.*

## Features

- **Precise edits**: `edit_file` replaces a unique snippet. You see colored diffs; several edits from one reply are shown first and approved **once**. `/undo` reverts the last change.
- **Self-checking**: with `--verify "pytest -q"` the agent's changes are tested after each turn and failures are sent back to it to fix (up to 3 rounds).
- **Git-aware**: `/diff`, `/commit` (only the files the agent changed, message drafted by the model), `/branch`, `--git-branch`. It never pushes.
- **Understands big projects**: `repo_map` / `/map` list classes and functions per file; ranged, line-numbered reads; regex search with context.
- **Resumable**: `--resume` continues the last conversation for a project.
- **Read-only mode** (`--read-only`) for code review and explanations: no edit or command tools exist at all.
- **Real token accounting**: usage reported by the API is shown per turn and used to size the context budget; old tool output is compacted automatically.
- **Persian support**: `--lang fa` messages, `--rtl` display fix for terminals without right-to-left support, Persian README.
- **Safe by default**: path rules, `.gitignore` support, secret masking, command allowlist without a shell, optional Docker sandbox.
- Streaming replies, per-project settings in `.approvecode.toml`, session transcripts, friendly API errors, automatic retries.
- Works on Windows, macOS and Linux (Python 3.11+).

## Quick start

### From PyPI (recommended)

```bash
pipx install approvecode      # or: pip install approvecode
approvecode --init                 # paste your NVIDIA API key and a model ID once (both from https://build.nvidia.com)
approvecode /path/to/your/project
```

`--init` stores the key in `~/.approvecode/.env` (readable only by you). You can instead set the
`NVIDIA_API_KEY` environment variable; real environment variables always win over the file.
Extras: `pip install "approvecode[rtl]"` adds Persian display support (see below).

### From source

#### Windows

1. Run `setup.bat`
2. Open `.env` and set `NVIDIA_API_KEY` (get a key at <https://build.nvidia.com>)
3. Run `run_agent.bat "C:\path\to\your\project"`

#### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env        # then edit .env and add your key
approvecode /path/to/your/project
```

Also available as `python -m approvecode /path/to/project`. A `.env` file in the source folder is read too.

## Commands inside the chat

| Command           | What it does                                                    |
|-------------------|-----------------------------------------------------------------|
| `/tree`           | Show the filtered project file list                             |
| `/map [path]`     | Show classes and functions per file (optionally for one folder) |
| `/diff`           | Show uncommitted git changes                                    |
| `/commit [msg]`   | Commit the files the agent changed (asks first; drafts a message if none is given) |
| `/branch [name]`  | Create and switch to a new git branch (default `agent/<timestamp>`) |
| `/undo`           | Revert the last file change made by the agent (asks first)      |
| `/context`        | Show how big the conversation is (estimate and last real count) |
| `/clear`          | Reset the conversation (project context is kept)                |
| `/help`, `/exit`  | Help, quit                                                      |

## Command-line options

| Option                    | Meaning                                                                  |
|---------------------------|--------------------------------------------------------------------------|
| `--model ID`              | Model to use (overrides `.approvecode.toml` and `NVIDIA_MODEL`; required once, see `--init`) |
| `--verify CMD`            | Offer to run `CMD` after changes; failures go back to the agent          |
| `--max-fix-attempts N`    | Automatic fix rounds after a failed verification (default 3)             |
| `--read-only`             | The agent may only read: no edits, no commands                           |
| `--git-branch [NAME]`     | Create and switch to a new git branch before starting                    |
| `--resume [SESSION]`      | Continue the latest saved session for this project (or a given file)     |
| `--init`                  | Save your NVIDIA API key and model ID for future runs, then exit         |
| `--lang fa\|en`           | Language of the CLI messages (also `APPROVECODE_LANG`)                      |
| `--rtl`                   | Reshape Persian/Arabic text for terminals without RTL support (also `APPROVECODE_RTL=1`) |
| `--no-stream`             | Wait for complete replies instead of streaming                           |
| `--no-redact`             | Do **not** mask likely secrets in file contents                          |
| `--no-transcript`         | Do not save a transcript or a resumable session                          |
| `--sandbox docker`        | Run approved test commands in a Docker container                         |
| `--sandbox-image IMAGE`   | Image for the sandbox (must contain your test tools and dependencies)    |

## Tools available to the model

| Tool                 | Purpose                                                                    |
|----------------------|----------------------------------------------------------------------------|
| `list_project_files` | Filtered file listing                                                      |
| `repo_map`           | Classes and functions per file with line numbers                           |
| `read_file`          | Numbered lines; `start_line` / `end_line` for large files                  |
| `search_code`        | Literal or regex search, case option, context lines, path filter           |
| `edit_file`          | Replace a unique snippet (needs approval)                                  |
| `write_file`         | Create a new file or replace a small one (needs approval)                  |
| `run_tests`          | Run an allowlisted test/build command (needs approval)                     |

## How the main workflows behave

**Several edits, one approval.** When the model sends multiple `edit_file`/`write_file` calls in one reply, every diff is printed first, then you are asked once: *"Apply these 3 changes to 2 file(s)?"*. Later edits in the batch see the result of earlier ones. Declining applies nothing.

**Verification loop.** With `--verify "pytest -q"` (or `verify_command` in `.approvecode.toml`), after a turn that changed files you are asked `[y = this time, a = after every change this session, N = skip]`. If the command fails, its output (secrets masked) is sent to the agent, which fixes the problem; this repeats up to `--max-fix-attempts` times. The command must be on the test-command allowlist and runs in the Docker sandbox if you enabled one.

**Git.** `/commit` stages and commits only the files the agent changed in this session; other staged or modified files stay untouched. If you give no message, the model drafts one from the diff and you can accept it, cancel, or type your own. The agent never pushes, and git hooks of your project run as usual on commit.

**Resuming.** Every completed turn is saved (secrets masked) in `~/.approvecode/sessions/`. `--resume` loads the newest session of the project, with a fresh file listing. The undo history of the previous run is not restored.

**Read-only mode.** The write tools are not even offered to the model, and `/undo`, `/commit`, `/branch` are disabled. Good for reviews on code you do not want touched.

**Token usage.** After each turn: `tokens: 4,210 in / 380 out | session: ...`, as reported by the API. The real counts also calibrate the context budget (`APPROVECODE_MAX_CONTEXT_TOKENS`, default 100000), so trimming happens at the right time. If a server does not report usage, a character-based estimate is used.

## Persian and right-to-left text

- `--lang fa` (or `APPROVECODE_LANG=fa`) shows the CLI's own messages in Persian. Answering `y`, `بله` or `آره` all mean yes.
- The model answers in the language you write in.
- Most terminals, including Windows Terminal and the classic console, do **not** join or reorder Persian letters. If your text appears with disconnected or reversed letters, install the extras and use `--rtl`:

  ```bash
  pip install "approvecode[rtl]"     # or: pip install arabic-reshaper python-bidi
  approvecode my-project --lang fa --rtl
  ```

  Lines containing Persian are reshaped, wrapped to the terminal width and right-aligned; code and English lines are left alone. Streamed answers appear line by line in this mode. Do not use `--rtl` in terminals that already support RTL (for example Konsole or mlterm), or the text would be reversed twice. Typing Persian at the `You:` prompt depends on your terminal; if it looks odd, type in a text editor and paste.
- Use a font with Persian glyphs in a fixed-width style (for example Vazirmatn Code or Noto Sans Mono) for the best result.

## Configuration

Environment variables / `.env`:

| Variable                      | Default                                  |
|-------------------------------|------------------------------------------|
| `NVIDIA_API_KEY`              | *(required)* from the environment, `~/.approvecode/.env` (`--init`) or a `.env` next to a source checkout |
| `NVIDIA_MODEL`                | *(none)* the model ID: set by `--init`, or use `--model` / `.approvecode.toml` |
| `NVIDIA_BASE_URL`             | `https://integrate.api.nvidia.com/v1`    |
| `APPROVECODE_MAX_CONTEXT_TOKENS` | `100000`                                 |
| `APPROVECODE_HOME`         | `~/.approvecode` (transcripts, sessions, input history) |
| `APPROVECODE_LANG`, `APPROVECODE_RTL` | `en`, off                              |

### Per-project settings: `.approvecode.toml`

Put this file in the root of the project the agent works on (see [`.approvecode.toml.example`](https://github.com/taha8478/approvecode/blob/main/.approvecode.toml.example)):

```toml
[agent]
instructions = "Use type hints. Run the tests after every change."
verify_command = "pytest -q"
ignore_dirs = ["vendor"]
ignore_globs = ["*.min.js"]
extra_test_commands = ["make test"]   # exact commands, in addition to the built-in allowlist
sandbox_image = "my-project-test:latest"
```

The agent can read this file but can never modify it.

## Allowed test commands

Everything else is rejected with a message naming the offending option. If your project needs more, list the exact command in `extra_test_commands` (see below): that is the one place where you decide.

| Command | Options the agent may pass (plus plain test paths or names) |
|---|---|
| `pytest`, `python -m pytest` | `-x -q -v -s -l` (combinable, e.g. `-xvs`), `-ra`/`-rfE`, `-k NAME`, `-m NAME`, `-n N\|auto`, `--maxfail N`, `--durations N`, `--timeout N`, `--tb=short\|long\|line\|native\|no\|auto`, `--color`, `--capture`, `--lf`, `--ff`, `--nf`, `--sw`, `--co`, `--no-header`, `--no-summary`, `--disable-warnings`, `--strict-markers`, `--setup-show`, `--doctest-modules`, `--ignore PATH`, `--deselect NODEID`, `-p no:PLUGIN`, `--cov[=PKG]`, `--cov-report=term\|term-missing`, `--cov-fail-under N` |
| `npx vitest` | `run` (added automatically), `--coverage`, `--reporter=default\|verbose\|dot\|basic\|tap`, `--bail N`, `-t NAME`, `--passWithNoTests`, `--silent`, `--no-color`, test file filters |
| `cargo test` | `--release --lib --bins --doc --workspace --all --no-fail-fast --locked --frozen --offline --all-features --no-default-features --all-targets --tests -q -v`, `-p/--package`, `--test`, `--bin`, `--features a,b`, `-j N`, test-name filters; after `--`: `--nocapture --show-output --ignored --include-ignored --exact --test-threads N` |
| `dotnet test` | `--no-build --no-restore --nologo`, `-c Debug\|Release`, `-v LEVEL`, `--filter Name~Part`, project or solution path |
| `npm test`, `npm run test`, `npm run build`, `go test ./...` | exactly as written, no extra arguments |

## Safety model

- **Approval for everything that changes something.** Edits show the full diff; commands show the exact command and where they run; commits show the files and message.
- **Project boundary.** `..`, absolute paths and symlinks pointing outside the project are rejected, a backslash counts as a folder separator on every system, and names that Windows would silently map to another file (`.env.`, `id_rsa `, `name:stream`) are refused.
- **Hidden files.** `.env*`, keys, certificates, `.git`, `node_modules`, `.venv`, build output and everything in your `.gitignore` (plus `.approvecode.toml` settings) are never listed, read, searched, mapped or written.
- **Secret masking.** Tokens and keys found inside file contents or command output (AWS, GitHub, Slack, OpenAI/Anthropic/NVIDIA-style keys, Telegram bot tokens, JWTs, private keys, `password = "..."` style assignments) are replaced with `[REDACTED:...]` before being sent to the API, and masked placeholders can never be written back into files. This is pattern based and best effort. Saved sessions and transcripts are masked the same way.
- **Command allowlist, no shell, and a closed list of options.** Only `pytest`, `python -m pytest`, `npm test`, `npm run build`, `npx vitest`, `cargo test`, `go test ./...`, `dotnet test` (and commands you list in `.approvecode.toml`). Shell characters, quotes and paths outside the project are rejected, and so is every option that is not on the list below: options that load code (`pytest -p`, `cargo --config`), change what runs (`-c`, `-o addopts=…`) or write and delete files (`--junitxml=…`, `--basetemp=…`) never get through. `npx vitest` runs only the project's own installed copy, never a download. `NVIDIA_API_KEY` is removed from the command's environment.
- **Optional Docker sandbox** (`--sandbox docker`): no network by default, all capabilities dropped, memory/CPU/process limits, project mounted at `/work`. The image must already contain your dependencies. The project folder is mounted read-write, so tests can still change files inside it.
- **Git without surprises.** `/commit` only commits files the agent changed; there is no push, no force, no remote access.

### What you should still know

- **File contents the agent reads are sent to the NVIDIA API.** Do not point it at code you are not allowed to share.
- Running tests executes project code, and committing runs the project's git hooks. Use `--sandbox docker` for projects you do not trust.
- Files in a project can contain text that tries to steer the model (prompt injection). The approval prompts are your protection: read every diff and command.
- Saved sessions and transcripts stay on your computer in `~/.approvecode/`; delete them any time.
- LLMs make mistakes. Review every change.

## Development

```bash
pip install -e ".[dev]"
pre-commit install
ruff check . && ruff format --check . && mypy && pytest
```

The security-sensitive parts (command parser, path rules, secret masking, loaders of untrusted files) are also covered by property-based tests ([hypothesis](https://hypothesis.readthedocs.io)); CI runs them with 400 examples per property (`HYPOTHESIS_PROFILE=ci`).

CI runs the same checks on Windows and Linux (Python 3.11-3.13) and verifies the package builds. Releases go to PyPI from GitHub Actions with trusted publishing, see [docs/RELEASING.md](https://github.com/taha8478/approvecode/blob/main/docs/RELEASING.md).
See [CONTRIBUTING.md](https://github.com/taha8478/approvecode/blob/main/CONTRIBUTING.md), [SECURITY.md](https://github.com/taha8478/approvecode/blob/main/SECURITY.md) and [CHANGELOG.md](https://github.com/taha8478/approvecode/blob/main/CHANGELOG.md).

```
approvecode/
  cli.py          Agent class: turns, tool rounds, verification, slash commands
  llm.py          streaming, tool-call assembly, usage, error messages
  tools.py        tool schemas and dispatch (ToolContext, read-only mode)
  editing.py      approved edits, batches, backups, undo
  commands.py     test-command allowlist, local and Docker execution
  argpolicy.py    which options each allowed command may receive
  gitops.py       diff, commit, branch (no push)
  repomap.py      classes/functions per file
  session.py      save and resume conversations
  usage.py        token accounting
  project.py      listing, ranged reading, search
  safety.py       path rules (ignored / sensitive / protected)
  redact.py       secret masking
  context.py      token budget and history trimming
  projectconfig.py  .approvecode.toml
  transcript.py   session logs
  i18n.py, rtl.py   Persian messages and right-to-left display
  ui.py           colored diffs, input line, prompts
  config.py       settings and limits
tests/
```

## License

MIT, see [LICENSE](https://github.com/taha8478/approvecode/blob/main/LICENSE).
