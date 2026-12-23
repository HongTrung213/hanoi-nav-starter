package com.hanoiselfnav.nav;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Follows a route with GPS fixes: what to show and what to say. No Android code, so it runs in plain tests. */
public final class Navigator {
    public static final class State {
        public double progress, remaining, secondsLeft, offset, lat, lon, bearing, speedKmh;
        public Route.Maneuver next, then;
        public double nextIn;
        public LaneAdvisor.Lanes lanes;
        public int limit;
        public boolean limitPosted, overspeed, arrived, needsReroute;
        /** A short tone instead of words: one more camera in a run already announced. */
        public boolean beep;
        public String road;
        public final List<Hazard> ahead = new ArrayList<>();
        public final List<String> say = new ArrayList<>();
    }

    private static final double OFF_ROUTE_M = 35;

    private final Route route;
    private final Set<Object> said = new HashSet<>();
    private double progress;
    private int offCount, overCount;
    private long lastOverspeed = Long.MIN_VALUE / 2;
    private long lastCurve = Long.MIN_VALUE / 2;
    private int lastPosted = -1;
    private long lastTime = -1;
    /** Cameras that open a run of nearby ones, with how many follow and how far the run goes. */
    private final Map<Hazard, double[]> runs = new HashMap<>();
    private final Set<Hazard> insideRun = new HashSet<>();

    private static final double RUN_GAP_M = 700;

    public Navigator(Route route) {
        this.route = route;
        List<Hazard> cams = new ArrayList<>();
        for (Hazard h : route.hazards) if (h.kind == Hazard.CAMERA && h.spoken()) cams.add(h);
        for (int i = 0; i < cams.size(); ) {
            int j = i, sure = 0;
            while (j + 1 < cams.size() && cams.get(j + 1).at - cams.get(j).at <= RUN_GAP_M) j++;
            if (j - i >= 2) {
                for (int k = i; k <= j; k++) if (cams.get(k).value >= 2) sure++;
                runs.put(cams.get(i), new double[]{j - i + 1, cams.get(j).at - cams.get(i).at, sure});
                insideRun.addAll(cams.subList(i + 1, j + 1));
            }
            i = j + 1;
        }
    }

    public Route route() { return route; }

    public State update(double lat, double lon, double accuracy, double speedKmh, long timeMs) {
        State s = new State();
        double dt = lastTime < 0 ? 0 : Math.max(0, Math.min(10, (timeMs - lastTime) / 1000.0));
        lastTime = timeMs;
        double[] p = route.project(lat, lon, progress - 60, progress + Math.max(250, speedKmh * 4), progress + speedKmh / 3.6 * dt);
        double tolerance = Math.max(OFF_ROUTE_M, accuracy * 1.5);
        if (p[1] > tolerance) {
            double[] any = route.project(lat, lon, 0, route.length);
            if (any[1] < p[1] && any[0] > progress) p = any;
        }
        boolean off = p[1] > tolerance;
        if (!off) progress = Math.max(progress - 15, p[0]);
        // A bad fix is not proof that the rider left the route.
        offCount = off && accuracy <= 50 ? offCount + 1 : off ? offCount : 0;
        s.needsReroute = offCount >= 3;
        s.offset = p[1];
        s.progress = progress;
        s.remaining = Math.max(0, route.length - progress);
        s.secondsLeft = route.length <= 0 ? 0 : route.seconds * s.remaining / route.length;
        double[] at = route.pointAt(progress);
        s.lat = off ? lat : at[0];
        s.lon = off ? lon : at[1];
        s.bearing = at[2];
        s.speedKmh = speedKmh;
        s.arrived = s.remaining < 20;

        Route.Stretch here = route.stretchAt(progress);
        s.road = here.name;
        s.limit = here.limit;
        s.limitPosted = here.posted;
        boolean motor = route.mode == RoadGraph.CAR || route.mode == RoadGraph.MOTO;
        s.overspeed = motor && !off && speedKmh > here.limit + 3;

        int i = 0;
        List<Route.Maneuver> ms = route.maneuvers;
        while (i < ms.size() - 1 && ms.get(i).at < progress + 3) i++;
        s.next = ms.get(i);
        s.nextIn = Math.max(0, s.next.at - progress);
        s.then = i + 1 < ms.size() && ms.get(i + 1).at - s.next.at < 150 ? ms.get(i + 1) : null;
        if (s.nextIn < 500) s.lanes = s.next.lanes;

        for (Hazard h : route.hazards) {
            double d = h.at - progress;
            if (d > -5 && d < 600) s.ahead.add(h);
        }
        if (!off) speak(s, motor, timeMs);
        return s;
    }

    private void speak(State s, boolean motor, long now) {
        double v = Math.max(s.speedKmh, 15);
        if (s.arrived) {
            if (said.add("arrived")) s.say.add("Bạn đã tới nơi");
            return;
        }
        double near = Math.max(35, v / 3.6 * 5), far = Math.max(250, v / 3.6 * 20);
        Route.Maneuver m = s.next;
        if (m.turn != Route.Turn.ARRIVE && m.turn != Route.Turn.START) {
            boolean lanes = m.lanes != null && m.lanes.useful();
            boolean straight = m.turn == Route.Turn.STRAIGHT && !m.always;
            if (s.nextIn <= near && !straight) {
                if (said.add(m.text + m.at)) {
                    said.add("far" + m.at);
                    s.say.add(m.text + (s.then != null && s.then.turn != Route.Turn.ARRIVE && s.then.turn != Route.Turn.STRAIGHT
                            ? ", sau đó " + lower(s.then.text) : ""));
                }
            } else if (s.nextIn <= far && s.nextIn > near * 1.5 && said.add("far" + m.at)) {
                // Straight on is only worth saying when some lanes must leave.
                if (!straight) s.say.add("Sau " + spokenDistance(s.nextIn) + ", " + lower(m.text) + (lanes ? ", " + m.lanes.text() : ""));
                else if (lanes) s.say.add("Để đi thẳng, " + m.lanes.text());
            }
        }
        if (!motor) return;
        for (Hazard h : s.ahead) {
            double d = h.at - s.progress;
            if (h.spoken() && d > 10 && d <= h.lead(s.speedKmh) && !(h.kind == Hazard.SIGN && h.value == 1) && said.add(h)) {
                double[] run = runs.get(h);
                if (run != null) s.say.add("Đoạn " + spokenDistance(run[1]) + " sắp tới " + (run[2] > 0 ? "có " : "có thể có ") + (int) run[0] + " điểm camera phạt nguội");
                else if (insideRun.contains(h)) s.beep = true;
                else if (h.kind != Hazard.CURVE || now - lastCurve > (h.value > 1 ? 40_000 : 60_000)) s.say.add(h.speech(d));
                if (h.kind == Hazard.CURVE) lastCurve = now;  // one reminder a minute is enough on a pass
            }
        }
        // A piece of road shorter than this has a different number too often by mistake.
        Route.Stretch soon = route.stretchAt(Math.min(route.length, s.progress + 120));
        if (s.limitPosted && s.limit != lastPosted && soon.limit == s.limit) {
            if (lastPosted > 0) s.say.add("Tốc độ tối đa " + s.limit);
            lastPosted = s.limit;
        }
        // Only a mapped limit is certain enough to nag about. Two fixes in a row, then at most every 20 s.
        overCount = s.overspeed ? overCount + 1 : 0;
        if (overCount >= 2 && s.limitPosted && now - lastOverspeed > 20000) {
            lastOverspeed = now;
            s.say.add("Quá tốc độ, tối đa " + s.limit);
        }
    }

    private static String lower(String t) { return t.isEmpty() ? t : t.substring(0, 1).toLowerCase(Locale.ROOT) + t.substring(1); }

    public static String spokenDistance(double m) {
        if (m >= 950) return String.format(Locale.ROOT, "%.1f", Math.round(m / 100) / 10.0).replace(".0", "").replace('.', ',') + " ki lô mét";
        int step = m > 250 ? 50 : 10;
        return Math.max(10, Math.round(m / step) * step) + " mét";
    }
}
