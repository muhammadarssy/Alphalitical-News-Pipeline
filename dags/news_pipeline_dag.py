"""
Question 4 - Orchestration (Airflow)

Daily DAG: extract -> transform -> load

Each stage is a separate PythonOperator so failures are isolated and
retried per-stage (e.g. a flaky HTTP request in `extract` gets retried
without re-running a successful `load`). Only file paths are passed
between tasks via XCom; the actual records live on the shared
`data/` volume as JSON, which keeps XCom (backed by the Airflow
metadata DB) small and fast regardless of how many articles are
scraped.
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

from scripts.extract import run_extract
from scripts.transform import run_transform
from scripts.load import run_load

default_args = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "email_on_failure": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}


def _extract(**context):
    ds = context["ds"]
    path = run_extract(ds)
    context["ti"].xcom_push(key="raw_path", value=path)


def _transform(**context):
    ds = context["ds"]
    ti = context["ti"]
    raw_path = ti.xcom_pull(task_ids="extract_news", key="raw_path")
    path = run_transform(ds, raw_path=raw_path)
    ti.xcom_push(key="clean_path", value=path)


def _load(**context):
    ds = context["ds"]
    ti = context["ti"]
    clean_path = ti.xcom_pull(task_ids="transform_news", key="clean_path")
    total_rows = run_load(ds, clean_path=clean_path)
    print(f"news_articles table now has {total_rows} total rows")


with DAG(
    dag_id="news_pipeline",
    description="Daily ETL: scrape Indonesian news headlines -> cleanse -> load into SQLite",
    default_args=default_args,
    start_date=datetime(2026, 7, 1),
    schedule_interval="@daily",
    catchup=False,
    max_active_runs=1,
    tags=["news", "etl", "skill-test"],
) as dag:

    extract_news = PythonOperator(
        task_id="extract_news",
        python_callable=_extract,
    )

    transform_news = PythonOperator(
        task_id="transform_news",
        python_callable=_transform,
    )

    load_news = PythonOperator(
        task_id="load_news",
        python_callable=_load,
    )

    extract_news >> transform_news >> load_news
