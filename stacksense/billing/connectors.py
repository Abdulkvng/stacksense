"""
Clients for the cost reports OpenAI, Anthropic and OpenRouter expose to account admins.

Each fetcher returns {(day, model): usd} for whole UTC days in [start, end). Only
read-only report endpoints are called; the admin key is never used for anything else.
"""

from collections import defaultdict
from datetime import date, datetime, time, timezone
from typing import Callable, Dict, Tuple

import requests

DailyCosts = Dict[Tuple[date, str], float]

TIMEOUT_SECONDS = 20
MAX_PAGES = 50

OPENAI_COSTS_URL = "https://api.openai.com/v1/organization/costs"
ANTHROPIC_COST_URL = "https://api.anthropic.com/v1/organizations/analytics/cost"
OPENROUTER_ACTIVITY_URL = "https://openrouter.ai/api/v1/activity"
ANTHROPIC_HEADERS = {
    "anthropic-version": "2026-10-21",
    "anthropic-beta": "analytics-usage-cost-2026-08-24",
}


class BillingError(RuntimeError):
    """A provider refused or failed a cost report request. The message is safe to show."""


def _utc_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def _get(url: str, headers: Dict[str, str], params) -> dict:
    try:
        response = requests.get(url, headers=headers, params=params, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise BillingError("Could not reach the provider. Try again in a few minutes.") from exc
    if response.status_code in (401, 403):
        raise BillingError(
            "The provider rejected this key. Cost reports need an admin or management key, "
            "not a regular API key."
        )
    if response.status_code == 429:
        raise BillingError("The provider is rate limiting cost reports. Try again later.")
    if not response.ok:
        raise BillingError(
            f"The provider returned HTTP {response.status_code} for the cost report."
        )
    return response.json()


def fetch_openai_costs(api_key: str, start: date, end: date) -> DailyCosts:
    """Daily cost per model from OpenAI's Costs API (GET /v1/organization/costs)."""
    headers = {"Authorization": f"Bearer {api_key}"}
    params = {
        "start_time": int(_utc_midnight(start).timestamp()),
        "end_time": int(_utc_midnight(end).timestamp()),
        "bucket_width": "1d",
        "group_by": "line_item",
        "limit": 31,
    }
    costs: DailyCosts = defaultdict(float)
    for _ in range(MAX_PAGES):
        body = _get(OPENAI_COSTS_URL, headers, params)
        for bucket in body.get("data", []):
            day = datetime.fromtimestamp(bucket["start_time"], tz=timezone.utc).date()
            for result in bucket.get("results", []):
                amount = float((result.get("amount") or {}).get("value") or 0)
                # Line items read like "gpt-4o-2024-08-06, input"; the model is the first part.
                line_item = result.get("line_item") or ""
                costs[(day, line_item.split(",")[0].strip())] += amount
        if not body.get("next_page"):
            break
        params["page"] = body["next_page"]
    return dict(costs)


def fetch_anthropic_costs(api_key: str, start: date, end: date) -> DailyCosts:
    """Daily cost per model from Anthropic's Usage and Cost Analytics API."""
    headers = {"x-api-key": api_key, **ANTHROPIC_HEADERS}
    params = {
        "starting_at": _utc_midnight(start).isoformat().replace("+00:00", "Z"),
        "ending_at": _utc_midnight(end).isoformat().replace("+00:00", "Z"),
        "time_bucket_width": "1d",
        "group_by[]": "model",
        "limit": 1000,
    }
    costs: DailyCosts = defaultdict(float)
    for _ in range(MAX_PAGES):
        body = _get(ANTHROPIC_COST_URL, headers, params)
        for row in body.get("data", []):
            day = datetime.fromisoformat(row["starting_at"].replace("Z", "+00:00")).date()
            model = (row.get("group") or {}).get("model") or ""
            # Amounts are decimal strings in cents: "41280.000000" is $412.80.
            costs[(day, model)] += float((row.get("cost") or {}).get("amount") or 0) / 100
        if not body.get("has_more"):
            break
        params["page"] = body["next_page"]
    return dict(costs)


def fetch_openrouter_costs(api_key: str, start: date, end: date) -> DailyCosts:
    """
    Daily cost per model from OpenRouter's activity report (GET /api/v1/activity).

    The report always covers the last 30 completed UTC days. Only `usage` (credits
    OpenRouter charged) counts; bring-your-own-key cost is billed by the model's own
    provider and shows up on that provider's bill instead.
    """
    body = _get(OPENROUTER_ACTIVITY_URL, {"Authorization": f"Bearer {api_key}"}, {})
    costs: DailyCosts = defaultdict(float)
    for row in body.get("data", []):
        day = date.fromisoformat(row["date"])
        if start <= day < end:
            costs[(day, row.get("model") or "")] += float(row.get("usage") or 0)
    return dict(costs)


PROVIDERS: Dict[str, Callable[[str, date, date], DailyCosts]] = {
    "openai": fetch_openai_costs,
    "anthropic": fetch_anthropic_costs,
    "openrouter": fetch_openrouter_costs,
}


def fetch_daily_costs(provider: str, api_key: str, start: date, end: date) -> DailyCosts:
    """Daily billed cost per model for a supported provider."""
    if provider not in PROVIDERS:
        raise BillingError(f"Billing reports aren't supported for {provider} yet.")
    return PROVIDERS[provider](api_key, start, end)
