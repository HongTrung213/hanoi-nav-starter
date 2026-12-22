-- Basemap + POI import. Everything goes into the separate "basemap" schema, so
-- re-running it never touches the navigation or transit tables.
local S = 'basemap'
local G = 3857

local building = osm2pgsql.define_table({ name = 'building', schema = S,
    ids = { type = 'any', id_column = 'osm_id', type_column = 'osm_type' },
    columns = {
        { column = 'name', type = 'text' },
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
end

local function do_area(t, geom)
    if (t.building and t.building ~= 'no') or t['building:part'] then
        local h, levels = num(t.height), num(t['building:levels'])
        local estimated = not (h or levels)
        h = h or (levels and levels * 3.3) or 7
        building:insert({ name = vi_name(t), height = math.min(h, 400),
            min_height = num(t.min_height) or (num(t['building:min_level']) or 0) * 3.3,
            estimated = estimated, geom = geom })
    end
    local k = area_kind(t)
    if k then area:insert({ kind = k, name = vi_name(t), geom = geom }) end
    add_poi(t, geom:centroid())
end

function osm2pgsql.process_node(o) add_poi(o.tags, o:as_point()) end

function osm2pgsql.process_way(o)
    local t = o.tags
    if t.waterway == 'river' or t.waterway == 'canal' or t.waterway == 'stream' then
        line:insert({ kind = t.waterway, name = vi_name(t), geom = o:as_linestring() })
    elseif t.railway == 'rail' or t.railway == 'subway' or t.railway == 'light_rail' then
        line:insert({ kind = t.railway, name = vi_name(t), geom = o:as_linestring() })
    end
    if o.is_closed and not t.highway then do_area(t, o:as_polygon()) end
end

function osm2pgsql.process_relation(o)
    if o.tags.type == 'multipolygon' then do_area(o.tags, o:as_multipolygon()) end
end
