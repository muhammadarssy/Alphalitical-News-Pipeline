"""
Device monitor DAG — Playwright scrape Aiotku dashboards → SQLite upsert.

Satu task per site supaya failure/retry terisolasi. Schedule default 15 menit
(sesuai MONITOR_INTERVAL_MINUTES). Hanya update status terkini, bukan history.
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

from scripts.monitor_config import INTERVAL_MINUTES, SITE_IDS
from scripts.run_monitor import monitor_device

default_args = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "email_on_failure": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
    "execution_timeout": timedelta(minutes=25),
}


def _monitor(device_id: str, **_context):
    return monitor_device(device_id)


with DAG(
    dag_id="device_monitor",
    description="Every N minutes: scrape Aiotku status + realtime KWH/flow/genset → upsert SQLite",
    default_args=default_args,
    start_date=datetime(2026, 9, 1),
    schedule_interval=timedelta(minutes=INTERVAL_MINUTES),
    catchup=False,
    max_active_runs=1,
    max_active_tasks=1,
    tags=["device", "monitor", "playwright", "etl"],
) as dag:

    for device_id in SITE_IDS:
        PythonOperator(
            task_id=f"monitor_{device_id}",
            python_callable=_monitor,
            op_kwargs={"device_id": device_id},
        )
