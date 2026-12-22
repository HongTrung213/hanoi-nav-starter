package com.hanoiselfnav.nav;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Turns a written sentence into the Vietnamese words to say: numbers, road codes and units spelled out. */
public final class Speech {
    private static final String[] DIGIT = {"không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"};
    private static final Pattern PART = Pattern.compile("(\\d+)[,.](\\d{1,2})(?!\\d)|\\d+|[\\p{L}\\p{M}]+|[,;:.?!()]|/");
    private static final Pattern DATE = Pattern.compile("(?iu)(phố|đường|cầu) (0?[1-9]|[12]\\d|3[01])/(1[0-2]|[1-9]$|[1-9]\\D)");
    private static final Map<String, String> SHORT = new HashMap<>();
    static {
        String[] t = {"QL", "quốc lộ", "ĐT", "đường tỉnh", "TL", "tỉnh lộ", "ĐH", "đường huyện", "CT", "cao tốc", "ĐCT", "đường cao tốc",
                "VĐ", "vành đai", "Đ", "đường", "TP", "thành phố", "TT", "thị trấn", "KĐT", "khu đô thị", "KTT", "khu tập thể",
                "KCN", "khu công nghiệp", "TDP", "tổ dân phố", "TDTT", "thể dục thể thao", "THPT", "trung học phổ thông", "BV", "bệnh viện"};
        for (int i = 0; i < t.length; i += 2) SHORT.put(t[i], t[i + 1]);
    }

    private Speech() { }

    /** Words in lower case. A "," stands for a short pause. */
    public static List<String> words(String text) {
        List<String> out = new ArrayList<>();
        Matcher m = PART.matcher(Normalizer.normalize(text, Normalizer.Form.NFC));
        boolean number = false;
        while (m.find()) {
            String p = m.group();
            char c = p.charAt(0);
            if (m.group(1) != null) {
                add(out, number(Integer.parseInt(m.group(1))));
                out.add("phẩy");
                add(out, m.group(2).startsWith("0") || m.group(2).length() == 1 ? digits(m.group(2)) : number(Integer.parseInt(m.group(2))));
                number = true;
            } else if (Character.isDigit(c)) {
                // Long numbers and those with a leading zero are codes, not amounts.
                add(out, p.length() > 6 || (c == '0' && p.length() > 1) ? digits(p) : number(Integer.parseInt(p)));
                number = true;
            } else if (c == '/') {
                // "Phố 8/3" is a date, "Ngõ 79/12" is an address.
                if (number) out.add(DATE.matcher(text.substring(0, Math.min(text.length(), m.end() + 2))).find() ? "tháng" : "trên");
            } else if (!Character.isLetter(c)) {
                boolean code = c == '.' && !out.isEmpty() && m.end() < text.length() && !Character.isWhitespace(text.charAt(m.end()));  // "QL.32"
                if (!code && !out.isEmpty() && !out.get(out.size() - 1).equals(",")) out.add(",");
                number = false;
            } else {
                String full = SHORT.get(p);
                if (full != null) add(out, full);
                else if (number && p.equals("km")) add(out, "ki lô mét");
                else if (number && p.equals("m")) out.add("mét");
                else if (p.equalsIgnoreCase("camera")) add(out, "ca mê ra");
                else if (p.length() > 1 && p.length() < 5 && p.equals(p.toUpperCase(Locale.ROOT)) && !p.matches(".*[AEIOUYĂÂÊÔƠƯÀ-Ỹ].*"))
                    for (char x : p.toLowerCase(Locale.ROOT).toCharArray()) out.add(String.valueOf(x));  // letters only, like "BT"
                else out.add(p.toLowerCase(Locale.ROOT));
                number = false;
            }
        }
        while (!out.isEmpty() && out.get(out.size() - 1).equals(",")) out.remove(out.size() - 1);
        return out;
    }

    private static void add(List<String> out, String words) {
        for (String w : words.split(" ")) out.add(w);
    }

    private static String digits(String s) {
        StringBuilder b = new StringBuilder();
        for (char c : s.toCharArray()) b.append(b.length() == 0 ? "" : " ").append(DIGIT[c - '0']);
        return b.toString();
    }

    /** 0 to 999999, the way it is said in Hanoi. */
    static String number(int n) {
        if (n >= 1000) {
            int rest = n % 1000;
            return number(n / 1000) + " nghìn" + (rest == 0 ? "" : " " + (rest < 100 ? "không trăm " + tail(rest) : number(rest)));
        }
        if (n >= 100) return DIGIT[n / 100] + " trăm" + (n % 100 == 0 ? "" : " " + tail(n % 100));
        if (n < 10) return DIGIT[n];
        int unit = n % 10;
        if (n < 20) return "mười" + (unit == 0 ? "" : unit == 5 ? " lăm" : " " + DIGIT[unit]);
        return DIGIT[n / 10] + " mươi" + (unit == 0 ? "" : unit == 1 ? " mốt" : unit == 5 ? " lăm" : " " + DIGIT[unit]);
    }

    private static String tail(int n) { return n < 10 ? "linh " + DIGIT[n] : number(n); }
}
