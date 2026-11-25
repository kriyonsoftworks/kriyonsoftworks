"""The "SEO manager": works from real Google Search Console data, like an SEO expert.

Each run (daily):
  1. Rewrites the title/description of pages Google shows on page 1 but people rarely
     click (max AUTOPILOT_GSC_REWRITES per run, each page at most once every 30 days).
  2. Finds article topics from searches where the site is barely visible, and queues them.
  3. Publishes the bot's own article drafts after AUTOPILOT_PUBLISH_AFTER_DAYS (default 3)
     unless the owner deleted (= rejected) or already published them.
  4. Collects insights for the report: Google clicks/impressions/position vs the week
     before, pages close to page 1, and one simple task for the owner this week.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone

from . import ai, db, search_console as gsc
from .auditor import AuditReport, Issue

TASKS = [
    "Create or update your free Google Business Profile (business.google.com): add your services, "
    "photos, opening hours and website link.",
    "Add Kriyon Softworks to Clutch.co (free company profile) with your services and website link.",
    "Add your company to GoodFirms.co (free listing) with your website link.",
    "Ask one happy client for a Google review (send them the review link from your Google Business Profile).",
    "Share your newest article on your LinkedIn company page and your personal LinkedIn profile.",
    "Check your company listing on Odoo's partner/apps pages and make sure it links to your website.",
    "List your company on IndiaMART or JustDial with your website link.",
    "Ask a client or partner to link to your website from a case study, testimonial or partners page.",
]


def publish_after_days() -> int:
    return int(os.getenv("AUTOPILOT_PUBLISH_AFTER_DAYS", "3"))


def task_of_the_week(today: date | None = None) -> str:
    today = today or date.today()
    return TASKS[today.isocalendar().week % len(TASKS)]


def _parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)


def _recently_changed(page_url: str, days: int = 30) -> bool:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with db.connect() as c:
        rows = c.execute(
            "SELECT created_at FROM autopilot_changes WHERE page = ? AND status = 'applied' "
            "AND kind IN ('meta_title', 'meta_description')", (page_url,)).fetchall()
    return any(_parse(r["created_at"]) > cutoff for r in rows)


# 1. Titles people don't click ------------------------------------------------------------------
async def improve_low_ctr(run, report: AuditReport, odoo, page_rows, page_query_rows) -> None:
    from .autopilot import DESC_LEN, TITLE_LEN, _path  # avoid import cycle

    limit = int(os.getenv("AUTOPILOT_GSC_REWRITES", "2"))
    pages_by_url = {p.url: p for p in report.pages}
    picked = []
    for row in gsc.low_ctr_pages(page_rows):
        url = row.keys[0]
        page = pages_by_url.get(url)
        if page is None or _recently_changed(url):
            continue
        record = await odoo.find_page(_path(url))
        if record is None:
            continue
        searches = gsc.queries_for_page(page_query_rows, url)
        note = (f"Google showed this page {int(row.impressions)} times (average position {row.position:.1f}) "
                f"but only {row.ctr:.1%} clicked. Searches: {', '.join(searches) or 'n/a'}.")
        page.issues = list(page.issues) + [Issue("warning", "low_ctr", note + " Rewrite the title and "
                                                 "description so people searching these words want to click.")]
        picked.append((page, record, note))
        if len(picked) >= limit:
            break
    if not picked or not ai.ai_enabled():
        return
    suggestions = {s["url"]: s for s in await ai.suggest_meta(
        AuditReport(url=report.url, score=report.score, pages=[p for p, _, _ in picked], site_issues=[]),
        max_pages=len(picked))}
    for page, record, note in picked:
        s = suggestions.get(page.url)
        if s is None:
            continue
        for kind, field, new, (lo, hi) in (
            ("meta_title", "website_meta_title", s["title"].strip(), TITLE_LEN),
            ("meta_description", "website_meta_description", s["meta_description"].strip(), DESC_LEN),
        ):
            if not run.can_change():
                return
            target = {"model": "website.page", "id": record["id"], "field": field}
            if not lo <= len(new) <= hi:
                run.log(kind, page.url, target, record[field], new, status="skipped",
                        note=f"AI text was {len(new)} characters (needs {lo}-{hi}); not applied.")
                continue
            if not run.dry:
                await odoo.write_page_meta(record["id"], {field: new})
            cid = run.log(kind, page.url, target, record[field], new, note="Google data: " + note)
            run.verify.append((cid, page.url, new))


# 2. New article topics from Google ---------------------------------------------------------------
def queue_topics(query_rows, max_new: int = 2) -> list[str]:
    queued = {r["keyword"].lower() for r in db.keyword_queue()}
    waiting = sum(1 for r in db.keyword_queue() if r["status"] == "queued")
    added = []
    for topic in gsc.article_topics(query_rows, limit=10):
        if waiting + len(added) >= 4 or len(added) >= max_new:
            break
        if topic.lower() not in queued:
            db.queue_keyword(topic)
            added.append(topic)
    return added


# 3. Publish drafts after the waiting time ---------------------------------------------------------
async def publish_due_drafts(run, odoo) -> None:
    days = publish_after_days()
    if days <= 0:
        return  # 0 = never publish automatically
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with db.connect() as c:
        drafts = c.execute("SELECT * FROM autopilot_changes WHERE kind = 'blog_draft' AND status = 'applied'"
                           ).fetchall()
        done = {json.loads(r["target"]).get("id") for r in c.execute(
            "SELECT target FROM autopilot_changes WHERE kind = 'blog_publish'").fetchall()}
    for d in drafts:
        post_id = json.loads(d["target"]).get("id")
        if post_id is None or post_id in done or _parse(d["created_at"]) > cutoff:
            continue
        post = await odoo.call("blog.post", "search_read", domain=[("id", "=", post_id)],
                               fields=["id", "name", "is_published"])
        target = {"model": "blog.post", "id": post_id}
        if not post:
            run.log("blog_publish", None, target, None, d["new_value"], status="skipped",
                    note="Draft was deleted in Odoo (rejected). Not published.")
            continue
        if post[0]["is_published"]:
            run.log("blog_publish", None, target, None, post[0]["name"], status="skipped",
                    note="Already published by you.")
            continue
        if not run.can_change():
            return
        if not run.dry:
            await odoo.call("blog.post", "write", ids=[post_id], vals={"is_published": True})
        run.log("blog_publish", None, target, "draft", post[0]["name"],
                note=f"Published automatically {days} days after the draft, since it wasn't rejected.")


# 4. Insights for the report ---------------------------------------------------------------------
async def run_manager(run, report: AuditReport, odoo) -> dict:
    insights: dict = {"task": task_of_the_week()}
    from .autopilot import articles_enabled  # avoid import cycle
    if articles_enabled():
        await publish_due_drafts(run, odoo)
    if not gsc.gsc_enabled():
        insights["gsc"] = "Google Search Console not connected yet (see README)."
        return insights
    page_rows = await gsc.query(["page"], days=28)
    page_query_rows = await gsc.query(["page", "query"], days=28, row_limit=5000)
    query_rows = await gsc.query(["query"], days=28, row_limit=5000)
    insights["google"] = await gsc.summary(7)
    insights["near_page_one"] = [
        {"page": r.keys[0], "search": r.keys[1], "position": round(r.position, 1), "impressions": int(r.impressions)}
        for r in gsc.striking_distance(page_query_rows)[:5]
    ]
    if articles_enabled():
        insights["new_topics"] = queue_topics(query_rows)
    else:
        insights["content_ideas"] = gsc.article_topics(query_rows, limit=5)
    await improve_low_ctr(run, report, odoo, page_rows, page_query_rows)
    return insights
