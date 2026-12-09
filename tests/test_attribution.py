"""
Attribution: cost per customer this month, projection, last month, untagged share,
revenue and margin, CSV export and per-user isolation.
"""

from datetime import datetime, timedelta

import pytest

from stacksense.analytics.forecast import month_start
from stacksense.dashboard.server import create_app
from stacksense.database.models import Event, User


@pytest.fixture(autouse=True)
def _template_pages(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))
    monkeypatch.delenv("STACKSENSE_PROJECT_ID", raising=False)
    monkeypatch.delenv("STACKSENSE_ENVIRONMENT", raising=False)


def _signed_in(temp_db, name):
    with temp_db.get_session() as session_db:
        user = User(google_sub=f"sub-{name}", email=f"{name}@example.com", name=name)
        session_db.add(user)
        session_db.flush()
        user_id = user.id
    client = create_app(db_manager=temp_db, hosted=True).test_client()
    with client.session_transaction() as flask_session:
        flask_session["user_id"] = user_id
    return client, user_id


def _add(temp_db, owner, when, cost, tags):
    with temp_db.get_session() as session_db:
        session_db.add(
            Event(
                timestamp=when,
                project_id="web",
                environment="production",
                owner_id=owner,
                provider="openai",
                model="gpt-4o",
                cost=cost,
                metadata_={"tags": tags} if tags is not None else None,
            )
        )


def test_cost_per_customer_with_last_month_and_untagged_share(temp_db):
    client, owner = _signed_in(temp_db, "ada")
    now = datetime.utcnow()
    this_month = month_start(now) + timedelta(minutes=5)
    last_month = month_start(now) - timedelta(days=3)
    _add(temp_db, owner, this_month, 6.0, {"customer": "acme"})
    _add(temp_db, owner, this_month, 2.0, {"customer": "acme"})
    _add(temp_db, owner, this_month, 2.0, None)
    _add(temp_db, owner, last_month, 5.0, {"customer": "acme"})

    body = client.get("/api/attribution?key=customer").get_json()

    rows = {row["value"]: row for row in body["customers"]}
    assert body["total"] == 10.0 and body["tagged_share"] == 0.8
    assert rows["acme"]["cost"] == 8.0 and rows["acme"]["calls"] == 2
    assert rows["acme"]["last_month"] == 5.0 and rows["acme"]["cost_per_call"] == 4.0
    assert rows["acme"]["projected"] >= 8.0
    assert rows["(untagged)"]["cost"] == 2.0
    assert "customer" in body["keys"]


def test_revenue_gives_margin_and_clearing_removes_it(temp_db):
    client, owner = _signed_in(temp_db, "ada")
    _add(temp_db, owner, datetime.utcnow() - timedelta(minutes=1), 1.0, {"customer": "acme"})

    assert client.put("/api/attribution/revenue", json={"key": "customer", "value": "acme", "monthly_revenue": "-5"}).status_code == 400
    assert client.put("/api/attribution/revenue", json={"key": "customer", "value": "acme", "monthly_revenue": 100}).status_code == 200
    row = client.get("/api/attribution").get_json()["customers"][0]
    assert row["revenue"] == 100 and row["margin"] == pytest.approx((100 - row["projected"]) / 100)

    client.put("/api/attribution/revenue", json={"key": "customer", "value": "acme", "monthly_revenue": ""})
    assert client.get("/api/attribution").get_json()["customers"][0]["margin"] is None


def test_csv_export_lists_each_customer(temp_db):
    client, owner = _signed_in(temp_db, "ada")
    _add(temp_db, owner, datetime.utcnow() - timedelta(minutes=1), 3.5, {"team": "search"})

    response = client.get("/api/attribution.csv?key=team")

    assert response.mimetype == "text/csv"
    assert "attachment" in response.headers["Content-Disposition"]
    lines = response.get_data(as_text=True).strip().splitlines()
    assert lines[0].startswith("team,month_to_date_usd") and lines[1].startswith("search,3.5000")


def test_other_users_spend_is_never_included(temp_db):
    client, _ = _signed_in(temp_db, "ada")
    _, other = _signed_in(temp_db, "bob")
    _add(temp_db, other, datetime.utcnow() - timedelta(minutes=1), 9.0, {"customer": "globex"})

    assert client.get("/api/attribution").get_json()["customers"] == []
