"""Same-domain website crawler that collects the raw data the auditor needs."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "KriyonAutoSEOBot/1.0 (+https://github.com/kriyonsoftworks)"
SKIP_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".pdf", ".zip", ".mp4",
    ".mp3", ".css", ".js", ".ico", ".xml", ".json", ".woff", ".woff2",
)


@dataclass
class Page:
    url: str
    status: int
    load_ms: int
    html: str = ""
    size_bytes: int = 0
    redirected_to: str | None = None
    error: str | None = None
    internal_links: list[str] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)


@dataclass
class CrawlResult:
    start_url: str
    pages: list[Page]
    robots_txt: str | None
    sitemap_found: bool
    https: bool
    broken_links: list[tuple[str, str, int]]  # (source page, link, status)
    unreachable_links: list[tuple[str, str]] = field(default_factory=list)  # (source page, link)
    duplicate_hosts: list[str] = field(default_factory=list)  # addresses showing the site without redirecting
    is_odoo: bool = False
    skipped_by_robots: list[str] = field(default_factory=list)


def normalize_url(url: str) -> str:
    url, _ = urldefrag(url.strip())
    parsed = urlparse(url)
    path = parsed.path or "/"
    return parsed._replace(path=path, netloc=parsed.netloc.lower()).geturl()


def same_site(url: str, root_netloc: str) -> bool:
    netloc = urlparse(url).netloc.lower()
    return netloc == root_netloc or netloc == "www." + root_netloc or "www." + netloc == root_netloc


def extract_links(html: str, base_url: str, root_netloc: str) -> tuple[list[str], list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    internal, external = [], []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absolute = normalize_url(urljoin(base_url, href))
        if urlparse(absolute).scheme not in ("http", "https"):
            continue
        (internal if same_site(absolute, root_netloc) else external).append(absolute)
    return list(dict.fromkeys(internal)), list(dict.fromkeys(external))


async def _fetch(client: httpx.AsyncClient, url: str) -> Page:
    start = time.perf_counter()
    try:
        resp = await client.get(url)
    except httpx.HTTPError as exc:
        return Page(url=url, status=0, load_ms=0, error=str(exc) or type(exc).__name__)
    load_ms = int((time.perf_counter() - start) * 1000)
    content_type = resp.headers.get("content-type", "")
    html = resp.text if "html" in content_type else ""
    final_url = str(resp.url)
    return Page(
        url=url,
        status=resp.status_code,
        load_ms=load_ms,
        html=html,
        size_bytes=len(resp.content),
        redirected_to=final_url if normalize_url(final_url) != url else None,
    )


async def _check_link(client: httpx.AsyncClient, url: str) -> int:
    try:
        resp = await client.head(url)
        if resp.status_code in (405, 403):  # some servers reject HEAD
            resp = await client.get(url)
        return resp.status_code
    except httpx.HTTPError:
        return 0


def host_variants(url: str) -> list[str]:
    """Other common addresses for the same homepage: http/https and with/without www."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    bare = host[4:] if host.startswith("www.") else host
    if bare.count(".") < 1 or bare.replace(".", "").replace(":", "").isdigit():
        return []  # IP addresses / localhost have no www variant
    variants = {f"{scheme}://{h}/" for scheme in ("http", "https") for h in (bare, "www." + bare)}
    variants.discard(normalize_url(f"{parsed.scheme}://{host}/"))
    return sorted(variants)


async def find_duplicate_hosts(client: httpx.AsyncClient, start_url: str) -> list[str]:
    """Addresses that serve the site themselves instead of redirecting to start_url."""
    main = urlparse(start_url)
    main_root = normalize_url(f"{main.scheme}://{main.netloc}/")

    async def check(variant: str) -> str | None:
        try:
            resp = await client.get(variant)
        except httpx.HTTPError:
            return None  # not reachable: not a duplicate
        if resp.status_code == 200 and normalize_url(str(resp.url)) != main_root:
            return variant
        return None

    results = await asyncio.gather(*(check(v) for v in host_variants(start_url)))
    return [r for r in results if r]


async def crawl(start_url: str, max_pages: int = 25, check_external: bool = True) -> CrawlResult:
    if not urlparse(start_url).scheme:
        start_url = "https://" + start_url
    start_url = normalize_url(start_url)

    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        timeout=15.0,
    ) as client:
        # Follow redirects first (e.g. http://site.com -> https://www.site.com) so
        # HTTPS, robots.txt and the sitemap are checked on the address visitors
        # actually end up at, not the one that was typed in.
        try:
            first = await client.get(start_url)
            if first.status_code < 400:
                start_url = normalize_url(str(first.url))
        except httpx.HTTPError:
            pass  # the page fetch below records the error
        root = urlparse(start_url)
        root_netloc = root.netloc.lower()
        duplicate_hosts = await find_duplicate_hosts(client, start_url)

        robots_resp, sitemap_resp = await asyncio.gather(
            client.get(f"{root.scheme}://{root.netloc}/robots.txt"),
            client.get(f"{root.scheme}://{root.netloc}/sitemap.xml"),
            return_exceptions=True,
        )
        robots_txt = (
            robots_resp.text
            if isinstance(robots_resp, httpx.Response) and robots_resp.status_code == 200
            else None
        )
        sitemap_found = (
            isinstance(sitemap_resp, httpx.Response) and sitemap_resp.status_code == 200
        ) or bool(robots_txt and "sitemap:" in robots_txt.lower())

        robots = RobotFileParser()
        robots.parse((robots_txt or "").splitlines())

        def allowed(url: str) -> bool:
            return robots.can_fetch(USER_AGENT, url)

        skipped: list[str] = []
        queue: list[str] = [start_url]
        seen: set[str] = {start_url}
        pages: list[Page] = []

        while queue and len(pages) < max_pages:
            batch = queue[: min(5, max_pages - len(pages))]
            queue = queue[len(batch):]
            for page in await asyncio.gather(*(_fetch(client, u) for u in batch)):
                if page.html:
                    page.internal_links, page.external_links = extract_links(
                        page.html, page.redirected_to or page.url, root_netloc
                    )
                    for link in page.internal_links:
                        if link not in seen and not link.lower().endswith(SKIP_EXTENSIONS):
                            seen.add(link)
                            if allowed(link):
                                queue.append(link)
                            else:
                                skipped.append(link)  # site owner asked bots not to crawl it
                pages.append(page)

        # Broken links: crawled pages that failed + a sample of external links.
        crawled_status = {p.url: p.status for p in pages}
        broken: list[tuple[str, str, int]] = []
        for p in pages:
            for link in p.internal_links:
                status = crawled_status.get(link)
                if status is not None and (status == 0 or status >= 400):
                    broken.append((p.url, link, status))

        if check_external:
            externals = list(dict.fromkeys(l for p in pages for l in p.external_links))[:40]
            statuses = await asyncio.gather(*(_check_link(client, l) for l in externals))
            ext_status = dict(zip(externals, statuses))
            unreachable: list[tuple[str, str]] = []
            for p in pages:
                for link in p.external_links:
                    s = ext_status.get(link)
                    if s == 0:
                        # No response: could be a firewall or a site that blocks bots,
                        # so don't call it broken.
                        unreachable.append((p.url, link))
                    elif s is not None and s >= 400 and s not in (401, 403, 429, 999):
                        # 401/403/429/999 usually mean "bots not welcome", not broken.
                        broken.append((p.url, link, s))
        else:
            unreachable = []

    return CrawlResult(
        start_url=start_url,
        pages=pages,
        robots_txt=robots_txt,
        sitemap_found=sitemap_found,
        https=root.scheme == "https",
        broken_links=broken,
        unreachable_links=unreachable,
        duplicate_hosts=duplicate_hosts,
        is_odoo=any('content="Odoo' in p.html[:5000] for p in pages[:1]),
        skipped_by_robots=skipped,
    )
