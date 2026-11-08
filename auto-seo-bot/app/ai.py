"""Claude-powered SEO helpers: meta-tag fixes and keyword-driven content."""

from __future__ import annotations

import json
import os

import anthropic

from .auditor import AuditReport, PageReport

MODEL = os.getenv("SEO_BOT_MODEL", "claude-opus-5-5")
# Server-side fallback: if Claude declines a request, the API retries it on a
# recommended fallback model inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_client: anthropic.AsyncAnthropic | None = None


class AIError(RuntimeError):
    pass


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic()
    return _client


def ai_enabled() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


META_SCHEMA = {
    "type": "object",
    "properties": {
        "pages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "focus_keyword": {"type": "string"},
                    "title": {"type": "string"},
                    "meta_description": {"type": "string"},
                    "h1": {"type": "string"},
                    "og_title": {"type": "string"},
                    "og_description": {"type": "string"},
                    "json_ld": {"type": "string", "description": "A complete JSON-LD object as a string"},
                    "notes": {"type": "string", "description": "Short explanation of the changes"},
                },
                "required": [
                    "url", "focus_keyword", "title", "meta_description", "h1",
                    "og_title", "og_description", "json_ld", "notes",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["pages"],
    "additionalProperties": False,
}

ARTICLE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "meta_description": {"type": "string"},
        "slug": {"type": "string"},
        "secondary_keywords": {"type": "array", "items": {"type": "string"}},
        "markdown": {"type": "string", "description": "The full article in Markdown"},
    },
    "required": ["title", "meta_description", "slug", "secondary_keywords", "markdown"],
    "additionalProperties": False,
}

META_SYSTEM = """You are an expert technical SEO consultant at Kriyon Softworks.
For each page you receive, write improved on-page SEO tags that a developer can paste in directly:
- title: 50-60 characters, primary keyword near the start, brand at the end if it fits.
- meta_description: 140-160 characters, a clear benefit and a call to action.
- h1: one heading that matches search intent; may differ from the title.
- og_title / og_description: written for social sharing.
- json_ld: valid schema.org JSON-LD that fits the page type (Organization, WebPage, Article, Product, Service, FAQPage...). Use only facts present in the page content; never invent prices, ratings, addresses or reviews.
- focus_keyword: the single best keyword for the page, based on its actual content.
Write in the same language as the page. Keep the url field exactly as given."""

ARTICLE_SYSTEM = """You are a senior SEO content writer at Kriyon Softworks.
Write original, genuinely useful articles that rank because they answer the searcher's question better than competing pages.
- Use the primary keyword in the title, the first 100 words, one H2 and the meta description, naturally. Never keyword-stuff.
- Structure with H2/H3 headings, short paragraphs, lists and a short FAQ section at the end.
- Do not invent statistics, quotes, studies or customer names. If a number would help, describe it qualitatively instead.
- meta_description: 140-160 characters. slug: lowercase, hyphenated, under 60 characters."""


def _page_brief(p: PageReport) -> dict:
    return {
        "url": p.url,
        "current_title": p.title,
        "current_meta_description": p.meta_description,
        "current_h1": p.h1,
        "issues": [i.message for i in p.issues],
        "content_excerpt": p.text_excerpt[:2000],
    }


def _extract_json(message) -> dict:
    if message.stop_reason == "refusal":
        raise AIError("Claude declined this request.")
    if message.stop_reason == "max_tokens":
        raise AIError("The response was cut off. Try fewer pages or a shorter article.")
    text = next((b.text for b in message.content if b.type == "text"), None)
    if text is None:
        raise AIError("Claude returned no text.")
    return json.loads(text)


async def _structured_call(system: str, user: str, schema: dict, max_tokens: int, effort: str) -> dict:
    if not ai_enabled():
        raise AIError("ANTHROPIC_API_KEY is not set. Add it to your environment to use AI features.")
    try:
        async with client().beta.messages.stream(
            model=MODEL,
            max_tokens=max_tokens,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=system,
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": user}],
        ) as stream:
            message = await stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise AIError("Invalid Anthropic API key.") from exc
    except anthropic.RateLimitError as exc:
        raise AIError("Rate limited by the Claude API. Wait a minute and try again.") from exc
    except anthropic.APIStatusError as exc:
        raise AIError(f"Claude API error ({exc.status_code}): {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise AIError("Could not reach the Claude API.") from exc
    return _extract_json(message)


async def suggest_meta(report: AuditReport, max_pages: int = 10) -> list[dict]:
    """Generate improved meta tags for the pages that need them most."""
    candidates = [p for p in report.pages if p.status == 200 and p.text_excerpt]
    candidates.sort(key=lambda p: len(p.issues), reverse=True)
    briefs = [_page_brief(p) for p in candidates[:max_pages]]
    if not briefs:
        return []
    data = await _structured_call(
        META_SYSTEM,
        "Write improved SEO tags for these pages:\n\n" + json.dumps(briefs, ensure_ascii=False, indent=2),
        META_SCHEMA,
        max_tokens=32000,
        effort="medium",
    )
    return data["pages"]


async def generate_article(
    keyword: str,
    audience: str = "",
    tone: str = "professional",
    words: int = 1200,
    brand: str = "Kriyon Softworks",
    extra: str = "",
) -> dict:
    prompt = (
        f"Primary keyword: {keyword}\n"
        f"Target audience: {audience or 'general readers searching this keyword'}\n"
        f"Tone: {tone}\n"
        f"Target length: about {words} words\n"
        f"Brand publishing it: {brand}\n"
    )
    if extra:
        prompt += f"Extra instructions: {extra}\n"
    return await _structured_call(ARTICLE_SYSTEM, prompt, ARTICLE_SCHEMA, max_tokens=64000, effort="high")


def meta_snippet(s: dict) -> str:
    """Render a suggestion as paste-ready HTML."""
    esc = lambda v: v.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    lines = [
        f"<title>{esc(s['title'])}</title>",
        f'<meta name="description" content="{esc(s["meta_description"])}">',
        f'<meta property="og:title" content="{esc(s["og_title"])}">',
        f'<meta property="og:description" content="{esc(s["og_description"])}">',
        f'<meta property="og:url" content="{esc(s["url"])}">',
        f'<link rel="canonical" href="{esc(s["url"])}">',
    ]
    try:
        ld = json.dumps(json.loads(s["json_ld"]), indent=2, ensure_ascii=False)
        lines.append(f'<script type="application/ld+json">\n{ld}\n</script>')
    except (json.JSONDecodeError, TypeError):
        pass
    return "\n".join(lines)
