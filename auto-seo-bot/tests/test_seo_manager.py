"""SEO manager: Google Search Console analysis, auto-publishing and the weekly report."""
import asyncio
import json

import httpx
import pytest

from app import autopilot, db, notify, search_console as gsc, seo_manager
from app.search_console import Row

from .test_app import site_url  # noqa: F401  (fixture)
from .test_autopilot import env  # noqa: F401  (fixture)


# Analysis ------------------------------------------------------------------------------------
def test_low_ctr_pages():
    rows = [Row(["/a"], 2, 200, 0.01, 3.2),    # page 1, 1% clicks: expected ~11% -> needs work
            Row(["/b"], 30, 200, 0.15, 3.0),   # healthy
            Row(["/c"], 0, 20, 0.0, 2.0),      # too little data
            Row(["/d"], 1, 500, 0.002, 15.0)]  # not on page 1
    assert [r.keys[0] for r in gsc.low_ctr_pages(rows)] == ["/a"]


def test_striking_distance_and_topics_and_queries():
    pq = [Row(["https://x.com/odoo", "odoo partner india"], 1, 80, 0.01, 11.0),
          Row(["https://x.com/odoo", "odoo"], 0, 300, 0.0, 35.0),
          Row(["https://x.com/", "kriyon"], 10, 40, 0.25, 1.0)]
    assert [r.keys[1] for r in gsc.striking_distance(pq)] == ["odoo partner india"]
    assert gsc.queries_for_page(pq, "https://x.com/odoo") == ["odoo", "odoo partner india"]
    q = [Row(["odoo for logistics"], 0, 50, 0, 42.0), Row(["odoo"], 0, 900, 0, 50.0),  # 1 word: too broad
         Row(["kriyon softworks"], 9, 30, 0.3, 1.0)]
    assert gsc.article_topics(q) == ["odoo for logistics"]


def test_query_calls_google_correctly(monkeypatch):
    monkeypatch.setenv("GSC_SITE_URL", "https://www.kriyonsoftworks.com/")
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"rows": [{"keys": ["/x"], "clicks": 3, "impressions": 90,
                                                    "ctr": 0.033, "position": 6.1}]})

    rows = asyncio.run(gsc.query(["page"], transport=httpx.MockTransport(handler), token="tok"))
    assert rows == [Row(["/x"], 3, 90, 0.033, 6.1)]
    assert "sites/https%3A%2F%2Fwww.kriyonsoftworks.com%2F/searchAnalytics/query" in seen["url"]
    assert seen["auth"] == "Bearer tok" and seen["body"]["dimensions"] == ["page"]

    no_access = httpx.MockTransport(lambda r: httpx.Response(403, json={}))
    with pytest.raises(gsc.GSCError, match="Users and permissions"):
        asyncio.run(gsc.query(["page"], transport=no_access, token="tok"))


def test_task_of_the_week_rotates():
    from datetime import date
    tasks = {seo_manager.task_of_the_week(date(2026, 1, 5) + __import__("datetime").timedelta(weeks=w))
             for w in range(len(seo_manager.TASKS))}
    assert len(tasks) == len(seo_manager.TASKS)


# Full runs against the fake Odoo + local site ----------------------------------------------------
def backdate_drafts(days):
    with db.connect() as c:
        c.execute("UPDATE autopilot_changes SET created_at = datetime('now', ?) WHERE kind = 'blog_draft'",
                  (f"-{days} days",))
        # keep the stored format
        c.execute("UPDATE autopilot_changes SET created_at = strftime('%Y-%m-%d %H:%M UTC', created_at)"
                  " WHERE kind = 'blog_draft'")


def test_draft_published_after_3_days_unless_deleted(env):
    fake, odoo, _ = env
    db.queue_keyword("odoo implementation steps")
    db.queue_keyword("odoo for manufacturing")
    first = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))
    draft = next(c for c in db.run_changes(first) if c["kind"] == "blog_draft")
    assert "PUBLISHED AUTOMATICALLY" in draft["note"]
    post_id = json.loads(draft["target"])["id"]

    # Next day: not due yet.
    second = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert not any(c["kind"] == "blog_publish" for c in db.run_changes(second))
    assert fake.posts[post_id]["is_published"] is False

    # 4 days later: published.
    backdate_drafts(4)
    third = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    pub = next(c for c in db.run_changes(third) if c["kind"] == "blog_publish")
    assert pub["status"] == "applied" and fake.posts[post_id]["is_published"] is True
    # Not published twice.
    fourth = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert not any(c["kind"] == "blog_publish" for c in db.run_changes(fourth))
    # Undo = unpublish.
    assert asyncio.run(autopilot.undo(pub["id"], odoo=odoo)) == "Undone."
    assert fake.posts[post_id]["is_published"] is False


def test_deleted_draft_counts_as_rejected(env):
    fake, odoo, _ = env
    db.queue_keyword("odoo for logistics")
    first = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))
    post_id = json.loads(next(c for c in db.run_changes(first) if c["kind"] == "blog_draft")["target"])["id"]
    del fake.posts[post_id]          # the owner deleted the draft in Odoo
    backdate_drafts(4)
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    pub = next(c for c in db.run_changes(run_id) if c["kind"] == "blog_publish")
    assert pub["status"] == "skipped" and "rejected" in pub["note"]


def test_publishing_can_be_turned_off(env, monkeypatch):
    fake, odoo, _ = env
    monkeypatch.setenv("AUTOPILOT_PUBLISH_AFTER_DAYS", "0")
    db.queue_keyword("odoo hr attendance")
    first = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))
    assert "Review and publish it" in next(c for c in db.run_changes(first) if c["kind"] == "blog_draft")["note"]
    backdate_drafts(30)
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert not any(c["kind"] == "blog_publish" for c in db.run_changes(run_id))


def test_google_data_drives_title_rewrites_topics_and_report(env, monkeypatch):
    fake, odoo, site = env
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("GSC_SITE_URL", site)
    calls = []

    async def fake_query(dimensions, days=28, row_limit=1000, end_offset=3, transport=None, token=None):
        calls.append(tuple(dimensions))
        if dimensions == ["page"]:
            return [Row([site], 2, 250, 0.008, 2.6)]   # homepage: page 1 but almost no clicks
        if dimensions == ["page", "query"]:
            return [Row([site, "custom software development company"], 1, 120, 0.008, 2.4),
                    Row([site + "blog/post.html", "odoo partner india"], 0, 60, 0, 12.0)]
        if dimensions == ["query"]:
            return [Row(["odoo for logistics companies"], 0, 40, 0, 38.0)]
        if dimensions == ["date"]:
            return [Row(["2026-11-20"], 5 if end_offset == 3 else 3, 300, 0.02, 14.0)]
        raise AssertionError(dimensions)

    monkeypatch.setattr(gsc, "query", fake_query)
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    changes = db.run_changes(run_id)
    home_meta = [c for c in changes if c["page"] == site and c["kind"].startswith("meta_")]
    assert home_meta and all(c["status"] == "applied" for c in home_meta)
    assert "Google data" in home_meta[0]["note"] and "custom software development company" in home_meta[0]["note"]
    assert db.next_keyword()["keyword"] == "odoo for logistics companies"   # topic found in Google data

    insights = json.loads(db.get_run(run_id)["insights"])
    assert insights["near_page_one"][0]["search"] == "odoo partner india"
    assert insights["google"]["now"]["clicks"] == 5 and insights["google"]["before"]["clicks"] == 3
    body = notify.build_report(run_id)[1]
    assert "YOUR TASK THIS WEEK" in body and "5 clicks (before: 3) ▲ better" in body
    assert "'odoo partner india'" in body

    # Same page isn't rewritten again within 30 days.
    again = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert not [c for c in db.run_changes(again) if c["page"] == site and c["kind"].startswith("meta_")
                and "Google data" in (c["note"] or "")]


def test_google_errors_dont_stop_the_run(env, monkeypatch):
    fake, odoo, _ = env
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("GSC_SITE_URL", "https://x.com/")

    async def broken(*a, **k):
        raise gsc.GSCError("Search Console said 'no permission'.")

    monkeypatch.setattr(gsc, "query", broken)
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    run = db.get_run(run_id)
    assert run["status"] == "done"
    assert "no permission" in json.loads(run["insights"])["gsc"]


@pytest.mark.parametrize("value,match", [("{}", "rejected"), ("/nonexistent/key.json", "Can't read")])
def test_bad_google_key_gives_clear_error(monkeypatch, value, match):
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", value)
    with pytest.raises(gsc.GSCError, match=match):
        gsc._access_token()


def test_dashboard_shows_everything(env):
    from app import dashboard
    fake, odoo, _ = env
    db.queue_keyword("odoo implementation steps")
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))
    page = dashboard.render("https://github.com/kriyonsoftworks/seo-bot/actions")
    assert "## SEO score: **" in page
    assert f"### Run #{run_id} · live" in page
    assert "Google description" in page and "| ✅ |" in page          # changes table with status
    assert "## ✍️ Article drafts" in page and "(unless deleted)" in page
    assert "Guide to odoo implementation steps" in page
    assert "[**Actions** tab](https://github.com/kriyonsoftworks/seo-bot/actions)" in page
    assert "| drafted |" in page                                     # keyword queue status


def test_articles_off_by_default(env, monkeypatch):
    """Odoo One App Free has no Blog app: no drafts, no publishing, topics become content ideas."""
    from app import dashboard
    fake, odoo, site = env
    monkeypatch.delenv("AUTOPILOT_ARTICLES")
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("GSC_SITE_URL", site)

    async def fake_query(dimensions, days=28, row_limit=1000, end_offset=3, transport=None, token=None):
        if dimensions == ["query"]:
            return [Row(["odoo for logistics companies"], 0, 40, 0, 38.0)]
        if dimensions == ["date"]:
            return [Row(["2026-11-20"], 1, 10, 0.1, 20.0)]
        return []

    monkeypatch.setattr(gsc, "query", fake_query)
    db.queue_keyword("odoo implementation steps")
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))  # even if asked
    changes = db.run_changes(run_id)
    assert not [c for c in changes if c["kind"].startswith("blog")]
    assert not [w for w in fake.writes if w[0] in ("post", "post_write")]
    insights = json.loads(db.get_run(run_id)["insights"])
    assert insights["content_ideas"] == ["odoo for logistics companies"] and "new_topics" not in insights
    assert db.next_keyword()["keyword"] == "odoo implementation steps"       # queue untouched
    body = notify.build_report(run_id)[1]
    assert "Content ideas from your Google data" in body and "odoo for logistics companies" in body
    page = dashboard.render()
    assert "Article drafts" not in page and "keyword queue" not in page and "Add keywords" not in page
