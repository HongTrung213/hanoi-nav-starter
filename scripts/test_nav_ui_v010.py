from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8088"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "navigation_ui_test_v010.json"


def get(path: str):
    r = requests.get(BASE + path, timeout=10)
    r.raise_for_status()
    return r


def post(path: str, payload: dict):
    r = requests.post(BASE + path, json=payload, timeout=45)
    if not r.ok:
        print(r.text)
    r.raise_for_status()
    return r.json()


def main() -> int:
    print("[1/4] Health")
    health = get("/health").json()
    print(json.dumps(health, ensure_ascii=False))
    if health.get("version") != "0.10.0" or not health.get("ok"):
        print("[ERROR] API is not v0.10.0 healthy")
        return 1

    print("\n[2/4] UI/static assets")
    ui = get("/ui")
    js = get("/ui-assets/app.js")
    css = get("/ui-assets/style.css")
    if "Hanoi Navigation v0.10" not in ui.text or "maplibre-gl@6.7.0" not in ui.text:
        print("[ERROR] UI page does not contain v0.10/MapLibre marker")
        return 1
    print(f"ui={ui.status_code} js={js.status_code} css={css.status_code}")

    print("\n[3/4] Start session + one GPS update")
    start = post("/api/navigation/session/start", {
        "origin": {"lat": 21.072, "lon": 105.773},
        "destination": {"lat": 21.0285, "lon": 105.8542},
        "mode": "motorcycle",
        "language": "vi-VN",
    })
    sid = start["session_id"]
    route = start["route"]
    # Reuse route origin; sufficient to verify the UI-facing session payload.
    loc = post(f"/api/navigation/session/{sid}/location", {
        "lat": 21.072,
        "lon": 105.773,
        "speed_kmh": 25,
        "accuracy_m": 6,
    })
    print(f"session_id={sid}")
    print(f"route_km={route['summary']['distance_m']/1000:.3f}")
    print(f"progress={loc['progress']['percent']}% route_way={loc['snap']['current_route_edge']['osm_way_id'] if loc['snap']['current_route_edge'] else None}")

    requests.delete(BASE + f"/api/navigation/session/{sid}", timeout=10).raise_for_status()

    print("\n[4/4] Save smoke-test summary")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"health": health, "route": route["summary"], "location": loc}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved: {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
