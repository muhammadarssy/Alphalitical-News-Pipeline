"""SQLite upsert — status site + realtime snapshot (update saja)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.monitor_config import DB_PATH


STATUS_SCHEMA = """
CREATE TABLE IF NOT EXISTS device_status (
    device_id TEXT PRIMARY KEY,
    site_name TEXT NOT NULL,
    status TEXT NOT NULL,
    status_raw TEXT,
    last_data_at TEXT,
    mins_since_data INTEGER,
    today_kwh TEXT,
    monthly_kwh TEXT,
    today_fuel TEXT,
    monthly_fuel TEXT,
    flowmeter_status TEXT,
    updated_at TEXT NOT NULL
);
"""

STATUS_UPSERT = """
INSERT INTO device_status (
    device_id, site_name, status, status_raw, last_data_at, mins_since_data,
    today_kwh, monthly_kwh, today_fuel, monthly_fuel, flowmeter_status, updated_at
) VALUES (
    :device_id, :site_name, :status, :status_raw, :last_data_at, :mins_since_data,
    :today_kwh, :monthly_kwh, :today_fuel, :monthly_fuel, :flowmeter_status, :updated_at
)
ON CONFLICT(device_id) DO UPDATE SET
    site_name=excluded.site_name,
    status=excluded.status,
    status_raw=excluded.status_raw,
    last_data_at=excluded.last_data_at,
    mins_since_data=excluded.mins_since_data,
    today_kwh=excluded.today_kwh,
    monthly_kwh=excluded.monthly_kwh,
    today_fuel=excluded.today_fuel,
    monthly_fuel=excluded.monthly_fuel,
    flowmeter_status=excluded.flowmeter_status,
    updated_at=excluded.updated_at;
"""

REALTIME_SCHEMA = """
CREATE TABLE IF NOT EXISTS realtime_data (
    site_id TEXT NOT NULL,
    category TEXT NOT NULL,
    item_key TEXT NOT NULL,
    item_name TEXT,
    parent_name TEXT,
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (site_id, category, item_key)
);
"""

REALTIME_UPSERT = """
INSERT INTO realtime_data (
    site_id, category, item_key, item_name, parent_name, data_json, updated_at
) VALUES (
    :site_id, :category, :item_key, :item_name, :parent_name, :data_json, :updated_at
)
ON CONFLICT(site_id, category, item_key) DO UPDATE SET
    item_name=excluded.item_name,
    parent_name=excluded.parent_name,
    data_json=excluded.data_json,
    updated_at=excluded.updated_at;
"""


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def upsert_status(row: dict[str, Any], db_path: Path | None = None) -> Path:
    path = Path(db_path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {**row, "updated_at": _now()}
    with sqlite3.connect(path) as conn:
        conn.execute(STATUS_SCHEMA)
        conn.execute(STATUS_UPSERT, payload)
        conn.commit()
    return path


def _upsert_realtime_rows(
    conn: sqlite3.Connection,
    site_id: str,
    category: str,
    rows: list[dict[str, Any]],
    updated_at: str,
) -> None:
    conn.execute(REALTIME_SCHEMA)
    keys: list[str] = []
    for row in rows:
        item_key = str(row["item_key"])
        keys.append(item_key)
        conn.execute(
            REALTIME_UPSERT,
            {
                "site_id": site_id,
                "category": category,
                "item_key": item_key,
                "item_name": row.get("item_name"),
                "parent_name": row.get("parent_name"),
                "data_json": json.dumps(row.get("data") or row, ensure_ascii=False),
                "updated_at": updated_at,
            },
        )
    if keys:
        placeholders = ",".join("?" for _ in keys)
        conn.execute(
            f"DELETE FROM realtime_data WHERE site_id=? AND category=? "
            f"AND item_key NOT IN ({placeholders})",
            [site_id, category, *keys],
        )
    else:
        conn.execute(
            "DELETE FROM realtime_data WHERE site_id=? AND category=?",
            (site_id, category),
        )


def upsert_realtime(site_id: str, payload: dict[str, Any], db_path: Path | None = None) -> Path:
    """Simpan/update realtime KWH, flowmeter, genset untuk satu site."""
    path = Path(db_path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    updated_at = _now()

    kwh_rows = [
        {
            "item_key": m["item_key"],
            "item_name": m.get("item_name"),
            "parent_name": m.get("parent_name"),
            "data": {"list": m.get("list") or {}, "detail": m.get("detail") or {}},
        }
        for m in payload.get("kwh_meters") or []
    ]
    flow = payload.get("flowmeter") or {}
    flow_rows = (
        [
            {
                "item_key": "dashboard",
                "item_name": "Flowmeter Dashboard",
                "parent_name": None,
                "data": flow,
            }
        ]
        if flow
        else []
    )
    genset_rows = [
        {
            "item_key": g["item_key"],
            "item_name": g.get("item_name"),
            "parent_name": g.get("parent_name"),
            "data": {"summary": g.get("summary"), "detail": g.get("detail") or {}},
        }
        for g in payload.get("gensets") or []
    ]

    with sqlite3.connect(path) as conn:
        _upsert_realtime_rows(conn, site_id, "electricity_meter", kwh_rows, updated_at)
        _upsert_realtime_rows(conn, site_id, "flowmeter", flow_rows, updated_at)
        _upsert_realtime_rows(conn, site_id, "genset", genset_rows, updated_at)
        conn.commit()
    return path
