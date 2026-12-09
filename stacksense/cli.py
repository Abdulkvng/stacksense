"""
StackSense CLI - command-line interface for managing StackSense.
"""

import argparse
import os
import sys
from datetime import datetime
from typing import Any, Dict, Optional

from stacksense import __version__


def main():
    parser = argparse.ArgumentParser(
        prog="stacksense",
        description="StackSense - AI Infrastructure Monitoring CLI",
    )
    parser.add_argument("--version", action="version", version=f"stacksense {__version__}")

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # stacksense dashboard
    dash_parser = subparsers.add_parser("dashboard", help="Launch the monitoring dashboard")
    dash_parser.add_argument("--host", default="127.0.0.1", help="Host to bind to")
    dash_parser.add_argument("--port", type=int, default=5001, help="Port to bind to")
    dash_parser.add_argument("--debug", action="store_true", help="Enable debug mode")
    dash_parser.add_argument("--db-url", default=None, help="Database URL for dashboard data")
    dash_parser.add_argument(
        "--db-path", default=None, help="SQLite database path for dashboard data"
    )
    dash_parser.add_argument(
        "--local-auth",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Force local dashboard sign-in on or off",
    )

    # stacksense gateway
    gateway_parser = subparsers.add_parser(
        "gateway", help="Run a local LLM gateway that tracks every call passing through it"
    )
    gateway_parser.add_argument("--host", default="127.0.0.1", help="Host to bind to")
    gateway_parser.add_argument("--port", type=int, default=4000, help="Port to bind to")
    gateway_parser.add_argument(
        "--openai-upstream",
        default="https://api.openai.com",
        help="Where OpenAI-compatible requests go (any OpenAI-compatible API works)",
    )
    gateway_parser.add_argument(
        "--anthropic-upstream",
        default="https://api.anthropic.com",
        help="Where Anthropic requests (/v1/messages) go",
    )
    gateway_parser.add_argument(
        "--no-usage-injection",
        action="store_true",
        help="Don't add stream_options.include_usage to streaming chat completions",
    )

    # stacksense status
    status_parser = subparsers.add_parser("status", help="Show current metrics summary")
    status_parser.add_argument("--timeframe", default="24h", help="Timeframe to summarize")
    status_parser.add_argument("--project-id", default=None, help="Project ID to display")
    status_parser.add_argument("--environment", default=None, help="Environment to display")
    status_parser.add_argument("--db-url", default=None, help="Database URL for metrics")
    status_parser.add_argument("--db-path", default=None, help="SQLite database path for metrics")
    status_parser.add_argument(
        "--limit", type=int, default=8, help="Recent events to show in the ledger"
    )

    # stacksense anomalies
    anomalies_parser = subparsers.add_parser(
        "anomalies", help="Detect unusual spend, latency, token, and error patterns"
    )
    anomalies_parser.add_argument("--timeframe", default="24h", help="Timeframe to analyze")
    anomalies_parser.add_argument("--project-id", default=None, help="Project ID to display")
    anomalies_parser.add_argument("--environment", default=None, help="Environment to display")
    anomalies_parser.add_argument("--db-url", default=None, help="Database URL for metrics")
    anomalies_parser.add_argument(
        "--db-path", default=None, help="SQLite database path for metrics"
    )
    anomalies_parser.add_argument(
        "--limit", type=int, default=8, help="Anomalies to show in the report"
    )

    # stacksense export
    export_parser = subparsers.add_parser("export", help="Export metrics data")
    export_parser.add_argument("format", choices=["csv", "json"], help="Export format")
    export_parser.add_argument("-o", "--output", required=True, help="Output file path")
    export_parser.add_argument("--limit", type=int, help="Limit number of events")

    # stacksense db
    db_parser = subparsers.add_parser("db", help="Database management")
    db_sub = db_parser.add_subparsers(dest="db_command")
    db_sub.add_parser("init", help="Initialize database tables")
    db_sub.add_parser("health", help="Check database health")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(0)

    if args.command == "dashboard":
        _cmd_dashboard(args)
    elif args.command == "gateway":
        _cmd_gateway(args)
    elif args.command == "status":
        _cmd_status(args)
    elif args.command == "anomalies":
        _cmd_anomalies(args)
    elif args.command == "export":
        _cmd_export(args)
    elif args.command == "db":
        _cmd_db(args)


def _cmd_dashboard(args):
    try:
        from stacksense.dashboard.server import run_server
        from stacksense.database import get_db_manager
        from stacksense.database.connection import DatabaseManager

        print(f"Starting StackSense dashboard on http://{args.host}:{args.port}")
        db_manager = None
        if args.db_path and args.db_url:
            print("Use either --db-path or --db-url, not both")
            sys.exit(1)
        if args.db_path:
            db_manager = DatabaseManager(database_url=f"sqlite:///{args.db_path}")
            db_manager.create_tables()
        elif args.db_url:
            db_manager = DatabaseManager(database_url=args.db_url)
            db_manager.create_tables()
        else:
            db_manager = get_db_manager()

        run_server(
            host=args.host,
            port=args.port,
            debug=args.debug,
            local_auth=args.local_auth,
            db_manager=db_manager,
        )
    except ImportError:
        print('Dashboard requires extra dependencies: pip install "stacksense[dashboard]"')
        sys.exit(1)


def _cmd_gateway(args):
    try:
        import uvicorn

        from stacksense.local_gateway import Gateway
    except ImportError:
        print('Gateway requires extra dependencies: pip install "stacksense[gateway]"')
        sys.exit(1)
    from stacksense import StackSense

    environment = os.getenv("STACKSENSE_ENVIRONMENT") or os.getenv("STACKSENSE_ENV")
    ss = StackSense(environment=environment or "production")
    ss.tracker.keep_events = False
    app = Gateway(
        ss.tracker,
        openai_base_url=args.openai_upstream,
        anthropic_base_url=args.anthropic_upstream,
        inject_stream_usage=not args.no_usage_injection,
    )
    where = "the hosted dashboard" if ss.settings.api_key else "the local database"
    print(f"StackSense gateway on http://{args.host}:{args.port}, recording calls to {where}")
    print(f"  OpenAI base URL:    http://{args.host}:{args.port}/v1")
    print(f"  Anthropic base URL: http://{args.host}:{args.port}")
    try:
        # The upstream's own Date and Server headers are passed through instead.
        uvicorn.run(app, host=args.host, port=args.port, server_header=False, date_header=False)
    finally:
        ss.close()


def _cmd_status(args):
    try:
        report = _collect_status_report(args)
        _render_status_report(report)
    except Exception as exc:
        print(f"Failed to load StackSense metrics: {exc}")
        sys.exit(1)


def _cmd_anomalies(args):
    try:
        report = _collect_status_report(args)
        _render_anomaly_report(report)
    except Exception as exc:
        print(f"Failed to detect StackSense anomalies: {exc}")
        sys.exit(1)


def _collect_status_report(args) -> Dict[str, Any]:
    """Collect status data from the configured StackSense database."""
    if args.db_path and args.db_url:
        raise ValueError("Use either --db-path or --db-url, not both")

    project_id = args.project_id or os.getenv("STACKSENSE_PROJECT_ID") or "default"
    environment = (
        args.environment
        or os.getenv("STACKSENSE_ENVIRONMENT")
        or os.getenv("STACKSENSE_ENV")
        or "production"
    )

    from stacksense.database import get_db_manager
    from stacksense.database.connection import DatabaseManager
    from stacksense.database.models import Event
    from stacksense.analytics.anomaly import detect_anomalies
    from sqlalchemy import Integer, desc, func

    if args.db_path:
        db_manager = DatabaseManager(database_url=f"sqlite:///{args.db_path}")
        db_manager.create_tables()
    elif args.db_url:
        db_manager = DatabaseManager(database_url=args.db_url)
        db_manager.create_tables()
    else:
        db_manager = get_db_manager()

    database_url = getattr(db_manager, "database_url", "") or ""
    now = datetime.utcnow()
    cutoff = None
    if args.timeframe and args.timeframe.lower() not in {"all", "all-time"}:
        cutoff = now - _parse_cli_timeframe(args.timeframe)

    with db_manager.get_session() as session:
        base_filters = [Event.project_id == project_id, Event.environment == environment]
        time_filters = list(base_filters)
        if cutoff is not None:
            time_filters.append(Event.timestamp >= cutoff)

        stats = (
            session.query(
                func.count(Event.id).label("total_calls"),
                func.sum(Event.total_tokens).label("total_tokens"),
                func.sum(Event.cost).label("total_cost"),
                func.avg(Event.latency).label("avg_latency"),
                func.sum(func.cast(~Event.success, Integer)).label("error_count"),
            )
            .filter(*time_filters)
            .first()
        )

        all_time_calls = session.query(func.count(Event.id)).filter(*base_filters).scalar() or 0
        provider_rows = (
            session.query(
                Event.provider,
                func.count(Event.id).label("calls"),
                func.sum(Event.total_tokens).label("tokens"),
                func.sum(Event.cost).label("cost"),
                func.avg(Event.latency).label("avg_latency"),
                func.sum(func.cast(~Event.success, Integer)).label("errors"),
            )
            .filter(*time_filters)
            .group_by(Event.provider)
            .order_by(desc(func.sum(Event.cost)))
            .all()
        )
        model_rows = (
            session.query(
                Event.model,
                Event.provider,
                func.count(Event.id).label("calls"),
                func.sum(Event.total_tokens).label("tokens"),
                func.sum(Event.cost).label("cost"),
            )
            .filter(*time_filters)
            .group_by(Event.model, Event.provider)
            .order_by(desc(func.count(Event.id)))
            .limit(8)
            .all()
        )
        recent_events = [
            event.to_dict()
            for event in (
                session.query(Event)
                .filter(*base_filters)
                .order_by(desc(Event.timestamp))
                .limit(max(1, min(args.limit, 30)))
                .all()
            )
        ]
        anomaly_filters = list(base_filters)
        if cutoff is not None:
            anomaly_filters.append(
                Event.timestamp >= now - (_parse_cli_timeframe(args.timeframe) * 2)
            )
        anomaly_events = [
            event.to_dict()
            for event in (
                session.query(Event).filter(*anomaly_filters).order_by(Event.timestamp).all()
            )
        ]

    total_calls = stats.total_calls or 0
    error_count = stats.error_count or 0
    return {
        "database": _display_database_url(database_url),
        "project_id": project_id,
        "environment": environment,
        "timeframe": args.timeframe,
        "all_time_calls": all_time_calls,
        "summary": {
            "total_calls": total_calls,
            "total_tokens": int(stats.total_tokens or 0),
            "total_cost": float(stats.total_cost or 0.0),
            "avg_latency": float(stats.avg_latency or 0.0),
            "error_rate": (error_count / total_calls * 100) if total_calls else 0.0,
        },
        "providers": [
            {
                "provider": row.provider or "unknown",
                "calls": row.calls or 0,
                "tokens": int(row.tokens or 0),
                "cost": float(row.cost or 0.0),
                "avg_latency": float(row.avg_latency or 0.0),
                "errors": row.errors or 0,
            }
            for row in provider_rows
        ],
        "models": [
            {
                "model": row.model or "unknown",
                "provider": row.provider or "unknown",
                "calls": row.calls or 0,
                "tokens": int(row.tokens or 0),
                "cost": float(row.cost or 0.0),
            }
            for row in model_rows
        ],
        "recent_events": recent_events,
        "anomalies": detect_anomalies(
            anomaly_events,
            timeframe=args.timeframe if cutoff is not None else "30d",
            limit=max(1, min(getattr(args, "limit", 8), 25)),
            now=now,
        ),
    }


def _render_status_report(report: Dict[str, Any]) -> None:
    """Render a Rich CLI report for StackSense status."""
    from rich import box
    from rich.console import Console, Group
    from rich.panel import Panel
    from rich.table import Table

    console = Console()
    summary = report["summary"]

    totals = Table.grid(expand=True)
    totals.add_column(ratio=1)
    totals.add_column(ratio=1)
    totals.add_column(ratio=1)
    totals.add_column(ratio=1)
    totals.add_row(
        _metric_text("Calls", f"{summary['total_calls']:,}"),
        _metric_text("Tokens", f"{summary['total_tokens']:,}"),
        _metric_text("Cost", _format_cli_currency(summary["total_cost"])),
        _metric_text("Avg latency", f"{summary['avg_latency']:.0f}ms"),
    )

    scope = (
        f"[dim]Project[/] [bold]{report['project_id']}[/]   "
        f"[dim]Environment[/] [bold]{report['environment']}[/]   "
        f"[dim]Timeframe[/] [bold]{report['timeframe']}[/]\n"
        f"[dim]Database[/] {report['database']}   "
        f"[dim]All-time matching calls[/] [bold]{report['all_time_calls']:,}[/]"
    )

    provider_table = Table(
        title="Provider visibility",
        box=box.SIMPLE_HEAVY,
        expand=True,
        show_lines=False,
    )
    provider_table.add_column("Provider", style="bold")
    provider_table.add_column("Calls", justify="right")
    provider_table.add_column("Tokens", justify="right")
    provider_table.add_column("Cost", justify="right")
    provider_table.add_column("Avg latency", justify="right")
    provider_table.add_column("Errors", justify="right")
    for provider in report["providers"]:
        provider_table.add_row(
            provider["provider"],
            f"{provider['calls']:,}",
            f"{provider['tokens']:,}",
            _format_cli_currency(provider["cost"]),
            f"{provider['avg_latency']:.0f}ms",
            f"{provider['errors']:,}",
        )
    if not report["providers"]:
        provider_table.add_row("No provider data", "-", "-", "-", "-", "-")

    model_table = Table(title="Model mix", box=box.SIMPLE, expand=True)
    model_table.add_column("Model", style="bold")
    model_table.add_column("Provider")
    model_table.add_column("Calls", justify="right")
    model_table.add_column("Tokens", justify="right")
    model_table.add_column("Cost", justify="right")
    for model in report["models"]:
        model_table.add_row(
            model["model"],
            model["provider"],
            f"{model['calls']:,}",
            f"{model['tokens']:,}",
            _format_cli_currency(model["cost"]),
        )
    if not report["models"]:
        model_table.add_row("No model data", "-", "-", "-", "-")

    anomaly_table = _build_anomaly_table(report["anomalies"])

    event_table = Table(title="Recent event ledger", box=box.SIMPLE, expand=True)
    event_table.add_column("Time")
    event_table.add_column("Provider")
    event_table.add_column("Model")
    event_table.add_column("Tokens", justify="right")
    event_table.add_column("Cost", justify="right")
    event_table.add_column("Latency", justify="right")
    event_table.add_column("Status")
    for event in report["recent_events"]:
        event_table.add_row(
            _format_cli_time(event.get("timestamp")),
            str(event.get("provider") or "unknown"),
            str(event.get("model") or "unknown"),
            f"{event.get('total_tokens', 0):,}",
            _format_cli_currency(float(event.get("cost") or 0.0)),
            f"{float(event.get('latency') or 0.0):.0f}ms",
            "[green]success[/]" if event.get("success", True) else "[red]error[/]",
        )
    if not report["recent_events"]:
        event_table.add_row("No events", "-", "-", "-", "-", "-", "-")

    console.print(
        Panel(
            Group(scope, totals, anomaly_table, provider_table, model_table, event_table),
            title="[bold]StackSense Metrics[/]",
            subtitle=f"visibility for {report['project_id']}",
            border_style="blue",
            padding=(1, 2),
        )
    )


def _render_anomaly_report(report: Dict[str, Any]) -> None:
    """Render a focused CLI anomaly report."""
    from rich import box
    from rich.console import Console, Group
    from rich.panel import Panel

    console = Console()
    anomaly_data = report["anomalies"]
    scope = (
        f"[dim]Project[/] [bold]{report['project_id']}[/]   "
        f"[dim]Environment[/] [bold]{report['environment']}[/]   "
        f"[dim]Timeframe[/] [bold]{anomaly_data['timeframe']}[/]\n"
        f"[dim]Current events[/] [bold]{anomaly_data['current_events']:,}[/]   "
        f"[dim]Baseline events[/] [bold]{anomaly_data['baseline_events']:,}[/]   "
        f"[dim]Status[/] [bold]{anomaly_data['status']}[/]"
    )
    console.print(
        Panel(
            Group(scope, _build_anomaly_table(anomaly_data, box_style=box.SIMPLE_HEAVY)),
            title="[bold]StackSense Anomaly Detection[/]",
            subtitle=f"visibility for {report['project_id']}",
            border_style="yellow" if anomaly_data["anomalies"] else "green",
            padding=(1, 2),
        )
    )


def _build_anomaly_table(anomaly_data: Dict[str, Any], box_style=None):
    from rich import box
    from rich.table import Table

    table = Table(
        title=f"Anomaly watch ({anomaly_data.get('status', 'clear')})",
        box=box_style or box.SIMPLE,
        expand=True,
        show_lines=False,
    )
    table.add_column("Severity", style="bold")
    table.add_column("Metric")
    table.add_column("Signal")
    table.add_column("Value", justify="right")
    table.add_column("Baseline", justify="right")

    anomalies = anomaly_data.get("anomalies", [])
    if not anomalies:
        table.add_row("clear", "-", "No unusual patterns detected", "-", "-")
        return table

    for item in anomalies:
        severity_style = "red" if item["severity"] == "critical" else "yellow"
        table.add_row(
            f"[{severity_style}]{item['severity']}[/]",
            str(item.get("metric") or "-"),
            str(item.get("title") or item.get("description") or "-"),
            _format_anomaly_value(item.get("metric"), float(item.get("value") or 0.0)),
            _format_anomaly_value(item.get("metric"), float(item.get("baseline") or 0.0)),
        )

    return table


def _metric_text(label: str, value: str):
    from rich.text import Text

    text = Text()
    text.append(f"{label}\n", style="dim")
    text.append(value, style="bold")
    return text


def _parse_cli_timeframe(timeframe: str):
    from datetime import timedelta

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


def _format_cli_currency(value: float) -> str:
    if 0 < value < 0.01:
        return f"${value:.6f}"
    return f"${value:.2f}"


def _format_anomaly_value(metric: Optional[str], value: float) -> str:
    if metric == "cost":
        return _format_cli_currency(value)
    if metric == "latency":
        return f"{value:.0f}ms"
    if metric == "tokens":
        return f"{value:,.0f}"
    if metric == "error_rate":
        return f"{value:.1f}%"
    return f"{value:.2f}"


def _format_cli_time(timestamp: Optional[str]) -> str:
    if not timestamp:
        return "-"
    try:
        value = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        return value.strftime("%b %d %H:%M")
    except ValueError:
        return str(timestamp)


def _display_database_url(database_url: str) -> str:
    if database_url.startswith("sqlite:///"):
        return database_url.replace("sqlite:///", "", 1)
    if "@" in database_url:
        return database_url.split("@", 1)[1]
    return database_url or "default"


def _cmd_export(args):
    from stacksense import StackSense
    from stacksense.exporters import Exporter

    ss = StackSense()
    exporter = Exporter(ss.tracker)

    if args.format == "csv":
        exporter.to_csv(args.output, from_db=True, limit=args.limit)
    elif args.format == "json":
        exporter.to_json(args.output, from_db=True, limit=args.limit)

    print(f"Exported to {args.output}")


def _cmd_db(args):
    if args.db_command == "init":
        from stacksense.database.connection import get_db_manager

        db = get_db_manager(create_tables=True)
        print("Database tables created successfully")

    elif args.db_command == "health":
        from stacksense.database.connection import get_db_manager

        db = get_db_manager(create_tables=False)
        if db.health_check():
            print("Database is healthy")
        else:
            print("Database health check failed")
            sys.exit(1)

    else:
        print("Usage: stacksense db {init|health}")


if __name__ == "__main__":
    main()
