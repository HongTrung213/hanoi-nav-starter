package com.hanoiselfnav.nav;

/** Decides when riding too fast is worth a warning. Used with and without a route. */
final class SpeedGuard {
    /** A phone's GPS speed is good to about this much. */
    private static final int SLACK = 3;

    /** Above the limit now, mapped or legal: turns the numbers red. */
    boolean over;
    /** Words to speak, or null. Only a mapped limit is certain enough for words. */
    String say;
    /** A short tone: above the usual legal limit on a road whose sign is not in the map. */
    boolean beep;

    private int count;
    private long last = Long.MIN_VALUE / 2;

    void update(int limit, boolean posted, double kmh, long now) {
        say = null;
        beep = false;
        over = limit > 0 && kmh > limit + SLACK;
        // Two fixes in a row, because one alone is often wrong.
        count = over ? count + 1 : 0;
        if (count < 2 || now - last <= (posted ? 20_000 : 30_000)) return;
        last = now;
        if (posted) say = "Quá tốc độ, tối đa " + limit;
        else beep = true;
    }
}
