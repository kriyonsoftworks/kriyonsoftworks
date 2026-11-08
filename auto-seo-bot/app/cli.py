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


def main() -> None:
    parser = argparse.ArgumentParser(prog="auto-seo-bot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="Crawl and audit a website")
    a.add_argument("url")
    a.add_argument("--pages", type=int, default=25)
    a.add_argument("--json", action="store_true")
    sub.add_parser("check-ranks", help="Check Google positions for all tracked keywords")
    args = parser.parse_args()

    db.init()
    if args.cmd == "audit":
        sys.exit(asyncio.run(_audit(args.url, args.pages, args.json)))
    sys.exit(asyncio.run(_check_ranks()))


if __name__ == "__main__":
    main()
