"""Talking to the model: streaming, tool-call assembly and readable errors."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import openai
from openai import OpenAI

from .config import API_MAX_RETRIES, API_TIMEOUT_SECONDS, BASE_URL, STREAM_MAX_RETRIES
from .usage import Usage


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class Completion:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str | None = None
    usage: Usage | None = None


_stream_usage_supported = True


def _usage_from(obj: Any) -> Usage | None:
    prompt = getattr(obj, "prompt_tokens", None)
    completion = getattr(obj, "completion_tokens", None)
    if isinstance(prompt, int) and isinstance(completion, int):
        return Usage(prompt, completion)
    return None


def create_client(api_key: str) -> OpenAI:
    # The SDK retries connection errors, 408/409/429 and 5xx with exponential backoff.
    return OpenAI(
        base_url=BASE_URL, api_key=api_key, max_retries=API_MAX_RETRIES, timeout=API_TIMEOUT_SECONDS
    )


def complete(
    client: Any,
    *,
    model: str,
    messages: list[dict],
    tools: list[dict],
    stream: bool = True,
    on_text: Callable[[str], None] | None = None,
    max_tokens: int = 6000,
    on_retry: Callable[[int], None] | None = None,
) -> Completion:
    """Run one model call. With ``stream`` the text is passed to ``on_text`` as it arrives."""
    emit = on_text or (lambda _text: None)
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if tools:
        kwargs.update(tools=tools, tool_choice="auto")
    if not stream:
        response = client.chat.completions.create(**kwargs)
        message = response.choices[0]
        calls = [
            ToolCall(c.id, c.function.name, c.function.arguments or "{}")
            for c in (message.message.tool_calls or [])
        ]
        content = message.message.content or ""
        if content:
            emit(content)
        reported = _usage_from(getattr(response, "usage", None))
        return Completion(content, calls, message.finish_reason, reported)

    # The SDK only retries until the response starts; a connection dropped mid-stream is ours to
    # retry. Nothing has run yet at that point (tool calls run after the whole reply), so it is safe.
    for attempt in range(1, STREAM_MAX_RETRIES + 1):
        try:
            return _read_stream(client, kwargs, emit)
        except Exception as exc:
            if not _is_dropped_connection(exc):
                raise
            if on_retry:
                on_retry(attempt)
            time.sleep(2 ** (attempt - 1))
    return _read_stream(client, kwargs, emit)


def _is_dropped_connection(exc: BaseException) -> bool:
    # Matched by name: the HTTP library under the SDK differs between versions.
    names = {cls.__name__ for cls in type(exc).__mro__}
    return bool(names & {"RemoteProtocolError", "ReadError", "ReadTimeout"})


def _read_stream(client: Any, kwargs: dict[str, Any], emit: Callable[[str], None]) -> Completion:
    parts: list[str] = []
    slots: dict[int, dict[str, str]] = {}
    finish: str | None = None
    usage: Usage | None = None
    for chunk in _open_stream(client, kwargs):
        usage = _usage_from(getattr(chunk, "usage", None)) or usage
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        delta = choice.delta
        if delta is not None:
            if delta.content:
                parts.append(delta.content)
                emit(delta.content)
            for tc in delta.tool_calls or []:
                slot = slots.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                if tc.id:
                    slot["id"] = tc.id
                if tc.function is not None:
                    if tc.function.name and not slot["name"]:
                        slot["name"] = tc.function.name
                    if tc.function.arguments:
                        slot["arguments"] += tc.function.arguments
        if choice.finish_reason:
            finish = choice.finish_reason
    calls = [
        ToolCall(s["id"] or f"call_{i}", s["name"], s["arguments"] or "{}") for i, s in sorted(slots.items())
    ]
    return Completion("".join(parts), calls, finish, usage)


def _open_stream(client: Any, kwargs: dict[str, Any]) -> Any:
    """Start a streaming request asking for token usage; fall back if the server rejects that."""
    global _stream_usage_supported
    if _stream_usage_supported:
        try:
            return client.chat.completions.create(
                stream=True, stream_options={"include_usage": True}, **kwargs
            )
        except openai.BadRequestError as exc:
            text = str(exc).lower()
            if "stream_options" not in text and "include_usage" not in text:
                raise
            _stream_usage_supported = False
    return client.chat.completions.create(stream=True, **kwargs)


def describe_error(exc: BaseException) -> str:
    """Turn API exceptions into messages a person can act on."""
    if _is_dropped_connection(exc):
        return "The server closed the connection mid-reply (retries exhausted). Try again or use --no-stream."
    if isinstance(exc, openai.AuthenticationError):
        return "Authentication failed. Check NVIDIA_API_KEY in your .env file."
    if isinstance(exc, openai.PermissionDeniedError):
        return "Access denied for this model or key. Check your NVIDIA account permissions."
    if isinstance(exc, openai.NotFoundError):
        return "Model or endpoint not found. Check NVIDIA_MODEL / --model and NVIDIA_BASE_URL."
    if isinstance(exc, openai.RateLimitError):
        return "Rate limit reached (retries exhausted). Wait a moment and try again."
    if isinstance(exc, openai.APITimeoutError):
        return "The request timed out (retries exhausted). Try again."
    if isinstance(exc, openai.APIConnectionError):
        return "Could not reach the API. Check your internet connection."
    if isinstance(exc, openai.BadRequestError):
        return f"The API rejected the request: {exc}"
    if isinstance(exc, openai.APIStatusError):
        return f"API error {exc.status_code}: {exc}"
    return f"{type(exc).__name__}: {exc}"
