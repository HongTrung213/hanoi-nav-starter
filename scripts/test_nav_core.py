"""Check the phone routing engine on this PC: lane rules, trips in Hanoi and between provinces against Valhalla, simulated driving.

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
from app.region import CENTER, ID, PACK  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
JAVAC = os.getenv("JAVAC") or next(iter(glob.glob(r"C:\Program Files\JetBrains\*\jbr\bin\javac.exe")), "javac")
JAVA, OUT = JAVAC.replace("javac", "java"), ROOT / "data" / "work" / "classes"


def java(args: list[str], stdin: str) -> list[str]:
    r = subprocess.run([JAVA, "-Xmx400m", "-Dfile.encoding=UTF-8", "-cp", str(OUT), "com.hanoiselfnav.nav.NavCheck", *args],
                       input=stdin, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(r.stderr)
    return r.stdout.splitlines()


OUT.mkdir(parents=True, exist_ok=True)
src = glob.glob(str(ROOT / "android/app/src/main/java/com/hanoiselfnav/nav/*.java")) + glob.glob(str(ROOT / "scripts/nav_check/com/hanoiselfnav/nav/*.java"))
subprocess.run([JAVAC, "-encoding", "UTF-8", "--release", "11", "-d", str(OUT), *src], check=True)

if len(sys.argv) == 6:  # one trip in detail: mode lat lon lat lon
    print("\n".join(java([str(PACK / "hanoi.nav"), "v"], " ".join(sys.argv[1:]))))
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

TOWNS = {"Hà Nội": (21.0285, 105.8542), "Hải Phòng": (20.8580, 106.6838), "Hạ Long": (20.9517, 107.0800), "Móng Cái": (21.5250, 107.9650),
         "Bắc Ninh": (21.1861, 106.0763), "Bắc Giang": (21.2731, 106.1946), "Lạng Sơn": (21.8530, 106.7610), "Cao Bằng": (22.6657, 106.2577),
         "Bắc Kạn": (22.1470, 105.8348), "Thái Nguyên": (21.5942, 105.8480), "Tuyên Quang": (21.8230, 105.2140), "Hà Giang": (22.8233, 104.9836),
         "Đồng Văn": (23.2780, 105.3620), "Lào Cai": (22.4850, 103.9700), "Sa Pa": (22.3360, 103.8440), "Yên Bái": (21.7050, 104.8750),
         "Lai Châu": (22.3860, 103.4600), "Điện Biên Phủ": (21.3860, 103.0170), "Sơn La": (21.3270, 103.9140), "Mộc Châu": (20.8470, 104.6400),
         "Hòa Bình": (20.8170, 105.3380), "Việt Trì": (21.3220, 105.4020), "Vĩnh Yên": (21.3080, 105.6040), "Phủ Lý": (20.5410, 105.9130),
         "Nam Định": (20.4200, 106.1680), "Thái Bình": (20.4460, 106.3420), "Hưng Yên": (20.6460, 106.0510), "Hải Dương": (20.9370, 106.3140),
         "Ninh Bình": (20.2540, 105.9750), "Thanh Hóa": (19.8070, 105.7760)}

if ID == "south":
    TOWNS = {"TP Hồ Chí Minh": (10.7769, 106.7009), "Vũng Tàu": (10.3460, 107.0843), "Biên Hòa": (10.9574, 106.8427), "Đồng Xoài": (11.5350, 106.8900),
             "Tây Ninh": (11.3100, 106.0980), "Mỹ Tho": (10.3600, 106.3600), "Bến Tre": (10.2415, 106.3759), "Vĩnh Long": (10.2530, 105.9720),
             "Trà Vinh": (9.9340, 106.3450), "Cần Thơ": (10.0340, 105.7880), "Sóc Trăng": (9.6030, 105.9740), "Bạc Liêu": (9.2850, 105.7240),
             "Cà Mau": (9.1770, 105.1520), "Đất Mũi": (8.6110, 104.7250), "Long Xuyên": (10.3860, 105.4390), "Châu Đốc": (10.7060, 105.1180),
             "Rạch Giá": (10.0120, 105.0810), "Hà Tiên": (10.3830, 104.4880), "Phan Thiết": (10.9290, 108.1020), "Bảo Lộc": (11.5480, 107.8070),
             "Đà Lạt": (11.9400, 108.4380), "Gia Nghĩa": (11.9980, 107.6900), "Buôn Ma Thuột": (12.6800, 108.0440), "Phan Rang": (11.5650, 108.9890),
             "Nha Trang": (12.2450, 109.1920)}


def valhalla(t):
    r = requests.post("http://127.0.0.1:8002/route", timeout=60, json={
        "locations": [{"lat": t[1], "lon": t[2]}, {"lat": t[3], "lon": t[4]}],
        "costing": "auto" if t[0] == 1 else "motorcycle", "units": "kilometers"})
    return r.json()["trip"]["summary"] if r.ok else None


def compare(title: str, trips: list, names: list | None = None) -> None:
    mine = [x.split("\t") for x in java([str(PACK / "hanoi.nav")], "\n".join(" ".join(map(str, t)) for t in trips))]
    print(f"\n== {title}")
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
        print("  longest detour:", names[trips.index(t)] if names else t, round(float(m[1]) / 1000), "km, Valhalla", round(v["length"]))
    assert not bad and len(ok) > len(trips) * 0.93 and 0.95 < st.median(ratio) < 1.05, "engine check failed"


rnd = random.Random(5)
trips = []
for i in range(150):
    s = 0.05 if i % 3 else 0.2
    a, b = ((CENTER[0] + rnd.uniform(-s, s), CENTER[1] - 0.02 + rnd.uniform(-s, s)) for _ in range(2))
    trips.append((1 if i % 2 else 2, *a, *b))
compare("In the city", trips)
pairs = [(a, b) for a in TOWNS for b in TOWNS if a != b]
picked = rnd.sample(pairs, 80)
compare("Between provinces", [(1 if i % 2 else 2, *TOWNS[a], *TOWNS[b]) for i, (a, b) in enumerate(picked)], picked)
known = {("Hà Nội", "Hải Phòng"): 1.8, ("Hà Nội", "Hạ Long"): 2.5, ("Hà Nội", "Lạng Sơn"): 2.8, ("Hà Nội", "Sa Pa"): 5.5, ("Hà Nội", "Hà Giang"): 6.2,
         ("Hà Giang", "Đồng Văn"): 4, ("Hà Nội", "Sơn La"): 6.5, ("Hà Nội", "Điện Biên Phủ"): 10, ("Hà Nội", "Ninh Bình"): 1.8, ("Hà Nội", "Cao Bằng"): 5.5}
if ID == "south":
    S = "TP Hồ Chí Minh"
    known = {(S, "Vũng Tàu"): 2, (S, "Cần Thơ"): 3, (S, "Đà Lạt"): 6.5, (S, "Phan Thiết"): 2.7, (S, "Nha Trang"): 6, (S, "Cà Mau"): 6.5, (S, "Buôn Ma Thuột"): 7.5,
             (S, "Tây Ninh"): 2.2, (S, "Mỹ Tho"): 1.4, ("Đà Lạt", "Nha Trang"): 3}
out = java([str(PACK / "hanoi.nav")], "\n".join(" ".join(map(str, (1, *TOWNS[a], *TOWNS[b]))) for a, b in known))
print("\nhours by car, ours against the usual driving time (rough, from memory):")
for (a, b), row in zip(known, out):
    m = row.split("\t")
    print(f"  {a} - {b}: {float(m[1]) / 1000:.0f} km, {float(m[2]) / 3600:.1f} h against {known[a, b]} h")
print("[OK] phone engine")
