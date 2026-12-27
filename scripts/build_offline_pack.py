"""Build everything the phone needs to work with no server: map, search, roads and warnings.

Reads PostGIS and data/work/[south/]*.opl (made here from the OSM extract). Writes data/pack/ (data/pack-south/ for the south):
  hanoi.tiles  vector map, zoom 5-14, and ground heights    hanoi.nav  routing graph + lanes + limits + warnings
  places.db    place search (SQLite)                        pack.json  build id and counts
  dem.mbtiles  ground heights for the web map, not for the phone
The app reads hanoi.tiles and hanoi.nav inside the APK and copies only places.db to the phone's storage.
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

import numpy as np
import psycopg
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from app import basemap, roads  # noqa: E402
import mountain  # noqa: E402
import pack_nav  # noqa: E402
import pack_tiles  # noqa: E402
from app.region import CAMERA_LIST, CAMERA_POINTS, CENTER, DOCKER_WORK, NAME, PACK, PBF, WORK  # noqa: E402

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
    cmd = ("P=/data/osm/" + PBF + "; "
           "osmium tags-filter -O -o /tmp/r.pbf $P r/type=restriction && osmium cat /tmp/r.pbf -f opl -O -o " + DOCKER_WORK + "/restrictions.opl && "
           "osmium tags-filter -R -O -o /tmp/h.pbf $P n/highway=traffic_signals,speed_camera,stop n/traffic_calming "
           "n/railway=level_crossing n/traffic_sign n/man_made=surveillance n/barrier=toll_booth n/maxheight && "
           "osmium cat /tmp/h.pbf -f opl -O -o " + DOCKER_WORK + "/hazards.opl && "
           "osmium tags-filter -O -o /tmp/f.pbf $P w/route=ferry && osmium cat /tmp/f.pbf -f opl -O -o " + DOCKER_WORK + "/ferries.opl")
    subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{ROOT / 'data'}:/data",
                    "iboates/osmium:latest", "-c", cmd], check=True)


# Names in the published list that differ from the map: misspellings, short forms and highway numbers.
CAMERA_ALIAS = {"yecxanh": "Yersin", "tam chinh": "Tam Trinh", "vđ3": "Vành Đai 3", "xã đàn mới": "Xã Đàn", "dốc vạn kiếp": "Vạn Kiếp",
                "lương đình của": "Lương Định Của", "đê nguyễn khoái": "Nguyễn Khoái", "đường 70": "ref:ĐT.70", "đường 419": "ref:ĐT.419",
                "đường 23b": "ref:Đ.23B", "đường 23 b": "ref:Đ.23B"}


def camera_road(name: str) -> str:
    if m := re.fullmatch(r"(?:ql|quốc lộ)\s*(\d+[a-z]?)", name.lower()):
        return f"ref:QL.{m[1].upper()}"
    if re.fullmatch(r"ĐT\.\d+[A-Z]?", name):
        return f"ref:{name}"
    return CAMERA_ALIAS.get(name.lower(), name)


def camera_points(conn) -> list[tuple]:
    """Turn "street|street" pairs into points using our own road map."""
    pairs, level = [], "C"
    city = (21.02, 105.84, (105.279, 20.594, 106.096, 21.392))
    for row in CAMERA_LIST.read_text(encoding="utf-8").splitlines():
        if row.startswith("#") or not row.strip():
            continue
        if row.startswith("["):
            level = row[1]
            continue
        if row.startswith("@"):  # @ name, latitude, longitude: the pairs below lie within about 30 km of it
            _, lat, lon = row[1:].split(",")
            lat, lon = float(lat), float(lon)
            city = (lat, lon, (lon - 0.3, lat - 0.3, lon + 0.3, lat + 0.3))
            continue
        for p in row.split(";"):
            a, b = p.strip().split("|")
            pairs.append((city, level, a.strip(), b.strip()))
    out, missing = [], []
    for city in dict.fromkeys(p[0] for p in pairs):
        found, lost = _city_cameras(conn, city, [p[1:] for p in pairs if p[0] == city])
        out += found
        missing += lost
    print(f"  cameras: {len(out)} of {len(pairs)} intersections placed; not found: {len(missing)}")
    (WORK / "cameras_not_found.txt").write_text("\n".join(missing), encoding="utf-8")
    return out


def _city_cameras(conn, city: tuple, pairs: list[tuple]) -> tuple[list[tuple], list[str]]:
    lat, lon, area = city
    names = sorted({n for _, a, b in pairs for n in (a, b)})
    roads_sql = ("SELECT q.n, r.geom FROM unnest(%s::text[], %s::text[]) q(n, m) JOIN road_segment r ON r.highway NOT IN ('footway','path','steps','construction','proposed') "
                 "AND r.geom && ST_MakeEnvelope(%s, %s, %s, %s, 4326) AND ")
    by_name = [(n, camera_road(n)) for n in names if not camera_road(n).startswith("ref:")]
    by_ref = [(n, camera_road(n)[4:]) for n in names if camera_road(n).startswith("ref:")]
    conn.execute("DROP TABLE IF EXISTS cam_road")
    conn.execute("CREATE TEMP TABLE cam_road AS " + roads_sql + "r.name IS NOT NULL AND basemap.street_norm(r.name) = basemap.street_norm(q.m)",
                 ([n for n, _ in by_name], [m for _, m in by_name], *area))
    conn.execute("INSERT INTO cam_road " + roads_sql + "translate(q.m, '. ', '') = ANY(string_to_array(translate(upper(r.tags->>'ref'), '. ', ''), ';'))",
                 ([n for n, _ in by_ref], [m for _, m in by_ref], *area))
    conn.execute("CREATE INDEX ON cam_road(n)")
    out, missing = [], []
    for level, a, b in pairs:
        for gap in (0.0004, 0.0009):  # wide junctions: the named roads can stop short of each other
            row = conn.execute(
                """WITH hit AS (SELECT ST_ClosestPoint(x.geom, y.geom) AS p FROM cam_road x JOIN cam_road y
                 ON x.n=%s AND y.n=%s AND ST_DWithin(x.geom, y.geom, %s)),
               near AS (SELECT p FROM hit ORDER BY p <-> ST_SetSRID(ST_MakePoint(%s,%s),4326) LIMIT 1)
               SELECT ST_X(c), ST_Y(c) FROM (SELECT ST_Centroid(ST_Collect(hit.p)) c FROM hit, near
                 WHERE ST_DWithin(hit.p, near.p, 0.0008)) t WHERE c IS NOT NULL""", (a, b, gap, lon, lat)).fetchone()
            if row:
                break
        if row:
            out.append((row[1], row[0], CAMERA, {"A": 2, "B": 1, "C": 0}[level], f"{a} - {b}"))
        else:
            missing.append(f"{a} | {b}")
    return out, missing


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
    with open(CAMERA_POINTS, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out.append((float(r["lat"]), float(r["lon"]), SPEED_CAMERA if r["kind"] == "speed" else CAMERA, int(r["value"]), r["note"]))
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

    # One pass over the roads: attributes go to way_rows, points to one long list. A million ways fit in memory this way.
    keys, sizes, osm_ids, way_modes, way_rows = array("q"), array("i"), array("q"), bytearray(), array("i")
    with conn.transaction():
        roads_db = conn.cursor("roads", binary=True)
        roads_db.itersize = 20000
        roads_db.execute("SELECT osm_way_id, tags, ST_AsBinary(geom) FROM road_segment WHERE NOT ST_IsEmpty(geom) ORDER BY osm_way_id")
        for osm_id, tags, wkb in chain(roads_db, ferries()):
            tags = tags if isinstance(tags, dict) else json.loads(tags)
            fwd, bwd = roads.access(tags)
            if not (fwd | bwd):
                continue
            n = struct.unpack_from("<I", wkb, 5)[0]
            xy = np.rint(np.frombuffer(wkb, "<f8", 2 * n, 9) * 1e6).astype(np.int64)
            k = xy[::2] << 32 | xy[1::2]
            k = k[np.append(True, k[1:] != k[:-1])]
            if len(k) < 2:
                continue
            keys.frombytes(k.tobytes())
            sizes.append(len(k))
            osm_ids.append(osm_id)
            way_modes += bytes((fwd, bwd))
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
            way_rows.extend((text(roads.guide_name(tags)), packed[0][0], packed[1][0],
                             roads.CLASSES.index(tags["highway"]) | flags << 8 | min(height, 255) << 16,
                             packed[0][1] | packed[1][1] << 8,
                             struct.unpack("<i", bytes(lim))[0], osm_id & 0x7FFFFFFF, osm_id >> 31))

    K, sizes = np.frombuffer(keys, np.int64), np.frombuffer(sizes, np.int32)
    LON, LAT = (K >> 32).astype(np.int32), (K & 0xFFFFFFFF).astype(np.int32)
    ends = np.cumsum(sizes)
    starts, way_of = ends - sizes, np.repeat(np.arange(len(sizes)), sizes)
    uniq, inv, cnt = np.unique(K, return_inverse=True, return_counts=True)
    cnt[inv[starts]] += 1
    cnt[inv[ends - 1]] += 1
    is_node = cnt > 1
    node_at = np.cumsum(is_node) - 1
    node_id = lambda key: int(node_at[i]) if (i := int(np.searchsorted(uniq, key))) < len(uniq) and uniq[i] == key and is_node[i] else None  # noqa: E731
    nodes = np.column_stack(((uniq[is_node] & 0xFFFFFFFF), uniq[is_node] >> 32)).astype(np.int32)
    # Ways are cut at every shared point. Neighbouring parts share that point in the geometry list.
    cut = np.flatnonzero(is_node[inv])
    A, B = cut[:-1], cut[1:]
    same = way_of[A] == way_of[B]
    A, B = A[same], B[same]
    step = np.append(np.hypot(np.diff(LON) * 0.11131949 * np.cos(np.radians((LAT[1:] + LAT[:-1].astype(np.int64)) / 2e6)), np.diff(LAT) * 0.110946), 0)
    walked = np.append(0, np.cumsum(step))
    length = walked[B] - walked[A]
    seg_way = way_of[A]
    segs = np.column_stack((node_at[inv[A]], node_at[inv[B]], seg_way, np.maximum(1, np.rint(length * 10)), A, B - A + 1)).astype(np.int32)
    geom = np.column_stack((LAT, LON)).astype(np.int32)
    modes = np.frombuffer(way_modes, np.uint8).reshape(-1, 2)[seg_way].copy()
    osm_ids = np.frombuffer(osm_ids, np.int64)

    # Drop islands per vehicle, so a trip never snaps to a road with no way out.
    for bit in (roads.CAR, roads.MOTO, roads.BIKE, roads.FOOT):
        on = ((modes[:, 0] | modes[:, 1]) & bit) > 0
        t, h = segs[on, 0], segs[on, 1]
        _, comp = connected_components(coo_matrix((np.ones(len(t), np.int8), (t, h)), shape=(len(nodes),) * 2), directed=False)
        main = np.bincount(comp[t]).argmax()
        cut_off = np.flatnonzero(on)[comp[t] != main]
        modes[cut_off] &= 255 - bit

    edges = np.flatnonzero(modes.ravel() > 0)  # edge = segment * 2 + direction
    tails = segs[edges >> 1, edges & 1]
    order = np.argsort(tails, kind="stable")
    adj = edges[order].astype(np.int32)
    first = np.append(0, np.cumsum(np.bincount(tails, minlength=len(nodes)))).astype(np.int32)

    way_index = {int(o): k for k, o in enumerate(osm_ids)}
    seg_from = np.searchsorted(seg_way, np.arange(len(sizes) + 1))

    def way_segs(osm_id: int) -> range:
        k = way_index.get(osm_id)
        return range(0) if k is None else range(int(seg_from[k]), int(seg_from[k + 1]))

    # Turn restrictions as banned (edge, next edge) pairs. Mask = vehicles they apply to.
    head = lambda e: segs[e >> 1][0 if e & 1 else 1]  # noqa: E731
    tail = lambda e: segs[e >> 1][1 if e & 1 else 0]  # noqa: E731
    node_xy, bans, used = {}, {}, 0
    relations = []
    for t, oid, tags, members, lon, lat, _n in opl("restrictions.opl"):
        if t == "n" and lon is not None:
            node_xy[oid] = round(lon * 1e6) << 32 | round(lat * 1e6)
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
        via = node_id(node_xy[vias[0]])
        if via is None:
            continue
        into = [e for w in froms for s in way_segs(w) for e in (2 * s, 2 * s + 1) if head(e) == via and modes[s][e & 1]]
        onto = {e for w in tos for s in way_segs(w) for e in (2 * s, 2 * s + 1) if tail(e) == via}
        for kind, mask in kinds:
            mask &= ~mask_out
            if not kind or not mask or not into or not onto:
                continue
            used += 1
            for a in into:
                for b in adj[first[via]:first[via + 1]].tolist():
                    if (b in onto) == kind.startswith("no_") and (kind.startswith("no_") or b != a ^ 1):
                        if kind == "no_u_turn" and b != a ^ 1 and len(onto) > 1:
                            continue
                        bans[(a, b)] = bans.get((a, b), 0) | mask

    # Grid of segments, about 500 m per cell, to find the road under a GPS point.
    min_lon, min_lat, max_lon, max_lat = (round(v * 1e6) for v in basemap.BBOX)
    cell, cols = 5000, (max_lon - min_lon) // 5000 + 1
    rows = (max_lat - min_lat) // cell + 1

    def span(values, base, top):  # first and last grid line each segment touches
        idx = np.column_stack((A, B + 1)).ravel()
        idx = np.minimum(idx, len(values) - 1)
        low, high = np.minimum.reduceat(values, idx)[::2], np.maximum.reduceat(values, idx)[::2]
        low, high = np.minimum(low, values[B]), np.maximum(high, values[B])
        return np.clip((low - base) // cell, 0, top - 1), np.clip((high - base) // cell, 0, top - 1)
    (x0, x1), (y0, y1) = span(LON, min_lon, cols), span(LAT, min_lat, rows)
    wide = np.flatnonzero((x0 != x1) | (y0 != y1))
    one = np.flatnonzero((x0 == x1) & (y0 == y1))
    pairs = [np.column_stack((y0[one] * cols + x0[one], one))]
    pairs.append(np.array([(y * cols + x, k) for k in wide.tolist() for y in range(y0[k], y1[k] + 1) for x in range(x0[k], x1[k] + 1)], np.int64).reshape(-1, 2))
    pairs = np.concatenate(pairs)
    pairs = pairs[np.lexsort((pairs[:, 1], pairs[:, 0]))]
    cell_count = np.bincount(pairs[:, 0], minlength=cols * rows)
    cell_items, cell_first = pairs[:, 1].astype(np.int32), np.append(0, np.cumsum(cell_count)).astype(np.int32)

    W = np.frombuffer(way_rows, np.int32).reshape(-1, 8).copy()
    # Winding roads (flag 64) are driven slower: more than 450 degrees of turning per kilometre.
    head = np.arctan2(np.diff(LON) * np.cos(np.radians(LAT[:-1] / 1e6)), np.diff(LAT))
    bend = np.abs((np.diff(head) + np.pi) % (2 * np.pi) - np.pi) * (way_of[2:] == way_of[:-2])
    per_way = np.bincount(way_of[1:-1], np.degrees(bend), len(sizes))
    metres = walked[ends - 1] - walked[starts]
    winding = (metres > 250) & (per_way > 0.45 * metres) & ((W[:, 3] & 255) <= 6)
    W[:, 3] |= np.where(winding, 64 << 8, 0).astype(np.int32)
    print(f"  winding roads: {metres[winding].sum() / 1000:,.0f} km; highways: {metres[winding & ((W[:, 3] & 255) <= 3)].sum() / 1000:,.0f} km")
    hills = mountain.warnings(segs, LON, LAT, walked, W[:, 3] & 255, W[:, 3] >> 8 & 255, W[:, 0], modes, cell_count.reshape(rows, cols), (min_lon, min_lat, cell))
    print(f"  mountain roads: {sum(h[2] == mountain.CURVE for h in hills)} bend warnings, {sum(h[2] == mountain.STEEP for h in hills)} long descents")
    hz += hills

    # Leave out points that lie within 70 cm of the line between their neighbours. Lengths stay as measured above.
    keep, fixed, px, py = np.ones(len(LON), bool), is_node[inv], LON * 0.11132 * math.cos(math.radians(CENTER[0])), LAT * 0.110946
    for _ in range(4):
        i = np.flatnonzero(keep)
        p, q, r = i[:-2], i[1:-1], i[2:]
        dx, dy = px[r] - px[p], py[r] - py[p]
        off = np.abs(dx * (py[q] - py[p]) - dy * (px[q] - px[p])) / np.maximum(np.hypot(dx, dy), 0.01)
        drop = (off < 0.7) & ~fixed[q] & (np.hypot(dx, dy) > 1)
        drop[1:][drop[:-1] & (np.arange(1, len(drop)) % 2 == 1)] = False  # never two neighbours in one pass
        drop[:-1][drop[1:] & (np.arange(len(drop) - 1) % 2 == 1)] = False
        keep[q[drop]] = False
    print(f"  line points: {len(keep):,} -> {int(keep.sum()):,}")
    place = np.cumsum(keep) - 1
    segs[:, 4], segs[:, 5] = place[A], place[B] - place[A] + 1
    geom = geom[keep]

    hz_rows = array("i")
    for la, lo, kind, value, note, *bearing in sorted(hz):  # a bearing means: only for traffic going that way
        hz_rows.extend((round(la * 1e6), round(lo * 1e6), kind | (bearing[0] + 1 if bearing else 0) << 8, value, text(note)))

    ban_keys = sorted(bans)
    str_off, blob = array("i", [0]), bytearray()
    for s in text.items:
        blob += s
        str_off.append(len(blob))
    sections = [
        array("i", [min_lat, min_lon, cell, cols, rows]).tobytes(),
        nodes.tobytes(), first.tobytes(), adj.tobytes(), segs.tobytes(), modes.tobytes(), geom.tobytes(), W.tobytes(), str_off.tobytes(), bytes(blob),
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
    known = int((W[:, 4] != 0).sum())
    return {"nodes": len(nodes), "segments": len(segs), "restrictions": used, "ways_with_lanes": known, "warnings": len(hz), "area": NAME}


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
               "norm text, area text, weight real, lat real, lon real)")
    rows = conn.execute("SELECT kind, class, name, detail, info::text, norm, area, weight, round(ST_Y(geom)::numeric,6)::float8, "
                        "round(ST_X(geom)::numeric,6)::float8 FROM basemap.search_place ORDER BY id").fetchall()
    db.executemany("INSERT INTO place(kind,class,name,detail,info,norm,area,weight,lat,lon) VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
    db.execute("CREATE INDEX place_class ON place(class, lat)")
    db.execute("CREATE INDEX place_lat ON place(lat)")
    db.commit()
    db.close()
    return len(rows)


def write_styles(tmp: Path) -> None:
    for theme in basemap.THEMES:
        style = basemap.build_style("", labels=True, glyph_url="asset://fonts/NotoSans/{range}.pbf", theme=theme, sprite="asset://sprites/hanoi")
        # The app answers these addresses itself, from hanoi.tiles (Tiles.java). Nothing goes to the network.
        style["sources"]["hanoi"]["tiles"] = ["https://pack.invalid/0/{z}/{x}/{y}"]
        style["sources"]["dem"]["tiles"] = ["https://pack.invalid/1/{z}/{x}/{y}"]
        (tmp / f"style-{theme}.json").write_text(json.dumps(style, ensure_ascii=False), encoding="utf-8")


def styles_only() -> None:
    """After a change in app/basemap.py or the low-emission zones: new styles, same data, new build number."""
    info = json.loads((PACK / "pack.json").read_text(encoding="utf-8"))
    write_styles(PACK)
    info["build"] = f"{info['build'].rsplit('-', 1)[0]}-{int(time.time())}"
    (PACK / "pack.json").write_text(json.dumps(info), encoding="utf-8")
    print("styles written, build", info["build"])


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.time()
    if "--keep-opl" not in sys.argv:
        extract_opl()
    tmp = PACK.with_name(PACK.name + ".new")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        hz = hazards(conn)
        with ThreadPoolExecutor() as pool:
            tiles = pool.submit(build_tiles, tmp / "hanoi.mbtiles")
            info = build_graph(conn, hz, tmp / "plain.nav")
            conn.execute("DROP TABLE IF EXISTS nav_hazard")
            conn.execute("CREATE TABLE nav_hazard(id bigserial PRIMARY KEY, kind smallint NOT NULL, value int NOT NULL, note text NOT NULL, "
                         "bearing smallint, geom geometry(Point,4326) NOT NULL)")
            with conn.cursor().copy("COPY nav_hazard(kind,value,note,bearing,geom) FROM STDIN") as copy:
                for lat, lon, k, v, note, *bearing in hz:
                    copy.write_row((k, v, note, bearing[0] if bearing else None, f"SRID=4326;POINT({lon} {lat})"))
            conn.execute("CREATE INDEX ON nav_hazard USING gist(geom)")
            info["places"] = build_places(conn, tmp / "places.db")
            info["tiles"] = tiles.result()
    info["height_tiles"] = mountain.build_dem_tiles(tmp / "dem.mbtiles", basemap.DEM_ZOOM)
    info["build"] = f"{basemap.build_id()}-{int(time.time())}"  # new id each time, so phones replace the old copy
    pack_nav.write(tmp / "plain.nav", tmp / "hanoi.nav")
    (tmp / "plain.nav").unlink()
    pack_tiles.write([tmp / "hanoi.mbtiles", tmp / "dem.mbtiles"], tmp / "hanoi.tiles")
    (tmp / "hanoi.mbtiles").unlink()  # dem.mbtiles stays for the web map
    write_styles(tmp)
    (tmp / "pack.json").write_text(json.dumps(info), encoding="utf-8")
    if PACK.exists():
        shutil.rmtree(PACK)
    tmp.rename(PACK)
    print(json.dumps(info), f"{time.time() - t0:.0f}s")
    for f in sorted(PACK.iterdir()):
        print(f"  {f.name}: {f.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(styles_only() if "--styles" in sys.argv else main())
