"""
Tests for the dashboard queries that have to hold up on large event tables:
SQL aggregation, recent-events pagination and tag filter, and /healthz.
"""

from datetime import datetime, timedelta

import pytest

from stacksense.analytics.anomaly import detect_anomalies
from stacksense.analytics.forecast import forecast_month, forecast_start
from stacksense.dashboard.server import _get_time_bucket, create_app
from stacksense.database.models import Event

TAGS = [{"feature": "search"}, {"feature": "chat"}, {}, {"feature": "search", "customer": "acme"}]


@pytest.fixture
def seeded(monkeypatch, tmp_path, temp_db):
    for name in ("STACKSENSE_DEV_MODE", "STACKSENSE_GOOGLE_CLIENT_ID", "STACKSENSE_GOOGLE_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))
    now = datetime.utcnow()
    with temp_db.get_session() as session:
        # Inserted oldest first, like real traffic, so ids rise with time.
        # This older event only shows up in the forecast run rate or month.
        session.add(
            Event(
                timestamp=now - timedelta(days=5, hours=3),
                project_id="demo",
                environment="production",
                provider="openai",
                model="gpt-4o",
                total_tokens=50,
                cost=2.5,
                metadata_={},
            )
        )
        for index in reversed(range(40)):
            session.add(
                Event(
                    # Spread over the last ~20 hours, with odd seconds and microseconds.
                    timestamp=now - timedelta(minutes=30 * index, seconds=index + 20, microseconds=index * 997),
                    project_id="demo",
                    environment="production",
                    provider="openai" if index % 2 else "anthropic",
                    model="gpt-4o" if index % 2 else "claude-sonnet-4",
                    input_tokens=100 * index,
                    output_tokens=10 * index,
                    total_tokens=110 * index,
                    cost=0.013 * (index + 1),
                    latency=200.0 + index,
                    success=index % 7 != 0,
                    metadata_={"tags": TAGS[index % 4]},
                )
            )
    client = create_app(db_manager=temp_db, local_auth=True).test_client()
    client.get("/local/login")
    return client, temp_db


def _all_events(db):
    with db.get_session() as session:
        events = session.query(Event).order_by(Event.timestamp).all()
        session.expunge_all()
        return events


@pytest.mark.parametrize("interval", ["1h", "1d", "5m"])
def test_usage_over_time_matches_python_buckets(seeded, interval):
    client, db = seeded
    expected = {}
    cutoff = datetime.utcnow() - timedelta(hours=24)
    for event in _all_events(db):
        if event.timestamp < cutoff:
            continue
        bucket = expected.setdefault(
            _get_time_bucket(event.timestamp, interval), {"calls": 0, "tokens": 0, "cost": 0.0}
        )
        bucket["calls"] += 1
        bucket["tokens"] += event.total_tokens or 0
        bucket["cost"] += event.cost or 0.0

    data = client.get(f"/api/metrics/usage-over-time?timeframe=24h&interval={interval}").get_json()

    assert [row["timestamp"] for row in data] == sorted(expected)
    for row in data:
        assert row["calls"] == expected[row["timestamp"]]["calls"]
        assert row["tokens"] == expected[row["timestamp"]]["tokens"]
        assert row["cost"] == pytest.approx(expected[row["timestamp"]]["cost"])


def test_forecast_matches_per_row_forecast(seeded):
    client, db = seeded
    now = datetime.utcnow()
    rows = [(event.timestamp, event.cost) for event in _all_events(db) if event.timestamp >= forecast_start(now)]
    expected = forecast_month(rows, now)

    data = client.get("/api/spend/forecast").get_json()

    assert data["month"] == expected["month"]
    assert data["month_to_date"] == pytest.approx(expected["month_to_date"])
    assert data["run_rate_per_day"] == pytest.approx(expected["run_rate_per_day"])
    assert data["projected"] == pytest.approx(expected["projected"], abs=1e-3)
    assert [day["date"] for day in data["daily"]] == [day["date"] for day in expected["daily"]]
    for got, want in zip(data["daily"], expected["daily"]):
        assert got["cost"] == pytest.approx(want["cost"])


def test_budget_forecast_respects_budget_scope(seeded):
    client, _ = seeded
    other = client.post("/api/budgets", json={"name": "Other", "project_id": "other", "monthly_limit": 5})
    assert other.get_json()["month_to_date"] == 0
    demo = client.post("/api/budgets", json={"name": "Demo", "project_id": "demo", "monthly_limit": 1000})
    assert demo.get_json()["month_to_date"] == pytest.approx(client.get("/api/spend/forecast").get_json()["month_to_date"])


def test_anomalies_match_full_rows(seeded):
    client, db = seeded
    with db.get_session() as session:
        session.add(
            Event(
                timestamp=datetime.utcnow() - timedelta(minutes=10),
                project_id="demo",
                environment="production",
                provider="openai",
                model="gpt-4o",
                total_tokens=90_000,
                cost=40.0,
                latency=30_000.0,
                success=True,
            )
        )
    data = client.get("/api/metrics/anomalies?timeframe=24h&limit=25").get_json()
    expected = detect_anomalies(_all_events(db), timeframe="24h", limit=25, now=datetime.utcnow())
    data.pop("generated_at")
    expected.pop("generated_at")
    assert data["anomalies"]  # the spike above gives the detector something to find
    assert data == expected


def test_live_stats_last_minute_aggregates(seeded):
    client, db = seeded
    now = datetime.utcnow()
    recent = [event for event in _all_events(db) if event.timestamp >= now - timedelta(minutes=1)]
    assert recent  # the newest seeded event is 20 seconds old

    live = client.get("/api/live/stats").get_json()["live"]

    assert live["calls_last_minute"] == len(recent)
    assert live["cost_last_minute"] == pytest.approx(sum(event.cost for event in recent))
    assert live["tokens_last_minute"] == sum(event.total_tokens for event in recent)


def test_live_stats_empty_minute(seeded):
    client, db = seeded
    with db.get_session() as session:
        session.query(Event).filter(Event.timestamp >= datetime.utcnow() - timedelta(minutes=5)).delete()
    live = client.get("/api/live/stats").get_json()["live"]
    assert live["calls_last_minute"] == 0
    assert live["cost_last_minute"] == 0
    assert live["tokens_last_minute"] == 0


def test_recent_events_pages_with_before_id(seeded):
    client, _ = seeded
    first = client.get("/api/events/recent?limit=15").get_json()
    assert len(first) == 15

    seen = [event["id"] for event in first]
    page = first
    while page:
        page = client.get(f"/api/events/recent?limit=15&before_id={page[-1]['id']}").get_json()
        seen.extend(event["id"] for event in page)

    assert len(seen) == len(set(seen)) == 41
    everything = client.get("/api/events/recent?limit=200").get_json()
    assert [event["id"] for event in everything] == seen


def test_recent_events_order_is_newest_first_then_id(seeded):
    client, _ = seeded
    events = client.get("/api/events/recent?limit=200").get_json()
    keys = [(event["timestamp"], event["id"]) for event in events]
    assert keys == sorted(keys, reverse=True)


def test_recent_events_tag_filter(seeded):
    client, _ = seeded
    search = client.get("/api/events/recent?limit=200&tag=feature:search").get_json()
    assert len(search) == 20
    assert all(event["metadata"]["tags"]["feature"] == "search" for event in search)

    acme = client.get("/api/events/recent?limit=200&tag=customer:acme").get_json()
    assert len(acme) == 10

    untagged = client.get("/api/events/recent?limit=200&tag=feature:(untagged)").get_json()
    assert len(untagged) == 11  # 10 seeded with {} tags plus the old event with no tags at all
    assert all("feature" not in event["metadata"].get("tags", {}) for event in untagged)

    assert client.get("/api/events/recent?tag=feature:nope").get_json() == []


def test_recent_events_tag_filter_with_pagination(seeded):
    client, _ = seeded
    first = client.get("/api/events/recent?limit=8&tag=feature:search").get_json()
    second = client.get(f"/api/events/recent?limit=8&tag=feature:search&before_id={first[-1]['id']}").get_json()
    assert len(first) == 8
    assert len(second) == 8
    assert not {event["id"] for event in first} & {event["id"] for event in second}


def test_healthz_ok_without_sign_in(monkeypatch, temp_db):
    monkeypatch.delenv("STACKSENSE_DEV_MODE", raising=False)
    response = create_app(db_manager=temp_db, local_auth=True).test_client().get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"ok": True}


def test_healthz_503_when_database_fails(monkeypatch, temp_db):
    monkeypatch.delenv("STACKSENSE_DEV_MODE", raising=False)
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    def broken_session():
        raise RuntimeError("database is down")

    monkeypatch.setattr(temp_db, "get_session", broken_session)
    response = client.get("/healthz")
    assert response.status_code == 503
    assert response.get_json() == {"ok": False}
