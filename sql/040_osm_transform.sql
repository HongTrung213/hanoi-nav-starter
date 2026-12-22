-- Transform osm2pgsql flex raw tables into the navigation schema.
-- Safe to re-run: only OSM-derived rows are replaced.

DO $$
DECLARE
    osm_source_id bigint;
BEGIN
    -- A fresh PostGIS container runs this file before any OSM import.
    IF to_regclass('osm_road_raw') IS NULL THEN
        RAISE NOTICE 'OSM not imported yet, nothing to transform';
        RETURN;
    END IF;

    SELECT id INTO osm_source_id FROM data_source WHERE code='OSM';
    IF osm_source_id IS NULL THEN
        RAISE EXCEPTION 'OSM data_source not initialized';
    END IF;

    DELETE FROM lane_connector
    WHERE from_lane_id IN (
      SELECT l.id FROM lane_segment l JOIN road_segment r ON r.id=l.road_segment_id WHERE r.source_id=osm_source_id
    ) OR to_lane_id IN (
      SELECT l.id FROM lane_segment l JOIN road_segment r ON r.id=l.road_segment_id WHERE r.source_id=osm_source_id
    );
    DELETE FROM lane_segment WHERE road_segment_id IN (SELECT id FROM road_segment WHERE source_id=osm_source_id);
    DELETE FROM traffic_sign WHERE source_id=osm_source_id;
    DELETE FROM enforcement_camera WHERE source_id=osm_source_id;
    DELETE FROM road_segment WHERE source_id=osm_source_id;

    INSERT INTO road_segment(
      osm_way_id,name,highway,direction,lanes,maxspeed_kmh,
      access_car,access_motorcycle,access_bus,oneway,geom,tags,source_id
    )
    SELECT
      way_id,
      tags->>'name',
      tags->>'highway',
      CASE
        WHEN tags->>'oneway'='-1' THEN -1
        WHEN lower(COALESCE(tags->>'oneway','')) IN ('yes','1','true') THEN 1
        ELSE 0
      END,
      CASE WHEN COALESCE(tags->>'lanes','') ~ '^[0-9]+$' THEN (tags->>'lanes')::smallint END,
      CASE
        WHEN COALESCE(tags->>'maxspeed','') ~ '^[0-9]+([ .][0-9]+)?([ ]*km/h)?$'
          THEN regexp_replace(tags->>'maxspeed','[^0-9].*$','')::smallint
        ELSE NULL
      END,
      CASE WHEN lower(COALESCE(tags->>'motor_vehicle',tags->>'vehicle','')) IN ('no','private') THEN false ELSE NULL END,
      CASE WHEN lower(COALESCE(tags->>'motorcycle','')) IN ('no','private') THEN false ELSE NULL END,
      CASE WHEN lower(COALESCE(tags->>'bus','')) IN ('no','private') THEN false ELSE NULL END,
      lower(COALESCE(tags->>'oneway','')) IN ('yes','1','true','-1'),
      geom,
      tags,
      osm_source_id
    FROM osm_road_raw
    WHERE tags ? 'highway' AND geom IS NOT NULL;

    -- One logical lane record per tagged lane. Geometry remains the parent road line;
    -- this is lane guidance metadata, not lane-level positioning.
    INSERT INTO lane_segment(
      road_segment_id,lane_index,direction,turn,change_left,change_right,
      access_car,access_motorcycle,access_bus,maxspeed_kmh,destination,geom,
      source_id,confidence
    )
    SELECT
      r.id,
      gs.i::smallint,
      r.direction,
      CASE
        WHEN turn_parts[gs.i] IS NULL OR turn_parts[gs.i]='' THEN ARRAY[]::text[]
        ELSE string_to_array(turn_parts[gs.i], ';')
      END,
      CASE
        WHEN change_parts[gs.i] IN ('no','not_left','only_right') THEN 'NO'
        WHEN change_parts[gs.i] IN ('yes','only_left','not_right') THEN 'YES'
        ELSE change_parts[gs.i]
      END,
      CASE
        WHEN change_parts[gs.i] IN ('no','not_right','only_left') THEN 'NO'
        WHEN change_parts[gs.i] IN ('yes','only_right','not_left') THEN 'YES'
        ELSE change_parts[gs.i]
      END,
      NULL,
      CASE WHEN motorcycle_parts[gs.i] IN ('no','private') THEN false WHEN motorcycle_parts[gs.i] IN ('yes','designated','permissive') THEN true ELSE NULL END,
      CASE WHEN bus_parts[gs.i] IN ('no','private') THEN false WHEN bus_parts[gs.i] IN ('yes','designated','permissive') THEN true ELSE NULL END,
      CASE
        WHEN COALESCE(maxspeed_parts[gs.i],'') ~ '^[0-9]+' THEN regexp_replace(maxspeed_parts[gs.i],'[^0-9].*$','')::smallint
        ELSE r.maxspeed_kmh
      END,
      destination_parts[gs.i],
      r.geom,
      osm_source_id,
      CASE
        WHEN r.tags ? 'turn:lanes' OR r.tags ? 'change:lanes' OR r.tags ? 'destination:lanes' THEN 0.75
        ELSE 0.55
      END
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
    WHERE r.source_id=osm_source_id
      AND r.lanes IS NOT NULL
      AND r.lanes BETWEEN 1 AND 12;

    INSERT INTO traffic_sign(
      sign_code,sign_type,value_text,heading_deg,geom,source_id,source_ref,confidence,raw
    )
    SELECT
      tags->>'traffic_sign',
      CASE
        WHEN tags->>'highway'='stop' THEN 'STOP'
        WHEN tags->>'highway'='give_way' THEN 'GIVE_WAY'
        ELSE 'TRAFFIC_SIGN'
      END,
      COALESCE(tags->>'maxspeed', tags->>'traffic_sign'),
      CASE WHEN COALESCE(tags->>'direction','') ~ '^[0-9]+([.][0-9]+)?$' THEN (tags->>'direction')::numeric END,
      geom,
      osm_source_id,
      'OSM node ' || node_id,
      0.60,
      tags
    FROM osm_point_raw
    WHERE tags ? 'traffic_sign' OR tags->>'highway' IN ('stop','give_way');

    INSERT INTO enforcement_camera(
      name,camera_type,enforcement_types,heading_deg,geom,source_id,source_ref,confidence,raw
    )
    SELECT
      tags->>'name',
      CASE WHEN tags->>'highway'='speed_camera' THEN 'SPEED_CAMERA' ELSE 'ENFORCEMENT' END,
      CASE
        WHEN tags->>'highway'='speed_camera' THEN ARRAY['SPEED']::text[]
        WHEN tags ? 'enforcement' THEN ARRAY[upper(tags->>'enforcement')]::text[]
        ELSE ARRAY[]::text[]
      END,
      CASE WHEN COALESCE(tags->>'direction','') ~ '^[0-9]+([.][0-9]+)?$' THEN (tags->>'direction')::numeric END,
      geom,
      osm_source_id,
      'OSM node ' || node_id,
      0.55,
      tags
    FROM osm_point_raw
    WHERE tags->>'highway'='speed_camera' OR tags ? 'enforcement';

    -- Associate sign/camera seed points to nearest OSM road when reasonably close.
    -- PostgreSQL does not allow the UPDATE target alias to be referenced from
    -- this FROM LATERAL shape. Use a correlated scalar subquery instead.
    UPDATE traffic_sign s
    SET road_segment_id = (
      SELECT r.id
      FROM road_segment r
      WHERE r.source_id=osm_source_id
        AND r.geom && ST_Expand(s.geom, 0.001)  -- use the map index first
        AND ST_DWithin(r.geom::geography, s.geom::geography, 60)
      ORDER BY ST_Distance(r.geom::geography, s.geom::geography)
      LIMIT 1
    )
    WHERE s.source_id=osm_source_id;

    UPDATE enforcement_camera c
    SET road_segment_id = (
      SELECT r.id
      FROM road_segment r
      WHERE r.source_id=osm_source_id
        AND r.geom && ST_Expand(c.geom, 0.001)  -- use the map index first
        AND ST_DWithin(r.geom::geography, c.geom::geography, 80)
      ORDER BY ST_Distance(r.geom::geography, c.geom::geography)
      LIMIT 1
    )
    WHERE c.source_id=osm_source_id;
END $$;
