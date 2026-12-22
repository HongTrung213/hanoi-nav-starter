package com.hanoiselfnav.app;

import android.Manifest;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Bundle;
import android.os.Looper;
import android.view.View;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;

import org.json.JSONArray;
import org.json.JSONObject;
import org.maplibre.android.MapLibre;
import org.maplibre.android.camera.CameraPosition;
import org.maplibre.android.camera.CameraUpdateFactory;
import org.maplibre.android.geometry.LatLng;
import org.maplibre.android.geometry.LatLngBounds;
import org.maplibre.android.maps.MapLibreMap;
import org.maplibre.android.maps.MapView;
import org.maplibre.android.maps.Style;
import org.maplibre.android.style.layers.CircleLayer;
import org.maplibre.android.style.layers.LineLayer;
import org.maplibre.android.style.layers.Property;
import org.maplibre.android.style.sources.GeoJsonSource;
import org.maplibre.geojson.Feature;
import org.maplibre.geojson.FeatureCollection;
import org.maplibre.geojson.LineString;
import org.maplibre.geojson.Point;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

import static org.maplibre.android.style.layers.PropertyFactory.circleColor;
import static org.maplibre.android.style.layers.PropertyFactory.circleRadius;
import static org.maplibre.android.style.layers.PropertyFactory.circleStrokeColor;
import static org.maplibre.android.style.layers.PropertyFactory.circleStrokeWidth;
import static org.maplibre.android.style.layers.PropertyFactory.lineCap;
import static org.maplibre.android.style.layers.PropertyFactory.lineColor;
import static org.maplibre.android.style.layers.PropertyFactory.lineJoin;
import static org.maplibre.android.style.layers.PropertyFactory.lineOpacity;
import static org.maplibre.android.style.layers.PropertyFactory.lineWidth;

public class MainActivity extends AppCompatActivity implements LocationListener {
    private static final String ROUTE_SOURCE = "nav-route-source";
    private static final String ROUTE_LAYER = "nav-route-layer";
    private static final String GPS_SOURCE = "nav-gps-source";
    private static final String GPS_LAYER = "nav-gps-layer";
    private static final String SNAP_SOURCE = "nav-snap-source";
    private static final String SNAP_LAYER = "nav-snap-layer";
    private static final String PREFS = "hanoi_selfnav";

    private static final String[] MODES = {"motorcycle", "car", "bicycle", "walk"};
    private static final String[] MODE_NAMES = {"Xe máy", "Ô tô", "Xe đạp", "Đi bộ"};

    private MapView mapView;
    private MapLibreMap map;
    private LocationManager locationManager;
    private Location latestLocation;
    private String sessionId;
    private long lastBackendUpdateMs = 0L;
    private boolean gpsStarted = false;
    private boolean cameraOnUser = false;

    private EditText backendUrl;
    private EditText searchText;
    private Spinner modeSpinner;
    private View searchPanel;
    private JSONObject destination;
    private String loadedStyleUrl;
    private TextView maneuverText;
    private TextView roadText;
    private TextView speedText;
    private TextView etaText;
    private TextView statusText;

    private final NavApiClient api = new NavApiClient();
    private ActivityResultLauncher<String[]> permissionLauncher;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        MapLibre.getInstance(this);
        setContentView(R.layout.activity_main);

        mapView = findViewById(R.id.mapView);
        mapView.onCreate(savedInstanceState);
        backendUrl = findViewById(R.id.backendUrl);
        searchText = findViewById(R.id.searchText);
        modeSpinner = findViewById(R.id.modeSpinner);
        searchPanel = findViewById(R.id.searchPanel);
        modeSpinner.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, MODE_NAMES));
        maneuverText = findViewById(R.id.maneuverText);
        roadText = findViewById(R.id.roadText);
        speedText = findViewById(R.id.speedText);
        etaText = findViewById(R.id.etaText);
        statusText = findViewById(R.id.statusText);
        Button startGps = findViewById(R.id.startGps);
        Button startNav = findViewById(R.id.startNav);
        Button stopNav = findViewById(R.id.stopNav);

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        backendUrl.setText(prefs.getString("backend_url", BuildConfig.BACKEND_URL));

        permissionLauncher = registerForActivityResult(
                new ActivityResultContracts.RequestMultiplePermissions(),
                result -> {
                    Boolean fine = result.get(Manifest.permission.ACCESS_FINE_LOCATION);
                    Boolean coarse = result.get(Manifest.permission.ACCESS_COARSE_LOCATION);
                    if (Boolean.TRUE.equals(fine) || Boolean.TRUE.equals(coarse)) startGpsUpdates();
                    else setStatus("Không có quyền vị trí.");
                });

        mapView.getMapAsync(maplibreMap -> {
            map = maplibreMap;
            map.setCameraPosition(new CameraPosition.Builder()
                    .target(new LatLng(21.0287, 105.8522))
                    .zoom(15.2)
                    .tilt(50)
                    .build());
            loadStyle();
        });

        locationManager = (LocationManager) getSystemService(Context.LOCATION_SERVICE);

        startGps.setOnClickListener(v -> ensureLocationPermissionAndStart());
        startNav.setOnClickListener(v -> startNavigation());
        stopNav.setOnClickListener(v -> stopNavigation());

        searchText.setOnEditorActionListener((v, action, event) -> {
            searchDestination();
            return true;
        });
        findViewById(R.id.searchButton).setOnClickListener(v -> searchDestination());
        backendUrl.setOnFocusChangeListener((v, focused) -> {
            if (!focused) loadStyle();
        });

        api.health(currentBaseUrl(), new UiCallback() {
            @Override public void success(JSONObject json) {
                setStatus("Backend OK v" + json.optString("version", "?"));
            }
        });
    }

    /** The map comes from the same server as the routes: own tiles, 3D buildings, no public tile server. */
    private void loadStyle() {
        if (map == null) return;
        String url = NavApiClient.normalize(currentBaseUrl()) + "/style.json?platform=android";
        if (url.equals(loadedStyleUrl)) return;
        loadedStyleUrl = url;
        saveBackendUrl();
        map.setStyle(new Style.Builder().fromUri(url), this::initNavigationLayers);
    }

    private void saveBackendUrl() {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("backend_url", currentBaseUrl()).apply();
    }

    private void searchDestination() {
        String query = searchText.getText().toString().trim();
        if (query.length() < 2) return;
        loadStyle();
        double lat = latestLocation == null ? 21.0287 : latestLocation.getLatitude();
        double lon = latestLocation == null ? 105.8522 : latestLocation.getLongitude();
        api.search(currentBaseUrl(), query, lat, lon, new UiCallback() {
            @Override public void success(JSONObject json) {
                JSONArray found = json.optJSONArray("results");
                if (found == null || found.length() == 0) {
                    Toast.makeText(MainActivity.this, "Không tìm thấy địa điểm", Toast.LENGTH_SHORT).show();
                    return;
                }
                String[] rows = new String[found.length()];
                for (int i = 0; i < rows.length; i++) {
                    JSONObject p = found.optJSONObject(i);
                    String detail = p.isNull("detail") ? "" : p.optString("detail") + ", ";
                    rows[i] = p.optString("name") + "\n" + detail + humanDistance(p.optDouble("distance_m", 0));
                }
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("Chọn điểm đến")
                        .setItems(rows, (dialog, which) -> chooseDestination(found.optJSONObject(which)))
                        .show();
            }
        });
    }

    private void chooseDestination(JSONObject place) {
        destination = place;
        searchText.setText(place.optString("name"));
        searchText.clearFocus();
        setStatus("Điểm đến: " + place.optString("name"));
        if (map != null) {
            map.animateCamera(CameraUpdateFactory.newLatLngZoom(
                    new LatLng(place.optDouble("lat"), place.optDouble("lon")), 16.0), 900);
        }
    }

    private void initNavigationLayers(@NonNull Style style) {
        GeoJsonSource routeSource = new GeoJsonSource(ROUTE_SOURCE, FeatureCollection.fromFeatures(new Feature[]{}));
        GeoJsonSource gpsSource = new GeoJsonSource(GPS_SOURCE, FeatureCollection.fromFeatures(new Feature[]{}));
        GeoJsonSource snapSource = new GeoJsonSource(SNAP_SOURCE, FeatureCollection.fromFeatures(new Feature[]{}));
        style.addSource(routeSource);
        style.addSource(gpsSource);
        style.addSource(snapSource);

        style.addLayer(new LineLayer(ROUTE_LAYER, ROUTE_SOURCE).withProperties(
                lineColor(Color.rgb(21, 101, 192)),
                lineWidth(7f),
                lineOpacity(0.92f),
                lineCap(Property.LINE_CAP_ROUND),
                lineJoin(Property.LINE_JOIN_ROUND)
        ));
        style.addLayer(new CircleLayer(SNAP_LAYER, SNAP_SOURCE).withProperties(
                circleRadius(6f),
                circleColor(Color.rgb(0, 170, 255)),
                circleStrokeWidth(2f),
                circleStrokeColor(Color.WHITE)
        ));
        style.addLayer(new CircleLayer(GPS_LAYER, GPS_SOURCE).withProperties(
                circleRadius(8f),
                circleColor(Color.rgb(32, 178, 99)),
                circleStrokeWidth(3f),
                circleStrokeColor(Color.WHITE)
        ));
    }

    private void ensureLocationPermissionAndStart() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
                ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
            startGpsUpdates();
        } else {
            permissionLauncher.launch(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION});
        }
    }

    private void startGpsUpdates() {
        if (gpsStarted) return;
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED &&
                ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) return;
        gpsStarted = true;
        try {
            if (locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
                locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 2f, this, Looper.getMainLooper());
            }
            if (locationManager.isProviderEnabled(LocationManager.NETWORK_PROVIDER)) {
                locationManager.requestLocationUpdates(LocationManager.NETWORK_PROVIDER, 1500L, 5f, this, Looper.getMainLooper());
            }
            setStatus("GPS đang chạy. Chờ vị trí...");
        } catch (SecurityException e) {
            setStatus("Không thể bật GPS: " + e.getMessage());
        }
    }

    private void startNavigation() {
        ensureLocationPermissionAndStart();
        if (latestLocation == null) {
            Toast.makeText(this, "Chưa có vị trí GPS. Chờ vài giây rồi bấm lại.", Toast.LENGTH_SHORT).show();
            return;
        }
        if (destination == null) {
            Toast.makeText(this, "Hãy tìm và chọn điểm đến trước", Toast.LENGTH_SHORT).show();
            return;
        }
        saveBackendUrl();
        setStatus("Đang tính route...");
        api.startSession(currentBaseUrl(), latestLocation.getLatitude(), latestLocation.getLongitude(),
                destination.optDouble("lat"), destination.optDouble("lon"), MODES[modeSpinner.getSelectedItemPosition()],
                new UiCallback() {
                    @Override public void success(JSONObject json) {
                        sessionId = json.optString("session_id", null);
                        JSONObject route = json.optJSONObject("route");
                        drawRouteFromRouteObject(route, true);
                        maneuverText.setText("Đã bắt đầu dẫn đường");
                        searchPanel.setVisibility(View.GONE);
                        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                        setStatus("Session " + shortSession(sessionId) + " đang chạy");
                        sendLocationToBackend(latestLocation, true);
                    }
                });
    }

    private void stopNavigation() {
        String old = sessionId;
        sessionId = null;
        searchPanel.setVisibility(View.VISIBLE);
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (old != null) {
            api.stopSession(currentBaseUrl(), old, new UiCallback() {
                @Override public void success(JSONObject json) {
                    setStatus("Đã dừng navigation session.");
                }
            });
        }
        maneuverText.setText("Chưa bắt đầu dẫn đường");
        roadText.setText("Road: -");
        speedText.setText("Speed: -");
        etaText.setText("ETA: -");
        clearRoute();
    }

    @Override
    public void onLocationChanged(@NonNull Location location) {
        latestLocation = location;
        updateGpsMarker(location.getLongitude(), location.getLatitude());
        if (map != null) {
            boolean first = !cameraOnUser;
            if (sessionId != null || first) {
                cameraOnUser = true;
                CameraPosition.Builder camera = new CameraPosition.Builder(map.getCameraPosition())
                        .target(new LatLng(location.getLatitude(), location.getLongitude()))
                        .zoom(sessionId != null ? 17.2 : 16.0)
                        .tilt(sessionId != null ? 60 : 45);
                if (sessionId != null && location.hasBearing()) camera.bearing(location.getBearing());
                map.animateCamera(CameraUpdateFactory.newCameraPosition(camera.build()), 700);
            }
        }
        if (sessionId != null) sendLocationToBackend(location, false);
        else setStatus(String.format(Locale.US, "GPS %.6f, %.6f ±%.0fm", location.getLatitude(), location.getLongitude(), location.getAccuracy()));
    }

    private void sendLocationToBackend(Location location, boolean force) {
        long now = System.currentTimeMillis();
        if (!force && now - lastBackendUpdateMs < 900L) return;
        if (sessionId == null) return;
        lastBackendUpdateMs = now;
        double speedKmh = location.hasSpeed() ? location.getSpeed() * 3.6 : 0.0;
        double bearing = location.hasBearing() ? location.getBearing() : 0.0;
        api.updateLocation(currentBaseUrl(), sessionId,
                location.getLatitude(), location.getLongitude(), speedKmh, bearing,
                location.hasAccuracy() ? location.getAccuracy() : 8.0, location.getTime(),
                new UiCallback() {
                    @Override public void success(JSONObject json) {
                        renderNavigationUpdate(json);
                    }
                });
    }

    private void renderNavigationUpdate(JSONObject json) {
        JSONObject progress = json.optJSONObject("progress");
        JSONObject speed = json.optJSONObject("speed");
        JSONObject maneuver = json.optJSONObject("next_maneuver");
        JSONObject snap = json.optJSONObject("snap");

        if (maneuver != null) {
            String instruction = maneuver.optString("instruction", "Tiếp tục");
            double distance = maneuver.optDouble("distance_m", -1);
            maneuverText.setText(distance >= 0 ? instruction + " • " + humanDistance(distance) : instruction);
        }

        if (progress != null) {
            double remaining = progress.optDouble("distance_remaining_m", 0);
            double eta = progress.optDouble("eta_remaining_s", 0);
            double percent = progress.optDouble("percent", 0);
            etaText.setText(String.format(Locale.US, "%.1f km • %d phút", remaining / 1000.0, Math.max(0, Math.round((float) eta / 60f))));
            if (progress.optBoolean("arrived", false)) maneuverText.setText("Bạn đã tới nơi.");
            setStatus(String.format(Locale.US, "%.1f%% hành trình%s", percent, json.optBoolean("rerouted", false) ? " • ĐÃ REROUTE" : ""));
        }

        if (speed != null) {
            double current = speed.optDouble("current_kmh", 0);
            if (speed.isNull("limit_kmh")) {
                speedText.setText(String.format(Locale.US, "%.0f km/h • limit ?", current));
            } else {
                int limit = speed.optInt("limit_kmh", 0);
                boolean over = speed.optBoolean("overspeed", false);
                speedText.setText(String.format(Locale.US, "%.0f / %d km/h%s", current, limit, over ? " ⚠" : ""));
                speedText.setTextColor(over ? Color.RED : Color.DKGRAY);
            }
        }

        if (snap != null) {
            double lat = snap.optDouble("lat", Double.NaN);
            double lon = snap.optDouble("lon", Double.NaN);
            if (!Double.isNaN(lat) && !Double.isNaN(lon)) updateSnapMarker(lon, lat);
            JSONObject edge = snap.optJSONObject("current_route_edge");
            if (edge != null) {
                String name = edge.optString("road_name", "");
                String way = edge.isNull("osm_way_id") ? "?" : String.valueOf(edge.optLong("osm_way_id"));
                roadText.setText((name.isEmpty() ? "Đường chưa có tên" : name) + " • OSM " + way);
            }
        }

        if (json.optBoolean("rerouted", false)) {
            JSONObject newRoute = json.optJSONObject("route");
            drawRouteFromRouteObject(newRoute, false);
        }
    }

    private void drawRouteFromRouteObject(JSONObject route, boolean fit) {
        if (route == null) return;
        JSONObject shape = route.optJSONObject("shape");
        if (shape == null) return;
        String encoded = shape.optString("encoded", "");
        List<Point> points = Polyline6.decode(encoded);
        if (points.size() < 2) return;
        updateGeoJsonSource(ROUTE_SOURCE, Feature.fromGeometry(LineString.fromLngLats(points)));
        if (fit && map != null) {
            LatLngBounds.Builder bounds = new LatLngBounds.Builder();
            for (Point p : points) bounds.include(new LatLng(p.latitude(), p.longitude()));
            try {
                map.animateCamera(CameraUpdateFactory.newLatLngBounds(bounds.build(), 90), 900);
            } catch (Exception ignored) {}
        }
    }

    private void updateGpsMarker(double lon, double lat) {
        updateGeoJsonSource(GPS_SOURCE, Feature.fromGeometry(Point.fromLngLat(lon, lat)));
    }

    private void updateSnapMarker(double lon, double lat) {
        updateGeoJsonSource(SNAP_SOURCE, Feature.fromGeometry(Point.fromLngLat(lon, lat)));
    }

    private void updateGeoJsonSource(String id, Feature feature) {
        if (map == null || map.getStyle() == null) return;
        GeoJsonSource source = (GeoJsonSource) map.getStyle().getSource(id);
        if (source != null) source.setGeoJson(feature);
    }

    private void clearRoute() {
        if (map == null || map.getStyle() == null) return;
        GeoJsonSource source = (GeoJsonSource) map.getStyle().getSource(ROUTE_SOURCE);
        if (source != null) source.setGeoJson(FeatureCollection.fromFeatures(new Feature[]{}));
    }

    private String currentBaseUrl() {
        return backendUrl.getText().toString().trim();
    }

    private void setStatus(String text) {
        statusText.setText(text);
    }

    private static String shortSession(String s) {
        if (s == null) return "?";
        return s.length() <= 8 ? s : s.substring(0, 8);
    }

    private static String humanDistance(double m) {
        if (m < 1000) return String.format(Locale.US, "%.0f m", m);
        return String.format(Locale.US, "%.1f km", m / 1000.0);
    }

    private abstract class UiCallback implements NavApiClient.Callback {
        @Override public final void onSuccess(JSONObject json) {
            runOnUiThread(() -> success(json));
        }
        @Override public final void onError(String message) {
            runOnUiThread(() -> {
                setStatus("API lỗi: " + message);
                Toast.makeText(MainActivity.this, message, Toast.LENGTH_LONG).show();
            });
        }
        public void success(JSONObject json) {}
    }

    @Override protected void onStart() { super.onStart(); mapView.onStart(); }
    @Override protected void onResume() { super.onResume(); mapView.onResume(); }
    @Override protected void onPause() { mapView.onPause(); super.onPause(); }
    @Override protected void onStop() { mapView.onStop(); super.onStop(); }
    @Override public void onLowMemory() { super.onLowMemory(); mapView.onLowMemory(); }

    @Override
    protected void onDestroy() {
        try {
            if (locationManager != null && gpsStarted) locationManager.removeUpdates(this);
        } catch (SecurityException ignored) {}
        mapView.onDestroy();
        super.onDestroy();
    }

    @Override protected void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        mapView.onSaveInstanceState(outState);
    }
}
