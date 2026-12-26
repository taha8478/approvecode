import os
from pathlib import Path

import pytest
from hypothesis import settings

from approvecode import i18n, rtl, ui
from approvecode.tools import ToolContext

# Property-based tests: a quick profile locally, a thorough one in CI (HYPOTHESIS_PROFILE=ci).
settings.register_profile("default", max_examples=100, deadline=None)
settings.register_profile("ci", max_examples=400, deadline=None)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "default"))


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch):
    """Keep transcripts / input history out of the real home folder."""
    home = tmp_path_factory.mktemp("agent-home")
    monkeypatch.setattr("approvecode.transcript.AGENT_HOME", home)
    monkeypatch.setattr("approvecode.session.AGENT_HOME", home)
    monkeypatch.setattr("approvecode.cli.AGENT_HOME", home)
    monkeypatch.setattr("approvecode.cli.HISTORY_FILE", home / "input_history")
    return home


@pytest.fixture(autouse=True)
def reset_globals(monkeypatch):
    """Language, RTL mode and the stream-usage probe are process-wide; keep tests independent."""
    i18n.set_language("en")
    rtl.disable()
    monkeypatch.setattr("approvecode.llm._stream_usage_supported", True)
    monkeypatch.setattr("approvecode.session._last_ns", 0)  # process-wide "never goes backwards" clock
    monkeypatch.setenv("NVIDIA_MODEL", "test/model")  # there is no built-in default model
    yield
    i18n.set_language("en")
    rtl.disable()


@pytest.fixture
def project(tmp_path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    return root


@pytest.fixture
def make():
    def _make(root: Path, files: dict[str, str]) -> None:
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    return _make


@pytest.fixture
def ctx(project) -> ToolContext:
    return ToolContext.create(project)


@pytest.fixture
def approve(monkeypatch):
    monkeypatch.setattr(ui, "confirm", lambda _prompt: True)


@pytest.fixture
def deny(monkeypatch):
    monkeypatch.setattr(ui, "confirm", lambda _prompt: False)


@pytest.fixture
def no_prompt(monkeypatch):
    def fail(_prompt):
        raise AssertionError("must not prompt")

    monkeypatch.setattr(ui, "confirm", fail)


@pytest.fixture
def make_agent(project):
    """Build an Agent wired to a scripted model (no CLI loop)."""
    from approvecode.cli import Agent
    from approvecode.transcript import Transcript
    from tests.fakes import FakeClient

    def _make(replies, *, read_only=False, **kwargs):
        ctx = ToolContext.create(project, read_only=read_only)
        client = FakeClient(replies)
        agent = Agent(client=client, model="m", ctx=ctx, transcript=Transcript(None), **kwargs)
        return agent, client

    return _make


@pytest.fixture
def answers(monkeypatch):
    """Script ui.ask(): returns the queued answers in order and records the prompts."""
    queue: list[str] = []
    prompts: list[str] = []

    def fake_ask(prompt):
        prompts.append(prompt)
        return queue.pop(0) if queue else ""

    monkeypatch.setattr(ui, "ask", fake_ask)
    fake_ask.queue = queue  # type: ignore[attr-defined]
    fake_ask.prompts = prompts  # type: ignore[attr-defined]
    return fake_ask
