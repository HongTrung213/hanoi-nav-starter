from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.region import CENTER, PBF as PBF_NAME, VALHALLA_DIR as VAL_DIR  # noqa: E402

OSM_DIR = ROOT / "data" / "osm"
PBF = OSM_DIR / PBF_NAME
TILES_DIR = VAL_DIR / "valhalla_tiles"
CONFIG = VAL_DIR / "valhalla.json"
IMAGE = "ghcr.io/valhalla/valhalla:3.8.3"
STATUS_URL = "http://127.0.0.1:8002/status"
ROUTE_URL = "http://127.0.0.1:8002/route"


def run(cmd: list[str], *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    print("+ " + subprocess.list2cmdline(cmd), flush=True)
    return subprocess.run(
        cmd,
        cwd=ROOT,
        check=check,
        text=True,
        capture_output=capture,
    )


def mount_arg(source: Path, target: str, readonly: bool = False) -> str:
    opts = f"type=bind,source={source.resolve()},target={target}"
    if readonly:
        opts += ",readonly"
    return opts


def docker_tool(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess:
    return run(
        [
            "docker", "run", "--rm",
            "--mount", mount_arg(VAL_DIR, "/custom_files"),
            "--mount", mount_arg(OSM_DIR, "/osm", readonly=True),
            IMAGE,
            *command,
        ],
        capture=capture,
    )


def clean_build_outputs() -> None:
    for path in [
        TILES_DIR,
        VAL_DIR / "valhalla_tiles.tar",
        VAL_DIR / "admins.sqlite",
        VAL_DIR / "timezones.sqlite",
        VAL_DIR / ".file_hashes.txt",
    ]:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


def generate_config() -> None:
    result = docker_tool(
        [
            "valhalla_build_config",
            "--mjolnir-tile-dir", "/custom_files/valhalla_tiles",
            "--mjolnir-tile-extract", "/custom_files/valhalla_tiles.tar",
            "--mjolnir-timezone", "/custom_files/timezones.sqlite",
            "--mjolnir-admin", "/custom_files/admins.sqlite",
        ],
        capture=True,
    )
    text = result.stdout.strip()
    if not text.startswith("{"):
        raise RuntimeError("valhalla_build_config did not return JSON. stderr=" + result.stderr[-1000:])
    parsed = json.loads(text)
    CONFIG.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] Valhalla config: {CONFIG}", flush=True)


def build_graph(force: bool = False) -> None:
    if not PBF.exists():
        raise FileNotFoundError(
            f"Missing {PBF}. Run scripts\\RUN_NORTH.bat or RUN_SOUTH.bat first."
        )

    VAL_DIR.mkdir(parents=True, exist_ok=True)
    if force:
        print("[INFO] Force rebuild requested; removing previous Valhalla graph outputs.", flush=True)
        # A running service keeps the old graph file open, and Windows then blocks the new one.
        run(["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.valhalla.yml", "stop", "valhalla"], check=False)
        clean_build_outputs()

    run(["docker", "pull", IMAGE])

    # Reuse a finished graph unless the caller explicitly asks to rebuild it.
    tile_tar = VAL_DIR / "valhalla_tiles.tar"
    if CONFIG.exists() and tile_tar.exists() and not force:
        print("[INFO] Existing Valhalla graph detected; skipping graph rebuild.", flush=True)
        return

    print("[STEP] Generate Valhalla config ...", flush=True)
    generate_config()

    print("[STEP] Build timezone database ...", flush=True)
    docker_tool(["sh", "-lc", "valhalla_build_timezones > /custom_files/timezones.sqlite"])

    print("[STEP] Build admin database ...", flush=True)
    docker_tool(["valhalla_build_admins", "-c", "/custom_files/valhalla.json", f"/osm/{PBF_NAME}"])

    print(f"[STEP] Build routing tiles from {PBF_NAME} ...", flush=True)
    # Build inside the container and copy out one finished file: many threads writing tiles
    # straight to a Windows folder left cut-off tiles.
    docker_tool(["sh", "-ec",
                 "sed 's#/custom_files/valhalla_tiles#/tmp/valhalla_tiles#g' /custom_files/valhalla.json > /tmp/v.json; "
                 "valhalla_build_tiles -c /tmp/v.json /osm/" + PBF_NAME + "; "
                 "valhalla_build_extract -c /tmp/v.json -v; "
                 "cp /tmp/valhalla_tiles.tar /custom_files/valhalla_tiles.tar"])

    if not tile_tar.exists():
        raise RuntimeError("Valhalla build finished without valhalla_tiles.tar")
    print(f"[OK] Valhalla graph ready: {tile_tar} ({tile_tar.stat().st_size / 1024 / 1024:.1f} MiB)", flush=True)


def start_service() -> None:
    os.environ["VALHALLA_DIR"] = str(VAL_DIR)  # read by docker-compose.valhalla.yml: one area at a time
    run([
        "docker", "compose",
        "-f", "docker-compose.yml",
        "-f", "docker-compose.valhalla.yml",
        "up", "-d", "valhalla",
    ])


def wait_for_service(timeout_s: int = 90) -> dict:
    deadline = time.time() + timeout_s
    last_error = None
    while time.time() < deadline:
        try:
            response = requests.get(STATUS_URL, timeout=3)
            if response.ok:
                payload = response.json()
                print("[OK] Valhalla /status is healthy.", flush=True)
                return payload
            last_error = f"HTTP {response.status_code}: {response.text[:300]}"
        except Exception as exc:  # service may still be starting
            last_error = str(exc)
        time.sleep(2)
    raise RuntimeError(f"Valhalla did not become healthy within {timeout_s}s. Last error: {last_error}")


def test_route() -> dict:
    # From the north-west of the main city to its centre. Valhalla will snap to routable roads.
    payload = {
        "locations": [
            {"lat": CENTER[0] + 0.043, "lon": CENTER[1] - 0.08, "type": "break"},
            {"lat": CENTER[0], "lon": CENTER[1], "type": "break"},
        ],
        "costing": "auto",
        "units": "kilometers",
        "language": "vi-VN",
        "directions_options": {"units": "kilometers"},
    }
    response = requests.post(ROUTE_URL, json=payload, timeout=30)
    response.raise_for_status()
    result = response.json()
    trip = result.get("trip") or {}
    summary = trip.get("summary") or {}
    print(json.dumps({
        "status": trip.get("status"),
        "status_message": trip.get("status_message"),
        "length_km": summary.get("length"),
        "time_s": summary.get("time"),
        "legs": len(trip.get("legs") or []),
    }, ensure_ascii=False, indent=2), flush=True)
    out = ROOT / "out" / "valhalla"
    out.mkdir(parents=True, exist_ok=True)
    (out / "route_test.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Build/start/test Valhalla for Hanoi without Vietmap.")
    parser.add_argument("--force-rebuild", action="store_true", help="Delete and rebuild Valhalla graph outputs")
    parser.add_argument("--build-only", action="store_true", help="Build graph but do not start the HTTP service")
    args = parser.parse_args()

    print("=" * 60)
    print("Hanoi Valhalla Auto v0.6")
    print("- own stack: OSM + Valhalla")
    print("- reuses data/osm/" + PBF_NAME)
    print("- NO Vietnam download")
    print("- pinned Valhalla 3.8.3")
    print("=" * 60, flush=True)

    try:
        build_graph(force=args.force_rebuild)
        if args.build_only:
            return 0
        start_service()
        status = wait_for_service()
        out = ROOT / "out" / "valhalla"
        out.mkdir(parents=True, exist_ok=True)
        (out / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        test_route()
        print("[OK] Valhalla routing is ready on http://127.0.0.1:8002", flush=True)
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"\n[ERROR] command exited with code {exc.returncode}", file=sys.stderr)
        return exc.returncode or 1
    except Exception as exc:
        print(f"\n[ERROR] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
