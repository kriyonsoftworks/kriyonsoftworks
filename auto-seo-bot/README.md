# Kriyon Auto SEO Bot

An all-in-one SEO automation dashboard by **Kriyon Softworks**. Enter a website and the bot will:

| Feature | What it does |
|---|---|
| 🔍 **Site audit** | Crawls up to 200 pages and checks 20+ SEO factors: titles, meta descriptions, H1/H2, alt text, canonical, noindex, viewport, Open Graph, JSON-LD schema, `lang`, thin content, slow or heavy pages, broken internal and external links, duplicate titles and descriptions, HTTPS, robots.txt and sitemap.xml. Gives a score out of 100. |
| 🧭 **AI SEO advisor** | Made for people who don't know SEO. Click **"Tell me what to do"** and the bot turns the audit into a simple, prioritized plan: what to fix first, step-by-step instructions, who should do it (you or a developer), time needed, quick wins, a 4-week schedule, articles to publish and keywords to track. **Works without any API key** (free basic plan); with a Claude key the plan becomes personal, with article ideas and keyword suggestions, in English, Hindi, Hinglish, Marathi, Gujarati, Tamil or Telugu. |
| 💡 **Plain-language help** | Every problem has a "What does this mean & how to fix?" explanation. Works without any API key. |
| ✨ **AI meta-tag fixes** | One click: Claude rewrites the title, meta description, H1, Open Graph tags and JSON-LD for the pages with the most issues, as copy-paste-ready HTML. |
| ✍️ **AI content generator** | Give a keyword, audience and tone, and Claude writes a full SEO article (title, meta description, slug, secondary keywords, Markdown body with FAQ). Download it as `.md`. |
| 📈 **Rank tracking** | Tracks your domain's Google position (top 100) per keyword and country, with change arrows and a trend sparkline. |
| 🔌 **JSON API + CLI** | `POST /api/audit` for integrations; `python -m app.cli` for cron jobs and CI. |

## How to use it (no SEO knowledge needed)

1. Enter your website and click **Run audit**.
2. Click **🧭 Tell me what to do** and pick your language.
3. Do the **quick wins** first, then follow the steps in order. Send developer steps to your developer.
4. Click **Auto-fix meta tags** and paste the ready-made tags into your pages.
5. Click **Write it** next to the suggested articles, review them, and publish.
6. Click **Track these keywords**, then re-run the audit every month to see your progress.

## Quick start

```bash
cd auto-seo-bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env         # then fill in your keys
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload
```

Open http://localhost:8000.

### API keys

| Variable | Needed for | Where to get it |
|---|---|---|
| `ANTHROPIC_API_KEY` | AI meta tags + content generation | https://console.anthropic.com |
| `SERPAPI_KEY` | Google rank tracking | https://serpapi.com |

Without any key, the bot still audits sites, scores them, explains every problem and writes a **free basic action plan**.

| Feature | No key | No key + Claude Pro plan | With `ANTHROPIC_API_KEY` | With `SERPAPI_KEY` |
|---|---|---|---|---|
| Site audit, score, plain-language help | ✅ | ✅ | ✅ | ✅ |
| "Tell me what to do" plan | ✅ basic (free) | ✅ AI plan via copy-paste | ✅ AI plan, automatic | |
| Meta-tag fixes, content writer | | ✅ via copy-paste | ✅ automatic | |
| Google rank tracking | | | | ✅ |

### Free AI with your Claude Pro plan

A Claude Pro subscription does not include API credit, but it does include Claude on claude.ai.
The bot uses that: next to every AI feature there is a **📋 Copy … for Claude.ai** button.

1. Click it. The bot copies a ready-made request containing your audit data (or article details).
2. Click **Open Claude.ai ↗**, paste into a new chat (Ctrl+V) and send.
3. Claude replies with your personal plan, paste-ready meta tags, or the full article.

No API key and no extra cost; Claude Pro's normal usage limits apply.

Optional settings: `SEO_BOT_MODEL` (default `claude-opus-5-5`), `SEO_BOT_MAX_PAGES` (default 25), `SEO_BOT_DB` (default `seo_bot.db`).

## Docker

```bash
docker build -t kriyon-seo-bot .
docker run -p 8000:8000 -v seo-data:/data \
  -e ANTHROPIC_API_KEY=... -e SERPAPI_KEY=... kriyon-seo-bot
```

## Automation

```bash
# Audit from the terminal (add --json for machine-readable output)
python -m app.cli audit https://example.com --pages 30

# Check all tracked keywords: run daily with cron to build ranking history
0 6 * * * cd /path/to/auto-seo-bot && python -m app.cli check-ranks
```

JSON API:

```bash
curl -X POST localhost:8000/api/audit -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "max_pages": 10}'
```

## Project layout

```
app/
  main.py          FastAPI routes (dashboard + JSON API)
  crawler.py       async same-domain crawler, robots/sitemap, broken links
  auditor.py       rule-based SEO checks and scoring
  help.py          plain-language explanation for every issue
  planner.py       free rule-based action plan (no API key needed)
  prompts.py       ready-to-paste requests for claude.ai (free with a Claude Pro plan)
  ai.py            Claude integration (action plan, meta tags, articles)
  rank_tracker.py  Google positions via SerpAPI
  db.py            SQLite storage
  cli.py           command-line interface
  templates/       Jinja2 HTML pages
tests/             pytest suite (includes an end-to-end crawl of a local test site)
```

## Notes

- AI calls use Claude with structured JSON output, so results always come back in a usable format. If Claude declines a request, the API automatically retries it on a fallback model (`fallbacks: "default"`).
- Claude is told not to invent statistics, prices, reviews or addresses. Still, review AI content before you publish it.
- Rank tracking uses SerpAPI instead of scraping Google directly, because scraping breaks Google's terms and gets blocked.
- Run the tests with `pytest`.
