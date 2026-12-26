import json

import pytest

from approvecode import cli
from approvecode.commands import CommandResult
from tests.fakes import reply, tool_call


def write_call(content="x = 2\n", id="w1"):
    return tool_call("write_file", json.dumps({"path": "a.py", "content": content}), id=id)


@pytest.fixture
def runs(monkeypatch):
    """Script the results of the verification command."""
    results: list = []
    seen: list[str] = []

    def fake_run(command, ctx, *, ask=True):
        seen.append(command)
        assert ask is False  # the verify prompt already asked
        return results.pop(0)

    monkeypatch.setattr(cli, "run_allowed_command", fake_run)
    return results, seen


def test_passing_verification(make_agent, project, approve, answers, runs, capsys):
    results, seen = runs
    results.append(CommandResult(0, "Exit code: 0\n3 passed"))
    answers.queue.append("y")
    agent, client = make_agent(
        [reply("", [write_call()], "tool_calls"), reply("done")], verify_command="pytest -q"
    )
    agent.handle_input("change it")
    assert seen == ["pytest -q"] and len(client.requests) == 2
    assert "Verification passed." in capsys.readouterr().out
    assert "pytest -q" in answers.prompts[0]


def test_failure_is_sent_back_and_always_mode_skips_the_prompt(
    make_agent, project, approve, answers, runs, capsys
):
    results, seen = runs
    results += [CommandResult(1, "Exit code: 1\nFAILED test_a"), CommandResult(0, "Exit code: 0\nok")]
    answers.queue.append("a")  # "always this session"
    agent, client = make_agent(
        [
            reply("", [write_call("x = 2\n")], "tool_calls"),
            reply("first try"),
            reply("", [write_call("x = 3\n", id="w2")], "tool_calls"),
            reply("fixed"),
        ],
        verify_command="pytest -q",
    )
    agent.handle_input("change it")
    out = capsys.readouterr().out
    assert len(seen) == 2 and len(answers.prompts) == 1 and agent.verify_always
    assert "Verification failed (exit code 1)" in out and "Verification passed." in out
    feedback = [m for m in client.requests[2]["messages"] if m["role"] == "user"][-1]["content"]
    assert "failed with exit code 1" in feedback and "FAILED test_a" in feedback
    assert (project / "a.py").read_text() == "x = 3\n"


def test_gives_up_after_max_attempts(make_agent, project, approve, answers, runs, capsys):
    results, seen = runs
    results += [CommandResult(1, "Exit code: 1\nbad")] * 3
    answers.queue.append("a")
    replies = [reply("", [write_call("x = 1\n")], "tool_calls"), reply("try 1")]
    replies += [reply("", [write_call(f"x = {i}\n", id=f"w{i}")], "tool_calls") for i in (2,)] + [
        reply("try 2")
    ]
    agent, _ = make_agent(replies, verify_command="pytest", max_fix_attempts=1)
    agent.handle_input("go")
    assert len(seen) == 2 and "still failing after 1 fix attempts" in capsys.readouterr().out


def test_skip_does_not_nag_until_new_changes(make_agent, project, approve, answers, runs):
    results, seen = runs
    answers.queue += ["n"]
    agent, _ = make_agent(
        [reply("", [write_call()], "tool_calls"), reply("done"), reply("just talking")],
        verify_command="pytest",
    )
    agent.handle_input("change")
    agent.handle_input("hello")
    assert seen == [] and len(answers.prompts) == 1  # asked once, not again for the same change


def test_no_changes_means_no_verification(make_agent, answers, runs):
    agent, _ = make_agent([reply("nothing to do")], verify_command="pytest")
    agent.handle_input("hi")
    assert answers.prompts == [] and runs[1] == []


def test_read_only_and_missing_command_skip_verification(make_agent, answers, runs):
    agent, _ = make_agent([reply("ok")], read_only=True, verify_command="pytest")
    agent.verify_loop()
    agent2, _ = make_agent([reply("ok")])
    agent2.ctx.editor.change_count = 5
    agent2.verify_loop()
    assert answers.prompts == []


@pytest.mark.parametrize(
    ("outcome", "text"),
    [(CommandResult(None, "Command timed out"), "could not run"), ("Rejected: not allowed", "could not run")],
)
def test_unrunnable_verification_stops(make_agent, project, approve, answers, runs, capsys, outcome, text):
    runs[0].append(outcome)
    answers.queue.append("y")
    agent, client = make_agent(
        [reply("", [write_call()], "tool_calls"), reply("done")], verify_command="pytest"
    )
    agent.handle_input("go")
    assert text in capsys.readouterr().out.lower() and len(client.requests) == 2


def test_failed_fix_turn_stops_the_loop(make_agent, project, approve, answers, runs):
    runs[0].append(CommandResult(1, "Exit code: 1\nbad"))
    answers.queue.append("y")
    agent, _ = make_agent(
        [reply("", [write_call()], "tool_calls"), reply("done"), RuntimeError("api down")],
        verify_command="pytest",
    )
    agent.handle_input("go")
    assert len(runs[0]) == 0  # no second verification after the failed turn


def test_secrets_in_failure_output_are_masked(make_agent, project, approve, answers, runs):
    token = "ghp_" + "a1B2" * 9
    runs[0].extend([CommandResult(1, f"Exit code: 1\ntoken {token}"), CommandResult(0, "Exit code: 0")])
    answers.queue.append("a")
    agent, client = make_agent(
        [
            reply("", [write_call()], "tool_calls"),
            reply("one"),
            reply("", [write_call("x = 5\n", id="w9")], "tool_calls"),
            reply("two"),
        ],
        verify_command="pytest",
    )
    agent.handle_input("go")
    sent = json.dumps(client.requests[2]["messages"])
    assert token not in sent and "REDACTED" in sent


def test_real_command_path_is_used_for_verification(
    make_agent, project, approve, answers, monkeypatch, capsys
):
    """End to end through run_allowed_command (not mocked): allowlist, approval skipped, result parsed."""
    from types import SimpleNamespace

    from approvecode import commands

    monkeypatch.setattr(commands.shutil, "which", lambda n: n)
    monkeypatch.setattr(
        commands.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="1 passed", stderr=""),
    )
    answers.queue.append("y")
    agent, _ = make_agent(
        [reply("", [write_call()], "tool_calls"), reply("done")], verify_command="pytest -q"
    )
    agent.handle_input("go")
    out = capsys.readouterr().out
    assert "1 passed" in out and "Verification passed." in out
