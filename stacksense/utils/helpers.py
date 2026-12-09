"""
Helper utilities and functions
"""

import time
import inspect
import functools
from typing import Any, Callable, Dict, Optional

# Substrings that mark a method as an API call (chat.completions.create, embed, converse_stream...)
API_METHOD_WORDS = (
    "create",
    "generate",
    "complete",
    "embed",
    "query",
    "search",
    "insert",
    "upsert",
    "delete",
    "send",
    "invoke",
    "run",
    "execute",
    "converse",
)

# Whole names that are API calls only when they are real functions or methods:
# cohere/ollama client.chat(), writer client.chat.chat(), huggingface
# chat_completion(), litellm.completion(), dashscope Generation.call().
# OpenAI's client.chat is a resource object, not a method, so it is not wrapped.
API_METHOD_NAMES = {"chat", "chat_completion", "text_generation", "completion", "call"}

# (input field, output field) pairs used by provider responses.
TOKEN_FIELDS = (
    ("prompt_tokens", "completion_tokens"),  # OpenAI and OpenAI-compatible
    ("input_tokens", "output_tokens"),  # Anthropic, OpenAI Responses, Cohere, Qwen
    ("prompt_token_count", "candidates_token_count"),  # Gemini
    ("inputTokens", "outputTokens"),  # Bedrock Converse
    ("input_token_count", "output_token_count"),  # Replicate metrics
    ("prompt_eval_count", "eval_count"),  # Ollama
)

# Where the usage numbers live, tried in order. () is the response itself.
USAGE_PATHS = (
    ("usage",),
    ("usage_metadata",),
    ("meta", "tokens"),
    ("meta", "billed_units"),
    ("usage", "tokens"),
    ("usage", "billed_units"),
    ("metrics",),
    (),
)


def _field(obj: Any, name: str) -> Any:
    """Read a field from a dict or an object."""
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _count(obj: Any, name: str) -> Optional[int]:
    """Read a token count, ignoring anything that is not a real int (e.g. mocks, None)."""
    value = _field(obj, name)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def extract_usage(response: Any) -> Optional[Dict[str, int]]:
    """Pull {"input": n, "output": n} out of any provider's response or stream chunk."""
    if response is None:
        return None

    for path in USAGE_PATHS:
        container = response
        for name in path:
            container = _field(container, name)
            if container is None:
                break
        if container is None:
            continue

        for input_name, output_name in TOKEN_FIELDS:
            input_tokens = _count(container, input_name)
            output_tokens = _count(container, output_name)
            if input_tokens is not None or output_tokens is not None:
                return {"input": input_tokens or 0, "output": output_tokens or 0}

    # Bedrock invoke_model only reports usage in response headers.
    headers = _field(_field(response, "ResponseMetadata"), "HTTPHeaders")
    if isinstance(headers, dict) and "x-amzn-bedrock-input-token-count" in headers:
        return {
            "input": int(headers["x-amzn-bedrock-input-token-count"]),
            "output": int(headers.get("x-amzn-bedrock-output-token-count", 0)),
        }

    # Embedding APIs (Voyage, OpenAI-compatible embeddings) may only give a total.
    for container in (_field(response, "usage"), response):
        total = _count(container, "total_tokens") if container is not None else None
        if total is not None:
            return {"input": total, "output": 0}

    return None


def model_from_kwargs(kwargs: Dict[str, Any]) -> str:
    """Model name from call kwargs: model (most SDKs), modelId (boto3 Bedrock), model_id."""
    return kwargs.get("model") or kwargs.get("modelId") or kwargs.get("model_id") or "unknown"


class ClientProxy:
    """
    Proxy wrapper for AI API clients to enable automatic tracking.
    """

    def __init__(self, client: Any, tracker: Any, provider: str, guard: Any = None):
        """
        Initialize client proxy.

        Args:
            client: Original API client
            tracker: MetricsTracker instance
            provider: Provider name
            guard: Optional BudgetGuard that can block a call or swap its model
        """
        self._client = client
        self._tracker = tracker
        self._provider = provider
        self._guard = guard

    def __getattr__(self, name: str) -> Any:
        """Proxy attribute access to wrapped client."""
        attr = getattr(self._client, name)

        if callable(attr):
            # The final API method (e.g. create in chat.completions.create): wrap it
            if self._is_api_method(name) or (name in API_METHOD_NAMES and inspect.isroutine(attr)):
                return self._wrap_method(attr, name)
            # Otherwise keep proxying down the chain
            return type(self)(attr, self._tracker, self._provider, self._guard)

        if hasattr(attr, "__dict__"):
            return type(self)(attr, self._tracker, self._provider, self._guard)

        return attr

    def __call__(self, *args, **kwargs):
        """Handle direct calls to the proxy (for when the method itself is called)."""
        if callable(self._client):
            # Get the method name from the client
            method_name = getattr(self._client, "__name__", "unknown")

            # Check if this looks like an API method
            if self._is_api_method(method_name) or "create" in method_name.lower():
                return self._wrap_method(self._client, method_name)(*args, **kwargs)

            return self._client(*args, **kwargs)
        return self._client

    def _is_api_method(self, name: str) -> bool:
        """Check if method name suggests an API call."""
        name_lower = name.lower()
        return any(word in name_lower for word in API_METHOD_WORDS)

    def _wrap_method(self, method: Callable, method_name: str) -> Callable:
        """Wrap a method to track metrics."""

        @functools.wraps(method)
        def wrapper(*args, **kwargs):
            if self._guard is not None:
                kwargs = self._guard.apply(self._provider, kwargs)
            start_time = time.time()
            success = True
            error = None
            tokens = None
            model = model_from_kwargs(kwargs)

            try:
                # Make the actual API call
                result = method(*args, **kwargs)

                if kwargs.get("stream") is True:
                    return self._handle_stream(result, start_time, model, method_name)

                # Extract metrics from response
                tokens = self._extract_tokens(result, self._provider)

                return result

            except Exception as e:
                success = False
                error = str(e)
                raise

            finally:
                # Calculate latency
                latency = (time.time() - start_time) * 1000  # ms

                # Track the call only if not streaming (streams track themselves when they end)
                if not kwargs.get("stream"):
                    self._tracker.track_call(
                        provider=self._provider,
                        model=model,
                        tokens=tokens,
                        latency=latency,
                        success=success,
                        error=error,
                        metadata={"method": method_name},
                    )

        return wrapper

    def _extract_tokens(self, response: Any, provider: str) -> Optional[Dict[str, int]]:
        """Extract usage from an API response."""
        try:
            if provider == "elevenlabs":
                characters = _count(response, "character_count")
                return {"characters": characters} if characters is not None else None
            if provider == "pinecone":
                return {"queries": 1}
            return extract_usage(response)
        except Exception:
            return None

    def _handle_stream(
        self, response_generator: Any, start_time: float, model: str, method_name: str
    ) -> Any:
        """Handle streaming response and track metrics when stream finishes."""
        chunks = []
        try:
            for chunk in response_generator:
                chunks.append(chunk)
                yield chunk
        finally:
            latency = (time.time() - start_time) * 1000  # ms

            # Extract tokens depending on provider from chunks
            tokens = self._extract_stream_tokens(chunks, self._provider)

            self._tracker.track_call(
                provider=self._provider,
                model=model,
                tokens=tokens,
                latency=latency,
                success=True,
                error=None,
                metadata={"method": method_name, "stream": True},
            )

    def _extract_stream_tokens(self, chunks: list, provider: str) -> Optional[Dict[str, int]]:
        """Extract tokens from streaming chunks, or estimate one token per chunk."""
        if not chunks:
            return {"input": 0, "output": 0}

        try:
            # Anthropic splits usage: input on message_start, output on message_delta.
            input_tokens = 0
            output_tokens = 0
            for chunk in chunks:
                chunk_type = _field(chunk, "type")
                if chunk_type == "message_start":
                    input_tokens += (
                        _count(_field(_field(chunk, "message"), "usage"), "input_tokens") or 0
                    )
                elif chunk_type == "message_delta":
                    output_tokens += _count(_field(chunk, "usage"), "output_tokens") or 0
            if input_tokens or output_tokens:
                return {"input": input_tokens, "output": output_tokens}

            # Everyone else reports usage on the last chunk (or near it): latest one wins.
            for chunk in reversed(chunks):
                usage = extract_usage(chunk)
                if usage:
                    return usage
        except Exception:
            pass

        return {"input": 0, "output": len(chunks)}


class AsyncClientProxy(ClientProxy):
    """
    Async proxy wrapper for AI API clients to enable automatic tracking.
    """

    def _wrap_method(self, method: Callable, method_name: str) -> Callable:
        """Wrap an async method to track metrics."""

        @functools.wraps(method)
        async def wrapper(*args, **kwargs):
            if self._guard is not None:
                kwargs = self._guard.apply(self._provider, kwargs)
            start_time = time.time()
            success = True
            error = None
            tokens = None
            model = model_from_kwargs(kwargs)

            try:
                result = await method(*args, **kwargs)

                if kwargs.get("stream") is True:
                    return self._handle_async_stream(result, start_time, model, method_name)

                tokens = self._extract_tokens(result, self._provider)
                return result

            except Exception as e:
                success = False
                error = str(e)
                raise
            finally:
                if not kwargs.get("stream"):
                    latency = (time.time() - start_time) * 1000
                    self._tracker.track_call(
                        provider=self._provider,
                        model=model,
                        tokens=tokens,
                        latency=latency,
                        success=success,
                        error=error,
                        metadata={"method": method_name},
                    )

        return wrapper

    async def _handle_async_stream(
        self, response_generator: Any, start_time: float, model: str, method_name: str
    ) -> Any:
        """Handle async streaming response."""
        chunks = []
        try:
            async for chunk in response_generator:
                chunks.append(chunk)
                yield chunk
        finally:
            latency = (time.time() - start_time) * 1000
            tokens = self._extract_stream_tokens(chunks, self._provider)

            self._tracker.track_call(
                provider=self._provider,
                model=model,
                tokens=tokens,
                latency=latency,
                success=True,
                error=None,
                metadata={"method": method_name, "stream": True},
            )


def format_cost(cost: float) -> str:
    """
    Format cost for display.

    Args:
        cost: Cost value

    Returns:
        Formatted string
    """
    if cost < 0.01:
        return f"${cost:.4f}"
    return f"${cost:.2f}"


def format_tokens(tokens: int) -> str:
    """
    Format token count for display.

    Args:
        tokens: Number of tokens

    Returns:
        Formatted string
    """
    if tokens >= 1_000_000:
        return f"{tokens / 1_000_000:.2f}M"
    elif tokens >= 1_000:
        return f"{tokens / 1_000:.2f}K"
    return str(tokens)


def parse_model_name(model: str) -> Dict[str, str]:
    """
    Parse model name into components.

    Args:
        model: Model identifier

    Returns:
        Dictionary with provider, model_name, version
    """
    parts = model.split("-")

    result = {"provider": "unknown", "model_name": model, "version": None}

    model_lower = model.lower()
    if "gpt" in model_lower or model_lower.startswith("o1") or model_lower.startswith("o3"):
        result["provider"] = "openai"
    elif "claude" in model_lower:
        result["provider"] = "anthropic"
    elif "gemini" in model_lower:
        result["provider"] = "google"
    elif "mistral" in model_lower or "codestral" in model_lower:
        result["provider"] = "mistral"
    elif "command" in model_lower or "embed" in model_lower:
        result["provider"] = "cohere"
    elif "deepseek" in model_lower:
        result["provider"] = "deepseek"
    elif "jamba" in model_lower:
        result["provider"] = "ai21"
    elif "llama" in model_lower and "/" in model_lower:
        result["provider"] = "together"
    elif "sonar" in model_lower:
        result["provider"] = "perplexity"

    return result


def calculate_rate_limit(calls: int, timeframe_seconds: int) -> float:
    """
    Calculate calls per second rate.

    Args:
        calls: Number of calls
        timeframe_seconds: Time period in seconds

    Returns:
        Calls per second
    """
    if timeframe_seconds == 0:
        return 0.0
    return calls / timeframe_seconds
