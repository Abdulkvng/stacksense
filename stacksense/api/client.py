"""
API client for communicating with StackSense backend
"""

import json

import requests
from typing import Dict, Any, List, Optional
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from stacksense.logger.logger import get_logger


class APIClient:
    """
    Client for StackSense API communication.
    """

    def __init__(self, settings):
        """
        Initialize API client.

        Args:
            settings: StackSense settings object
        """
        self.settings = settings
        self.logger = get_logger(__name__, debug=settings.debug)
        self.base_url = settings.api_base_url

        # Setup session with retries
        self.session = self._create_session()
        # Event batches are retried by EventSender, so this session never retries on its own.
        self._events_session = requests.Session()

    def _create_session(self) -> requests.Session:
        """Create requests session with retry logic."""
        session = requests.Session()

        # Configure retries
        retry_strategy = Retry(
            total=self.settings.max_retries,
            backoff_factor=self.settings.retry_delay,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "POST", "PUT", "DELETE", "OPTIONS", "TRACE"],
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        return session

    def _get_headers(self) -> Dict[str, str]:
        """Get request headers."""
        headers = {"Content-Type": "application/json", "User-Agent": "StackSense-Python/0.1.0"}

        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"

        return headers

    def send_events(self, events: List[Dict[str, Any]]) -> bool:
        """
        Send events to the API.

        Args:
            events: List of event dictionaries

        Returns:
            True if successful, False otherwise
        """
        if not events:
            return True
        return 200 <= self.post_events(events) < 300

    def post_events(self, events: List[Dict[str, Any]], timeout: float = 10) -> int:
        """
        POST one batch to {base_url}/events, once and without retries.

        The body is {"project_id", "environment", "events": [...]}, where each event is
        a dict built by MetricsTracker. Retrying is left to the caller (EventSender).

        Returns:
            HTTP status code, or 0 if the request never got a response
        """
        url = f"{self.base_url}/events"
        payload = {
            "project_id": self.settings.project_id,
            "environment": self.settings.environment,
            "events": events,
        }
        try:
            # default=str keeps one odd metadata value (a datetime, a Decimal) from failing the batch.
            body = json.dumps(payload, default=str)
            response = self._events_session.post(
                url, data=body, headers=self._get_headers(), timeout=timeout
            )
        except requests.exceptions.RequestException as e:
            self.logger.warning(f"Failed to send {len(events)} events: {e}")
            return 0

        if response.ok:
            self.logger.debug(f"Sent {len(events)} events to API")
        else:
            self.logger.warning(
                f"StackSense API rejected {len(events)} events: "
                f"{response.status_code} {response.text[:200]}"
            )
        return response.status_code

    def get_budgets(self, timeout: float = 5) -> Optional[Dict[str, Any]]:
        """
        GET {base_url}/budgets: this project's budgets that block or downgrade calls.

        Sends only the project and environment names. Once, without retries.

        Returns:
            {"budgets": [...]}, or None if the request failed
        """
        try:
            response = self._events_session.get(
                f"{self.base_url}/budgets",
                params={
                    "project_id": self.settings.project_id,
                    "environment": self.settings.environment,
                },
                headers=self._get_headers(),
                timeout=timeout,
            )
            if not response.ok:
                self.logger.debug(f"Budget state request answered {response.status_code}")
                return None
            return response.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            self.logger.debug(f"Failed to read budget state: {e}")
            return None

    def get_metrics(self, timeframe: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Fetch metrics from the API.

        Args:
            timeframe: Time period filter

        Returns:
            Metrics dictionary or None if failed
        """
        try:
            url = f"{self.base_url}/metrics"
            params = {
                "project_id": self.settings.project_id,
            }

            if timeframe:
                params["timeframe"] = timeframe

            response = self.session.get(url, params=params, headers=self._get_headers(), timeout=10)

            response.raise_for_status()
            return response.json()

        except requests.exceptions.RequestException as e:
            self.logger.error(f"Failed to fetch metrics: {e}")
            return None

    def create_project(self, name: str, metadata: Optional[Dict] = None) -> Optional[str]:
        """
        Create a new project.

        Args:
            name: Project name
            metadata: Additional project metadata

        Returns:
            Project ID or None if failed
        """
        try:
            url = f"{self.base_url}/projects"
            payload = {"name": name, "metadata": metadata or {}}

            response = self.session.post(url, json=payload, headers=self._get_headers(), timeout=10)

            response.raise_for_status()
            data = response.json()

            return data.get("project_id")

        except requests.exceptions.RequestException as e:
            self.logger.error(f"Failed to create project: {e}")
            return None

    def health_check(self) -> bool:
        """
        Check API health.

        Returns:
            True if API is healthy, False otherwise
        """
        try:
            url = f"{self.base_url}/health"
            response = self.session.get(url, timeout=5)
            return response.status_code == 200
        except:
            return False
