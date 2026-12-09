"""
Database connection and session management
"""

import os
from typing import Optional
from contextlib import contextmanager
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker, Session, scoped_session
from sqlalchemy.pool import NullPool, StaticPool

from stacksense.database.base import Base
from stacksense.logger.logger import get_logger
from stacksense.plugins import load_enterprise

DATABASE_URL_ENV_VARS = (
    "STACKSENSE_DATABASE_URL",
    "STACKSENSE_DB_URL",
    "DATABASE_URL",
    "POSTGRES_URL",
    "POSTGRES_URL_NON_POOLING",
)

# Columns added after the first release. create_all never alters an existing table,
# so these are added on startup: (table, column, SQL type, indexed).
ADDED_COLUMNS = (
    ("events", "owner_id", "INTEGER", True),
    ("spend_budgets", "action", "VARCHAR(16)", False),
    ("spend_budgets", "downgrade_model", "VARCHAR(255)", False),
)


def database_configured(database_url: Optional[str] = None) -> bool:
    """Return whether a database was chosen explicitly rather than the ./stacksense.db default."""
    names = DATABASE_URL_ENV_VARS + ("STACKSENSE_DB_PATH",)
    return bool(database_url or any(os.getenv(name) for name in names))


def _resolve_database_url(database_url: Optional[str] = None) -> str:
    """Resolve database URL from explicit config or common deployment env vars."""
    if database_url:
        return _normalize_database_url(database_url)

    for env_name in DATABASE_URL_ENV_VARS:
        value = os.getenv(env_name)
        if value:
            return _normalize_database_url(value)

    default_db_path = "/tmp/stacksense.db" if os.getenv("VERCEL") else None
    db_path = os.getenv(
        "STACKSENSE_DB_PATH",
        default_db_path or os.path.join(os.getcwd(), "stacksense.db"),
    )
    return f"sqlite:///{db_path}"


def _normalize_database_url(database_url: str) -> str:
    """Normalize Postgres URLs to the psycopg2 driver we install.

    Neon/Heroku hand out ``postgres://`` URLs, and SQLAlchemy 2.1 maps a bare
    ``postgresql://`` to psycopg 3, which the ``postgresql`` extra doesn't ship.
    """
    for prefix in ("postgres://", "postgresql://"):
        if database_url.startswith(prefix):
            return "postgresql+psycopg2://" + database_url.removeprefix(prefix)
    return database_url


class DatabaseManager:
    """
    Manages database connections and sessions.
    """

    def __init__(
        self,
        database_url: Optional[str] = None,
        echo: bool = False,
        enable_pooling: bool = True,
    ):
        """
        Initialize database manager.

        Args:
            database_url: Database connection URL
                          - SQLite: sqlite:///path/to/db.sqlite
                          - PostgreSQL: postgresql://user:pass@host:port/dbname
            echo: Enable SQL query logging
            enable_pooling: Enable connection pooling (disabled for SQLite)
        """
        self.logger = get_logger(__name__)

        database_url = _resolve_database_url(database_url)
        if database_url.startswith("sqlite"):
            enable_pooling = False  # SQLite doesn't need pooling

        self.database_url = database_url
        self.echo = echo

        # Create engine
        engine_kwargs = {
            "echo": echo,
        }

        # SQLite-specific configuration
        if database_url.startswith("sqlite"):
            sqlite_pool = (
                StaticPool if database_url in {"sqlite://", "sqlite:///:memory:"} else NullPool
            )
            engine_kwargs.update(
                {
                    "connect_args": {"check_same_thread": False},
                    "poolclass": sqlite_pool,
                }
            )
        else:
            # PostgreSQL/other databases
            if enable_pooling:
                engine_kwargs.update(
                    {
                        "pool_size": 10,
                        "max_overflow": 20,
                        "pool_pre_ping": True,  # Verify connections before using
                    }
                )

        self.engine = create_engine(database_url, **engine_kwargs)

        # Create session factory
        self.SessionLocal = scoped_session(
            sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        )

        self.logger.info(
            f"Database initialized: {database_url.split('@')[-1] if '@' in database_url else database_url}"
        )

    def create_tables(self) -> None:
        """Create all database tables."""
        load_enterprise()
        Base.metadata.create_all(bind=self.engine)
        self.add_missing_columns()
        self.logger.info("Database tables created")

    def add_missing_columns(self) -> None:
        """Bring tables created by an older release up to date. Safe to run on every start."""
        inspector = inspect(self.engine)
        tables = set(inspector.get_table_names())
        for table, column, sql_type, indexed in ADDED_COLUMNS:
            if table not in tables:
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            # PostgreSQL's IF NOT EXISTS covers two workers migrating at once; SQLite lacks it.
            if_missing = "IF NOT EXISTS " if self.engine.dialect.name == "postgresql" else ""
            with self.engine.begin() as conn:
                if column not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {if_missing}{column} {sql_type}")
                    )
                    self.logger.info(f"Added column {table}.{column}")
                if indexed:
                    # Same name create_all gives an index=True column.
                    conn.execute(
                        text(
                            f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})"
                        )
                    )

    def drop_tables(self) -> None:
        """Drop all database tables."""
        load_enterprise()
        Base.metadata.drop_all(bind=self.engine)
        self.logger.warning("Database tables dropped")

    @contextmanager
    def get_session(self) -> Session:
        """
        Get a database session context manager.

        Usage:
            with db_manager.get_session() as session:
                # Use session
        """
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_session_direct(self) -> Session:
        """
        Get a database session directly (caller must close).

        Returns:
            Database session
        """
        return self.SessionLocal()

    def health_check(self) -> bool:
        """
        Check database connection health.

        Returns:
            True if connection is healthy
        """
        try:
            from sqlalchemy import text

            with self.get_session() as session:
                session.execute(text("SELECT 1"))
            return True
        except Exception as e:
            self.logger.error(f"Database health check failed: {e}")
            return False


# Global database manager instance
_db_manager: Optional[DatabaseManager] = None


def get_db_manager(
    database_url: Optional[str] = None,
    echo: bool = False,
    create_tables: bool = True,
) -> DatabaseManager:
    """
    Get or create the global database manager instance.

    Args:
        database_url: Database connection URL
        echo: Enable SQL query logging
        create_tables: Automatically create tables if they don't exist

    Returns:
        DatabaseManager instance
    """
    global _db_manager

    if _db_manager is None:
        _db_manager = DatabaseManager(database_url=database_url, echo=echo)
        if create_tables:
            _db_manager.create_tables()

    return _db_manager


def reset_db_manager() -> None:
    """Reset the global database manager (useful for testing)."""
    global _db_manager
    _db_manager = None
