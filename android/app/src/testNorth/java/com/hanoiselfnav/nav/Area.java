package com.hanoiselfnav.nav;

import java.io.File;

/** Real places for the tests of this edition. */
final class Area {
    static final File PACK = new File("src/north/assets/pack/hanoi.nav");
    static final double[] HOME = {21.0287, 105.8522};
    static final double[][] ENDS = {{21.0368, 105.7823}, {20.9716, 105.7770}, {21.2187, 105.8042}, {21.1390, 105.5050}, {20.8567, 105.7680}};
    static final double[] ACROSS = {7_000, 11_000};  // metres from HOME to the first of ENDS, at least and at most
    /** Sa Pa to Lai Châu over the Ô Quy Hồ pass. */
    static final double[][] PASS = {{22.336, 103.844}, {22.386, 103.46}};
    static final double[] PASS_LENGTH = {50_000, 100_000};

    private Area() {}
}
