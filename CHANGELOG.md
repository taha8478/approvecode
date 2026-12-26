# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.5.0]

### Added
- **PyPI release pipeline**: `release.yml` builds, checks and publishes with Trusted Publishing (no stored token); manual runs go to TestPyPI. `docs/RELEASING.md` has the one-time setup.
- `approvecode --init` saves your API key and the model ID in `~/.approvecode/.env` (private file); installed packages (pip/pipx) now find it from any folder. Real environment variables still win. Values containing spaces, quotes, `#` or newlines are refused, so nothing pasted can add settings of its own.
- `scripts/prepare_release.py` fills in the author and GitHub name and refuses a release while placeholders remain.
- Property-based tests (hypothesis) for the command parser, path rules, secret masking and the loaders of session and config files. CI runs 400 examples per property.
- Package metadata (classifiers, keywords, URLs), `MANIFEST.in`, and `twine check --strict` in CI.

### Security
- **Test-command options are now a closed list** (`argpolicy.py`). Options that load code, change what runs or write/delete files (`pytest -p/-c/-o/--basetemp/--junitxml`, `cargo --config/--target-dir`, `dotnet -a/--settings`, `vitest -u/--config`, ...) are rejected with a message naming them. Unknown and abbreviated options are rejected as well.
- `npx vitest` runs only the project's own installed vitest (never a download) and always in single-run mode.
- Fixed a denial of service in secret masking: a long line of word characters (a minified file, a base64 blob) took minutes because of an unbounded regex; it is now linear.
- Regular expressions written by the model run with a time limit, so a pattern with catastrophic backtracking can no longer freeze the agent. A search that hits a limit says so instead of reporting "no matches".
- Path rules: a backslash is a folder separator on every system, and names that Windows maps to other files (`.env.`, `id_rsa `, `.approvecode.toml.`, `name:stream`) are refused. File-system errors surface as normal "invalid path" errors.
- A saved session with malformed messages is refused instead of crashing `--resume`.
- Absolute paths are judged first: anything outside the project (other drives, UNC shares, device paths, `C:foo`, a lone leading backslash) is refused as "outside the selected project" and without touching the file system (resolving a UNC path on Windows would open a network connection). Absolute paths inside the project work like relative ones; alternate data streams and trailing dots/spaces are still refused.
- Symlink loops are detected on every Python version (since 3.13 `Path.resolve()` returns a loop unresolved instead of raising; the check now uses `os.stat`).
- Windows directory junctions are skipped like symlinks when listing, searching and mapping a project (`os.walk` descends into them, which would have exposed files outside the project).

### Fixed
- **Sessions:** "latest" no longer depends on file times, which Windows reports in steps of ~16 ms. Each save stores a strictly increasing time inside the file; ties fall back to file time and then name. Session file names carry a random part, so two sessions created within the same clock tick no longer overwrite each other. Pruning never deletes the session just saved, and a project is matched case-insensitively on Windows.
- **Release script:** `--check` and the default folder are looked up when the script runs (a default argument froze the folder at import time); a `--root` option was added; line endings are preserved (CRLF files stayed CRLF); all input is validated before any file is written and a failed write restores every file; the tests use a synthetic template repository and no longer fail once the real placeholders have been filled in.

### Changed
- **No built-in model.** The program names no model: choose one with `--init` (saved), `NVIDIA_MODEL`, `.approvecode.toml` or `--model`. Without any, it stops at startup with a clear message, before any other action.
- The version lives only in `approvecode/__init__.py`.
- `README.md` uses absolute links so it renders correctly on PyPI.
- A `.env` in the folder you run from is no longer loaded (it could belong to the project being worked on); use `--init` or the environment.

## [0.4.0]

### Added
- **Verification loop**: `--verify CMD` / `verify_command` runs your tests after the agent's changes and sends failures back for up to `--max-fix-attempts` fix rounds.
- **One approval for many edits**: edits sent together in one reply are all shown first and approved once; later edits see earlier ones.
- **Git commands**: `/diff`, `/commit [msg]` (only agent-changed files; model-drafted message), `/branch`, and `--git-branch`. Backups are kept out of `git status`.
- **Repo map**: `repo_map` tool and `/map` list classes and functions per file (Python via `ast`, other languages via patterns).
- **Resume**: `--resume [SESSION]` continues a saved conversation; sessions are saved after each turn with secrets masked.
- **Read-only mode**: `--read-only` removes all write tools and disables `/undo`, `/commit`, `/branch`.
- **Real token accounting**: API-reported usage per turn and per session, `/context`, and calibration of the context budget; streaming asks for usage and falls back for servers that reject `stream_options`.
- **Persian**: `--lang fa` messages, `--rtl` display for terminals without RTL support (`pip install "approvecode[rtl]"`), `README.fa.md`.
- 100+ new tests (about 98% coverage).

### Changed
- `/context` now reports the calibrated estimate and the last real prompt size.
- The system prompt tells the model to reply in the user's language, to use `repo_map` on larger projects and to send related edits together.
- Long lines are no longer hard-wrapped at 80 columns when output is not a terminal.

### Fixed
- Session files containing valid JSON that is not an object no longer crash `--resume`.

## [0.3.0]

### Added
- `edit_file` tool: replace a unique piece of text instead of rewriting the whole file.
- `read_file` accepts `start_line` / `end_line` and returns numbered lines, so large files can be read in pieces.
- `search_code` supports regular expressions, case sensitivity, context lines and a path filter.
- Streaming replies (disable with `--no-stream`).
- Token-based context budget: old tool outputs are compacted, then old turns are dropped.
- `/undo` reverts the last change made by the agent; `/context` shows the estimated conversation size.
- Colored diffs and an input line with history (`rich`, `prompt_toolkit`).
- Friendly API error messages; automatic retries with backoff for rate limits and timeouts.
- Session transcripts (`~/.approvecode/transcripts/`, secrets masked); `--no-transcript` turns them off.
- Per-project settings in `.approvecode.toml`: instructions, model, extra ignores, extra test commands, sandbox.
- The project's `.gitignore` is respected.
- Likely secrets inside file contents and command output are masked before reaching the model (`--no-redact` disables).
- `--sandbox docker` runs approved test commands in a locked-down container.
- Tests with 90%+ coverage, mypy, ruff format, pre-commit, and CI on Windows and Linux.

### Changed
- File and search tools take a `Rules` object; the package layout was split into focused modules.
- `write_file` is now meant for new or tiny files; the agent prefers `edit_file`.

## [0.2.0]

### Fixed
- Command injection through `run_tests` (commands now run without a shell and are validated token by token).
- `NVIDIA_MODEL` from `.env` was ignored.
- Silent CRLF to LF conversion when editing files on Windows.
- Diff shown to the user was truncated while the approval covered the full change.
- Projects located under a folder named `build` or `dist` were treated as fully ignored.
- `/clear` lost the project context; failed API calls corrupted the history.

### Changed
- Package renamed from `agent` to `approvecode`.
