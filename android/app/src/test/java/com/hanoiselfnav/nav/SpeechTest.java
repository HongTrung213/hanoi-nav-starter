package com.hanoiselfnav.nav;

import static org.junit.Assert.*;

import org.junit.Assume;
import org.junit.Test;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

public class SpeechTest {
    private static final File PACK = Area.PACK, TABLE = new File("src/main/assets/voice/syllables.txt");

    private static String say(String s) { return String.join(" ", Speech.words(s)); }

    @Test public void numbersAreSpokenTheHanoiWay() {
        assertEquals("sau hai trăm năm mươi mét , rẽ trái", say("Sau 250 mét, rẽ trái"));
        assertEquals("bốn phẩy hai ki lô mét", say("4,2 km"));
        assertEquals("một trăm linh năm", say("105"));
        assertEquals("hai mươi mốt", say("21"));
        assertEquals("mười lăm", say("15"));
        assertEquals("một nghìn không trăm linh ba", say("1003"));
        assertEquals("mười", say("10"));
    }

    @Test public void roadCodesAreSpelledOut() {
        assertEquals("quốc lộ ba mươi hai", say("QL.32"));
        assertEquals("đường tỉnh bốn trăm mười chín", say("ĐT.419"));
        assertEquals("ngõ bảy mươi chín trên mười hai phố chùa láng", say("Ngõ 79/12 Phố Chùa Láng"));
        assertEquals("rẽ phải vào phố tám tháng ba", say("Rẽ phải vào Phố 8/3"));
        assertEquals("đường mười chín tháng năm , đi thẳng", say("Đường 19/5, đi thẳng"));
        assertEquals("mười a", say("10A"));
        assertEquals("phía trước có ca mê ra", say("Phía trước có camera."));
    }

    /** Every word the app can say on a long ride must have a sound. */
    @Test public void aRideHasNoSilentWords() throws Exception {
        Assume.assumeTrue("data pack not present", PACK.exists());
        Set<String> known = new HashSet<>();
        for (String row : new String(Files.readAllBytes(TABLE.toPath()), StandardCharsets.UTF_8).split("\n")) known.add(row.split("\t")[0]);
        Router router = new Router(new RoadGraph(PACK));
        Set<String> silent = new TreeSet<>();
        for (double[] end : Area.ENDS) {
            Route r = router.route(Area.HOME[0], Area.HOME[1], Double.NaN, end[0], end[1], RoadGraph.MOTO);
            assertNotNull(r);
            Navigator nav = new Navigator(r);
            for (double d = 0; d <= r.length; d += 15) {
                double[] p = r.pointAt(d);
                for (String line : nav.update(p[0], p[1], 5, 36, (long) (d * 100)).say) {
                    List<String> words = Speech.words(line);
                    assertFalse(line, words.isEmpty());
                    for (String w : words) if (!w.equals(",") && !known.contains(w)) silent.add(w);
                }
            }
        }
        assertEquals("words without a sound", new TreeSet<String>(), silent);
    }
}
