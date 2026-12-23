package com.hanoiselfnav.app;

import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.hanoiselfnav.nav.Geo;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Set;

/** Place search in the offline database. Accents are optional. */
final class Places {
    static final class Place {
        String kind = "", type = "", name = "", detail = "", mark = "";  // mark: shown before the name in a list
        JSONObject info = new JSONObject();
        double lat, lon, metres, score;

        String typeName() { return TYPE_VI.getOrDefault(type, kind.equals("address") ? "Địa chỉ" : kind.equals("street") ? "Đường phố" : "Địa điểm"); }
    }

    /** Chips on the start screen: label, then the OSM types behind it. */
    static final String[][] CATEGORIES = {
            {"⛽ Xăng", "fuel"}, {"🍜 Ăn uống", "restaurant", "fast_food", "bbq", "food_court"}, {"☕ Cà phê", "cafe"},
            {"🅿️ Gửi xe", "parking", "motorcycle_parking"}, {"🔧 Sửa xe", "motorcycle_repair", "car_repair", "motorcycle"},
            {"🏧 ATM", "atm", "bank"}, {"💊 Nhà thuốc", "pharmacy"}, {"🏥 Bệnh viện", "hospital", "clinic"},
            {"🛒 Siêu thị", "supermarket", "convenience", "mall", "department_store"}, {"⚡ Trạm sạc", "charging_station"},
            {"🏨 Khách sạn", "hotel", "hostel", "guest_house"}, {"🏛️ Tham quan", "attraction", "museum", "monument"},
    };

    private static final Map<String, String> TYPE_VI = new HashMap<>();
    static {
        String[] t = {"restaurant", "Nhà hàng", "cafe", "Quán cà phê", "fast_food", "Đồ ăn nhanh", "fuel", "Trạm xăng", "atm", "ATM",
                "bank", "Ngân hàng", "pharmacy", "Nhà thuốc", "hospital", "Bệnh viện", "clinic", "Phòng khám", "supermarket", "Siêu thị",
                "convenience", "Cửa hàng tiện lợi", "mall", "Trung tâm thương mại", "department_store", "Bách hóa", "hotel", "Khách sạn",
                "hostel", "Nhà nghỉ", "guest_house", "Nhà nghỉ", "parking", "Bãi gửi xe", "motorcycle_parking", "Bãi gửi xe máy",
                "charging_station", "Trạm sạc", "school", "Trường học", "kindergarten", "Trường mầm non", "university", "Trường đại học",
                "college", "Trường cao đẳng", "park", "Công viên", "lake", "Hồ", "museum", "Bảo tàng", "attraction", "Điểm tham quan",
                "monument", "Tượng đài", "place_of_worship", "Nơi thờ tự", "bus_stop", "Điểm dừng xe buýt", "building", "Tòa nhà",
                "police", "Công an", "townhall", "Ủy ban nhân dân", "government", "Cơ quan nhà nước", "marketplace", "Chợ",
                "post_office", "Bưu điện", "station", "Nhà ga", "motorcycle", "Cửa hàng xe máy", "motorcycle_repair", "Sửa xe máy",
                "car_repair", "Sửa ô tô", "bar", "Quán bar", "bbq", "Quán nướng", "aerodrome", "Sân bay", "company", "Công ty", "city", "Thành phố, thị xã", "town", "Thị trấn", "commune", "Phường, xã"};
        for (int i = 0; i < t.length; i += 2) TYPE_VI.put(t[i], t[i + 1]);
    }

    private static final String COLUMNS = "SELECT kind,class,name,detail,info,norm,weight,lat,lon,area FROM place WHERE ";
    private final SQLiteDatabase db;

    Places(File file) { db = SQLiteDatabase.openDatabase(file.getPath(), null, SQLiteDatabase.OPEN_READONLY); }

    static String norm(String s) {
        String t = Normalizer.normalize(s, Normalizer.Form.NFD).replaceAll("\\p{M}+", "").toLowerCase(Locale.ROOT)
                .replace('đ', 'd').replaceAll("[^a-z0-9/]+", " ").trim();
        return t.replaceFirst("^(duong|pho) (?=.)", "");
    }

    List<Place> search(String text, double lat, double lon, int limit) {
        String q = norm(text);
        if (q.isEmpty()) return new ArrayList<>();
        String[] words = q.split(" ");
        StringBuilder where = new StringBuilder();
        String[] args = new String[words.length * 2];
        for (int i = 0; i < words.length; i++) {
            where.append(i == 0 ? "" : " AND ").append("(norm LIKE ? OR area LIKE ?)");
            args[i * 2] = args[i * 2 + 1] = "%" + words[i] + "%";
        }
        // A common word matches tens of thousands of places: keep only the best ones while reading.
        PriorityQueue<Place> top = new PriorityQueue<>((a, b) -> Double.compare(a.score, b.score));
        try (Cursor c = db.rawQuery(COLUMNS + where, args)) {
            while (c.moveToNext()) {
                String norm = c.getString(5), padded = " " + norm + " ";
                if (!norm.contains(words[0])) continue;  // the name comes first, then the commune or province
                double metres = Geo.distance(lat, lon, c.getDouble(7), c.getDouble(8));
                double score = c.getDouble(6) - Math.min(metres / 60000, 0.4) - Math.min(metres / 1_000_000, 0.3)
                        + (norm.equals(q) || (q.startsWith(norm + " ") && !c.isNull(9) && c.getString(9).contains(q.substring(norm.length() + 1))) ? 1.2 : padded.startsWith(" " + q + " ") ? 0.9 : norm.startsWith(q) ? 0.8 : padded.contains(" " + q + " ") ? 0.7 : norm.contains(q) ? 0.4 : 0);
                for (String w : words) if (padded.contains(" " + w + " ")) score += 0.3 / words.length;
                if (top.size() == limit * 4) {
                    if (score <= top.peek().score) continue;
                    top.poll();
                }
                Place p = read(c);
                p.metres = metres;
                p.score = score;
                top.add(p);
            }
        }
        List<Place> all = new ArrayList<>(top);
        all.sort((a, b) -> Double.compare(b.score, a.score));
        return distinct(all, limit);
    }

    List<Place> category(String[] category, double lat, double lon, int limit) {
        String[] types = Arrays.copyOfRange(category, 1, category.length);
        List<Place> all = new ArrayList<>();
        for (double d : new double[]{0.05, 0.3, 10}) {  // look nearby first, further out only when that gives too few
            all.clear();
            String box = String.format(Locale.ROOT, " AND lat BETWEEN %f AND %f AND lon BETWEEN %f AND %f", lat - d, lat + d, lon - d, lon + d);
            try (Cursor c = db.rawQuery(COLUMNS + "kind='poi' AND class IN (" + String.join(",", Collections.nCopies(types.length, "?")) + ")" + box, types)) {
                while (c.moveToNext()) {
                    Place p = read(c);
                    p.metres = Geo.distance(lat, lon, p.lat, p.lon);
                    all.add(p);
                }
            }
            if (all.size() >= limit * 2) break;
        }
        all.sort((a, b) -> Double.compare(a.metres, b.metres));
        return distinct(all, limit);
    }

    /** The place with this name, or the closest one, within some metres of a tapped point. */
    Place near(double lat, double lon, String name, double within) {
        double d = within / 100000;
        Place best = null;
        try (Cursor c = db.rawQuery(COLUMNS + "lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND kind<>'street'",
                new String[]{"" + (lat - d), "" + (lat + d), "" + (lon - d), "" + (lon + d)})) {
            while (c.moveToNext()) {
                if (name != null && !name.equals(c.getString(2))) continue;
                double m = Geo.distance(lat, lon, c.getDouble(7), c.getDouble(8));
                if (m > within || (best != null && m >= best.metres)) continue;
                best = read(c);
                best.metres = m;
            }
        }
        return best;
    }

    private static List<Place> distinct(List<Place> all, int limit) {
        List<Place> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (Place p : all) {
            if (seen.add(p.name + p.kind + Math.round(p.lat / 0.003) + "," + Math.round(p.lon / 0.003))) out.add(p);
            if (out.size() == limit) break;
        }
        return out;
    }

    private static Place read(Cursor c) {
        Place p = new Place();
        p.kind = c.getString(0);
        p.type = c.isNull(1) ? "" : c.getString(1);
        p.name = c.getString(2);
        p.detail = c.isNull(3) ? "" : c.getString(3);
        try {
            if (!c.isNull(4)) p.info = new JSONObject(c.getString(4));
        } catch (JSONException ignored) {
            // A place without details is still useful.
        }
        p.lat = c.getDouble(7);
        p.lon = c.getDouble(8);
        return p;
    }
}
