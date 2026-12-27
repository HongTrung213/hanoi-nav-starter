"""Bus and metro lines for trip planning without a server, from OpenStreetMap route relations.

Writes android/app/src/<area>/assets/transit.txt, read by Transit.java and app/transit.py. One record per line, tab separated:
  S  lat  lon  name                                  a stop; lines below refer to stops by their position in the file
  R  kind  ref  name  colour  fare  minutes between two buses  first  last  (minutes after midnight, last may pass 1440)
  T  stop:metres stop:metres ...                     the stops of the line above, with the distance along the line
  G  lat,lon in 1e-5 degrees, each point as the difference to the one before
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from app.region import ASSETS, DOCKER_WORK, ID, PBF  # noqa: E402
from build_offline_pack import opl  # noqa: E402

OUT = ASSETS / "transit.txt"


def metres(a, b) -> float:
    return math.hypot((a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])), (a[0] - b[0]) * 110946)


def minutes(text: str) -> float | None:
    """interval=00:15-00:20 or 15 or 00:10:00 -> the middle, in minutes."""
    out = []
    for part in re.split(r"[-;–]", text):
        p = part.strip().split(":")
        if not all(x.strip().isdigit() for x in p) or not p[0]:
            continue
        v = [int(x) for x in p]
        out.append(v[0] if len(v) == 1 else v[0] * 60 + v[1] + (v[2] / 60 if len(v) > 2 else 0))
    return sum(out[:2]) / len(out[:2]) if out and sum(out) else None


def hours(text: str) -> tuple[int, int] | None:
    spans = re.findall(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})", text)
    if not spans:
        return None
    first = min(int(a) * 60 + int(b) for a, b, _, _ in spans)
    last = max(int(c) * 60 + int(d) + (1440 if int(c) * 60 + int(d) < int(a) * 60 + int(b) else 0) for a, b, c, d in spans)
    return first, last


def join(ways: list[list[tuple]]) -> list[tuple]:
    """Chain the ways of a route in their order, turning each one so it starts where the last one ended."""
    line: list[tuple] = []
    for k, w in enumerate(ways):
        if len(w) < 2:
            continue
        if not line:
            nxt = next((x for x in ways[k + 1:] if len(x) > 1), None)
            if nxt and min(metres(w[0], nxt[0]), metres(w[0], nxt[-1])) < min(metres(w[-1], nxt[0]), metres(w[-1], nxt[-1])):
                w = w[::-1]
            line = list(w)
            continue
        if w[0] == w[-1] or line[-1] in w[1:-1]:  # a roundabout, or a way joined in the middle
            i = min(range(len(w)), key=lambda i: metres(w[i], line[-1]))
            w = w[i:] + w[1:i + 1] if w[0] == w[-1] else w[i:]
            nxt = next((x for x in ways[k + 1:] if len(x) > 1), None)
            if nxt:
                j = min(range(len(w)), key=lambda j: min(metres(w[j], nxt[0]), metres(w[j], nxt[-1])))
                w = w[:j + 1]
            line += w[1:]
            continue
        if metres(line[-1], w[-1]) < metres(line[-1], w[0]):
            w = w[::-1]
        line += w[1:] if w[0] == line[-1] else w
    return line


def simplify(pts: list[tuple], tol: float) -> list[tuple]:
    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        k = math.cos(math.radians(pts[a][0])) * 111320
        dx, dy = (pts[b][1] - pts[a][1]) * k, (pts[b][0] - pts[a][0]) * 110946
        length = math.hypot(dx, dy)
        best, at = 0.0, a
        for i in range(a + 1, b):
            x, y = (pts[i][1] - pts[a][1]) * k, (pts[i][0] - pts[a][0]) * 110946
            d = abs(dx * y - dy * x) / length if length > 1 else math.hypot(x, y)
            if d > best:
                best, at = d, i
        if best > tol:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep)]


def place(line: list[tuple], stops: list[tuple]) -> tuple[list[float], list[float]]:
    """Distance along the line of every stop, always increasing, and how far each one is from the line."""
    walked = [0.0]
    for a, b in zip(line, line[1:]):
        walked.append(walked[-1] + metres(a, b))
    cos = math.cos(math.radians(line[0][0]))
    # Best increasing assignment: each stop has its nearest points on the line as candidates.
    layers = []
    for s in stops:
        cand = []
        for i in range(len(line) - 1):
            ax, ay = (line[i][1] - s[1]) * 111320 * cos, (line[i][0] - s[0]) * 110946
            bx, by = (line[i + 1][1] - s[1]) * 111320 * cos, (line[i + 1][0] - s[0]) * 110946
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
            cand.append((math.hypot(ax + t * dx, ay + t * dy), walked[i] + t * (walked[i + 1] - walked[i])))
        near = min(cand)[0]
        layers.append(sorted({(round(p, 1), round(d, 1)) for d, p in cand if d < near + 60}))
    best = [(d * d, p, None) for p, d in layers[0]]
    trace = [best]
    for layer in layers[1:]:
        row = []
        for p, d in layer:
            prev = [(c, i) for i, (c, q, _) in enumerate(trace[-1]) if q <= p + 1]
            row.append((min(prev)[0] + d * d, p, min(prev)[1]) if prev else (1e12, p, None))
        trace.append(row)
    i = min(range(len(trace[-1])), key=lambda i: trace[-1][i][0])
    along = []
    for row in reversed(trace):
        c, p, back = row[i]
        along.append(p)
        i = back if back is not None else 0
    along.reverse()
    off = [min(d for p, d in layer) for layer in layers]
    return along, off


def by_road(at: list[tuple]) -> tuple[list[tuple], list[float]] | None:
    """The line through the stops along real roads, from the local Valhalla, and the metres to each stop. For lines whose drawing has gaps."""
    out: list[tuple] = [at[0]]
    along, total = [0.0], 0.0
    for i in range(0, len(at) - 1, 15):
        part = at[i:i + 16]
        body = {"costing": "bus", "directions_type": "none", "locations": [
            {"lat": a, "lon": b, "type": "break" if k in (0, len(part) - 1) else "break_through", "radius": 25} for k, (a, b) in enumerate(part)]}
        try:
            req = urllib.request.Request("http://127.0.0.1:8002/route", json.dumps(body).encode(), {"Content-Type": "application/json"})
            shape = json.load(urllib.request.urlopen(req, timeout=20))["trip"]["legs"]
        except OSError:
            return None
        for leg in shape:
            lat = lon = pos = 0
            pts = []
            text = leg["shape"]
            while pos < len(text):
                d = []
                for _ in range(2):
                    v = shift = 0
                    while True:
                        c = ord(text[pos]) - 63
                        pos += 1
                        v |= (c & 31) << shift
                        shift += 5
                        if c < 32:
                            break
                    d.append(~(v >> 1) if v & 1 else v >> 1)
                lat, lon = lat + d[0], lon + d[1]
                pts.append((lat / 1e6, lon / 1e6))
            for p in simplify(pts, 6):
                if p != out[-1]:
                    total += metres(out[-1], p)
                    out.append(p)
            along.append(total)
    return (out, along) if len(along) == len(at) else None


def in_order(ids: list[int], at) -> tuple[list[int], int]:
    """Mappers often add a new stop at the end of the list. Move such stops to where they add the least detour."""
    ids, moved = list(ids), 0
    d = lambda a, b: metres(at[a], at[b]) if a is not None and b is not None else 0.0  # noqa: E731
    for _ in range(40):
        best = (600.0, None)
        for size in (1, 2, 3, 4):
            for i in range(len(ids) - size + 1):
                block, rest = ids[i:i + size], ids[:i] + ids[i + size:]
                if len(rest) < 2:
                    continue
                p, n = ids[i - 1] if i else None, ids[i + size] if i + size < len(ids) else None
                gain = d(p, block[0]) + d(block[-1], n) - d(p, n)
                if gain <= best[0]:
                    continue
                for j in range(len(rest) + 1):
                    if j == i:
                        continue
                    a, b = rest[j - 1] if j else None, rest[j] if j < len(rest) else None
                    saved = gain - (d(a, block[0]) + d(block[-1], b) - d(a, b))
                    if saved > best[0]:
                        best = (saved, rest[:j] + block + rest[j:])
        if best[1] is None:
            break
        ids, moved = best[1], moved + 1
    return ids, moved


def fits(line: list[tuple], at: list[tuple]) -> list[float] | None:
    """Metres along the line of each stop, or None if the line does not belong to these stops."""
    along, off = place(line, at)
    direct = [metres(a, b) for a, b in zip(at, at[1:])]
    wrong = sum(o > 120 for o in off) + sum(b - a < d * 0.9 - 30 or b - a > d * 6 + 1500 for a, b, d in zip(along, along[1:], direct))
    return None if wrong > len(at) * 0.08 or any(b - a < d * 0.7 - 60 for a, b, d in zip(along, along[1:], direct)) else along


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if "--keep-opl" not in sys.argv:
        subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{ROOT / 'data'}:/data", "iboates/osmium:latest", "-c",
                        f"osmium tags-filter -O -o /tmp/r.pbf /data/osm/{PBF} r/route=bus,subway,light_rail && osmium cat /tmp/r.pbf -f opl,add_metadata=false -O -o {DOCKER_WORK}/transit.opl"], check=True)
    node, node_name, way, routes = {}, {}, {}, []
    for t, oid, tags, members, lon, lat, refs in opl("transit.opl"):
        if t == "n" and lon is not None:
            node[oid] = (lat, lon)
            if tags.get("name"):
                node_name[oid] = tags["name"]
        elif t == "w":
            way[oid] = ([int(x.split("x")[0][1:]) for x in refs.split(",") if x], tags.get("name", ""))
        elif t == "r" and tags.get("route") in ("bus", "subway", "light_rail"):
            routes.append((oid, tags, [(m[0], int(m.split("@")[0][1:]), m.split("@")[1]) for m in members.split(",") if "@" in m]))
    stop_id, stops, out, skipped = {}, [], [], {}

    def skip(why: str) -> None:
        skipped[why] = skipped.get(why, 0) + 1

    def stop(kind: str, oid: int) -> int | None:
        if (kind, oid) not in stop_id:
            if kind == "n":
                at, name = node.get(oid), node_name.get(oid, "")
            else:
                pts = [node[n] for n in way.get(oid, ([], ""))[0] if n in node]
                at = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else None
                name = way.get(oid, ([], ""))[1]
            if at is None:
                return None
            stop_id[kind, oid] = len(stops)
            stops.append((at, name))
        return stop_id[kind, oid]

    far = by_valhalla = moved = 0
    for oid, tags, members in sorted(routes, key=lambda r: (r[1]["route"], r[1].get("ref", ""), r[0])):
        if tags.get("state") == "proposed" or tags.get("disused") == "yes" or not tags.get("ref"):
            skip("no number, or not running")
            continue
        halts = [m for m in members if m[2].startswith("platform")]
        if len(halts) < 2 or tags["route"] != "bus":  # metro stations have their name on the track point
            halts = [m for m in members if m[2].startswith("stop") and m[0] == "n"]
        ids = [s for m in halts if m[0] in "nw" and (s := stop(m[0], m[1])) is not None]
        ids = [s for i, s in enumerate(ids) if i == 0 or s != ids[i - 1]]
        if len(ids) < 2:
            skip("fewer than two stops")
            continue
        ids, moves = in_order(ids, [s[0] for s in stops])
        moved += moves > 0
        ways = [[node[n] for n in way[m[1]][0] if n in node] for m in members if m[0] == "w" and m[1] in way and not m[2].startswith("platform")]
        line = join(ways)
        at = [stops[s][0] for s in ids]
        along = None
        if len(line) > 1:
            drawn = {frozenset(x) for w in ways for x in zip(w, w[1:])}
            torn = any(metres(a, b) > 150 and frozenset((a, b)) not in drawn for a, b in zip(line, line[1:]))  # would go straight across houses
            line = simplify(line, 6)
            along = fits(line, at)
            if torn and along and tags["route"] == "bus" and (road := by_road(at)):
                line, along = road
                by_valhalla += 1
        if along is None and tags["route"] == "bus" and (road := by_road(at)):
            line, along = road
            by_valhalla += 1
        if along is None:
            far += 1
            line, along = at, [0.0]
            for a, b in zip(at, at[1:]):
                along.append(along[-1] + metres(a, b))
        metro = tags["route"] != "bus"
        fare = int(m[0]) if (m := re.match(r"\d+", tags.get("charge", "").replace(".", "").replace(",", ""))) else 0
        every = minutes(tags.get("interval", "")) or (10 if metro else 0)
        open_ = hours(tags.get("opening_hours", "")) or (300, 1260)
        name = tags.get("name", "")
        if tags.get("from") and tags.get("to"):
            name = f"{tags['from']} - {tags['to']}"
        colour = tags.get("colour", "") if re.fullmatch(r"#[0-9a-fA-F]{6}", tags.get("colour", "")) else ""
        out.append(["\t".join(("R", "metro" if metro else "bus", tags["ref"], name.replace("\t", " "), colour, str(fare), f"{every:g}", str(open_[0]), str(open_[1]))),
                    "T\t" + " ".join(f"{s}:{round(p)}" for s, p in zip(ids, along))])
        pts = [(round(a * 1e5), round(b * 1e5)) for a, b in line]
        out[-1].append("G\t" + " ".join(f"{a - c},{b - d}" for (a, b), (c, d) in zip(pts, [(0, 0), *pts])))
    import psycopg
    from app.basemap import DATABASE_URL
    with psycopg.connect(DATABASE_URL) as conn:
        for i, ((a, b), n) in enumerate(stops):
            if not n:
                row = conn.execute("SELECT name FROM road_segment WHERE name IS NOT NULL AND ST_DWithin(geom, ST_SetSRID(ST_MakePoint(%s,%s),4326), 0.001) "
                                   "ORDER BY geom <-> ST_SetSRID(ST_MakePoint(%s,%s),4326) LIMIT 1", (b, a, b, a)).fetchone()
                stops[i] = ((a, b), f"Trạm trên {row[0]}" if row else "Trạm chưa có tên")
        if ID != "north":  # the northern stops come from Timbus
            conn.execute("DELETE FROM transit_stop")
            source = conn.execute("SELECT id FROM data_source ORDER BY id LIMIT 1").fetchone()[0]
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO transit_stop(source_id, source_stop_id, name, geom) VALUES (%s, %s, %s, ST_SetSRID(ST_MakePoint(%s,%s),4326))",
                                [(source, str(i), n, b, a) for i, ((a, b), n) in enumerate(stops)])
    lines = ["# Made by scripts/transit.py from OpenStreetMap (ODbL). Do not edit."]
    lines += [f"S\t{a:.5f}\t{b:.5f}\t{n}" for (a, b), n in stops]
    lines += [x for r in out for x in r]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(out)} lines, {len(stops)} stops ({sum(not n for _, n in stops)} without a name), {moved} with stops out of order put right, {by_valhalla} with gaps led along roads, {far} drawn from stop to stop, left out: {skipped}, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
