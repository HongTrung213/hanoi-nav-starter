from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OSM_DIR = ROOT / 'data' / 'osm'
VIETNAM_PBF = OSM_DIR / 'vietnam-latest.osm.pbf'
HANOI_PBF = OSM_DIR / 'hanoi-pilot.osm.pbf'
VAL_DIR = ROOT / 'data' / 'valhalla'
CONFIG = VAL_DIR / 'valhalla.json'
TILES_DIR = VAL_DIR / 'valhalla_tiles'
TILE_TAR = VAL_DIR / 'valhalla_tiles.tar'
ADMINS = VAL_DIR / 'admins.sqlite'
IMAGE = 'ghcr.io/valhalla/valhalla:3.8.3'
STATUS_URL = 'http://127.0.0.1:8002/status'
ROUTE_URL = 'http://127.0.0.1:8002/route'


def run(cmd: list[str], *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    print('+ ' + subprocess.list2cmdline(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT, check=check, text=True, capture_output=capture)


def mount_arg(source: Path, target: str, readonly: bool = False) -> str:
    value = f'type=bind,source={source.resolve()},target={target}'
    if readonly:
        value += ',readonly'
    return value


def docker_tool(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess:
    return run([
        'docker', 'run', '--rm',
        '--mount', mount_arg(VAL_DIR, '/custom_files'),
        '--mount', mount_arg(OSM_DIR, '/osm', readonly=True),
        IMAGE,
        *command,
    ], capture=capture)


def stop_service() -> None:
    run([
        'docker', 'compose',
        '-f', 'docker-compose.yml',
        '-f', 'docker-compose.valhalla.yml',
        'stop', 'valhalla',
    ], check=False)


def start_service() -> None:
    run([
        'docker', 'compose',
        '-f', 'docker-compose.yml',
        '-f', 'docker-compose.valhalla.yml',
        'up', '-d', 'valhalla',
    ])


def clean_graph_only() -> None:
    if TILES_DIR.exists():
        shutil.rmtree(TILES_DIR)
    if TILE_TAR.exists():
        TILE_TAR.unlink()
    # Temporary build artifacts may exist after an interrupted build.
    for p in VAL_DIR.glob('*.bin'):
        try:
            p.unlink()
        except OSError:
            pass


def admin_count() -> int:
    if not ADMINS.exists():
        return 0
    conn = sqlite3.connect(ADMINS)
    try:
        cur = conn.cursor()
        # Valhalla admin DB uses table `admins`.
        cur.execute('SELECT COUNT(*) FROM admins')
        return int(cur.fetchone()[0])
    finally:
        conn.close()


def wait_health(timeout_s: int = 90) -> dict:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            r = requests.get(STATUS_URL, timeout=3)
            if r.ok:
                payload = r.json()
                print('[OK] Valhalla /status healthy.', flush=True)
                return payload
            last = f'HTTP {r.status_code}: {r.text[:300]}'
        except Exception as exc:
            last = str(exc)
        time.sleep(2)
    raise RuntimeError(f'Valhalla did not become healthy. Last error: {last}')


def smoke_route() -> dict:
    payload = {
        'locations': [
            {'lat': 21.0722, 'lon': 105.7730, 'type': 'break'},
            {'lat': 21.0285, 'lon': 105.8542, 'type': 'break'},
        ],
        'costing': 'auto',
        'units': 'kilometers',
        'language': 'vi-VN',
        'directions_options': {'units': 'kilometers'},
    }
    r = requests.post(ROUTE_URL, json=payload, timeout=30)
    r.raise_for_status()
    result = r.json()
    trip = result.get('trip') or {}
    summary = trip.get('summary') or {}
    compact = {
        'status': trip.get('status'),
        'status_message': trip.get('status_message'),
        'length_km': summary.get('length'),
        'time_s': summary.get('time'),
        'legs': len(trip.get('legs') or []),
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2), flush=True)
    out = ROOT / 'out' / 'valhalla'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'route_test_after_admin_fix.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    return result


def main() -> int:
    print('=' * 60)
    print('Hanoi Valhalla Admin Fix v0.6.1')
    print('- NO OSM download')
    print('- admins.sqlite from full Vietnam PBF')
    print('- routing graph remains Hanoi-only')
    print('- rebuilds Hanoi tiles so admin metadata is applied')
    print('=' * 60, flush=True)

    try:
        for path in [VIETNAM_PBF, HANOI_PBF, CONFIG]:
            if not path.exists():
                raise FileNotFoundError(f'Missing required file: {path}')

        stop_service()

        print('[STEP] Rebuild admin database from vietnam-latest.osm.pbf ...', flush=True)
        if ADMINS.exists():
            ADMINS.unlink()
        docker_tool(['valhalla_build_admins', '-c', '/custom_files/valhalla.json', '/osm/vietnam-latest.osm.pbf'])
        count = admin_count()
        print(f'[INFO] admins.sqlite areas: {count}', flush=True)
        if count <= 0:
            raise RuntimeError('Admin database still has zero admin areas; do not rebuild tiles with it.')

        print('[STEP] Remove Hanoi graph outputs only ...', flush=True)
        clean_graph_only()

        print('[STEP] Rebuild Hanoi routing tiles using full admin DB ...', flush=True)
        docker_tool(['valhalla_build_tiles', '-c', '/custom_files/valhalla.json', '/osm/hanoi-pilot.osm.pbf'])

        print('[STEP] Rebuild tile extract ...', flush=True)
        docker_tool(['valhalla_build_extract', '-c', '/custom_files/valhalla.json', '-v'])
        if not TILE_TAR.exists():
            raise RuntimeError('Missing valhalla_tiles.tar after rebuild')
        print(f'[OK] Tile extract: {TILE_TAR.stat().st_size / 1024 / 1024:.1f} MiB', flush=True)

        print('[STEP] Restart Valhalla and smoke-test route ...', flush=True)
        start_service()
        status = wait_health()
        out = ROOT / 'out' / 'valhalla'
        out.mkdir(parents=True, exist_ok=True)
        (out / 'status_after_admin_fix.json').write_text(
            json.dumps(status, ensure_ascii=False, indent=2), encoding='utf-8'
        )
        smoke_route()

        print('[OK] Admin-aware Hanoi Valhalla graph is ready on http://127.0.0.1:8002', flush=True)
        return 0
    except subprocess.CalledProcessError as exc:
        print(f'\n[ERROR] command exited with code {exc.returncode}', file=sys.stderr)
        return exc.returncode or 1
    except Exception as exc:
        print(f'\n[ERROR] {type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
