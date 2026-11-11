from app.auditor import Issue, analyze_page, score
from app.crawler import Page, extract_links, normalize_url


def page(html, **kw):
    return Page(url="https://x.com/", status=200, load_ms=100, html=html, size_bytes=len(html), **kw)


def codes(report):
    return {i.code for i in report.issues}


def test_empty_page_flags_critical_basics():
    r = analyze_page(page("<html><body><p>hi</p></body></html>"))
    assert {"missing_title", "missing_description", "missing_h1", "thin_content", "missing_viewport"} <= codes(r)


def test_good_page_has_no_critical_issues():
    words = "word " * 400
    html = f"""<html lang="en"><head><title>A perfectly sized title for search engines</title>
    <meta name="description" content="{'d' * 120}"><meta name="viewport" content="width=device-width">
    <link rel="canonical" href="https://x.com/"><meta property="og:title" content="t">
    <script type="application/ld+json">{{}}</script></head>
    <body><h1>Heading</h1><h2>Sub</h2><p>{words}</p><img src="a" alt="a"></body></html>"""
    r = analyze_page(page(html))
    assert r.issues == []
    assert r.word_count >= 400


def test_noindex_and_missing_alt_and_multiple_h1():
    html = '<head><meta name="robots" content="noindex"></head><h1>a</h1><h1>b</h1><img src="x">'
    c = codes(analyze_page(page(html)))
    assert {"noindex", "img_missing_alt", "multiple_h1"} <= c


def test_http_error_page():
    r = analyze_page(Page(url="https://x.com/a", status=404, load_ms=5))
    assert codes(r) == {"http_error"}


def test_score_bounds():
    assert score([], 1) == 100
    assert score([Issue("critical", "c", "m")] * 50, 1) == 0


def test_extract_links_splits_internal_external():
    html = '<a href="/a#top">a</a><a href="https://www.x.com/b">b</a><a href="https://y.com">y</a><a href="mailto:z@x.com">m</a>'
    internal, external = extract_links(html, "https://x.com/", "x.com")
    assert internal == ["https://x.com/a", "https://www.x.com/b"]
    assert external == ["https://y.com/"]


def test_normalize_url():
    assert normalize_url("https://X.com#frag") == "https://x.com/"


def test_canonical_duplicates_are_ignored():
    from app.auditor import audit
    from app.crawler import CrawlResult
    html = '<html><head><title>Shop</title><link rel="canonical" href="https://x.com/shop"></head></html>'
    pages = [
        Page(url="https://x.com/shop", status=200, load_ms=1, html=html),
        Page(url="https://x.com/shop?order=name", status=200, load_ms=1, html=html),
    ]
    rep = audit(CrawlResult("https://x.com/shop", pages, "User-agent: *", True, True, []))
    assert [p.url for p in rep.pages] == ["https://x.com/shop"]
    assert rep.duplicates == [{"url": "https://x.com/shop?order=name", "canonical": "https://x.com/shop"}]
    assert not any(i.code == "duplicate_title" for i in rep.all_issues)


def test_decorative_images_are_not_flagged():
    html = ('<img src="a" alt="" role="presentation"><img src="b" alt="" aria-hidden="true">'
            '<img src="c" alt="">')
    r = analyze_page(page(html))
    assert r.images_missing_alt == 1  # only the unmarked empty-alt image


def test_host_variants():
    from app.crawler import host_variants
    assert host_variants("https://www.x.com/page") == ["http://www.x.com/", "http://x.com/", "https://x.com/"]
    assert host_variants("http://127.0.0.1:8000/") == []


def test_find_duplicate_hosts():
    import asyncio
    import httpx
    from app.crawler import find_duplicate_hosts

    def handler(request):
        url = str(request.url)
        if url == "https://x.com/":  # serves the site itself: duplicate
            return httpx.Response(200, text="<html></html>")
        if url.startswith("http://"):  # redirects to the main address: fine
            return httpx.Response(301, headers={"Location": "https://www.x.com/"})
        return httpx.Response(200, text="<html></html>")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as c:
            return await find_duplicate_hosts(c, "https://www.x.com/")

    assert asyncio.run(run()) == ["https://x.com/"]
