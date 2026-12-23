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

    @Test public void mountainWarningsReadWell() {
        Hazard many = new Hazard(Hazard.CURVE, 6, "2.3", 0, 0, 90), steep = new Hazard(Hazard.STEEP, 9, "1.0", 0, 0, 90);
        assertEquals("6 khúc cua gấp trong 2,3 km", many.title());
        assertEquals("Đoạn 2,3 ki lô mét sắp tới có nhiều khúc cua gấp, đi chậm", many.speech(150));
        assertEquals("Dốc xuống 9%, dài 1 km", steep.title());
        assertEquals("Phía trước 250 mét, dốc xuống dài 1 ki lô mét, về số thấp", steep.speech(250));
    }

    /** Sa Pa to Lai Châu over the Ô Quy Hồ pass, both ways: long descents belong to the side that goes down. */
    @Test public void warnsOnAMountainPass() throws Exception {
        Assume.assumeTrue("data pack not present", PACK.exists());
        Router router = new Router(new RoadGraph(PACK));
        for (boolean there : new boolean[]{true, false}) {
            Route r = there ? router.route(22.336, 103.844, Double.NaN, 22.386, 103.46, RoadGraph.CAR) : router.route(22.386, 103.46, Double.NaN, 22.336, 103.844, RoadGraph.CAR);
            assertNotNull(r);
            assertTrue(r.length > 50_000 && r.length < 100_000);
            long bends = r.hazards.stream().filter(h -> h.kind == Hazard.CURVE).count(), steep = r.hazards.stream().filter(h -> h.kind == Hazard.STEEP).count();
            assertTrue(bends + " bends", bends > 8);
            assertTrue(steep + " descents", steep > 0);
        }
    }

    private static final long JAN_5_2027 = 1799114400000L;  // Tuesday 09:00 in Hanoi

    private static LowEmission zones() throws Exception {
        return new LowEmission(new java.io.InputStreamReader(new java.io.FileInputStream("src/main/assets/low_emission.txt"), java.nio.charset.StandardCharsets.UTF_8));
    }

    @Test public void zoneRulesFollowVehicleDayAndHour() throws Exception {
        LowEmission z = zones();
        assertNotNull(z.rule("3", "moto_app", JAN_5_2027));
        assertNull(z.rule("3", "moto", JAN_5_2027));
        assertNull(z.rule("3", "moto_ev", JAN_5_2027));
        assertNull(z.rule("ring1", "moto_app", JAN_5_2027));
        long friday = JAN_5_2027 + 3 * 86_400_000L;
        assertNull(z.rule("1", "moto", friday + 9 * 3_600_000L));   // 18:00
        assertNotNull(z.rule("1", "moto", friday + 10 * 3_600_000L));  // 19:00
    }

    @Test public void goesRoundAClosedZone() throws Exception {
        Assume.assumeTrue("data pack not present", PACK.exists());
        LowEmission z = zones();
        Router router = new Router(new RoadGraph(PACK));
        java.util.List<LowEmission.Closed> closed = z.closed("moto_app", JAN_5_2027, 21.019, 105.842);
        router.setClosed(closed);
        Route r = router.route(21.019, 105.842, Double.NaN, 21.044, 105.848, RoadGraph.MOTO);
        assertNotNull(r);
        for (double d = 0; d < r.length; d += 10) assertNull(LowEmission.at(closed, r.pointAt(d)[0], r.pointAt(d)[1]));
        Route in = router.route(21.01, 105.84, Double.NaN, 21.033, 105.848, RoadGraph.MOTO);
        assertTrue(in.hazards.stream().anyMatch(h -> h.kind == Hazard.ZONE));
    }
}
