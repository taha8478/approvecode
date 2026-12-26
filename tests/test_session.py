import json
from pathlib import Path

import pytest

from approvecode import cli, session, ui
from approvecode.session import find_latest, is_consistent, load_session, new_session_path, save_session
from tests.fakes import FakeClient, reply


def msg(role, content="", **extra):
    return {"role": role, "content": content, **extra}


def assistant_call(id="1"):
    return msg(
        "assistant",
        "",
        tool_calls=[{"id": id, "type": "function", "function": {"name": "f", "arguments": "{}"}}],
    )


GOOD = [
    msg("system", "s"),
    msg("user", "hi"),
    assistant_call(),
    msg("tool", "out", tool_call_id="1"),
    msg("assistant", "done"),
]


def test_save_and_load_roundtrip_without_system_message(project):
    path = new_session_path(project)
    assert save_session(path, project, "m", GOOD)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["project"] == str(project) and data["model"] == "m" and data["version"] == 1
    loaded = load_session(path)
    assert [m["role"] for m in loaded] == ["user", "assistant", "tool", "assistant"]
    assert not list(path.parent.glob("*.tmp"))


def test_secrets_are_masked_when_saving(project):
    token = "ghp_" + "a1B2" * 9
    path = new_session_path(project)
    save_session(path, project, "m", [msg("user", f"my token {token}"), msg("assistant", "ok")])
    text = path.read_text(encoding="utf-8")
    assert token not in text and "REDACTED" in text


def test_find_latest_matches_the_project(project, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    old, new = new_session_path(project), new_session_path(other)
    save_session(old, project, "m", GOOD)
    save_session(new, other, "m", GOOD)
    newest = new_session_path(project)
    save_session(newest, project, "m", GOOD)
    assert find_latest(project) == newest and find_latest(other) == new
    (newest.parent / "zzz.json").write_text("not json")  # corrupt files are skipped
    assert find_latest(project) == newest
    assert find_latest(tmp_path / "unknown") is None


def test_old_sessions_are_pruned(project, monkeypatch):
    monkeypatch.setattr(session, "MAX_SAVED_SESSIONS", 3)
    for _ in range(6):
        save_session(new_session_path(project), project, "m", GOOD)
    assert len(list(session.sessions_dir().glob("*.json"))) == 3


def test_unwritable_location_is_handled(project, tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(session, "AGENT_HOME", blocker)  # a file where a folder is needed
    assert new_session_path(project) is None
    assert find_latest(project) is None
    assert save_session(tmp_path / "nodir" / "s.json", project, "m", GOOD) is False


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        (GOOD, True),
        (GOOD[:3], False),  # tool call without result
        ([msg("tool", "x", tool_call_id="9")], False),  # result without call
        ([assistant_call(), msg("user", "interrupts")], False),
        ([msg("user", "a"), msg("assistant", "b")], True),
    ],
)
def test_is_consistent(messages, expected):
    assert is_consistent(messages) is expected


def test_broken_trailing_turn_is_cut_off(project):
    path = new_session_path(project)
    broken = GOOD + [msg("user", "second"), assistant_call("2")]  # crashed before the tool result
    save_session(path, project, "m", broken)
    loaded = load_session(path)
    assert [m["content"] for m in loaded if m["role"] == "user"] == ["hi"] and is_consistent(loaded)


@pytest.mark.parametrize(
    "content",
    ["not json", "[]", json.dumps({"version": 99, "messages": []}), json.dumps({"version": 1, "messages": "x"}),
     json.dumps({"version": 1, "messages": [{"role": "robot"}]})],
)  # fmt: skip
def test_invalid_session_files_are_rejected(project, content):
    path = new_session_path(project)
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_session(path)
    with pytest.raises(ValueError):
        load_session(path.parent / "missing.json")


# --- CLI integration ----------------------------------------------------------------------------


@pytest.fixture
def run_cli(monkeypatch, project, make):
    make(project, {"a.py": "x = 1\n"})
    monkeypatch.setenv("NVIDIA_API_KEY", "k")

    def run(inputs, replies, *extra):
        client = FakeClient(replies)
        lines = iter(inputs)

        def read_line(prompt, history_file=None):
            try:
                return next(lines)
            except StopIteration:
                raise EOFError from None

        monkeypatch.setattr(cli, "create_client", lambda key: client)
        monkeypatch.setattr(ui, "read_line", read_line)
        return cli.main([str(project), *extra]), client

    return run


def test_turns_are_saved_and_can_be_resumed(run_cli, project, capsys):
    code, _ = run_cli(["first question", "/exit"], [reply("first answer")])
    assert code == 0 and find_latest(project) is not None
    capsys.readouterr()
    code, client = run_cli(["second question", "/exit"], [reply("second answer")], "--resume")
    out = capsys.readouterr().out
    assert code == 0 and "Resumed a previous session (2 messages)." in out
    sent = client.requests[0]["messages"]
    assert [m["content"] for m in sent[1:]] == ["first question", "first answer", "second question"]
    assert len(list(session.sessions_dir().glob("*.json"))) == 1  # the same file keeps being updated
    assert len(load_session(find_latest(project))) == 4


def test_resume_uses_a_fresh_project_listing(run_cli, project, make):
    run_cli(["q", "/exit"], [reply("a")])
    make(project, {"brand_new.py": "y = 2\n"})
    _, client = run_cli(["q2", "/exit"], [reply("b")], "--resume")
    assert "brand_new.py" in client.requests[0]["messages"][0]["content"]


def test_resume_a_specific_file(run_cli, project):
    run_cli(["q", "/exit"], [reply("a")])
    path = find_latest(project)
    _, client = run_cli(["again", "/exit"], [reply("b")], "--resume", str(path))
    assert client.requests[0]["messages"][1]["content"] == "q"


def test_resume_errors(run_cli, project, capsys):
    assert run_cli([], [], "--resume")[0] == 1 and "No saved session" in capsys.readouterr().out
    bad = project.parent / "bad.json"
    bad.write_text("nope")
    assert run_cli([], [], "--resume", str(bad))[0] == 1 and "Could not load" in capsys.readouterr().out


def test_no_transcript_disables_saving_but_resume_still_loads(run_cli, project):
    code, _ = run_cli(["q", "/exit"], [reply("a")], "--no-transcript")
    assert code == 0 and find_latest(project) is None
    run_cli(["q", "/exit"], [reply("a")])
    before = find_latest(project).read_text(encoding="utf-8")
    run_cli(["more", "/exit"], [reply("b")], "--resume", "--no-transcript")
    assert find_latest(project).read_text(encoding="utf-8") == before  # not modified


def test_clear_is_saved_too(run_cli, project):
    run_cli(["q", "/clear", "/exit"], [reply("a")])
    assert load_session(find_latest(project)) == []


@pytest.mark.parametrize(
    "bad_message",
    [
        {"role": "assistant", "content": "", "tool_calls": 1},
        {"role": "assistant", "content": "", "tool_calls": [None]},
        {"role": "assistant", "content": "", "tool_calls": [{"id": 5}]},
        {"role": "tool", "content": "x", "tool_call_id": 7},
        {"role": "user", "content": ["not", "text"]},
        "just a string",
    ],
)
def test_malformed_messages_are_refused_not_crashed_on(project, bad_message):
    """Found by fuzzing: a hand-edited or corrupt session used to raise AttributeError on --resume."""
    path = new_session_path(project)
    path.write_text(json.dumps({"version": 1, "messages": [bad_message]}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid messages"):
        load_session(path)


# --- ordering: "latest" must not depend on file times or listing order --------------------------------


def stamp_all_files_the_same(folder):
    import os
    import time

    same = time.time_ns()
    for f in folder.glob("*.json"):
        os.utime(f, ns=(same, same))  # what a coarse Windows file time looks like


def freeze_the_clock(monkeypatch):
    """A clock that has not moved: datetime.now() and time.time_ns() return the same value."""
    from datetime import datetime as real_datetime

    frozen = real_datetime(2026, 12, 15, 12, 0, 0, 123456)

    class Frozen(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(session, "datetime", Frozen)
    monkeypatch.setattr(session.time, "time_ns", lambda: 1_800_000_000_000_000_000)


def test_sessions_created_in_the_same_clock_tick_get_different_files(project, monkeypatch):
    """Equal names used to make two sessions of one project overwrite each other."""
    freeze_the_clock(monkeypatch)
    paths = [new_session_path(project) for _ in range(50)]
    assert len(set(paths)) == 50 and all(p.parent == session.sessions_dir() for p in paths)


def test_saved_time_never_repeats_or_goes_back(monkeypatch):
    freeze_the_clock(monkeypatch)
    values = [session._next_ns() for _ in range(5)]
    assert values == sorted(set(values)) and len(values) == 5
    monkeypatch.setattr(session.time, "time_ns", lambda: 5)  # the clock jumps backwards
    assert session._next_ns() > values[-1]


def test_the_newest_session_wins_when_file_times_are_identical(project, tmp_path, monkeypatch):
    """The reported failure: three saves, equal mtimes, find_latest returned an older one."""
    other = tmp_path / "other"
    other.mkdir()
    freeze_the_clock(monkeypatch)
    first, second, third = (new_session_path(project) for _ in range(3))
    theirs = new_session_path(other)
    for path, root in ((first, project), (theirs, other), (second, project), (third, project)):
        assert save_session(path, root, "m", GOOD)
    stamp_all_files_the_same(session.sessions_dir())
    assert find_latest(project) == third
    assert find_latest(other) == theirs


def test_resaving_an_old_session_makes_it_the_latest(project, monkeypatch):
    freeze_the_clock(monkeypatch)
    old, newer = new_session_path(project), new_session_path(project)
    save_session(old, project, "m", GOOD)
    save_session(newer, project, "m", GOOD)
    assert find_latest(project) == newer
    save_session(old, project, "m", GOOD)  # resumed and continued
    stamp_all_files_the_same(session.sessions_dir())
    assert find_latest(project) == old


def test_sessions_without_the_new_field_fall_back_to_file_times(project):
    import os

    folder = session.sessions_dir()
    folder.mkdir(parents=True, exist_ok=True)
    older, newer = folder / "old.json", folder / "new.json"
    for path in (older, newer):  # written by an earlier version: no "saved_ns"
        path.write_text(json.dumps({"version": 1, "project": str(project), "messages": []}), encoding="utf-8")
    os.utime(older, ns=(1_000_000_000, 1_000_000_000))
    os.utime(newer, ns=(2_000_000_000, 2_000_000_000))
    assert find_latest(project) == newer
    both_same = 3_000_000_000
    os.utime(older, ns=(both_same, both_same))
    os.utime(newer, ns=(both_same, both_same))
    assert find_latest(project) == older  # a tie ends in the same, name-based answer every time
    assert find_latest(project) == find_latest(project)


def test_new_and_old_style_sessions_are_compared_on_one_scale(project):
    import os
    import time

    folder = session.sessions_dir()
    folder.mkdir(parents=True, exist_ok=True)
    legacy = folder / "legacy.json"
    legacy.write_text(json.dumps({"version": 1, "project": str(project), "messages": []}), encoding="utf-8")
    os.utime(legacy, ns=(1_000_000_000, 1_000_000_000))  # the year 1970
    modern = new_session_path(project)
    save_session(modern, project, "m", GOOD)
    assert find_latest(project) == modern
    future = time.time_ns() + 10**12
    os.utime(legacy, ns=(future, future))  # a legacy file touched later still counts as newer
    assert find_latest(project) == legacy


def test_a_bogus_saved_time_is_ignored(project):
    import os

    path = new_session_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "project": str(project), "saved_ns": True, "messages": []}),
        encoding="utf-8",
    )
    assert find_latest(project) == path
    path.write_text(
        json.dumps({"version": 1, "project": str(project), "saved_ns": "soon", "messages": []}),
        encoding="utf-8",
    )
    os.utime(path, ns=(5, 5))
    assert find_latest(project) == path


# --- which project a session belongs to --------------------------------------------------------------


def test_sessions_of_other_projects_are_never_returned(tmp_path):
    a, b = tmp_path / "one" / "app", tmp_path / "two" / "app"  # same folder NAME, different places
    a.mkdir(parents=True), b.mkdir(parents=True)
    path_a, path_b = new_session_path(a), new_session_path(b)
    save_session(path_a, a, "m", GOOD)
    save_session(path_b, b, "m", GOOD)
    assert find_latest(a) == path_a and find_latest(b) == path_b
    (tmp_path / "three").mkdir()
    assert find_latest(tmp_path / "three") is None
    assert find_latest(a.parent) is None  # a parent or child folder is not the same project
    assert find_latest(a / "sub") is None


def test_project_identity_ignores_case_and_slash_style_on_windows():
    """Uses ntpath explicitly. (Patching os.path.normpath with a function that calls ntpath.normpath
    recursed forever on Windows, where os.path IS ntpath, and crashed the whole test run.)"""
    import ntpath
    import posixpath

    def key(path):
        return session._project_key(path, ntpath)

    assert key("G:/Taha8478/Agent/") == key("g:\\taha8478\\agent")
    assert key("G:\\taha8478\\agent\\sub\\..") == key("g:/taha8478/agent")
    assert key("G:\\taha8478\\agent") != key("G:\\taha8478\\agent2")
    assert key("G:\\taha8478\\agent") != key("H:\\taha8478\\agent")
    # POSIX folders really are case-sensitive
    assert session._project_key("/home/Taha/App", posixpath) != session._project_key(
        "/home/taha/app", posixpath
    )
    assert session._project_key("/home/taha/app/", posixpath) == session._project_key(
        "/home/taha/./app", posixpath
    )


def test_a_saved_project_is_found_through_a_differently_written_path(project):
    import os

    path = new_session_path(project)
    save_session(path, project, "m", GOOD)
    assert find_latest(project) == path
    assert find_latest(Path(str(project) + os.sep)) == path  # trailing separator
    assert find_latest(project / "sub" / "..") == path  # not normalised by the caller


def test_pruning_never_deletes_the_session_that_was_just_saved(project, monkeypatch):
    freeze_the_clock(monkeypatch)
    paths = sorted(new_session_path(project) for _ in range(6))  # [0] sorts first, so it ranks last
    for p in paths:
        save_session(p, project, "m", GOOD)
    stamp_all_files_the_same(session.sessions_dir())  # equal file times: only the name can rank them
    monkeypatch.setattr(session, "MAX_SAVED_SESSIONS", 3)
    session._prune(keep=paths[0])
    remaining = {p.name for p in session.sessions_dir().glob("*.json")}
    assert len(remaining) == 3
    assert paths[0].name in remaining  # the one just saved survives although it ranks last
    assert {p.name for p in paths[-2:]} <= remaining  # and the newest others are kept


def test_pruning_keeps_the_limit_and_ignores_files_that_vanish(project, monkeypatch):
    monkeypatch.setattr(session, "MAX_SAVED_SESSIONS", 2)
    paths = [new_session_path(project) for _ in range(4)]
    for p in paths:
        save_session(p, project, "m", GOOD)
    assert len(list(session.sessions_dir().glob("*.json"))) == 2
    assert paths[-1].exists()
