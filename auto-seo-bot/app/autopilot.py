"""Autopilot: keeps an Odoo website's SEO in shape with no daily human work.

One run:
  1. Audit the live site.
  2. Fix safe problems directly in Odoo (page titles, Google descriptions,
     image alt text, robots.txt for utility pages). Every change is logged with
     its old value so it can be undone from the dashboard.
  3. Check the live site to confirm each change is visible.
  4. Write one blog article from the keyword queue and save it in Odoo as an
     UNPUBLISHED draft. A person reviews and publishes it.
  5. Email a report (if SMTP is configured).

mode="dry-run" does steps 1 and 5 and lists what it *would* change, without
touching the website. Use it first.
"""

from __future__ import annotations

import html
import json
import os
import re
from datetime import date, timedelta
from urllib.parse import urljoin, urlparse

import httpx
import markdown as md

from . import ai, db, notify, seo_manager, server_health
from .search_console import GSCError
from .auditor import AuditReport, audit
from .crawler import USER_AGENT, crawl
from .odoo_client import Odoo, OdooError

TITLE_ISSUES = {"missing_title", "short_title", "long_title"}
DESC_ISSUES = {"missing_description", "short_description", "long_description"}
# Odoo pages that should never be in Google. Only ever *added* to robots.txt.
TITLE_LEN = (30, 65)
DESC_LEN = (70, 165)

IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)


def articles_enabled() -> bool:
    """Blog articles need Odoo's Blog app. Off by default (e.g. Odoo One App Free + eCommerce)."""
    return os.getenv("AUTOPILOT_ARTICLES", "off").strip().lower() in ("on", "1", "true", "yes")


def article_today() -> bool:
    """Articles are written on AUTOPILOT_ARTICLE_DAYS (default Mon,Thu); other days only fix."""
    days = [d.strip()[:3].lower() for d in os.getenv("AUTOPILOT_ARTICLE_DAYS", "Mon,Thu").split(",") if d.strip()]
    return date.today().strftime("%a").lower() in days


def report_today() -> bool:
    return date.today().strftime("%a").lower() == os.getenv("AUTOPILOT_REPORT_DAY", "Mon")[:3].lower()


def max_changes() -> int:
    return int(os.getenv("AUTOPILOT_MAX_CHANGES", "10"))


def site_url() -> str:
    url = os.getenv("SEO_BOT_SITE") or os.getenv("ODOO_URL")
    if not url:
        raise RuntimeError("Set SEO_BOT_SITE (or ODOO_URL) to the website the autopilot looks after.")
    return url


class Run:
    """Bookkeeping for one autopilot run."""

    def __init__(self, mode: str):
        self.mode = mode
        self.id = db.start_run(mode)
        self.budget = max_changes()
        self.lines: list[str] = []
        self.verify: list[tuple[int, str, str]] = []  # (change_id, page url, text that should appear)

    @property
    def dry(self) -> bool:
        return self.mode == "dry-run"

    def can_change(self) -> bool:
        return self.budget > 0

    def log(self, kind: str, page: str | None, target: dict, old, new, note: str = "",
            status: str | None = None) -> int:
        if status is None:
            status = "planned" if self.dry else "applied"
        if status in ("planned", "applied"):
            self.budget -= 1
        return db.log_change(self.id, kind, page, target, _s(old), _s(new), status, note)


def _s(value) -> str | None:
    if value is None or value is False:
        return None
    return value if isinstance(value, str) else json.dumps(value)


def _path(url: str) -> str:
    return urlparse(url).path or "/"


def _issue_codes(page) -> set[str]:
    return {i.code for i in page.issues}


# Step 2a: titles and descriptions ----------------------------------------------------------
async def fix_meta(run: Run, report: AuditReport, odoo: Odoo) -> None:
    pages = [p for p in report.pages if _issue_codes(p) & (TITLE_ISSUES | DESC_ISSUES)]
    if not pages:
        return
    editable = []
    for p in pages:
        if seo_manager._recently_changed(p.url, days=7):
            # Changed by the bot within a week: give the live site (and its cache) time to update
            # instead of rewriting the same page every day.
            continue
        record = await odoo.find_page(_path(p.url))
        if record is None:
            run.log("meta", p.url, {}, None, None, status="skipped",
                    note="Not a normal website page (e.g. shop or product page). Fix it in Odoo by hand.")
            continue
        editable.append((p, record))
    if not editable:
        return
    if not ai.ai_enabled():
        for p, _ in editable:
            run.log("meta", p.url, {}, None, None, status="skipped",
                    note="No AI configured (SEO_BOT_AI).")
        return

    suggestions = await ai.suggest_meta(
        AuditReport(url=report.url, score=report.score, pages=[p for p, _ in editable], site_issues=[]),
        max_pages=len(editable),
    )
    by_url = {s["url"]: s for s in suggestions}
    for p, record in editable:
        s = by_url.get(p.url)
        if s is None:
            continue
        codes = _issue_codes(p)
        for kind, field, issues, new, (lo, hi) in (
            ("meta_title", "website_meta_title", TITLE_ISSUES, s["title"], TITLE_LEN),
            ("meta_description", "website_meta_description", DESC_ISSUES, s["meta_description"], DESC_LEN),
        ):
            if not codes & issues:
                continue  # only change what has a problem
            if not run.can_change():
                return
            new = new.strip()
            target = {"model": "website.page", "id": record["id"], "field": field}
            if not lo <= len(new) <= hi:
                run.log(kind, p.url, target, record[field], new, status="skipped",
                        note=f"AI text was {len(new)} characters (needs {lo}-{hi}); not applied.")
                continue
            if not run.dry:
                await odoo.write_page_meta(record["id"], {field: new})
            cid = run.log(kind, p.url, target, record[field], new)
            run.verify.append((cid, p.url, new))


# Step 2b: image alt text -------------------------------------------------------------------
def _is_decorative(tag: str) -> bool:
    return bool(re.search(r'\brole="(presentation|none)"|\baria-hidden="true"', tag, re.I))


def _has_alt(tag: str) -> bool:
    m = re.search(r'\balt="([^"]*)"', tag)
    return bool(m and m.group(1).strip())


def _with_alt(tag: str, alt: str, decorative: bool) -> str:
    tag = re.sub(r'\s+alt="[^"]*"', "", tag)
    attrs = ' alt="" role="presentation"' if decorative else f' alt="{html.escape(alt, quote=True)}"'
    return re.sub(r"^<img\b", "<img" + attrs, tag, count=1, flags=re.I)


async def fix_alt_text(run: Run, report: AuditReport, odoo: Odoo) -> None:
    pages = [p for p in report.pages if "img_missing_alt" in _issue_codes(p)]
    if pages and not ai.ai_enabled():
        for p in pages:
            run.log("alt_text", p.url, {}, None, None, status="skipped", note="No AI configured (SEO_BOT_AI).")
        return
    for p in pages:
        record = await odoo.find_page(_path(p.url))
        if record is None or not record.get("view_id"):
            run.log("alt_text", p.url, {}, None, None, status="skipped",
                    note="Images on this page aren't in an editable page design.")
            continue
        view_id = record["view_id"][0]
        view = await odoo.read_view(view_id)
        arch = view["arch_db"]
        changed = False
        for tag in IMG_TAG.findall(arch):
            if _has_alt(tag) or _is_decorative(tag) or arch.count(tag) != 1:
                continue
            if not run.can_change():
                break
            src = re.search(r'\bsrc="([^"]+)"', tag)
            if not src:
                continue
            try:
                result = await ai.describe_image(urljoin(p.url, html.unescape(src.group(1))), f"{p.title} ({p.url})")
            except ai.AIError as exc:
                run.log("alt_text", p.url, {}, tag, None, status="skipped", note=f"Image not described: {exc}")
                continue
            new_tag = _with_alt(tag, result["alt"].strip(), result["decorative"])
            arch = arch.replace(tag, new_tag)
            changed = True
            note = "Marked as decorative." if result["decorative"] else ""
            cid = run.log("alt_text", p.url, {"model": "ir.ui.view", "id": view_id}, tag, new_tag, note=note)
            if not result["decorative"]:
                run.verify.append((cid, p.url, html.escape(result["alt"].strip(), quote=True)))
        if changed and not run.dry:
            fresh = await odoo.read_view(view_id)
            if fresh["write_date"] != view["write_date"]:
                for c in db.run_changes(run.id):
                    if c["kind"] == "alt_text" and json.loads(c["target"]).get("id") == view_id and c["status"] == "applied":
                        db.set_change_status(c["id"], "skipped", "Page was edited by someone else meanwhile; not applied.")
                continue
            await odoo.write_view_arch(view_id, arch)


# Step 2c: robots.txt -----------------------------------------------------------------------
async def fix_robots(run: Run, report: AuditReport, odoo: Odoo) -> None:
    """Hide utility pages (cart, login, ...) that Google can reach, judged on the LIVE robots.txt."""
    paths = sorted({_path(u) for u in report.utility_pages})
    if not paths or not run.can_change():
        return
    live = report.live_robots or ""
    missing_live = [p for p in paths if f"Disallow: {p}" not in live]
    if not missing_live:
        return
    current = await odoo.get_robots()
    to_add = [p for p in missing_live if f"Disallow: {p}" not in current]
    target = {"model": "website", "id": odoo.website_id, "field": "robots_txt"}
    if not to_add:
        # Saved in Odoo but not on the live site: Odoo isn't using its robots.txt setting.
        run.log("robots", "/robots.txt", target, None, None, status="skipped",
                note="These rules are saved in Odoo but your live robots.txt doesn't show them "
                     f"({', '.join(missing_live[:4])}). Ask Odoo support why the website's robots.txt setting "
                     "isn't applied.")
        return
    block = "\n".join(f"Disallow: {p}" for p in to_add)
    new = (current.rstrip() + "\n" if current.strip() else "User-agent: *\n") + block
    if not run.dry:
        await odoo.set_robots(new)
    run.log("robots", "/robots.txt", target, current, new,
            note="Hides shop/account pages (cart, login...) from Google.")


# Step 4: article draft ---------------------------------------------------------------------
def _article_html(article: dict) -> str:
    body = article["markdown"].lstrip()
    if body.startswith("# "):  # the post title is stored separately in Odoo
        body = body.split("\n", 1)[1] if "\n" in body else ""
    return md.markdown(html.escape(body, quote=False), extensions=["tables"])


async def draft_article(run: Run, odoo: Odoo) -> None:
    kw = db.next_keyword()
    if kw is None:
        run.lines.append("No article written: the keyword queue is empty. Add keywords on the Autopilot page.")
        return
    if not ai.ai_enabled():
        run.log("blog_draft", None, {}, None, kw["keyword"], status="skipped", note="No AI configured (SEO_BOT_AI).")
        return
    try:
        blog = await odoo.default_blog()
    except OdooError as exc:
        if "does not exist" not in str(exc):
            raise
        run.log("blog_draft", None, {}, None, kw["keyword"], status="skipped",
                note="The Blog app isn't installed in Odoo, so there's nowhere to save articles. "
                     "Install it: Odoo > Apps > search 'Blog' > Install (check your Odoo plan first). "
                     "Until then, use the Content tab or 'Copy article request for Claude.ai'.")
        return
    if blog is None:
        run.log("blog_draft", None, {}, None, kw["keyword"], status="skipped",
                note="No blog found in Odoo. Create one (Website > Configuration > Blogs).")
        return
    article = await ai.generate_article(kw["keyword"])
    db.save_article(kw["keyword"], article)
    target = {"model": "blog.post", "blog_id": blog["id"]}
    if not run.dry:
        post_id = await odoo.create_blog_draft(
            blog["id"], article["title"], _article_html(article),
            article["title"][:65], article["meta_description"],
        )
        target["id"] = post_id
        db.mark_keyword(kw["id"], "drafted")
    days = seo_manager.publish_after_days()
    when = (f"It will be PUBLISHED AUTOMATICALLY on {date.today() + timedelta(days=days)} unless you delete it "
            "in Odoo (Website > Blog). You can also edit it before then." if days > 0 else
            "Review and publish it in Odoo > Website > Blog.")
    run.log("blog_draft", None, target, None, article["title"],
            note=f"Keyword: {kw['keyword']}. Saved as a DRAFT. {when}")


# Step 3: live check ------------------------------------------------------------------------
async def verify_live(run: Run) -> None:
    if run.dry or not run.verify:
        return
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30) as client:
        cache: dict[str, str] = {}
        for change_id, url, text in run.verify:
            if db.get_change(change_id)["status"] != "applied":
                continue  # e.g. skipped because the page was edited meanwhile
            if url not in cache:
                try:
                    cache[url] = (await client.get(url, params={"seo_bot_check": run.id})).text
                except httpx.HTTPError:
                    cache[url] = ""
            if text in cache[url] or html.escape(text, quote=True) in cache[url]:
                check = "Confirmed on the live site."
            else:
                check = "Saved in Odoo, but not visible on the live site yet (cache or language). Check it in a day."
            reason = db.get_change(change_id)["note"] or ""
            db.set_change_status(change_id, "applied", f"{reason} {check}".strip())  # keep the reason


# Run ---------------------------------------------------------------------------------------
async def run(mode: str = "apply", write_article: bool | None = None, odoo: Odoo | None = None,
              max_pages: int | None = None) -> int:
    if not articles_enabled():
        write_article = False
    elif write_article is None:
        write_article = article_today()
    if mode not in ("apply", "dry-run"):
        raise ValueError("mode must be 'apply' or 'dry-run'")
    r = Run(mode)
    blocker = server_health.autopilot_blocker()
    if blocker:
        db.finish_run(r.id, "skipped", blocker)
        notify.send_report(r.id)
        return r.id
    audit_id = score = None
    insights: dict = {}
    try:
        result = await crawl(site_url(), max_pages=max_pages or int(os.getenv("SEO_BOT_MAX_PAGES", "40")))
        report = audit(result)
        data = report.to_dict()
        data["counts"] = report.counts()
        data["all_issues"] = [i.__dict__ for i in report.all_issues]
        data["robots_txt"] = result.robots_txt
        data["sitemap_found"] = result.sitemap_found
        data["skipped_by_robots"] = result.skipped_by_robots
        audit_id, score = db.save_audit(report.url, report.score, data), report.score

        own = odoo is None
        odoo = odoo or Odoo()
        try:
            for step in (fix_robots, fix_meta, fix_alt_text):
                try:
                    await step(r, report, odoo)
                except (OdooError, ai.AIError) as exc:
                    r.log(step.__name__.replace("fix_", ""), None, {}, None, None, status="failed", note=str(exc))
            try:
                insights = await seo_manager.run_manager(r, report, odoo)
            except (OdooError, ai.AIError, GSCError) as exc:
                insights = {"task": seo_manager.task_of_the_week(), "gsc": f"Google data not available: {exc}"}
            if write_article:
                try:
                    await draft_article(r, odoo)
                except (OdooError, ai.AIError) as exc:
                    r.log("blog_draft", None, {}, None, None, status="failed", note=str(exc))
        finally:
            if own:
                await odoo.__aexit__(None, None, None)
        await verify_live(r)
        status = "done"
    except Exception as exc:  # record the failure, then re-raise for the caller/cron log
        db.finish_run(r.id, "failed", f"Run failed: {exc}", audit_id, score)
        notify.send_report(r.id)
        raise
    changes = db.run_changes(r.id)
    counts = {s: sum(1 for c in changes if c["status"] == s) for s in ("applied", "planned", "skipped", "failed")}
    summary = (f"Score {score}/100. "
               + ("Would change" if r.dry else "Changed") + f" {counts['applied'] + counts['planned']} item(s), "
               f"skipped {counts['skipped']}, failed {counts['failed']}." + (" " + " ".join(r.lines) if r.lines else ""))
    db.finish_run(r.id, status, summary, audit_id, score, insights)
    # Daily runs only email when something was changed or failed; skipped notes (the same every day)
    # wait for the weekly report day. Previews always email.
    happened = any(c["status"] in ("applied", "failed") for c in changes)
    if happened or report_today() or r.dry:
        notify.send_report(r.id)
    return r.id


# Undo --------------------------------------------------------------------------------------
async def undo(change_id: int, odoo: Odoo | None = None) -> str:
    change = db.get_change(change_id)
    if change is None:
        raise ValueError("Change not found.")
    if change["status"] != "applied":
        return f"Nothing to undo (status: {change['status']})."
    target = json.loads(change["target"])
    own = odoo is None
    odoo = odoo or Odoo()
    try:
        kind = change["kind"]
        if kind in ("meta_title", "meta_description"):
            await odoo.write_page_meta(target["id"], {target["field"]: change["old_value"] or False})
        elif kind == "robots":
            await odoo.set_robots(change["old_value"] or "")
        elif kind == "alt_text":
            view = await odoo.read_view(target["id"])
            arch = view["arch_db"]
            if arch.count(change["new_value"]) != 1:
                return "Can't undo automatically: that image was changed again since. Edit it in Odoo."
            await odoo.write_view_arch(target["id"], arch.replace(change["new_value"], change["old_value"]))
        elif kind == "blog_publish":
            await odoo.call("blog.post", "write", ids=[target["id"]], vals={"is_published": False})
        elif kind == "blog_draft":
            post = await odoo.call("blog.post", "read", ids=[target["id"]], fields=["is_published"])
            if post and post[0]["is_published"]:
                return "Not deleted: this article is already published. Unpublish or delete it in Odoo."
            await odoo.delete_blog_post(target["id"])
        else:
            return "This change can't be undone automatically."
    finally:
        if own:
            await odoo.__aexit__(None, None, None)
    db.set_change_status(change_id, "undone", "Undone from the dashboard.")
    return "Undone."
