"""
Copy a connection's recent billed cost into the database.
"""

from datetime import date, datetime, timedelta
from typing import Optional

from stacksense.billing.connectors import BillingError, fetch_daily_costs
from stacksense.dashboard.security import decrypt_secret
from stacksense.database.models import BilledCost, ProviderConnection

# Anthropic allows at most 31 days per request, and providers revise recent days,
# so every sync replaces the last 31 days.
SYNC_DAYS = 31
# Anthropic's analytics API has no data before this date.
EARLIEST_DAY = date(2026, 1, 1)


def sync_connection(
    session_db, connection: ProviderConnection, now: Optional[datetime] = None
) -> Optional[int]:
    """
    Replace the connection's last SYNC_DAYS full days of billed cost with fresh numbers.

    Returns the number of rows stored, or None when the provider call failed. The
    failure is recorded in connection.last_error and earlier synced days stay in place.
    Today is left out: providers report it hours late, so it would always look short.
    """
    now = now or datetime.utcnow()
    end = now.date()
    start = max(end - timedelta(days=SYNC_DAYS), EARLIEST_DAY)
    try:
        costs = fetch_daily_costs(
            connection.provider, decrypt_secret(connection.encrypted_key), start, end
        )
    except BillingError as exc:
        connection.last_error = str(exc)
        return None

    session_db.query(BilledCost).filter(
        BilledCost.connection_id == connection.id,
        BilledCost.day >= start,
        BilledCost.day < end,
    ).delete(synchronize_session=False)
    rows = [
        BilledCost(
            connection_id=connection.id,
            user_id=connection.user_id,
            provider=connection.provider,
            day=day,
            model=model[:255],
            amount=amount,
        )
        for (day, model), amount in costs.items()
        if amount
    ]
    session_db.add_all(rows)
    connection.last_synced_at = now
    connection.last_error = None
    return len(rows)
