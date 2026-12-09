"""
StackSense ingest keys and the /v1 endpoint the SDK sends events to.
"""

import hashlib
import secrets
from datetime import datetime, timezone

from flask import Flask, jsonify, request, send_file

from stacksense.dashboard.controls import check_budget_alerts, month_to_date
from stacksense.database.models import Event, IngestKey, SpendBudget, User
from stacksense.pricing import BUNDLED_PATH

KEY_PREFIX = "ss_live_"
SHOWN_PREFIX_LENGTH = 12
MAX_ACTIVE_KEYS = 25
MAX_BATCH_EVENTS = 1000
MAX_BODY_BYTES = 1_000_000


def generate_ingest_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_ingest_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _request_key():
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("X-StackSense-Key", "").strip()


def _text(value, limit, default=None):
    if value is None or value == "":
        return default
    return str(value)[:limit]


def _number(value, cast):
    if value is None:
        return cast(0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("expected a number")
    return cast(value)


def _timestamp(value):
    if not value:
        return datetime.utcnow()
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    # Events are stored as naive UTC, like the SDK writes them locally.
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def event_from_payload(item, project_id, environment, owner_id) -> Event:
    """
    Build an Event from one entry the SDK sends (see MetricsTracker.track_call/track_event).

    Raises ValueError when the entry is malformed.
    """
    if not isinstance(item, dict):
        raise ValueError("event must be an object")
    provider = _text(item.get("provider"), 50)
    if not provider:
        raise ValueError("provider is required")
    tokens = item.get("tokens") or {}
    metadata = item.get("metadata") or {}
    if not isinstance(tokens, dict) or not isinstance(metadata, dict):
        raise ValueError("tokens and metadata must be objects")

    input_tokens = _number(tokens.get("input"), int)
    output_tokens = _number(tokens.get("output"), int)
    return Event(
        timestamp=_timestamp(item.get("timestamp")),
        owner_id=owner_id,
        project_id=_text(item.get("project_id"), 255, project_id),
        environment=_text(item.get("environment"), 50, environment),
        event_type=_text(item.get("type"), 50, "api_call"),
        provider=provider,
        model=_text(item.get("model"), 255),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=_number(item.get("total_tokens"), int) or input_tokens + output_tokens,
        cost=_number(item.get("cost"), float),
        latency=_number(item.get("latency"), float),
        success=item.get("success") is not False,
        error=_text(item.get("error"), 10_000),
        metadata_=metadata,
        method=_text(metadata.get("method"), 255),
    )


def _key_record(session_db, key):
    """The active ingest key record for a key, or None."""
    return (
        session_db.query(IngestKey)
        .join(User, User.id == IngestKey.user_id)
        .filter(
            IngestKey.key_hash == hash_ingest_key(key),
            IngestKey.revoked_at.is_(None),
            User.is_active.is_(True),
        )
        .one_or_none()
    )


def register_ingest_routes(app: Flask, db_manager, login_required, current_user, owner_scope_for):
    """
    Add ingest key management for signed-in users and the key-authenticated /v1 API.

    Args:
        app: Dashboard Flask app
        db_manager: DatabaseManager for keys and events
        login_required: Decorator that rejects signed-out requests
        current_user: Callable(session_db) -> signed-in User or None
        owner_scope_for: Callable(user_id) -> callable(query) limiting an Event query
            to what that user's budgets count
    """

    @app.route("/api/ingest-keys", methods=["GET"])
    @login_required
    def list_ingest_keys():
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            keys = (
                session_db.query(IngestKey)
                .filter(IngestKey.user_id == user.id, IngestKey.revoked_at.is_(None))
                .order_by(IngestKey.created_at.desc())
                .all()
            )
            return jsonify([key.to_dict() for key in keys])

    @app.route("/api/ingest-keys", methods=["POST"])
    @login_required
    def create_ingest_key():
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name") or "").strip()[:120] or "Default"
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            active = (
                session_db.query(IngestKey)
                .filter(IngestKey.user_id == user.id, IngestKey.revoked_at.is_(None))
                .count()
            )
            if active >= MAX_ACTIVE_KEYS:
                return (
                    jsonify({"error": f"Revoke a key first; the limit is {MAX_ACTIVE_KEYS}"}),
                    400,
                )
            key = generate_ingest_key()
            record = IngestKey(
                user_id=user.id,
                name=name,
                prefix=key[:SHOWN_PREFIX_LENGTH],
                key_hash=hash_ingest_key(key),
            )
            session_db.add(record)
            session_db.flush()
            # The only response that ever contains the full key.
            return jsonify({**record.to_dict(), "key": key}), 201

    @app.route("/api/ingest-keys/<int:key_id>", methods=["DELETE"])
    @login_required
    def revoke_ingest_key(key_id: int):
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            record = (
                session_db.query(IngestKey)
                .filter(
                    IngestKey.id == key_id,
                    IngestKey.user_id == user.id,
                    IngestKey.revoked_at.is_(None),
                )
                .one_or_none()
            )
            if not record:
                return jsonify({"error": "Key not found"}), 404
            record.revoked_at = datetime.utcnow()
            return jsonify({"success": True})

    @app.route("/v1/health")
    def ingest_health():
        return jsonify({"ok": True})

    @app.route("/v1/prices")
    def price_catalog():
        """The model price catalog this server shipped with; SDKs refresh from it daily."""
        response = send_file(BUNDLED_PATH, mimetype="application/json", max_age=3600)
        response.headers["Access-Control-Allow-Origin"] = "*"
        return response

    @app.route("/v1/events", methods=["POST"])
    def ingest_events():
        key = _request_key()
        if not key:
            return jsonify({"error": "Missing API key"}), 401
        if request.content_length is None or request.content_length > MAX_BODY_BYTES:
            return jsonify({"error": f"Body must be under {MAX_BODY_BYTES} bytes"}), 413

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            return jsonify({"error": 'Body must be {"events": [...]}'}), 400
        items = payload["events"]
        if len(items) > MAX_BATCH_EVENTS:
            return jsonify({"error": f"At most {MAX_BATCH_EVENTS} events per request"}), 413

        with db_manager.get_session() as session_db:
            record = _key_record(session_db, key)
            if not record:
                return jsonify({"error": "Invalid or revoked API key"}), 401

            project_id = _text(payload.get("project_id"), 255, "default")
            environment = _text(payload.get("environment"), 50, "production")
            events = []
            for index, item in enumerate(items):
                try:
                    events.append(event_from_payload(item, project_id, environment, record.user_id))
                except (TypeError, ValueError) as exc:
                    return jsonify({"error": f"events[{index}]: {exc}"}), 400

            session_db.add_all(events)
            record.last_used_at = datetime.utcnow()
            user_id = record.user_id
        check_budget_alerts(
            db_manager, user_id, owner_scope_for(user_id), request.url_root + "dashboard/budgets"
        )
        return jsonify({"accepted": len(events)})

    @app.route("/v1/budgets")
    def budget_state():
        """
        Budgets that tell the SDK to block or downgrade, and whether each is over its limit.

        The SDK sends only its project and environment, and gets back the budgets that
        cover them.
        """
        key = _request_key()
        if not key:
            return jsonify({"error": "Missing API key"}), 401
        project_id = _text(request.args.get("project_id"), 255, "default")
        environment = _text(request.args.get("environment"), 50, "production")
        now = datetime.utcnow()
        with db_manager.get_session() as session_db:
            record = _key_record(session_db, key)
            if not record:
                return jsonify({"error": "Invalid or revoked API key"}), 401
            budgets = (
                session_db.query(SpendBudget)
                .filter(
                    SpendBudget.user_id == record.user_id,
                    SpendBudget.action.in_(("block", "downgrade")),
                    SpendBudget.project_id.is_(None) | (SpendBudget.project_id == project_id),
                    SpendBudget.environment.is_(None) | (SpendBudget.environment == environment),
                )
                .order_by(SpendBudget.id)
                .all()
            )
            scope = owner_scope_for(record.user_id)
            state = []
            for budget in budgets:
                spent = month_to_date(session_db, budget, scope, now)
                state.append(
                    {
                        "id": budget.id,
                        "name": budget.name,
                        "action": budget.action,
                        "downgrade_model": budget.downgrade_model,
                        "monthly_limit": budget.monthly_limit,
                        "month_to_date": round(spent, 4),
                        "over": spent >= budget.monthly_limit,
                    }
                )
        return jsonify({"budgets": state})
