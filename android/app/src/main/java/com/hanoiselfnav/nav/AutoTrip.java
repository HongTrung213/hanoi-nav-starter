package com.hanoiselfnav.nav;

/** Decides, for trips recorded in the background, when GPS may rest and which records are worth keeping. */
public final class AutoTrip {
    /** Nothing has moved yet: a phone picked up and put down again. */
    public static final long LOOK_MS = 3 * 60_000;
    /** After riding: longer than a red light or a level crossing. */
    public static final long STOP_MS = 5 * 60_000;
    private static final double MOVED_M = 50, SHORTEST_M = 200, NEAREST_M = 100, WALK_KMH = 12, WALK_AVERAGE_KMH = 7;

    private AutoTrip() { }

    /** @param stillMs how long ago the last movement was */
    public static boolean over(double metres, long stillMs) { return stillMs >= limit(metres); }

    public static long limit(double metres) { return metres < MOVED_M ? LOOK_MS : STOP_MS; }

    /** @param reach the farthest it got from its start. GPS that wanders inside a house adds up metres but stays near. */
    public static boolean worth(double metres, double reach) { return metres >= SHORTEST_M && reach >= NEAREST_M; }

    public static boolean onFoot(double metres, double movingSeconds, double topKmh) {
        return topKmh <= WALK_KMH && movingSeconds > 0 && metres / movingSeconds * 3.6 <= WALK_AVERAGE_KMH;
    }
}
