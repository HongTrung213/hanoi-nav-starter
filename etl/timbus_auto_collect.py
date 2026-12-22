#!/usr/bin/env python3
"""Automated static-data collector for timbus.vn (v0.4).

Goals
-----
* No manual HAR export.
* Discover current Timbus XHR/fetch endpoints by running the real website in Chromium.
* Crawl static route/stop pages and legacy static endpoints when they are still available.
* Ignore realtime vehicle/arrival feeds by design.
* Export normalized JSONL datasets for PostGIS loading and manual audit.

This is intentionally defensive: Timbus has changed implementation over time. The collector
prefers network discovery and only uses the historic action.ashx contract as a fallback probe.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import re
import sys
import time
import socket

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urljoin, urlparse

from playwright.async_api import async_playwright, Browser, BrowserContext, Page, Response

BASE_URLS = [
    "http://timbus.vn/",
    "http://www.timbus.vn/",
    "https://timbus.vn/",
    "https://www.timbus.vn/",
]
LEGACY_SEARCH_URLS = [urljoin(base, "Engine/Business/Search/action.ashx") for base in BASE_URLS]
BASE_URL = BASE_URLS[0]
LEGACY_SEARCH = LEGACY_SEARCH_URLS[0]

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json,text/javascript,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.7",
    "Connection": "keep-alive",
}

LAT_KEYS = {"lat", "latitude", "y"}
LON_KEYS = {"lng", "lon", "longitude", "x"}
ID_KEYS = {"objectid", "stopid", "stop_id", "id", "stationid", "station_id"}
NAME_KEYS = {"name", "stopname", "stationname", "title"}
STREET_KEYS = {"street", "address", "road"}
ROUTE_ID_KEYS = {"fleetid", "routeid", "route_id", "fid"}
ROUTE_CODE_KEYS = {"routecode", "route_code", "fleetno", "fleet_no", "fleedcode", "fleetcode"}
SEQ_KEYS = {"sequence", "stopsequence", "stop_sequence", "order", "orderno", "index", "stt"}

STATIC_CONTENT_TYPES = (
    "application/json",
    "text/json",
    "text/plain",
    "text/html",
    "application/javascript",
    "text/javascript",
)
REALTIME_HINTS = (
    "vehicle",
    "partremained",
    "timeremained",
    "arrival",
    "upcoming",
    "nearbybus",
    "buscoming",
)
DIRECTION_GO_KEYS = {"go", "outbound", "forward", "chieudi", "direction0", "di"}
DIRECTION_BACK_KEYS = {"re", "return", "inbound", "backward", "chieuve", "direction1", "ve"}


def make_requests_session() -> requests.Session:
    retry = Retry(
        total=3, connect=3, read=3, status=2,
        backoff_factor=0.8,
        status_forcelist=(408, 425, 429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"]),
        raise_on_status=False,
    )
    s = requests.Session()
    s.headers.update(DEFAULT_HEADERS)
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    # Keep system proxy/VPN settings if the user has them configured.
    s.trust_env = True
    return s


def connectivity_snapshot() -> dict[str, Any]:
    out: dict[str, Any] = {"dns": {}, "tcp": {}}
    for host in ("timbus.vn", "www.timbus.vn"):
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
            out["dns"][host] = sorted({x[4][0] for x in infos})
        except Exception as e:
            out["dns"][host] = {"error": repr(e)}
        for port in (80, 443):
            key = f"{host}:{port}"
            try:
                with socket.create_connection((host, port), timeout=6):
                    out["tcp"][key] = "ok"
            except Exception as e:
                out["tcp"][key] = {"error": repr(e)}
    return out


def direct_requests_probe(acc: "Accumulator", max_routes: int, timeout_s: int = 20) -> dict[str, Any]:
    """Try static Timbus data without Chromium.

    This is deliberately first because some Windows/VPN/proxy environments allow ordinary
    HTTP(S) requests while Playwright's bundled Chromium is reset by the remote network.
    Realtime Vehicle/action.ashx is never called.
    """
    session = make_requests_session()
    report: dict[str, Any] = {"pages": [], "legacy": [], "errors": []}

    # Static pages: HTTP first, then HTTPS / www fallbacks. We keep redirects enabled,
    # but every failure is recorded for diagnostics.
    for base in BASE_URLS:
        for rel in ("", "fleets.aspx"):
            url = urljoin(base, rel)
            try:
                r = session.get(url, timeout=(8, timeout_s), verify=False, allow_redirects=True)
                report["pages"].append({"url": url, "final_url": r.url, "status": r.status_code, "bytes": len(r.content)})
                if r.ok and r.text:
                    ct = r.headers.get("content-type", "")
                    acc.add_endpoint(r.url, "GET", ct, len(r.text))
                    acc.save_raw(r.url, r.text, ".html")
                    acc.process_text(r.text, CaptureContext(r.url))
            except Exception as e:
                report["errors"].append({"url": url, "error": repr(e)})

    headers = {
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "http://timbus.vn/",
        "Origin": "http://timbus.vn",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Accept": "application/json, text/javascript, */*; q=0.01",
    }

    # The historic static search accepts a key. Prefix enumeration makes this useful even
    # when an empty key no longer means 'all'. Results are deduplicated by Accumulator.
    search_keys = [""] + list("0123456789abcdefghijklmnopqrstuvwxyz")
    working_legacy: str | None = None
    for endpoint in LEGACY_SEARCH_URLS:
        endpoint_worked = False
        for typ in (1, 2):
            before = len(acc.routes) if typ == 1 else len(acc.stops)
            for key in search_keys:
                try:
                    r = session.post(
                        endpoint, data={"act": "searchfull", "typ": str(typ), "key": key},
                        headers=headers, timeout=(8, timeout_s), verify=False, allow_redirects=True,
                    )
                    if not r.ok or not r.text:
                        continue
                    endpoint_worked = True
                    working_legacy = endpoint
                    acc.add_endpoint(r.url, "POST", r.headers.get("content-type", ""), len(r.text), f"act=searchfull&typ={typ}&key={key}")
                    acc.process_text(r.text, CaptureContext(r.url))
                except Exception as e:
                    if key == "":
                        report["errors"].append({"url": endpoint, "act": "searchfull", "typ": typ, "error": repr(e)})
            after = len(acc.routes) if typ == 1 else len(acc.stops)
            report["legacy"].append({"url": endpoint, "typ": typ, "added": after - before})
        if endpoint_worked:
            break

    if working_legacy:
        route_ids = list(sorted(acc.route_ids, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else s)))[:max_routes]
        for rid in route_ids:
            try:
                r = session.post(
                    working_legacy, data={"act": "fleetdetail", "fid": rid}, headers=headers,
                    timeout=(8, timeout_s), verify=False, allow_redirects=True,
                )
                if r.ok and r.text:
                    acc.add_endpoint(r.url, "POST", r.headers.get("content-type", ""), len(r.text), f"act=fleetdetail&fid={rid}")
                    acc.process_text(r.text, CaptureContext(r.url, route_id=rid))
            except Exception:
                continue

    return report


def ci_get(d: dict[str, Any], keys: Iterable[str]) -> Any:
    if not isinstance(d, dict):
        return None
    lut = {str(k).lower(): v for k, v in d.items()}
    for k in keys:
        if k in lut and lut[k] not in (None, ""):
            return lut[k]
    return None


def to_float(v: Any) -> float | None:
    try:
        return float(str(v).strip())
    except Exception:
        return None


def deep_coord(d: dict[str, Any]) -> tuple[Any, Any]:
    lat = ci_get(d, LAT_KEYS)
    lon = ci_get(d, LON_KEYS)
    if lat is not None and lon is not None:
        return lat, lon
    for k, v in d.items():
        if str(k).lower() in {"geo", "location", "coordinate", "coordinates", "position"} and isinstance(v, dict):
            lat = ci_get(v, LAT_KEYS)
            lon = ci_get(v, LON_KEYS)
            if lat is not None and lon is not None:
                return lat, lon
    return None, None


def parse_jsonish(text: str) -> Any:
    s = html.unescape((text or "").strip())
    if not s:
        return None
    for candidate in (s, s.strip("\ufeff")):
        try:
            return json.loads(candidate)
        except Exception:
            pass
    # ASP.NET-ish JSON sometimes appears as a quoted JSON string.
    try:
        decoded = json.loads(s)
        if isinstance(decoded, str):
            return json.loads(decoded)
    except Exception:
        pass
    # Extract a likely JSON wrapper from mixed script/text responses.
    m = re.search(r"(\{.*\}|\[.*\])", s, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            return None
    return None


def request_params(url: str, post_data: str | None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    parsed = urlparse(url)
    for k, vals in parse_qs(parsed.query, keep_blank_values=True).items():
        out[k.lower()].extend(vals)
    if post_data:
        try:
            for k, vals in parse_qs(post_data, keep_blank_values=True).items():
                out[k.lower()].extend(vals)
        except Exception:
            pass
        try:
            body = json.loads(post_data)
            if isinstance(body, dict):
                for k, v in body.items():
                    out[str(k).lower()].append(str(v))
        except Exception:
            pass
    return dict(out)


def route_context_from_request(url: str, post_data: str | None) -> str | None:
    p = request_params(url, post_data)
    for key in ("fid", "fleetid", "routeid", "route_id"):
        vals = p.get(key)
        if vals and vals[0]:
            return str(vals[0])
    return None


def normalize_stop(d: dict[str, Any], source_url: str) -> dict[str, Any] | None:
    lat, lon = map(to_float, deep_coord(d))
    if lat is None or lon is None or not (20.0 <= lat <= 22.5 and 104.0 <= lon <= 107.0):
        return None
    sid = ci_get(d, ID_KEYS)
    name = ci_get(d, NAME_KEYS)
    street = ci_get(d, STREET_KEYS)
    memberships = ci_get(d, {"fleetover", "routes", "routeids", "route_ids", "fleets"})
    if sid is None and name is None:
        return None
    return {
        "source_stop_id": str(sid) if sid is not None else f"coord:{lat:.6f},{lon:.6f}",
        "name": name,
        "street": street,
        "lat": lat,
        "lon": lon,
        "routes": memberships,
        "source_url": source_url,
        "raw": d,
    }


def normalize_route(d: dict[str, Any], source_url: str) -> dict[str, Any] | None:
    """Normalize only objects that carry route-specific evidence.

    Important: Timbus stop rows can contain generic fields such as Code + Name.
    Treating those as routes caused thousands of false route records in v0.3.
    """
    rid = ci_get(d, ROUTE_ID_KEYS)
    strong_code = ci_get(d, ROUTE_CODE_KEYS)
    legacy_fleed = ci_get(d, {"fleedcode", "fleetcode"})

    # Historic searchfull typ=1 uses ObjectID + FleedCode for route search rows.
    if rid is None and legacy_fleed is not None:
        rid = ci_get(d, {"objectid"})

    name = ci_get(d, {"routename", "route_name", "fleetname", "fleet_name", "name"})
    route_markers = {
        "enterprise", "operator", "frequency", "cost", "fare",
        "firststation", "laststation", "origin", "destination",
        "go", "re", "outbound", "inbound", "route", "routetext"
    }
    marker_count = sum(ci_get(d, {k}) is not None for k in route_markers)

    # Strong identity is mandatory. Generic `id`/`code` from stops must not qualify.
    strong_identity = (
        ci_get(d, {"fleetid", "routeid", "route_id", "fid"}) is not None
        or legacy_fleed is not None
        or ci_get(d, {"routecode", "route_code", "fleetno", "fleet_no"}) is not None
    )
    if not strong_identity:
        return None
    if rid is None and strong_code is None:
        return None

    # A route search row may only have ObjectID + FleedCode + Name; detail rows
    # normally have marker fields such as Frequency / FirstStation / Go / Re.
    if name is None and marker_count == 0:
        return None

    code = strong_code
    return {
        "source_route_id": str(rid if rid is not None else code),
        "route_code": None if code is None else str(code),
        "name": name,
        "operator": ci_get(d, {"enterprise", "operator"}),
        "frequency": ci_get(d, {"frequency"}),
        "fare": ci_get(d, {"cost", "fare"}),
        "first_station": ci_get(d, {"firststation", "origin"}),
        "last_station": ci_get(d, {"laststation", "destination"}),
        "source_url": source_url,
        "raw": d,
    }


def explicit_sequence(d: dict[str, Any]) -> int | None:
    v = ci_get(d, SEQ_KEYS)
    try:
        i = int(v)
        return i if i >= 0 else None
    except Exception:
        return None


def direction_for_key(key: str, current: int | None) -> int | None:
    k = re.sub(r"[^a-z0-9]+", "", key.lower())
    if k in DIRECTION_GO_KEYS:
        return 0
    if k in DIRECTION_BACK_KEYS:
        return 1
    return current


def membership_tokens(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, dict):
        return [str(x).strip() for x in value.values() if str(x).strip()]
    text = str(value)
    # Preserve route codes such as 01, 01B, E01; avoid extracting arbitrary words.
    return sorted(set(re.findall(r"(?<!\w)(?:E?\d{1,3}[A-Z]?)(?!\w)", text, re.I)))


@dataclass
class CaptureContext:
    url: str
    route_id: str | None = None
    direction: int | None = None


class Accumulator:
    def __init__(self, out: Path):
        self.out = out
        self.stops: dict[str, dict[str, Any]] = {}
        self.routes: dict[str, dict[str, Any]] = {}
        self.directions: dict[tuple[str, int], dict[str, Any]] = {}
        self.route_stops: dict[tuple[str, int, str], dict[str, Any]] = {}
        self.memberships: dict[tuple[str, str], dict[str, Any]] = {}
        self.endpoints: dict[str, dict[str, Any]] = {}
        self.hints: set[str] = set()
        self.route_ids: set[str] = set()
        self._seq_counter: dict[tuple[str, int, str], int] = defaultdict(int)
        self.raw_dir = out / "raw"
        self.raw_dir.mkdir(parents=True, exist_ok=True)

    def add_endpoint(self, url: str, method: str, content_type: str, size: int, post_data: str | None = None) -> None:
        key = f"{method} {url} {post_data or ''}"
        self.endpoints[key] = {
            "method": method,
            "url": url,
            "post_data": post_data,
            "content_type": content_type,
            "size": size,
        }
        rid = route_context_from_request(url, post_data)
        if rid:
            self.route_ids.add(rid)

    def save_raw(self, url: str, text: str, suffix: str = ".txt") -> None:
        if not text or len(text) > 3_000_000:
            return
        h = hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()[:14]
        p = self.raw_dir / f"{h}{suffix}"
        if not p.exists():
            p.write_text(text, encoding="utf-8", errors="replace")

    def process_text(self, text: str, ctx: CaptureContext) -> None:
        # Historic Timbus embeds static datasets inside StopCss/RouteCss spans.
        for cls in ("StopCss", "RouteCss"):
            for m in re.finditer(rf'id=["\']?{cls}["\']?[^>]*>(.*?)</span>', text, re.I | re.S):
                payload = html.unescape(m.group(1)).strip()
                obj = parse_jsonish(payload)
                if obj is not None:
                    self.process_obj(obj, CaptureContext(ctx.url, ctx.route_id, ctx.direction))
                self._discover_route_ids(payload)
        self._discover_route_ids(text)
        obj = parse_jsonish(text)
        if obj is not None:
            self.process_obj(obj, ctx)

    def _discover_route_ids(self, text: str) -> None:
        patterns = [
            r"(?:fid|fleetid|routeid|route_id)\s*[=:]\s*[\"']?(\d+)",
            r"fleetdetail[^\d]{0,30}(\d+)",
        ]
        for pat in patterns:
            for rid in re.findall(pat, text, re.I):
                self.route_ids.add(str(rid))

    def process_obj(self, obj: Any, ctx: CaptureContext) -> None:
        self._walk(obj, ctx, parent_key=None, list_index=None)

    def _walk(self, obj: Any, ctx: CaptureContext, parent_key: str | None, list_index: int | None) -> None:
        if isinstance(obj, dict):
            route = normalize_route(obj, ctx.url)
            local_route_id = ctx.route_id
            if route:
                self.routes[route["source_route_id"]] = route
                self.route_ids.add(route["source_route_id"])
                local_route_id = route["source_route_id"]

            stop = normalize_stop(obj, ctx.url)
            if stop:
                sid = stop["source_stop_id"]
                self.stops[sid] = stop
                for token in membership_tokens(stop.get("routes")):
                    self.memberships[(sid, token)] = {
                        "source_stop_id": sid,
                        "route_token": token,
                        "source_url": ctx.url,
                    }
                if local_route_id is not None:
                    direction = 0 if ctx.direction is None else ctx.direction
                    key_base = (local_route_id, direction, ctx.url)
                    seq = explicit_sequence(obj)
                    if seq is None:
                        self._seq_counter[key_base] += 1
                        seq = self._seq_counter[key_base]
                    key = (local_route_id, direction, sid)
                    old = self.route_stops.get(key)
                    candidate = {
                        "source_route_id": local_route_id,
                        "direction": direction,
                        "source_stop_id": sid,
                        "stop_sequence": seq,
                        "source_url": ctx.url,
                    }
                    if old is None or candidate["stop_sequence"] < old["stop_sequence"]:
                        self.route_stops[key] = candidate

            # Route direction text from historic fleetdetail: dt.Go.Route / dt.Re.Route.
            if local_route_id is not None and ctx.direction is not None:
                route_text = ci_get(obj, {"route", "routetext", "raw_route_text", "path"})
                origin = ci_get(obj, {"firststation", "origin", "startstation"})
                destination = ci_get(obj, {"laststation", "destination", "endstation"})
                if route_text is not None or origin is not None or destination is not None:
                    self.directions[(local_route_id, ctx.direction)] = {
                        "source_route_id": local_route_id,
                        "direction": ctx.direction,
                        "origin": origin,
                        "destination": destination,
                        "raw_route_text": route_text,
                        "source_url": ctx.url,
                    }

            for k, v in obj.items():
                next_direction = direction_for_key(str(k), ctx.direction)
                next_ctx = CaptureContext(ctx.url, local_route_id, next_direction)
                self._walk(v, next_ctx, str(k), None)

        elif isinstance(obj, list):
            for i, v in enumerate(obj, start=1):
                self._walk(v, ctx, parent_key, i)

    def write(self) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        datasets = {
            "stops.jsonl": sorted(self.stops.values(), key=lambda x: x["source_stop_id"]),
            "routes.jsonl": sorted(self.routes.values(), key=lambda x: x["source_route_id"]),
            "route_directions.jsonl": sorted(self.directions.values(), key=lambda x: (x["source_route_id"], x["direction"])),
            "route_stops.jsonl": sorted(self.route_stops.values(), key=lambda x: (x["source_route_id"], x["direction"], x["stop_sequence"])),
            "stop_route_memberships.jsonl": sorted(self.memberships.values(), key=lambda x: (x["route_token"], x["source_stop_id"])),
            "endpoints.jsonl": list(self.endpoints.values()),
        }
        for filename, rows in datasets.items():
            with (self.out / filename).open("w", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        summary = {
            "stops": len(self.stops),
            "routes": len(self.routes),
            "directions": len(self.directions),
            "ordered_route_stops": len(self.route_stops),
            "stop_route_memberships": len(self.memberships),
            "discovered_route_ids": len(self.route_ids),
            "endpoints": len(self.endpoints),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        (self.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))


def should_capture(url: str, content_type: str) -> bool:
    lu = url.lower()
    if any(x in lu for x in REALTIME_HINTS):
        return False
    if content_type and not any(x in content_type.lower() for x in STATIC_CONTENT_TYPES):
        return False
    return "timbus.vn" in urlparse(url).netloc.lower()


async def gentle_scroll(page: Page, rounds: int = 12) -> None:
    for _ in range(rounds):
        try:
            await page.mouse.wheel(0, 900)
            await page.wait_for_timeout(180)
        except Exception:
            return
    try:
        await page.evaluate("window.scrollTo(0,0)")
    except Exception:
        pass


async def collect_dom(page: Page, acc: Accumulator) -> list[str]:
    links: list[str] = []
    try:
        html_text = await page.content()
        acc.save_raw(page.url, html_text, ".html")
        acc.process_text(html_text, CaptureContext(page.url))
    except Exception:
        pass
    try:
        links = await page.eval_on_selector_all(
            "a[href]",
            "els => els.map(a => a.href).filter(Boolean)",
        )
    except Exception:
        links = []
    # Inspect global values historically used by Timbus without assuming they still exist.
    try:
        globals_payload = await page.evaluate(
            """() => {
              const out = {};
              for (const k of Object.keys(window)) {
                if (!/(stop|station|route|fleet)/i.test(k)) continue;
                try {
                  const v = window[k];
                  if (typeof v === 'string' && v.length < 3000000) out[k] = v;
                  else if ((Array.isArray(v) || (v && typeof v === 'object')) && JSON.stringify(v).length < 3000000) out[k] = v;
                } catch (_) {}
              }
              return out;
            }"""
        )
        acc.process_obj(globals_payload, CaptureContext(page.url))
    except Exception:
        pass
    return links


async def legacy_static_probe(context: BrowserContext, acc: Accumulator, max_routes: int) -> None:
    """Probe the historic static contracts only if they still answer.

    We deliberately do NOT call Vehicle/action.ashx or partremained.
    """
    headers = {"X-Requested-With": "XMLHttpRequest", "Referer": "http://timbus.vn/"}
    # Search blank / broad keys. Some deployments return all; others require a query.
    for typ in (1, 2):
        for key in ("", "a", "0"):
            try:
                resp = await context.request.post(
                    LEGACY_SEARCH,
                    form={"act": "searchfull", "typ": str(typ), "key": key},
                    headers=headers,
                    timeout=15000,
                )
                if resp.ok:
                    text = await resp.text()
                    acc.add_endpoint(LEGACY_SEARCH, "POST", resp.headers.get("content-type", ""), len(text), f"act=searchfull&typ={typ}&key={key}")
                    acc.process_text(text, CaptureContext(LEGACY_SEARCH))
                    if (typ == 2 and len(acc.stops) >= 20) or (typ == 1 and len(acc.routes) >= 5):
                        break
            except Exception:
                continue

    # Enumerate discovered route IDs using the historic route-detail contract if available.
    route_ids = list(sorted(acc.route_ids, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else s)))[:max_routes]
    for rid in route_ids:
        try:
            resp = await context.request.post(
                LEGACY_SEARCH,
                form={"act": "fleetdetail", "fid": rid},
                headers=headers,
                timeout=12000,
            )
            if not resp.ok:
                continue
            text = await resp.text()
            acc.add_endpoint(LEGACY_SEARCH, "POST", resp.headers.get("content-type", ""), len(text), f"act=fleetdetail&fid={rid}")
            acc.process_text(text, CaptureContext(LEGACY_SEARCH, route_id=rid))
            await asyncio.sleep(0.05)
        except Exception:
            continue


async def run_session(acc: Accumulator, headed: bool, timeout_ms: int, max_pages: int, max_routes: int) -> None:
    async with async_playwright() as pw:
        browser: Browser = await pw.chromium.launch(headless=not headed, args=["--disable-quic", "--disable-http2"])
        context = await browser.new_context(
            locale="vi-VN",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/150 Safari/537.36",
            viewport={"width": 1440, "height": 1000},
            ignore_https_errors=True,
        )
        page = await context.new_page()
        pending: set[asyncio.Task[Any]] = set()

        async def handle_response(response: Response) -> None:
            try:
                ct = response.headers.get("content-type", "")
                if not should_capture(response.url, ct):
                    return
                req = response.request
                post_data = req.post_data
                text = await response.text()
                if not text:
                    return
                acc.add_endpoint(response.url, req.method, ct, len(text), post_data)
                acc.save_raw(response.url + "|" + (post_data or ""), text, ".txt")
                acc.process_text(text, CaptureContext(response.url, route_context_from_request(response.url, post_data)))
            except Exception:
                return

        def on_response(response: Response) -> None:
            task = asyncio.create_task(handle_response(response))
            pending.add(task)
            task.add_done_callback(lambda t: pending.discard(t))

        page.on("response", on_response)

        seed_urls = [u for base in BASE_URLS for u in (base, urljoin(base, "fleets.aspx"))]
        queue = list(seed_urls)
        seen: set[str] = set()

        while queue and len(seen) < max_pages:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                await page.wait_for_timeout(1200)
                await gentle_scroll(page)
                links = await collect_dom(page, acc)
                for href in links:
                    p = urlparse(href)
                    if "timbus.vn" not in p.netloc.lower():
                        continue
                    clean = p._replace(fragment="").geturl()
                    low = clean.lower()
                    if any(x in low for x in ("fleet", "route", "bus", "stop", "station", "map")) and clean not in seen and clean not in queue:
                        queue.append(clean)
            except Exception as e:
                print(f"[WARN] page failed: {url}: {e}", file=sys.stderr)

        if pending:
            await asyncio.gather(*list(pending), return_exceptions=True)

        await legacy_static_probe(context, acc, max_routes=max_routes)
        await browser.close()


async def async_main(args: argparse.Namespace) -> int:
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    acc = Accumulator(out)

    diag = connectivity_snapshot()
    (out / "connectivity.json").write_text(json.dumps(diag, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[INFO] Trying direct HTTP/API collection before Chromium...")
    request_report = direct_requests_probe(acc, max_routes=args.max_routes, timeout_s=max(15, args.timeout_ms // 1000))
    (out / "requests_report.json").write_text(json.dumps(request_report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[INFO] Direct collection: {len(acc.stops)} stops, {len(acc.routes)} routes")

    # Browser discovery remains useful for map-only endpoints and JS-injected data. Only use it
    # when direct collection is incomplete, avoiding an unnecessary browser dependency otherwise.
    if len(acc.stops) < 50 or len(acc.routes) < 10:
        await run_session(acc, headed=args.headed, timeout_ms=args.timeout_ms, max_pages=args.max_pages, max_routes=args.max_routes)
        if not args.headed and not args.no_headed_fallback and (len(acc.stops) < 5 or len(acc.routes) < 1):
            print("[INFO] Very little static data discovered; retrying with a visible browser...")
            await run_session(acc, headed=True, timeout_ms=args.timeout_ms, max_pages=args.max_pages, max_routes=args.max_routes)

    acc.write()
    return 0 if (acc.stops or acc.routes) else 2


def main() -> None:
    ap = argparse.ArgumentParser(description="Automatically collect static route/stop data from timbus.vn")
    ap.add_argument("--out", type=Path, default=Path("out/timbus"))
    ap.add_argument("--headed", action="store_true", help="Show Chromium while collecting")
    ap.add_argument("--no-headed-fallback", action="store_true")
    ap.add_argument("--timeout-ms", type=int, default=30000)
    ap.add_argument("--max-pages", type=int, default=30)
    ap.add_argument("--max-routes", type=int, default=500)
    args = ap.parse_args()
    raise SystemExit(asyncio.run(async_main(args)))


if __name__ == "__main__":
    main()
