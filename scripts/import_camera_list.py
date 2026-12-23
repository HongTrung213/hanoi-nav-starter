"""Rewrite the police part of seed/cameras_hanoi.txt and seed/cameras_gps.csv from the open muoi-data set.

Usage: python scripts/import_camera_list.py <folder with a clone of github.com/XuanNguyen03513/muoi-data>
"""
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "seed" / "cameras_hanoi.txt"
HEAD = """# Ngã tư có camera phạt nguội. Mỗi cặp: đường|đường
# [A] Đợt 1: đang hoạt động, app báo "có camera". [B] Một nguồn hoặc đợt 2 (dự kiến dùng từ 7/2026): app báo "có thể có camera". [C] Chỉ vẽ mờ trên bản đồ.
# Nguồn chính: danh sách của Công an TP Hà Nội đăng trên báo Tiền Phong 02/04/2026, lấy từ bản chép tay trong github.com/XuanNguyen03513/muoi-data.
# Bản gốc là ảnh chụp bảng nên có thể sai chính tả. Nguồn phụ: tracuuphatnguoi.net (1/2026), phucbinh.com.vn (7/4/2026), huviron.com.vn (15/8/2024).
"""


def key(a: str, b: str) -> frozenset:
    def norm(s):
        s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
        s = "".join(c for c in s if not unicodedata.combining(c))
        return re.sub(r"^(duong|pho|p\.|d\.)\s+", "", s.strip()).replace("y", "i")
    return frozenset((norm(a), norm(b)))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    src = Path(sys.argv[1])
    levels = {"A": {}, "B": {}, "C": {}}
    with open(src / "nguon" / "cong_an_ha_noi.csv", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            a, b = (re.sub(r"[|;\s]+", " ", r[k]).strip() for k in ("duong_a", "duong_b"))
            if a and b:
                levels["A" if r["nguon"] == "cong_an" else "B"].setdefault(key(a, b), f"{a}|{b}")
    level = "C"
    for row in SEED.read_text(encoding="utf-8").splitlines():
        if row.startswith("["):
            level = row[1]
        elif row.strip() and not row.startswith("#"):
            for p in row.split(";"):
                k = key(*p.strip().split("|"))
                if not any(k in v for v in levels.values()):
                    levels[level][k] = p.strip()
    for k in levels["A"]:
        levels["B"].pop(k, None)
    out = HEAD
    for name, pairs in levels.items():
        items = list(pairs.values())
        out += f"[{name}]\n" + "".join("; ".join(items[i:i + 20]) + "\n" for i in range(0, len(items), 20))
        print(name, len(items))
    SEED.write_text(out, encoding="utf-8", newline="\n")
    # Points with a position: junctions the police named outside Hanoi, and places where a notice recorded speeding.
    rows = []
    for folder in sorted((src / "du_lieu").iterdir()):
        if not (folder / "camera.json").exists():
            continue
        for c in json.loads((folder / "camera.json").read_text(encoding="utf-8"))["camera"]:
            names = {s["ten"] for s in c["nguon"]}
            if c["trang_thai"] != "hoat_dong" or names == {"osm"}:
                continue
            speed, police = c["loai"] == "toc_do", "cong_an" in names and c.get("tin_cay") == "cao"
            if folder.name == "ha-noi" and not speed:
                continue  # the junction list above already has these
            note = c["nguon"][0].get("ghi_chu") or "" if police else ""
            rows.append([c["lat"], c["lon"], "speed" if speed else "junction", 0 if speed else 2 if police else 1, note,
                         ("danh sách công an" if police else "kiemtraphatnguoi.com") + " qua muoi-data"])
    with open(ROOT / "seed" / "cameras_gps.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["lat", "lon", "kind", "value", "note", "source"])
        w.writerows(rows)
    print("points with a position", len(rows))


main()
