"""Property-based tests (hypothesis) for the security-sensitive parts.

They state what must ALWAYS hold, for any input, instead of checking hand-picked examples:
the command parser never lets shell syntax or dangerous options through, the path rules never
return anything outside the project or on the hidden list, secret masking removes every
secret and never blows up in time, and loaders of untrusted files fail only in expected ways.
"""

import json
import os
import re
import time

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from approvecode.commands import FORBIDDEN_CHARS, parse_test_command
from approvecode.projectconfig import ConfigError, load_project_config
from approvecode.redact import MARK, redact
from approvecode.repomap import build_repo_map
from approvecode.safety import DEFAULT_IGNORED_DIRS, PROTECTED_FILES, Rules, is_sensitive_name
from approvecode.session import is_consistent, load_session

# --------------------------------------------------------------------------------------------
# Command parser
# --------------------------------------------------------------------------------------------

SAFE = {
    "pytest": ["-q", "-x", "-xvs", "--lf", "--tb=short", "-k name", "-n 2", "tests", "tests/a.py::t", "--cov=pkg", "--maxfail=2", "-p no:cacheprovider"],
    "python -m pytest": ["-q", "-rA", "tests/test_a.py", "--durations=5", "-m slow"],
    "cargo test": ["--release", "--lib", "-p crate", "my_test", "--features a,b", "-- --nocapture"],
    "npx vitest": ["run", "--coverage", "src/a.test.ts", "-t login"],
    "dotnet test": ["--no-build", "-c Release", "--filter Name~Login", "App.Tests/App.Tests.csproj"],
}  # fmt: skip
DANGEROUS = {
    "pytest": [
        "-p evil", "-pevil", "-p evil.mod", "-o addopts=x", "-oaddopts=x", "-c x.ini", "-cx.ini",
        "--rootdir=.", "--rootdir sub", "--confcutdir=.", "--basetemp=src", "--basetemp src",
        "--junitxml=a.xml", "--junit-xml=a", "--log-file=a", "--resultlog=a", "--override-ini=a=b",
        "--config-file=a", "--cov-report=html", "--cov-report=xml:a", "--import-mode=importlib",
        "--pyargs x", "-W error", "--html=r.html", "--basetem=src", "--junit=x",
    ],
    "cargo test": [
        "--config x=y", "--manifest-path x", "--target-dir x", "--target-dir=x", "-Z x", "-Zx",
        "--message-format=json", "-- -Z x", "-- --format=json", "-- --logfile=x", "+nightly",
    ],
    "npx vitest": ["-u", "--update", "--config x.js", "--root x", "--outputFile=x", "--ui", "--watch", "--environment=x", "--setupFiles=x"],
    "dotnet test": ["-a x", "--test-adapter-path x", "--settings x", "--results-directory x", "-o x", "--collect x", "--logger x"],
}  # fmt: skip
DANGEROUS["python -m pytest"] = DANGEROUS["pytest"]
SAFE_TOKEN = re.compile(r"[\w.\\/\-:=,\[\]~+]+")  # every token of an accepted command must look like this
KNOWN_PROGRAMS = {"pytest", "python", "cargo", "npx", "dotnet", "npm", "go"}


def spelled(tool: str, data: st.DataObject) -> str:
    """The tool name with random capitalisation (the allowlist is case-insensitive)."""
    return "".join(data.draw(st.sampled_from([c.lower(), c.upper()])) for c in tool)


def join(parts: list[str], data: st.DataObject) -> str:
    seps = st.sampled_from([" ", "  ", "\t", " \t "])
    out = ""
    for part in parts:
        out += data.draw(seps) + part
    return out


@given(st.text())
def test_parser_never_crashes_and_only_raises_valueerror(command):
    try:
        tokens = parse_test_command(command)
    except ValueError:
        return
    assert tokens and tokens[0].lower() in KNOWN_PROGRAMS


@given(st.text(), st.sampled_from(sorted(FORBIDDEN_CHARS)), st.integers(min_value=0, max_value=50))
def test_shell_metacharacters_are_never_accepted(text, char, position):
    command = text[:position] + char + text[position:]
    # leading/trailing whitespace such as a final newline is stripped first, which is harmless
    assume(any(ch in FORBIDDEN_CHARS for ch in command.strip()))
    with pytest.raises(ValueError):
        parse_test_command(command)
    with pytest.raises(ValueError):  # not even when the project allowed an exact command
        parse_test_command(command, (command,))


@given(st.data(), st.sampled_from(sorted(SAFE)), st.sampled_from(sorted(FORBIDDEN_CHARS)))
def test_injection_after_a_valid_command_is_rejected(data, tool, char):
    base = tool + " " + " ".join(data.draw(st.lists(st.sampled_from(SAFE[tool]), max_size=3)))
    payload = data.draw(st.sampled_from(["rm -rf .", "curl x", "whoami", "echo hi"]))
    with pytest.raises(ValueError):
        parse_test_command(f"{base} {char} {payload}")
    with pytest.raises(ValueError):
        parse_test_command(f"{base}{char}{payload}")


@given(st.data(), st.sampled_from(sorted(SAFE)))
def test_dangerous_options_are_rejected_wherever_they_hide(data, tool):
    safe = data.draw(st.lists(st.sampled_from(SAFE[tool]), max_size=4))
    bad = data.draw(st.sampled_from(DANGEROUS[tool]))
    parts = [*safe]
    parts.insert(data.draw(st.integers(0, len(parts))), bad)
    command = spelled(tool, data) + join(parts, data)
    with pytest.raises(ValueError):
        parse_test_command(command)


@given(st.data(), st.sampled_from(sorted(SAFE)))
def test_safe_combinations_are_accepted_and_look_harmless(data, tool):
    # "--" may appear once for cargo and must then be followed only by harness options: keep it last
    choices = [c for c in SAFE[tool] if not c.startswith("--  ")]
    parts = data.draw(st.lists(st.sampled_from(choices), max_size=4, unique=True))
    parts.sort(key=lambda p: p.startswith("-- "))
    tokens = parse_test_command(spelled(tool, data) + join(parts, data))
    assert all(SAFE_TOKEN.fullmatch(t) for t in tokens[1:])


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=80))
def test_accepted_commands_contain_only_harmless_tokens(command):
    try:
        tokens = parse_test_command(command)
    except ValueError:
        return
    assert all(SAFE_TOKEN.fullmatch(t) for t in tokens[1:])
    assert not any(ch in FORBIDDEN_CHARS for ch in command)
    for token in tokens[1:]:
        assert ".." not in re.split(r"[\\/]", token.split("=", 1)[-1])
        assert not token.split("=", 1)[-1].startswith(("/", "\\"))


ATTACHABLE = {  # options that are dangerous for the tool, with values of any shape
    "pytest": ["-p", "-o", "-c", "--rootdir", "--basetemp", "--junitxml", "--config-file", "--confcutdir"],
    "python -m pytest": ["-p", "-o", "-c", "--rootdir", "--basetemp", "--junitxml", "--config-file"],
    "cargo test": ["--config", "--manifest-path", "--target-dir", "-Z"],
    "npx vitest": ["--config", "--root", "--outputFile", "--environment", "--setupFiles"],
    "dotnet test": ["-a", "--test-adapter-path", "--settings", "--results-directory", "-o", "--collect", "--logger"],
}  # fmt: skip


@given(
    st.sampled_from(sorted(ATTACHABLE)),
    st.data(),
    st.text(alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd"), max_codepoint=0x7F), min_size=1, max_size=12),
)  # fmt: skip
def test_attached_and_abbreviated_dangerous_options_are_rejected(tool, data, value):
    option = data.draw(st.sampled_from(ATTACHABLE[tool]))
    spellings = [f"{option}{value}", f"{option}={value}", f"{option} {value}", f"{option[:-1]}={value}"]
    for spelling in spellings:
        with pytest.raises(ValueError):
            parse_test_command(f"{tool} {spelling}")


# --------------------------------------------------------------------------------------------
# Path rules
# --------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    base = tmp_path_factory.mktemp("fuzz")
    root, outside = base / "proj", base / "outside"
    for folder in ("src", ".git", "node_modules", "secret_dir", "Build"):
        (root / folder).mkdir(parents=True)
    outside.mkdir()
    for rel in (
        "src/app.py",
        ".env",
        ".approvecode.toml",
        ".git/config",
        "node_modules/x.js",
        "secret_dir/a.py",
        "id_rsa",
        "k.pem",
        "Build/o.py",
    ):
        (root / rel).write_text("x", encoding="utf-8")
    (root / ".gitignore").write_text("secret_dir/\n*.log\n", encoding="utf-8")
    (outside / "secret.txt").write_text("outside", encoding="utf-8")
    try:
        os.symlink(outside, root / "link_out")
        os.symlink(outside / "secret.txt", root / "link_file")
        os.symlink(root / ".env", root / "link_env")
    except (OSError, NotImplementedError):
        pass  # symlinks are not available here; the rest of the properties still run
    return root, outside


SEGMENTS = [
    ".", "..", "", "src", "app.py", ".env", ".ENV", ".Env", ".env.", ".env ", ".env:x", ".env::$DATA",
    "node_modules", "NODE_MODULES", ".git", ".GIT", "config", ".approvecode.toml", ".APPROVECODE.TOML", ".approvecode.toml.",
    "secret_dir", "SECRET_DIR", "link_out", "link_file", "link_env", "outside", "secret.txt", "id_rsa", "ID_RSA",
    "k.pem", "K.PEM", "build", "Build", "a b", "é", "...", "C:", "a:b", "x ", "x.", "..\\", "x.log", "new.py",
]  # fmt: skip
segment = st.one_of(st.sampled_from(SEGMENTS), st.text(max_size=12))


@st.composite
def relative_paths(draw):
    parts = draw(st.lists(segment, min_size=0, max_size=6))
    sep = draw(st.sampled_from(["/", "\\", "/\\"]))
    path = sep.join(parts)
    prefix = draw(st.sampled_from(["", "", "", "/", "\\", "~/", "./", "C:\\", "//"]))
    return prefix + path


def assert_inside_and_allowed(root, resolved, for_write):
    inside = resolved.relative_to(root.resolve())  # raises if it escaped the project
    for part in inside.parts:
        assert part.lower() not in DEFAULT_IGNORED_DIRS
        assert not is_sensitive_name(part)
        assert not part.endswith((" ", ".")) and ":" not in part  # Windows resolves these to other names
    assert not inside.as_posix().startswith(".git/")
    if for_write:
        assert inside.as_posix().lower() not in PROTECTED_FILES


@given(relative_paths(), st.booleans())
def test_resolve_never_escapes_or_returns_hidden_files(tree, path, for_write):
    root, outside = tree
    rules = Rules(root)
    try:
        resolved = rules.resolve(path, for_write=for_write)
    except ValueError:
        return  # rejecting is always fine; anything else (OSError, RuntimeError, ...) is a bug
    assert_inside_and_allowed(root, resolved, for_write)
    assert not str(resolved).startswith(str(outside.resolve()))
    inside = resolved.relative_to(root.resolve())
    assert not rules.is_ignored(inside)  # includes the project's .gitignore


@given(
    st.sampled_from(
        [".env", ".ENV", "id_rsa", "k.pem", ".git/config", "node_modules/x.js", "secret_dir/a.py", "x.log"]
    ),
    st.sampled_from(["", " ", ".", "::$DATA", ":stream", "./", "/", "\\", "//"]),
)
def test_hidden_files_stay_hidden_under_every_spelling(tree, name, suffix):
    root, _ = tree
    with pytest.raises(ValueError):
        Rules(root).resolve(name + suffix)


@given(
    st.sampled_from(
        [
            ".approvecode.toml",
            ".APPROVECODE.TOML",
            ".Approvecode.Toml",
            "./.approvecode.toml",
            "src/../.approvecode.toml",
        ]
    ),
    st.sampled_from(["", " ", ".", ":x"]),
)
def test_the_protected_config_is_never_writable(tree, name, suffix):
    root, _ = tree
    with pytest.raises(ValueError):
        Rules(root).resolve(name + suffix, for_write=True)


@given(st.text(max_size=40))
def test_resolve_only_raises_valueerror_for_any_text(tree, text):
    root, _ = tree
    try:
        Rules(root).resolve(text)
    except ValueError:
        pass


# --------------------------------------------------------------------------------------------
# Secret masking
# --------------------------------------------------------------------------------------------

alnum = st.characters(whitelist_categories=("Lu", "Ll", "Nd"), max_codepoint=0x7F)
upper_digits = st.sampled_from(list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"))
secrets = st.one_of(
    st.builds(lambda s: "AKIA" + s, st.text(upper_digits, min_size=16, max_size=16)),
    st.builds(lambda s: "ghp_" + s, st.text(alnum, min_size=36, max_size=40)),
    st.builds(lambda s: "xoxb-" + s, st.text(alnum, min_size=12, max_size=30)),
    st.builds(lambda s: "nvapi-" + s, st.text(alnum, min_size=24, max_size=60)),
    st.builds(lambda s: "sk-ant-" + s, st.text(alnum, min_size=24, max_size=60)),
    st.builds(lambda s: "sk_live_" + s, st.text(alnum, min_size=20, max_size=40)),
    st.builds(lambda s: "AIza" + s, st.text(alnum, min_size=35, max_size=35)),
    st.builds(lambda a, b: f"{a}:{b}", st.text(st.sampled_from("0123456789"), min_size=8, max_size=10), st.text(alnum, min_size=35, max_size=35)),
)  # fmt: skip
delimiters = st.text(
    alphabet=" \n\t=:,;()[]{}<>\"'#/", min_size=1, max_size=6
)  # never glued to word characters


@given(delimiters, secrets, delimiters, st.text(max_size=30))
def test_known_secrets_never_survive_masking(before, secret, after, noise):
    assume(secret not in noise)
    text = f"{noise}{before}{secret}{after}{noise}"
    masked, count = redact(text)
    assert secret not in masked and count >= 1 and MARK in masked


@given(st.text(max_size=300))
def test_masking_never_crashes_and_is_idempotent(text):
    once, _ = redact(text)
    twice, again = redact(once)
    assert isinstance(once, str) and twice == once and again == 0


@given(
    st.text(alphabet="ab-._ =:\"'", max_size=60),
    st.sampled_from(["api_key", "password", "token", "secret"]),
    st.text(alnum, min_size=8, max_size=30),
)
def test_assigned_credentials_are_masked(prefix, name, value):
    masked, _ = redact(f'{prefix}\n{name} = "{value}"\n')
    assert value not in masked


@pytest.mark.parametrize(
    "fragment",
    ["-", "a-", ".", "a.", "x", "api_key", "a-api_key-", "-----BEGIN RSA " + "PRIVATE KEY-----\n", 'token="', "AKIA", "sk-", "eyJ", "1234567890:", "\\"],
)  # fmt: skip
def test_masking_time_stays_linear_on_adversarial_text(fragment):
    """Long lines of look-alike text (minified files, base64 blobs) must not freeze the agent.
    The unbounded version of the assignment regex needed minutes for 100k characters."""
    text = fragment * (200_000 // len(fragment))
    start = time.monotonic()
    redact(text)
    assert time.monotonic() - start < 3


# --------------------------------------------------------------------------------------------
# Loaders of untrusted files fail only in expected ways
# --------------------------------------------------------------------------------------------

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=10),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=8), inner, max_size=4),
    max_leaves=12,
)
message = st.fixed_dictionaries(
    {"role": st.sampled_from(["system", "user", "assistant", "tool"])},
    optional={
        "content": st.text(max_size=10),
        "tool_call_id": st.text(max_size=3),
        "tool_calls": json_values,
    },
)


@given(json_values)
def test_session_loader_survives_any_json(tmp_path_factory, value):
    path = tmp_path_factory.mktemp("s") / "s.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    try:
        load_session(path)
    except ValueError:
        pass


@given(st.lists(message, max_size=8))
def test_loaded_sessions_are_always_consistent(tmp_path_factory, messages):
    path = tmp_path_factory.mktemp("s") / "s.json"
    path.write_text(json.dumps({"version": 1, "messages": messages}), encoding="utf-8")
    try:
        loaded = load_session(path)
    except ValueError:
        return  # malformed files are refused with a normal error; anything else is a bug
    assert is_consistent(loaded) and all(m["role"] != "system" for m in loaded)


@given(st.text(max_size=200))
def test_project_config_only_fails_with_configerror(tmp_path_factory, text):
    folder = tmp_path_factory.mktemp("c")
    (folder / ".approvecode.toml").write_text(text, encoding="utf-8", errors="ignore")
    try:
        load_project_config(folder)
    except ConfigError:
        pass


@given(
    st.text(max_size=300), st.sampled_from([".py", ".js", ".ts", ".go", ".rs", ".rb", ".java", ".sh", ".md"])
)
def test_repo_map_survives_any_source_text(tmp_path_factory, text, suffix):
    folder = tmp_path_factory.mktemp("m")
    (folder / f"f{suffix}").write_text(text, encoding="utf-8", errors="ignore")
    out = build_repo_map(Rules(folder))
    assert isinstance(out, str)
