"""Draw the map icons (coloured Maki symbols on white discs, arrow, zebra crossing) into sprite sheets.

Maki by Mapbox is CC0. Needs Playwright. Run it only when the icons change; the result is committed.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.poi_groups import GROUPS  # noqa: E402

OUT = [ROOT / "web" / "sprites", ROOT / "android" / "app" / "src" / "main" / "assets" / "sprites"]
MAKI = "https://raw.githubusercontent.com/mapbox/maki/28e2a3602e4bde033a1dd388e86e9c117b425e34/icons/{}.svg"
SIZE, COLS = 24, 8


def cell(name: str, inner: str, i: int) -> str:
    return f'<svg x="{i % COLS * SIZE}" y="{i // COLS * SIZE}" width="{SIZE}" height="{SIZE}" viewBox="0 0 24 24">{inner}</svg>'


def main() -> None:
    def fetch(icon: str) -> str:
        svg = urllib.request.urlopen(MAKI.format(icon), timeout=30).read().decode()
        return "".join(re.findall(r"<path[^>]*/?>", svg)).replace("/>", ">").replace(">", "/>")
    with ThreadPoolExecutor(8) as pool:
        paths = list(pool.map(fetch, [g["icon"] for g in GROUPS.values()]))
    items = {}
    for (name, g), path in zip(GROUPS.items(), paths):
        items[f"poi-{name}"] = (f'<circle cx="12" cy="12" r="11.2" fill="#000" opacity=".16"/><circle cx="12" cy="12" r="10.6" fill="#fff"/>'
                                f'<g transform="translate(5.2 5.2) scale(.907)" fill="{g["color"]}">{path}</g>')
    items["oneway"] = '<path d="M4 12h13M12.5 7.5 17.5 12l-5 4.5" fill="none" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
    items["zebra"] = "".join(f'<rect x="{1 + i * 4.6}" y="7" width="2.6" height="10" fill="#fff" stroke="#c3c8cf" stroke-width=".4"/>' for i in range(5))
    rows = -(-len(items) // COLS)
    sheet = "".join(cell(n, x, i) for i, (n, x) in enumerate(items.items()))
    w, h = COLS * SIZE, rows * SIZE
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for ratio, suffix in ((1, ""), (4, "@2x")):
            page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=ratio)
            page.set_content(f'<body style="margin:0"><svg width="{w}" height="{h}" style="display:block">{sheet}</svg>')
            png = page.screenshot(omit_background=True)
            index = {n: {"x": i % COLS * SIZE * ratio, "y": i // COLS * SIZE * ratio, "width": SIZE * ratio, "height": SIZE * ratio, "pixelRatio": ratio}
                     for i, n in enumerate(items)}
            # MapLibre asks only for the plain and @2x names. The 4x drawing goes under @2x, so icons stay sharp on phones.
            for d in OUT:
                d.mkdir(parents=True, exist_ok=True)
                name = "hanoi" + suffix
                (d / f"{name}.png").write_bytes(png)
                (d / f"{name}.json").write_text(json.dumps(index), encoding="utf-8")
        browser.close()
    print(f"{len(items)} icons, {w}x{h}")


if __name__ == "__main__":
    main()
