"""Self-hosted basemap: vector tiles, map style and place search, all from own PostGIS."""
from __future__ import annotations

import os
import queue
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from psycopg.rows import dict_row

from app import low_emission
from app.poi_groups import GROUPS, PLAIN
from app.region import BBOX, CENTER, DATABASE_URL, ID, PACK

BASE_DIR = Path(__file__).resolve().parent.parent
# Set in production, for example https://map.example.vn, so tile URLs are right behind a proxy.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
# Optional font glyphs. Browsers use their own fonts, Android draws labels only with these.
FONTS_DIR = Path(os.getenv("FONTS_DIR", str(BASE_DIR / "data" / "fonts")))
FONT = os.getenv("MAP_FONT", "Noto Sans Regular")

# Zoom 14 holds all the close-up detail; the apps enlarge it for closer views.
MIN_ZOOM, MAX_ZOOM = 5, 14
DEM_ZOOM = (5, 10)  # ground height tiles for the mountain shading
DEM_FILE = PACK / "dem.mbtiles"
DEM_ATTRIBUTION = "Độ cao: GEDTM30, OpenGeoHub (CC BY 4.0)"
ATTRIBUTION = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, Overture Maps Foundation'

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
            conn = psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, connect_timeout=5, options="-c jit=off")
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
    5: ["motorway", "trunk"],
    7: ["motorway", "trunk", "primary"],
    9: ["motorway", "trunk", "primary"],
    11: ["motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link"],
    12: ["motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link",
         "primary_link", "secondary_link"],
    13: ["motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link",
         "primary_link", "secondary_link", "tertiary_link", "unclassified", "residential"],
}

_GROUP_OF = "CASE " + " ".join(
    f"WHEN p.class IN ({','.join(repr(t) for t in g['types'])}) THEN '{n}'" for n, g in GROUPS.items() if g["types"]) \
    + f" WHEN p.class IN ({','.join(map(repr, PLAIN))}) THEN p.class ELSE 'other' END"
_RANK_OF = "CASE " + " ".join(
    f"WHEN p.class IN ({','.join(repr(t) for t in g['types'])}) THEN {g['rank']}" for g in GROUPS.values() if g["types"]) \
    + " WHEN p.class = 'lake' THEN 1 ELSE 4 END"

TILE_SQL = """
WITH b AS (SELECT ST_TileEnvelope(%(z)s,%(x)s,%(y)s) AS e,
                  ST_Transform(ST_TileEnvelope(%(z)s,%(x)s,%(y)s, margin => 0.03), 4326) AS e4326,
                  40075016.68 / (512 * 2 ^ %(z)s) AS px),
area AS (
  SELECT ST_AsMVT(t, 'area') AS d FROM (
    SELECT a.kind, a.name, ST_AsMVTGeom(ST_SimplifyPreserveTopology(CASE WHEN ST_NPoints(a.geom) > 3000 THEN ST_ClipByBox2D(a.geom, ST_Expand(b.e, b.px * 40)) ELSE a.geom END, b.px / 2), b.e, 4096, 64) AS geom
    FROM basemap.area a, b WHERE a.geom && b.e AND ST_Area(a.geom) > b.px * b.px * 12
    ORDER BY ST_Area(a.geom) DESC) t WHERE geom IS NOT NULL),
line AS (
  SELECT ST_AsMVT(t, 'line') AS d FROM (
    SELECT l.kind, l.name, ST_AsMVTGeom(ST_Simplify(l.geom, b.px / 2), b.e, 4096, 64) AS geom
    FROM basemap.line l, b WHERE l.geom && b.e AND (%(z)s >= 14 OR (%(z)s >= 12 AND l.kind NOT IN ('wall','fence','hedge')) OR l.kind IN ('river','rail','subway','light_rail'))) t
  WHERE geom IS NOT NULL),
road AS (
  SELECT string_agg(d, ''::bytea) AS d FROM (
  SELECT ST_AsMVT(t, 'road') AS d FROM (
    SELECT r.highway AS class, r.name, ROAD_REF AS ref, r.oneway,
           (COALESCE(r.tags->>'bridge','no') <> 'no') AS bridge,
           CASE WHEN r.tags->>'maxspeed' ~ '^[0-9]{1,3}$' THEN (r.tags->>'maxspeed')::int END AS "limit",
           CASE WHEN r.tags->>'lanes' ~ '^[0-9]{1,2}$' THEN (r.tags->>'lanes')::int END AS lanes,
           ST_AsMVTGeom(ST_Simplify(ST_Transform(r.geom, 3857), b.px / 2), b.e, 4096, 64) AS geom
    FROM road_segment r, b WHERE %(z)s >= 11 AND r.geom && b.e4326
      AND (%(classes)s::text[] IS NULL OR r.highway = ANY(%(classes)s))) t WHERE geom IS NOT NULL
  UNION ALL  -- far out: one long line per road number instead of thousands of pieces
  SELECT ST_AsMVT(t, 'road') FROM (
    SELECT class, ref, ST_AsMVTGeom(ST_Simplify(g, b.px / 2), b.e, 4096, 64) AS geom FROM b, (
      SELECT r.highway AS class, ROAD_REF AS ref, ST_LineMerge(ST_Collect(ST_Transform(r.geom, 3857))) AS g FROM road_segment r, b
      WHERE %(z)s < 11 AND r.geom && b.e4326 AND r.highway = ANY(%(classes)s) GROUP BY 1, 2) p) t WHERE geom IS NOT NULL) x),
building AS (
  SELECT ST_AsMVT(t, 'building') AS d FROM (
    SELECT h.kind, h.height, h.min_height, h.estimated,
           ST_AsMVTGeom(ST_SimplifyPreserveTopology(h.geom, b.px / 4), b.e, 4096, 64) AS geom
    FROM basemap.building h, b WHERE %(z)s >= 14 AND h.geom && b.e) t WHERE geom IS NOT NULL),
label AS (
  SELECT ST_AsMVT(t, 'label') AS d FROM (
    SELECT p.kind, p.class, p.name, CASE WHEN p.kind = 'poi' THEN GROUP_OF END AS "group", CASE WHEN p.kind = 'poi' THEN RANK_OF END AS rank,
           ST_AsMVTGeom(p.geom, b.e, 4096, 0) AS geom
    FROM basemap.poi p, b WHERE p.geom && b.e AND p.name IS NOT NULL
      AND ((p.kind = 'place' AND (%(z)s >= 13 OR p.class = 'city' OR (%(z)s >= 9 AND p.class IN ('town','suburb','borough'))))
        OR (p.kind = 'poi' AND (%(z)s >= 14)))) t WHERE geom IS NOT NULL),
bus AS (
  SELECT ST_AsMVT(t, 'bus_stop') AS d FROM (
    SELECT s.name, ST_AsMVTGeom(ST_Transform(s.geom, 3857), b.e, 4096, 0) AS geom
    FROM transit_stop s, b WHERE %(z)s >= 14 AND s.geom && b.e4326) t WHERE geom IS NOT NULL),
house AS (
  SELECT ST_AsMVT(t, 'house') AS d FROM (
    SELECT p.housenumber AS n, ST_AsMVTGeom(p.geom, b.e, 4096, 0) AS geom
    FROM basemap.poi p, b WHERE %(z)s >= 14 AND p.geom && b.e AND p.housenumber IS NOT NULL AND length(p.housenumber) < 12) t WHERE geom IS NOT NULL),
tree AS (
  SELECT ST_AsMVT(t, 'tree') AS d FROM (
    SELECT x.height, ST_AsMVTGeom(x.geom, b.e, 4096, 16) AS geom
    FROM basemap.tree x, b WHERE %(z)s >= 14 AND x.geom && b.e) t WHERE geom IS NOT NULL),
detail AS (
  SELECT ST_AsMVT(t, 'detail') AS d FROM (
    SELECT 'crossing' AS kind, NULL AS name, c.class, c.bearing, ST_AsMVTGeom(c.geom, b.e, 4096, 0) AS geom
    FROM basemap.crossing c, b WHERE %(z)s >= 14 AND c.geom && b.e
    UNION ALL
    SELECT 'parking', x.name, NULL, NULL, ST_AsMVTGeom(x.geom, b.e, 4096, 0)
    FROM basemap.detail x, b WHERE x.kind = 'parking' AND %(z)s >= 12 AND x.geom && b.e) t WHERE geom IS NOT NULL),
transit AS (
  SELECT ST_AsMVT(t, 'transit') AS d FROM (
    SELECT x.kind, x.refs, x.colour, ST_AsMVTGeom(ST_Simplify(x.geom, b.px / 2), b.e, 4096, 64) AS geom
    FROM basemap.transit_line x, b WHERE x.geom && b.e AND (x.kind = 'metro' OR %(z)s >= 11)) t WHERE geom IS NOT NULL)
SELECT COALESCE(area.d,'') || COALESCE(line.d,'') || COALESCE(road.d,'') ||
       COALESCE(building.d,'') || COALESCE(label.d,'') || COALESCE(bus.d,'') ||
       COALESCE(house.d,'') || COALESCE(tree.d,'') || COALESCE(detail.d,'') || COALESCE(transit.d,'') AS tile
FROM area, line, road, building, label, bus, house, tree, detail, transit
""".replace("ROAD_REF", "CASE WHEN r.highway IN ('motorway','trunk','primary','secondary') THEN split_part(r.tags->>'ref', ';', 1) END").replace("GROUP_OF", _GROUP_OF).replace("RANK_OF", _RANK_OF)
TILE_LAYERS = ("area", "line", "road", "building", "label", "bus_stop", "house", "tree", "detail", "transit")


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


@router.get("/dem/{z}/{x}/{y}.png", include_in_schema=False)
def dem(z: int, x: int, y: int) -> Response:
    if not DEM_FILE.is_file():
        return Response(status_code=204)
    with closing(sqlite3.connect(DEM_FILE)) as db:
        row = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?", (z, x, 2**z - 1 - y)).fetchone()
    return Response(row[0], media_type="image/png", headers={"Cache-Control": "public, max-age=604800"}) if row else Response(status_code=204)


@router.get("/fonts/{stack}/{name}.pbf", include_in_schema=False)
def glyphs(stack: str, name: str):
    path = FONTS_DIR / FONT / f"{name}.pbf"
    if not re.fullmatch(r"\d+-\d+", name) or not path.is_file():
        raise HTTPException(404, "Font range not installed")
    return FileResponse(path, media_type="application/x-protobuf",
                        headers={"Cache-Control": "public, max-age=604800"})


def _by_zoom(*stops: float) -> list[Any]:
    return ["interpolate", ["exponential", 1.5], ["zoom"], *stops]


THEMES: dict[str, dict[str, Any]] = {
    "light": {
        "shadow": "#6b6f66", "land": "#f7f4e9", "water": "#a3d1f3", "river": "#9accf0", "water_text": "#3b7ea8",
        "area": {"park": "#cfe9a6", "wood": "#c4e19e", "scrub": "#dcecbf", "wetland": "#cfe4dc", "farm": "#e9efd8", "sand": "#f3e8c4",
                 "industrial": "#e8e5ec", "commercial": "#f4e6e1", "campus": "#f3ead6", "military": "#e8e2dc", "construction": "#ece4d3",
                 "cemetery": "#d8e3d3", "airport": "#e4e6ee", "worship": "#efe3cc", "parking": "#dcdcda", "plaza": "#efece1", "residential": "#f5f1e4"},
        "sport": {"pitch": "#a9d8a0", "stadium": "#c5e3bd", "playground": "#d9ecc4", "pool": "#8fd3ee"},
        "asphalt": "#c6c6c5", "near_road": ("#b7b7b6", "#a5a5a3"), "near_minor": ("#cfcfcd", "#bcbcb9"),
        "path": "#cdbfa8", "minor": ("#ffffff", "#d8d6cb"), "tertiary": ("#ffffff", "#cbc8bb"),
        "secondary": ("#fde3ae", "#e0b56b"), "primary": ("#f9cd86", "#d99d45"), "motorway": ("#f5b562", "#cf8630"),
        "divider": "#ffffff", "rail": "#8b8f98", "metro": "#c0392b", "wall": "#b9b2a6", "fence": "#c9c4ba", "hedge": "#9cc48f",
        "building_low": "#e9e5d8", "building": ["#eeeadd", "#e6e1d2", "#e3dfd4", "#d9d9d6", "#cdd2d8"],
        "building_kind": {"health": "#f3d6cf", "school": "#f2e4bf", "worship": "#ecd3a6", "public": "#dfe0e0", "commercial": "#dfe3ee",
                          "industrial": "#dedcd9", "apartments": "#fbf3dc"},
        "outline": "#cdc8b8", "tree": "#93bf6a",
        "road_text": "#3d3d3b", "place_text": "#1f2937", "poi_text": "#5a4632", "house_text": "#77736a", "halo": "#ffffff"},
    "dark": {
        "shadow": "#05070a", "land": "#1b212b", "water": "#143a56", "river": "#1a4767", "water_text": "#7fb4d6",
        "area": {"park": "#1f3a2c", "wood": "#1c3528", "scrub": "#213629", "wetland": "#1d3738", "farm": "#232d2a", "sand": "#38342a",
                 "industrial": "#252936", "commercial": "#2c2830", "campus": "#2d2b28", "military": "#292729", "construction": "#2f2b26",
                 "cemetery": "#22302a", "airport": "#262d3d", "worship": "#322c25", "parking": "#26304a", "plaza": "#262c36", "residential": "#1f2530"},
        "sport": {"pitch": "#28503a", "stadium": "#234434", "playground": "#2a4534", "pool": "#1f5a7a"},
        "asphalt": "#39424f", "near_road": ("#4a5464", "#171c24"), "near_minor": ("#39424f", "#171c24"), "path": "#4d5563", "minor": ("#39424f", "#171c24"), "tertiary": ("#434d5c", "#171c24"),
        "secondary": ("#5b5640", "#171c24"), "primary": ("#7a6636", "#171c24"), "motorway": ("#8f5f2d", "#171c24"),
        "divider": "#8d97a5", "rail": "#6b7482", "metro": "#e0685a", "wall": "#4a4f59", "fence": "#3d434d", "hedge": "#35573f",
        "building_low": "#2c3442", "building": ["#2c3442", "#323b4a", "#3b4a62", "#46608a", "#5478b0"],
        "building_kind": {"health": "#4d3438", "school": "#453d2c", "worship": "#4b3b29", "public": "#36415a", "commercial": "#35405c",
                          "industrial": "#363644", "apartments": "#3d3932"},
        "outline": "#3a4352", "tree": "#2f6b41",
        "road_text": "#c3cbd7", "place_text": "#f1f4f8", "poi_text": "#d8c9b4", "house_text": "#8e98a6", "halo": "#141921"},
}

# What the "Lớp bản đồ" panel can switch. The apps add their own camera and warning layers to these names.
LAYER_GROUPS = [
    {"id": "cameras", "icon": "📷", "name": "Camera phạt nguội", "on": True, "layers": []},
    {"id": "signs", "icon": "🚦", "name": "Đèn, biển báo, gờ", "on": True, "layers": []},
    {"id": "zones", "icon": "♻️", "name": "Vùng phát thải thấp", "on": True, "layers": ["zone-fill", "zone-line", "zone-later", "zone-label"]},
    {"id": "limits", "icon": "⏱️", "name": "Giới hạn tốc độ", "on": False, "layers": ["limit-line", "limit-label"]},
    {"id": "transit", "icon": "🚌", "name": "Xe buýt, metro", "on": False, "layers": ["bus-line", "metro-casing", "metro-line", "bus-label", "bus-stop"]},
    {"id": "parking", "icon": "🅿️", "name": "Bãi đỗ xe", "on": False, "layers": ["parking"]},
    {"id": "places", "icon": "📍", "name": "Địa điểm", "on": True, "layers": ["poi-1", "poi-2", "poi-3", "poi-4", "building-label"]},
    {"id": "houses", "icon": "🔢", "name": "Số nhà", "on": True, "layers": ["house-number"]},
    {"id": "terrain", "icon": "⛰️", "name": "Địa hình núi", "on": True, "layers": ["hillshade"]},
    {"id": "buildings", "icon": "🏢", "name": "Nhà 3D", "on": True, "layers": ["building-3d"]},
    {"id": "trees", "icon": "🌳", "name": "Cây xanh", "on": True, "layers": ["tree"]},
]


def _match(field: str, colors: dict[str, str], other: str) -> list[Any]:
    return ["match", ["get", field], *[v for pair in colors.items() for v in pair], other]


# Close up a road is as wide as its lanes, on the ground 3.2 m each; the map counts 11.5 px for that at zoom 18.
LANES = ["min", 8, ["coalesce", ["get", "lanes"], ["match", ["get", "class"], ["residential", "unclassified", "road"], 1.6,
                                                   ["service", "living_street"], 1.1, 2]]]
NEAR = 15.6  # from here roads are grey with lane marks, further out they are coloured by importance


def _road_width(*far: float, edge: float = 0) -> list[Any]:
    def near(lane: float) -> list[Any]:
        return ["+", ["*", LANES, lane], edge * 2]
    return ["interpolate", ["exponential", 1.8], ["zoom"], *far, 18, near(11.5), 19, near(23)]


def _road(id_: str, classes: list[str], far: tuple[str, str], near: tuple[str, str], width: list[Any],
          case_width: list[Any], minzoom: int) -> list[dict[str, Any]]:
    def color(i: int) -> list[Any]:
        return ["interpolate", ["linear"], ["zoom"], NEAR - 0.8, far[i], NEAR, near[i]]
    common = {"type": "line", "source": "hanoi", "source-layer": "road", "minzoom": minzoom,
              "filter": ["in", ["get", "class"], ["literal", classes]],
              "layout": {"line-cap": "round", "line-join": "round"}}
    return [
        {"id": f"{id_}-casing", **common, "paint": {"line-color": color(1), "line-width": case_width}},
        {"id": id_, **common, "paint": {"line-color": color(0), "line-width": width}},
    ]


BIG_ROADS = ["motorway", "trunk", "primary", "secondary", "tertiary"]


def build_style(base: str, labels: bool, glyph_url: str | None, theme: str = "light", sprite: str | None = None) -> dict[str, Any]:
    src = {"source": "hanoi"}
    c = THEMES[theme]
    roads = [
        _road("road-minor", ["residential", "unclassified", "living_street", "service", "road"],
              c["minor"], c["near_minor"], _road_width(12, 0.4, 15, 3), _road_width(12, 0.8, 15, 4, edge=1), 12),
        _road("road-tertiary", ["tertiary", "tertiary_link"],
              c["tertiary"], c["near_road"], _road_width(11, 0.6, 15, 5), _road_width(11, 1, 15, 6.5, edge=1), 11),
        _road("road-secondary", ["secondary", "secondary_link", "primary_link", "trunk_link", "motorway_link"],
              c["secondary"], c["near_road"], _road_width(10, 0.8, 15, 6), _road_width(10, 1.2, 15, 7.5, edge=1), 10),
        _road("road-primary", ["primary", "trunk"],
              c["primary"], c["near_road"], _road_width(5, 0.5, 9, 1.2, 15, 7), _road_width(5, 0.9, 9, 1.8, 15, 8.5, edge=1), 5),
        _road("road-motorway", ["motorway"],
              c["motorway"], c["near_road"], _road_width(5, 1, 9, 1.8, 15, 8), _road_width(5, 1.6, 9, 2.6, 15, 9.5, edge=1), 5),
    ]
    b = c["building"]
    limit_color = ["step", ["get", "limit"], "#7b3fc4", 31, "#d92d20", 41, "#ee7d1a", 51, "#e0b400", 61, "#3fa34d", 81, "#1b7fd6"]
    hidden = {x for g in LAYER_GROUPS if not g["on"] for x in g["layers"]}
    layers: list[dict[str, Any]] = [
        {"id": "background", "type": "background", "paint": {"background-color": c["land"]}},
        {"id": "area", "type": "fill", **src, "source-layer": "area",
         "filter": ["!", ["in", ["get", "kind"], ["literal", ["water", "bridge", "asphalt", *c["sport"]]]]],
         "paint": {"fill-color": _match("kind", c["area"], c["area"]["residential"])}},
        {"id": "sport", "type": "fill", **src, "source-layer": "area", "minzoom": 13,
         "filter": ["in", ["get", "kind"], ["literal", list(c["sport"])]],
         "paint": {"fill-color": _match("kind", c["sport"], c["land"]), "fill-outline-color": c["outline"]}},
        {"id": "hillshade", "type": "hillshade", "source": "dem", "maxzoom": 15,
         "paint": {"hillshade-exaggeration": ["interpolate", ["linear"], ["zoom"], 5, 0.45, 11, 0.35, 15, 0.12],
                   "hillshade-shadow-color": c["shadow"], "hillshade-highlight-color": c["land"], "hillshade-accent-color": c["shadow"]}},
        {"id": "waterway", "type": "line", **src, "source-layer": "line",
         "filter": ["in", ["get", "kind"], ["literal", ["river", "canal", "stream"]]],
         "paint": {"line-color": c["river"], "line-width": _by_zoom(9, 0.6, 15, 3)}},
        {"id": "water", "type": "fill", **src, "source-layer": "area", "filter": ["==", ["get", "kind"], "water"],
         "paint": {"fill-color": c["water"]}},
        {"id": "asphalt", "type": "fill", **src, "source-layer": "area", "minzoom": 14,
         "filter": ["in", ["get", "kind"], ["literal", ["bridge", "asphalt"]]],
         "paint": {"fill-color": _match("kind", {"bridge": c["area"]["plaza"]}, c["asphalt"]), "fill-outline-color": c["outline"]}},
        {"id": "wall", "type": "line", **src, "source-layer": "line", "minzoom": 16,
         "filter": ["in", ["get", "kind"], ["literal", ["wall", "fence", "hedge"]]],
         "paint": {"line-color": _match("kind", {"wall": c["wall"], "hedge": c["hedge"]}, c["fence"]), "line-width": _by_zoom(16, 0.8, 19, 2.5)}},
        {"id": "path", "type": "line", **src, "source-layer": "road", "minzoom": 14,
         "filter": ["in", ["get", "class"], ["literal", ["footway", "path", "pedestrian", "steps", "cycleway", "track"]]],
         "paint": {"line-color": c["path"], "line-width": 1.2, "line-dasharray": [2, 1.5]}},
        *[pair[0] for pair in roads], *[pair[1] for pair in roads],
        *[{"id": f"road-divider-{k}", "type": "line", **src, "source-layer": "road", "minzoom": 16.3,
           "filter": ["all", ["in", ["get", "class"], ["literal", [*BIG_ROADS, "residential", "unclassified"]]], [">", LANES, k],
                      ["any", ["has", "lanes"], ["!", ["in", ["get", "class"], ["literal", ["residential", "unclassified"]]]]]],
           "paint": {"line-color": c["divider"], "line-width": _by_zoom(16.3, 0.7, 19, 2.2), "line-dasharray": [6, 7],
                     "line-offset": ["interpolate", ["exponential", 1.8], ["zoom"], 16.3, ["*", ["-", k, ["/", LANES, 2]], 3.8],
                                     18, ["*", ["-", k, ["/", LANES, 2]], 11.5], 19, ["*", ["-", k, ["/", LANES, 2]], 23]]}} for k in range(1, 6)],
        {"id": "limit-line", "type": "line", **src, "source-layer": "road", "minzoom": 11, "filter": ["has", "limit"],
         "layout": {"line-cap": "round", "line-join": "round"},
         "paint": {"line-color": limit_color, "line-width": _by_zoom(11, 1.2, 15, 4.5, 18, 12), "line-opacity": 0.85}},
        {"id": "bus-line", "type": "line", **src, "source-layer": "transit", "minzoom": 11, "filter": ["==", ["get", "kind"], "bus"],
         "layout": {"line-cap": "round", "line-join": "round"},
         "paint": {"line-color": "#2f8fe0", "line-width": _by_zoom(11, 0.8, 15, 1.8, 18, 4), "line-opacity": 0.95}},
        {"id": "rail", "type": "line", **src, "source-layer": "line", "minzoom": 11,
         "filter": ["in", ["get", "kind"], ["literal", ["rail", "subway", "light_rail"]]],
         "paint": {"line-color": _match("kind", {"rail": c["rail"]}, c["metro"]), "line-width": _by_zoom(11, 1, 16, 3)}},
        {"id": "metro-casing", "type": "line", **src, "source-layer": "transit", "filter": ["==", ["get", "kind"], "metro"],
         "paint": {"line-color": c["halo"], "line-width": _by_zoom(9, 3, 15, 8)}},
        {"id": "metro-line", "type": "line", **src, "source-layer": "transit", "filter": ["==", ["get", "kind"], "metro"],
         "paint": {"line-color": ["to-color", ["get", "colour"], c["metro"]], "line-width": _by_zoom(9, 1.8, 15, 5)}},
        {"id": "building-flat", "type": "fill", **src, "source-layer": "building", "minzoom": 14,
         "layout": {"visibility": "none"},
         "paint": {"fill-color": _match("kind", c["building_kind"], c["building_low"]), "fill-outline-color": c["outline"]}},
        {"id": "zone-fill", "type": "fill", "source": "low-emission", "minzoom": 10, "filter": ["==", ["get", "id"], "3"],
         "paint": {"fill-color": "#12a150", "fill-opacity": 0.1}},
        {"id": "zone-line", "type": "line", "source": "low-emission", "minzoom": 10, "filter": ["!=", ["get", "id"], "ring1"],
         "layout": {"line-join": "round"}, "paint": {"line-color": "#0c8a43", "line-width": _by_zoom(10, 1, 16, 4), "line-opacity": 0.75}},
        {"id": "zone-later", "type": "line", "source": "low-emission", "minzoom": 10, "filter": ["==", ["get", "id"], "ring1"],
         "paint": {"line-color": "#0c8a43", "line-width": _by_zoom(10, 1, 16, 3), "line-opacity": 0.6, "line-dasharray": [3, 3]}},
        {"id": "building-3d", "type": "fill-extrusion", **src, "source-layer": "building", "minzoom": 14,
         "paint": {
             "fill-extrusion-color": ["case", ["all", ["has", "kind"], ["<", ["get", "height"], 60]],
                                      _match("kind", c["building_kind"], b[0]),
                                      ["interpolate", ["linear"], ["get", "height"], 0, b[0], 20, b[1], 60, b[2], 150, b[3], 340, b[4]]],
             "fill-extrusion-height": ["interpolate", ["linear"], ["zoom"], 14, 0, 15, ["get", "height"]],
             "fill-extrusion-base": ["interpolate", ["linear"], ["zoom"], 14, 0, 15, ["get", "min_height"]],
             "fill-extrusion-opacity": 0.95, "fill-extrusion-vertical-gradient": True}},
        {"id": "tree", "type": "fill-extrusion", **src, "source-layer": "tree", "minzoom": 15.5,
         "paint": {"fill-extrusion-color": c["tree"], "fill-extrusion-height": ["get", "height"], "fill-extrusion-base": 2,
                   "fill-extrusion-opacity": 0.8}},
        {"id": "bus-stop", "type": "circle", **src, "source-layer": "bus_stop", "minzoom": 15,
         "paint": {"circle-radius": 4, "circle-color": "#1d7fd6", "circle-stroke-color": "#fff", "circle-stroke-width": 1.5}},
    ]
    if sprite:
        flat = {"icon-rotation-alignment": "map", "icon-pitch-alignment": "map", "icon-allow-overlap": True}
        at = next(i for i, x in enumerate(layers) if x["id"] == "limit-line")
        layers[at:at] = [
            {"id": "crossing", "type": "symbol", **src, "source-layer": "detail", "minzoom": 16.5, "filter": ["==", ["get", "kind"], "crossing"],
             "layout": {**flat, "icon-image": "zebra", "icon-rotate": ["get", "bearing"], "icon-ignore-placement": True,
                        "icon-size": _by_zoom(16.5, 0.4, 19, 1.9)}},
            {"id": "oneway", "type": "symbol", **src, "source-layer": "road", "minzoom": 15.5,
             "filter": ["all", ["==", ["get", "oneway"], True], ["!", ["in", ["get", "class"], ["literal", ["footway", "path", "steps", "cycleway"]]]]],
             "layout": {**flat, "icon-image": "oneway", "symbol-placement": "line", "symbol-spacing": 130, "icon-ignore-placement": True,
                        "icon-size": _by_zoom(15.5, 0.5, 19, 1.1)}},
        ]
    if labels:
        def text(size: Any, field: str = "name", **extra: Any) -> dict[str, Any]:
            return {"text-field": ["get", field], "text-font": [FONT], "text-size": size, **extra}

        def halo(color: str) -> dict[str, Any]:
            return {"text-color": color, "text-halo-color": c["halo"], "text-halo-width": 1.4}

        tone = {n: g["color"] if theme == "light" else g["dark"] for n, g in GROUPS.items()}
        poi_color = _match("group", tone, c["poi_text"])

        def poi(rank: int, minzoom: float) -> dict[str, Any]:
            icon = {"icon-image": ["concat", "poi-", ["get", "group"]], "icon-size": 0.95, "text-anchor": "top",
                    "text-offset": [0, 0.95], "text-optional": True} if sprite else {}
            return {"id": f"poi-{rank}", "type": "symbol", **src, "source-layer": "label", "minzoom": minzoom,
                    "filter": ["all", ["==", ["get", "kind"], "poi"], ["==", ["get", "rank"], rank],
                               ["!", ["in", ["get", "group"], ["literal", list(PLAIN)]]]],
                    "layout": text(12 if rank == 1 else 11, **{"text-max-width": 8, **icon}), "paint": halo(poi_color)}

        layers += [
            {"id": "house-number", "type": "symbol", **src, "source-layer": "house", "minzoom": 16.6,
             "layout": text(_by_zoom(16.6, 10, 19, 14), "n", **{"text-padding": 1}), "paint": {**halo(c["house_text"]), "text-halo-width": 1}},
            {"id": "building-label", "type": "symbol", **src, "source-layer": "label", "minzoom": 16.5,
             "filter": ["all", ["==", ["get", "kind"], "poi"], ["in", ["get", "group"], ["literal", ["building", "residential"]]]],
             "layout": text(10.5, **{"text-max-width": 8}), "paint": halo(c["house_text"])},
            poi(4, 17), poi(3, 16.3), poi(2, 15.3),
            {"id": "limit-label", "type": "symbol", **src, "source-layer": "road", "minzoom": 14, "filter": ["has", "limit"],
             "layout": {"text-field": ["to-string", ["get", "limit"]], "text-font": [FONT], "text-size": 13, "symbol-placement": "line",
                        "symbol-spacing": 260, "text-rotation-alignment": "viewport"},
             "paint": {"text-color": "#b3190f", "text-halo-color": "#ffffff", "text-halo-width": 2.5}},
            {"id": "bus-label", "type": "symbol", **src, "source-layer": "transit", "minzoom": 14,
             "filter": ["all", ["has", "refs"], ["==", ["get", "kind"], "bus"]],
             "layout": text(11, "refs", **{"symbol-placement": "line", "symbol-spacing": 420}),
             "paint": {"text-color": "#1265ad", "text-halo-color": "#ffffff", "text-halo-width": 2}},
            {"id": "road-label", "type": "symbol", **src, "source-layer": "road", "minzoom": 13,
             "filter": ["has", "name"],
             "layout": text(_by_zoom(13, 10.5, 18, 17), **{"symbol-placement": "line", "symbol-spacing": 320}),
             "paint": halo(c["road_text"])},
            {"id": "road-ref", "type": "symbol", **src, "source-layer": "road", "minzoom": 7, "maxzoom": 16, "filter": ["has", "ref"],
             "layout": text(_by_zoom(7, 9.5, 14, 12), "ref", **{"symbol-placement": "line", "symbol-spacing": 380, "text-rotation-alignment": "viewport", "text-max-angle": 180, "text-padding": 12}),
             "paint": {"text-color": "#ffffff", "text-halo-color": "#2563a8", "text-halo-width": 2.5}},
            {"id": "zone-label", "type": "symbol", "source": "low-emission", "minzoom": 12.5,
             "layout": {"text-field": ["match", ["get", "id"], "ring1", "Vành đai 1: vùng phát thải thấp từ 2028", ["concat", "Vùng phát thải thấp, khu vực ", ["get", "id"]]],
                        "text-font": [FONT], "text-size": 12, "symbol-placement": "line", "symbol-spacing": 500, "text-offset": [0, -1.1], "text-max-angle": 40},
             "paint": {"text-color": "#0a7a3b", "text-halo-color": "#ffffff", "text-halo-width": 2}},
            {"id": "lake-label", "type": "symbol", **src, "source-layer": "label", "minzoom": 14,
             "filter": ["all", ["==", ["get", "kind"], "poi"], ["==", ["get", "group"], "lake"]],
             "layout": text(12, **{"text-max-width": 7}), "paint": halo(c["water_text"])},
            poi(1, 14.3),
            {"id": "place-label", "type": "symbol", **src, "source-layer": "label", "maxzoom": 16,
             "filter": ["==", ["get", "kind"], "place"],
             "layout": text(["match", ["get", "class"], "city", 20, ["town", "suburb", "borough"], 15, 12],
                            **{"symbol-sort-key": ["match", ["get", "class"], "city", 0,
                                                   ["town", "suburb", "borough"], 1, 2]}),
             "paint": halo(c["place_text"])},
        ]
        if sprite:
            layers.append({"id": "parking", "type": "symbol", **src, "source-layer": "detail", "minzoom": 12, "filter": ["==", ["get", "kind"], "parking"],
                           "layout": {"icon-image": "poi-parking", "icon-size": _by_zoom(12, 0.6, 16, 1.1), "icon-allow-overlap": True}})
    for x in layers:
        if x["id"] in hidden:
            x.setdefault("layout", {})["visibility"] = "none"
    ids = {x["id"] for x in layers}
    style: dict[str, Any] = {
        "version": 8, "name": "TrGIS", "center": [CENTER[1], CENTER[0]], "zoom": 15.6, "pitch": 55, "bearing": -15,
        "metadata": {"theme": theme, "region": ID, "bounds": [[BBOX[0] - 0.5, BBOX[1] - 0.5], [BBOX[2] + 0.5, BBOX[3] + 0.5]], "groups": [{**g, "layers": [x for x in g["layers"] if x in ids]} for g in LAYER_GROUPS if g["id"] != "zones" or low_emission.ZONES]},
        "sources": {"dem": {"type": "raster-dem", "tiles": [f"{base}/dem/{{z}}/{{x}}/{{y}}.png"], "encoding": "terrarium", "tileSize": 256,
                            "minzoom": DEM_ZOOM[0], "maxzoom": DEM_ZOOM[1], "bounds": list(BBOX), "attribution": DEM_ATTRIBUTION},
                    "low-emission": {"type": "geojson", "data": low_emission.geojson()},
                    "hanoi": {"type": "vector", "tiles": [f"{base}/tiles/{{z}}/{{x}}/{{y}}.pbf?v={build_id()}"],
                              "minzoom": MIN_ZOOM, "maxzoom": MAX_ZOOM, "bounds": list(BBOX),
                              "attribution": ATTRIBUTION}},
        "layers": layers,
    }
    if glyph_url:
        style["glyphs"] = glyph_url
    if sprite:
        style["sprite"] = sprite
    return style


@router.get("/style.json")
def style(request: Request, platform: str = "web", theme: str = Query(default="light", pattern="^(light|dark)$")) -> dict[str, Any]:
    base = PUBLIC_URL or str(request.base_url).rstrip("/")
    has_fonts = (FONTS_DIR / FONT / "0-255.pbf").is_file()
    # MapLibre GL JS can draw with local fonts; MapLibre Native cannot, so without
    # glyphs Android gets the map without text instead of a broken style.
    return build_style(base, labels=has_fonts or platform == "web",
                       glyph_url=f"{base}/fonts/{{fontstack}}/{{range}}.pbf" if has_fonts else None,
                       theme=theme, sprite=f"{base}/ui-assets/sprites/hanoi")


@router.get("/api/search")
def search(q: str = Query(min_length=2, max_length=100), lat: float | None = None,
           lon: float | None = None, limit: int = Query(default=8, ge=1, le=20)) -> dict[str, Any]:
    """Find a place, street, address or bus stop. Accents are optional."""
    lat, lon = CENTER if lat is None or lon is None else (lat, lon)
    with _db() as conn:
        rows = conn.execute(
            """
            WITH q AS (SELECT basemap.street_norm(%(q)s) AS t, ST_SetSRID(ST_MakePoint(%(lon)s,%(lat)s),4326) AS p),
            hit AS (
              SELECT s.*, ST_DistanceSphere(s.geom, q.p) AS dist,
                word_similarity(q.t, s.norm)
                  + CASE WHEN s.norm = q.t THEN 0.6 WHEN s.norm LIKE q.t || '%%' THEN 0.3
                         WHEN s.norm LIKE '%%' || q.t || '%%' THEN 0.2
                         WHEN q.t LIKE s.norm || ' %%' AND length(s.area) > 0 AND s.area LIKE '%%' || substr(q.t, length(s.norm) + 2) || '%%' THEN 0.6 ELSE 0 END  -- a name, then its commune or province
                  + CASE WHEN ' ' || s.norm || ' ' || s.area || ' ' LIKE ALL (SELECT '%% ' || w || ' %%' FROM unnest(string_to_array(q.t, ' ')) w) THEN 0.5 ELSE 0 END
                  + s.weight - LEAST(ST_DistanceSphere(s.geom, q.p) / 60000, 0.4) AS score
              FROM basemap.search_place s, q
              WHERE q.t <> '' AND (q.t <%% s.norm OR s.norm LIKE '%%' || q.t || '%%'
                OR (s.norm || ' ' || s.area) LIKE ALL (SELECT '%%' || w || '%%' FROM unnest(string_to_array(q.t, ' ')) w)))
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
