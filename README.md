# News Pipeline — Airflow ETL (Skill Test: Data Engineer)

Daily ETL that scrapes headlines from 5 Indonesian news portals (Kompas,
Detik, Tempo, CNN Indonesia, Liputan6), cleans/deduplicates them, and
loads them into a local SQLite database — orchestrated by an Airflow
DAG running in Docker.

See the accompanying PDF (`pipeline_explanation.pdf`) for the full
technical write-up of design decisions. This README only covers how to
run it.

## Project layout

```
.
├── docker-compose.yaml      # Postgres (Airflow metadata) + webserver + scheduler
├── Dockerfile                # Airflow image + extra scraping deps
├── requirements.txt
├── dags/
│   └── news_pipeline_dag.py  # extract >> transform >> load, @daily
├── scripts/
│   ├── config.py             # source URLs, selectors, paths
│   ├── extract.py            # Question 1 — scraping (RSS-first, HTML fallback)
│   ├── transform.py          # Question 2 — cleansing / dedup / date normalization
│   └── load.py               # Question 3 — SQLite schema + idempotent upsert
└── data/                     # shared volume: raw/clean JSON + news.db land here
```

## Prerequisites

- Docker + Docker Compose v2
- Ports 8080 free (Airflow webserver) and 5432 free (Postgres), or edit
  the port mappings in `docker-compose.yaml`

## Run it

```bash
cd news-pipeline
docker compose up airflow-init      # one-off: migrates the metadata DB, creates the admin user
docker compose up -d                # starts postgres, webserver, scheduler
```

Open http://localhost:8080 (user: `admin` / password: `admin`), find
the `news_pipeline` DAG, and either wait for the daily schedule or
trigger it manually with the ▶ button.

## Verify the output

```bash
# Cleansed JSON for today's run
cat data/clean_news_<YYYY-MM-DD>.json

# Query the loaded SQLite table
sqlite3 data/news.db "SELECT source, title, published_at FROM news_articles ORDER BY published_at DESC LIMIT 10;"
```

## Run stages standalone (no Docker/Airflow, for local debugging)

```bash
pip install -r requirements.txt
python -m scripts.extract     # writes data/raw_news_<today>.json
python -m scripts.transform   # writes data/clean_news_<today>.json
python -m scripts.load        # writes/updates data/news.db
```

## Notes

- `Dockerfile` builds a custom Airflow image on top of
  `apache/airflow:2.9.3-python3.11` with `feedparser`, `beautifulsoup4`,
  `lxml`, `requests`, and `python-dateutil` added.
- HTML selectors in `scripts/config.py` are best-effort against each
  site's public listing page structure. Public news sites restructure
  their markup periodically; if a source's HTML fallback stops
  returning results, that source is skipped (rather than failing the
  whole DAG run) and the RSS path is retried on the next schedule.
