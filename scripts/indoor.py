"""Floor plans of malls and museums from OpenStreetMap, for the floor picker. Writes android/app/src/<area>/assets/indoor.json.

Only buildings with a real plan (at least 15 rooms) are kept. OSM counts the ground floor as 0; signs in Vietnam call it 1.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.poi_groups import GROUPS  # noqa: E402
from app.region import ASSETS, DOCKER_WORK, ID, PBF, WORK as WORK_DIR  # noqa: E402

OUT, WORK = ASSETS / "indoor.json", WORK_DIR / "indoor.geojsonseq"
# name, south, west, north, east
PLACES = {
    "north": [("Royal City", 20.999, 105.812, 21.005, 105.819), ("Times City", 20.992, 105.866, 20.998, 105.872), ("AEON Mall Long Biên", 21.025, 105.897, 21.030, 105.903),
              ("Vincom Smart City", 21.003, 105.751, 21.009, 105.757), ("Bảo tàng Hồ Chí Minh", 21.034, 105.831, 21.038, 105.835)],
    # OpenStreetMap has no plan of a large mall in the south yet.
    "south": [("Vincom+ Nam Long", 10.742, 106.730, 10.746, 106.735), ("Đại học Kiến trúc, cơ sở Thủ Đức", 10.840, 106.762, 10.844, 106.766),
              ("Đại học FPT TP Hồ Chí Minh", 10.840, 106.808, 10.843, 106.811), ("Trung tâm đào tạo Khu công nghệ cao", 10.853, 106.784, 10.857, 106.788)],
}[ID]
GROUP = {t: n for n, g in GROUPS.items() for t in g["types"]}


def levels(text: str | None) -> list[int]:
    out: set[int] = set()
    for part in (text or "").split(";"):
        if m := re.fullmatch(r"\s*(-?\d+)\s*-\s*(-?\d+)\s*", part):
            out |= set(range(int(m[1]), int(m[2]) + 1))
        elif re.fullmatch(r"\s*-?\d+\s*", part):
            out.add(int(part))
    return sorted(out)


def look(p: dict) -> tuple[str, str]:
    """Colour class and icon group."""
    kind = p.get("amenity") or p.get("shop") or p.get("leisure") or p.get("tourism") or ""
    group = GROUP.get(kind, "")
    if p.get("amenity") == "toilets" or p.get("stairs") or p.get("highway") in ("steps", "elevator"):
        return "service", ""
    if p["indoor"] in ("corridor", "level") or (p["indoor"] == "area" and not kind and not p.get("name")):
        return "hall", ""
    if group in ("food", "cafe", "bar") or kind == "food_court":
        return "food", group or "food"
    if kind in ("supermarket", "department_store", "cinema") or group in ("cinema", "sport"):
        return "large", group or "mall"
    if kind or p.get("name"):
        return "shop", group or ("clothes" if p.get("shop") else "other")
    return "service" if p["indoor"] == "room" else "hall", ""


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if "--keep" not in sys.argv:
        subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{ROOT / 'data'}:/data", "iboates/osmium:latest", "-ec",
                        f"osmium tags-filter -O -o /tmp/i.pbf /data/osm/{PBF} nw/indoor && osmium export /tmp/i.pbf -f geojsonseq -o {DOCKER_WORK}/indoor.geojsonseq -O"], check=True)
    found: dict[str, list] = {p[0]: [] for p in PLACES}
    for row in filter(None, WORK.read_text(encoding="utf-8").split("\n")):
        f = json.loads(row.strip("\x1e\n "))
        p, g = f["properties"], f["geometry"]
        if p.get("indoor") in (None, "no", "door", "wall") or g["type"] not in ("Polygon", "MultiPolygon"):
            continue
        rings = g["coordinates"] if g["type"] == "Polygon" else g["coordinates"][0]
        lon, lat = rings[0][0]
        name = next((n for n, s, w, no, e in PLACES if s < lat < no and w < lon < e), None)
        if name is None:
            continue
        kind, group = look(p)
        rings = [[[round(x, 6), round(y, 6)] for x, y in r] for r in rings]
        for level in levels(p.get("level")):
            found[name].append({"level": level, "kind": kind, "group": group, "name": p.get("name", ""), "rings": rings,
                                "size": sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(rings[0], rings[0][1:]))})
    out = []
    for name, rooms in found.items():
        floors = sorted({r["level"] for r in rooms if r["kind"] != "hall"})
        floors = [x for x in floors if sum(r["level"] == x and r["kind"] != "hall" for r in rooms) >= 4]
        rooms = [r for r in rooms if r["level"] in floors]
        assert len(rooms) >= 15, name
        rooms.sort(key=lambda r: (r["kind"] != "hall", -abs(r["size"])))  # small rooms over large ones
        xs, ys = [x for r in rooms for x, _ in r["rings"][0]], [y for r in rooms for _, y in r["rings"][0]]
        features = [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": r["rings"]},
                     "properties": {"level": r["level"], "kind": r["kind"], **({"icon": "poi-" + r["group"]} if r["group"] else {}), **({"name": r["name"]} if r["name"] else {})}} for r in rooms]
        out.append({"name": name, "bounds": [min(ys), min(xs), max(ys), max(xs)], "levels": floors, "features": features})
        print(f"{name}: floors {floors}, {len(rooms)} rooms, {sum(bool(r['name']) for r in rooms)} with a name")
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
