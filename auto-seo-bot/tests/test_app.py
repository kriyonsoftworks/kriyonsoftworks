import functools
import http.server
import threading

import pytest
from fastapi.testclient import TestClient

SITE = __file__.rsplit("/", 1)[0] + "/site"


@pytest.fixture(scope="module")
def site_url():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=SITE)
    handler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SEO_BOT_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("SERPAPI_KEY", raising=False)
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_full_audit_flow(client, site_url):
    r = client.post("/audit", data={"url": site_url, "max_pages": 10})
    assert r.status_code == 200 and "/audit/1" in str(r.url)
    html = r.text
    assert "Not served over HTTPS" in html or "not served over HTTPS" in html
    assert "1 of 2 images missing alt text" in html
    assert "missing.html" in html  # broken internal link detected
    assert "Missing meta description" in html  # blog post

    data = client.get("/audit/1/export.json").json()
    urls = {p["url"] for p in data["report"]["pages"]}
    assert site_url + "blog/post.html" in urls
    assert data["report"]["sitemap_found"] is True

    home = client.get("/")
    assert site_url in home.text


def test_ai_meta_without_key_shows_error(client, site_url):
    client.post("/audit", data={"url": site_url, "max_pages": 3})
    r = client.post("/audit/1/meta")
    assert "ANTHROPIC_API_KEY is not set" in r.text


def test_content_without_key_shows_error(client):
    r = client.post("/content", data={"keyword": "seo"})
    assert "ANTHROPIC_API_KEY is not set" in r.text


def test_rank_keywords_crud(client):
    r = client.post("/ranks/add", data={"keywords": "a\nb\n", "domain": "https://www.kriyon.com", "country": "in"})
    assert "Added 2 keyword(s)" in r.text and "kriyon.com" in r.text
    r = client.post("/ranks/check")
    assert "SERPAPI_KEY is not set" in r.text
    r = client.post("/ranks/1/delete")
    assert r.status_code == 200


def test_api_audit(client, site_url):
    r = client.post("/api/audit", json={"url": site_url, "max_pages": 5})
    body = r.json()
    assert 0 <= body["score"] <= 100 and body["counts"]["critical"] >= 1


def test_health(client):
    assert client.get("/healthz").json() == {"ok": True, "ai": False, "rank_tracking": False}
