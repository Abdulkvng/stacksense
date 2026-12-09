"""
Flask server for StackSense dashboard.
"""

import os
import secrets
import json
from shlex import quote as shell_quote
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlencode

import requests
from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    stream_with_context,
    url_for,
)
from sqlalchemy import Integer, case, desc, false, func

from stacksense.analytics.anomaly import detect_anomalies
from stacksense.database import get_db_manager
from stacksense.database.models import Event, User, UserAPIKey
from stacksense.dashboard.security import EncryptionError, encrypt_secret, mask_secret
from stacksense.dashboard.attribution_api import register_attribution_routes
from stacksense.dashboard.billing_api import register_billing_routes
from stacksense.dashboard.controls import check_budget_alerts, register_alert_routes
from stacksense.dashboard.ingest import register_ingest_routes
from stacksense.dashboard.product_api import register_product_routes
from stacksense.dashboard.web import attach_web_frontend
from stacksense.monitoring.live import monitor
from stacksense.plugins import enterprise_available, load_enterprise_models

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
LOCAL_AUTH_SUB = "local-dashboard-user"
LOCAL_AUTH_EMAIL = "local@stacksense.dev"
LOCAL_AUTH_NAME = "Local Dashboard User"


def _env_bool(name: str, default: bool = False) -> bool:
    """Read a permissive boolean environment variable."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _google_oauth_env_ready() -> bool:
    """Return whether Google OAuth has enough environment config to start."""
    return bool(
        os.getenv("STACKSENSE_GOOGLE_CLIENT_ID") and os.getenv("STACKSENSE_GOOGLE_CLIENT_SECRET")
    )


def _is_loopback_host(host: str) -> bool:
    """Return whether the dashboard is bound only to a local interface."""
    return (host or "").strip().lower() in {"127.0.0.1", "localhost", "::1"}


def _resolve_local_auth(host: str, local_auth=None) -> bool:
    """Enable local sign-in by default only for loopback runs without OAuth."""
    if local_auth is not None:
        return bool(local_auth)
    if "STACKSENSE_LOCAL_AUTH" in os.environ:
        return _env_bool("STACKSENSE_LOCAL_AUTH")
    return _is_loopback_host(host) and not _google_oauth_env_ready()


def create_app(db_manager=None, debug=False, local_auth=None, hosted=None):
    """
    Create Flask application for StackSense dashboard.

    Args:
        db_manager: DatabaseManager instance
        debug: Enable debug mode
        local_auth: Enable /local/login (defaults to STACKSENSE_LOCAL_AUTH)
        hosted: Multi-user mode where each user only sees events sent with their
            own ingest keys (defaults to STACKSENSE_HOSTED)

    Returns:
        Flask application
    """
    app = Flask(
        __name__,
        static_folder=Path(__file__).parent / "static",
        template_folder=Path(__file__).parent / "templates",
    )
    app.config["DEBUG"] = debug
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = (
        os.getenv("STACKSENSE_SECURE_COOKIES", "false").lower() == "true"
    )
    app.secret_key = os.getenv("STACKSENSE_SESSION_SECRET", "stacksense-dashboard-dev-secret")

    if not db_manager:
        db_manager = get_db_manager()

    # Development/local auth creates explicit local users instead of disabling auth checks.
    DEV_MODE = _env_bool("STACKSENSE_DEV_MODE")
    LOCAL_AUTH = _env_bool("STACKSENSE_LOCAL_AUTH") if local_auth is None else bool(local_auth)
    HOSTED = _env_bool("STACKSENSE_HOSTED") if hosted is None else bool(hosted)

    def _ensure_dashboard_user(google_sub, email, name, avatar_url=None):
        with db_manager.get_session() as session_db:
            user = session_db.query(User).filter(User.google_sub == google_sub).one_or_none()
            created = user is None

            if user is None:
                user = User(
                    google_sub=google_sub,
                    email=email,
                    name=name,
                    avatar_url=avatar_url,
                    last_login_at=datetime.utcnow(),
                )
                session_db.add(user)
            else:
                user.email = email
                user.name = name
                user.avatar_url = avatar_url
                user.is_active = True
                user.last_login_at = datetime.utcnow()

            session_db.flush()
            return user.id, created

    if DEV_MODE:
        test_user_id, created = _ensure_dashboard_user(
            "dev-test-user",
            "test@stacksense.dev",
            "Test User",
        )
        if created:
            print(f"Created test user: test@stacksense.dev (ID: {test_user_id})")

    def _google_oauth_config():
        return {
            "client_id": os.getenv("STACKSENSE_GOOGLE_CLIENT_ID"),
            "client_secret": os.getenv("STACKSENSE_GOOGLE_CLIENT_SECRET"),
            "redirect_uri": os.getenv("STACKSENSE_GOOGLE_REDIRECT_URI")
            or url_for("google_callback", _external=True),
        }

    def _google_oauth_ready() -> bool:
        return _google_oauth_env_ready()

    def _current_user(session_db):
        user_id = session.get("user_id")
        if not user_id:
            return None
        try:
            return (
                session_db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
            )
        except Exception as e:
            app.logger.error(f"Error fetching current user: {e}")
            return None

    def _dashboard_scope():
        project_id = (
            request.args.get("project_id") or os.getenv("STACKSENSE_PROJECT_ID") or ""
        ).strip()
        environment = (
            request.args.get("environment")
            or os.getenv("STACKSENSE_ENVIRONMENT")
            or os.getenv("STACKSENSE_ENV")
            or ("production" if project_id else "")
        )
        environment = environment.strip() if environment else ""
        return project_id or None, environment or None

    def _apply_owner_scope(query):
        # Self-hosted dashboards show every event in the database. Hosted ones only
        # show the signed-in user's, and nothing at all without a signed-in user.
        if not HOSTED:
            return query
        user_id = session.get("user_id")
        if not user_id:
            return query.filter(false())
        return query.filter(Event.owner_id == user_id)

    def _apply_scope_values(query, project_id, environment):
        query = _apply_owner_scope(query)
        if project_id:
            query = query.filter(Event.project_id == project_id)
        if environment:
            query = query.filter(Event.environment == environment)
        return query

    def _apply_event_scope(query):
        project_id, environment = _dashboard_scope()
        return _apply_scope_values(query, project_id, environment)

    def _database_label():
        if HOSTED:
            return "hosted"
        database_url = getattr(db_manager, "database_url", "") or ""
        if database_url.startswith("sqlite:///"):
            return database_url.replace("sqlite:///", "", 1)
        if "@" in database_url:
            return database_url.split("@", 1)[1]
        return database_url or "default"

    def _database_cli_arg():
        database_url = getattr(db_manager, "database_url", "") or ""
        if database_url.startswith("sqlite:///"):
            return f"--db-path {shell_quote(database_url.replace('sqlite:///', '', 1))}"
        if database_url:
            return "--db-url <database-url>"
        return ""

    def _cli_commands(project_id, environment):
        scoped_project = project_id or "<project-id>"
        scoped_environment = environment or "production"
        db_arg = _database_cli_arg()
        db_suffix = f" {db_arg}" if db_arg else ""
        return [
            f"export STACKSENSE_PROJECT_ID={shell_quote(scoped_project)}",
            f"export STACKSENSE_ENVIRONMENT={shell_quote(scoped_environment)}",
            f"stacksense dashboard{db_suffix}",
            (
                "stacksense status --timeframe 24h "
                f"--project-id {shell_quote(scoped_project)} "
                f"--environment {shell_quote(scoped_environment)}{db_suffix}"
            ),
            (
                "stacksense anomalies --timeframe 24h "
                f"--project-id {shell_quote(scoped_project)} "
                f"--environment {shell_quote(scoped_environment)}{db_suffix}"
            ),
        ]

    def _window_stats(session_db, start, end, project_id, environment):
        stats = _apply_scope_values(
            session_db.query(
                func.count(Event.id).label("total_calls"),
                func.sum(Event.total_tokens).label("total_tokens"),
                func.sum(Event.cost).label("total_cost"),
                func.avg(Event.latency).label("avg_latency"),
                func.sum(func.cast(~Event.success, Integer)).label("error_count"),
                func.sum(case((Event.success.is_(False), Event.cost), else_=0.0)).label(
                    "failed_cost"
                ),
            ).filter(Event.timestamp >= start, Event.timestamp < end),
            project_id,
            environment,
        ).first()
        total_calls = stats.total_calls or 0
        total_cost = float(stats.total_cost or 0.0)
        error_count = stats.error_count or 0
        return {
            "total_calls": total_calls,
            "total_tokens": stats.total_tokens or 0,
            "total_cost": round(total_cost, 4),
            "avg_cost_per_call": round(total_cost / total_calls, 4) if total_calls > 0 else 0,
            "avg_latency": round(float(stats.avg_latency or 0.0), 2),
            "error_rate": round(error_count / total_calls * 100, 2) if total_calls > 0 else 0.0,
            "error_count": error_count,
            # Money spent on calls that failed and produced nothing usable.
            "failed_cost": round(float(stats.failed_cost or 0.0), 4),
        }

    def _build_summary_payload(session_db, timeframe, project_id, environment):
        delta = _parse_timeframe(timeframe)
        now = datetime.utcnow()
        all_time_count = (
            _apply_scope_values(
                session_db.query(func.count(Event.id)), project_id, environment
            ).scalar()
            or 0
        )

        return {
            **_window_stats(session_db, now - delta, now, project_id, environment),
            # The window of the same length just before, so the UI can show change.
            "previous": _window_stats(
                session_db, now - 2 * delta, now - delta, project_id, environment
            ),
            "matching_events": int(all_time_count),
            "project_id": project_id,
            "environment": environment,
            "timeframe": timeframe,
            "database": _database_label(),
        }

    def _build_anomaly_payload(session_db, timeframe, project_id, environment, limit=8):
        now = datetime.utcnow()
        cutoff = now - (_parse_timeframe(timeframe) * 2)
        # Only the columns detect_anomalies reads, not whole Event rows.
        events = (
            _apply_scope_values(
                session_db.query(
                    Event.id,
                    Event.timestamp,
                    Event.provider,
                    Event.model,
                    Event.total_tokens,
                    Event.cost,
                    Event.latency,
                    Event.success,
                ).filter(Event.timestamp >= cutoff),
                project_id,
                environment,
            )
            .order_by(Event.timestamp)
            .all()
        )
        return detect_anomalies(events, timeframe=timeframe, limit=limit, now=now)

    def _build_live_stats_payload(session_db, timeframe, project_id, environment):
        now = datetime.utcnow()
        one_minute_ago = now - timedelta(minutes=1)
        five_minutes_ago = now - timedelta(minutes=5)

        last_minute = _apply_scope_values(
            session_db.query(
                func.count(Event.id),
                func.sum(Event.cost),
                func.sum(Event.total_tokens),
            ).filter(Event.timestamp >= one_minute_ago),
            project_id,
            environment,
        ).one()
        five_minute_errors = (
            _apply_scope_values(
                session_db.query(func.count(Event.id)).filter(
                    Event.timestamp >= five_minutes_ago,
                    Event.success.is_(False),
                ),
                project_id,
                environment,
            ).scalar()
            or 0
        )
        last_event = (
            _apply_scope_values(session_db.query(Event), project_id, environment)
            .order_by(desc(Event.timestamp))
            .first()
        )
        monitor_metrics = monitor.get_metrics_dict()

        return {
            "timestamp": now.isoformat(),
            "summary": _build_summary_payload(session_db, timeframe, project_id, environment),
            "live": {
                "calls_last_minute": int(last_minute[0] or 0),
                "cost_last_minute": round(float(last_minute[1] or 0.0), 6),
                "tokens_last_minute": int(last_minute[2] or 0),
                "errors_last_five_minutes": int(five_minute_errors),
                "last_event": last_event.to_dict() if last_event else None,
            },
            "monitor": {
                "prometheus_available": monitor_metrics.get("prometheus_available", False),
                "alerts_count": monitor_metrics.get("alerts_count", 0),
                "health_checks": monitor_metrics.get("health_checks", {}),
                "request_counts": monitor_metrics.get("request_counts", {}),
            },
            "anomaly_detection": _build_anomaly_payload(
                session_db, timeframe, project_id, environment
            ),
        }

    def login_required(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            # Skip authentication in dev mode with auto-login
            if DEV_MODE and session.get("user_id"):
                return view_func(*args, **kwargs)

            user_id = session.get("user_id")
            if not user_id:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Authentication required"}), 401
                if LOCAL_AUTH:
                    return redirect(url_for("local_login"))
                return redirect(url_for("login"))

            with db_manager.get_session() as session_db:
                user = _current_user(session_db)
                if not user:
                    session.clear()
                    if request.path.startswith("/api/"):
                        return jsonify({"error": "Session expired"}), 401
                    if LOCAL_AUTH:
                        return redirect(url_for("local_login"))
                    return redirect(url_for("login"))

            return view_func(*args, **kwargs)

        return wrapped

    @app.route("/")
    def root():
        return render_template("landing_v3.html")

    @app.route("/dashboard")
    @app.route("/dashboard/<view>")
    @login_required
    def dashboard(view="overview"):
        """Render advanced dashboard."""
        allowed_views = {
            "overview",
            "insights",
            "requests",
            "routing",
            "optimizer",
            "security",
            "integrations",
            "settings",
        }
        initial_view = view if view in allowed_views else "overview"
        return render_template("dashboard_v2.html", initial_view=initial_view)

    @app.route("/login")
    def login():
        """Render Google sign-in page."""
        if session.get("user_id"):
            return redirect(url_for("dashboard"))

        return render_template(
            "login.html",
            google_ready=_google_oauth_ready(),
            error_message=request.args.get("error"),
            dev_mode=DEV_MODE,
            local_auth=LOCAL_AUTH and not DEV_MODE,
        )

    @app.route("/dev/login")
    def dev_login():
        """Development mode auto-login."""
        if not DEV_MODE:
            return redirect(url_for("login", error="Development mode not enabled"))

        with db_manager.get_session() as session_db:
            test_user = session_db.query(User).filter(User.email == "test@stacksense.dev").first()
            if not test_user:
                return redirect(url_for("login", error="Test user not found"))

            session.clear()
            session["user_id"] = test_user.id
            return redirect(url_for("dashboard"))

    @app.route("/local/login")
    def local_login():
        """Local dashboard sign-in for loopback development runs."""
        if not LOCAL_AUTH:
            return redirect(url_for("login", error="Local sign-in is not enabled"))

        user_id, _ = _ensure_dashboard_user(
            LOCAL_AUTH_SUB,
            LOCAL_AUTH_EMAIL,
            LOCAL_AUTH_NAME,
        )
        session.clear()
        session["user_id"] = user_id
        return redirect(url_for("dashboard"))

    @app.route("/auth/google")
    def google_auth():
        """Start Google OAuth flow."""
        if not _google_oauth_ready():
            return redirect(
                url_for(
                    "login",
                    error="Google OAuth is not configured. Set STACKSENSE_GOOGLE_CLIENT_ID and STACKSENSE_GOOGLE_CLIENT_SECRET.",
                )
            )

        config = _google_oauth_config()
        state = secrets.token_urlsafe(24)
        session["oauth_state"] = state

        query = urlencode(
            {
                "client_id": config["client_id"],
                "redirect_uri": config["redirect_uri"],
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "prompt": "select_account",
                "access_type": "offline",
            }
        )

        return redirect(f"{GOOGLE_AUTH_URL}?{query}")

    @app.route("/auth/google/callback")
    def google_callback():
        """Complete Google OAuth and persist user account."""
        if request.args.get("error"):
            return redirect(url_for("login", error="Google sign-in was cancelled."))

        state = request.args.get("state")
        expected_state = session.pop("oauth_state", None)
        if not state or not expected_state or state != expected_state:
            return redirect(url_for("login", error="Invalid sign-in state. Please try again."))

        code = request.args.get("code")
        if not code:
            return redirect(url_for("login", error="Missing authorization code from Google."))

        config = _google_oauth_config()
        if not _google_oauth_ready():
            return redirect(url_for("login", error="Google OAuth is not configured."))

        try:
            token_response = requests.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": config["client_id"],
                    "client_secret": config["client_secret"],
                    "redirect_uri": config["redirect_uri"],
                    "grant_type": "authorization_code",
                },
                timeout=12,
            )
            token_response.raise_for_status()
            token_data = token_response.json()
            access_token = token_data.get("access_token")

            if not access_token:
                return redirect(url_for("login", error="Unable to get Google access token."))

            user_response = requests.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=12,
            )
            user_response.raise_for_status()
            profile = user_response.json()
        except requests.RequestException:
            return redirect(url_for("login", error="Google sign-in failed. Please try again."))

        google_sub = profile.get("sub")
        email = profile.get("email")
        name = profile.get("name") or email
        avatar = profile.get("picture")

        if not google_sub or not email:
            return redirect(url_for("login", error="Google profile is missing required fields."))

        with db_manager.get_session() as session_db:
            user = session_db.query(User).filter(User.google_sub == google_sub).one_or_none()
            now = datetime.utcnow()

            if user is None:
                user = User(
                    google_sub=google_sub,
                    email=email,
                    name=name,
                    avatar_url=avatar,
                    last_login_at=now,
                )
                session_db.add(user)
                session_db.flush()
            else:
                user.email = email
                user.name = name
                user.avatar_url = avatar
                user.last_login_at = now
                session_db.flush()

            session.clear()
            session["user_id"] = user.id

        return redirect(url_for("dashboard"))

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        """Sign user out of dashboard."""
        session.clear()
        return redirect(url_for("login"))

    @app.route("/api/me")
    @login_required
    def get_me():
        """Return current signed in user."""
        with db_manager.get_session() as session_db:
            user = _current_user(session_db)
            if not user:
                session.clear()
                return jsonify({"error": "Session expired"}), 401

            return jsonify(
                {
                    "user": user.to_dict(),
                    "google_oauth_configured": _google_oauth_ready(),
                }
            )

    @app.route("/api/integrations/status")
    @login_required
    def get_integrations_status():
        """Return account, CLI, and provider-key integration status."""
        with db_manager.get_session() as session_db:
            user = _current_user(session_db)
            if not user:
                session.clear()
                return jsonify({"error": "Session expired"}), 401

            keys = (
                session_db.query(UserAPIKey)
                .filter(UserAPIKey.user_id == user.id)
                .order_by(desc(UserAPIKey.updated_at))
                .all()
            )
            project_id, environment = _dashboard_scope()
            auth_method = (
                "local" if user.google_sub in {LOCAL_AUTH_SUB, "dev-test-user"} else "google"
            )

            return jsonify(
                {
                    "user": user.to_dict(),
                    "google": {
                        "connected": auth_method == "google",
                        "configured": _google_oauth_ready(),
                        "auth_method": auth_method,
                        "email": user.email,
                    },
                    "cli": {
                        "project_id": project_id or "<project-id>",
                        "environment": environment or "production",
                        "database": _database_label(),
                        "commands": _cli_commands(project_id, environment),
                    },
                    "provider_keys": {
                        "count": len(keys),
                        "providers": sorted({key.provider for key in keys}),
                        "keys": [key.to_dict() for key in keys],
                    },
                }
            )

    @app.route("/api/user/api-keys", methods=["GET"])
    @login_required
    def list_api_keys():
        """List API keys for the current user."""
        with db_manager.get_session() as session_db:
            user = _current_user(session_db)
            if not user:
                session.clear()
                return jsonify({"error": "Session expired"}), 401

            keys = (
                session_db.query(UserAPIKey)
                .filter(UserAPIKey.user_id == user.id)
                .order_by(desc(UserAPIKey.updated_at))
                .all()
            )
            return jsonify([key.to_dict() for key in keys])

    @app.route("/api/user/api-keys", methods=["POST"])
    @login_required
    def create_or_rotate_api_key():
        """Create or update an API key for the current user."""
        payload = request.get_json(silent=True) or {}

        provider = _normalize_provider(payload.get("provider"))
        label = str(payload.get("label") or "").strip()
        secret = str(payload.get("api_key") or "").strip()

        if not provider:
            return jsonify({"error": "Provider is required"}), 400
        if not secret:
            return jsonify({"error": "API key value is required"}), 400

        safe_label = label[:120] if label else provider.upper()

        try:
            encrypted = encrypt_secret(secret)
            hint = mask_secret(secret)
        except EncryptionError as exc:
            return jsonify({"error": str(exc)}), 500

        with db_manager.get_session() as session_db:
            user = _current_user(session_db)
            if not user:
                session.clear()
                return jsonify({"error": "Session expired"}), 401

            existing = (
                session_db.query(UserAPIKey)
                .filter(
                    UserAPIKey.user_id == user.id,
                    UserAPIKey.provider == provider,
                    UserAPIKey.label == safe_label,
                )
                .one_or_none()
            )

            if existing:
                existing.encrypted_key = encrypted
                existing.key_hint = hint
                existing.is_active = True
                existing.updated_at = datetime.utcnow()
                session_db.flush()
                return jsonify(existing.to_dict()), 200

            record = UserAPIKey(
                user_id=user.id,
                provider=provider,
                label=safe_label,
                encrypted_key=encrypted,
                key_hint=hint,
            )
            session_db.add(record)
            session_db.flush()
            return jsonify(record.to_dict()), 201

    @app.route("/api/user/api-keys/<int:key_id>", methods=["PUT"])
    @login_required
    def update_api_key(key_id: int):
        """Update label and/or rotate key value."""
        payload = request.get_json(silent=True) or {}
        new_label = str(payload.get("label") or "").strip()
        new_secret = str(payload.get("api_key") or "").strip()

        with db_manager.get_session() as session_db:
            user = _current_user(session_db)
            if not user:
                session.clear()
                return jsonify({"error": "Session expired"}), 401

            key_record = (
                session_db.query(UserAPIKey)
                .filter(UserAPIKey.id == key_id, UserAPIKey.user_id == user.id)
                .one_or_none()
            )

            if not key_record:
                return jsonify({"error": "API key not found"}), 404

            changed = False
            if new_label:
                safe_label = new_label[:120]
                duplicate = (
                    session_db.query(UserAPIKey)
                    .filter(
                        UserAPIKey.user_id == user.id,
                        UserAPIKey.provider == key_record.provider,
                        UserAPIKey.label == safe_label,
                        UserAPIKey.id != key_record.id,
                    )
                    .one_or_none()
                )
                if duplicate:
                    return jsonify({"error": "Another key already uses this label"}), 409

                key_record.label = safe_label
                changed = True

            if new_secret:
                try:
                    key_record.encrypted_key = encrypt_secret(new_secret)
                    key_record.key_hint = mask_secret(new_secret)
                    changed = True
                except EncryptionError as exc:
                    return jsonify({"error": str(exc)}), 500

            if not changed:
                return jsonify({"error": "No updates provided"}), 400

            key_record.updated_at = datetime.utcnow()
            session_db.flush()
            return jsonify(key_record.to_dict())

    @app.route("/api/user/api-keys/<int:key_id>", methods=["DELETE"])
    @login_required
    def delete_api_key(key_id: int):
        """Delete API key owned by current user."""
        with db_manager.get_session() as session_db:
            user = _current_user(session_db)
            if not user:
                session.clear()
                return jsonify({"error": "Session expired"}), 401

            key_record = (
                session_db.query(UserAPIKey)
                .filter(UserAPIKey.id == key_id, UserAPIKey.user_id == user.id)
                .one_or_none()
            )

            if not key_record:
                return jsonify({"error": "API key not found"}), 404

            session_db.delete(key_record)
            return jsonify({"success": True})

    @app.route("/api/metrics/summary")
    @login_required
    def get_metrics_summary():
        """Get metrics summary."""
        try:
            timeframe = request.args.get("timeframe", "24h")

            with db_manager.get_session() as session_db:
                project_id, environment = _dashboard_scope()
                return jsonify(
                    _build_summary_payload(session_db, timeframe, project_id, environment)
                )
        except Exception as exc:  # pragma: no cover
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/metrics/cost-breakdown")
    @login_required
    def get_cost_breakdown():
        """Get cost breakdown by provider."""
        try:
            timeframe = request.args.get("timeframe", "24h")
            delta = _parse_timeframe(timeframe)
            cutoff = datetime.utcnow() - delta

            with db_manager.get_session() as session_db:
                breakdown = _apply_event_scope(
                    session_db.query(Event.provider, func.sum(Event.cost).label("total_cost"))
                    .filter(Event.timestamp >= cutoff)
                    .group_by(Event.provider)
                ).all()

                result = {provider: float(cost) for provider, cost in breakdown}
                return jsonify(result)
        except Exception as exc:  # pragma: no cover
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/metrics/detailed")
    @login_required
    def get_detailed_metrics():
        """Get detailed telemetry metrics."""
        try:
            timeframe = request.args.get("timeframe", "24h")
            delta = _parse_timeframe(timeframe)
            cutoff = datetime.utcnow() - delta

            with db_manager.get_session() as session_db:
                # Model breakdown
                model_breakdown = (
                    _apply_event_scope(
                        session_db.query(
                            Event.model,
                            func.count(Event.id).label("count"),
                            func.sum(Event.cost).label("total_cost"),
                            func.sum(Event.total_tokens).label("total_tokens"),
                        ).filter(Event.timestamp >= cutoff)
                    )
                    .group_by(Event.model)
                    .all()
                )

                # Provider breakdown with details
                provider_breakdown = (
                    _apply_event_scope(
                        session_db.query(
                            Event.provider,
                            func.count(Event.id).label("count"),
                            func.sum(Event.cost).label("total_cost"),
                            func.avg(Event.latency).label("avg_latency"),
                            func.sum(Event.total_tokens).label("total_tokens"),
                        ).filter(Event.timestamp >= cutoff)
                    )
                    .group_by(Event.provider)
                    .all()
                )

                # Top expensive calls
                expensive_calls = (
                    _apply_event_scope(session_db.query(Event).filter(Event.timestamp >= cutoff))
                    .order_by(desc(Event.cost))
                    .limit(5)
                    .all()
                )

                # Token usage stats
                token_stats = _apply_event_scope(
                    session_db.query(
                        func.sum(Event.input_tokens).label("total_prompt_tokens"),
                        func.sum(Event.output_tokens).label("total_completion_tokens"),
                        func.avg(Event.input_tokens).label("avg_prompt_tokens"),
                        func.avg(Event.output_tokens).label("avg_completion_tokens"),
                    ).filter(Event.timestamp >= cutoff)
                ).first()

                return jsonify(
                    {
                        "models": [
                            {
                                "model": row.model,
                                "calls": row.count,
                                "cost": float(row.total_cost or 0),
                                "tokens": int(row.total_tokens or 0),
                            }
                            for row in model_breakdown
                        ],
                        "providers": [
                            {
                                "provider": row.provider,
                                "calls": row.count,
                                "cost": float(row.total_cost or 0),
                                "avg_latency": float(row.avg_latency or 0),
                                "tokens": int(row.total_tokens or 0),
                            }
                            for row in provider_breakdown
                        ],
                        "expensive_calls": [
                            {
                                "timestamp": (
                                    event.timestamp.isoformat() if event.timestamp else None
                                ),
                                "model": event.model,
                                "provider": event.provider,
                                "cost": float(event.cost or 0),
                                "tokens": int(event.total_tokens or 0),
                                "latency": float(event.latency or 0),
                            }
                            for event in expensive_calls
                        ],
                        "token_stats": (
                            {
                                "total_prompt_tokens": int(token_stats.total_prompt_tokens or 0),
                                "total_completion_tokens": int(
                                    token_stats.total_completion_tokens or 0
                                ),
                                "avg_prompt_tokens": float(token_stats.avg_prompt_tokens or 0),
                                "avg_completion_tokens": float(
                                    token_stats.avg_completion_tokens or 0
                                ),
                            }
                            if token_stats
                            else {}
                        ),
                    }
                )

        except Exception as exc:  # pragma: no cover
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/metrics/usage-over-time")
    @login_required
    def get_usage_over_time():
        """Get usage metrics over time."""
        try:
            timeframe = request.args.get("timeframe", "24h")
            interval = request.args.get("interval", "1h")

            delta = _parse_timeframe(timeframe)
            cutoff = datetime.utcnow() - delta

            with db_manager.get_session() as session_db:
                bucket = _bucket_column(session_db.get_bind().dialect.name, interval)
                buckets = {}
                if bucket is not None:
                    rows = (
                        _apply_event_scope(
                            session_db.query(
                                bucket,
                                func.count(Event.id),
                                func.sum(Event.total_tokens),
                                func.sum(Event.cost),
                            ).filter(Event.timestamp >= cutoff)
                        )
                        .group_by(bucket)
                        .all()
                    )
                    for bucket_key, calls, tokens, cost in rows:
                        buckets[bucket_key] = {
                            "calls": calls,
                            "tokens": int(tokens or 0),
                            "cost": float(cost or 0.0),
                        }
                else:
                    rows = _apply_event_scope(
                        session_db.query(Event.timestamp, Event.total_tokens, Event.cost).filter(
                            Event.timestamp >= cutoff
                        )
                    ).yield_per(5000)
                    for timestamp, tokens, cost in rows:
                        bucket_key = _get_time_bucket(timestamp, interval)
                        if bucket_key not in buckets:
                            buckets[bucket_key] = {"calls": 0, "tokens": 0, "cost": 0.0}
                        buckets[bucket_key]["calls"] += 1
                        buckets[bucket_key]["tokens"] += tokens or 0
                        buckets[bucket_key]["cost"] += cost or 0.0

                result = [{"timestamp": key, **value} for key, value in sorted(buckets.items())]
                return jsonify(result)
        except Exception as exc:  # pragma: no cover
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/metrics/anomalies")
    @login_required
    def get_metric_anomalies():
        """Get anomaly detection for the selected event scope."""
        try:
            timeframe = request.args.get("timeframe", "24h")
            limit = min(max(int(request.args.get("limit", 8)), 1), 25)
            project_id, environment = _dashboard_scope()

            with db_manager.get_session() as session_db:
                return jsonify(
                    _build_anomaly_payload(
                        session_db,
                        timeframe=timeframe,
                        project_id=project_id,
                        environment=environment,
                        limit=limit,
                    )
                )
        except Exception as exc:  # pragma: no cover
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/events/recent")
    @login_required
    def get_recent_events():
        """
        Get recent events, newest first.

        Pass before_id=<id of the last event shown> for the next page, and
        tag=key:value (or key:(untagged)) to keep events with that tag.
        """
        try:
            limit = min(max(int(request.args.get("limit", 50)), 1), 200)
            timeframe = request.args.get("timeframe")
            before_id = request.args.get("before_id", type=int)
            tag = request.args.get("tag") or ""

            with db_manager.get_session() as session_db:
                query = _apply_event_scope(session_db.query(Event))
                if timeframe:
                    query = query.filter(
                        Event.timestamp >= datetime.utcnow() - _parse_timeframe(timeframe)
                    )
                # Drill-down filters from the Overview (a model row, a provider bar, failed calls).
                if request.args.get("provider"):
                    query = query.filter(Event.provider == request.args["provider"])
                if request.args.get("model"):
                    query = query.filter(Event.model == request.args["model"])
                if request.args.get("status") in ("ok", "error"):
                    query = query.filter(Event.success.is_(request.args["status"] == "ok"))
                if before_id:
                    query = query.filter(Event.id < before_id)
                if ":" in tag:
                    key, value = tag.split(":", 1)
                    # JSON_EXTRACT on SQLite, #>> on PostgreSQL. Missing keys come back NULL.
                    tag_value = Event.metadata_[("tags", key)].as_string()
                    if value == "(untagged)":
                        query = query.filter(tag_value.is_(None))
                    else:
                        query = query.filter(tag_value == value)

                events = query.order_by(desc(Event.timestamp), desc(Event.id)).limit(limit).all()

                return jsonify([event.to_dict() for event in events])
        except Exception as exc:  # pragma: no cover
            return jsonify({"error": str(exc)}), 500

    # ==================== LIVE MONITORING ENDPOINTS ====================

    @app.route("/healthz")
    def healthz():
        """Load balancer check: 200 when the database answers SELECT 1, else 503."""
        if db_manager.health_check():
            return jsonify({"ok": True})
        return jsonify({"ok": False}), 503

    @app.route("/metrics")
    def prometheus_metrics():
        """Expose Prometheus metrics in exposition format."""
        metrics_data = monitor.get_metrics()
        return Response(metrics_data, mimetype="text/plain; version=0.0.4")

    @app.route("/api/live/health")
    @login_required
    def get_health():
        """Get system health status."""
        try:
            metrics_dict = monitor.get_metrics_dict()
            return jsonify(
                {
                    "status": "healthy",
                    "timestamp": datetime.utcnow().isoformat(),
                    "components": metrics_dict.get("health_checks", {}),
                    "prometheus_available": metrics_dict.get("prometheus_available", False),
                }
            )
        except Exception as exc:
            return (
                jsonify(
                    {
                        "status": "unhealthy",
                        "error": str(exc),
                        "timestamp": datetime.utcnow().isoformat(),
                    }
                ),
                500,
            )

    @app.route("/api/live/metrics")
    @login_required
    def get_live_metrics():
        """Get current live monitoring metrics as JSON."""
        try:
            metrics_dict = monitor.get_metrics_dict()

            # Get recent alerts
            severity = request.args.get("severity")
            limit = int(request.args.get("limit", 100))
            alerts = monitor.get_alerts(limit=limit, severity=severity)

            return jsonify(
                {
                    "timestamp": datetime.utcnow().isoformat(),
                    "prometheus_available": metrics_dict.get("prometheus_available", False),
                    "alerts": alerts,
                    "alerts_count": len(alerts),
                    "health_checks": metrics_dict.get("health_checks", {}),
                }
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/live/stats")
    @login_required
    def get_live_stats():
        """Get live dashboard stats and anomaly detection in one response."""
        try:
            timeframe = request.args.get("timeframe", "24h")
            project_id, environment = _dashboard_scope()

            with db_manager.get_session() as session_db:
                return jsonify(
                    _build_live_stats_payload(session_db, timeframe, project_id, environment)
                )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/live/stream")
    @login_required
    def live_metrics_stream():
        """
        Server-Sent Events stream for real-time metrics updates.

        Usage from frontend:
            const eventSource = new EventSource('/api/live/stream');
            eventSource.onmessage = (event) => {
                const metrics = JSON.parse(event.data);
                updateDashboard(metrics);
            };
        """
        timeframe = request.args.get("timeframe", "24h")
        project_id, environment = _dashboard_scope()
        stream_seconds = os.getenv("STACKSENSE_LIVE_STREAM_SECONDS")
        max_stream_seconds = (
            int(stream_seconds) if stream_seconds else 45 if os.getenv("VERCEL") else 0
        )

        def generate_metrics():
            """Generate metrics stream."""
            started_at = time.monotonic()
            while not max_stream_seconds or time.monotonic() - started_at < max_stream_seconds:
                try:
                    with db_manager.get_session() as session_db:
                        data = _build_live_stats_payload(
                            session_db,
                            timeframe=timeframe,
                            project_id=project_id,
                            environment=environment,
                        )
                    data["recent_alerts"] = monitor.get_alerts(limit=10)

                    yield f"data: {json.dumps(data)}\n\n"
                    time.sleep(5)  # Update every 5 seconds

                except GeneratorExit:
                    break
                except Exception as e:
                    yield f'data: {{"error": "{str(e)}"}}\n\n'
                    time.sleep(5)

        return Response(
            stream_with_context(generate_metrics()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.route("/api/live/alerts", methods=["GET"])
    @login_required
    def get_live_alerts():
        """Get current alerts."""
        try:
            severity = request.args.get("severity")
            limit = int(request.args.get("limit", 100))
            alerts = monitor.get_alerts(limit=limit, severity=severity)

            return jsonify({"alerts": alerts, "count": len(alerts)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/live/alerts", methods=["DELETE"])
    @login_required
    def clear_live_alerts():
        """Clear all alerts."""
        try:
            monitor.clear_alerts()
            return jsonify({"success": True, "message": "All alerts cleared"})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    # ==================== ENTERPRISE METRICS ENDPOINTS ====================

    @app.route("/api/enterprise/stats")
    @login_required
    def get_enterprise_stats():
        """Get enterprise feature statistics."""
        try:
            if not enterprise_available():
                return jsonify(
                    {
                        "available": False,
                        "message": "Enterprise features are packaged separately from the open-source SDK.",
                        "install_hint": "pip install stacksense-enterprise",
                    }
                )

            enterprise_models = load_enterprise_models()
            if enterprise_models is None:
                return jsonify(
                    {
                        "available": False,
                        "message": "Enterprise package is not available in this environment.",
                        "install_hint": "pip install stacksense-enterprise",
                    }
                )

            with db_manager.get_session() as session_db:
                user = _current_user(session_db)
                if not user:
                    return jsonify({"error": "User not found"}), 404

                RoutingRule = enterprise_models.RoutingRule
                Budget = enterprise_models.Budget
                SLAConfig = enterprise_models.SLAConfig
                AuditLog = enterprise_models.AuditLog
                AgentRun = enterprise_models.AgentRun
                Policy = enterprise_models.Policy

                # Count configured features
                routing_rules_count = (
                    session_db.query(RoutingRule)
                    .filter(RoutingRule.user_id == user.id, RoutingRule.is_active.is_(True))
                    .count()
                )

                budgets_count = (
                    session_db.query(Budget)
                    .filter(Budget.user_id == user.id, Budget.is_active.is_(True))
                    .count()
                )

                sla_configs_count = (
                    session_db.query(SLAConfig)
                    .filter(SLAConfig.user_id == user.id, SLAConfig.is_active.is_(True))
                    .count()
                )

                policies_count = (
                    session_db.query(Policy)
                    .filter(Policy.user_id == user.id, Policy.is_active.is_(True))
                    .count()
                )

                audit_events_count = (
                    session_db.query(AuditLog).filter(AuditLog.user_id == user.id).count()
                )

                # Get active agent runs
                active_agent_runs = (
                    session_db.query(AgentRun)
                    .filter(AgentRun.user_id == user.id, AgentRun.status == "running")
                    .count()
                )

                # Get loop detections
                loop_detections = (
                    session_db.query(AgentRun)
                    .filter(AgentRun.user_id == user.id, AgentRun.loop_detected.is_(True))
                    .count()
                )

                # Get events for analysis
                total_events = (
                    _apply_owner_scope(session_db.query(func.count(Event.id))).scalar() or 0
                )

                # Simple waste estimation (events with high cost per token)
                if total_events > 0:
                    avg_cost_per_token = (
                        _apply_owner_scope(
                            session_db.query(
                                func.avg(Event.cost / func.nullif(Event.total_tokens, 0))
                            )
                        )
                        .filter(Event.total_tokens > 0)
                        .scalar()
                        or 0.0
                    )

                    # Find inefficient calls (2x+ above average cost per token)
                    threshold = avg_cost_per_token * 2
                    wasteful_events = (
                        _apply_owner_scope(session_db.query(func.sum(Event.cost)))
                        .filter(
                            Event.total_tokens > 0, (Event.cost / Event.total_tokens) > threshold
                        )
                        .scalar()
                        or 0.0
                    )

                    total_cost = (
                        _apply_owner_scope(session_db.query(func.sum(Event.cost))).scalar() or 0.0
                    )
                    waste_percentage = (
                        (wasteful_events / total_cost * 100) if total_cost > 0 else 0.0
                    )
                else:
                    wasteful_events = 0.0
                    waste_percentage = 0.0

                return jsonify(
                    {
                        "available": True,
                        "routing_rules": routing_rules_count,
                        "budgets": budgets_count,
                        "sla_configs": sla_configs_count,
                        "policies": policies_count,
                        "audit_events": audit_events_count,
                        "active_agent_runs": active_agent_runs,
                        "loop_detections": loop_detections,
                        "estimated_waste": round(wasteful_events, 2),
                        "waste_percentage": round(waste_percentage, 1),
                    }
                )

        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    register_product_routes(
        app, db_manager, login_required, _current_user, _apply_event_scope, _apply_owner_scope
    )
    register_alert_routes(app, db_manager, login_required, _current_user)

    def _owner_scope_for(user_id):
        # What a user's budgets count, matching _apply_owner_scope outside a signed-in request.
        if not HOSTED:
            return lambda query: query
        return lambda query: query.filter(Event.owner_id == user_id)

    def _after_ingest(user_id):
        link = request.url_root + "dashboard/budgets"
        check_budget_alerts(db_manager, user_id, _owner_scope_for(user_id), link)

    register_ingest_routes(app, db_manager, login_required, _current_user, _after_ingest)
    register_billing_routes(app, db_manager, login_required, _current_user, _apply_owner_scope)
    register_attribution_routes(app, db_manager, login_required, _current_user, _apply_event_scope)
    attach_web_frontend(
        app,
        auth_options=lambda: {
            "google": _google_oauth_ready(),
            "local": LOCAL_AUTH and not DEV_MODE,
            "dev": DEV_MODE,
        },
    )
    return app


def _normalize_provider(provider: str) -> str:
    """Normalize provider labels from user input."""
    cleaned = (provider or "").strip().lower().replace(" ", "-")
    allowed = "abcdefghijklmnopqrstuvwxyz0123456789-_"
    return "".join(ch for ch in cleaned if ch in allowed)[:80]


def _parse_timeframe(timeframe: str) -> timedelta:
    """Parse timeframe string to timedelta."""
    try:
        unit = timeframe[-1]
        value = int(timeframe[:-1])
    except (TypeError, ValueError):
        return timedelta(hours=24)

    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    if unit == "w":
        return timedelta(weeks=value)
    return timedelta(hours=24)


# Bucket labels match _get_time_bucket, e.g. "2026-06-10T14:00:00".
BUCKET_FORMATS = {
    "sqlite": {"1h": "%Y-%m-%dT%H:00:00", "1d": "%Y-%m-%dT00:00:00"},
    "postgresql": {"1h": 'YYYY-MM-DD"T"HH24":00:00"', "1d": 'YYYY-MM-DD"T00:00:00"'},
}


def _bucket_column(dialect: str, interval: str):
    """SQL expression that labels each event with its time bucket, or None to bucket in Python."""
    fmt = BUCKET_FORMATS.get(dialect, {}).get(interval)
    if fmt is None:
        return None
    if dialect == "sqlite":
        return func.strftime(fmt, Event.timestamp)
    return func.to_char(Event.timestamp, fmt)


def _get_time_bucket(timestamp: datetime, interval: str) -> str:
    """Get time bucket for timestamp."""
    if interval == "1h":
        timestamp = timestamp.replace(minute=0, second=0, microsecond=0)
    elif interval == "1d":
        timestamp = timestamp.replace(hour=0, minute=0, second=0, microsecond=0)
    return timestamp.isoformat()


def run_server(host="127.0.0.1", port=5001, debug=False, db_manager=None, local_auth=None):
    """
    Run the dashboard server.

    Args:
        host: Host to bind to
        port: Port to bind to
        debug: Enable debug mode
        db_manager: DatabaseManager instance
    """
    resolved_local_auth = _resolve_local_auth(host, local_auth=local_auth)
    app = create_app(db_manager=db_manager, debug=debug, local_auth=resolved_local_auth)
    print(f"StackSense Dashboard running at http://{host}:{port}")
    if resolved_local_auth:
        print("Local dashboard sign-in enabled")
    app.run(host=host, port=port, debug=debug)
