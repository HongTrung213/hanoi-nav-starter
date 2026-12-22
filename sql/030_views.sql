CREATE OR REPLACE VIEW v_navigation_hazards AS
SELECT id, 'SIGN'::text AS kind, sign_type AS subtype, geom, heading_deg,
       road_segment_id, confidence, source_ref, raw
FROM traffic_sign
UNION ALL
SELECT id, 'CAMERA'::text AS kind, camera_type AS subtype, geom, heading_deg,
       road_segment_id, confidence, source_ref, raw
FROM enforcement_camera;
