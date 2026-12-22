package com.hanoiselfnav.nav;

/** Flat-earth geometry, accurate to well under 0.1 % inside Hanoi. */
public final class Geo {
    private static final double M_LAT = 110946.0, M_LON = 111319.49;

    private Geo() {}

    public static double distance(double aLat, double aLon, double bLat, double bLon) {
        double y = (bLat - aLat) * M_LAT, x = (bLon - aLon) * M_LON * Math.cos(Math.toRadians((aLat + bLat) / 2));
        return Math.sqrt(x * x + y * y);
    }

    public static double bearing(double aLat, double aLon, double bLat, double bLon) {
        double y = (bLat - aLat) * M_LAT, x = (bLon - aLon) * M_LON * Math.cos(Math.toRadians(aLat));
        double d = Math.toDegrees(Math.atan2(x, y));
        return d < 0 ? d + 360 : d;
    }

    /** Fraction 0..1 of the closest point on a-b to p. */
    static double project(double aLat, double aLon, double bLat, double bLon, double pLat, double pLon) {
        double k = Math.cos(Math.toRadians(aLat)) * M_LON;
        double vx = (bLon - aLon) * k, vy = (bLat - aLat) * M_LAT, wx = (pLon - aLon) * k, wy = (pLat - aLat) * M_LAT;
        double q = vx * vx + vy * vy;
        return q < 1e-9 ? 0 : Math.max(0, Math.min(1, (wx * vx + wy * vy) / q));
    }

    /** Heading change from a to b, right positive, -180..180. */
    static double turn(double a, double b) {
        double d = (b - a) % 360;
        return d > 180 ? d - 360 : d < -180 ? d + 360 : d;
    }
}
