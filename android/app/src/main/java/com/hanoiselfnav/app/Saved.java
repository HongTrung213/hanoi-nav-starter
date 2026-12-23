package com.hanoiselfnav.app;

import android.content.SharedPreferences;
import android.util.Log;

import com.hanoiselfnav.nav.Geo;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** Home, work and the places the rider keeps. Stored on this phone only. */
final class Saved {
    private final SharedPreferences prefs;

    Saved(SharedPreferences prefs) { this.prefs = prefs; }

    /** key: "home" or "work". */
    Places.Place get(String key) {
        String s = prefs.getString("saved_" + key, "");
        try {
            return s.isEmpty() ? null : read(new JSONObject(s));
        } catch (JSONException e) {
            Log.e("HanoiNav", "saved " + key, e);
            return null;
        }
    }

    void set(String key, Places.Place p) { prefs.edit().putString("saved_" + key, write(p).toString()).apply(); }

    List<Places.Place> list() {
        List<Places.Place> out = new ArrayList<>();
        try {
            JSONArray a = new JSONArray(prefs.getString("saved_list", "[]"));
            for (int i = 0; i < a.length(); i++) out.add(read(a.getJSONObject(i)));
        } catch (JSONException e) {
            Log.e("HanoiNav", "saved list", e);
        }
        return out;
    }

    boolean has(Places.Place p) {
        for (Places.Place x : list()) if (same(x, p)) return true;
        return false;
    }

    /** Keeps the place, or forgets it when it was already kept. */
    void toggle(Places.Place p) {
        List<Places.Place> all = list();
        if (!all.removeIf(x -> same(x, p))) all.add(0, p);
        JSONArray a = new JSONArray();
        for (Places.Place x : all) a.put(write(x));
        prefs.edit().putString("saved_list", a.toString()).apply();
    }

    private static boolean same(Places.Place a, Places.Place b) { return a.name.equals(b.name) && Geo.distance(a.lat, a.lon, b.lat, b.lon) < 30; }

    private static JSONObject write(Places.Place p) {
        try {
            return new JSONObject().put("kind", p.kind).put("type", p.type).put("name", p.name).put("detail", p.detail).put("info", p.info).put("lat", p.lat).put("lon", p.lon);
        } catch (JSONException e) {
            throw new IllegalArgumentException(e);
        }
    }

    private static Places.Place read(JSONObject o) throws JSONException {
        Places.Place p = new Places.Place();
        p.kind = o.optString("kind");
        p.type = o.optString("type");
        p.name = o.getString("name");
        p.detail = o.optString("detail");
        if (o.has("info")) p.info = o.getJSONObject("info");
        p.lat = o.getDouble("lat");
        p.lon = o.getDouble("lon");
        return p;
    }
}
