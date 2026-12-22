CREATE TABLE IF NOT EXISTS transit_operator (
  id bigserial PRIMARY KEY,
  source_code text,
  name text NOT NULL,
  source_id bigint REFERENCES data_source(id),
  UNIQUE(source_id,source_code)
);

CREATE TABLE IF NOT EXISTS transit_route (
  id bigserial PRIMARY KEY,
  source_route_id text NOT NULL,
  route_code text,
  name text,
  operator_id bigint REFERENCES transit_operator(id),
  fare_vnd integer,
  frequency_text text,
  start_time text,
  end_time text,
  active boolean NOT NULL DEFAULT true,
  effective_from date,
  effective_to date,
  source_id bigint NOT NULL REFERENCES data_source(id),
  raw jsonb NOT NULL DEFAULT '{}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(source_id,source_route_id)
);

CREATE TABLE IF NOT EXISTS transit_route_direction (
  id bigserial PRIMARY KEY,
  route_id bigint NOT NULL REFERENCES transit_route(id) ON DELETE CASCADE,
  direction smallint NOT NULL,
  headsign text,
  origin text,
  destination text,
  geom geometry(LineString,4326),
  raw_route_text text,
  UNIQUE(route_id,direction)
);
CREATE INDEX IF NOT EXISTS idx_route_direction_geom ON transit_route_direction USING gist(geom);

CREATE TABLE IF NOT EXISTS transit_stop (
  id bigserial PRIMARY KEY,
  source_stop_id text NOT NULL,
  name text,
  street text,
  geom geometry(Point,4326) NOT NULL,
  source_id bigint NOT NULL REFERENCES data_source(id),
  raw jsonb NOT NULL DEFAULT '{}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(source_id,source_stop_id)
);
CREATE INDEX IF NOT EXISTS idx_transit_stop_geom ON transit_stop USING gist(geom);
CREATE INDEX IF NOT EXISTS idx_transit_stop_name_trgm ON transit_stop USING gin(name gin_trgm_ops);

CREATE TABLE IF NOT EXISTS transit_route_stop (
  route_direction_id bigint NOT NULL REFERENCES transit_route_direction(id) ON DELETE CASCADE,
  stop_id bigint NOT NULL REFERENCES transit_stop(id) ON DELETE CASCADE,
  stop_sequence integer NOT NULL,
  PRIMARY KEY(route_direction_id,stop_sequence),
  UNIQUE(route_direction_id,stop_id,stop_sequence)
);

-- Unordered route membership exposed by fields such as FleetOver.
-- This table must NOT be used as stop order for journey planning.
CREATE TABLE IF NOT EXISTS transit_stop_route_membership (
  route_id bigint NOT NULL REFERENCES transit_route(id) ON DELETE CASCADE,
  stop_id bigint NOT NULL REFERENCES transit_stop(id) ON DELETE CASCADE,
  source_id bigint REFERENCES data_source(id),
  raw jsonb NOT NULL DEFAULT '{}'::jsonb,
  PRIMARY KEY(route_id,stop_id)
);
