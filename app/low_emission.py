"""Hanoi's low-emission zones: who may not drive where, and when. Data: seed/low_emission_hanoi.json."""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from shapely.geometry import Polygon
from shapely.ops import unary_union

DATA = json.loads((Path(__file__).resolve().parents[1] / "seed" / "low_emission_hanoi.json").read_text(encoding="utf-8"))
ZONES = {z["id"]: z for z in DATA["zones"]}
VN = timezone(timedelta(hours=7))
KM_X, KM_Y = 103.9, 110.6  # one degree at Hanoi


def geojson() -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": z["id"], "name": z["name"]}, "geometry": {"type": "Polygon", "coordinates": [z["ring"]]}} for z in DATA["zones"]]}


def inside(zone: dict[str, Any], lon: float, lat: float) -> bool:
    ring, hit = zone["ring"], False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def default_vehicle(mode: str) -> str | None:
    return "car" if mode == "car" else "moto" if mode in ("motorcycle", "scooter") else None


def rule(zone_id: str, vehicle: str | None, at: datetime) -> dict[str, Any] | None:
    at = at.astimezone(VN)
    for r in DATA["rules"]:
        if (zone_id in r["zones"] and vehicle in r["vehicles"] and r["from"] <= at.date().isoformat() <= r["to"]
                and at.isoweekday() in r["days"] and r["hours"][0] <= at.hour < r["hours"][1]):
            return r
    return None


def closed(vehicle: str | None, now: datetime, lon: float, lat: float) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Zones shut to this vehicle around the time it could get there from here."""
    out = []
    for z in ZONES.values():
        km = min(math.hypot((x - lon) * KM_X, (y - lat) * KM_Y) for x, y in z["ring"])
        first = 0 if inside(z, lon, lat) or km < 1 else int(km / 50 * 60)
        for minute in range(first, int(km / 25 * 60) + 41, 10):
            r = rule(z["id"], vehicle, now + timedelta(minutes=minute))
            if r:
                out.append((z, r))
                break
    return out


def outlines(shut: list[tuple[dict[str, Any], dict[str, Any]]]) -> list[list[list[float]]]:
    """Closed zones as rings for Valhalla, which takes 10 km of outline in all: zones inside one another become one."""
    if not shut:
        return []
    whole = unary_union([Polygon(z["ring"]) for z, _ in shut])
    rings = [[[x, y] for x, y in g.exterior.coords] for g in getattr(whole, "geoms", [whole])]
    metres = sum(math.hypot((a[0] - b[0]) * KM_X, (a[1] - b[1]) * KM_Y) for r in rings for a, b in zip(r, r[1:])) * 1000
    return rings if metres < 9900 else []


def entries(coords: list[list[float]], shut: list[tuple[dict[str, Any], dict[str, Any]]]) -> list[dict[str, Any]]:
    """Where a line [[lon, lat], ...] goes into a closed zone, with metres from its start."""
    out, seen, was, at, prev = [], set(), set(), 0.0, None
    for lon, lat in coords:
        steps = [(lon, lat, 0.0)]
        if prev:
            d = math.hypot((lon - prev[0]) * KM_X, (lat - prev[1]) * KM_Y) * 1000
            n = max(1, int(d / 20)) if d < 5000 else 1
            steps = [(prev[0] + (lon - prev[0]) * i / n, prev[1] + (lat - prev[1]) * i / n, d / n) for i in range(1, n + 1)]
        for x, y, d in steps:
            at += d
            now = {z["id"]: r for z, r in shut if inside(z, x, y)}
            for i, r in now.items():
                if i not in was and r["text"] not in seen:
                    seen.add(r["text"])
                    out.append({"zone": i, "text": r["text"], "lon": x, "lat": y, "at": at})
            was = set(now)
        prev = (lon, lat)
    return out
