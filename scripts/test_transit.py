"""Bus and metro trips: the phone and the web must find the same ones, and every trip must be possible."""
from __future__ import annotations

import glob
import os
import random
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.region import ID  # noqa: E402
from app.transit import FILE, metres, network  # noqa: E402

CITIES = {"north": [(21.03, 105.82, 0.07, 150), (20.86, 106.68, 0.04, 25), (21.18, 106.07, 0.03, 15), (21.31, 105.60, 0.04, 10)],
          "south": [(10.79, 106.68, 0.07, 150), (10.97, 106.68, 0.04, 15), (10.95, 106.84, 0.04, 20), (10.04, 105.76, 0.03, 15)]}[ID]


def questions() -> list[tuple]:
    r = random.Random(7)
    out = []
    for lat, lon, size, n in CITIES:
        out += [(round(r.gauss(lat, size / 2), 5), round(r.gauss(lon, size / 2), 5), round(r.gauss(lat, size / 2), 5), round(r.gauss(lon, size / 2), 5),
                 r.choice((390, 480, 720, 1050, 1230, 1320, 180)), int(r.random() < 0.3)) for _ in range(n)]
    return out


def answer(q: tuple) -> tuple[str, list[str]]:
    trips, wrong = network().plan(*q[:5], bool(q[5])), []
    text = []
    for t in trips:
        parts = [f"{t['minutes']:.0f}/{t['fare']}"]
        if abs(sum(x["minutes"] + x.get("wait", 0) for x in t["legs"]) - t["minutes"]) > 1:
            wrong.append("the parts do not add up")
        for x in t["legs"]:
            parts.append("w" if x["kind"] == "walk" else ("m" if x["kind"] == "metro" else "b") + ",".join(sorted(x["refs"])) + f"x{x['stops']}")
            if x["kind"] != "walk":
                direct = metres(*x["shape"][0], *x["shape"][-1])
                speed = direct / 1000 / (x["minutes"] / 60)
                if speed > (50 if x["kind"] == "metro" else 32):
                    wrong.append(f"{x['refs']} would go {speed:.0f} km/h")
                if x["metres"] < direct * 0.85 - 100:
                    wrong.append(f"{x['refs']} is shorter than a straight line")
        text.append(" ".join(parts))
    return "|".join(text), [f"{q}: {w}" for w in wrong]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    javac = os.getenv("JAVAC") or next(iter(glob.glob(r"C:\Program Files\JetBrains\*\jbr\bin\javac.exe")), "javac")
    work = ROOT / "data" / "work" / "transit_classes"
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run([javac, "-encoding", "UTF-8", "--release", "11", "-d", str(work), str(ROOT / "android/app/src/main/java/com/hanoiselfnav/nav/Transit.java"),
                    str(ROOT / "scripts/nav_check/com/hanoiselfnav/nav/TransitCheck.java")], check=True)
    qs = questions()
    ask = work / "questions.txt"
    ask.write_text("\n".join(" ".join(map(str, q)) for q in qs), encoding="utf-8")
    phone = subprocess.Popen([javac.replace("javac", "java"), "-Xmx300m", "-cp", str(work), "com.hanoiselfnav.nav.TransitCheck", str(FILE), str(ask)], stdout=subprocess.PIPE)
    with ProcessPoolExecutor(6) as pool:
        web = list(pool.map(answer, qs, chunksize=5))
    java = [re.sub(r"p\d+(?= |\||$)", "", x) for x in phone.communicate()[0].decode("utf-8").splitlines()]
    differ = [(q, a, b) for q, (a, _), b in zip(qs, web, java) if a != b]
    wrong = [w for _, ws in web for w in ws]
    print(f"{len(qs)} questions, {sum(bool(a) for a, _ in web)} with a trip; phone and web differ on {len(differ)}; {len(wrong)} impossible trips")
    for x in differ[:4]:
        print(*x, sep="\n   ")
    print("\n".join(wrong[:8]))
    assert len(java) == len(qs) and not wrong and len(differ) <= len(qs) * 0.02
    print("[OK] bus and metro trips")


if __name__ == "__main__":
    main()
