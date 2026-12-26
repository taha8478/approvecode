# Contributing

Thanks for helping! Quick setup:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install
```

Before opening a pull request run:

```bash
ruff check . && ruff format --check . && mypy && pytest
```

Guidelines:

- Properties of the security-sensitive code live in `tests/test_fuzz.py` (hypothesis). Run them harder with `HYPOTHESIS_PROFILE=ci pytest`; a failing example is saved in `.hypothesis/` (ignored by git) and replayed next time.
- Add or update tests for every behavior change (coverage must stay above 85%).
- Keep changes focused; update `CHANGELOG.md` and the README when behavior changes.
- Changes touching `safety.py`, `commands.py`, `editing.py` or `redact.py` need tests for the
  failure cases, not just the happy path. Never weaken an approval prompt or an allowlist.
