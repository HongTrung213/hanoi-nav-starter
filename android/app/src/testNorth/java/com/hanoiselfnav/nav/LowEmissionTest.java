package com.hanoiselfnav.nav;

import static org.junit.Assert.*;

import org.junit.Assume;
import org.junit.Test;

import java.io.File;

public class LowEmissionTest {
    private static final File PACK = Area.PACK;

    private static final long JAN_5_2027 = 1799114400000L;  // Tuesday 09:00 in Hanoi

    private static LowEmission zones() throws Exception {
        return new LowEmission(new java.io.InputStreamReader(new java.io.FileInputStream("src/north/assets/low_emission.txt"), java.nio.charset.StandardCharsets.UTF_8));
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
