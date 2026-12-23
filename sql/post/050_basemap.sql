-- Builds the place-search index and tile build id. Safe to re-run.
-- Kept outside sql/*.sql so a fresh PostGIS container does not run it before the import.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;

CREATE OR REPLACE FUNCTION basemap.norm(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$ SELECT trim(regexp_replace(lower(public.unaccent('public.unaccent', normalize(t, NFC))), '[^a-z0-9/]+', ' ', 'g')) $$;

-- "Đường Nguyễn Trãi" and "Phố Bạch Mai" are usually typed without the first word.
CREATE OR REPLACE FUNCTION basemap.street_norm(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$ SELECT regexp_replace(basemap.norm(t), '^(duong|pho) (?=.)', '') $$;

DROP TABLE IF EXISTS basemap.search_place;
CREATE TABLE basemap.search_place (
  id bigserial PRIMARY KEY,
  kind text NOT NULL,          -- place | poi | address | street | bus_stop
  class text,
  name text NOT NULL,
  detail text,
  info jsonb,
  norm text NOT NULL,
  area text NOT NULL DEFAULT '',  -- commune and province without accents, to narrow a search
  weight real NOT NULL,
  geom geometry(Point,4326) NOT NULL
);

-- "Phường Sa Pa" is found by typing "sa pa".
CREATE OR REPLACE FUNCTION basemap.place_norm(t text) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT regexp_replace(basemap.norm(t), '^(phuong|xa|thi tran|thi xa|thanh pho|tinh|quan|huyen|dac khu) (?=.)', '') $$;

INSERT INTO basemap.search_place(kind,class,name,detail,info,norm,weight,geom)
SELECT kind, class,
       COALESCE(name, housenumber || ' ' || street),
       NULLIF(concat_ws(', ', CASE WHEN name IS NOT NULL THEN NULLIF(concat_ws(' ', housenumber, street), '') END, district), ''),
       info,
       CASE WHEN kind = 'place' THEN basemap.place_norm(concat_ws(' ', name, alt)) ELSE basemap.norm(concat_ws(' ', name, housenumber, street, alt)) END,
       CASE WHEN kind = 'place' THEN CASE class WHEN 'city' THEN 0.6 WHEN 'town' THEN 0.35 ELSE 0.2 END WHEN class IN ('lake','attraction','museum','hospital','university','station','aerodrome') THEN 0.25
            WHEN kind = 'poi' THEN 0.1 ELSE 0 END,
       ST_Transform(geom, 4326)
FROM basemap.poi;

-- The same street name exists in many communes: keep one entry per connected cluster.
INSERT INTO basemap.search_place(kind,class,name,norm,weight,geom)
SELECT 'street', min(highway), name, basemap.street_norm(name),
       CASE WHEN bool_or(highway IN ('motorway','trunk','primary','secondary')) THEN 0.4
            WHEN bool_or(highway = 'tertiary') THEN 0.3 ELSE 0.05 END,
       ST_ClosestPoint(ST_Collect(geom), ST_Centroid(ST_Collect(geom)))
FROM (
  SELECT name, highway, geom,
         ST_ClusterDBSCAN(geom, 0.005, 1) OVER (PARTITION BY name) AS c
  FROM road_segment WHERE name IS NOT NULL
) s GROUP BY name, c;

INSERT INTO basemap.search_place(kind,class,name,detail,norm,weight,geom)
SELECT 'bus_stop', 'bus_stop', name, street, basemap.norm(name), 0, geom
FROM transit_stop WHERE COALESCE(name,'') <> '';

-- Well-known towns (seed/towns.csv): since the 2025 mergers the map has no point for many of them.
INSERT INTO basemap.search_place(kind,class,name,detail,norm,weight,geom)
SELECT 'place', 'city', name, CASE WHEN province LIKE '% cũ' THEN 'Tỉnh ' || province END, basemap.norm(name), 0.9, ST_SetSRID(ST_MakePoint(lon, lat), 4326) FROM basemap.town;

INSERT INTO basemap.search_place(kind,class,name,norm,weight,geom)
SELECT 'place', 'commune', a.name, basemap.place_norm(a.name), 0.2, ST_PointOnSurface(a.geom) FROM basemap.admin a
WHERE a.level = 6 AND NOT EXISTS (SELECT 1 FROM basemap.search_place s WHERE s.kind = 'place' AND s.norm = basemap.place_norm(a.name) AND ST_Intersects(s.geom, a.geom));

DELETE FROM basemap.search_place WHERE norm = '';

-- "Trần Phú" exists in every town: add the commune and province to what is shown and searched.
DROP TABLE IF EXISTS basemap.admin_part;
CREATE TABLE basemap.admin_part AS SELECT level, name, ST_Subdivide(ST_MakeValid(geom), 128) AS geom FROM basemap.admin;
CREATE INDEX ON basemap.admin_part USING gist (geom);
ANALYZE basemap.admin_part;
UPDATE basemap.search_place s
SET detail = NULLIF(concat_ws(', ', s.detail, CASE WHEN s.name <> a.commune THEN a.commune END, CASE WHEN s.name <> a.province THEN a.province END), ''),
    area = basemap.norm(concat_ws(' ', a.commune, a.province))
FROM (SELECT p.id, min(x.name) FILTER (WHERE x.level = 6) AS commune, min(x.name) FILTER (WHERE x.level = 4) AS province
      FROM basemap.search_place p JOIN basemap.admin_part x ON ST_Intersects(x.geom, p.geom) GROUP BY p.id) a
WHERE a.id = s.id;

CREATE INDEX ON basemap.search_place USING gin (norm gin_trgm_ops);
CREATE INDEX ON basemap.search_place USING gist (geom);
CREATE INDEX ON basemap.search_place (class);
ANALYZE basemap.search_place;

CREATE INDEX IF NOT EXISTS idx_road_highway ON road_segment(highway);

CREATE TABLE IF NOT EXISTS basemap.build (id text NOT NULL);
TRUNCATE basemap.build;
INSERT INTO basemap.build VALUES (to_char(now(), 'YYYYMMDDHH24MISS'));

-- Close-up details for the map, worked out once here so tiles stay fast.
DROP TABLE IF EXISTS basemap.tree, basemap.crossing, basemap.transit_line;
CREATE TABLE basemap.tree AS  -- crowns as small eight-sided shapes, drawn in 3D
  SELECT ST_Buffer(p, 2.2 + (abs(hashtext(ST_AsText(p))) % 10) / 8.0, 2)::geometry(Polygon,3857) AS geom,
         5 + abs(hashtext(ST_AsText(p))) % 5 AS height
  FROM (SELECT geom AS p FROM basemap.detail WHERE kind = 'tree'
        UNION ALL
        SELECT (ST_DumpPoints(ST_LineInterpolatePoints(geom, LEAST(1, 9 / GREATEST(ST_Length(geom), 9))))).geom
        FROM basemap.detail WHERE kind = 'tree_row') t;
CREATE INDEX ON basemap.tree USING gist (geom);

CREATE TABLE basemap.crossing AS  -- zebra crossings turned to lie across their road
  SELECT c.geom, r.highway AS class, degrees(ST_Azimuth(a.p, b.p))::int AS bearing
  FROM (SELECT geom, ST_Transform(geom, 4326) AS g FROM basemap.detail WHERE kind = 'crossing') c
  CROSS JOIN LATERAL (
    SELECT highway, geom, ST_LineLocatePoint(geom, c.g) AS at FROM road_segment
    WHERE ST_DWithin(geom, c.g, 0.00003) AND highway NOT IN ('footway','path','steps','pedestrian','cycleway','construction','proposed')
    ORDER BY geom <-> c.g LIMIT 1) r
  CROSS JOIN LATERAL (SELECT ST_Transform(ST_LineInterpolatePoint(r.geom, GREATEST(0, r.at - 0.02)), 3857) AS p) a
  CROSS JOIN LATERAL (SELECT ST_Transform(ST_LineInterpolatePoint(r.geom, LEAST(1, r.at + 0.02)), 3857) AS p) b
  WHERE ST_Azimuth(a.p, b.p) IS NOT NULL;
CREATE INDEX ON basemap.crossing USING gist (geom);

CREATE TABLE basemap.transit_line AS
  SELECT 'bus'::text AS kind, w.refs, NULL::text AS colour, ST_Transform(r.geom, 3857)::geometry(LineString,3857) AS geom
  FROM (SELECT way_id, string_agg(DISTINCT ref, ', ' ORDER BY ref) AS refs FROM basemap.route_way WHERE kind = 'bus' GROUP BY 1) w
  JOIN road_segment r ON r.osm_way_id = w.way_id
  UNION ALL
  SELECT 'metro', w.refs, w.colour, l.geom::geometry(LineString,3857)
  FROM (SELECT way_id, string_agg(DISTINCT ref, ', ' ORDER BY ref) AS refs, min(colour) AS colour FROM basemap.route_way WHERE kind = 'metro' GROUP BY 1) w
  JOIN basemap.line l ON l.way_id = w.way_id;
CREATE INDEX ON basemap.transit_line USING gist (geom);
CREATE INDEX ON basemap.detail (kind);
