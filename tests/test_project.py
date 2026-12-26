import os

import pytest

from approvecode import project as proj
from approvecode.project import read_project_file, scan_project, search_project
from approvecode.safety import Rules


def test_scan_skips_ignored_sensitive_and_unknown(project, make):
    make(
        project,
        {"a.py": "x", "node_modules/l.js": "x", ".env": "S=1", "c.pem": "x", "src/b.ts": "x", "i.png": "x"},
    )
    assert scan_project(Rules(project)).splitlines() == ["a.py", "src/b.ts"]


def test_scan_empty_and_truncated(project, make, monkeypatch):
    assert "No source files" in scan_project(Rules(project))
    make(project, {"a.py": "", "b.py": "", "c.py": ""})
    monkeypatch.setattr(proj, "MAX_LIST_FILES", 2)
    assert "truncated" in scan_project(Rules(project))


def test_scan_respects_gitignore(project, make):
    make(project, {".gitignore": "gen/\n", "gen/a.py": "x", "b.py": "x"})
    assert scan_project(Rules(project)) == "b.py"


def test_read_numbers_lines_and_supports_ranges(project, make):
    make(project, {"a.py": "one\ntwo\nthree\nfour\n"})
    rules = Rules(project)
    full = read_project_file(rules, "a.py")
    assert full.startswith("# a.py (lines 1-4 of 4)") and "     3\tthree" in full
    part = read_project_file(rules, "a.py", start_line=2, end_line=3)
    assert "two" in part and "one" not in part and "four" not in part
    assert "four" in read_project_file(rules, "a.py", start_line=4)


def test_read_truncates_long_files_with_continue_hint(project, make, monkeypatch):
    make(project, {"a.py": "\n".join(f"l{i}" for i in range(1, 11))})
    monkeypatch.setattr(proj, "MAX_READ_LINES", 4)
    out = read_project_file(Rules(project), "a.py")
    assert "lines 1-4 of 10" in out and "continue with start_line=5" in out


def test_read_large_file_needs_a_range(project, make, monkeypatch):
    make(project, {"big.py": "x\n" * 100})
    monkeypatch.setattr(proj, "MAX_FILE_BYTES", 50)
    rules = Rules(project)
    with pytest.raises(ValueError, match="start_line"):
        read_project_file(rules, "big.py")
    assert "lines 1-2 of 100" in read_project_file(rules, "big.py", start_line=1, end_line=2)
    monkeypatch.setattr(proj, "MAX_RANGE_FILE_BYTES", 50)
    with pytest.raises(ValueError, match="too large"):
        read_project_file(rules, "big.py", start_line=1, end_line=2)


def test_read_errors(project, make):
    make(project, {"a.py": "one\ntwo\n", "empty.py": ""})
    (project / "bin.py").write_bytes(b"\xff\xfe\x00bad")
    rules = Rules(project)
    assert "empty file" in read_project_file(rules, "empty.py")
    with pytest.raises(ValueError, match="does not exist"):
        read_project_file(rules, "nope.py")
    with pytest.raises(ValueError, match="UTF-8"):
        read_project_file(rules, "bin.py")
    with pytest.raises(ValueError, match="past the end"):
        read_project_file(rules, "a.py", start_line=9)
    with pytest.raises(ValueError, match="end_line"):
        read_project_file(rules, "a.py", start_line=2, end_line=1)
    with pytest.raises(ValueError, match="excluded"):
        read_project_file(rules, ".env")


def test_search_literal_case_and_secrets(project, make):
    make(project, {"a.py": "Hello World\n", ".env": "hello=secret", "node_modules/x.js": "hello"})
    rules = Rules(project)
    assert search_project(rules, "HELLO") == "a.py:1: Hello World"
    assert search_project(rules, "HELLO", case_sensitive=True) == "No matches found."
    assert search_project(rules, "nothing") == "No matches found."
    assert search_project(rules, "  ") == "Search query is empty."


def test_search_regex_and_invalid_regex(project, make):
    make(project, {"a.py": "def foo_1():\ndef bar():\n"})
    rules = Rules(project)
    assert search_project(rules, r"foo_\d", use_regex=True) == "a.py:1: def foo_1():"
    assert search_project(rules, "a.b", use_regex=False) == "No matches found."  # literal dot
    with pytest.raises(ValueError, match="regular expression"):
        search_project(rules, "(", use_regex=True)


def test_search_context_lines_and_merging(project, make):
    make(
        project, {"a.py": "\n".join(["a", "b", "HIT1", "c", "HIT2", "d", "e", "f", "g", "HIT3", "h"]) + "\n"}
    )
    out = search_project(Rules(project), "hit", context_lines=1).splitlines()
    assert out[:5] == ["a.py:2- b", "a.py:3: HIT1", "a.py:4- c", "a.py:5: HIT2", "a.py:6- d"]
    assert out[5] == "--" and out[6:] == ["a.py:9- g", "a.py:10: HIT3", "a.py:11- h"]


def test_search_scope_path(project, make):
    make(project, {"a/x.py": "needle", "b/y.py": "needle", "top.py": "needle"})
    rules = Rules(project)
    assert search_project(rules, "needle", path="a") == "a/x.py:1: needle"
    assert search_project(rules, "needle", path="top.py") == "top.py:1: needle"
    with pytest.raises(ValueError, match="does not exist"):
        search_project(rules, "needle", path="missing")


def test_search_hit_limit(project, make, monkeypatch):
    make(project, {"a.py": "x\n" * 10, "b.py": "x\n" * 10})
    monkeypatch.setattr(proj, "MAX_SEARCH_HITS", 12)
    out = search_project(Rules(project), "x")
    assert out.count("\n") == 12 and out.endswith("... results truncated ...")


def test_search_file_limit_and_big_files(project, make, monkeypatch):
    make(project, {"a.py": "x", "b.py": "x", "c.py": "x"})
    monkeypatch.setattr(proj, "MAX_SEARCH_FILES", 2)
    assert search_project(Rules(project), "x").endswith("results truncated ...")
    monkeypatch.setattr(proj, "MAX_SEARCH_FILES", 99)
    monkeypatch.setattr(proj, "MAX_FILE_BYTES", 0)
    assert search_project(Rules(project), "x") == "No matches found."


def test_search_skips_symlinks(tmp_path, make):
    make(tmp_path / "outside", {"secret.py": "needle"})
    root = tmp_path / "proj"
    root.mkdir()
    try:
        os.symlink(tmp_path / "outside" / "secret.py", root / "link.py")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    assert search_project(Rules(root), "needle") == "No matches found."


def test_catastrophic_regex_from_the_model_is_stopped(project, make):
    """`re` would run (a|aa)+$ on this line for a very long time; the search must give up fast."""
    import time

    make(project, {"a.py": "a" * 60 + "!\n"})
    start = time.monotonic()
    with pytest.raises(ValueError, match="too slow"):
        search_project(Rules(project), r"(a|aa)+$", use_regex=True)
    assert time.monotonic() - start < 5


def test_search_has_a_time_limit_and_says_so(project, make, monkeypatch):
    make(project, {"a.py": "x\n", "b.py": "x\n"})
    monkeypatch.setattr(proj, "SEARCH_TIME_LIMIT_SECONDS", -1)  # already expired
    out = search_project(Rules(project), "x")
    assert "stopped at a limit" in out and "No matches found." not in out


# --- links and Windows junctions ----------------------------------------------------------------------


def fake_lstat(mode, tag=None):
    from types import SimpleNamespace

    info = SimpleNamespace(st_mode=mode)
    if tag is not None:
        info.st_reparse_tag = tag
    return info


@pytest.mark.parametrize(
    ("mode", "tag", "is_link"),
    [
        (0o120777, None, True),  # POSIX symlink
        (0o040755, 0xA0000003, True),  # Windows junction (mount point): os.walk() would descend into it
        (0o040755, 0xA000000C, True),  # Windows symlink
        (0o040755, 0x9000001A, False),  # OneDrive cloud placeholder: an ordinary folder
        (0o040755, 0, False),
        (0o100644, None, False),  # plain file on POSIX (no reparse tag attribute at all)
    ],
)
def test_links_and_junctions_are_recognised(monkeypatch, mode, tag, is_link):
    from pathlib import Path

    with monkeypatch.context() as m:
        m.setattr(proj.os, "lstat", lambda path: fake_lstat(mode, tag))
        assert proj._is_link(Path("anything")) is is_link


def test_entries_that_cannot_be_inspected_are_not_followed(monkeypatch):
    from pathlib import Path

    def broken(path):
        raise OSError("denied")

    with monkeypatch.context() as m:
        m.setattr(proj.os, "lstat", broken)
        assert proj._is_link(Path("x")) is True


def test_a_junction_to_the_outside_is_not_listed_searched_or_mapped(project, make, monkeypatch):
    """os.walk() treats a Windows junction as an ordinary folder. Pretend that `junction` is one."""
    from approvecode.repomap import build_repo_map

    make(project, {"real/ok.py": "needle\n", "junction/secret.py": "needle\ndef leaked(): pass\n"})
    monkeypatch.setattr(proj, "_is_link", lambda path: path.name == "junction")
    rules = Rules(project)
    assert scan_project(rules) == "real/ok.py"
    assert search_project(rules, "needle") == "real/ok.py:1: needle"
    assert "leaked" not in build_repo_map(rules)


def test_symlinked_folders_are_not_followed(tmp_path, make):
    import os

    outside, root = tmp_path / "outside", tmp_path / "proj"
    make(outside, {"secret.py": "needle\n"})
    make(root, {"ok.py": "needle\n"})
    try:
        os.symlink(outside, root / "linked_dir")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    rules = Rules(root)
    assert scan_project(rules) == "ok.py"
    assert search_project(rules, "needle") == "ok.py:1: needle"
