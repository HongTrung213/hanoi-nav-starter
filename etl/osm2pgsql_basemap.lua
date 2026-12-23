-- Basemap + POI import. Everything goes into the separate "basemap" schema, so
-- re-running it never touches the navigation or transit tables.
local S = 'basemap'
local G = 3857

local building = osm2pgsql.define_table({ name = 'building', schema = S,
    ids = { type = 'any', id_column = 'osm_id', type_column = 'osm_type' },
    columns = {
        { column = 'name', type = 'text' },
        { column = 'kind', type = 'text' },
        { column = 'height', type = 'real', not_null = true },
        { column = 'min_height', type = 'real', not_null = true },
        { column = 'estimated', type = 'bool', not_null = true },
        { column = 'geom', type = 'geometry', projection = G, not_null = true },
    } })

local area = osm2pgsql.define_table({ name = 'area', schema = S,
    ids = { type = 'any', id_column = 'osm_id', type_column = 'osm_type' },
    columns = {
        { column = 'kind', type = 'text', not_null = true },
        { column = 'name', type = 'text' },
        { column = 'geom', type = 'geometry', projection = G, not_null = true },
    } })

local line = osm2pgsql.define_way_table('line', {
    { column = 'kind', type = 'text', not_null = true },
    { column = 'name', type = 'text' },
    { column = 'geom', type = 'linestring', projection = G, not_null = true },
}, { schema = S })

local poi = osm2pgsql.define_table({ name = 'poi', schema = S,
    ids = { type = 'any', id_column = 'osm_id', type_column = 'osm_type' },
    columns = {
        { column = 'kind', type = 'text', not_null = true },
        { column = 'class', type = 'text' },
        { column = 'name', type = 'text' },
        { column = 'alt', type = 'text' },
        { column = 'housenumber', type = 'text' },
        { column = 'street', type = 'text' },
        { column = 'district', type = 'text' },
        { column = 'info', type = 'jsonb' },
        { column = 'geom', type = 'point', projection = G, not_null = true },
    } })

-- Small things that only matter close up. Parking is here too, because most car parks have no name.
local detail = osm2pgsql.define_table({ name = 'detail', schema = S,
    ids = { type = 'any', id_column = 'osm_id', type_column = 'osm_type' },
    columns = {
        { column = 'kind', type = 'text', not_null = true },
        { column = 'name', type = 'text' },
        { column = 'geom', type = 'geometry', projection = G, not_null = true },
    } })

-- Which ways each bus or metro line uses. The shapes come from road_segment and line.
local route_way = osm2pgsql.define_table({ name = 'route_way', schema = S,
    ids = { type = 'relation', id_column = 'osm_id' },
    columns = {
        { column = 'way_id', type = 'int8', not_null = true },
        { column = 'kind', type = 'text', not_null = true },
        { column = 'ref', type = 'text' },
        { column = 'colour', type = 'text' },
    } })

-- Provinces (4) and communes (6), to tell apart places with the same name.
local admin = osm2pgsql.define_table({ name = 'admin', schema = S,
    ids = { type = 'any', id_column = 'osm_id', type_column = 'osm_type' },
    columns = {
        { column = 'name', type = 'text', not_null = true },
        { column = 'level', type = 'int', not_null = true },
        { column = 'geom', type = 'geometry', projection = 4326, not_null = true },
    } })

local POI_KEYS = { 'amenity', 'shop', 'tourism', 'leisure', 'healthcare', 'office',
                   'historic', 'railway', 'aeroway' }
local SKIP = { bench = true, waste_basket = true, parking_space = true, yes = true, no = true }
local STATIONS = { station = true, halt = true, subway_entrance = true, tram_stop = true }

local function num(v)
    return v and tonumber((v:gsub(',', '.')):match('^%s*(%d+%.?%d*)')) or nil
end

local function vi_name(t) return t['name:vi'] or t.name end

local INFO = { opening_hours = 'hours', phone = 'phone', ['contact:phone'] = 'phone', website = 'web',
    ['contact:website'] = 'web', cuisine = 'cuisine', ['building:levels'] = 'levels', brand = 'brand', fee = 'fee' }

local function add_poi(t, geom)
    local info = {}
    for k, v in pairs(INFO) do if t[k] then info[v] = t[k] end end
    local row = { name = vi_name(t),
        alt = table.concat({ t.alt_name or '', t.old_name or '', t['name:en'] or '' }, ' '),
        housenumber = t['addr:housenumber'],
        street = t['addr:street'], district = t['addr:district'] or t['addr:subdistrict'],
        info = next(info) and info or nil, geom = geom }
    if t.place and row.name then
        row.kind, row.class = 'place', t.place
    elseif row.name then
        for _, k in ipairs(POI_KEYS) do
            local v = t[k]
            if v and not SKIP[v] and (k ~= 'railway' or STATIONS[v]) then
                row.kind, row.class = 'poi', v
                break
            end
        end
        if not row.kind and t.natural == 'water' then row.kind, row.class = 'poi', 'lake' end
        if not row.kind and t.building and t.building ~= 'no' then
            row.kind, row.class = 'poi', 'building'
        end
    end
    if not row.kind and row.housenumber and row.street then row.kind = 'address' end
    if row.kind then poi:insert(row) end
end

local function building_kind(t)
    local b = t.building
    if t.amenity == 'hospital' or t.amenity == 'clinic' or b == 'hospital' then return 'health' end
    if t.amenity == 'school' or t.amenity == 'university' or t.amenity == 'college' or t.amenity == 'kindergarten'
        or b == 'school' or b == 'university' or b == 'college' or b == 'kindergarten' then return 'school' end
    if t.amenity == 'place_of_worship' or b == 'temple' or b == 'church' or b == 'pagoda' or b == 'shrine'
        or b == 'mosque' or t.historic then return 'worship' end
    if t.office == 'government' or b == 'government' or b == 'public' or b == 'civic' or t.amenity == 'townhall' then return 'public' end
    if b == 'commercial' or b == 'retail' or b == 'office' or b == 'hotel' or b == 'supermarket' or b == 'mall'
        or t.shop or t.tourism == 'hotel' then return 'commercial' end
    if b == 'industrial' or b == 'warehouse' or b == 'factory' then return 'industrial' end
    if b == 'apartments' then return 'apartments' end
end

local AREA = {
    leisure = { pitch = 'pitch', track = 'pitch', playground = 'playground', swimming_pool = 'pool', stadium = 'stadium', sports_centre = 'stadium' },
    landuse = { commercial = 'commercial', retail = 'commercial', construction = 'construction', military = 'military', village_green = 'park', flowerbed = 'park' },
    natural = { scrub = 'scrub', grassland = 'scrub', wetland = 'wetland', sand = 'sand', beach = 'sand' },
    amenity = { parking = 'parking', place_of_worship = 'worship', college = 'campus', kindergarten = 'campus', marketplace = 'commercial' },
    place = { square = 'plaza' },
}

local function area_kind(t)
    if t.natural == 'water' or t.waterway == 'riverbank' or t.landuse == 'reservoir'
        or t.landuse == 'basin' then return 'water' end
    if t.leisure == 'park' or t.leisure == 'garden' or t.leisure == 'golf_course'
        or t.landuse == 'grass' or t.landuse == 'recreation_ground' then return 'park' end
    if t.landuse == 'forest' or t.natural == 'wood' then return 'wood' end
    if t.landuse == 'farmland' or t.landuse == 'orchard' then return 'farm' end
    if t.landuse == 'industrial' then return 'industrial' end
    if t.landuse == 'residential' then return 'residential' end
    if t.landuse == 'cemetery' then return 'cemetery' end
    if t.amenity == 'university' or t.amenity == 'school' or t.amenity == 'hospital' then return 'campus' end
    if t.aeroway == 'aerodrome' then return 'airport' end
    for key, values in pairs(AREA) do
        if t[key] and values[t[key]] then return values[t[key]] end
    end
end

local function do_area(t, geom)
    if (t.building and t.building ~= 'no') or t['building:part'] then
        local h, levels = num(t.height), num(t['building:levels'])
        local estimated = not (h or levels)
        h = h or (levels and levels * 3.3) or 7
        building:insert({ name = vi_name(t), kind = building_kind(t), height = math.min(h, 400),
            min_height = num(t.min_height) or (num(t['building:min_level']) or 0) * 3.3,
            estimated = estimated, geom = geom })
    end
    local k = area_kind(t)
    if k then area:insert({ kind = k, name = vi_name(t), geom = geom }) end
    if t.amenity == 'parking' then detail:insert({ kind = 'parking', name = vi_name(t), geom = geom:centroid() }) end
    add_poi(t, geom:centroid())
end

local BARRIER = { wall = 'wall', city_wall = 'wall', retaining_wall = 'wall', fence = 'fence', hedge = 'hedge' }

function osm2pgsql.process_node(o)
    local t = o.tags
    if t.natural == 'tree' then detail:insert({ kind = 'tree', geom = o:as_point() })
    elseif t.highway == 'crossing' then detail:insert({ kind = 'crossing', geom = o:as_point() })
    elseif t.amenity == 'parking' then detail:insert({ kind = 'parking', name = vi_name(t), geom = o:as_point() }) end
    add_poi(t, o:as_point())
end

function osm2pgsql.process_way(o)
    local t = o.tags
    if t.waterway == 'river' or t.waterway == 'canal' or t.waterway == 'stream' then
        line:insert({ kind = t.waterway, name = vi_name(t), geom = o:as_linestring() })
    elseif t.railway == 'rail' or t.railway == 'subway' or t.railway == 'light_rail' then
        line:insert({ kind = t.railway, name = vi_name(t), geom = o:as_linestring() })
    elseif t.natural == 'tree_row' then
        detail:insert({ kind = 'tree_row', geom = o:as_linestring() })
    elseif t.barrier and BARRIER[t.barrier] then
        line:insert({ kind = BARRIER[t.barrier], geom = o:as_linestring() })
    elseif t.man_made == 'bridge' and o.is_closed then
        area:insert({ kind = 'bridge', geom = o:as_polygon() })
    elseif o.is_closed and (t['area:highway'] or ((t.highway == 'pedestrian' or t.highway == 'footway') and t.area == 'yes')) then
        area:insert({ kind = (t['area:highway'] and t['area:highway'] ~= 'footway' and t['area:highway'] ~= 'pedestrian') and 'asphalt' or 'plaza',
            name = vi_name(t), geom = o:as_polygon() })
    end
    if o.is_closed and not t.highway then do_area(t, o:as_polygon()) end
end

function osm2pgsql.process_relation(o)
    local t = o.tags
    if t.type == 'multipolygon' then do_area(t, o:as_multipolygon()) end
    if t.type == 'boundary' and t.boundary == 'administrative' and t.name and (t.admin_level == '4' or t.admin_level == '6') then
        admin:insert({ name = t.name, level = tonumber(t.admin_level), geom = o:as_multipolygon() })
    end
    if t.type == 'route' and (t.route == 'bus' or t.route == 'subway' or t.route == 'light_rail') then
        for _, m in ipairs(o.members) do
            if m.type == 'w' and not m.role:find('platform') and not m.role:find('stop') then
                route_way:insert({ way_id = m.ref, kind = t.route == 'bus' and 'bus' or 'metro', ref = t.ref, colour = t.colour })
            end
        end
    end
end
