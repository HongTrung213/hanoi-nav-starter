"""Low-emission zones: the phone engine and the web API must apply the same rules, and trips must go round a closed zone."""
from __future__ import annotations

import glob
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import low_emission as z  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
JAVAC = os.getenv("JAVAC") or next(iter(glob.glob(r"C:\Program Files\JetBrains\*\jbr\bin\javac.exe")), "javac")
OUT = ROOT / "data" / "work" / "zone_classes"
OUT.mkdir(parents=True, exist_ok=True)
src = glob.glob(str(ROOT / "android/app/src/main/java/com/hanoiselfnav/nav/*.java")) + [str(ROOT / "scripts/nav_check/com/hanoiselfnav/nav/ZoneCheck.java")]
subprocess.run([JAVAC, "-encoding", "UTF-8", "--release", "11", "-d", str(OUT), *src], check=True)


def java(lines: list[str]) -> list[str]:
    r = subprocess.run([JAVAC.replace("javac", "java"), "-Xmx600m", "-Dfile.encoding=UTF-8", "-cp", str(OUT), "com.hanoiselfnav.nav.ZoneCheck",
                        str(ROOT / "data/pack/hanoi.nav"), str(ROOT / "android/app/src/north/assets/low_emission.txt")],
                       input="\n".join(lines), capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def at(text: str) -> datetime:
    return datetime.fromisoformat(text + "+07:00")


FRI_1859, FRI_19, MON, Y27, Y27_END, Y28 = map(at, ("2026-12-25T18:59", "2026-12-25T19:00", "2026-12-28T20:00", "2027-01-05T09:00", "2027-12-31T23:59", "2028-01-01T00:00"))
names = [v for g in z.DATA["vehicles"].values() for v, _ in g]
cases = [(i, v, t) for i in z.ZONES for v in names for t in (FRI_1859, FRI_19, MON, Y27, Y27_END, Y28)]
TRIPS = {  # name: mode, vehicle, time, from, to, must the zone be entered
    "ride-hailing rider across the old quarter, 2027": (2, "moto_app", Y27, 21.0190, 105.8420, 21.0440, 105.8480, False),
    "private rider, same trip": (2, "moto", Y27, 21.0190, 105.8420, 21.0440, 105.8480, None),
    "electric rider, same trip": (2, "moto_ev", Y27, 21.0190, 105.8420, 21.0440, 105.8480, None),
    "old car across, 2027": (1, "car_old", Y27, 21.0100, 105.8500, 21.0455, 105.8440, False),
    "ride-hailing rider to a house inside": (2, "moto_app", Y27, 21.0100, 105.8400, 21.0330, 105.8480, True),
    "Friday 19:00 past Hoàn Kiếm lake": (2, "moto", FRI_19, 21.0240, 105.8490, 21.0370, 105.8500, False),
    "Monday 20:00, same trip": (2, "moto", MON, 21.0240, 105.8490, 21.0370, 105.8500, None),
    "Bắc Ninh to Thanh Xuân, old car, 2027": (1, "car_old", Y27, 21.1861, 106.0763, 20.9950, 105.8100, False),
}
mode_names = {2: "motorcycle", 1: "car"}
got = java([f"rule {i} {v} {int(t.timestamp() * 1000)}" for i, v, t in cases]
           + [f"trip {m} {v} {int(t.timestamp() * 1000)} {a} {b} {c} {d}" for m, v, t, a, b, c, d, _ in TRIPS.values()])
for (i, v, t), text in zip(cases, got):
    r = z.rule(i, v, t)
    assert text == (r["text"] if r else "null"), (i, v, t, text, r)
assert z.rule("1", "moto", FRI_19) and not z.rule("1", "moto", FRI_1859) and not z.rule("1", "moto", MON)
assert z.rule("3", "moto_app", Y27) and z.rule("3", "moto_app", Y27_END) and not z.rule("3", "moto_app", MON) and not z.rule("3", "moto", Y27)
assert z.rule("ring1", "moto_old", Y28) and not z.rule("ring1", "moto_ev", Y28) and not z.rule("ring1", "moto_old", Y27_END)
print(f"[OK] {len(cases)} rule cases, phone and web agree")

api = None
if "--web" in sys.argv:
    from app.nav_api import RouteRequest, _build_navigation_route  # noqa: E402
    api = _build_navigation_route
for (name, (m, v, t, a, b, c, d, enter)), row in zip(TRIPS.items(), got[len(cases):]):
    shut, plain, plain_in, length, inside, said, free = row.split("\t")
    text = f"phone {float(plain) / 1000:.1f} km with {plain_in} m inside, now {float(length) / 1000:.1f} km with {inside} m inside, says {said}, no destination {free}"
    if enter is None:
        assert plain == length and said == "[]" and free == "[]", (name, row)
    else:
        assert (float(inside) > 60) == enter, (name, row)
        assert (said != "[]") == enter, (name, row)
    if api:
        r, _ = api(RouteRequest(origin={"lat": a, "lon": b}, destination={"lat": c, "lon": d}, mode=mode_names[m], vehicle=v, depart_at=t))
        assert bool(r["low_emission"]["entered"]) == bool(enter), (name, r["low_emission"])
        text += f"; web {r['summary']['distance_m'] / 1000:.1f} km"
    print(f"[OK] {name}: {text}")
