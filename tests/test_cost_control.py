"""
Tests for savings estimates, spend forecasting, budgets and tag attribution.
"""

from datetime import datetime, timedelta

import pytest

import stacksense
from stacksense.analytics.forecast import budget_status, forecast_month
from stacksense.analytics.savings import find_savings, pricing_key
from stacksense.dashboard.server import create_app
from stacksense.database.models import Event
from stacksense.tagging import current_tags


# ---- savings ----


def test_pricing_key_matches_dated_and_longest_names():
    assert pricing_key("anthropic", "claude-sonnet-4-20250514") == "claude-sonnet-4"
    assert pricing_key("openai", "gpt-4o-mini-2024-07-18") == "gpt-4o-mini"
    assert pricing_key("openai", "gpt-4o") == "gpt-4o"
    assert pricing_key("openai", None) is None


def test_find_savings_prices_same_tokens_on_cheaper_model():
    usage = [
        {"provider": "openai", "model": "gpt-4o", "calls": 10, "input_tokens": 1_000_000, "output_tokens": 100_000, "cost": 3.5},
        {"provider": "openai", "model": "gpt-4o-mini", "calls": 5, "input_tokens": 1000, "output_tokens": 1000, "cost": 0.001},
    ]

    result = find_savings(usage, timedelta(days=15))

    assert len(result["recommendations"]) == 1
    rec = result["recommendations"][0]
    assert rec["alternative"] == "gpt-4o-mini"
    # gpt-4o: 2.50 + 1.00 = 3.50; gpt-4o-mini: 0.15 + 0.06 = 0.21
    assert rec["current_cost"] == pytest.approx(3.5)
    assert rec["alternative_cost"] == pytest.approx(0.21)
    assert rec["savings"] == pytest.approx(3.29)
    assert rec["monthly_savings"] == pytest.approx(6.58)  # 15-day window doubled
    assert rec["avg_output_tokens"] == 10_000


def test_find_savings_skips_unknown_models():
    usage = [{"provider": "groq", "model": "llama-3.3-70b-versatile", "calls": 3, "input_tokens": 10, "output_tokens": 10}]
    assert find_savings(usage, timedelta(days=1))["recommendations"] == []


# ---- forecast ----


def test_forecast_projects_from_last_seven_days():
    now = datetime(2026, 6, 10, 12, 0)
    costs = [(now - timedelta(days=day, hours=1), 7.0) for day in range(7)]  # $7/day for 7 days
    costs.append((datetime(2026, 6, 1, 1), 100.0))  # an early spike outside the run-rate window

    result = forecast_month(costs, now)

    assert result["month_to_date"] == pytest.approx(149.0)
    assert result["run_rate_per_day"] == pytest.approx(7.0)
    # 20.5 days remain in June after noon on the 10th
    assert result["projected"] == pytest.approx(149.0 + 7.0 * 20.5)
    assert len(result["daily"]) == 10


def test_forecast_run_rate_includes_last_month_at_month_start():
    now = datetime(2026, 7, 2, 0, 0)
    result = forecast_month([(datetime(2026, 6, 28), 14.0)], now)
    assert result["month_to_date"] == 0
    assert result["run_rate_per_day"] == pytest.approx(2.0)


@pytest.mark.parametrize(
    "mtd, projected, expected",
    [(100, 120, "over"), (50, 120, "at_risk"), (85, 95, "warning"), (10, 50, "ok")],
)
def test_budget_status(mtd, projected, expected):
    assert budget_status(mtd, projected, 100, 80) == expected


# ---- tags ----


def test_tags_nest_and_reset():
    assert current_tags() == {}
    with stacksense.tags(feature="search"):
        with stacksense.tags(customer="acme", feature="chat"):
            assert current_tags() == {"feature": "chat", "customer": "acme"}
        assert current_tags() == {"feature": "search"}
    assert current_tags() == {}


def test_tracker_records_active_tags():
    tracker = stacksense.MetricsTracker(stacksense.Settings(enable_database=False))
    with stacksense.tags(feature="search"):
        tracker.track_call("openai", "gpt-4o", tokens={"input": 10, "output": 5})
    tracker.track_call("openai", "gpt-4o", tokens={"input": 10, "output": 5})

    events = tracker.get_events()
    assert events[0]["metadata"]["tags"] == {"feature": "search"}
    assert "tags" not in events[1]["metadata"]


# ---- API ----


@pytest.fixture
def client(monkeypatch, tmp_path, temp_db):
    for name in ("STACKSENSE_DEV_MODE", "STACKSENSE_GOOGLE_CLIENT_ID", "STACKSENSE_GOOGLE_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))
    now = datetime.utcnow()
    with temp_db.get_session() as session:
        for index, (feature, cost) in enumerate([("search", 0.5), ("search", 0.25), ("chat", 1.0), (None, 0.1)]):
            session.add(
                Event(
                    timestamp=now - timedelta(minutes=index + 1),
                    project_id="demo",
                    environment="production",
                    provider="openai",
                    model="gpt-4o",
                    input_tokens=1000,
                    output_tokens=100,
                    total_tokens=1100,
                    cost=cost,
                    success=True,
                    metadata_={"tags": {"feature": feature}} if feature else {},
                )
            )
    app_client = create_app(db_manager=temp_db, local_auth=True).test_client()
    app_client.get("/local/login")
    return app_client


def test_api_requires_sign_in(monkeypatch, temp_db):
    monkeypatch.delenv("STACKSENSE_DEV_MODE", raising=False)
    anonymous = create_app(db_manager=temp_db, local_auth=True).test_client()
    for path in ("/api/optimizer/savings", "/api/spend/forecast", "/api/metrics/by-tag"):
        assert anonymous.get(path).status_code == 401, path


def test_savings_endpoint(client):
    data = client.get("/api/optimizer/savings?timeframe=1d").get_json()
    assert data["recommendations"][0]["alternative"] == "gpt-4o-mini"
    assert data["recommendations"][0]["calls"] == 4


def test_spend_by_tag_endpoint(client):
    data = client.get("/api/metrics/by-tag?key=feature&timeframe=24h").get_json()
    assert data["keys"] == ["feature"]
    groups = {group["value"]: group for group in data["groups"]}
    assert groups["search"]["calls"] == 2
    assert groups["search"]["cost"] == pytest.approx(0.75)
    assert groups["(untagged)"]["calls"] == 1
    assert data["groups"][0]["value"] == "chat"


def test_budget_lifecycle(client):
    bad = client.post("/api/budgets", json={"name": "x", "monthly_limit": -1})
    assert bad.status_code == 400

    created = client.post("/api/budgets", json={"name": "Prod", "project_id": "demo", "monthly_limit": 1.0})
    assert created.status_code == 201
    budget = created.get_json()
    assert budget["month_to_date"] == pytest.approx(1.85)
    assert budget["status"] == "over"
    assert client.post("/api/budgets", json={"name": "Prod", "monthly_limit": 5}).status_code == 409

    forecast = client.get("/api/spend/forecast").get_json()
    assert forecast["month_to_date"] == pytest.approx(1.85)
    assert [b["name"] for b in forecast["budgets"]] == ["Prod"]

    assert client.delete(f"/api/budgets/{budget['id']}").status_code == 200
    assert client.delete(f"/api/budgets/{budget['id']}").status_code == 404
    assert client.get("/api/spend/forecast").get_json()["budgets"] == []


def test_recent_events_drill_down_filters(client):
    assert len(client.get("/api/events/recent?model=gpt-4o").get_json()) == 4
    assert client.get("/api/events/recent?model=claude-sonnet-4").get_json() == []
    assert client.get("/api/events/recent?provider=anthropic").get_json() == []
    assert len(client.get("/api/events/recent?status=ok").get_json()) == 4
    assert client.get("/api/events/recent?status=error").get_json() == []


def test_summary_includes_previous_window(client):
    summary = client.get("/api/metrics/summary?timeframe=1h").get_json()
    assert summary["total_calls"] == 4
    assert summary["previous"]["total_calls"] == 0


def test_summary_reports_failed_call_cost(client, temp_db):
    with temp_db.get_session() as session:
        session.add(
            Event(
                timestamp=datetime.utcnow() - timedelta(minutes=5),
                project_id="demo",
                environment="production",
                provider="openai",
                model="gpt-4o",
                total_tokens=900,
                cost=0.3,
                success=False,
            )
        )
    summary = client.get("/api/metrics/summary?timeframe=1h").get_json()
    assert summary["error_count"] == 1
    assert summary["failed_cost"] == 0.3
    assert summary["previous"]["failed_cost"] == 0
