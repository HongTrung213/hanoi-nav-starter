package com.hanoiselfnav.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.GridLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.maplibre.android.maps.Style;
import org.maplibre.android.style.layers.Layer;
import org.maplibre.android.style.layers.Property;
import org.maplibre.android.style.layers.PropertyFactory;

import java.util.ArrayList;
import java.util.List;

/** The "Lớp bản đồ" panel: light or dark map, and what is drawn on it. The list itself comes from the map style. */
final class LayerPanel {
    private static final class Group {
        String id, icon, name;
        boolean on;
        final List<String> layers = new ArrayList<>();
    }

    private final Context context;
    private final SharedPreferences prefs;
    private final Runnable themeChanged;
    private final List<Group> groups = new ArrayList<>();
    private Style style;
    private boolean inside;

    LayerPanel(Context context, SharedPreferences prefs, Runnable themeChanged) {
        this.context = context;
        this.prefs = prefs;
        this.themeChanged = themeChanged;
    }

    boolean dark() { return prefs.getBoolean("dark", false); }

    /** Call when a style has loaded and the app's own layers are on it. */
    void attach(Style loaded, String json) {
        style = loaded;
        groups.clear();
        try {
            JSONArray list = new JSONObject(json).getJSONObject("metadata").getJSONArray("groups");
            for (int i = 0; i < list.length(); i++) {
                JSONObject o = list.getJSONObject(i);
                Group g = new Group();
                g.id = o.getString("id");
                g.icon = o.getString("icon");
                g.name = o.getString("name");
                g.on = prefs.getBoolean("layer_" + g.id, o.getBoolean("on"));
                JSONArray names = o.getJSONArray("layers");
                for (int k = 0; k < names.length(); k++) g.layers.add(names.getString(k));
                if (g.id.equals("cameras")) g.layers.add("cameras");
                if (g.id.equals("signs")) g.layers.add("other-hazards");
                groups.add(g);
            }
        } catch (JSONException e) {
            Log.e("HanoiNav", "layer list", e);
        }
        for (Group g : groups) apply(g);
    }

    /** While a floor plan is shown, buildings are flat and the places of other floors are hidden. */
    void inside(boolean on) {
        inside = on;
        for (Group g : groups) apply(g);
    }

    private void apply(Group g) {
        for (String id : g.layers) show(id, g.on && !(inside && (id.equals("building-3d") || id.matches("poi-\\d"))));
        if (g.id.equals("buildings")) show("building-flat", !g.on || inside);
    }

    private void show(String id, boolean on) {
        Layer l = style == null || !style.isFullyLoaded() ? null : style.getLayer(id);
        if (l != null) l.setProperties(PropertyFactory.visibility(on ? Property.VISIBLE : Property.NONE));
    }

    void open() {
        BottomSheetDialog sheet = new BottomSheetDialog(context);
        LinearLayout box = new LinearLayout(context);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(16), dp(18), dp(16), dp(20));
        box.addView(title("Lớp bản đồ"));

        LinearLayout themes = new LinearLayout(context);
        TextView light = theme("☀️  Bản đồ sáng", 0xFFF3F2EE, 0xFF1A2230), night = theme("🌙  Bản đồ tối", 0xFF1B212B, Color.WHITE);
        light.setSelected(!dark());
        night.setSelected(dark());
        for (TextView t : new TextView[]{light, night}) {
            t.setOnClickListener(v -> {
                boolean wantDark = v == night;
                if (wantDark == dark()) return;
                prefs.edit().putBoolean("dark", wantDark).apply();
                light.setSelected(!wantDark);
                night.setSelected(wantDark);
                border(light);
                border(night);
                themeChanged.run();
            });
            border(t);
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, dp(56), 1);
            p.setMargins(dp(4), dp(8), dp(4), dp(10));
            themes.addView(t, p);
        }
        box.addView(themes);

        GridLayout grid = new GridLayout(context);
        grid.setColumnCount(3);
        for (Group g : groups) {
            TextView t = new TextView(context);
            t.setText(context.getString(R.string.layer_tile, g.icon, g.name));
            t.setTextSize(14);
            t.setGravity(Gravity.CENTER);
            t.setTextColor(androidx.core.content.ContextCompat.getColorStateList(context, R.color.layer_text));
            t.setBackgroundResource(R.drawable.layer_tile);
            t.setPadding(dp(4), dp(10), dp(4), dp(10));
            t.setSelected(g.on);
            t.setOnClickListener(v -> {
                g.on = !g.on;
                v.setSelected(g.on);
                prefs.edit().putBoolean("layer_" + g.id, g.on).apply();
                apply(g);
                Log.i("HanoiNav", "layer " + g.id + " " + (g.on ? "on" : "off"));
            });
            GridLayout.LayoutParams p = new GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED, GridLayout.FILL), GridLayout.spec(GridLayout.UNDEFINED, GridLayout.FILL, 1f));
            p.width = 0;
            p.height = dp(84);
            p.setMargins(dp(4), dp(4), dp(4), dp(4));
            grid.addView(t, p);
        }
        box.addView(grid);
        TextView note = new TextView(context);
        note.setText(R.string.layer_note);
        note.setTextSize(13);
        note.setTextColor(context.getColor(R.color.muted));
        note.setPadding(dp(6), dp(10), dp(6), 0);
        box.addView(note);

        ScrollView scroll = new ScrollView(context);
        scroll.addView(box);
        sheet.setContentView(scroll);
        sheet.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        if (sheet.getWindow() != null) sheet.getWindow().setDimAmount(0.15f);  // the map behind shows each change
        ((View) scroll.getParent()).setBackgroundResource(R.drawable.sheet);
        sheet.show();
    }

    private TextView title(String s) {
        TextView t = new TextView(context);
        t.setText(s);
        t.setTextSize(20);
        t.setTypeface(null, android.graphics.Typeface.BOLD);
        t.setTextColor(context.getColor(R.color.ink));
        t.setPadding(dp(6), 0, 0, 0);
        t.setLayoutParams(new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return t;
    }

    private TextView theme(String s, int back, int ink) {
        TextView t = new TextView(context);
        t.setText(s);
        t.setTextSize(15);
        t.setTextColor(ink);
        t.setGravity(Gravity.CENTER);
        t.setTag(back);
        return t;
    }

    private void border(TextView t) {
        android.graphics.drawable.GradientDrawable d = new android.graphics.drawable.GradientDrawable();
        d.setColor((Integer) t.getTag());
        d.setCornerRadius(dp(14));
        d.setStroke(dp(t.isSelected() ? 3 : 1), t.isSelected() ? context.getColor(R.color.nav_green) : 0xFFD5DAE1);
        t.setBackground(d);
    }

    private int dp(float v) { return Math.round(v * context.getResources().getDisplayMetrics().density); }
}
