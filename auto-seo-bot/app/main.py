"""Kriyon Auto SEO Bot - FastAPI web dashboard."""

from __future__ import annotations

import base64
import html
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

import markdown as md
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import ai, autopilot, db, monitor, notify, rank_tracker, server_health
from .odoo_client import OdooError, odoo_enabled
from .help import explain
from .planner import basic_plan
from .prompts import LANGUAGE_MARKER, article_prompt_template, meta_prompt, plan_prompt
from .auditor import audit
from .crawler import crawl

BASE = Path(__file__).parent
MAX_PAGES = int(os.getenv("SEO_BOT_MAX_PAGES", "25"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="Kriyon Auto SEO Bot", lifespan=lifespan)


# Login: required whenever SEO_BOT_PASSWORD is set (always set it on a public server).
@app.middleware("http")
async def require_login(request: Request, call_next):
    password = os.getenv("SEO_BOT_PASSWORD")
    if not password or request.url.path == "/healthz":
        return await call_next(request)
    user = os.getenv("SEO_BOT_USER", "admin")
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            given_user, _, given_pw = base64.b64decode(header[6:]).decode().partition(":")
        except (ValueError, UnicodeDecodeError):
            given_user = given_pw = ""
        if secrets.compare_digest(given_user.encode(), user.encode()) and \
                secrets.compare_digest(given_pw.encode(), password.encode()):
            return await call_next(request)
    return Response("Login required", status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="Kriyon Auto SEO Bot", charset="UTF-8"'})
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    ctx.setdefault("error", request.query_params.get("error"))
    ctx.setdefault("notice", request.query_params.get("notice"))
    ctx["ai_enabled"] = ai.ai_enabled()
    ctx["ai_label"] = ai.ai_label()
    ctx["rank_enabled"] = rank_tracker.rank_enabled()
    return templates.TemplateResponse(request, name, ctx)


def redirect(path: str, error: str | None = None, notice: str | None = None) -> RedirectResponse:
    path, hash_sign, fragment = path.partition("#")  # query must come before #fragment
    if error:
        path += ("&" if "?" in path else "?") + "error=" + quote(error)
    if notice:
        path += ("&" if "?" in path else "?") + "notice=" + quote(notice)
    return RedirectResponse(path + hash_sign + fragment, status_code=303)


async def run_audit(url: str, max_pages: int) -> int:
    result = await crawl(url, max_pages=max_pages)
    report = audit(result)
    data = report.to_dict()
    data["counts"] = report.counts()
    data["all_issues"] = [i.__dict__ for i in report.all_issues]
    data["robots_txt"] = result.robots_txt
    data["sitemap_found"] = result.sitemap_found
    data["skipped_by_robots"] = result.skipped_by_robots
    return db.save_audit(report.url, report.score, data)


# Dashboard
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return render(
        request, "index.html",
        audits=db.recent_audits(), articles=db.recent_articles(), max_pages=MAX_PAGES,
    )


# Site audit
@app.post("/audit")
async def start_audit(url: str = Form(...), max_pages: int = Form(MAX_PAGES)):
    url = url.strip()
    if not url:
        return redirect("/", error="Enter a website URL.")
    max_pages = max(1, min(max_pages, 200))
    audit_id = await run_audit(url, max_pages)
    return redirect(f"/audit/{audit_id}")


def load_audit(audit_id: int) -> tuple[dict, list[dict] | None, str]:
    row = db.get_audit(audit_id)
    if row is None:
        raise HTTPException(404, "Audit not found")
    meta = json.loads(row["meta_json"]) if row["meta_json"] else None
    return json.loads(row["report_json"]), meta, row["created_at"]


def load_plan(audit_id: int) -> dict | None:
    row = db.get_audit(audit_id)
    return json.loads(row["plan_json"]) if row and row["plan_json"] else None


LANGUAGES = ["English", "Hindi", "Hinglish (Hindi in English letters)", "Marathi", "Gujarati", "Tamil", "Telugu"]


@app.get("/audit/{audit_id}", response_class=HTMLResponse)
async def view_audit(request: Request, audit_id: int):
    report, meta, created = load_audit(audit_id)
    for s in meta or []:
        s["snippet"] = ai.meta_snippet(s)
    for issue in report["all_issues"]:
        issue["help"] = explain(issue["code"])
    return render(
        request, "audit.html", audit_id=audit_id, report=report, meta=meta, created=created,
        plan=load_plan(audit_id), languages=LANGUAGES,
        plan_prompt=plan_prompt(report), meta_prompt=meta_prompt(report), language_marker=LANGUAGE_MARKER,
    )


@app.post("/audit/{audit_id}/plan")
async def audit_plan(audit_id: int, language: str = Form("English")):
    report, _, _ = load_audit(audit_id)
    if language not in LANGUAGES:
        language = "English"
    if not ai.ai_enabled():
        # No Claude key: build the free rule-based plan instead.
        db.save_plan(audit_id, basic_plan(report))
        return redirect(f"/audit/{audit_id}#plan", notice="Your basic SEO action plan is ready.")
    try:
        plan = await ai.action_plan(report, language)
    except ai.AIError as exc:
        return redirect(f"/audit/{audit_id}", error=str(exc))
    plan["source"] = "ai"
    db.save_plan(audit_id, plan)
    return redirect(f"/audit/{audit_id}#plan", notice="Your SEO action plan is ready.")


@app.post("/audit/{audit_id}/meta")
async def audit_meta(audit_id: int):
    from .auditor import AuditReport, Issue, PageReport

    report, _, _ = load_audit(audit_id)
    pages = []
    for p in report["pages"]:
        p = dict(p)
        p["issues"] = [Issue(**i) for i in p["issues"]]
        pages.append(PageReport(**p))
    rep = AuditReport(url=report["url"], score=report["score"], pages=pages, site_issues=[])
    try:
        suggestions = await ai.suggest_meta(rep)
    except ai.AIError as exc:
        return redirect(f"/audit/{audit_id}", error=str(exc))
    db.save_meta(audit_id, suggestions)
    return redirect(f"/audit/{audit_id}#meta", notice="AI meta tags generated.")


@app.get("/audit/{audit_id}/export.json")
async def export_audit(audit_id: int):
    report, meta, created = load_audit(audit_id)
    return JSONResponse({"created_at": created, "report": report, "meta_suggestions": meta,
                         "action_plan": load_plan(audit_id)})


# Content generation
@app.get("/content", response_class=HTMLResponse)
async def content_page(request: Request):
    return render(request, "content.html", articles=db.recent_articles(), article_prompt=article_prompt_template())


@app.post("/content")
async def create_content(
    keyword: str = Form(...),
    audience: str = Form(""),
    tone: str = Form("professional"),
    words: int = Form(1200),
    brand: str = Form("Kriyon Softworks"),
    extra: str = Form(""),
):
    if not keyword.strip():
        return redirect("/content", error="Enter a keyword.")
    try:
        article = await ai.generate_article(
            keyword.strip(), audience, tone, max(300, min(words, 5000)), brand, extra
        )
    except ai.AIError as exc:
        return redirect("/content", error=str(exc))
    article_id = db.save_article(keyword.strip(), article)
    return redirect(f"/content/{article_id}")


def load_article(article_id: int) -> tuple[dict, str, str]:
    row = db.get_article(article_id)
    if row is None:
        raise HTTPException(404, "Article not found")
    return json.loads(row["article_json"]), row["keyword"], row["created_at"]


@app.get("/content/{article_id}", response_class=HTMLResponse)
async def view_content(request: Request, article_id: int):
    article, keyword, created = load_article(article_id)
    # Escape any raw HTML in the model output before rendering Markdown.
    preview = md.markdown(html.escape(article["markdown"], quote=False), extensions=["tables", "fenced_code"])
    return render(
        request, "article.html",
        article=article, keyword=keyword, created=created, preview=preview, article_id=article_id,
    )


@app.get("/content/{article_id}.md")
async def download_content(article_id: int):
    article, _, _ = load_article(article_id)
    front = (
        f"---\ntitle: \"{article['title']}\"\ndescription: \"{article['meta_description']}\"\n"
        f"slug: {article['slug']}\n---\n\n"
    )
    return PlainTextResponse(
        front + article["markdown"],
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{article["slug"] or "article"}.md"'},
    )


# Rank tracking
@app.get("/ranks", response_class=HTMLResponse)
async def ranks_page(request: Request):
    rows = []
    for kw in db.list_keywords():
        history = db.ranking_history(kw["id"])
        latest = history[-1] if history else None
        previous = history[-2] if len(history) > 1 else None
        change = None
        if latest and previous and latest["position"] and previous["position"]:
            change = previous["position"] - latest["position"]  # positive = moved up
        rows.append({"kw": kw, "history": history, "latest": latest, "change": change})
    return render(request, "ranks.html", rows=rows)


@app.post("/ranks/add")
async def ranks_add(keywords: str = Form(...), domain: str = Form(...), country: str = Form("us")):
    domain = rank_tracker.clean_domain(domain)
    if not domain:
        return redirect("/ranks", error="Enter a domain.")
    added = 0
    for kw in keywords.splitlines():
        if kw.strip():
            db.add_keyword(kw.strip(), domain, country.strip().lower() or "us")
            added += 1
    return redirect("/ranks", notice=f"Added {added} keyword(s).")


@app.post("/ranks/{keyword_id}/delete")
async def ranks_delete(keyword_id: int):
    db.delete_keyword(keyword_id)
    return redirect("/ranks")


@app.post("/ranks/check")
async def ranks_check():
    errors = await rank_tracker.check_all()
    if errors:
        return redirect("/ranks", error="; ".join(errors[:3]))
    return redirect("/ranks", notice="Rankings updated.")


# JSON API (for automation / other tools)
class AuditRequest(BaseModel):
    url: str
    max_pages: int = MAX_PAGES


@app.post("/api/audit")
async def api_audit(body: AuditRequest):
    audit_id = await run_audit(body.url, max(1, min(body.max_pages, 200)))
    report, _, created = load_audit(audit_id)
    return {"id": audit_id, "created_at": created, "score": report["score"],
            "counts": report["counts"], "issues": report["all_issues"]}


@app.get("/healthz")
async def health():
    return {"ok": True, "ai": ai.ai_enabled(), "rank_tracking": rank_tracker.rank_enabled()}


# Autopilot
def autopilot_config() -> dict:
    return {
        "site": os.getenv("SEO_BOT_SITE") or os.getenv("ODOO_URL") or "",
        "odoo": odoo_enabled(),
        "ai": ai.ai_enabled(),
        "ai_label": ai.ai_label(),
        "email": notify.email_enabled(),
        "max_changes": autopilot.max_changes(),
        "articles": autopilot.articles_enabled(),
    }


@app.get("/autopilot", response_class=HTMLResponse)
async def autopilot_page(request: Request):
    return render(request, "autopilot.html", cfg=autopilot_config(),
                  runs=db.recent_runs(), queue=db.keyword_queue(),
                  checks=db.monitor_state(), labels=monitor.LABELS, health=server_health.read())


@app.post("/monitor/check")
async def monitor_check():
    try:
        summary = await monitor.run()
    except RuntimeError as exc:
        return redirect("/autopilot", error=str(exc))
    problems = [n for n, (ok, _) in summary["results"].items() if not ok]
    if problems:
        return redirect("/autopilot#watch",
                        error="Problem found: " + ", ".join(monitor.LABELS.get(n, n) for n in problems))
    return redirect("/autopilot#watch", notice="All website checks passed.")


@app.post("/autopilot/run")
async def autopilot_run(mode: str = Form("dry-run"), article: str = Form("")):
    try:
        run_id = await autopilot.run(mode=mode, write_article=bool(article))
    except (OdooError, RuntimeError, ValueError) as exc:
        return redirect("/autopilot", error=str(exc))
    return redirect(f"/autopilot/run/{run_id}")


@app.get("/autopilot/run/{run_id}", response_class=HTMLResponse)
async def autopilot_run_page(request: Request, run_id: int):
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    insights = json.loads(run["insights"]) if run["insights"] else {}
    return render(request, "autopilot_run.html", run=run, changes=db.run_changes(run_id),
                  labels=notify.KIND_LABEL, manager=notify.manager_section(insights))


@app.post("/autopilot/change/{change_id}/undo")
async def autopilot_undo(change_id: int):
    change = db.get_change(change_id)
    if change is None:
        raise HTTPException(404, "Change not found")
    try:
        message = await autopilot.undo(change_id)
    except OdooError as exc:
        return redirect(f"/autopilot/run/{change['run_id']}", error=str(exc))
    return redirect(f"/autopilot/run/{change['run_id']}", notice=message)


@app.post("/autopilot/keywords/add")
async def autopilot_keywords_add(keywords: str = Form(...)):
    added = 0
    for kw in keywords.splitlines():
        if kw.strip():
            db.queue_keyword(kw.strip())
            added += 1
    return redirect("/autopilot", notice=f"Queued {added} keyword(s).")


@app.post("/autopilot/keywords/{keyword_id}/delete")
async def autopilot_keywords_delete(keyword_id: int):
    db.delete_queued_keyword(keyword_id)
    return redirect("/autopilot")
