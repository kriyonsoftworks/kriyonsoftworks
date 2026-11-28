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

## 🤖 Autopilot: SEO without daily work (Odoo websites)

The autopilot runs on a schedule (e.g. every Monday) and:

1. **Audits** your live website.
2. **Fixes safe problems directly in Odoo:** page titles, Google descriptions, image alt text (Claude looks at each image),
   and robots.txt for utility pages such as cart, login and wishlist. Only pages with a problem are touched, at most
   `AUTOPILOT_MAX_CHANGES` changes per run.
3. **Checks the live site** to confirm each change is visible.
4. **Writes one article** for the next keyword in the queue and saves it in your Odoo blog as an **unpublished draft**.
5. **Emails you a report.**

Your weekly job is about 10 minutes: read the report, review the draft in Odoo, click **Publish**.
Every change is logged with its old value, and **Undo** on the Autopilot page restores it.

It does **not** publish articles, change page layouts, or edit legal pages. Those stay with a person.

### Which AI? Use your Claude Pro plan (no API credit needed)

Set `SEO_BOT_AI=claude-code` and the bot uses **Claude Code**, which is included in Claude Pro/Max,
instead of the paid API. Setup on Ubuntu, once:

```bash
curl -fsSL https://claude.ai/install.sh | bash     # installs Claude Code
claude                                             # log in with your claude.ai account, then /exit
claude setup-token                                 # creates a 1-year token for scheduled runs
which claude                                       # note the full path
```

Put the token in `.env` as `CLAUDE_CODE_OAUTH_TOKEN=...` and the path as `SEO_BOT_CLAUDE_BIN=...`.

Good to know:
- It shares your Pro usage limits with claude.ai chat. One weekly run (a few fixes + one article) is small.
- The bot runs Claude Code in an empty folder with no tools (only *Read* for a downloaded image), and never
  passes `ANTHROPIC_API_KEY` to it, so it can't bill an API key by accident.
- Pro is meant for your own use. If you offer this bot to **clients**, use `SEO_BOT_AI=api` with an API key.

Alternatively `SEO_BOT_AI=api` + `ANTHROPIC_API_KEY` uses the paid API, and `SEO_BOT_AI=none` runs without AI
(audit, robots.txt and reports still work).

### Setup

1. **Create a dedicated Odoo user** (Settings → Users → New) with *Website: Editor and Designer* rights (and Blog access).
   Don't use your admin account.
2. Log in as that user → **Preferences → Account Security → New API Key**. Keep it secret: never paste it in chats or email.
3. Put the settings in a `.env` file (see `.env.example`): `SEO_BOT_SITE`, `ODOO_URL`, `ODOO_API_KEY`, the AI settings
   above, and optionally the SMTP settings for the email report.
4. Start the dashboard, open **Autopilot**, add a few article keywords, and click **👀 Preview (change nothing)**.
   Check the planned changes, then click **▶ Run now**.

### 🛡 Website watch (every hour)

`python -m app.cli monitor` checks, without AI and without changing anything:

- the site is online (homepage + any pages in `SEO_MONITOR_URLS`, comma-separated) and not very slow
- the homepage isn't set to *noindex* (meta tag or `X-Robots-Tag` header)
- robots.txt doesn't block the whole site
- the homepage still has a title and meta description
- the HTTPS certificate doesn't expire within 14 days

It emails you when a problem appears, a reminder every 24 hours while it lasts, and when it's fixed. The server setup
script schedules it hourly; results also show on the Autopilot page (with a **Check now** button).

### 🖥 Server watch (every 10 minutes)

`python -m app.cli monitor --server-only` checks the server the bot runs on and emails you:

| Check | Email when | Protection |
|---|---|---|
| Disk space | less than **1 GB** free (`SERVER_DISK_WARN_GB`) | below **200 MB** (`SERVER_DISK_STOP_MB`) the disk counts as full and the Autopilot **refuses to run** until space is freed |
| CPU | 15-minute load above **90%** of all cores (`SERVER_CPU_WARN_PCT`) | the Autopilot **postpones** its run |
| Memory | less than **10%** available (`SERVER_MEM_WARN_PCT`) | the Autopilot **postpones** its run |

The bot never shuts down the whole server (it would then be unable to alert you or recover); it pauses its own heavy
work. The setup script also caps system logs at 200 MB so they can't fill a small disk.

**Server disk full? Free space safely:**

```bash
sudo journalctl --vacuum-size=100M        # old system logs
sudo apt-get clean                        # downloaded package files
rm -f ~/kriyon-auto-seo-bot*.zip          # old uploaded zips
du -sh ~/* ~/auto-seo-bot/* | sort -h     # see what's big
```

If it fills up again, make the boot volume bigger in Oracle (Always Free includes 200 GB in total).

### 🧑‍💼 SEO manager mode (Google Search Console)

With Search Console connected, every daily run also works like an SEO expert:

- **Titles people don't click:** pages Google shows on page 1 with far fewer clicks than normal for their position get a
  new title and description, written for the searches people actually use (max `AUTOPILOT_GSC_REWRITES`=2 pages per
  run, each page at most once every 30 days; undoable).
- **Content ideas** from searches where the site is barely visible appear in the report (with articles on, they're queued as article topics instead).
- **Articles** (only with `AUTOPILOT_ARTICLES=on`, which needs Odoo's Blog app; off by default) are written on `AUTOPILOT_ARTICLE_DAYS` (default `Mon,Thu`) as drafts and **published automatically
  after `AUTOPILOT_PUBLISH_AFTER_DAYS`=3 days** unless you delete the draft in Odoo (= reject). You can edit it
  before then. Set it to `0` to always publish by hand.
- **Weekly report** (on `AUTOPILOT_REPORT_DAY`, default Monday): Google clicks, impressions and position vs the week
  before, searches close to page 1, and **one 10-minute task for you** (Google Business Profile, directories,
  reviews, LinkedIn...). Other days only email when something changed.

**Connect Google Search Console (free, about 10 minutes):**

1. Open https://console.cloud.google.com → create a project (e.g. `seo-bot`). No billing account is needed.
2. **APIs & Services → Library →** search **"Google Search Console API" → Enable**.
3. **IAM & Admin → Service Accounts → Create service account** (name `seo-bot`) → Done.
4. Open it → **Keys → Add key → Create new key → JSON**. A `.json` file downloads. Keep it secret.
5. Copy the service account's **email** (like `seo-bot@your-project.iam.gserviceaccount.com`).
6. In **Search Console → Settings → Users and permissions → Add user**: paste that email, permission **Restricted**
   (read-only).
7. Put the key on the server and point the bot to it:

```bash
scp ~/Downloads/your-key.json ubuntu@SERVER_IP:~/auto-seo-bot/gsc-key.json
ssh ubuntu@SERVER_IP "chmod 600 ~/auto-seo-bot/gsc-key.json"
```

and in `.env`: `GSC_SERVICE_ACCOUNT_JSON=/home/ubuntu/auto-seo-bot/gsc-key.json` and
`GSC_SITE_URL=https://www.kriyonsoftworks.com/` (exactly as the property is named in Search Console).

### Run it every week automatically

**Option A: cron (any Linux machine that's on at that time).** Run `crontab -e` and add:

```
# Every day 07:00
0 7 * * *  cd $HOME/auto-seo-bot && set -a && . ./.env && set +a && .venv/bin/python -m app.cli autopilot >> autopilot.log 2>&1
```

**Option B: systemd timer (recommended on a server).** Create `/etc/systemd/system/seo-autopilot.service`:

```
[Unit]
Description=Kriyon SEO autopilot

[Service]
Type=oneshot
User=YOUR_USER
WorkingDirectory=/home/YOUR_USER/auto-seo-bot
EnvironmentFile=/home/YOUR_USER/auto-seo-bot/.env
ExecStart=/home/YOUR_USER/auto-seo-bot/.venv/bin/python -m app.cli autopilot
```

and `/etc/systemd/system/seo-autopilot.timer`:

```
[Unit]
Description=Run the SEO autopilot weekly

[Timer]
OnCalendar=Mon 07:00
Persistent=true

[Install]
WantedBy=timers.target
```

Then: `sudo systemctl daemon-reload && sudo systemctl enable --now seo-autopilot.timer`.
`Persistent=true` makes a missed run happen when the machine is next switched on.

Command-line options: `python -m app.cli autopilot --dry-run` (preview), `--no-article`, and
`python -m app.cli queue-keyword "odoo implementation steps" "odoo for manufacturing"`.

## 🐙 Run it on GitHub Actions (free, no card)

GitHub runs the bot on its own machines on a schedule. Nothing to host, and without a payment method on file GitHub
can't bill you (runs just pause if the free minutes ever run out).

| Workflow | When | |
|---|---|---|
| **SEO Autopilot** | daily 07:00 India time (+ Run workflow button: live / preview) | fixes and SEO manager |
| **SEO Website watch** | every 2 hours (+ button) | emails you on problems |
| **SEO Undo a change** | button | type the change number from the dashboard |

After every run the bot saves its history (`data/seo_bot.db`) and refreshes **`DASHBOARD.md`** in the repository,
so the next run remembers everything and you can see all data on GitHub (also in the GitHub mobile app).
Use a **private** repository: about 2,000 free minutes/month; this setup uses roughly 600-1,000.

**Secrets** (Settings → Secrets and variables → Actions → *Secrets*): `CLAUDE_CODE_OAUTH_TOKEN`, `ODOO_API_KEY`,
`SMTP_PASSWORD`, `GSC_SERVICE_ACCOUNT_JSON` (paste the whole JSON key file).

**Variables** (same page → *Variables*): `SEO_BOT_SITE`, `ODOO_URL` (both `https://www.kriyonsoftworks.com`),
`SMTP_USER`, `REPORT_TO`, `GSC_SITE_URL` (`https://www.kriyonsoftworks.com/`). Optional: `SEO_MONITOR_KNOWN_ISSUES` (checks you already know about, e.g. `robots_sitemap`: no reminders, but you're told when fixed), `SEO_BOT_CLAUDE_MODEL` (e.g. `sonnet` or `haiku` to use less of your Claude plan), `SEO_MONITOR_URLS`,
`AUTOPILOT_ARTICLE_DAYS`, `AUTOPILOT_PUBLISH_AFTER_DAYS`, `AUTOPILOT_REPORT_DAY`, `AUTOPILOT_MAX_CHANGES`.

To change a schedule, edit the `cron:` line in `.github/workflows/*.yml` (times are UTC; India = UTC+5:30).

## ☁️ Run it online for free (Oracle Cloud Always Free)

1. Create an Oracle Cloud account and an **Ubuntu 24.04** server (Always Free shape).
2. In your domain's DNS, add an **A record**: `seo` → the server's public IP.
3. In Oracle: **Networking → Virtual cloud networks → your VCN → Security Lists → Default** → add
   **Ingress rules** for TCP ports **80** and **443** from `0.0.0.0/0`.
4. Copy the bot to the server and run the setup script:

```bash
scp kriyon-auto-seo-bot.zip ubuntu@SERVER_IP:~
ssh ubuntu@SERVER_IP
sudo apt-get install -y unzip && unzip -o kriyon-auto-seo-bot.zip
cd auto-seo-bot && bash deploy/setup-server.sh seo.kriyonsoftworks.com
```

The script installs everything, opens the server firewall, sets up HTTPS, keeps the dashboard running, schedules the
Autopilot every Monday 07:00 (server time, UTC by default), and **creates a dashboard password** (shown once, also
stored in `.env`). Then follow the "Next" steps it prints.

⚠️ Always keep `SEO_BOT_PASSWORD` set on a public server: without it anyone could run the Autopilot on your website.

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
  ai.py            Claude integration via the API or Claude Code (action plan, meta tags, articles, image alt text)
  rank_tracker.py  Google positions via SerpAPI
  autopilot.py     scheduled audit + safe fixes in Odoo + article drafts, with undo
  odoo_client.py   Odoo JSON-2 API client
  notify.py        email report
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
