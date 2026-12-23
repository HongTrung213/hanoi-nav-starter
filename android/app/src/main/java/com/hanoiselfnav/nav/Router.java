package com.hanoiselfnav.nav;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * A* over directed edges, so turn bans and turn delays are exact. Not thread-safe: use one at a time.
 * NavCore does the same search in Rust, and the one here steps in when that library is missing. Change costs in both.
 */
public final class Router {
    // Order of CLASSES in app/roads.py. Average door-to-door km/h, not limits.
    private static final int[] KMH_MOTO = {30, 38, 32, 29, 26, 22, 18, 14, 13, 10, 8, 5, 5, 3, 10, 30, 30, 26, 25, 22, 15, 7};
    private static final int[] KMH_CAR = {80, 42, 31, 27, 23, 19, 14, 11, 10, 8, 5, 5, 5, 3, 5, 45, 33, 26, 23, 20, 12, 7};
    // The same outside towns, for motorway to residential.
    private static final int[] OPEN_MOTO = {30, 45, 41, 38, 33, 27, 20};
    private static final int[] OPEN_CAR = {84, 51, 46, 40, 34, 25, 17};
    private static final String[] TURN_TEXT = {"", "Đi thẳng", "Chếch sang trái", "Rẽ trái", "Chếch sang phải", "Rẽ phải", "Quay đầu", "", ""};

    private final RoadGraph g;
    private final NavCore core;
    private float[] cost;  // the Java search makes its tables when it is first used
    private int[] prev, seen;
    private int round;
    private int[] heap = new int[4096];
    private float[] key = new float[4096];
    private int heapSize;
    private final List<Hazard> extra = new ArrayList<>();
    private List<LowEmission.Closed> closed = new ArrayList<>();
    private int[] shut = {};  // segments in closed zones, sorted
    /** For the desktop check: time spent searching, and what the last trip cost. */
    double searchMs, lastCost;

    public Router(RoadGraph graph) { this(graph, true); }

    Router(RoadGraph graph, boolean rust) {
        g = graph;
        core = rust ? NavCore.open(graph) : null;
    }

    /** True when the search runs in Rust. */
    public boolean native_() { return core != null; }

    /** Points the rider saved on this phone. */
    public void setReports(List<Hazard> reports) {
        extra.clear();
        extra.addAll(reports);
    }

    /** Zones this vehicle may not enter on the next trip. Used only when the trip starts or ends inside, or nothing goes round. */
    public void setClosed(List<LowEmission.Closed> zones) {
        closed = zones;
        java.util.TreeSet<Integer> in = new java.util.TreeSet<>();
        for (LowEmission.Closed c : zones) {
            for (int seg : g.segments(c.zone.south, c.zone.west, c.zone.north, c.zone.east)) {
                int e = seg * 2, k = g.points(e) / 2;
                if (c.zone.contains((g.lat(e, k - 1) + g.lat(e, k)) / 2, (g.lon(e, k - 1) + g.lon(e, k)) / 2)) in.add(seg);
            }
        }
        shut = new int[in.size()];
        int n = 0;
        for (int seg : in) shut[n++] = seg;
    }

    private boolean shut(int e, int mode) {
        return shut.length > 0 && (mode == RoadGraph.CAR || mode == RoadGraph.MOTO) && Arrays.binarySearch(shut, e >> 1) >= 0;
    }

    private double speed(int e, int mode) {
        int cls = g.roadClass(e);
        double v = mode == RoadGraph.FOOT ? 4.8 : mode == RoadGraph.BIKE ? (cls == 11 || cls == 13 ? 4 : cls == RoadGraph.FERRY ? 7 : 13)
                : mode == RoadGraph.MOTO ? KMH_MOTO[cls] : KMH_CAR[cls];
        if (mode == RoadGraph.CAR || mode == RoadGraph.MOTO) {
            int f = g.flags(e);
            if (cls < OPEN_CAR.length && !g.town(e)) {
                v = Math.max(v, mode == RoadGraph.MOTO ? OPEN_MOTO[cls] : OPEN_CAR[cls]);
                if ((f & RoadGraph.F_WINDING) != 0) v = Math.min(v, 29);
            }
            if (g.limitPosted(e, mode)) v = Math.min(v, g.limit(e, mode) * 0.8);
            if ((f & RoadGraph.F_ALLEY) != 0) v *= mode == RoadGraph.CAR ? 0.45 : 0.8;  // ngõ: narrow, often blocked for cars
        }
        return v / 3.6;
    }

    private double seconds(int e, int mode) { return g.length(e) / speed(e, mode); }

    private double weight(int e, int mode) {
        double w = seconds(e, mode);
        if (shut(e, mode)) w *= 40;
        return (g.flags(e) & RoadGraph.F_PRIVATE) != 0 ? w * 4 : w;
    }

    private static double vmax(int mode) {
        return (mode == RoadGraph.FOOT ? 4.8 : mode == RoadGraph.BIKE ? 13 : mode == RoadGraph.MOTO ? 48 : 85) / 3.6;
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
        if (mode == RoadGraph.FOOT || g.sameWay(a, b)) return 0;
        double t = Geo.turn(g.bearing(a, true), g.bearing(b, false));
        if (Math.abs(t) > 150) return 25;
        return t < -40 ? 8 : t > 40 ? 3 : 0;
    }

    /** Past these distances from both ends a trip stays on through roads. Without this a 300 km trip would search every village lane. */
    private static final double LOCAL_M = 15000, MINOR_M = 40000;

    private boolean tooSmall(int e, double aLat, double aLon, double bLat, double bLon) {
        int cls = g.roadClass(e);
        if (cls < 5 || cls >= 15) return false;
        double far = cls == 5 ? MINOR_M : LOCAL_M, lat = g.nodeLat(g.head(e)), lon = g.nodeLon(g.head(e));
        return Geo.distance(lat, lon, aLat, aLon) > far && Geo.distance(lat, lon, bLat, bLon) > far;
    }

    /**
     * @param heading direction of travel in degrees, or NaN. Keeps a moving vehicle from being told to turn round.
     * @return null when no road connects the two points for this vehicle
     */
    public Route route(double fromLat, double fromLon, double heading, double toLat, double toLon, int mode) {
        Route r = search(fromLat, fromLon, heading, toLat, toLon, mode, true);
        return r != null || Geo.distance(fromLat, fromLon, toLat, toLon) < LOCAL_M ? r : search(fromLat, fromLon, heading, toLat, toLon, mode, false);
    }

    private Route search(double fromLat, double fromLon, double heading, double toLat, double toLon, int mode, boolean throughRoads) {
        RoadGraph.Snap a = g.snap(fromLat, fromLon, heading, mode), b = g.snap(toLat, toLon, Double.NaN, mode);
        if (a == null || b == null) return null;
        long began = System.nanoTime();
        int[] edges = core == null ? null : core.search(mode, heading, throughRoads, a, b, mode == RoadGraph.CAR || mode == RoadGraph.MOTO ? shut : new int[0]);
        if (edges == null) edges = searchInJava(a, b, heading, mode, throughRoads);
        searchMs += (System.nanoTime() - began) / 1e6;
        if (edges.length == 0) return null;
        double tA = Math.min(a.t, g.length(a.seg * 2)), tB = Math.min(b.t, g.length(b.seg * 2));
        lastCost = 0;
        for (int i = 0; i < edges.length; i++) {
            double len = g.length(edges[i]), from = 0, to = len;
            if (i == 0) from = (edges[i] & 1) == 0 ? tA : len - tA;
            if (i == edges.length - 1) to = (edges[i] & 1) == 0 ? tB : len - tB;
            lastCost += weight(edges[i], mode) * (to - from) / len + (i > 0 ? edges[i] == (edges[i - 1] ^ 1) ? 40 : turnSeconds(edges[i - 1], edges[i], mode) : 0);
        }
        if (!Double.isNaN(heading) && Math.abs(Geo.turn(heading, g.bearing(edges[0], false))) > 100) lastCost += 90;
        return build(edges, a, b, tA, tB, mode);
    }

    private int[] searchInJava(RoadGraph.Snap a, RoadGraph.Snap b, double heading, int mode, boolean throughRoads) {
        if (cost == null) {
            cost = new float[g.segCount * 2];
            prev = new int[g.segCount * 2];
            seen = new int[g.segCount * 2];
        }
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
            if (!Double.isNaN(heading) && Math.abs(Geo.turn(heading, g.bearing(e, false))) > 100) c += 90;
            if (a.seg == b.seg && (dir == 0 ? tB >= tA : tB <= tA)) {
                return new int[]{e};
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
            boolean moved = false;
            for (int i = 0, count = g.outCount(node); i < count; i++) {
                int n = g.out(node, i);
                if (n == (e ^ 1) || !g.allows(n, mode) || (g.banned(e, n) & mode) != 0) continue;
                moved = true;
                if (throughRoads && tooSmall(n, a.lat, a.lon, tLat, tLon)) continue;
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
        if (goal < 0) return new int[0];
        List<Integer> path = new ArrayList<>();
        path.add(goal);
        for (int e = goalPrev; e != -1; e = prev[e]) path.add(e);
        int[] edges = new int[path.size()];
        for (int i = 0; i < edges.length; i++) edges[i] = path.get(edges.length - 1 - i);
        return edges;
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

    private static String onto(String name) { return name.isEmpty() ? "" : name.startsWith("hướng ") ? " " + name : " vào " + name; }

    private void maneuvers(Route r, int[] edges, double[] start, int mode) {
        String first = "";
        for (int i = 0; i < edges.length && first.isEmpty() && start[i] < 300; i++) first = g.name(edges[i]);
        r.maneuvers.add(new Route.Maneuver(Route.Turn.START, 0, first.isEmpty() ? "Bắt đầu đi" : (first.startsWith("hướng ") ? "Bắt đầu đi " : "Bắt đầu trên ") + first));
        for (int i = 1; i < edges.length; i++) {
            int in = edges[i - 1], out = edges[i];
            if ((g.flags(out) & RoadGraph.F_ROUNDABOUT) != 0 && (g.flags(in) & RoadGraph.F_ROUNDABOUT) == 0) {
                int exits = 0, k = i;
                while (k < edges.length && (g.flags(edges[k]) & RoadGraph.F_ROUNDABOUT) != 0) {
                    int node = g.head(edges[k]);
                    boolean exit = false;
                    for (int j = 0; j < g.outCount(node); j++) {
                        int o = g.out(node, j);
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
            boolean follows = g.nameId(in) == g.nameId(out) && g.roadClass(in) == g.roadClass(out) && g.roadClass(out) <= 4;
            for (int j = 0, node = g.tail(out); j < g.outCount(node); j++) {
                int o = g.out(node, j);
                if (o == (in ^ 1) || o == out || !g.allows(o, mode)) continue;
                choices++;
                double t = turnAngle(in, o);
                // A bend in the main road with a lane beside it needs no words. A road of similar rank ahead does.
                if (g.roadClass(o) <= g.roadClass(out) || g.nameId(o) == g.nameId(out) && !g.name(o).isEmpty()
                        || (g.roadClass(o) <= 5 && Math.abs(t) < Math.abs(angle) - 20)) follows = false;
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
            if ((choices == 0 || (follows && j == i)) && Math.abs(total) < 150) continue;  // a bend, not a junction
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
        // The line in pieces with a box around each, so a long trip only measures warnings that are near it.
        int parts = (r.lat.length - 2) / PART + 1;
        double[][] box = new double[parts][];
        for (int p = 0; p < parts; p++) {
            double[] b = {90, 180, -90, -180};
            for (int i = p * PART; i <= Math.min(r.lat.length - 1, (p + 1) * PART); i++) {
                b[0] = Math.min(b[0], r.lat[i] - 0.0005);
                b[1] = Math.min(b[1], r.lon[i] - 0.0005);
                b[2] = Math.max(b[2], r.lat[i] + 0.0005);
                b[3] = Math.max(b[3], r.lon[i] + 0.0005);
            }
            box[p] = b;
        }
        List<Hazard> found = new ArrayList<>();
        for (int i = 0; i < g.hazardCount; i++) {
            double[] at = near(r, box, g.hazardLat(i), g.hazardLon(i));
            if (at != null) place(r, g.hazard(i), at, found);
        }
        for (Hazard h : extra) {
            double[] at = near(r, box, h.lat, h.lon);
            if (at != null) place(r, new Hazard(h.kind, h.value, h.note, h.lat, h.lon), at, found);
        }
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
        if (mode == RoadGraph.CAR || mode == RoadGraph.MOTO) zones(r, found);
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

    /** Where the trip goes into a closed zone. */
    private void zones(Route r, List<Hazard> out) {
        if (closed.isEmpty()) return;
        List<String> said = new ArrayList<>();
        LowEmission.Closed before = null;
        for (double at = 0; at <= r.length; at += 15) {
            double[] p = r.pointAt(at);
            LowEmission.Closed c = LowEmission.at(closed, p[0], p[1]);
            if (c != null && c != before && !said.contains(c.text)) {
                Hazard h = new Hazard(Hazard.ZONE, 1, c.text, p[0], p[1]);
                h.at = at;
                out.add(h);
                said.add(c.text);
            }
            before = c;
        }
    }

    private static final int PART = 48;

    private static double[] near(Route r, double[][] box, double lat, double lon) {
        double[] best = null;
        for (int p = 0; p < box.length; p++) {
            double[] b = box[p];
            if (lat < b[0] || lon < b[1] || lat > b[2] || lon > b[3]) continue;
            double[] at = r.projectPart(lat, lon, p * PART, Math.min(r.lat.length - 1, (p + 1) * PART));
            if (best == null || at[1] < best[1]) best = at;
        }
        return best;
    }

    private static void place(Route r, Hazard h, double[] p, List<Hazard> out) {
        if (h.bearing >= 0) {  // meant for one direction: compare with the direction of this trip there
            double[] a = r.pointAt(Math.max(0, p[0] - 15)), b = r.pointAt(Math.min(r.length, p[0] + 15));
            double way = Geo.distance(a[0], a[1], b[0], b[1]) < 5 ? b[2] : Geo.bearing(a[0], a[1], b[0], b[1]);
            if (Math.abs(Geo.turn(h.bearing, way)) > 70) return;
        }
        if (p[1] > h.reach() || ((h.kind == Hazard.HEIGHT) && h.value > (r.mode == RoadGraph.CAR ? 35 : 22))) return;
        h.at = p[0];
        out.add(h);
    }

    /** The no-turn signs a rider sees at this junction. */
    private void bannedTurns(int in, double at, int mode, List<Hazard> out) {
        int node = g.head(in);
        for (int j = 0; j < g.outCount(node); j++) {
            int o = g.out(node, j);
            if ((g.banned(in, o) & mode) == 0) continue;
            double t = turnAngle(in, o);
            String text = Math.abs(t) > 150 ? "Cấm quay đầu" : t < -35 ? "Cấm rẽ trái" : t > 35 ? "Cấm rẽ phải" : "Cấm đi thẳng";
            Hazard h = new Hazard(Hazard.SIGN, 1, text, g.nodeLat(node), g.nodeLon(node));
            h.at = at;
            out.add(h);
        }
    }
}
