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
  weight real NOT NULL,
  geom geometry(Point,4326) NOT NULL
);

INSERT INTO basemap.search_place(kind,class,name,detail,info,norm,weight,geom)
SELECT kind, class,
       COALESCE(name, housenumber || ' ' || street),
       NULLIF(concat_ws(', ', CASE WHEN name IS NOT NULL THEN NULLIF(concat_ws(' ', housenumber, street), '') END, district), ''),
       info,
       basemap.norm(concat_ws(' ', name, housenumber, street, alt)),
       CASE WHEN kind = 'place' THEN 0.2 WHEN class IN ('lake','attraction','museum','hospital','university','station','aerodrome') THEN 0.25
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

DELETE FROM basemap.search_place WHERE norm = '';
CREATE INDEX ON basemap.search_place USING gin (norm gin_trgm_ops);
CREATE INDEX ON basemap.search_place USING gist (geom);
CREATE INDEX ON basemap.search_place (class);
ANALYZE basemap.search_place;

CREATE INDEX IF NOT EXISTS idx_road_highway ON road_segment(highway);

CREATE TABLE IF NOT EXISTS basemap.build (id text NOT NULL);
TRUNCATE basemap.build;
INSERT INTO basemap.build VALUES (to_char(now(), 'YYYYMMDDHH24MISS'));
