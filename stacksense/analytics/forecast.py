"""
Month-to-date spend, month-end projection and budget status.
"""

import calendar
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, Optional, Tuple

RUN_RATE_DAYS = 7


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def forecast_start(now: datetime) -> datetime:
    """Earliest timestamp forecast_month needs: the month start or the run-rate window, whichever is first."""
    return min(month_start(now), now - timedelta(days=RUN_RATE_DAYS))


def forecast_month(costs: Iterable[Tuple[datetime, float]], now: datetime) -> Dict[str, Any]:
    """
    Project this month's spend from recent daily spend.

    The run rate is the average spend per day over the last 7 days, so a spike
    early in the month fades out of the projection within a week.

    Args:
        costs: (timestamp, cost) pairs from forecast_start(now) onward
        now: Current UTC time
    """
    start = month_start(now)
    run_rate_from = now - timedelta(days=RUN_RATE_DAYS)
    daily: Dict[date, float] = {}
    recent = 0.0
    for timestamp, cost in costs:
        cost = float(cost or 0)
        if timestamp >= start:
            daily[timestamp.date()] = daily.get(timestamp.date(), 0.0) + cost
        if timestamp >= run_rate_from:
            recent += cost
    return forecast_from_totals(daily, recent, now)


def forecast_from_totals(
    daily_costs: Dict[date, float], recent: float, now: datetime
) -> Dict[str, Any]:
    """
    Same as forecast_month, from totals the database already summed.

    Args:
        daily_costs: Spend per day from the start of this month onward
        recent: Spend from now - RUN_RATE_DAYS onward
        now: Current UTC time
    """
    start = month_start(now)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    daily: Dict[date, float] = {start.date() + timedelta(days=i): 0.0 for i in range(now.day)}
    month_to_date = 0.0
    for day, cost in daily_costs.items():
        daily[day] = daily.get(day, 0.0) + cost
        month_to_date += cost

    run_rate = recent / RUN_RATE_DAYS
    month_end = start.replace(day=days_in_month) + timedelta(days=1)
    days_left = (month_end - now).total_seconds() / 86400

    return {
        "month": now.strftime("%Y-%m"),
        "month_to_date": round(month_to_date, 4),
        "run_rate_per_day": round(run_rate, 4),
        "projected": round(month_to_date + run_rate * days_left, 4),
        "days_elapsed": now.day,
        "days_in_month": days_in_month,
        "daily": [
            {"date": day.isoformat(), "cost": round(cost, 6)} for day, cost in sorted(daily.items())
        ],
    }


def budget_status(
    month_to_date: float, projected: float, limit: float, threshold_pct: Optional[int] = 80
) -> str:
    """Return over, at_risk, warning or ok for a monthly budget."""
    if limit <= 0 or month_to_date >= limit:
        return "over"
    if projected >= limit:
        return "at_risk"
    if month_to_date >= limit * (threshold_pct or 80) / 100:
        return "warning"
    return "ok"
