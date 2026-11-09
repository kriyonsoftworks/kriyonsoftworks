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


def test_every_issue_code_has_plain_language_help():
    import re
    from pathlib import Path
    from app.help import HELP
    src = Path("app/auditor.py").read_text()
    codes = set(re.findall(r'(?:add|Issue)\(\s*"(?:critical|warning|info)",\s*(?:"([a-z_0-9]+)"|code)', src)) - {""}
    codes |= {"duplicate_title", "duplicate_description"}
    assert codes and codes <= set(HELP), codes - set(HELP)


def test_basic_plan_orders_urgent_first_and_groups():
    from app.planner import basic_plan
    issues = [
        {"severity": "info", "code": "missing_og", "message": "m", "url": "https://x.com/a"},
        {"severity": "warning", "code": "img_missing_alt", "message": "m", "url": "https://x.com/a"},
        {"severity": "warning", "code": "img_missing_alt", "message": "m", "url": "https://x.com/b"},
        {"severity": "critical", "code": "missing_title", "message": "m", "url": "https://x.com/a"},
        {"severity": "critical", "code": "robots_blocks_all", "message": "m", "url": None},
    ]
    plan = basic_plan({"score": 40, "counts": {"critical": 2}, "pages": [{}, {}], "all_issues": issues})
    titles = [s["title"] for s in plan["steps"]]
    assert titles[0].startswith("URGENT")
    assert titles[1] == "Add page titles"
    assert titles[2] == "Describe your images (alt text) (2 found)"
    assert plan["steps"][2]["pages"] == ["https://x.com/a", "https://x.com/b"]
    assert plan["steps"][-1]["impact"] == "low"
    assert plan["quick_wins"]


def test_basic_plan_no_issues():
    from app.planner import basic_plan
    plan = basic_plan({"score": 100, "counts": {}, "pages": [{}], "all_issues": []})
    assert plan["steps"] == [] and "good shape" in plan["summary"]


def test_sentences_keep_eg_together():
    from app.planner import _sentences
    assert _sentences("Do it, e.g. like this. Then that.") == ["Do it, e.g. like this.", "Then that."]
