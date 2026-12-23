package com.hanoiselfnav.nav;

import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.IntBuffer;
import java.nio.MappedByteBuffer;
import java.nio.ShortBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * Read-only road network of the offline pack (written by scripts/pack_nav.py, which describes the layout).
 * The file is memory-mapped where it lies inside the APK, so opening it is instant and costs almost no heap.
 * A directed edge is segment * 2, plus 1 when travelled backwards.
 */
public final class RoadGraph {
    public static final int CAR = 1, MOTO = 2, BIKE = 4, FOOT = 8;
    static final int F_BRIDGE = 1, F_ROUNDABOUT = 4, F_ALLEY = 8, F_TOLL = 16, F_PRIVATE = 32, F_WINDING = 64;
    static final int FERRY = 21;
    private static final int ATTR = 6;

    final int nodeCount, segCount, hazardCount, banCount;
    private final int minLat, minLon, cell, cols, rows;
    private final IntBuffer nodeBase, nodeFar, firstBase, inBase, inSeg, segs, lenLong, geomOff, attrs, strOff, bans, cellFirst, hazards;
    private final ShortBuffer nodeDelta, lens;
    private final ByteBuffer firstOff, inOff, bearings, geom, strings, cellItems;
    final ByteBuffer all;
    private volatile Shape last;

    /** The line of one segment from its first node to its second. */
    private static final class Shape {
        final int seg;
        final int[] at;  // latitude, longitude in millionths of a degree

        Shape(int seg, int[] at) {
            this.seg = seg;
            this.at = at;
        }
    }

    public RoadGraph(File file) throws IOException {
        this(map(file));
    }

    private static MappedByteBuffer map(File file) throws IOException {
        try (RandomAccessFile raf = new RandomAccessFile(file, "r")) {
            return raf.getChannel().map(FileChannel.MapMode.READ_ONLY, 0, raf.length());
        }
    }

    /** all holds the file and nothing else. */
    public RoadGraph(ByteBuffer all) throws IOException {
        this.all = all;
        all.order(ByteOrder.LITTLE_ENDIAN);
        byte[] magic = new byte[8];
        for (int i = 0; i < 8; i++) magic[i] = all.get(i);
        if (!"HNAV0002".equals(new String(magic, StandardCharsets.US_ASCII))) throw new IOException("Unknown map pack");
        int n = all.getInt(8);
        ByteBuffer[] s = new ByteBuffer[n];
        for (int i = 0; i < n; i++) {
            int off = all.getInt(12 + i * 8), len = all.getInt(16 + i * 8);
            ByteBuffer part = all.duplicate();
            part.limit(off + len);
            part.position(off);
            s[i] = part.slice().order(ByteOrder.LITTLE_ENDIAN);
        }
        IntBuffer head = s[0].asIntBuffer();
        minLat = head.get(0);
        minLon = head.get(1);
        cell = head.get(2);
        cols = head.get(3);
        rows = head.get(4);
        nodeCount = head.get(5);
        segCount = head.get(6);
        nodeBase = s[1].asIntBuffer();
        nodeDelta = s[2].asShortBuffer();
        nodeFar = s[3].asIntBuffer();
        firstBase = s[4].asIntBuffer();
        firstOff = s[5];
        inBase = s[6].asIntBuffer();
        inOff = s[7];
        inSeg = s[8].asIntBuffer();
        segs = s[9].asIntBuffer();
        lens = s[10].asShortBuffer();
        lenLong = s[11].asIntBuffer();
        bearings = s[12];
        geomOff = s[13].asIntBuffer();
        geom = s[14];
        attrs = s[15].asIntBuffer();
        strOff = s[16].asIntBuffer();
        strings = s[17];
        bans = s[18].asIntBuffer();
        cellFirst = s[19].asIntBuffer();
        cellItems = s[20];
        hazards = s[21].asIntBuffer();
        hazardCount = hazards.limit() / 5;
        banCount = bans.limit() / 3;
    }

    int tail(int e) { return segs.get((e >> 1) * 3 + (e & 1)); }
    int head(int e) { return segs.get((e >> 1) * 3 + 1 - (e & 1)); }
    private int word(int e) { return segs.get((e >> 1) * 3 + 2); }
    private int attr(int e, int k) { return attrs.get((word(e) & 0x3ffff) * ATTR + k); }

    double length(int e) {
        int v = lens.get(e >> 1) & 0xffff;
        return (v < 65535 ? v : lookUp(lenLong, 2, e >> 1, 1)) / 10.0;
    }

    /** Value k of the row that starts with this number, in a sorted table. */
    private static int lookUp(IntBuffer table, int width, int id, int k) {
        int lo = 0, hi = table.limit() / width - 1;
        while (lo < hi) {
            int mid = (lo + hi) >>> 1;
            if (table.get(mid * width) < id) lo = mid + 1; else hi = mid;
        }
        return table.get(lo * width + k);
    }

    boolean allows(int e, int mode) { return (word(e) >> 18 + (e & 1) * 4 & mode) != 0; }

    /** Edges that leave a node: first the segments that start there, then those that end there and may be travelled backwards. */
    int outCount(int node) { return firstAt(node + 1) - firstAt(node) + inAt(node + 1) - inAt(node); }
    int out(int node, int i) {
        int own = firstAt(node + 1) - firstAt(node);
        return i < own ? (firstAt(node) + i) * 2 : inSeg.get(inAt(node) + i - own) * 2 + 1;
    }
    private int firstAt(int node) { return firstBase.get(node >> 4) + (firstOff.get(node) & 0xff); }
    private int inAt(int node) { return inBase.get(node >> 4) + (inOff.get(node) & 0xff); }

    private int nodeAt(int n, int k) {
        return nodeDelta.get(n * 2) == Short.MIN_VALUE ? lookUp(nodeFar, 3, n, 1 + k) : nodeBase.get((n >> 4) * 2 + k) + nodeDelta.get(n * 2 + k);
    }
    double nodeLat(int n) { return nodeAt(n, 0) / 1e6; }
    double nodeLon(int n) { return nodeAt(n, 1) / 1e6; }

    /** Direction of travel over the first or the last metres of an edge, in steps of 1.4 degrees. */
    double bearing(int e, boolean end) {
        boolean back = (e & 1) != 0;
        double b = (bearings.get((e >> 1) * 2 + (end != back ? 1 : 0)) & 0xff) * (360 / 256.0);
        return back ? (b + 180) % 360 : b;
    }

    /** The road goes on from edge a into edge b, as one way in OpenStreetMap. */
    boolean sameWay(int a, int b) {
        int x = word(a), y = word(b);
        return ((x ^ y) & 0x3ffff) == 0 && (x >> ((a & 1) == 0 ? 29 : 28) & 1) != 0 && (y >> ((b & 1) == 0 ? 28 : 29) & 1) != 0;
    }

    private int[] shape(int seg) {
        Shape s = last;
        if (s != null && s.seg == seg) return s.at;
        int[] at = {geomOff.get(seg >> 3)};
        for (int i = seg & ~7; i < seg; i++) {
            int bytes = varint(geom, at);
            at[0] += bytes;
        }
        int bytes = varint(geom, at), end = at[0] + bytes, count = 0;
        for (int i = at[0]; i < end; i++) if (geom.get(i) >= 0) count++;
        int[] out = new int[count + 4];
        int a = segs.get(seg * 3), b = segs.get(seg * 3 + 1);
        out[0] = nodeAt(a, 0);
        out[1] = nodeAt(a, 1);
        for (int i = 2; i < count + 2; i++) {
            int v = varint(geom, at);
            out[i] = out[i - 2] + (v >>> 1 ^ -(v & 1));
        }
        out[count + 2] = nodeAt(b, 0);
        out[count + 3] = nodeAt(b, 1);
        last = new Shape(seg, out);
        return out;
    }

    /** Reads one number and moves at[0] behind it. */
    private static int varint(ByteBuffer b, int[] at) {
        int v = 0;
        for (int shift = 0; ; shift += 7) {
            int x = b.get(at[0]++);
            v |= (x & 127) << shift;
            if (x >= 0) return v;
        }
    }

    int points(int e) { return shape(e >> 1).length / 2; }
    /** Point i along the edge in travel direction. */
    double lat(int e, int i) { return point(e, i, 0); }
    double lon(int e, int i) { return point(e, i, 1); }
    private double point(int e, int i, int k) {
        int[] s = shape(e >> 1);
        return s[2 * ((e & 1) == 0 ? i : s.length / 2 - 1 - i) + k] / 1e6;
    }

    String name(int e) { return string(attr(e, 0)); }
    int nameId(int e) { return attr(e, 0); }
    int roadClass(int e) { return attr(e, 3) & 0xff; }
    int flags(int e) { return attr(e, 3) >> 8 & 0xff; }
    /** Height limit in decimetres, 0 when none is mapped. */
    int maxHeight(int e) { return attr(e, 3) >> 16 & 0xff; }
    /** Many road pieces around the end of this edge: a town, where junctions and traffic slow everyone down. */
    boolean town(int e) { return (word(e) >> 26 + (e & 1) & 1) != 0; }

    int laneCount(int e) { return attr(e, 4) >> ((e & 1) * 8) & 0xff; }
    String laneText(int e) { return string(attr(e, 1 + (e & 1))); }

    private int limitByte(int e, int mode) { return attr(e, 5) >> (((e & 1) * 2 + (mode == MOTO ? 1 : 0)) * 8) & 0xff; }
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

    /** Segments that may touch this box. Some come up more than once. */
    List<Integer> segments(double south, double west, double north, double east) {
        List<Integer> out = new ArrayList<>();
        int y0 = row(south, minLat, rows), y1 = row(north, minLat, rows), x0 = row(west, minLon, cols), x1 = row(east, minLon, cols);
        for (int y = y0; y <= y1; y++) {
            for (int x = x0; x <= x1; x++) {
                int[] at = {cellFirst.get(y * cols + x)};
                for (int seg = 0, end = cellFirst.get(y * cols + x + 1); at[0] < end; ) out.add(seg += varint(cellItems, at));
            }
        }
        return out;
    }

    private int row(double v, int base, int count) { return Math.max(0, Math.min(count - 1, (int) Math.floor((v * 1e6 - base) / cell))); }

    /** Closest road the vehicle may use, within about 1.5 km. */
    Snap snap(double lat, double lon, double heading, int mode) {
        Snap best = new Snap();
        int cy = (int) Math.floor((lat * 1e6 - minLat) / cell), cx = (int) Math.floor((lon * 1e6 - minLon) / cell);
        for (int ring = 0; ring <= 3; ring++) {
            for (int y = cy - ring; y <= cy + ring; y++) {
                for (int x = cx - ring; x <= cx + ring; x++) {
                    if (Math.max(Math.abs(y - cy), Math.abs(x - cx)) != ring || y < 0 || x < 0 || y >= rows || x >= cols) continue;
                    int c = y * cols + x;
                    int[] at = {cellFirst.get(c)};
                    for (int seg = 0, end = cellFirst.get(c + 1); at[0] < end; ) snapTo(seg += varint(cellItems, at), lat, lon, heading, mode, best);
                }
            }
            if (best.seg >= 0 && (ring > 0 || best.distance < 60)) break;
        }
        return best.seg < 0 ? null : best;
    }

    /** Dirt tracks, private and service roads, and roads across the direction of travel must be clearly closer to win. */
    private void snapTo(int seg, double lat, double lon, double heading, int mode, Snap best) {
        int e = seg * 2, cls = roadClass(e);
        if (!allows(e, mode) && !allows(e + 1, mode) || cls == FERRY) return;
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
                boolean both = allows(e, mode) && allows(e + 1, mode);
                boolean fwd = allows(e, mode);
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
