"""Download ground heights for northern Vietnam: GEDTM30 v1.2, a 30 m terrain model trained on satellite lidar
(ICESat-2 and GEDI). CC BY 4.0, OpenGeoHub. Writes data/dem/north.npy: decimetres, int16, 1/3600 degree per cell.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.region import BBOX  # noqa: E402

URL = "https://s3.opengeohub.org/global/dtm/v1.2/gedtm_rf_m_30m_s_20060101_20151231_go_epsg.4326.3855_v1.2.tif"
OUT = Path(__file__).resolve().parents[1] / "data" / "dem" / "north.npy"
STEP = 1 / 3600


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    w, s, e, n = BBOX
    with rasterio.open(URL) as src:
        col, row = round((w - src.transform.c) / STEP), round((src.transform.f - n) / STEP)
        size = src.block_shapes[0][0]
    cols, rows = round((e - w) / STEP), round((n - s) / STEP)
    # Whole source blocks per request, so no block is fetched twice.
    ys = sorted({row, row + rows, *range((row // size + 1) * size, row + rows, size)})
    xs = sorted({col, col + cols, *range((col // size + 1) * size, col + cols, size)})
    tmp = OUT.with_suffix(".part.npy")
    out = np.lib.format.open_memmap(tmp, mode="w+", dtype=np.int16, shape=(rows, cols))
    jobs = [(y0, y1, x0, x1) for y0, y1 in zip(ys, ys[1:]) for x0, x1 in zip(xs, xs[1:])]

    def one(j):
        y0, y1, x0, x1 = j
        with rasterio.Env(GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="3", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"), rasterio.open(URL) as src:
            a = src.read(1, window=Window(x0, y0, x1 - x0, y1 - y0))
        a = np.where(np.abs(a) > 9000, 0, a) * 10  # no value over the sea
        out[y0 - row:y1 - row, x0 - col:x1 - col] = np.clip(a, -300, 32000).astype(np.int16)

    with ThreadPoolExecutor(6) as pool:
        for i, _ in enumerate(pool.map(one, jobs), 1):
            print(f"{i}/{len(jobs)}", flush=True)
    out.flush()
    del out
    tmp.replace(OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
