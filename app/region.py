"""The areas the map can cover. The environment variable REGION picks one: north (default) or south. Change an area here only.

Each area has its own database, OSM extract, routing data, phone data and warnings, so building one never touches the other.
"""
import os
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
_ALL = {
    # The 25 former northern provinces, down to Thanh Hoa city.
    "north": SimpleNamespace(name="Miền Bắc", bbox=(102.0, 19.70, 108.4, 23.45), center=(21.0287, 105.8522), database="hanoi_nav",
                             places="Tìm đường, địa điểm miền Bắc", cameras=("cameras_hanoi.txt", "cameras_gps.csv"),
                             pack="pack", valhalla="valhalla", work=""),
    # The south-east, the Mekong delta, and what people drive to from Ho Chi Minh City: Da Lat, Phan Thiet, Nha Trang, Buon Ma Thuot.
    "south": SimpleNamespace(name="Miền Nam", bbox=(103.3, 8.30, 109.5, 12.75), center=(10.7769, 106.7009), database="south_nav",
                             places="Tìm đường, địa điểm miền Nam", cameras=("cameras_south.txt", "cameras_gps_south.csv"),
                             pack="pack-south", valhalla="valhalla-south", work="south"),
}
ID = os.getenv("REGION", "north").strip().lower()
if ID not in _ALL:
    raise SystemExit(f"REGION must be one of {', '.join(_ALL)}, not {ID!r}")
_R = _ALL[ID]
BBOX, NAME, CENTER, DATABASE, SEARCH_HINT = _R.bbox, _R.name, _R.center, _R.database, _R.places
PBF = f"{ID}.osm.pbf"  # in data/osm, made by scripts/area_data.py
DATABASE_URL = os.getenv("DATABASE_URL", f"postgresql://nav:navpass@127.0.0.1:5432/{DATABASE}")
# The same database as seen from inside a container.
DOCKER_DATABASE_URL = os.getenv("DOCKER_DATABASE_URL", f"postgresql://nav:navpass@host.docker.internal:5432/{DATABASE}")
WORK = ROOT / "data" / "work" / _R.work if _R.work else ROOT / "data" / "work"  # intermediate files
DOCKER_WORK = "/data/work" + (f"/{_R.work}" if _R.work else "")
PACK = ROOT / "data" / _R.pack
VALHALLA_DIR = ROOT / "data" / _R.valhalla
DEM = ROOT / "data" / "dem" / f"{ID}.npy"
ASSETS = ROOT / "android" / "app" / "src" / ID / "assets"  # files of this area in the phone app, also read by the web server
CAMERA_LIST, CAMERA_POINTS = (ROOT / "seed" / n for n in _R.cameras)
LOW_EMISSION = ROOT / "seed" / ("low_emission_hanoi.json" if ID == "north" else "low_emission_south.json")
TOWNS = ROOT / "seed" / ("towns.csv" if ID == "north" else "towns_south.csv")  # old names of merged towns, for the search
