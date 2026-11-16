"""The Claude Code (Pro plan) provider, tested with a fake `claude` program."""
import asyncio
import json
import os
import stat
import sys

import pytest

from app import ai

FAKE = r'''#!PYTHON
import json, os, sys
args = sys.argv[1:]
log = os.environ["FAKE_CLAUDE_LOG"]
with open(log, "a") as f:
    f.write(json.dumps({"args": args, "cwd": os.getcwd(), "has_api_key": "ANTHROPIC_API_KEY" in os.environ}) + "\n")
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
if mode == "fail":
    print("Not logged in. Please run /login", file=sys.stderr); sys.exit(1)
if mode == "limit":
    print(json.dumps({"type": "result", "is_error": True, "result": "Usage limit reached. Resets at 5pm."})); sys.exit(1)
schema = json.loads(args[args.index("--json-schema") + 1])
props = schema["properties"]
if "alt" in props:
    path = args[1].split("Read the image file ")[1].split(" and")[0]
    assert os.path.exists(path), path
    out = {"decorative": False, "alt": "Laptop on a desk"}
elif "pages" in props:
    out = {"pages": [{"url": "https://x.com/", "focus_keyword": "odoo", "title": "T", "meta_description": "D",
                      "h1": "H", "og_title": "o", "og_description": "o", "json_ld": "{}", "notes": ""}]}
else:
    out = {"title": "Guide", "meta_description": "d", "slug": "guide", "secondary_keywords": [], "markdown": "# Guide"}
print(json.dumps({"type": "result", "is_error": False, "result": "", "structured_output": out}))
'''


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    script = tmp_path / "claude"
    script.write_text(FAKE.replace("PYTHON", sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("SEO_BOT_AI", "claude-code")
    monkeypatch.setenv("SEO_BOT_CLAUDE_BIN", str(script))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    return log


def calls(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_provider_selection(monkeypatch):
    monkeypatch.delenv("SEO_BOT_AI", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert ai.provider() == "none" and not ai.ai_enabled()
    monkeypatch.setenv("SEO_BOT_AI", "claude-code")
    monkeypatch.setenv("SEO_BOT_CLAUDE_BIN", "/nonexistent/claude")
    assert ai.provider() == "claude-code" and not ai.ai_enabled()
    with pytest.raises(ai.AIError, match="Claude Code isn't installed"):
        asyncio.run(ai.generate_article("x"))


def test_article_via_claude_code(fake_claude):
    article = asyncio.run(ai.generate_article("odoo implementation steps"))
    assert article["title"] == "Guide"
    (call,) = calls(fake_claude)
    args = call["args"]
    assert args[0] == "-p" and "odoo implementation steps" in args[1]
    assert args[args.index("--output-format") + 1] == "json"
    assert args[-2:] == ["--tools", ""]                  # no tools for writing
    assert "--system-prompt" in args and "--no-session-persistence" in args
    assert call["has_api_key"] is False                  # Pro plan, never the API key
    assert os.path.basename(call["cwd"]).startswith("seo-bot-")  # empty folder, no project files


def test_meta_via_claude_code(fake_claude):
    from app.auditor import AuditReport, PageReport
    report = AuditReport(url="https://x.com/", score=50, site_issues=[],
                         pages=[PageReport(url="https://x.com/", status=200, load_ms=1, text_excerpt="We build apps")])
    assert asyncio.run(ai.suggest_meta(report))[0]["url"] == "https://x.com/"


def test_image_via_claude_code(fake_claude, monkeypatch):
    import httpx
    real = httpx.AsyncClient

    def client(*a, **k):
        k["transport"] = httpx.MockTransport(
            lambda r: httpx.Response(200, content=b"\xff\xd8fakejpeg", headers={"content-type": "image/jpeg"}))
        return real(*a, **k)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    result = asyncio.run(ai.describe_image("https://x.com/a.jpg", "Home"))
    assert result == {"decorative": False, "alt": "Laptop on a desk"}
    (call,) = calls(fake_claude)
    assert call["args"][-4:] == ["--tools", "Read", "--allowedTools", "Read"]


@pytest.mark.parametrize("mode,message", [("fail", "Not logged in"), ("limit", "Usage limit reached")])
def test_claude_code_errors_are_clear(fake_claude, monkeypatch, mode, message):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", mode)
    with pytest.raises(ai.AIError, match=message):
        asyncio.run(ai.generate_article("x"))
