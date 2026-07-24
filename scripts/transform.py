"""
Question 2 - Data Cleansing (Transform)

Reads the raw scrape output and produces cleansed records matching:

    {
      "source": <news source>,
      "title": <headline>,
      "url": <article link>,
      "published_at": <ISO 8601 datetime>,
      "scraped_at": <timestamp of scraping>
    }

Cleansing rules
---------------
1. Whitespace/encoding normalization on title and url.
2. Deduplication:
   - Exact duplicate URLs are dropped (keep first occurrence).
   - Near-duplicate titles *within the same source* (same normalized
     title, different tracking-parameter URL) are also collapsed,
     since Indonesian portals frequently append query strings like
     ?utm_source=... to otherwise-identical article URLs.
3. Publication date handling:
   - If the extractor already resolved an ISO timestamp (RSS path),
     use it directly.
   - Otherwise attempt to parse the raw date string, including
     Indonesian-language formats (e.g. "Rabu, 23 Jul 2026 14:20 WIB")
     that `dateutil` cannot parse out of the box.
   - If parsing still fails (missing/inconsistent date), fall back to
     the scrape timestamp so every row still gets a valid ISO 8601
     `published_at`, and the affected count is logged rather than
     silently swallowed. This keeps the output schema honest (every
     row has a valid ISO date) while making the fallback auditable.
"""

import json
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from dateutil import parser as dateutil_parser

from scripts.config import DATA_DIR, RAW_FILENAME_TMPL, CLEAN_FILENAME_TMPL

logger = logging.getLogger(__name__)

# Tracking params that should not affect URL-based dedup
_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "ref", "_gl"}

_INDO_MONTHS = {
    "januari": "January", "februari": "February", "maret": "March", "april": "April",
    "mei": "May", "juni": "June", "juli": "July", "agustus": "August",
    "september": "September", "oktober": "October", "november": "November", "desember": "December",
    "jan": "Jan", "feb": "Feb", "mar": "Mar", "apr": "Apr", "jun": "Jun",
    "jul": "Jul", "agu": "Aug", "ags": "Aug", "sep": "Sep", "okt": "Oct", "nov": "Nov", "des": "Dec",
}
_INDO_DAY_NAMES = ["senin", "selasa", "rabu", "kamis", "jumat", "sabtu", "minggu"]


def _normalize_url(url: str) -> str:
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in _TRACKING_PARAMS]
    clean = parts._replace(query=urlencode(query), fragment="")
    normalized = urlunsplit(clean)
    return normalized.rstrip("/")


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip().lower()


def _translate_indonesian_date(raw: str) -> str:
    text = raw.strip()
    # Strip leading Indonesian day name, e.g. "Kamis, 23 Juli 2026 10:00 WIB"
    for day in _INDO_DAY_NAMES:
        text = re.sub(rf"^{day}\s*,?\s*", "", text, flags=re.IGNORECASE)
    # Replace Indonesian month names with English equivalents
    for indo, eng in _INDO_MONTHS.items():
        text = re.sub(rf"\b{indo}\b", eng, text, flags=re.IGNORECASE)
    # Normalize the "WIB"/"WITA"/"WIT" timezone markers dateutil doesn't know
    text = re.sub(r"\bWIB\b", "+0700", text)
    text = re.sub(r"\bWITA\b", "+0800", text)
    text = re.sub(r"\bWIT\b", "+0900", text)
    return text


def _parse_published_at(raw: str, already_iso: str = None):
    if already_iso:
        return already_iso, True

    if not raw:
        return None, False

    # NOTE: we intentionally parse only the *translated* string, not the
    # raw one. dateutil will happily fuzzy-parse a string containing
    # "WIB" by silently discarding the unknown timezone token, which
    # would produce a datetime with the correct wall-clock time but the
    # wrong (missing) UTC offset. Translating "WIB"/"WITA"/"WIT" to an
    # explicit numeric offset first ensures the offset is preserved.
    candidates = [_translate_indonesian_date(raw)]
    for candidate in candidates:
        try:
            dt = dateutil_parser.parse(candidate, fuzzy=True)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat(), True
        except (ValueError, OverflowError):
            continue

    return None, False


def clean_records(raw_records):
    seen_urls = set()
    seen_title_per_source = set()
    cleaned = []

    missing_date_fallback_count = 0
    duplicate_count = 0

    for rec in raw_records:
        title = rec.get("title") or ""
        url = rec.get("url") or ""
        source = rec.get("source") or ""

        if not title or not url or not source:
            continue

        norm_title = _normalize_title(title)
        norm_url = _normalize_url(url)

        dedup_key_url = norm_url
        dedup_key_title = (source, norm_title)

        if dedup_key_url in seen_urls or dedup_key_title in seen_title_per_source:
            duplicate_count += 1
            continue
        seen_urls.add(dedup_key_url)
        seen_title_per_source.add(dedup_key_title)

        published_at, resolved = _parse_published_at(
            rec.get("published_at_raw"),
            rec.get("published_at_iso"),
        )

        scraped_at = rec.get("scraped_at") or datetime.now(timezone.utc).isoformat()

        if not resolved:
            # Inconsistent / missing publication date -> fall back to
            # scrape time so the schema's ISO 8601 guarantee still holds.
            published_at = scraped_at
            missing_date_fallback_count += 1

        cleaned.append({
            "source": source,
            "title": re.sub(r"\s+", " ", title).strip(),
            "url": url.strip(),
            "published_at": published_at,
            "scraped_at": scraped_at,
        })

    logger.info(
        "Cleansing summary: %d input, %d output, %d duplicates removed, "
        "%d rows fell back to scraped_at due to missing/unparseable date",
        len(raw_records), len(cleaned), duplicate_count, missing_date_fallback_count,
    )
    return cleaned


def run_transform(ds: str, raw_path: str = None) -> str:
    raw_path = raw_path or os.path.join(DATA_DIR, RAW_FILENAME_TMPL.format(ds=ds))
    with open(raw_path, "r", encoding="utf-8") as f:
        raw_records = json.load(f)

    cleaned = clean_records(raw_records)

    out_path = os.path.join(DATA_DIR, CLEAN_FILENAME_TMPL.format(ds=ds))
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(cleaned, f, ensure_ascii=False, indent=2)

    if len(cleaned) == 0:
        raise RuntimeError("Transform produced 0 cleaned records.")

    return out_path


if __name__ == "__main__":
    path = run_transform(datetime.now().strftime("%Y-%m-%d"))
    print(f"Clean data written to {path}")
