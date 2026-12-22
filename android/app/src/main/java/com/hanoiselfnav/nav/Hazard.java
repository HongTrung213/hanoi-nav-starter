package com.hanoiselfnav.nav;

/** Something ahead worth a warning. Kind numbers match scripts/build_offline_pack.py. */
public final class Hazard {
    public static final int SIGNAL = 1, BUMP = 2, RAIL = 3, TOLL = 4, HEIGHT = 5, CAMERA = 6, SPEED_CAMERA = 7,
            SIGN_SPEED = 8, SIGN = 9;

    public final int kind, value;
    public final String note;
    public final double lat, lon;
    /** Metres from the start of the route. */
    public double at;

    public Hazard(int kind, int value, String note, double lat, double lon) {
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
        double base = kind == CAMERA || kind == SPEED_CAMERA ? 200 : kind == BUMP ? 60 : kind == TOLL ? 400 : 120;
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
            default: return note.startsWith("Cấm") ? "⛔" : "⚠️";
        }
    }

    public String speech(double metres) {
        String where = "Phía trước " + Navigator.spokenDistance(metres) + ", ";
        switch (kind) {
            case CAMERA: return where + (value >= 2 ? "có camera phạt nguội" : "có thể có camera phạt nguội");
            case SPEED_CAMERA: return where + "có camera bắn tốc độ" + (value > 0 ? ", tối đa " + value : "");
            case RAIL: return where + "giao cắt đường sắt, chú ý quan sát";
            case BUMP: return "Sắp có gờ giảm tốc";
            default: return where + title().toLowerCase(java.util.Locale.ROOT);
        }
    }
}
