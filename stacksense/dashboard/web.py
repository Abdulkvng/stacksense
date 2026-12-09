"""
Serve the React web app from the dashboard server.

The build is looked up in STACKSENSE_WEB_DIST, then the repo's web/dist (development),
then the copy packaged into stacksense/dashboard/webapp by scripts/build_dist.sh.

When a built frontend is found, the landing, login and dashboard pages return the
single-page app instead of the Jinja templates. Their auth redirects still run first,
and the JSON API and auth routes are unchanged. Without a build, nothing changes.
"""

import os
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.security import safe_join

REPO_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
PACKAGED_DIST = Path(__file__).resolve().parent / "webapp"
SERVER_PREFIXES = ("/api/", "/v1/", "/auth/", "/local/", "/dev/", "/logout", "/metrics")
# A missing fingerprinted asset is a real 404; answering with index.html would hand HTML to a <script>.
NO_FALLBACK_PREFIXES = SERVER_PREFIXES + ("/assets/",)
PAGE_ENDPOINTS = ("root", "dashboard", "login")


def _find_dist(explicit):
    # An explicit directory is used as-is, so a missing build there turns the app off.
    candidates = [Path(explicit)] if explicit else [REPO_DIST, PACKAGED_DIST]
    for dist in candidates:
        if (dist / "index.html").is_file():
            return dist
    return None


def _send_uncached_validators(directory, filename, max_age):
    """
    Send a file without ETag or Last-Modified.

    Deployments such as Vercel give every file the same fixed modification time, so
    Flask's validators (mtime and size) can stay identical across deploys. A browser
    revalidating index.html would then get 304 and keep an old page that points at
    assets which no longer exist.
    """
    response = send_from_directory(
        directory, filename, max_age=max_age, conditional=False, etag=False
    )
    response.headers.pop("Last-Modified", None)
    return response


def attach_web_frontend(app: Flask, auth_options, dist_dir=None) -> bool:
    """
    Route page requests to the built single-page app.

    Args:
        app: Dashboard Flask app
        auth_options: Callable returning which sign-in methods are enabled
        dist_dir: Build directory; defaults to STACKSENSE_WEB_DIST, then web/dist,
            then the packaged webapp

    Returns:
        Whether a build was found and attached
    """
    dist = _find_dist(dist_dir or os.getenv("STACKSENSE_WEB_DIST"))
    if dist is None:
        return False

    def index():
        response = _send_uncached_validators(dist, "index.html", max_age=None)
        response.headers["Cache-Control"] = "no-cache"
        return response

    def serve_app_after(view):
        # Run the original view so its sign-in redirects still apply; only a rendered page is swapped.
        @wraps(view)
        def wrapped(*args, **kwargs):
            result = view(*args, **kwargs)
            if getattr(result, "status_code", 200) in (301, 302, 303, 307, 308):
                return result
            return index()

        return wrapped

    for endpoint in PAGE_ENDPOINTS:
        if endpoint in app.view_functions:
            app.view_functions[endpoint] = serve_app_after(app.view_functions[endpoint])

    @app.route("/api/auth/options")
    def web_auth_options():
        return jsonify(auth_options())

    @app.route("/assets/<path:filename>")
    def web_assets(filename):
        # Vite fingerprints asset names, so they can be cached for good.
        return send_from_directory(dist / "assets", filename, max_age=31536000)

    @app.errorhandler(404)
    def spa_fallback(error):
        if request.method not in ("GET", "HEAD") or request.path.startswith(NO_FALLBACK_PREFIXES):
            return error
        # Files copied from web/public (favicon, product screenshots) are served as-is.
        relative = request.path.lstrip("/")
        file_path = safe_join(str(dist), relative) if relative else None
        if file_path and Path(file_path).is_file():
            return _send_uncached_validators(dist, relative, max_age=3600)
        # Client-side routes such as /pricing and /docs resolve in the browser.
        return index()

    return True
