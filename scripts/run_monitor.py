"""Runner monitoring device: scrape → upsert SQLite.

Usage:
  python -m scripts.run_monitor          # loop (default 15 menit)
  python -m scripts.run_monitor --once   # satu kali saja
  python -m scripts.run_monitor --device woha
"""
from __future__ import annotations

import argparse
import time

from scripts.monitor_config import DB_PATH, INTERVAL_MINUTES, SITE_IDS, enabled_sites, get_site
from scripts.monitor_extract import scrape_site
from scripts.monitor_load import upsert_realtime, upsert_status


def monitor_device(device_id: str) -> dict:
    """Scrape status + realtime, upsert SQLite. Dipakai DAG Airflow per-task."""
    site = get_site(device_id)
    if site is None:
        raise RuntimeError(
            f"Site '{device_id}' tidak dikonfigurasi "
            f"(set {device_id.upper()}_USERNAME / _PASSWORD)"
        )
    payload = scrape_site(site)
    status = payload["status"]
    path = upsert_status(status)
    upsert_realtime(site.device_id, payload, db_path=path)
    print(
        f"[{site.device_id}] {status['status']} | "
        f"kWh hari ini={status['today_kwh']} | "
        f"fuel={status['today_fuel']} | "
        f"meters={len(payload.get('kwh_meters') or [])} | "
        f"gensets={len(payload.get('gensets') or [])} | "
        f"flow={'yes' if payload.get('flowmeter') else 'no'} -> {path}"
    )
    return payload


def run_once() -> list[dict]:
    sites = enabled_sites()
    if not sites:
        raise SystemExit(
            "Tidak ada site aktif. Isi {SITE}_USERNAME / {SITE}_PASSWORD di .env"
        )
    results: list[dict] = []
    for site in sites:
        print(f"[{site.device_id}] scraping {site.base_url} ...")
        try:
            results.append(monitor_device(site.device_id))
        except Exception as exc:
            print(f"[{site.device_id}] ERROR: {exc}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Aiotku device monitor -> SQLite")
    parser.add_argument("--once", action="store_true", help="Jalankan sekali lalu exit")
    parser.add_argument(
        "--interval",
        type=int,
        default=INTERVAL_MINUTES,
        help=f"Interval menit (default {INTERVAL_MINUTES})",
    )
    parser.add_argument(
        "--device",
        choices=SITE_IDS,
        help="Jalankan satu device saja",
    )
    args = parser.parse_args()

    if args.device:
        monitor_device(args.device)
        return

    if args.once:
        run_once()
        return

    print(f"Monitor aktif. Interval={args.interval} menit. DB={DB_PATH}")
    while True:
        try:
            run_once()
        except Exception as exc:
            print(f"ERROR: {exc}")
        time.sleep(max(args.interval, 1) * 60)


if __name__ == "__main__":
    main()
