package com.hanoiselfnav.app;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import com.hanoiselfnav.nav.AutoTrip;
import com.hanoiselfnav.nav.Geo;
import com.hanoiselfnav.nav.RoadGraph;
import com.hanoiselfnav.nav.TripMeter;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Trips the rider has made. Kept only on this phone, and left out of Google's backup (res/xml/backup_rules.xml). */
final class History extends SQLiteOpenHelper {
    static final class Trip {
        long id, began, ended;  // milliseconds since 1970
        int mode;
        double metres, moving, top;
        String start = "", finish = "";
        double[] lat = {}, lon = {};
        /** Only while it is being recorded. */
        TripMeter meter;
        private long clock;
        private double firstLat, firstLon, reach;

        double average() { return moving < 1 ? 0 : metres / moving * 3.6; }
    }

    interface Namer { String at(double lat, double lon); }

    static final int SHORTEST_M = 50;
    /** The mode of a trip recorded in the background: nobody said what they were riding. */
    static final int AUTO = -1;
    private static History one;
    /** Trips still being recorded, by the screen or by TrackService. */
    private final Set<Long> live = new HashSet<>();

    static synchronized History of(Context c) {
        if (one == null) one = new History(c.getApplicationContext());
        return one;
    }

    private History(Context c) {
        super(c, "history.db", null, 1);
        setWriteAheadLoggingEnabled(true);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE trips(id INTEGER PRIMARY KEY AUTOINCREMENT, mode INT, began INT, ended INT, metres REAL, moving REAL, top REAL, start TEXT, finish TEXT)");
        db.execSQL("CREATE INDEX trips_began ON trips(began)");
        db.execSQL("CREATE TABLE points(trip INT, t INT, lat REAL, lon REAL, kmh REAL, PRIMARY KEY(trip, t)) WITHOUT ROWID");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int from, int to) { }

    Trip begin(int mode) {
        Trip t = new Trip();
        t.mode = mode;
        t.meter = new TripMeter();
        return t;
    }

    /** Saved at every kept fix, so a flat battery loses nothing.
     *  @param now the calendar time, @param clock a clock that only goes forward */
    synchronized void add(Trip t, double lat, double lon, double accuracy, double kmh, long now, long clock, Namer names) {
        if (!t.meter.add(lat, lon, accuracy, kmh, clock)) return;
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            if (t.id == 0) {
                t.began = now;
                t.clock = clock;
                t.start = names.at(lat, lon);
                t.firstLat = lat;
                t.firstLon = lon;
                t.id = db.insertOrThrow("trips", null, row(t));
                live.add(t.id);
            }
            t.reach = Math.max(t.reach, Geo.distance(t.firstLat, t.firstLon, lat, lon));
            t.ended = t.began + clock - t.clock;
            t.metres = t.meter.metres;
            t.moving = t.meter.movingSeconds;
            t.top = t.meter.topKmh;
            ContentValues p = new ContentValues();
            p.put("trip", t.id);
            p.put("t", clock - t.clock);
            p.put("lat", lat);
            p.put("lon", lon);
            p.put("kmh", kmh);
            db.insertWithOnConflict("points", null, p, SQLiteDatabase.CONFLICT_REPLACE);
            db.update("trips", row(t), "id=" + t.id, null);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    private static ContentValues row(Trip t) {
        ContentValues v = new ContentValues();
        v.put("mode", t.mode);
        v.put("began", t.began);
        v.put("ended", t.ended);
        v.put("metres", t.metres);
        v.put("moving", t.moving);
        v.put("top", t.top);
        v.put("start", t.start);
        v.put("finish", t.finish);
        return v;
    }

    /** This trip gets no more points. */
    synchronized void end(Trip t) { live.remove(t.id); }

    synchronized boolean isLive(long id) { return live.contains(id); }

    /** Ends a trip recorded in the background. @return whether it was worth keeping */
    synchronized boolean finishAuto(Trip t) {
        if (t.id == 0) return false;
        live.remove(t.id);
        if (!AutoTrip.worth(t.metres, t.reach)) {
            delete(t.id);
            return false;
        }
        if (AutoTrip.onFoot(t.metres, t.moving, t.top)) {
            t.mode = RoadGraph.FOOT;
            ContentValues v = new ContentValues();
            v.put("mode", t.mode);
            getWritableDatabase().update("trips", v, "id=" + t.id, null);
        }
        return true;
    }

    /** Tidies the trips that have ended, also those cut off when the phone switched off: forgets the very short ones and names both ends of the others. */
    synchronized void close(Namer names) {
        SQLiteDatabase db = getWritableDatabase();
        String ended = "id NOT IN (" + android.text.TextUtils.join(",", live) + ")", small = "metres < " + SHORTEST_M + " AND " + ended;
        db.execSQL("DELETE FROM points WHERE trip IN (SELECT id FROM trips WHERE " + small + ")");
        db.execSQL("DELETE FROM trips WHERE " + small);
        for (String[] end : new String[][]{{"start", "ASC"}, {"finish", "DESC"}}) {
            String point = " FROM points WHERE trip = id ORDER BY t " + end[1] + " LIMIT 1)";
            try (Cursor c = db.rawQuery("SELECT id, (SELECT lat" + point + ", (SELECT lon" + point + " FROM trips WHERE " + end[0] + " = '' AND " + ended, null)) {
                while (c.moveToNext()) name(c.getLong(0), end[0], names.at(c.getDouble(1), c.getDouble(2)));
            }
        }
    }

    /** Where a trip ended. */
    void name(long id, String finish) { name(id, "finish", finish); }

    private void name(long id, String end, String place) {
        ContentValues v = new ContentValues();
        v.put(end, place.isEmpty() ? "?" : place);
        getWritableDatabase().update("trips", v, "id=" + id, null);
    }

    synchronized void delete(long id) {
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            db.delete("points", "trip=" + id, null);
            db.delete("trips", "id=" + id, null);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    /** Newest first. */
    List<Trip> between(long from, long to) {
        List<Trip> out = new ArrayList<>();
        try (Cursor c = getReadableDatabase().rawQuery("SELECT id, mode, began, ended, metres, moving, top, start, finish FROM trips WHERE began >= " + from + " AND began < " + to + " ORDER BY began DESC", null)) {
            while (c.moveToNext()) {
                Trip t = new Trip();
                t.id = c.getLong(0);
                t.mode = c.getInt(1);
                t.began = c.getLong(2);
                t.ended = c.getLong(3);
                t.metres = c.getDouble(4);
                t.moving = c.getDouble(5);
                t.top = c.getDouble(6);
                t.start = c.getString(7);
                t.finish = c.getString(8);
                out.add(t);
            }
        }
        return out;
    }

    /** When the first trip began, or now if there is none. */
    long first() {
        try (Cursor c = getReadableDatabase().rawQuery("SELECT min(began) FROM trips", null)) {
            return c.moveToNext() && !c.isNull(0) ? c.getLong(0) : System.currentTimeMillis();
        }
    }

    void loadLine(Trip t) {
        try (Cursor c = getReadableDatabase().rawQuery("SELECT lat, lon FROM points WHERE trip = " + t.id + " ORDER BY t", null)) {
            t.lat = new double[c.getCount()];
            t.lon = new double[c.getCount()];
            for (int i = 0; c.moveToNext(); i++) {
                t.lat[i] = c.getDouble(0);
                t.lon[i] = c.getDouble(1);
            }
        }
    }
}
