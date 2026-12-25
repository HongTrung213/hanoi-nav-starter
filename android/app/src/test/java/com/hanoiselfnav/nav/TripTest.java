package com.hanoiselfnav.nav;

import static org.junit.Assert.*;

import org.junit.Test;

public class TripTest {
    private static final double NORTH_M = 1 / 110946.0;

    @Test public void aRideIsMeasured() {
        TripMeter m = new TripMeter();
        for (int i = 0; i <= 100; i++) m.add(21 + i * 10 * NORTH_M, 105.85, 5, 36, 1000 + i * 1000L);
        assertEquals(990, m.metres, 12);
        assertEquals(99, m.movingSeconds, 0.1);
        assertEquals(36, m.topKmh, 0.1);
    }

    @Test public void standingStillAddsNothing() {
        TripMeter m = new TripMeter();
        java.util.Random r = new java.util.Random(1);
        for (int i = 0; i < 1800; i++) m.add(21 + r.nextGaussian() * 6 * NORTH_M, 105.85 + r.nextGaussian() * 6 * NORTH_M, 12, r.nextDouble(), i * 1000L);
        assertEquals(0, m.metres, 0);
        assertEquals(0, m.movingSeconds, 0);
    }

    @Test public void jumpsAndRoughFixesAreLeftOut() {
        TripMeter m = new TripMeter();
        assertFalse(m.add(21.1, 105.85, 5, 0, -2000));  // an old position
        assertFalse(m.add(21, 105.85, 5, 30, -1000));
        assertTrue(m.add(21, 105.85, 5, 30, 0));
        assertFalse(m.add(21 + 900 * NORTH_M, 105.85, 5, 200, 1000));
        assertFalse(m.add(21 + 20 * NORTH_M, 105.85, 300, 30, 2000));
        assertTrue(m.add(21 + 25 * NORTH_M, 105.85, 5, 30, 3000));
        assertEquals(25, m.metres, 0.5);
        assertEquals(30, m.topKmh, 0);
    }

    @Test public void aJumpAfterALongStopIsStillAJump() {
        TripMeter m = new TripMeter();
        for (int i = 0; i < 600; i++) m.add(21, 105.85, 5, 0, i * 1000L);
        assertFalse(m.add(21 + 900 * NORTH_M, 105.85, 5, 0, 600_000));
        assertEquals(0, m.metres, 0);
    }

    @Test public void aTunnelCountsAsMoving() {
        TripMeter m = new TripMeter();
        m.add(21, 105.85, 5, 50, -1000);
        m.add(21, 105.85, 5, 50, 0);
        m.add(21 + 900 * NORTH_M, 105.85, 5, 50, 65_000);
        assertEquals(900, m.metres, 5);
        assertEquals(65, m.movingSeconds, 0);
    }

    @Test public void aRedLightDoesNotEndATrip() {
        assertFalse(AutoTrip.over(3000, 4 * 60_000));
        assertTrue(AutoTrip.over(3000, 5 * 60_000));
        assertFalse(AutoTrip.over(0, 2 * 60_000));
        assertTrue(AutoTrip.over(0, 3 * 60_000));
    }

    @Test public void onlyRealTripsAreKept() {
        assertTrue(AutoTrip.worth(350, 330));
        assertFalse(AutoTrip.worth(150, 140));
        assertFalse(AutoTrip.worth(600, 70));  // wandering inside a house
        assertTrue(AutoTrip.onFoot(900, 700, 7));
        assertFalse(AutoTrip.onFoot(900, 200, 30));
        assertFalse(AutoTrip.onFoot(900, 300, 11));  // slow traffic
    }

    @Test public void speedWithoutASpeedReading() {
        assertEquals(36, TripMeter.speed(21, 105.85, 5, 0, 21 + 10 * NORTH_M, 105.85, 5, 1000), 0.5);
        assertEquals(0, TripMeter.speed(21, 105.85, 60, 0, 21 + 10 * NORTH_M, 105.85, 5, 1000), 0);
    }

    @Test public void tooFastIsSaidOnceThenRepeated() {
        SpeedGuard g = new SpeedGuard();
        int words = 0;
        for (int s = 0; s < 60; s++) {
            g.update(50, true, 60, s * 1000L);
            assertTrue(g.over);
            assertFalse(g.beep);
            if (g.say != null) words++;
            if (s == 0) assertNull(g.say);
            if (s == 1) assertEquals("Quá tốc độ, tối đa 50", g.say);
        }
        assertEquals(3, words);
        g.update(50, true, 52, 61_000);
        assertFalse(g.over);
    }

    @Test public void withoutAKnownSignItOnlyBeeps() {
        SpeedGuard g = new SpeedGuard();
        g.update(60, false, 80, 0);
        g.update(60, false, 80, 1000);
        assertTrue(g.beep);
        assertNull(g.say);
        g.update(0, false, 80, 60_000);
        assertFalse(g.over);
    }
}
