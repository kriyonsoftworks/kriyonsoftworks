"""Rule-based SEO checks. Pure functions so they are easy to test."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .crawler import CrawlResult, Page, normalize_url

TITLE_MIN, TITLE_MAX = 30, 60
DESC_MIN, DESC_MAX = 70, 160
THIN_CONTENT_WORDS = 300
SLOW_PAGE_MS = 2000
HEAVY_PAGE_BYTES = 2_000_000

SEVERITY_WEIGHT = {"critical": 10, "warning": 4, "info": 1}


@dataclass
class Issue:
    severity: str  # critical | warning | info
    code: str
    message: str
    url: str | None = None


@dataclass
class PageReport:
    url: str
    status: int
    load_ms: int
    title: str = ""
    meta_description: str = ""
    h1: list[str] = field(default_factory=list)
    word_count: int = 0
    images: int = 0
    images_missing_alt: int = 0
    canonical: str | None = None
    noindex: bool = False
    has_og: bool = False
    has_schema: bool = False
    has_viewport: bool = False
    lang: str | None = None
    text_excerpt: str = ""
    issues: list[Issue] = field(default_factory=list)


@dataclass
class AuditReport:
    url: str
    score: int
    pages: list[PageReport]
    site_issues: list[Issue]
    duplicates: list[dict] = field(default_factory=list)  # pages pointing to another canonical URL
    utility_pages: list[str] = field(default_factory=list)  # cart/login/... pages Google can reach
    live_robots: str | None = None  # robots.txt exactly as the live site serves it

    @property
    def all_issues(self) -> list[Issue]:
        issues = list(self.site_issues)
        for p in self.pages:
            issues.extend(p.issues)
        order = {"critical": 0, "warning": 1, "info": 2}
        return sorted(issues, key=lambda i: order.get(i.severity, 3))

    def counts(self) -> dict[str, int]:
        c = Counter(i.severity for i in self.all_issues)
        return {k: c.get(k, 0) for k in ("critical", "warning", "info")}

    def to_dict(self) -> dict:
        return asdict(self)


def analyze_page(page: Page) -> PageReport:
    report = PageReport(url=page.url, status=page.status, load_ms=page.load_ms)
    add = lambda sev, code, msg: report.issues.append(Issue(sev, code, msg, page.url))

    if page.error or page.status == 0:
        add("critical", "fetch_failed", f"Page could not be loaded: {page.error or 'no response'}")
        return report
    if page.status >= 400:
        add("critical", "http_error", f"Page returns HTTP {page.status}")
        return report
    if not page.html:
        return report

    soup = BeautifulSoup(page.html, "html.parser")

    # Title
    title_tag = soup.find("title")
    report.title = title_tag.get_text(strip=True) if title_tag else ""
    if not report.title:
        add("critical", "missing_title", "Missing <title> tag")
    elif len(report.title) < TITLE_MIN:
        add("warning", "short_title", f"Title is short ({len(report.title)} chars, aim for {TITLE_MIN}-{TITLE_MAX})")
    elif len(report.title) > TITLE_MAX:
        add("warning", "long_title", f"Title is long ({len(report.title)} chars, Google truncates after ~{TITLE_MAX})")

    # Meta description
    desc = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "description"})
    report.meta_description = (desc.get("content") or "").strip() if desc else ""
    if not report.meta_description:
        add("critical", "missing_description", "Missing meta description")
    elif len(report.meta_description) < DESC_MIN:
        add("warning", "short_description", f"Meta description is short ({len(report.meta_description)} chars, aim for {DESC_MIN}-{DESC_MAX})")
    elif len(report.meta_description) > DESC_MAX:
        add("warning", "long_description", f"Meta description is long ({len(report.meta_description)} chars, max ~{DESC_MAX})")

    # Headings
    report.h1 = [h.get_text(strip=True) for h in soup.find_all("h1")]
    if not report.h1:
        add("critical", "missing_h1", "No <h1> heading")
    elif len(report.h1) > 1:
        add("warning", "multiple_h1", f"{len(report.h1)} <h1> headings (use one)")
    if not soup.find("h2"):
        add("info", "missing_h2", "No <h2> subheadings to structure the content")

    # Images
    imgs = soup.find_all("img")
    report.images = len(imgs)
    def decorative(img) -> bool:
        # role="presentation"/"none" or aria-hidden mark an image as decorative on purpose;
        # an empty alt is the correct markup for those.
        return (img.get("role") or "").lower() in ("presentation", "none") or img.get("aria-hidden") == "true"

    report.images_missing_alt = sum(
        1 for i in imgs if not (i.get("alt") or "").strip() and not decorative(i)
    )
    if report.images_missing_alt:
        add("warning", "img_missing_alt", f"{report.images_missing_alt} of {report.images} images missing alt text")

    # Meta / technical tags
    canonical = soup.find("link", rel=lambda v: v and "canonical" in v)
    report.canonical = canonical.get("href") if canonical else None
    if not report.canonical:
        add("info", "missing_canonical", "No canonical URL tag")

    robots = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "robots"})
    report.noindex = bool(robots and "noindex" in (robots.get("content") or "").lower())
    if report.noindex:
        add("critical", "noindex", "Page is set to noindex and will not appear in Google")

    report.has_viewport = bool(soup.find("meta", attrs={"name": "viewport"}))
    if not report.has_viewport:
        add("warning", "missing_viewport", "No mobile viewport meta tag (hurts mobile ranking)")

    report.has_og = bool(soup.find("meta", property=lambda v: v and v.startswith("og:")))
    if not report.has_og:
        add("info", "missing_og", "No Open Graph tags (poor link previews on social media)")

    report.has_schema = bool(soup.find("script", type="application/ld+json"))
    if not report.has_schema:
        add("info", "missing_schema", "No JSON-LD structured data (schema.org)")

    html_tag = soup.find("html")
    report.lang = html_tag.get("lang") if html_tag else None
    if not report.lang:
        add("info", "missing_lang", "<html> tag has no lang attribute")

    # Content
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    report.word_count = len(text.split())
    report.text_excerpt = text[:3000]
    if report.word_count < THIN_CONTENT_WORDS:
        add("warning", "thin_content", f"Thin content ({report.word_count} words, aim for {THIN_CONTENT_WORDS}+)")

    # Performance
    if page.load_ms > SLOW_PAGE_MS:
        add("warning", "slow_page", f"Slow response ({page.load_ms} ms)")
    if page.size_bytes > HEAVY_PAGE_BYTES:
        add("warning", "heavy_page", f"Large HTML ({page.size_bytes // 1024} KB)")

    return report


def site_checks(result: CrawlResult, pages: list[PageReport]) -> list[Issue]:
    issues: list[Issue] = []
    if not result.https:
        issues.append(Issue("critical", "no_https", "Site is not served over HTTPS"))
    if result.robots_txt is None:
        issues.append(Issue("warning", "missing_robots", "No robots.txt found"))
    elif "disallow: /\n" in (result.robots_txt.lower() + "\n").replace("\r", ""):
        issues.append(Issue("critical", "robots_blocks_all", "robots.txt blocks the whole site (Disallow: /)"))
    for variant in result.duplicate_hosts:
        issues.append(Issue(
            "critical", "duplicate_host",
            f"Your site also opens at {variant} without redirecting to {result.start_url}. "
            "Google may treat it as a copy and show the wrong address.",
        ))
    if result.is_odoo:
        issues.append(Issue(
            "info", "odoo_subdomain",
            "This site runs on Odoo. If it was ever available at a <name>.odoo.com address, make sure that "
            "address redirects to your own domain (check Google Search Console > URL inspection > "
            "'Google-selected canonical').",
        ))
    for line in (result.robots_txt or "").splitlines():
        if line.lower().startswith("sitemap:"):
            target = line.split(":", 1)[1].strip()
            if not target.lower().startswith(("http://", "https://")):
                issues.append(Issue("warning", "robots_bad_sitemap",
                                    f"robots.txt Sitemap line isn't a full address ({target}); Google may ignore it"))
    if not result.sitemap_found:
        issues.append(Issue("warning", "missing_sitemap", "No sitemap.xml found"))

    # One issue per broken link, not one per page it appears on.
    by_link: dict[str, list] = {}
    for source, link, status in result.broken_links:
        by_link.setdefault(link, [status, []])[1].append(source)
    for link, (status, sources) in by_link.items():
        msg = f"Broken link → {link} (HTTP {status or 'no response'})"
        if len(sources) > 1:
            msg += f", found on {len(sources)} pages"
        issues.append(Issue("warning", "broken_link", msg, sources[0]))

    unreachable = sorted({link for _, link in result.unreachable_links})
    if unreachable:
        issues.append(Issue(
            "info", "unchecked_links",
            f"{len(unreachable)} external link(s) could not be checked (no response): "
            + ", ".join(unreachable[:5]) + ". Open them in your browser to confirm they work.",
        ))

    for field_name, code, label in (
        ("title", "duplicate_title", "title"),
        ("meta_description", "duplicate_description", "meta description"),
    ):
        counts = Counter(getattr(p, field_name) for p in pages if getattr(p, field_name))
        for value, n in counts.items():
            if n > 1:
                issues.append(Issue("warning", code, f'{n} pages share the same {label}: "{value[:80]}"'))
    return issues


def score(issues: list[Issue], page_count: int) -> int:
    penalty = sum(SEVERITY_WEIGHT.get(i.severity, 0) for i in issues)
    # Normalize so big sites aren't punished just for having more pages.
    per_page = penalty / max(page_count, 1) ** 0.5
    return max(0, min(100, round(100 - per_page)))


def canonical_target(report: PageReport) -> str | None:
    """If the page says its official version lives at another URL, return that URL."""
    if not report.canonical:
        return None
    target = normalize_url(urljoin(report.url, report.canonical))
    return target if target != normalize_url(report.url) else None


# Shop and account pages every Odoo site has. They should be hidden from Google, and their
# missing titles/descriptions aren't real SEO problems, so they're reported once instead.
UTILITY_PATHS = ("/shop/cart", "/shop/checkout", "/shop/payment", "/shop/confirmation", "/shop/wishlist",
                 "/web/login", "/web/signup", "/web/reset_password", "/my/")


def is_utility(url: str) -> bool:
    path = urlparse(url).path or "/"
    return any(path.startswith(u) for u in UTILITY_PATHS)


def audit(result: CrawlResult) -> AuditReport:
    pages, duplicates, utility = [], [], []
    for p in result.pages:
        if is_utility(p.url):
            utility.append(p.url)
            continue
        report = analyze_page(p)
        target = canonical_target(report) if p.status == 200 else None
        if target:
            # e.g. /shop?order=name+asc -> /shop. Google ignores these copies, so do we.
            duplicates.append({"url": report.url, "canonical": target})
        else:
            pages.append(report)
    site_issues = site_checks(result, pages)
    if utility:
        site_issues.append(Issue(
            "warning", "utility_pages_open",
            f"{len(utility)} shop/account page(s) like cart and login are open to Google: "
            + ", ".join(urlparse(u).path for u in utility[:5]),
        ))
    all_issues = site_issues + [i for p in pages for i in p.issues]
    return AuditReport(
        url=result.start_url,
        score=score(all_issues, len(pages)),
        pages=pages,
        site_issues=site_issues,
        duplicates=duplicates,
        utility_pages=utility,
        live_robots=result.robots_txt,
    )
