package com.hanoiselfnav.app;

import android.content.Context;

import com.hanoiselfnav.nav.Hazard;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** Cameras, bumps and signs the rider adds. Kept only on this phone. */
final class Reports {
    /** Label, warning kind, value, note. */
    static final Object[][] TYPES = {
            {"📷 Camera phạt nguội", Hazard.CAMERA, 2, ""}, {"📸 Camera bắn tốc độ", Hazard.SPEED_CAMERA, 0, ""},
            {"⚠️ Gờ giảm tốc", Hazard.BUMP, 0, ""}, {"🚦 Đèn giao thông", Hazard.SIGNAL, 0, ""},
            {"⛔ Cấm rẽ trái", Hazard.SIGN, 0, "Cấm rẽ trái"}, {"⛔ Cấm rẽ phải", Hazard.SIGN, 0, "Cấm rẽ phải"},
            {"⛔ Cấm quay đầu", Hazard.SIGN, 0, "Cấm quay đầu"}, {"⛔ Đường cấm", Hazard.SIGN, 0, "Đường cấm"},
    };

    private final File file;
    final List<Hazard> items = new ArrayList<>();

    Reports(Context context) {
        file = new File(context.getFilesDir(), "reports.json");
        if (!file.exists()) return;
        try {
            JSONArray a = new JSONArray(new String(Pack.read(new FileInputStream(file)), StandardCharsets.UTF_8));
            for (int i = 0; i < a.length(); i++) {
                JSONObject o = a.getJSONObject(i);
                items.add(new Hazard(o.getInt("kind"), o.getInt("value"), o.getString("note"), o.getDouble("lat"), o.getDouble("lon")));
            }
        } catch (IOException | JSONException e) {
            items.clear();
        }
    }

    void add(int type, double lat, double lon) throws IOException {
        Object[] t = TYPES[type];
        items.add(new Hazard((int) t[1], (int) t[2], (String) t[3], lat, lon));
        save();
    }

    void remove(int index) throws IOException {
        items.remove(index);
        save();
    }

    private void save() throws IOException {
        JSONArray a = new JSONArray();
        try {
            for (Hazard h : items) {
                a.put(new JSONObject().put("kind", h.kind).put("value", h.value).put("note", h.note).put("lat", h.lat).put("lon", h.lon));
            }
        } catch (JSONException e) {
            throw new IOException(e);
        }
        File next = new File(file.getPath() + ".new");
        try (FileOutputStream out = new FileOutputStream(next)) {
            out.write(a.toString().getBytes(StandardCharsets.UTF_8));
        }
        if (!next.renameTo(file)) throw new IOException("Không lưu được");
    }
}
