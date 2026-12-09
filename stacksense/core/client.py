"""
Main StackSense client for monitoring AI infrastructure
"""

import os
import types
from typing import Any, Optional, Dict, List
from datetime import datetime
from urllib.parse import urlparse

from stacksense.monitoring.tracker import MetricsTracker
from stacksense.analytics.analyzer import Analytics
from stacksense.config.settings import Settings
from stacksense.logger.logger import get_logger
from stacksense.api.client import APIClient

# SDK package (or package prefix) -> provider. Matched against the client's
# module as a whole package name, so "langchain_openai" never matches "openai".
# More specific prefixes come first: "openai.lib.azure" before "openai".
MODULE_PROVIDERS = {
    "openai.lib.azure": "azure",
    "openai": "openai",
    "anthropic": "anthropic",
    "google.generativeai": "google",
    "google.genai": "google",
    "google.cloud.aiplatform": "google",
    "vertexai": "google",
    "mistralai": "mistral",
    "cohere": "cohere",
    "deepseek": "deepseek",
    "ai21": "ai21",
    "together": "together",
    "groq": "groq",
    "perplexity": "perplexity",
    "replicate": "replicate",
    "elevenlabs": "elevenlabs",
    "pinecone": "pinecone",
    "fireworks": "fireworks",
    "cerebras": "cerebras",
    "sambanova": "sambanova",
    "ollama": "ollama",
    "litellm": "litellm",
    "huggingface_hub": "huggingface",
    "voyageai": "voyage",
    "xai_sdk": "xai",
    "zhipuai": "zhipu",
    "zai": "zhipu",
    "dashscope": "qwen",
    "writerai": "writer",
}

# API host (or a parent domain of it) -> provider, for OpenAI- and
# Anthropic-compatible endpoints called through those SDKs with a base_url.
HOST_PROVIDERS = {
    "api.openai.com": "openai",
    "openai.azure.com": "azure",
    "cognitiveservices.azure.com": "azure",
    "services.ai.azure.com": "azure",
    "x.ai": "xai",
    "deepseek.com": "deepseek",
    "groq.com": "groq",
    "openrouter.ai": "openrouter",
    "together.xyz": "together",
    "together.ai": "together",
    "fireworks.ai": "fireworks",
    "moonshot.ai": "moonshot",
    "moonshot.cn": "moonshot",
    "aliyuncs.com": "qwen",
    "bigmodel.cn": "zhipu",
    "z.ai": "zhipu",
    "cerebras.ai": "cerebras",
    "sambanova.ai": "sambanova",
    "mistral.ai": "mistral",
    "googleapis.com": "google",
    "perplexity.ai": "perplexity",
    "deepinfra.com": "deepinfra",
    "novita.ai": "novita",
    "hyperbolic.xyz": "hyperbolic",
    "nebius.com": "nebius",
    "minimax.io": "minimax",
    "minimaxi.com": "minimax",
    "lambda.ai": "lambda",
    "integrate.api.nvidia.com": "nvidia_nim",
    "baseten.co": "baseten",
    "siliconflow.cn": "siliconflow",
    "siliconflow.com": "siliconflow",
    "ai-gateway.vercel.sh": "vercel_ai_gateway",
    "gateway.ai.cloudflare.com": "cloudflare",
    "api.cloudflare.com": "cloudflare",
}

LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
OLLAMA_PORT = 11434


class StackSense:
    """
    Main StackSense client for monitoring AI API usage, cost, and performance.

    Usage:
        ss = StackSense(api_key="your_key")
        client = ss.monitor(openai.OpenAI())
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        project_id: Optional[str] = None,
        environment: str = "production",
        auto_track: bool = True,
        debug: bool = False,
    ):
        """
        Initialize StackSense client.

        Args:
            api_key: StackSense API key (or set STACKSENSE_API_KEY env var)
            project_id: Project identifier (or set STACKSENSE_PROJECT_ID env var)
            environment: Environment name (production, staging, development)
            auto_track: Automatically track all API calls
            debug: Enable debug logging
        """
        self.settings = Settings(
            api_key=api_key or os.getenv("STACKSENSE_API_KEY"),
            project_id=project_id or os.getenv("STACKSENSE_PROJECT_ID", "default"),
            environment=environment,
            auto_track=auto_track,
            debug=debug,
        )

        self.logger = get_logger(__name__, debug=debug)

        # Initialize database if enabled. With an API key and no database chosen,
        # events only go to the hosted API instead of a ./stacksense.db file.
        from stacksense.database.connection import database_configured

        send_only = bool(self.settings.api_key) and not database_configured(
            self.settings.database_url
        )
        self.db_manager = None
        if self.settings.enable_database and not send_only:
            try:
                from stacksense.database.connection import get_db_manager

                self.db_manager = get_db_manager(
                    database_url=self.settings.database_url,
                    echo=self.settings.database_echo,
                    create_tables=self.settings.database_auto_create,
                )
                self.logger.info("Database initialized")
            except Exception as e:
                self.logger.warning(
                    f"Failed to initialize database: {e}. Continuing without database."
                )

        self.tracker = MetricsTracker(settings=self.settings, db_manager=self.db_manager)
        self.analytics = Analytics(tracker=self.tracker, db_manager=self.db_manager)
        self.api_client = APIClient(settings=self.settings)

        # With an API key, budgets set to block or downgrade in the dashboard apply here.
        self.budget_guard = None
        if self.settings.api_key:
            from stacksense.api.budgets import BudgetGuard

            self.budget_guard = BudgetGuard(self.api_client, debug=debug)

        self._monitored_clients: List[Any] = []

        self.logger.info(f"StackSense initialized for project: {self.settings.project_id}")

    def monitor(self, client: Any, provider: Optional[str] = None) -> Any:
        """
        Wrap an AI API client to enable monitoring.

        Args:
            client: The API client to monitor (e.g., openai.OpenAI())
            provider: Provider name (auto-detected if None)

        Returns:
            Wrapped client with monitoring enabled
        """
        if provider is None:
            provider = self._detect_provider(client)

        self.logger.info(f"Monitoring {provider} client")

        # Fetch budget state now so it's usually there before the first call.
        if self.budget_guard:
            self.budget_guard.refresh()

        # Wrap the client with our monitoring proxy
        wrapped_client = self._wrap_client(client, provider)
        self._monitored_clients.append(wrapped_client)

        return wrapped_client

    def _detect_provider(self, client: Any) -> str:
        """Auto-detect the provider from the client's SDK and, for
        OpenAI/Anthropic-compatible clients, the API host it points at."""
        module = _client_module(client)

        # boto3 clients are all botocore.client; the service says which one.
        if module.startswith("botocore"):
            service_model = getattr(getattr(client, "meta", None), "service_model", None)
            if getattr(service_model, "service_name", None) == "bedrock-runtime":
                return "bedrock"
            return "unknown"

        provider = "unknown"
        for package, name in MODULE_PROVIDERS.items():
            if module == package or module.startswith(package + "."):
                provider = name
                break

        if provider in ("openai", "anthropic"):
            provider = _provider_from_base_url(getattr(client, "base_url", None)) or provider

        return provider

    def _wrap_client(self, client: Any, provider: str) -> Any:
        """Wrap client with monitoring proxy."""
        from stacksense.utils.helpers import ClientProxy, AsyncClientProxy

        if "Async" in type(client).__name__:
            return AsyncClientProxy(client, self.tracker, provider, self.budget_guard)

        return ClientProxy(client, self.tracker, provider, self.budget_guard)

    def track_event(
        self, event_type: str, provider: str, metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Manually track a custom event.

        Args:
            event_type: Type of event (e.g., "api_call", "error")
            provider: Provider name
            metadata: Additional event metadata
        """
        self.tracker.track_event(event_type=event_type, provider=provider, metadata=metadata or {})

    def get_metrics(self, timeframe: Optional[str] = None) -> Dict[str, Any]:
        """
        Get current metrics summary.

        Args:
            timeframe: Time period (e.g., "1h", "24h", "7d")

        Returns:
            Dictionary with metrics summary
        """
        return self.analytics.get_summary(timeframe=timeframe)

    def get_cost_breakdown(self) -> Dict[str, float]:
        """Get cost breakdown by provider."""
        return self.analytics.get_cost_breakdown()

    def get_performance_stats(self) -> Dict[str, Any]:
        """Get performance statistics."""
        return self.analytics.get_performance_stats()

    def create_dashboard(self, output: str = "dashboard.html", timeframe: str = "7d") -> str:
        """
        Generate an HTML dashboard with metrics visualizations.

        Args:
            output: Output file path
            timeframe: Time period to display

        Returns:
            Path to generated dashboard
        """
        try:
            from stacksense.analytics.dashboard import create_dashboard

            return create_dashboard(self.analytics, output=output, timeframe=timeframe)
        except ImportError:
            self.logger.error(
                "Dashboard feature requires additional dependencies. "
                "Install with: pip install stacksense[dashboard]"
            )
            raise

    def flush(self) -> None:
        """Flush any pending metrics to the API."""
        self.tracker.flush()

    def close(self) -> None:
        """Send anything still queued and stop the background sender."""
        self.tracker.close()

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - flush metrics."""
        self.flush()
        return False


def _client_module(client: Any) -> str:
    """Module name that identifies the SDK. Modules and classes passed in
    directly (litellm, dashscope.Generation) name themselves."""
    if isinstance(client, types.ModuleType):
        return client.__name__
    if isinstance(client, type):
        return client.__module__
    return type(client).__module__


def _provider_from_base_url(base_url: Any) -> Optional[str]:
    """Map a client's base_url to a provider, or None if the host is not known."""
    if not base_url:
        return None
    try:
        parsed = urlparse(str(base_url))
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if not host:
        return None

    if host in LOCAL_HOSTS:
        return "ollama" if port == OLLAMA_PORT else "local"

    # Try the host, then each parent domain: api.groq.com, groq.com, com.
    labels = host.split(".")
    for i in range(len(labels)):
        provider = HOST_PROVIDERS.get(".".join(labels[i:]))
        if provider:
            return provider
    return None
