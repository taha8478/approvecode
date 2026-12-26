# Releasing to PyPI

Releases are built and published by GitHub Actions (`.github/workflows/release.yml`) using PyPI
**Trusted Publishing**: PyPI trusts this repository's workflow directly, so there is no API token to
create, store or leak.

## One-time setup

1. **Fill in the placeholders** (author name in `LICENSE`, your GitHub name in links), then commit:

   ```bash
   python scripts/prepare_release.py --github-user your-github-name --author "Your Full Name"
   ```

   The release workflow refuses to run while placeholders are left.
2. Create accounts on <https://pypi.org> and <https://test.pypi.org> and turn on two-factor authentication.
3. **Register the publisher** on each site (this also reserves the project name):
   Account settings, then *Publishing*, then *Add a new pending publisher*:

   | Field | PyPI | TestPyPI |
   |---|---|---|
   | PyPI project name | `approvecode` | `approvecode` |
   | Owner / repository | your GitHub name / `approvecode` | same |
   | Workflow name | `release.yml` | `release.yml` |
   | Environment name | `pypi` | `testpypi` |
4. On GitHub: repository *Settings*, *Environments*, create **`pypi`** and **`testpypi`**. For `pypi`,
   add yourself under *Required reviewers* so nothing is published without your click.

## Dry run on TestPyPI

*Actions*, then *Release*, then *Run workflow*. It builds, checks and publishes the current code to
TestPyPI only. Try it:

```bash
pipx install --index-url https://test.pypi.org/simple/ \
  --pip-args="--extra-index-url https://pypi.org/simple/" approvecode
approvecode --version
```

## Every release

1. Raise `__version__` in `approvecode/__init__.py` (the only place; `pyproject.toml` reads it).
2. In `CHANGELOG.md` put the notes under a heading `## [X.Y.Z]`.
3. Commit and push to `main`; wait until CI is green.
4. GitHub, *Releases*, *Draft a new release*: tag **`vX.Y.Z`** (it must match the version exactly),
   target `main`, then *Publish release*.
5. Approve the `pypi` environment if you required reviewers. The workflow checks the tag, version,
   changelog and placeholders, builds the wheel and sdist, runs `twine check --strict`, installs
   the wheel in a clean environment, and publishes.
6. Verify: `pipx install approvecode` (or `pipx upgrade approvecode`), then
   `approvecode --version` and `approvecode --init`.

## Good to know

- A version number can be uploaded **once**. If a release is broken, *yank* it on PyPI and publish
  the next patch version; never try to replace files.
- "NVIDIA" is NVIDIA Corporation's trademark. The README says the project is unofficial, and the
  program contains no model names at all: the user chooses the model (`--init`, `--model` or
  `NVIDIA_MODEL`). A test (`test_no_third_party_model_name_is_shipped`) keeps it that way.
- Rotate nothing: there are no secrets in this pipeline. If you ever add an API token instead of
  trusted publishing, store it only as an environment secret and scope it to this project.
