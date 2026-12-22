"""End-to-end check of the web app: search, route, simulated trip, 3D map.

Needs the API running on port 8088 and Playwright Chromium (installed for Timbus).
Usage: python scripts/test_app_v012.py [folder for screenshots]
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8088"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def check(name: str, ok: bool, info: object = "") -> None:
    print(f"[{'OK' if ok else 'FAIL'}] {name} {info}", flush=True)
    if not ok:
        raise SystemExit(1)


def check_api() -> None:
    h = requests.get(f"{BASE}/health", timeout=10).json()
    check("health", h["ok"], h["version"])
    for q, want in {"ho guom": "Hồ Hoàn Kiếm", "nguyen trai": "Đường Nguyễn Trãi",
                    "bến xe mỹ đình": "Bến xe Mỹ Đình", "Pho Bach Mai": "Phố Bạch Mai"}.items():
        got = requests.get(f"{BASE}/api/search", params={"q": q}, timeout=10).json()["results"]
        check(f"search '{q}'", bool(got) and got[0]["name"] == want, got[0]["name"] if got else None)
    for tile, code in {"15/26020/14428": 200, "9/406/225": 200, "3/1/1": 404}.items():
        check(f"tile {tile}", requests.get(f"{BASE}/tiles/{tile}.pbf", timeout=30).status_code == code)
    native = requests.get(f"{BASE}/style.json?platform=android", timeout=10).json()
    check("android style never has text without glyphs",
          "glyphs" in native or all(x["type"] != "symbol" for x in native["layers"]))


def check_ui(kind: str, viewport: dict) -> list[str]:
    out: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport=viewport)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        def shot(name: str) -> None:
            if SHOTS:
                page.screenshot(path=SHOTS / f"{kind}-{name}.png")

        page.goto(f"{BASE}/ui")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2500)
        shot("1-map")
        page.fill("#fromInput", "ho guom")
        page.click("#results button >> nth=0")
        page.fill("#toInput", "van mieu")
        page.wait_for_selector("#results button")
        shot("2-search")
        page.click("#results button >> nth=0")
        page.wait_for_selector("#routeBox:not([hidden])")
        page.wait_for_timeout(2500)
        shot("3-route")
        out.append(f"route: {page.inner_text('#routeBox .summary')}")
        page.click("#simulateBtn")
        page.wait_for_function("document.querySelector('#remaining').textContent !== '--'")
        first = float(page.inner_text("#remaining"))
        page.wait_for_function(f"parseFloat(document.querySelector('#remaining').textContent) < {first}", timeout=25000)
        page.wait_for_timeout(1500)
        shot("4-navigate")
        out.append(f"next: {page.inner_text('#nextInstruction')}")
        page.click("#stopBtn")
        page.wait_for_selector("#planner:not([hidden])")
        page.click("#view3d")
        browser.close()
    if errors:
        raise RuntimeError(f"{kind}: {errors[:3]}")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    check_api()
    sizes = {"desktop": {"width": 1280, "height": 800}, "phone": {"width": 390, "height": 844}}
    with ThreadPoolExecutor() as pool:
        for kind, result in zip(sizes, pool.map(lambda kv: check_ui(*kv), sizes.items())):
            check(f"web {kind}", True, result)
