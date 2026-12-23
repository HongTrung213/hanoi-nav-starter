package com.hanoiselfnav.nav;

/** Something ahead worth a warning. Kind numbers match scripts/build_offline_pack.py. */
public final class Hazard {
    public static final int SIGNAL = 1, BUMP = 2, RAIL = 3, TOLL = 4, HEIGHT = 5, CAMERA = 6, SPEED_CAMERA = 7,
            SIGN_SPEED = 8, SIGN = 9, CURVE = 10, STEEP = 11, ZONE = 12;

    public final int kind, value;
    public final String note;
    public final double lat, lon;
    /** Only for traffic that comes in this direction (degrees), or -1 for everyone. */
    public final int bearing;
    /** Metres from the start of the route. */
    public double at;

    public Hazard(int kind, int value, String note, double lat, double lon) { this(kind, value, note, lat, lon, -1); }

    public Hazard(int kind, int value, String note, double lat, double lon, int bearing) {
        this.bearing = bearing;
        this.kind = kind;
        this.value = value;
        this.note = note;
        this.lat = lat;
        this.lon = lon;
    }

    /** How close to the route line the mapped point must be. Junction cameras stand off the road. */
    double reach() { return kind == CAMERA ? 40 : kind == SPEED_CAMERA ? 25 : kind == TOLL ? 15 : kind == BUMP || kind == HEIGHT ? 6 : 11; }

    /** Warn this many metres ahead at the given speed. */
    public double lead(double kmh) {
        double base = kind == CAMERA || kind == SPEED_CAMERA ? 200 : kind == BUMP ? 60 : kind == TOLL ? 400 : kind == ZONE ? 300 : kind == STEEP ? 250 : kind == CURVE ? 150 : 120;
        return Math.max(base, kmh / 3.6 * (kind == BUMP ? 6 : 10));
    }

    public boolean spoken() { return kind != SIGNAL && kind != SIGN_SPEED && !(kind == CAMERA && value == 0); }

    public String title() {
        switch (kind) {
            case SIGNAL: return "Đèn giao thông";
            case BUMP: return "Gờ giảm tốc";
            case RAIL: return "Giao đường sắt";
            case TOLL: return "Trạm thu phí";
            case HEIGHT: return "Giới hạn chiều cao " + value / 10 + (value % 10 == 0 ? "" : "," + value % 10) + " m";
            case CAMERA: return value >= 2 ? "Camera phạt nguội" : "Có thể có camera";
            case SPEED_CAMERA: return "Camera bắn tốc độ";
            case SIGN_SPEED: return "Tốc độ tối đa " + value;
            case CURVE: return value > 1 ? value + " khúc cua gấp trong " + km() : "Khúc cua gấp";
            case STEEP: return "Dốc xuống " + value + "%, dài " + km();
            case ZONE: return note.substring(0, 1).toUpperCase(java.util.Locale.ROOT) + note.substring(1);
            default: return note;
        }
    }

    /** Symbol for the map and the warning strip. */
    public String icon() {
        switch (kind) {
            case SIGNAL: return "🚦";
            case BUMP: return "⚠️";
            case RAIL: return "🚆";
            case TOLL: return "🎫";
            case HEIGHT: return "🚧";
            case CAMERA: return "📷";
            case SPEED_CAMERA: return "📸";
            case SIGN_SPEED: return "⏱️";
            case CURVE: return "↩️";
            case STEEP: return "⛰️";
            case ZONE: return "🚫";
            default: return note.startsWith("Cấm") ? "⛔" : "⚠️";
        }
    }

    /** Mountain warnings keep their length in the note, in kilometres. */
    private String km() { return note.replace(".0", "").replace('.', ',') + " km"; }
    private String spokenKm() { return Navigator.spokenDistance(Double.parseDouble(note) * 1000); }

    public String speech(double metres) {
        String where = "Phía trước " + Navigator.spokenDistance(metres) + ", ";
        switch (kind) {
            case CAMERA: return where + (value >= 2 ? "có camera phạt nguội" : "có thể có camera phạt nguội");
            case SPEED_CAMERA: return where + "có camera bắn tốc độ" + (value > 0 ? ", tối đa " + value : "");
            case RAIL: return where + "giao cắt đường sắt, chú ý quan sát";
            case BUMP: return "Sắp có gờ giảm tốc";
            case CURVE: return value > 1 ? "Đoạn " + spokenKm() + " sắp tới có nhiều khúc cua gấp, đi chậm" : where + "khúc cua gấp";
            case STEEP: return where + "dốc xuống dài " + spokenKm() + ", về số thấp";
            case ZONE: return where + note;
            default: return where + title().toLowerCase(java.util.Locale.ROOT);
        }
    }
}
