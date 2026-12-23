"""Put the map tiles in one file that the app reads in place, inside the APK (Tiles.java).

Layout, little endian: "HTIL0001", number of tiles, then per tile: layer << 28 | zoom, x, y (counted from the north), offset, size.
Sorted by the first three numbers. Offsets count from the start of the file. Equal tiles are stored once.
"""
from __future__ import annotations

import sqlite3
import struct
from pathlib import Path


def write(sources: list[Path], target: Path) -> int:
    """sources in the order of Tiles.LAYERS."""
    rows, blobs, at = [], {}, 0
    for layer, source in enumerate(sources):
        db = sqlite3.connect(source)
        for z, x, tms, data in db.execute("SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles ORDER BY 1, 2, 3"):
            if data not in blobs:
                blobs[data] = at
                at += len(data)
            rows.append((layer << 28 | z, x, 2 ** z - 1 - tms, blobs[data], len(data)))
        db.close()
    rows.sort()
    start = 12 + 20 * len(rows)
    with open(target, "wb") as f:
        f.write(b"HTIL0001" + struct.pack("<i", len(rows)))
        f.write(b"".join(struct.pack("<5i", *r[:3], start + r[3], r[4]) for r in rows))
        for b in blobs:
            f.write(b)
    return len(rows)
