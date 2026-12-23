package com.hanoiselfnav.nav;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Low-emission zones on the desktop. Args: pack, zone table. Lines: "rule zone vehicle ms" or "trip mode vehicle ms lat lon lat lon". */
public final class ZoneCheck {
    public static void main(String[] a) throws Exception {
        PrintStream out = new PrintStream(System.out, true, "UTF-8");
        LowEmission zones = new LowEmission(new InputStreamReader(new FileInputStream(a[1]), StandardCharsets.UTF_8));
        RoadGraph graph = new RoadGraph(new File(a[0]));
        Router router = new Router(graph);
        for (Scanner in = new Scanner(System.in, "UTF-8").useLocale(Locale.ROOT); in.hasNext(); ) {
            if (in.next().equals("rule")) {
                out.println(zones.rule(in.next(), in.next(), in.nextLong()));
                continue;
            }
            int mode = in.nextInt();
            String vehicle = in.next();
            long now = in.nextLong();
            double la = in.nextDouble(), lo = in.nextDouble(), lb = in.nextDouble(), lob = in.nextDouble();
            List<LowEmission.Closed> closed = zones.closed(vehicle, now, la, lo);
            router.setClosed(new ArrayList<>());
            Route plain = router.route(la, lo, Double.NaN, lb, lob, mode);
            router.setClosed(closed);
            Route r = router.route(la, lo, Double.NaN, lb, lob, mode);
            double[] in2 = new double[2];
            int k = 0;
            for (Route x : new Route[]{plain, r}) {
                for (double d = 0; d < x.length; d += 10) if (LowEmission.at(closed, x.pointAt(d)[0], x.pointAt(d)[1]) != null) in2[k] += 10;
                k++;
            }
            List<String> said = new ArrayList<>(), free = new ArrayList<>();
            Navigator nav = new Navigator(r);
            FreeDrive fd = new FreeDrive(graph, new ArrayList<>(), mode);
            fd.setClosed(closed);
            for (double d = 0; d <= r.length; d += 8) for (String s : nav.update(r.pointAt(d)[0], r.pointAt(d)[1], 5, 30, (long) (d * 120)).say) if (s.contains("phát thải") || s.contains("đi bộ Hồ")) said.add(s);
            for (double d = 0; d <= plain.length; d += 8) for (String s : fd.update(plain.pointAt(d)[0], plain.pointAt(d)[1], plain.pointAt(d)[2], 30, (long) (d * 120)).say) if (s.contains("phát thải") || s.contains("đi bộ Hồ")) free.add(s);
            out.printf(Locale.ROOT, "%d\t%.0f\t%.0f\t%.0f\t%.0f\t%s\t%s%n", closed.size(), plain.length, in2[0], r.length, in2[1], said, free);
        }
    }
}
