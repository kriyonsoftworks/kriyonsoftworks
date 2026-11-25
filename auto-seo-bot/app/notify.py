"""Email report after each autopilot run. Does nothing unless SMTP is configured.

    SMTP_HOST       e.g. smtp.gmail.com
    SMTP_PORT       default 587 (STARTTLS)
    SMTP_USER       login
    SMTP_PASSWORD   for Gmail, an "App password" (not your normal password)
    REPORT_TO       who receives the report (comma-separated)
    BOT_PUBLIC_URL  optional, e.g. http://localhost:8000, to link to the dashboard
"""

from __future__ import annotations

import json
import logging
import os
import smtplib
from email.message import EmailMessage

from . import db

log = logging.getLogger(__name__)

STATUS_ICON = {"applied": "✅", "planned": "📝", "skipped": "⏭️", "failed": "❌", "undone": "↩️"}
KIND_LABEL = {
    "meta_title": "Page title", "meta_description": "Google description", "alt_text": "Image description",
    "robots": "robots.txt", "blog_draft": "Article draft", "blog_publish": "Article published",
    "meta": "Titles/descriptions",
    "alt": "Image descriptions", "robots_txt": "robots.txt",
}


def email_enabled() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("REPORT_TO"))


def build_report(run_id: int) -> tuple[str, str]:
    run = db.get_run(run_id)
    changes = db.run_changes(run_id)
    mode = "Preview (nothing changed)" if run["mode"] == "dry-run" else "Live run"
    subject = f"SEO autopilot: {run['summary'] or run['status']}"[:150]
    lines = [f"Kriyon Auto SEO Bot · {mode} · {run['started_at']}", "", run["summary"] or "", ""]
    for c in changes:
        label = KIND_LABEL.get(c["kind"], c["kind"])
        lines.append(f"{STATUS_ICON.get(c['status'], '•')} {label}" + (f" · {c['page']}" if c["page"] else ""))
        if c["new_value"] and c["kind"] in ("meta_title", "meta_description", "blog_draft"):
            lines.append(f"     New: {c['new_value'][:200]}")
        if c["note"]:
            lines.append(f"     {c['note']}")
    if not changes:
        lines.append("Nothing needed fixing this time.")
    lines += manager_section(json.loads(run["insights"]) if run["insights"] else {})
    base = os.getenv("BOT_PUBLIC_URL")
    if base:
        lines += ["", f"Review or undo changes: {base.rstrip('/')}/autopilot/run/{run_id}"]
    return subject, "\n".join(lines)


def manager_section(ins: dict) -> list[str]:
    """Plain-language part of the report: how Google sees the site, and the owner's task."""
    if not ins:
        return []
    out = ["", "── Your SEO manager ──"]
    g = ins.get("google")
    if g:
        now, before = g["now"], g["before"]
        def trend(a, b, lower_is_better=False):
            if a is None or b is None or a == b:
                return ""
            better = (a < b) if lower_is_better else (a > b)
            return " ▲ better" if better else " ▼ worse"
        out.append(f"Google, last {g['days']} days: {now['clicks']} clicks (before: {before['clicks']})"
                   f"{trend(now['clicks'], before['clicks'])}, shown {now['impressions']} times"
                   f"{trend(now['impressions'], before['impressions'])}, average position "
                   f"{now['position'] or '-'}{trend(now['position'], before['position'], True)}.")
    elif ins.get("gsc"):
        out.append(ins["gsc"])
    if ins.get("near_page_one"):
        out.append("Close to Google page 1 (I'm working on these):")
        for n in ins["near_page_one"]:
            out.append(f"  • '{n['search']}' → {n['page']} (position {n['position']})")
    if ins.get("content_ideas"):
        out.append("Content ideas from your Google data (people search these, your site barely shows up): "
                   + ", ".join(ins["content_ideas"]) + ". Add a section about them to a matching page or "
                   "product description.")
    if ins.get("new_topics"):
        out.append("New article topics found in your Google data: " + ", ".join(ins["new_topics"]))
    if ins.get("task"):
        out += ["", "✅ YOUR TASK THIS WEEK (about 10 minutes):", "   " + ins["task"]]
    return out


def send_email(subject: str, body: str) -> bool:
    if not email_enabled():
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.getenv("SMTP_USER") or os.getenv("REPORT_TO").split(",")[0]
    msg["To"] = os.getenv("REPORT_TO")
    msg.set_content(body)
    try:
        with smtplib.SMTP(os.getenv("SMTP_HOST"), int(os.getenv("SMTP_PORT", "587")), timeout=30) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("Could not send email %r: %s", subject, exc)
        return False


def send_report(run_id: int) -> bool:
    if not email_enabled():
        return False
    return send_email(*build_report(run_id))
