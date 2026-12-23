package com.hanoiselfnav.nav;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** The route search in Rust (rust/navcore). Without the library, Router searches in Java: same trips, only slower. */
final class NavCore {
    private static final int SHUT = 72, ROOM = 1 << 20;
    private static final boolean LOADED = load();

    private final RoadGraph graph;  // keeps the mapped file alive
    private final long handle;
    private final ByteBuffer io = ByteBuffer.allocateDirect(ROOM).order(ByteOrder.LITTLE_ENDIAN);

    private NavCore(RoadGraph graph, long handle) {
        this.graph = graph;
        this.handle = handle;
    }

    private static boolean load() {
        try {
            System.loadLibrary("navcore");
            return true;
        } catch (UnsatisfiedLinkError | SecurityException e) {
            return false;
        }
    }

    /** Null when the library is missing or does not know this file. */
    static NavCore open(RoadGraph graph) {
        long h = LOADED ? open(graph.all) : 0;
        return h == 0 ? null : new NavCore(graph, h);
    }

    /** Edges of the trip, an empty list without one, or null when the search has to be done in Java. shut: sorted segments. */
    int[] search(int mode, double heading, boolean throughRoads, RoadGraph.Snap a, RoadGraph.Snap b, int[] shut) {
        if (SHUT + 4 + shut.length * 4 > ROOM) return null;
        io.putInt(0, mode).putInt(4, throughRoads ? 1 : 0).putDouble(8, heading).putInt(16, a.seg).putInt(20, b.seg);
        io.putDouble(24, a.t).putDouble(32, a.lat).putDouble(40, a.lon).putDouble(48, b.t).putDouble(56, b.lat).putDouble(64, b.lon);
        io.putInt(SHUT, shut.length);
        for (int i = 0; i < shut.length; i++) io.putInt(SHUT + 4 + i * 4, shut[i]);
        int n = search(handle, io);
        if (n < 0) return null;
        int[] edges = new int[n];
        for (int i = 0; i < n; i++) edges[i] = io.getInt(i * 4);
        return edges;
    }

    private static native long open(ByteBuffer nav);
    private static native int search(long handle, ByteBuffer io);
}
