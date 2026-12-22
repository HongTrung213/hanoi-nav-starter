#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, os, re
from pathlib import Path
import psycopg


def rows(p: Path):
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def fare_to_int(v):
    if v is None:
        return None
    nums = re.findall(r"\d+", str(v).replace(".", "").replace(",", ""))
    if not nums:
        return None
    try:
        n = int(nums[0])
        # Historic feed sometimes used plain integer VND, retain as-is.
        return n
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    args = ap.parse_args()
    dsn = os.environ.get("DATABASE_URL", "postgresql://nav:navpass@localhost:5432/hanoi_nav")

    stops = rows(args.folder / "stops.jsonl")
    routes = rows(args.folder / "routes.jsonl")
    directions = rows(args.folder / "route_directions.jsonl")
    route_stops = rows(args.folder / "route_stops.jsonl")
    memberships = rows(args.folder / "stop_route_memberships.jsonl")

    with psycopg.connect(dsn) as con:
        with con.cursor() as cur:
            cur.execute("SELECT id FROM data_source WHERE code='TIMBUS'")
            rec = cur.fetchone()
            if not rec:
                raise RuntimeError("TIMBUS data_source missing. Run sql/001_extensions.sql and sql/010_core_schema.sql first.")
            source_id = rec[0]

            # Operators + routes
            for r in routes:
                operator_id = None
                if r.get("operator"):
                    op_name = str(r["operator"]).strip()
                    cur.execute(
                        """INSERT INTO transit_operator(source_code,name,source_id)
                           VALUES(%s,%s,%s)
                           ON CONFLICT(source_id,source_code) DO UPDATE SET name=EXCLUDED.name
                           RETURNING id""",
                        (op_name, op_name, source_id),
                    )
                    operator_id = cur.fetchone()[0]
                cur.execute(
                    """INSERT INTO transit_route(source_route_id,route_code,name,operator_id,fare_vnd,frequency_text,source_id,raw)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT(source_id,source_route_id) DO UPDATE SET
                         route_code=EXCLUDED.route_code,name=EXCLUDED.name,operator_id=COALESCE(EXCLUDED.operator_id,transit_route.operator_id),
                         fare_vnd=COALESCE(EXCLUDED.fare_vnd,transit_route.fare_vnd),frequency_text=EXCLUDED.frequency_text,
                         raw=EXCLUDED.raw,updated_at=now()""",
                    (
                        r["source_route_id"], r.get("route_code"), r.get("name"), operator_id,
                        fare_to_int(r.get("fare")), r.get("frequency"), source_id,
                        json.dumps(r.get("raw", {}), ensure_ascii=False),
                    ),
                )

            # Stops
            for s in stops:
                cur.execute(
                    """INSERT INTO transit_stop(source_stop_id,name,street,geom,source_id,raw)
                       VALUES(%s,%s,%s,ST_SetSRID(ST_Point(%s,%s),4326),%s,%s::jsonb)
                       ON CONFLICT(source_id,source_stop_id) DO UPDATE SET
                         name=EXCLUDED.name,street=EXCLUDED.street,geom=EXCLUDED.geom,raw=EXCLUDED.raw,updated_at=now()""",
                    (
                        s["source_stop_id"], s.get("name"), s.get("street"), s["lon"], s["lat"], source_id,
                        json.dumps(s.get("raw", {}), ensure_ascii=False),
                    ),
                )

            cur.execute("SELECT source_route_id,id,route_code FROM transit_route WHERE source_id=%s", (source_id,))
            route_by_id = {}
            route_by_code = {}
            for source_route_id, dbid, route_code in cur.fetchall():
                route_by_id[str(source_route_id)] = dbid
                if route_code:
                    route_by_code[str(route_code).upper()] = dbid

            cur.execute("SELECT source_stop_id,id FROM transit_stop WHERE source_id=%s", (source_id,))
            stop_by_id = {str(k): v for k, v in cur.fetchall()}

            # Ensure directions seen in route_stops/direction files exist.
            direction_rows = {(str(d["source_route_id"]), int(d.get("direction", 0))): d for d in directions}
            for rs in route_stops:
                direction_rows.setdefault((str(rs["source_route_id"]), int(rs.get("direction", 0))), {
                    "source_route_id": str(rs["source_route_id"]), "direction": int(rs.get("direction", 0))
                })

            for (source_route_id, direction), d in direction_rows.items():
                route_dbid = route_by_id.get(source_route_id)
                if not route_dbid:
                    continue
                cur.execute(
                    """INSERT INTO transit_route_direction(route_id,direction,headsign,origin,destination,raw_route_text)
                       VALUES(%s,%s,%s,%s,%s,%s)
                       ON CONFLICT(route_id,direction) DO UPDATE SET
                         headsign=COALESCE(EXCLUDED.headsign,transit_route_direction.headsign),
                         origin=COALESCE(EXCLUDED.origin,transit_route_direction.origin),
                         destination=COALESCE(EXCLUDED.destination,transit_route_direction.destination),
                         raw_route_text=COALESCE(EXCLUDED.raw_route_text,transit_route_direction.raw_route_text)""",
                    (route_dbid, direction, d.get("headsign"), d.get("origin"), d.get("destination"), d.get("raw_route_text")),
                )

            cur.execute(
                """SELECT tr.source_route_id, d.direction, d.id
                   FROM transit_route_direction d
                   JOIN transit_route tr ON tr.id=d.route_id
                   WHERE tr.source_id=%s""", (source_id,)
            )
            dir_dbid = {(str(rid), int(direction)): did for rid, direction, did in cur.fetchall()}

            # Ordered mappings captured from route-detail responses.
            inserted_route_stops = 0
            for rs in route_stops:
                did = dir_dbid.get((str(rs["source_route_id"]), int(rs.get("direction", 0))))
                sid = stop_by_id.get(str(rs["source_stop_id"]))
                if not did or not sid:
                    continue
                cur.execute(
                    """INSERT INTO transit_route_stop(route_direction_id,stop_id,stop_sequence)
                       VALUES(%s,%s,%s)
                       ON CONFLICT(route_direction_id,stop_sequence) DO UPDATE SET stop_id=EXCLUDED.stop_id""",
                    (did, sid, int(rs["stop_sequence"])),
                )
                inserted_route_stops += 1

            # Unordered memberships from FleetOver go to a separate table.
            # They are useful for discovery/completeness but must never be treated as stop order.
            membership_added = 0
            for m in memberships:
                token = str(m["route_token"]).upper()
                route_dbid = route_by_code.get(token) or route_by_id.get(str(m["route_token"]))
                sid = stop_by_id.get(str(m["source_stop_id"]))
                if not route_dbid or not sid:
                    continue
                cur.execute(
                    """INSERT INTO transit_stop_route_membership(route_id,stop_id,source_id,raw)
                       VALUES(%s,%s,%s,%s::jsonb)
                       ON CONFLICT(route_id,stop_id) DO UPDATE SET raw=EXCLUDED.raw""",
                    (route_dbid, sid, source_id, json.dumps(m, ensure_ascii=False)),
                )
                membership_added += 1

        con.commit()

    print(f"Loaded {len(routes)} routes, {len(stops)} stops, {inserted_route_stops} ordered route-stop rows into PostGIS.")
    if memberships and inserted_route_stops == 0:
        print("NOTE: FleetOver memberships were stored separately because they do not encode stop order.")


if __name__ == "__main__":
    main()
