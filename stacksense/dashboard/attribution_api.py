"""
Dashboard API for attribution: AI cost per customer (or any tag) this month, its
projection and change, and margin against revenue the user enters.
"""

import calendar
import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta

from flask import Flask, Response, jsonify, request

from stacksense.analytics.forecast import month_start
from stacksense.database.models import CustomerRevenue, Event

MAX_EVENTS = 200_000
UNTAGGED = "(untagged)"


def register_attribution_routes(app: Flask, db_manager, login_required, current_user, apply_scope):
    """
    Add attribution endpoints.

    Args:
        app: Dashboard Flask app
        db_manager: DatabaseManager for events and revenue
        login_required: Decorator that rejects signed-out requests
        current_user: Callable(session_db) -> signed-in User or None
        apply_scope: Callable(query) -> Event query filtered to owner/project/environment
    """

    def _report(key: str, now: datetime):
        this_month = month_start(now)
        last_month = (this_month - timedelta(days=1)).replace(day=1)
        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            if not user:
                return None
            # Tags sit in JSON metadata, which SQLite and PostgreSQL query differently,
            # so rows are grouped here, newest first, with a cap.
            rows = (
                apply_scope(
                    session_db.query(Event.timestamp, Event.metadata_, Event.cost).filter(
                        Event.timestamp >= last_month, Event.event_type == "api_call"
                    )
                )
                .order_by(Event.timestamp.desc())
                .limit(MAX_EVENTS)
                .all()
            )
            revenue = {
                r.tag_value: r.monthly_revenue
                for r in session_db.query(CustomerRevenue).filter(
                    CustomerRevenue.user_id == user.id, CustomerRevenue.tag_key == key
                )
            }

        keys = set()
        groups = defaultdict(lambda: {"cost": 0.0, "calls": 0, "last_month": 0.0})
        for timestamp, metadata, cost in rows:
            tags = (metadata or {}).get("tags") or {}
            tags = tags if isinstance(tags, dict) else {}
            keys.update(tags)
            group = groups[str(tags[key]) if key in tags else UNTAGGED]
            if timestamp >= this_month:
                group["cost"] += float(cost or 0)
                group["calls"] += 1
            else:
                group["last_month"] += float(cost or 0)

        days_in_month = calendar.monthrange(now.year, now.month)[1]
        elapsed = (now - this_month).total_seconds() / 86400
        scale = days_in_month / max(elapsed, 1)  # a few hours in, don't multiply by 100
        total = sum(g["cost"] for g in groups.values())
        customers = []
        for value, group in groups.items():
            projected = group["cost"] * scale
            row = {
                "value": value,
                "cost": round(group["cost"], 6),
                "calls": group["calls"],
                "cost_per_call": group["cost"] / group["calls"] if group["calls"] else 0.0,
                "projected": round(projected, 6),
                "last_month": round(group["last_month"], 6),
                "share": group["cost"] / total if total else 0.0,
                "revenue": revenue.get(value),
                "margin": None,
            }
            if row["revenue"]:
                row["margin"] = (row["revenue"] - projected) / row["revenue"]
            customers.append(row)
        customers.sort(key=lambda row: row["cost"], reverse=True)
        untagged = groups[UNTAGGED]["cost"] if UNTAGGED in groups else 0.0
        return {
            "key": key,
            "keys": sorted(keys),
            "month": this_month.strftime("%Y-%m"),
            "days_elapsed": round(elapsed, 1),
            "days_in_month": days_in_month,
            "total": round(total, 6),
            "tagged_share": (total - untagged) / total if total else 0.0,
            "truncated": len(rows) == MAX_EVENTS,
            "customers": customers,
        }

    def _key():
        return (request.args.get("key") or "customer").strip()[:120] or "customer"

    @app.route("/api/attribution")
    @login_required
    def get_attribution():
        report = _report(_key(), datetime.utcnow())
        if report is None:
            return jsonify({"error": "Session expired"}), 401
        return jsonify(report)

    @app.route("/api/attribution.csv")
    @login_required
    def get_attribution_csv():
        report = _report(_key(), datetime.utcnow())
        if report is None:
            return jsonify({"error": "Session expired"}), 401
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                report["key"],
                "month_to_date_usd",
                "projected_usd",
                "last_month_usd",
                "calls",
                "monthly_revenue_usd",
                "margin_pct",
            ]
        )
        for row in report["customers"]:
            margin = "" if row["margin"] is None else f"{row['margin'] * 100:.1f}"
            writer.writerow(
                [
                    row["value"],
                    f"{row['cost']:.4f}",
                    f"{row['projected']:.4f}",
                    f"{row['last_month']:.4f}",
                    row["calls"],
                    row["revenue"] or "",
                    margin,
                ]
            )
        filename = f"stacksense-{report['key']}-{report['month']}.csv"
        return Response(
            out.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.route("/api/attribution/revenue", methods=["PUT"])
    @login_required
    def set_revenue():
        payload = request.get_json(silent=True) or {}
        key = str(payload.get("key") or "").strip()[:120]
        value = str(payload.get("value") or "").strip()[:255]
        amount = payload.get("monthly_revenue")
        if not key or not value or value == UNTAGGED:
            return jsonify({"error": "A tag key and value are required."}), 400
        try:
            amount = None if amount in (None, "") else float(amount)
        except (TypeError, ValueError):
            return jsonify({"error": "Revenue must be a number."}), 400
        if amount is not None and amount < 0:
            return jsonify({"error": "Revenue can't be negative."}), 400

        with db_manager.get_session() as session_db:
            user = current_user(session_db)
            if not user:
                return jsonify({"error": "Session expired"}), 401
            existing = (
                session_db.query(CustomerRevenue)
                .filter_by(user_id=user.id, tag_key=key, tag_value=value)
                .one_or_none()
            )
            if amount is None:  # clearing the field removes the entry
                if existing:
                    session_db.delete(existing)
            elif existing:
                existing.monthly_revenue = amount
            else:
                session_db.add(
                    CustomerRevenue(
                        user_id=user.id, tag_key=key, tag_value=value, monthly_revenue=amount
                    )
                )
        return jsonify({"key": key, "value": value, "monthly_revenue": amount})
