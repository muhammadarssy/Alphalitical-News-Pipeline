"""
Question 1 - Scraping (Extract)

Scrapes latest headlines, publication dates, and URLs from 5 Indonesian
news sources: Kompas, Detik, Tempo, CNN Indonesia, Liputan6.

Strategy
--------
1. Try the source's RSS feed first (feedparser) when a feed URL is
   configured — RSS is structured, stable, and gives us clean title /
   link / published date fields for free.
2. If the feed is unavailable, empty, or the request fails, fall back
   to lightweight HTML scraping of the source's article-index page
   using requests + BeautifulSoup.
3. Every failure is caught and logged per-source so one broken source
   never fails the whole extraction task (important for a daily
   Airflow DAG that should keep degrading gracefully, not fail hard).

Output
------
A single JSON file containing the raw (uncleaned) records is written
to the shared data volume. The Airflow task pushes only the *file
path* to XCom (not the payload itself) — passing large payloads
through XCom is an anti-pattern.
"""

import json
import logging
import os
from datetime import datetime, timezone

import feedparser
import requests
from bs4 import BeautifulSoup

from scripts.config import (
    SOURCES,
    DATA_DIR,
    RAW_FILENAME_TMPL,
    MAX_ITEMS_PER_SOURCE,
    REQUEST_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _scrape_rss(source):
    """Try the RSS feed for a source. Returns a list of raw dicts, or [] on failure."""
    if not source.rss_url:
        return []

    try:
        resp = requests.get(
            source.rss_url,
            headers=source.request_headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
    except Exception as exc:
        logger.warning("[%s] RSS request failed (%s): %s", source.name, source.rss_url, exc)
        return []

    items = []
    for entry in feed.entries[:MAX_ITEMS_PER_SOURCE]:
        title = getattr(entry, "title", None)
        link = getattr(entry, "link", None)
        # feedparser normalizes most RSS date formats into published_parsed
        # (a time.struct_time in UTC) when it can. We keep the raw string
        # too so the transform stage can attempt its own parsing if needed.
        published_raw = getattr(entry, "published", None) or getattr(entry, "updated", None)
        published_parsed = getattr(entry, "published_parsed", None)
        published_iso = None
        if published_parsed:
            try:
                published_iso = datetime(*published_parsed[:6], tzinfo=timezone.utc).isoformat()
            except Exception:
                published_iso = None

        if not title or not link:
            continue

        items.append({
            "source": source.name,
            "title": title.strip(),
            "url": link.strip(),
            "published_at_raw": published_raw,
            "published_at_iso": published_iso,
            "scraped_at": _now_iso(),
        })

    logger.info("[%s] RSS returned %d items", source.name, len(items))
    return items


def _scrape_html(source):
    """Generic HTML fallback: pull article links (+ nearby date text if present)."""
    try:
        resp = requests.get(
            source.html_index_url,
            headers=source.request_headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("[%s] HTML index request failed (%s): %s", source.name, source.html_index_url, exc)
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    anchors = soup.select(source.article_link_selector)

    items = []
    seen_urls = set()
    for a in anchors:
        href = a.get("href")
        title = a.get_text(strip=True)
        if not href or not title:
            continue
        if href.startswith("/"):
            # Resolve relative URLs against the source's own domain
            from urllib.parse import urljoin
            href = urljoin(source.html_index_url, href)
        if href in seen_urls:
            continue
        seen_urls.add(href)

        # Best-effort: look for a date/time element near the link.
        published_raw = None
        if source.date_selector:
            container = a.find_parent()
            date_el = container.select_one(source.date_selector) if container else None
            if date_el is not None:
                published_raw = date_el.get("datetime") or date_el.get_text(strip=True)

        items.append({
            "source": source.name,
            "title": title,
            "url": href,
            "published_at_raw": published_raw,
            "published_at_iso": None,  # resolved later in transform.py
            "scraped_at": _now_iso(),
        })

        if len(items) >= MAX_ITEMS_PER_SOURCE:
            break

    logger.info("[%s] HTML fallback returned %d items", source.name, len(items))
    return items


def scrape_source(source):
    """RSS first, HTML fallback second. Never raises — returns [] on total failure."""
    items = _scrape_rss(source)
    if items:
        return items

    logger.info("[%s] Falling back to HTML scraping", source.name)
    try:
        return _scrape_html(source)
    except Exception as exc:
        logger.error("[%s] HTML fallback also failed: %s", source.name, exc)
        return []


def run_extract(ds: str) -> str:
    """
    Entry point called by the Airflow task.

    Parameters
    ----------
    ds: Airflow execution date string (YYYY-MM-DD), used to namespace
        the output file so re-runs / backfills don't clobber each other.

    Returns
    -------
    str: path to the raw JSON file written to the shared data volume.
    """
    os.makedirs(DATA_DIR, exist_ok=True)

    all_items = []
    per_source_counts = {}
    for source in SOURCES:
        items = scrape_source(source)
        per_source_counts[source.name] = len(items)
        all_items.extend(items)

    out_path = os.path.join(DATA_DIR, RAW_FILENAME_TMPL.format(ds=ds))
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_items, f, ensure_ascii=False, indent=2)

    logger.info("Extract complete. Per-source counts: %s. Total: %d. Written to %s",
                per_source_counts, len(all_items), out_path)

    if len(all_items) == 0:
        # Don't silently succeed with an empty pipeline run — surface it
        # so Airflow marks the task as failed and alerts can fire.
        raise RuntimeError("Extract produced 0 items across all 5 sources.")

    return out_path


if __name__ == "__main__":
    # Manual/local run helper: python -m scripts.extract
    path = run_extract(datetime.now().strftime("%Y-%m-%d"))
    print(f"Raw data written to {path}")
