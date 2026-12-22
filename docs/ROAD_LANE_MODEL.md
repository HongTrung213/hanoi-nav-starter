# Road + lane navigation model

Phone GPS is used for road-level map matching and route progress, not authoritative lane positioning.

Lane guidance pipeline:

1. OSM/verified survey -> road segment
2. Parse `lanes`, `turn:lanes`, `change:lanes`, `destination:lanes`
3. Materialize lane_segment rows
4. Build lane_connector at junctions
5. Road router computes next maneuver
6. Lane engine selects allowed/recommended lanes for that maneuver
7. UI says e.g. "Giữ 2 làn bên phải"

Do not claim the phone knows the exact current lane unless higher-accuracy positioning/perception is added.
