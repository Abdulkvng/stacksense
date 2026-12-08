#!/usr/bin/env python3
"""Rebuild stacksense/pricing/catalog.json from public price lists.

Sources, in priority order:
  1. LiteLLM's model_prices_and_context_window.json (MIT), the most complete
     community-maintained list of per-token prices across providers.
  2. OpenRouter's public /api/v1/models, which fills models LiteLLM lacks.

Prices are stored in USD per 1M tokens, keyed by StackSense provider name and
model id. Run from the repo root:  python scripts/sync_prices.py
"""

import json
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

LITELLM_URL = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
)
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
OUT = Path(__file__).resolve().parents[1] / "stacksense" / "pricing" / "catalog.json"

# Token-priced modes. Image, video, audio and search pricing doesn't fit input/output per token.
TOKEN_MODES = {"chat", "completion", "responses", "embedding", None}

# LiteLLM provider ids -> the provider names StackSense reports.
LITELLM_PROVIDERS = {
    "gemini": "google",
    "bedrock_converse": "bedrock",
    "cohere_chat": "cohere",
    "together_ai": "together",
    "fireworks_ai": "fireworks",
    "fireworks_ai-embedding-models": "fireworks",
    "dashscope": "qwen",
    "qwen_ai_platform": "qwen",
    "qwencloud": "qwen",
    "zai": "zhipu",
    "moonshot": "moonshot",
    "text-completion-openai": "openai",
    "text-completion-codestral": "mistral",
    "codestral": "mistral",
    "lambda_ai": "lambda",
    "bigmodel": "zhipu",
    "xiaomi_mimo": "xiaomi",
}

# OpenRouter vendor prefixes -> provider names, used to fill gaps in the first-party tables.
OPENROUTER_VENDORS = {
    "openai": "openai",
    "anthropic": "anthropic",
    "google": "google",
    "x-ai": "xai",
    "deepseek": "deepseek",
    "moonshotai": "moonshot",
    "qwen": "qwen",
    "z-ai": "zhipu",
    "meta": "meta",
    "meta-llama": "meta",
    "mistralai": "mistral",
    "minimax": "minimax",
    "xiaomi": "xiaomi",
    "cohere": "cohere",
    "amazon": "amazon",
    "ai21": "ai21",
    "perplexity": "perplexity",
}

# Region-pinned duplicates such as azure/eu/gpt-4o or bedrock/us-east-1/... carry surcharges.
REGION = re.compile(r"^(eu|us|global|apac|jp|au|ca|[a-z]{2}-[a-z]+-\d)$")


def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "stacksense-price-sync"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def per_million(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number < 0:  # OpenRouter uses -1 for routers with variable pricing
        return None
    return round(number * 1_000_000, 6)


def model_id(key, litellm_provider):
    """Strip the provider prefix LiteLLM puts on many keys; None for region-pinned variants."""
    parts = key.split("/")
    if parts[0] in (litellm_provider, litellm_provider.split("-")[0], "gemini"):
        parts = parts[1:]
    if len(parts) > 1 and REGION.match(parts[0]):
        return None
    return "/".join(parts).lower() if parts else None


def from_litellm(data, models):
    for key, spec in data.items():
        if not isinstance(spec, dict) or key == "sample_spec":
            continue
        if spec.get("mode") not in TOKEN_MODES:
            continue
        source_provider = spec.get("litellm_provider")
        input_price = per_million(spec.get("input_cost_per_token"))
        if not source_provider or input_price is None:
            continue
        name = model_id(key, source_provider)
        if not name:
            continue
        if source_provider.startswith("vertex_ai"):
            provider = "vertex_ai"  # vertex_ai-anthropic_models, vertex_ai-llama_models, ...
        else:
            provider = LITELLM_PROVIDERS.get(source_provider, source_provider)
        entry = {"input": input_price, "output": per_million(spec.get("output_cost_per_token")) or 0.0}
        cached = per_million(spec.get("cache_read_input_token_cost"))
        if cached is not None:
            entry["cached_input"] = cached
        # Unprefixed keys are LiteLLM's canonical entries; let them win over prefixed aliases.
        if name not in models.setdefault(provider, {}) or "/" not in key:
            models[provider][name] = entry


def from_openrouter(data, models):
    for item in data.get("data", []):
        slug = (item.get("id") or "").lower()
        if not slug or slug.startswith("~") or ":" in slug or "/" not in slug:
            continue
        pricing = item.get("pricing") or {}
        input_price = per_million(pricing.get("prompt"))
        output_price = per_million(pricing.get("completion"))
        if input_price is None or output_price is None:
            continue
        entry = {"input": input_price, "output": output_price}
        cached = per_million(pricing.get("input_cache_read"))
        if cached is not None:
            entry["cached_input"] = cached
        models.setdefault("openrouter", {})[slug] = entry

        vendor, name = slug.split("/", 1)
        provider = OPENROUTER_VENDORS.get(vendor)
        if provider:
            models.setdefault(provider, {}).setdefault(name, entry)


def main():
    models = {}
    from_litellm(fetch_json(LITELLM_URL), models)
    from_openrouter(fetch_json(OPENROUTER_URL), models)

    catalog = {
        "updated": date.today().isoformat(),
        "unit": "USD per 1M tokens",
        "sources": [LITELLM_URL, OPENROUTER_URL],
        "models": {provider: dict(sorted(table.items())) for provider, table in sorted(models.items())},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(catalog, separators=(",", ":"), sort_keys=False) + "\n")
    count = sum(len(table) for table in models.values())
    print(f"Wrote {count} models across {len(models)} providers to {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
