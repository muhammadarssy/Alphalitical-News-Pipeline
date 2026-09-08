"""Extract status + realtime (KWH / flowmeter / genset) via Playwright."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright

from scripts.monitor_config import HEADLESS, Site

STATUS_LABEL = {
    "online": "menyala",
    "delay": "tertunda",
    "off": "offline",
}


def _fetch_json(page: Page, url: str) -> dict[str, Any]:
    resp = page.request.get(url)
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status} for {url}")
    return resp.json()


def _token(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    return path.split("/")[-1] if path else url


def _login(page: Page, site: Site) -> None:
    page.goto(site.base_url + "/", wait_until="domcontentloaded", timeout=60_000)
    page.fill('input[name="username"]', site.username)
    page.fill('input[name="password"]', site.password)
    page.click('button[type="submit"]')
    page.wait_for_url("**/pme_dash**", timeout=60_000)


def _json_from_navigation(page: Page, url: str, match: str, timeout: float = 60_000) -> dict[str, Any]:
    """Goto page and capture first matching XHR JSON (session-bound endpoints)."""
    with page.expect_response(lambda r: match in r.url, timeout=timeout) as ri:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout)
    resp = ri.value
    return resp.json()


def _scrape_status(page: Page, site: Site) -> dict[str, Any]:
    rms = _fetch_json(page, f"{site.base_url}/pme_rms_status")
    kpi = _fetch_json(page, f"{site.base_url}/pme_dash_item")
    raw_state = str(rms.get("state") or "off").lower()
    fm = rms.get("fm") or {}
    return {
        "device_id": site.device_id,
        "site_name": site.name,
        "status": STATUS_LABEL.get(raw_state, "offline"),
        "status_raw": raw_state,
        "last_data_at": rms.get("last"),
        "mins_since_data": rms.get("mins"),
        "today_kwh": kpi.get("today_kwh"),
        "monthly_kwh": kpi.get("monthly_kwh"),
        "today_fuel": kpi.get("today_fuel"),
        "monthly_fuel": kpi.get("monthly_fuel"),
        "flowmeter_status": fm.get("state"),
    }


def _scrape_kwh(page: Page, site: Site) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        areas = _fetch_json(page, f"{site.base_url}/pme/get_area_ajax").get("data") or []
    except Exception as exc:
        print(f"[{site.device_id}] kwh areas ERROR: {exc}")
        return rows

    for area in areas:
        area_name = area.get("name") or ""
        area_url = area.get("url")
        if not area_url:
            continue
        try:
            meters = _json_from_navigation(page, area_url, "get_unitpm_ajax").get("data") or []
        except Exception as exc:
            print(f"[{site.device_id}] kwh unit ERROR ({area_name}): {exc}")
            continue

        for meter in meters:
            name = meter.get("name") or "unknown"
            detail_url = meter.get("url")
            list_data = {k: v for k, v in meter.items() if k not in {"img", "url"}}
            detail: dict[str, Any] = {}
            if detail_url:
                try:
                    detail = _json_from_navigation(page, detail_url, "pme_update_over")
                except Exception as exc:
                    print(f"[{site.device_id}] kwh detail ERROR ({name}): {exc}")
            rows.append(
                {
                    "item_key": _token(detail_url) if detail_url else f"{area_name}:{name}",
                    "item_name": name,
                    "parent_name": area_name,
                    "list": list_data,
                    "detail": detail,
                }
            )
    return rows


def _scrape_flowmeter(page: Page, site: Site) -> dict[str, Any]:
    try:
        page.goto(f"{site.base_url}/fl_dash", wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(1500)
        return _fetch_json(page, f"{site.base_url}/fl_dash_item")
    except Exception as exc:
        print(f"[{site.device_id}] flowmeter ERROR: {exc}")
        return {}


def _parse_genset_name(nearby: str) -> str:
    m = re.search(r"(Engine\s+\d+|[A-Za-z0-9 _-]{2,40})", nearby or "", re.I)
    return (m.group(1).strip() if m else "genset").strip()


def _scrape_gensets(page: Page, site: Site) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        page.goto(f"{site.base_url}/gen_realtime", wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2000)
    except Exception as exc:
        print(f"[{site.device_id}] genset list ERROR: {exc}")
        return rows

    cards = page.eval_on_selector_all(
        "a[href*='gen_realtime_detail']",
        """els => {
            const seen = new Map();
            for (const a of els) {
                if (seen.has(a.href)) continue;
                let root = a;
                for (let i = 0; i < 8; i++) {
                    if (!root.parentElement) break;
                    root = root.parentElement;
                    const t = (root.innerText || "").trim();
                    if (t.length > 15 && t.length < 400) break;
                }
                seen.set(a.href, (root.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 300));
            }
            return [...seen.entries()].map(([href, nearby]) => ({href, nearby}));
        }""",
    )

    for card in cards:
        href = card.get("href") or ""
        nearby = card.get("nearby") or ""
        name = _parse_genset_name(nearby)
        detail: dict[str, Any] = {}
        try:
            detail = _json_from_navigation(page, href, "gen_update_over")
        except Exception as exc:
            print(f"[{site.device_id}] genset detail ERROR ({name}): {exc}")
        rows.append(
            {
                "item_key": _token(href),
                "item_name": name,
                "parent_name": None,
                "summary": nearby,
                "detail": detail,
            }
        )
    return rows


def scrape_site(site: Site) -> dict[str, Any]:
    """Login sekali, ambil status dashboard + realtime KWH/flow/genset."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        page = browser.new_context().new_page()
        try:
            _login(page, site)
            status = _scrape_status(page, site)
            kwh_meters = _scrape_kwh(page, site)
            flowmeter = _scrape_flowmeter(page, site)
            gensets = _scrape_gensets(page, site)
        finally:
            browser.close()

    return {
        "status": status,
        "kwh_meters": kwh_meters,
        "flowmeter": flowmeter,
        "gensets": gensets,
    }
