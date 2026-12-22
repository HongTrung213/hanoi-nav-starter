# Capture Timbus static data

1. Open `http://timbus.vn` in Chrome/Edge.
2. DevTools -> Network -> enable **Preserve log**.
3. Filter Fetch/XHR.
4. Reload the page.
5. Open the map, click several bus stops, open several routes, switch outbound/inbound where available.
6. Right-click Network list -> **Save all as HAR with content**.
7. Run:

```bash
python etl/timbus_har_import.py timbus.har --out out/timbus
```

8. Inspect `out/timbus/endpoints.jsonl`, `stops.jsonl`, `routes.jsonl`.
9. Load candidates:

```bash
python etl/load_timbus_postgis.py out/timbus
```

The importer intentionally does not bypass authentication, CAPTCHA, rate limits, or private endpoints. It only parses data already returned to the browser session.

## Goal

Static transit only:
- route identity and metadata
- stop ID/name/coordinates
- direction
- route-stop ordering
- route geometry if exposed

Realtime vehicle arrivals are intentionally out of scope.
