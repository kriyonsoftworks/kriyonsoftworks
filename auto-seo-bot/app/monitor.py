"""Hourly website watch. No AI, never changes the website: it only checks and emails.

Checks:
  site_up        homepage (and SEO_MONITOR_URLS) load with HTTP 200, not too slow
  indexable      homepage isn't marked noindex (meta tag or X-Robots-Tag header)
  robots         robots.txt doesn't block the whole site
  homepage_seo   homepage still has a title and a meta description
  https_cert     HTTPS certificate isn't about to expire

Emails only when something changes (problem found / fixed), plus a reminder every
24 hours while a problem continues, so you aren't flooded every hour.
"""

from __future__ import annotations

import asyncio
import os
import socket
import ssl
import time
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from . import db, notify, server_health
from .crawler import USER_AGENT

SLOW_SECONDS = 10
CERT_WARN_DAYS = 14
REMINDER_HOURS = 24

LABELS = {
    "site_up": "Website is online",
    "indexable": "Homepage can appear in Google",
    "robots": "robots.txt allows Google",
    "robots_sitemap": "robots.txt sitemap address",
    "homepage_seo": "Homepage has title and description",
    "https_cert": "HTTPS certificate is valid",
    "server_disk": "Server disk space",
    "server_cpu": "Server CPU",
    "server_memory": "Server memory",
}


def site() -> str:
    url = os.getenv("SEO_BOT_SITE") or os.getenv("ODOO_URL")
    if not url:
        raise RuntimeError("Set SEO_BOT_SITE to the website to monitor.")
    return url if urlparse(url).scheme else "https://" + url


def extra_urls() -> list[str]:
    return [u.strip() for u in os.getenv("SEO_MONITOR_URLS", "").split(",") if u.strip()]


def cert_days_left(host: str, port: int = 443) -> float:
    """Days until the HTTPS certificate of host expires."""
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=15) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            not_after = tls.getpeercert()["notAfter"]
    return (ssl.cert_time_to_seconds(not_after) - time.time()) / 86400


async def run_checks(client: httpx.AsyncClient | None = None) -> dict[str, tuple[bool, str]]:
    """Returns {check_name: (ok, detail)}. A check that couldn't run is left out."""
    results: dict[str, tuple[bool, str]] = {}
    home = site()
    own = client is None
    client = client or httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30)
    try:
        # Homepage + extra pages
        problems, html, headers = [], "", {}
        for url in [home, *extra_urls()]:
            start = time.perf_counter()
            try:
                resp = await client.get(url)
            except httpx.HTTPError as exc:
                problems.append(f"{url}: no response ({type(exc).__name__})")
                continue
            secs = time.perf_counter() - start
            if resp.status_code != 200:
                problems.append(f"{url}: HTTP {resp.status_code}")
            elif secs > SLOW_SECONDS:
                problems.append(f"{url}: very slow ({secs:.0f} s)")
            if url == home and resp.status_code == 200:
                html, headers = resp.text, resp.headers
        results["site_up"] = (not problems, "; ".join(problems) or "All pages load normally.")

        if html:
            soup = BeautifulSoup(html, "html.parser")
            robots_meta = soup.find("meta", attrs={"name": lambda v: v and v.lower() in ("robots", "googlebot")})
            noindex = (robots_meta and "noindex" in (robots_meta.get("content") or "").lower()) or \
                "noindex" in headers.get("x-robots-tag", "").lower()
            results["indexable"] = (not noindex, "Homepage is set to NOINDEX: it will drop out of Google!"
                                    if noindex else "Homepage can be indexed.")
            title = soup.find("title")
            desc = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "description"})
            missing = [n for n, ok in (("title", title and title.get_text(strip=True)),
                                       ("meta description", desc and (desc.get("content") or "").strip())) if not ok]
            results["homepage_seo"] = (not missing, f"Homepage is missing its {' and '.join(missing)}."
                                       if missing else "Title and description present.")

        # robots.txt
        try:
            robots = await client.get(urljoin(home, "/robots.txt"))
            if robots.status_code == 200:
                blocks_all, agent_all, bad_sitemaps = False, False, []
                for raw in robots.text.splitlines():
                    line = raw.split("#")[0].strip()
                    low = line.lower()
                    if low.startswith("user-agent:"):
                        agent_all = low.split(":", 1)[1].strip() == "*"
                    elif agent_all and low.replace(" ", "") == "disallow:/":
                        blocks_all = True
                    elif low.startswith("sitemap:"):
                        target = line.split(":", 1)[1].strip()
                        if not target.lower().startswith(("http://", "https://")):
                            bad_sitemaps.append(target)
                results["robots"] = (not blocks_all, "robots.txt blocks the WHOLE site from Google (Disallow: /)!"
                                     if blocks_all else "robots.txt doesn't block the site.")
                results["robots_sitemap"] = (
                    not bad_sitemaps,
                    f"robots.txt has an incomplete Sitemap address ({bad_sitemaps[0]}). It must be the full address, "
                    f"e.g. {urljoin(home, '/sitemap.xml')}" if bad_sitemaps else "Sitemap address in robots.txt is fine.")
        except httpx.HTTPError:
            pass
    finally:
        if own:
            await client.aclose()

    # HTTPS certificate
    parsed = urlparse(home)
    if parsed.scheme == "https":
        try:
            days = await asyncio.to_thread(cert_days_left, parsed.hostname)
            results["https_cert"] = (days > CERT_WARN_DAYS,
                                     f"HTTPS certificate expires in {days:.0f} days." if days > 0
                                     else "HTTPS certificate has EXPIRED!")
        except (OSError, ssl.SSLError, KeyError):
            pass  # network didn't allow a direct check; site_up covers broken HTTPS for visitors
    return results


def known_issues() -> set[str]:
    """Checks the owner already knows about (e.g. waiting for Odoo support): no reminders, but
    you're still told when they're fixed. SEO_MONITOR_KNOWN_ISSUES=robots_sitemap,https_cert"""
    return {n.strip() for n in os.getenv("SEO_MONITOR_KNOWN_ISSUES", "").split(",") if n.strip()}


def _hours_since(stamp: str | None) -> float:
    if not stamp:
        return 1e9
    then = datetime.strptime(stamp, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds() / 3600


async def run(client: httpx.AsyncClient | None = None, website: bool = True, server: bool = True) -> dict:
    """Run the checks, store them, email if something changed. Returns a summary."""
    results: dict[str, tuple[bool, str]] = {}
    if website:
        results.update(await run_checks(client))
    if server:
        results.update(server_health.checks())
    previous = db.monitor_state()
    known = known_issues()
    new_problems, fixed, reminders = [], [], []
    for name, (ok, detail) in results.items():
        before = previous.get(name)
        changed = before is None or bool(before["ok"]) != ok
        alert = False
        if not ok and name in known:
            detail = "(known issue, no reminders) " + detail
        elif not ok and (changed or _hours_since(before["alerted_at"]) >= REMINDER_HOURS):
            (new_problems if changed else reminders).append((name, detail))
            alert = True
        elif ok and before is not None and not before["ok"]:
            fixed.append((name, detail))
        db.save_monitor_check(name, ok, detail, changed, alert)

    if new_problems or reminders or fixed:
        where = os.getenv("SEO_BOT_SITE") or os.getenv("ODOO_URL") or "your server"
        lines = [f"Website & server watch for {where}", ""]
        for title, items in (("🚨 PROBLEM", new_problems), ("⏰ STILL A PROBLEM", reminders), ("✅ FIXED", fixed)):
            for name, detail in items:
                lines.append(f"{title}: {LABELS.get(name, name)}")
                lines.append(f"    {detail}")
        base = os.getenv("BOT_PUBLIC_URL")
        if base:
            lines += ["", f"Dashboard: {base.rstrip('/')}/autopilot"]
        if new_problems or reminders:
            subject = "🚨 Problem: " + ", ".join(LABELS.get(n, n) for n, _ in new_problems + reminders)
        else:
            subject = "✅ Fixed: " + ", ".join(LABELS.get(n, n) for n, _ in fixed)
        notify.send_email(subject[:150], "\n".join(lines))
    return {"results": results, "new_problems": new_problems, "reminders": reminders, "fixed": fixed}
