import openai
import pytest

from approvecode import llm
from approvecode.llm import complete, create_client, describe_error
from tests.fakes import FakeClient, reply, tool_call


def test_streaming_assembles_text_and_split_tool_calls():
    client = FakeClient([reply("hello world", [tool_call("read_file", '{"path": "a.py"}')], "tool_calls")])
    seen = []
    result = complete(client, model="m", messages=[], tools=[], stream=True, on_text=seen.append)
    assert "".join(seen) == "hello world" and result.content == "hello world"
    assert [(c.id, c.name, c.arguments) for c in result.tool_calls] == [
        ("call1", "read_file", '{"path": "a.py"}')
    ]
    assert result.finish_reason == "tool_calls" and client.requests[0]["stream"] is True


def test_non_streaming_path():
    client = FakeClient([reply("done", [tool_call("list_project_files", "")])])
    seen = []
    result = complete(client, model="m", messages=[], tools=[], stream=False, on_text=seen.append)
    assert seen == ["done"] and result.tool_calls[0].arguments == "{}"
    assert "stream" not in client.requests[0]


def test_missing_ids_get_generated():
    client = FakeClient([reply("", [tool_call("a", "{}", id="")])])
    assert complete(client, model="m", messages=[], tools=[]).tool_calls[0].id == "call_0"


def test_create_client_sets_retries_and_timeout():
    client = create_client("k")
    assert client.max_retries == llm.API_MAX_RETRIES and client.timeout == llm.API_TIMEOUT_SECONDS


def _make(cls, status=None):
    """Build an exception without touching the HTTP library (its types differ between versions)."""
    exc = cls.__new__(cls)
    Exception.__init__(exc, "boom")
    if status is not None:
        exc.status_code = status
    return exc


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_make(openai.AuthenticationError, 401), "NVIDIA_API_KEY"),
        (_make(openai.PermissionDeniedError, 403), "Access denied"),
        (_make(openai.NotFoundError, 404), "Model or endpoint"),
        (_make(openai.RateLimitError, 429), "Rate limit"),
        (_make(openai.BadRequestError, 400), "rejected"),
        (_make(openai.InternalServerError, 500), "API error 500"),
        (_make(openai.APITimeoutError), "timed out"),
        (_make(openai.APIConnectionError), "internet"),
        (RuntimeError("weird"), "RuntimeError: weird"),
    ],
)
def test_describe_error(exc, expected):
    assert expected in describe_error(exc)


class RemoteProtocolError(Exception):
    pass


def _dropping_client(failures):
    client = FakeClient([reply("ok")] * (failures + 1))
    real = client.chat.completions.create
    left = [failures]

    def create(**kwargs):
        stream = real(**kwargs)
        if left[0]:
            left[0] -= 1

            def broken():
                raise RemoteProtocolError("incomplete chunked read")
                yield

            return broken()
        return stream

    client.chat.completions.create = create
    return client


def test_dropped_stream_is_retried(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    attempts = []
    result = complete(_dropping_client(2), model="m", messages=[], tools=[], on_retry=attempts.append)
    assert result.content == "ok" and attempts == [1, 2]


def test_dropped_stream_gives_up(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    with pytest.raises(RemoteProtocolError) as info:
        complete(_dropping_client(llm.STREAM_MAX_RETRIES + 1), model="m", messages=[], tools=[])
    assert "--no-stream" in describe_error(info.value)
