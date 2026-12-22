# Timbus automatic static-data collector

## What it does

The collector opens the real `timbus.vn` website with Playwright Chromium and automatically:

1. captures same-origin XHR/fetch/text/JSON responses;
2. crawls route/stop/map links discovered on the site;
3. scans historic `StopCss` / `RouteCss` embedded datasets when present;
4. discovers route IDs from current requests/HTML;
5. probes the historic static `Search/action.ashx` contract only as a fallback;
6. **never calls the historic realtime Vehicle/partremained endpoint**;
7. normalizes stops, routes, route directions and any genuinely ordered route-stop sequences;
8. validates coordinates/references before database import.

The static legacy contract is treated as a fallback, not as the main dependency, because the site implementation can change.

## Windows: one click

### Capture only

Double click:

`RUN_TIMBUS_AUTO.bat`

First run creates `.venv`, installs Python packages, installs Playwright Chromium, runs the collector and validates the result.

### Capture + PostGIS

Install Docker Desktop, then double click:

`RUN_TIMBUS_TO_DB.bat`

It additionally starts the PostGIS container, applies the schema and loads the validated dataset.

## Output

`out/timbus/`

- `stops.jsonl` — stop IDs, names, street, latitude, longitude
- `routes.jsonl` — route IDs/codes and static metadata
- `route_directions.jsonl` — outbound/inbound route text when exposed
- `route_stops.jsonl` — **only ordered stop sequences that the source actually exposes**
- `stop_route_memberships.jsonl` — unordered FleetOver-style membership; never interpreted as stop order
- `endpoints.jsonl` — discovered static endpoint inventory
- `summary.json` — counts
- `validation.json` — QA result
- `raw/` — bounded raw response snapshots for debugging API changes

## Useful switches

```powershell
python scripts/timbus_auto.py --headed
python scripts/timbus_auto.py --load-db
```

The collector defaults to headless Chromium. If almost no data is found, it automatically retries with a visible browser.

## Important correctness rule

`FleetOver` or similar fields prove that a route passes a stop, but do not prove travel order. They are stored in `transit_stop_route_membership`; only confirmed ordered data enters `transit_route_stop`.
