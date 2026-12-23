"""Mountain-road warnings worked out from the road shape and the ground height: sharp bends, winding stretches, long descents.

Nobody has mapped these signs, so they are computed. Heights come from scripts/get_elevation.py.
"""
from __future__ import annotations

import io
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

import numpy as np

from app.region import BBOX

DEM = Path(__file__).resolve().parents[1] / "data" / "dem" / "north.npy"
CURVE, STEEP = 10, 11  # kind numbers, as in Hazard.java
STEP = 10.0  # metres between samples
SHARP_DEG, SHARP_M = 75, 60  # a bend that turns this far within this distance, radius about 45 m or less
STEEP_GRADE, STEEP_M = 0.07, 600
BUILT_UP = 60  # road pieces in a 500 m square; above this it is a town, where every corner is a bend
BRIDGE, TUNNEL, ROUNDABOUT = 1, 2, 4


def _heights(dem, lon, lat):
    x, y = (lon / 1e6 - BBOX[0]) * 3600 - 0.5, (BBOX[3] - lat / 1e6) * 3600 - 0.5
    c, r = np.clip(x.astype(int), 0, dem.shape[1] - 2), np.clip(y.astype(int), 0, dem.shape[0] - 2)
    fx, fy = np.clip(x - c, 0, 1), np.clip(y - r, 0, 1)
    return ((dem[r, c] * (1 - fx) + dem[r, c + 1] * fx) * (1 - fy) + (dem[r + 1, c] * (1 - fx) + dem[r + 1, c + 1] * fx) * fy) / 10


def _chains(segs, lon, lat, cls, flags, names, modes):
    """Join road pieces into long roads: at each node a piece goes on into the one that is straightest ahead."""
    ok = np.flatnonzero((cls[segs[:, 2]] >= 1) & (cls[segs[:, 2]] <= 5) & ((flags[segs[:, 2]] & ROUNDABOUT) == 0) & ((modes[:, 0] | modes[:, 1]) & 3 > 0))
    at = defaultdict(list)
    for s in ok.tolist():
        at[int(segs[s, 0])].append((s, 0))
        at[int(segs[s, 1])].append((s, 1))

    def away(s, end):  # direction leaving the node along this piece
        o, n = int(segs[s, 4]), int(segs[s, 5])
        i, j = (o, o + 1) if end == 0 else (o + n - 1, o + n - 2)
        return math.atan2(int(lat[j]) - int(lat[i]), (int(lon[j]) - int(lon[i])) * math.cos(math.radians(lat[i] / 1e6)))
    partner = {}
    for ends in at.values():
        if len(ends) < 2:
            continue
        best = {}
        for a in ends:
            for b in ends:
                if a == b or a[0] == b[0]:
                    continue
                into = modes[a[0], 0 if a[1] == 1 else 1] & modes[b[0], 0 if b[1] == 0 else 1] & 3
                back = modes[b[0], 0 if b[1] == 1 else 1] & modes[a[0], 0 if a[1] == 0 else 1] & 3
                if not (into or back):
                    continue
                bend = abs((away(*a) - away(*b) + math.pi * 2) % (math.pi * 2) - math.pi)  # 0 = straight on
                if len(ends) > 2 and bend > 1.3:
                    continue
                name_a, name_b = names[segs[a[0], 2]], names[segs[b[0], 2]]
                score = bend + (0 if name_a == name_b and name_a else 2) + 0.3 * abs(int(cls[segs[a[0], 2]]) - int(cls[segs[b[0], 2]]))
                if a not in best or score < best[a][0]:
                    best[a] = (score, b)
        for a, (_, b) in best.items():
            if best.get(b, (0, None))[1] == a:
                partner[a] = b
    used = set()
    for s0 in ok.tolist():
        if s0 in used:
            continue
        s, end, seen = s0, 0, {s0}  # walk back to the start of this road
        while (p := partner.get((s, end))) and p[0] not in seen:
            s, end = p[0], 1 - p[1]
            seen.add(s)
        chain, enter = [], end
        while s not in used:
            used.add(s)
            chain.append((s, enter == 0))
            p = partner.get((s, 1 - enter))
            if not p:
                break
            s, enter = p
        yield chain


def warnings(segs, lon, lat, walked, cls, flags, names, modes, density, grid) -> list[tuple]:
    dem = np.load(DEM, mmap_mode="r")
    min_lon, min_lat, cell = grid
    small = cls[segs[:, 2]] <= 6
    joins = np.bincount(segs[small, :2].ravel(), minlength=int(segs[:, :2].max()) + 1)
    out = []
    for chain in _chains(segs, lon, lat, cls, flags, names, modes):
        idx, dist, solid, node_d, fwd, bwd, seg_start = [], [], [], [], [], [], []
        d = 0.0
        for s, forward in chain:
            o, n = int(segs[s, 4]), int(segs[s, 5])
            pts = np.arange(o, o + n) if forward else np.arange(o + n - 1, o - 1, -1)
            idx.append(pts)
            dist.append(d + np.abs(walked[pts] - walked[pts[0]]))
            solid.append(np.full(n, (flags[segs[s, 2]] & (BRIDGE | TUNNEL)) == 0))
            seg_start.append(d)
            fwd.append(modes[s, 0 if forward else 1] & 3)
            bwd.append(modes[s, 1 if forward else 0] & 3)
            if joins[segs[s, 0 if forward else 1]] > 2:
                node_d.append(d)
            d = float(dist[-1][-1])
        if joins[segs[chain[-1][0], 1 if chain[-1][1] else 0]] > 2:
            node_d.append(d)
        if d < 150:
            continue
        idx, dist, solid = np.concatenate(idx), np.concatenate(dist), np.concatenate(solid)
        at = np.arange(0, d, STEP)
        la, lo = np.interp(at, dist, lat[idx]), np.interp(at, dist, lon[idx])
        k = math.cos(math.radians(la[0] / 1e6))
        x, y = lo * 0.11131949 * k, la * 0.110946
        rows = np.clip(((la - min_lat) // cell).astype(int), 0, density.shape[0] - 1)
        cols = np.clip(((lo - min_lon) // cell).astype(int), 0, density.shape[1] - 1)
        town = density[rows, cols] > BUILT_UP
        z = _heights(dem, lo, la)
        firm = solid[np.clip(np.searchsorted(dist, at, side="right"), 0, len(solid) - 1)]
        if firm.any():
            z = np.interp(at, at[firm], z[firm])
        kind = cls[segs[chain[0][0], 2]]
        part = lambda m: int(np.clip(np.searchsorted(seg_start, m, side="right") - 1, 0, len(chain) - 1))  # noqa: E731, B023

        def emit(m_fwd, m_bwd, what, value, note):
            for m, way, allowed in ((m_fwd, 1, fwd), (m_bwd, -1, bwd)):
                if m is None or not allowed[part(m)]:
                    continue
                # Bends are marked 40 m early, where the road is still straight: on the bend itself both directions look alike.
                i = int(np.clip(round((m - (40 * way if what == CURVE else 0)) / STEP), 0, len(at) - 1))
                a, b = max(0, i - 1), min(len(at) - 1, i + 1)
                bearing = math.degrees(math.atan2((x[b] - x[a]) * way, (y[b] - y[a]) * way)) % 360
                out.append((la[i] / 1e6, lo[i] / 1e6, what, value, note, int(bearing) % 360))

        # Sharp bends
        half = int(SHARP_M / STEP / 2)
        if len(at) > 2 * half + 2 and (kind <= 4 or z.max() - z.min() > 25):
            head = np.unwrap(np.arctan2(np.diff(x), np.diff(y)))
            turn = np.zeros(len(at))
            turn[half:len(head) - half] = np.abs(head[2 * half:] - head[:-2 * half])
            sharp = (turn > math.radians(SHARP_DEG)) & ~town
            for n in node_d:
                sharp[max(0, int((n - 25) / STEP)):int((n + 25) / STEP) + 1] = False
            bends, i = [], 0
            hits = np.flatnonzero(sharp)
            while i < len(hits):
                j = i
                while j + 1 < len(hits) and hits[j + 1] - hits[j] <= 2:
                    j += 1
                bends.append(float(at[hits[i] + int(np.argmax(turn[hits[i]:hits[j] + 1]))]))
                i = j + 1
            i = 0
            while i < len(bends):
                j = i
                while j + 1 < len(bends) and bends[j + 1] - bends[j] < 600 and bends[j + 1] - bends[i] < 5000:
                    j += 1
                if j - i >= 2:
                    emit(bends[i], bends[j], CURVE, j - i + 1, f"{max(0.1, (bends[j] - bends[i]) / 1000):.1f}")
                else:
                    for b in bends[i:j + 1] if kind <= 4 else ():  # village roads turn sharply everywhere
                        emit(b, b, CURVE, 1, "")
                i = j + 1

        # Long descents. Heights are 30 m averages, so only the trend over 400 m counts.
        if d >= STEEP_M and z.max() - z.min() > STEEP_M * STEEP_GRADE:
            kernel = np.exp(-0.5 * (np.arange(-18, 19) / 6) ** 2)
            smooth = np.convolve(np.pad(z, 18, mode="edge"), kernel / kernel.sum(), mode="valid")
            w = 20
            grade = np.zeros(len(at))
            if len(at) > 2 * w:
                grade[w:-w] = (smooth[2 * w:] - smooth[:-2 * w]) / (2 * w * STEP)
            for sign in (-1, 1):
                hits = np.flatnonzero(grade * sign > STEEP_GRADE)
                i = 0
                while i < len(hits):
                    j = i
                    while j + 1 < len(hits) and hits[j + 1] - hits[j] <= 20:
                        j += 1
                    a, b = int(hits[i]), int(hits[j])
                    long = (b - a) * STEP
                    drop = abs(smooth[b] - smooth[a])
                    if long >= STEEP_M and drop / long > STEEP_GRADE * 0.85:
                        note, value = f"{long / 1000:.1f}", round(100 * drop / long)
                        emit(at[a] if sign < 0 else None, at[b] if sign > 0 else None, STEEP, value, note)
                    i = j + 1
    return out


def build_dem_tiles(target: Path, zooms: tuple[int, int]) -> int:
    """Ground heights as picture tiles (Terrarium colours) for the mountain shading."""
    from PIL import Image
    dem = np.load(DEM, mmap_mode="r")
    db = sqlite3.connect(target)
    db.executescript("CREATE TABLE metadata(name text, value text);"
                     "CREATE TABLE tiles(zoom_level integer, tile_column integer, tile_row integer, tile_data blob);")
    db.executemany("INSERT INTO metadata VALUES(?,?)", {"name": "Height", "format": "png", "minzoom": str(zooms[0]), "maxzoom": str(zooms[1]),
                                                        "type": "baselayer", "bounds": ",".join(map(str, BBOX))}.items())
    count = 0
    w, s, e, n = BBOX
    for z in range(zooms[1], zooms[0] - 1, -1):
        size = 2 ** z
        shrink = max(1, int(360 / size / 256 * 3600 // 2))  # average first, so far-out views are not noisy
        a = dem[:dem.shape[0] // shrink * shrink, :dem.shape[1] // shrink * shrink]
        a = np.stack([np.asarray(a[i:i + shrink], np.float32).mean(0) for i in range(0, a.shape[0], shrink)]).reshape(-1, a.shape[1] // shrink, shrink).mean(2)
        per = 3600 / shrink
        tx = lambda v: int((v + 180) / 360 * size)  # noqa: E731, B023
        ty = lambda v: int((1 - math.asinh(math.tan(math.radians(v))) / math.pi) / 2 * size)  # noqa: E731, B023
        for ty_ in range(ty(n), ty(s) + 1):
            for tx_ in range(tx(w), tx(e) + 1):
                px = (np.arange(256) + 0.5) / 256
                lon = (tx_ + px) / size * 360 - 180
                lat = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * (ty_ + px) / size))))
                c, r = ((lon - w) * per).astype(int), ((n - lat) * per).astype(int)
                inside = (r[:, None] >= 0) & (r[:, None] < a.shape[0]) & (c[None] >= 0) & (c[None] < a.shape[1])
                v = np.where(inside, a[np.clip(r, 0, a.shape[0] - 1)][:, np.clip(c, 0, a.shape[1] - 1)] / 10, 0)
                v = np.rint(np.maximum(v, 0)).astype(np.int32) + 32768
                png = io.BytesIO()
                Image.fromarray(np.dstack((v >> 8, v & 255, np.zeros_like(v))).astype(np.uint8)).save(png, "PNG", optimize=True)
                db.execute("INSERT INTO tiles VALUES(?,?,?,?)", (z, tx_, size - 1 - ty_, png.getvalue()))
                count += 1
    db.execute("CREATE UNIQUE INDEX tile_index ON tiles(zoom_level, tile_column, tile_row)")
    db.commit()
    db.close()
    return count
