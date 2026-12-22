package com.hanoiselfnav.nav;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** A* over directed edges, so turn bans and turn delays are exact. Not thread-safe: use one at a time. */
public final class Router {
    // Order of CLASSES in app/roads.py. Average door-to-door km/h, not limits.
    private static final int[] KMH_MOTO = {30, 38, 32, 29, 26, 22, 18, 14, 13, 10, 8, 5, 5, 3, 10, 30, 30, 26, 25, 22, 15, 7};
    private static final int[] KMH_CAR = {80, 42, 31, 27, 23, 19, 14, 11, 10, 8, 5, 5, 5, 3, 5, 45, 33, 26, 23, 20, 12, 7};
    private static final String[] TURN_TEXT = {"", "Đi thẳng", "Chếch sang trái", "Rẽ trái", "Chếch sang phải", "Rẽ phải", "Quay đầu", "", ""};

    private final RoadGraph g;
    private final float[] cost;
    private final int[] prev;
    private final int[] seen;
    private int round;
    private int[] heap = new int[4096];
    private float[] key = new float[4096];
    private int heapSize;
    private final List<Hazard> extra = new ArrayList<>();

    public Router(RoadGraph graph) {
        g = graph;
        cost = new float[g.segCount * 2];
        prev = new int[g.segCount * 2];
        seen = new int[g.segCount * 2];
    }

    /** Points the rider saved on this phone. */
    public void setReports(List<Hazard> reports) {
        extra.clear();
        extra.addAll(reports);
    }

    private double speed(int e, int mode) {
        int cls = g.roadClass(e);
        double v = mode == RoadGraph.FOOT ? 4.8 : mode == RoadGraph.BIKE ? (cls == 11 || cls == 13 ? 4 : cls == RoadGraph.FERRY ? 7 : 13)
                : mode == RoadGraph.MOTO ? KMH_MOTO[cls] : KMH_CAR[cls];
        if (mode == RoadGraph.CAR || mode == RoadGraph.MOTO) {
            if (g.limitPosted(e, mode)) v = Math.min(v, g.limit(e, mode) * 0.8);
            int f = g.flags(e);
            if ((f & RoadGraph.F_ALLEY) != 0) v *= mode == RoadGraph.CAR ? 0.45 : 0.8;  // ngõ: narrow, often blocked for cars
        }
        return v / 3.6;
    }

    private double seconds(int e, int mode) { return g.length(e) / speed(e, mode); }

    private double weight(int e, int mode) {
        double w = seconds(e, mode);
        return (g.flags(e) & RoadGraph.F_PRIVATE) != 0 ? w * 4 : w;
    }

    private static double vmax(int mode) {
        return (mode == RoadGraph.FOOT ? 4.8 : mode == RoadGraph.BIKE ? 13 : mode == RoadGraph.MOTO ? 38 : 80) / 3.6;
    }

    /** Heading over the last (or first) metres of an edge, ignoring tiny kinks at the junction. */
    private double bearing(int e, boolean end) {
        int n = g.points(e);
        double lat0 = end ? g.lat(e, n - 1) : g.lat(e, 0), lon0 = end ? g.lon(e, n - 1) : g.lon(e, 0), lat = lat0, lon = lon0;
        for (int i = 1; i < n; i++) {
            int k = end ? n - 1 - i : i;
            lat = g.lat(e, k);
            lon = g.lon(e, k);
            if (Geo.distance(lat0, lon0, lat, lon) > 12) break;
        }
        return end ? Geo.bearing(lat, lon, lat0, lon0) : Geo.bearing(lat0, lon0, lat, lon);
    }

    private double turnAngle(int a, int b) { return Geo.turn(bearing(a, true), bearing(b, false)); }

    private double turnSeconds(int a, int b, int mode) {
        if (g.roadClass(b) == RoadGraph.FERRY && g.roadClass(a) != RoadGraph.FERRY) return 480;  // waiting and boarding
        if (mode == RoadGraph.FOOT || g.way(a) == g.way(b)) return 0;
        double t = turnAngle(a, b);
        if (Math.abs(t) > 150) return 25;
        return t < -40 ? 8 : t > 40 ? 3 : 0;
    }

    /**
     * @param heading direction of travel in degrees, or NaN. Keeps a moving vehicle from being told to turn round.
     * @return null when no road connects the two points for this vehicle
     */
    public Route route(double fromLat, double fromLon, double heading, double toLat, double toLon, int mode) {
        RoadGraph.Snap a = g.snap(fromLat, fromLon, heading, mode), b = g.snap(toLat, toLon, Double.NaN, mode);
        if (a == null || b == null) return null;
        round++;
        heapSize = 0;
        double tLat = b.lat, tLon = b.lon, v = vmax(mode);
        double lenA = g.length(a.seg * 2), lenB = g.length(b.seg * 2);
        double tA = Math.min(a.t, lenA), tB = Math.min(b.t, lenB);

        for (int dir = 0; dir < 2; dir++) {
            int e = a.seg * 2 + dir;
            if (!g.allows(e, mode)) continue;
            double done = dir == 0 ? tA : lenA - tA;
            double c = weight(e, mode) * (1 - done / lenA);
            if (!Double.isNaN(heading) && Math.abs(Geo.turn(heading, bearing(e, false))) > 100) c += 90;
            if (a.seg == b.seg && (dir == 0 ? tB >= tA : tB <= tA)) {
                return build(new int[]{e}, a, b, tA, tB, mode);
            }
            push(e, -1, (float) c, v, tLat, tLon);
        }
        int goal = -1;
        double goalCost = Double.MAX_VALUE;
        while (heapSize > 0) {
            float k = key[0];
            int e = pop();
            if (k >= goalCost) break;
            float c = cost[e];
            if (k > c + Geo.distance(g.nodeLat(g.head(e)), g.nodeLon(g.head(e)), tLat, tLon) / v + 0.5) continue;  // stale entry
            int node = g.head(e);
            int from = g.outStart(node), to = g.outEnd(node);
            boolean moved = false;
            for (int i = from; i < to; i++) {
                int n = g.out(i);
                if (n == (e ^ 1) || !g.allows(n, mode) || (g.banned(e, n) & mode) != 0) continue;
                moved = true;
                double base = c + turnSeconds(e, n, mode);
                if (n >> 1 == b.seg) {
                    double part = ((n & 1) == 0 ? tB : lenB - tB) / lenB;
                    double total = base + weight(n, mode) * part;
                    if (total < goalCost) {
                        goalCost = total;
                        goal = n;
                        goalPrev = e;
                    }
                }
                push(n, e, (float) (base + weight(n, mode)), v, tLat, tLon);
            }
            int back = e ^ 1;
            if (!moved && g.allows(back, mode)) push(back, e, (float) (c + 40 + weight(back, mode)), v, tLat, tLon);
        }
        if (goal < 0) return null;
        List<Integer> path = new ArrayList<>();
        path.add(goal);
        for (int e = goalPrev; e != -1; e = prev[e]) path.add(e);
        int[] edges = new int[path.size()];
        for (int i = 0; i < edges.length; i++) edges[i] = path.get(edges.length - 1 - i);
        return build(edges, a, b, tA, tB, mode);
    }

    private int goalPrev;

    private void push(int e, int from, float c, double v, double tLat, double tLon) {
        if (seen[e] == round && cost[e] <= c) return;
        seen[e] = round;
        cost[e] = c;
        prev[e] = from;
        int n = g.head(e);
        float k = (float) (c + Geo.distance(g.nodeLat(n), g.nodeLon(n), tLat, tLon) / v);
        if (heapSize == heap.length) {
            heap = Arrays.copyOf(heap, heapSize * 2);
            key = Arrays.copyOf(key, heapSize * 2);
        }
        int i = heapSize++;
        while (i > 0) {
            int p = (i - 1) >> 1;
            if (key[p] <= k) break;
            key[i] = key[p];
            heap[i] = heap[p];
            i = p;
        }
        key[i] = k;
        heap[i] = e;
    }

    private int pop() {
        int top = heap[0];
        float k = key[--heapSize];
        int e = heap[heapSize], i = 0;
        while (true) {
            int c = 2 * i + 1;
            if (c >= heapSize) break;
            if (c + 1 < heapSize && key[c + 1] < key[c]) c++;
            if (key[c] >= k) break;
            key[i] = key[c];
            heap[i] = heap[c];
            i = c;
        }
        key[i] = k;
        heap[i] = e;
        return top;
    }

    // ---- Turning the edge list into a trip ---------------------------------

    private Route build(int[] edges, RoadGraph.Snap a, RoadGraph.Snap b, double tA, double tB, int mode) {
        Route r = new Route();
        r.mode = mode;
        int last = edges.length - 1;
        List<double[]> pts = new ArrayList<>();
        double[] start = new double[edges.length + 1];  // distance at the start of each edge
        double at = 0;
        pts.add(new double[]{a.lat, a.lon, 0});
        for (int i = 0; i <= last; i++) {
            int e = edges[i];
            double len = g.length(e), lo = 0, hi = len;
            if (i == 0) lo = (e & 1) == 0 ? tA : len - tA;
            if (i == last) hi = (e & 1) == 0 ? tB : len - tB;
            start[i] = at;
            double along = 0;
            for (int k = 1, n = g.points(e); k < n; k++) {
                along += Geo.distance(g.lat(e, k - 1), g.lon(e, k - 1), g.lat(e, k), g.lon(e, k));
                if (along > lo + 0.1 && along < hi - 0.1 || (k == n - 1 && i != last)) add(pts, g.lat(e, k), g.lon(e, k));
            }
            if (i == last) add(pts, b.lat, b.lon);
            at = pts.get(pts.size() - 1)[2];
            r.seconds += seconds(e, mode) * Math.max(0, hi - lo) / len + (i > 0 ? turnSeconds(edges[i - 1], e, mode) : 0);
        }
        start[edges.length] = at;
        if (pts.size() == 1) pts.add(new double[]{b.lat, b.lon, 0});
        r.lat = new double[pts.size()];
        r.lon = new double[pts.size()];
        r.cum = new double[pts.size()];
        for (int i = 0; i < pts.size(); i++) {
            r.lat[i] = pts.get(i)[0];
            r.lon[i] = pts.get(i)[1];
            r.cum[i] = pts.get(i)[2];
        }
        r.length = at;
        for (int i = 0; i <= last; i++) {
            Route.Stretch s = new Route.Stretch();
            s.from = start[i];
            s.to = start[i + 1];
            s.name = g.name(edges[i]);
            s.limit = g.limit(edges[i], mode);
            s.posted = g.limitPosted(edges[i], mode);
            s.osmWay = g.osmWay(edges[i]);
            s.lanes = g.laneCount(edges[i]);
            r.stretches.add(s);
        }
        maneuvers(r, edges, start, mode);
        hazards(r, edges, start, mode);
        int lights = 0;
        for (Hazard h : r.hazards) if (h.kind == Hazard.SIGNAL) lights++;
        if (mode != RoadGraph.FOOT) r.seconds += lights * 14;
        return r;
    }

    private static void add(List<double[]> pts, double lat, double lon) {
        double[] p = pts.get(pts.size() - 1);
        double d = Geo.distance(p[0], p[1], lat, lon);
        if (d > 0.05) pts.add(new double[]{lat, lon, p[2] + d});
    }

    private static String onto(String name) { return name.isEmpty() ? "" : " vào " + name; }

    private void maneuvers(Route r, int[] edges, double[] start, int mode) {
        String first = "";
        for (int i = 0; i < edges.length && first.isEmpty() && start[i] < 300; i++) first = g.name(edges[i]);
        r.maneuvers.add(new Route.Maneuver(Route.Turn.START, 0, first.isEmpty() ? "Bắt đầu đi" : "Bắt đầu trên " + first));
        for (int i = 1; i < edges.length; i++) {
            int in = edges[i - 1], out = edges[i];
            if ((g.flags(out) & RoadGraph.F_ROUNDABOUT) != 0 && (g.flags(in) & RoadGraph.F_ROUNDABOUT) == 0) {
                int exits = 0, k = i;
                while (k < edges.length && (g.flags(edges[k]) & RoadGraph.F_ROUNDABOUT) != 0) {
                    int node = g.head(edges[k]);
                    boolean exit = false;
                    for (int j = g.outStart(node); j < g.outEnd(node); j++) {
                        int o = g.out(j);
                        if (o != (edges[k] ^ 1) && (g.flags(o) & RoadGraph.F_ROUNDABOUT) == 0 && g.allows(o, mode)) exit = true;
                    }
                    if (exit) exits++;
                    k++;
                }
                String name = k < edges.length ? nameAfter(edges, start, k) : "";
                put(r, edges, start, i, Route.Turn.ROUNDABOUT, "Vào vòng xuyến, ra ở lối thứ " + Math.max(1, exits) + onto(name),
                        exits <= 1 ? "right" : exits == 2 ? "through" : "left", mode);
                i = k;
                continue;
            }
            boolean ferry = g.roadClass(out) == RoadGraph.FERRY, wasFerry = g.roadClass(in) == RoadGraph.FERRY;
            if (ferry && wasFerry) continue;
            if (ferry) {
                r.maneuvers.add(new Route.Maneuver(Route.Turn.STRAIGHT, start[i], "Lên phà" + (g.name(out).isEmpty() ? "" : ": " + g.name(out)), true));
                continue;
            }
            double angle = turnAngle(in, out);
            int choices = 0;
            boolean branchLeft = false, branchRight = false;
            for (int j = g.outStart(g.tail(out)); j < g.outEnd(g.tail(out)); j++) {
                int o = g.out(j);
                if (o == (in ^ 1) || o == out || !g.allows(o, mode)) continue;
                choices++;
                double t = turnAngle(in, o);
                if (Math.abs(t) < 50 && g.roadClass(o) != 8) {
                    if (t < angle) branchLeft = true; else branchRight = true;
                }
            }
            // Crossing a divided road is two short turns: judge them as one.
            int j = i;
            double total = angle;
            while (j + 1 < edges.length && Math.abs(angle) > 25 && start[j + 1] - start[i] < 32) {
                double next = turnAngle(edges[j], edges[j + 1]);
                total += next;
                j++;
                if (Math.abs(next) > 25) break;
            }
            if (j > i && Math.abs(turnAngle(edges[j - 1], edges[j])) <= 25) {
                j = i;
                total = angle;
            }
            if (choices == 0 && Math.abs(total) < 150) continue;  // a bend, not a junction
            String name = nameAfter(edges, start, j);
            Route.Turn turn;
            String text, kind = "through";
            if (Math.abs(total) > 150) {
                turn = Route.Turn.UTURN;
                kind = "uturn";
            } else if (Math.abs(total) >= 45) {
                turn = total < 0 ? Route.Turn.LEFT : Route.Turn.RIGHT;
                kind = total < 0 ? "left" : "right";
            } else if (branchLeft || branchRight) {
                boolean up = (g.flags(out) & RoadGraph.F_BRIDGE) != 0 && (g.flags(in) & RoadGraph.F_BRIDGE) == 0;
                if (g.nameId(in) == g.nameId(out) && Math.abs(total) < 20 && !up) {
                    laneOnly(r, edges, start, i, mode);
                    continue;
                }
                boolean right = branchLeft && !branchRight;
                turn = right ? Route.Turn.SLIGHT_RIGHT : branchRight && !branchLeft ? Route.Turn.SLIGHT_LEFT : Route.Turn.STRAIGHT;
                kind = right ? "right" : turn == Route.Turn.SLIGHT_LEFT ? "left" : "through";
                String side = right ? "nhánh bên phải" : turn == Route.Turn.SLIGHT_LEFT ? "nhánh bên trái" : "nhánh giữa";
                put(r, edges, start, i, turn, (up ? "Lên cầu theo " : "Đi theo ") + side + onto(name), kind, mode);
                i = j;
                continue;
            } else if (Math.abs(total) >= 25) {
                turn = total < 0 ? Route.Turn.SLIGHT_LEFT : Route.Turn.SLIGHT_RIGHT;
                kind = total < 0 ? "left" : "right";
            } else {
                laneOnly(r, edges, start, i, mode);
                i = j;
                continue;
            }
            text = TURN_TEXT[turn.ordinal()] + onto(name);
            put(r, edges, start, i, turn, text, kind, mode);
            i = j;
        }
        r.maneuvers.add(new Route.Maneuver(Route.Turn.ARRIVE, r.length, "Bạn đã tới nơi"));
    }

    /** Name of the road after a turn. Short unnamed links take the name of what follows. */
    private String nameAfter(int[] edges, double[] start, int i) {
        for (int k = i; k < edges.length && start[k] - start[i] < 120; k++) {
            String n = g.name(edges[k]);
            if (!n.isEmpty()) return n;
        }
        return "";
    }

    private void put(Route r, int[] edges, double[] start, int i, Route.Turn turn, String text, String kind, int mode) {
        Route.Maneuver m = new Route.Maneuver(turn, start[i], text);
        m.lanes = lanesBefore(edges, start, i, kind, text.contains("nhánh"), mode, r.maneuvers.get(r.maneuvers.size() - 1).at);
        r.maneuvers.add(m);
    }

    /** Going straight still needs lane advice where other lanes must turn off. */
    private void laneOnly(Route r, int[] edges, double[] start, int i, int mode) {
        int in = edges[i - 1];
        if (g.laneText(in).startsWith("#") || g.laneCount(in) == 0) return;
        LaneAdvisor.Lanes l = LaneAdvisor.recommend(g.laneText(in), g.laneCount(in), "through", mode == RoadGraph.MOTO);
        if (l == null || !l.mapped || !l.useful()) return;
        Route.Maneuver m = new Route.Maneuver(Route.Turn.STRAIGHT, start[i], "Đi thẳng");
        m.lanes = l;
        r.maneuvers.add(m);
    }

    private LaneAdvisor.Lanes lanesBefore(int[] edges, double[] start, int i, String kind, boolean fork, int mode, double after) {
        if (mode != RoadGraph.CAR && mode != RoadGraph.MOTO) return null;
        LaneAdvisor.Lanes rule = null;
        for (int k = i - 1; k >= 0 && start[i] - start[k + 1] < 150 && start[k + 1] > after; k--) {
            int e = edges[k];
            if (g.laneCount(e) < 2) {
                if (g.laneCount(e) == 1) break;
                continue;
            }
            LaneAdvisor.Lanes l = LaneAdvisor.recommend(g.laneText(e), g.laneCount(e), kind, mode == RoadGraph.MOTO);
            if (l != null && l.mapped) return l;
            if (fork) {  // the main branch of a fork often carries straight-on arrows
                LaneAdvisor.Lanes ahead = LaneAdvisor.recommend(g.laneText(e), g.laneCount(e), "through", mode == RoadGraph.MOTO);
                if (ahead != null && ahead.mapped) return ahead;
            }
            if (rule == null) rule = l;
        }
        return rule != null && rule.useful() ? rule : null;
    }

    private void hazards(Route r, int[] edges, double[] start, int mode) {
        double s = 90, n = -90, w = 180, e = -180;
        for (int i = 0; i < r.lat.length; i++) {
            s = Math.min(s, r.lat[i]);
            n = Math.max(n, r.lat[i]);
            w = Math.min(w, r.lon[i]);
            e = Math.max(e, r.lon[i]);
        }
        List<Hazard> found = new ArrayList<>();
        double pad = 0.0005;
        for (int i = 0; i < g.hazardCount; i++) {
            double la = g.hazardLat(i), lo = g.hazardLon(i);
            if (la < s - pad || la > n + pad || lo < w - pad || lo > e + pad) continue;
            place(r, new Hazard(g.hazardKind(i), g.hazardValue(i), g.hazardNote(i), la, lo), found);
        }
        for (Hazard h : extra) place(r, new Hazard(h.kind, h.value, h.note, h.lat, h.lon), found);
        int clearance = mode == RoadGraph.CAR ? 35 : 22;
        for (int i = 0; i < edges.length; i++) {
            int h = g.maxHeight(edges[i]);
            if (h > 0 && h <= clearance && (i == 0 || g.maxHeight(edges[i - 1]) != h)) {
                Hazard x = new Hazard(Hazard.HEIGHT, h, "", g.lat(edges[i], 0), g.lon(edges[i], 0));
                x.at = start[i];
                found.add(x);
            }
            if (i > 0) bannedTurns(edges[i - 1], start[i], mode, found);
        }
        found.sort((x, y) -> Double.compare(x.at, y.at));
        for (Hazard h : found) {
            boolean repeat = false;
            for (int k = r.hazards.size() - 1; k >= 0 && h.at - r.hazards.get(k).at < 60; k--) {
                Hazard p = r.hazards.get(k);
                if (p.kind == h.kind && p.title().equals(h.title())) repeat = true;
            }
            if (!repeat) r.hazards.add(h);
        }
    }

    private static void place(Route r, Hazard h, List<Hazard> out) {
        double[] p = r.project(h.lat, h.lon, 0, r.length);
        if (p[1] > h.reach() || ((h.kind == Hazard.HEIGHT) && h.value > (r.mode == RoadGraph.CAR ? 35 : 22))) return;
        h.at = p[0];
        out.add(h);
    }

    /** The no-turn signs a rider sees at this junction. */
    private void bannedTurns(int in, double at, int mode, List<Hazard> out) {
        int node = g.head(in);
        for (int j = g.outStart(node); j < g.outEnd(node); j++) {
            int o = g.out(j);
            if ((g.banned(in, o) & mode) == 0) continue;
            double t = turnAngle(in, o);
            String text = Math.abs(t) > 150 ? "Cấm quay đầu" : t < -35 ? "Cấm rẽ trái" : t > 35 ? "Cấm rẽ phải" : "Cấm đi thẳng";
            Hazard h = new Hazard(Hazard.SIGN, 1, text, g.nodeLat(node), g.nodeLon(node));
            h.at = at;
            out.add(h);
        }
    }
}
