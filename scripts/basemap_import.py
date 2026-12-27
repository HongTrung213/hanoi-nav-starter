"""Build the self-hosted basemap, 3D buildings and place search from the local OSM extract.

No download: it reads the extract scripts/area_data.py already made.
"""
from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.region import DATABASE_URL as DB_URL, DOCKER_DATABASE_URL as DOCKER_DB_URL, PBF as PBF_NAME, TOWNS  # noqa: E402

PBF = ROOT / "data" / "osm" / PBF_NAME


def import_osm() -> None:
    if not PBF.exists():
        raise SystemExit(f"Missing {PBF}. Run scripts\\RUN_NORTH.bat or RUN_SOUTH.bat first.")
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS basemap")
    print("[1/2] Import buildings, water, parks and places", flush=True)
    subprocess.run(
        ["docker", "run", "--rm", "--add-host", "host.docker.internal:host-gateway",
         "-v", f"{ROOT}:/work:ro", "iboates/osm2pgsql:latest",
         "-O", "flex", "-S", "/work/etl/osm2pgsql_basemap.lua", "--create",
         "--slim", "--drop", "--cache=2000", "--schema", "basemap", "-d", DOCKER_DB_URL, f"/work/data/osm/{PBF_NAME}"],
        check=True,
    )


def build_index() -> None:
    print("[2/2] Build the search index", flush=True)
    sql = (ROOT / "sql" / "post" / "050_basemap.sql").read_text(encoding="utf-8")
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS basemap.town; CREATE TABLE basemap.town(name text, province text, lat float8, lon float8)")
        with open(TOWNS, encoding="utf-8", newline="") as f, conn.cursor().copy("COPY basemap.town FROM STDIN") as copy:
            for r in csv.DictReader(f):
                copy.write_row((r["name"], r["province"], float(r["lat"]), float(r["lon"])))
        conn.execute(sql)
        for table in ("building", "area", "line", "poi", "search_place", "tree", "crossing", "transit_line"):
            n = conn.execute(f"SELECT count(*) FROM basemap.{table}").fetchone()[0]
            print(f"  {table}: {n:,}")
        n = conn.execute("SELECT count(*) FROM basemap.building WHERE NOT estimated").fetchone()[0]
        print(f"  building with a real height: {n:,}")


def main() -> int:
    import_osm()
    build_index()
    return 0


if __name__ == "__main__":
    sys.exit(main())
