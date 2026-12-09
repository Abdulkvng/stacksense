"""
Read the model and token usage out of a provider response as it passes through the gateway.

Only those numbers are kept. Each JSON body or stream event is parsed, the usage fields are
copied out, and the rest (prompts, completions, embeddings) is dropped right away.
"""

import json
from typing import Any, Dict, Optional

from stacksense.utils.helpers import extract_usage

# Non-streaming bodies are parsed once they end. Anything bigger is passed through untracked
# rather than held in memory (only very large embedding batches get near this).
MAX_JSON_BODY = 32 * 1024 * 1024


class UsageReader:
    """Collects model, usage and error type from a response fed to it in pieces."""

    def __init__(self, streaming: bool):
        self.streaming = streaming
        self.model: Optional[str] = None
        self.tokens: Optional[Dict[str, int]] = None
        self.error: Optional[str] = None
        self._buffer = bytearray()
        self._too_big = False

    def feed(self, data: bytes) -> None:
        if self.streaming:
            # Server-sent events: only the unfinished last line stays buffered.
            self._buffer += data
            *lines, rest = self._buffer.split(b"\n")
            self._buffer = rest
            for line in lines:
                self._read_line(line)
        elif not self._too_big:
            self._buffer += data
            if len(self._buffer) > MAX_JSON_BODY:
                self._too_big = True
                self._buffer = bytearray()

    def finish(self) -> None:
        if self.streaming:
            self._read_line(self._buffer)
        else:
            self._read(_loads(self._buffer))
        self._buffer = bytearray()

    def _read_line(self, line: bytes) -> None:
        line = line.strip()
        if line.startswith(b"data:"):
            payload = line[5:].strip()
            if payload and payload != b"[DONE]":
                self._read(_loads(payload))

    def _read(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        error = data.get("error")
        if isinstance(error, dict):
            self.error = str(error.get("type") or error.get("code") or "error")
        elif data.get("type") in ("error", "response.failed"):
            self.error = str(data["type"])

        # Chat completions, embeddings and Anthropic messages report at the top level, Responses
        # API stream events under "response", Anthropic's message_start under "message".
        for container in (data, data.get("response"), data.get("message")):
            if not isinstance(container, dict):
                continue
            if isinstance(container.get("model"), str) and container["model"]:
                self.model = container["model"]
            if container.get("usage"):
                self._add_usage(extract_usage(container))

    def _add_usage(self, usage: Optional[Dict[str, int]]) -> None:
        # Providers report running totals, so the largest value seen for each side is the total.
        if not usage:
            return
        if self.tokens is None:
            self.tokens = dict(usage)
            return
        for side in ("input", "output"):
            self.tokens[side] = max(self.tokens.get(side, 0), usage.get(side, 0))


def _loads(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None
