package com.hanoiselfnav.nav;

import java.io.File;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Desktop check of the phone engine. Reads "mode lat lon lat lon" lines, or "lanes" cases, from stdin. */
public final class NavCheck {
    public static void main(String[] a) throws Exception {
        PrintStream out = new PrintStream(System.out, true, "UTF-8");
        Scanner in = new Scanner(System.in, "UTF-8").useLocale(Locale.ROOT);
        if (a[0].equals("lanes")) {
            while (in.hasNextLine()) {
                String[] f = in.nextLine().split("\t", -1);
                LaneAdvisor.Lanes l = LaneAdvisor.recommend(f[0], Integer.parseInt(f[1]), f[2], f[3].equals("1"));
                StringBuilder s = new StringBuilder();
                if (l != null) for (boolean u : l.use) s.append(u ? '1' : '0');
                out.println(l == null ? "-" : s + "\t" + (l.mapped ? "mapped" : "rule") + "\t" + l.text());
            }
            return;
        }
        Router router = new Router(new RoadGraph(new File(a[0])));
        boolean verbose = a.length > 1;
        while (in.hasNext()) {
            int mode = in.nextInt();
            double la = in.nextDouble(), lo = in.nextDouble(), lb = in.nextDouble(), lob = in.nextDouble();
            long t = System.nanoTime();
            Route r = router.route(la, lo, Double.NaN, lb, lob, mode);
            double ms = (System.nanoTime() - t) / 1e6;
            if (r == null) { out.println("none"); continue; }
            // Drive it: 1 fix per second at 30 km/h with 5 m of GPS noise.
            Navigator nav = new Navigator(r);
            Random rnd = new Random(7);
            int says = 0, reroutes = 0; double lastP = 0; boolean arrived = false, back = false;
            for (double d = 0; d <= r.length + 9; d += 8.33) {
                double[] p = r.pointAt(Math.min(d, r.length));
                Navigator.State s = nav.update(p[0] + rnd.nextGaussian() * 4e-5, p[1] + rnd.nextGaussian() * 4e-5, 8, 30, (long) (d / 8.33 * 1000));
                if (s.needsReroute) reroutes++;
                if (s.progress < lastP - 40) back = true;
                lastP = s.progress; arrived |= s.arrived;
                for (String x : s.say) { says++; if (verbose) out.printf(Locale.ROOT, "  %6.0f m  %s%n", s.progress, x); }
            }
            StringBuilder shape = new StringBuilder();
            for (Route.Maneuver m : r.maneuvers) if (verbose) out.printf(Locale.ROOT, "  > %6.0f %s %s %s%n", m.at, m.turn, m.text, m.lanes == null ? "" : "[" + m.lanes.text() + "]");
            if (verbose) for (Hazard h : r.hazards) out.printf(Locale.ROOT, "  ! %6.0f %s %s%n", h.at, h.title(), h.kind == Hazard.CAMERA ? h.note : "");
            int lanes = 0; for (Route.Maneuver m : r.maneuvers) if (m.lanes != null) lanes++;
            out.printf(Locale.ROOT, "R\t%.0f\t%.0f\t%.1f\t%d\t%d\t%d\t%d\t%b\t%b\t%d%n", r.length, r.seconds, ms, r.maneuvers.size(), lanes, r.hazards.size(), reroutes, arrived, back, says);
        }
    }
}
