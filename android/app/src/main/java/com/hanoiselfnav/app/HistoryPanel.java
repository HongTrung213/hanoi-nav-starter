package com.hanoiselfnav.app;

import android.app.Activity;
import android.graphics.Typeface;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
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
    private BottomSheetDialog sheet;
    private LinearLayout box;

    HistoryPanel(Activity activity, History history, Picked picked, Auto auto) {
        this.activity = activity;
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
        sheet = new BottomSheetDialog(activity);
        box = new LinearLayout(activity);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(18), dp(18), dp(18), dp(24));
        ScrollView scroll = new ScrollView(activity);
        scroll.addView(box);
        sheet.setContentView(scroll);
        sheet.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        ((View) scroll.getParent()).setBackgroundResource(R.drawable.sheet);
        fill();
        sheet.show();
    }

    private void fill() {
        box.removeAllViews();
        long now = System.currentTimeMillis();
        Calendar next = (Calendar) month.clone();
        next.add(Calendar.MONTH, 1);
        List<History.Trip> trips = history.between(month.getTimeInMillis(), next.getTimeInMillis());
        trips.removeIf(t -> t.metres < History.SHORTEST_M);  // one that has only just begun

        LinearLayout head = new LinearLayout(activity);
        head.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = text("Lịch sử di chuyển", 20, R.color.ink, true);
        head.addView(title, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        head.addView(arrow("‹", "Tháng trước", -1, history.first() < month.getTimeInMillis()));
        head.addView(text((month.get(Calendar.MONTH) + 1) + "/" + month.get(Calendar.YEAR), 16, R.color.ink, true));
        head.addView(arrow("›", "Tháng sau", 1, next.getTimeInMillis() <= now));
        box.addView(head);
        addAuto();

        if (trips.isEmpty()) {
            box.addView(space(text("Tháng này chưa có chuyến nào.", 16, R.color.ink, false), 14));
        } else {
            box.addView(space(text("Cả tháng: " + total(trips), 15, R.color.muted, false), 4));
        }
        Map<String, List<History.Trip>> days = new LinkedHashMap<>();
        for (History.Trip t : trips) days.computeIfAbsent(day(t.began), k -> new ArrayList<>()).add(t);
        for (Map.Entry<String, List<History.Trip>> d : days.entrySet()) {
            List<History.Trip> list = d.getValue();
            LinearLayout row = new LinearLayout(activity);
            row.setGravity(Gravity.CENTER_VERTICAL);
            TextView name = text(d.getKey() + "\n" + total(list), 15, R.color.ink, true);
            row.addView(name, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
            TextView map = text("Xem cả ngày", 15, R.color.nav_blue, true);
            map.setPadding(dp(12), dp(12), 0, dp(12));
            map.setOnClickListener(v -> pick(list));
            if (list.size() > 1) row.addView(map);
            box.addView(space(row, 18));
            for (History.Trip t : list) {
                TextView one = text(clock(t.began) + " – " + (history.isLive(t.id) ? "đang ghi" : clock(t.ended)) + "  ·  " + MainActivity.modeName(t.mode) + "\n" + ends(t) + "\n" + numbers(t), 15, R.color.ink, false);
                one.setBackgroundResource(R.drawable.trip_card);
                one.setPadding(dp(14), dp(10), dp(14), dp(10));
                one.setLineSpacing(dp(3), 1);
                one.setOnClickListener(v -> pick(Collections.singletonList(t)));
                box.addView(space(one, 8));
            }
        }
        box.addView(space(text("Bấm Bắt đầu hoặc Lái xe thì app luôn ghi. Dữ liệu chỉ nằm trên máy này; gỡ app là mất.", 13, R.color.muted, false), 18));
    }

    private void addAuto() {
        boolean on = TrackService.isOn(activity) && TrackService.precise(activity);
        SwitchMaterial s = new SwitchMaterial(activity);
        s.setText("Tự ghi đường đi khi chạy ngầm");
        s.setTextSize(16);
        s.setTextColor(activity.getColor(R.color.ink));
        s.setMinHeight(dp(48));
        s.setChecked(on);
        s.setOnCheckedChangeListener((b, now) -> {
            if (now) sheet.dismiss();  // questions about permissions come next
            auto.turn(now);
            if (!now) fill();
        });
        box.addView(space(s, 8));
        if (!on) {
            box.addView(text("Bật để app ghi cả khi bạn không mở app.", 13, R.color.muted, false));
            return;
        }
        boolean always = TrackService.always(activity);
        box.addView(text(always ? "GPS chỉ chạy khi máy di chuyển. Đứng yên 5 phút là hết một chuyến." : "Sẽ dừng khi máy khởi động lại, vì vị trí chưa được đặt là Luôn cho phép.", 13, R.color.muted, false));
        TextView more = text(always ? "Bị ngắt giữa chừng? Mở cài đặt pin và tự khởi chạy" : "Đặt Luôn cho phép", 15, R.color.nav_blue, true);
        more.setPadding(0, dp(12), 0, dp(4));
        more.setOnClickListener(v -> {
            sheet.dismiss();
            if (always) auto.settings(); else auto.allowAlways();
        });
        box.addView(more);
    }

    private void pick(List<History.Trip> trips) {
        sheet.dismiss();
        picked.show(trips);
    }

    private TextView arrow(String s, String what, int step, boolean on) {
        TextView t = text(s, 28, on ? R.color.nav_blue : R.color.muted, true);
        t.setGravity(Gravity.CENTER);
        t.setContentDescription(what);
        t.setAlpha(on ? 1 : 0.35f);
        t.setMinWidth(dp(48));
        t.setMinHeight(dp(48));
        t.setEnabled(on);
        t.setOnClickListener(v -> {
            month.add(Calendar.MONTH, step);
            fill();
        });
        return t;
    }

    private TextView text(String s, int size, int colour, boolean bold) {
        TextView t = new TextView(activity);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(activity.getColor(colour));
        if (bold) t.setTypeface(null, Typeface.BOLD);
        return t;
    }

    private View space(View v, int above) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(above);
        v.setLayoutParams(p);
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
        return MainActivity.distance(t.metres) + "  ·  chạy " + MainActivity.duration(t.moving) + "\nTrung bình " + Math.round(t.average()) + ", cao nhất " + Math.round(t.top) + " km/h";
    }

    static String total(List<History.Trip> trips) {
        double metres = 0, moving = 0;
        for (History.Trip t : trips) {
            metres += t.metres;
            moving += t.moving;
        }
        return trips.size() + " chuyến  ·  " + MainActivity.distance(metres) + "  ·  chạy " + MainActivity.duration(moving);
    }

    private int dp(float v) { return Math.round(v * activity.getResources().getDisplayMetrics().density); }
}
