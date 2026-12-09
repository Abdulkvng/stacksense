"""
Billed spend: provider cost report parsing, syncing, connection endpoints and
billed-vs-tracked reconciliation.
"""

from datetime import date, datetime, timedelta

import pytest

from stacksense.billing import connectors
from stacksense.billing.connectors import (
    BillingError,
    fetch_anthropic_costs,
    fetch_openai_costs,
    fetch_openrouter_costs,
)
from stacksense.dashboard.billing_api import model_key
from stacksense.dashboard.server import create_app
from stacksense.database.models import BilledCost, Event, User


class FakeResponse:
    def __init__(self, body=None, status=200):
        self._body = body or {}
        self.status_code = status
        self.ok = status < 400

    def json(self):
        return self._body


@pytest.fixture(autouse=True)
def _template_pages(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))


def _stub_get(monkeypatch, pages):
    calls = []

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append({"url": url, "headers": headers, "params": dict(params)})
        return pages[len(calls) - 1]

    monkeypatch.setattr(connectors.requests, "get", fake_get)
    return calls


def test_openai_costs_group_line_items_by_model_and_follow_pages(monkeypatch):
    day = date(2026, 12, 1)
    epoch = int((datetime(2026, 12, 1) - datetime(1970, 1, 1)).total_seconds())
    bucket = lambda items: {"start_time": epoch, "results": items}  # noqa: E731
    calls = _stub_get(
        monkeypatch,
        [
            FakeResponse(
                {
                    "data": [
                        bucket(
                            [
                                {"amount": {"value": 1.5}, "line_item": "gpt-4o-2024-08-06, input"},
                                {"amount": {"value": 0.5}, "line_item": "gpt-4o-2024-08-06, output"},
                            ]
                        )
                    ],
                    "next_page": "page_2",
                }
            ),
            FakeResponse({"data": [bucket([{"amount": {"value": 2.0}, "line_item": None}])]}),
        ],
    )

    costs = fetch_openai_costs("sk-admin", day, day + timedelta(days=1))

    assert costs == {(day, "gpt-4o-2024-08-06"): 2.0, (day, ""): 2.0}
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-admin"
    assert calls[0]["params"]["group_by"] == "line_item"
    assert calls[1]["params"]["page"] == "page_2"


def test_anthropic_costs_convert_cents_and_send_beta_header(monkeypatch):
    row = lambda model, cents: {  # noqa: E731
        "starting_at": "2026-12-01T00:00:00Z",
        "group": {"model": model},
        "cost": {"amount": cents},
    }
    calls = _stub_get(
        monkeypatch,
        [FakeResponse({"data": [row("claude-opus-5", "41280.000000"), row(None, "50.000000")], "has_more": False})],
    )

    costs = fetch_anthropic_costs("sk-ant-admin01-x", date(2026, 12, 1), date(2026, 12, 2))

    assert costs == {(date(2026, 12, 1), "claude-opus-5"): 412.8, (date(2026, 12, 1), ""): 0.5}
    assert calls[0]["headers"]["anthropic-beta"] == "analytics-usage-cost-2026-08-24"
    assert calls[0]["params"]["starting_at"] == "2026-12-01T00:00:00Z"
    assert calls[0]["params"]["time_bucket_width"] == "1d"


def test_openrouter_counts_credits_not_byok_and_keeps_the_window(monkeypatch):
    row = lambda day, model, usage: {"date": day, "model": model, "usage": usage, "byok_usage_inference": 9.0}  # noqa: E731
    calls = _stub_get(
        monkeypatch,
        [FakeResponse({"data": [row("2026-12-01", "openai/gpt-4.1", 0.25), row("2026-12-01", "openai/gpt-4.1", 0.5), row("2026-11-01", "openai/gpt-4.1", 3.0)]})],
    )

    costs = fetch_openrouter_costs("sk-or-mgmt", date(2026, 11, 20), date(2026, 12, 2))

    assert costs == {(date(2026, 12, 1), "openai/gpt-4.1"): 0.75}
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-or-mgmt"


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_key_explains_admin_key_is_needed(monkeypatch, status):
    _stub_get(monkeypatch, [FakeResponse(status=status)])
    with pytest.raises(BillingError, match="admin or management key"):
        fetch_openai_costs("sk-project", date(2026, 12, 1), date(2026, 12, 2))


def test_model_key_ignores_date_suffix_and_case():
    assert model_key("gpt-4o-2024-08-06") == model_key("GPT-4o") == "gpt-4o"
    assert model_key("claude-sonnet-4-20250514") == "claude-sonnet-4"
    assert model_key(None) == ""


# ---- endpoints ----


def _signed_in(temp_db, name="ada"):
    with temp_db.get_session() as session_db:
        user = User(google_sub=f"sub-{name}", email=f"{name}@example.com", name=name)
        session_db.add(user)
        session_db.flush()
        user_id = user.id
    client = create_app(db_manager=temp_db, hosted=True).test_client()
    with client.session_transaction() as flask_session:
        flask_session["user_id"] = user_id
    return client, user_id


def _fake_costs(monkeypatch, costs=None, error=None):
    def fake(provider, api_key, start, end):
        if error:
            raise BillingError(error)
        return costs or {}

    monkeypatch.setattr("stacksense.billing.sync.fetch_daily_costs", fake)


def test_wrong_key_is_not_saved(temp_db, monkeypatch):
    client, _ = _signed_in(temp_db)
    _fake_costs(monkeypatch, error="The provider rejected this key.")

    response = client.post("/api/connections", json={"provider": "openai", "api_key": "sk-bad"})

    assert response.status_code == 400
    assert "rejected" in response.get_json()["error"]
    assert client.get("/api/connections").get_json() == []


def test_connect_syncs_and_never_returns_the_key(temp_db, monkeypatch):
    client, _ = _signed_in(temp_db)
    yesterday = datetime.utcnow().date() - timedelta(days=1)
    _fake_costs(monkeypatch, {(yesterday, "gpt-4o"): 3.0})

    response = client.post("/api/connections", json={"provider": "openai", "api_key": "sk-admin-secret1234"})

    body = response.get_json()
    assert response.status_code == 201
    assert body["key_hint"].endswith("1234") and "secret" not in str(body)
    assert body["last_synced_at"] and body["last_error"] is None


def test_reconcile_shows_untracked_spend_and_lines_up_models(temp_db, monkeypatch):
    client, user_id = _signed_in(temp_db)
    yesterday = datetime.utcnow().date() - timedelta(days=1)
    _fake_costs(monkeypatch, {(yesterday, "gpt-4o-2024-08-06"): 10.0, (yesterday, "gpt-4o-mini"): 2.0})
    client.post("/api/connections", json={"provider": "openai", "api_key": "sk-admin"})
    with temp_db.get_session() as session_db:
        session_db.add(
            Event(
                timestamp=datetime.combine(yesterday, datetime.min.time()) + timedelta(hours=3),
                project_id="p",
                environment="production",
                owner_id=user_id,
                provider="openai",
                model="gpt-4o",
                cost=7.0,
            )
        )

    body = client.get("/api/billing/reconcile?days=7").get_json()

    assert body["providers"] == [{"provider": "openai", "billed": 12.0, "tracked": 7.0, "untracked": 5.0}]
    by_model = {row["model"]: row for row in body["models"]}
    assert by_model["gpt-4o"]["billed"] == 10.0 and by_model["gpt-4o"]["tracked"] == 7.0
    assert by_model["gpt-4o-mini"]["tracked"] == 0.0
    assert len(body["daily"]) == 7 and body["daily"][-1]["day"] == yesterday.isoformat()


def test_users_only_see_their_own_connections(temp_db, monkeypatch):
    owner, _ = _signed_in(temp_db, "owner")
    other, _ = _signed_in(temp_db, "other")
    _fake_costs(monkeypatch, {})
    connection = owner.post("/api/connections", json={"provider": "anthropic", "api_key": "k"}).get_json()

    assert other.get("/api/connections").get_json() == []
    assert other.delete(f"/api/connections/{connection['id']}").status_code == 404
    assert other.post(f"/api/connections/{connection['id']}/sync").status_code == 404


def test_failed_sync_keeps_earlier_days(temp_db, monkeypatch):
    client, _ = _signed_in(temp_db)
    yesterday = datetime.utcnow().date() - timedelta(days=1)
    _fake_costs(monkeypatch, {(yesterday, "gpt-4o"): 4.0})
    connection = client.post("/api/connections", json={"provider": "openai", "api_key": "k"}).get_json()
    _fake_costs(monkeypatch, error="Could not reach the provider.")

    body = client.post(f"/api/connections/{connection['id']}/sync").get_json()

    assert body["last_error"] == "Could not reach the provider."
    with temp_db.get_session() as session_db:
        assert session_db.query(BilledCost).count() == 1


def test_cron_requires_the_secret(temp_db, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    client = create_app(db_manager=temp_db, hosted=True).test_client()

    assert client.get("/api/cron/billing-sync").status_code == 401
    assert client.get("/api/cron/billing-sync", headers={"Authorization": "Bearer nope"}).status_code == 401
    ok = client.get("/api/cron/billing-sync", headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 200 and ok.get_json() == {"synced": 0, "failed": 0}
