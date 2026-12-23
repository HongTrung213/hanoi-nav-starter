package com.hanoiselfnav.app;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** Floor plans of a few large buildings, from assets/indoor.json (written by scripts/indoor.py). */
final class Indoor {
    static final class Building {
        String name;
        double south, west, north, east;
        /** As in OpenStreetMap: 0 is the ground floor. */
        int[] levels;
        String features;

        boolean around(double lat, double lon) { return lat > south && lat < north && lon > west && lon < east; }

        int firstLevel() {
            for (int l : levels) if (l == 0) return 0;
            return levels[levels.length - 1];
        }
    }

    final List<Building> buildings = new ArrayList<>();

    Indoor(String json) throws JSONException {
        JSONArray all = new JSONArray(json);
        for (int i = 0; i < all.length(); i++) {
            JSONObject o = all.getJSONObject(i);
            JSONArray b = o.getJSONArray("bounds"), l = o.getJSONArray("levels");
            Building x = new Building();
            x.name = o.getString("name");
            x.south = b.getDouble(0);
            x.west = b.getDouble(1);
            x.north = b.getDouble(2);
            x.east = b.getDouble(3);
            x.levels = new int[l.length()];
            for (int k = 0; k < x.levels.length; k++) x.levels[k] = l.getInt(k);
            x.features = new JSONObject().put("type", "FeatureCollection").put("features", o.getJSONArray("features")).toString();
            buildings.add(x);
        }
    }

    Building at(double lat, double lon) {
        for (Building b : buildings) if (b.around(lat, lon)) return b;
        return null;
    }

    /** Signs in Vietnam call the ground floor 1 and the floors below it B1, B2. */
    static String floorName(int level) { return level < 0 ? "B" + -level : String.valueOf(level + 1); }
}
