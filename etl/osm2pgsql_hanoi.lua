local roads = osm2pgsql.define_way_table('osm_road_raw', {
    { column = 'tags', type = 'jsonb' },
    { column = 'geom', type = 'linestring', projection = 4326, not_null = true },
})

local points = osm2pgsql.define_node_table('osm_point_raw', {
    { column = 'tags', type = 'jsonb' },
    { column = 'geom', type = 'point', projection = 4326, not_null = true },
})

function osm2pgsql.process_way(object)
    if object.tags.highway then
        roads:insert({
            tags = object.tags,
            geom = object:as_linestring(),
        })
    end
end

function osm2pgsql.process_node(object)
    local t = object.tags
    local interesting =
        t.traffic_sign ~= nil or
        t.highway == 'stop' or
        t.highway == 'give_way' or
        t.highway == 'speed_camera' or
        t.enforcement ~= nil

    if interesting then
        points:insert({
            tags = t,
            geom = object:as_point(),
        })
    end
end
