"""
Metrics tracking and collection
"""

from typing import Dict, Any, List, Optional
from datetime import datetime
from collections import defaultdict
from threading import Lock

from stacksense.logger.logger import get_logger
from stacksense.pricing import find_price
from stacksense.tagging import current_tags


def _match_price(table: Dict[str, Dict[str, float]], model_key: str, min_length: int = 1):
    """Exact model match first, then the longest name contained in a dated or aliased model ID."""
    if not model_key:
        return None
    for name, pricing in table.items():
        if name.lower() == model_key:
            return pricing
    matches = [
        name
        for name in table
        if name != "default" and len(name) >= min_length and name.lower() in model_key
    ]
    return table[max(matches, key=len)] if matches else None


class MetricsTracker:
    """
    Tracks metrics for AI API calls including tokens, cost, latency, and errors.
    """

    # USD per 1M tokens, standard (non-batch) rates. Checked against each provider's pricing page
    # on 2026-12-07. Long-context tiers (e.g. Gemini above 200K, OpenAI above 272K) and cached-input
    # discounts are not applied, so very long or heavily cached prompts are estimated at the base rate.
    PRICING = {
        # https://developers.openai.com/api/docs/pricing
        "openai": {
            "gpt-6.2-astra": {"input": 8.0, "output": 40.0},
            "gpt-6.2-sol": {"input": 2.0, "output": 10.0},
            "gpt-6.1-sol": {"input": 2.0, "output": 10.0},
            "gpt-6.1-terra": {"input": 1.0, "output": 5.0},
            "gpt-6-astra": {"input": 10.0, "output": 50.0},
            "gpt-6-sol": {"input": 2.0, "output": 10.0},
            "gpt-6-luna": {"input": 0.10, "output": 0.50},
            "gpt-5.6-sol": {"input": 5.0, "output": 30.0},
            "gpt-5.6-terra": {"input": 2.0, "output": 12.0},
            "gpt-5.6-luna": {"input": 0.20, "output": 1.20},
            "gpt-5.5-pro": {"input": 30.0, "output": 180.0},
            "gpt-5-5-pro": {"input": 30.0, "output": 180.0},
            "gpt-5.5": {"input": 5.0, "output": 30.0},
            "gpt-5-5": {"input": 5.0, "output": 30.0},
            "gpt-5.4-pro": {"input": 30.0, "output": 180.0},
            "gpt-5.4-mini": {"input": 0.75, "output": 4.50},
            "gpt-5-4-mini": {"input": 0.75, "output": 4.50},
            "gpt-5.4-nano": {"input": 0.20, "output": 1.25},
            "gpt-5.4": {"input": 2.50, "output": 15.0},
            "gpt-5-4": {"input": 2.50, "output": 15.0},
            "gpt-5.2-pro": {"input": 21.0, "output": 168.0},
            "gpt-5.2": {"input": 1.75, "output": 14.0},
            "gpt-5.1": {"input": 1.25, "output": 10.0},
            "gpt-5-pro": {"input": 15.0, "output": 120.0},
            "gpt-5-mini": {"input": 0.25, "output": 2.0},
            "gpt-5-nano": {"input": 0.05, "output": 0.40},
            "gpt-5": {"input": 1.25, "output": 10.0},
            "gpt-4.1-mini": {"input": 0.40, "output": 1.60},
            "gpt-4.1": {"input": 2.0, "output": 8.0},
            "gpt-4o": {"input": 2.50, "output": 10.0},
            "gpt-4o-mini": {"input": 0.15, "output": 0.60},
            "gpt-4-turbo": {"input": 10.0, "output": 30.0},
            "gpt-4": {"input": 30.0, "output": 60.0},
            "gpt-3.5-turbo": {"input": 0.5, "output": 1.5},
            "o1": {"input": 15.0, "output": 60.0},
            "o1-mini": {"input": 3.0, "output": 12.0},
            "o1-pro": {"input": 150.0, "output": 600.0},
            "o3-pro": {"input": 20.0, "output": 80.0},
            "o3": {"input": 2.0, "output": 8.0},
            "o3-mini": {"input": 1.10, "output": 4.40},
            "text-embedding-3-small": {"input": 0.02, "output": 0.0},
            "text-embedding-3-large": {"input": 0.13, "output": 0.0},
        },
        # https://platform.claude.com/docs/en/about-claude/pricing
        "anthropic": {
            "claude-fable-5-2": {"input": 8.0, "output": 40.0},
            "claude-fable-5-1": {"input": 10.0, "output": 50.0},
            "claude-fable-5": {"input": 10.0, "output": 50.0},
            "claude-opus-5-5": {"input": 4.0, "output": 20.0},
            "claude-opus-5": {"input": 5.0, "output": 25.0},
            "claude-opus-4-8": {"input": 5.0, "output": 25.0},
            "claude-opus-4-7": {"input": 5.0, "output": 25.0},
            "claude-opus-4-6": {"input": 5.0, "output": 25.0},
            "claude-opus-4-5": {"input": 5.0, "output": 25.0},
            "claude-opus-4": {"input": 15.0, "output": 75.0},
            "claude-sonnet-5-5": {"input": 2.0, "output": 10.0},
            "claude-sonnet-5": {"input": 2.0, "output": 10.0},
            "claude-sonnet-4-6": {"input": 3.0, "output": 15.0},
            "claude-sonnet-4": {"input": 3.0, "output": 15.0},
            # Haiku 5.5 is 0.10 / 0.50 up to a 100K-token prompt and 0.50 / 2.50 above it.
            "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
            "claude-haiku-4-5": {"input": 1.0, "output": 5.0},
            "claude-3-5-sonnet": {"input": 3.0, "output": 15.0},
            "claude-3-5-haiku": {"input": 0.80, "output": 4.0},
            "claude-3-opus": {"input": 15.0, "output": 75.0},
            "claude-3-haiku": {"input": 0.25, "output": 1.25},
        },
        # https://aistudio.google.com/docs/pricing
        "google": {
            "gemini-4-carbon": {"input": 4.0, "output": 20.0},
            "gemini-4-argon": {"input": 4.0, "output": 20.0},
            "gemini-4-neon": {"input": 3.0, "output": 15.0},
            "gemini-4-hydrogen": {"input": 1.50, "output": 7.50},
            "gemini-4-live": {"input": 0.75, "output": 4.50},
            # Gemini 3.8 and 3.6 Flash double to 1.50 / 7.50 on 2027-01-01.
            "gemini-3.8-flash": {"input": 0.75, "output": 3.75},
            "gemini-3.8-live": {"input": 0.75, "output": 4.50},
            "gemini-3.6-flash": {"input": 0.75, "output": 3.75},
            "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
            "gemini-3.1-flash-lite": {"input": 0.25, "output": 1.50},
            "gemini-3.1-flash-live": {"input": 0.75, "output": 4.50},
            "gemini-3.1-pro": {"input": 2.0, "output": 12.0},
            "gemini-3-flash": {"input": 0.50, "output": 3.0},
            "gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40},
            "gemini-2.0-flash": {"input": 0.10, "output": 0.40},
            "gemini-2.0-flash-lite": {"input": 0.075, "output": 0.30},
            "gemini-1.5-pro": {"input": 1.25, "output": 5.0},
            "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
            "gemini-embedding-001": {"input": 0.15, "output": 0.0},
        },
        # https://docs.grok.com/docs/models
        "xai": {
            "grok-4.7": {"input": 2.0, "output": 6.0},
            "grok-4.6": {"input": 2.0, "output": 6.0},
            "grok-4.5": {"input": 2.0, "output": 6.0},
            "grok-4.3": {"input": 1.25, "output": 2.50},
            "grok-4.20": {"input": 1.25, "output": 2.50},
        },
        # https://docs.mistral.ai/inference/pricing
        "mistral": {
            "mistral-large": {"input": 0.70, "output": 2.10},
            "mistral-small": {"input": 0.15, "output": 0.60},
            "magistral-medium": {"input": 2.0, "output": 5.0},
            "magistral-small": {"input": 0.50, "output": 1.50},
            "ministral-3-14b": {"input": 0.20, "output": 0.20},
            "ministral-3-8b": {"input": 0.15, "output": 0.15},
            "ministral-3-3b": {"input": 0.10, "output": 0.10},
            "mistral-nemo": {"input": 0.15, "output": 0.15},
            "codestral": {"input": 0.30, "output": 0.90},
        },
        "cohere": {
            "command-r-plus": {"input": 2.50, "output": 10.0},
            "command-r": {"input": 0.15, "output": 0.60},
            "embed-v4": {"input": 0.10, "output": 0.0},
        },
        # https://api-docs.deepseek.com/quick_start/pricing (peak-hour rates; off-peak is half)
        "deepseek": {
            "deepseek-v4-pro": {"input": 1.32, "output": 3.96},
            "deepseek-v4-flash": {"input": 0.30, "output": 1.20},
            "deepseek-flash": {"input": 0.30, "output": 1.20},
            "deepseek-chat": {"input": 0.14, "output": 0.28},
            "deepseek-reasoner": {"input": 0.55, "output": 2.19},
        },
        # https://kimi.com/resources/kimi-k3-pricing
        "moonshot": {
            "kimi-k3": {"input": 3.0, "output": 15.0},
        },
        # https://www.alibabacloud.com/help/en/model-studio/model-pricing (up to 256K input)
        "qwen": {
            "qwen4-max": {"input": 1.50, "output": 4.50},
            "qwen3.8-max": {"input": 2.0, "output": 6.0},
            "qwen3.7-max": {"input": 2.50, "output": 7.50},
            "qwen-max": {"input": 1.60, "output": 6.40},
            "qwen3.7-plus": {"input": 0.40, "output": 1.60},
            "qwen-plus": {"input": 0.40, "output": 1.20},
            "qwen3.8-flash": {"input": 0.15, "output": 0.47},
            "qwen-flash": {"input": 0.05, "output": 0.40},
        },
        # https://docs.z.ai/guides/overview/pricing
        "zhipu": {
            "glm-5.4": {"input": 1.40, "output": 4.40},
            "glm-5.3-flashx": {"input": 0.37, "output": 1.25},
            "glm-5.3-flash": {"input": 0.15, "output": 0.50},
            "glm-5.3": {"input": 1.40, "output": 4.40},
            "glm-5": {"input": 1.0, "output": 3.20},
            "glm-4.7-flash": {"input": 0.0, "output": 0.0},
            "glm-4.7": {"input": 0.60, "output": 2.20},
            "glm-4.6": {"input": 0.60, "output": 2.20},
            "glm-4.5-flash": {"input": 0.0, "output": 0.0},
        },
        # https://dev.meta.ai/products/meta-model-api/
        "meta": {
            "muse-wonder": {"input": 4.0, "output": 20.0},
            "muse-spark-1.3-contributor": {"input": 0.10, "output": 0.20},
            "muse-spark-1.2-contributor": {"input": 0.10, "output": 0.20},
            "muse-spark": {"input": 1.25, "output": 4.25},
            "muse-ember": {"input": 0.10, "output": 0.50},
        },
        # https://mimo.mi.com/docs/en-US/price/pay-as-you-go
        "xiaomi": {
            "mimo-v2.6-pro-ultraspeed": {"input": 4.35, "output": 8.70},
            "mimo-v2.6-pro": {"input": 0.435, "output": 0.87},
            "mimo-v2.6-flash": {"input": 0.14, "output": 0.28},
        },
        "ai21": {
            "jamba-1.5-large": {"input": 2.0, "output": 8.0},
            "jamba-1.5-mini": {"input": 0.20, "output": 0.40},
            "jamba-instruct": {"input": 0.50, "output": 0.70},
        },
        # https://www.together.ai/pricing
        "together": {
            "kimi-k3.1-pro": {"input": 2.0, "output": 10.0},
            "meta-llama/Meta-Llama-3.1-405B-Instruct-Turbo": {"input": 3.50, "output": 3.50},
            "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo": {"input": 0.88, "output": 0.88},
            "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo": {"input": 0.18, "output": 0.18},
            "mistralai/Mixtral-8x22B-Instruct-v0.1": {"input": 1.20, "output": 1.20},
        },
        # https://console.groq.com/docs/models (Groq lists its Llama models as contact-sales)
        "groq": {
            "gpt-oss-120b": {"input": 0.33, "output": 0.71},
            "gpt-oss-20b": {"input": 0.17, "output": 0.36},
            "llama-3.3-70b-versatile": {"input": 0.59, "output": 0.79},
            "llama-3.1-8b-instant": {"input": 0.05, "output": 0.08},
            "mixtral-8x7b-32768": {"input": 0.24, "output": 0.24},
            "gemma2-9b-it": {"input": 0.20, "output": 0.20},
        },
        # https://docs.perplexity.ai/docs/agent-api/models.md
        "perplexity": {
            "sonar-pro": {"input": 3.0, "output": 15.0},
            "sonar-reasoning-pro": {"input": 2.0, "output": 8.0},
            "sonar-reasoning": {"input": 1.0, "output": 5.0},
            "sonar": {"input": 0.25, "output": 2.50},
        },
        "replicate": {
            "meta/meta-llama-3-70b-instruct": {"input": 0.65, "output": 2.75},
            "meta/meta-llama-3-8b-instruct": {"input": 0.05, "output": 0.25},
            "stability-ai/sdxl": {"input": 0.0, "output": 0.0},
            "default": {"input": 0.30, "output": 1.05},
        },
        "elevenlabs": {
            "default": {"characters": 0.30},  # per 1000 characters
        },
        "pinecone": {
            "default": {"queries": 0.0001},  # per query
        },
    }

    def __init__(self, settings, db_manager=None):
        """
        Initialize metrics tracker.

        Args:
            settings: StackSense settings object
            db_manager: Optional DatabaseManager instance for persistence
        """
        self.settings = settings
        self.logger = get_logger(__name__, debug=settings.debug)
        self._lock = Lock()
        self.db_manager = db_manager

        # With a StackSense API key, events also go to the hosted API in the background.
        self.sender = None
        if settings.api_key:
            from stacksense.api.client import APIClient
            from stacksense.api.sender import EventSender

            self.sender = EventSender(
                APIClient(settings=settings),
                batch_size=settings.batch_size,
                interval=settings.flush_interval,
                debug=settings.debug,
            )

        # Metrics storage. Long-running processes such as the gateway turn keep_events off so
        # the in-memory list doesn't grow forever; the database and the sender still get events.
        self.keep_events = True
        self._events: List[Dict[str, Any]] = []
        self._metrics = {
            "total_calls": 0,
            "total_tokens": 0,
            "total_cost": 0.0,
            "by_provider": defaultdict(
                lambda: {
                    "calls": 0,
                    "tokens": 0,
                    "cost": 0.0,
                    "errors": 0,
                    "total_latency": 0.0,
                }
            ),
        }

    def track_call(
        self,
        provider: str,
        model: str,
        tokens: Optional[Dict[str, int]] = None,
        latency: float = 0.0,
        success: bool = True,
        error: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Track an API call.

        Args:
            provider: Provider name (openai, anthropic, etc.)
            model: Model identifier
            tokens: Token usage dict with 'input' and 'output' keys
            latency: Call latency in milliseconds
            success: Whether the call succeeded
            error: Error message if failed
            metadata: Additional metadata
        """
        active_tags = current_tags()
        if active_tags:
            metadata = dict(metadata or {})
            metadata["tags"] = {**active_tags, **(metadata.get("tags") or {})}

        with self._lock:
            timestamp = datetime.utcnow().isoformat()

            # Calculate cost
            cost = 0.0
            total_tokens = 0
            if tokens:
                cost = self._calculate_cost(provider, model, tokens)
                total_tokens = tokens.get("input", 0) + tokens.get("output", 0)

            # Create event
            event = {
                "timestamp": timestamp,
                "provider": provider,
                "model": model,
                "tokens": tokens or {},
                "total_tokens": total_tokens,
                "cost": cost,
                "latency": latency,
                "success": success,
                "error": error,
                "metadata": metadata or {},
            }

            if self.keep_events:
                self._events.append(event)
            if self.sender:
                self.sender.send(event)

            # Persist to database if enabled
            if self.settings.enable_database and self.db_manager:
                self._persist_event_to_db(event, metadata)

            # Update aggregated metrics
            self._metrics["total_calls"] += 1
            self._metrics["total_tokens"] += total_tokens
            self._metrics["total_cost"] += cost

            provider_metrics = self._metrics["by_provider"][provider]
            provider_metrics["calls"] += 1
            provider_metrics["tokens"] += total_tokens
            provider_metrics["cost"] += cost
            provider_metrics["total_latency"] += latency

            if not success:
                provider_metrics["errors"] += 1

            self.logger.debug(
                f"Tracked {provider} call: {model} | "
                f"Tokens: {total_tokens} | Cost: ${cost:.4f} | "
                f"Latency: {latency:.2f}ms"
            )

    def track_event(self, event_type: str, provider: str, metadata: Dict[str, Any]) -> None:
        """
        Track a custom event.

        Args:
            event_type: Type of event
            provider: Provider name
            metadata: Event metadata
        """
        with self._lock:
            event = {
                "timestamp": datetime.utcnow().isoformat(),
                "type": event_type,
                "provider": provider,
                "metadata": metadata,
            }
            if self.keep_events:
                self._events.append(event)
            if self.sender:
                self.sender.send(event)

            # Persist to database if enabled
            if self.settings.enable_database and self.db_manager:
                self._persist_event_to_db(event, metadata)

    def _persist_event_to_db(
        self, event: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Persist event to database.

        Args:
            event: Event dictionary
            metadata: Additional metadata
        """
        if not self.db_manager:
            return

        try:
            from stacksense.database.models import Event as EventModel

            # Parse timestamp
            timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))

            # Create database event
            db_event = EventModel(
                timestamp=timestamp,
                project_id=self.settings.project_id,
                environment=self.settings.environment,
                event_type=event.get("type", "api_call"),
                provider=event.get("provider", "unknown"),
                model=event.get("model"),
                input_tokens=event.get("tokens", {}).get("input", 0),
                output_tokens=event.get("tokens", {}).get("output", 0),
                total_tokens=event.get("total_tokens", 0),
                cost=event.get("cost", 0.0),
                latency=event.get("latency", 0.0),
                success=event.get("success", True),
                error=event.get("error"),
                metadata_=event.get("metadata", {}) or (metadata or {}),
                method=(
                    event.get("metadata", {}).get("method")
                    if isinstance(event.get("metadata"), dict)
                    else None
                ),
            )

            # Save to database
            with self.db_manager.get_session() as session:
                session.add(db_event)
                # Session commits automatically via context manager

        except Exception as e:
            # Don't fail tracking if database write fails
            self.logger.warning(f"Failed to persist event to database: {e}")

    def _calculate_cost(self, provider: str, model: str, tokens: Dict[str, int]) -> float:
        """Calculate cost for a call based on token usage."""
        provider_key = (provider or "").lower()
        model_key = (model or "").lower()
        # The synced catalog is refreshed automatically, so it wins on an exact id. The hand-checked
        # table below covers aliases, models the catalog doesn't list yet, and non-token pricing.
        provider_pricing = self.PRICING.get(provider_key, {})
        model_pricing = (
            find_price(provider_key, model_key)
            or _match_price(provider_pricing, model_key)
            or find_price(provider_key, model_key, match="contained")
            or provider_pricing.get("default")
        )

        if not model_pricing:
            # OpenAI-compatible APIs (xAI, DeepSeek, Kimi, Qwen, GLM...) are often called through the
            # OpenAI client, so the provider reads "openai". Look the model up under its maker.
            model_pricing = find_price(provider_key, model_key, match="any_vendor")
        if not model_pricing:
            for other_key, other_pricing in self.PRICING.items():
                if other_key != provider_key:
                    model_pricing = _match_price(other_pricing, model_key, min_length=4)
                    if model_pricing:
                        break

        if not model_pricing:
            self.logger.warning(f"No pricing data for {provider}/{model}")
            return 0.0

        # Calculate cost
        cost = 0.0
        input_tokens = tokens.get("input", 0)
        output_tokens = tokens.get("output", 0)

        if "input" in model_pricing:
            cost += (input_tokens / 1_000_000) * model_pricing["input"]
        if "output" in model_pricing:
            cost += (output_tokens / 1_000_000) * model_pricing["output"]

        # Handle character-based pricing (e.g., ElevenLabs)
        if "characters" in model_pricing:
            chars = tokens.get("characters", 0)
            cost += (chars / 1000) * model_pricing["characters"]

        # Handle query-based pricing (e.g., Pinecone)
        if "queries" in model_pricing:
            queries = tokens.get("queries", 0)
            cost += queries * model_pricing["queries"]

        return cost

    def get_events(
        self, from_db: bool = False, limit: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Get all tracked events.

        Args:
            from_db: If True, fetch from database instead of memory
            limit: Limit number of events returned

        Returns:
            List of event dictionaries
        """
        if from_db and self.settings.enable_database and self.db_manager:
            return self._get_events_from_db(limit=limit)

        with self._lock:
            events = self._events.copy()
            if limit:
                events = events[-limit:]  # Get most recent N events
            return events

    def _get_events_from_db(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Get events from database."""
        try:
            from stacksense.database.models import Event as EventModel
            from sqlalchemy import desc

            with self.db_manager.get_session() as session:
                query = (
                    session.query(EventModel)
                    .filter(
                        EventModel.project_id == self.settings.project_id,
                        EventModel.environment == self.settings.environment,
                    )
                    .order_by(desc(EventModel.timestamp))
                )

                if limit:
                    query = query.limit(limit)

                events = query.all()
                return [event.to_dict() for event in events]
        except Exception as e:
            self.logger.error(f"Failed to fetch events from database: {e}")
            return []

    def get_metrics(self) -> Dict[str, Any]:
        """Get aggregated metrics."""
        with self._lock:
            return {
                "total_calls": self._metrics["total_calls"],
                "total_tokens": self._metrics["total_tokens"],
                "total_cost": self._metrics["total_cost"],
                "by_provider": dict(self._metrics["by_provider"]),
            }

    def flush(self) -> None:
        """Send queued events to the API now and clear the in-memory event list."""
        if self.sender:
            self.sender.flush()
        with self._lock:
            if self._events:
                self.logger.info(f"Flushing {len(self._events)} events")
                # The database and the sender already have them.
                self._events.clear()

    def close(self) -> None:
        """Flush and stop the background sender."""
        if self.sender:
            self.sender.close()
        self.flush()

    def reset(self) -> None:
        """Reset all metrics."""
        with self._lock:
            self._events.clear()
            self._metrics = {
                "total_calls": 0,
                "total_tokens": 0,
                "total_cost": 0.0,
                "by_provider": defaultdict(
                    lambda: {
                        "calls": 0,
                        "tokens": 0,
                        "cost": 0.0,
                        "errors": 0,
                        "total_latency": 0.0,
                    }
                ),
            }
            self.logger.info("Metrics reset")
