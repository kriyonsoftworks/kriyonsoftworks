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
