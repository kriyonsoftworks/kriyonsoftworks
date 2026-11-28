"""DASHBOARD.md: all the bot's data as one page GitHub displays (used with GitHub Actions)."""

from __future__ import annotations

import json
from datetime import timedelta

from . import autopilot, db, monitor, notify, seo_manager

STATUS = {"applied": "✅", "planned": "📝", "skipped": "⏭️", "failed": "❌", "undone": "↩️"}


def _cell(text: str | None, limit: int = 90) -> str:
    text = (text or "").replace("|", "\\|").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render(actions_url: str | None = None) -> str:
    out = ["# 📊 Kriyon SEO Bot: dashboard", "",
           f"_Updated automatically after every run · {db.now()}_", ""]

    # Latest score and score history -------------------------------------------------------------
    audits = db.recent_audits(12)
    if audits:
        latest = audits[0]
        out += [f"## SEO score: **{latest['score']}/100**", "",
                "| Date | Score |", "|---|---|"]
        out += [f"| {a['created_at']} | {a['score']} |" for a in audits[:8]]
        out.append("")

    # Website watch --------------------------------------------------------------------------------
    checks = db.monitor_state()
    if checks:
        out += ["## 🛡 Website watch", "", "| | Check | Details | Checked |", "|---|---|---|---|"]
        for name, c in checks.items():
            if name.startswith("server_"):
                continue  # GitHub's machines are temporary; server checks don't apply
            icon = "✅" if c["ok"] else ("🟡" if (c["detail"] or "").startswith("(known issue") else "🚨")
            out.append(f"| {icon} | {monitor.LABELS.get(name, name)} | {_cell(c['detail'])} "
                       f"| {c['checked_at']} |")
        out.append("")

    # SEO manager (latest run with insights) ----------------------------------------------------------
    runs = db.recent_runs(15)
    latest_insights = next((json.loads(r["insights"]) for r in runs if r["insights"]), None)
    if latest_insights:
        out += ["## 🧑‍💼 Your SEO manager", ""]
        out += [line if line.strip() else "" for line in notify.manager_section(latest_insights)[2:]]
        out.append("")

    # Article drafts waiting to be published ---------------------------------------------------------
    with db.connect() as c:
        drafts = c.execute("SELECT * FROM autopilot_changes WHERE kind = 'blog_draft' AND status = 'applied' "
                           "ORDER BY id DESC LIMIT 10").fetchall()
        published = {json.loads(r["target"]).get("id") for r in c.execute(
            "SELECT target FROM autopilot_changes WHERE kind = 'blog_publish'").fetchall()}
    waiting = [d for d in drafts if json.loads(d["target"]).get("id") not in published]
    if waiting and autopilot.articles_enabled():
        days = seo_manager.publish_after_days()
        out += ["## ✍️ Article drafts", "",
                "Delete a draft in Odoo (Website → Blog) to reject it." if days > 0 else
                "Publish them in Odoo (Website → Blog) after review.", "",
                "| Draft | Created | Goes live |", "|---|---|---|"]
        for d in waiting:
            when = "by hand"
            if days > 0:
                created = seo_manager._parse(d["created_at"]) + timedelta(days=days)
                when = created.strftime("%Y-%m-%d") + " (unless deleted)"
            out.append(f"| {_cell(d['new_value'])} | {d['created_at']} | {when} |")
        out.append("")

    # Keyword queue -----------------------------------------------------------------------------------
    queue = db.keyword_queue() if autopilot.articles_enabled() else []
    if queue:
        out += ["## 🔑 Article keyword queue", "", "| Keyword | Status |", "|---|---|"]
        out += [f"| {_cell(k['keyword'])} | {k['status']} |" for k in queue]
        out.append("")

    # Recent runs and changes -------------------------------------------------------------------------
    if runs:
        out += ["## 🤖 Recent autopilot runs", ""]
        for r in runs[:7]:
            mode = "preview" if r["mode"] == "dry-run" else "live"
            out += [f"### Run #{r['id']} · {mode} · {r['started_at']}", "", _cell(r["summary"], 300), ""]
            changes = db.run_changes(r["id"])
            if changes:
                out += ["| # | | What | Page | New text / note |", "|---|---|---|---|---|"]
                for c in changes:
                    page = (c["page"] or "").replace("https://", "")
                    detail = c["new_value"] if c["kind"] in ("meta_title", "meta_description", "blog_draft",
                                                              "blog_publish") else c["note"]
                    out.append(f"| {c['id']} | {STATUS.get(c['status'], '•')} | "
                               f"{notify.KIND_LABEL.get(c['kind'], c['kind'])} | {_cell(page, 50)} | {_cell(detail)} |")
                out.append("")

    # How to act ---------------------------------------------------------------------------------------
    out += ["## ▶ What you can do", "",
            (f"Go to the [**Actions** tab]({actions_url}) and pick a workflow → **Run workflow**:" if actions_url
             else "Go to the **Actions** tab and pick a workflow → **Run workflow**:"),
            "",
            "- **SEO Autopilot**: run now (choose *preview* to only see what would change)",
            "- **SEO Website watch**: check the website now",
            "- **SEO Undo a change**: type the change number (# column above)",
            ""]
    return "\n".join(out)
