"""
Central configuration for the news extraction pipeline.

Design note
-----------
Indonesian news portals are inconsistent about maintaining RSS feeds
(several, e.g. Kompas, have deprecated or never offered a stable public
feed; others like Detik have changed their RSS URL more than once in
recent years). To make the extractor resilient, each source is
configured with a *primary* strategy (RSS, when a feed is known to
exist) and every source also has an HTML fallback path it can use if
the feed request fails or returns zero items. This mirrors how a
production scraper would be built against sources with uneven API
maturity.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SourceConfig:
    name: str
    rss_url: Optional[str]          # None if no known working feed
    html_index_url: str             # always required as a fallback / primary
    # CSS-ish hints used by the generic HTML fallback parser. These are
    # best-effort selectors based on each site's public listing page
    # structure at the time of writing. Site markup changes over time,
    # so extract.py is written to degrade gracefully (skip a source
    # instead of crashing the whole DAG run) if a selector stops matching.
    article_link_selector: str
    date_selector: Optional[str] = None
    request_headers: dict = field(default_factory=lambda: {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0 Safari/537.36"
        )
    })


SOURCES = [
    SourceConfig(
        name="Kompas",
        rss_url=None,  # Kompas does not maintain a stable public RSS feed
        html_index_url="https://indeks.kompas.com/",
        article_link_selector="a.article__link, div.article__list a",
        date_selector="div.article__date",
    ),
    SourceConfig(
        name="Detik",
        rss_url="https://www.detik.com/rss",
        html_index_url="https://www.detik.com/terpopuler",
        article_link_selector="a.media__link",
        date_selector="span.media__date",
    ),
    SourceConfig(
        name="Tempo",
        rss_url="https://rss.tempo.co/nasional",
        html_index_url="https://www.tempo.co/indeks",
        article_link_selector="a.title, h2 a",
        date_selector="span.date",
    ),
    SourceConfig(
        name="CNN Indonesia",
        rss_url="https://www.cnnindonesia.com/nasional/rss",
        html_index_url="https://www.cnnindonesia.com/nasional",
        article_link_selector="article a",
        date_selector="span.text-cnn_grey",
    ),
    SourceConfig(
        name="Liputan6",
        rss_url="https://feed.liputan6.com/rss/news",
        html_index_url="https://www.liputan6.com/news",
        article_link_selector="a.articles--iridescent-list--text-item__title-link, article a",
        date_selector="time",
    ),
]

# Runtime paths (mounted volume shared by every task/container)
DATA_DIR = "/opt/airflow/data"
RAW_FILENAME_TMPL = "raw_news_{ds}.json"
CLEAN_FILENAME_TMPL = "clean_news_{ds}.json"
SQLITE_DB_PATH = f"{DATA_DIR}/news.db"

MAX_ITEMS_PER_SOURCE = 20
REQUEST_TIMEOUT_SECONDS = 15
