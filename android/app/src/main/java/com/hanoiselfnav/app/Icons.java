package com.hanoiselfnav.app;

import com.hanoiselfnav.nav.Hazard;

import java.util.HashMap;
import java.util.Map;

/** Which picture stands for what. The pictures come from scripts/build_icons.py. */
final class Icons {
    private static final Map<String, Integer> TYPES = new HashMap<>(), LAYERS = new HashMap<>();

    private static void put(int icon, String... types) { for (String t : types) TYPES.put(t, icon); }

    static {
        put(R.drawable.ic_fuel, "fuel");
        put(R.drawable.ic_food, "restaurant", "fast_food", "bbq", "food_court");
        put(R.drawable.ic_cafe, "cafe", "bar");
        put(R.drawable.ic_parking, "parking", "motorcycle_parking");
        put(R.drawable.ic_repair, "motorcycle_repair", "car_repair", "motorcycle");
        put(R.drawable.ic_bank, "atm", "bank");
        put(R.drawable.ic_pharmacy, "pharmacy");
        put(R.drawable.ic_hospital, "hospital", "clinic");
        put(R.drawable.ic_shop, "supermarket", "convenience", "mall", "department_store", "marketplace");
        put(R.drawable.ic_charging, "charging_station");
        put(R.drawable.ic_hotel, "hotel", "hostel", "guest_house");
        put(R.drawable.ic_sight, "attraction", "museum", "monument", "place_of_worship", "townhall", "government");
        put(R.drawable.ic_tree, "park", "lake");
        put(R.drawable.ic_bus, "bus_stop");
        put(R.drawable.ic_train, "station");
        put(R.drawable.ic_building, "building", "school", "kindergarten", "university", "college", "company", "police", "post_office");
        LAYERS.put("cameras", R.drawable.ic_camera);
        LAYERS.put("signs", R.drawable.ic_signal);
        LAYERS.put("zones", R.drawable.ic_zone);
        LAYERS.put("limits", R.drawable.ic_speed);
        LAYERS.put("transit", R.drawable.ic_bus);
        LAYERS.put("parking", R.drawable.ic_parking);
        LAYERS.put("places", R.drawable.ic_place);
        LAYERS.put("houses", R.drawable.ic_number);
        LAYERS.put("terrain", R.drawable.ic_terrain);
        LAYERS.put("buildings", R.drawable.ic_building);
        LAYERS.put("trees", R.drawable.ic_tree);
    }

    private Icons() {}

    static int type(String type) { return TYPES.getOrDefault(type, R.drawable.ic_place); }

    static int layer(String id) { return LAYERS.getOrDefault(id, R.drawable.ic_layers); }

    static int of(Places.Place p) {
        if (p.icon != 0) return p.icon;
        return p.kind.equals("here") ? R.drawable.ic_locate : p.kind.equals("street") ? R.drawable.ic_street : p.kind.equals("address") ? R.drawable.ic_number : type(p.type);
    }

    static int of(Hazard h) {
        switch (h.kind) {
            case Hazard.SIGNAL: return R.drawable.ic_signal;
            case Hazard.BUMP: return R.drawable.ic_bump;
            case Hazard.RAIL: return R.drawable.ic_train;
            case Hazard.TOLL: return R.drawable.ic_toll;
            case Hazard.HEIGHT: return R.drawable.ic_height;
            case Hazard.CAMERA: return R.drawable.ic_camera;
            case Hazard.SPEED_CAMERA: case Hazard.SIGN_SPEED: return R.drawable.ic_speed;
            case Hazard.CURVE: return R.drawable.ic_curve;
            case Hazard.STEEP: return R.drawable.ic_steep;
            case Hazard.ZONE: return R.drawable.ic_forbidden;
            default: return h.note.startsWith("Cấm") || h.note.startsWith("Đường cấm") ? R.drawable.ic_forbidden : R.drawable.ic_warning;
        }
    }

    /** Red for what brings a fine, dark for the rest. */
    static int colour(Hazard h) {
        boolean fine = h.kind == Hazard.CAMERA || h.kind == Hazard.SPEED_CAMERA || h.kind == Hazard.ZONE || of(h) == R.drawable.ic_forbidden;
        return fine ? R.color.danger : R.color.on_warn;
    }
}
