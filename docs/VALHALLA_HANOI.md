# Valhalla Hanoi v0.6

This project does not use Vietmap. Road routing is built locally from `data/osm/hanoi-pilot.osm.pbf`.

## One command

```powershell
.\scripts\RUN_VALHALLA_AUTO.bat
```

The script:

1. Reuses the existing Hanoi OSM PBF (no Vietnam download).
2. Pulls the pinned official `ghcr.io/valhalla/valhalla:3.8.3` image.
3. Generates `data/valhalla/valhalla.json`.
4. Builds timezone/admin databases.
5. Builds Valhalla routing tiles and tile extract.
6. Starts Valhalla on port `8002`.
7. Tests one Hanoi car route and writes `out/valhalla/route_test.json`.

## Verify

```powershell
curl.exe http://127.0.0.1:8002/status
```

Or:

```powershell
.\scripts\TEST_VALHALLA.bat
```

## Rebuild only when OSM changes

```powershell
.\scripts\RUN_VALHALLA_REBUILD.bat
```

Normal `RUN_VALHALLA_AUTO.bat` reuses a completed graph if `valhalla.json` and `valhalla_tiles.tar` already exist.

## Next layer

Valhalla returns road route geometry and maneuvers. The project's PostGIS layer will then enrich that route with:

- `lane_segment` / `turn:lanes` guidance
- `maxspeed`
- traffic signs ahead
- verified enforcement cameras
- official enforcement zones

GPS map matching and off-route/reroute will be added after the route smoke test passes.
