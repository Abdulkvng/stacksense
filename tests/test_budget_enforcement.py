"""
Budget enforcement: the /v1/budgets endpoint and the SDK's block and downgrade actions.
"""

import time
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, inspect, text

import stacksense
from stacksense.api import budgets as budgets_module
from stacksense.api.client import APIClient
from stacksense.api.budgets import BudgetExceededError, BudgetGuard
from stacksense.config.settings import Settings
from stacksense.core.client import StackSense
from stacksense.dashboard.server import create_app
from stacksense.database.connection import DatabaseManager
from stacksense.database.models import User


@pytest.fixture(autouse=True)
def _template_pages(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path / "no-build"))
    monkeypatch.delenv("STACKSENSE_PROJECT_ID", raising=False)
    monkeypatch.delenv("STACKSENSE_ENVIRONMENT", raising=False)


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


def _ingest(app, key, cost, project="proj", environment="production"):
    response = app.test_client().post(
        "/v1/events",
        json={"project_id": project, "environment": environment,
              "events": [{"provider": "openai", "model": "gpt-4o", "cost": cost}]},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 200


def _state(app, key, project="proj", environment="production"):
    return app.test_client().get(
        "/v1/budgets",
        query_string={"project_id": project, "environment": environment},
        headers={"Authorization": f"Bearer {key}"},
    )


# ---- budget actions in the dashboard API ----


def test_budget_action_defaults_to_alert_and_can_change(app, temp_db):
    client, _ = _signed_in(app, temp_db)
    budget = client.post("/api/budgets", json={"name": "Chat", "monthly_limit": 10}).get_json()
    assert budget["action"] == "alert"
    assert budget["downgrade_model"] is None

    url = f"/api/budgets/{budget['id']}"
    assert client.patch(url, json={"action": "downgrade"}).status_code == 400  # needs a model
    assert client.patch(url, json={"action": "explode"}).status_code == 400
    changed = client.patch(url, json={"action": "downgrade", "downgrade_model": "gpt-4o-mini"}).get_json()
    assert (changed["action"], changed["downgrade_model"]) == ("downgrade", "gpt-4o-mini")
    assert client.patch(url, json={"action": "block"}).get_json()["action"] == "block"


def test_budget_can_be_created_with_an_action(app, temp_db):
    client, _ = _signed_in(app, temp_db)
    response = client.post("/api/budgets", json={"name": "Cap", "monthly_limit": 10, "action": "block"})
    assert response.get_json()["action"] == "block"
    bad = client.post("/api/budgets", json={"name": "X", "monthly_limit": 10, "action": "downgrade"})
    assert bad.status_code == 400


def test_user_cannot_change_another_users_budget(app, temp_db):
    ana, _ = _signed_in(app, temp_db, "ana")
    ben, _ = _signed_in(app, temp_db, "ben")
    budget = ana.post("/api/budgets", json={"name": "Chat", "monthly_limit": 10}).get_json()
    assert ben.patch(f"/api/budgets/{budget['id']}", json={"action": "block"}).status_code == 404


def test_startup_adds_action_columns_to_old_budgets_table(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE spend_budgets (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, "
            "name VARCHAR(120) NOT NULL, project_id VARCHAR(255), environment VARCHAR(50), "
            "monthly_limit FLOAT NOT NULL, alert_threshold_pct INTEGER NOT NULL, created_at DATETIME NOT NULL)"
        ))
    DatabaseManager(database_url=url).create_tables()
    columns = {col["name"] for col in inspect(engine).get_columns("spend_budgets")}
    assert {"action", "downgrade_model"} <= columns
    DatabaseManager(database_url=url).create_tables()  # safe to run again


# ---- /v1/budgets ----


def test_budget_state_requires_a_valid_key(app):
    assert app.test_client().get("/v1/budgets").status_code == 401
    assert _state(app, "ss_live_nope").status_code == 401


def test_budget_state_lists_enforcing_budgets_in_scope(app, temp_db):
    client, key = _signed_in(app, temp_db)
    client.post("/api/budgets", json={"name": "Alert only", "monthly_limit": 1})
    client.post("/api/budgets", json={"name": "Cap", "monthly_limit": 10, "action": "block"})
    client.post("/api/budgets", json={"name": "Other project", "project_id": "other",
                                      "monthly_limit": 1, "action": "block"})
    client.post("/api/budgets", json={"name": "Staging", "environment": "staging",
                                      "monthly_limit": 1, "action": "block"})
    client.post("/api/budgets", json={"name": "Cheap", "project_id": "proj", "monthly_limit": 5,
                                      "action": "downgrade", "downgrade_model": "gpt-4o-mini"})

    _ingest(app, key, 6)
    state = _state(app, key).get_json()["budgets"]
    assert [(b["name"], b["over"]) for b in state] == [("Cap", False), ("Cheap", True)]
    assert state[1]["month_to_date"] == 6
    assert state[1]["downgrade_model"] == "gpt-4o-mini"


def test_budget_state_only_counts_own_events(app, temp_db):
    ana, ana_key = _signed_in(app, temp_db, "ana")
    _, ben_key = _signed_in(app, temp_db, "ben")
    ana.post("/api/budgets", json={"name": "Cap", "monthly_limit": 10, "action": "block"})
    _ingest(app, ben_key, 50)
    assert _state(app, ana_key).get_json()["budgets"][0]["over"] is False
    assert _state(app, ben_key).get_json()["budgets"] == []


# ---- the SDK guard ----


class FakeAPI:
    def __init__(self, budgets=None, error=None, delay=0.0):
        self.budgets = budgets or []
        self.error = error
        self.delay = delay
        self.calls = 0

    def get_budgets(self, timeout=None):
        self.calls += 1
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return None if self.budgets is None else {"budgets": self.budgets}


def _loaded(budgets):
    guard = BudgetGuard(FakeAPI(budgets))
    guard._fetch()
    return guard


BLOCK = {"id": 1, "name": "Cap", "action": "block", "monthly_limit": 10, "month_to_date": 12, "over": True}
DOWNGRADE = {"id": 2, "name": "Cheap", "action": "downgrade", "downgrade_model": "gpt-4o-mini",
             "monthly_limit": 5, "month_to_date": 6, "over": True}


def test_block_raises_a_clear_catchable_error():
    with pytest.raises(stacksense.BudgetExceededError) as caught:
        _loaded([BLOCK]).apply("openai", {"model": "gpt-4o"})
    assert 'budget "Cap"' in str(caught.value)
    assert "$10.00" in str(caught.value)
    assert caught.value.budget["id"] == 1


def test_block_wins_over_downgrade_and_under_limit_budgets_do_nothing():
    with pytest.raises(BudgetExceededError):
        _loaded([DOWNGRADE, BLOCK]).apply("openai", {"model": "gpt-4o"})
    under = {**BLOCK, "over": False}
    assert _loaded([under]).apply("openai", {"model": "gpt-4o"}) == {"model": "gpt-4o"}


def test_downgrade_swaps_model_only_where_the_provider_offers_it():
    guard = _loaded([DOWNGRADE])
    assert guard.apply("openai", {"model": "gpt-4o", "messages": []}) == {"model": "gpt-4o-mini", "messages": []}
    # Anthropic has no gpt-4o-mini, so its calls are left alone.
    assert guard.apply("anthropic", {"model": "claude-sonnet-4"}) == {"model": "claude-sonnet-4"}


@pytest.mark.parametrize("api", [FakeAPI(budgets=None), FakeAPI(error=RuntimeError("boom")),
                                 FakeAPI(error=KeyError("budgets"))])
def test_guard_fails_open_when_the_api_fails(api):
    guard = BudgetGuard(api)
    guard._fetch()
    assert guard.apply("openai", {"model": "gpt-4o"}) == {"model": "gpt-4o"}


def test_guard_forgets_state_that_is_too_old():
    guard = _loaded([BLOCK])
    guard._fetched_at -= budgets_module.STALE_SECONDS + 1
    guard._next_fetch = time.monotonic() + 60  # API unreachable: no fresh answer arrives
    assert guard.apply("openai", {"model": "gpt-4o"}) == {"model": "gpt-4o"}


def test_guard_never_waits_on_a_slow_api():
    api = FakeAPI([BLOCK], delay=2)
    guard = BudgetGuard(api)
    started = time.monotonic()
    assert guard.apply("openai", {"model": "gpt-4o"}) == {"model": "gpt-4o"}
    guard.apply("openai", {"model": "gpt-4o"})
    assert time.monotonic() - started < 0.5
    assert api.calls == 1  # one fetch at a time, at most once a minute


# ---- through a monitored client ----


class FakeCompletions:
    def __init__(self):
        self.models = []

    def create(self, **kwargs):
        self.models.append(kwargs["model"])
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        return SimpleNamespace(usage=usage, model=kwargs["model"])


def _monitored(budgets):
    ss = StackSense(api_key="ss_live_test", project_id="proj")
    completions = FakeCompletions()
    client = ss.monitor(SimpleNamespace(chat=SimpleNamespace(completions=completions)), provider="openai")
    ss.budget_guard.api_client = FakeAPI(budgets)
    ss.budget_guard._fetch()  # the guard monitor() handed to the proxy
    return ss, client, completions


def test_blocked_call_never_reaches_the_provider():
    ss, client, completions = _monitored([BLOCK])
    with pytest.raises(BudgetExceededError):
        client.chat.completions.create(model="gpt-4o", messages=[])
    assert completions.models == []
    ss.close()


def test_downgraded_call_uses_and_records_the_cheaper_model():
    ss, client, completions = _monitored([DOWNGRADE])
    client.chat.completions.create(model="gpt-4o", messages=[])
    assert completions.models == ["gpt-4o-mini"]
    assert ss.tracker.get_events()[-1]["model"] == "gpt-4o-mini"
    ss.close()


def test_sdk_blocks_on_state_from_the_server(app, temp_db):
    client, key = _signed_in(app, temp_db)
    client.post("/api/budgets", json={"name": "Cap", "project_id": "proj", "monthly_limit": 5,
                                      "action": "block"})
    _ingest(app, key, 6)

    class ServerAPI:
        def get_budgets(self, timeout=None):
            return _state(app, key).get_json()

    guard = BudgetGuard(ServerAPI())
    guard._fetch()
    with pytest.raises(BudgetExceededError):
        guard.apply("openai", {"model": "gpt-4o"})


def test_api_client_get_budgets_sends_only_scope(monkeypatch):
    captured = {}

    class Response:
        ok = True
        status_code = 200

        def json(self):
            return {"budgets": []}

    def fake_get(url, params=None, headers=None, timeout=None):
        captured.update(url=url, params=params, auth=headers["Authorization"], timeout=timeout)
        return Response()

    api = APIClient(Settings(api_key="ss_live_x", project_id="proj", api_base_url="https://example.test/v1"))
    monkeypatch.setattr(api._events_session, "get", fake_get)
    assert api.get_budgets(timeout=2) == {"budgets": []}
    assert captured == {"url": "https://example.test/v1/budgets",
                        "params": {"project_id": "proj", "environment": "production"},
                        "auth": "Bearer ss_live_x", "timeout": 2}


def test_api_client_get_budgets_returns_none_when_unreachable():
    api = APIClient(Settings(api_key="ss_live_x", api_base_url="http://127.0.0.1:9/v1"))
    assert api.get_budgets(timeout=1) is None
