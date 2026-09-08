"""Konfigurasi monitoring device (Aiotku dashboard)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
DB_PATH = Path(os.getenv("MONITOR_DB_PATH", str(DATA_DIR / "device_monitor.db")))
INTERVAL_MINUTES = int(os.getenv("MONITOR_INTERVAL_MINUTES", "15"))
HEADLESS = os.getenv("MONITOR_HEADLESS", "1") not in {"0", "false", "False"}


@dataclass(frozen=True)
class Site:
    device_id: str
    name: str
    base_url: str
    username: str
    password: str


# Prefix env: {ID}_URL / {ID}_USERNAME / {ID}_PASSWORD
SITE_DEFS: tuple[tuple[str, str, str], ...] = (
    ("pekat", "Pekat", "https://gppekat.aiotku.com"),
    ("woha", "Woha", "https://gpwoha.aiotku.com"),
    ("taliwang", "Taliwang", "https://gptaliwang.aiotku.com"),
    ("tallo", "Tallo Lama", "https://gptallo.aiotku.com"),
    ("siantan", "Siantan", "https://gpsiantan.aiotku.com"),
    ("lunyuk", "PLTD 3 MW Lunyuk", "https://gplunyuk.aiotku.com"),
    ("tello", "Tello", "https://gptello.aiotku.com"),
)

SITE_IDS = tuple(device_id for device_id, _, _ in SITE_DEFS)


def get_site(device_id: str) -> Site | None:
    for sid, name, default_url in SITE_DEFS:
        if sid != device_id:
            continue
        key = device_id.upper()
        user = os.getenv(f"{key}_USERNAME", "").strip()
        password = os.getenv(f"{key}_PASSWORD", "").strip()
        if not user or not password:
            return None
        return Site(
            device_id=device_id,
            name=name,
            base_url=os.getenv(f"{key}_URL", default_url).rstrip("/"),
            username=user,
            password=password,
        )
    return None


def enabled_sites() -> list[Site]:
    """Site aktif = yang punya USERNAME + PASSWORD di env."""
    return [s for s in (get_site(device_id) for device_id in SITE_IDS) if s is not None]
