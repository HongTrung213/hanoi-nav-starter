package com.hanoiselfnav.nav;

import static org.junit.Assert.*;

import org.junit.Assume;
import org.junit.Test;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

public class NavCoreTest {
    private static final File PACK = new File("src/main/assets/pack/hanoi.nav");

    @Test public void lanesFollowTheMappedArrows() {
        LaneAdvisor.Lanes l = LaneAdvisor.recommend("left|through|through;right#111#111", 3, "right", false);
        assertArrayEquals(new boolean[]{false, false, true}, l.use);
        assertEquals("đi làn ngoài cùng bên phải", l.text());
        assertTrue(l.mapped);
    }

    @Test public void lanesWithoutArrowsAreMarkedAsAGuess() {
        LaneAdvisor.Lanes l = LaneAdvisor.recommend("#111#111", 3, "left", true);
        assertFalse(l.mapped);
        assertEquals("nên chuyển dần sang bên trái", l.text());
    }

    /** A ride across the city, simulated from the real data. */
    @Test public void ridesFromHoanKiemToXuanThuy() throws Exception {
        Assume.assumeTrue("data pack not present", PACK.exists());
        Route r = new Router(new RoadGraph(PACK)).route(21.0287, 105.8522, Double.NaN, 21.0368, 105.7823, RoadGraph.MOTO);
        assertNotNull(r);
        assertTrue(r.length > 7000 && r.length < 11000);
        Navigator nav = new Navigator(r);
        List<String> said = new ArrayList<>();
        boolean arrived = false;
        for (double d = 0; d <= r.length; d += 10) {
            double[] p = r.pointAt(d);
            Navigator.State s = nav.update(p[0], p[1], 5, 36, (long) (d * 100));
            assertFalse(s.needsReroute);
            said.addAll(s.say);
            arrived |= s.arrived;
        }
        assertTrue(arrived);
        assertTrue(said.stream().anyMatch(x -> x.contains("camera")));
        assertTrue(said.stream().anyMatch(x -> x.contains("làn") || x.contains("bên phải")));
        for (int i = 0; i < 3; i++) {
            assertEquals("one or two bad fixes are ignored", i == 2,
                    nav.update(r.lat[0] + 0.02, r.lon[0], 5, 36, 10_000_000 + i * 1000).needsReroute);
        }
    }
}
