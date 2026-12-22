package com.hanoiselfnav.app;

import org.maplibre.geojson.Point;

import java.util.ArrayList;
import java.util.List;

public final class Polyline6 {
    private Polyline6() {}

    public static List<Point> decode(String encoded) {
        List<Point> points = new ArrayList<>();
        if (encoded == null || encoded.isEmpty()) return points;
        int index = 0;
        long lat = 0;
        long lon = 0;
        while (index < encoded.length()) {
            long[] a = decodeValue(encoded, index);
            lat += a[0];
            index = (int) a[1];
            long[] b = decodeValue(encoded, index);
            lon += b[0];
            index = (int) b[1];
            points.add(Point.fromLngLat(lon / 1_000_000.0, lat / 1_000_000.0));
        }
        return points;
    }

    private static long[] decodeValue(String encoded, int start) {
        long result = 0;
        int shift = 0;
        int index = start;
        int b;
        do {
            b = encoded.charAt(index++) - 63;
            result |= (long) (b & 0x1f) << shift;
            shift += 5;
        } while (b >= 0x20 && index < encoded.length());
        long delta = (result & 1) != 0 ? ~(result >> 1) : (result >> 1);
        return new long[]{delta, index};
    }
}
