package com.hanoiselfnav.nav;

import java.util.ArrayList;
import java.util.List;

/** A computed trip: line, turns, lanes, limits and warnings, all placed by metres from the start. */
public final class Route {
    public enum Turn { START, STRAIGHT, SLIGHT_LEFT, LEFT, SLIGHT_RIGHT, RIGHT, UTURN, ROUNDABOUT, ARRIVE }

    public static final class Maneuver {
        public final Turn turn;
        public final double at;
        public final String text;
        public LaneAdvisor.Lanes lanes;

        /** Say it even though the road goes straight on, for example boarding a ferry. */
        public final boolean always;

        Maneuver(Turn turn, double at, String text) { this(turn, at, text, false); }

        Maneuver(Turn turn, double at, String text, boolean always) {
            this.always = always;
            this.turn = turn;
            this.at = at;
            this.text = text;
        }
    }

    /** A stretch with one road name, speed limit and source. */
    public static final class Stretch {
        public double from, to;
        public String name;
        public int limit;
        public boolean posted;
        public long osmWay;
        public int lanes;
    }

    public double[] lat, lon, cum;
    public double length, seconds;
    public final List<Maneuver> maneuvers = new ArrayList<>();
    public final List<Stretch> stretches = new ArrayList<>();
    public final List<Hazard> hazards = new ArrayList<>();
    public int mode;

    public Stretch stretchAt(double m) {
        for (Stretch s : stretches) if (m <= s.to) return s;
        return stretches.get(stretches.size() - 1);
    }

    /** The last point at or before this distance. */
    private int index(double m) {
        int i = java.util.Arrays.binarySearch(cum, m);
        return Math.max(0, i >= 0 ? i : -i - 2);
    }

    /** {metres along, metres away} of the closest point on the line between two distances. */
    double[] project(double pLat, double pLon, double from, double to) { return project(pLat, pLon, from, to, Double.NaN); }

    /** As above, but where the line passes one place twice, prefers the pass nearest to the expected distance. */
    double[] project(double pLat, double pLon, double from, double to, double expected) {
        int i = index(from);
        while (i > 0 && cum[i] >= from) i--;
        int end = index(to);
        while (end < cum.length - 1 && cum[end] <= to) end++;
        return closest(pLat, pLon, i, end, expected);
    }

    /** As above, for the part of the line between two of its points. */
    double[] projectPart(double pLat, double pLon, int first, int last) { return closest(pLat, pLon, first, last, Double.NaN); }

    private double[] closest(double pLat, double pLon, int first, int last, double expected) {
        double bestScore = Double.MAX_VALUE, best = Double.MAX_VALUE, at = cum[first];
        for (int i = first; i < last; i++) {
            double f = Geo.project(lat[i], lon[i], lat[i + 1], lon[i + 1], pLat, pLon);
            double d = Geo.distance(lat[i] + (lat[i + 1] - lat[i]) * f, lon[i] + (lon[i + 1] - lon[i]) * f, pLat, pLon);
            double m = cum[i] + (cum[i + 1] - cum[i]) * f;
            double score = Double.isNaN(expected) ? d : d + 0.15 * Math.abs(m - expected);
            if (score < bestScore) {
                bestScore = score;
                best = d;
                at = m;
            }
        }
        return new double[]{at, best};
    }

    /** {lat, lon, bearing} at a distance from the start. */
    public double[] pointAt(double m) {
        int i = Math.min(index(m), cum.length - 2);
        double len = cum[i + 1] - cum[i], f = len <= 0 ? 0 : Math.max(0, Math.min(1, (m - cum[i]) / len));
        return new double[]{lat[i] + (lat[i + 1] - lat[i]) * f, lon[i] + (lon[i + 1] - lon[i]) * f,
                Geo.bearing(lat[i], lon[i], lat[i + 1], lon[i + 1])};
    }
}
