package com.hanoiselfnav.app;

import android.app.Activity;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.google.android.material.switchmaterial.SwitchMaterial;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Collections;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** The "Lịch sử" panel: one month of trips, day by day. */
final class HistoryPanel {
    interface Picked { void show(List<History.Trip> trips); }
    /** The background record, which needs the activity to ask for permissions. */
    interface Auto {
        void turn(boolean on);
        void allowAlways();
        void settings();
    }

    private static final Locale VI = new Locale("vi", "VN");

    private final Activity activity;
    private final History history;
    private final Picked picked;
    private final Auto auto;
    /** The first moment of the month on show. */
    private final Calendar month = Calendar.getInstance();
    private final Ui ui;
    private Ui.Sheet sheet;

    HistoryPanel(Activity activity, History history, Picked picked, Auto auto) {
        this.activity = activity;
        ui = new Ui(activity);
        this.history = history;
        this.picked = picked;
        this.auto = auto;
        thisMonth();
    }

    private void thisMonth() {
        month.setTimeInMillis(System.currentTimeMillis());
        month.set(Calendar.DAY_OF_MONTH, 1);
        for (int f : new int[]{Calendar.HOUR_OF_DAY, Calendar.MINUTE, Calendar.SECOND, Calendar.MILLISECOND}) month.set(f, 0);
    }

    /** @param stay keep the month that was open before */
    void open(boolean stay) {
        if (!stay) thisMonth();
        sheet = new Ui.Sheet(activity, "Lịch sử di chuyển");
        fill();
        sheet.show();
    }

    private void fill() {
        LinearLayout box = sheet.box;
        box.removeAllViews();
        long now = System.currentTimeMillis();
        Calendar next = (Calendar) month.clone();
        next.add(Calendar.MONTH, 1);
        List<History.Trip> trips = history.between(month.getTimeInMillis(), next.getTimeInMillis());
        trips.removeIf(t -> t.metres < History.SHORTEST_M);  // one that has only just begun

        LinearLayout head = ui.row();
        head.setBackgroundResource(R.drawable.field);
        head.addView(arrow(R.drawable.ic_back, "Tháng trước", -1, history.first() < month.getTimeInMillis()));
        TextView name = ui.text("Tháng " + (month.get(Calendar.MONTH) + 1) + "/" + month.get(Calendar.YEAR), 16, R.color.ink, true);
        name.setGravity(Gravity.CENTER);
        head.addView(ui.wide(name));
        head.addView(arrow(R.drawable.ic_next, "Tháng sau", 1, next.getTimeInMillis() <= now));
        box.addView(ui.below(head, 4));

        if (trips.isEmpty()) {
            box.addView(ui.below(ui.text("Tháng này chưa có chuyến nào.", 16, R.color.ink, false), 16));
        } else {
            double metres = 0, moving = 0;
            for (History.Trip t : trips) {
                metres += t.metres;
                moving += t.moving;
            }
            LinearLayout sums = ui.row();
            sum(sums, String.valueOf(trips.size()), "chuyến", 0.7f);
            sum(sums, MainActivity.distance(metres), "đã đi", 1);
            sum(sums, MainActivity.duration(moving), "chạy xe", 1.4f);
            box.addView(ui.below(sums, 16));
        }
        addAuto(box);

        Map<String, List<History.Trip>> days = new LinkedHashMap<>();
        for (History.Trip t : trips) days.computeIfAbsent(day(t.began), k -> new ArrayList<>()).add(t);
        for (Map.Entry<String, List<History.Trip>> d : days.entrySet()) {
            List<History.Trip> list = d.getValue();
            LinearLayout row = ui.row();
            LinearLayout about = ui.column();
            about.addView(ui.text(d.getKey(), 16, R.color.ink, true));
            about.addView(ui.text(total(list), 14, R.color.muted, false));
            row.addView(ui.wide(about));
            if (list.size() > 1) {
                TextView map = ui.text("Xem cả ngày", 15, R.color.accent, true);
                map.setGravity(Gravity.CENTER);
                map.setMinHeight(ui.dp(48));
                map.setPadding(ui.dp(12), 0, 0, 0);
                row.addView(ui.tap(map, v -> pick(list)));
            }
            box.addView(ui.below(row, 18));
            for (History.Trip t : list) box.addView(ui.below(card(t), 8));
        }
        box.addView(ui.below(ui.text("Bấm Bắt đầu hoặc Lái xe thì app luôn ghi. Dữ liệu chỉ nằm trên máy này; gỡ app là mất.", 13, R.color.muted, false), 18));
    }

    private void sum(LinearLayout row, String number, String what, float share) {
        LinearLayout c = ui.column();
        TextView n = ui.number(number, 21);
        n.setMaxLines(1);
        c.addView(n);
        c.addView(ui.text(what, 14, R.color.muted, false));
        row.addView(c, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, share));
    }

    private View card(History.Trip t) {
        LinearLayout row = ui.row();
        row.setBackgroundResource(R.drawable.trip_card);
        row.setPadding(ui.dp(12), ui.dp(12), ui.dp(12), ui.dp(12));
        ImageView icon = ui.icon(MainActivity.icon(t.mode), R.color.accent, 40);
        icon.setBackgroundResource(R.drawable.disc);
        icon.setPadding(ui.dp(9), ui.dp(9), ui.dp(9), ui.dp(9));
        ((LinearLayout.LayoutParams) icon.getLayoutParams()).setMarginEnd(ui.dp(12));
        row.addView(icon);
        LinearLayout words = ui.column();
        words.addView(ui.text(clock(t.began) + (history.isLive(t.id) ? ", đang ghi" : " đến " + clock(t.ended)) + ", " + MainActivity.lower(MainActivity.modeName(t.mode)), 16, R.color.ink, true));
        words.addView(ui.text(ends(t), 15, R.color.ink, false));
        TextView n = ui.text(numbers(t), 14, R.color.muted, false);
        n.setLineSpacing(ui.dp(2), 1);
        words.addView(n);
        row.addView(ui.wide(words));
        row.addView(ui.icon(R.drawable.ic_next, R.color.muted, 20));
        return ui.tap(row, v -> pick(Collections.singletonList(t)));
    }

    private void addAuto(LinearLayout box) {
        boolean on = TrackService.isOn(activity) && TrackService.precise(activity);
        SwitchMaterial s = new SwitchMaterial(activity);
        s.setText("Tự ghi đường đi khi chạy ngầm");
        s.setTextSize(16);
        s.setTextColor(activity.getColor(R.color.ink));
        s.setMinHeight(ui.dp(48));
        s.setChecked(on);
        s.setOnCheckedChangeListener((b, now) -> {
            if (now) sheet.dismiss();  // questions about permissions come next
            auto.turn(now);
            if (!now) fill();
        });
        box.addView(ui.below(s, 10));
        if (!on) {
            box.addView(ui.text("Bật để app ghi cả khi bạn không mở app.", 14, R.color.muted, false));
            return;
        }
        boolean always = TrackService.always(activity);
        box.addView(ui.text(always ? "GPS chỉ chạy khi máy di chuyển. Đứng yên 5 phút là hết một chuyến." : "Sẽ dừng khi máy khởi động lại, vì vị trí chưa được đặt là Luôn cho phép.", 14, R.color.muted, false));
        TextView more = ui.text(always ? "Bị ngắt giữa chừng? Mở cài đặt pin và tự khởi chạy" : "Đặt Luôn cho phép", 15, R.color.accent, true);
        more.setGravity(Gravity.CENTER_VERTICAL);
        more.setMinHeight(ui.dp(48));
        box.addView(ui.tap(more, v -> {
            sheet.dismiss();
            if (always) auto.settings(); else auto.allowAlways();
        }));
    }

    private void pick(List<History.Trip> trips) {
        sheet.dismiss();
        picked.show(trips);
    }

    private View arrow(int icon, String what, int step, boolean on) {
        ImageView v = ui.icon(icon, on ? R.color.accent : R.color.muted, 48);
        v.setPadding(ui.dp(12), ui.dp(12), ui.dp(12), ui.dp(12));
        v.setContentDescription(what);
        v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
        v.setAlpha(on ? 1 : 0.35f);
        ui.tap(v, x -> {
            month.add(Calendar.MONTH, step);
            fill();
        });
        v.setEnabled(on);
        return v;
    }

    static String day(long ms) {
        String s = new SimpleDateFormat("EEEE d/M/yyyy", VI).format(new Date(ms));
        return s.substring(0, 1).toUpperCase(VI) + s.substring(1);
    }

    static String clock(long ms) { return new SimpleDateFormat("HH:mm", Locale.ROOT).format(new Date(ms)); }

    static String ends(History.Trip t) {
        boolean from = !t.start.isEmpty() && !t.start.equals("?"), to = !t.finish.isEmpty() && !t.finish.equals("?");
        if (from && to) return t.start.equals(t.finish) ? "Quanh " + t.start : "Từ " + t.start + " đến " + t.finish;
        return from ? "Từ " + t.start : to ? "Đến " + t.finish : "Đường chưa có tên";
    }

    static String numbers(History.Trip t) {
        return MainActivity.distance(t.metres) + ", chạy " + MainActivity.duration(t.moving) + "\nTrung bình " + Math.round(t.average()) + ", cao nhất " + Math.round(t.top) + " km/h";
    }

    static String total(List<History.Trip> trips) {
        double metres = 0, moving = 0;
        for (History.Trip t : trips) {
            metres += t.metres;
            moving += t.moving;
        }
        return trips.size() + " chuyến, " + MainActivity.distance(metres) + ", chạy " + MainActivity.duration(moving);
    }

}
