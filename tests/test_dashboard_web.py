"""
Tests for serving the built web app from the dashboard server.
"""

import pytest

from stacksense.dashboard.server import create_app

INDEX = b"<!doctype html><div id='root'></div>"


@pytest.fixture
def web_dist(monkeypatch, tmp_path):
    for name in (
        "STACKSENSE_DEV_MODE",
        "STACKSENSE_GOOGLE_CLIENT_ID",
        "STACKSENSE_GOOGLE_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_bytes(INDEX)
    (tmp_path / "assets" / "app.js").write_text("console.log('ok')")
    (tmp_path / "shots").mkdir()
    (tmp_path / "shots" / "overview.png").write_bytes(b"png")
    monkeypatch.setenv("STACKSENSE_WEB_DIST", str(tmp_path))
    return tmp_path


def test_pages_serve_the_web_app(web_dist, temp_db):
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    for path in ("/", "/login", "/pricing", "/docs"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.data == INDEX, path

    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "max-age=31536000" in asset.headers["Cache-Control"]
    assert client.get("/shots/overview.png").data == b"png"
    assert client.get("/shots/../../etc/passwd").data != b"png"


def test_dashboard_still_requires_sign_in(web_dist, temp_db):
    client = create_app(db_manager=temp_db, local_auth=False).test_client()

    response = client.get("/dashboard/requests")

    assert response.status_code == 302
    assert response.headers["Location"] == "/login"


def test_signed_in_dashboard_serves_the_web_app(web_dist, temp_db):
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    response = client.get("/dashboard", follow_redirects=True)

    assert response.status_code == 200
    assert response.data == INDEX
    assert client.get("/api/me").status_code == 200


def test_unknown_api_paths_still_404(web_dist, temp_db):
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    assert client.get("/api/does-not-exist").status_code == 404


def test_auth_options_report_enabled_methods(web_dist, temp_db):
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    assert client.get("/api/auth/options").get_json() == {
        "google": False,
        "local": True,
        "dev": False,
    }


def test_a_new_deploy_is_never_answered_with_304(web_dist, temp_db):
    # Vercel gives every file the same mtime, so mtime-based validators would survive a deploy.
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    for path in ("/", "/shots/overview.png"):
        first = client.get(path)
        assert "ETag" not in first.headers, path
        assert "Last-Modified" not in first.headers, path
        again = client.get(path, headers={"If-Modified-Since": "Sat, 20 Oct 2018 01:46:40 GMT"})
        assert again.status_code == 200, path


def test_missing_assets_404_instead_of_returning_the_page(web_dist, temp_db):
    client = create_app(db_manager=temp_db, local_auth=True).test_client()

    response = client.get("/assets/index-from-an-old-deploy.js")

    assert response.status_code == 404
    assert response.data != INDEX
