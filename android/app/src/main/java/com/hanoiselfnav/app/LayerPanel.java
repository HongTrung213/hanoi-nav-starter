package com.hanoiselfnav.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.drawable.Drawable;
import android.util.Log;

import com.google.android.material.switchmaterial.SwitchMaterial;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.maplibre.android.maps.Style;
import org.maplibre.android.style.layers.Layer;
import org.maplibre.android.style.layers.Property;
import org.maplibre.android.style.layers.PropertyFactory;

import java.util.ArrayList;
import java.util.List;

/** The "Bản đồ" panel: light or dark, flat or tilted, and what is drawn. The list of layers comes from the map style. */
final class LayerPanel {
    /** What the panel asks the main screen to do. */
    interface Actions {
        void theme(boolean dark);
        boolean tilted();
        void tilt(boolean on);
        /** The rider adds a camera or a sign. */
        void add();
        /** The list of what the rider has added. */
        void added();
    }

    private static final class Group {
        String id, name;
        boolean on;
        final List<String> layers = new ArrayList<>();
    }

    private final Context context;
    private final SharedPreferences prefs;
    private final Actions actions;
    private final List<Group> groups = new ArrayList<>();
    private Style style;
    private boolean inside;

    LayerPanel(Context context, SharedPreferences prefs, Actions actions) {
        this.context = context;
        this.prefs = prefs;
        this.actions = actions;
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
        Ui ui = new Ui(context);
        Ui.Sheet sheet = new Ui.Sheet(context, "Bản đồ");
        sheet.low();  // the map above shows each change
        sheet.box.addView(ui.below(ui.segments(new int[]{R.drawable.ic_sun, R.drawable.ic_moon}, new String[]{"Sáng", "Tối"}, dark() ? 1 : 0, i -> {
            if ((i == 1) == dark()) return;
            prefs.edit().putBoolean("dark", i == 1).apply();
            sheet.dismiss();  // the screen is made again in the other colours
            actions.theme(i == 1);
        }), 4));
        sheet.box.addView(ui.below(ui.segments(null, new String[]{"Nhìn thẳng 2D", "Nghiêng 3D"}, actions.tilted() ? 1 : 0, i -> actions.tilt(i == 1)), 8));
        sheet.box.addView(ui.below(ui.text("Hiện trên bản đồ", 14, R.color.muted, true), 18));
        for (Group g : groups) {
            SwitchMaterial s = new SwitchMaterial(context);
            s.setText(g.name);
            s.setTextSize(16);
            s.setTextColor(ui.colour(R.color.ink));
            s.setMinHeight(ui.dp(50));
            Drawable icon = ui.drawable(Icons.layer(g.id), 24);
            s.setCompoundDrawablesRelative(icon, null, null, null);
            s.setCompoundDrawablePadding(ui.dp(14));
            s.setChecked(g.on);
            s.setOnCheckedChangeListener((b, on) -> {
                g.on = on;
                prefs.edit().putBoolean("layer_" + g.id, on).apply();
                apply(g);
                Log.i("HanoiNav", "layer " + g.id + (on ? " on" : " off"));
            });
            sheet.box.addView(ui.below(s, 0));
        }
        sheet.box.addView(ui.below(ui.text("Điểm của bạn", 14, R.color.muted, true), 18));
        sheet.box.addView(ui.below(ui.button(R.drawable.ic_plus, "Thêm camera, biển báo", v -> {
            sheet.dismiss();
            actions.add();
        }), 8));
        sheet.box.addView(ui.below(ui.button(R.drawable.ic_list, "Các điểm đã thêm", v -> {
            sheet.dismiss();
            actions.added();
        }), 8));
        sheet.box.addView(ui.below(ui.text(context.getString(R.string.layer_note), 13, R.color.muted, false), 18));
        sheet.show();
    }
}
