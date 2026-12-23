package com.hanoiselfnav.nav;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.Reader;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Calendar;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TimeZone;

/** Hanoi's low-emission zones: which vehicle may not drive where, and when. Same rules as app/low_emission.py. */
public final class LowEmission {
    public static final class Zone {
        public String id, name;
        public double[] lat, lon;
        double south = 90, north = -90, west = 180, east = -180;

        public boolean contains(double y, double x) {
            if (y < south || y > north || x < west || x > east) return false;
            boolean in = false;
            for (int i = 0, j = lat.length - 1; i < lat.length; j = i++) {
                if ((lat[i] > y) != (lat[j] > y) && x < (lon[j] - lon[i]) * (y - lat[i]) / (lat[j] - lat[i]) + lon[i]) in = !in;
            }
            return in;
        }

        double metresTo(double y, double x) {
            double best = 1e9;
            for (int i = 0; i < lat.length; i++) best = Math.min(best, Geo.distance(y, x, lat[i], lon[i]));
            return contains(y, x) ? 0 : best;
        }
    }

    private static final class Rule {
        Set<String> zones, vehicles;
        String days, text;
        int from, to, start, end;
    }

    public static final class Vehicle {
        public String mode, id, name;
    }

    /** A zone that this vehicle may not enter now, and why. */
    public static final class Closed {
        public final Zone zone;
        public final String text;
        Closed(Zone zone, String text) { this.zone = zone; this.text = text; }
    }

    public final List<Zone> zones = new ArrayList<>();
    public final List<Vehicle> vehicles = new ArrayList<>();
    private final List<Rule> rules = new ArrayList<>();

    /** Reads the table written by scripts/low_emission.py. */
    public LowEmission(Reader source) throws IOException {
        try (BufferedReader in = new BufferedReader(source)) {
            for (String line; (line = in.readLine()) != null; ) {
                String[] c = line.split("\t");
                switch (c[0]) {
                    case "zone": {
                        Zone z = new Zone();
                        z.id = c[1];
                        z.name = c[2];
                        String[] n = c[3].split(" ");
                        z.lat = new double[n.length / 2];
                        z.lon = new double[n.length / 2];
                        for (int i = 0; i < z.lat.length; i++) {
                            z.lon[i] = Double.parseDouble(n[2 * i]);
                            z.lat[i] = Double.parseDouble(n[2 * i + 1]);
                            z.south = Math.min(z.south, z.lat[i]);
                            z.north = Math.max(z.north, z.lat[i]);
                            z.west = Math.min(z.west, z.lon[i]);
                            z.east = Math.max(z.east, z.lon[i]);
                        }
                        zones.add(z);
                        break;
                    }
                    case "rule": {
                        Rule r = new Rule();
                        r.zones = new HashSet<>(Arrays.asList(c[1].split(",")));
                        r.vehicles = new HashSet<>(Arrays.asList(c[2].split(",")));
                        r.from = Integer.parseInt(c[3]);
                        r.to = Integer.parseInt(c[4]);
                        r.days = c[5];
                        r.start = Integer.parseInt(c[6]);
                        r.end = Integer.parseInt(c[7]);
                        r.text = c[8];
                        rules.add(r);
                        break;
                    }
                    case "vehicle": {
                        Vehicle v = new Vehicle();
                        v.mode = c[1];
                        v.id = c[2];
                        v.name = c[3];
                        vehicles.add(v);
                        break;
                    }
                    default:
                }
            }
        }
    }

    /** What forbids this vehicle in the zone at that moment, or null. */
    public String rule(String zone, String vehicle, long timeMs) {
        Calendar t = Calendar.getInstance(TimeZone.getTimeZone("GMT+7"));
        t.setTimeInMillis(timeMs);
        int date = t.get(Calendar.YEAR) * 10000 + (t.get(Calendar.MONTH) + 1) * 100 + t.get(Calendar.DAY_OF_MONTH);
        int day = (t.get(Calendar.DAY_OF_WEEK) + 5) % 7 + 1, hour = t.get(Calendar.HOUR_OF_DAY);
        for (Rule r : rules) {
            if (r.zones.contains(zone) && r.vehicles.contains(vehicle) && date >= r.from && date <= r.to
                    && r.days.indexOf('0' + day) >= 0 && hour >= r.start && hour < r.end) return r.text;
        }
        return null;
    }

    /** Zones shut to this vehicle around the time it could get there from here. */
    public List<Closed> closed(String vehicle, long nowMs, double lat, double lon) {
        List<Closed> out = new ArrayList<>();
        for (Zone z : zones) {
            double km = z.metresTo(lat, lon) / 1000;
            for (int minute = km < 1 ? 0 : (int) (km / 50 * 60); minute <= km / 25 * 60 + 40; minute += 10) {
                String text = rule(z.id, vehicle, nowMs + minute * 60_000L);
                if (text != null) {
                    out.add(new Closed(z, text));
                    break;
                }
            }
        }
        return out;
    }

    static Closed at(List<Closed> closed, double lat, double lon) {
        for (Closed c : closed) if (c.zone.contains(lat, lon)) return c;
        return null;
    }
}
