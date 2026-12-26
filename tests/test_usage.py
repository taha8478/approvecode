import openai
import pytest

from approvecode import llm
from approvecode.context import estimate_tokens, fit_context
from approvecode.llm import complete
from approvecode.usage import Usage, UsageTracker
from tests.fakes import FakeClient, reply


def test_tracker_accumulates_and_calibrates():
    t = UsageTracker()
    t.begin_turn()
    assert not t.turn_has_usage
    t.record(None, 100)  # providers that report nothing are fine
    assert t.last_prompt is None and t.calibration == 1.0
    t.record(Usage(300, 20), 100)
    t.record(Usage(500, 30), 250)
    assert (t.total_prompt, t.total_completion, t.turn_prompt, t.last_prompt) == (800, 50, 800, 500)
    assert t.calibration == pytest.approx(2.0) and t.turn_has_usage
    t.begin_turn()
    assert t.turn_prompt == 0 and t.total_prompt == 800


def test_calibration_is_clamped_and_ignores_empty_estimates():
    t = UsageTracker()
    t.record(Usage(10_000, 1), 100)
    assert t.calibration == 4.0
    t.record(Usage(1, 1), 1000)
    assert t.calibration == 0.5
    t.record(Usage(500, 1), 0)  # no estimate -> keep the previous calibration
    assert t.calibration == 0.5


def test_usage_is_read_from_streaming_and_plain_responses():
    streamed = complete(
        FakeClient([reply("hi", usage=(120, 7))]), model="m", messages=[], tools=[], stream=True
    )
    assert streamed.usage == Usage(120, 7)
    plain = complete(FakeClient([reply("hi", usage=(55, 3))]), model="m", messages=[], tools=[], stream=False)
    assert plain.usage == Usage(55, 3)
    assert complete(FakeClient([reply("hi")]), model="m", messages=[], tools=[]).usage is None


class StrictClient(FakeClient):
    """Rejects stream_options like a server that does not support it."""

    def __init__(self, replies, message="Unsupported parameter: stream_options"):
        super().__init__(replies)
        self.message = message

    def _create(self, **kwargs):
        if "stream_options" in kwargs:
            exc = openai.BadRequestError.__new__(openai.BadRequestError)
            Exception.__init__(exc, self.message)
            self.requests.append(kwargs)
            raise exc
        return super()._create(**kwargs)


def test_servers_without_stream_options_still_work_and_are_remembered():
    client = StrictClient([reply("one"), reply("two")])
    client.chat.completions.create = client._create
    assert complete(client, model="m", messages=[], tools=[]).content == "one"
    assert llm._stream_usage_supported is False
    assert complete(client, model="m", messages=[], tools=[]).content == "two"
    assert sum("stream_options" in r for r in client.requests) == 1  # asked only once


def test_other_bad_requests_are_not_swallowed():
    client = StrictClient([reply("x")], message="messages: too long")
    client.chat.completions.create = client._create
    with pytest.raises(openai.BadRequestError):
        complete(client, model="m", messages=[], tools=[])
    assert llm._stream_usage_supported is True


def test_fit_context_uses_the_calibration():
    msgs = [{"role": "system", "content": "s"}]
    for _ in range(6):
        msgs += [{"role": "user", "content": "q" * 400}, {"role": "assistant", "content": "a" * 400}]
    budget = estimate_tokens(msgs) + 10
    unchanged = list(msgs)
    fit_context(msgs, max_tokens=budget, calibration=1.0)
    assert msgs == unchanged
    fit_context(msgs, max_tokens=budget, calibration=3.0)  # the real tokenizer is 3x bigger
    assert len(msgs) < len(unchanged) and msgs[0]["role"] == "system"


def test_agent_reports_tokens_each_turn(make_agent, capsys):
    agent, _ = make_agent([reply("a", usage=(1000, 50)), reply("b", usage=(1200, 40))])
    agent.handle_input("one")
    assert "tokens: 1,000 in / 50 out | session: 1,000 in / 50 out" in capsys.readouterr().out
    agent.handle_input("two")
    assert "tokens: 1,200 in / 40 out | session: 2,200 in / 90 out" in capsys.readouterr().out


def test_no_token_line_when_the_api_reports_nothing(make_agent, capsys):
    agent, _ = make_agent([reply("a")])
    agent.handle_input("one")
    assert "tokens:" not in capsys.readouterr().out


def test_context_command_shows_real_and_calibrated_numbers(make_agent, capsys):
    agent, _ = make_agent([reply("a", usage=(4000, 10))])
    agent.handle_slash("/context")
    out = capsys.readouterr().out
    assert "tokens (estimated)" in out and "Last request" not in out
    agent.handle_input("hello")
    capsys.readouterr()
    agent.handle_slash("/context")
    out = capsys.readouterr().out
    assert "Last request used 4,000 prompt tokens" in out
    assert agent.tracker.calibration > 1  # the tool schemas make real counts larger than our estimate
