"""
Dashboard API for billed spend: connect a provider's admin key, sync its cost
report, and compare what the provider billed with what the SDK tracked.
"""

import hmac
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta

from flask import Flask, jsonify, request
from sqlalchemy import Date, func

from stacksense.billing.connectors import PROVIDERS
from stacksense.billing.sync import sync_connection
from stacksense.dashboard.security import EncryptionError, encrypt_secret, mask_secret
from stacksense.database.models import BilledCost, Event, ProviderConnection

MAX_DAYS = 90
PROVIDER_LABELS = {"openai": "OpenAI", "anthropic": "Anthropic", "openrouter": "OpenRouter"}
# "gpt-4o-2024-08-06" and "claude-sonnet-4-20250514" are billed under dated names
# while the SDK often records "gpt-4o"; matching ignores a trailing date.
_DATE_SUFFIX = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8})$")


def model_key(model: str) -> str:
    """Name used to line up a billed model with a tracked one."""
    return _DATE_SUFFIX.sub("", (model or "").strip().lower())


def register_billing_routes(
    app: Flask, db_manager, login_required, current_user, apply_owner_scope
):
    """
    Add billed-spend endpoints.

    Args:
        app: Dashboard Flask app
        db_manager: DatabaseManager for connections, billed costs and events
        login_required: Decorator that rejects signed-out requests
        current_user: Callable(session_db) -> signed-in User or None
        apply_owner_scope: Callable(query) -> Event query limited to the signed-in owner
    """

    def _owned(session_db, user, connection_id):
        if not user:
            return None
        return (
            session_db.query(ProviderConnection)
            .filter(ProviderConnection.id == connection_id, ProviderConnection.user_id == user.id)
            .one_or_none()
        )

    @app.route("/api/connections")
    @login_required
    def list_connections():
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            if not user:
                return jsonify({"error": "Session expired"}), 401
            rows = (
                session_db.query(ProviderConnection)
                .filter(ProviderConnection.user_id == user.id)
                .order_by(ProviderConnection.created_at)
                .all()
            )
            return jsonify([row.to_dict() for row in rows])

    @app.route("/api/connections", methods=["POST"])
    @login_required
    def create_connection():
        payload = request.get_json(silent=True) or {}
        provider = str(payload.get("provider") or "").strip().lower()
        secret = str(payload.get("api_key") or "").strip()
        label = str(payload.get("label") or "").strip()[:120] or PROVIDER_LABELS.get(
            provider, provider
        )
        if provider not in PROVIDERS:
            return jsonify({"error": "Choose OpenAI, Anthropic or OpenRouter."}), 400
        if not secret:
            return jsonify({"error": "Paste the admin or management key."}), 400
        try:
            encrypted = encrypt_secret(secret)
        except EncryptionError as exc:
            return jsonify({"error": str(exc)}), 500

        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            if not user:
                return jsonify({"error": "Session expired"}), 401
            connection = ProviderConnection(
                user_id=user.id,
                provider=provider,
                label=label,
                encrypted_key=encrypted,
                key_hint=mask_secret(secret),
            )
            session_db.add(connection)
            session_db.flush()
            # The first sync doubles as the key check, so a wrong key is never saved.
            if sync_connection(session_db, connection) is None:
                error = connection.last_error
                session_db.delete(connection)
                return jsonify({"error": error}), 400
            return jsonify(connection.to_dict()), 201

    @app.route("/api/connections/<int:connection_id>", methods=["DELETE"])
    @login_required
    def delete_connection(connection_id: int):
        with db_manager.get_session() as session_db:
            connection = _owned(session_db, current_user(session_db), connection_id)
            if not connection:
                return jsonify({"error": "Connection not found"}), 404
            session_db.query(BilledCost).filter(BilledCost.connection_id == connection.id).delete(
                synchronize_session=False
            )
            session_db.delete(connection)
            return jsonify({"deleted": connection_id})

    @app.route("/api/connections/<int:connection_id>/sync", methods=["POST"])
    @login_required
    def sync_one(connection_id: int):
        with db_manager.get_session() as session_db:
            connection = _owned(session_db, current_user(session_db), connection_id)
            if not connection:
                return jsonify({"error": "Connection not found"}), 404
            sync_connection(session_db, connection)
            return jsonify(connection.to_dict())

    @app.route("/api/cron/billing-sync")
    def cron_sync_all():
        # Vercel Cron sends "Authorization: Bearer $CRON_SECRET" when CRON_SECRET is set.
        secret = os.getenv("CRON_SECRET")
        supplied = request.headers.get("Authorization", "")
        if not secret or not hmac.compare_digest(supplied, f"Bearer {secret}"):
            return jsonify({"error": "Unauthorized"}), 401
        synced = failed = 0
        with db_manager.get_session() as session_db:
            for connection in session_db.query(ProviderConnection).all():
                if sync_connection(session_db, connection) is None:
                    failed += 1
                else:
                    synced += 1
                session_db.commit()  # keep each connection's result if a later one is slow
        return jsonify({"synced": synced, "failed": failed})

    @app.route("/api/billing/reconcile")
    @login_required
    def reconcile():
        """Billed vs tracked spend per provider, day and model over full past days."""
        try:
            days = max(1, min(int(request.args.get("days", 30)), MAX_DAYS))
        except ValueError:
            days = 30
        end = datetime.utcnow().date()
        start = end - timedelta(days=days)

        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            if not user:
                return jsonify({"error": "Session expired"}), 401
            connections = (
                session_db.query(ProviderConnection)
                .filter(ProviderConnection.user_id == user.id)
                .all()
            )
            providers = sorted({c.provider for c in connections})
            connection_dicts = [c.to_dict() for c in connections]
            billed_rows = (
                session_db.query(
                    BilledCost.provider,
                    BilledCost.day,
                    BilledCost.model,
                    func.sum(BilledCost.amount),
                )
                .filter(
                    BilledCost.user_id == user.id,
                    BilledCost.day >= start,
                    BilledCost.day < end,
                )
                .group_by(BilledCost.provider, BilledCost.day, BilledCost.model)
                .all()
            )
            day = func.date(Event.timestamp, type_=Date)
            tracked_rows = (
                apply_owner_scope(
                    session_db.query(Event.provider, day, Event.model, func.sum(Event.cost))
                )
                .filter(
                    Event.provider.in_(providers or [""]),
                    Event.timestamp >= datetime.combine(start, datetime.min.time()),
                    Event.timestamp < datetime.combine(end, datetime.min.time()),
                )
                .group_by(Event.provider, day, Event.model)
                .all()
            )

        totals = {p: {"provider": p, "billed": 0.0, "tracked": 0.0} for p in providers}
        daily = defaultdict(lambda: {"billed": 0.0, "tracked": 0.0})
        models = defaultdict(lambda: {"billed": 0.0, "tracked": 0.0, "names": set()})
        for source, rows in (("billed", billed_rows), ("tracked", tracked_rows)):
            for provider, row_day, model, amount in rows:
                amount = float(amount or 0)
                totals.setdefault(provider, {"provider": provider, "billed": 0.0, "tracked": 0.0})
                totals[provider][source] += amount
                daily[str(row_day)][source] += amount
                entry = models[(provider, model_key(model))]
                entry[source] += amount
                if model:
                    entry["names"].add(model)

        for entry in totals.values():
            entry["untracked"] = max(entry["billed"] - entry["tracked"], 0.0)
        return jsonify(
            {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "connections": connection_dicts,
                "providers": list(totals.values()),
                "daily": [
                    {
                        "day": (start + timedelta(days=i)).isoformat(),
                        **daily[str(start + timedelta(days=i))],
                    }
                    for i in range(days)
                ],
                "models": sorted(
                    (
                        {
                            "provider": provider,
                            "model": min(entry["names"], key=len) if entry["names"] else "",
                            "billed": entry["billed"],
                            "tracked": entry["tracked"],
                        }
                        for (provider, _), entry in models.items()
                    ),
                    key=lambda row: -max(row["billed"], row["tracked"]),
                ),
            }
        )
