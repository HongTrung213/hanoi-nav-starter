from __future__ import annotations

import json
from pathlib import Path
import requests

BASE = "http://127.0.0.1:8088"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "navigation_route_test_v08.json"
OUT.parent.mkdir(parents=True, exist_ok=True)

print("[1/4] Health")
h = requests.get(f"{BASE}/health", timeout=10)
h.raise_for_status()
health = h.json()
print(json.dumps(health, ensure_ascii=False))
if not health.get("ok"):
    raise SystemExit("Navigation API health check failed")

print("\n[2/4] Motorcycle route")
payload = {
    "origin": {"lat": 21.0723, "lon": 105.7732},
    "destination": {"lat": 21.0285, "lon": 105.8542},
    "mode": "motorcycle",
    "language": "vi-VN",
}
r = requests.post(f"{BASE}/api/navigation/route", json=payload, timeout=60)
if not r.ok:
    print(r.text)
    r.raise_for_status()
route = r.json()
OUT.write_text(json.dumps(route, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Saved: {OUT.relative_to(ROOT)}")

print("\n[3/4] Route quality summary")
summary = route.get("summary", {})
coverage = route.get("coverage", {})
print(f"distance_km          : {float(summary.get('distance_m', 0))/1000:.3f}")
print(f"duration_min         : {float(summary.get('duration_s', 0))/60:.1f}")
print(f"maneuvers            : {len(route.get('maneuvers', []))}")
print(f"route_edges          : {route.get('route_edges', {}).get('count', 0)}")
print(f"unique_osm_way_ids   : {route.get('route_edges', {}).get('unique_osm_way_ids', 0)}")
print(f"lane_guidance        : {len(route.get('lane_guidance', []))}")
print(f"speed_change_points  : {len(route.get('speed_limits', []))}")
print(f"speed_profile_zones  : {len(route.get('speed_profile', []))}")
print(f"speed_coverage_pct   : {coverage.get('speed_limit_percent', 0)}")
print(f"events               : {len(route.get('events', []))}")

print("\n[4/4] UTF-8 sample")
for m in route.get("maneuvers", [])[:5]:
    print("-", m.get("instruction"))

print("\n[OK] Navigation API v0.8 test completed.")
