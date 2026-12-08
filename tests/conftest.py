"""
Pytest configuration and fixtures
"""

import pytest
import os
import tempfile
from pathlib import Path

# Tests price calls from the bundled catalog only: no network refresh, no user cache.
os.environ["STACKSENSE_AUTO_PRICES"] = "false"
os.environ["STACKSENSE_CACHE_DIR"] = tempfile.mkdtemp(prefix="stacksense-test-cache-")

from stacksense.config.settings import Settings
from stacksense.database.connection import DatabaseManager, reset_db_manager
from stacksense.monitoring.tracker import MetricsTracker
from stacksense.analytics.analyzer import Analytics
from stacksense.core.client import StackSense
from stacksense.api.sender import close_all


@pytest.fixture(autouse=True)
def _no_hosted_api(monkeypatch):
    """Tests pass api_key="test_key"; point the background sender at a closed local port."""
    monkeypatch.setenv("STACKSENSE_API_URL", "http://127.0.0.1:9/v1")
    monkeypatch.delenv("STACKSENSE_HOSTED", raising=False)
    yield
    close_all()


@pytest.fixture
def temp_db():
    """Create a temporary SQLite database for testing."""
    db_file = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
    db_path = db_file.name
    db_file.close()
    
    db_manager = DatabaseManager(
        database_url=f"sqlite:///{db_path}",
        echo=False
    )
    db_manager.create_tables()
    
    yield db_manager
    
    # Cleanup
    reset_db_manager()
    if os.path.exists(db_path):
        os.unlink(db_path)


@pytest.fixture
def settings():
    """Create test settings."""
    return Settings(
        api_key="test_key",
        project_id="test_project",
        environment="test",
        enable_database=True,
        debug=False
    )


@pytest.fixture
def tracker(settings, temp_db):
    """Create a MetricsTracker instance."""
    return MetricsTracker(settings=settings, db_manager=temp_db)


@pytest.fixture
def analytics(tracker, temp_db):
    """Create an Analytics instance."""
    return Analytics(tracker=tracker, db_manager=temp_db)


@pytest.fixture
def stacksense_client(settings, temp_db):
    """Create a StackSense client instance."""
    client = StackSense(
        api_key=settings.api_key,
        project_id=settings.project_id,
        environment=settings.environment,
        debug=settings.debug
    )
    # Override db_manager with test database
    client.db_manager = temp_db
    client.tracker.db_manager = temp_db
    client.analytics.db_manager = temp_db
    return client

