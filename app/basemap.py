"""Self-hosted basemap: vector tiles, map style and place search, all from own PostGIS."""
from __future__ import annotations

import os
import queue
import re
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from psycopg.rows import dict_row

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://nav:navpass@127.0.0.1:5432/hanoi_nav")
# Set in production, for example https://map.example.vn, so tile URLs are right behind a proxy.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
# Optional font glyphs. Browsers use their own fonts, Android draws labels only with these.
FONTS_DIR = Path(os.getenv("FONTS_DIR", str(BASE_DIR / "data" / "fonts")))
FONT = os.getenv("MAP_FONT", "Noto Sans Regular")

# Area covered by the Hanoi extract. The map is locked to it.
BBOX = (105.2787833, 20.593695, 106.096144, 21.39158)
MIN_ZOOM, MAX_ZOOM = 9, 15
ATTRIBUTION = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

router = APIRouter()
_pool: queue.LifoQueue[psycopg.Connection] = queue.LifoQueue(maxsize=8)


@contextmanager
def _db():
    try:
        conn = _pool.get_nowait()
    except queue.Empty:
        conn = None
    if conn is not None:
        try:
            conn.execute("SELECT 1")
        except psycopg.Error:
            conn.close()
            conn = None
    if conn is None:
        try:
            conn = psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, connect_timeout=5)
        except psycopg.Error as exc:
            raise HTTPException(503, "Database unavailable") from exc
    try:
        yield conn
    except psycopg.errors.UndefinedTable as exc:
        raise HTTPException(503, "Basemap not imported. Run scripts/RUN_BASEMAP.bat") from exc
    finally:
        try:
            _pool.put_nowait(conn)
        except queue.Full:
            conn.close()


_build: tuple[float, str] = (0.0, "")


def build_id() -> str:
    """Changes on every import, so stale cached tiles are never reused."""
    global _build
    if time.time() - _build[0] > 60:
        with _db() as conn:
            row = conn.execute("SELECT id FROM basemap.build").fetchone()
        _build = (time.time(), row["id"] if row else "0")
    return _build[1]


ROAD_CLASSES = {
    9: ["motorway", "trunk", "primary"],
    11: ["motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link"],
    12: ["motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link",
         "primary_link", "secondary_link"],
    13: ["motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link",
         "primary_link", "secondary_link", "tertiary_link", "unclassified", "residential"],
}

TILE_SQL = """
WITH b AS (SELECT ST_TileEnvelope(%(z)s,%(x)s,%(y)s) AS e,
                  ST_Transform(ST_TileEnvelope(%(z)s,%(x)s,%(y)s, margin => 0.03), 4326) AS e4326,
                  40075016.68 / (512 * 2 ^ %(z)s) AS px),
area AS (
  SELECT ST_AsMVT(t, 'area') AS d FROM (
    SELECT a.kind, a.name, ST_AsMVTGeom(ST_SimplifyPreserveTopology(a.geom, b.px / 2), b.e, 4096, 64) AS geom
    FROM basemap.area a, b WHERE a.geom && b.e AND ST_Area(a.geom) > b.px * b.px * 12
    ORDER BY ST_Area(a.geom) DESC) t WHERE geom IS NOT NULL),
line AS (
  SELECT ST_AsMVT(t, 'line') AS d FROM (
    SELECT l.kind, l.name, ST_AsMVTGeom(ST_Simplify(l.geom, b.px / 2), b.e, 4096, 64) AS geom
    FROM basemap.line l, b WHERE l.geom && b.e AND (%(z)s >= 12 OR l.kind IN ('river','rail'))) t
  WHERE geom IS NOT NULL),
road AS (
  SELECT ST_AsMVT(t, 'road') AS d FROM (
    SELECT r.highway AS class, r.name, r.oneway,
           (COALESCE(r.tags->>'bridge','no') <> 'no') AS bridge,
           ST_AsMVTGeom(ST_Simplify(ST_Transform(r.geom, 3857), b.px / 2), b.e, 4096, 64) AS geom
    FROM road_segment r, b WHERE r.geom && b.e4326
      AND (%(classes)s::text[] IS NULL OR r.highway = ANY(%(classes)s))) t WHERE geom IS NOT NULL),
building AS (
  SELECT ST_AsMVT(t, 'building') AS d FROM (
    SELECT h.height, h.min_height, h.estimated,
           ST_AsMVTGeom(ST_SimplifyPreserveTopology(h.geom, b.px / 4), b.e, 4096, 64) AS geom
    FROM basemap.building h, b WHERE %(z)s >= 14 AND h.geom && b.e) t WHERE geom IS NOT NULL),
label AS (
  SELECT ST_AsMVT(t, 'label') AS d FROM (
    SELECT p.kind, p.class, p.name, ST_AsMVTGeom(p.geom, b.e, 4096, 0) AS geom
    FROM basemap.poi p, b WHERE p.geom && b.e AND p.name IS NOT NULL
      AND ((p.kind = 'place' AND (%(z)s >= 13 OR p.class IN ('city','town','suburb','borough')))
        OR (p.kind = 'poi' AND %(z)s >= 15))) t WHERE geom IS NOT NULL),
bus AS (
  SELECT ST_AsMVT(t, 'bus_stop') AS d FROM (
    SELECT s.name, ST_AsMVTGeom(ST_Transform(s.geom, 3857), b.e, 4096, 0) AS geom
    FROM transit_stop s, b WHERE %(z)s >= 15 AND s.geom && b.e4326) t WHERE geom IS NOT NULL)
SELECT COALESCE(area.d,'') || COALESCE(line.d,'') || COALESCE(road.d,'') ||
       COALESCE(building.d,'') || COALESCE(label.d,'') || COALESCE(bus.d,'') AS tile
FROM area, line, road, building, label, bus
"""


@lru_cache(maxsize=1024)
def _tile(build: str, z: int, x: int, y: int) -> bytes:
    classes = ROAD_CLASSES[max(k for k in ROAD_CLASSES if k <= z)] if z < 14 else None
    with _db() as conn:
        row = conn.execute(TILE_SQL, {"z": z, "x": x, "y": y, "classes": classes}).fetchone()
    return bytes(row["tile"])


@router.get("/tiles/{z}/{x}/{y}.pbf", include_in_schema=False)
def tile(z: int, x: int, y: int) -> Response:
    if not (MIN_ZOOM <= z <= MAX_ZOOM and 0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(404, "Tile out of range")
    data = _tile(build_id(), z, x, y)
    # The style puts the build id in the URL, so a tile URL never changes content.
    headers = {"Cache-Control": "public, max-age=604800"}
    if not data:
        return Response(status_code=204, headers=headers)
    return Response(data, media_type="application/vnd.mapbox-vector-tile", headers=headers)


@router.get("/fonts/{stack}/{name}.pbf", include_in_schema=False)
def glyphs(stack: str, name: str):
    path = FONTS_DIR / FONT / f"{name}.pbf"
    if not re.fullmatch(r"\d+-\d+", name) or not path.is_file():
        raise HTTPException(404, "Font range not installed")
    return FileResponse(path, media_type="application/x-protobuf",
                        headers={"Cache-Control": "public, max-age=604800"})


def _by_zoom(*stops: float) -> list[Any]:
    return ["interpolate", ["exponential", 1.5], ["zoom"], *stops]


def _road(id_: str, classes: list[str], color: str, casing: str, width: list[Any],
          case_width: list[Any], minzoom: int) -> list[dict[str, Any]]:
    common = {"type": "line", "source": "hanoi", "source-layer": "road", "minzoom": minzoom,
              "filter": ["in", ["get", "class"], ["literal", classes]],
              "layout": {"line-cap": "round", "line-join": "round"}}
    return [
        {"id": f"{id_}-casing", **common, "paint": {"line-color": casing, "line-width": case_width}},
        {"id": id_, **common, "paint": {"line-color": color, "line-width": width}},
    ]


def build_style(base: str, labels: bool, glyph_url: str | None) -> dict[str, Any]:
    src = {"source": "hanoi"}
    roads = [
        _road("road-minor", ["residential", "unclassified", "living_street", "service", "road"],
              "#ffffff", "#d9dde3", _by_zoom(12, 0.4, 15, 3, 18, 13), _by_zoom(12, 0.8, 15, 4, 18, 15), 12),
        _road("road-tertiary", ["tertiary", "tertiary_link"],
              "#ffffff", "#c9ced6", _by_zoom(11, 0.6, 15, 5, 18, 18), _by_zoom(11, 1, 15, 6.5, 18, 21), 11),
        _road("road-secondary", ["secondary", "secondary_link", "primary_link", "trunk_link", "motorway_link"],
              "#fff3c4", "#e3c877", _by_zoom(10, 0.8, 15, 6, 18, 21), _by_zoom(10, 1.2, 15, 7.5, 18, 24), 10),
        _road("road-primary", ["primary", "trunk"],
              "#ffe08a", "#dfb24a", _by_zoom(9, 1, 15, 8, 18, 26), _by_zoom(9, 1.5, 15, 10, 18, 29), 9),
        _road("road-motorway", ["motorway"],
              "#ffb868", "#d98a35", _by_zoom(9, 1.4, 15, 9, 18, 28), _by_zoom(9, 2, 15, 11, 18, 31), 9),
    ]
    layers: list[dict[str, Any]] = [
        {"id": "background", "type": "background", "paint": {"background-color": "#f3f2ee"}},
        {"id": "area", "type": "fill", **src, "source-layer": "area", "filter": ["!=", ["get", "kind"], "water"],
         "paint": {"fill-color": ["match", ["get", "kind"], "park", "#cfe8c3", "wood", "#c3dfb6",
                                  "farm", "#e9efd8", "industrial", "#e8e5ec", "campus", "#f3ead6",
                                  "cemetery", "#d8e3d3", "airport", "#e4e6ee", "#efede8"]}},
        {"id": "waterway", "type": "line", **src, "source-layer": "line",
         "filter": ["in", ["get", "kind"], ["literal", ["river", "canal", "stream"]]],
         "paint": {"line-color": "#9fd0ee", "line-width": _by_zoom(9, 0.6, 15, 3)}},
        {"id": "water", "type": "fill", **src, "source-layer": "area", "filter": ["==", ["get", "kind"], "water"],
         "paint": {"fill-color": "#a9d6f0"}},
        {"id": "path", "type": "line", **src, "source-layer": "road", "minzoom": 14,
         "filter": ["in", ["get", "class"], ["literal", ["footway", "path", "pedestrian", "steps", "cycleway", "track"]]],
         "paint": {"line-color": "#c9b9a6", "line-width": 1.2, "line-dasharray": [2, 1.5]}},
        *[pair[0] for pair in roads], *[pair[1] for pair in roads],
        {"id": "rail", "type": "line", **src, "source-layer": "line", "minzoom": 11,
         "filter": ["in", ["get", "kind"], ["literal", ["rail", "subway", "light_rail"]]],
         "paint": {"line-color": ["match", ["get", "kind"], "rail", "#8b8f98", "#c0392b"],
                   "line-width": _by_zoom(11, 1, 16, 3)}},
        {"id": "building-flat", "type": "fill", **src, "source-layer": "building", "minzoom": 14,
         "layout": {"visibility": "none"}, "paint": {"fill-color": "#dcd8d0", "fill-outline-color": "#c4bfb5"}},
        {"id": "building-3d", "type": "fill-extrusion", **src, "source-layer": "building", "minzoom": 14,
         "paint": {
             "fill-extrusion-color": ["interpolate", ["linear"], ["get", "height"],
                                      0, "#e9e4da", 20, "#dcd6cb", 60, "#c3cbd8", 150, "#9fb2cc", 340, "#7f9cc4"],
             "fill-extrusion-height": ["interpolate", ["linear"], ["zoom"], 14, 0, 15, ["get", "height"]],
             "fill-extrusion-base": ["interpolate", ["linear"], ["zoom"], 14, 0, 15, ["get", "min_height"]],
             "fill-extrusion-opacity": 0.88, "fill-extrusion-vertical-gradient": True}},
        {"id": "bus-stop", "type": "circle", **src, "source-layer": "bus_stop", "minzoom": 15.5,
         "paint": {"circle-radius": 4, "circle-color": "#1d7fd6", "circle-stroke-color": "#fff", "circle-stroke-width": 1.5}},
    ]
    if labels:
        def text(size: Any, **extra: Any) -> dict[str, Any]:
            return {"text-field": ["get", "name"], "text-font": [FONT], "text-size": size, **extra}

        def halo(color: str) -> dict[str, Any]:
            return {"text-color": color, "text-halo-color": "#ffffff", "text-halo-width": 1.4}

        layers += [
            {"id": "road-label", "type": "symbol", **src, "source-layer": "road", "minzoom": 13,
             "filter": ["has", "name"],
             "layout": text(_by_zoom(13, 10, 18, 15), **{"symbol-placement": "line", "symbol-spacing": 320}),
             "paint": halo("#4b5563")},
            {"id": "poi-label", "type": "symbol", **src, "source-layer": "label", "minzoom": 16,
             "filter": ["==", ["get", "kind"], "poi"],
             "layout": text(11, **{"text-max-width": 8}), "paint": halo("#7c4a1e")},
            {"id": "place-label", "type": "symbol", **src, "source-layer": "label", "maxzoom": 16,
             "filter": ["==", ["get", "kind"], "place"],
             "layout": text(["match", ["get", "class"], "city", 20, ["town", "suburb", "borough"], 15, 12],
                            **{"symbol-sort-key": ["match", ["get", "class"], "city", 0,
                                                   ["town", "suburb", "borough"], 1, 2]}),
             "paint": halo("#1f2937")},
        ]
    style: dict[str, Any] = {
        "version": 8, "name": "Hanoi", "center": [105.8522, 21.0287], "zoom": 15.6, "pitch": 55, "bearing": -15,
        "sources": {"hanoi": {"type": "vector", "tiles": [f"{base}/tiles/{{z}}/{{x}}/{{y}}.pbf?v={build_id()}"],
                              "minzoom": MIN_ZOOM, "maxzoom": MAX_ZOOM, "bounds": list(BBOX),
                              "attribution": ATTRIBUTION}},
        "layers": layers,
    }
    if glyph_url:
        style["glyphs"] = glyph_url
    return style


@router.get("/style.json")
def style(request: Request, platform: str = "web") -> dict[str, Any]:
    base = PUBLIC_URL or str(request.base_url).rstrip("/")
    has_fonts = (FONTS_DIR / FONT / "0-255.pbf").is_file()
    # MapLibre GL JS can draw with local fonts; MapLibre Native cannot, so without
    # glyphs Android gets the map without text instead of a broken style.
    return build_style(base, labels=has_fonts or platform == "web",
                       glyph_url=f"{base}/fonts/{{fontstack}}/{{range}}.pbf" if has_fonts else None)


@router.get("/api/search")
def search(q: str = Query(min_length=2, max_length=100), lat: float | None = None,
           lon: float | None = None, limit: int = Query(default=8, ge=1, le=20)) -> dict[str, Any]:
    """Find a place, street, address or bus stop. Accents are optional."""
    lat, lon = (21.0287, 105.8522) if lat is None or lon is None else (lat, lon)
    with _db() as conn:
        rows = conn.execute(
            """
            WITH q AS (SELECT basemap.street_norm(%(q)s) AS t, ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326) AS p),
            hit AS (
              SELECT s.*, ST_DistanceSphere(s.geom, q.p) AS dist,
                word_similarity(q.t, s.norm)
                  + CASE WHEN s.norm = q.t THEN 0.6 WHEN s.norm LIKE q.t || '%%' THEN 0.3
                         WHEN s.norm LIKE '%%' || q.t || '%%' THEN 0.2 ELSE 0 END
                  + s.weight - LEAST(ST_DistanceSphere(s.geom, q.p) / 60000, 0.4) AS score
              FROM basemap.search_place s, q
              WHERE q.t <> '' AND (q.t <%% s.norm OR s.norm LIKE '%%' || q.t || '%%'))
            SELECT kind, class, name, detail, info, round(dist)::int AS distance_m,
                   ST_Y(geom) AS lat, ST_X(geom) AS lon
            FROM (SELECT DISTINCT ON (name, kind, ST_SnapToGrid(geom, 0.003)) * FROM hit
                  ORDER BY name, kind, ST_SnapToGrid(geom, 0.003), score DESC) d
            ORDER BY score DESC, dist LIMIT %(limit)s
            """,
            {"q": q, "lat": lat, "lon": lon, "limit": limit},
        ).fetchall()
    return {"results": rows}


@router.get("/api/category")
def category(types: str = Query(max_length=200), lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180),
             limit: int = Query(default=30, ge=1, le=60)) -> dict[str, Any]:
    """Closest places of some OSM types, for example types=cafe or types=atm,bank."""
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT kind, class, name, detail, info, round(ST_DistanceSphere(geom, p))::int AS distance_m,
                   ST_Y(geom) AS lat, ST_X(geom) AS lon
            FROM basemap.search_place, ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326) p
            WHERE kind = 'poi' AND class = ANY(%(types)s) ORDER BY ST_DistanceSphere(geom, p) LIMIT %(limit)s
            """, {"lat": lat, "lon": lon, "types": types.split(","), "limit": limit}).fetchall()
    return {"results": rows}


@router.get("/api/cameras.geojson")
def cameras() -> dict[str, Any]:
    """Camera points for the map. "sure" is false where only one source, or a plan, names the junction."""
    with _db() as conn:
        if conn.execute("SELECT to_regclass('nav_hazard') AS t").fetchone()["t"] is None:
            return {"type": "FeatureCollection", "features": []}
        rows = conn.execute("SELECT kind, value, note, ST_X(geom) AS lon, ST_Y(geom) AS lat FROM nav_hazard WHERE kind IN (6, 7)").fetchall()
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
         "properties": {"note": r["note"], "speed": r["kind"] == 7, "sure": r["kind"] == 7 or r["value"] >= 2}} for r in rows]}


@router.get("/api/reverse")
def reverse(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)) -> dict[str, Any]:
    """Name the closest known place or street within 150 m of a tapped point."""
    with _db() as conn:
        row = conn.execute(
            """
            SELECT kind, class, name, detail, round(d)::int AS distance_m FROM (
              SELECT s.*, ST_DistanceSphere(s.geom, ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326)) AS d
              FROM basemap.search_place s WHERE kind <> 'street'
              ORDER BY s.geom <-> ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326) LIMIT 1) t
            WHERE d < 40
            UNION ALL
            SELECT 'street', highway, name, NULL, round(d)::int FROM (
              SELECT r.*, ST_Distance(r.geom::geography, ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326)::geography) AS d
              FROM road_segment r WHERE name IS NOT NULL
              ORDER BY r.geom <-> ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326) LIMIT 1) t
            WHERE d < 150
            LIMIT 1
            """,
            {"lat": lat, "lon": lon},
        ).fetchone()
    return {"result": row}
