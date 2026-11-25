"""Tiny SQLite store for audits, AI output and keyword rankings."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    score INTEGER NOT NULL,
    report_json TEXT NOT NULL,
    meta_json TEXT,
    plan_json TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword TEXT NOT NULL,
    article_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keywords (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword TEXT NOT NULL,
    domain TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT 'us',
    created_at TEXT NOT NULL,
    UNIQUE(keyword, domain, country)
);
CREATE TABLE IF NOT EXISTS autopilot_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL,              -- apply | dry-run
    audit_id INTEGER,
    score INTEGER,
    status TEXT NOT NULL,            -- running | done | failed
    summary TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS autopilot_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES autopilot_runs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,              -- meta_title | meta_description | alt_text | robots | blog_draft
    page TEXT,
    target TEXT NOT NULL,            -- JSON: what to write to undo/redo (ids)
    old_value TEXT,
    new_value TEXT,
    status TEXT NOT NULL,            -- applied | planned | skipped | failed | undone
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keyword_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'queued',   -- queued | drafted
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS monitor_checks (
    name TEXT PRIMARY KEY,
    ok INTEGER NOT NULL,
    detail TEXT,
    changed_at TEXT NOT NULL,     -- when it last switched between OK and problem
    checked_at TEXT NOT NULL,
    alerted_at TEXT               -- last alert email for this problem
);
CREATE TABLE IF NOT EXISTS rankings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword_id INTEGER NOT NULL REFERENCES keywords(id) ON DELETE CASCADE,
    position INTEGER,
    url TEXT,
    checked_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def db_path() -> str:
    return os.getenv("SEO_BOT_DB", "seo_bot.db")


@contextmanager
def connect():
    folder = os.path.dirname(db_path())
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with connect() as c:
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(audits)")}
        if "plan_json" not in cols:  # upgrade databases created by older versions
            c.execute("ALTER TABLE audits ADD COLUMN plan_json TEXT")
        run_cols = {r["name"] for r in c.execute("PRAGMA table_info(autopilot_runs)")}
        if "insights" not in run_cols:
            c.execute("ALTER TABLE autopilot_runs ADD COLUMN insights TEXT")


# Audits
def save_audit(url: str, score: int, report: dict) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO audits (url, score, report_json, created_at) VALUES (?, ?, ?, ?)",
            (url, score, json.dumps(report), now()),
        )
        return cur.lastrowid


def save_meta(audit_id: int, meta: list[dict]) -> None:
    with connect() as c:
        c.execute("UPDATE audits SET meta_json = ? WHERE id = ?", (json.dumps(meta), audit_id))


def save_plan(audit_id: int, plan: dict) -> None:
    with connect() as c:
        c.execute("UPDATE audits SET plan_json = ? WHERE id = ?", (json.dumps(plan), audit_id))


def get_audit(audit_id: int) -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM audits WHERE id = ?", (audit_id,)).fetchone()


def recent_audits(limit: int = 20) -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute(
            "SELECT id, url, score, created_at FROM audits ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


# Articles
def save_article(keyword: str, article: dict) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO articles (keyword, article_json, created_at) VALUES (?, ?, ?)",
            (keyword, json.dumps(article), now()),
        )
        return cur.lastrowid


def get_article(article_id: int) -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()


def recent_articles(limit: int = 20) -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute(
            "SELECT id, keyword, created_at FROM articles ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


# Keywords and rankings
def add_keyword(keyword: str, domain: str, country: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT OR IGNORE INTO keywords (keyword, domain, country, created_at) VALUES (?, ?, ?, ?)",
            (keyword, domain, country, now()),
        )


def delete_keyword(keyword_id: int) -> None:
    with connect() as c:
        c.execute("DELETE FROM keywords WHERE id = ?", (keyword_id,))


def list_keywords() -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute("SELECT * FROM keywords ORDER BY domain, keyword").fetchall()


def save_ranking(keyword_id: int, position: int | None, url: str | None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO rankings (keyword_id, position, url, checked_at) VALUES (?, ?, ?, ?)",
            (keyword_id, position, url, now()),
        )


def ranking_history(keyword_id: int, limit: int = 30) -> list[sqlite3.Row]:
    with connect() as c:
        rows = c.execute(
            "SELECT position, url, checked_at FROM rankings WHERE keyword_id = ? ORDER BY id DESC LIMIT ?",
            (keyword_id, limit),
        ).fetchall()
    return list(reversed(rows))


# Autopilot
def start_run(mode: str) -> int:
    with connect() as c:
        return c.execute(
            "INSERT INTO autopilot_runs (mode, status, started_at) VALUES (?, 'running', ?)", (mode, now())
        ).lastrowid


def finish_run(run_id: int, status: str, summary: str, audit_id: int | None = None, score: int | None = None,
               insights: dict | None = None) -> None:
    with connect() as c:
        c.execute(
            "UPDATE autopilot_runs SET status = ?, summary = ?, audit_id = ?, score = ?, finished_at = ?,"
            " insights = ? WHERE id = ?",
            (status, summary, audit_id, score, now(), json.dumps(insights) if insights else None, run_id),
        )


def log_change(run_id: int, kind: str, page: str | None, target: dict, old: str | None,
               new: str | None, status: str, note: str = "") -> int:
    with connect() as c:
        return c.execute(
            "INSERT INTO autopilot_changes (run_id, kind, page, target, old_value, new_value, status, note, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, kind, page, json.dumps(target), old, new, status, note, now()),
        ).lastrowid


def set_change_status(change_id: int, status: str, note: str | None = None) -> None:
    with connect() as c:
        if note is None:
            c.execute("UPDATE autopilot_changes SET status = ? WHERE id = ?", (status, change_id))
        else:
            c.execute("UPDATE autopilot_changes SET status = ?, note = ? WHERE id = ?", (status, note, change_id))


def get_change(change_id: int) -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM autopilot_changes WHERE id = ?", (change_id,)).fetchone()


def run_changes(run_id: int) -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute("SELECT * FROM autopilot_changes WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()


def recent_runs(limit: int = 20) -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute("SELECT * FROM autopilot_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def get_run(run_id: int) -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM autopilot_runs WHERE id = ?", (run_id,)).fetchone()


def queue_keyword(keyword: str) -> None:
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO keyword_queue (keyword, created_at) VALUES (?, ?)", (keyword, now()))


def next_keyword() -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM keyword_queue WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()


def mark_keyword(keyword_id: int, status: str) -> None:
    with connect() as c:
        c.execute("UPDATE keyword_queue SET status = ? WHERE id = ?", (status, keyword_id))


def delete_queued_keyword(keyword_id: int) -> None:
    with connect() as c:
        c.execute("DELETE FROM keyword_queue WHERE id = ?", (keyword_id,))


def keyword_queue() -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute("SELECT * FROM keyword_queue ORDER BY status DESC, id").fetchall()


# Monitor
def monitor_state() -> dict[str, sqlite3.Row]:
    with connect() as c:
        return {r["name"]: r for r in c.execute("SELECT * FROM monitor_checks ORDER BY name")}


def save_monitor_check(name: str, ok: bool, detail: str, changed: bool, alerted: bool) -> None:
    stamp = now()
    with connect() as c:
        c.execute(
            """INSERT INTO monitor_checks (name, ok, detail, changed_at, checked_at, alerted_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET
                 ok = excluded.ok, detail = excluded.detail, checked_at = excluded.checked_at,
                 changed_at = CASE WHEN ? THEN excluded.changed_at ELSE monitor_checks.changed_at END,
                 alerted_at = CASE WHEN ? THEN excluded.alerted_at ELSE monitor_checks.alerted_at END""",
            (name, int(ok), detail, stamp, stamp, stamp if alerted else None, changed, alerted),
        )
