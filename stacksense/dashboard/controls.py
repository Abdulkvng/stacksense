"""
Budget alerts: a user's Slack incoming webhook, and the check that posts to it when a
budget passes its warning threshold or its limit. Each level is sent at most once per
budget per month.
"""

from datetime import datetime
from typing import Optional
from urllib.parse import urlparse

import requests
from flask import Flask, jsonify, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from stacksense.analytics.forecast import month_start
from stacksense.dashboard.security import (
    EncryptionError,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
)
from stacksense.database.models import BudgetAlert, Event, SlackWebhook, SpendBudget
from stacksense.logger.logger import get_logger

SLACK_HOST = "hooks.slack.com"
SLACK_TIMEOUT_SECONDS = 3

logger = get_logger(__name__)


def valid_slack_webhook(url: str) -> bool:
    """Only Slack incoming webhooks, so the server never posts to an address a user picks."""
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == SLACK_HOST
        and parsed.port is None
        and parsed.path.startswith("/services/")
    )


def post_to_slack(url: str, text: str) -> Optional[str]:
    """Post a message. Returns None on success, otherwise an error that never contains the URL."""
    try:
        response = requests.post(
            url, json={"text": text}, timeout=SLACK_TIMEOUT_SECONDS, allow_redirects=False
        )
    except requests.RequestException as exc:
        # requests puts the URL (and so the webhook secret) in its messages.
        return f"Could not reach Slack ({type(exc).__name__})"
    if response.status_code != 200:
        return f"Slack answered {response.status_code}: {response.text[:100]}"
    return None


def budget_events(query, budget):
    """Filter an Event query to a budget's project and environment."""
    if budget.project_id:
        query = query.filter(Event.project_id == budget.project_id)
    if budget.environment:
        query = query.filter(Event.environment == budget.environment)
    return query


def month_to_date(session_db, budget, owner_scope, now: datetime) -> float:
    query = owner_scope(session_db.query(func.sum(Event.cost))).filter(
        Event.timestamp >= month_start(now)
    )
    return float(budget_events(query, budget).scalar() or 0)


def alert_level(spent: float, budget) -> Optional[str]:
    if spent >= budget.monthly_limit:
        return "over"
    if spent >= budget.monthly_limit * (budget.alert_threshold_pct or 80) / 100:
        return "warning"
    return None


def _money(value: float) -> str:
    return f"${value:,.2f}"


def alert_text(budget, level: str, spent: float, now: datetime, link: Optional[str] = None) -> str:
    scope = f"{budget.project_id or 'all projects'} / {budget.environment or 'all environments'}"
    limit = _money(budget.monthly_limit)
    if level == "over":
        head = f'Budget "{budget.name}" ({scope}) is over its {limit} monthly limit.'
    else:
        head = (
            f'Budget "{budget.name}" ({scope}) has reached {budget.alert_threshold_pct}% '
            f"of its {limit} monthly limit."
        )
    lines = [head, f"Spent in {now.strftime('%B %Y')} so far: {_money(spent)}."]
    if level == "over" and budget.action == "block":
        lines.append(
            "SDK calls in this scope are now blocked until the month ends or the budget changes."
        )
    elif level == "over" and budget.action == "downgrade":
        lines.append(
            f"SDK calls in this scope now use {budget.downgrade_model} where that provider offers it."
        )
    if link:
        lines.append(f"<{link}|Open budgets>")
    return "\n".join(lines)


def _send_once(db_manager, budget_id, month, level, url, text) -> None:
    # Claim the alert first; the unique key means only one worker ever sends it.
    try:
        with db_manager.get_session() as session_db:
            session_db.add(BudgetAlert(budget_id=budget_id, month=month, level=level))
    except IntegrityError:
        return
    error = post_to_slack(url, text)
    if error:
        # Release the claim so the next batch of events tries again.
        logger.warning(f"Budget alert for budget {budget_id} not delivered: {error}")
        with db_manager.get_session() as session_db:
            session_db.query(BudgetAlert).filter(
                BudgetAlert.budget_id == budget_id,
                BudgetAlert.month == month,
                BudgetAlert.level == level,
            ).delete()


def check_budget_alerts(db_manager, user_id, owner_scope, link=None, now=None) -> None:
    """
    Post to Slack for each of the user's budgets that reached a new level this month.

    Runs after events are stored, so it must never raise into the ingest request.

    Args:
        db_manager: DatabaseManager
        user_id: Owner of the budgets
        owner_scope: Callable(query) -> Event query limited to what the user's budgets count
        link: Dashboard URL to put in the message
        now: Current UTC time (for tests)
    """
    now = now or datetime.utcnow()
    month = now.strftime("%Y-%m")
    try:
        with db_manager.get_session() as session_db:
            webhook = (
                session_db.query(SlackWebhook).filter(SlackWebhook.user_id == user_id).one_or_none()
            )
            if not webhook:
                return
            url = decrypt_secret(webhook.encrypted_url)
            budgets = session_db.query(SpendBudget).filter(SpendBudget.user_id == user_id).all()
            if not budgets:
                return
            sent = {
                tuple(row)
                for row in session_db.query(BudgetAlert.budget_id, BudgetAlert.level).filter(
                    BudgetAlert.month == month,
                    BudgetAlert.budget_id.in_([budget.id for budget in budgets]),
                )
            }
            due = []
            for budget in budgets:
                if (budget.id, "over") in sent:
                    continue  # nothing left to send this month
                spent = month_to_date(session_db, budget, owner_scope, now)
                level = alert_level(spent, budget)
                if level and (budget.id, level) not in sent:
                    due.append((budget.id, level, alert_text(budget, level, spent, now, link)))
        for budget_id, level, text in due:
            _send_once(db_manager, budget_id, month, level, url, text)
    except Exception as exc:
        logger.warning(f"Budget alert check failed for user {user_id}: {type(exc).__name__}: {exc}")


def register_alert_routes(app: Flask, db_manager, login_required, current_user):
    """
    Add Slack webhook settings for signed-in users.

    Args:
        app: Dashboard Flask app
        db_manager: DatabaseManager for webhooks
        login_required: Decorator that rejects signed-out requests
        current_user: Callable(session_db) -> signed-in User or None
    """

    def _webhook(session_db):
        user = current_user(session_db)
        return session_db.query(SlackWebhook).filter(SlackWebhook.user_id == user.id).one_or_none()

    @app.route("/api/alerts/slack", methods=["GET"])
    @login_required
    def get_slack_webhook():
        with db_manager.get_session() as session_db:
            webhook = _webhook(session_db)
            return jsonify(webhook.to_dict() if webhook else {"configured": False})

    @app.route("/api/alerts/slack", methods=["PUT"])
    @login_required
    def save_slack_webhook():
        url = str((request.get_json(silent=True) or {}).get("url") or "").strip()
        if not valid_slack_webhook(url):
            return (
                jsonify(
                    {
                        "error": "Paste a Slack incoming webhook URL (https://hooks.slack.com/services/...)"
                    }
                ),
                400,
            )
        try:
            encrypted = encrypt_secret(url)
        except EncryptionError as exc:
            return jsonify({"error": str(exc)}), 500
        with db_manager.get_session() as session_db:
            webhook = _webhook(session_db)
            if webhook is None:
                webhook = SlackWebhook(user_id=current_user(session_db).id)
                session_db.add(webhook)
            webhook.encrypted_url = encrypted
            webhook.url_hint = mask_secret(url)
            webhook.created_at = datetime.utcnow()
            session_db.flush()
            return jsonify(webhook.to_dict())

    @app.route("/api/alerts/slack", methods=["DELETE"])
    @login_required
    def delete_slack_webhook():
        with db_manager.get_session() as session_db:
            webhook = _webhook(session_db)
            if webhook:
                session_db.delete(webhook)
        return jsonify({"configured": False})

    @app.route("/api/alerts/slack/test", methods=["POST"])
    @login_required
    def test_slack_webhook():
        with db_manager.get_session() as session_db:
            webhook = _webhook(session_db)
            if not webhook:
                return jsonify({"error": "Add a Slack webhook first"}), 400
            encrypted = webhook.encrypted_url
        try:
            url = decrypt_secret(encrypted)
        except Exception:
            return jsonify({"error": "The saved webhook can't be read. Paste it again."}), 500
        error = post_to_slack(
            url, "StackSense test message. Budget alerts will post to this channel."
        )
        if error:
            return jsonify({"error": error}), 502
        return jsonify({"sent": True})
