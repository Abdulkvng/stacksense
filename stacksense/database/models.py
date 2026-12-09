"""
Database models for StackSense
"""

from datetime import datetime
from typing import Dict, Any
from sqlalchemy import (
    Column,
    Date,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    Text,
    JSON,
    Index,
    ForeignKey,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from stacksense.database.base import Base


class Event(Base):
    """
    Event model for storing API call events.
    """

    __tablename__ = "events"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    project_id = Column(String(255), nullable=False, index=True)
    environment = Column(String(50), nullable=False, index=True)
    # Dashboard user whose ingest key sent the event; None for events written locally by the SDK.
    owner_id = Column(Integer, nullable=True, index=True)

    # Event details
    event_type = Column(String(50), default="api_call", nullable=False)
    provider = Column(String(50), nullable=False, index=True)
    model = Column(String(255), nullable=True, index=True)

    # Metrics
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    cost = Column(Float, default=0.0)
    latency = Column(Float, default=0.0)  # milliseconds

    # Status
    success = Column(Boolean, default=True, index=True)
    error = Column(Text, nullable=True)

    # Additional data
    metadata_ = Column("metadata", JSON, nullable=True)
    method = Column(String(255), nullable=True)

    # Indexes for common queries
    __table_args__ = (
        Index("idx_provider_timestamp", "provider", "timestamp"),
        Index("idx_project_env_timestamp", "project_id", "environment", "timestamp"),
        Index("idx_model_timestamp", "model", "timestamp"),
    )

    def to_dict(self) -> Dict[str, Any]:
        """Convert event to dictionary."""
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "project_id": self.project_id,
            "environment": self.environment,
            "event_type": self.event_type,
            "provider": self.provider,
            "model": self.model,
            "tokens": {
                "input": self.input_tokens,
                "output": self.output_tokens,
            },
            "total_tokens": self.total_tokens,
            "cost": self.cost,
            "latency": self.latency,
            "success": self.success,
            "error": self.error,
            "metadata": self.metadata_ or {},
            "method": self.method,
        }


class Metric(Base):
    """
    Aggregated metrics model for storing pre-computed metrics.
    """

    __tablename__ = "metrics"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    project_id = Column(String(255), nullable=False, index=True)
    environment = Column(String(50), nullable=False, index=True)

    # Time period
    period_start = Column(DateTime, nullable=False)
    period_end = Column(DateTime, nullable=False)
    period_type = Column(String(20), nullable=False)  # 'hour', 'day', 'week', 'month'

    # Aggregated metrics
    provider = Column(String(50), nullable=True, index=True)
    model = Column(String(255), nullable=True, index=True)

    total_calls = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    total_cost = Column(Float, default=0.0)
    avg_latency = Column(Float, default=0.0)
    error_count = Column(Integer, default=0)

    # Additional aggregated data
    metrics_data = Column(JSON, nullable=True)

    # Unique constraint to prevent duplicate metrics
    __table_args__ = (
        Index(
            "idx_unique_metric",
            "project_id",
            "environment",
            "provider",
            "model",
            "period_start",
            "period_end",
            unique=True,
        ),
    )

    def to_dict(self) -> Dict[str, Any]:
        """Convert metric to dictionary."""
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "project_id": self.project_id,
            "environment": self.environment,
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "period_type": self.period_type,
            "provider": self.provider,
            "model": self.model,
            "total_calls": self.total_calls,
            "total_tokens": self.total_tokens,
            "total_cost": self.total_cost,
            "avg_latency": self.avg_latency,
            "error_count": self.error_count,
            "metrics_data": self.metrics_data or {},
        }


class User(Base):
    """User account created via Google OAuth."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    google_sub = Column(String(255), nullable=False, unique=True, index=True)
    email = Column(String(320), nullable=False, unique=True, index=True)
    name = Column(String(255), nullable=False)
    avatar_url = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_login_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    api_keys = relationship(
        "UserAPIKey",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    def to_dict(self) -> Dict[str, Any]:
        """Convert user model to API-safe dictionary."""
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "avatar_url": self.avatar_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
        }


class UserAPIKey(Base):
    """Encrypted API credentials owned by a user."""

    __tablename__ = "user_api_keys"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider = Column(String(80), nullable=False, index=True)
    label = Column(String(120), nullable=False)
    encrypted_key = Column(Text, nullable=False)
    key_hint = Column(String(24), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        nullable=False,
        onupdate=datetime.utcnow,
    )

    user = relationship("User", back_populates="api_keys")

    __table_args__ = (
        UniqueConstraint("user_id", "provider", "label", name="uq_user_provider_label"),
        Index("idx_user_provider_active", "user_id", "provider", "is_active"),
    )

    def to_dict(self) -> Dict[str, Any]:
        """Convert API key model to API-safe dictionary."""
        return {
            "id": self.id,
            "provider": self.provider,
            "label": self.label,
            "key_hint": self.key_hint,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class IngestKey(Base):
    """StackSense key an SDK sends events with. Only the SHA-256 of the key is stored."""

    __tablename__ = "ingest_keys"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = Column(String(120), nullable=False)
    prefix = Column(String(16), nullable=False)
    key_hash = Column(String(64), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)

    def to_dict(self) -> Dict[str, Any]:
        """Convert key to dictionary; never includes the key itself."""
        return {
            "id": self.id,
            "name": self.name,
            "prefix": self.prefix,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None,
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
        }


class SpendBudget(Base):
    """Monthly spend limit for a project/environment, owned by a dashboard user."""

    __tablename__ = "spend_budgets"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = Column(String(120), nullable=False)
    project_id = Column(String(255), nullable=True)  # None covers every project
    environment = Column(String(50), nullable=True)  # None covers every environment
    monthly_limit = Column(Float, nullable=False)
    alert_threshold_pct = Column(Integer, default=80, nullable=False)
    # What the SDK does once the limit is passed: alert (nothing), block or downgrade.
    # Nullable because the column is added to existing tables; None means alert.
    action = Column(String(16), default="alert", nullable=True)
    downgrade_model = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        """Convert budget to dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "project_id": self.project_id,
            "environment": self.environment,
            "monthly_limit": self.monthly_limit,
            "alert_threshold_pct": self.alert_threshold_pct,
            "action": self.action or "alert",
            "downgrade_model": self.downgrade_model,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ProviderConnection(Base):
    """
    A read credential for a provider's billing data, such as an OpenAI or Anthropic
    Admin API key. StackSense only calls the provider's cost reports with it.
    """

    __tablename__ = "provider_connections"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider = Column(String(50), nullable=False)
    label = Column(String(120), nullable=False)
    encrypted_key = Column(Text, nullable=False)
    key_hint = Column(String(24), nullable=False)
    last_synced_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        """Convert connection to dictionary; never includes the key itself."""
        return {
            "id": self.id,
            "provider": self.provider,
            "label": self.label,
            "key_hint": self.key_hint,
            "last_synced_at": self.last_synced_at.isoformat() if self.last_synced_at else None,
            "last_error": self.last_error,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class SlackWebhook(Base):
    """Slack incoming webhook that a user's budget alerts are posted to. The URL is stored encrypted."""

    __tablename__ = "slack_webhooks"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    encrypted_url = Column(Text, nullable=False)
    url_hint = Column(String(24), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        """Convert webhook to dictionary; never includes the URL itself."""
        return {
            "configured": True,
            "url_hint": self.url_hint,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class BilledCost(Base):
    """One day of billed cost for one model, as the provider's own cost report states it."""

    __tablename__ = "billed_costs"

    id = Column(Integer, primary_key=True, index=True)
    connection_id = Column(
        Integer,
        ForeignKey("provider_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(Integer, nullable=False, index=True)
    provider = Column(String(50), nullable=False)
    day = Column(Date, nullable=False)
    model = Column(String(255), nullable=False)  # "" when the provider names none
    amount = Column(Float, nullable=False)  # USD

    __table_args__ = (Index("idx_billed_user_day", "user_id", "day"),)


class CustomerRevenue(Base):
    """Monthly revenue a user entered for one tag value, so cost can be shown as margin."""

    __tablename__ = "customer_revenue"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tag_key = Column(String(120), nullable=False)
    tag_value = Column(String(255), nullable=False)
    monthly_revenue = Column(Float, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "tag_key", "tag_value", name="uq_revenue_user_tag"),
    )



class BudgetAlert(Base):
    """A Slack alert already sent for a budget. One row per budget, month and level, so nothing repeats."""

    __tablename__ = "budget_alerts"

    id = Column(Integer, primary_key=True, index=True)
    budget_id = Column(
        Integer, ForeignKey("spend_budgets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    month = Column(String(7), nullable=False)  # YYYY-MM, UTC
    level = Column(String(16), nullable=False)  # warning or over
    sent_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("budget_id", "month", "level", name="uq_budget_alert_month_level"),
    )
