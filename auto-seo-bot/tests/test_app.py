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
    monkeypatch.delenv("SEO_BOT_AI", raising=False)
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
    assert "No AI configured" in r.text


def test_content_without_key_shows_error(client):
    r = client.post("/content", data={"keyword": "seo"})
    assert "No AI configured" in r.text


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


FAKE_PLAN = {
    "summary": "Your site is new and missing basics.",
    "biggest_problem": "No HTTPS.",
    "steps": [{"priority": 1, "title": "Turn on HTTPS", "why": "Trust", "how": ["Ask host for SSL"],
               "who": "Hosting company", "time_needed": "1 day", "impact": "high", "pages": []}],
    "quick_wins": ["Add alt text to the team photo"],
    "content_ideas": [{"keyword": "app development cost", "title": "How much does an app cost?", "reason": "People search it"}],
    "keywords_to_track": ["software company pune"],
    "this_month": ["Week 1: fix HTTPS"],
}


def test_action_plan_flow(client, site_url, monkeypatch):
    from app import ai
    client.post("/audit", data={"url": site_url, "max_pages": 10})

    assert "Tell me what to do" in client.get("/audit/1").text

    # No Claude key: the free rule-based plan is used.
    r = client.post("/audit/1/plan", data={"language": "English"})
    assert "Your basic SEO action plan is ready" in r.text
    assert "Basic plan · free" in r.text
    assert "Turn on HTTPS" in r.text and "Fix or redirect error pages" in r.text
    assert "How to fix:" in r.text  # beginner help works without any key
    plan = client.get("/audit/1/export.json").json()["action_plan"]
    assert plan["source"] == "basic"
    assert plan["steps"][0]["impact"] == "high"
    assert len(plan["this_month"]) == 4

    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")

    seen = {}
    async def fake_plan(report, language):
        seen["language"] = language
        return FAKE_PLAN
    monkeypatch.setattr(ai, "action_plan", fake_plan)
    r = client.post("/audit/1/plan", data={"language": "Hindi"})
    assert seen["language"] == "Hindi"
    assert "AI plan" in r.text and "Turn on HTTPS" in r.text
    assert "How much does an app cost?" in r.text
    assert client.get("/audit/1/export.json").json()["action_plan"]["biggest_problem"] == "No HTTPS."
    assert 'value="app development cost"' not in client.get("/content").text
    assert 'value="app development cost"' in client.get("/content?keyword=app development cost").text


def test_respects_robots_and_groups_links(client, site_url):
    client.post("/audit", data={"url": site_url, "max_pages": 10})
    data = client.get("/audit/1/export.json").json()["report"]
    urls = {p["url"] for p in data["pages"]}
    assert site_url + "private/secret.html" not in urls
    assert data["skipped_by_robots"] == [site_url + "private/secret.html"]

    issues = data["all_issues"]
    broken = [i for i in issues if i["code"] == "broken_link"]
    assert len(broken) == 1 and "found on 2 pages" in broken[0]["message"]
    # An unreachable outside link is a gentle notice, not a "broken link".
    unchecked = [i for i in issues if i["code"] == "unchecked_links"]
    assert len(unchecked) == 1 and unchecked[0]["severity"] == "info"
    assert "127.0.0.1:1/down" in unchecked[0]["message"]
    assert "skipped (blocked by your robots.txt" in client.get("/audit/1").text


def test_copy_for_claude_ai_prompts(client, site_url):
    import html as _html
    client.post("/audit", data={"url": site_url, "max_pages": 10})
    page = _html.unescape(client.get("/audit/1").text)
    assert "Copy plan request for Claude.ai" in page
    assert "Copy meta-tag request for Claude.ai" in page  # shown because no API key
    assert "Write the plan in: [[LANGUAGE]]" in page
    assert "https://claude.ai/new" in page
    # The request carries the real audit data.
    assert site_url + "blog/post.html" in page and "Missing meta description" in page

    content = _html.unescape(client.get("/content").text)
    assert "Copy article request for Claude.ai" in content and "Primary keyword: [[KEYWORD]]" in content
    assert "Generate article</button>" not in content  # no API key: only the free option


def test_prompt_builders():
    from app.prompts import LANGUAGE_MARKER, meta_prompt, plan_prompt
    report = {"url": "https://x.com/", "score": 50, "counts": {}, "site_issues": [{"message": "No sitemap.xml found"}],
              "pages": [{"url": "https://x.com/", "status": 200, "title": "T", "meta_description": "", "h1": [],
                         "word_count": 5, "issues": [{"message": "Missing meta description"}], "text_excerpt": "We build apps"}]}
    p = plan_prompt(report)
    assert LANGUAGE_MARKER in p and "No sitemap.xml found" in p and "## Quick wins" in p
    m = meta_prompt(report)
    assert "We build apps" in m and "application/ld+json" in m


def test_follows_redirect_before_auditing(client, site_url):
    """Typing an address that redirects (http://site.com -> https://www.site.com)
    must audit the final address: its robots.txt, sitemap and scheme."""
    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(301)
            self.send_header("Location", site_url.rstrip("/") + self.path)
            self.end_headers()
        do_HEAD = do_GET
        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        old = f"http://127.0.0.1:{server.server_address[1]}/"
        client.post("/audit", data={"url": old, "max_pages": 10})
    finally:
        server.shutdown()
    data = client.get("/audit/1/export.json").json()["report"]
    assert data["url"] == site_url
    assert {p["url"] for p in data["pages"]} >= {site_url, site_url + "blog/post.html"}
    assert data["skipped_by_robots"] == [site_url + "private/secret.html"]  # final site's robots.txt used
    assert data["sitemap_found"] is True


def test_login_required_when_password_set(client, monkeypatch):
    monkeypatch.setenv("SEO_BOT_USER", "rutvik")
    monkeypatch.setenv("SEO_BOT_PASSWORD", "correct horse")
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("rutvik", "wrong")).status_code == 401
    assert client.get("/", auth=("someone", "correct horse")).status_code == 401
    assert client.post("/autopilot/run", data={"mode": "apply"}).status_code == 401  # can't trigger changes
    assert client.get("/", auth=("rutvik", "correct horse")).status_code == 200
    assert client.get("/healthz").status_code == 200  # uptime checks still work
