"""Command-line entry points, handy for cron jobs and CI.

    python -m app.cli audit https://example.com --pages 20
    python -m app.cli check-ranks
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from . import db, rank_tracker
from .auditor import audit
from .crawler import crawl


async def _audit(url: str, pages: int, as_json: bool) -> int:
    report = audit(await crawl(url, max_pages=pages))
    db.save_audit(report.url, report.score, report.to_dict())
    if as_json:
        print(json.dumps({"url": report.url, "score": report.score, "counts": report.counts(),
                          "issues": [i.__dict__ for i in report.all_issues]}, indent=2))
    else:
        print(f"SEO score for {report.url}: {report.score}/100  {report.counts()}")
        for i in report.all_issues:
            print(f"  [{i.severity:8}] {i.message}" + (f"  ({i.url})" if i.url else ""))
    return 0


async def _check_ranks() -> int:
    errors = await rank_tracker.check_all()
    for kw in db.list_keywords():
        hist = db.ranking_history(kw["id"], limit=1)
        pos = hist[-1]["position"] if hist else None
        print(f"{kw['keyword']!r:40} {kw['domain']:25} {pos if pos else 'not in top 100'}")
    for e in errors:
        print("ERROR:", e, file=sys.stderr)
    return 1 if errors else 0


async def _autopilot(dry_run: bool, article: bool | None) -> int:
    from . import autopilot, notify
    run_id = await autopilot.run(mode="dry-run" if dry_run else "apply", write_article=article)
    print(notify.build_report(run_id)[1])
    run = db.get_run(run_id)
    return 0 if run["status"] == "done" and not any(c["status"] == "failed" for c in db.run_changes(run_id)) else 1


async def _monitor(server_only: bool = False, website_only: bool = False) -> int:
    from . import monitor
    summary = await monitor.run(website=not server_only, server=not website_only)
    for name, (ok, detail) in summary["results"].items():
        print(f"{'OK     ' if ok else 'PROBLEM'} {monitor.LABELS.get(name, name)}: {detail}")
    return 0 if all(ok for ok, _ in summary["results"].values()) else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="auto-seo-bot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="Crawl and audit a website")
    a.add_argument("url")
    a.add_argument("--pages", type=int, default=25)
    a.add_argument("--json", action="store_true")
    sub.add_parser("check-ranks", help="Check Google positions for all tracked keywords")
    ap = sub.add_parser("autopilot", help="Audit the site and apply safe fixes in Odoo (see README)")
    ap.add_argument("--dry-run", action="store_true", help="Show what would change, change nothing")
    ap.add_argument("--no-article", action="store_true", help="Don't write an article draft")
    ap.add_argument("--article", action="store_true", help="Write an article today even if it's not an article day")
    mon = sub.add_parser("monitor", help="Website + server watch: check and email on problems (no AI, no changes)")
    mon.add_argument("--server-only", action="store_true", help="Only check disk, CPU and memory")
    mon.add_argument("--website-only", action="store_true", help="Only check the website (e.g. on GitHub Actions)")
    un = sub.add_parser("undo", help="Undo one autopilot change by its number")
    un.add_argument("change_id", type=int)
    dash = sub.add_parser("dashboard", help="Write DASHBOARD.md with all the bot's data")
    dash.add_argument("--output", default="DASHBOARD.md")
    dash.add_argument("--actions-url", default=None)
    kq = sub.add_parser("queue-keyword", help="Add article keywords for the autopilot")
    kq.add_argument("keywords", nargs="+", help="Keywords; one argument may also hold several, comma-separated")
    args = parser.parse_args()

    db.init()
    if args.cmd == "audit":
        sys.exit(asyncio.run(_audit(args.url, args.pages, args.json)))
    if args.cmd == "autopilot":
        article = True if args.article else (False if args.no_article else None)
        sys.exit(asyncio.run(_autopilot(args.dry_run, article)))
    if args.cmd == "monitor":
        sys.exit(asyncio.run(_monitor(args.server_only, args.website_only)))
    if args.cmd == "queue-keyword":
        keywords = [k.strip() for arg in args.keywords for k in arg.replace("\n", ",").split(",") if k.strip()]
        for kw in keywords:
            db.queue_keyword(kw)
        print(f"Queued {len(keywords)} keyword(s): {', '.join(keywords)}")
        sys.exit(0)
    if args.cmd == "undo":
        from . import autopilot
        print(asyncio.run(autopilot.undo(args.change_id)))
        sys.exit(0)
    if args.cmd == "dashboard":
        from . import dashboard
        with open(args.output, "w") as f:
            f.write(dashboard.render(args.actions_url))
        print(f"Wrote {args.output}")
        sys.exit(0)
    sys.exit(asyncio.run(_check_ranks()))


if __name__ == "__main__":
    main()
