package com.hanoiselfnav.nav;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Warnings while riding with no destination: looks along the direction of travel instead of along a route. */
public final class FreeDrive {
    public static final class State {
        public String road = "";
        public int limit;
        public boolean limitPosted, overspeed;
        /** Closest first, with {@link Hazard#at} set to metres from here. */
        public final List<Hazard> ahead = new ArrayList<>();
        public final List<String> say = new ArrayList<>();
    }

    private final RoadGraph g;
    private final int mode;
    private final List<Hazard> all;
    private final Map<Hazard, Long> said = new HashMap<>();
    private List<LowEmission.Closed> closed = new ArrayList<>();
    private final Map<String, Long> zoneSaid = new HashMap<>();
    private double heading = Double.NaN;
    private int lastPosted = -1, overCount;
    private long lastCurve = Long.MIN_VALUE / 2;
    private long lastOverspeed = Long.MIN_VALUE / 2;

    public FreeDrive(RoadGraph graph, List<Hazard> reports, int mode) {
        g = graph;
        this.mode = mode;
        all = graph.hazards();
        all.addAll(reports);
    }

    /** Zones this vehicle may not enter now. */
    public void setClosed(List<LowEmission.Closed> zones) { closed = zones; }

    /** @param course direction of travel in degrees, or NaN when unknown */
    public State update(double lat, double lon, double course, double speedKmh, long timeMs) {
        State s = new State();
        if (!Double.isNaN(course) && speedKmh > 5) heading = course;
        RoadGraph.Snap at = g.snap(lat, lon, heading, mode);
        boolean known = !Double.isNaN(heading);
        if (at != null && at.distance < 30) {
            int e = at.seg * 2;
            if (!g.allows(e, mode) || (g.allows(e + 1, mode) && known
                    && Math.abs(Geo.turn(heading, Geo.bearing(g.lat(e, 0), g.lon(e, 0), g.lat(e, g.points(e) - 1), g.lon(e, g.points(e) - 1)))) > 90)) e++;
            s.road = g.name(e);
            s.limit = g.limit(e, mode);
            s.limitPosted = g.limitPosted(e, mode);
        }
        if (known && speedKmh > 5) {
            for (Hazard h : all) {
                if (Math.abs(h.lat - lat) > 0.006 || Math.abs(h.lon - lon) > 0.006) continue;
                double d = Geo.distance(lat, lon, h.lat, h.lon);
                double off = Math.toRadians(Geo.turn(heading, Geo.bearing(lat, lon, h.lat, h.lon)));
                double forward = d * Math.cos(off), aside = Math.abs(d * Math.sin(off));
                // Roads bend, so allow more to the side further ahead.
                if (forward < 0 || forward > 400 || aside > 12 + (h.kind == Hazard.CAMERA ? 25 : 0) + forward * 0.12) continue;
                if (h.bearing >= 0 && Math.abs(Geo.turn(heading, h.bearing)) > 70) continue;
                Hazard x = new Hazard(h.kind, h.value, h.note, h.lat, h.lon);
                x.at = d;
                s.ahead.add(x);
                Long before = said.get(h);
                if (h.spoken() && d <= h.lead(speedKmh) && (before == null || timeMs - before > 180_000)) {
                    said.put(h, timeMs);
                    if (h.kind != Hazard.CURVE || timeMs - lastCurve > (h.value > 1 ? 40_000 : 60_000)) s.say.add(h.speech(d));
                    if (h.kind == Hazard.CURVE) lastCurve = timeMs;
                }
            }
            for (double d = 30; !closed.isEmpty() && LowEmission.at(closed, lat, lon) == null && d <= 300; d += 30) {
                double r = Math.toRadians(heading), y = lat + d * Math.cos(r) / 111_195, x = lon + d * Math.sin(r) / (111_195 * Math.cos(Math.toRadians(lat)));
                LowEmission.Closed c = LowEmission.at(closed, y, x);
                if (c == null) continue;
                Hazard h = new Hazard(Hazard.ZONE, 1, c.text, y, x);
                h.at = d;
                s.ahead.add(h);
                Long before = zoneSaid.get(c.text);
                if (before == null || timeMs - before > 600_000) {
                    zoneSaid.put(c.text, timeMs);
                    s.say.add(h.speech(d));
                }
                break;
            }
            s.ahead.sort((a, b) -> Double.compare(a.at, b.at));
        }
        if (s.limitPosted && s.limit != lastPosted) {
            s.say.add("Tốc độ tối đa " + s.limit);
            lastPosted = s.limit;
        }
        s.overspeed = s.limit > 0 && speedKmh > s.limit + 3;
        overCount = s.overspeed ? overCount + 1 : 0;
        if (overCount >= 2 && s.limitPosted && timeMs - lastOverspeed > 20000) {
            lastOverspeed = timeMs;
            s.say.add("Quá tốc độ, tối đa " + s.limit);
        }
        return s;
    }
}
