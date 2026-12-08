"""
Hosted mode: ingest keys, the /v1/events endpoint, the SDK's background sender,
the owner_id migration and per-user isolation of every data endpoint.
"""

import hashlib
import json
import threading
import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, inspect, text

from stacksense.api.client import APIClient
from stacksense.api.sender import EventSender
from stacksense.config.settings import Settings
from stacksense.core.client import StackSense
from stacksense.dashboard.server import create_app
from stacksense.database.connection import DatabaseManager, reset_db_manager
from stacksense.database.models import Event, IngestKey, User
from stacksense.monitoring.tracker import MetricsTracker


@pytest.fixture(autouse=True)
def _template_pages(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))
    monkeypatch.delenv("STACKSENSE_PROJECT_ID", raising=False)
    monkeypatch.delenv("STACKSENSE_ENVIRONMENT", raising=False)


def _make_user(db, name):
    with db.get_session() as session_db:
        user = User(google_sub=f"sub-{name}", email=f"{name}@example.com", name=name)
        session_db.add(user)
        session_db.flush()
        return user.id


def _client_for(app, user_id):
    client = app.test_client()
    with client.session_transaction() as flask_session:
        flask_session["user_id"] = user_id
    return client


def _create_key(client, name="ci"):
    response = client.post("/api/ingest-keys", json={"name": name})
    assert response.status_code == 201
    return response.get_json()


def _post_events(app, key, events, header="Authorization"):
    value = f"Bearer {key}" if header == "Authorization" else key
    return app.test_client().post(
        "/v1/events",
        json={"project_id": "proj", "environment": "production", "events": events},
        headers={header: value},
    )


def _event(**overrides):
    event = {
        "timestamp": (datetime.utcnow() - timedelta(minutes=10)).isoformat(),
        "provider": "openai",
        "model": "gpt-4o",
        "tokens": {"input": 100, "output": 50},
        "total_tokens": 150,
        "cost": 1.0,
        "latency": 120.0,
        "success": True,
        "error": None,
        "metadata": {"method": "chat.completions.create", "tags": {"team": "team-a"}},
    }
    event.update(overrides)
    return event


# ---- ingest keys ----


def test_ingest_key_is_shown_once_and_only_its_hash_is_stored(temp_db):
    app = create_app(db_manager=temp_db)
    client = _client_for(app, _make_user(temp_db, "alice"))

    created = _create_key(client, "prod")
    key = created["key"]
    assert key.startswith("ss_live_") and len(key) > 40
    assert created["prefix"] == key[:12]

    listed = client.get("/api/ingest-keys").get_json()
    assert [item["name"] for item in listed] == ["prod"]
    assert "key" not in listed[0] and "key_hash" not in listed[0]

    with temp_db.get_session() as session_db:
        record = session_db.query(IngestKey).one()
        assert record.key_hash == hashlib.sha256(key.encode()).hexdigest()
        assert key not in json.dumps(record.to_dict())


def test_revoked_key_is_rejected_and_hidden(temp_db):
    app = create_app(db_manager=temp_db)
    client = _client_for(app, _make_user(temp_db, "alice"))
    created = _create_key(client)

    assert _post_events(app, created["key"], [_event()]).status_code == 200
    assert client.delete(f"/api/ingest-keys/{created['id']}").status_code == 200
    assert client.get("/api/ingest-keys").get_json() == []
    assert _post_events(app, created["key"], [_event()]).status_code == 401
    assert client.delete(f"/api/ingest-keys/{created['id']}").status_code == 404


def test_user_cannot_revoke_another_users_key(temp_db):
    app = create_app(db_manager=temp_db)
    alice = _client_for(app, _make_user(temp_db, "alice"))
    bob = _client_for(app, _make_user(temp_db, "bob"))
    created = _create_key(alice)

    assert bob.delete(f"/api/ingest-keys/{created['id']}").status_code == 404
    assert bob.get("/api/ingest-keys").get_json() == []
    assert _post_events(app, created["key"], [_event()]).status_code == 200


def test_ingest_key_endpoints_require_sign_in(temp_db):
    client = create_app(db_manager=temp_db).test_client()
    assert client.get("/api/ingest-keys").status_code == 401
    assert client.post("/api/ingest-keys", json={}).status_code == 401


# ---- /v1/events ----


def test_ingest_stores_events_with_owner_and_marks_key_used(temp_db):
    app = create_app(db_manager=temp_db)
    user_id = _make_user(temp_db, "alice")
    key = _create_key(_client_for(app, user_id))["key"]

    response = _post_events(app, key, [_event(), _event(type="custom", tokens=None)])
    assert response.status_code == 200
    assert response.get_json() == {"accepted": 2}

    with temp_db.get_session() as session_db:
        events = session_db.query(Event).order_by(Event.id).all()
        assert [e.owner_id for e in events] == [user_id, user_id]
        assert events[0].project_id == "proj"
        assert events[0].input_tokens == 100 and events[0].total_tokens == 150
        assert events[0].method == "chat.completions.create"
        assert events[0].metadata_["tags"] == {"team": "team-a"}
        assert events[1].event_type == "custom"
        assert session_db.query(IngestKey).one().last_used_at is not None


def test_ingest_accepts_x_stacksense_key_header(temp_db):
    app = create_app(db_manager=temp_db)
    key = _create_key(_client_for(app, _make_user(temp_db, "alice")))["key"]
    response = _post_events(app, key, [_event()], header="X-StackSense-Key")
    assert response.get_json() == {"accepted": 1}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer ss_live_not-a-real-key"}])
def test_ingest_rejects_missing_or_unknown_key(temp_db, headers):
    client = create_app(db_manager=temp_db).test_client()
    response = client.post("/v1/events", json={"events": [_event()]}, headers=headers)
    assert response.status_code == 401
    with temp_db.get_session() as session_db:
        assert session_db.query(Event).count() == 0


def test_ingest_rejects_bad_batches_without_storing_any(temp_db):
    app = create_app(db_manager=temp_db)
    key = _create_key(_client_for(app, _make_user(temp_db, "alice")))["key"]

    assert _post_events(app, key, [_event(), {"model": "no-provider"}]).status_code == 400
    assert _post_events(app, key, [_event(cost="lots")]).status_code == 400
    assert _post_events(app, key, [_event()] * 1001).status_code == 413
    bad_shape = app.test_client().post(
        "/v1/events", json=[_event()], headers={"Authorization": f"Bearer {key}"}
    )
    assert bad_shape.status_code == 400
    with temp_db.get_session() as session_db:
        assert session_db.query(Event).count() == 0


def test_v1_health(temp_db):
    response = create_app(db_manager=temp_db).test_client().get("/v1/health")
    assert response.status_code == 200 and response.get_json() == {"ok": True}


def test_sdk_payload_round_trips_through_ingest(temp_db):
    """What APIClient.post_events sends is exactly what /v1/events accepts."""
    app = create_app(db_manager=temp_db)
    user_id = _make_user(temp_db, "alice")
    key = _create_key(_client_for(app, user_id))["key"]
    flask_client = app.test_client()

    class FlaskSession:
        def post(self, url, data, headers, timeout):
            assert url == "http://stacksense.test/v1/events"
            return flask_client.post("/v1/events", data=data, headers=headers)

    settings = Settings(
        api_key=key, api_base_url="http://stacksense.test/v1", project_id="sdk-proj",
        environment="staging", enable_database=False,
    )
    tracker = MetricsTracker(settings=settings)
    tracker.sender.api_client._events_session = FlaskSession()
    tracker.track_call(
        provider="openai", model="gpt-4o", tokens={"input": 10, "output": 5},
        latency=12.0, metadata={"started": datetime(2026, 1, 1)},
    )
    tracker.track_event("cache_hit", provider="openai", metadata={"hit": True})
    tracker.close()

    with temp_db.get_session() as session_db:
        events = session_db.query(Event).order_by(Event.id).all()
        assert len(events) == 2
        assert {e.owner_id for e in events} == {user_id}
        assert events[0].project_id == "sdk-proj" and events[0].environment == "staging"
        assert events[0].total_tokens == 15 and events[0].cost > 0
        assert events[1].event_type == "cache_hit"


# ---- background sender ----


class FakeAPI:
    def __init__(self, statuses=(), delay=0.0):
        self.statuses = list(statuses)
        self.delay = delay
        self.batches = []
        self.sent = threading.Event()

    def post_events(self, events, timeout=10):
        time.sleep(self.delay)
        status = self.statuses.pop(0) if self.statuses else 200
        if status == "raise":
            raise RuntimeError("boom")
        # Raw sender tests queue {"n": 1}; tracker events carry n in their metadata.
        self.batches.append([e["n"] if "n" in e else e["metadata"]["n"] for e in events])
        if 200 <= status < 300:
            self.sent.set()
        return status


def test_sender_sends_full_batch_without_waiting_for_interval():
    api = FakeAPI()
    sender = EventSender(api, batch_size=3, interval=60)
    for n in range(3):
        sender.send({"n": n})
    assert api.sent.wait(2)
    assert api.batches == [[0, 1, 2]]
    sender.close()


def test_sender_sends_partial_batch_on_interval():
    api = FakeAPI()
    sender = EventSender(api, batch_size=100, interval=0.05)
    sender.send({"n": 1})
    assert api.sent.wait(2)
    assert api.batches == [[1]]
    sender.close()


def test_sender_retries_failed_batch_in_order():
    api = FakeAPI(statuses=[0, 503, 200])
    sender = EventSender(api, batch_size=2, interval=0.01)
    sender.send({"n": 1})
    sender.send({"n": 2})
    assert api.sent.wait(3)
    assert api.batches == [[1, 2], [1, 2], [1, 2]]
    assert sender.pending() == 0
    sender.close()


def test_sender_drops_batch_the_api_rejects():
    api = FakeAPI(statuses=[401])
    sender = EventSender(api, batch_size=10, interval=60)
    sender.send({"n": 1})
    sender.flush()
    assert api.batches == [[1]] and sender.pending() == 0 and sender.dropped == 1
    sender.close()


def test_sender_never_raises_into_caller():
    api = FakeAPI(statuses=["raise"])
    sender = EventSender(api, batch_size=10, interval=60)
    sender.send({"n": 1})
    sender.flush()
    sender.close()
    assert sender.pending() == 0


def test_flush_keeps_events_queued_when_api_is_down():
    api = FakeAPI(statuses=[0])
    sender = EventSender(api, batch_size=10, interval=60)
    sender.send({"n": 1})
    sender.flush()
    assert sender.pending() == 1
    sender.flush()
    assert sender.pending() == 0 and api.batches == [[1], [1]]
    sender.close()


def test_tracking_does_not_wait_on_slow_api():
    settings = Settings(api_key="ss_live_test", enable_database=False, batch_size=1)
    tracker = MetricsTracker(settings=settings)
    api = FakeAPI(delay=1.0)
    for n in range(3):
        tracker.sender.api_client = api
        started = time.monotonic()
        tracker.track_call(provider="openai", model="gpt-4o", tokens={"input": 1, "output": 1}, metadata={"n": n})
        assert time.monotonic() - started < 0.2
    tracker.sender._stop.set()


def test_api_client_posts_batch_with_bearer_key(monkeypatch):
    settings = Settings(api_key="ss_live_abc", api_base_url="https://example.test/v1", project_id="p")
    client = APIClient(settings)
    seen = {}

    class Response:
        status_code = 200
        ok = True

    def post(url, data, headers, timeout):
        seen.update(url=url, body=json.loads(data), headers=headers)
        return Response()

    monkeypatch.setattr(client._events_session, "post", post)
    assert client.send_events([{"provider": "openai"}]) is True
    assert seen["url"] == "https://example.test/v1/events"
    assert seen["headers"]["Authorization"] == "Bearer ss_live_abc"
    assert seen["body"] == {"project_id": "p", "environment": "production", "events": [{"provider": "openai"}]}


def test_api_url_comes_from_env(monkeypatch):
    monkeypatch.setenv("STACKSENSE_API_URL", "http://127.0.0.1:5077/v1/")
    assert Settings().api_base_url == "http://127.0.0.1:5077/v1"
    assert Settings.from_env().api_base_url == "http://127.0.0.1:5077/v1"


DB_ENV = (
    "STACKSENSE_DATABASE_URL", "STACKSENSE_DB_URL", "DATABASE_URL", "POSTGRES_URL",
    "POSTGRES_URL_NON_POOLING", "STACKSENSE_DB_PATH",
)


def test_api_key_without_database_is_send_only(monkeypatch, tmp_path):
    for name in DB_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    reset_db_manager()

    ss = StackSense(api_key="ss_live_test")
    assert ss.db_manager is None and ss.tracker.sender is not None
    ss.tracker.sender.api_client = FakeAPI()
    ss.tracker.track_call(provider="openai", model="gpt-4o", tokens={"input": 1, "output": 1}, metadata={"n": 1})
    ss.close()
    assert ss.tracker.sender.api_client.batches == [[1]]
    assert not (tmp_path / "stacksense.db").exists()


def test_api_key_with_database_url_keeps_local_copy(monkeypatch, tmp_path):
    for name in DB_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STACKSENSE_DB_URL", f"sqlite:///{tmp_path / 'local.db'}")
    reset_db_manager()
    try:
        ss = StackSense(api_key="ss_live_test")
        assert ss.db_manager is not None and ss.tracker.sender is not None
        ss.tracker.sender.api_client = FakeAPI()
        ss.close()
    finally:
        reset_db_manager()


def test_no_api_key_keeps_local_mode(monkeypatch):
    monkeypatch.delenv("STACKSENSE_API_KEY", raising=False)
    tracker = MetricsTracker(settings=Settings(enable_database=False))
    assert tracker.sender is None


# ---- migration ----


OLD_EVENTS_TABLE = """
CREATE TABLE events (
    id INTEGER PRIMARY KEY, timestamp DATETIME NOT NULL, project_id VARCHAR(255) NOT NULL,
    environment VARCHAR(50) NOT NULL, event_type VARCHAR(50) NOT NULL, provider VARCHAR(50) NOT NULL,
    model VARCHAR(255), input_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER,
    cost FLOAT, latency FLOAT, success BOOLEAN, error TEXT, metadata JSON, method VARCHAR(255)
)
"""


def test_startup_adds_owner_id_to_old_events_table(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(OLD_EVENTS_TABLE))
        conn.execute(
            text(
                "INSERT INTO events (timestamp, project_id, environment, event_type, provider, cost)"
                " VALUES ('2026-01-01 00:00:00', 'p', 'production', 'api_call', 'openai', 0.5)"
            )
        )
    engine.dispose()

    db = DatabaseManager(database_url=url)
    db.create_tables()
    db.create_tables()  # a second start is a no-op

    inspector = inspect(db.engine)
    assert "owner_id" in {col["name"] for col in inspector.get_columns("events")}
    assert "ix_events_owner_id" in {index["name"] for index in inspector.get_indexes("events")}
    with db.get_session() as session_db:
        old = session_db.query(Event).one()
        assert old.owner_id is None and old.cost == 0.5


def test_new_database_gets_owner_index_from_create_all(temp_db):
    indexes = {index["name"] for index in inspect(temp_db.engine).get_indexes("events")}
    assert "ix_events_owner_id" in indexes


# ---- tenant isolation ----

# Each user's events carry markers that must never show up in the other user's responses.
DATA_ENDPOINTS = [
    "/api/metrics/summary?timeframe=24h",
    "/api/metrics/cost-breakdown?timeframe=24h",
    "/api/metrics/detailed?timeframe=24h",
    "/api/metrics/usage-over-time?timeframe=24h&interval=1h",
    "/api/metrics/usage-over-time?timeframe=24h&interval=15m",
    "/api/metrics/anomalies?timeframe=24h",
    "/api/events/recent?limit=200",
    "/api/events/recent?tag=team:team-b",
    "/api/live/stats?timeframe=24h",
    "/api/optimizer/savings?timeframe=30d",
    "/api/spend/forecast",
    "/api/metrics/by-tag?timeframe=24h&key=team",
    "/api/enterprise/stats",
    "/api/integrations/status",
]


@pytest.fixture
def two_tenants(temp_db):
    app = create_app(db_manager=temp_db, hosted=True)
    alice_id, bob_id = _make_user(temp_db, "alice"), _make_user(temp_db, "bob")
    alice, bob = _client_for(app, alice_id), _client_for(app, bob_id)

    alice_key = _create_key(alice)["key"]
    bob_key = _create_key(bob)["key"]
    assert _post_events(app, alice_key, [_event(cost=1.0) for _ in range(3)]).status_code == 200
    bob_events = [
        _event(provider="anthropic", model="claude-3-opus", cost=100.0, metadata={"tags": {"team": "team-b"}})
        for _ in range(3)
    ] + [
        _event(provider="anthropic", model="claude-3-opus", success=False, error="bob-error")
        for _ in range(2)
    ]
    assert _post_events(app, bob_key, bob_events).status_code == 200

    # A budget for each user, so /api/spend/forecast exercises the budget queries too.
    assert alice.post("/api/budgets", json={"name": "all", "monthly_limit": 1000}).status_code == 201
    assert bob.post("/api/budgets", json={"name": "all", "monthly_limit": 1000}).status_code == 201
    return app, alice, bob


@pytest.mark.parametrize("path", DATA_ENDPOINTS)
def test_hosted_user_never_sees_another_users_events(two_tenants, path):
    _, alice, _ = two_tenants
    response = alice.get(path)
    assert response.status_code == 200, response.data
    body = response.get_data(as_text=True)
    for marker in ("anthropic", "claude-3-opus", "team-b", "bob-error"):
        assert marker not in body, f"{path} leaked {marker}"


def test_hosted_numbers_only_count_own_events(two_tenants):
    _, alice, bob = two_tenants

    summary = alice.get("/api/metrics/summary").get_json()
    assert summary["total_calls"] == 3 and summary["total_cost"] == 3.0
    assert summary["matching_events"] == 3 and summary["database"] == "hosted"
    assert bob.get("/api/metrics/summary").get_json()["total_calls"] == 5

    assert alice.get("/api/metrics/cost-breakdown").get_json() == {"openai": 3.0}
    assert len(alice.get("/api/events/recent").get_json()) == 3
    assert alice.get("/api/events/recent?tag=team:team-b").get_json() == []
    assert alice.get("/api/live/stats").get_json()["summary"]["total_calls"] == 3
    assert alice.get("/api/metrics/anomalies").get_json()["current_events"] == 3
    for interval in ("1h", "15m"):  # SQL buckets and Python buckets
        points = alice.get(f"/api/metrics/usage-over-time?interval={interval}").get_json()
        assert sum(point["calls"] for point in points) == 3

    forecast = alice.get("/api/spend/forecast").get_json()
    assert forecast["month_to_date"] == pytest.approx(3.0)
    assert forecast["budgets"][0]["month_to_date"] == pytest.approx(3.0)

    groups = alice.get("/api/metrics/by-tag?key=team").get_json()["groups"]
    assert [(g["value"], g["calls"]) for g in groups] == [("team-a", 3)]


def test_hosted_live_stream_is_scoped(two_tenants, monkeypatch):
    monkeypatch.setenv("STACKSENSE_LIVE_STREAM_SECONDS", "1")
    _, alice, _ = two_tenants
    response = alice.get("/api/live/stream")
    first = next(iter(response.response))
    response.close()
    data = json.loads(first.decode().removeprefix("data: "))
    assert data["summary"]["total_calls"] == 3
    assert "claude-3-opus" not in first.decode()


def test_hosted_mode_ignores_events_without_owner(temp_db):
    app = create_app(db_manager=temp_db, hosted=True)
    alice = _client_for(app, _make_user(temp_db, "alice"))
    with temp_db.get_session() as session_db:
        session_db.add(Event(project_id="p", environment="production", provider="openai", cost=9.0))
    assert alice.get("/api/metrics/summary").get_json()["matching_events"] == 0


def test_self_hosted_mode_still_shows_every_event(temp_db):
    """Same data as two_tenants, without hosted mode: nothing is filtered by owner."""
    app = create_app(db_manager=temp_db, hosted=False)
    alice_id, bob_id = _make_user(temp_db, "alice"), _make_user(temp_db, "bob")
    alice = _client_for(app, alice_id)
    _post_events(app, _create_key(alice)["key"], [_event()])
    _post_events(app, _create_key(_client_for(app, bob_id))["key"], [_event(model="claude-3-opus")])
    with temp_db.get_session() as session_db:
        session_db.add(Event(project_id="p", environment="production", provider="openai"))

    summary = alice.get("/api/metrics/summary").get_json()
    assert summary["matching_events"] == 3
    assert summary["database"] != "hosted"
    assert "claude-3-opus" in alice.get("/api/events/recent").get_data(as_text=True)


def test_hosted_env_flag(temp_db, monkeypatch):
    monkeypatch.setenv("STACKSENSE_HOSTED", "true")
    app = create_app(db_manager=temp_db)
    alice = _client_for(app, _make_user(temp_db, "alice"))
    with temp_db.get_session() as session_db:
        session_db.add(Event(project_id="p", environment="production", provider="openai"))
    assert alice.get("/api/metrics/summary").get_json()["matching_events"] == 0
