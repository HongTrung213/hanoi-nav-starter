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
                    "bến xe mỹ đình": "Bến xe Mỹ Đình", "Pho Bach Mai": "Phố Bạch Mai",
                    "sa pa": "Sa Pa", "ha long": "Hạ Long", "viet tri": "Việt Trì", "le hong phong hai phong": "Đường Lê Hồng Phong"}.items():
        got = requests.get(f"{BASE}/api/search", params={"q": q}, timeout=10).json()["results"]
        check(f"search '{q}'", bool(got) and got[0]["name"] == want, got[0]["name"] if got else None)
    for tile, code in {"14/13010/7214": 200, "9/406/225": 200, "5/25/14": 200, "3/1/1": 404, "15/26020/14428": 404}.items():
        check(f"tile {tile}", requests.get(f"{BASE}/tiles/{tile}.pbf", timeout=30).status_code == code)
    near = requests.get(f"{BASE}/api/category", params={"types": "fuel", "lat": 21.03, "lon": 105.85}, timeout=10).json()["results"]
    check("category fuel, closest first", len(near) > 5 and near[0]["distance_m"] <= near[-1]["distance_m"], near[0]["distance_m"])
    check("camera points", len(requests.get(f"{BASE}/api/cameras.geojson", timeout=10).json()["features"]) > 200)
    trip = requests.post(f"{BASE}/api/navigation/route", timeout=40, json={
        "origin": {"lat": 21.0287, "lon": 105.8522}, "destination": {"lat": 21.0368, "lon": 105.7823}, "mode": "car"}).json()
    kinds = {e["kind"] for e in trip["events"]}
    check("route has cameras, signals and lanes", {"CAMERA", "SIGNAL"} <= kinds and bool(trip["lane_guidance"]),
          f"{sorted(kinds)}, {len(trip['lane_guidance'])} lane advices: {sorted({g['text'] for g in trip['lane_guidance']})}")
    check("every stretch has a limit", all(z["maxspeed_kmh"] or z["default_kmh"] for z in trip["speed_profile"]), f"posted on {trip['coverage']['speed_limit_percent']}%")
    trip = requests.post(f"{BASE}/api/navigation/route", timeout=60, json={
        "origin": {"lat": 22.336, "lon": 103.844}, "destination": {"lat": 22.386, "lon": 103.46}, "mode": "car"}).json()
    kinds = [e["kind"] for e in trip["events"]]
    check("mountain trip Sa Pa - Lai Châu warns of bends and long descents", {"CURVE", "STEEP"} <= set(kinds), f"{kinds.count('CURVE')} bends, {kinds.count('STEEP')} descents")
    trips = requests.get(f"{BASE}/api/transit", params={"from_lat": 21.0287, "from_lon": 105.8522, "to_lat": 20.9503, "to_lon": 105.747, "clock": 540}, timeout=20).json()["trips"]
    check("bus and metro to Yên Nghĩa uses metro 2A", bool(trips) and any("T2A" in g.get("refs", []) for t in trips for g in t["legs"]), [round(t["minutes"]) for t in trips])
    check("mountain shading", requests.get(f"{BASE}/dem/9/403/223.png", timeout=10).status_code == 200)
    native = requests.get(f"{BASE}/style.json?platform=android", timeout=10).json()
    check("android style never has text without glyphs",
          "glyphs" in native or all("text-field" not in x.get("layout", {}) for x in native["layers"]))


def check_ui(kind: str, viewport: dict) -> list[str]:
    out: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport=viewport, has_touch=kind == "phone", is_mobile=kind == "phone")
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        def shot(name: str) -> None:
            if SHOTS:
                page.screenshot(path=SHOTS / f"{kind}-{name}.png")

        # A fake Vietnamese voice that writes down what it is asked to say.
        page.add_init_script("window.spoken = []; window.SpeechSynthesisUtterance = function (t) { this.text = t; };"
                             "Object.defineProperty(window, 'speechSynthesis', { value: { getVoices: () => [{ lang: 'vi-VN' }], speak: (u) => spoken.push(u.text), cancel() {} } });")
        page.goto(f"{BASE}/ui")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2500)
        shot("1-map")
        page.click("#cats button >> nth=2")
        page.wait_for_selector("#results button")
        page.wait_for_timeout(2000)
        shot("1b-cafes")
        page.fill("#fromInput", "ho guom")
        page.click("#results button >> nth=0")
        page.fill("#toInput", "van mieu")
        page.wait_for_selector("#results button")
        shot("2-search")
        page.click("#results button >> nth=0")
        page.wait_for_selector("#routeBox:not([hidden])")
        page.wait_for_timeout(2500)
        shot("3-route")
        rides = page.locator(".rides a").count()
        assert rides == (2 if kind == "phone" else 0), f"ride links: {rides}"
        out.append(f"route: {page.inner_text('#routeBox .summary')}")
        page.click("[data-mode=bus]")
        page.fill("#busTime", "09:00")
        page.wait_for_selector("#trips button[aria-pressed=true]")
        page.click("#lessWalk")
        page.wait_for_timeout(1500)
        page.click("#busBox summary")
        page.wait_for_timeout(1500)
        shot("3b-bus")
        out.append(f"bus: {page.inner_text('#trips button >> nth=0')!r}")
        page.click("[data-mode=motorcycle]")
        page.wait_for_selector("#routeBox:not([hidden])")
        page.wait_for_timeout(1500)
        page.click("#simulateBtn")
        page.wait_for_function("document.querySelector('#remaining').textContent !== '--'")
        first = float(page.inner_text("#remaining"))
        page.wait_for_function(f"parseFloat(document.querySelector('#remaining').textContent) < {first}", timeout=25000)
        page.wait_for_selector("#warnings li", timeout=30000)
        page.wait_for_selector("#laneBox:not([hidden])", timeout=45000)
        page.wait_for_timeout(700)
        out.append(f"lanes: {page.inner_text('#laneInfo')}; warnings: {page.inner_text('#warnings')!r}")
        out.append(f"spoken: {page.evaluate('spoken')}")
        assert page.evaluate("spoken.length") > 0
        shot("4-navigate")
        out.append(f"next: {page.inner_text('#nextInstruction')}")
        page.click("#stopBtn")
        page.wait_for_selector("#planner:not([hidden])")
        page.click("#view3d")
        page.click("#layersBtn")
        for name in ("Giới hạn tốc độ", "Xe buýt, metro", "Bãi đỗ xe"):
            page.click(f"#layerGrid button:has-text('{name}')")
        shot("5-layers")
        page.click("#layerThemes [data-theme=dark]")
        page.wait_for_selector("#layerThemes [data-theme=dark][aria-pressed=true]")
        page.wait_for_selector("#layerGrid button:has-text('Giới hạn tốc độ')[aria-pressed=true]")
        page.click("#layerClose")
        page.wait_for_timeout(3000)
        shot("6-dark")
        page.goto(f"{BASE}/ui#17.2/21.0271/105.8995")
        page.reload()
        page.wait_for_selector("#floors:not([hidden]) button")
        page.wait_for_timeout(2500)
        assert page.locator("#floors button").count() == 4
        page.click("#floors button:has-text('2')")
        page.wait_for_timeout(1500)
        shot("7-indoor")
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
