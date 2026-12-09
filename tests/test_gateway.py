"""
Gateway tests against a fake upstream: both run as real local servers, so streaming is tested
over real sockets. No real provider is called and no real keys are used.
"""

import asyncio
import json
import logging
import socket
import threading
import time

import pytest

httpx = pytest.importorskip("httpx")
uvicorn = pytest.importorskip("uvicorn")

from stacksense.config.settings import Settings  # noqa: E402
from stacksense.local_gateway import Gateway  # noqa: E402
from stacksense.local_gateway.proxy import parse_tags  # noqa: E402
from stacksense.monitoring.tracker import MetricsTracker  # noqa: E402
from stacksense.pricing import find_price  # noqa: E402

SECRET_PROMPT = "the launch code is 0000"
SECRET_KEY = "sk-test-never-log-me"


def _sse(*events):
    return [f"data: {json.dumps(event)}\n\n".encode() for event in events] + [b"data: [DONE]\n\n"]


class FakeUpstream:
    """Replies to each path with a canned response, optionally pausing mid-stream."""

    def __init__(self):
        self.requests = []
        self.responses = {}
        self.gate = None  # a threading.Event the stream waits on after its first chunk

    def reply(self, path, status=200, body=None, chunks=None):
        self.responses[path] = (status, body, chunks)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        self.requests.append(
            {"path": scope["path"], "headers": dict(scope["headers"]), "body": body}
        )
        status, json_body, chunks = self.responses.get(scope["path"], (404, {"error": {}}, None))
        if chunks is None:
            content_type, chunks = b"application/json", [json.dumps(json_body).encode()]
        else:
            content_type = b"text/event-stream"
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(b"content-type", content_type), (b"x-request-id", b"req_1")],
            }
        )
        for i, chunk in enumerate(chunks):
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
            if i == 0 and self.gate is not None:
                await asyncio.get_running_loop().run_in_executor(None, self.gate.wait, 5)
        await send({"type": "http.response.body", "body": b""})


class RecordingTracker:
    def __init__(self):
        self.calls = []
        self.recorded = threading.Event()

    def track_call(self, **kwargs):
        self.calls.append(kwargs)
        self.recorded.set()

    def wait(self):
        assert self.recorded.wait(5), "no call was recorded"
        return self.calls[-1]


class LocalServer:
    def __init__(self, app):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]})
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(5)


@pytest.fixture
def upstream():
    fake = FakeUpstream()
    server = LocalServer(fake)
    fake.url = server.url
    yield fake
    server.stop()


@pytest.fixture
def tracker():
    return RecordingTracker()


@pytest.fixture
def gateway(upstream, tracker):
    app = Gateway(tracker, openai_base_url=upstream.url, anthropic_base_url=upstream.url)
    server = LocalServer(app)
    yield server.url
    server.stop()


def _post(url, body, **headers):
    headers = {"authorization": f"Bearer {SECRET_KEY}", **headers}
    return httpx.post(url, content=json.dumps(body), headers=headers, timeout=10)


CHAT = {"model": "gpt-4o-mini", "messages": [{"role": "user", "content": SECRET_PROMPT}]}
CHAT_RESPONSE = {
    "model": "gpt-4o-mini-2024-07-18",
    "choices": [{"message": {"role": "assistant", "content": "ok"}}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
}


def test_chat_completion_is_forwarded_unchanged_and_tracked(upstream, tracker, gateway):
    upstream.reply("/v1/chat/completions", body=CHAT_RESPONSE)

    response = _post(f"{gateway}/v1/chat/completions", CHAT)

    assert response.status_code == 200
    assert response.json() == CHAT_RESPONSE
    assert response.headers["x-request-id"] == "req_1"
    sent = upstream.requests[-1]
    assert sent["body"] == json.dumps(CHAT).encode()
    assert sent["headers"][b"authorization"] == f"Bearer {SECRET_KEY}".encode()
    call = tracker.wait()
    assert call["model"] == "gpt-4o-mini-2024-07-18"
    assert call["tokens"] == {"input": 12, "output": 3}
    assert call["success"] is True and call["error"] is None
    assert call["metadata"] == {"method": "chat.completions", "stream": False, "source": "gateway"}
    assert call["latency"] > 0


def test_streaming_is_passed_through_without_buffering(upstream, tracker, gateway):
    upstream.reply(
        "/v1/chat/completions",
        chunks=_sse(
            {"model": "gpt-4o-mini", "choices": [{"delta": {"content": "Hel"}}], "usage": None},
            {"model": "gpt-4o-mini", "choices": [{"delta": {"content": "lo"}}], "usage": None},
            {
                "model": "gpt-4o-mini",
                "choices": [],
                "usage": {"prompt_tokens": 9, "completion_tokens": 2},
            },
        ),
    )
    upstream.gate = threading.Event()

    body = {**CHAT, "stream": True}
    with httpx.stream("POST", f"{gateway}/v1/chat/completions", json=body, timeout=10) as response:
        lines = response.iter_lines()
        first = next(lines)
        # The upstream is still holding the rest of the stream, so this chunk came through alone.
        assert "Hel" in first
        assert not tracker.recorded.is_set()
        upstream.gate.set()
        rest = [line for line in lines if line]

    assert rest[-1] == "data: [DONE]"
    assert response.headers["content-type"] == "text/event-stream"
    sent = json.loads(upstream.requests[-1]["body"])
    assert sent["stream_options"] == {"include_usage": True}
    call = tracker.wait()
    assert call["tokens"] == {"input": 9, "output": 2}
    assert call["metadata"]["stream"] is True


def test_explicit_stream_options_are_left_alone(upstream, tracker, gateway):
    upstream.reply("/v1/chat/completions", chunks=_sse({"model": "gpt-4o-mini", "choices": []}))
    body = {**CHAT, "stream": True, "stream_options": {"include_usage": False}}

    _post(f"{gateway}/v1/chat/completions", body)

    assert upstream.requests[-1]["body"] == json.dumps(body).encode()
    assert tracker.wait()["tokens"] is None


def test_responses_api_stream_usage(upstream, tracker, gateway):
    upstream.reply(
        "/v1/responses",
        chunks=_sse(
            {"type": "response.created", "response": {"model": "gpt-5", "usage": None}},
            {"type": "response.output_text.delta", "delta": "hi"},
            {
                "type": "response.completed",
                "response": {"model": "gpt-5", "usage": {"input_tokens": 20, "output_tokens": 7}},
            },
        ),
    )

    _post(f"{gateway}/v1/responses", {"model": "gpt-5", "input": SECRET_PROMPT, "stream": True})

    call = tracker.wait()
    assert (call["model"], call["tokens"]) == ("gpt-5", {"input": 20, "output": 7})
    assert call["metadata"]["method"] == "responses"


def test_embeddings_usage(upstream, tracker, gateway):
    upstream.reply(
        "/v1/embeddings",
        body={
            "model": "text-embedding-3-small",
            "data": [{"embedding": [0.1] * 8}],
            "usage": {"prompt_tokens": 5, "total_tokens": 5},
        },
    )

    _post(f"{gateway}/v1/embeddings", {"model": "text-embedding-3-small", "input": SECRET_PROMPT})

    assert tracker.wait()["tokens"] == {"input": 5, "output": 0}


def test_upstream_error_is_passed_through(upstream, tracker, gateway):
    error = {"error": {"message": "Rate limit reached", "type": "rate_limit_error"}}
    upstream.reply("/v1/chat/completions", status=429, body=error)

    response = _post(f"{gateway}/v1/chat/completions", CHAT)

    assert response.status_code == 429
    assert response.json() == error
    call = tracker.wait()
    assert call["success"] is False
    assert call["error"] == "HTTP 429 rate_limit_error"
    assert call["model"] == "gpt-4o-mini"


def test_unreachable_upstream_returns_502(tracker):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
    server = LocalServer(Gateway(tracker, openai_base_url=f"http://127.0.0.1:{closed_port}"))
    try:
        response = _post(f"{server.url}/v1/chat/completions", CHAT)
    finally:
        server.stop()

    assert response.status_code == 502
    assert response.json()["error"]["type"] == "gateway_error"
    call = tracker.wait()
    assert call["success"] is False and "unreachable" in call["error"]


def test_other_paths_are_forwarded_but_not_tracked(upstream, tracker, gateway):
    upstream.reply("/v1/models", body={"data": []})

    response = httpx.get(f"{gateway}/v1/models?limit=1", timeout=10)

    assert response.json() == {"data": []}
    time.sleep(0.2)
    assert tracker.calls == []


def test_prompts_and_keys_are_never_logged_or_recorded(upstream, tracker, gateway, caplog, capfd):
    upstream.reply("/v1/chat/completions", body={**CHAT_RESPONSE, "echo": SECRET_PROMPT})
    caplog.set_level(logging.DEBUG)

    _post(f"{gateway}/v1/chat/completions", CHAT)
    call = tracker.wait()

    out, err = capfd.readouterr()
    for text in (caplog.text, out, err, repr(call)):
        assert SECRET_PROMPT not in text
        assert SECRET_KEY not in text


def test_cost_comes_from_stacksense_pricing(upstream, monkeypatch):
    monkeypatch.delenv("STACKSENSE_API_KEY", raising=False)
    tracker = MetricsTracker(Settings(enable_database=False))
    server = LocalServer(Gateway(tracker, openai_base_url=upstream.url))
    upstream.reply("/v1/chat/completions", body=CHAT_RESPONSE)
    try:
        _post(f"{server.url}/v1/chat/completions", CHAT)
        deadline = time.time() + 5
        while not tracker.get_events() and time.time() < deadline:
            time.sleep(0.01)
    finally:
        server.stop()

    event = tracker.get_events()[-1]
    price = find_price("openai", "gpt-4o-mini")
    assert event["cost"] == pytest.approx((12 * price["input"] + 3 * price["output"]) / 1_000_000)
    assert event["cost"] > 0


def test_client_disconnect_mid_stream_is_recorded(upstream, tracker, gateway):
    upstream.reply("/v1/chat/completions", chunks=_sse({"model": "gpt-4o-mini", "choices": []}))
    upstream.gate = threading.Event()
    try:
        body = {**CHAT, "stream": True}
        with httpx.stream(
            "POST", f"{gateway}/v1/chat/completions", json=body, timeout=10
        ) as response:
            next(response.iter_lines())
        call = tracker.wait()
    finally:
        upstream.gate.set()

    assert call["success"] is False
    assert call["error"] == "client disconnected"


def _anthropic_sse(*events):
    return [f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events]


ANTHROPIC_HEADERS = {"x-api-key": SECRET_KEY, "anthropic-version": "2023-06-01"}
MESSAGE = {
    "model": "claude-haiku-4-5",
    "max_tokens": 64,
    "messages": [{"role": "user", "content": SECRET_PROMPT}],
}


def test_anthropic_message_is_tracked(upstream, tracker, gateway):
    reply = {
        "type": "message",
        "model": "claude-haiku-4-5-20251001",
        "content": [{"type": "text", "text": "ok"}],
        "usage": {"input_tokens": 30, "output_tokens": 4},
    }
    upstream.reply("/v1/messages", body=reply)

    response = _post(f"{gateway}/v1/messages", MESSAGE, **ANTHROPIC_HEADERS)

    assert response.json() == reply
    assert upstream.requests[-1]["headers"][b"x-api-key"] == SECRET_KEY.encode()
    assert upstream.requests[-1]["body"] == json.dumps(MESSAGE).encode()
    call = tracker.wait()
    assert call["provider"] == "local"  # the fake upstream is on localhost
    assert (call["model"], call["tokens"]) == (
        "claude-haiku-4-5-20251001",
        {"input": 30, "output": 4},
    )
    assert call["metadata"]["method"] == "messages"


def test_anthropic_stream_usage_comes_from_start_and_delta_events(upstream, tracker, gateway):
    upstream.reply(
        "/v1/messages",
        chunks=_anthropic_sse(
            {
                "type": "message_start",
                "message": {
                    "model": "claude-haiku-4-5",
                    "usage": {"input_tokens": 25, "output_tokens": 1},
                },
            },
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn"},
                "usage": {"output_tokens": 11},
            },
            {"type": "message_stop"},
        ),
    )

    response = _post(f"{gateway}/v1/messages", {**MESSAGE, "stream": True}, **ANTHROPIC_HEADERS)

    assert "message_stop" in response.text
    call = tracker.wait()
    assert call["tokens"] == {"input": 25, "output": 11}
    assert call["metadata"]["stream"] is True
    assert call["success"] is True


def test_anthropic_stream_error_event_marks_the_call_failed(upstream, tracker, gateway):
    upstream.reply(
        "/v1/messages",
        chunks=_anthropic_sse({"type": "error", "error": {"type": "overloaded_error"}}),
    )

    _post(f"{gateway}/v1/messages", {**MESSAGE, "stream": True}, **ANTHROPIC_HEADERS)

    call = tracker.wait()
    assert call["success"] is False
    assert call["error"] == "stream error: overloaded_error"


def test_anthropic_sdk_requests_route_to_anthropic(tracker, upstream):
    other = FakeUpstream()
    server = LocalServer(other)
    gateway = LocalServer(
        Gateway(tracker, openai_base_url=server.url, anthropic_base_url=upstream.url)
    )
    upstream.reply("/v1/models", body={"data": [{"id": "claude"}]})
    try:
        response = httpx.get(f"{gateway.url}/v1/models", headers=ANTHROPIC_HEADERS, timeout=10)
    finally:
        gateway.stop()
        server.stop()

    assert response.json() == {"data": [{"id": "claude"}]}
    assert other.requests == []


def test_tag_header_becomes_event_tags_and_is_not_forwarded(upstream, tracker, gateway):
    upstream.reply("/v1/chat/completions", body=CHAT_RESPONSE)

    _post(
        f"{gateway}/v1/chat/completions",
        CHAT,
        **{"X-StackSense-Tags": "feature=search, customer=acme", "X-StackSense-Debug": "1"},
    )

    assert tracker.wait()["metadata"]["tags"] == {"feature": "search", "customer": "acme"}
    forwarded = upstream.requests[-1]["headers"]
    assert not [name for name in forwarded if name.startswith(b"x-stacksense-")]


def test_tags_reach_the_stored_event(upstream, monkeypatch):
    monkeypatch.delenv("STACKSENSE_API_KEY", raising=False)
    tracker = MetricsTracker(Settings(enable_database=False))
    server = LocalServer(Gateway(tracker, openai_base_url=upstream.url))
    upstream.reply("/v1/embeddings", body={"model": "m", "usage": {"prompt_tokens": 1}})
    try:
        _post(f"{server.url}/v1/embeddings", {"model": "m"}, **{"X-StackSense-Tags": "team=ml"})
        deadline = time.time() + 5
        while not tracker.get_events() and time.time() < deadline:
            time.sleep(0.01)
    finally:
        server.stop()

    assert tracker.get_events()[-1]["metadata"]["tags"] == {"team": "ml"}


@pytest.mark.parametrize(
    "headers, expected",
    [
        ([], {}),
        ([(b"x-stacksense-tags", b"a=1,,=x, b = 2 ,flag")], {"a": "1", "b": "2", "flag": ""}),
        (
            [(b"x-stacksense-tags", b"a=1"), (b"x-stacksense-tags", b"a=2,c=url=x")],
            {"a": "2", "c": "url=x"},
        ),
        ([(b"authorization", b"a=1")], {}),
    ],
)
def test_parse_tags(headers, expected):
    assert parse_tags(headers) == expected
