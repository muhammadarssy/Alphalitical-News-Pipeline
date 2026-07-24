"""
Question 3 - Database Insertion (Load)

Creates a local SQLite database with a `news_articles` table and loads
the cleansed records into it.

Schema design
-------------
    id            INTEGER PRIMARY KEY AUTOINCREMENT   -- surrogate key
    source        TEXT NOT NULL                       -- e.g. "Detik"
    title         TEXT NOT NULL
    url           TEXT NOT NULL UNIQUE                 -- natural key
    published_at  TEXT NOT NULL                       -- ISO 8601 string
    scraped_at    TEXT NOT NULL                       -- ISO 8601 string
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))

- `id` is a surrogate primary key: simple, stable, and index-friendly
  for downstream joins/analytics.
- `url` carries a UNIQUE constraint and acts as the natural/business
  key. A news URL is the one thing guaranteed to identify a specific
  article across scrape runs, which is what makes the load idempotent.
- `published_at` / `scraped_at` are stored as ISO 8601 TEXT rather than
  SQLite's non-native DATETIME affinity, so values are portable,
  human-readable, and sortable as strings without relying on SQLite's
  loose type system.
- An index on `published_at` is added since most downstream queries
  ("news from today", "latest N articles") will filter/sort on it.

Idempotency
-----------
The DAG is scheduled daily and may also be manually re-run or
backfilled. Rows are loaded with `INSERT ... ON CONFLICT(url) DO
UPDATE`, so re-running the same day (or re-scraping an article that's
still on a listing page tomorrow) updates the existing row instead of
creating a duplicate.
"""

import json
import logging
import os
import sqlite3

from scripts.config import DATA_DIR, CLEAN_FILENAME_TMPL, SQLITE_DB_PATH

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS news_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    published_at TEXT NOT NULL,
    scraped_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_news_articles_published_at ON news_articles(published_at);
CREATE INDEX IF NOT EXISTS idx_news_articles_source ON news_articles(source);
"""

_UPSERT = """
INSERT INTO news_articles (source, title, url, published_at, scraped_at)
VALUES (:source, :title, :url, :published_at, :scraped_at)
ON CONFLICT(url) DO UPDATE SET
    title = excluded.title,
    published_at = excluded.published_at,
    scraped_at = excluded.scraped_at;
"""


def init_db(db_path: str = SQLITE_DB_PATH):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(_SCHEMA)
        conn.commit()
    finally:
        conn.close()


def load_records(records, db_path: str = SQLITE_DB_PATH):
    init_db(db_path)
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.executemany(_UPSERT, records)
        count = conn.execute("SELECT COUNT(*) FROM news_articles").fetchone()[0]
        logger.info("Load complete. %d rows upserted this run. Table now has %d total rows.",
                    len(records), count)
        return count
    finally:
        conn.close()


def run_load(ds: str, clean_path: str = None) -> int:
    clean_path = clean_path or os.path.join(DATA_DIR, CLEAN_FILENAME_TMPL.format(ds=ds))
    with open(clean_path, "r", encoding="utf-8") as f:
        records = json.load(f)

    return load_records(records)


if __name__ == "__main__":
    from datetime import datetime
    total = run_load(datetime.now().strftime("%Y-%m-%d"))
    print(f"news_articles now has {total} rows")
