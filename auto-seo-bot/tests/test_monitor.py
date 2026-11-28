"""Hourly website watch, tested against a fake website."""
import asyncio

import httpx
import pytest

from app import db, monitor, notify

GOOD_HOME = ('<html><head><title>Kriyon Softworks</title>'
             '<meta name="description" content="Odoo ERP partner"></head><body>Hi</body></html>')


class FakeSite:
    def __init__(self):
        self.home = GOOD_HOME
        self.status = 200
        self.robots = "User-agent: *\nDisallow: /web/login\n"
        self.headers = {}

    def handler(self, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=self.robots)
        if self.status == 0:
            raise httpx.ConnectError("down")
        return httpx.Response(self.status, text=self.home, headers=self.headers)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SEO_BOT_DB", str(tmp_path / "m.db"))
    monkeypatch.setenv("SEO_BOT_SITE", "https://www.example.com")
    monkeypatch.delenv("SEO_MONITOR_URLS", raising=False)
    db.init()
    sent = []
    monkeypatch.setattr(notify, "send_email", lambda subject, body: sent.append((subject, body)) or True)
    monkeypatch.setattr(monitor, "cert_days_left", lambda host, port=443: 60.0)
    site = FakeSite()

    def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(site.handler), follow_redirects=True)
        return asyncio.run(monitor.run(client, server=False))

    return site, run, sent


def test_healthy_site_sends_no_email(env):
    site, run, sent = env
    summary = run()
    assert all(ok for ok, _ in summary["results"].values())
    assert set(summary["results"]) == {"site_up", "indexable", "robots", "robots_sitemap", "homepage_seo", "https_cert"}
    assert sent == []


def test_problem_emails_once_then_reminds_then_fixed(env):
    site, run, sent = env
    run()
    site.status = 500
    run()
    assert len(sent) == 1 and "Website is online" in sent[0][0] and "HTTP 500" in sent[0][1]
    run()                                   # an hour later, still down: no new email
    assert len(sent) == 1
    with db.connect() as c:                 # pretend the last alert was 25 hours ago
        c.execute("UPDATE monitor_checks SET alerted_at = '2000-01-01 00:00 UTC' WHERE name = 'site_up'")
    run()
    assert len(sent) == 2 and "STILL A PROBLEM" in sent[1][1]
    site.status = 200
    run()
    assert len(sent) == 3 and sent[2][0].startswith("✅") and "FIXED" in sent[2][1]


def test_site_unreachable(env):
    site, run, sent = env
    site.status = 0
    summary = run()
    assert summary["results"]["site_up"][0] is False and "no response" in summary["results"]["site_up"][1]


@pytest.mark.parametrize("change,check", [
    (lambda s: setattr(s, "home", GOOD_HOME.replace("</head>", '<meta name="robots" content="noindex"></head>')), "indexable"),
    (lambda s: s.headers.update({"X-Robots-Tag": "noindex"}), "indexable"),
    (lambda s: setattr(s, "robots", "User-agent: *\nDisallow: /\n"), "robots"),
    (lambda s: setattr(s, "home", "<html><head></head><body>x</body></html>"), "homepage_seo"),
    (lambda s: setattr(s, "robots", "\n\nUser-agent: *\nSitemap: /sitemap.xml\n"), "robots_sitemap"),  # live site
])
def test_detects_seo_disasters(env, change, check):
    site, run, sent = env
    change(site)
    summary = run()
    assert summary["results"][check][0] is False
    assert len(sent) == 1


def test_robots_blocking_only_other_bots_is_fine(env):
    site, run, sent = env
    site.robots = "User-agent: BadBot\nDisallow: /\n\nUser-agent: *\nDisallow: /web/login\n"
    assert run()["results"]["robots"][0] is True


def test_certificate_expiring_soon(env, monkeypatch):
    site, run, sent = env
    monkeypatch.setattr(monitor, "cert_days_left", lambda host, port=443: 5.0)
    summary = run()
    assert summary["results"]["https_cert"] == (False, "HTTPS certificate expires in 5 days.")


def test_dashboard_check_now(env, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    site, run, sent = env
    run()  # store a result
    with TestClient(app) as c:
        page = c.get("/autopilot").text
        assert "Website &amp; server watch" in page and "Disk:" in page and "Website is online" in page and "All pages load normally." in page


def test_known_issue_gets_no_reminders_but_fix_is_reported(env, monkeypatch):
    site, run, sent = env
    monkeypatch.setenv("SEO_MONITOR_KNOWN_ISSUES", "robots_sitemap")
    site.robots = "User-agent: *\nSitemap: /sitemap.xml\n"
    summary = run()
    assert summary["results"]["robots_sitemap"][0] is False
    assert summary["results"]["robots"][0] is True          # the important check is separate
    assert sent == []                                       # known issue: no email
    with db.connect() as c:
        c.execute("UPDATE monitor_checks SET alerted_at = '2000-01-01 00:00 UTC'")
    run()
    assert sent == []                                       # ...and no 24-hour reminder
    assert "known issue" in db.monitor_state()["robots_sitemap"]["detail"]
    site.robots = "User-agent: *\nSitemap: https://www.example.com/sitemap.xml\n"
    run()
    assert len(sent) == 1 and sent[0][0].startswith("✅")  # Odoo fixed it: you're told


def test_known_issue_never_hides_blocking_the_whole_site(env, monkeypatch):
    site, run, sent = env
    monkeypatch.setenv("SEO_MONITOR_KNOWN_ISSUES", "robots_sitemap")
    site.robots = "User-agent: *\nDisallow: /\nSitemap: /sitemap.xml\n"
    run()
    assert len(sent) == 1 and "robots.txt allows Google" in sent[0][0]
