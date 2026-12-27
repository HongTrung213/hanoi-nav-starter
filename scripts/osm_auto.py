from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psycopg
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data' / 'osm'
OUT = ROOT / 'out' / 'osm'
PBF_VN = DATA / 'vietnam-latest.osm.pbf'
PBF_HANOI = DATA / 'hanoi-pilot.osm.pbf'
sys.path.insert(0, str(ROOT))
from app.region import DATABASE_URL as DB_URL, DOCKER_DATABASE_URL  # noqa: E402
GEOFABRIK = 'https://download.geofabrik.de/asia/vietnam-latest.osm.pbf'


def run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    print('+', subprocess.list2cmdline(cmd), flush=True)
    return subprocess.run(cmd, check=check)


def ensure_docker() -> None:
    if not shutil.which('docker'):
        raise RuntimeError('docker command not found. Install/start Docker Desktop first.')
    p = subprocess.run(['docker', 'info'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if p.returncode != 0:
        raise RuntimeError('Docker Engine is not running.')


def ensure_db() -> None:
    run(['docker', 'compose', 'up', '-d', 'db'])
    deadline = time.time() + 60
    last = None
    while time.time() < deadline:
        try:
            with psycopg.connect(DB_URL, connect_timeout=3) as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT 1')
                    return
        except psycopg.OperationalError as e:
            last = e
            if 'does not exist' in str(e):  # the first run for this area
                server, name = DB_URL.rsplit('/', 1)
                with psycopg.connect(f'{server}/postgres', autocommit=True) as conn:
                    conn.execute(f'CREATE DATABASE "{name}"')
                continue
            time.sleep(2)
    raise RuntimeError(f'PostGIS did not become ready: {last}')


def bbox_from_transit(padding: float) -> tuple[float, float, float, float]:
    sql = '''
    SELECT
      ST_XMin(ST_Extent(geom)::box3d), ST_YMin(ST_Extent(geom)::box3d),
      ST_XMax(ST_Extent(geom)::box3d), ST_YMax(ST_Extent(geom)::box3d)
    FROM transit_stop WHERE geom IS NOT NULL
    '''
    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            row = cur.fetchone()
    if not row or any(v is None for v in row):
        raise RuntimeError('No transit_stop geometry found. Load Timbus first.')
    minx, miny, maxx, maxy = map(float, row)
    return minx-padding, miny-padding, maxx+padding, maxy+padding


def download(url: str, target: Path, refresh: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > 50_000_000 and not refresh:
        print(f'[INFO] Reusing {target} ({target.stat().st_size/1024/1024:.1f} MiB)')
        return
    tmp = target.with_suffix(target.suffix + '.part')
    headers = {'User-Agent': 'HanoiNavStarter/0.5 (+local development)'}
    with requests.get(url, stream=True, timeout=(20, 120), headers=headers) as r:
        r.raise_for_status()
        total = int(r.headers.get('content-length') or 0)
        got = 0
        last_pct = -1
        with open(tmp, 'wb') as f:
            for chunk in r.iter_content(chunk_size=1024*1024):
                if not chunk:
                    continue
                f.write(chunk)
                got += len(chunk)
                if total:
                    pct = int(got * 100 / total)
                    if pct >= last_pct + 5:
                        print(f'[DOWNLOAD] {pct}% ({got/1024/1024:.0f}/{total/1024/1024:.0f} MiB)', flush=True)
                        last_pct = pct
    tmp.replace(target)


def extract_hanoi(bbox: tuple[float,float,float,float]) -> None:
    data_abs = str(DATA.resolve())
    bbox_s = ','.join(f'{v:.7f}' for v in bbox)
    run(['docker', 'pull', 'iboates/osmium:latest'])
    if PBF_HANOI.exists():
        PBF_HANOI.unlink()
    run([
        'docker','run','--rm',
        '-v', f'{data_abs}:/data',
        'iboates/osmium:latest',
        'extract', '--bbox', bbox_s, '--set-bounds',
        '-o', '/data/hanoi-pilot.osm.pbf',
        '/data/vietnam-latest.osm.pbf'
    ])
    if not PBF_HANOI.exists() or PBF_HANOI.stat().st_size < 1_000_000:
        raise RuntimeError('OSM extract was not created correctly.')


def import_osm2pgsql(pbf: str = PBF_HANOI.name) -> None:
    root_abs = str(ROOT.resolve())
    run(['docker', 'pull', 'iboates/osm2pgsql:latest'])
    run([
        'docker','run','--rm',
        '-v', f'{root_abs}:/work',
        'iboates/osm2pgsql:latest',
        '-O','flex',
        '-S','/work/etl/osm2pgsql_hanoi.lua',
        '--create', '--slim', '--drop', '--cache=2000',
        '-d', DOCKER_DATABASE_URL,
        f'/work/data/osm/{pbf}'
    ])


def transform() -> dict:
    sql_path = ROOT / 'sql' / '040_osm_transform.sql'
    sql = sql_path.read_text(encoding='utf-8')
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
    queries = {
        'roads': "SELECT count(*) FROM road_segment r JOIN data_source d ON d.id=r.source_id WHERE d.code='OSM'",
        'roads_with_lane_count': "SELECT count(*) FROM road_segment r JOIN data_source d ON d.id=r.source_id WHERE d.code='OSM' AND r.lanes IS NOT NULL",
        'lane_records': "SELECT count(*) FROM lane_segment l JOIN data_source d ON d.id=l.source_id WHERE d.code='OSM'",
        'roads_with_turn_lanes': "SELECT count(*) FROM road_segment r JOIN data_source d ON d.id=r.source_id WHERE d.code='OSM' AND r.tags ? 'turn:lanes'",
        'roads_with_change_lanes': "SELECT count(*) FROM road_segment r JOIN data_source d ON d.id=r.source_id WHERE d.code='OSM' AND r.tags ? 'change:lanes'",
        'roads_with_maxspeed': "SELECT count(*) FROM road_segment r JOIN data_source d ON d.id=r.source_id WHERE d.code='OSM' AND r.maxspeed_kmh IS NOT NULL",
        'traffic_signs': "SELECT count(*) FROM traffic_sign s JOIN data_source d ON d.id=s.source_id WHERE d.code='OSM'",
        'enforcement_cameras': "SELECT count(*) FROM enforcement_camera c JOIN data_source d ON d.id=c.source_id WHERE d.code='OSM'",
    }
    result = {}
    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            for key, q in queries.items():
                cur.execute(q)
                result[key] = int(cur.fetchone()[0])
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description='One-click Hanoi OSM ingest using Timbus extent + Docker.')
    ap.add_argument('--padding', type=float, default=0.02, help='bbox padding in degrees (default 0.02)')
    ap.add_argument('--refresh-vietnam', action='store_true', help='redownload Vietnam latest PBF')
    args = ap.parse_args()

    ensure_docker()
    ensure_db()
    bbox = bbox_from_transit(args.padding)
    print('[INFO] Pilot bbox from Timbus:', bbox)
    download(GEOFABRIK, PBF_VN, args.refresh_vietnam)
    extract_hanoi(bbox)
    import_osm2pgsql()
    counts = transform()

    OUT.mkdir(parents=True, exist_ok=True)
    summary = {
        'bbox': {'min_lon': bbox[0], 'min_lat': bbox[1], 'max_lon': bbox[2], 'max_lat': bbox[3]},
        'vietnam_pbf_bytes': PBF_VN.stat().st_size,
        'hanoi_pbf_bytes': PBF_HANOI.stat().st_size,
        **counts,
    }
    (OUT / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f'\nDone. Output: {OUT}')
    return 0

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('\nCancelled.')
        raise SystemExit(130)
    except Exception as e:
        print(f'\n[ERROR] {e}', file=sys.stderr)
        raise SystemExit(1)
