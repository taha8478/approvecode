"""Guards for the release pipeline: a mistake here would put broken or unsafe things on PyPI.

Tests of scripts/prepare_release.py run on a synthetic template repository built in a temporary
folder. They must never depend on the real repository still containing the placeholders: once the
script has been run for real (as it should be before publishing), that would make them fail.
"""

import importlib.util
import re
import tomllib
from pathlib import Path

import pytest
import yaml

import approvecode

ROOT = Path(__file__).resolve().parent.parent


def load_script():
    spec = importlib.util.spec_from_file_location("prepare_release", ROOT / "scripts" / "prepare_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load_script()
USER, AUTHOR = script.USER_PLACEHOLDER, script.AUTHOR_PLACEHOLDER

TEMPLATE = {
    "LICENSE": f"MIT License\n\nCopyright (c) 2026 {AUTHOR}\n\nPermission is hereby granted...\n",
    "pyproject.toml": f'[project]\nname = "demo"\n\n[project.urls]\nHomepage = "https://github.com/{USER}/demo"\n',
    "README.md": f"# Demo\n\n![d](https://raw.githubusercontent.com/{USER}/demo/main/d.gif)\n[L](https://github.com/{USER}/demo)\n",
    "README.fa.md": f"# دمو\n\nhttps://github.com/{USER}/demo\n",
    "SECURITY.md": f"Report at https://github.com/{USER}/demo/security\n",
    "CONTRIBUTING.md": "Nothing to fill in here.\n",
    "CHANGELOG.md": "## [1.0.0]\n- first\n",
    "docs/RELEASING.md": "Run the script with your-github-name.\n",
}  # fmt: skip


def make_template(root: Path, newline: str = "\n") -> dict[str, bytes]:
    """Create the template repository; returns the exact bytes of every file."""
    snapshot = {}
    for name, text in TEMPLATE.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.replace("\n", newline).encode("utf-8")
        path.write_bytes(data)
        snapshot[name] = data
    return snapshot


def snapshot_of(root: Path) -> dict[str, bytes]:
    return {name: (root / name).read_bytes() for name in TEMPLATE}


@pytest.fixture
def template(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    make_template(root)
    return root


# --- scripts/prepare_release.py ---------------------------------------------------------------


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["LF", "CRLF"])
def test_placeholders_are_found_then_filled(tmp_path, newline):
    make_template(tmp_path, newline)
    left = script.find_placeholders(tmp_path)
    assert {item.split(":")[0] for item in left} == {
        "LICENSE", "pyproject.toml", "README.md", "README.fa.md", "SECURITY.md",
    }  # fmt: skip
    changed = script.fill_placeholders(tmp_path, "octo-cat", "Octo Cat")
    assert set(changed) == {"LICENSE", "pyproject.toml", "README.md", "README.fa.md", "SECURITY.md"}
    assert script.find_placeholders(tmp_path) == []
    license_text = (tmp_path / "LICENSE").read_bytes().decode("utf-8")
    assert "Copyright (c) 2026 Octo Cat" in license_text
    assert "github.com/octo-cat/demo" in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
    # exactly the line endings that were there before: no LF files turned into CRLF or the reverse
    for name in changed:
        raw = (tmp_path / name).read_bytes()
        assert (
            raw.count(b"\n") == raw.count(newline.encode())
            if newline == "\n"
            else b"\n" not in raw.replace(b"\r\n", b"")
        )
    assert script.fill_placeholders(tmp_path, "octo-cat", "Octo Cat") == []  # idempotent


def test_files_without_placeholders_are_not_rewritten(template):
    before = (template / "CHANGELOG.md").stat().st_mtime_ns
    script.fill_placeholders(template, "octo-cat", "Octo Cat")
    assert (template / "CHANGELOG.md").stat().st_mtime_ns == before
    assert (template / "CONTRIBUTING.md").read_bytes() == TEMPLATE["CONTRIBUTING.md"].encode()


@pytest.mark.parametrize("user", ["", "-bad", "bad-", "has space", "a/b", "x" * 40, "ünï", "a;b", USER])
def test_invalid_github_names_are_refused_and_nothing_is_touched(template, user):
    before = snapshot_of(template)
    with pytest.raises(ValueError, match="GitHub user name"):
        script.fill_placeholders(template, user, "Octo Cat")
    assert snapshot_of(template) == before
    assert script.find_placeholders(template)  # still unresolved
    assert not list(template.rglob("*.tmp"))


@pytest.mark.parametrize("author", ["", "   ", "two\nlines", "cr\rhere", "tab\there", "x" * 101, AUTHOR])
def test_invalid_author_names_are_refused_and_nothing_is_touched(template, author):
    before = snapshot_of(template)
    with pytest.raises(ValueError, match="author"):
        script.fill_placeholders(template, "octo-cat", author)
    assert snapshot_of(template) == before


def test_a_failed_write_restores_every_file(template, monkeypatch):
    before = snapshot_of(template)
    real_write, calls = script._write, []

    def flaky(path, text):
        calls.append(path.name)
        if len(calls) == 3:  # the third file cannot be written
            raise OSError("disk full")
        real_write(path, text)

    monkeypatch.setattr(script, "_write", flaky)
    with pytest.raises(OSError, match="disk full"):
        script.fill_placeholders(template, "octo-cat", "Octo Cat")
    assert snapshot_of(template) == before  # the two files written before the failure are back
    assert not list(template.rglob("*.tmp"))


def test_the_real_write_leaves_no_temporary_files(template):
    script.fill_placeholders(template, "octo-cat", "Octo Cat")
    assert not list(template.rglob("*.tmp"))


# --- command line -----------------------------------------------------------------------------


def test_command_line_with_an_explicit_root(template, capsys):
    root = str(template)
    assert script.main(["--check", "--root", root]) == 1
    assert "placeholder still present -> LICENSE" in capsys.readouterr().out
    assert script.main(["--github-user", "octo-cat", "--author", "Octo Cat", "--root", root]) == 0
    assert "Updated:" in capsys.readouterr().out
    assert script.main(["--check", "--root", root]) == 0
    assert "No placeholders left." in capsys.readouterr().out
    assert script.main(["--github-user", "octo-cat", "--author", "Octo Cat", "--root", root]) == 0
    assert "nothing (already filled in)" in capsys.readouterr().out


def test_command_line_rejects_bad_input_without_touching_files(template, capsys):
    before = snapshot_of(template)
    assert script.main(["--github-user", "bad name", "--author", "X", "--root", str(template)]) == 1
    assert "error:" in capsys.readouterr().out
    assert snapshot_of(template) == before
    with pytest.raises(SystemExit):
        script.main(["--github-user", "only-one", "--root", str(template)])


def test_command_line_reports_write_errors(template, monkeypatch, capsys):
    monkeypatch.setattr(script, "fill_placeholders", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
    assert script.main(["--github-user", "octo-cat", "--author", "X Y", "--root", str(template)]) == 1
    assert "read-only" in capsys.readouterr().out


def test_the_default_root_is_looked_up_when_called_not_when_defined(template, monkeypatch):
    """The old signature `root=ROOT` froze the repository folder at import time."""
    monkeypatch.setattr(script, "ROOT", template)
    assert script.find_placeholders()  # sees the template, not the real repository
    assert script.main(["--check"]) == 1
    script.fill_placeholders(template, "octo-cat", "Octo Cat")
    assert script.find_placeholders() == [] and script.main(["--check"]) == 0


def test_the_script_points_at_this_repository():
    assert script.ROOT == ROOT
    for name in ("pyproject.toml", "README.md", "LICENSE", "CHANGELOG.md"):
        assert name in script.FILES and (ROOT / name).is_file()
    assert all(not Path(name).is_absolute() and ".." not in Path(name).parts for name in script.FILES)


def test_check_agrees_with_the_real_repository_whether_or_not_it_was_filled_in(capsys):
    """Holds before and after `prepare_release.py` was run for real."""
    left = script.find_placeholders(ROOT)
    assert script.main(["--check"]) == (1 if left else 0)
    out = capsys.readouterr().out
    assert ("placeholder still present" in out) == bool(left)
    assert ("No placeholders left." in out) == (not left)


# --- versions, metadata, README -----------------------------------------------------------------


def test_version_is_single_sourced_and_in_the_changelog():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" not in pyproject["project"] and "version" in pyproject["project"]["dynamic"]
    assert pyproject["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "approvecode.__version__"}
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## \[{re.escape(approvecode.__version__)}\]", changelog, re.M)
    first = re.search(r"^## \[(.+?)\]", changelog, re.M).group(1)
    assert first == approvecode.__version__  # the newest entry is the current version


def test_metadata_is_complete_for_pypi():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["name"] == "approvecode" and project["license"] == "MIT"
    assert project["requires-python"] == ">=3.11" and project["scripts"] == {
        "approvecode": "approvecode.cli:main"
    }
    assert {"Homepage", "Repository", "Issues", "Changelog"} <= set(project["urls"])
    assert any("3.13" in c for c in project["classifiers"]) and project["keywords"]


def test_readme_links_are_absolute_so_pypi_can_render_them():
    """PyPI shows README.md without the repository next to it: relative links and images break."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    targets = re.findall(r"\]\(([^)\s]+)\)", text)
    assert targets
    bad = [t for t in targets if not t.startswith(("http://", "https://", "#"))]
    assert bad == []


def test_requirements_txt_matches_the_package_dependencies():
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    listed = [
        ln.strip()
        for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert sorted(listed) == sorted(deps)


def test_the_sdist_manifest_names_files_that_exist():
    for line in (ROOT / "MANIFEST.in").read_text(encoding="utf-8").splitlines():
        if line.startswith("include "):
            for name in line.split()[1:]:
                assert (ROOT / name).exists(), name


# --- the release workflow ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def release():
    return yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))


def test_only_the_publishing_jobs_get_the_oidc_permission(release):
    assert release["permissions"] == {"contents": "read"}  # least privilege by default
    jobs = release["jobs"]
    assert "id-token" not in jobs["build"].get("permissions", {})
    for name in ("publish-pypi", "publish-testpypi"):
        assert jobs[name]["permissions"] == {"id-token": "write"} and jobs[name]["needs"] == "build"


def test_pypi_is_published_only_from_a_release_and_testpypi_only_by_hand(release):
    jobs = release["jobs"]
    assert "github.event_name == 'release'" in jobs["publish-pypi"]["if"]
    assert "workflow_dispatch" not in jobs["publish-pypi"]["if"]
    assert "workflow_dispatch" in jobs["publish-testpypi"]["if"]
    assert jobs["publish-pypi"]["environment"]["name"] == "pypi"
    assert jobs["publish-testpypi"]["environment"]["name"] == "testpypi"
    on = release.get("on") or release[True]  # YAML 1.1 reads the key `on` as True
    assert on["release"]["types"] == ["published"] and "workflow_dispatch" in on


def test_the_build_job_runs_every_safety_check_before_publishing(release):
    steps = " ".join(str(s.get("run", "")) for s in release["jobs"]["build"]["steps"])
    for needle in (
        "prepare_release.py --check",
        "twine check --strict",
        "python -m build",
        "CHANGELOG.md",
        "approvecode --version",
    ):
        assert needle in steps
    assert any("tag_name" in str(s.get("env", "")) for s in release["jobs"]["build"]["steps"])


def test_no_long_lived_pypi_token_is_used_and_actions_are_version_pinned(release):
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "password:" not in text and "PYPI_API_TOKEN" not in text and "secrets." not in text
    for use in re.findall(r"uses:\s*(\S+)", text):
        assert re.search(r"@(v\d+|release/v1)$", use), use


def test_the_workflow_names_match_the_release_documentation():
    docs = (ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8")
    for needle in ("release.yml", "`pypi`", "`testpypi`", "approvecode", "prepare_release.py"):
        assert needle in docs


def test_no_third_party_model_name_is_shipped():
    """The program has no built-in model: the user picks one. Keeps a vendor's model-family name
    out of every file, file name and folder name (the word is assembled here so this file is clean)."""
    word = "nemo" + "tron"
    skip_dirs = {
        ".git",
        ".hypothesis",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "__pycache__",
        "dist",
        "build",
    }
    hits = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if skip_dirs & set(rel.parts) or any(part.endswith(".egg-info") for part in rel.parts):
            continue
        if word in rel.as_posix().lower():
            hits.append(f"name: {rel}")
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue  # binary files such as the demo GIF
            if word in text.lower():
                hits.append(f"content: {rel}")
    assert hits == []
