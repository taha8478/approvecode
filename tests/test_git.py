import json
import subprocess

import pytest

from approvecode import cli, gitops, ui
from approvecode.gitops import GitError
from tests.fakes import FakeClient, reply, tool_call


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    for key, value in {
        "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_NOSYSTEM": "1",
    }.items():  # fmt: skip
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", subprocess.os.devnull)


@pytest.fixture
def repo(project, make):
    make(project, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    git(project, "init", "-q", "-b", "main")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "initial")
    return project


# --- gitops --------------------------------------------------------------------------------


def test_is_repo_and_branch(repo, tmp_path):
    assert gitops.is_repo(repo) and gitops.current_branch(repo) == "main"
    plain = tmp_path / "plain"
    plain.mkdir()
    assert not gitops.is_repo(plain)


def test_diff_shows_changes_and_untracked_files(repo):
    (repo / "a.py").write_text("a = 2\n")
    (repo / "new.py").write_text("n = 1\n")
    text = gitops.diff(repo)
    assert "-a = 1" in text and "+a = 2" in text and "#   new.py" in text
    assert "a = 2" not in gitops.diff(repo, ["b.py"])


def test_diff_truncates_huge_output(repo, monkeypatch):
    monkeypatch.setattr(gitops, "MAX_DIFF_CHARS", 50)
    (repo / "a.py").write_text("x = 1\n" * 100)
    assert gitops.diff(repo).endswith("# ... diff truncated ...\n")


def test_diff_in_repo_without_commits(project, make):
    make(project, {"a.py": "a = 1\n"})
    git(project, "init", "-q", "-b", "main")
    git(project, "add", "a.py")
    assert "+a = 1" in gitops.diff(project)


def test_changed_files(repo):
    (repo / "a.py").write_text("a = 2\n")
    (repo / "new.py").write_text("n\n")
    assert gitops.changed_files(repo, ["a.py", "b.py", "new.py"]) == ["a.py", "new.py"]
    assert gitops.changed_files(repo, []) == []


def test_create_branch(repo):
    gitops.create_branch(repo, "agent/test")
    assert gitops.current_branch(repo) == "agent/test"
    for bad in ("bad name", "..x", "a..b"):
        with pytest.raises(GitError):
            gitops.create_branch(repo, bad)


def test_commit_only_the_given_files(repo):
    (repo / "a.py").write_text("a = 2\n")
    (repo / "b.py").write_text("b = 2\n")
    git(repo, "add", "b.py")  # staged by someone else: must not be swept into the commit
    summary = gitops.commit(repo, ["a.py"], "Update a")
    assert summary.endswith("Update a")
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["a.py"]
    assert git(repo, "diff", "--cached", "--name-only").split() == ["b.py"]
    with pytest.raises(GitError, match="empty"):
        gitops.commit(repo, ["a.py"], "  ")


def test_git_missing_and_timeout(repo, monkeypatch):
    monkeypatch.setattr(gitops.shutil, "which", lambda n: None)
    with pytest.raises(GitError, match="not found"):
        gitops.current_branch(repo)
    assert not gitops.is_repo(repo)
    monkeypatch.undo()
    monkeypatch.setattr(
        gitops.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("git", 1))
    )
    with pytest.raises(GitError, match="timed out"):
        gitops.current_branch(repo)
    monkeypatch.setattr(gitops.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(GitError, match="boom"):
        gitops.current_branch(repo)


# --- slash commands --------------------------------------------------------------------------


def edit_via_agent(agent, rel="a.py", content="a = 2\n"):
    agent.ctx.editor.write(rel, content)


def test_diff_command(make_agent, repo, approve, capsys):
    agent, _ = make_agent([])
    agent.handle_slash("/diff")
    assert "No uncommitted changes." in capsys.readouterr().out
    (repo / "a.py").write_text("a = 2\n")
    agent.handle_slash("/diff")
    out = capsys.readouterr().out
    assert "GIT DIFF" in out and "+a = 2" in out


def test_git_commands_outside_a_repo(make_agent, project, answers, capsys):
    agent, _ = make_agent([])
    for command in ("/diff", "/commit msg", "/branch x"):
        agent.handle_slash(command)
    assert capsys.readouterr().out.count("not a git repository") == 3


def test_commit_with_explicit_message(make_agent, repo, approve, answers, capsys):
    agent, client = make_agent([])
    edit_via_agent(agent)
    (repo / "b.py").write_text("b = 99\n")  # changed by the user, not by the agent
    answers.queue.append("y")
    agent.handle_slash("/commit Change a to 2")
    assert "Committed:" in capsys.readouterr().out and client.requests == []  # no model call needed
    assert git(repo, "show", "--name-only", "--format=%s", "HEAD").split("\n")[0] == "Change a to 2"
    assert "b.py" in git(repo, "status", "--porcelain")  # user's own change stays uncommitted
    assert ".agent_backups" not in git(repo, "status", "--porcelain")


def test_commit_message_is_drafted_by_the_model(make_agent, repo, approve, answers):
    agent, client = make_agent([reply("```\nFix the value of a\n\nIt was wrong.\n```", usage=(10, 5))])
    edit_via_agent(agent)
    answers.queue.append("y")
    agent.handle_slash("/commit")
    assert git(repo, "log", "-1", "--format=%B").strip() == "Fix the value of a\n\nIt was wrong."
    assert "stream" not in client.requests[0] and "tools" not in client.requests[0]
    assert "a = 2" in client.requests[0]["messages"][1]["content"]
    assert agent.tracker.total_prompt == 10


def test_commit_draft_failure_asks_for_a_message(make_agent, repo, approve, answers):
    agent, _ = make_agent([RuntimeError("api down")])
    edit_via_agent(agent)
    answers.queue += ["typed message", "y"]  # message prompt, then the confirmation
    agent.handle_slash("/commit")
    assert "api down" in answers.prompts[0]
    assert git(repo, "log", "-1", "--format=%s").strip() == "typed message"


def test_commit_custom_message_and_cancel(make_agent, repo, approve, answers, capsys):
    agent, _ = make_agent([])
    edit_via_agent(agent)
    answers.queue += ["A better message", "n"]
    agent.handle_slash("/commit first idea")
    assert "A better message" in answers.prompts[1] and "Commit cancelled." in capsys.readouterr().out
    assert git(repo, "log", "-1", "--format=%s").strip() == "initial"


def test_commit_without_changes_and_empty_draft(make_agent, repo, approve, answers, capsys):
    agent, _ = make_agent([])
    agent.handle_slash("/commit msg")
    assert "Nothing to commit" in capsys.readouterr().out
    edit_via_agent(agent)
    answers.queue.append("")  # draft fails (empty reply) and the user types nothing
    agent2, _ = make_agent([reply("   ")])
    agent2.ctx.editor.touched.add("a.py")
    agent2.handle_slash("/commit")
    assert "Commit cancelled." in capsys.readouterr().out


def test_commit_reports_git_errors(make_agent, repo, approve, answers, capsys, monkeypatch):
    agent, _ = make_agent([])
    edit_via_agent(agent)
    answers.queue.append("y")
    monkeypatch.setattr(gitops, "commit", lambda *a: (_ for _ in ()).throw(GitError("hook rejected")))
    agent.handle_slash("/commit msg")
    assert "hook rejected" in capsys.readouterr().out


def test_branch_command(make_agent, repo, approve, capsys):
    agent, _ = make_agent([])
    agent.handle_slash("/branch feature/x")
    assert gitops.current_branch(repo) == "feature/x" and "Switched to new branch" in capsys.readouterr().out
    agent.handle_slash("/branch")  # default agent/<timestamp>
    assert gitops.current_branch(repo).startswith("agent/")
    agent.handle_slash("/branch bad name")
    assert "Git error" in capsys.readouterr().out


def test_branch_can_be_declined(make_agent, repo, deny, capsys):
    agent, _ = make_agent([])
    agent.handle_slash("/branch feature/y")
    assert gitops.current_branch(repo) == "main" and "Cancelled." in capsys.readouterr().out


def test_git_flag_creates_branch_at_startup(repo, monkeypatch, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    monkeypatch.setattr(cli, "create_client", lambda key: FakeClient([]))
    monkeypatch.setattr(ui, "read_line", lambda p, h=None: "/exit")
    assert cli.main([str(repo), "--no-transcript", "--git-branch", "work/one"]) == 0
    out = capsys.readouterr().out
    assert gitops.current_branch(repo) == "work/one" and "Git branch: work/one" in out
    assert cli.main([str(repo), "--no-transcript", "--git-branch"]) == 0
    assert gitops.current_branch(repo).startswith("agent/")
    assert cli.main([str(repo), "--no-transcript", "--git-branch", "bad name"]) == 1


def test_git_flag_outside_a_repo_fails(project, monkeypatch, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    assert cli.main([str(project), "--git-branch"]) == 1
    assert "not a git repository" in capsys.readouterr().out


def test_agent_edit_then_commit_end_to_end(make_agent, repo, approve, answers):
    edit = tool_call("edit_file", json.dumps({"path": "a.py", "old_str": "a = 1", "new_str": "a = 5"}))
    agent, _ = make_agent([reply("", [edit], "tool_calls"), reply("edited")])
    agent.handle_input("set a to 5")
    answers.queue.append("y")
    agent.handle_slash("/commit Set a to 5")
    assert git(repo, "show", "HEAD:a.py") == "a = 5\n"
