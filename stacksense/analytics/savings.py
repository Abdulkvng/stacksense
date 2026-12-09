"""
Model-swap savings estimates.

For each model with recorded usage, prices the same token volume on a cheaper model
from the same provider. The estimate covers price only: it says nothing about whether
the cheaper model's answers are good enough, so treat each one as a candidate to test.
"""

from datetime import timedelta
from typing import Any, Dict, Iterable, List, Optional

from stacksense.monitoring.tracker import MetricsTracker

# Cheaper model to try for each model, keyed by MetricsTracker.PRICING names.
CHEAPER_ALTERNATIVES: Dict[str, Dict[str, str]] = {
    "openai": {
        "gpt-6.2-astra": "gpt-6.2-sol",
        "gpt-6-astra": "gpt-6.2-sol",
        "gpt-6.2-sol": "gpt-6.1-terra",
        "gpt-6.1-sol": "gpt-6.1-terra",
        "gpt-6-sol": "gpt-6.1-terra",
        "gpt-6.1-terra": "gpt-6-luna",
        "gpt-5.6-sol": "gpt-5.6-terra",
        "gpt-5.6-terra": "gpt-5.6-luna",
        "gpt-5.5-pro": "gpt-5.5",
        "gpt-5.5": "gpt-5.4",
        "gpt-5.4-pro": "gpt-5.4",
        "gpt-5.4": "gpt-5.4-mini",
        "gpt-5.4-mini": "gpt-5.4-nano",
        "gpt-5.2-pro": "gpt-5.2",
        "gpt-5.2": "gpt-5-mini",
        "gpt-5-pro": "gpt-5",
        "gpt-5": "gpt-5-mini",
        "gpt-4.1": "gpt-4.1-mini",
        "gpt-4": "gpt-4o",
        "gpt-4-turbo": "gpt-4o",
        "gpt-4o": "gpt-4o-mini",
        "o1": "o3-mini",
        "o3-pro": "o3",
        "o3": "o3-mini",
    },
    "anthropic": {
        "claude-fable-5-2": "claude-opus-5-5",
        "claude-fable-5-1": "claude-opus-5-5",
        "claude-fable-5": "claude-opus-5-5",
        "claude-opus-5-5": "claude-sonnet-5-5",
        "claude-opus-5": "claude-sonnet-5-5",
        "claude-opus-4-8": "claude-sonnet-5-5",
        "claude-opus-4-7": "claude-sonnet-5-5",
        "claude-opus-4-6": "claude-sonnet-5-5",
        "claude-opus-4-5": "claude-sonnet-5-5",
        "claude-opus-4": "claude-sonnet-5-5",
        "claude-3-opus": "claude-sonnet-5-5",
        "claude-sonnet-5-5": "claude-haiku-5-5",
        "claude-sonnet-5": "claude-haiku-5-5",
        "claude-sonnet-4-6": "claude-sonnet-5-5",
        "claude-sonnet-4": "claude-sonnet-5-5",
        "claude-3-5-sonnet": "claude-sonnet-5-5",
        "claude-haiku-4-5": "claude-haiku-5-5",
    },
    "google": {
        "gemini-4-carbon": "gemini-4-neon",
        "gemini-4-argon": "gemini-4-neon",
        "gemini-4-neon": "gemini-4-hydrogen",
        "gemini-4-hydrogen": "gemini-3.8-flash",
        "gemini-3.1-pro": "gemini-3.8-flash",
        "gemini-3.8-flash": "gemini-3.5-flash-lite",
        "gemini-3.6-flash": "gemini-3.5-flash-lite",
        "gemini-3-flash": "gemini-3.1-flash-lite",
        "gemini-1.5-pro": "gemini-2.0-flash",
    },
    "xai": {"grok-4.7": "grok-4.3", "grok-4.6": "grok-4.3", "grok-4.5": "grok-4.3"},
    "mistral": {"magistral-medium": "magistral-small", "mistral-large": "mistral-small"},
    "cohere": {"command-r-plus": "command-r"},
    "deepseek": {"deepseek-v4-pro": "deepseek-v4-flash", "deepseek-reasoner": "deepseek-chat"},
    "qwen": {
        "qwen4-max": "qwen3.7-plus",
        "qwen3.8-max": "qwen3.7-plus",
        "qwen-max": "qwen-plus",
        "qwen-plus": "qwen-flash",
    },
    "zhipu": {"glm-5.4": "glm-5.3-flash", "glm-5.3": "glm-5.3-flash"},
    "meta": {"muse-wonder": "muse-spark", "muse-spark": "muse-ember"},
    "ai21": {"jamba-1.5-large": "jamba-1.5-mini"},
    "perplexity": {"sonar-pro": "sonar", "sonar-reasoning-pro": "sonar-reasoning"},
}

MONTH = timedelta(days=30)


def pricing_key(provider: str, model: Optional[str]) -> Optional[str]:
    """Match a recorded model ID (often dated, e.g. claude-sonnet-4-20250514) to a price-table name."""
    prices = MetricsTracker.PRICING.get((provider or "").lower(), {})
    model_id = (model or "").lower()
    if not model_id:
        return None
    for name in prices:
        if name.lower() == model_id:
            return name
    matches = [name for name in prices if name != "default" and name.lower() in model_id]
    return max(matches, key=len) if matches else None


def token_cost(provider: str, name: str, input_tokens: int, output_tokens: int) -> float:
    price = MetricsTracker.PRICING[provider][name]
    return (
        input_tokens * price.get("input", 0) + output_tokens * price.get("output", 0)
    ) / 1_000_000


def find_savings(usage: Iterable[Dict[str, Any]], window: timedelta) -> Dict[str, Any]:
    """
    Estimate savings from switching models.

    Args:
        usage: Rows with provider, model, calls, input_tokens, output_tokens and cost
        window: Time span the usage covers, used to scale savings to a 30-day month

    Returns:
        Recommendations sorted by savings, plus totals
    """
    month_factor = MONTH / window if window.total_seconds() > 0 else 1.0
    recommendations: List[Dict[str, Any]] = []

    for row in usage:
        provider = (row.get("provider") or "").lower()
        current = pricing_key(provider, row.get("model"))
        alternative = CHEAPER_ALTERNATIVES.get(provider, {}).get(current or "")
        if not alternative:
            continue

        calls = int(row.get("calls") or 0)
        input_tokens = int(row.get("input_tokens") or 0)
        output_tokens = int(row.get("output_tokens") or 0)
        current_cost = token_cost(provider, current, input_tokens, output_tokens)
        alternative_cost = token_cost(provider, alternative, input_tokens, output_tokens)
        savings = current_cost - alternative_cost
        if calls == 0 or savings <= 0:
            continue

        recommendations.append(
            {
                "provider": provider,
                "model": row.get("model"),
                "alternative": alternative,
                "calls": calls,
                "recorded_cost": round(float(row.get("cost") or 0), 6),
                "current_cost": round(current_cost, 6),
                "alternative_cost": round(alternative_cost, 6),
                "savings": round(savings, 6),
                "savings_pct": round(savings / current_cost * 100, 1),
                "monthly_savings": round(savings * month_factor, 2),
                "avg_input_tokens": round(input_tokens / calls),
                "avg_output_tokens": round(output_tokens / calls),
            }
        )

    recommendations.sort(key=lambda item: item["savings"], reverse=True)
    return {
        "recommendations": recommendations,
        "total_savings": round(sum(item["savings"] for item in recommendations), 6),
        "monthly_savings": round(sum(item["monthly_savings"] for item in recommendations), 2),
    }
