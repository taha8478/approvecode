import pytest

from approvecode.safety import Rules, is_sensitive_name


def test_path_escape_is_blocked(project):
    rules = Rules(project)
    with pytest.raises(ValueError, match="outside"):
        rules.resolve("../outside.py")
    with pytest.raises(ValueError, match="outside"):
        rules.resolve(str(project.parent / "x.py"))


@pytest.mark.parametrize(
    "rel", [".env", "sub/.env.local", "keys/server.pem", "node_modules/a.js", ".ssh/id_rsa"]
)
def test_sensitive_and_ignored_paths_blocked(project, rel):
    with pytest.raises(ValueError, match="excluded"):
        Rules(project).resolve(rel)


def test_sensitive_name_helper():
    assert is_sensitive_name(".ENV")
    assert is_sensitive_name("cert.PEM")
    assert not is_sensitive_name("app.py")
    assert is_sensitive_name("mysecret.yaml", frozenset({"mysecret.yaml"}))


def test_project_inside_ignored_looking_folder_still_works(tmp_path, make):
    root = tmp_path / "build" / "proj"
    make(root, {"app.py": "x"})
    assert Rules(root).resolve("app.py").name == "app.py"


def test_gitignore_is_respected(project, make):
    make(
        project,
        {".gitignore": "generated/\n*.log\n!keep.log\n", "generated/a.py": "x", "a.log": "x", "ok.py": "x"},
    )
    rules = Rules(project)
    for rel in ("generated/a.py", "a.log"):
        with pytest.raises(ValueError):
            rules.resolve(rel)
    assert rules.resolve("ok.py")
    assert rules.resolve("keep.log")


def test_gitignore_can_be_disabled_and_extra_rules_apply(project, make):
    make(project, {".gitignore": "ignored.py\n"})
    assert Rules(project, respect_gitignore=False).resolve("ignored.py")
    rules = Rules(
        project, ignore_dirs=("vendor",), ignore_globs=("*.min.js",), sensitive_names=("vault.txt",)
    )
    for rel in ("vendor/x.py", "a.min.js", "vault.txt"):
        with pytest.raises(ValueError):
            rules.resolve(rel)


def test_protected_file_is_readable_but_not_writable(project):
    rules = Rules(project)
    assert rules.resolve(".approvecode.toml")
    with pytest.raises(ValueError, match="protected"):
        rules.resolve(".approvecode.toml", for_write=True)


@pytest.mark.parametrize(
    "rel",
    [
        ".env.", ".env ", "id_rsa ", "id_rsa.", ".env:stream", ".env::$DATA", "src/app.py:stream", "a:b",
        "C:", "src/x.", "src/x /y.py", "x\x01y", "x\ny", "...", "sub\\.env.", ".env\\",
    ],
)  # fmt: skip
def test_names_that_windows_maps_to_other_files_are_rejected(project, rel):
    """On Windows `.env.` opens `.env` and `name:stream` is a hidden stream of `name`."""
    # "a:b" and "C:" read as drive paths, so they are refused as outside the project; the others
    # for their ending or colon. Whatever the reason, they must never be accepted.
    with pytest.raises(ValueError, match="not allowed|excluded|outside"):
        Rules(project).resolve(rel)
    with pytest.raises(ValueError):
        Rules(project).resolve(rel, for_write=True)


def test_creating_a_protected_or_secret_file_through_an_alias_is_rejected(project):
    for rel in (".approvecode.toml.", ".approvecode.toml ", ".env.", ".APPROVECODE.TOML"):
        with pytest.raises(ValueError):
            Rules(project).resolve(rel, for_write=True)


def test_backslash_is_a_separator_on_every_system(project, make):
    make(project, {"src/app.py": "x"})
    rules = Rules(project)
    assert rules.resolve("src\\app.py") == (project / "src" / "app.py").resolve()
    for rel in ("src\\..\\..\\outside.py", "node_modules\\x.js", "keys\\id_rsa", ".git\\config"):
        with pytest.raises(ValueError):
            rules.resolve(rel)


def test_os_errors_become_plain_value_errors(project):
    with pytest.raises(ValueError):
        Rules(project).resolve("nul\x00byte")


def test_symlink_loops_do_not_crash(project):
    import os

    try:
        os.symlink(project / "b", project / "a")
        os.symlink(project / "a", project / "b")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    with pytest.raises(ValueError):
        Rules(project).resolve("a/x.py")


# --- absolute paths: decided first, so the answer is always "outside the project" -----------------

OUTSIDE = "outside the selected project"
FOREIGN_OR_NETWORK = [
    r"G:\taha8478\outside.py", "G:/x/outside.py", r"C:\Windows\System32", "C:", "C:foo", r"C:..\x",
    r"\\server\share\x", "//server/share/x", r"\\?\C:\x", r"\\?\UNC\server\share", r"\\.\pipe\x", "\\x", "/x",
]  # fmt: skip


@pytest.mark.parametrize("path", [*FOREIGN_OR_NETWORK, "/etc/passwd"])
def test_absolute_paths_outside_the_project_get_a_clear_message(project, path):
    """Regression: on Windows `G:\\...` used to be refused for its colon (a wrong, confusing reason)."""
    with pytest.raises(ValueError, match=OUTSIDE):
        Rules(project).resolve(path)
    with pytest.raises(ValueError, match=OUTSIDE):
        Rules(project).resolve(path, for_write=True)


def test_native_absolute_paths_outside_the_project(project):
    for path in (project.parent / "outside.py", project.parent, project / ".." / "outside.py"):
        with pytest.raises(ValueError, match=OUTSIDE):
            Rules(project).resolve(str(path))


@pytest.mark.parametrize(
    "path",
    [
        r"\\server\share\x",
        "//server/share/x",
        r"\\?\C:\x",
        r"\\.\pipe\x",
        r"\\?\UNC\server\share",
        "C:foo",
    ],
)
def test_network_and_device_paths_never_reach_the_file_system(project, monkeypatch, path):
    """Resolving a UNC path on Windows opens a network connection and can leak credentials."""
    import os
    from pathlib import Path

    rules = Rules(project)

    def boom(*args, **kwargs):
        raise AssertionError("the file system was touched")

    with monkeypatch.context() as m:
        m.setattr(Path, "resolve", boom)
        m.setattr(os, "stat", boom)
        m.setattr(os, "lstat", boom)
        with pytest.raises(ValueError, match=OUTSIDE):
            rules.resolve(path)


def test_absolute_paths_inside_the_project_work_like_relative_ones(project, make):
    import os

    make(project, {"src/app.py": "x"})
    rules = Rules(project)
    expected = (project / "src" / "app.py").resolve()
    absolute = str(project / "src" / "app.py")
    for spelling in (
        absolute,
        str(project / "src" / ".." / "src" / "app.py"),  # lexical `..` that stays inside
        absolute.replace(os.sep, "/"),
        absolute.replace("/", "\\"),
        "src/app.py",
    ):
        assert rules.resolve(spelling) == expected, spelling
    assert rules.resolve(str(project)) == project.resolve() == rules.resolve(".")


def test_absolute_paths_still_get_every_other_check(project, make):
    make(project, {".env": "S=1", "node_modules/x.js": "x", "ok.py": "x"})
    rules = Rules(project)
    for hidden in (".env", "node_modules/x.js"):
        with pytest.raises(ValueError, match="excluded"):
            rules.resolve(str(project / hidden))
    with pytest.raises(ValueError, match="protected"):
        rules.resolve(str(project / ".approvecode.toml"), for_write=True)
    for alias in (".env:stream", ".env::$DATA", "ok.py:stream", "ok.py.", "ok.py "):
        with pytest.raises(ValueError, match="not allowed"):  # alternate streams and trailing dots/spaces
            rules.resolve(str(project / alias))


def test_a_project_reached_through_a_symlinked_folder_is_still_inside(tmp_path, make):
    import os

    root = tmp_path / "real"
    make(root, {"a.py": "x"})
    try:
        os.symlink(root, tmp_path / "alias")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    rules = Rules(root)
    assert rules.resolve(str(tmp_path / "alias" / "a.py")) == (root / "a.py").resolve()
    with pytest.raises(ValueError, match=OUTSIDE):
        rules.resolve(str(tmp_path / "alias" / ".." / "x.py"))


# --- symlinks --------------------------------------------------------------------------------------


def make_loop(project, names=("a", "b")):
    import os

    try:
        for here, there in zip(names, [*names[1:], names[0]], strict=True):
            os.symlink(project / there, project / here)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")


@pytest.mark.parametrize("rel", ["a", "a/x.py", "a/b/c/d.py", "b"])
def test_symlink_loops_are_rejected(project, rel):
    make_loop(project)
    with pytest.raises(ValueError, match="Invalid path"):
        Rules(project).resolve(rel)
    with pytest.raises(ValueError, match="Invalid path"):
        Rules(project).resolve(str(project / rel), for_write=True)


def test_longer_loops_and_self_loops_are_rejected(project):
    import os

    make_loop(project, ("p", "q", "r"))
    try:
        os.symlink(project / "me", project / "me")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    for rel in ("p/x", "q", "r/y/z", "me", "me/x"):
        with pytest.raises(ValueError, match="Invalid path"):
            Rules(project).resolve(rel)


def test_loops_are_caught_even_when_resolve_ignores_them(project, monkeypatch):
    """Python 3.13 changed Path.resolve() to return a loop unresolved instead of raising; this
    emulates that on older versions so the check is exercised everywhere."""
    import os
    from pathlib import Path

    make_loop(project)
    monkeypatch.setattr(
        Path, "resolve", lambda self, strict=False: type(self)(os.path.realpath(self, strict=strict))
    )
    # resolve() itself must not raise (that is the point). Which link of the loop it stops at
    # differs between systems ("a" on Linux, "b" on Windows), so the name is not checked.
    assert (project / "a").resolve().name in {"a", "b"}
    with pytest.raises(ValueError, match="Invalid path"):
        Rules(project).resolve("a/x.py")


def test_symlinks_to_the_outside_are_rejected_even_when_dangling(tmp_path, make):
    import os

    root, outside = tmp_path / "proj", tmp_path / "outside"
    make(root, {"ok.py": "x"})
    make(outside, {"secret.txt": "s"})
    try:
        os.symlink(outside, root / "dir_link")
        os.symlink(outside / "secret.txt", root / "file_link")
        os.symlink(outside / "not_yet_created.txt", root / "dangling_link")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    for rel in ("dir_link", "dir_link/secret.txt", "file_link", "dangling_link"):
        with pytest.raises(ValueError, match=OUTSIDE):
            Rules(root).resolve(rel, for_write=True)


def test_new_files_in_new_folders_and_dangling_links_inside_are_fine(project):
    import os

    rules = Rules(project)
    assert rules.resolve("new_dir/deeper/new.py") == (project / "new_dir" / "deeper" / "new.py").resolve()
    try:
        os.symlink(project / "later.py", project / "pending")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    assert rules.resolve("pending") == (project / "later.py").resolve()


def test_a_path_through_a_loop_is_rejected_when_stat_says_not_found(project, monkeypatch):
    """What Windows does: stat("loop") fails with a loop error, but stat("loop/x.py") reports
    FileNotFoundError. Looking only at the final path would call that "a new file" and accept it.
    Reproduced here on any system by making stat behave like that."""
    import os

    make_loop(project)
    link = str(project / "a")
    real_stat = os.stat

    def windows_like(path, *args, **kwargs):
        text = os.fspath(path)
        if text.startswith(link + os.sep):
            raise FileNotFoundError(2, "The system cannot find the path specified", text)
        return real_stat(path, *args, **kwargs)  # "a" itself still raises the loop error

    rules = Rules(project)
    for rel in ("a/x.py", "a/b/c/d.py"):
        with monkeypatch.context() as m:
            m.setattr(os, "stat", windows_like)
            with pytest.raises(ValueError, match="Invalid path"):
                rules.resolve(rel)
