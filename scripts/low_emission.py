"""Draw Hanoi's low-emission zones from the street names in the decision, on the road data in PostGIS.

Writes seed/low_emission_hanoi.json (rings and rules), which the map style, the web API and the phone app all read.
Run again after a road update or when the city changes the streets or the rules.
"""
from __future__ import annotations

import heapq
import json
import math
import os
import re
from collections import defaultdict
from pathlib import Path

import psycopg
from shapely import wkb
from shapely.geometry import LineString, Polygon
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "seed" / "low_emission_hanoi.json"
PHONE = ROOT / "android" / "app" / "src" / "north" / "assets" / "low_emission.txt"
DB_URL = os.environ.get("DATABASE_URL", "postgresql://nav:navpass@127.0.0.1:5432/hanoi_nav")
BOX = (105.79, 20.99, 105.88, 21.11)
KX, KY = 111320 * math.cos(math.radians(21.03)), 110574

# Streets in the order one drives round the edge. Source: the city's scheme as listed by Lao Động and VietNamNet.
# Phùng Hưng is ours: it joins Hàng Đậu to Cửa Đông, which the list for area 3 leaves out.
ZONES = [
    {"id": "1", "name": "Khu vực 1 (Hồ Gươm, phố đi bộ)", "km2": 0.45, "streets":
        "Hàng Khay, Lê Thái Tổ, Hàng Đào, Hàng Ngang, Hàng Buồm, Mã Mây, Hàng Bạc, Hàng Mắm, Nguyễn Hữu Huân, Lý Thái Tổ, Ngô Quyền, Tràng Tiền"},
    {"id": "2", "name": "Khu vực 2 (phố cổ)", "km2": 1.65, "streets":
        "Tràng Thi, Thợ Nhuộm, Hàng Bông, Phùng Hưng, Phan Đình Phùng, Hàng Đậu, Trần Nhật Duật, Trần Quang Khải, Tràng Tiền, Hàng Khay"},
    {"id": "3", "name": "Khu vực 3 (Hoàn Kiếm, Cửa Nam)", "km2": 3.6, "streets":
        "Nguyễn Du, Hàn Thuyên, Trần Hưng Đạo, Trần Khánh Dư, Trần Quang Khải, Trần Nhật Duật, Hàng Đậu, Phùng Hưng, Cửa Đông, Lý Nam Đế, Tôn Thất Thiệp, Điện Biên Phủ, Cửa Nam, Lê Duẩn"},
    {"id": "ring1", "name": "Vành đai 1", "km2": 26, "streets":
        "Hoàng Cầu, Đê La Thành|La Thành, Ô Chợ Dừa, Xã Đàn, Đại Cồ Việt, Trần Khát Chân, Nguyễn Khoái, Trần Khánh Dư, Trần Quang Khải, Trần Nhật Duật, Yên Phụ, Nghi Tàm, Âu Cơ, An Dương Vương, Lạc Long Quân, Bưởi, Cầu Giấy, La Thành|Đê La Thành"},
]

RULES = json.loads((ROOT / "seed" / "low_emission_rules.json").read_text(encoding="utf-8"))


def metres(g):
    return transform(lambda x, y: ((x - 105.85) * KX, (y - 21.03) * KY), g)


def degrees(g):
    return transform(lambda x, y: (x / KX + 105.85, y / KY + 21.03), g)


def roads():
    with psycopg.connect(DB_URL) as conn:
        rows = conn.execute("""SELECT name, highway, ST_AsBinary(geom) FROM road_segment
            WHERE geom && ST_MakeEnvelope(%s,%s,%s,%s,4326)
              AND highway NOT IN ('footway','steps','path','corridor','cycleway','construction','proposed')""", BOX).fetchall()
    return [(re.sub(r"^(Đường|Phố) ", "", n or ""), metres(wkb.loads(bytes(g)))) for n, _, g in rows]


def loop(lines, streets):
    """Shortest closed walk that touches the streets in order; walking on other roads costs eight times as much."""
    names = [set(s.strip().split("|")) for s in streets.split(",")]
    names.append(names[0])
    graph, on = defaultdict(list), defaultdict(set)
    for name, line in lines:
        pts = [(round(x, 1), round(y, 1)) for x, y in line.coords]
        for a, b in zip(pts, pts[1:]):
            d = math.dist(a, b)
            graph[a].append((b, d, name))
            graph[b].append((a, d, name))
            on[name] |= {a, b}
    # Start in the middle of the first street, away from its corners.
    first = [p for n in names[0] for p in on[n]]
    second = [p for n in names[1] for p in on[n]]
    last = [p for n in names[-2] for p in on[n]]
    best = None
    for start in sorted(first, key=lambda p: abs(min(math.dist(p, q) for q in second) - min(math.dist(p, q) for q in last)))[:6]:
        dist, back, heap = {(start, 0): 0.0}, {}, [(0.0, start, 0)]
        goal = (start, len(names) - 1)
        while heap:
            c, p, i = heapq.heappop(heap)
            if c > dist[(p, i)]:
                continue
            if (p, i) == goal:
                break
            steps = [(q, i, c + d * (1 if n in names[i] else 8)) for q, d, n in graph[p]]
            if i + 1 < len(names) and any(p in on[n] for n in names[i]):
                steps.append((p, i + 1, c))
            for q, j, k in steps:
                if k < dist.get((q, j), 1e18):
                    dist[(q, j)], back[(q, j)] = k, (p, i)
                    heapq.heappush(heap, (k, q, j))
        if goal in dist and (best is None or dist[goal] < best[0]):
            path, s = [start], goal
            while s in back:
                s = back[s]
                if s[0] != path[-1]:
                    path.append(s[0])
            best = (dist[goal], path)
    return best[1]


def main():
    lines, out = roads(), []
    for z in ZONES:
        line = LineString(loop(lines, z["streets"]))
        shape = Polygon(line.coords).buffer(0)
        shape = max(getattr(shape, "geoms", [shape]), key=lambda g: g.area)
        area = shape.area / 1e6
        if z["id"] == "1":  # the walking streets themselves are closed too
            shape = unary_union([shape, line.buffer(9)]).buffer(0)
        else:  # the edge streets stay open, both carriageways
            edge = {n for s in z["streets"].split(",") for n in s.strip().split("|")}
            shape = shape.difference(unary_union([l for n, l in lines if n in edge and l.distance(line) < 30]).intersection(line.buffer(45)).buffer(12)).buffer(-1)
            shape = max(getattr(shape, "geoms", [shape]), key=lambda g: g.area)
        shape = Polygon(shape.exterior).buffer(16).buffer(-16)  # no narrow slots along side branches of the edge streets
        shape = Polygon(shape.exterior).simplify(2 if z["id"] != "ring1" else 5)
        ring = [[round(x, 6), round(y, 6)] for x, y in degrees(shape).exterior.coords]
        print(f"{z['id']}: {area:.2f} km2 inside the streets, the city says {z['km2']}; loop {line.length / 1000:.1f} km, {len(ring)} points")
        out.append({"id": z["id"], "name": z["name"], "streets": z["streets"].replace("|", " / "), "ring": ring})
    OUT.write_text(json.dumps({**RULES, "zones": out}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    rows = [["zone", z["id"], z["name"], " ".join(f"{x} {y}" for x, y in z["ring"])] for z in out]
    rows += [["vehicle", mode, *v] for mode, names in RULES["vehicles"].items() for v in names]
    rows += [["rule", ",".join(r["zones"]), ",".join(r["vehicles"]), r["from"].replace("-", ""), r["to"].replace("-", ""),
              "".join(map(str, r["days"])), *map(str, r["hours"]), r["text"]] for r in RULES["rules"]]
    PHONE.write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
