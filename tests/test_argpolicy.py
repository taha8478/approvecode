import shutil
import subprocess
from types import SimpleNamespace

import pytest

from approvecode import commands
from approvecode.commands import parse_test_command, run_command_result


@pytest.mark.parametrize(
    "command",
    [
        # pytest: everyday usage keeps working
        "pytest", "pytest -x", "pytest -q -x", "pytest -xvs", "pytest -vv", "pytest -ra", "pytest -rfE",
        "pytest tests", "pytest tests/test_a.py", r"pytest tests\test_a.py", "pytest tests/test_a.py::test_x",
        "pytest tests/test_a.py::TestK::test_x[param-1,2]", "pytest -k login",
        "pytest -klogin", "pytest -m slow", "pytest -n 4", "pytest -n4", "pytest -n auto",
        "pytest --numprocesses=2", "pytest --maxfail=2", "pytest --maxfail 2", "pytest --durations=10",
        "pytest --tb=short", "pytest --tb short", "pytest --color=no", "pytest --capture=no",
        "pytest -p no:cacheprovider", "pytest -p no:randomly tests", "pytest --lf --ff --sw",
        "pytest --co -q", "pytest --ignore=tests/slow", "pytest --deselect tests/a.py::test_b",
        "pytest --cov", "pytest --cov=mypkg --cov-report=term-missing --cov-fail-under=80",
        "pytest --timeout=30 --no-header --disable-warnings --strict-markers",
        "python -m pytest -q tests", "PYTEST -Q" if False else "PYTEST -q",
        # other tools
        "npx vitest", "npx vitest run", "npx vitest run src/utils.test.ts", "npx vitest --coverage",
        "npx vitest --reporter=dot", "npx vitest -t login --bail 1",
        "cargo test", "cargo test --release", "cargo test -p mycrate --lib", "cargo test --features a,b",
        "cargo test my_test", "cargo test tests::unit::case_1", "cargo test -- --nocapture",
        "cargo test --workspace -- --test-threads=1 --exact my_test", "cargo test -q -j 4",
        "dotnet test", "dotnet test MyApp.Tests/MyApp.Tests.csproj", "dotnet test --no-build -c Release",
        "dotnet test --filter FullyQualifiedName~Login", "dotnet test -v minimal --nologo",
    ],
)  # fmt: skip
def test_everyday_commands_are_accepted(command):
    assert parse_test_command(command)


@pytest.mark.parametrize(
    "command",
    [
        # pytest options that load code, change what runs, or write/delete files
        "pytest -p myplugin", "pytest -pmyplugin", "pytest -p evil.module", "pytest -p", "pytest -p no:",
        "pytest -c other.ini", "pytest -cother.ini", "pytest --config-file=x.ini",
        "pytest -o addopts=-p", "pytest -oaddopts=x", "pytest --override-ini=addopts=x",
        "pytest --rootdir=sub", "pytest --confcutdir=sub", "pytest --basetemp=src", "pytest --basetemp src",
        "pytest --junitxml=src/app.py", "pytest --junit-xml=x.xml", "pytest --resultlog=x", "pytest --html=x.html",
        "pytest --log-file=src/app.py", "pytest --cov-report=html:covdir", "pytest --cov-report=xml:out.xml",
        "pytest --cov-report=html", "pytest --import-mode=importlib", "pytest --pyargs os", "pytest -W error",
        "pytest --cache-clear", "pytest --version", "pytest --help", "pytest --fixtures",
        # unknown / abbreviated / malformed
        "pytest --basetem=src", "pytest --junit=x", "pytest --exit", "pytest -x=1", "pytest -n", "pytest -k",
        "pytest --maxfail", "pytest --maxfail=many", "pytest --maxfail=99999", "pytest --tb=weird",
        "pytest --color=rainbow", "pytest --ignore", "pytest -xz", "pytest --", "pytest -",
        # values and positionals that are not plain
        "pytest -k -x", "pytest -k --lf", "pytest -k a/b", "pytest -m ../x", "pytest ../tests",
        "pytest tests/../../x", "pytest /etc", "pytest C:\\Windows", "pytest -rA!", "pytest -k=login",
        "pytest --ignore=../x", "pytest --deselect=../x::t", "pytest --cov=../x",
        # vitest
        "npx vitest -u", "npx vitest --update", "npx vitest --config evil.js", "npx vitest --root ..",
        "npx vitest --outputFile=src/a.ts", "npx vitest --ui", "npx vitest --watch", "npx vitest --reporter=junit",
        "npx vitest --environment=node", "npx vitest --setupFiles x.js", "npx vitest ../x",
        # cargo
        "cargo test --config build.rustc=x", "cargo test --manifest-path other/Cargo.toml",
        "cargo test --target-dir=src", "cargo test -Z unstable-options", "cargo test --message-format=json",
        "cargo test +nightly", "cargo test -- --format=json", "cargo test -- -Z x", "cargo test -- --logfile=x",
        "cargo test --features a,,b", "cargo +nightly test", "cargo test --jobs=abc",
        # dotnet
        "dotnet test -a adapters", "dotnet test --test-adapter-path adapters", "dotnet test --settings x.runsettings",
        "dotnet test --results-directory src", "dotnet test -o out", "dotnet test --collect cov",
        "dotnet test -c Evil", "dotnet test --logger console", "dotnet test ../x.csproj",
    ],
)  # fmt: skip
def test_dangerous_or_unknown_arguments_are_rejected(command):
    with pytest.raises(ValueError):
        parse_test_command(command)


def test_the_error_names_the_offending_argument():
    with pytest.raises(ValueError, match=r"Option not allowed: -o"):
        parse_test_command("pytest -q -o addopts=x")
    with pytest.raises(ValueError, match=r"Value not allowed for -p: myplugin"):
        parse_test_command("pytest -p myplugin")
    with pytest.raises(ValueError, match=r"Option --maxfail needs a value"):
        parse_test_command("pytest --maxfail")
    with pytest.raises(ValueError, match=r"does not take a value"):
        parse_test_command("pytest --lf=1")


def test_projects_can_still_declare_their_own_exact_commands():
    assert parse_test_command(
        "pytest -p myplugin --junitxml=out.xml", ("pytest -p myplugin --junitxml=out.xml",)
    )
    with pytest.raises(ValueError):  # exact match only: no extra arguments piggy-backed on it
        parse_test_command(
            "pytest -p myplugin --junitxml=out.xml -o x=y", ("pytest -p myplugin --junitxml=out.xml",)
        )


# --- vitest runs the project's own binary, never `npx` -----------------------------------------


@pytest.fixture
def ran(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(commands.subprocess, "run", fake_run)
    return calls


def test_vitest_needs_a_local_install(project, ran, monkeypatch):
    monkeypatch.setattr(commands.shutil, "which", lambda name, path=None: None)
    result = run_command_result(["npx", "vitest", "run"], project)
    assert result.exit_code is None and "not installed" in result.report and "download" in result.report
    assert ran == []  # nothing was started


def test_vitest_uses_node_modules_bin_and_always_runs_once(project, ran, monkeypatch):
    bin_dir = project / "node_modules" / ".bin"
    seen_paths = []

    def fake_which(name, path=None):
        seen_paths.append(path)
        return str(bin_dir / name) if path == str(bin_dir) else None

    monkeypatch.setattr(commands.shutil, "which", fake_which)
    run_command_result(["npx", "vitest", "--coverage"], project)
    run_command_result(["npx", "vitest", "run", "src/a.test.ts"], project)
    assert ran[0] == [str(bin_dir / "vitest"), "run", "--coverage"]  # never watch mode
    assert ran[1] == [str(bin_dir / "vitest"), "run", "src/a.test.ts"]
    assert all(p == str(bin_dir) for p in seen_paths)  # PATH is not searched, so no global npx/vitest


def test_vitest_in_docker_also_runs_once(project, ran, monkeypatch):
    monkeypatch.setattr(commands.shutil, "which", lambda name, path=None: "/usr/bin/docker")
    run_command_result(["npx", "vitest", "-t", "login"], project, sandbox="docker", image="img")
    assert ran[0][-5:] == ["npx", "vitest", "run", "-t", "login"]


@pytest.mark.skipif(shutil.which("git") is None, reason="needs a real executable to start")
def test_real_process_is_started_without_a_shell(project):
    """A harmless real command, to be sure nothing in the argument handling breaks execution."""
    result = subprocess.run(["git", "--version"], capture_output=True, text=True, cwd=project, check=True)
    assert result.stdout.startswith("git version")
