"""
Dashboard API for cost control: savings estimates, month-end forecast, budgets and
spend broken down by tag.
"""

from collections import defaultdict
from datetime import datetime, timedelta

from flask import Flask, jsonify, request
from sqlalchemy import Date, func

from stacksense.analytics.anomaly import parse_timeframe
from stacksense.analytics.forecast import (
    RUN_RATE_DAYS,
    budget_status,
    forecast_from_totals,
    month_start,
)
from stacksense.analytics.savings import find_savings
from stacksense.dashboard.controls import budget_events
from stacksense.database.models import BudgetAlert, Event, SpendBudget

MAX_TAG_EVENTS = 50_000
BUDGET_ACTIONS = ("alert", "block", "downgrade")


def _budget_action(payload, action="alert", model=None):
    """
    Read action and downgrade_model from a request, falling back to the current values.

    Returns (action, downgrade_model, error).
    """
    action = str(payload.get("action") or action).strip()
    if "downgrade_model" in payload:
        model = str(payload.get("downgrade_model") or "").strip()[:255] or None
    if action not in BUDGET_ACTIONS:
        return None, None, "Action must be alert, block or downgrade"
    if action == "downgrade" and not model:
        return None, None, "Pick the model to switch to"
    return action, model, None


def register_product_routes(
    app: Flask, db_manager, login_required, current_user, apply_scope, apply_owner_scope
):
    """
    Add the cost-control endpoints.

    Args:
        app: Dashboard Flask app
        db_manager: DatabaseManager for events and budgets
        login_required: Decorator that rejects signed-out requests
        current_user: Callable(session_db) -> signed-in User or None
        apply_scope: Callable(query) -> query filtered to the request's owner/project/environment
        apply_owner_scope: Callable(query) -> query filtered to the signed-in owner only
    """

    def _forecast(session_db, now, scope):
        # The database sums spend per day and over the run-rate window, so a busy
        # month costs two small queries instead of one row per event.
        day = func.date(Event.timestamp, type_=Date)
        daily = (
            scope(
                session_db.query(day, func.sum(Event.cost)).filter(
                    Event.timestamp >= month_start(now)
                )
            )
            .group_by(day)
            .all()
        )
        recent = scope(
            session_db.query(func.sum(Event.cost)).filter(
                Event.timestamp >= now - timedelta(days=RUN_RATE_DAYS)
            )
        ).scalar()
        return forecast_from_totals(
            {day: float(cost or 0) for day, cost in daily}, float(recent or 0), now
        )

    def _budget_payload(session_db, budget, now):
        def scope(query):
            return budget_events(apply_owner_scope(query), budget)

        forecast = _forecast(session_db, now, scope)
        alerts_sent = session_db.query(BudgetAlert.level).filter(
            BudgetAlert.budget_id == budget.id, BudgetAlert.month == now.strftime("%Y-%m")
        )
        return {
            **budget.to_dict(),
            "alerts_sent": sorted(level for (level,) in alerts_sent),
            "month_to_date": forecast["month_to_date"],
            "projected": forecast["projected"],
            "status": budget_status(
                forecast["month_to_date"],
                forecast["projected"],
                budget.monthly_limit,
                budget.alert_threshold_pct,
            ),
        }

    @app.route("/api/optimizer/savings")
    @login_required
    def get_savings():
        timeframe = request.args.get("timeframe", "30d")
        window = parse_timeframe(timeframe)
        with db_manager.get_session() as session_db:
            rows = (
                apply_scope(
                    session_db.query(
                        Event.provider,
                        Event.model,
                        func.count(Event.id).label("calls"),
                        func.sum(Event.input_tokens).label("input_tokens"),
                        func.sum(Event.output_tokens).label("output_tokens"),
                        func.sum(Event.cost).label("cost"),
                    ).filter(Event.timestamp >= datetime.utcnow() - window, Event.success.is_(True))
                )
                .group_by(Event.provider, Event.model)
                .all()
            )
            usage = [row._asdict() for row in rows]
        return jsonify({"timeframe": timeframe, **find_savings(usage, window)})

    @app.route("/api/spend/forecast")
    @login_required
    def get_forecast():
        now = datetime.utcnow()
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            forecast = _forecast(session_db, now, apply_scope)
            budgets = (
                session_db.query(SpendBudget)
                .filter(SpendBudget.user_id == user.id)
                .order_by(SpendBudget.created_at)
                .all()
            )
            forecast["budgets"] = [_budget_payload(session_db, budget, now) for budget in budgets]
        return jsonify(forecast)

    @app.route("/api/budgets", methods=["POST"])
    @login_required
    def create_budget():
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name") or "").strip()[:120]
        try:
            limit = float(payload.get("monthly_limit"))
            threshold = int(payload.get("alert_threshold_pct") or 80)
        except (TypeError, ValueError):
            return jsonify({"error": "Monthly limit must be a number"}), 400
        if not name:
            return jsonify({"error": "Name is required"}), 400
        if limit <= 0:
            return jsonify({"error": "Monthly limit must be greater than zero"}), 400
        if not 1 <= threshold <= 100:
            return jsonify({"error": "Alert threshold must be between 1 and 100"}), 400
        action, downgrade_model, error = _budget_action(payload)
        if error:
            return jsonify({"error": error}), 400

        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            duplicate = (
                session_db.query(SpendBudget.id)
                .filter(SpendBudget.user_id == user.id, SpendBudget.name == name)
                .first()
            )
            if duplicate:
                return jsonify({"error": f'A budget named "{name}" already exists'}), 409
            budget = SpendBudget(
                user_id=user.id,
                name=name,
                project_id=str(payload.get("project_id") or "").strip()[:255] or None,
                environment=str(payload.get("environment") or "").strip()[:50] or None,
                monthly_limit=limit,
                alert_threshold_pct=threshold,
                action=action,
                downgrade_model=downgrade_model,
            )
            session_db.add(budget)
            session_db.flush()
            return jsonify(_budget_payload(session_db, budget, datetime.utcnow())), 201

    @app.route("/api/budgets/<int:budget_id>", methods=["PATCH"])
    @login_required
    def update_budget(budget_id: int):
        """Change what happens once a budget is over its limit."""
        payload = request.get_json(silent=True) or {}
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            budget = (
                session_db.query(SpendBudget)
                .filter(SpendBudget.id == budget_id, SpendBudget.user_id == user.id)
                .one_or_none()
            )
            if not budget:
                return jsonify({"error": "Budget not found"}), 404
            action, downgrade_model, error = _budget_action(
                payload, budget.action or "alert", budget.downgrade_model
            )
            if error:
                return jsonify({"error": error}), 400
            budget.action = action
            budget.downgrade_model = downgrade_model
            session_db.flush()
            return jsonify(_budget_payload(session_db, budget, datetime.utcnow()))

    @app.route("/api/budgets/<int:budget_id>", methods=["DELETE"])
    @login_required
    def delete_budget(budget_id: int):
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            budget = (
                session_db.query(SpendBudget)
                .filter(SpendBudget.id == budget_id, SpendBudget.user_id == user.id)
                .one_or_none()
            )
            if not budget:
                return jsonify({"error": "Budget not found"}), 404
            # SQLite doesn't enforce the cascade, and it can reuse the id for the next budget.
            session_db.query(BudgetAlert).filter(BudgetAlert.budget_id == budget.id).delete()
            session_db.delete(budget)
        return jsonify({"success": True})

    @app.route("/api/metrics/by-tag")
    @login_required
    def get_spend_by_tag():
        # Tags live in JSON metadata, which SQLite and PostgreSQL query differently,
        # so events are grouped here. The row cap keeps a huge window from stalling the server.
        timeframe = request.args.get("timeframe", "24h")
        key = (request.args.get("key") or "").strip()
        cutoff = datetime.utcnow() - parse_timeframe(timeframe)
        with db_manager.get_session() as session_db:
            rows = (
                apply_scope(
                    session_db.query(
                        Event.metadata_, Event.cost, Event.total_tokens, Event.success
                    ).filter(Event.timestamp >= cutoff, Event.event_type == "api_call")
                )
                .order_by(Event.timestamp.desc())
                .limit(MAX_TAG_EVENTS)
                .all()
            )

        keys = set()
        groups = defaultdict(lambda: {"calls": 0, "cost": 0.0, "tokens": 0, "errors": 0})
        for metadata, cost, tokens, success in rows:
            tags = (metadata or {}).get("tags") or {}
            if not isinstance(tags, dict):
                continue
            keys.update(tags)
            if not key:
                continue
            group = groups[tags.get(key, "(untagged)")]
            group["calls"] += 1
            group["cost"] += float(cost or 0)
            group["tokens"] += int(tokens or 0)
            group["errors"] += 0 if success else 1

        return jsonify(
            {
                "timeframe": timeframe,
                "keys": sorted(keys),
                "key": key or None,
                "truncated": len(rows) == MAX_TAG_EVENTS,
                "groups": sorted(
                    (
                        {"value": value, **values, "cost": round(values["cost"], 6)}
                        for value, values in groups.items()
                    ),
                    key=lambda group: group["cost"],
                    reverse=True,
                ),
            }
        )
