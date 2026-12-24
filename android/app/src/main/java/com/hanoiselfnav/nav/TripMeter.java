package com.hanoiselfnav.nav;

/** Distance, moving time and top speed from GPS fixes. Leaves out the wandering of a phone that stands still. */
public final class TripMeter {
    private static final double MAX_ACCURACY_M = 40, MAX_KMH = 250, MOVING_KMH = 2;

    public double metres, movingSeconds, topKmh;
    /** Time of the last kept fix. */
    public long keptMs;
    private double keptLat, keptLon, lastLat, lastLon, lastKmh;
    private long lastMs;
    private boolean begun, seen;

    /** @param ms a clock that only goes forward
     *  @return whether this fix belongs in the drawn line */
    public boolean add(double lat, double lon, double accuracy, double kmh, long ms) {
        if (accuracy > MAX_ACCURACY_M) return false;
        if (!begun) {
            // The first position after a start is often an old one, so begin at one that agrees with the one before.
            if (seen && ms <= lastMs) return false;
            begun = seen && Geo.distance(lastLat, lastLon, lat, lon) / (ms - lastMs) * 3600 <= MAX_KMH;
            seen = true;
            keptLat = lastLat = lat;
            keptLon = lastLon = lon;
            keptMs = lastMs = ms;
            lastKmh = kmh;
            return begun;
        }
        if (ms <= lastMs) return false;
        double d = Geo.distance(keptLat, keptLon, lat, lon), step = Geo.distance(lastLat, lastLon, lat, lon);
        if (step / (ms - lastMs) * 3600 > MAX_KMH) return false;  // a jump between tall buildings
        double gap = (ms - lastMs) / 1000.0;
        // In a tunnel there is no speed to go by, only where it began and ended.
        boolean moving = gap <= 3 ? kmh > MOVING_KMH : step / gap * 3.6 > MOVING_KMH;
        if (moving) movingSeconds += gap;
        topKmh = Math.max(topKmh, Math.min(kmh, lastKmh));  // one odd reading is not a top speed
        lastLat = lat;
        lastLon = lon;
        lastMs = ms;
        lastKmh = kmh;
        if (d < Math.max(8, accuracy / 2) || (kmh <= MOVING_KMH && d < Math.max(60, accuracy * 3))) return false;  // a parked phone wanders
        metres += d;
        keptLat = lat;
        keptLon = lon;
        keptMs = ms;
        return true;
    }

    /** Speed between two fixes, for phones that do not report one. 0 when they are too rough to tell. */
    public static double speed(double aLat, double aLon, double aAccuracy, long aMs, double bLat, double bLon, double bAccuracy, long bMs) {
        double s = (bMs - aMs) / 1000.0, d = Geo.distance(aLat, aLon, bLat, bLon);
        return s < 0.5 || s > 10 || Math.max(aAccuracy, bAccuracy) > 25 || d < 3 ? 0 : d / s * 3.6;
    }
}
