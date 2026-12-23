"""Rewrite the road network for the phone: a third of the size, and roads that lie together are stored together.

The app reads the file in place, inside the APK. A trip touches roads all over the file, so with the plain layout the first
search read hundreds of megabytes from storage. Nodes are numbered along a Hilbert curve and segments follow their first node.
Layout (little endian, every section starts at a multiple of 8): see SECTIONS. Readers: RoadGraph.java and rust/navcore.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import numpy as np

SECTIONS = ("head", "nodeBase", "nodeDelta", "nodeFar", "firstBase", "firstOff", "inBase", "inOff", "inSeg", "seg", "len", "lenLong",
            "bearing", "geomOff", "geom", "attr", "strOff", "strings", "bans", "cellFirst", "cellItems", "hazards")


def hilbert(x: np.ndarray, y: np.ndarray, bits: int = 16) -> np.ndarray:
    x, y, d = x.astype(np.int64), y.astype(np.int64), np.zeros(len(x), np.int64)
    s = 1 << (bits - 1)
    while s:
        rx, ry = (x & s) > 0, (y & s) > 0
        d += s * s * ((3 * rx) ^ ry)
        flip = ~ry & rx
        x, y = np.where(flip, s * 2 - 1 - (x & (s * 2 - 1)), x & (s * 2 - 1)), np.where(flip, s * 2 - 1 - (y & (s * 2 - 1)), y & (s * 2 - 1))
        x, y = np.where(~ry, y, x), np.where(~ry, x, y)
        s >>= 1
    return d


def varints(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """LEB128 bytes of all values one after the other, and the size of each."""
    v = v.astype(np.uint64)
    size = np.ones(len(v), np.int64)
    for k in (7, 14, 21, 28):
        size += v >= (1 << k)
    out = np.zeros(int(size.sum()), np.uint8)
    at = np.cumsum(size) - size
    for k in range(5):
        on = size > k
        out[at[on] + k] = ((v[on] >> np.uint64(7 * k)) & np.uint64(127)).astype(np.uint8) | np.where(size[on] > k + 1, 128, 0).astype(np.uint8)
    return out, size


def zigzag(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.int64)
    return (v << 1) ^ (v >> 63)


def blocks(count: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where each node's list starts: one number per 16 nodes and one byte per node."""
    first = np.append(0, np.cumsum(count))
    base = first[::16].astype(np.int32)
    off = first - np.repeat(base, 16)[:len(first)]
    assert off.max() < 256
    return base, off.astype(np.uint8)


def bearings(lat, lon, first, step, n):
    """Direction over the first 12 m, seen from one end, as RoadGraph's Java code measures it."""
    k = np.ones(len(first), np.int64)
    la0, lo0 = lat[first] / 1e6, lon[first] / 1e6
    while True:
        la, lo = lat[first + step * k] / 1e6, lon[first + step * k] / 1e6
        near = (np.hypot((la - la0) * 110946, (lo - lo0) * 111320 * np.cos(np.radians(la0))) <= 12) & (k < n - 1)
        if not near.any():
            break
        k += near
    return np.degrees(np.arctan2((lo - lo0) * np.cos(np.radians(la0)), la - la0)) % 360


def pack(source: bytes) -> dict[str, bytes]:
    assert source[:8] == b"HNAV0001"
    raw = [source[o:o + n] for o, n in (struct.unpack_from("<ii", source, 12 + i * 8) for i in range(struct.unpack_from("<i", source, 8)[0]))]
    i32 = lambda k, w=1: np.frombuffer(raw[k], np.int32).reshape(-1, w) if w > 1 else np.frombuffer(raw[k], np.int32)  # noqa: E731
    head, nodes, segs, geom, ways = i32(0), i32(1, 2), i32(4, 6), i32(6, 2), i32(7, 8)
    modes = np.frombuffer(raw[5], np.uint8).reshape(-1, 2)
    min_lat, min_lon, cell, cols, rows = head.tolist()
    cell_first, cell_items = i32(11), i32(12)

    order = np.argsort(hilbert((nodes[:, 1] - nodes[:, 1].min()) // 128, (nodes[:, 0] - nodes[:, 0].min()) // 128), kind="stable")
    node_new = np.empty(len(nodes), np.int64)
    node_new[order] = np.arange(len(nodes))
    N = nodes[order].astype(np.int64)
    a, b = node_new[segs[:, 0]], node_new[segs[:, 1]]
    seg_order = np.lexsort((b, a))
    seg_new = np.empty(len(segs), np.int64)
    seg_new[seg_order] = np.arange(len(segs))

    base = N[::16]
    delta = N - np.repeat(base, 16, axis=0)[:len(N)]
    far = (np.abs(delta) > 32767).any(axis=1)
    delta[far] = -32768

    keys, attr = np.unique(ways[:, :6], axis=0, return_inverse=True)
    attr = attr.reshape(-1)
    assert len(keys) < 1 << 18, len(keys)
    way = segs[:, 2]
    before = np.append(False, way[1:] == way[:-1])
    after = np.append(way[1:] == way[:-1], False)
    count = np.diff(cell_first)
    y, x = (nodes[:, 0] - min_lat) // cell, (nodes[:, 1] - min_lon) // cell
    inside = (y >= 0) & (x >= 0) & (y < rows) & (x < cols)
    town = inside & (count[np.where(inside, y * cols + x, 0)] > 60)
    word = (attr[way] | modes[:, 0].astype(np.int64) << 18 | modes[:, 1].astype(np.int64) << 22 | town[segs[:, 1]].astype(np.int64) << 26
            | town[segs[:, 0]].astype(np.int64) << 27 | before.astype(np.int64) << 28 | after.astype(np.int64) << 29)

    S, A, B = segs[seg_order], a[seg_order], b[seg_order]
    back = np.flatnonzero(modes[seg_order, 1] > 0)
    into = back[np.argsort(B[back], kind="stable")]
    first_base, first_off = blocks(np.bincount(A, minlength=len(N)))
    in_base, in_off = blocks(np.bincount(B[back], minlength=len(N)))

    length = S[:, 3].astype(np.int64)
    long = np.flatnonzero(length > 65534)
    short = np.where(length > 65534, 65535, length).astype(np.uint16)

    glat, glon = geom[:, 0].astype(np.int64), geom[:, 1].astype(np.int64)
    n, g0 = S[:, 5].astype(np.int64), S[:, 4].astype(np.int64)
    assert (glat[g0] == N[A, 0]).all() and (glon[g0 + n - 1] == N[B, 1]).all()
    out_dir, end_dir = bearings(glat, glon, g0, 1, n), (bearings(glat, glon, g0 + n - 1, -1, n) + 180) % 360
    bearing = np.column_stack((out_dir, end_dir))
    bearing = (np.rint(bearing / 360 * 256).astype(np.int64) % 256).astype(np.uint8)

    # Middle points only: the two ends are nodes.
    mid = n - 2
    seg_of = np.repeat(np.arange(len(S)), mid)
    k = np.arange(int(mid.sum())) - np.repeat(np.cumsum(mid) - mid, mid) + np.repeat(g0 + 1, mid)
    values = np.column_stack((glat[k] - glat[k - 1], glon[k] - glon[k - 1]))
    data, size = varints(zigzag(values.ravel()))
    per_seg = np.bincount(np.repeat(seg_of, 2), size, len(S)).astype(np.int64)
    prefix, prefix_size = varints(per_seg)
    total = per_seg + prefix_size
    at = np.cumsum(total) - total
    body = np.zeros(int(total.sum()), np.uint8)
    is_prefix = np.zeros(len(body), bool)
    for j in range(int(prefix_size.max())):
        is_prefix[at[prefix_size > j] + j] = True
    body[is_prefix], body[~is_prefix] = prefix, data

    bans = np.frombuffer(raw[10], np.int32).reshape(-1, 3).astype(np.int64)
    bans = np.column_stack((seg_new[bans[:, 0] >> 1] * 2 + (bans[:, 0] & 1), seg_new[bans[:, 1] >> 1] * 2 + (bans[:, 1] & 1), bans[:, 2]))
    bans = bans[np.lexsort((bans[:, 1], bans[:, 0]))]

    cell_of = np.repeat(np.arange(len(count)), count)
    items = seg_new[cell_items]
    items = items[np.lexsort((items, cell_of))]
    lead = np.append(True, cell_of[1:] != cell_of[:-1])
    data, size = varints(np.where(lead, items, items - np.append(0, items[:-1])))
    cell_at = np.append(0, np.cumsum(np.bincount(cell_of, size, len(count)))).astype(np.int32)

    i4 = lambda v: np.ascontiguousarray(v, dtype=np.int32).tobytes()  # noqa: E731
    out = (i4([min_lat, min_lon, cell, cols, rows, len(N), len(S)]), i4(base), delta.astype(np.int16).tobytes(),
           i4(np.column_stack((np.flatnonzero(far), N[far]))), i4(first_base), first_off.tobytes(), i4(in_base), in_off.tobytes(), i4(into),
           i4(np.column_stack((A, B, word[seg_order]))), short.tobytes(), i4(np.column_stack((long, length[long]))), bearing.tobytes(),
           i4(at[::8]), body.tobytes(), i4(keys), raw[8], raw[9], i4(bans), i4(cell_at), data.tobytes(), raw[13])
    return dict(zip(SECTIONS, out, strict=True))


def write(source: Path, target: Path) -> None:
    parts = pack(source.read_bytes())
    pos, table = 12 + 8 * len(parts), b""
    for s in parts.values():
        pos += -pos % 8
        table += struct.pack("<ii", pos, len(s))
        pos += len(s)
    with open(target, "wb") as f:
        f.write(b"HNAV0002" + struct.pack("<i", len(parts)) + table)
        for s in parts.values():
            f.write(b"\0" * (-f.tell() % 8) + s)
    for name, s in parts.items():
        if len(s) > 1e5:
            print(f"  {name:10} {len(s) / 1e6:6.1f} MB")


if __name__ == "__main__":
    src, dst = map(Path, sys.argv[1:3])
    write(src, dst)
    print(f"{src.stat().st_size / 1e6:.0f} -> {dst.stat().st_size / 1e6:.0f} MB")
