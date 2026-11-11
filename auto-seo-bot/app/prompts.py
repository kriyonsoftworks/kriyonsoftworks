"""Ready-to-paste requests for claude.ai.

People with a Claude Pro (or Max/Team) plan can get the AI results with no API
cost: the bot copies one of these requests, they paste it into a claude.ai chat.
The requests reuse the same instructions as the API features in ai.py, but ask
for readable output instead of JSON.
"""

from __future__ import annotations

import json

from .ai import ARTICLE_SYSTEM, META_SYSTEM, PLAN_SYSTEM, _plan_input

# The page swaps this for the language the person picks.
LANGUAGE_MARKER = "[[LANGUAGE]]"

PLAN_FORMAT = """
Format your answer like this, using headings and short bullet points:

## Summary
(3-4 sentences on how the site is doing, and the single biggest problem)

## Quick wins (under 15 minutes each)
(3-5 checkbox items: "- [ ] ...")

## Step-by-step plan
(5-10 numbered steps in order of importance. For each step: what to do, why it matters,
exactly how to do it, who should do it (me or my developer), time needed, and impact (high/medium/low).
List the affected page URLs.)

## My plan for this month
(Week 1 to Week 4, one line each)

## Articles I should publish
(3-5 article titles with the main keyword and one line on why)

## Keywords to track
(5-10 search phrases my customers would type into Google)
"""

META_FORMAT = """
For each page, reply with:

### <page URL>
- Focus keyword: ...
- Why these changes: (one or two sentences)

Then one code block with the complete, paste-ready HTML for the page's <head>:
<title>, meta description, og:title, og:description, og:url, canonical link,
and a <script type="application/ld+json"> block with the structured data.
Also give the new H1 heading on its own line after the code block.
"""

ARTICLE_FORMAT = """
Reply in this order:
1. SEO title
2. Meta description (140-160 characters)
3. URL slug
4. 5-8 secondary keywords
5. The full article in Markdown, ending with an FAQ section
"""


def _wrap(role_instructions: str, task: str, data: str, fmt: str) -> str:
    return (
        f"{role_instructions}\n\n"
        f"---\n\n{task}\n\n{data}\n\n---\n{fmt}"
    ).strip() + "\n"


def plan_prompt(report: dict) -> str:
    return _wrap(
        PLAN_SYSTEM,
        f"Write the plan in: {LANGUAGE_MARKER}\n\n"
        "Below is the SEO audit of my website, made by my Kriyon Auto SEO Bot. "
        "Tell me what to do.",
        "```json\n" + _plan_input(report) + "\n```",
        PLAN_FORMAT,
    )


def meta_prompt(report: dict, max_pages: int = 10) -> str:
    pages = [p for p in report["pages"] if p.get("status") == 200 and p.get("text_excerpt")]
    pages.sort(key=lambda p: len(p["issues"]), reverse=True)
    briefs = [
        {
            "url": p["url"],
            "current_title": p["title"],
            "current_meta_description": p["meta_description"],
            "current_h1": p["h1"],
            "issues": [i["message"] for i in p["issues"]],
            "content_excerpt": p["text_excerpt"][:1500],
        }
        for p in pages[:max_pages]
    ]
    return _wrap(
        META_SYSTEM,
        "Write improved SEO tags for these pages of my website:",
        "```json\n" + json.dumps(briefs, ensure_ascii=False, indent=2) + "\n```",
        META_FORMAT,
    )


# The content page fills these markers from its form fields.
ARTICLE_FIELDS = ("KEYWORD", "AUDIENCE", "TONE", "WORDS", "BRAND", "EXTRA")


def article_prompt_template() -> str:
    data = (
        "Primary keyword: [[KEYWORD]]\n"
        "Target audience: [[AUDIENCE]]\n"
        "Tone: [[TONE]]\n"
        "Target length: about [[WORDS]] words\n"
        "Brand publishing it: [[BRAND]]\n"
        "Extra instructions: [[EXTRA]]"
    )
    return _wrap(ARTICLE_SYSTEM, "Write an SEO article for my website.", data, ARTICLE_FORMAT)
