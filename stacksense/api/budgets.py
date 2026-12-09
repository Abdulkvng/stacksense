"""
Budget enforcement in the SDK: block or downgrade calls once a budget set to do so is
over its monthly limit.

Budget state comes from GET {api_base_url}/budgets, authenticated with the StackSense
API key, and is refreshed in a background thread at most once a minute, so a call
never waits on it. Only the project and environment names are sent. If the API can't
be reached, the last answer is used for a few minutes and then calls go through.
"""

import threading
import time
from typing import Any, Dict, List, Optional

from stacksense.logger.logger import get_logger
from stacksense.pricing import find_price

REFRESH_SECONDS = 60
STALE_SECONDS = 300
FETCH_TIMEOUT_SECONDS = 5
MODEL_KWARGS = ("model", "modelId", "model_id")


class BudgetExceededError(Exception):
    """Raised instead of making a call when a budget set to block is over its limit."""

    def __init__(self, budget: Dict[str, Any]):
        self.budget = budget
        super().__init__(
            f'StackSense budget "{budget.get("name")}" is over its '
            f'${float(budget.get("monthly_limit") or 0):,.2f} monthly limit '
            f'(${float(budget.get("month_to_date") or 0):,.2f} spent), so the call was not made. '
            "Raise the limit or change the budget's action in the dashboard to allow calls."
        )


class BudgetGuard:
    """Checks each call against the latest budget state the API returned."""

    def __init__(self, api_client, debug: bool = False):
        self.api_client = api_client
        self.logger = get_logger(__name__, debug=debug)
        self._lock = threading.Lock()
        self._over: List[Dict[str, Any]] = []  # budgets over their limit, from the last answer
        self._fetched_at: Optional[float] = None
        self._next_fetch = 0.0
        self._fetching = False

    def refresh(self) -> None:
        """Start a background fetch unless one is running or the state is still fresh."""
        now = time.monotonic()
        with self._lock:
            if self._fetching or now < self._next_fetch:
                return
            self._fetching = True
            self._next_fetch = now + REFRESH_SECONDS
        threading.Thread(target=self._fetch, name="stacksense-budgets", daemon=True).start()

    def _fetch(self) -> None:
        try:
            data = self.api_client.get_budgets(timeout=FETCH_TIMEOUT_SECONDS)
            if data is not None:
                over = [budget for budget in data["budgets"] if budget.get("over")]
                with self._lock:
                    self._over = over
                    self._fetched_at = time.monotonic()
        except Exception as e:  # a bad answer must never break the caller's calls
            self.logger.debug(f"StackSense: could not read budget state: {e}")
        finally:
            with self._lock:
                self._fetching = False

    def over_budgets(self) -> List[Dict[str, Any]]:
        """Budgets over their limit, or none when the last answer is too old to trust."""
        with self._lock:
            if self._fetched_at is None or time.monotonic() - self._fetched_at > STALE_SECONDS:
                return []
            return list(self._over)

    def apply(self, provider: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Return the kwargs to call with: unchanged, or with a cheaper model.

        Raises BudgetExceededError when a budget set to block is over its limit.
        A downgrade only applies when the price catalog lists the cheaper model under
        this call's provider, so a model is never sent to a provider that lacks it.
        """
        self.refresh()
        over = self.over_budgets()
        if not over:
            return kwargs
        for budget in over:
            if budget.get("action") == "block":
                raise BudgetExceededError(budget)

        key = next((name for name in MODEL_KWARGS if kwargs.get(name)), None)
        if key is None:
            return kwargs
        for budget in over:
            model = budget.get("downgrade_model")
            if budget.get("action") == "downgrade" and model and find_price(provider, model):
                if kwargs[key] == model:
                    return kwargs
                return {**kwargs, key: model}
        return kwargs
