"""Vercel entrypoint for the StackSense Flask dashboard."""

import os

from werkzeug.middleware.proxy_fix import ProxyFix

if os.getenv("SENTRY_DSN"):
    import logging

    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    environment = os.getenv("VERCEL_ENV", "development")
    # The Flask integration is picked up automatically.
    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        environment=environment,
        release=os.getenv("VERCEL_GIT_COMMIT_SHA") or os.getenv("VERCEL_DEPLOYMENT_ID"),
        traces_sample_rate=0.1 if environment == "production" else 1.0,
        # Keep IP addresses and request bodies (customers' usage events) out of Sentry.
        data_collection={"user_info": False, "http_bodies": []},
        # Warnings and errors only; info logs are noisy and can name accounts.
        integrations=[LoggingIntegration(level=logging.WARNING)],
    )

from stacksense.dashboard.server import create_app


app = create_app()
# Vercel terminates TLS at its edge; trust its forwarded scheme and host so
# url_for(..., _external=True) builds https:// callback URLs for Google sign-in.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
