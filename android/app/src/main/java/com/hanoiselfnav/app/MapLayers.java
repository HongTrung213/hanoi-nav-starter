package com.hanoiselfnav.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.drawable.Drawable;

import com.google.gson.JsonObject;
import com.hanoiselfnav.nav.Hazard;
import com.hanoiselfnav.nav.Route;
import com.hanoiselfnav.nav.Transit;

import org.maplibre.android.maps.Style;
import org.maplibre.android.style.expressions.Expression;
import org.maplibre.android.style.layers.CircleLayer;
import org.maplibre.android.style.layers.FillLayer;
import org.maplibre.android.style.layers.LineLayer;
import org.maplibre.android.style.layers.Property;
import org.maplibre.android.style.layers.SymbolLayer;
import org.maplibre.android.style.sources.GeoJsonSource;
import org.maplibre.geojson.Feature;
import org.maplibre.geojson.FeatureCollection;
import org.maplibre.geojson.LineString;
import org.maplibre.geojson.Point;

import java.util.ArrayList;
import java.util.List;

import static org.maplibre.android.style.layers.PropertyFactory.*;

/** Everything drawn on top of the base map: route, warnings, search results, own position. */
final class MapLayers {
    private final GeoJsonSource route = new GeoJsonSource("route"), hazards = new GeoJsonSource("hazards"),
            pins = new GeoJsonSource("pins"), me = new GeoJsonSource("me"),
            trip = new GeoJsonSource("trip"), indoor = new GeoJsonSource("indoor");
    private final FillLayer rooms;
    private final LineLayer walls;
    private final SymbolLayer shops;

    MapLayers(Context context, Style style, boolean dark) {
        float density = context.getResources().getDisplayMetrics().density;
        for (GeoJsonSource s : new GeoJsonSource[]{route, hazards, pins, me, trip, indoor}) style.addSource(s);
        for (int kind = Hazard.SIGNAL; kind <= Hazard.STEEP; kind++) {
            Hazard h = new Hazard(kind, 2, "Cấm", 0, 0);
            style.addImage("hz" + kind, badge(context, Icons.of(h), context.getColor(Icons.colour(h) == R.color.danger ? R.color.danger : R.color.warn), Icons.colour(h) == R.color.danger ? Color.WHITE : 0xFF1A1A1A, density));
        }
        style.addImage("maybe", badge(context, R.drawable.ic_camera, 0xFF6B7788, Color.WHITE, density));
        style.addImage("pin", pin(context.getColor(R.color.goal), density));
        style.addImage("arrow", vehicle(density));

        Expression width = Expression.interpolate(Expression.exponential(1.5f), Expression.zoom(),
                Expression.stop(10, 4f), Expression.stop(15, 8f), Expression.stop(18, 18f));
        Expression casing = Expression.interpolate(Expression.exponential(1.5f), Expression.zoom(),
                Expression.stop(10, 6f), Expression.stop(15, 12f), Expression.stop(18, 24f));
        LineLayer under = new LineLayer("route-casing", "route").withProperties(lineColor(0xFF0B4FC0), lineWidth(casing),
                lineCap(Property.LINE_CAP_ROUND), lineJoin(Property.LINE_JOIN_ROUND));
        LineLayer over = new LineLayer("route", "route").withProperties(lineColor(0xFF3B8BFF), lineWidth(width),
                lineCap(Property.LINE_CAP_ROUND), lineJoin(Property.LINE_JOIN_ROUND));
        // Below the buildings, so the 3D city stays readable.
        if (style.getLayer("building-3d") != null) {
            style.addLayerBelow(under, "building-3d");
            style.addLayerBelow(over, "building-3d");
        } else {
            style.addLayer(under);
            style.addLayer(over);
        }
        Expression kind = Expression.get("kind");
        rooms = new FillLayer("indoor-rooms", "indoor").withProperties(fillColor(Expression.match(kind, Expression.color(dark ? 0xFF39424F : 0xFFDCE6F6),
                Expression.stop("hall", Expression.color(dark ? 0xFF252C37 : 0xFFF7F4EC)),
                Expression.stop("food", Expression.color(dark ? 0xFF54432F : 0xFFFBE2C4)),
                Expression.stop("large", Expression.color(dark ? 0xFF2F4A39 : 0xFFD6EED9)),
                Expression.stop("service", Expression.color(dark ? 0xFF2F3540 : 0xFFE4E4E7)))));
        walls = new LineLayer("indoor-walls", "indoor").withProperties(lineColor(dark ? 0xFF5B6675 : 0xFFB3BAC6), lineWidth(1f));
        shops = new SymbolLayer("indoor-names", "indoor").withProperties(iconImage(Expression.coalesce(Expression.get("icon"), Expression.literal(""))), iconSize(0.8f),
                textField(Expression.coalesce(Expression.get("name"), Expression.literal(""))), textFont(new String[]{"Noto Sans Regular"}), textSize(12f),
                textOffset(new Float[]{0f, 1.1f}), textAnchor(Property.TEXT_ANCHOR_TOP), textOptional(true), textMaxWidth(7f),
                textColor(dark ? 0xFFE8ECF2 : 0xFF2B3442), textHaloColor(dark ? 0xFF1B212B : 0xFFFFFFFF), textHaloWidth(1.2f));
        style.addLayer(rooms);
        style.addLayer(walls);
        style.addLayer(shops);

        Expression walk = Expression.eq(Expression.get("what"), Expression.literal("walk")), ride = Expression.eq(Expression.get("what"), Expression.literal("ride"));
        LineLayer onFoot = new LineLayer("trip-walk", "trip").withProperties(lineColor(dark ? 0xFFB8C2D0 : 0xFF5B6675), lineWidth(5f), lineCap(Property.LINE_CAP_ROUND), lineDasharray(new Float[]{0.1f, 1.7f}));
        onFoot.setFilter(walk);
        LineLayer edge = new LineLayer("trip-edge", "trip").withProperties(lineColor(Color.WHITE), lineWidth(10f), lineCap(Property.LINE_CAP_ROUND), lineJoin(Property.LINE_JOIN_ROUND));
        edge.setFilter(ride);
        LineLayer riding = new LineLayer("trip-ride", "trip").withProperties(lineColor(Expression.toColor(Expression.get("colour"))), lineWidth(6.5f), lineCap(Property.LINE_CAP_ROUND), lineJoin(Property.LINE_JOIN_ROUND));
        riding.setFilter(ride);
        CircleLayer stops = new CircleLayer("trip-stops", "trip").withProperties(circleRadius(6f), circleColor(Color.WHITE), circleStrokeWidth(3f), circleStrokeColor(Expression.toColor(Expression.get("colour"))));
        stops.setFilter(Expression.eq(Expression.get("what"), Expression.literal("stop")));
        SymbolLayer refs = new SymbolLayer("trip-names", "trip").withProperties(textField(Expression.get("text")), textFont(new String[]{"Noto Sans Regular"}), textSize(14f),
                textOffset(new Float[]{0f, 0.9f}), textAnchor(Property.TEXT_ANCHOR_TOP), textMaxWidth(12f), textColor(dark ? 0xFFFFFFFF : 0xFF1A2230),
                textHaloColor(dark ? 0xFF1B212B : 0xFFFFFFFF), textHaloWidth(2f));
        refs.setFilter(Expression.eq(Expression.get("what"), Expression.literal("stop")));
        for (org.maplibre.android.style.layers.Layer l : new org.maplibre.android.style.layers.Layer[]{onFoot, edge, riding, stops, refs}) style.addLayer(l);

        SymbolLayer cameras = new SymbolLayer("cameras", "hazards").withProperties(iconImage(Expression.get("icon")),
                iconSize(Expression.interpolate(Expression.linear(), Expression.zoom(), Expression.stop(12, 0.55f), Expression.stop(16, 0.95f))),
                // From far the markers would cover the whole centre of a city: there one stands for its neighbours, a sure one first.
                iconAllowOverlap(Expression.step(Expression.zoom(), Expression.literal(false), Expression.stop(15f, true))), iconPadding(1f),
                symbolSortKey(Expression.match(Expression.get("icon"), Expression.literal(0f), Expression.stop("maybe", 1f))));
        cameras.setMinZoom(12.5f);
        cameras.setFilter(Expression.eq(Expression.get("camera"), Expression.literal(true)));
        SymbolLayer others = new SymbolLayer("other-hazards", "hazards").withProperties(iconImage(Expression.get("icon")), iconSize(0.7f), iconAllowOverlap(false));
        others.setMinZoom(15.5f);
        others.setFilter(Expression.eq(Expression.get("camera"), Expression.literal(false)));
        style.addLayer(others);
        style.addLayer(cameras);
        style.addLayer(new SymbolLayer("pins", "pins").withProperties(iconImage("pin"), iconAnchor(Property.ICON_ANCHOR_BOTTOM), iconAllowOverlap(true)));
        style.addLayer(new CircleLayer("me-halo", "me").withProperties(circleRadius(20f), circleColor(0xFF1B6EF3), circleOpacity(0.18f)));
        style.addLayer(new SymbolLayer("me", "me").withProperties(iconImage("arrow"), iconRotate(Expression.get("bearing")),
                iconRotationAlignment(Property.ICON_ROTATION_ALIGNMENT_MAP), iconPitchAlignment(Property.ICON_PITCH_ALIGNMENT_MAP), iconAllowOverlap(true)));
    }

    void route(Route r) {
        if (r == null) {
            route.setGeoJson(FeatureCollection.fromFeatures(new ArrayList<>()));
            return;
        }
        List<Point> line = new ArrayList<>();
        for (int i = 0; i < r.lat.length; i++) line.add(Point.fromLngLat(r.lon[i], r.lat[i]));
        route.setGeoJson(Feature.fromGeometry(LineString.fromLngLats(line)));
    }

    static int colour(Transit.Leg g) {
        try {
            if (!g.colour.isEmpty()) return Color.parseColor(g.colour);
        } catch (IllegalArgumentException ignored) {
            // A colour name Android does not know: use the usual one.
        }
        return g.metro ? 0xFFC2410C : 0xFF1B8F4A;
    }

    /** One trip by bus and metro, or none. */
    void trip(Transit.Trip t) {
        List<Feature> out = new ArrayList<>();
        if (t != null) {
            for (Transit.Leg g : t.legs) {
                List<Point> line = new ArrayList<>();
                for (int i = 0; i < g.lat.length; i++) line.add(Point.fromLngLat(g.lon[i], g.lat[i]));
                String colour = String.format("#%06X", colour(g) & 0xFFFFFF);
                JsonObject p = new JsonObject();
                p.addProperty("what", g.walk ? "walk" : "ride");
                p.addProperty("colour", colour);
                if (line.size() > 1) out.add(Feature.fromGeometry(LineString.fromLngLats(line), p));
                if (g.walk || line.isEmpty()) continue;
                for (int end = 0; end < 2; end++) {
                    JsonObject s = new JsonObject();
                    s.addProperty("what", "stop");
                    s.addProperty("colour", colour);
                    s.addProperty("text", end == 0 ? (g.metro ? "Metro " : "Xe ") + String.join(", ", g.refs) + "\n" + g.board : g.alight);
                    out.add(Feature.fromGeometry(line.get(end == 0 ? 0 : line.size() - 1), s));
                }
            }
        }
        trip.setGeoJson(FeatureCollection.fromFeatures(out));
    }

    /** Trips made before, each with the time and road where it began and ended. */
    void track(List<History.Trip> trips) {
        int[] colours = {0xFF0A56B0, 0xFFC2410C, 0xFF7C3AED, 0xFF1B8F4A, 0xFFBE185D};
        List<Feature> out = new ArrayList<>();
        for (int k = 0; k < trips.size(); k++) {
            History.Trip t = trips.get(k);
            if (t.lat.length < 2) continue;
            List<Point> line = new ArrayList<>();
            for (int i = 0; i < t.lat.length; i++) line.add(Point.fromLngLat(t.lon[i], t.lat[i]));
            String colour = String.format("#%06X", colours[k % colours.length] & 0xFFFFFF);
            JsonObject p = new JsonObject();
            p.addProperty("what", "ride");
            p.addProperty("colour", colour);
            out.add(Feature.fromGeometry(LineString.fromLngLats(line), p));
            for (int end = 0; end < 2; end++) {
                JsonObject s = new JsonObject();
                s.addProperty("what", "stop");
                s.addProperty("colour", colour);
                s.addProperty("text", (end == 0 ? "Đi " : "Đến ") + HistoryPanel.clock(end == 0 ? t.began : t.ended));
                out.add(Feature.fromGeometry(line.get(end == 0 ? 0 : line.size() - 1), s));
            }
        }
        trip.setGeoJson(FeatureCollection.fromFeatures(out));
    }

    /** The floor plan of one building, or none. */
    void indoor(Indoor.Building b) {
        if (b == null) indoor.setGeoJson(FeatureCollection.fromFeatures(new ArrayList<>()));
        else indoor.setGeoJson(b.features);
    }

    void floor(int level) {
        Expression only = Expression.eq(Expression.get("level"), Expression.literal(level));
        rooms.setFilter(only);
        walls.setFilter(only);
        shops.setFilter(only);
    }

    /** Slow for a whole region: call it away from the screen thread. */
    static FeatureCollection features(List<Hazard> list) {
        List<Feature> out = new ArrayList<>();
        for (Hazard h : list) {
            boolean camera = h.kind == Hazard.CAMERA || h.kind == Hazard.SPEED_CAMERA;
            JsonObject p = new JsonObject();
            p.addProperty("icon", h.kind == Hazard.CAMERA && h.value < 2 ? "maybe" : "hz" + h.kind);
            p.addProperty("camera", camera);
            p.addProperty("title", h.title() + (h.note.isEmpty() || h.kind >= Hazard.SIGN ? "" : ": " + h.note));
            out.add(Feature.fromGeometry(Point.fromLngLat(h.lon, h.lat), p));
        }
        return FeatureCollection.fromFeatures(out);
    }

    void hazards(FeatureCollection all) { hazards.setGeoJson(all); }

    void pins(List<Places.Place> places) {
        List<Feature> out = new ArrayList<>();
        for (Places.Place p : places) {
            JsonObject o = new JsonObject();
            o.addProperty("name", p.name);
            out.add(Feature.fromGeometry(Point.fromLngLat(p.lon, p.lat), o));
        }
        pins.setGeoJson(FeatureCollection.fromFeatures(out));
    }

    void me(double lat, double lon, double bearing) {
        JsonObject o = new JsonObject();
        o.addProperty("bearing", bearing);
        me.setGeoJson(Feature.fromGeometry(Point.fromLngLat(lon, lat), o));
    }

    /** A round marker in one colour with a thin white edge. */
    private static Bitmap badge(Context context, int icon, int back, int ink, float d) {
        int s = Math.round(32 * d), in = Math.round(8 * d);
        Bitmap b = Bitmap.createBitmap(s, s, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(b);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setColor(Color.WHITE);
        c.drawCircle(s / 2f, s / 2f, s / 2f, p);
        p.setColor(back);
        c.drawCircle(s / 2f, s / 2f, s / 2f - 1.5f * d, p);
        Drawable i = context.getDrawable(icon).mutate();
        i.setTint(ink);
        i.setBounds(in, in, s - in, s - in);
        i.draw(c);
        return b;
    }

    private static Bitmap pin(int colour, float d) {
        int w = Math.round(30 * d), h = Math.round(40 * d);
        Bitmap b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(b);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setColor(colour);
        Path tip = new Path();
        tip.moveTo(w * 0.12f, h * 0.5f);
        tip.lineTo(w / 2f, h);
        tip.lineTo(w * 0.88f, h * 0.5f);
        tip.close();
        c.drawPath(tip, p);
        c.drawCircle(w / 2f, w / 2f, w / 2f, p);
        p.setColor(Color.WHITE);
        c.drawCircle(w / 2f, w / 2f, w * 0.2f, p);
        return b;
    }

    private static Bitmap vehicle(float d) {
        int s = Math.round(40 * d);
        Bitmap b = Bitmap.createBitmap(s, s, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(b);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        Path a = new Path();
        a.moveTo(s * 0.5f, s * 0.08f);
        a.lineTo(s * 0.84f, s * 0.88f);
        a.lineTo(s * 0.5f, s * 0.7f);
        a.lineTo(s * 0.16f, s * 0.88f);
        a.close();
        p.setColor(0xFF1B6EF3);
        c.drawPath(a, p);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(s * 0.07f);
        p.setStrokeJoin(Paint.Join.ROUND);
        p.setColor(Color.WHITE);
        c.drawPath(a, p);
        return b;
    }
}
