"""Model price catalog: bundled with the package and refreshed automatically.

The bundled catalog.json is rebuilt from public price lists by scripts/sync_prices.py
(a scheduled GitHub Action keeps it current). At runtime the SDK also fetches the
latest copy from the StackSense API at most once a day, in the background, and caches
it on disk. Set STACKSENSE_AUTO_PRICES=false to stay on the bundled prices, or
STACKSENSE_PRICES_URL to point at your own copy.
"""

import json
import os
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, Optional

BUNDLED_PATH = Path(__file__).with_name("catalog.json")
DEFAULT_PRICES_URL = "https://stacksense.xyz/v1/prices"
REFRESH_SECONDS = 24 * 60 * 60

Price = Dict[str, float]

_lock = threading.Lock()
_catalog: Optional[dict] = None
_refresh_started = False


def _cache_path() -> Path:
    base = os.getenv("STACKSENSE_CACHE_DIR") or os.path.join(Path.home(), ".cache", "stacksense")
    return Path(base) / "prices.json"


def _auto_refresh_enabled() -> bool:
    return os.getenv("STACKSENSE_AUTO_PRICES", "true").lower() not in ("0", "false", "no", "off")


def _read(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data.get("models"), dict) else None


def _newer(a: Optional[dict], b: Optional[dict]) -> Optional[dict]:
    """The catalog with the later `updated` date (ISO dates compare as strings)."""
    if not a or not b:
        return a or b
    return a if str(a.get("updated", "")) >= str(b.get("updated", "")) else b


def _refresh() -> None:
    """Fetch the latest catalog and cache it. Failures leave the current prices in place."""
    global _catalog
    url = os.getenv("STACKSENSE_PRICES_URL", DEFAULT_PRICES_URL)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "stacksense-sdk"})
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.load(response)
        if not isinstance(data.get("models"), dict):
            return
        cache = _cache_path()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data))
    except Exception:
        return
    with _lock:
        _catalog = _newer(data, _catalog)


def catalog() -> dict:
    """The newest catalog available locally; starts a background refresh when it's stale."""
    global _catalog, _refresh_started
    with _lock:
        if _catalog is None:
            _catalog = _newer(_read(_cache_path()), _read(BUNDLED_PATH)) or {"models": {}}
        if _refresh_started or not _auto_refresh_enabled():
            return _catalog
        _refresh_started = True
        cache = _cache_path()
        stale = not cache.exists() or time.time() - cache.stat().st_mtime > REFRESH_SECONDS
    if stale:
        threading.Thread(target=_refresh, name="stacksense-prices", daemon=True).start()
    return _catalog


def _longest_contained(table: Dict[str, Price], model: str, min_length: int) -> Optional[Price]:
    best = None
    for name, price in table.items():
        if len(name) >= min_length and name in model and (best is None or len(name) > len(best[0])):
            best = (name, price)
    return best[1] if best else None


# Model makers' own price lists. When a client reports the wrong provider (OpenAI-compatible
# endpoints), fall back to these rather than a reseller's marked-up copy.
FIRST_PARTY = (
    "openai",
    "anthropic",
    "google",
    "xai",
    "deepseek",
    "moonshot",
    "qwen",
    "zhipu",
    "mistral",
    "cohere",
    "meta",
    "minimax",
    "xiaomi",
    "ai21",
    "amazon",
)


def find_price(provider: str, model: str, match: str = "exact") -> Optional[Price]:
    """
    Price for a model, per 1M tokens.

    match="exact": the model id under this provider.
    match="contained": the longest known id inside the model id, for dated or suffixed
        ids such as gpt-5.5-2026-11-01.
    match="any_vendor": the exact id under a first-party provider, then OpenRouter.
    """
    provider = (provider or "").lower()
    model = (model or "").lower()
    if not model:
        return None
    models = catalog().get("models", {})
    if match == "exact":
        return models.get(provider, {}).get(model)
    if match == "contained":
        return _longest_contained(models.get(provider, {}), model, min_length=4)
    openrouter = models.get("openrouter", {})
    if model in openrouter:  # vendor/model ids, as LiteLLM and gateways write them
        return openrouter[model]
    name = model.split("/", 1)[-1]
    for vendor in FIRST_PARTY:
        price = models.get(vendor, {}).get(name)
        if price:
            return price
    return next(
        (price for slug, price in openrouter.items() if slug.split("/", 1)[-1] == name), None
    )
