"""Build everything the phone needs to work with no server: map, search, roads and warnings.

Reads PostGIS and data/work/*.opl (made here from the OSM extract). Writes data/pack/:
  hanoi.mbtiles  vector map, zoom 9-15        hanoi.nav  routing graph + lanes + limits + warnings
  places.db      place search (SQLite)        pack.json  build id and counts
Also stores the warnings in PostGIS (table nav_hazard) for the web app.
"""
from __future__ import annotations

import gzip
import csv
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
from array import array
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path
from urllib.parse import unquote

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import basemap, roads  # noqa: E402

WORK, PACK = ROOT / "data" / "work", ROOT / "data" / "pack"
DB_URL = basemap.DATABASE_URL
# Warning types. The numbers are stored in hanoi.nav and used by Hazard.java.
SIGNAL, BUMP, RAIL, TOLL, HEIGHT, CAMERA, SPEED_CAMERA, SIGN_SPEED, SIGN = 1, 2, 3, 4, 5, 6, 7, 8, 9


def opl(name: str):
    """Yield (type, id, tags, members, lon, lat, node refs) from an OPL file."""
    def dec(s: str) -> str:
        return re.sub(r"%([0-9a-f]*)%", lambda m: chr(int(m[1], 16)), s)
    for row in (WORK / name).read_text(encoding="utf-8").splitlines():
        f = row.split(" ")
        d = {x[0]: x[1:] for x in f[1:] if x}
        tags = dict(map(dec, t.split("=", 1)) for t in d.get("T", "").split(",") if "=" in t)
        yield (f[0][0], int(f[0][1:]), tags, d.get("M", ""),
               float(d["x"]) if d.get("x") else None, float(d["y"]) if d.get("y") else None, d.get("N", ""))


def extract_opl() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    cmd = ("P=/data/osm/hanoi-pilot.osm.pbf; "
           "osmium tags-filter -O -o /tmp/r.pbf $P r/type=restriction && osmium cat /tmp/r.pbf -f opl -O -o /data/work/restrictions.opl && "
           "osmium tags-filter -R -O -o /tmp/h.pbf $P n/highway=traffic_signals,speed_camera,stop n/traffic_calming "
           "n/railway=level_crossing n/traffic_sign n/man_made=surveillance n/barrier=toll_booth n/maxheight && "
           "osmium cat /tmp/h.pbf -f opl -O -o /data/work/hazards.opl && "
           "osmium tags-filter -O -o /tmp/f.pbf $P w/route=ferry && osmium cat /tmp/f.pbf -f opl -O -o /data/work/ferries.opl")
    subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{ROOT / 'data'}:/data",
                    "iboates/osmium:latest", "-c", cmd], check=True)


# Names in the published list that differ from the map: misspellings, short forms and highway numbers.
CAMERA_ALIAS = {"yecxanh": "Yersin", "tam chinh": "Tam Trinh", "vđ3": "Vành Đai 3", "xã đàn mới": "Xã Đàn", "dốc vạn kiếp": "Vạn Kiếp",
                "lương đình của": "Lương Định Của", "đê nguyễn khoái": "Nguyễn Khoái", "đường 70": "ref:ĐT.70", "đường 419": "ref:ĐT.419",
                "đường 23b": "ref:Đ.23B", "đường 23 b": "ref:Đ.23B"}


def camera_road(name: str) -> str:
    if m := re.fullmatch(r"(?:ql|quốc lộ)\s*(\d+[a-z]?)", name.lower()):
        return f"ref:QL.{m[1].upper()}"
    return CAMERA_ALIAS.get(name.lower(), name)


def camera_points(conn) -> list[tuple]:
    """Turn "street|street" pairs into points using our own road map."""
    pairs, level = [], "C"
    for row in (ROOT / "seed" / "cameras_hanoi.txt").read_text(encoding="utf-8").splitlines():
        if row.startswith("#") or not row.strip():
            continue
        if row.startswith("["):
            level = row[1]
            continue
        for p in row.split(";"):
            a, b = p.strip().split("|")
            pairs.append((level, a.strip(), b.strip()))
    names = sorted({n for _, a, b in pairs for n in (a, b)})
    roads_sql = "SELECT q.n, r.geom FROM unnest(%s::text[], %s::text[]) q(n, m) JOIN road_segment r ON r.highway NOT IN ('footway','path','steps','construction','proposed') AND "
    by_name = [(n, camera_road(n)) for n in names if not camera_road(n).startswith("ref:")]
    by_ref = [(n, camera_road(n)[4:]) for n in names if camera_road(n).startswith("ref:")]
    conn.execute("CREATE TEMP TABLE cam_road AS " + roads_sql + "r.name IS NOT NULL AND basemap.street_norm(r.name) = basemap.street_norm(q.m)",
                 ([n for n, _ in by_name], [m for _, m in by_name]))
    conn.execute("INSERT INTO cam_road " + roads_sql + "translate(upper(r.tags->>'ref'), '. ', '') = translate(q.m, '. ', '')",
                 ([n for n, _ in by_ref], [m for _, m in by_ref]))
    conn.execute("CREATE INDEX ON cam_road(n)")
    out, missing = [], []
    for level, a, b in pairs:
        for gap in (0.0004, 0.0009):  # wide junctions: the named roads can stop short of each other
            row = conn.execute(
                """WITH hit AS (SELECT ST_ClosestPoint(x.geom, y.geom) AS p FROM cam_road x JOIN cam_road y
                 ON x.n=%s AND y.n=%s AND ST_DWithin(x.geom, y.geom, %s)),
               near AS (SELECT p FROM hit ORDER BY p <-> ST_SetSRID(ST_MakePoint(105.84,21.02),4326) LIMIT 1)
               SELECT ST_X(c), ST_Y(c) FROM (SELECT ST_Centroid(ST_Collect(hit.p)) c FROM hit, near
                 WHERE ST_DWithin(hit.p, near.p, 0.0008)) t WHERE c IS NOT NULL""", (a, b, gap)).fetchone()
            if row:
                break
        if row:
            out.append((row[1], row[0], CAMERA, {"A": 2, "B": 1, "C": 0}[level], f"{a} - {b}"))
        else:
            missing.append(f"{a} | {b}")
    print(f"  cameras: {len(out)} of {len(pairs)} intersections placed; not found: {len(missing)}")
    (WORK / "cameras_not_found.txt").write_text("\n".join(missing), encoding="utf-8")
    return out


def hazards(conn) -> list[tuple]:
    out = []
    for t, _id, tags, _m, lon, lat, _n in opl("hazards.opl"):
        if t != "n" or lon is None:
            continue
        hw, sign = tags.get("highway"), tags.get("traffic_sign", "")
        if hw == "traffic_signals":
            out.append((lat, lon, SIGNAL, 0, ""))
        elif hw == "speed_camera":
            out.append((lat, lon, SPEED_CAMERA, roads._int(tags.get("maxspeed")) or 0, ""))
        elif tags.get("traffic_calming") and tags["traffic_calming"] not in ("no", "island", "choker"):
            out.append((lat, lon, BUMP, 0, ""))
        elif tags.get("railway") == "level_crossing":
            out.append((lat, lon, RAIL, 0, ""))
        elif tags.get("barrier") == "toll_booth":
            out.append((lat, lon, TOLL, 0, ""))
        elif tags.get("man_made") == "surveillance":
            if "traffic" in (tags.get("surveillance"), tags.get("surveillance:zone")) or tags.get("surveillance:type") == "ALPR":
                out.append((lat, lon, CAMERA, 1, tags.get("name", "")))
        elif tags.get("maxheight") and re.match(r"\d", tags["maxheight"]):
            out.append((lat, lon, HEIGHT, int(float(re.match(r"[\d.]+", tags["maxheight"])[0]) * 10), ""))
        elif sign and sign != "yes":  # "yes" says a sign exists but not which one
            text = re.sub(r"^[A-Z]+\.?\d*[a-z]?:?\s*", "", sign.split(",")[0]).strip()
            limit = roads._int(tags.get("maxspeed"))
            if sign == "maxspeed" and limit:
                out.append((lat, lon, SIGN_SPEED, limit, ""))
            elif sign not in ("maxspeed", "maxheight", "Junction") and "conditional" not in sign:
                out.append((lat, lon, SIGN, 0, SIGN_VI.get(text.lower(), "")))
    out = [h for h in out if h[2] != SIGN or h[4]]
    with open(ROOT / "seed" / "cameras_gps.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out.append((float(r["lat"]), float(r["lon"]), SPEED_CAMERA, 0, ""))
    return out + camera_points(conn)


SIGN_VI = {"slow down": "Đi chậm", "wrong way": "Cấm đi ngược chiều", "construction site ahead": "Công trường",
           "road bump": "Đường có gờ giảm tốc", "give way": "Nhường đường", "no left turn": "Cấm rẽ trái",
           "hazard": "Nguy hiểm", "stop": "Dừng lại", "keep right": "Đi bên phải",
           "pedestrian crossing": "Người đi bộ sang đường", "road junction with priority": "Giao với đường không ưu tiên"}


class Strings:
    def __init__(self):
        self.ids, self.items = {"": 0}, [b""]

    def __call__(self, s: str | None) -> int:
        s = s or ""
        if s not in self.ids:
            self.ids[s] = len(self.items)
            self.items.append(s.encode())
        return self.ids[s]


def dist_m(a, b) -> float:
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * 111319.49 * k, (a[1] - b[1]) * 110946.0) / 1e6


def build_graph(conn, hz: list[tuple], target: Path) -> dict:
    text = Strings()
    ways, shapes, uses = [], [], {}

    def ferries():
        """Ferry lines are not roads in PostGIS, but many river crossings have no bridge."""
        xy = {}
        for t, oid, tags, _m, lon, lat, refs in opl("ferries.opl"):
            if t == "n" and lon is not None:
                xy[oid] = (lon, lat)
            elif t == "w" and tags.get("route") == "ferry":
                pts = [xy[int(r[1:])] for r in (x.split("x")[0] for x in refs.split(",")) if r and int(r[1:]) in xy]
                if len(pts) > 1:
                    yield oid, {**tags, "highway": "ferry"}, struct.pack(f"<BII{2 * len(pts)}d", 1, 2, len(pts), *(v for p in pts for v in p))

    roads_db = conn.cursor(binary=True).execute(
        "SELECT osm_way_id, tags, ST_AsBinary(geom) FROM road_segment WHERE NOT ST_IsEmpty(geom) ORDER BY osm_way_id")
    for osm_id, tags, wkb in chain(roads_db, ferries()):
        tags = tags if isinstance(tags, dict) else json.loads(tags)
        fwd, bwd = roads.access(tags)
        if not (fwd | bwd):
            continue
        n = struct.unpack_from("<I", wkb, 5)[0]
        raw = struct.unpack_from(f"<{2 * n}d", wkb, 9)
        pts = [(round(raw[i] * 1e6), round(raw[i + 1] * 1e6)) for i in range(0, 2 * n, 2)]
        pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
        if len(pts) < 2:
            continue
        ways.append((osm_id, tags, fwd, bwd))
        shapes.append(pts)
        for i, p in enumerate(pts):
            uses[p] = uses.get(p, 0) + (2 if i in (0, len(pts) - 1) else 1)

    node_id: dict[tuple, int] = {}
    nodes, segs, modes, geom, way_rows = [], [], [], array("i"), array("i")

    def node(p):
        if p not in node_id:
            node_id[p] = len(nodes)
            nodes.append(p)
        return node_id[p]

    way_segs: dict[int, list[int]] = {}
    for wi, ((osm_id, tags, fwd, bwd), pts) in enumerate(zip(ways, shapes)):
        packed = []
        for forward in (True, False):
            info = roads.lanes(tags, forward)
            packed.append((text("|".join(info["turns"]) + f"#{info['car']}#{info['moto']}") if info else 0,
                           info["count"] if info else 0))
        lim = []
        for forward in (True, False):
            for moto in (False, True):
                v, src = roads.speed_limit(tags, forward, moto)
                lim.append(v | (128 if src == "posted" else 0))
        flags = ((1 if tags.get("bridge", "no") != "no" else 0) | (2 if tags.get("tunnel", "no") != "no" else 0)
                 | (4 if tags.get("junction") in ("roundabout", "circular") else 0)
                 | (8 if re.match(r"(?i)(ngõ|ngách|hẻm|kiệt)\b", tags.get("name", "")) else 0)
                 | (16 if tags.get("toll") == "yes" else 0)
                 | (32 if tags.get("access") in ("private", "destination", "customers") else 0))
        height = roads._int(str(int(float(m[0]) * 10))) if (m := re.match(r"[\d.]+", tags.get("maxheight", ""))) and m[0].count(".") < 2 and m[0] != "." else 0
        way_rows.extend((text(tags.get("name") or tags.get("ref")), packed[0][0], packed[1][0],
                         roads.CLASSES.index(tags["highway"]) | flags << 8 | min(height, 255) << 16,
                         packed[0][1] | packed[1][1] << 8,
                         struct.unpack("<i", bytes(lim))[0], osm_id & 0x7FFFFFFF, osm_id >> 31))
        start = 0
        for i in range(1, len(pts)):
            if i == len(pts) - 1 or uses[pts[i]] > 1:
                part = pts[start:i + 1]
                length = sum(dist_m(part[k], part[k + 1]) for k in range(len(part) - 1))
                way_segs.setdefault(osm_id, []).append(len(segs))
                segs.append((node(part[0]), node(part[-1]), wi, max(1, round(length * 10)), len(geom) // 2, len(part)))
                modes.append([fwd, bwd])
                for x, y in part:
                    geom.extend((y, x))
                start = i

    # Drop islands per vehicle, so a trip never snaps to a road with no way out.
    for bit in (roads.CAR, roads.MOTO, roads.BIKE, roads.FOOT):
        parent = list(range(len(nodes)))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a
        for s, m in zip(segs, modes):
            if (m[0] | m[1]) & bit:
                a, b = find(s[0]), find(s[1])
                if a != b:
                    parent[a] = b
        size: dict[int, int] = {}
        for s, m in zip(segs, modes):
            if (m[0] | m[1]) & bit:
                r = find(s[0])
                size[r] = size.get(r, 0) + 1
        main = max(size, key=size.get)
        for s, m in zip(segs, modes):
            if (m[0] | m[1]) & bit and find(s[0]) != main:
                m[0] &= ~bit
                m[1] &= ~bit

    out_edges = [[] for _ in nodes]
    for i, s in enumerate(segs):
        if modes[i][0]:
            out_edges[s[0]].append(i * 2)
        if modes[i][1]:
            out_edges[s[1]].append(i * 2 + 1)

    # Turn restrictions as banned (edge, next edge) pairs. Mask = vehicles they apply to.
    head = lambda e: segs[e >> 1][0 if e & 1 else 1]  # noqa: E731
    tail = lambda e: segs[e >> 1][1 if e & 1 else 0]  # noqa: E731
    node_xy, bans, used = {}, {}, 0
    relations = []
    for t, oid, tags, members, lon, lat, _n in opl("restrictions.opl"):
        if t == "n" and lon is not None:
            node_xy[oid] = (round(lon * 1e6), round(lat * 1e6))
        elif t == "r":
            relations.append((tags, members))
    for tags, members in relations:
        kinds = [(tags.get("restriction"), roads.CAR | roads.MOTO), (tags.get("restriction:motorcar"), roads.CAR),
                 (tags.get("restriction:motorcycle"), roads.MOTO)]
        exempt = tags.get("except", "")
        mask_out = (roads.CAR if "motorcar" in exempt else 0) | (roads.MOTO if re.search("motorc|motorbike", exempt) else 0)
        parts = [m.split("@") for m in members.split(",") if "@" in m]
        froms = [int(m[0][1:]) for m in parts if m[1] == "from" and m[0][0] == "w"]
        tos = [int(m[0][1:]) for m in parts if m[1] == "to" and m[0][0] == "w"]
        vias = [int(m[0][1:]) for m in parts if m[1] == "via" and m[0][0] == "n"]
        if len(vias) != 1 or vias[0] not in node_xy:
            continue
        via = node_id.get(node_xy[vias[0]])
        if via is None:
            continue
        into = [e for w in froms for s in way_segs.get(w, []) for e in (2 * s, 2 * s + 1) if head(e) == via and modes[s][e & 1]]
        onto = {e for w in tos for s in way_segs.get(w, []) for e in (2 * s, 2 * s + 1) if tail(e) == via}
        for kind, mask in kinds:
            mask &= ~mask_out
            if not kind or not mask or not into or not onto:
                continue
            used += 1
            for a in into:
                for b in out_edges[via]:
                    if (b in onto) == kind.startswith("no_") and (kind.startswith("no_") or b != a ^ 1):
                        if kind == "no_u_turn" and b != a ^ 1 and len(onto) > 1:
                            continue
                        bans[(a, b)] = bans.get((a, b), 0) | mask

    first, adj = array("i", [0]), array("i")
    for e in out_edges:
        adj.extend(e)
        first.append(len(adj))

    # Grid of segments, about 500 m per cell, to find the road under a GPS point.
    min_lon, min_lat, max_lon, max_lat = (round(v * 1e6) for v in basemap.BBOX)
    cell, cols = 5000, (max_lon - min_lon) // 5000 + 1
    rows = (max_lat - min_lat) // cell + 1
    cells: list[list[int]] = [[] for _ in range(cols * rows)]
    for i, s in enumerate(segs):
        xs = geom[2 * s[4] + 1:2 * (s[4] + s[5]):2]
        ys = geom[2 * s[4]:2 * (s[4] + s[5]):2]
        for cy in range(max(0, (min(ys) - min_lat) // cell), min(rows - 1, (max(ys) - min_lat) // cell) + 1):
            for cx in range(max(0, (min(xs) - min_lon) // cell), min(cols - 1, (max(xs) - min_lon) // cell) + 1):
                cells[cy * cols + cx].append(i)
    cell_first, cell_items = array("i", [0]), array("i")
    for c in cells:
        cell_items.extend(c)
        cell_first.append(len(cell_items))

    hz_rows = array("i")
    for lat, lon, kind, value, note in sorted(hz):
        hz_rows.extend((round(lat * 1e6), round(lon * 1e6), kind, value, text(note)))

    ban_keys = sorted(bans)
    str_off, blob = array("i", [0]), bytearray()
    for s in text.items:
        blob += s
        str_off.append(len(blob))
    sections = [
        array("i", [min_lat, min_lon, cell, cols, rows]).tobytes(),
        array("i", [v for lon, lat in nodes for v in (lat, lon)]).tobytes(),
        first.tobytes(), adj.tobytes(), array("i", [v for s in segs for v in s]).tobytes(),
        bytes(v for m in modes for v in m), geom.tobytes(), way_rows.tobytes(), str_off.tobytes(), bytes(blob),
        array("i", [v for k in ban_keys for v in (*k, bans[k])]).tobytes(),
        cell_first.tobytes(), cell_items.tobytes(), hz_rows.tobytes(),
    ]
    with open(target, "wb") as f:
        f.write(b"HNAV0001" + struct.pack("<i", len(sections)))
        pos = 12 + 8 * len(sections)
        body = bytearray()
        for s in sections:
            pad = -(pos + len(body)) % 8
            body += b"\0" * pad
            f.write(struct.pack("<ii", pos + len(body), len(s)))
            body += s
        f.write(body)
    known = sum(1 for i in range(0, len(way_rows), 8) if way_rows[i + 4])
    return {"nodes": len(nodes), "segments": len(segs), "restrictions": used, "ways_with_lanes": known, "warnings": len(hz)}


def build_tiles(target: Path) -> int:
    build, (w, s, e, n) = basemap.build_id(), basemap.BBOX
    jobs = []
    for z in range(basemap.MIN_ZOOM, basemap.MAX_ZOOM + 1):
        k = 2 ** z
        tx = lambda lon: int((lon + 180) / 360 * k)  # noqa: E731
        ty = lambda lat: int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * k)  # noqa: E731
        jobs += [(z, x, y) for x in range(tx(w), tx(e) + 1) for y in range(ty(n), ty(s) + 1)]
    db = sqlite3.connect(target)
    db.executescript("CREATE TABLE metadata(name text, value text);"
                     "CREATE TABLE tiles(zoom_level integer, tile_column integer, tile_row integer, tile_data blob);")
    db.executemany("INSERT INTO metadata VALUES(?,?)", {
        "name": "Hanoi", "format": "pbf", "minzoom": str(basemap.MIN_ZOOM), "maxzoom": str(basemap.MAX_ZOOM),
        "bounds": ",".join(map(str, basemap.BBOX)), "attribution": "© OpenStreetMap contributors",
        "json": json.dumps({"vector_layers": [{"id": i, "fields": {}} for i in
                                              basemap.TILE_LAYERS]})}.items())

    def one(t):
        return t, basemap._tile.__wrapped__(build, *t)
    count = 0
    with ThreadPoolExecutor(6) as pool:
        for (z, x, y), data in pool.map(one, jobs):
            if data:
                db.execute("INSERT INTO tiles VALUES(?,?,?,?)", (z, x, 2 ** z - 1 - y, gzip.compress(data, 9)))
                count += 1
    db.execute("CREATE UNIQUE INDEX tile_index ON tiles(zoom_level, tile_column, tile_row)")
    db.commit()
    db.close()
    return count


def build_places(conn, target: Path) -> int:
    db = sqlite3.connect(target)
    db.execute("CREATE TABLE place(id integer primary key, kind text, class text, name text, detail text, info text, "
               "norm text, weight real, lat real, lon real)")
    rows = conn.execute("SELECT kind, class, name, detail, info::text, norm, weight, round(ST_Y(geom)::numeric,6)::float8, "
                        "round(ST_X(geom)::numeric,6)::float8 FROM basemap.search_place ORDER BY id").fetchall()
    db.executemany("INSERT INTO place(kind,class,name,detail,info,norm,weight,lat,lon) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    db.execute("CREATE INDEX place_class ON place(class)")
    db.execute("CREATE INDEX place_lat ON place(lat)")
    db.commit()
    db.close()
    return len(rows)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.time()
    if "--keep-opl" not in sys.argv:
        extract_opl()
    tmp = PACK.with_name("pack.new")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        hz = hazards(conn)
        conn.execute("CREATE TABLE IF NOT EXISTS nav_hazard(id bigserial PRIMARY KEY, kind smallint NOT NULL, "
                     "value int NOT NULL, note text NOT NULL, geom geometry(Point,4326) NOT NULL)")
        with conn.transaction():
            conn.execute("TRUNCATE nav_hazard")
            conn.cursor().executemany("INSERT INTO nav_hazard(kind,value,note,geom) VALUES(%s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326))",
                                      [(k, v, note, lon, lat) for lat, lon, k, v, note in hz])
        conn.execute("CREATE INDEX IF NOT EXISTS nav_hazard_geom ON nav_hazard USING gist(geom)")
        with ThreadPoolExecutor() as pool:
            tiles = pool.submit(build_tiles, tmp / "hanoi.mbtiles")
            info = build_graph(conn, hz, tmp / "hanoi.nav")
            info["places"] = build_places(conn, tmp / "places.db")
            info["tiles"] = tiles.result()
    info["build"] = f"{basemap.build_id()}-{int(time.time())}"  # new id each time, so phones replace the old copy
    for theme in basemap.THEMES:
        style = basemap.build_style("", labels=True, glyph_url="asset://fonts/NotoSans/{range}.pbf", theme=theme, sprite="asset://sprites/hanoi")
        # MapLibre on Android reads the tiles straight from the file. The app fills in the folder.
        style["sources"]["hanoi"] = {"type": "vector", "url": "mbtiles://{pack}/hanoi.mbtiles", "attribution": basemap.ATTRIBUTION}
        (tmp / f"style-{theme}.json").write_text(json.dumps(style, ensure_ascii=False), encoding="utf-8")
    (tmp / "pack.json").write_text(json.dumps(info), encoding="utf-8")
    if PACK.exists():
        shutil.rmtree(PACK)
    tmp.rename(PACK)
    print(json.dumps(info), f"{time.time() - t0:.0f}s")
    for f in sorted(PACK.iterdir()):
        print(f"  {f.name}: {f.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
