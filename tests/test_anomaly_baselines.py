"""
Event spikes are judged against calls to the same model.
"""

from datetime import datetime, timedelta

from stacksense.analytics.anomaly import detect_anomalies

NOW = datetime(2026, 6, 10, 12, 0)


def _event(minutes_ago, model, cost):
    return {
        "timestamp": NOW - timedelta(minutes=minutes_ago),
        "provider": "openai",
        "model": model,
        "cost": cost,
        "latency": 500.0,
        "total_tokens": 1000,
        "success": True,
    }


def _history():
    # Previous hour: many cheap calls and a handful of normal pricey ones.
    events = [_event(70 + i, "gpt-4o-mini", 0.0004) for i in range(30)]
    events += [_event(100 + i, "gpt-4o", 0.006) for i in range(6)]
    return events


def _cost_spikes(events):
    report = detect_anomalies(events, timeframe="1h", now=NOW)
    return [item for item in report["anomalies"] if item["type"] == "event_spike" and item["metric"] == "cost"]


def test_normal_calls_to_pricier_model_are_not_spikes():
    events = _history() + [_event(5, "gpt-4o", 0.0065), _event(6, "gpt-4o-mini", 0.0004)]
    assert _cost_spikes(events) == []


def test_real_spike_within_a_model_is_flagged():
    events = _history() + [_event(5, "gpt-4o", 0.06)]
    spikes = _cost_spikes(events)
    assert len(spikes) == 1
    assert spikes[0]["model"] == "gpt-4o"
    assert spikes[0]["baseline"] == 0.006


def test_models_without_enough_history_are_skipped():
    events = _history() + [_event(5, "o3", 0.5)]
    assert _cost_spikes(events) == []
