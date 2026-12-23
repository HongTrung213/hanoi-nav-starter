package com.hanoiselfnav.nav;

import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.IntBuffer;
import java.nio.MappedByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * Read-only road network of the offline pack (written by scripts/build_offline_pack.py).
 * The file is memory-mapped, so opening it is instant and costs almost no heap.
 * A directed edge is segment * 2, plus 1 when travelled backwards.
 */
public final class RoadGraph {
    public static final int CAR = 1, MOTO = 2, BIKE = 4, FOOT = 8;
    static final int F_BRIDGE = 1, F_ROUNDABOUT = 4, F_ALLEY = 8, F_TOLL = 16, F_PRIVATE = 32, F_WINDING = 64;
    static final int FERRY = 21;
    private static final int SEG = 6, WAY = 8;

    final int nodeCount, segCount, hazardCount, banCount;
    private final int minLat, minLon, cell, cols, rows;
    private final IntBuffer nodes, first, adj, segs, geom, ways, strOff, bans, cellFirst, cellItems, hazards;
    private final ByteBuffer modes, strings;

    public RoadGraph(File file) throws IOException {
        MappedByteBuffer all;
        try (RandomAccessFile raf = new RandomAccessFile(file, "r")) {
            all = raf.getChannel().map(FileChannel.MapMode.READ_ONLY, 0, raf.length());
        }
        all.order(ByteOrder.LITTLE_ENDIAN);
        byte[] magic = new byte[8];
        all.get(magic);
        if (!"HNAV0001".equals(new String(magic, StandardCharsets.US_ASCII))) throw new IOException("Unknown map pack");
        int n = all.getInt();
        ByteBuffer[] s = new ByteBuffer[n];
        for (int i = 0; i < n; i++) {
            int off = all.getInt(12 + i * 8), len = all.getInt(16 + i * 8);
            ByteBuffer part = all.duplicate();
            part.position(off);
            part.limit(off + len);
            s[i] = part.slice().order(ByteOrder.LITTLE_ENDIAN);
        }
        IntBuffer head = s[0].asIntBuffer();
        minLat = head.get(0);
        minLon = head.get(1);
        cell = head.get(2);
        cols = head.get(3);
        rows = head.get(4);
        nodes = s[1].asIntBuffer();
        first = s[2].asIntBuffer();
        adj = s[3].asIntBuffer();
        segs = s[4].asIntBuffer();
        modes = s[5];
        geom = s[6].asIntBuffer();
        ways = s[7].asIntBuffer();
        strOff = s[8].asIntBuffer();
        strings = s[9];
        bans = s[10].asIntBuffer();
        cellFirst = s[11].asIntBuffer();
        cellItems = s[12].asIntBuffer();
        hazards = s[13].asIntBuffer();
        nodeCount = nodes.limit() / 2;
        segCount = segs.limit() / SEG;
        hazardCount = hazards.limit() / 5;
        banCount = bans.limit() / 3;
    }

    int tail(int e) { return segs.get((e >> 1) * SEG + (e & 1)); }
    int head(int e) { return segs.get((e >> 1) * SEG + 1 - (e & 1)); }
    int way(int e) { return segs.get((e >> 1) * SEG + 2); }
    double length(int e) { return segs.get((e >> 1) * SEG + 3) / 10.0; }
    int points(int e) { return segs.get((e >> 1) * SEG + 5); }
    boolean allows(int e, int mode) { return (modes.get(e) & mode) != 0; }
    int outStart(int node) { return first.get(node); }
    int outEnd(int node) { return first.get(node + 1); }
    int out(int i) { return adj.get(i); }
    double nodeLat(int n) { return nodes.get(n * 2) / 1e6; }
    double nodeLon(int n) { return nodes.get(n * 2 + 1) / 1e6; }

    /** Point i along the edge in travel direction. */
    double lat(int e, int i) { return geom.get(geomAt(e, i)) / 1e6; }
    double lon(int e, int i) { return geom.get(geomAt(e, i) + 1) / 1e6; }
    private int geomAt(int e, int i) {
        int s = (e >> 1) * SEG;
        return 2 * (segs.get(s + 4) + ((e & 1) == 0 ? i : segs.get(s + 5) - 1 - i));
    }

    String name(int e) { return string(ways.get(way(e) * WAY)); }
    int nameId(int e) { return ways.get(way(e) * WAY); }
    int roadClass(int e) { return ways.get(way(e) * WAY + 3) & 0xff; }
    int flags(int e) { return ways.get(way(e) * WAY + 3) >> 8 & 0xff; }
    /** Height limit in decimetres, 0 when none is mapped. */
    int maxHeight(int e) { return ways.get(way(e) * WAY + 3) >> 16 & 0xff; }
    /** Many road pieces around the end of this edge: a town, where junctions and traffic slow everyone down. */
    boolean town(int e) {
        int n = head(e), y = (nodes.get(n * 2) - minLat) / cell, x = (nodes.get(n * 2 + 1) - minLon) / cell;
        if (y < 0 || x < 0 || y >= rows || x >= cols) return false;
        return cellFirst.get(y * cols + x + 1) - cellFirst.get(y * cols + x) > 60;
    }

    int laneCount(int e) { return ways.get(way(e) * WAY + 4) >> ((e & 1) * 8) & 0xff; }
    String laneText(int e) { return string(ways.get(way(e) * WAY + 1 + (e & 1))); }
    long osmWay(int e) { return ways.get(way(e) * WAY + 6) | (long) ways.get(way(e) * WAY + 7) << 31; }

    private int limitByte(int e, int mode) {
        return ways.get(way(e) * WAY + 5) >> (((e & 1) * 2 + (mode == MOTO ? 1 : 0)) * 8) & 0xff;
    }
    int limit(int e, int mode) { return limitByte(e, mode) & 127; }
    /** False when the value is only the legal default for a road with no mapped sign. */
    boolean limitPosted(int e, int mode) { return (limitByte(e, mode) & 128) != 0; }

    String string(int id) {
        int a = strOff.get(id), b = strOff.get(id + 1);
        byte[] out = new byte[b - a];
        for (int i = a; i < b; i++) out[i - a] = strings.get(i);
        return new String(out, StandardCharsets.UTF_8);
    }

    /** Vehicles that may not go from edge a to edge b. */
    int banned(int a, int b) {
        int lo = 0, hi = banCount - 1;
        while (lo <= hi) {
            int mid = (lo + hi) >>> 1, x = bans.get(mid * 3), y = bans.get(mid * 3 + 1);
            if (x == a && y == b) return bans.get(mid * 3 + 2);
            if (x < a || (x == a && y < b)) lo = mid + 1; else hi = mid - 1;
        }
        return 0;
    }

    double hazardLat(int i) { return hazards.get(i * 5) / 1e6; }
    double hazardLon(int i) { return hazards.get(i * 5 + 1) / 1e6; }
    int hazardKind(int i) { return hazards.get(i * 5 + 2) & 0xff; }
    private int hazardBearing(int i) { return (hazards.get(i * 5 + 2) >> 8) - 1; }
    int hazardValue(int i) { return hazards.get(i * 5 + 3); }
    String hazardNote(int i) { return string(hazards.get(i * 5 + 4)); }

    Hazard hazard(int i) { return new Hazard(hazardKind(i), hazardValue(i), hazardNote(i), hazardLat(i), hazardLon(i), hazardBearing(i)); }

    /** Every mapped warning point, for drawing on the map. */
    public List<Hazard> hazards() {
        List<Hazard> out = new ArrayList<>(hazardCount);
        for (int i = 0; i < hazardCount; i++) out.add(hazard(i));
        return out;
    }

    /** Name of the closest road within 150 m, or "". */
    public String roadAt(double lat, double lon) {
        Snap s = snap(lat, lon, Double.NaN, FOOT);
        return s == null || s.distance > 150 ? "" : name(s.seg * 2);
    }

    /** A position on a segment. {@code t} is metres from the segment's first point. */
    static final class Snap {
        int seg = -1;
        double t, score = Double.MAX_VALUE, distance = Double.MAX_VALUE, lat, lon;
    }

    /** Closest road the vehicle may use, within about 1.5 km. */
    Snap snap(double lat, double lon, double heading, int mode) {
        Snap best = new Snap();
        int cy = (int) Math.floor((lat * 1e6 - minLat) / cell), cx = (int) Math.floor((lon * 1e6 - minLon) / cell);
        for (int ring = 0; ring <= 3; ring++) {
            for (int y = cy - ring; y <= cy + ring; y++) {
                for (int x = cx - ring; x <= cx + ring; x++) {
                    if (Math.max(Math.abs(y - cy), Math.abs(x - cx)) != ring || y < 0 || x < 0 || y >= rows || x >= cols) continue;
                    int c = y * cols + x;
                    for (int i = cellFirst.get(c); i < cellFirst.get(c + 1); i++) snapTo(cellItems.get(i), lat, lon, heading, mode, best);
                }
            }
            if (best.seg >= 0 && (ring > 0 || best.distance < 60)) break;
        }
        return best.seg < 0 ? null : best;
    }

    /** Dirt tracks, private and service roads, and roads across the direction of travel must be clearly closer to win. */
    private void snapTo(int seg, double lat, double lon, double heading, int mode, Snap best) {
        int e = seg * 2, cls = roadClass(e);
        if (((modes.get(e) | modes.get(e + 1)) & mode) == 0 || cls == FERRY) return;
        boolean motor = mode == CAR || mode == MOTO;
        double extra = !motor ? 0 : (flags(e) & F_PRIVATE) != 0 || cls == 9 || cls == 10 ? 40 : cls == 8 ? 8 : 0;
        double along = 0;
        for (int i = 0, n = points(e) - 1; i < n; i++) {
            double aLat = lat(e, i), aLon = lon(e, i), bLat = lat(e, i + 1), bLon = lon(e, i + 1);
            double len = Geo.distance(aLat, aLon, bLat, bLon), f = Geo.project(aLat, aLon, bLat, bLon, lat, lon);
            double pLat = aLat + (bLat - aLat) * f, pLon = aLon + (bLon - aLon) * f;
            double d = Geo.distance(pLat, pLon, lat, lon);
            double score = d + extra;
            if (score < best.score && !Double.isNaN(heading)) {
                double t = Math.abs(Geo.turn(heading, Geo.bearing(aLat, aLon, bLat, bLon)));
                boolean both = (modes.get(e) & modes.get(e + 1) & mode) != 0;
                boolean fwd = (modes.get(e) & mode) != 0;
                double off = both ? Math.min(t, 180 - t) : fwd ? t : 180 - t;
                if (off > 45) score += 25;
            }
            if (score < best.score) {
                best.score = score;
                best.seg = seg;
                best.distance = d;
                best.t = along + len * f;
                best.lat = pLat;
                best.lon = pLon;
            }
            along += len;
        }
    }
}
