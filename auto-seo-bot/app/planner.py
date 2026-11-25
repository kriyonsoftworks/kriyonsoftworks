"""Free, rule-based action plan. Used when no Claude API key is set.

Produces the same shape as ai.action_plan so the page renders it the same way.
"""

from __future__ import annotations

import re
from collections import defaultdict

from .help import HELP

SEVERITY_RANK = {"critical": 3, "warning": 2, "info": 1}
IMPACT = {"critical": "high", "warning": "medium", "info": "low"}

# Most important problems first, even within the same severity.
URGENT = ["robots_blocks_all", "noindex", "duplicate_host", "no_https", "fetch_failed", "http_error"]

TIME = {
    "robots_blocks_all": "10 minutes", "noindex": "10 minutes", "no_https": "1 day (hosting company)",
    "fetch_failed": "1-2 hours", "http_error": "15 minutes per page", "broken_link": "5 minutes per link",
    "missing_title": "5 minutes per page", "short_title": "5 minutes per page", "long_title": "5 minutes per page",
    "missing_description": "5 minutes per page", "short_description": "5 minutes per page",
    "long_description": "5 minutes per page", "duplicate_title": "5 minutes per page",
    "duplicate_description": "5 minutes per page", "missing_h1": "5 minutes per page",
    "multiple_h1": "10 minutes per page", "missing_h2": "15 minutes per page",
    "img_missing_alt": "2 minutes per image", "thin_content": "1-2 hours per page",
    "missing_viewport": "30 minutes", "slow_page": "2-4 hours", "heavy_page": "2-4 hours",
    "missing_sitemap": "15 minutes", "missing_robots": "10 minutes", "missing_canonical": "30 minutes",
    "missing_og": "30 minutes", "unchecked_links": "5 minutes", "duplicate_host": "1 hour (hosting)", "robots_bad_sitemap": "5 minutes", "utility_pages_open": "10 minutes", "odoo_subdomain": "5 minutes", "missing_schema": "1 hour", "missing_lang": "5 minutes",
}

TITLES = {
    "robots_blocks_all": "URGENT: Your site is blocking Google",
    "noindex": "Let Google show your hidden pages",
    "no_https": "Turn on HTTPS (the padlock)",
    "fetch_failed": "Fix pages that don't load",
    "http_error": "Fix or redirect error pages",
    "broken_link": "Fix broken links",
    "missing_title": "Add page titles",
    "short_title": "Make page titles longer",
    "long_title": "Shorten page titles",
    "duplicate_title": "Give every page its own title",
    "missing_description": "Add Google descriptions to your pages",
    "short_description": "Improve short Google descriptions",
    "long_description": "Shorten long Google descriptions",
    "duplicate_description": "Give every page its own description",
    "missing_h1": "Add a main heading to each page",
    "multiple_h1": "Use only one main heading per page",
    "missing_h2": "Add sub-headings to your content",
    "img_missing_alt": "Describe your images (alt text)",
    "thin_content": "Add more useful text to thin pages",
    "missing_viewport": "Make pages mobile-friendly",
    "slow_page": "Speed up slow pages",
    "heavy_page": "Make heavy pages lighter",
    "missing_sitemap": "Create a sitemap and submit it to Google",
    "missing_robots": "Add a robots.txt file",
    "missing_canonical": "Add canonical tags",
    "missing_og": "Add social sharing previews",
    "missing_schema": "Add structured data for Google",
    "missing_lang": "Set the page language",
    "unchecked_links": "Check a few outside links by hand",
    "duplicate_host": "Make every other address of your site redirect to the main one",
    "robots_bad_sitemap": "Fix the sitemap address in robots.txt",
    "utility_pages_open": "Hide cart and login pages from Google",
    "odoo_subdomain": "Check your old .odoo.com address redirects",
}

# Extra "how" steps that point to the bot's own tools.
TOOL_TIPS = {
    "missing_title": "Shortcut: click 'Auto-fix meta tags with AI' (needs a Claude key) to get titles written for you.",
    "missing_description": "Shortcut: click 'Auto-fix meta tags with AI' (needs a Claude key) to get descriptions written for you.",
    "thin_content": "Shortcut: use the Content tab (needs a Claude key) to draft the extra text.",
    "missing_sitemap": "After creating it, add the site in Google Search Console (search.google.com/search-console) and submit the sitemap there.",
}


def _sentences(text: str) -> list[str]:
    # Split on full stops, but not the one in "e.g."
    parts = [p.strip() for p in re.split(r"(?<!e\.g)\.\s+", text) if p.strip()]
    return [p if p.endswith((".", ")", "'")) else p + "." for p in parts]


def _how(code: str) -> list[str]:
    steps = _sentences(HELP[code][2])
    if code in TOOL_TIPS:
        steps.append(TOOL_TIPS[code])
    return steps


def basic_plan(report: dict) -> dict:
    groups: dict[str, dict] = defaultdict(lambda: {"count": 0, "pages": [], "severity": "info"})
    for issue in report.get("all_issues", []):
        code = issue["code"]
        if code not in HELP:
            continue
        g = groups[code]
        g["count"] += 1
        if SEVERITY_RANK[issue["severity"]] > SEVERITY_RANK[g["severity"]]:
            g["severity"] = issue["severity"]
        if issue.get("url") and issue["url"] not in g["pages"]:
            g["pages"].append(issue["url"])

    def sort_key(item):
        code, g = item
        urgent = URGENT.index(code) if code in URGENT else len(URGENT)
        return (-SEVERITY_RANK[g["severity"]], urgent, -g["count"])

    ordered = sorted(groups.items(), key=sort_key)
    steps = []
    for n, (code, g) in enumerate(ordered, start=1):
        what, why, _, who = HELP[code]
        count = f" ({g['count']} found)" if g["count"] > 1 else ""
        steps.append({
            "priority": n,
            "title": TITLES.get(code, what) + count,
            "why": f"{what} {why}",
            "how": _how(code),
            "who": who,
            "time_needed": TIME.get(code, "varies"),
            "impact": IMPACT[g["severity"]],
            "pages": g["pages"][:5],
        })

    quick_wins = [
        f"{TITLES[code]}: {_sentences(HELP[code][2])[0]}"
        for code, g in ordered
        if code in TITLES and "You" in HELP[code][3] and "minutes" in TIME.get(code, "") and "hour" not in TIME.get(code, "")
    ][:5]

    score = report.get("score", 0)
    counts = report.get("counts", {})
    if score >= 85:
        health = "Your website's SEO is in good shape."
    elif score >= 60:
        health = "Your website has a decent base, but several problems are holding it back in Google."
    else:
        health = "Your website has important SEO problems that are likely costing you visitors from Google."
    summary = (
        f"{health} The audit checked {len(report.get('pages', []))} pages and found "
        f"{counts.get('critical', 0)} critical problems, {counts.get('warning', 0)} warnings and "
        f"{counts.get('info', 0)} smaller notices. Follow the steps below in order: the first ones matter most."
    )
    biggest = steps[0]["title"] + ". " + HELP[ordered[0][0]][1] if steps else "No problems found. Keep publishing useful content."

    # Spread the steps over 4 weeks.
    weeks = [[], [], [], []]
    for i, s in enumerate(steps):
        weeks[min(i * 4 // max(len(steps), 1), 3)].append(s["title"].split(" (")[0])
    this_month = [
        f"Week {i + 1}: " + (", ".join(w) if w else "Re-run the audit and check your score went up.")
        for i, w in enumerate(weeks)
    ]

    return {
        "summary": summary,
        "biggest_problem": biggest,
        "steps": steps,
        "quick_wins": quick_wins,
        "content_ideas": [],
        "keywords_to_track": [],
        "this_month": this_month,
        "source": "basic",
    }
