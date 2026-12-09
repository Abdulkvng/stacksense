"""
Budget controls: Slack alerts when a budget crosses its threshold or limit.
"""

from datetime import datetime, timedelta

import pytest
import requests

from stacksense.dashboard import controls
from stacksense.dashboard.server import create_app
from stacksense.database.models import BudgetAlert, Event, SlackWebhook, User

WEBHOOK = "https://hooks.slack.com/services/T000/B000/secretpart"


@pytest.fixture(autouse=True)
def _template_pages(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))
    monkeypatch.delenv("STACKSENSE_PROJECT_ID", raising=False)
    monkeypatch.delenv("STACKSENSE_ENVIRONMENT", raising=False)


class FakeSlack:
    """Stands in for requests.post to Slack and records each message."""

    def __init__(self, status=200, fail=False):
        self.status = status
        self.fail = fail
        self.messages = []

    def __call__(self, url, json=None, timeout=None, allow_redirects=True):
        if self.fail:
            raise requests.ConnectionError(f"Max retries exceeded with url: {url}")
        self.messages.append((url, json["text"]))
        response = requests.Response()
        response.status_code = self.status
        response._content = b"ok" if self.status == 200 else b"no_service"
        return response


@pytest.fixture
def slack(monkeypatch):
    fake = FakeSlack()
    monkeypatch.setattr(controls.requests, "post", fake)
    return fake


@pytest.fixture
def app(temp_db):
    return create_app(db_manager=temp_db, hosted=True)


def _signed_in(app, db, name="ana"):
    with db.get_session() as session_db:
        user = User(google_sub=f"sub-{name}", email=f"{name}@example.com", name=name)
        session_db.add(user)
        session_db.flush()
        user_id = user.id
    client = app.test_client()
    with client.session_transaction() as flask_session:
        flask_session["user_id"] = user_id
    key = client.post("/api/ingest-keys", json={"name": "ci"}).get_json()["key"]
    return client, key


def _ingest(app, key, cost, project="proj"):
    response = app.test_client().post(
        "/v1/events",
        json={
            "project_id": project,
            "environment": "production",
            "events": [{"provider": "openai", "model": "gpt-4o", "cost": cost}],
        },
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 200
    return response


@pytest.fixture
def setup(app, temp_db, slack):
    client, key = _signed_in(app, temp_db)
    assert client.put("/api/alerts/slack", json={"url": WEBHOOK}).status_code == 200
    budget = client.post(
        "/api/budgets",
        json={"name": "Chat", "project_id": "proj", "monthly_limit": 100, "alert_threshold_pct": 80},
    ).get_json()
    return client, key, budget


# ---- webhook settings ----


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://hooks.slack.com/services/T/B/X",
        "https://hooks.slack.com.evil.example/services/T/B/X",
        "https://example.com/services/T/B/X",
        "https://hooks.slack.com:8443/services/T/B/X",
        "https://hooks.slack.com/workflows/T/B/X",
    ],
)
def test_webhook_must_be_a_slack_incoming_webhook(app, temp_db, url):
    client, _ = _signed_in(app, temp_db)
    assert client.put("/api/alerts/slack", json={"url": url}).status_code == 400


def test_webhook_is_stored_encrypted_and_never_returned(app, temp_db):
    client, _ = _signed_in(app, temp_db)
    assert client.get("/api/alerts/slack").get_json() == {"configured": False}

    saved = client.put("/api/alerts/slack", json={"url": WEBHOOK}).get_json()
    assert saved["configured"] is True
    assert saved["url_hint"].endswith("part")
    assert "secret" not in str(client.get("/api/alerts/slack").get_json())
    with temp_db.get_session() as session_db:
        stored = session_db.query(SlackWebhook).one()
        assert WEBHOOK not in stored.encrypted_url

    assert client.delete("/api/alerts/slack").get_json() == {"configured": False}
    assert client.get("/api/alerts/slack").get_json() == {"configured": False}


def test_webhook_endpoints_require_sign_in(app):
    assert app.test_client().get("/api/alerts/slack").status_code == 401
    assert app.test_client().post("/api/alerts/slack/test").status_code == 401


def test_send_test_message(app, temp_db, slack):
    client, _ = _signed_in(app, temp_db)
    assert client.post("/api/alerts/slack/test").status_code == 400  # nothing saved yet

    client.put("/api/alerts/slack", json={"url": WEBHOOK})
    assert client.post("/api/alerts/slack/test").get_json() == {"sent": True}
    assert slack.messages[0][0] == WEBHOOK

    slack.status = 404
    response = client.post("/api/alerts/slack/test")
    assert response.status_code == 502
    assert "404" in response.get_json()["error"]


def test_slack_errors_never_contain_the_webhook(app, temp_db, slack):
    client, _ = _signed_in(app, temp_db)
    client.put("/api/alerts/slack", json={"url": WEBHOOK})
    slack.fail = True
    error = client.post("/api/alerts/slack/test").get_json()["error"]
    assert "secretpart" not in error


# ---- alerts on ingest ----


def test_alerts_once_at_threshold_and_once_over_limit(app, setup, slack):
    _, key, _ = setup
    _ingest(app, key, 50)
    assert slack.messages == []

    _ingest(app, key, 35)  # 85% of $100
    assert len(slack.messages) == 1
    assert "reached 80%" in slack.messages[0][1]
    assert "$85.00" in slack.messages[0][1]

    _ingest(app, key, 5)  # still between 80 and 100%: no repeat
    assert len(slack.messages) == 1

    _ingest(app, key, 20)  # $110
    assert len(slack.messages) == 2
    assert 'is over its $100.00 monthly limit' in slack.messages[1][1]
    assert "/dashboard/budgets" in slack.messages[1][1]

    _ingest(app, key, 20)
    assert len(slack.messages) == 2


def test_jump_straight_over_limit_sends_one_alert(app, setup, slack):
    _, key, _ = setup
    _ingest(app, key, 150)
    _ingest(app, key, 1)
    assert len(slack.messages) == 1
    assert "over its" in slack.messages[0][1]


def test_only_events_in_the_budget_scope_count(app, setup, slack):
    _, key, _ = setup
    _ingest(app, key, 500, project="other")
    assert slack.messages == []


def test_no_webhook_means_no_alert_and_nothing_recorded(app, temp_db, slack):
    client, key = _signed_in(app, temp_db)
    client.post("/api/budgets", json={"name": "All", "monthly_limit": 10})
    _ingest(app, key, 50)
    assert slack.messages == []
    with temp_db.get_session() as session_db:
        assert session_db.query(BudgetAlert).count() == 0


def test_slack_failure_never_fails_ingest_and_retries_later(app, setup, slack, temp_db):
    _, key, _ = setup
    slack.fail = True
    _ingest(app, key, 90)  # still answers 200
    with temp_db.get_session() as session_db:
        assert session_db.query(BudgetAlert).count() == 0

    slack.fail = False
    _ingest(app, key, 1)
    assert len(slack.messages) == 1


def test_alerts_reset_next_month(temp_db, app, setup, slack):
    _, key, _ = setup
    _ingest(app, key, 90)
    assert len(slack.messages) == 1

    next_month = (datetime.utcnow().replace(day=28) + timedelta(days=5)).replace(day=2)
    with temp_db.get_session() as session_db:
        user_id = session_db.query(User.id).scalar()
        session_db.add(
            Event(timestamp=next_month, project_id="proj", environment="production",
                  provider="openai", cost=85.0, owner_id=user_id)
        )
    controls.check_budget_alerts(temp_db, user_id, lambda query: query, now=next_month)
    assert len(slack.messages) == 2
    assert next_month.strftime("%B %Y") in slack.messages[1][1]


def test_deleting_a_budget_clears_its_alerts(app, setup, slack, temp_db):
    client, key, budget = setup
    _ingest(app, key, 90)
    client.delete(f"/api/budgets/{budget['id']}")
    with temp_db.get_session() as session_db:
        assert session_db.query(BudgetAlert).count() == 0


def test_check_never_raises(temp_db, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(temp_db, "get_session", broken)
    controls.check_budget_alerts(temp_db, 1, lambda query: query)
