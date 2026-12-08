"""Vercel entrypoint for the StackSense Flask dashboard."""

import os

from werkzeug.middleware.proxy_fix import ProxyFix

if os.getenv("SENTRY_DSN"):
    import sentry_sdk

    # Errors only; the Flask integration is picked up automatically.
    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        environment=os.getenv("VERCEL_ENV", "production"),
        release=os.getenv("VERCEL_GIT_COMMIT_SHA") or os.getenv("VERCEL_DEPLOYMENT_ID"),
        send_default_pii=False,
    )

from stacksense.dashboard.server import create_app


app = create_app()
# Vercel terminates TLS at its edge; trust its forwarded scheme and host so
# url_for(..., _external=True) builds https:// callback URLs for Google sign-in.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
