package com.hanoiselfnav.nav;

import java.io.File;

/** Real places for the tests of this edition. */
final class Area {
    static final File PACK = new File("src/south/assets/pack/hanoi.nav");
    static final double[] HOME = {10.7769, 106.7009};
    static final double[][] ENDS = {{10.8411, 106.8098}, {10.7290, 106.7210}, {10.9574, 106.8427}, {10.3600, 106.3600}, {10.3460, 107.0843}};
    static final double[] ACROSS = {14_000, 21_000};  // metres from HOME to the first of ENDS, at least and at most
    /** Đà Lạt to Nha Trang over the Khánh Lê pass. */
    static final double[][] PASS = {{11.940, 108.438}, {12.245, 109.192}};
    static final double[] PASS_LENGTH = {110_000, 160_000};

    private Area() {}
}
