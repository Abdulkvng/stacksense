"""
Dashboard authentication regression tests.
"""

from datetime import datetime, timedelta

import pytest

from stacksense.database.models import Event
from stacksense.dashboard.server import create_app, _resolve_local_auth


@pytest.fixture(autouse=True)
def _template_pages(monkeypatch, tmp_path):
    """These tests cover the Jinja pages, so ignore any local web/dist build."""
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))


def _clear_auth_env(monkeypatch):
    for name in (
        "STACKSENSE_DEV_MODE",
        "STACKSENSE_GOOGLE_CLIENT_ID",
        "STACKSENSE_GOOGLE_CLIENT_SECRET",
        "STACKSENSE_LOCAL_AUTH",
    ):
        monkeypatch.delenv(name, raising=False)


def test_local_auth_reaches_dashboard_without_google(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)

    app = create_app(db_manager=temp_db, local_auth=True)
    client = app.test_client()

    response = client.get("/dashboard", follow_redirects=True)

    assert response.status_code == 200
    assert b"StackSense Dashboard" in response.data

    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.get_json()["user"]["email"] == "local@stacksense.dev"


def test_login_shows_google_setup_when_local_auth_disabled(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)

    app = create_app(db_manager=temp_db, local_auth=False)
    client = app.test_client()

    dashboard_response = client.get("/dashboard")
    login_response = client.get("/login")

    assert dashboard_response.status_code == 302
    assert dashboard_response.headers["Location"] == "/login"
    assert b"Google OAuth is not configured yet" in login_response.data
    assert b"/local/login" not in login_response.data


def test_disabled_local_login_does_not_create_session(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)

    app = create_app(db_manager=temp_db, local_auth=False)
    client = app.test_client()

    response = client.get("/local/login")
    me = client.get("/api/me")

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")
    assert me.status_code == 401


def test_run_server_enables_local_auth_only_for_loopback_without_oauth(monkeypatch):
    _clear_auth_env(monkeypatch)

    assert _resolve_local_auth("127.0.0.1") is True
    assert _resolve_local_auth("localhost") is True
    assert _resolve_local_auth("0.0.0.0") is False

    monkeypatch.setenv("STACKSENSE_GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("STACKSENSE_GOOGLE_CLIENT_SECRET", "secret")
    assert _resolve_local_auth("127.0.0.1") is False

    monkeypatch.setenv("STACKSENSE_LOCAL_AUTH", "true")
    assert _resolve_local_auth("0.0.0.0") is True


def test_dashboard_metrics_scope_to_active_project(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("STACKSENSE_PROJECT_ID", "test-project")

    with temp_db.get_session() as session:
        session.add(
            Event(
                timestamp=datetime.utcnow(),
                project_id="test-project",
                environment="production",
                provider="openai",
                model="gpt-4o-mini",
                input_tokens=10,
                output_tokens=20,
                total_tokens=30,
                cost=0.001,
                latency=1200,
                success=True,
            )
        )
        session.add(
            Event(
                timestamp=datetime.utcnow(),
                project_id="other-project",
                environment="production",
                provider="anthropic",
                model="claude",
                input_tokens=100,
                output_tokens=200,
                total_tokens=300,
                cost=0.05,
                latency=500,
                success=True,
            )
        )

    app = create_app(db_manager=temp_db, local_auth=True)
    client = app.test_client()
    client.get("/local/login")

    summary = client.get("/api/metrics/summary?timeframe=24h").get_json()
    events = client.get("/api/events/recent?limit=10").get_json()

    assert summary["project_id"] == "test-project"
    assert summary["environment"] == "production"
    assert summary["total_calls"] == 1
    assert summary["total_tokens"] == 30
    assert summary["matching_events"] == 1
    assert [event["project_id"] for event in events] == ["test-project"]


def test_dashboard_timeframes_filter_7d_30d_and_recent_events(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("STACKSENSE_PROJECT_ID", "test-project")
    now = datetime.utcnow()

    with temp_db.get_session() as session:
        for days_ago, model in (
            (0, "current"),
            (3, "three-days-old"),
            (20, "twenty-days-old"),
            (40, "forty-days-old"),
        ):
            session.add(
                Event(
                    timestamp=now - timedelta(days=days_ago),
                    project_id="test-project",
                    environment="production",
                    provider="openai",
                    model=model,
                    input_tokens=5,
                    output_tokens=5,
                    total_tokens=10,
                    cost=0.001,
                    latency=100,
                    success=True,
                )
            )

    app = create_app(db_manager=temp_db, local_auth=True)
    client = app.test_client()
    client.get("/local/login")

    summary_24h = client.get("/api/metrics/summary?timeframe=24h").get_json()
    summary_7d = client.get("/api/metrics/summary?timeframe=7d").get_json()
    summary_30d = client.get("/api/metrics/summary?timeframe=30d").get_json()
    recent_7d = client.get("/api/events/recent?limit=10&timeframe=7d").get_json()
    recent_30d = client.get("/api/events/recent?limit=10&timeframe=30d").get_json()

    assert summary_24h["total_calls"] == 1
    assert summary_7d["total_calls"] == 2
    assert summary_30d["total_calls"] == 3
    assert [event["model"] for event in recent_7d] == ["current", "three-days-old"]
    assert [event["model"] for event in recent_30d] == [
        "current",
        "three-days-old",
        "twenty-days-old",
    ]


def test_integrations_status_exposes_google_cli_scope(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("STACKSENSE_PROJECT_ID", "test-project")
    monkeypatch.setenv("STACKSENSE_ENVIRONMENT", "staging")

    app = create_app(db_manager=temp_db, local_auth=True)
    client = app.test_client()
    client.get("/local/login")

    payload = client.get("/api/integrations/status").get_json()

    assert payload["google"]["auth_method"] == "local"
    assert payload["cli"]["project_id"] == "test-project"
    assert payload["cli"]["environment"] == "staging"
    assert any("stacksense dashboard" in command for command in payload["cli"]["commands"])
    assert any("stacksense anomalies" in command for command in payload["cli"]["commands"])
    assert payload["provider_keys"]["count"] == 0


def test_anomaly_endpoint_detects_spiky_current_window(monkeypatch, temp_db):
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("STACKSENSE_PROJECT_ID", "test-project")
    now = datetime.utcnow()

    with temp_db.get_session() as session:
        for minutes_ago in (115, 105, 95, 85, 75):
            session.add(
                Event(
                    timestamp=now - timedelta(minutes=minutes_ago),
                    project_id="test-project",
                    environment="production",
                    provider="openai",
                    model="baseline",
                    input_tokens=50,
                    output_tokens=50,
                    total_tokens=100,
                    cost=0.001,
                    latency=100,
                    success=True,
                )
            )
        session.add(
            Event(
                timestamp=now - timedelta(minutes=5),
                project_id="test-project",
                environment="production",
                provider="openai",
                model="spike",
                input_tokens=900,
                output_tokens=900,
                total_tokens=1800,
                cost=0.08,
                latency=3200,
                success=True,
            )
        )

    app = create_app(db_manager=temp_db, local_auth=True)
    client = app.test_client()
    client.get("/local/login")

    payload = client.get("/api/metrics/anomalies?timeframe=1h").get_json()
    live_payload = client.get("/api/live/stats?timeframe=1h").get_json()

    assert payload["status"] in {"watch", "alert"}
    assert payload["current_events"] == 1
    assert payload["baseline_events"] == 5
    assert {item["metric"] for item in payload["anomalies"]} & {"cost", "latency", "tokens"}
    assert live_payload["anomaly_detection"]["anomalies"]
