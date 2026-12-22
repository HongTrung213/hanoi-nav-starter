# Hanoi Navigation API v0.7

The first application-facing API layer for the own-stack Hanoi navigator.

## Dependencies

- Valhalla: `http://127.0.0.1:8002`
- PostgreSQL/PostGIS: `localhost:5432/hanoi_nav`
- Python `.venv` from the existing project

## Endpoints

### `GET /health`
Checks Valhalla and PostgreSQL.

### `POST /api/navigation/route`
Input: origin, destination, mode.

Modes:
- `car` -> Valhalla `auto`
- `motorcycle` -> Valhalla `motorcycle`
- `scooter` -> Valhalla `motor_scooter`
- `walk` -> `pedestrian`
- `bicycle` -> `bicycle`

Response combines:
- Valhalla route summary
- polyline6 route shape
- turn-by-turn maneuvers
- lane guidance where OSM lane tags exist
- speed-limit segments near the route
- traffic-sign and enforcement-camera seed events near the route

### `POST /api/navigation/match`
GPS trace -> Valhalla `trace_attributes` map matching.

This is the base for live navigation. A mobile client will send recent GPS samples and use matched positions to determine route progress and off-route conditions.

### `GET /api/navigation/events`
Re-enrich an existing route polyline with sign/camera/speed-limit data.

## Limitations of v0.7

1. Lane guidance is metadata guidance, not precise lane positioning.
2. Direction/heading filtering for signs/cameras is not yet strict; this comes with the navigation session engine.
3. Timbus journey planning is deliberately not included in v0.7. Static transit data remains in PostGIS and will be integrated after road/GPS navigation is stable.
4. Camera coverage is only the current OSM/own verified dataset.
