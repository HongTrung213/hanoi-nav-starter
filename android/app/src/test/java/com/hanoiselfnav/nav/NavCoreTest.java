package com.hanoiselfnav.nav;

import static org.junit.Assert.*;

import org.junit.Assume;
import org.junit.Test;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

public class NavCoreTest {
    private static final File PACK = Area.PACK;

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
    @Test public void ridesAcrossTheCity() throws Exception {
        Assume.assumeTrue("data pack not present", PACK.exists());
        Route r = new Router(new RoadGraph(PACK)).route(Area.HOME[0], Area.HOME[1], Double.NaN, Area.ENDS[0][0], Area.ENDS[0][1], RoadGraph.MOTO);
        assertNotNull(r);
        assertTrue(r.length > Area.ACROSS[0] && r.length < Area.ACROSS[1]);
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

    @Test public void mountainWarningsReadWell() {
        Hazard many = new Hazard(Hazard.CURVE, 6, "2.3", 0, 0, 90), steep = new Hazard(Hazard.STEEP, 9, "1.0", 0, 0, 90);
        assertEquals("6 khúc cua gấp trong 2,3 km", many.title());
        assertEquals("Đoạn 2,3 ki lô mét sắp tới có nhiều khúc cua gấp, đi chậm", many.speech(150));
        assertEquals("Dốc xuống 9%, dài 1 km", steep.title());
        assertEquals("Phía trước 250 mét, dốc xuống dài 1 ki lô mét, về số thấp", steep.speech(250));
    }

    /** Over a mountain pass, both ways: long descents belong to the side that goes down. */
    @Test public void warnsOnAMountainPass() throws Exception {
        Assume.assumeTrue("data pack not present", PACK.exists());
        Router router = new Router(new RoadGraph(PACK));
        for (boolean there : new boolean[]{true, false}) {
            double[] a = Area.PASS[there ? 0 : 1], b = Area.PASS[there ? 1 : 0];
            Route r = router.route(a[0], a[1], Double.NaN, b[0], b[1], RoadGraph.CAR);
            assertNotNull(r);
            assertTrue(r.length > Area.PASS_LENGTH[0] && r.length < Area.PASS_LENGTH[1]);
            long bends = r.hazards.stream().filter(h -> h.kind == Hazard.CURVE).count(), steep = r.hazards.stream().filter(h -> h.kind == Hazard.STEEP).count();
            assertTrue(bends + " bends", bends > 8);
            assertTrue(steep + " descents", steep > 0);
        }
    }
}
