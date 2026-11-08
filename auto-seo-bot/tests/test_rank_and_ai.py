import json

from app.ai import meta_snippet
from app.rank_tracker import clean_domain, find_position


def test_clean_domain():
    assert clean_domain("https://www.Kriyon.com/path") == "kriyon.com"
    assert clean_domain("kriyon.com") == "kriyon.com"


def test_find_position():
    results = [
        {"position": 1, "link": "https://other.com/"},
        {"position": 2, "link": "https://blog.kriyon.com/post"},
    ]
    assert find_position(results, "kriyon.com") == (2, "https://blog.kriyon.com/post")
    assert find_position(results, "missing.com") == (None, None)


def test_meta_snippet_escapes_and_includes_json_ld():
    s = {
        "url": "https://x.com/", "title": 'A "quoted" <title>', "meta_description": "desc",
        "og_title": "og", "og_description": "ogd", "json_ld": json.dumps({"@type": "WebPage"}),
    }
    out = meta_snippet(s)
    assert "&quot;quoted&quot; &lt;title>" in out
    assert '"@type": "WebPage"' in out
