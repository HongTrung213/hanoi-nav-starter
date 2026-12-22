"""Check the phone routing engine on this PC: lane rules, 150 trips against Valhalla, simulated driving.

Needs Valhalla running, data/pack built, and a JDK 11+ (JAVAC, or the one inside PyCharm).
"""
from __future__ import annotations

import glob
import json
import os
import random
import statistics as st
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import roads  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
JAVAC = os.getenv("JAVAC") or next(iter(glob.glob(r"C:\Program Files\JetBrains\*\jbr\bin\javac.exe")), "javac")
JAVA, OUT = JAVAC.replace("javac", "java"), ROOT / "data" / "work" / "classes"


def java(args: list[str], stdin: str) -> list[str]:
    r = subprocess.run([JAVA, "-Xmx256m", "-Dfile.encoding=UTF-8", "-cp", str(OUT), "com.hanoiselfnav.nav.NavCheck", *args],
                       input=stdin, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(r.stderr)
    return r.stdout.splitlines()


OUT.mkdir(parents=True, exist_ok=True)
src = glob.glob(str(ROOT / "android/app/src/main/java/com/hanoiselfnav/nav/*.java")) + glob.glob(str(ROOT / "scripts/nav_check/com/hanoiselfnav/nav/*.java"))
subprocess.run([JAVAC, "-encoding", "UTF-8", "--release", "11", "-d", str(OUT), *src], check=True)

if len(sys.argv) == 6:  # one trip in detail: mode lat lon lat lon
    print("\n".join(java([str(ROOT / "data/pack/hanoi.nav"), "v"], " ".join(sys.argv[1:]))))
    raise SystemExit

cases = [c for c in json.loads((ROOT / "seed/lane_cases.json").read_text(encoding="utf-8")) if c["pick"]]
rows = []
for c in cases:
    i = roads.lanes(c["tags"], c["forward"])
    rows.append(f"{'|'.join(i['turns'])}#{i['car']}#{i['moto']}\t{i['count']}\t{c['kind']}\t{int(c['moto'])}")
for c, i, got in zip(cases, [roads.lanes(c["tags"], c["forward"]) for c in cases], java(["lanes"], "\n".join(rows))):
    assert got.split("\t")[:2] == [c["pick"], c["source"]], (c, got)
    assert got.split("\t")[2] == roads.lane_text(*roads.recommend(i, c["kind"], c["moto"]), c["kind"]), (c, got)
print(f"[OK] lanes: {len(cases)} cases, Java and Python agree")

rnd = random.Random(5)
trips = []
for i in range(150):
    s = 0.05 if i % 3 else 0.2
    a, b = ((21.02 + rnd.uniform(-s, s), 105.83 + rnd.uniform(-s, s)) for _ in range(2))
    trips.append((1 if i % 2 else 2, *a, *b))
mine = [x.split("\t") for x in java([str(ROOT / "data/pack/hanoi.nav")], "\n".join(" ".join(map(str, t)) for t in trips))]


def valhalla(t):
    r = requests.post("http://127.0.0.1:8002/route", timeout=30, json={
        "locations": [{"lat": t[1], "lon": t[2]}, {"lat": t[3], "lon": t[4]}],
        "costing": "auto" if t[0] == 1 else "motorcycle", "units": "kilometers"})
    return r.json()["trip"]["summary"] if r.ok else None


with ThreadPoolExecutor(4) as pool:
    theirs = list(pool.map(valhalla, trips))
ok = [(t, m, v) for t, m, v in zip(trips, mine, theirs) if m[0] == "R" and v]
print(f"trips: {len(trips)}, both found {len(ok)}, only Valhalla {sum(m[0] != 'R' and v is not None for m, v in zip(mine, theirs))}, "
      f"only phone {sum(m[0] == 'R' and v is None for m, v in zip(mine, theirs))}")
ratio = sorted(float(m[1]) / 1000 / v["length"] for _, m, v in ok)
print(f"length phone/Valhalla: median {st.median(ratio):.3f}, 5% {ratio[len(ratio) // 20]:.2f}, 95% {ratio[-len(ratio) // 20]:.2f}, max {ratio[-1]:.2f}")
print(f"average km/h: phone {st.mean(float(m[1]) / float(m[2]) * 3.6 for _, m, _ in ok):.0f}, Valhalla {st.mean(v['length'] / v['time'] * 3600 for *_, v in ok):.0f}")
times = sorted(float(m[3]) for _, m, _ in ok)
print(f"search ms: median {st.median(times):.0f}, max {times[-1]:.0f}")
print(f"lanes on {sum(int(m[5]) for _, m, _ in ok)} of {sum(int(m[4]) for _, m, _ in ok)} maneuvers; warnings per trip {st.mean(int(m[6]) for _, m, _ in ok):.0f}; spoken per km {sum(int(m[10]) for _, m, _ in ok) / sum(float(m[1]) / 1000 for _, m, _ in ok):.1f}")
cams, seen = (sum(int(m[k]) for _, m, _ in ok) for k in (11, 12))
print(f"no destination set: {seen} of {cams} cameras on the way still shown, spoken per km {sum(int(m[13]) for _, m, _ in ok) / sum(float(m[1]) / 1000 for _, m, _ in ok):.1f}")
assert seen > cams * 0.85, "free driving misses cameras"
bad = [(t, m) for t, m, _ in ok if m[7] != "0" or m[8] != "true" or m[9] != "false"]
print(f"simulated drives with a false reroute, no arrival or a jump back: {len(bad)}")
for t, m in bad[:5]:
    print("  ", t, m)
worst = sorted(ok, key=lambda x: -float(x[1][1]) / x[2]["length"])[:4]
for t, m, v in worst:
    print("  longest detour:", t, m[1], v["length"])
assert not bad and len(ok) > 140 and 0.95 < st.median(ratio) < 1.05, "engine check failed"
print("[OK] phone engine")
