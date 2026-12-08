import logging

from stacksense.analytics.savings import CHEAPER_ALTERNATIVES
from stacksense.monitoring.tracker import MetricsTracker


def tracker():
    instance = MetricsTracker.__new__(MetricsTracker)
    instance.logger = logging.getLogger("test")
    return instance


MILLION = {"input": 1_000_000, "output": 1_000_000}


def test_dated_model_ids_use_the_family_price():
    assert tracker()._calculate_cost("anthropic", "claude-sonnet-4-20250514", MILLION) == 18.0
    assert tracker()._calculate_cost("openai", "gpt-5.4-mini-2026-03-01", MILLION) == 5.25
    # The longest matching name wins, so gpt-5.4-pro is not priced as gpt-5.4.
    assert tracker()._calculate_cost("openai", "gpt-5.4-pro", MILLION) == 210.0


def test_openai_compatible_models_are_priced_from_their_own_table():
    assert tracker()._calculate_cost("openai", "grok-4.7", MILLION) == 8.0
    assert tracker()._calculate_cost("openai", "deepseek-v4-pro", MILLION) == 5.28
    assert tracker()._calculate_cost("openai", "kimi-k3", MILLION) == 18.0


def test_unknown_models_cost_nothing():
    assert tracker()._calculate_cost("openai", "totally-unknown", MILLION) == 0.0


def test_every_suggested_swap_is_priced_and_cheaper():
    for provider, swaps in CHEAPER_ALTERNATIVES.items():
        prices = MetricsTracker.PRICING[provider]
        for model, cheaper in swaps.items():
            assert prices[cheaper]["input"] <= prices[model]["input"], (model, cheaper)
            assert prices[cheaper]["output"] <= prices[model]["output"], (model, cheaper)
