"""Read-only access to Google Search Console, and the analysis an SEO expert does with it.

Setup (free, one time): see README "Connect Google Search Console".
    GSC_SERVICE_ACCOUNT_JSON   path to the service-account key file, or the JSON itself
    GSC_SITE_URL               the property exactly as in Search Console, e.g.
                               https://www.kriyonsoftworks.com/   (or sc-domain:kriyonsoftworks.com)

Search Console data arrives 2-3 days late, so periods end 3 days ago.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import quote, urlparse

import httpx

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
API = "https://searchconsole.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"


class GSCError(RuntimeError):
    pass


def gsc_enabled() -> bool:
    return bool(os.getenv("GSC_SERVICE_ACCOUNT_JSON") and os.getenv("GSC_SITE_URL"))


def _credentials_info() -> dict:
    raw = os.getenv("GSC_SERVICE_ACCOUNT_JSON", "").strip()
    try:
        if raw.startswith("{"):
            return json.loads(raw)
        with open(raw) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise GSCError(f"Can't read the Search Console key (GSC_SERVICE_ACCOUNT_JSON): {exc}") from exc


def _access_token() -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    import google.auth.exceptions

    try:
        creds = service_account.Credentials.from_service_account_info(_credentials_info(), scopes=[SCOPE])
        creds.refresh(Request())
    except (ValueError, KeyError, google.auth.exceptions.GoogleAuthError) as exc:
        raise GSCError(f"Google rejected the Search Console key: {exc}") from exc
    return creds.token


@dataclass
class Row:
    keys: list[str]
    clicks: float
    impressions: float
    ctr: float
    position: float


def period(days: int, end_offset: int = 3) -> tuple[str, str]:
    end = date.today() - timedelta(days=end_offset)
    return (end - timedelta(days=days - 1)).isoformat(), end.isoformat()


async def query(dimensions: list[str], days: int = 28, row_limit: int = 1000,
                end_offset: int = 3, transport: httpx.AsyncBaseTransport | None = None,
                token: str | None = None) -> list[Row]:
    site = os.getenv("GSC_SITE_URL", "")
    start, end = period(days, end_offset)
    token = token or await asyncio.to_thread(_access_token)
    body = {"startDate": start, "endDate": end, "dimensions": dimensions, "rowLimit": row_limit}
    async with httpx.AsyncClient(timeout=60, transport=transport) as client:
        try:
            resp = await client.post(API.format(site=quote(site, safe="")), json=body,
                                     headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise GSCError(f"Could not reach Google Search Console: {exc}") from exc
    if resp.status_code == 403:
        raise GSCError("Search Console said 'no permission'. Add the service account's email as a user of "
                       f"the property {site} (Search Console > Settings > Users and permissions).")
    if resp.status_code >= 400:
        raise GSCError(f"Search Console error {resp.status_code}: {resp.text[:300]}")
    return [Row(r["keys"], r["clicks"], r["impressions"], r["ctr"], r["position"])
            for r in resp.json().get("rows", [])]


# Analysis ----------------------------------------------------------------------------------
# Rough click-through rates by Google position. Below half of these = the title/description
# isn't attracting clicks.
EXPECTED_CTR = {1: 0.28, 2: 0.15, 3: 0.11, 4: 0.08, 5: 0.06, 6: 0.05, 7: 0.04, 8: 0.03, 9: 0.03, 10: 0.025}


def low_ctr_pages(page_rows: list[Row], min_impressions: int = 50) -> list[Row]:
    """Pages Google shows on page 1 that people rarely click: their title/description needs work."""
    out = []
    for r in page_rows:
        pos = round(r.position)
        if r.impressions >= min_impressions and 1 <= pos <= 10 and r.ctr < EXPECTED_CTR[pos] / 2:
            out.append(r)
    return sorted(out, key=lambda r: r.impressions, reverse=True)


def striking_distance(page_query_rows: list[Row], min_impressions: int = 20) -> list[Row]:
    """Searches where a page ranks 8-20: a little improvement can bring it to page 1."""
    out = [r for r in page_query_rows if 8 <= r.position <= 20 and r.impressions >= min_impressions]
    return sorted(out, key=lambda r: r.impressions, reverse=True)


def article_topics(query_rows: list[Row], min_impressions: int = 10, limit: int = 5) -> list[str]:
    """Searches people use where the site is barely visible (position > 20): good article topics."""
    rows = [r for r in query_rows if r.position > 20 and r.impressions >= min_impressions
            and len(r.keys[0].split()) >= 2]
    rows.sort(key=lambda r: r.impressions, reverse=True)
    return [r.keys[0] for r in rows[:limit]]


def queries_for_page(page_query_rows: list[Row], page_url: str, limit: int = 8) -> list[str]:
    """Top searches that show a page, to tell the AI what people actually look for."""
    path = urlparse(page_url).path or "/"
    rows = [r for r in page_query_rows if (urlparse(r.keys[0]).path or "/") == path]
    rows.sort(key=lambda r: r.impressions, reverse=True)
    return [r.keys[1] for r in rows[:limit]]


async def summary(days: int = 7, transport=None, token=None) -> dict:
    """Clicks, impressions and average position for the last `days`, and the period before."""
    async def totals(offset: int) -> dict:
        rows = await query(["date"], days=days, end_offset=offset, transport=transport, token=token)
        clicks = sum(r.clicks for r in rows)
        impressions = sum(r.impressions for r in rows)
        pos = (sum(r.position * r.impressions for r in rows) / impressions) if impressions else None
        return {"clicks": int(clicks), "impressions": int(impressions),
                "position": round(pos, 1) if pos else None}
    now, before = await asyncio.gather(totals(3), totals(3 + days))
    return {"days": days, "now": now, "before": before}
