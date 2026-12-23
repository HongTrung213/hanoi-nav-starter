package com.hanoiselfnav.nav;

import java.io.BufferedReader;
import java.io.FileInputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/** Prints the trips the phone finds, one line per question, for scripts/test_transit.py to compare with app/transit.py. */
public final class TransitCheck {
    public static void main(String[] a) throws Exception {
        long t0 = System.nanoTime();
        Transit t = new Transit(new InputStreamReader(new FileInputStream(a[0]), StandardCharsets.UTF_8));
        System.err.printf(Locale.ROOT, "loaded %d lines in %d ms%n", t.lineCount(), (System.nanoTime() - t0) / 1_000_000);
        t0 = System.nanoTime();
        int n = 0;
        StringBuilder out = new StringBuilder();
        try (BufferedReader in = new BufferedReader(new InputStreamReader(new FileInputStream(a[1]), StandardCharsets.UTF_8))) {
            for (String row; (row = in.readLine()) != null; n++) {
                String[] f = row.split(" ");
                double[] v = new double[6];
                for (int i = 0; i < 6; i++) v[i] = Double.parseDouble(f[i]);
                List<String> trips = new ArrayList<>();
                for (Transit.Trip p : t.plan(v[0], v[1], v[2], v[3], v[4], v[5] > 0)) {
                    StringBuilder s = new StringBuilder(String.format(Locale.ROOT, "%.0f/%d", p.minutes, p.fare));
                    for (Transit.Leg g : p.legs) {
                        List<String> refs = new ArrayList<>(g.refs);
                        Collections.sort(refs);
                        s.append(' ').append(g.walk ? "w" : (g.metro ? "m" : "b") + String.join(",", refs) + "x" + g.stops + "p" + g.lat.length);
                    }
                    trips.add(s.toString());
                }
                out.append(String.join("|", trips)).append('\n');
            }
        }
        System.err.printf(Locale.ROOT, "%d questions, %d ms each%n", n, (System.nanoTime() - t0) / 1_000_000 / n);
        System.out.write(out.toString().getBytes(StandardCharsets.UTF_8));
        System.out.flush();
    }
}
