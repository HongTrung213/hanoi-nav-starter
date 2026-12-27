"""Fetch the newest open map data for one area (REGION=north or south, see app/region.py) and load it into PostGIS.

Steps (run all, or name some): download outline extract roads basemap sea places index
  download  Vietnam from Geofabrik (OpenStreetMap, ODbL), checked against its md5
  outline   the country outline cut to app/region.py, so no road in a neighbouring country gets in
  extract   data/osm/<area>.osm.pbf
  roads     road_segment and friends          basemap  buildings, water, parks, places
  sea       sea areas (osmdata.openstreetmap.de, ODbL)
  places    restaurants, hotels, hospitals ... from Overture Maps (CDLA Permissive 2.0), where OSM has none
  index     search index and map details
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import psycopg
from shapely import to_wkb
from shapely.geometry import LineString, box, mapping, shape
from shapely.ops import polygonize, unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import basemap_import  # noqa: E402
import osm_auto  # noqa: E402
from app.region import BBOX, ID, PBF  # noqa: E402

OSM, WORK = ROOT / "data" / "osm", ROOT / "data" / "work" / ID
VIETNAM = OSM / "vietnam-latest.osm.pbf"
OUTLINE = WORK / f"{ID}.geojson"
SEA_URL = "https://osmdata.openstreetmap.de/download/water-polygons-split-4326.zip"
OVERTURE = "https://overturemaps-us-west-2.s3.amazonaws.com/?prefix=release/&delimiter=/"

# Overture category -> (OSM class used by the map and the search chips)
PLACE_CLASS = {
    "restaurant": "restaurant", "casual_eatery": "restaurant", "fast_food_restaurant": "fast_food", "coffee_shop": "cafe", "cafe": "cafe",
    "non_alcoholic_beverage_venue": "cafe", "bar": "bar", "hotel": "hotel", "resort": "hotel", "lodging": "guest_house", "hospital": "hospital",
    "health_care": "clinic", "dental_clinic": "clinic", "pharmacy_and_drug_store": "pharmacy", "bank_or_credit_union": "bank", "atm": "atm",
    "gas_station": "fuel", "fueling_station": "fuel", "convenience_store": "convenience", "grocery_store": "supermarket", "supermarket": "supermarket",
    "warehouse_club_store": "supermarket", "shopping_mall": "mall", "department_store": "department_store", "elementary_school": "school",
    "middle_school": "school", "high_school": "school", "preschool": "kindergarten", "college_university": "university",
    "government_office": "government", "police_station": "police", "post_office": "post_office", "museum": "museum", "historic_site": "attraction",
    "buddhist_place_of_worship": "place_of_worship", "christian_place_of_worship": "place_of_worship", "park": "park",
    "automotive_service": "car_repair", "vehicle_service": "car_repair", "electric_vehicle_charging_station": "charging_station",
    "ev_charging_station": "charging_station", "parking": "parking", "bus_station": "bus_station", "train_station": "station", "airport": "aerodrome",
}


def osmium(command: str) -> None:
    subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{ROOT / 'data'}:/data", "iboates/osmium:latest", "-ec", command], check=True)


def fetch(url: str, target: Path) -> None:
    osm_auto.download(url, target, refresh=True)


def download() -> None:
    fetch(osm_auto.GEOFABRIK, VIETNAM)
    want = urllib.request.urlopen(osm_auto.GEOFABRIK + ".md5", timeout=60).read().split()[0].decode()
    got = hashlib.file_digest(open(VIETNAM, "rb"), "md5").hexdigest()
    if want != got:
        raise SystemExit("The map download is damaged. Run it again.")


def outline() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    osmium(f"cd /data/work/{ID}; osmium getid -r -t -O /data/osm/vietnam-latest.osm.pbf r49915 -o /tmp/v.pbf || true; "  # it reports members outside the file as an error
           "osmium cat /tmp/v.pbf -f opl,add_metadata=false -O -o vietnam.opl")
    ways, nodes, outer = {}, {}, set()
    with open(WORK / "vietnam.opl", encoding="utf-8") as f:
        for row in f:
            oid = row[1:row.index(" ")]
            if row[0] == "n" and (m := re.search(r" x([-\d.]+) y([-\d.]+)", row)):
                nodes[oid] = (float(m[1]), float(m[2]))
            elif row[0] == "w":
                ways[oid] = re.findall(r"n(\d+)", re.search(r" N(\S*)", row)[1])
            elif row.startswith("r49915 "):
                outer = {m.split("@")[0][1:] for m in re.search(r" M(\S+)", row)[1].split(",") if m[0] == "w" and m.split("@")[1] in ("outer", "")}
    lines = [LineString([nodes[n] for n in ways[w]]) for w in outer if w in ways]
    area = unary_union(list(polygonize(unary_union(lines)))).intersection(box(*BBOX))
    if area.area < 10:
        raise SystemExit("The country outline is broken in this map version. Use an older download.")
    OUTLINE.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": mapping(area.buffer(0.0003).simplify(0.0001))}))
    (WORK / "vietnam.opl").unlink()


def extract() -> None:
    osmium(f"osmium extract -p /data/work/{ID}/{ID}.geojson --set-bounds -s smart -S types=multipolygon,boundary -O -o /data/osm/{PBF} /data/osm/vietnam-latest.osm.pbf")


def roads() -> None:
    osm_auto.ensure_db()
    subprocess.run([sys.executable, str(ROOT / "scripts" / "init_db.py")], check=True)
    osm_auto.import_osm2pgsql(PBF)
    print(json.dumps(osm_auto.transform(), indent=2))


def basemap() -> None:
    basemap_import.import_osm()


def sea() -> None:
    zipped = OSM / "water.zip"  # the whole world, shared by the areas
    if not zipped.exists():
        fetch(SEA_URL, zipped)
    import shapefile  # pyshp
    folder = OSM / "water"
    with zipfile.ZipFile(zipped) as z:
        names = [n for n in z.namelist() if n.endswith((".shp", ".shx", ".dbf"))]
        for n in names:
            (folder / Path(n).name).parent.mkdir(exist_ok=True)
            with z.open(n) as src, open(folder / Path(n).name, "wb") as out:
                while chunk := src.read(1 << 22):
                    out.write(chunk)
    reader = shapefile.Reader(str(next(folder.glob("*.shp"))))
    region = box(*BBOX)
    count = 0
    with psycopg.connect(osm_auto.DB_URL, autocommit=True) as conn:
        conn.execute("DELETE FROM basemap.area WHERE osm_type = 'S'")
        for s in reader.iterShapes(bbox=list(BBOX)):
            g = shape(s.__geo_interface__).intersection(region)
            if g.is_empty or g.area < 1e-10:
                continue
            conn.execute("INSERT INTO basemap.area(osm_type, osm_id, kind, geom) SELECT 'S', %s, 'water', (ST_Dump(ST_Transform(ST_SetSRID(%s::geometry, 4326), 3857))).geom",
                         (count, to_wkb(g).hex()))
            count += 1
    reader.close()
    print(f"  sea pieces: {count}")


def places() -> None:
    """Overture places are mostly from Facebook pages: keep the confident ones with a useful type, and none that OSM already has."""
    import duckdb
    release = re.findall(r"release/([^/<]+)/", urllib.request.urlopen(OVERTURE, timeout=60).read().decode())[-1]
    db = duckdb.connect()
    db.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2'")
    w, s, e, n = BBOX
    rows = db.execute(f"""SELECT names."primary", basic_category, addresses[1].freeform, bbox.xmin, bbox.ymin, phones[1]
        FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*', hive_partitioning=1)
        WHERE bbox.xmin BETWEEN {w} AND {e} AND bbox.ymin BETWEEN {s} AND {n} AND confidence >= 0.75
          AND coalesce(operating_status, 'open') = 'open' AND len(names."primary") BETWEEN 3 AND 70""").fetchall()
    unused = {}
    with psycopg.connect(osm_auto.DB_URL, autocommit=True) as conn:
        conn.execute("CREATE TEMP TABLE o(name text, class text, addr text, phone text, geom geometry(Point,3857))")
        with conn.cursor().copy("COPY o(name,class,addr,phone,geom) FROM STDIN") as copy:
            for name, cat, addr, lon, lat, phone in rows:
                if cat not in PLACE_CLASS:
                    unused[cat] = unused.get(cat, 0) + 1
                    continue
                copy.write_row((name.strip(), PLACE_CLASS[cat], (addr or "").strip() or None, phone, None if lon is None else _point(lon, lat)))
        conn.execute("CREATE INDEX ON o USING gist(geom)")
        conn.execute("DELETE FROM basemap.poi WHERE osm_type = 'O'")
        done = conn.execute(
            """INSERT INTO basemap.poi(osm_type, osm_id, kind, class, name, street, info, geom)
               SELECT DISTINCT ON (lower(name), ST_SnapToGrid(geom, 300)) 'O', row_number() OVER (), 'poi', class, name, addr,
                      jsonb_strip_nulls(jsonb_build_object('phone', phone, 'src', 'Overture')), geom
               FROM o WHERE ST_Within(ST_Transform(geom, 4326), ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
                 AND NOT EXISTS (SELECT 1 FROM basemap.poi p WHERE p.osm_type <> 'O' AND p.kind = 'poi' AND p.name IS NOT NULL AND ST_DWithin(p.geom, o.geom, 200)
                                 AND (lower(p.name) = lower(o.name) OR similarity(lower(p.name), lower(o.name)) > 0.55))""",
            (json.dumps(json.loads(OUTLINE.read_text())["geometry"]),)).rowcount
    print(f"  Overture {release}: {len(rows)} confident places, {done} added. Types not used: {sorted(unused.items(), key=lambda x: -x[1])[:12]}")


def _point(lon: float, lat: float) -> str:
    import math
    r = 6378137.0
    return f"SRID=3857;POINT({math.radians(lon) * r} {math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * r})"


def index() -> None:
    basemap_import.build_index()


STEPS = [download, outline, extract, roads, basemap, sea, places, index]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    chosen = sys.argv[1:] or [s.__name__ for s in STEPS]
    if unknown := set(chosen) - {s.__name__ for s in STEPS}:
        raise SystemExit(f"Unknown step: {', '.join(unknown)}")
    osm_auto.ensure_docker()
    for step in STEPS:
        if step.__name__ in chosen:
            t = time.time()
            print(f"[{step.__name__}]", flush=True)
            step()
            print(f"[{step.__name__}] {time.time() - t:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
