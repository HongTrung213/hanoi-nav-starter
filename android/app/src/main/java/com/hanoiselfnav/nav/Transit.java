package com.hanoiselfnav.nav;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.Reader;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Trips by bus and metro, from assets/transit.txt (written by scripts/transit.py). Same rules as app/transit.py.
 * There is no timetable and no live position, only how often a line runs, so waiting is half the time between two buses.
 */
public final class Transit {
    private static final double WALK = 75.0 / 1.3;  // metres in a straight line per minute on foot
    private static final double REACH = 1200, CHANGE = 350, CHANGE_COST = 4, UNKNOWN_EVERY = 30, CELL = 0.01, INF = Double.POSITIVE_INFINITY;
    private static final double LESS_REACH = 450, LESS_CHANGE = 120;  // the same when the rider wants to walk less
    private static final int RIDES = 3;

    /** One part of a trip: on foot, or in one vehicle. */
    public static final class Leg {
        public boolean walk, metro;
        public final List<String> refs = new ArrayList<>();
        public String name = "", colour = "", board = "", alight = "";
        public double minutes, wait, metres;
        public int stops, every, last;
        /** The way it goes, as latitude and longitude. For a walk only its two ends. */
        public double[] lat, lon;
    }

    public static final class Trip {
        public double minutes;
        public int fare, changes;
        public final List<Leg> legs = new ArrayList<>();
    }

    private static final class Line {
        boolean metro;
        String ref, name, colour;
        int fare, first, last;
        double every;
        int[] stops, at;
        double[] ride, lat, lon;

        double gap() { return every > 0 ? every : UNKNOWN_EVERY; }

        int indexOf(int stop, int from) {
            for (int i = from; i < stops.length; i++) if (stops[i] == stop) return i;
            return -1;
        }
    }

    private static final class Found {
        double time;
        final List<int[]> rides = new ArrayList<>();
    }

    private final List<Line> lines = new ArrayList<>();
    private final double[] lat, lon;
    private final String[] names;
    private final Map<Long, List<Integer>> grid = new HashMap<>();

    public Transit(Reader file) throws IOException {
        List<double[]> at = new ArrayList<>();
        List<String> called = new ArrayList<>();
        try (BufferedReader in = new BufferedReader(file)) {
            for (String row; (row = in.readLine()) != null; ) {
                String[] f = row.split("\t", -1);
                switch (f[0]) {
                    case "S":
                        at.add(new double[]{Double.parseDouble(f[1]), Double.parseDouble(f[2])});
                        called.add(f[3]);
                        break;
                    case "R":
                        Line l = new Line();
                        l.metro = f[1].equals("metro");
                        l.ref = f[2];
                        l.name = f[3];
                        l.colour = f[4];
                        l.fare = Integer.parseInt(f[5]);
                        l.every = Double.parseDouble(f[6]);
                        l.first = Integer.parseInt(f[7]);
                        l.last = Integer.parseInt(f[8]);
                        lines.add(l);
                        break;
                    case "T":
                        timing(lines.get(lines.size() - 1), f[1].split(" "));
                        break;
                    case "G":
                        shape(lines.get(lines.size() - 1), f[1].split(" "));
                        break;
                    default:
                }
            }
        }
        lat = new double[at.size()];
        lon = new double[at.size()];
        names = called.toArray(new String[0]);
        for (int i = 0; i < lat.length; i++) {
            lat[i] = at.get(i)[0];
            lon[i] = at.get(i)[1];
            long c = cell((int) (lat[i] / CELL), (int) (lon[i] / CELL));
            List<Integer> in = grid.get(c);
            if (in == null) grid.put(c, in = new ArrayList<>());
            in.add(i);
        }
    }

    public int lineCount() { return lines.size(); }

    private static void timing(Line l, String[] f) {
        l.stops = new int[f.length];
        l.at = new int[f.length];
        l.ride = new double[f.length];
        for (int i = 0; i < f.length; i++) {
            int c = f[i].indexOf(':');
            l.stops[i] = Integer.parseInt(f[i].substring(0, c));
            l.at[i] = Integer.parseInt(f[i].substring(c + 1));
            if (i == 0) continue;
            double km = Math.max(0, l.at[i] - l.at[i - 1]) / 1000.0;
            // City buses average about 16 km/h with their stops. A long way without a stop goes faster.
            l.ride[i] = l.ride[i - 1] + (l.metro ? km / 45 * 60 + 0.5 : Math.min(km, 3) / 16.5 * 60 + Math.max(0, km - 3) / 30 * 60);
        }
    }

    private static void shape(Line l, String[] f) {
        l.lat = new double[f.length];
        l.lon = new double[f.length];
        int a = 0, b = 0;
        for (int i = 0; i < f.length; i++) {
            int c = f[i].indexOf(',');
            a += Integer.parseInt(f[i].substring(0, c));
            b += Integer.parseInt(f[i].substring(c + 1));
            l.lat[i] = a / 1e5;
            l.lon[i] = b / 1e5;
        }
    }

    private static long cell(int y, int x) { return (long) y << 32 | x; }

    private static double metres(double a, double b, double c, double d) {
        return Math.hypot((b - d) * 111320 * Math.cos(Math.toRadians(a)), (a - c) * 110946);
    }

    /** Stops within reach: {stop, metres}. */
    private List<double[]> near(double y, double x, double reach) {
        int r = (int) (reach / 1000) + 1, cy = (int) (y / CELL), cx = (int) (x / CELL);
        List<double[]> out = new ArrayList<>();
        for (int i = cy - r; i <= cy + r; i++) {
            for (int j = cx - r; j <= cx + r; j++) {
                List<Integer> in = grid.get(cell(i, j));
                if (in == null) continue;
                for (int s : in) {
                    double d = metres(y, x, lat[s], lon[s]);
                    if (d <= reach) out.add(new double[]{s, d});
                }
            }
        }
        return out;
    }

    /** Minutes until the line comes past this stop, or -1 when it has stopped for the day. */
    private static double wait(Line l, int pos, double clock) {
        double t = (clock - l.ride[pos]) % 1440;  // when that vehicle left its first stop
        if (t < 0) t += 1440;
        if (l.last > 1440 && t <= l.last - 1440) t += 1440;
        if (l.first <= t && t <= l.last) return l.gap() / 2;
        double early = l.first - t;
        return early > 0 && early <= 45 ? early : -1;
    }

    private static String key(Line l) { return (l.metro ? "m" : "b") + l.ref; }

    private List<Found> search(List<double[]> from, List<double[]> to, double clock, Set<String> banned, double change) {
        int n = lat.length;
        double[][] ready = new double[RIDES + 1][n];
        int[][][] came = new int[RIDES + 1][n][];  // {line, board position, leave position, stop where the ride ended}
        for (double[] r : ready) Arrays.fill(r, INF);
        for (double[] s : from) ready[0][(int) s[0]] = s[1] / WALK;
        List<Found> found = new ArrayList<>();
        double limit = INF;
        for (int k = 1; k <= RIDES; k++) {
            Map<Integer, Double> touched = new java.util.LinkedHashMap<>();
            for (int li = 0; li < lines.size(); li++) {
                Line l = lines.get(li);
                if (banned.contains(key(l))) continue;
                double cur = INF;
                int board = -1;
                for (int i = 0; i < l.stops.length; i++) {
                    int s = l.stops[i];
                    if (board >= 0) {
                        double t = cur + l.ride[i];
                        if (t < ready[k][s] && t < limit) {
                            ready[k][s] = t;
                            came[k][s] = new int[]{li, board, i, s};
                            touched.put(s, t);
                        }
                    }
                    double t0 = ready[k - 1][s];
                    if (t0 < INF && t0 - l.ride[i] < cur) {
                        double w = wait(l, i, clock + t0);
                        if (w >= 0 && t0 + w - l.ride[i] < cur) {
                            cur = t0 + w - l.ride[i];
                            board = i;
                        }
                    }
                }
            }
            for (Map.Entry<Integer, Double> e : touched.entrySet()) {
                int s = e.getKey();
                if (ready[k][s] != e.getValue() || came[k][s][3] != s) continue;  // reached sooner on foot from another stop
                for (double[] q : near(lat[s], lon[s], change)) {
                    int x = (int) q[0];
                    double t = e.getValue() + q[1] / WALK;
                    if (x == s || t >= ready[k][x]) continue;
                    ready[k][x] = t;
                    came[k][x] = came[k][s];
                }
            }
            double best = INF;
            int end = -1;
            for (double[] s : to) {
                double t = ready[k][(int) s[0]] + s[1] / WALK;
                if (t < best) {
                    best = t;
                    end = (int) s[0];
                }
            }
            if (best >= limit) continue;
            Found f = new Found();
            f.time = best;
            int s = end;
            for (int r = k; r > 0; r--) {
                int[] ride = came[r][s];
                f.rides.add(0, ride);
                s = lines.get(ride[0]).stops[ride[1]];
            }
            found.add(f);
            limit = best - CHANGE_COST;
        }
        return found;
    }

    /** Up to four trips, quickest first. clock = minutes after midnight. */
    public List<Trip> plan(double lat1, double lon1, double lat2, double lon2, double clock, boolean lessWalking) {
        double reach = lessWalking ? LESS_REACH : REACH;
        List<double[]> a = near(lat1, lon1, reach), b = near(lat2, lon2, reach);
        List<Trip> out = new ArrayList<>();
        if (a.isEmpty() || b.isEmpty()) return lessWalking ? plan(lat1, lon1, lat2, lon2, clock, false) : out;
        Set<String> seen = new HashSet<>(), banned = new HashSet<>();
        for (int round = 0; round < 4; round++) {
            List<Found> found = search(a, b, clock, banned, lessWalking ? LESS_CHANGE : CHANGE);
            if (found.isEmpty()) break;
            for (Found f : found) {
                Trip t = trip(f.rides, lat1, lon1, lat2, lon2, clock);
                StringBuilder id = new StringBuilder();
                int i = 0;
                for (Leg g : t.legs) if (!g.walk) id.append(g.metro).append(java.util.Collections.min(g.refs)).append(':').append(f.rides.get(i++)[1]).append(' ');
                if (seen.add(id.toString())) out.add(t);
            }
            int[] longest = null;
            double most = -1;
            for (int[] r : found.get(found.size() - 1).rides) {
                double m = lines.get(r[0]).ride[r[2]] - lines.get(r[0]).ride[r[1]];
                if (m > most) {
                    most = m;
                    longest = r;
                }
            }
            for (int x : together(longest[0], longest[1], longest[2])) banned.add(key(lines.get(x)));
        }
        if (lessWalking && out.isEmpty()) return plan(lat1, lon1, lat2, lon2, clock, false);
        out.sort((x, y) -> Double.compare(x.minutes, y.minutes));
        double most = out.isEmpty() ? 0 : out.get(0).minutes * 1.6 + 10;
        List<Trip> good = new ArrayList<>();
        for (Trip t : out) if (t.minutes <= most && good.size() < 4) good.add(t);
        return good;
    }

    /** This line and the others that go from the same stop to the same stop about as fast. */
    private List<Integer> together(int li, int i, int j) {
        Line l = lines.get(li);
        int a = l.stops[i], b = l.stops[j];
        double ride = l.ride[j] - l.ride[i];
        List<Integer> out = new ArrayList<>();
        out.add(li);
        Set<String> refs = new HashSet<>();
        refs.add(l.ref);
        for (int x = 0; x < lines.size(); x++) {
            Line o = lines.get(x);
            if (o.metro != l.metro || refs.contains(o.ref)) continue;
            int p = o.indexOf(a, 0), q = p < 0 ? -1 : o.indexOf(b, p + 1);
            if (q < 0 || o.ride[q] - o.ride[p] > ride * 1.15 + 1) continue;
            out.add(x);
            refs.add(o.ref);
        }
        return out;
    }

    private Trip trip(List<int[]> rides, double lat1, double lon1, double lat2, double lon2, double clock) {
        Trip t = new Trip();
        double y = lat1, x = lon1;
        for (int[] r : rides) {
            Line l = lines.get(r[0]);
            int a = l.stops[r[1]], b = l.stops[r[2]];
            walk(t, y, x, lat[a], lon[a]);
            Leg g = new Leg();
            g.metro = l.metro;
            g.wait = wait(l, r[1], clock + t.minutes);
            if (g.wait < 0) g.wait = l.gap() / 2;
            double often = 0;
            for (int o : together(r[0], r[1], r[2])) {
                Line m = lines.get(o);
                if (o != r[0] && wait(m, m.indexOf(a, 0), clock + t.minutes) != m.gap() / 2) continue;  // not running at this hour
                g.refs.add(m.ref);
                often += 1 / m.gap();
            }
            if (g.wait <= l.gap() / 2) g.wait = 0.5 / often;
            g.name = l.name;
            g.colour = l.colour;
            g.board = names[a];
            g.alight = names[b];
            g.stops = r[2] - r[1];
            g.every = (int) Math.round(l.every);
            g.last = l.last;
            g.metres = l.at[r[2]] - l.at[r[1]];
            g.minutes = l.ride[r[2]] - l.ride[r[1]];
            cut(l, l.at[r[1]], l.at[r[2]], g);
            t.legs.add(g);
            t.minutes += g.wait + g.minutes;
            t.fare = l.fare > 0 && t.fare >= 0 ? t.fare + l.fare : -1;
            y = lat[b];
            x = lon[b];
        }
        walk(t, y, x, lat2, lon2);
        t.fare = Math.max(0, t.fare);
        t.changes = rides.size() - 1;
        return t;
    }

    private static void walk(Trip t, double y, double x, double y2, double x2) {
        double d = metres(y, x, y2, x2);
        t.minutes += d / WALK;
        if (d <= 15) return;
        Leg g = new Leg();
        g.walk = true;
        g.minutes = d / WALK;
        g.metres = d * 1.3;
        g.lat = new double[]{y, y2};
        g.lon = new double[]{x, x2};
        t.legs.add(g);
    }

    /** The part of the drawn line between two of its stops. */
    private static void cut(Line l, double from, double to, Leg g) {
        List<double[]> out = new ArrayList<>();
        double walked = 0;
        for (int k = 0; k + 1 < l.lat.length; k++) {
            double step = metres(l.lat[k], l.lon[k], l.lat[k + 1], l.lon[k + 1]);
            if (step > 0 && walked + step >= from && walked <= to) {
                if (out.isEmpty()) out.add(between(l, k, (Math.max(from, walked) - walked) / step));
                out.add(between(l, k, (Math.min(to, walked + step) - walked) / step));
            }
            walked += step;
        }
        g.lat = new double[out.size()];
        g.lon = new double[out.size()];
        for (int i = 0; i < out.size(); i++) {
            g.lat[i] = out.get(i)[0];
            g.lon[i] = out.get(i)[1];
        }
    }

    private static double[] between(Line l, int k, double f) {
        return new double[]{l.lat[k] + f * (l.lat[k + 1] - l.lat[k]), l.lon[k] + f * (l.lon[k + 1] - l.lon[k])};
    }
}
