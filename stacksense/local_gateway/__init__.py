"""
Local LLM gateway: point an app's OpenAI base URL at it and every call is tracked.

    stacksense gateway --port 4000

It runs on your own machine or infrastructure, forwards requests unchanged to the provider
with the caller's own API key, and records only cost, tokens, latency, model and status.
Needs the gateway extra: pip install "stacksense[gateway]".
"""

from stacksense.local_gateway.proxy import Gateway

__all__ = ["Gateway"]
