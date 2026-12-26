import json

import pytest

from approvecode import ui
from approvecode.editing import PENDING_PREFIX, resolve_pending
from tests.fakes import reply, tool_call


@pytest.fixture
def counting_confirm(monkeypatch):
    prompts: list[str] = []
    monkeypatch.setattr(ui, "confirm", lambda p: prompts.append(p) or True)
    return prompts


def edit(path, old, new, id="e1"):
    return tool_call("edit_file", json.dumps({"path": path, "old_str": old, "new_str": new}), id=id)


def test_batch_shows_everything_then_asks_once(ctx, project, counting_confirm, capsys):
    (project / "a.py").write_text("a = 1\n")
    (project / "b.py").write_text("b = 1\n")
    ed = ctx.editor
    ed.start_batch()
    r1 = ed.edit("a.py", "a = 1", "a = 2")
    r2 = ed.edit("b.py", "b = 1", "b = 2")
    assert r1 == f"{PENDING_PREFIX}0" and r2 == f"{PENDING_PREFIX}1"
    assert (project / "a.py").read_text() == "a = 1\n"  # nothing written yet
    assert counting_confirm == []
    outcomes = ed.finish_batch()
    assert len(counting_confirm) == 1 and "2 changes to 2 file(s)" in counting_confirm[0]
    assert all(o.startswith("File updated") for o in outcomes)
    assert (project / "a.py").read_text() == "a = 2\n" and (project / "b.py").read_text() == "b = 2\n"
    assert ed.change_count == 2 and ed.touched == {"a.py", "b.py"} and len(ed.undo_stack) == 2
    assert capsys.readouterr().out.count("PROPOSED FILE CHANGE") == 2
    assert resolve_pending(r2, outcomes) == outcomes[1] and resolve_pending("plain", outcomes) == "plain"


def test_later_edits_in_a_batch_see_earlier_ones(ctx, project, counting_confirm):
    (project / "a.py").write_text("x = 1\n")
    ed = ctx.editor
    ed.start_batch()
    ed.edit("a.py", "x = 1", "x = 2")
    ed.edit("a.py", "x = 2", "x = 3")  # only exists after the first queued edit
    ed.write("new.py", "n = 1\n")
    ed.edit("new.py", "n = 1", "n = 2")  # file that only exists in the batch
    ed.finish_batch()
    assert (project / "a.py").read_text() == "x = 3\n" and (project / "new.py").read_text() == "n = 2\n"
    # two undo steps for a.py walk back through both versions
    ed.undo_stack.pop(), ed.undo_stack.pop()
    assert ed.undo().startswith("Restored a.py")


def test_declined_batch_changes_nothing(ctx, project, deny):
    (project / "a.py").write_text("a\n")
    ed = ctx.editor
    ed.start_batch()
    ed.edit("a.py", "a", "b")
    ed.write("n.py", "x\n")
    outcomes = ed.finish_batch()
    assert all("declined" in o for o in outcomes) and len(outcomes) == 2
    assert (project / "a.py").read_text() == "a\n" and not (project / "n.py").exists()
    assert ed.change_count == 0


def test_single_queued_change_uses_the_simple_prompt(ctx, project, counting_confirm):
    (project / "a.py").write_text("a\n")
    ed = ctx.editor
    ed.start_batch()
    ed.edit("a.py", "a", "b")
    assert ed.edit("a.py", "zzz", "y").startswith("Rejected")  # not queued
    ed.finish_batch()
    assert counting_confirm == ["Apply this change? [y/N]: "]


def test_empty_batch_and_cancel(ctx, project, no_prompt):
    ed = ctx.editor
    ed.start_batch()
    assert ed.finish_batch() == []
    (project / "a.py").write_text("a\n")
    ed.start_batch()
    ed.edit("a.py", "a", "b")
    ed.cancel_batch()
    assert ed.finish_batch() == [] and (project / "a.py").read_text() == "a\n"


def test_batch_survives_a_write_error(ctx, project, approve, monkeypatch):
    (project / "a.py").write_text("a\n")
    ed = ctx.editor
    ed.start_batch()
    ed.edit("a.py", "a", "b")
    ed.write("n.py", "x\n")
    monkeypatch.setattr(ed, "_apply", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    assert all("disk full" in o for o in ed.finish_batch())


def test_agent_batches_parallel_edits_into_one_approval(make_agent, project, counting_confirm):
    (project / "a.py").write_text("a = 1\n")
    (project / "b.py").write_text("b = 1\n")
    agent, client = make_agent(
        [
            reply(
                "",
                [edit("a.py", "a = 1", "a = 2", "c1"), edit("b.py", "b = 1", "b = 2", "c2")],
                "tool_calls",
            ),
            reply("done"),
        ]
    )
    assert agent.turn("change both")
    assert len(counting_confirm) == 1
    tool_msgs = [m["content"] for m in client.requests[1]["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 2 and all(m.startswith("File updated") for m in tool_msgs)
    assert (project / "b.py").read_text() == "b = 2\n"


def test_batch_boundaries_with_other_tools(make_agent, project, counting_confirm):
    (project / "a.py").write_text("a = 1\n")
    (project / "b.py").write_text("b = 1\n")
    read = tool_call("read_file", json.dumps({"path": "a.py"}), id="r1")
    calls = [edit("a.py", "a = 1", "a = 2", "c1"), edit("b.py", "b = 1", "b = 2", "c2"), read]
    agent, client = make_agent([reply("", calls, "tool_calls"), reply("ok")])
    agent.turn("go")
    tool_msgs = [m["content"] for m in client.requests[1]["messages"] if m["role"] == "tool"]
    assert "a = 2" in tool_msgs[2]  # the read came after the batch was applied
    assert len(counting_confirm) == 1


def test_interrupt_during_a_batch_discards_the_queue(make_agent, project, counting_confirm, monkeypatch):
    (project / "a.py").write_text("a = 1\n")
    (project / "b.py").write_text("b = 1\n")
    calls = [edit("a.py", "a = 1", "a = 2", "c1"), edit("b.py", "b = 1", "b = 2", "c2")]
    agent, _ = make_agent([reply("", calls, "tool_calls")])
    original = agent._call
    seen = []

    def flaky(call):
        seen.append(call.id)
        if len(seen) == 2:
            raise KeyboardInterrupt
        return original(call)

    monkeypatch.setattr(agent, "_call", flaky)
    assert agent.turn("go") is False
    assert counting_confirm == [] and (project / "a.py").read_text() == "a = 1\n"
    assert len(agent.messages) == 1  # only the system message is left
