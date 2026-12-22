# Hanoi Navigation v0.10 — Web Map UI

Adds a browser navigation UI on top of the existing v0.9.1 backend.

## Features
- MapLibre GL JS 6.7.0 map renderer.
- Development OSM raster basemap with visible attribution.
- Route polyline from the own Valhalla backend.
- Realtime GPS marker + snapped-route marker.
- Route progress, ETA, remaining distance, current OSM way, speed-limit badge.
- Next maneuver, lane guidance when available, events-ahead count.
- Automatic route replacement when backend reroutes.
- Browser GPS (`watchPosition`) and built-in route simulator.

## Run
1. Stop the old API with Ctrl+C.
2. Run `scripts\RUN_NAV_API.bat`.
3. Run `scripts\TEST_NAV_UI_V010.bat`.
4. Open `http://127.0.0.1:8088/ui` or run `scripts\OPEN_NAV_UI.bat`.

## GPS note
Browser geolocation requires a secure context. `http://localhost` / `http://127.0.0.1` is accepted by modern browsers. A phone opening `http://PC-LAN-IP:8088/ui` may not get GPS permission because plain LAN HTTP is not a secure context. Use HTTPS or the later native Android client for real phone testing.

## Basemap note
The UI uses `tile.openstreetmap.org` only as a development basemap and shows OSM attribution. Do not use it for bulk/offline/production traffic. The production direction remains self-hosted OSM-derived tiles.
