"""Autopilot end-to-end against a fake Odoo server and the local test site."""
import asyncio
import json

import httpx
import pytest

from app import ai, autopilot, db
from app.odoo_client import Odoo

from .test_app import site_url  # noqa: F401  (fixture)

INDEX_IMG = '<img src="b.png">'


class FakeOdoo:
    """Just enough of Odoo's JSON-2 API, recording every write."""

    def __init__(self):
        self.robots = ""
        self.pages = {
            "/": {"id": 10, "url": "/", "name": "Home", "website_id": [1, "Site"], "view_id": [100, "Home"],
                  "website_meta_title": False, "website_meta_description": False},
            "/blog/post.html": {"id": 11, "url": "/blog/post.html", "name": "Blog", "website_id": [1, "Site"],
                                "view_id": [101, "Blog"], "website_meta_title": False, "website_meta_description": False},
        }
        self.views = {100: {"arch_db": f'<div><h1>Home</h1>{INDEX_IMG}<img src="a.png" alt="Team"></div>',
                            "write_date": "2026-11-01"},
                      101: {"arch_db": "<div><p>Short post.</p></div>", "write_date": "2026-11-01"}}
        self.posts = {}
        self.writes = []
        self.blog_app = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        _, _, model, method = request.url.path.rsplit("/", 3)
        kw = json.loads(request.content or b"{}")
        if model.startswith("blog.") and not self.blog_app:
            return httpx.Response(404, json={"message": f"the model '{model}' does not exist"})
        return httpx.Response(200, json=self.dispatch(model, method, kw))

    def dispatch(self, model, method, kw):
        if (model, method) == ("website", "read"):
            return [{"id": 1, "default_lang_id": [7, "English (IN)"], "robots_txt": self.robots or False}]
        if (model, method) == ("res.lang", "read"):
            return [{"id": 7, "code": "en_IN"}]
        if (model, method) == ("website.page", "search_read"):
            url = next(v for k, _, v in kw["domain"] if k == "url")
            return [dict(self.pages[url])] if url in self.pages else []
        if (model, method) == ("website.page", "write"):
            self.writes.append(("page", kw["ids"][0], kw["vals"], kw.get("context", {})))
            for p in self.pages.values():
                if p["id"] == kw["ids"][0]:
                    p.update(kw["vals"])
            return True
        if (model, method) == ("ir.ui.view", "read"):
            return [dict(self.views[kw["ids"][0]], id=kw["ids"][0])]
        if (model, method) == ("ir.ui.view", "write"):
            self.writes.append(("view", kw["ids"][0], kw["vals"], kw.get("context", {})))
            self.views[kw["ids"][0]]["arch_db"] = kw["vals"]["arch_db"]
            return True
        if (model, method) == ("website", "write"):
            self.writes.append(("robots", 1, kw["vals"], {}))
            self.robots = kw["vals"]["robots_txt"]
            return True
        if (model, method) == ("blog.blog", "search_read"):
            return [{"id": 5, "name": "Blog"}]
        if (model, method) == ("blog.post", "create"):
            pid = 500 + len(self.posts)
            self.posts[pid] = kw["vals_list"][0]
            self.writes.append(("post", pid, kw["vals_list"][0], kw.get("context", {})))
            return [pid]
        if (model, method) == ("blog.post", "search_read"):
            pid = kw["domain"][0][2]
            return [{"id": pid, "name": self.posts[pid]["name"], "is_published": self.posts[pid]["is_published"]}] \
                if pid in self.posts else []
        if (model, method) == ("blog.post", "write"):
            self.posts[kw["ids"][0]].update(kw["vals"])
            self.writes.append(("post_write", kw["ids"][0], kw["vals"], {}))
            return True
        if (model, method) == ("blog.post", "read"):
            return [{"id": kw["ids"][0], "is_published": self.posts[kw["ids"][0]]["is_published"]}]
        if (model, method) == ("blog.post", "unlink"):
            del self.posts[kw["ids"][0]]
            return True
        raise AssertionError(f"unexpected call {model}.{method}")


@pytest.fixture
def env(tmp_path, monkeypatch, site_url):  # noqa: F811
    monkeypatch.setenv("SEO_BOT_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("SEO_BOT_SITE", site_url)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("GSC_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("AUTOPILOT_PUBLISH_AFTER_DAYS", raising=False)
    monkeypatch.setenv("AUTOPILOT_ARTICLES", "on")  # article tests; the default (off) is tested separately
    db.init()

    async def fake_meta(report, max_pages=10):
        return [{"url": p.url, "title": "Kriyon Softworks Blog: Practical Odoo Tips",
                 "meta_description": "Practical Odoo ERP tips from Kriyon Softworks: implementation, customisation "
                                     "and integration advice for growing businesses.",
                 "h1": "x", "og_title": "x", "og_description": "x", "json_ld": "{}", "focus_keyword": "odoo",
                 "notes": ""} for p in report.pages]

    async def fake_alt(url, context):
        return {"decorative": False, "alt": 'Team "planning" session'}

    async def fake_article(keyword, *a, **k):
        return {"title": f"Guide to {keyword}", "meta_description": "d" * 150, "slug": "guide",
                "secondary_keywords": [], "markdown": f"# Guide to {keyword}\n\n## Steps\n\nDo <b>this</b>."}

    monkeypatch.setattr(ai, "suggest_meta", fake_meta)
    monkeypatch.setattr(ai, "describe_image", fake_alt)
    monkeypatch.setattr(ai, "generate_article", fake_article)
    fake = FakeOdoo()
    odoo = Odoo(url="https://odoo.test", api_key="test-key", transport=httpx.MockTransport(fake.handler))
    return fake, odoo, site_url


def kinds(run_id, status):
    return sorted(c["kind"] for c in db.run_changes(run_id) if c["status"] == status)


def test_dry_run_changes_nothing(env):
    fake, odoo, _ = env
    db.queue_keyword("odoo implementation steps")
    run_id = asyncio.run(autopilot.run("dry-run", odoo=odoo, write_article=True, max_pages=15))
    assert fake.writes == []
    assert "blog_draft" in kinds(run_id, "planned") and "meta_description" in kinds(run_id, "planned")
    assert db.next_keyword()["keyword"] == "odoo implementation steps"  # not used up by a preview
    assert db.get_run(run_id)["summary"].startswith("Score")


def test_apply_fixes_and_undo(env):
    fake, odoo, site = env
    db.queue_keyword("odoo implementation steps")
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))
    applied = kinds(run_id, "applied")
    assert {"robots", "meta_title", "meta_description", "alt_text", "blog_draft"} <= set(applied)

    # Titles/descriptions are written in the website's language (lesson from the live site).
    page_writes = [w for w in fake.writes if w[0] == "page"]
    assert page_writes and all(w[3] == {"lang": "en_IN"} for w in page_writes)
    # Only the blog page had description problems; the homepage was left alone.
    assert {w[1] for w in page_writes} == {11}

    # robots.txt: utility page added, nothing removed.
    assert fake.robots == "User-agent: *\nDisallow: /shop/wishlist.html"

    # Alt text: only the image without alt changed, quotes escaped, other image untouched.
    arch = fake.views[100]["arch_db"]
    assert '<img alt="Team &quot;planning&quot; session" src="b.png">' in arch
    assert '<img src="a.png" alt="Team">' in arch

    # Article: saved unpublished, title not repeated in body, model HTML escaped.
    post = next(iter(fake.posts.values()))
    assert post["is_published"] is False and post["blog_id"] == 5
    assert "<h1>" not in post["content"] and "&lt;b&gt;" in post["content"]
    assert db.next_keyword() is None

    # Live check ran (static test site never shows the new text).
    notes = [c["note"] for c in db.run_changes(run_id) if c["kind"] == "meta_description"]
    assert "not visible on the live site yet" in notes[0]

    # Undo everything.
    for c in db.run_changes(run_id):
        if c["status"] == "applied":
            assert asyncio.run(autopilot.undo(c["id"], odoo=odoo)) == "Undone."
    assert fake.pages["/blog/post.html"]["website_meta_description"] is False
    assert fake.robots == ""
    assert INDEX_IMG in fake.views[100]["arch_db"]
    assert fake.posts == {}
    assert kinds(run_id, "applied") == []


def test_budget_limits_changes(env, monkeypatch):
    fake, odoo, _ = env
    monkeypatch.setenv("AUTOPILOT_MAX_CHANGES", "1")
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert len(kinds(run_id, "applied")) == 1


def test_published_article_is_not_deleted_by_undo(env):
    fake, odoo, _ = env
    db.queue_keyword("odoo for manufacturing")
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=True, max_pages=15))
    draft = next(c for c in db.run_changes(run_id) if c["kind"] == "blog_draft")
    fake.posts[json.loads(draft["target"])["id"]]["is_published"] = True  # a person published it
    assert "already published" in asyncio.run(autopilot.undo(draft["id"], odoo=odoo))
    assert len(fake.posts) == 1


def test_without_odoo_config_the_page_explains(tmp_path, monkeypatch):
    monkeypatch.setenv("SEO_BOT_DB", str(tmp_path / "x.db"))
    monkeypatch.delenv("ODOO_URL", raising=False)
    monkeypatch.delenv("ODOO_API_KEY", raising=False)
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        page = c.get("/autopilot").text
        assert "Odoo not configured" in page and "key set" not in page and "Preview (change nothing)" in page
        r = c.post("/autopilot/keywords/add", data={"keywords": "a\nb"})
        assert "Queued 2 keyword(s)" in r.text


def test_concurrent_edit_skips_image_change(env, monkeypatch):
    fake, odoo, _ = env
    real_read = Odoo.read_view
    calls = {"n": 0}

    async def read_then_someone_edits(self, view_id):
        calls["n"] += 1
        view = await real_read(self, view_id)
        if view_id == 100 and calls["n"] == 1:
            fake.views[100]["write_date"] = "2026-11-02"  # a person saved the page meanwhile
        return view

    monkeypatch.setattr(Odoo, "read_view", read_then_someone_edits)
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    alt = [c for c in db.run_changes(run_id) if c["kind"] == "alt_text"]
    assert alt and all(c["status"] == "skipped" for c in alt)
    assert INDEX_IMG in fake.views[100]["arch_db"]  # page design not overwritten


def test_missing_blog_app_is_an_instruction_not_a_failure(env):
    fake, odoo, _ = env
    fake.blog_app = False
    db.queue_keyword("odoo implementation steps")
    run_id = asyncio.run(autopilot.run("dry-run", odoo=odoo, write_article=True, max_pages=15))
    draft = next(c for c in db.run_changes(run_id) if c["kind"] == "blog_draft")
    assert draft["status"] == "skipped" and "Blog app isn't installed" in draft["note"]
    assert not [c for c in db.run_changes(run_id) if c["status"] == "failed"]


def test_robots_judged_on_live_site(env):
    fake, odoo, site = env
    # Rules saved in Odoo but the live robots.txt doesn't show them (seen on the real site).
    fake.robots = "User-agent: *\nDisallow: /shop/wishlist.html"
    run_id = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    robots = next(c for c in db.run_changes(run_id) if c["kind"] == "robots")
    assert robots["status"] == "skipped" and "Ask Odoo support" in robots["note"]
    assert fake.robots == "User-agent: *\nDisallow: /shop/wishlist.html"   # nothing written


def test_utility_pages_reported_once_not_per_page(env):
    fake, odoo, site = env
    run_id = asyncio.run(autopilot.run("dry-run", odoo=odoo, write_article=False, max_pages=15))
    report = json.loads(db.get_audit(db.get_run(run_id)["audit_id"])["report_json"])
    urls = {p["url"] for p in report["pages"]}
    assert site + "shop/wishlist.html" not in urls
    assert report["utility_pages"] == [site + "shop/wishlist.html"]
    assert any(i["code"] == "utility_pages_open" for i in report["site_issues"])
    assert not [c for c in db.run_changes(run_id) if c["page"] and "wishlist" in c["page"] and c["kind"] != "robots"]


def test_daily_email_only_when_something_happened(env, monkeypatch):
    from app import notify
    fake, odoo, _ = env
    sent = []
    monkeypatch.setattr(notify, "send_report", lambda run_id: sent.append(run_id) or True)
    monkeypatch.setattr(autopilot, "report_today", lambda: False)
    first = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert sent == [first]                   # it fixed things: email
    sent.clear()
    asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert sent == []                        # nothing new, only skipped notes: no email
    monkeypatch.setattr(autopilot, "report_today", lambda: True)
    weekly = asyncio.run(autopilot.run("apply", odoo=odoo, write_article=False, max_pages=15))
    assert sent == [weekly]                  # weekly report day: always email
