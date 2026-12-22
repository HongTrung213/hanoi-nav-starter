from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "osm"
DB_URL = os.environ.get("DATABASE_URL", "postgresql://nav:navpass@localhost:5432/hanoi_nav")


def scalar(cur, sql: str, params=None) -> int:
    cur.execute(sql, params or ())
    row = cur.fetchone()
    return int(row[0]) if row else 0


def run_step(conn, label: str, sql: str, params=None) -> None:
    t0 = time.perf_counter()
    print(f"[STEP] {label} ...", flush=True)
    with conn.cursor() as cur:
        cur.execute(sql, params or ())
    conn.commit()
    print(f"[OK]   {label} ({time.perf_counter()-t0:.1f}s)", flush=True)


def main() -> int:
    print("[INFO] Resume OSM transform v0.5.3; raw osm2pgsql tables will be reused.", flush=True)
    print("[INFO] NO download / NO extract / NO osm2pgsql re-import.", flush=True)

    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.osm_road_raw'), to_regclass('public.osm_point_raw')")
            road_raw, point_raw = cur.fetchone()
            if road_raw is None or point_raw is None:
                raise RuntimeError("osm_road_raw/osm_point_raw not found. Run RUN_OSM_AUTO.bat once first.")
            raw_roads = scalar(cur, "SELECT count(*) FROM osm_road_raw")
            raw_points = scalar(cur, "SELECT count(*) FROM osm_point_raw")
            cur.execute("SELECT id FROM data_source WHERE code='OSM'")
            row = cur.fetchone()
            if not row:
                raise RuntimeError("OSM data_source not initialized")
            osm_source_id = int(row[0])

    print(f"[INFO] Raw OSM tables ready: {raw_roads} roads, {raw_points} sign/camera candidate points", flush=True)

    with psycopg.connect(DB_URL) as conn:
        # Prevent any single statement from appearing to hang forever. 15 min is deliberately generous.
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = '15min'")
        conn.commit()

        # psycopg 3 uses PostgreSQL's extended query protocol for parameterized
        # statements. A prepared/extended statement may contain only ONE SQL
        # command, so cleanup must be executed command-by-command.
        cleanup_steps = [
            (
                "Clear OSM lane connectors",
                """
                DELETE FROM lane_connector
                WHERE from_lane_id IN (
                  SELECT l.id
                  FROM lane_segment l
                  JOIN road_segment r ON r.id=l.road_segment_id
                  WHERE r.source_id=%s
                ) OR to_lane_id IN (
                  SELECT l.id
                  FROM lane_segment l
                  JOIN road_segment r ON r.id=l.road_segment_id
                  WHERE r.source_id=%s
                )
                """,
                (osm_source_id, osm_source_id),
            ),
            (
                "Clear OSM lane segments",
                "DELETE FROM lane_segment WHERE road_segment_id IN (SELECT id FROM road_segment WHERE source_id=%s)",
                (osm_source_id,),
            ),
            (
                "Clear OSM traffic signs",
                "DELETE FROM traffic_sign WHERE source_id=%s",
                (osm_source_id,),
            ),
            (
                "Clear OSM enforcement cameras",
                "DELETE FROM enforcement_camera WHERE source_id=%s",
                (osm_source_id,),
            ),
            (
                "Clear OSM road segments",
                "DELETE FROM road_segment WHERE source_id=%s",
                (osm_source_id,),
            ),
        ]
        for label, sql, params in cleanup_steps:
            run_step(conn, label, sql, params)

        run_step(conn, "Build road_segment", """
            INSERT INTO road_segment(
              osm_way_id,name,highway,direction,lanes,maxspeed_kmh,
              access_car,access_motorcycle,access_bus,oneway,geom,tags,source_id
            )
            SELECT
              way_id,
              tags->>'name',
              tags->>'highway',
              CASE WHEN tags->>'oneway'='-1' THEN -1
                   WHEN lower(COALESCE(tags->>'oneway','')) IN ('yes','1','true') THEN 1 ELSE 0 END,
              CASE WHEN COALESCE(tags->>'lanes','') ~ '^[0-9]+$' THEN (tags->>'lanes')::smallint END,
              CASE WHEN COALESCE(tags->>'maxspeed','') ~ '^[0-9]+([ .][0-9]+)?([ ]*km/h)?$'
                   THEN regexp_replace(tags->>'maxspeed','[^0-9].*$','')::smallint ELSE NULL END,
              CASE WHEN lower(COALESCE(tags->>'motor_vehicle',tags->>'vehicle','')) IN ('no','private') THEN false ELSE NULL END,
              CASE WHEN lower(COALESCE(tags->>'motorcycle','')) IN ('no','private') THEN false ELSE NULL END,
              CASE WHEN lower(COALESCE(tags->>'bus','')) IN ('no','private') THEN false ELSE NULL END,
              lower(COALESCE(tags->>'oneway','')) IN ('yes','1','true','-1'),
              geom,tags,%s
            FROM osm_road_raw
            WHERE tags ? 'highway' AND geom IS NOT NULL;
        """, (osm_source_id,))

        with conn.cursor() as cur:
            roads = scalar(cur, "SELECT count(*) FROM road_segment WHERE source_id=%s", (osm_source_id,))
        print(f"[INFO] road_segment rows: {roads}", flush=True)

        run_step(conn, "Build lane_segment metadata", """
            INSERT INTO lane_segment(
              road_segment_id,lane_index,direction,turn,change_left,change_right,
              access_car,access_motorcycle,access_bus,maxspeed_kmh,destination,geom,
              source_id,confidence
            )
            SELECT
              r.id, gs.i::smallint, r.direction,
              CASE WHEN p.turn_parts[gs.i] IS NULL OR p.turn_parts[gs.i]='' THEN ARRAY[]::text[]
                   ELSE string_to_array(p.turn_parts[gs.i], ';') END,
              CASE WHEN p.change_parts[gs.i] IN ('no','not_left','only_right') THEN 'NO'
                   WHEN p.change_parts[gs.i] IN ('yes','only_left','not_right') THEN 'YES'
                   ELSE p.change_parts[gs.i] END,
              CASE WHEN p.change_parts[gs.i] IN ('no','not_right','only_left') THEN 'NO'
                   WHEN p.change_parts[gs.i] IN ('yes','only_right','not_left') THEN 'YES'
                   ELSE p.change_parts[gs.i] END,
              NULL,
              CASE WHEN p.motorcycle_parts[gs.i] IN ('no','private') THEN false
                   WHEN p.motorcycle_parts[gs.i] IN ('yes','designated','permissive') THEN true ELSE NULL END,
              CASE WHEN p.bus_parts[gs.i] IN ('no','private') THEN false
                   WHEN p.bus_parts[gs.i] IN ('yes','designated','permissive') THEN true ELSE NULL END,
              CASE WHEN COALESCE(p.maxspeed_parts[gs.i],'') ~ '^[0-9]+'
                   THEN regexp_replace(p.maxspeed_parts[gs.i],'[^0-9].*$','')::smallint ELSE r.maxspeed_kmh END,
              p.destination_parts[gs.i], r.geom, %s,
              CASE WHEN r.tags ? 'turn:lanes' OR r.tags ? 'change:lanes' OR r.tags ? 'destination:lanes'
                   THEN 0.75 ELSE 0.55 END
            FROM road_segment r
            CROSS JOIN LATERAL (
              SELECT
                string_to_array(COALESCE(r.tags->>'turn:lanes',''), '|') AS turn_parts,
                string_to_array(COALESCE(r.tags->>'change:lanes',''), '|') AS change_parts,
                string_to_array(COALESCE(r.tags->>'motorcycle:lanes',''), '|') AS motorcycle_parts,
                string_to_array(COALESCE(r.tags->>'bus:lanes',''), '|') AS bus_parts,
                string_to_array(COALESCE(r.tags->>'maxspeed:lanes',''), '|') AS maxspeed_parts,
                string_to_array(COALESCE(r.tags->>'destination:lanes',''), '|') AS destination_parts
            ) p
            CROSS JOIN LATERAL generate_series(1, r.lanes) AS gs(i)
            WHERE r.source_id=%s AND r.lanes IS NOT NULL AND r.lanes BETWEEN 1 AND 12;
        """, (osm_source_id, osm_source_id))

        run_step(conn, "Import OSM traffic-sign points", """
            INSERT INTO traffic_sign(
              sign_code,sign_type,value_text,heading_deg,geom,source_id,source_ref,confidence,raw
            )
            SELECT
              tags->>'traffic_sign',
              CASE WHEN tags->>'highway'='stop' THEN 'STOP'
                   WHEN tags->>'highway'='give_way' THEN 'GIVE_WAY' ELSE 'TRAFFIC_SIGN' END,
              COALESCE(tags->>'maxspeed', tags->>'traffic_sign'),
              CASE WHEN COALESCE(tags->>'direction','') ~ '^[0-9]+([.][0-9]+)?$'
                   THEN (tags->>'direction')::numeric END,
              geom,%s,'OSM node ' || node_id,0.60,tags
            FROM osm_point_raw
            WHERE tags ? 'traffic_sign' OR tags->>'highway' IN ('stop','give_way');
        """, (osm_source_id,))

        run_step(conn, "Import OSM enforcement-camera points", """
            INSERT INTO enforcement_camera(
              name,camera_type,enforcement_types,heading_deg,geom,source_id,source_ref,confidence,raw
            )
            SELECT
              tags->>'name',
              CASE WHEN tags->>'highway'='speed_camera' THEN 'SPEED_CAMERA' ELSE 'ENFORCEMENT' END,
              CASE WHEN tags->>'highway'='speed_camera' THEN ARRAY['SPEED']::text[]
                   WHEN tags ? 'enforcement' THEN ARRAY[upper(tags->>'enforcement')]::text[]
                   ELSE ARRAY[]::text[] END,
              CASE WHEN COALESCE(tags->>'direction','') ~ '^[0-9]+([.][0-9]+)?$'
                   THEN (tags->>'direction')::numeric END,
              geom,%s,'OSM node ' || node_id,0.55,tags
            FROM osm_point_raw
            WHERE tags->>'highway'='speed_camera' OR tags ? 'enforcement';
        """, (osm_source_id,))

        # KNN (<->) can use idx_road_geom. We first find only the nearest geometry, then apply
        # an exact geography distance threshold to that one candidate. This avoids a 417 x 347k scan.
        run_step(conn, "Link traffic signs to nearest road (GiST/KNN)", """
            WITH nearest AS (
              SELECT s.id AS object_id,
                     (SELECT r.id FROM road_segment r
                      WHERE r.source_id=%s
                      ORDER BY r.geom <-> s.geom LIMIT 1) AS road_id
              FROM traffic_sign s WHERE s.source_id=%s
            )
            UPDATE traffic_sign s
            SET road_segment_id=n.road_id
            FROM nearest n
            JOIN road_segment r ON r.id=n.road_id
            WHERE s.id=n.object_id
              AND ST_DWithin(s.geom::geography, r.geom::geography, 60);
        """, (osm_source_id, osm_source_id))

        run_step(conn, "Link enforcement cameras to nearest road (GiST/KNN)", """
            WITH nearest AS (
              SELECT c.id AS object_id,
                     (SELECT r.id FROM road_segment r
                      WHERE r.source_id=%s
                      ORDER BY r.geom <-> c.geom LIMIT 1) AS road_id
              FROM enforcement_camera c WHERE c.source_id=%s
            )
            UPDATE enforcement_camera c
            SET road_segment_id=n.road_id
            FROM nearest n
            JOIN road_segment r ON r.id=n.road_id
            WHERE c.id=n.object_id
              AND ST_DWithin(c.geom::geography, r.geom::geography, 80);
        """, (osm_source_id, osm_source_id))

    queries = {
        "roads": "SELECT count(*) FROM road_segment WHERE source_id=%s",
        "roads_with_lane_count": "SELECT count(*) FROM road_segment WHERE source_id=%s AND lanes IS NOT NULL",
        "lane_records": "SELECT count(*) FROM lane_segment WHERE source_id=%s",
        "roads_with_turn_lanes": "SELECT count(*) FROM road_segment WHERE source_id=%s AND tags ? 'turn:lanes'",
        "roads_with_change_lanes": "SELECT count(*) FROM road_segment WHERE source_id=%s AND tags ? 'change:lanes'",
        "roads_with_maxspeed": "SELECT count(*) FROM road_segment WHERE source_id=%s AND maxspeed_kmh IS NOT NULL",
        "traffic_signs": "SELECT count(*) FROM traffic_sign WHERE source_id=%s",
        "traffic_signs_linked_to_road": "SELECT count(*) FROM traffic_sign WHERE source_id=%s AND road_segment_id IS NOT NULL",
        "enforcement_cameras": "SELECT count(*) FROM enforcement_camera WHERE source_id=%s",
        "enforcement_cameras_linked_to_road": "SELECT count(*) FROM enforcement_camera WHERE source_id=%s AND road_segment_id IS NOT NULL",
    }
    result = {"raw_roads": raw_roads, "raw_candidate_points": raw_points}
    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            for key, query in queries.items():
                result[key] = scalar(cur, query, (osm_source_id,))

    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "summary.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    print(f"\n[OK] OSM transform v0.5.3 complete. Output: {out}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n[CANCELLED] Transform cancelled by user.", file=sys.stderr)
        raise SystemExit(130)
    except Exception as exc:
        print(f"\n[ERROR] {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
