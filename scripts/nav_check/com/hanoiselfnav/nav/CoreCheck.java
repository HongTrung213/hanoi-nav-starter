package com.hanoiselfnav.nav;

import java.io.File;
import java.util.*;

/** Compares the Rust search with the Java one: road file, low-emission table, number of trips, area (north or south). Needs -Djava.library.path. */
public final class CoreCheck {
    private static final double[][] NORTH = {{21.03, 105.82}, {20.86, 106.68}, {21.59, 105.84}, {22.33, 103.84}, {20.25, 105.97}, {21.39, 103.02},
            {21.33, 105.40}, {20.95, 107.08}, {19.81, 105.78}, {22.66, 106.25}, {22.82, 104.98}, {21.52, 107.97}},
            SOUTH = {{10.78, 106.69}, {10.04, 105.77}, {10.35, 107.08}, {11.94, 108.44}, {12.25, 109.18}, {9.18, 105.15}, {10.93, 108.10}, {11.31, 106.10},
                    {12.68, 108.04}, {10.22, 103.96}, {9.94, 106.34}, {11.54, 106.89}};

    public static void main(String[] a) throws Exception {
        RoadGraph graph = new RoadGraph(new File(a[0]));
        LowEmission zones = new LowEmission(new java.io.InputStreamReader(new java.io.FileInputStream(a[1]), java.nio.charset.StandardCharsets.UTF_8));
        List<LowEmission.Closed> closed = new ArrayList<>();
        for (LowEmission.Zone z : zones.zones) closed.add(new LowEmission.Closed(z, ""));
        Router rust = new Router(graph, true), java = new Router(graph, false);
        if (!rust.native_()) throw new IllegalStateException("The Rust library did not load");
        double[][] TOWNS = a.length > 3 && a[3].equals("south") ? SOUTH : NORTH;
        Random rnd = new Random(11);
        int bad = 0, none = 0, trips = Integer.parseInt(a[2]);
        double[][] ms = new double[2][2];
        for (int i = 0; i < trips; i++) {
            boolean far = i % 4 == 0;
            double[] p = TOWNS[far ? rnd.nextInt(TOWNS.length) : 0], q = TOWNS[far ? rnd.nextInt(TOWNS.length) : 0];
            int mode = far ? 1 + rnd.nextInt(2) : 1 << rnd.nextInt(4);
            double[] t = {p[0] + rnd.nextGaussian() * .02, p[1] + rnd.nextGaussian() * .025, q[0] + rnd.nextGaussian() * .02, q[1] + rnd.nextGaussian() * .025};
            double heading = i % 3 == 0 ? rnd.nextInt(360) : Double.NaN;
            List<LowEmission.Closed> shut = i % 5 == 0 ? closed : new ArrayList<>();
            Route[] r = new Route[2];
            for (int k = 0; k < 2; k++) {
                Router x = k == 0 ? java : rust;
                x.setClosed(shut);
                if (i < 2) x.route(t[0], t[1], heading, t[2], t[3], mode);  // warm up
                x.searchMs = 0;
                r[k] = x.route(t[0], t[1], heading, t[2], t[3], mode);
                ms[k][far ? 1 : 0] += x.searchMs;
            }
            if (r[0] == null && r[1] == null) { none++; continue; }
            // The line may differ where two ways take equally long.
            if (r[0] == null || r[1] == null || Math.abs(r[0].seconds - r[1].seconds) > 20 && Math.abs(java.lastCost - rust.lastCost) > 1.5) {
                bad++;
                System.out.printf(Locale.ROOT, "DIFFERENT mode %d heading %.0f %s: java %s, rust %s%n", mode, heading, Arrays.toString(t), show(r[0], java), show(r[1], rust));
            }
        }
        int farTrips = (trips + 3) / 4;
        System.out.printf(Locale.ROOT, "%d trips, %d without a road, %d different%n", trips, none, bad);
        System.out.printf(Locale.ROOT, "search only: in town java %.1f ms, rust %.1f ms; between towns java %.0f ms, rust %.0f ms%n",
                ms[0][0] / (trips - farTrips), ms[1][0] / (trips - farTrips), ms[0][1] / farTrips, ms[1][1] / farTrips);
        System.exit(bad > 0 ? 1 : 0);
    }

    private static String show(Route r, Router x) { return r == null ? "none" : String.format(Locale.ROOT, "%.0f m %.0f s cost %.1f", r.length, r.seconds, x.lastCost); }
}
