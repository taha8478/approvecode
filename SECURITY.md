# Security policy

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's
"Report a vulnerability" button on the Security tab of this repository (private advisory).
Include steps to reproduce and the affected version.

## Scope and design

ApproveCode is designed so that a mistaken or manipulated model cannot silently
change your files or run code:

- Every file change and every command needs explicit approval, with the full diff or command shown.
- File access is limited to the selected project; sensitive files and the project's ignored files are never read.
- Commands must match a fixed allowlist *including their options* (anything that loads code or writes files is refused), run without a shell, and can run in a Docker sandbox.
- Key properties of the parser, the path rules and secret masking are checked with property-based (fuzz) tests.
- Likely secrets in file contents are masked before being sent to the API (pattern based, best effort).
- `.approvecode.toml` is readable but never writable by the agent.
- `--read-only` removes every write and command tool; git support never pushes and only commits files the agent changed.
- Saved sessions and transcripts stay in `~/.approvecode/` with secrets masked.

Known limits: file contents the agent reads are sent to the NVIDIA API; secret masking cannot
catch everything; running tests executes project code and `/commit` runs the project's git hooks (use `--sandbox docker` and `--read-only` for untrusted projects);
prompt injection from files in the project cannot be fully excluded, which is why approvals exist.
