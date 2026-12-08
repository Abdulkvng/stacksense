"""The synced price catalog: lookup order, refresh, and the /v1/prices endpoint."""

import json

import pytest

import stacksense.pricing as pricing
from stacksense.monitoring.tracker import MetricsTracker


@pytest.fixture
def fake_catalog(monkeypatch, tmp_path):
    """Swap in a small catalog so tests don't depend on the bundled snapshot's prices."""
    data = {
        "updated": "2026-12-01",
        "models": {
            "openai": {"gpt-9": {"input": 1.0, "output": 2.0}},
            "deepseek": {"deepseek-v9": {"input": 0.5, "output": 1.0}},
            "azure_ai": {"deepseek-v9": {"input": 9.0, "output": 9.0}},
            "openrouter": {"moonshotai/kimi-k9": {"input": 3.0, "output": 6.0}},
        },
    }
    monkeypatch.setattr(pricing, "_catalog", data)
    monkeypatch.setattr(pricing, "_refresh_started", True)
    return data


def cost(provider, model, input_tokens=1_000_000, output_tokens=1_000_000):
    tracker = MetricsTracker.__new__(MetricsTracker)
    tracker.logger = __import__("logging").getLogger("test")
    return tracker._calculate_cost(provider, model, {"input": input_tokens, "output": output_tokens})


def test_bundled_catalog_is_valid_and_large():
    data = json.loads(pricing.BUNDLED_PATH.read_text())
    assert data["unit"] == "USD per 1M tokens"
    assert sum(len(table) for table in data["models"].values()) > 1000
    for table in data["models"].values():
        for price in table.values():
            assert price["input"] >= 0 and price["output"] >= 0


def test_exact_catalog_match(fake_catalog):
    assert cost("openai", "gpt-9") == pytest.approx(3.0)


def test_dated_id_matches_longest_known_name(fake_catalog):
    assert cost("openai", "gpt-9-2026-12-01") == pytest.approx(3.0)


def test_openai_compatible_client_uses_first_party_price_not_reseller(fake_catalog):
    # Called through the OpenAI client, so the provider reads "openai".
    assert cost("openai", "deepseek-v9") == pytest.approx(1.5)


def test_openrouter_fills_models_without_a_first_party_entry(fake_catalog):
    assert cost("openai", "kimi-k9") == pytest.approx(9.0)


def test_hand_table_still_covers_non_token_pricing(fake_catalog):
    tracker = MetricsTracker.__new__(MetricsTracker)
    tracker.logger = __import__("logging").getLogger("test")
    assert tracker._calculate_cost("pinecone", "query", {"queries": 10}) > 0


def test_unknown_model_costs_nothing(fake_catalog):
    assert cost("openai", "not-a-model") == 0.0


def test_newer_cached_catalog_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKSENSE_CACHE_DIR", str(tmp_path))
    cached = {"updated": "2999-01-01", "models": {"openai": {"gpt-cache": {"input": 1, "output": 1}}}}
    (tmp_path / "prices.json").write_text(json.dumps(cached))
    monkeypatch.setattr(pricing, "_catalog", None)
    monkeypatch.setattr(pricing, "_refresh_started", False)
    assert pricing.find_price("openai", "gpt-cache") == {"input": 1, "output": 1}
    monkeypatch.setattr(pricing, "_catalog", None)


def test_refresh_failure_keeps_current_prices(monkeypatch, fake_catalog):
    monkeypatch.setenv("STACKSENSE_PRICES_URL", "http://127.0.0.1:9/v1/prices")
    pricing._refresh()
    assert pricing.find_price("openai", "gpt-9") == {"input": 1.0, "output": 2.0}


def test_auto_refresh_can_be_disabled(monkeypatch):
    monkeypatch.setenv("STACKSENSE_AUTO_PRICES", "false")
    assert not pricing._auto_refresh_enabled()
    monkeypatch.setenv("STACKSENSE_AUTO_PRICES", "true")
    assert pricing._auto_refresh_enabled()


def test_prices_endpoint_serves_catalog(temp_db):
    from stacksense.dashboard.server import create_app

    client = create_app(db_manager=temp_db).test_client()
    response = client.get("/v1/prices")
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert "models" in response.get_json()


def test_vendor_prefixed_ids_resolve(fake_catalog):
    # litellm.completion(model="deepseek/deepseek-v9") and gateway-style ids
    assert cost("litellm", "deepseek/deepseek-v9") == pytest.approx(1.5)
    assert cost("litellm", "moonshotai/kimi-k9") == pytest.approx(9.0)
