CREATE TABLE IF NOT EXISTS data_source (
  id bigserial PRIMARY KEY,
  code text UNIQUE NOT NULL,
  name text NOT NULL,
  source_url text,
  source_type text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO data_source(code,name,source_url,source_type) VALUES
('OSM','OpenStreetMap','https://www.openstreetmap.org','MAP'),
('TIMBUS','Timbus Hà Nội','http://timbus.vn','TRANSIT'),
('HANOI_GOV','Hà Nội official sources','https://hanoi.gov.vn','OFFICIAL'),
('FIELD_SURVEY','Field survey',NULL,'SURVEY'),
('USER_REPORT','User report',NULL,'CROWD')
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS road_segment (
  id bigserial PRIMARY KEY,
  osm_way_id bigint,
  name text,
  highway text,
  direction smallint NOT NULL DEFAULT 0,
  lanes smallint,
  maxspeed_kmh smallint,
  access_car boolean,
  access_motorcycle boolean,
  access_bus boolean,
  oneway boolean,
  geom geometry(LineString,4326) NOT NULL,
  tags jsonb NOT NULL DEFAULT '{}'::jsonb,
  source_id bigint REFERENCES data_source(id),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_road_geom ON road_segment USING gist(geom);
CREATE INDEX IF NOT EXISTS idx_road_osm_way ON road_segment(osm_way_id);

CREATE TABLE IF NOT EXISTS lane_segment (
  id bigserial PRIMARY KEY,
  road_segment_id bigint NOT NULL REFERENCES road_segment(id) ON DELETE CASCADE,
  lane_index smallint NOT NULL,
  direction smallint NOT NULL DEFAULT 0,
  turn text[],
  change_left text,
  change_right text,
  access_car boolean,
  access_motorcycle boolean,
  access_bus boolean,
  maxspeed_kmh smallint,
  destination text,
  geom geometry(LineString,4326),
  source_id bigint REFERENCES data_source(id),
  confidence numeric(4,3) NOT NULL DEFAULT 0.5,
  verified_at timestamptz,
  UNIQUE(road_segment_id,lane_index,direction)
);
CREATE INDEX IF NOT EXISTS idx_lane_geom ON lane_segment USING gist(geom);

CREATE TABLE IF NOT EXISTS lane_connector (
  id bigserial PRIMARY KEY,
  from_lane_id bigint NOT NULL REFERENCES lane_segment(id) ON DELETE CASCADE,
  to_lane_id bigint NOT NULL REFERENCES lane_segment(id) ON DELETE CASCADE,
  movement text NOT NULL,
  allowed boolean NOT NULL DEFAULT true,
  source_id bigint REFERENCES data_source(id),
  confidence numeric(4,3) NOT NULL DEFAULT 0.5,
  UNIQUE(from_lane_id,to_lane_id)
);

CREATE TABLE IF NOT EXISTS traffic_sign (
  id bigserial PRIMARY KEY,
  sign_code text,
  sign_type text NOT NULL,
  value_text text,
  road_segment_id bigint REFERENCES road_segment(id),
  affected_direction smallint,
  heading_deg numeric(6,2),
  geom geometry(Point,4326) NOT NULL,
  effective_from timestamptz,
  effective_to timestamptz,
  source_id bigint REFERENCES data_source(id),
  source_ref text,
  confidence numeric(4,3) NOT NULL DEFAULT 0.5,
  verified_at timestamptz,
  raw jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_sign_geom ON traffic_sign USING gist(geom);
CREATE INDEX IF NOT EXISTS idx_sign_road ON traffic_sign(road_segment_id);

CREATE TABLE IF NOT EXISTS enforcement_zone (
  id bigserial PRIMARY KEY,
  name text NOT NULL,
  zone_type text NOT NULL,
  enforcement_types text[] NOT NULL DEFAULT '{}',
  geom geometry(Geometry,4326) NOT NULL,
  source_id bigint REFERENCES data_source(id),
  source_ref text,
  confidence numeric(4,3) NOT NULL DEFAULT 0.5,
  verified_at timestamptz,
  raw jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_enforcement_zone_geom ON enforcement_zone USING gist(geom);

CREATE TABLE IF NOT EXISTS enforcement_camera (
  id bigserial PRIMARY KEY,
  name text,
  camera_type text NOT NULL DEFAULT 'UNKNOWN',
  enforcement_types text[] NOT NULL DEFAULT '{}',
  road_segment_id bigint REFERENCES road_segment(id),
  heading_deg numeric(6,2),
  geom geometry(Point,4326) NOT NULL,
  source_id bigint REFERENCES data_source(id),
  source_ref text,
  confidence numeric(4,3) NOT NULL DEFAULT 0.5,
  verified_at timestamptz,
  raw jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_camera_geom ON enforcement_camera USING gist(geom);
