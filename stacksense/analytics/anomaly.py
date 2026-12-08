"""Lightweight anomaly detection for StackSense usage events."""

from datetime import datetime, timedelta, timezone
import math
from statistics import median
from typing import Any, Dict, Iterable, List, Optional


SEVERITY_RANK = {"critical": 3, "warning": 2, "info": 1}
MIN_MODEL_BASELINE = 5


def detect_anomalies(
    events: Iterable[Any],
    timeframe: str = "24h",
    limit: int = 8,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Detect unusual spend, latency, token, and error patterns.

    The detector compares the current selected window with the immediately
    preceding window when that data is present. Event-level spikes use a robust
    median/MAD baseline so a single large call does not hide itself by inflating
    the mean.
    """

    window = parse_timeframe(timeframe)
    current_now = _normalize_datetime(now or datetime.utcnow())
    current_start = current_now - window
    baseline_start = current_start - window

    normalized = [
        event
        for event in (_normalize_event(event) for event in events)
        if event.get("timestamp") is not None
    ]
    normalized.sort(key=lambda event: event["timestamp"])

    current_events = [event for event in normalized if event["timestamp"] >= current_start]
    baseline_events = [
        event for event in normalized if baseline_start <= event["timestamp"] < current_start
    ]
    baseline_for_events = baseline_events if len(baseline_events) >= 3 else current_events

    anomalies: List[Dict[str, Any]] = []
    anomalies.extend(_detect_aggregate_anomalies(current_events, baseline_events, timeframe))
    anomalies.extend(_detect_event_spikes(current_events, baseline_for_events))

    anomalies.sort(
        key=lambda item: (
            SEVERITY_RANK.get(item.get("severity", "info"), 0),
            float(item.get("score") or 0),
            item.get("timestamp") or "",
        ),
        reverse=True,
    )
    anomalies = anomalies[: max(1, min(limit, 25))]

    critical_count = sum(1 for item in anomalies if item.get("severity") == "critical")
    warning_count = sum(1 for item in anomalies if item.get("severity") == "warning")
    status = "alert" if critical_count else "watch" if anomalies else "clear"

    return {
        "generated_at": current_now.isoformat(),
        "timeframe": timeframe,
        "status": status,
        "current_events": len(current_events),
        "baseline_events": len(baseline_events),
        "critical_count": critical_count,
        "warning_count": warning_count,
        "anomalies": anomalies,
    }


def parse_timeframe(timeframe: str) -> timedelta:
    """Parse simple timeframe strings such as 1h, 24h, 7d, and 4w."""

    try:
        unit = str(timeframe)[-1].lower()
        value = int(str(timeframe)[:-1])
    except (TypeError, ValueError):
        return timedelta(hours=24)

    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    if unit == "w":
        return timedelta(weeks=value)
    return timedelta(hours=24)


def _detect_aggregate_anomalies(
    current_events: List[Dict[str, Any]],
    baseline_events: List[Dict[str, Any]],
    timeframe: str,
) -> List[Dict[str, Any]]:
    if not current_events or len(baseline_events) < 3:
        return []

    current = _window_summary(current_events)
    baseline = _window_summary(baseline_events)
    anomalies: List[Dict[str, Any]] = []

    cost_ratio = _safe_ratio(current["cost"], baseline["cost"])
    if current["cost"] > 0 and cost_ratio >= 2.0 and current["cost"] - baseline["cost"] > 0.005:
        anomalies.append(
            _aggregate_anomaly(
                metric="cost",
                severity="critical" if cost_ratio >= 4 else "warning",
                title="Spend velocity is running hot",
                description=(
                    "Current spend is "
                    f"{_format_multiplier(cost_ratio)} the previous {timeframe} window."
                ),
                value=current["cost"],
                baseline=baseline["cost"],
                score=cost_ratio,
            )
        )

    latency_ratio = _safe_ratio(current["avg_latency"], baseline["avg_latency"])
    if (
        current["avg_latency"] >= baseline["avg_latency"] + 250
        and latency_ratio >= 1.75
        and current["calls"] >= 3
    ):
        anomalies.append(
            _aggregate_anomaly(
                metric="latency",
                severity="critical" if latency_ratio >= 3 else "warning",
                title="Average latency jumped",
                description=(
                    "Mean response latency is "
                    f"{_format_multiplier(latency_ratio)} the previous window."
                ),
                value=current["avg_latency"],
                baseline=baseline["avg_latency"],
                score=latency_ratio,
            )
        )

    token_ratio = _safe_ratio(current["avg_tokens"], baseline["avg_tokens"])
    if current["avg_tokens"] >= baseline["avg_tokens"] + 500 and token_ratio >= 2.0:
        anomalies.append(
            _aggregate_anomaly(
                metric="tokens",
                severity="warning",
                title="Average token load increased",
                description=(
                    "Calls are using "
                    f"{_format_multiplier(token_ratio)} the prior-window token average."
                ),
                value=current["avg_tokens"],
                baseline=baseline["avg_tokens"],
                score=token_ratio,
            )
        )

    if (
        current["errors"] >= 2
        and current["error_rate"] >= 20
        and current["error_rate"] >= baseline["error_rate"] + 10
    ):
        anomalies.append(
            _aggregate_anomaly(
                metric="error_rate",
                severity="critical" if current["error_rate"] >= 50 else "warning",
                title="Error rate is elevated",
                description=(
                    "Failures account for "
                    f"{current['error_rate']:.1f}% of calls in the selected window."
                ),
                value=current["error_rate"],
                baseline=baseline["error_rate"],
                score=current["error_rate"] - baseline["error_rate"],
            )
        )

    return anomalies


def _detect_event_spikes(
    current_events: List[Dict[str, Any]],
    baseline_events: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    if len(baseline_events) < 3:
        return []

    # Compare each call with earlier calls to the same model. A global baseline makes
    # every ordinary call to a pricier model look like a spike next to cheap ones.
    events_by_model: Dict[tuple, List[Dict[str, Any]]] = {}
    for event in baseline_events:
        events_by_model.setdefault(_model_key(event), []).append(event)
    model_baselines = {
        key: {
            "cost": _series_baseline(event["cost"] for event in events),
            "latency": _series_baseline(event["latency"] for event in events),
            "tokens": _series_baseline(event["total_tokens"] for event in events),
        }
        for key, events in events_by_model.items()
        if len(events) >= MIN_MODEL_BASELINE
    }
    metric_labels = {
        "cost": "Cost",
        "latency": "Latency",
        "tokens": "Token",
    }
    ratio_floors = {
        "cost": 3.0,
        "latency": 3.0,
        "tokens": 3.0,
    }

    anomalies: List[Dict[str, Any]] = []
    for event in current_events:
        baselines = model_baselines.get(_model_key(event))
        if not baselines:
            continue
        for metric, baseline in baselines.items():
            raw_value = event.get("total_tokens") if metric == "tokens" else event.get(metric)
            value = float(raw_value or 0)
            if value <= 0 or baseline["count"] < 3:
                continue

            score = _robust_score(value, baseline)
            ratio = _safe_ratio(value, baseline["median"])
            is_spike = score >= 3.5 or ratio >= ratio_floors[metric]
            if not is_spike:
                continue

            severity = "critical" if score >= 8 or ratio >= 6 else "warning"
            provider = event.get("provider") or "unknown provider"
            model = event.get("model") or "unknown model"
            anomalies.append(
                {
                    "id": f"{metric}-{event.get('id') or event['timestamp'].isoformat()}",
                    "type": "event_spike",
                    "metric": metric,
                    "severity": severity,
                    "title": f"{metric_labels[metric]} spike on {provider}",
                    "description": (
                        f"{provider}/{model} landed at {_format_metric(metric, value)} "
                        f"against a {_format_metric(metric, baseline['median'])} median."
                    ),
                    "value": round(value, 6),
                    "baseline": round(float(baseline["median"]), 6),
                    "score": round(float(max(score, ratio)), 2),
                    "timestamp": event["timestamp"].isoformat(),
                    "provider": provider,
                    "model": model,
                    "event_id": event.get("id"),
                }
            )

    return anomalies


def _model_key(event: Dict[str, Any]) -> tuple:
    return (event.get("provider") or "", event.get("model") or "")


def _aggregate_anomaly(
    metric: str,
    severity: str,
    title: str,
    description: str,
    value: float,
    baseline: float,
    score: float,
) -> Dict[str, Any]:
    return {
        "id": f"aggregate-{metric}",
        "type": "aggregate_shift",
        "metric": metric,
        "severity": severity,
        "title": title,
        "description": description,
        "value": round(float(value or 0), 6),
        "baseline": round(float(baseline or 0), 6),
        "score": round(float(score or 0), 2),
        "timestamp": None,
    }


def _window_summary(events: List[Dict[str, Any]]) -> Dict[str, float]:
    calls = len(events)
    cost = sum(float(event.get("cost") or 0) for event in events)
    latency = sum(float(event.get("latency") or 0) for event in events)
    tokens = sum(float(event.get("total_tokens") or 0) for event in events)
    errors = sum(1 for event in events if not event.get("success", True))
    return {
        "calls": calls,
        "cost": cost,
        "avg_latency": latency / calls if calls else 0.0,
        "avg_tokens": tokens / calls if calls else 0.0,
        "errors": errors,
        "error_rate": (errors / calls * 100) if calls else 0.0,
    }


def _series_baseline(values: Iterable[float]) -> Dict[str, float]:
    clean_values = [float(value or 0) for value in values if float(value or 0) >= 0]
    if not clean_values:
        return {"count": 0, "mean": 0.0, "median": 0.0, "std": 0.0, "mad": 0.0}

    center = float(median(clean_values))
    mean = sum(clean_values) / len(clean_values)
    variance = sum((value - mean) ** 2 for value in clean_values) / len(clean_values)
    mad = float(median(abs(value - center) for value in clean_values))
    return {
        "count": len(clean_values),
        "mean": mean,
        "median": center,
        "std": math.sqrt(variance),
        "mad": mad,
    }


def _robust_score(value: float, baseline: Dict[str, float]) -> float:
    center = float(baseline.get("median") or 0)
    mad = float(baseline.get("mad") or 0)
    # Spread this small relative to the values is float rounding, not real variation.
    noise = abs(center) * 1e-9
    if mad > noise:
        return max(0.0, (value - center) / (1.4826 * mad))

    std = float(baseline.get("std") or 0)
    mean = float(baseline.get("mean") or 0)
    if std > noise:
        return max(0.0, (value - mean) / std)

    if center > 0:
        return _safe_ratio(value, center)
    return 0.0


def _normalize_event(event: Any) -> Dict[str, Any]:
    timestamp = _normalize_datetime(_read(event, "timestamp"))
    return {
        "id": _read(event, "id"),
        "timestamp": timestamp,
        "provider": _read(event, "provider"),
        "model": _read(event, "model"),
        "total_tokens": float(_read(event, "total_tokens", 0) or 0),
        "cost": float(_read(event, "cost", 0.0) or 0.0),
        "latency": float(_read(event, "latency", 0.0) or 0.0),
        "success": bool(_read(event, "success", True)),
    }


def _read(event: Any, key: str, default: Any = None) -> Any:
    if isinstance(event, dict):
        if key in event:
            return event[key]
        if key == "total_tokens":
            return event.get("tokens", {}).get("total", default)
        return default
    return getattr(event, key, default)


def _normalize_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None

    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _safe_ratio(value: float, baseline: float) -> float:
    if baseline <= 0:
        return float("inf") if value > 0 else 0.0
    return float(value) / float(baseline)


def _format_multiplier(value: float) -> str:
    if math.isinf(value):
        return "above"
    return f"{value:.1f}x"


def _format_metric(metric: str, value: float) -> str:
    if metric == "cost":
        if 0 < value < 0.01:
            return f"${value:.6f}"
        return f"${value:.2f}"
    if metric == "latency":
        return f"{value:.0f}ms"
    if metric == "tokens":
        return f"{value:,.0f} tokens"
    return f"{value:.2f}"
