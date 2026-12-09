"""
The gateway itself: an ASGI app that forwards each request to the real provider and records
what the call cost.

Requests go upstream with the caller's own auth header, and responses stream straight back
chunk by chunk. While a response passes through, UsageReader copies out the model and token
counts. When it ends, one event (model, tokens, cost, latency, status) goes to the tracker.
Request and response bodies are never stored, logged or sent anywhere.
"""

import asyncio
import json
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from stacksense.core.client import _provider_from_base_url
from stacksense.local_gateway.usage import UsageReader
from stacksense.logger.logger import get_logger

OPENAI_BASE_URL = "https://api.openai.com"
ANTHROPIC_BASE_URL = "https://api.anthropic.com"

# Path -> method name recorded on the event. Other paths are forwarded but not tracked.
OPENAI_ENDPOINTS = {
    "/v1/chat/completions": "chat.completions",
    "/v1/responses": "responses",
    "/v1/embeddings": "embeddings",
}
ANTHROPIC_ENDPOINTS = {"/v1/messages": "messages"}

# Connection-level headers belong to one hop and are never forwarded.
HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
# httpx sets these itself from the URL and body. accept-encoding is replaced with identity so
# the gateway can read usage from the bytes it forwards.
REQUEST_DROP = HOP_HEADERS | {"host", "content-length", "accept-encoding"}
# Headers meant for the gateway itself, such as X-StackSense-Tags, never reach the provider.
GATEWAY_HEADER_PREFIX = "x-stacksense-"
TAGS_HEADER = b"x-stacksense-tags"
# The body is re-chunked and already decoded, so the upstream length and encoding no longer apply.
RESPONSE_DROP = HOP_HEADERS | {"content-length", "content-encoding"}

UPSTREAM_TIMEOUT = httpx.Timeout(600.0, connect=10.0)


class Gateway:
    """ASGI app. `tracker` is a MetricsTracker (anything with track_call works)."""

    def __init__(
        self,
        tracker: Any,
        openai_base_url: str = OPENAI_BASE_URL,
        anthropic_base_url: str = ANTHROPIC_BASE_URL,
        inject_stream_usage: bool = True,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.tracker = tracker
        self.inject_stream_usage = inject_stream_usage
        self.client = client or httpx.AsyncClient(timeout=UPSTREAM_TIMEOUT)
        self.logger = get_logger(__name__)
        self.openai = _Upstream(openai_base_url, "openai", OPENAI_ENDPOINTS)
        self.anthropic = _Upstream(anthropic_base_url, "anthropic", ANTHROPIC_ENDPOINTS)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            await self._lifespan(receive, send)
        elif scope["type"] == "http":
            await self._handle(scope, receive, send)

    async def _lifespan(self, receive, send) -> None:
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await self.client.aclose()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _handle(self, scope, receive, send) -> None:
        body = await _read_body(receive)
        if body is None:  # the caller left before sending the whole request
            return
        path = scope["path"]
        upstream = self._route(path, scope["headers"])
        method_name = (
            upstream.endpoints.get(path.rstrip("/")) if scope["method"] == "POST" else None
        )

        call = None
        if method_name:
            body, call = self._prepare(method_name, body)
            call["provider"] = upstream.provider
            call["tags"] = parse_tags(scope["headers"])

        url = upstream.base_url + path
        if scope.get("query_string"):
            url += "?" + scope["query_string"].decode("latin-1")
        request = self.client.build_request(
            scope["method"], url, headers=_forward_headers(scope["headers"]), content=body
        )

        # If the caller hangs up, stop reading from the provider instead of finishing the call.
        forward = asyncio.create_task(self._forward(request, send, call))
        disconnect = asyncio.create_task(_wait_for_disconnect(receive))
        await asyncio.wait({forward, disconnect}, return_when=asyncio.FIRST_COMPLETED)
        disconnect.cancel()
        if not forward.done():
            forward.cancel()
        try:
            await forward
        except asyncio.CancelledError:
            pass

    def _route(self, path: str, headers: List[Tuple[bytes, bytes]]) -> "_Upstream":
        """Anthropic paths, or any request from an Anthropic SDK, go to Anthropic."""
        if path.startswith("/v1/messages") or any(
            name == b"anthropic-version" for name, _ in headers
        ):
            return self.anthropic
        return self.openai

    def _prepare(self, method_name: str, body: bytes) -> Tuple[bytes, Dict[str, Any]]:
        """Read the model and stream flag from the request, adding include_usage if needed."""
        call: Dict[str, Any] = {"method": method_name, "model": None, "stream": False}
        try:
            payload = json.loads(body)
        except ValueError:
            return body, call
        if not isinstance(payload, dict):
            return body, call
        call["model"] = payload.get("model")
        call["stream"] = payload.get("stream") is True

        # Streaming chat completions only report usage when asked to. Ask unless the caller
        # already chose, so streamed calls are not recorded as free.
        options = payload.get("stream_options")
        if (
            self.inject_stream_usage
            and method_name == "chat.completions"
            and call["stream"]
            and (options is None or (isinstance(options, dict) and "include_usage" not in options))
        ):
            payload["stream_options"] = {**(options or {}), "include_usage": True}
            body = json.dumps(payload).encode()
        return body, call

    async def _forward(self, request: httpx.Request, send, call: Optional[Dict[str, Any]]) -> None:
        start = time.perf_counter()
        status = 502
        reader: Optional[UsageReader] = None
        error: Optional[str] = None
        try:
            try:
                upstream = await self.client.send(request, stream=True)
            except httpx.HTTPError as exc:
                error = f"upstream unreachable: {type(exc).__name__}"
                await _send_gateway_error(send, error)
                return

            status = upstream.status_code
            if call:
                content_type = upstream.headers.get("content-type", "")
                reader = UsageReader(streaming="text/event-stream" in content_type)
            try:
                await send(
                    {
                        "type": "http.response.start",
                        "status": status,
                        "headers": _response_headers(upstream.headers.raw),
                    }
                )
                async for chunk in upstream.aiter_bytes():
                    if reader:
                        reader.feed(chunk)
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            except httpx.HTTPError as exc:
                # Headers are already out, so the caller just sees the stream end early.
                error = f"upstream stream failed: {type(exc).__name__}"
            finally:
                await upstream.aclose()
        except asyncio.CancelledError:
            error = "client disconnected"
            raise
        finally:
            if call:
                self._record(call, status, reader, error, (time.perf_counter() - start) * 1000)

    def _record(
        self,
        call: Dict[str, Any],
        status: int,
        reader: Optional[UsageReader],
        error: Optional[str],
        latency_ms: float,
    ) -> None:
        if reader:
            reader.finish()
        if error is None and status >= 400:
            error = f"HTTP {status}" + (f" {reader.error}" if reader and reader.error else "")
        elif error is None and reader and reader.error:
            error = f"stream error: {reader.error}"
        metadata = {"method": call["method"], "stream": call["stream"], "source": "gateway"}
        if call.get("tags"):
            metadata["tags"] = call["tags"]
        kwargs = {
            "provider": call["provider"],
            "model": (reader and reader.model) or call["model"] or "unknown",
            "tokens": reader.tokens if reader else None,
            "latency": latency_ms,
            "success": error is None,
            "error": error,
            "metadata": metadata,
        }
        # The response is already finished for the caller. Writing the event (a database insert,
        # or a queue for the hosted API) happens off the event loop so other streams don't wait.
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(None, lambda: self.tracker.track_call(**kwargs))
        future.add_done_callback(self._log_record_failure)

    def _log_record_failure(self, future: "asyncio.Future[Any]") -> None:
        if not future.cancelled() and future.exception() is not None:
            self.logger.warning(
                f"StackSense gateway: failed to record a call: {future.exception()}"
            )


class _Upstream:
    def __init__(self, base_url: str, default_provider: str, endpoints: Dict[str, str]):
        self.base_url = base_url.rstrip("/")
        # A known host names its provider (api.groq.com -> groq), so costs use the right prices.
        self.provider = _provider_from_base_url(self.base_url) or default_provider
        self.endpoints = endpoints


async def _read_body(receive) -> Optional[bytes]:
    chunks: List[bytes] = []
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        chunks.append(message.get("body", b""))
        if not message.get("more_body"):
            return b"".join(chunks)


async def _wait_for_disconnect(receive) -> None:
    while (await receive())["type"] != "http.disconnect":
        pass


def parse_tags(raw: List[Tuple[bytes, bytes]]) -> Dict[str, str]:
    """X-StackSense-Tags: feature=search,customer=acme -> {"feature": "search", "customer": "acme"}.

    Same as stacksense.tags(...) in the SDK. Parts without a key are skipped; repeated headers
    are combined, later values winning.
    """
    tags: Dict[str, str] = {}
    for name, value in raw:
        if name.lower() != TAGS_HEADER:
            continue
        for part in value.decode("latin-1").split(","):
            key, _, tag = part.partition("=")
            if key.strip():
                tags[key.strip()] = tag.strip()
    return tags


def _forward_headers(raw: List[Tuple[bytes, bytes]]) -> List[Tuple[bytes, bytes]]:
    headers = []
    for name, value in raw:
        lower = name.decode("latin-1").lower()
        if lower not in REQUEST_DROP and not lower.startswith(GATEWAY_HEADER_PREFIX):
            headers.append((name, value))
    headers.append((b"accept-encoding", b"identity"))
    return headers


def _response_headers(raw: List[Tuple[bytes, bytes]]) -> List[Tuple[bytes, bytes]]:
    return [
        (name, value) for name, value in raw if name.decode("latin-1").lower() not in RESPONSE_DROP
    ]


async def _send_gateway_error(send, message: str) -> None:
    body = json.dumps(
        {"error": {"message": f"StackSense gateway: {message}", "type": "gateway_error"}}
    )
    await send(
        {
            "type": "http.response.start",
            "status": 502,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body.encode()})
