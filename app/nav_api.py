from __future__ import annotations

import math
import os
import threading
import time
import uuid
from pathlib import Path
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import psycopg
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from psycopg.rows import dict_row
from shapely.geometry import LineString

from app import low_emission, roads, transit
from app.basemap import router as basemap_router
from app.polyline6 import decode_polyline6

VALHALLA_URL = os.getenv("VALHALLA_URL", "http://127.0.0.1:8002").rstrip("/")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://nav:navpass@127.0.0.1:5432/hanoi_nav"
)

APP_VERSION = "0.16.0"
BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"

Mode = Literal["car", "motorcycle", "scooter", "walk", "bicycle"]


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RouteRequest(BaseModel):
    origin: Point
    destination: Point
    mode: Mode = "motorcycle"
    language: str = "vi-VN"
    alternatives: int = Field(default=0, ge=0, le=2)
    vehicle: str | None = Field(default=None, max_length=20)  # for the low-emission zones: see seed/low_emission_rules.json
    depart_at: datetime | None = None


class GPSPoint(Point):
    time: int | None = None
    accuracy: float | None = Field(default=None, ge=0)
    speed: float | None = Field(default=None, ge=0)
    bearing: float | None = Field(default=None, ge=0, le=360)


class MatchRequest(BaseModel):
    points: list[GPSPoint] = Field(min_length=2, max_length=500)
    mode: Mode = "motorcycle"


class SessionLocationRequest(Point):
    speed_kmh: float | None = Field(default=None, ge=0, le=250)
    bearing: float | None = Field(default=None, ge=0, le=360)
    accuracy_m: float = Field(default=8.0, ge=0, le=200)
    timestamp_ms: int | None = None


OFF_ROUTE_BASE_M = float(os.getenv("OFF_ROUTE_BASE_M", "45"))
OFF_ROUTE_SAMPLES = int(os.getenv("OFF_ROUTE_SAMPLES", "3"))
OVERSPEED_TOLERANCE_KMH = float(os.getenv("OVERSPEED_TOLERANCE_KMH", "3"))
EVENT_LOOKAHEAD_M = float(os.getenv("EVENT_LOOKAHEAD_M", "2000"))
SESSION_TTL_S = int(os.getenv("SESSION_TTL_S", "21600"))

_SESSIONS: dict[str, dict[str, Any]] = {}
_SESSION_LOCK = threading.RLock()


def valhalla_costing(mode: Mode) -> tuple[str, dict[str, Any]]:
    if mode == "car":
        return "auto", {}
    if mode == "motorcycle":
        return "motorcycle", {"use_highways": 0.2, "use_tolls": 0.1, "use_trails": 0.0}
    if mode == "scooter":
        return "motor_scooter", {"use_primary": 0.6, "top_speed": 70}
    if mode == "walk":
        return "pedestrian", {}
    if mode == "bicycle":
        return "bicycle", {}
    raise ValueError(f"Unsupported mode: {mode}")


def post_valhalla(path: str, payload: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    try:
        response = requests.post(
            f"{VALHALLA_URL}/{path.lstrip('/')}", json=payload, timeout=timeout
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Valhalla unavailable: {exc}") from exc

    if not response.ok:
        try:
            detail = response.json()
        except Exception:
            detail = response.text
        raise HTTPException(status_code=502, detail={"valhalla": detail})
    return response.json()


def get_valhalla_status() -> dict[str, Any]:
    try:
        r = requests.get(f"{VALHALLA_URL}/status", timeout=3)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def db_health() -> dict[str, Any]:
    try:
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _linestring_wkt(coords: list[tuple[float, float]]) -> str:
    if len(coords) < 2:
        raise ValueError("Route shape has fewer than 2 coordinates")
    return LineString(coords).wkt


def _summarize_trip(raw: dict[str, Any]) -> tuple[float, float, list[dict[str, Any]], str]:
    trip = raw.get("trip") or {}
    summary = trip.get("summary") or {}
    length_km = float(summary.get("length") or 0.0)
    time_s = float(summary.get("time") or 0.0)
    legs = trip.get("legs") or []
    if not legs:
        raise HTTPException(status_code=502, detail="Valhalla returned no route legs")
    shape = legs[0].get("shape")
    if not shape:
        raise HTTPException(status_code=502, detail="Valhalla returned no route shape")
    maneuvers: list[dict[str, Any]] = []
    for leg_index, leg in enumerate(legs):
        for m in leg.get("maneuvers") or []:
            m2 = dict(m)
            m2["leg_index"] = leg_index
            maneuvers.append(m2)
    return length_km * 1000.0, time_s, maneuvers, shape


def _route_edge_attributes(
    encoded_shape: str, costing: str, costing_options: dict[str, Any]
) -> list[dict[str, Any]]:
    attrs = [
        "edge.names",
        "edge.length",
        "edge.speed",
        "edge.begin_shape_index",
        "edge.end_shape_index",
        "edge.way_id",
        "edge.lane_count",
        "edge.speed_limit",
        "edge.road_class",
        "edge.begin_heading",
        "edge.end_heading",
        "edge.forward",
    ]
    payload: dict[str, Any] = {
        "encoded_polyline": encoded_shape,
        "shape_match": "edge_walk",
        "costing": costing,
        "filters": {"attributes": attrs, "action": "include"},
    }
    if costing_options:
        payload["costing_options"] = {costing: costing_options}
    raw = post_valhalla("trace_attributes", payload)
    edges = raw.get("edges") or []
    return [dict(e) for e in edges]


def _decorate_edges_with_distance(
    edges: list[dict[str, Any]], route_length_m: float
) -> list[dict[str, Any]]:
    total_edge_m = sum(float(e.get("length") or 0.0) * 1000.0 for e in edges)
    scale = route_length_m / total_edge_m if total_edge_m > 0 else 1.0
    cursor = 0.0
    out: list[dict[str, Any]] = []
    for idx, raw in enumerate(edges):
        e = dict(raw)
        length_m = float(e.get("length") or 0.0) * 1000.0 * scale
        e["edge_index"] = idx
        e["from_m"] = round(cursor, 1)
        e["to_m"] = round(cursor + length_m, 1)
        e["length_m"] = round(length_m, 1)
        cursor += length_m
        out.append(e)
    if out:
        out[-1]["to_m"] = round(route_length_m, 1)
    return out


def _normalize_speed_limit(value: Any) -> int | None:
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    # Valhalla/OSM unknown or sentinel-like values should not become warnings.
    if v <= 0 or v > 200:
        return None
    return v


def _first_name(edge: dict[str, Any]) -> str | None:
    names = edge.get("names") or []
    if isinstance(names, list) and names:
        first = names[0]
        if isinstance(first, str):
            return first
    return None


def _add_limits(edges: list[dict[str, Any]], tags: dict[int, dict[str, str]], mode: str) -> None:
    """Posted limit from the map, and the legal default where no sign is mapped."""
    for e in edges:
        t = tags.get(int(e.get("way_id") or 0))
        if t is None:
            continue
        value, source = roads.speed_limit(t, bool(e.get("forward", True)), mode != "car")
        e["speed_limit"] = value if source == "posted" else None
        e["default_limit"] = value


def _speed_profile(edges: list[dict[str, Any]], route_length_m: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """Build contiguous posted-speed zones from exact Valhalla route edges."""
    if not edges:
        return [], [], 0.0

    zones: list[dict[str, Any]] = []
    known_m = 0.0
    current: dict[str, Any] | None = None

    for e in edges:
        speed = _normalize_speed_limit(e.get("speed_limit"))
        start = float(e.get("from_m") or 0.0)
        end = float(e.get("to_m") or start)
        if speed is not None:
            known_m += max(0.0, end - start)

        if current is not None and current["maxspeed_kmh"] == speed and current["default_kmh"] == e.get("default_limit"):
            current["to_m"] = round(end, 1)
            current["way_ids"].append(e.get("way_id"))
            continue

        if current is not None:
            current["way_ids"] = list(dict.fromkeys(x for x in current["way_ids"] if x is not None))
            zones.append(current)

        current = {
            "from_m": round(start, 1),
            "to_m": round(end, 1),
            "maxspeed_kmh": speed,
            "default_kmh": e.get("default_limit"),
            "road_name": _first_name(e),
            "road_class": e.get("road_class"),
            "way_ids": [e.get("way_id")],
        }

    if current is not None:
        current["way_ids"] = list(dict.fromkeys(x for x in current["way_ids"] if x is not None))
        zones.append(current)

    changes: list[dict[str, Any]] = []
    last_known: int | None = None
    for z in zones:
        speed = z["maxspeed_kmh"]
        if speed is None:
            last_known = None
            continue
        if speed != last_known:
            changes.append(
                {
                    "distance_from_start_m": z["from_m"],
                    "maxspeed_kmh": speed,
                    "road_name": z.get("road_name"),
                    "road_class": z.get("road_class"),
                }
            )
        last_known = speed

    coverage = 0.0 if route_length_m <= 0 else min(100.0, 100.0 * known_m / route_length_m)
    return zones, changes, round(coverage, 1)


def _way_tags(way_ids: list[int]) -> dict[int, dict[str, str]]:
    with psycopg.connect(DATABASE_URL) as conn:
        rows = conn.execute("SELECT DISTINCT ON (osm_way_id) osm_way_id, tags FROM road_segment "
                            "WHERE osm_way_id = ANY(%s::bigint[]) ORDER BY osm_way_id", (sorted(set(way_ids)),)).fetchall()
    return {int(i): t for i, t in rows}


# Valhalla maneuver types. A fork is judged by side, but its main branch may carry straight-on arrows.
LANE_KIND = {8: "through", 17: "through", 22: "through", 10: "right", 11: "right", 14: "left", 15: "left",
             12: "uturn", 13: "uturn"}
FORK_KIND = {9: "right", 16: "left", 18: "right", 19: "left", 20: "right", 21: "left", 23: "right", 24: "left"}


def _lane_guidance_for_maneuvers(edges: list[dict[str, Any]], maneuvers: list[dict[str, Any]],
                                 tags: dict[int, dict[str, str]], mode: str) -> list[dict[str, Any]]:
    """Lanes to use before each turn: from mapped arrows, else a rule of thumb (source says which)."""
    if mode not in ("car", "motorcycle", "scooter"):
        return []
    moto, out, previous = mode != "car", [], 0
    for mi, m in enumerate(maneuvers):
        begin, kind = m.get("begin_shape_index"), LANE_KIND.get(m.get("type")) or FORK_KIND.get(m.get("type"))
        if not isinstance(begin, int):
            continue
        before = [e for e in edges if isinstance(e.get("end_shape_index"), int) and previous < e["end_shape_index"] <= begin]
        previous = begin
        if not kind or not before:
            continue
        at, best = float(before[-1]["to_m"]), None
        for e in reversed(before):
            if at - float(e["to_m"]) > 150:
                break
            info = roads.lanes(tags.get(int(e.get("way_id") or 0), {}), bool(e.get("forward", True)))
            if not info:
                continue
            if info["count"] < 2:
                break
            pick, source = roads.recommend(info, kind, moto)
            if source == "rule" and m.get("type") in FORK_KIND:
                ahead = roads.recommend(info, "through", moto)
                if ahead[1] == "mapped":
                    pick, source = ahead
            if best is None or source == "mapped":
                best = (e, info, pick, source)
            if source == "mapped":
                break
        if best is None or all(best[2]):
            continue
        e, info, pick, source = best
        out.append({
            "maneuver_index": mi, "maneuver_type": m.get("type"), "instruction": m.get("instruction"),
            "distance_from_start_m": at, "osm_way_id": e.get("way_id"), "road_name": _first_name(e),
            "lane_count": info["count"], "source": source, "text": roads.lane_text(pick, source, kind), "kind": kind,
            "lanes": [{"index": i + 1, "turns": [t for t in (info["turns"][i] if info["turns"] else "").split(";") if t],
                       "recommended": use} for i, use in enumerate(pick)],
        })
    return out


# kind number in nav_hazard: (name, icon, title, metres from the route line that still count)
HAZARDS = {1: ("SIGNAL", "🚦", "Đèn giao thông", 11), 2: ("BUMP", "⚠️", "Gờ giảm tốc", 6), 3: ("RAIL", "🚆", "Giao đường sắt", 11),
           4: ("TOLL", "🎫", "Trạm thu phí", 15), 5: ("HEIGHT", "🚧", "Giới hạn chiều cao", 6), 6: ("CAMERA", "📷", "Camera phạt nguội", 40),
           7: ("CAMERA", "📸", "Camera bắn tốc độ", 25), 8: ("SIGN", "⏱️", "Biển tốc độ tối đa", 11), 9: ("SIGN", "⛔", "", 11),
           10: ("CURVE", "↩️", "Khúc cua gấp", 11), 11: ("STEEP", "⛰️", "Dốc xuống dài", 11)}


def _hazard_title(kind: int, value: int, note: str) -> str:
    if kind == 6:
        return "Camera phạt nguội" if value >= 2 else "Có thể có camera"
    if kind == 5:
        return f"Giới hạn chiều cao {value / 10:g} m".replace(".", ",")
    if kind == 8:
        return f"Tốc độ tối đa {value}"
    if kind == 10 and value > 1:
        return f"{value} khúc cua gấp trong {note} km".replace(".0 ", " ").replace(".", ",")
    if kind == 11:
        return f"Dốc xuống {value}%, dài {note} km".replace(".0 ", " ").replace(".", ",")
    return note if kind == 9 else HAZARDS[kind][2]


def _event_rows(route_wkt: str, route_length_m: float, mode: str) -> list[dict[str, Any]]:
    """Cameras, signs, signals and other warnings along the route, from nav_hazard."""
    clearance = 35 if mode == "car" else 22
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        if conn.execute("SELECT to_regclass('nav_hazard') AS t").fetchone()["t"] is None:
            return []  # scripts/build_offline_pack.py has not been run yet
        rows = conn.execute(
            """
            WITH r AS (SELECT ST_GeomFromText(%s, 4326) AS geom), x AS (
            SELECT h.id, h.kind, h.value, h.note, h.bearing, ST_X(h.geom) AS lon, ST_Y(h.geom) AS lat,
                   ST_Distance(h.geom::geography, ST_ClosestPoint(r.geom, h.geom)::geography) AS off,
                   ST_LineLocatePoint(r.geom, h.geom) AS f, ST_Length(r.geom) AS len, r.geom AS route
            FROM nav_hazard h, r
            WHERE ST_DWithin(h.geom, r.geom, 0.0005) AND NOT (h.kind = 6 AND h.value = 0))
            SELECT id, kind, value, note, lon, lat, off, f FROM x
            WHERE bearing IS NULL  -- one-way warnings: compare with the direction of this trip there
               OR cos(radians(bearing) - ST_Azimuth(ST_LineInterpolatePoint(route, greatest(0, f - 0.00014 / len)),
                                                    ST_LineInterpolatePoint(route, least(1, f + 0.00014 / len)))) > 0.34
            ORDER BY f, id
            """, (route_wkt,)).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        name, icon, _, reach = HAZARDS[r["kind"]]
        if r["off"] > reach or (r["kind"] == 5 and r["value"] > clearance):
            continue
        title, at = _hazard_title(r["kind"], r["value"], r["note"]), round(route_length_m * float(r["f"]), 1)
        if any(p["title"] == title and at - p["distance_from_start_m"] < 60 for p in out[-6:]):
            continue
        out.append({"id": r["id"], "kind": name, "icon": icon, "title": title, "note": r["note"], "lon": r["lon"], "lat": r["lat"],
                    "sure": not (r["kind"] == 6 and r["value"] < 2), "route_offset_m": round(float(r["off"]), 1),
                    "distance_from_start_m": at})
    return out


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="Hanoi Navigation API",
    version=APP_VERSION,
    description="Own-stack Hanoi navigation: OSM + Valhalla + PostGIS + Timbus.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(basemap_router)

if WEB_DIR.exists():
    app.mount("/ui-assets", StaticFiles(directory=WEB_DIR), name="ui-assets")


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "name": "Hanoi Navigation API",
        "version": APP_VERSION,
        "docs": "/docs",
        "ui": "/ui",
    }


@app.get("/ui", include_in_schema=False)
def navigation_ui():
    index = WEB_DIR / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="Navigation UI assets not installed")
    return FileResponse(index)


@app.get("/health")
def health() -> dict[str, Any]:
    valhalla = get_valhalla_status()
    database = db_health()
    ok = bool(valhalla.get("version")) and database.get("ok") is True
    return {"ok": ok, "version": APP_VERSION, "valhalla": valhalla, "database": database}


def _build_navigation_route(req: RouteRequest) -> tuple[dict[str, Any], dict[str, Any]]:
    costing, costing_options = valhalla_costing(req.mode)
    payload: dict[str, Any] = {
        "locations": [req.origin.model_dump(), req.destination.model_dump()],
        "costing": costing,
        "directions_options": {"language": req.language, "units": "kilometers"},
        "shape_format": "polyline6",
    }
    if costing_options:
        payload["costing_options"] = {costing: costing_options}
    if req.alternatives:
        payload["alternates"] = req.alternatives

    now = req.depart_at or datetime.now(low_emission.VN)
    if now.tzinfo is None:
        now = now.replace(tzinfo=low_emission.VN)
    vehicle = (req.vehicle or low_emission.default_vehicle(req.mode)) if low_emission.default_vehicle(req.mode) else None
    shut = low_emission.closed(vehicle, now, req.origin.lon, req.origin.lat)
    rings = low_emission.outlines(shut)
    try:
        raw = post_valhalla("route", {**payload, "exclude_polygons": rings} if rings else payload)
    except HTTPException:
        if not rings:
            raise
        raw = post_valhalla("route", payload)  # the trip starts or ends inside: go in, with a warning
    route_length_m, time_s, maneuvers, encoded_shape = _summarize_trip(raw)
    coords = decode_polyline6(encoded_shape)
    route_wkt = _linestring_wkt(coords)

    exact_edges = _route_edge_attributes(encoded_shape, costing, costing_options)
    edges = _decorate_edges_with_distance(exact_edges, route_length_m)
    route_way_ids = [e.get("way_id") for e in edges if e.get("way_id") is not None]

    tags = _way_tags([int(x) for x in route_way_ids])
    _add_limits(edges, tags, req.mode)
    speed_profile, speed_changes, speed_coverage = _speed_profile(edges, route_length_m)
    lanes = _lane_guidance_for_maneuvers(edges, maneuvers, tags, req.mode)
    events = _event_rows(route_wkt, route_length_m, req.mode)
    entered = low_emission.entries(coords, shut)
    for z in entered:
        events.append({"id": f"zone-{z['zone']}", "kind": "ZONE", "icon": "🚫", "title": z["text"][0].upper() + z["text"][1:], "note": "", "lon": z["lon"],
                       "lat": z["lat"], "sure": True, "route_offset_m": 0.0, "distance_from_start_m": round(min(z["at"], route_length_m), 1)})
    events.sort(key=lambda e: e["distance_from_start_m"])

    response = {
        "mode": req.mode,
        "costing": costing,
        "summary": {
            "distance_m": round(route_length_m, 1),
            "duration_s": round(time_s, 1),
        },
        "shape": {"format": "polyline6", "encoded": encoded_shape},
        "maneuvers": maneuvers,
        "lane_guidance": lanes,
        "speed_limits": speed_changes,
        "speed_profile": speed_profile,
        "events": events,
        "low_emission": {"vehicle": vehicle, "entered": [z["text"] for z in entered],
                         "closed": sorted({r["text"] for _, r in shut})},
        "route_edges": {
            "count": len(edges),
            "unique_osm_way_ids": len(set(int(x) for x in route_way_ids)),
        },
        "coverage": {
            "speed_limit_percent": speed_coverage,
            "lane_guidance_count": len(lanes),
            "event_count": len(events),
            "lane_guidance": "OSM turn:lanes per direction; source=rule where only the lane count is mapped",
            "traffic_signs": "nav_hazard: OpenStreetMap plus seed/cameras_hanoi.txt",
            "cameras": "nav_hazard: OpenStreetMap plus seed/cameras_hanoi.txt",
        },
    }
    internal = {
        "coords": coords,
        "edges": edges,
        "route_way_ids": [int(x) for x in route_way_ids],
    }
    return response, internal


@app.get("/api/low-emission")
def low_emission_rules() -> dict[str, Any]:
    return {k: v for k, v in low_emission.DATA.items() if k != "zones"}


INDOOR = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main" / "assets" / "indoor.json"


@app.get("/api/indoor.json", include_in_schema=False)
def indoor_plans() -> FileResponse:
    """Floor plans of a few malls and a museum. Same file as in the phone app."""
    return FileResponse(INDOOR, media_type="application/json", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/transit")
def transit_trips(from_lat: float, from_lon: float, to_lat: float, to_lon: float, clock: int | None = None, less_walking: bool = False) -> dict[str, Any]:
    """Trips by bus and metro. clock = minutes after midnight, now when left out. Times are estimates: there is no live bus data."""
    if clock is None:
        now = datetime.now(timezone(timedelta(hours=7)))
        clock = now.hour * 60 + now.minute
    trips = transit.network().plan(from_lat, from_lon, to_lat, to_lon, clock % 1440, less_walking)
    for trip in trips:
        for leg in trip["legs"]:
            if leg["kind"] != "walk":
                continue
            leg["shape"] = [leg["from"], leg["to"]]
            if leg["metres"] < 60:
                continue
            try:
                raw = post_valhalla("route", {"costing": "pedestrian", "directions_type": "none", "locations": [{"lat": a, "lon": b} for a, b in (leg["from"], leg["to"])]})["trip"]
            except HTTPException:
                continue  # no path there: a straight line will do
            length = raw["summary"]["length"] * 1000
            if length <= leg["metres"] * 3 + 150:
                trip["minutes"] += length / 75 - leg["minutes"]
                leg |= {"metres": length, "minutes": length / 75, "shape": [leg["from"], *([lat, lon] for lon, lat in decode_polyline6(raw["legs"][0]["shape"])), leg["to"]]}
    trips.sort(key=lambda t: t["minutes"])
    return {"clock": clock, "trips": trips}


@app.post("/api/navigation/route")
def navigation_route(req: RouteRequest) -> dict[str, Any]:
    response, _ = _build_navigation_route(req)
    return response


@app.post("/api/navigation/match")
def navigation_match(req: MatchRequest) -> dict[str, Any]:
    costing, costing_options = valhalla_costing(req.mode)
    shape = []
    accuracies = []
    for p in req.points:
        item: dict[str, Any] = {"lat": p.lat, "lon": p.lon}
        if p.time is not None:
            item["time"] = p.time
        shape.append(item)
        if p.accuracy is not None:
            accuracies.append(float(p.accuracy))

    median_accuracy = sorted(accuracies)[len(accuracies) // 2] if accuracies else 10.0
    gps_accuracy = min(50.0, max(3.0, median_accuracy))
    search_radius = min(100.0, max(20.0, gps_accuracy * 2.5))

    payload: dict[str, Any] = {
        "shape": shape,
        "costing": costing,
        "shape_match": "map_snap",
        "trace_options": {
            "gps_accuracy": gps_accuracy,
            "search_radius": search_radius,
        },
        "filters": {
            "attributes": [
                "edge.names", "edge.id", "edge.way_id", "edge.speed",
                "edge.speed_limit", "edge.lane_count", "edge.road_class",
                "matched.point", "matched.edge_index", "matched.distance_from_trace_point",
            ],
            "action": "include",
        },
        "shape_format": "polyline6",
    }
    if costing_options:
        payload["costing_options"] = {costing: costing_options}

    raw = post_valhalla("trace_attributes", payload)
    return {
        "mode": req.mode,
        "costing": costing,
        "gps_accuracy_m": gps_accuracy,
        "search_radius_m": search_radius,
        "match": raw,
    }


@app.get("/api/navigation/events")
def navigation_events(encoded_polyline6: str, route_length_m: float, mode: Mode = "motorcycle") -> dict[str, Any]:
    try:
        coords = decode_polyline6(encoded_polyline6)
        wkt = _linestring_wkt(coords)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    costing, options = valhalla_costing(mode)
    attrs = _route_edge_attributes(encoded_polyline6, costing, options)
    edges = _decorate_edges_with_distance(attrs, route_length_m)
    way_ids = [e.get("way_id") for e in edges if e.get("way_id") is not None]
    _add_limits(edges, _way_tags([int(x) for x in way_ids]), mode)
    speed_profile, speed_changes, speed_coverage = _speed_profile(edges, route_length_m)
    return {
        "events": _event_rows(wkt, route_length_m, mode),
        "speed_limits": speed_changes,
        "speed_profile": speed_profile,
        "speed_limit_coverage_percent": speed_coverage,
    }


# ---------------------------
# Realtime navigation session
# ---------------------------

def _haversine_m(a_lon: float, a_lat: float, b_lon: float, b_lat: float) -> float:
    r = 6371008.8
    p1 = math.radians(a_lat)
    p2 = math.radians(b_lat)
    dp = math.radians(b_lat - a_lat)
    dl = math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def _route_cumulative(coords: list[tuple[float, float]]) -> list[float]:
    out = [0.0]
    for i in range(1, len(coords)):
        out.append(out[-1] + _haversine_m(coords[i-1][0], coords[i-1][1], coords[i][0], coords[i][1]))
    return out


def _xy_m(lon: float, lat: float, ref_lon: float, ref_lat: float) -> tuple[float, float]:
    r = 6371008.8
    x = math.radians(lon - ref_lon) * r * math.cos(math.radians(ref_lat))
    y = math.radians(lat - ref_lat) * r
    return x, y


def _project_to_route(
    coords: list[tuple[float, float]],
    cumulative: list[float],
    lon: float,
    lat: float,
    hint_progress_m: float | None = None,
) -> dict[str, Any]:
    if len(coords) < 2:
        raise ValueError("Route has fewer than 2 points")
    best: dict[str, Any] | None = None
    for i in range(len(coords) - 1):
        a_lon, a_lat = coords[i]
        b_lon, b_lat = coords[i + 1]
        ax, ay = _xy_m(a_lon, a_lat, lon, lat)
        bx, by = _xy_m(b_lon, b_lat, lon, lat)
        vx, vy = bx - ax, by - ay
        denom = vx * vx + vy * vy
        t = 0.0 if denom <= 1e-9 else max(0.0, min(1.0, -(ax * vx + ay * vy) / denom))
        px, py = ax + t * vx, ay + t * vy
        dist = math.hypot(px, py)
        seg_len = cumulative[i + 1] - cumulative[i]
        progress = cumulative[i] + t * max(0.0, seg_len)
        score = dist
        if hint_progress_m is not None:
            if progress < hint_progress_m - 180.0:
                score += min(800.0, (hint_progress_m - progress - 180.0) * 0.45)
            elif progress > hint_progress_m + 3000.0:
                score += min(800.0, (progress - hint_progress_m - 3000.0) * 0.2)
        if best is None or score < best["score"]:
            best = {
                "segment_index": i,
                "t": t,
                "offset_m": dist,
                "progress_m": progress,
                "snapped_lon": a_lon + (b_lon - a_lon) * t,
                "snapped_lat": a_lat + (b_lat - a_lat) * t,
                "score": score,
            }
    assert best is not None
    best.pop("score", None)
    return best


def _maneuver_positions(maneuvers: list[dict[str, Any]], cumulative: list[float]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    last_idx = max(0, len(cumulative) - 1)
    for idx, m in enumerate(maneuvers):
        shape_idx = m.get("begin_shape_index")
        if not isinstance(shape_idx, int):
            continue
        shape_idx = max(0, min(last_idx, shape_idx))
        out.append({"maneuver_index": idx, "distance_from_start_m": cumulative[shape_idx], "maneuver": m})
    return out


def _speed_state(profile: list[dict[str, Any]], progress_m: float, speed_kmh: float | None) -> dict[str, Any]:
    zone = None
    for z in profile:
        if float(z.get("from_m") or 0.0) <= progress_m <= float(z.get("to_m") or 0.0) + 1.0:
            zone = z
            break
    posted = None if not zone else zone.get("maxspeed_kmh")
    limit = posted if posted is not None or not zone else zone.get("default_kmh")
    overspeed = bool(speed_kmh is not None and limit is not None and speed_kmh > float(limit) + OVERSPEED_TOLERANCE_KMH)
    return {
        "current_kmh": None if speed_kmh is None else round(float(speed_kmh), 1),
        "limit_kmh": limit,
        "overspeed": overspeed,
        "tolerance_kmh": OVERSPEED_TOLERANCE_KMH,
        "source": None if limit is None else "posted" if posted is not None else "legal_default",
    }


def _next_maneuver_state(positions: list[dict[str, Any]], progress_m: float) -> dict[str, Any] | None:
    for item in positions:
        d = float(item["distance_from_start_m"])
        if d + 5.0 >= progress_m:
            m = dict(item["maneuver"])
            return {
                "maneuver_index": item["maneuver_index"],
                "instruction": m.get("instruction"),
                "type": m.get("type"),
                "distance_m": round(max(0.0, d - progress_m), 1),
                "bearing_after": m.get("bearing_after"),
                "street_names": m.get("street_names") or [],
            }
    return None


def _next_lane_state(lanes: list[dict[str, Any]], progress_m: float) -> dict[str, Any] | None:
    candidates = []
    for lane in lanes:
        d = lane.get("distance_from_start_m")
        if d is None:
            continue
        ahead = float(d) - progress_m
        if -10.0 <= ahead <= 1500.0:
            item = dict(lane)
            item["distance_m"] = round(max(0.0, ahead), 1)
            candidates.append(item)
    if not candidates:
        return None
    candidates.sort(key=lambda x: x["distance_m"])
    return candidates[0]


def _events_ahead(events: list[dict[str, Any]], progress_m: float) -> list[dict[str, Any]]:
    out = []
    for event in events:
        d = float(event.get("distance_from_start_m") or 0.0)
        ahead = d - progress_m
        if -15.0 <= ahead <= EVENT_LOOKAHEAD_M:
            item = dict(event)
            item["distance_m"] = round(max(0.0, ahead), 1)
            out.append(item)
    out.sort(key=lambda x: x["distance_m"])
    return out[:12]


def _current_route_edge(route_state: dict[str, Any], progress_m: float) -> dict[str, Any] | None:
    """Return the exact Valhalla route edge at the current route progress."""
    edges = route_state.get("edges") or []
    if not edges:
        return None
    chosen = None
    for e in edges:
        start = float(e.get("from_m") or 0.0)
        end = float(e.get("to_m") or start)
        if start - 1.0 <= progress_m <= end + 1.0:
            chosen = e
            break
        if start <= progress_m:
            chosen = e
    if chosen is None:
        chosen = edges[0]
    return {
        "edge_index": chosen.get("edge_index"),
        "osm_way_id": chosen.get("way_id"),
        "road_names": chosen.get("names") or [],
        "road_name": _first_name(chosen),
        "road_class": chosen.get("road_class"),
        "speed_limit_kmh": _normalize_speed_limit(chosen.get("speed_limit")),
        "routing_speed_kmh": _normalize_speed_limit(chosen.get("speed")),
        "lane_count": chosen.get("lane_count"),
        "from_m": chosen.get("from_m"),
        "to_m": chosen.get("to_m"),
        "source": "valhalla_planned_route_edge",
    }


def _network_match_history(session: dict[str, Any]) -> dict[str, Any] | None:
    history = list(session.get("gps_history") or [])[-6:]
    if len(history) < 2:
        return None
    costing, costing_options = valhalla_costing(session["mode"])
    shape = []
    accuracies = []
    for idx, p in enumerate(history):
        item = {"lat": p["lat"], "lon": p["lon"]}
        if p.get("timestamp_ms") is not None:
            item["time"] = int(p["timestamp_ms"] // 1000)
        else:
            item["time"] = idx
        shape.append(item)
        if p.get("accuracy_m") is not None:
            accuracies.append(float(p["accuracy_m"]))
    accuracy = sorted(accuracies)[len(accuracies)//2] if accuracies else 8.0
    accuracy = min(50.0, max(3.0, accuracy))
    radius = min(100.0, max(20.0, accuracy * 2.5))
    payload: dict[str, Any] = {
        "shape": shape,
        "costing": costing,
        "shape_match": "map_snap",
        "trace_options": {"gps_accuracy": accuracy, "search_radius": radius},
        "filters": {
            "attributes": [
                "edge.names", "edge.way_id", "edge.speed_limit", "edge.lane_count",
                "matched.point", "matched.type", "matched.edge_index",
                "matched.distance_along_edge", "matched.distance_from_trace_point",
            ],
            "action": "include",
        },
    }
    if costing_options:
        payload["costing_options"] = {costing: costing_options}
    try:
        raw = post_valhalla("trace_attributes", payload, timeout=10)
    except HTTPException:
        return None
    matched = raw.get("matched_points") or []
    edges = raw.get("edges") or []
    if not matched:
        return None

    # Prefer the newest matched point that has a usable edge index. The newest
    # trace point can legitimately be interpolated/unmatched while Meili still
    # has a valid current edge immediately before it.
    mp = matched[-1]
    edge = None
    edge_index = None
    selected_offset = 0
    for back, candidate in enumerate(reversed(matched)):
        raw_index = candidate.get("edge_index")
        try:
            idx = int(raw_index)
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(edges):
            mp = candidate
            edge_index = idx
            edge = edges[idx]
            selected_offset = back
            break

    if edge is None and mp.get("type") == "unmatched":
        return {
            "type": "unmatched",
            "search_radius_m": radius,
            "matched_points": len(matched),
            "edges": len(edges),
        }

    return {
        "type": mp.get("type"),
        "lat": mp.get("lat"),
        "lon": mp.get("lon"),
        "distance_from_gps_m": mp.get("distance_from_trace_point"),
        "distance_along_edge": mp.get("distance_along_edge"),
        "edge_index": edge_index,
        "osm_way_id": None if edge is None else edge.get("way_id"),
        "road_names": [] if edge is None else (edge.get("names") or []),
        "speed_limit_kmh": None if edge is None else _normalize_speed_limit(edge.get("speed_limit")),
        "lane_count": None if edge is None else edge.get("lane_count"),
        "search_radius_m": radius,
        "matched_points": len(matched),
        "edges": len(edges),
        "selected_history_offset": selected_offset,
    }


def _nearest_road(lat: float, lon: float) -> dict[str, Any] | None:
    sql = """
    WITH p AS (
      SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS geom
    ), nearest AS (
      SELECT r.id, r.osm_way_id, r.name, r.highway, r.maxspeed_kmh, r.geom
      FROM road_segment r  -- the point must be written out here, or the spatial index is not used
      ORDER BY r.geom <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326)
      LIMIT 1
    )
    SELECT n.id, n.osm_way_id, n.name, n.highway, n.maxspeed_kmh,
           ST_Distance(n.geom::geography, p.geom::geography) AS offset_m
    FROM nearest n, p
    """
    try:
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (lon, lat, lon, lat))
                row = cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["offset_m"] = round(float(d.get("offset_m") or 0.0), 1)
        return d
    except Exception:
        return None


def _prepare_session_route(route: dict[str, Any], internal: dict[str, Any]) -> dict[str, Any]:
    coords = internal["coords"]
    cumulative = _route_cumulative(coords)
    return {
        "route": route,
        "coords": coords,
        "cumulative": cumulative,
        "edges": internal.get("edges") or [],
        "maneuver_positions": _maneuver_positions(route.get("maneuvers") or [], cumulative),
    }


def _cleanup_sessions() -> None:
    now = time.time()
    stale = []
    for sid, session in _SESSIONS.items():
        if now - float(session.get("last_update_at") or session.get("created_at") or now) > SESSION_TTL_S:
            stale.append(sid)
    for sid in stale:
        _SESSIONS.pop(sid, None)


def _session_public_status(session: dict[str, Any]) -> dict[str, Any]:
    route = session["route_state"]["route"]
    return {
        "session_id": session["session_id"],
        "mode": session["mode"],
        "created_at": session["created_at"],
        "last_update_at": session.get("last_update_at"),
        "reroute_count": session.get("reroute_count", 0),
        "off_route_streak": session.get("off_route_streak", 0),
        "progress_m": round(float(session.get("progress_m") or 0.0), 1),
        "route_summary": route.get("summary"),
        "destination": session["destination"],
    }


@app.post("/api/navigation/session/start")
def navigation_session_start(req: RouteRequest) -> dict[str, Any]:
    route, internal = _build_navigation_route(req)
    route_state = _prepare_session_route(route, internal)
    sid = str(uuid.uuid4())
    now = time.time()
    session = {
        "session_id": sid,
        "lock": threading.Lock(),
        "mode": req.mode,
        "language": req.language,
        "vehicle": req.vehicle,
        "destination": req.destination.model_dump(),
        "created_at": now,
        "last_update_at": now,
        "reroute_count": 0,
        "off_route_streak": 0,
        "progress_m": 0.0,
        "gps_history": deque(maxlen=8),
        "route_state": route_state,
    }
    with _SESSION_LOCK:
        _cleanup_sessions()
        _SESSIONS[sid] = session
    return {
        "session_id": sid,
        "storage": "in_memory",
        "off_route_policy": {"base_threshold_m": OFF_ROUTE_BASE_M, "consecutive_samples": OFF_ROUTE_SAMPLES},
        "route": route,
    }


@app.get("/api/navigation/session/{session_id}")
def navigation_session_status(session_id: str) -> dict[str, Any]:
    with _SESSION_LOCK:
        session = _SESSIONS.get(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Navigation session not found")
        return _session_public_status(session)


@app.delete("/api/navigation/session/{session_id}")
def navigation_session_stop(session_id: str) -> dict[str, Any]:
    with _SESSION_LOCK:
        existed = _SESSIONS.pop(session_id, None) is not None
    return {"ok": True, "session_id": session_id, "deleted": existed}


@app.post("/api/navigation/session/{session_id}/location")
def navigation_session_location(session_id: str, req: SessionLocationRequest) -> dict[str, Any]:
    with _SESSION_LOCK:
        session = _SESSIONS.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Navigation session not found")

    # One lock per trip: routing and database calls below must not block other users.
    with session["lock"]:
        session["last_update_at"] = time.time()
        session["gps_history"].append(req.model_dump())
        rs = session["route_state"]
        route = rs["route"]
        route_length = float(route.get("summary", {}).get("distance_m") or 0.0)
        previous_progress = float(session.get("progress_m") or 0.0)
        projection = _project_to_route(rs["coords"], rs["cumulative"], req.lon, req.lat, previous_progress)
        projected_progress = float(projection["progress_m"])
        if projected_progress + 25.0 < previous_progress:
            progress = previous_progress
        else:
            progress = max(previous_progress, projected_progress)
        progress = min(route_length, progress)
        session["progress_m"] = progress

        off_threshold = max(OFF_ROUTE_BASE_M, float(req.accuracy_m) * 2.5)
        candidate_off = float(projection["offset_m"]) > off_threshold
        if candidate_off:
            session["off_route_streak"] = int(session.get("off_route_streak") or 0) + 1
        else:
            session["off_route_streak"] = 0

        rerouted = False
        old_route_summary = None
        reroute_trigger_offset_m = None
        if session["off_route_streak"] >= OFF_ROUTE_SAMPLES:
            reroute_trigger_offset_m = round(float(projection["offset_m"]), 1)
            old_route_summary = dict(route.get("summary") or {})
            reroute_req = RouteRequest(
                origin=Point(lat=req.lat, lon=req.lon),
                destination=Point(**session["destination"]),
                mode=session["mode"],
                language=session["language"],
                vehicle=session["vehicle"],
            )
            new_route, new_internal = _build_navigation_route(reroute_req)
            rs = _prepare_session_route(new_route, new_internal)
            session["route_state"] = rs
            session["reroute_count"] = int(session.get("reroute_count") or 0) + 1
            session["off_route_streak"] = 0
            session["progress_m"] = 0.0
            route = new_route
            route_length = float(route.get("summary", {}).get("distance_m") or 0.0)
            projection = _project_to_route(rs["coords"], rs["cumulative"], req.lon, req.lat, 0.0)
            progress = min(route_length, float(projection["progress_m"]))
            session["progress_m"] = progress
            rerouted = True
            # The returned snap is now relative to the new route; expose the
            # post-reroute off-route state rather than the stale pre-reroute flag.
            candidate_off = float(projection["offset_m"]) > off_threshold

        remaining_m = max(0.0, route_length - progress)
        duration_s = float(route.get("summary", {}).get("duration_s") or 0.0)
        eta_s = 0.0 if route_length <= 0 else duration_s * remaining_m / route_length
        speed_state = _speed_state(route.get("speed_profile") or [], progress, req.speed_kmh)
        next_maneuver = _next_maneuver_state(rs["maneuver_positions"], progress)
        next_lane = _next_lane_state(route.get("lane_guidance") or [], progress)
        events_ahead = _events_ahead(route.get("events") or [], progress)
        current_route_edge = _current_route_edge(rs, progress)
        network_match = _network_match_history(session)
        nearest_road = _nearest_road(req.lat, req.lon)
        arrived = remaining_m <= 25.0

        return {
            "session_id": session_id,
            "matched": float(projection["offset_m"]) <= max(100.0, off_threshold * 2.0),
            "gps": req.model_dump(),
            "snap": {
                "lat": round(float(projection["snapped_lat"]), 7),
                "lon": round(float(projection["snapped_lon"]), 7),
                "route_offset_m": round(float(projection["offset_m"]), 1),
                "current_route_edge": current_route_edge,
                "network_match": network_match,
                "nearest_road": nearest_road,
            },
            "progress": {
                "distance_travelled_m": round(progress, 1),
                "distance_remaining_m": round(remaining_m, 1),
                "eta_remaining_s": round(eta_s, 1),
                "percent": 0.0 if route_length <= 0 else round(100.0 * progress / route_length, 1),
                "arrived": arrived,
            },
            "speed": speed_state,
            "next_maneuver": next_maneuver,
            "lane_guidance": next_lane,
            "events_ahead": events_ahead,
            "off_route": {
                "candidate": candidate_off,
                "threshold_m": round(off_threshold, 1),
                "consecutive_samples": session["off_route_streak"],
                "required_samples": OFF_ROUTE_SAMPLES,
            },
            "rerouted": rerouted,
            "reroute_count": session["reroute_count"],
            "reroute": {
                "triggered": rerouted,
                "trigger_offset_m": reroute_trigger_offset_m,
                "post_reroute_offset_m": round(float(projection["offset_m"]), 1) if rerouted else None,
            },
            "old_route_summary": old_route_summary,
            "route": route if rerouted else None,
        }
