package com.hanoiselfnav.nav;

import java.util.ArrayList;
import java.util.List;

/** Picks lanes for a turn. Same rules as recommend() in app/roads.py; both run seed/lane_cases.json. */
public final class LaneAdvisor {
    public static final class Lanes {
        /** Arrows per lane from the left, as in OSM turn:lanes. Empty when no arrows are mapped. */
        public final String[] turns;
        public final boolean[] use;
        /** True when the arrows are mapped, false when this is a rule of thumb (keep right to turn right). */
        public final boolean mapped;
        public final String kind;

        Lanes(String[] turns, boolean[] use, boolean mapped, String kind) {
            this.turns = turns;
            this.use = use;
            this.mapped = mapped;
            this.kind = kind;
        }

        public boolean useful() {
            for (boolean u : use) if (!u) return true;
            return false;
        }

        /** Spoken and written advice, for example "đi làn ngoài cùng bên phải". */
        public String text() {
            List<Integer> on = new ArrayList<>();
            for (int i = 0; i < use.length; i++) if (use[i]) on.add(i + 1);
            int n = use.length;
            if (!mapped && kind.equals("right")) return "nên đi sát bên phải";
            if (!mapped && !kind.equals("through")) return "nên chuyển dần sang bên trái";
            String verb = mapped ? "đi " : "nên đi ";
            if (on.size() == 1 && on.get(0) == n) return verb + "làn ngoài cùng bên phải";
            if (on.size() == 1 && on.get(0) == 1) return verb + "làn ngoài cùng bên trái";
            if (on.size() == 1) return verb + "làn thứ " + on.get(0) + " từ trái sang";
            boolean contiguous = on.get(on.size() - 1) - on.get(0) == on.size() - 1;
            if (contiguous && on.get(on.size() - 1) == n) return verb + on.size() + " làn bên phải";
            if (contiguous && on.get(0) == 1) return verb + on.size() + " làn bên trái";
            StringBuilder s = new StringBuilder(verb).append("làn ");
            for (int i = 0; i < on.size(); i++) s.append(i == 0 ? "" : i == on.size() - 1 ? " hoặc " : ", ").append(on.get(i));
            return s.append(" từ trái sang").toString();
        }
    }

    private LaneAdvisor() {}

    /** packed: "arrows|per|lane#car mask#motorcycle mask". */
    static Lanes recommend(String packed, int count, String kind, boolean moto) {
        if (packed.isEmpty() || count == 0) return null;
        String[] part = packed.split("#", -1);
        String[] turns = part[0].isEmpty() ? new String[0] : part[0].split("\\|", -1);
        String mask = moto ? part[2] : part[1];
        if (turns.length == count) {
            boolean[] pick = match(turns, mask, kind);
            if (!any(pick) && kind.equals("uturn")) pick = match(turns, mask, "left");
            if (any(pick)) return new Lanes(turns, pick, true, kind);
        }
        List<Integer> ok = new ArrayList<>();
        for (int i = 0; i < count; i++) if (mask.charAt(i) == '1') ok.add(i);
        boolean[] use = new boolean[count];
        if (kind.equals("right")) use[ok.get(ok.size() - 1)] = true;
        else if (!kind.equals("through")) use[ok.get(0)] = true;
        else for (int i = moto && ok.size() >= 3 ? ok.size() / 2 : 0; i < ok.size(); i++) use[ok.get(i)] = true;
        return new Lanes(turns, use, false, kind);
    }

    private static boolean[] match(String[] turns, String mask, String kind) {
        boolean[] out = new boolean[turns.length];
        for (int i = 0; i < turns.length; i++) {
            if (mask.charAt(i) != '1') continue;
            for (String t : turns[i].split(";")) {
                if (kind.equals("uturn") ? t.equals("reverse")
                        : t.equals(kind) || (!kind.equals("through") && (t.equals("slight_" + kind) || t.equals("sharp_" + kind)))) out[i] = true;
            }
        }
        return out;
    }

    private static boolean any(boolean[] a) {
        for (boolean b : a) if (b) return true;
        return false;
    }
}
