import json

import pytest

from approvecode import cli, ui
from approvecode.tools import ToolContext, execute_tool, tool_specs
from tests.fakes import FakeClient, reply, tool_call

WRITE = {"edit_file", "write_file", "run_tests"}


def names(specs):
    return {s["function"]["name"] for s in specs}


def test_specs_hide_write_tools_in_read_only_mode():
    assert WRITE <= names(tool_specs())
    read_only = names(tool_specs(read_only=True))
    assert (
        not (WRITE & read_only)
        and {"read_file", "search_code", "repo_map", "list_project_files"} <= read_only
    )


@pytest.mark.parametrize("name", sorted(WRITE))
def test_write_tools_are_refused_even_if_the_model_calls_them(project, no_prompt, name):
    ctx = ToolContext.create(project, read_only=True)
    out = execute_tool(
        name, {"path": "a.py", "content": "x", "old_str": "a", "new_str": "b", "command": "pytest"}, ctx
    )
    assert out.startswith("Not available") and not (project / "a.py").exists()


def test_read_only_agent_never_offers_write_tools_and_explains_in_the_prompt(make_agent, project, make):
    make(project, {"a.py": "x = 1\n"})
    forced = tool_call("write_file", json.dumps({"path": "a.py", "content": "hacked"}))
    agent, client = make_agent(
        [reply("", [forced], "tool_calls"), reply("I cannot edit; here is a diff.")], read_only=True
    )
    agent.handle_input("change x")
    request = client.requests[0]
    assert not (WRITE & names(request["tools"])) and "READ-ONLY MODE" in request["messages"][0]["content"]
    tool_result = [m["content"] for m in client.requests[1]["messages"] if m["role"] == "tool"][0]
    assert tool_result.startswith("Not available") and (project / "a.py").read_text() == "x = 1\n"


def test_normal_mode_prompt_has_no_read_only_text(make_agent):
    agent, _ = make_agent([])
    assert "READ-ONLY" not in agent.messages[0]["content"]


def test_slash_commands_are_blocked(make_agent, project, capsys):
    agent, _ = make_agent([], read_only=True)
    for command in ("/undo", "/commit msg", "/branch x"):
        agent.handle_slash(command)
    assert capsys.readouterr().out.count("Not available in read-only mode.") == 3


def test_cli_flag(project, monkeypatch, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    monkeypatch.setattr(cli, "create_client", lambda key: FakeClient([]))
    monkeypatch.setattr(ui, "read_line", lambda p, h=None: "/exit")
    assert cli.main([str(project), "--no-transcript", "--read-only"]) == 0
    assert "READ-ONLY mode" in capsys.readouterr().out
    assert cli.main([str(project), "--read-only", "--verify", "pytest"]) == 1
    assert "cannot be combined" in capsys.readouterr().out


def test_verify_flag_is_validated(project, monkeypatch, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    assert cli.main([str(project), "--verify", "rm -rf /"]) == 1
    assert "verify command is not allowed" in capsys.readouterr().out
    monkeypatch.setattr(cli, "create_client", lambda key: FakeClient([]))
    monkeypatch.setattr(ui, "read_line", lambda p, h=None: "/exit")
    assert cli.main([str(project), "--no-transcript", "--verify", "pytest -q"]) == 0
    assert "I will offer to run: pytest -q" in capsys.readouterr().out


def test_verify_command_from_project_config(project, make, monkeypatch, capsys):
    make(project, {".approvecode.toml": '[agent]\nverify_command = "npm test"\n'})
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    monkeypatch.setattr(cli, "create_client", lambda key: FakeClient([]))
    monkeypatch.setattr(ui, "read_line", lambda p, h=None: "/exit")
    assert cli.main([str(project), "--no-transcript"]) == 0
    assert "npm test" in capsys.readouterr().out
