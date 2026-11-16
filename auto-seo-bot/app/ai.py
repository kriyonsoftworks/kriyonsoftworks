"""Claude-powered SEO helpers: meta-tag fixes and keyword-driven content."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path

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


def provider() -> str:
    """Which way the bot reaches Claude.

    SEO_BOT_AI=api          Claude API (needs ANTHROPIC_API_KEY with credit)
    SEO_BOT_AI=claude-code  Claude Code CLI logged in with a Claude Pro/Max plan (no API credit)
    SEO_BOT_AI=none         no AI
    Unset: "api" when ANTHROPIC_API_KEY is set, otherwise "none".
    """
    choice = os.getenv("SEO_BOT_AI", "").strip().lower()
    if choice in ("api", "claude-code", "none"):
        return choice
    return "api" if (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")) else "none"


def claude_bin() -> str | None:
    return shutil.which(os.getenv("SEO_BOT_CLAUDE_BIN", "claude"))


def ai_enabled() -> bool:
    p = provider()
    if p == "api":
        return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))
    if p == "claude-code":
        return claude_bin() is not None
    return False


def ai_label() -> str:
    return {"api": "Claude API", "claude-code": "Claude Code (Pro plan)"}.get(provider(), "No AI")


def _not_enabled_message() -> str:
    if provider() == "claude-code":
        return ("Claude Code isn't installed or not found. Install it (see README) or set SEO_BOT_CLAUDE_BIN "
                "to its full path.")
    return ("No AI configured. Set SEO_BOT_AI=claude-code to use your Claude Pro plan through Claude Code, "
            "or ANTHROPIC_API_KEY for the Claude API.")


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


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "3-4 sentence plain-language verdict on the site's SEO health"},
        "biggest_problem": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "priority": {"type": "integer"},
                    "title": {"type": "string"},
                    "why": {"type": "string"},
                    "how": {"type": "array", "items": {"type": "string"}},
                    "who": {"type": "string"},
                    "time_needed": {"type": "string"},
                    "impact": {"type": "string", "enum": ["high", "medium", "low"]},
                    "pages": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["priority", "title", "why", "how", "who", "time_needed", "impact", "pages"],
                "additionalProperties": False,
            },
        },
        "quick_wins": {"type": "array", "items": {"type": "string"}},
        "content_ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "title": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["keyword", "title", "reason"],
                "additionalProperties": False,
            },
        },
        "keywords_to_track": {"type": "array", "items": {"type": "string"}},
        "this_month": {"type": "array", "items": {"type": "string"}, "description": "A simple 4-week schedule, one line per week"},
    },
    "required": [
        "summary", "biggest_problem", "steps", "quick_wins", "content_ideas",
        "keywords_to_track", "this_month",
    ],
    "additionalProperties": False,
}

PLAN_SYSTEM = """You are a friendly SEO advisor working for Kriyon Softworks. The person reading your plan is a business owner who does NOT know SEO.
Your job: look at the website audit and tell them exactly what to do, in order, so they get more visitors from Google.
- Use simple everyday words. No jargon; if a technical term is unavoidable, explain it in brackets in a few words.
- Put the steps in the order that gives the most results for the least effort. Urgent blockers (site hidden from Google, broken pages, no HTTPS) come first.
- Group similar problems into one step instead of listing each page separately; list affected page URLs in "pages" (max 5).
- "how" must be concrete click-by-click or copy-paste instructions a non-technical person or their developer can follow. Mention the bot's own tools where they help: the "Auto-fix meta tags" button writes titles/descriptions/schema, the Content tab writes articles, the Rankings tab tracks keywords.
- "who": say whether they can do it themselves or should hand it to a developer/hosting company.
- 5-10 steps, quick_wins 3-5 things doable in under 15 minutes each.
- content_ideas: 3-5 articles they should publish, based on what the business actually offers according to the page content. keywords_to_track: 5-10 realistic search phrases customers would type.
- Never invent facts about the business. Base everything on the audit data.
- Write everything in the language requested."""


def _plan_input(report: dict) -> str:
    pages = [
        {
            "url": p["url"],
            "status": p["status"],
            "title": p["title"],
            "meta_description": p["meta_description"],
            "h1": p["h1"],
            "word_count": p["word_count"],
            "issues": [i["message"] for i in p["issues"]],
        }
        for p in report["pages"][:30]
    ]
    home = next((p for p in report["pages"] if p.get("text_excerpt")), None)
    data = {
        "site": report["url"],
        "score": report["score"],
        "issue_counts": report.get("counts"),
        "site_wide_issues": [i["message"] for i in report["site_issues"]],
        "pages": pages,
        "homepage_text_excerpt": home["text_excerpt"][:2500] if home else "",
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


async def action_plan(report: dict, language: str = "English") -> dict:
    """Turn a stored audit report into a prioritized, beginner-friendly action plan."""
    prompt = (
        f"Write the plan in: {language}\n\n"
        "Here is the audit of my website. Tell me what to do.\n\n" + _plan_input(report)
    )
    return await _structured_call(PLAN_SYSTEM, prompt, PLAN_SCHEMA, max_tokens=32000, effort="high")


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


CLAUDE_CODE_TIMEOUT = int(os.getenv("SEO_BOT_CLAUDE_TIMEOUT", "900"))


async def _claude_code_call(system: str, prompt: str, schema: dict, read_dir: str | None = None) -> dict:
    """Run Claude Code non-interactively (`claude -p`) and return its structured output.

    Runs in an empty folder so no project files or settings are loaded, with tools
    disabled (or only Read, inside read_dir, for looking at an image).
    ANTHROPIC_API_KEY is removed from its environment: in -p mode Claude Code
    would otherwise bill that key instead of the Pro plan.
    """
    binary = claude_bin()
    if binary is None:
        raise AIError(_not_enabled_message())
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [binary, "-p", prompt,
           "--output-format", "json",
           "--json-schema", json.dumps(schema),
           "--system-prompt", system,
           "--no-session-persistence",
           "--strict-mcp-config"]
    if os.getenv("SEO_BOT_CLAUDE_MODEL"):
        cmd += ["--model", os.environ["SEO_BOT_CLAUDE_MODEL"]]
    # Variadic options go last so the prompt is never read as a tool name.
    cmd += ["--tools", "Read", "--allowedTools", "Read"] if read_dir else ["--tools", ""]

    with tempfile.TemporaryDirectory(prefix="seo-bot-") as workdir:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=read_dir or workdir, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=CLAUDE_CODE_TIMEOUT)
        except asyncio.TimeoutError as exc:
            proc.kill()
            raise AIError(f"Claude Code took longer than {CLAUDE_CODE_TIMEOUT} seconds.") from exc
        except OSError as exc:
            raise AIError(f"Could not start Claude Code: {exc}") from exc

    text = out.decode(errors="replace").strip()
    try:
        data = json.loads(text) if text else {}
    except json.JSONDecodeError:
        data = {}
    if proc.returncode != 0 or data.get("is_error"):
        detail = data.get("result") or err.decode(errors="replace").strip()[-400:] or text[-400:]
        if "login" in detail.lower() or "auth" in detail.lower():
            detail += " (Log in once with `claude` or create a token with `claude setup-token`.)"
        raise AIError(f"Claude Code failed: {detail}")
    if isinstance(data.get("structured_output"), dict):
        return data["structured_output"]
    try:  # fall back to JSON in the plain result text
        return json.loads(data.get("result", ""))
    except (json.JSONDecodeError, TypeError) as exc:
        raise AIError("Claude Code didn't return the expected structured answer.") from exc


async def _structured_call(system: str, user: str, schema: dict, max_tokens: int, effort: str) -> dict:
    if not ai_enabled():
        raise AIError(_not_enabled_message())
    if provider() == "claude-code":
        return await _claude_code_call(system, user, schema)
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


ALT_SCHEMA = {
    "type": "object",
    "properties": {
        "decorative": {"type": "boolean", "description": "True if the image is purely decorative and needs no description"},
        "alt": {"type": "string", "description": "Alt text, 5-15 words, no 'image of'"},
    },
    "required": ["decorative", "alt"],
    "additionalProperties": False,
}

ALT_SYSTEM = """You write image alt text for a business website.
Describe what the image actually shows, in 5-15 plain words, as a visitor using a screen reader would need it.
Don't start with "image of" or "picture of". Don't stuff keywords. Don't guess names, brands or places you can't see.
Set decorative=true only for backgrounds, dividers and abstract shapes that carry no meaning."""


async def _describe_image_claude_code(image_url: str, page_context: str) -> dict:
    import httpx  # local import: only needed here

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30) as http:
            resp = await http.get(image_url)
    except httpx.HTTPError as exc:
        raise AIError(f"Could not download the image: {exc}") from exc
    kind = resp.headers.get("content-type", "").split(";")[0]
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(kind)
    if resp.status_code != 200 or ext is None:
        raise AIError(f"Not a supported image ({resp.status_code}, {kind or 'unknown type'}).")
    with tempfile.TemporaryDirectory(prefix="seo-bot-img-") as folder:
        path = Path(folder) / f"image{ext}"
        path.write_bytes(resp.content)
        return await _claude_code_call(
            ALT_SYSTEM,
            f"Read the image file {path} and write its alt text. The image is on the page: {page_context[:300]}",
            ALT_SCHEMA,
            read_dir=folder,
        )


async def describe_image(image_url: str, page_context: str) -> dict:
    """Ask Claude to look at an image and write alt text for it."""
    if not ai_enabled():
        raise AIError(_not_enabled_message())
    if provider() == "claude-code":
        return await _describe_image_claude_code(image_url, page_context)
    try:
        message = await client().beta.messages.create(
            model=MODEL,
            max_tokens=4000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=ALT_SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": ALT_SCHEMA}},
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "url", "url": image_url}},
                    {"type": "text", "text": f"This image is on the page: {page_context[:300]}"},
                ],
            }],
        )
    except anthropic.AuthenticationError as exc:
        raise AIError("Invalid Anthropic API key.") from exc
    except anthropic.RateLimitError as exc:
        raise AIError("Rate limited by the Claude API. Wait a minute and try again.") from exc
    except anthropic.APIStatusError as exc:
        raise AIError(f"Claude API error ({exc.status_code}): {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise AIError("Could not reach the Claude API.") from exc
    return _extract_json(message)
