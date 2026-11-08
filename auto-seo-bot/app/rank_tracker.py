"""Google rank tracking through SerpAPI.

Scraping Google directly breaks its terms of service and gets blocked quickly,
so positions come from SerpAPI (https://serpapi.com). Set SERPAPI_KEY to enable.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

import httpx

from . import db

SERPAPI_URL = "https://serpapi.com/search.json"


class RankError(RuntimeError):
    pass


def rank_enabled() -> bool:
    return bool(os.getenv("SERPAPI_KEY"))


def clean_domain(domain: str) -> str:
    domain = domain.strip().lower()
    if "://" in domain:
        domain = urlparse(domain).netloc
    domain = domain.split("/")[0]
    return domain[4:] if domain.startswith("www.") else domain


def find_position(organic_results: list[dict], domain: str) -> tuple[int | None, str | None]:
    """Return (1-based position, url) of the first result on `domain`."""
    for i, result in enumerate(organic_results, start=1):
        link = result.get("link", "")
        host = clean_domain(link)
        if host == domain or host.endswith("." + domain):
            return result.get("position", i), link
    return None, None


async def check_keyword(keyword: str, domain: str, country: str = "us") -> tuple[int | None, str | None]:
    key = os.getenv("SERPAPI_KEY")
    if not key:
        raise RankError("SERPAPI_KEY is not set. Add it to your environment to track rankings.")
    params = {"engine": "google", "q": keyword, "gl": country, "num": 100, "api_key": key}
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            resp = await client.get(SERPAPI_URL, params=params)
        except httpx.HTTPError as exc:
            raise RankError(f"Could not reach SerpAPI: {exc}") from exc
    if resp.status_code != 200:
        raise RankError(f"SerpAPI error {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    if "error" in data:
        raise RankError(f"SerpAPI: {data['error']}")
    return find_position(data.get("organic_results", []), clean_domain(domain))


async def check_all() -> list[str]:
    """Check every tracked keyword and store the result. Returns error messages."""
    errors = []
    for kw in db.list_keywords():
        try:
            position, url = await check_keyword(kw["keyword"], kw["domain"], kw["country"])
        except RankError as exc:
            errors.append(f"{kw['keyword']}: {exc}")
            continue
        db.save_ranking(kw["id"], position, url)
    return errors
