#!/usr/bin/env python3
"""One-click bootstrap for the Timbus static collector.

Creates .venv, installs dependencies + Playwright Chromium, then runs the collector.
It can optionally load the normalized output into PostGIS when --load-db is supplied.
"""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(cmd, **kwargs):
    print("+", " ".join(map(str, cmd)))
    return subprocess.check_call([str(x) for x in cmd], cwd=ROOT, **kwargs)


def ensure_env():
    if not PY.exists():
        run([sys.executable, "-m", "venv", str(VENV)])
    marker = VENV / ".hanoi_nav_deps_v2"
    if not marker.exists():
        run([PY, "-m", "pip", "install", "--upgrade", "pip"])
        run([PY, "-m", "pip", "install", "-r", ROOT / "requirements.txt"])
        run([PY, "-m", "playwright", "install", "chromium"])
        marker.write_text("ok", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--load-db", action="store_true")
    ap.add_argument("--out", default="out/timbus")
    args = ap.parse_args()
    ensure_env()
    cmd = [PY, ROOT / "etl/timbus_auto_collect.py", "--out", args.out]
    if args.headed:
        cmd.append("--headed")
    rc = subprocess.call([str(x) for x in cmd], cwd=ROOT)
    if rc not in (0, 2):
        raise SystemExit(rc)
    # Validate every capture before it is allowed into the database.
    val_rc = subprocess.call([str(PY), str(ROOT / "etl/validate_timbus_output.py"), args.out], cwd=ROOT)
    if val_rc != 0:
        raise SystemExit(val_rc)
    if args.load_db:
        try:
            run(["docker", "compose", "up", "-d", "db"])
        except Exception:
            print("Docker could not be started automatically. Start PostgreSQL/PostGIS manually or run without --load-db.")
            raise
        run([PY, ROOT / "scripts/init_db.py"])
        run([PY, ROOT / "etl/load_timbus_postgis.py", args.out])
    print("\nDone. Output:", ROOT / args.out)
    print("Open summary.json to see route/stop counts.")
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
