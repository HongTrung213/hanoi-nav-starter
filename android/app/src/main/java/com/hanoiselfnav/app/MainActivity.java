package com.hanoiselfnav.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.PointF;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.Editable;
import android.text.TextWatcher;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.widget.ArrayAdapter;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.app.AppCompatDelegate;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;

import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.hanoiselfnav.nav.FreeDrive;
import com.hanoiselfnav.nav.Geo;
import com.hanoiselfnav.nav.Hazard;
import com.hanoiselfnav.nav.LowEmission;
import com.hanoiselfnav.nav.Navigator;
import com.hanoiselfnav.nav.RoadGraph;
import com.hanoiselfnav.nav.Route;
import com.hanoiselfnav.nav.Router;
import com.hanoiselfnav.nav.Transit;
import com.hanoiselfnav.nav.TripMeter;

import org.maplibre.android.MapLibre;
import org.maplibre.android.camera.CameraPosition;
import org.maplibre.android.camera.CameraUpdateFactory;
import org.maplibre.android.geometry.LatLng;
import org.maplibre.android.geometry.LatLngBounds;
import org.maplibre.android.maps.MapLibreMap;
import org.maplibre.android.maps.MapView;
import org.maplibre.android.maps.Style;
import org.maplibre.geojson.Feature;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Calendar;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Map, search, routing and warnings. Everything runs on the phone: no server and no internet needed. */
public class MainActivity extends AppCompatActivity implements LocationListener {
    private static final String TAG = "HanoiNav";
    private static final int BUS = 0;  // not a road mode: the trip comes from Transit
    private static final int[] MODES = {RoadGraph.MOTO, RoadGraph.CAR, BUS, RoadGraph.FOOT, RoadGraph.BIKE};
    private static final String[] MODE_NAMES = {"Xe máy", "Ô tô", "Xe buýt, metro", "Đi bộ", "Xe đạp"};
    private static final int[] MODE_ICONS = {R.drawable.ic_moto, R.drawable.ic_car, R.drawable.ic_bus, R.drawable.ic_walk, R.drawable.ic_bike};
    private static final double INDOOR_ZOOM = 16.2, ALL_MODES_WITHIN = 40_000;
    private LatLng center;          // where the map opens, from res/values/area.xml of this edition
    private double[] area;          // south, west, north, east
    private static final int DEMO_STEP_MS = 400;

    private enum Screen { BROWSE, PLACE, ROUTE, DRIVE, TRACK }
    private enum Pick { NONE, FROM, TO }

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private MapView mapView;
    private MapLibreMap map;
    private MapLayers layers;
    private LayerPanel panel;
    private boolean loadingMap;
    private Pack pack;
    private Router router;
    private Reports reports;
    private LowEmission lowEmission;
    private Voice voice;
    private boolean vietnamese = true;
    private LocationManager locations;
    private ActivityResultLauncher<String[]> permission;
    private Runnable afterPermission;

    private Screen screen = Screen.BROWSE;
    private Location here;
    private boolean gpsOn, follow, centred, tilted = true;
    private int mode;
    private int searchTicket;
    private volatile int routeTicket;
    private Transit transit;
    private Saved saved;
    private Indoor indoor;
    private Indoor.Building building;
    private int floor;
    /** Where the trip begins, or null for the rider's own position. */
    private Places.Place start;
    private Pick pick = Pick.NONE;
    /** What has been worked out for this trip, one per way of travelling. */
    private final Route[] routes = new Route[MODES.length];
    private final boolean[] tried = new boolean[MODES.length];
    private List<Transit.Trip> trips = new ArrayList<>();
    private int chosenTrip;
    private String tripKey = "";
    private int leaveAt = -1;  // minutes after midnight, or -1 for now
    private List<Places.Place> found = new ArrayList<>();
    private Places.Place place;
    private Route route;
    private Navigator navigator;
    private FreeDrive freeDrive;
    private boolean rerouting, demo;
    private double demoAt;
    private long zonesAt;
    private History history;
    private HistoryPanel historyPanel;
    /** The trip being recorded, or null. */
    private History.Trip recording;
    /** Past trips on the map, or null. */
    private List<History.Trip> track;
    private boolean visible;
    private long movedAt, askedAlwaysAt;
    private static final long IDLE_MS = 30 * 60_000;

    private EditText searchText;
    private ListView results;
    private LaneView turnIcon, laneView;
    private LimitView limitView;
    private Ui look;
    private LinearLayout hazardMore, categories, modes, floors, tripCards;
    private View hazardCard;
    private TextView turnDistance, turnText, laneText, speedText, driveMain, driveSub;
    private ImageView muteButton;
    private boolean typing;
    private int topInset;

    /** The buttons and panels are dark together with the map. It must be known before the first view is made. */
    @Override
    protected void attachBaseContext(Context base) {
        String app = base.getPackageName() + ".", name = getClass().getName();  // where getPreferences() keeps them
        SharedPreferences prefs = base.getSharedPreferences(name.startsWith(app) ? name.substring(app.length()) : name, MODE_PRIVATE);
        AppCompatDelegate.setDefaultNightMode(prefs.getBoolean("dark", false) ? AppCompatDelegate.MODE_NIGHT_YES : AppCompatDelegate.MODE_NIGHT_NO);
        super.attachBaseContext(base);
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        look = new Ui(this);
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        WindowCompat.getInsetsController(getWindow(), getWindow().getDecorView()).setAppearanceLightNavigationBars(getResources().getBoolean(R.bool.day));
        MapLibre.getInstance(this);
        Tiles.attach(this);
        setContentView(R.layout.activity_main);
        double[] c = numbers(R.string.center);
        center = new LatLng(c[0], c[1]);
        area = numbers(R.string.area);
        mapView = findViewById(R.id.mapView);
        mapView.onCreate(state);
        searchText = findViewById(R.id.searchText);
        results = findViewById(R.id.results);
        turnIcon = findViewById(R.id.turnIcon);
        laneView = findViewById(R.id.laneView);
        laneText = findViewById(R.id.laneText);
        limitView = findViewById(R.id.limitView);
        hazardCard = findViewById(R.id.hazardCard);
        hazardMore = findViewById(R.id.hazardMore);
        categories = findViewById(R.id.categories);
        modes = findViewById(R.id.modes);
        floors = findViewById(R.id.floors);
        tripCards = findViewById(R.id.trips);
        turnDistance = findViewById(R.id.turnDistance);
        turnText = findViewById(R.id.turnText);
        speedText = findViewById(R.id.speedText);
        driveMain = findViewById(R.id.driveMain);
        driveSub = findViewById(R.id.driveSub);
        muteButton = findViewById(R.id.muteButton);
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.overlay), (v, in) -> {
            androidx.core.graphics.Insets i = in.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout() | WindowInsetsCompat.Type.ime());
            typing = in.isVisible(WindowInsetsCompat.Type.ime());
            // The white of the panel goes on under the system's own bar.
            v.setPadding(i.left, i.top, i.right, typing ? i.bottom : 0);
            findViewById(R.id.sheet).setPadding(dp(16), dp(16), dp(16), dp(16) + (typing ? 0 : i.bottom));
            topInset = i.top;
            showRows();
            placeMapMarks();
            return in;
        });
        locations = (LocationManager) getSystemService(Context.LOCATION_SERVICE);
        reports = new Reports(this);
        history = History.of(this);
        historyPanel = new HistoryPanel(this, history, this::showTrack, new HistoryPanel.Auto() {
            @Override public void turn(boolean on) { if (on) askAuto(); else TrackService.set(MainActivity.this, false); }
            @Override public void allowAlways() { askAlways(); }
            @Override public void settings() { appSettings(); }
        });
        voice = new Voice(this, ok -> vietnamese = ok);
        SharedPreferences prefs = getPreferences(MODE_PRIVATE);
        panel = new LayerPanel(this, prefs, new LayerPanel.Actions() {
            @Override public void theme(boolean dark) {
                // Makes the activity again, in the other colours. The camera is kept by onSaveInstanceState.
                AppCompatDelegate.setDefaultNightMode(dark ? AppCompatDelegate.MODE_NIGHT_YES : AppCompatDelegate.MODE_NIGHT_NO);
            }
            @Override public boolean tilted() { return tilted; }
            @Override public void tilt(boolean on) { if (on != tilted) turnView(); }
            @Override public void add() { report(); }
            @Override public void added() { manageReports(); }
        });
        setVolumeControlStream(android.media.AudioManager.STREAM_MUSIC);
        mode = Math.min(prefs.getInt("travel", 0), MODES.length - 1);
        saved = new Saved(prefs);
        voice.muted = prefs.getBoolean("muted", false);
        muteButton.setImageResource(voice.muted ? R.drawable.ic_mute : R.drawable.ic_sound);
        permission = registerForActivityResult(new ActivityResultContracts.RequestMultiplePermissions(), r -> {
            if (allowed()) {
                startGps();
                if (afterPermission != null) afterPermission.run();
            } else {
                toast("Chưa có quyền vị trí. Bạn vẫn tìm được địa điểm và chạy thử tuyến đường.");
            }
            afterPermission = null;
        });
        bindControls();
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() { back(); }
        });
        mapView.getMapAsync(m -> {
            map = m;
            double[] at = state == null ? null : state.getDoubleArray("camera");
            centred = at != null;
            if (at != null) tilted = at[3] > 0;
            map.setCameraPosition(at == null ? new CameraPosition.Builder().target(center).zoom(15.4).tilt(50).bearing(-15).build()
                    : new CameraPosition.Builder().target(new LatLng(at[0], at[1])).zoom(at[2]).tilt(at[3]).bearing(at[4]).build());
            map.setMinZoomPreference(5);
            map.setMaxZoomPreference(19);
            map.getUiSettings().setLogoEnabled(false);
            map.getUiSettings().setAttributionGravity(android.view.Gravity.TOP | android.view.Gravity.START);
            map.getUiSettings().setAttributionTintColor(getColor(R.color.muted));
            map.getUiSettings().setCompassImage(java.util.Objects.requireNonNull(getDrawable(R.drawable.compass)));
            placeMapMarks();
            map.addOnMapClickListener(this::tapped);
            map.addOnMapLongClickListener(p -> {
                dropPin(p);
                return true;
            });
            map.addOnCameraMoveStartedListener(reason -> {
                if (reason == MapLibreMap.OnCameraMoveStartedListener.REASON_API_GESTURE) follow = false;
            });
            map.addOnCameraIdleListener(this::lookInside);
            showMap();
        });
        worker.execute(() -> {
            try {
                Pack p = Pack.open(getApplicationContext());
                Router r = new Router(p.graph);
                Log.i(TAG, "route search in " + (r.native_() ? "Rust" : "Java"));
                LowEmission z = new LowEmission(new java.io.InputStreamReader(getAssets().open("low_emission.txt"), java.nio.charset.StandardCharsets.UTF_8));
                Transit t = new Transit(new java.io.InputStreamReader(getAssets().open("transit.txt"), java.nio.charset.StandardCharsets.UTF_8));
                Indoor in = new Indoor(new String(Pack.read(getAssets().open("indoor.json")), java.nio.charset.StandardCharsets.UTF_8));
                r.setReports(reports.items);
                history.close(p.graph::roadAt);
                ui.post(() -> {
                    pack = p;
                    router = r;
                    lowEmission = z;
                    transit = t;
                    indoor = in;
                    showMap();
                });
            } catch (Exception e) {
                Log.e(TAG, "pack", e);
                ui.post(() -> {
                    findViewById(R.id.loading).setBackgroundColor(getColor(R.color.surface));
                    this.<TextView>findViewById(R.id.loadingText).setText("Không mở được dữ liệu bản đồ. Kiểm tra máy còn ít nhất 100 MB trống rồi mở lại.\n\n" + e.getMessage());
                });
            }
        });
    }

    private void showMap() {
        if (map == null || pack == null || loadingMap || isDestroyed()) return;
        loadingMap = true;
        loadStyle();
    }

    /** The compass and the source of the map, clear of the status bar and the buttons. */
    private void placeMapMarks() {
        if (map == null) return;
        map.getUiSettings().setAttributionMargins(dp(12), topInset + dp(14), 0, 0);
        map.getUiSettings().setCompassMargins(0, topInset + dp(70), dp(12), 0);
        map.getUiSettings().setCompassEnabled(screen != Screen.DRIVE && screen != Screen.ROUTE);
    }

    private void loadStyle() {
        String json;
        try {
            json = pack.style(panel.dark());
        } catch (IOException e) {
            Log.e(TAG, "style", e);
            toast("Không đọc được bản đồ: " + e.getMessage());
            return;
        }
        map.setStyle(new Style.Builder().fromJson(json), style -> {
            layers = new MapLayers(this, style, panel.dark());
            panel.attach(style, json);
            drawHazards();
            layers.route(route);
            if (track != null) layers.track(track); else layers.trip(shownTrip());
            building = null;
            lookInside();
            layers.pins(place != null ? Collections.singletonList(place) : screen == Screen.ROUTE ? Collections.emptyList() : found);
            if (here != null) layers.me(here.getLatitude(), here.getLongitude(), here.hasBearing() ? here.getBearing() : 0);
            findViewById(R.id.loading).setVisibility(View.GONE);
            Log.i(TAG, "map ready");
            if (allowed()) {
                startGps();
                offerAuto();
            } else {
                permission.launch(locationPermissions());
            }
        });
    }

    private void drawHazards() {
        // Over 50,000 points: on the screen thread this froze the app for seconds on a slow device.
        MapLayers to = layers;
        List<Hazard> own = new ArrayList<>(reports.items);
        worker.execute(() -> {
            List<Hazard> all = pack.graph.hazards();
            all.addAll(own);
            org.maplibre.geojson.FeatureCollection features = MapLayers.features(all);
            ui.post(() -> {
                if (layers == to && !isDestroyed()) to.hazards(features);
            });
        });
    }

    // ---- Buttons and screens -----------------------------------------------

    private void bindControls() {
        chip(categories, R.drawable.ic_home, "Nhà", v -> goTo("home", "nhà"));
        chip(categories, R.drawable.ic_work, "Cơ quan", v -> goTo("work", "cơ quan"));
        for (String[] c : Places.CATEGORIES) chip(categories, Icons.type(c[1]), c[0], v -> showCategory(c));
        if (getResources().getBoolean(R.bool.has_zones)) chip(categories, R.drawable.ic_zone, "Vùng phát thải thấp", v -> showZones());
        look.tap(findViewById(R.id.vehicle), v -> chooseVehicle(() -> {
            tripKey = "";
            planRoute();
        }));
        for (int i = 0; i < MODES.length; i++) {
            int k = i;
            mode(MODE_ICONS[i], v -> {
                mode = k;
                getPreferences(MODE_PRIVATE).edit().putInt("travel", k).apply();
                planRoute();
            }).setContentDescription(MODE_NAMES[i]);
        }
        findViewById(R.id.goDrive).setSelected(true);
        look.tap(findViewById(R.id.goDrive), v -> withLocation(this::startFreeDrive));
        look.tap(findViewById(R.id.goRoute), v -> pick(Pick.TO));
        look.tap(findViewById(R.id.goSaved), v -> showSaved());
        findViewById(R.id.clearSearch).setOnClickListener(v -> {
            searchText.setText("");
            showResults(new ArrayList<>());
        });
        look.tap(findViewById(R.id.goHistory), v -> {
            hideKeyboard();
            if (pack == null) return;
            tidyHistory();  // names the ends of trips recorded in the background
            historyPanel.open(false);
        });
        findViewById(R.id.closeTrack).setOnClickListener(v -> show(Screen.BROWSE));
        findViewById(R.id.trackList).setOnClickListener(v -> back());
        findViewById(R.id.deleteTrack).setOnClickListener(v -> deleteTrack());
        findViewById(R.id.tripFrom).setOnClickListener(v -> pick(Pick.FROM));
        findViewById(R.id.tripTo).setOnClickListener(v -> pick(Pick.TO));
        findViewById(R.id.swapTrip).setOnClickListener(v -> {
            Places.Place from = start == null ? myPlace() : start;
            start = place;
            place = from;
            if (layers != null) layers.pins(Collections.singletonList(place));
            planRoute();
        });
        look.tap(findViewById(R.id.savePlace), v -> savePlace());
        LinearLayout options = findViewById(R.id.busOptions);
        chip(options, R.drawable.ic_clock, "", v -> chooseTime());
        chip(options, 0, "Ít đi bộ", v -> {
            v.setSelected(!v.isSelected());
            tripKey = "";
            planRoute();
        });
        chip(options, 0, "Chi tiết", v -> {
            v.setSelected(!v.isSelected());
            findViewById(R.id.stepScroll).setVisibility(v.isSelected() ? View.VISIBLE : View.GONE);
            if (shownTrip() != null) fit(shownTrip());
        });
        showTime();
        searchText.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) { }
            @Override public void onTextChanged(CharSequence s, int a, int b, int c) { }
            @Override public void afterTextChanged(Editable e) { search(e.toString()); }
        });
        searchText.setOnEditorActionListener((v, action, event) -> {
            hideKeyboard();
            if (!found.isEmpty()) showPlace(found.get(0));
            return true;
        });
        results.setOnItemClickListener((list, v, i, id) -> {
            if (i < found.size()) showPlace(found.get(i));
        });
        findViewById(R.id.directions).setOnClickListener(v -> planRoute());
        findViewById(R.id.closePlace).setOnClickListener(v -> back());
        findViewById(R.id.closeRoute).setOnClickListener(v -> {
            back();
            if (screen == Screen.PLACE) back();
        });
        look.tap(findViewById(R.id.callPlace), v -> {
            String phone = place == null ? "" : place.info.optString("phone").split(";")[0].trim();
            try {
                startActivity(new Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", phone, null)));
            } catch (android.content.ActivityNotFoundException e) {
                toast(phone);
            }
        });
        look.tap(findViewById(R.id.callRide), v -> {
            Places.Place to = place;
            if (to == null) return;
            int[] cars = {R.drawable.ic_taxi, R.drawable.ic_taxi, R.drawable.ic_taxi};
            look.menu("Gọi xe đến " + to.name, cars, RideApps.NAMES, i -> toast(RideApps.open(this, i, to.name, to.detail, to.lat, to.lon)));
        });
        findViewById(R.id.startNav).setOnClickListener(v -> withLocation(() -> {
            if (here == null) toast("Đang chờ GPS, bạn thử lại sau vài giây");
            else {
                start = null;  // driving begins where the rider is
                planRoute(() -> startDrive(false));
            }
        }));
        findViewById(R.id.startDemo).setOnClickListener(v -> startDrive(true));
        findViewById(R.id.stopDrive).setOnClickListener(v -> back());
        findViewById(R.id.zoomIn).setOnClickListener(v -> { if (map != null) map.animateCamera(CameraUpdateFactory.zoomIn()); });
        findViewById(R.id.zoomOut).setOnClickListener(v -> { if (map != null) map.animateCamera(CameraUpdateFactory.zoomOut()); });
        look.tap(findViewById(R.id.tiltButton), v -> turnView());
        look.tap(findViewById(R.id.locateButton), v -> withLocation(() -> {
            follow = true;
            if (here == null) toast("Đang chờ GPS…");
            else if (map != null) map.animateCamera(CameraUpdateFactory.newLatLngZoom(new LatLng(here.getLatitude(), here.getLongitude()), 16.5));
        }));
        look.tap(findViewById(R.id.layersButton), v -> {
            if (layers != null) panel.open();
        });
        look.tap(findViewById(R.id.reportButton), v -> report());
        look.tap(muteButton, v -> {
            voice.muted = !voice.muted;
            if (voice.muted) voice.quiet(); else voice.say(Collections.singletonList("Đã bật giọng đọc"));
            muteButton.setImageResource(voice.muted ? R.drawable.ic_mute : R.drawable.ic_sound);
            getPreferences(MODE_PRIVATE).edit().putBoolean("muted", voice.muted).apply();
        });
    }

    private void chip(LinearLayout row, int icon, String text, View.OnClickListener click) {
        TextView t = look.label(icon, text, 15, R.drawable.chip, R.color.on_plate_ink, 44);
        t.setCompoundDrawableTintList(look.colour(R.color.on_plate_accent));
        row.addView(look.tap(t, click));
    }

    /** One way of travelling: its picture with the time below. */
    private View mode(int icon, View.OnClickListener click) {
        LinearLayout box = look.column();
        box.setGravity(android.view.Gravity.CENTER);
        box.setBackgroundResource(R.drawable.segment);
        box.addView(look.icon(icon, R.color.on_plate_muted, 24));
        TextView t = look.text("–", 13, R.color.on_plate_muted, false);
        t.setMaxLines(1);
        box.addView(t);
        modes.addView(look.tap(box, click), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1));
        return box;
    }

    private void turnView() {
        tilted = !tilted;
        this.<TextView>findViewById(R.id.tiltButton).setText(tilted ? "3D" : "2D");
        if (map != null) map.animateCamera(CameraUpdateFactory.tiltTo(tilted ? 55 : 0));
    }

    /** With the keyboard or a list open there is no room for the rest. */
    private void showRows() {
        boolean list = results.getVisibility() == View.VISIBLE;
        findViewById(R.id.categoryScroll).setVisibility(typing ? View.GONE : View.VISIBLE);
        findViewById(R.id.actions).setVisibility(typing || list ? View.GONE : View.VISIBLE);
        findViewById(R.id.clearSearch).setVisibility(list || searchText.length() > 0 ? View.VISIBLE : View.GONE);
        findViewById(R.id.mapButtons).setVisibility(typing ? View.GONE : View.VISIBLE);
    }

    private void show(Screen s) {
        screen = s;
        if (s != Screen.BROWSE) endPick();
        if (s != Screen.TRACK && track != null) {
            track = null;
            if (layers != null) layers.trip(null);
        }
        findViewById(R.id.trackPanel).setVisibility(s == Screen.TRACK ? View.VISIBLE : View.GONE);
        findViewById(R.id.tripPanel).setVisibility(s == Screen.ROUTE ? View.VISIBLE : View.GONE);
        findViewById(R.id.layersButton).setVisibility(s == Screen.BROWSE || s == Screen.PLACE || s == Screen.TRACK ? View.VISIBLE : View.GONE);
        findViewById(R.id.browsePanel).setVisibility(s == Screen.BROWSE ? View.VISIBLE : View.GONE);
        findViewById(R.id.placePanel).setVisibility(s == Screen.PLACE ? View.VISIBLE : View.GONE);
        findViewById(R.id.routePanel).setVisibility(s == Screen.ROUTE ? View.VISIBLE : View.GONE);
        findViewById(R.id.drivePanel).setVisibility(s == Screen.DRIVE ? View.VISIBLE : View.GONE);
        findViewById(R.id.navPanel).setVisibility(s == Screen.DRIVE && navigator != null ? View.VISIBLE : View.GONE);
        findViewById(R.id.speedBox).setVisibility(s == Screen.DRIVE ? View.VISIBLE : View.GONE);
        findViewById(R.id.zoomBox).setVisibility(s == Screen.DRIVE ? View.GONE : View.VISIBLE);
        findViewById(R.id.reportButton).setVisibility(s == Screen.DRIVE ? View.VISIBLE : View.GONE);
        findViewById(R.id.tiltButton).setVisibility(s == Screen.DRIVE ? View.VISIBLE : View.GONE);
        this.<TextView>findViewById(R.id.tiltButton).setText(tilted ? "3D" : "2D");
        showWarnings(new ArrayList<>(), 0);
        showRows();
        placeMapMarks();
        if (s == Screen.DRIVE) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        lookInside();
        Log.i(TAG, "screen " + s);
    }

    private void back() {
        switch (screen) {
            case DRIVE:
                boolean hadRoute = navigator != null;
                stopDrive();
                if (hadRoute) planRoute(); else show(Screen.BROWSE);
                break;
            case ROUTE:
                routeTicket++;
                route = null;
                start = null;
                trips = new ArrayList<>();
                tripKey = "";
                if (layers != null) {
                    layers.route(null);
                    layers.trip(null);
                }
                if (place != null && !place.kind.equals("here")) showPlace(place);
                else {
                    place = null;
                    if (layers != null) layers.pins(found);
                    show(Screen.BROWSE);
                }
                break;
            case TRACK:
                show(Screen.BROWSE);
                historyPanel.open(true);
                break;
            case PLACE:
                place = null;
                if (layers != null) layers.pins(found);
                show(Screen.BROWSE);
                break;
            default:
                if (pick != Pick.NONE) {
                    endPick();
                    searchText.setText("");
                    showResults(new ArrayList<>());
                    if (place != null) planRoute();
                } else if (searchText.length() > 0 || results.getVisibility() == View.VISIBLE) {
                    searchText.setText("");
                    showResults(new ArrayList<>());
                } else {
                    finish();
                }
        }
    }

    // ---- Search --------------------------------------------------------------

    private double[] near() {
        if (here != null) return new double[]{here.getLatitude(), here.getLongitude()};
        LatLng c = map == null || map.getCameraPosition().target == null ? center : map.getCameraPosition().target;
        return new double[]{c.getLatitude(), c.getLongitude()};
    }

    private void search(String text) {
        int ticket = ++searchTicket;
        if (pack == null) return;
        if (text.trim().length() < 2) {
            showResults(pick == Pick.FROM ? Collections.singletonList(myPlace()) : new ArrayList<>());
            return;
        }
        double[] at = near();
        ui.postDelayed(() -> {
            if (ticket != searchTicket) return;
            worker.execute(() -> {
                List<Places.Place> list = pack.places.search(text, at[0], at[1], 20);
                ui.post(() -> {
                    if (ticket == searchTicket) showResults(list);
                });
            });
        }, 150);
    }

    private void showCategory(String[] category) {
        if (pack == null) return;
        int ticket = ++searchTicket;
        double[] at = near();
        worker.execute(() -> {
            List<Places.Place> list = pack.places.category(category, at[0], at[1], 40);
            ui.post(() -> {
                if (ticket != searchTicket) return;
                hideKeyboard();
                showResults(list);
                if (!list.isEmpty() && map != null) {
                    LatLngBounds.Builder b = new LatLngBounds.Builder().include(new LatLng(at[0], at[1]));
                    for (Places.Place p : list.subList(0, Math.min(8, list.size()))) b.include(new LatLng(p.lat, p.lon));
                    follow = false;
                    map.animateCamera(CameraUpdateFactory.newLatLngBounds(b.build(), dp(40), dp(90), dp(70), Math.min(dp(480), mapView.getHeight() * 6 / 10)));
                }
            });
        });
    }

    private void showResults(List<Places.Place> list) { showResults(list, "Không tìm thấy. Thử viết ngắn hơn, có dấu hay không đều được.", false); }

    private void showResults(List<Places.Place> list, String none, boolean always) {
        found = list;
        boolean asked = always || searchText.getText().toString().trim().length() >= 2 || !list.isEmpty();
        results.setVisibility(asked ? View.VISIBLE : View.GONE);
        showRows();
        List<Places.Place> rows = new ArrayList<>(list);
        if (list.isEmpty()) rows.add(null);  // one row that says so
        results.setAdapter(new ArrayAdapter<Places.Place>(this, R.layout.item_place, rows) {
            @NonNull @Override public View getView(int i, View old, @NonNull ViewGroup parent) {
                View v = old != null ? old : getLayoutInflater().inflate(R.layout.item_place, parent, false);
                TextView name = v.findViewById(R.id.itemName), sub = v.findViewById(R.id.itemSub), far = v.findViewById(R.id.itemFar);
                Places.Place p = getItem(i);
                v.<ImageView>findViewById(R.id.itemIcon).setImageResource(p == null ? R.drawable.ic_search : Icons.of(p));
                name.setText(p == null ? none : p.name);
                sub.setVisibility(p == null ? View.GONE : View.VISIBLE);
                boolean own = p != null && p.kind.equals("here");
                far.setText(p == null || own ? "" : distance(p.metres));
                if (own) sub.setText(here == null ? "Chưa có GPS, tính từ " + getString(R.string.centre_name) : "Theo GPS của máy");
                else if (p != null) sub.setText(p.detail.isEmpty() ? p.typeName() : p.typeName() + ", " + p.detail);
                return v;
            }
        });
        if (layers != null) layers.pins(list);
    }

    // ---- Choosing the two ends of a trip, and kept places ------------------------

    private Places.Place myPlace() {
        double[] at = here != null ? near() : new double[]{center.getLatitude(), center.getLongitude()};
        Places.Place p = new Places.Place();
        p.kind = "here";
        p.name = here != null ? "Vị trí của tôi" : getString(R.string.centre_name) + " (chưa có GPS)";
        p.lat = at[0];
        p.lon = at[1];
        return p;
    }

    /** The next place chosen from the search or on the map becomes this end of the trip. */
    private void pick(Pick what) {
        routeTicket++;
        route = null;
        if (layers != null) {
            layers.route(null);
            layers.trip(null);
        }
        show(Screen.BROWSE);
        pick = what;
        searchText.setHint(what == Pick.FROM ? "Tìm điểm đi, hoặc giữ tay trên bản đồ" : "Bạn muốn đến đâu?");
        searchText.setText("");
        search("");
        searchText.requestFocus();
        ((InputMethodManager) getSystemService(INPUT_METHOD_SERVICE)).showSoftInput(searchText, 0);
    }

    private void endPick() {
        pick = Pick.NONE;
        searchText.setHint(R.string.search_hint);
    }

    private void goTo(String key, String name) {
        Places.Place p = saved.get(key);
        if (p == null) {
            toast("Chưa lưu " + name + ". Tìm địa điểm hoặc giữ tay trên bản đồ, rồi bấm Lưu.");
            return;
        }
        place = p;
        if (layers != null) layers.pins(Collections.singletonList(p));
        planRoute();
    }

    private void showSaved() {
        List<Places.Place> all = saved.list();
        for (String key : new String[]{"work", "home"}) {
            Places.Place p = saved.get(key);
            if (p == null) continue;
            p.icon = key.equals("home") ? R.drawable.ic_home : R.drawable.ic_work;
            all.add(0, p);
        }
        double[] at = near();
        for (Places.Place p : all) p.metres = Geo.distance(at[0], at[1], p.lat, p.lon);
        hideKeyboard();
        searchText.setText("");
        searchTicket++;
        showResults(all, "Chưa có địa điểm nào. Mở một địa điểm rồi bấm Lưu.", true);
    }

    private void savePlace() {
        Places.Place p = place;
        if (p == null) return;
        boolean kept = saved.has(p);
        String[] rows = {kept ? "Bỏ khỏi danh sách đã lưu" : "Thêm vào danh sách đã lưu", "Đặt làm nhà", "Đặt làm cơ quan"};
        look.menu(p.name, new int[]{R.drawable.ic_saved, R.drawable.ic_home, R.drawable.ic_work}, rows, i -> {
            if (i == 0) saved.toggle(p); else saved.set(i == 1 ? "home" : "work", p);
            Log.i(TAG, "saved " + i);
            toast(i == 0 && kept ? "Đã bỏ lưu" : "Đã lưu trên máy này");
            showKept(p);
        });
    }

    private void showPlace(Places.Place p) {
        hideKeyboard();
        if (pick == Pick.FROM) {
            start = p.kind.equals("here") ? null : p;
            endPick();
            if (place != null) {
                if (layers != null) layers.pins(Collections.singletonList(place));
                planRoute();
                return;
            }
        } else if (pick == Pick.TO) {
            endPick();
            place = p;
            if (layers != null) layers.pins(Collections.singletonList(p));
            planRoute();
            return;
        }
        place = p;
        ((TextView) findViewById(R.id.placeName)).setText(p.name);
        double[] at = near();
        this.<TextView>findViewById(R.id.placeDetail).setText(p.typeName() + ", cách " + distance(Geo.distance(at[0], at[1], p.lat, p.lon)));
        LinearLayout rows = findViewById(R.id.placeRows);
        rows.removeAllViews();
        placeRow(rows, R.drawable.ic_place, p.detail);
        String hours = p.info.optString("hours"), phone = p.info.optString("phone"), web = p.info.optString("web"), levels = p.info.optString("levels");
        placeRow(rows, R.drawable.ic_clock, hours.replace("24/7", "Mở cả ngày"));
        placeRow(rows, R.drawable.ic_call, phone);
        placeRow(rows, R.drawable.ic_web, web);
        placeRow(rows, R.drawable.ic_building, levels.isEmpty() ? "" : levels + " tầng");
        showKept(p);
        findViewById(R.id.callPlace).setVisibility(phone.isEmpty() ? View.GONE : View.VISIBLE);
        if (layers != null) layers.pins(Collections.singletonList(p));
        follow = false;
        if (map != null) map.animateCamera(CameraUpdateFactory.newLatLngZoom(new LatLng(p.lat, p.lon), Math.max(16.3, map.getCameraPosition().zoom)));
        show(Screen.PLACE);
    }

    private void placeRow(LinearLayout rows, int icon, String s) {
        if (s.isEmpty()) return;
        TextView t = look.text(s, 15, R.color.ink, false);
        t.setMaxLines(2);
        t.setEllipsize(android.text.TextUtils.TruncateAt.END);
        rows.addView(look.line(icon, R.color.muted, t, 36));
    }

    private void showKept(Places.Place p) {
        TextView t = findViewById(R.id.savePlace);
        boolean kept = saved.has(p);
        t.setText(kept ? "Đã lưu" : "Lưu");
        t.setCompoundDrawableTintList(look.colour(kept ? R.color.accent : R.color.ink));
    }

    private boolean tapped(LatLng at) {
        if (pack == null || layers == null || screen == Screen.DRIVE || screen == Screen.ROUTE) return false;
        PointF p = map.getProjection().toScreenLocation(at);
        android.graphics.RectF box = new android.graphics.RectF(p.x - dp(14), p.y - dp(14), p.x + dp(14), p.y + dp(14));
        for (Feature f : map.queryRenderedFeatures(box, "cameras", "other-hazards")) {
            toast(f.getStringProperty("title"));
            return true;
        }
        for (Feature f : map.queryRenderedFeatures(box, "pins", "poi-1", "poi-2", "poi-3", "poi-4", "building-label", "lake-label", "indoor-names")) {
            if (!f.hasProperty("name")) continue;
            Places.Place x = pack.places.near(at.getLatitude(), at.getLongitude(), f.getStringProperty("name"), 250);
            if (x != null) {
                showPlace(x);
                return true;
            }
        }
        return false;
    }

    private void dropPin(LatLng at) {
        if (pack == null || screen == Screen.DRIVE) return;
        Places.Place close = pack.places.near(at.getLatitude(), at.getLongitude(), null, 25), p = new Places.Place();
        String road = pack.graph.roadAt(at.getLatitude(), at.getLongitude());
        p.name = close != null ? "Gần " + close.name : road.isEmpty() ? "Điểm đã chọn" : "Trên " + road;
        p.detail = close != null ? road : "";
        p.lat = at.getLatitude();
        p.lon = at.getLongitude();
        if (screen == Screen.ROUTE && layers != null) {
            routeTicket++;
            layers.route(null);
            layers.trip(null);
        }
        showPlace(p);
    }

    // ---- Floor plans ----------------------------------------------------------------

    /** Close to a building with a plan the floor picker appears, and it goes away when the map moves on. */
    private void lookInside() {
        if (indoor == null || layers == null || map == null || map.getCameraPosition().target == null) return;
        CameraPosition c = map.getCameraPosition();
        Indoor.Building b = c.zoom < INDOOR_ZOOM || screen == Screen.DRIVE || screen == Screen.ROUTE ? null : indoor.at(c.target.getLatitude(), c.target.getLongitude());
        if (b != building) {
            boolean change = (b == null) != (building == null);
            building = b;
            layers.indoor(b);
            if (change) panel.inside(b != null);
            floors.removeAllViews();
            if (b != null) {
                floor = b.firstLevel();
                layers.floor(floor);
                for (int i = b.levels.length - 1; i >= 0; i--) {
                    int level = b.levels[i];
                    TextView t = new TextView(this);
                    t.setText(Indoor.floorName(level));
                    t.setContentDescription("Tầng " + Indoor.floorName(level));
                    t.setTextSize(17);
                    t.setTextColor(look.colour(R.color.on_plate_ink));
                    t.setGravity(android.view.Gravity.CENTER);
                    t.setBackgroundResource(R.drawable.segment);
                    t.setSelected(level == floor);
                    t.setOnClickListener(v -> {
                        floor = level;
                        layers.floor(level);
                        for (int k = 0; k < floors.getChildCount(); k++) floors.getChildAt(k).setSelected(floors.getChildAt(k) == v);
                        Log.i(TAG, "floor " + level);
                    });
                    floors.addView(t, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(48)));
                }
                Log.i(TAG, "inside " + b.name);
            }
        }
        floors.setVisibility(building == null ? View.GONE : View.VISIBLE);
    }

    // ---- Low-emission zones ----------------------------------------------------

    private List<LowEmission.Vehicle> vehicles(int m) {
        String name = m == RoadGraph.CAR ? "car" : m == RoadGraph.MOTO ? "motorcycle" : "";
        List<LowEmission.Vehicle> out = new ArrayList<>();
        for (LowEmission.Vehicle v : lowEmission.vehicles) if (v.mode.equals(name)) out.add(v);
        return out;
    }

    /** The rider's own kind of vehicle, or null on foot or by bicycle. The first in the list is the usual one. */
    private LowEmission.Vehicle vehicle(int m) {
        List<LowEmission.Vehicle> list = vehicles(m);
        String id = getPreferences(MODE_PRIVATE).getString("vehicle_" + m, "");
        for (LowEmission.Vehicle v : list) if (v.id.equals(id)) return v;
        return list.isEmpty() ? null : list.get(0);
    }

    private List<LowEmission.Closed> closedZones(int m, double lat, double lon) {
        LowEmission.Vehicle v = vehicle(m);
        return v == null ? new ArrayList<>() : lowEmission.closed(v.id, System.currentTimeMillis(), lat, lon);
    }

    private void chooseVehicle(Runnable then) {
        int m = MODES[mode] == RoadGraph.CAR ? RoadGraph.CAR : RoadGraph.MOTO;
        List<LowEmission.Vehicle> list = vehicles(m);
        String[] names = new String[list.size()];
        for (int i = 0; i < names.length; i++) names[i] = list.get(i).name;
        new MaterialAlertDialogBuilder(this).setTitle("Xe của bạn")
                .setSingleChoiceItems(names, list.indexOf(vehicle(m)), (d, i) -> {
                    getPreferences(MODE_PRIVATE).edit().putString("vehicle_" + m, list.get(i).id).apply();
                    Log.i(TAG, "vehicle " + list.get(i).id);
                    d.dismiss();
                    then.run();
                }).setNegativeButton("Hủy", null).show();
    }

    private void showZones() {
        if (lowEmission == null || map == null) return;
        hideKeyboard();
        follow = false;
        LatLngBounds.Builder b = new LatLngBounds.Builder();
        for (LowEmission.Zone z : lowEmission.zones) {
            if (z.id.equals("3")) for (int i = 0; i < z.lat.length; i++) b.include(new LatLng(z.lat[i], z.lon[i]));
        }
        map.animateCamera(CameraUpdateFactory.newLatLngBounds(b.build(), dp(30), dp(90), dp(70), dp(260)));
        LowEmission.Vehicle v = vehicle(MODES[mode] == RoadGraph.CAR ? RoadGraph.CAR : RoadGraph.MOTO);
        new MaterialAlertDialogBuilder(this).setTitle("Vùng phát thải thấp Hà Nội")
                .setMessage(getString(R.string.zone_rules, v == null ? "" : v.name))
                .setPositiveButton("Đổi loại xe", (d, w) -> chooseVehicle(this::showZones))
                .setNegativeButton("Đóng", null).show();
    }

    // ---- Routes and driving --------------------------------------------------

    private void planRoute() { planRoute(null); }

    private void planRoute(Runnable then) {
        if (place == null || router == null) return;
        int ticket = ++routeTicket;
        double[] from = start != null ? new double[]{start.lat, start.lon} : here != null ? near() : new double[]{center.getLatitude(), center.getLongitude()};
        double lat = place.lat, lon = place.lon;
        // Going back to a way of travelling already worked out must not search again.
        String key = String.format(Locale.ROOT, "%.3f %.3f %.5f %.5f", from[0], from[1], lat, lon);
        if (then != null || !key.equals(tripKey)) {
            tripKey = key;
            Arrays.fill(routes, null);
            Arrays.fill(tried, false);
            trips = new ArrayList<>();
        }
        ((TextView) findViewById(R.id.tripFrom)).setText((start == null ? myPlace() : start).name);
        ((TextView) findViewById(R.id.tripTo)).setText(place.name);
        findViewById(R.id.tripFrom).setContentDescription("Điểm đi: " + (start == null ? myPlace() : start).name);
        findViewById(R.id.tripTo).setContentDescription("Điểm đến: " + place.name);
        boolean bus = MODES[mode] == BUS;
        LowEmission.Vehicle v = vehicle(MODES[mode]);
        findViewById(R.id.vehicle).setVisibility(v == null ? View.GONE : View.VISIBLE);
        if (v != null) this.<TextView>findViewById(R.id.vehicleName).setText(v.name);
        findViewById(R.id.busPanel).setVisibility(bus ? View.VISIBLE : View.GONE);
        findViewById(R.id.routeActions).setVisibility(bus ? View.GONE : View.VISIBLE);
        route = null;
        layers.route(null);
        layers.trip(null);
        tripCards.removeAllViews();
        findViewById(R.id.startNav).setEnabled(false);
        findViewById(R.id.startDemo).setEnabled(false);
        findViewById(R.id.routeSummary).setVisibility(View.VISIBLE);
        findViewById(R.id.routeDetail).setVisibility(View.GONE);
        findViewById(R.id.tagScroll).setVisibility(View.GONE);
        this.<TextView>findViewById(R.id.routeMore).setText("");
        ((TextView) findViewById(R.id.routeSummary)).setText("Đang tìm đường…");
        show(Screen.ROUTE);
        showTimes();
        List<Integer> order = new ArrayList<>();
        order.add(mode);
        if (then == null && Geo.distance(from[0], from[1], lat, lon) < ALL_MODES_WITHIN) for (int i = 0; i < MODES.length; i++) if (i != mode) order.add(i);
        for (int i : order) {
            boolean main = i == mode;
            if (tried[i]) {
                if (main) showMode(then);
                continue;
            }
            if (MODES[i] == BUS) {
                int clock = clock();
                boolean less = ((LinearLayout) findViewById(R.id.busOptions)).getChildAt(1).isSelected();
                worker.execute(() -> {
                    if (ticket != routeTicket) return;
                    long t = SystemClock.elapsedRealtime();
                    List<Transit.Trip> found = transit.plan(from[0], from[1], lat, lon, clock, less);
                    for (Transit.Trip x : found) onStreets(x);
                    found.sort((x, y) -> Double.compare(x.minutes, y.minutes));
                    Log.i(TAG, "bus " + found.size() + " trips in " + (SystemClock.elapsedRealtime() - t) + " ms");
                    ui.post(() -> {
                        if (ticket != routeTicket) return;
                        trips = found;
                        chosenTrip = 0;
                        done(i, main, then);
                    });
                });
                continue;
            }
            int m = MODES[i];
            List<LowEmission.Closed> closed = closedZones(m, from[0], from[1]);
            worker.execute(() -> {
                if (ticket != routeTicket) return;
                long t = SystemClock.elapsedRealtime();
                router.setClosed(closed);
                Route r = router.route(from[0], from[1], Double.NaN, lat, lon, m);
                Log.i(TAG, (main ? "route " : "also " + m + ": ") + (r == null ? "none" : Math.round(r.length) + " m") + " in " + (SystemClock.elapsedRealtime() - t) + " ms");
                ui.post(() -> {
                    if (ticket != routeTicket) return;
                    routes[i] = r;
                    done(i, main, then);
                });
            });
        }
    }

    private void done(int i, boolean main, Runnable then) {
        tried[i] = true;
        showTimes();
        if (main) showMode(then);
    }

    private void showMode(Runnable then) {
        if (MODES[mode] == BUS) {
            showTrips();
            return;
        }
        showRoute(routes[mode]);
        if (route != null && then != null) then.run();
    }

    /** The time below each way of travelling. */
    private void showTimes() {
        for (int i = 0; i < MODES.length; i++) {
            modes.getChildAt(i).setSelected(i == mode);
            TextView t = (TextView) ((ViewGroup) modes.getChildAt(i)).getChildAt(1);
            double min = MODES[i] == BUS ? (trips.isEmpty() ? 0 : trips.get(0).minutes) : routes[i] == null ? 0 : routes[i].seconds / 60;
            t.setText(min == 0 ? (tried[i] ? "không có" : "–") : shortTime(min));
            modes.getChildAt(i).setContentDescription(MODE_NAMES[i] + ", " + t.getText());
        }
    }

    private static String shortTime(double minutes) {
        long m = Math.max(1, Math.round(minutes));
        return m < 60 ? m + " ph" : m / 60 + "g " + m % 60 + "ph";
    }

    // ---- Bus and metro ---------------------------------------------------------------

    private static Calendar vietnamNow() { return Calendar.getInstance(java.util.TimeZone.getTimeZone("Asia/Ho_Chi_Minh")); }

    private int clock() {
        if (leaveAt >= 0) return leaveAt;
        Calendar c = vietnamNow();
        return c.get(Calendar.HOUR_OF_DAY) * 60 + c.get(Calendar.MINUTE);
    }

    private static String clockText(double minutes) {
        long m = Math.round(minutes) % 1440;
        return String.format(Locale.ROOT, "%d:%02d", m / 60, m % 60);
    }

    private void showTime() {
        ((TextView) ((LinearLayout) findViewById(R.id.busOptions)).getChildAt(0)).setText(leaveAt < 0 ? "Đi bây giờ" : "Đi lúc " + clockText(leaveAt));
    }

    private void chooseTime() {
        int c = clock();
        android.app.TimePickerDialog d = new android.app.TimePickerDialog(this, (v, h, m) -> leave(h * 60 + m), c / 60, c % 60, true);
        d.setButton(android.content.DialogInterface.BUTTON_NEUTRAL, "Bây giờ", (x, w) -> leave(-1));
        d.show();
    }

    private void leave(int minutes) {
        leaveAt = minutes;
        showTime();
        tripKey = "";
        planRoute();
    }

    /** Walks follow real streets. Runs on the worker, like every use of the router. */
    private void onStreets(Transit.Trip t) {
        for (Transit.Leg g : t.legs) {
            if (!g.walk || g.metres < 60) continue;
            Route r = router.route(g.lat[0], g.lon[0], Double.NaN, g.lat[1], g.lon[1], RoadGraph.FOOT);
            if (r == null || r.length > g.metres * 3 + 150) continue;  // the map lacks a path there
            int n = r.lat.length;
            double[] y = new double[n + 2], x = new double[n + 2];
            y[0] = g.lat[0];
            x[0] = g.lon[0];
            y[n + 1] = g.lat[1];
            x[n + 1] = g.lon[1];
            System.arraycopy(r.lat, 0, y, 1, n);
            System.arraycopy(r.lon, 0, x, 1, n);
            double metres = r.length + Geo.distance(y[0], x[0], y[1], x[1]) + Geo.distance(y[n], x[n], y[n + 1], x[n + 1]);
            t.minutes += metres / 75 - g.minutes;
            g.minutes = metres / 75;
            g.metres = metres;
            g.lat = y;
            g.lon = x;
        }
    }

    private Transit.Trip shownTrip() {
        return screen == Screen.ROUTE && MODES[mode] == BUS && chosenTrip < trips.size() ? trips.get(chosenTrip) : null;
    }

    private void showTrips() {
        tripCards.removeAllViews();
        TextView main = findViewById(R.id.routeSummary);
        main.setVisibility(trips.isEmpty() ? View.VISIBLE : View.GONE);
        findViewById(R.id.busNote).setVisibility(trips.isEmpty() ? View.GONE : View.VISIBLE);
        if (trips.isEmpty()) {
            main.setText("Không có tuyến phù hợp");
            TextView sub = findViewById(R.id.routeDetail);
            sub.setVisibility(View.VISIBLE);
            sub.setText("Có thể đã hết giờ chạy, hoặc không có trạm nào trong khoảng đi bộ. Thử đổi giờ đi.");
            return;
        }
        for (int i = 0; i < trips.size(); i++) {
            int k = i;
            View card = card(trips.get(i));
            look.tap(card, v -> chooseTrip(k));
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            p.setMarginEnd(dp(8));
            tripCards.addView(card, p);
        }
        findViewById(R.id.tripScroll).scrollTo(0, 0);
        chooseTrip(0);
    }

    private void chooseTrip(int k) {
        chosenTrip = k;
        Transit.Trip t = trips.get(k);
        for (int i = 0; i < tripCards.getChildCount(); i++) tripCards.getChildAt(i).setSelected(i == k);
        layers.trip(t);
        steps(t);
        fit(t);
    }

    private View card(Transit.Trip t) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackgroundResource(R.drawable.trip_card);
        box.setPadding(dp(14), dp(10), dp(14), dp(12));
        box.setMinimumWidth(dp(190));
        TextView time = new TextView(this);
        time.setText(getString(R.string.trip_time, duration(t.minutes * 60), clockText(clock() + t.minutes)));
        time.setTextSize(18);
        time.setTypeface(null, android.graphics.Typeface.BOLD);
        time.setTextColor(getColor(R.color.ink));
        box.addView(time);
        TextView about = new TextView(this);
        about.setText(t.changes == 0 ? getString(R.string.trip_direct, fare(t)) : getString(R.string.trip_changes, fare(t), t.changes));
        about.setTextSize(14);
        about.setSingleLine(true);  // every card equally high
        about.setTextColor(getColor(R.color.muted));
        box.addView(about);
        LinearLayout bar = new LinearLayout(this);
        for (Transit.Leg g : t.legs) {
            if (g.walk && g.minutes < 1.5 && t.legs.size() > 3) continue;
            TextView x = new TextView(this);
            x.setText(g.walk ? Math.max(1, Math.round(g.minutes)) + "'" : String.join(" ", g.refs.subList(0, Math.min(3, g.refs.size()))));
            x.setTextSize(14);
            if (g.walk) {
                x.setCompoundDrawablesRelative(look.drawable(R.drawable.ic_walk, 16), null, null, null);
                x.setContentDescription("Đi bộ " + Math.max(1, Math.round(g.minutes)) + " phút");
            }
            x.setGravity(android.view.Gravity.CENTER);
            x.setTextColor(g.walk ? getColor(R.color.ink) : inkOn(MapLayers.colour(g)));
            x.setPadding(dp(9), 0, dp(9), 0);
            android.graphics.drawable.GradientDrawable d = new android.graphics.drawable.GradientDrawable();
            d.setCornerRadius(dp(8));
            d.setColor(g.walk ? getColor(R.color.field) : MapLayers.colour(g));
            x.setBackground(d);
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(30));
            p.setMarginEnd(dp(4));
            bar.addView(x, p);
        }
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(8);
        box.addView(bar, p);
        return box;
    }

    private static String fare(Transit.Trip t) { return t.fare > 0 ? String.format(Locale.ROOT, "%,d đ", t.fare).replace(',', '.') : "chưa rõ giá"; }

    /** The trip step by step, below the cards. */
    private void steps(Transit.Trip t) {
        LinearLayout box = findViewById(R.id.steps);
        box.removeAllViews();
        double at = clock();
        for (Transit.Leg g : t.legs) {
            if (g.walk) {
                step(box, R.drawable.ic_walk, getColor(R.color.field), "Đi bộ " + distance(g.metres), duration(g.minutes * 60));
            } else {
                String more = "Lên: " + g.board + "\nXuống: " + g.alight + " (" + g.stops + " trạm, " + duration(g.minutes * 60) + ")";
                if (g.every > 0) more += "\n" + g.refs.get(0) + " chạy khoảng " + g.every + " phút một chuyến, chuyến cuối rời bến " + clockText(g.last);
                step(box, g.metro ? R.drawable.ic_train : R.drawable.ic_bus, MapLayers.colour(g), (g.metro ? "Metro " : "Xe ") + String.join(" hoặc ", g.refs) + ", khoảng " + clockText(at + g.wait), more);
            }
            at += g.minutes + g.wait;
        }
        step(box, R.drawable.ic_flag, getColor(R.color.goal), "Đến nơi khoảng " + clockText(at), "");
    }

    private void step(LinearLayout box, int icon, int back, String title, String more) {
        LinearLayout row = look.row();
        row.setGravity(android.view.Gravity.TOP);
        row.setPadding(0, dp(6), 0, dp(6));
        ImageView i = look.icon(icon, R.color.ink, 36);
        i.setImageTintList(android.content.res.ColorStateList.valueOf(back == getColor(R.color.field) ? getColor(R.color.ink) : inkOn(back)));
        i.setPadding(dp(8), dp(8), dp(8), dp(8));
        i.setBackgroundResource(R.drawable.disc);
        i.setBackgroundTintList(android.content.res.ColorStateList.valueOf(back));
        ((LinearLayout.LayoutParams) i.getLayoutParams()).setMarginEnd(dp(12));
        row.addView(i);
        LinearLayout words = look.column();
        words.addView(look.text(title, 16, R.color.ink, true));
        if (!more.isEmpty()) {
            TextView m = look.text(more, 14, R.color.muted, false);
            m.setLineSpacing(dp(2), 1);
            words.addView(m);
        }
        row.addView(look.wide(words));
        box.addView(row);
    }

    private void fit(Transit.Trip t) {
        LatLngBounds.Builder b = new LatLngBounds.Builder();
        for (Transit.Leg g : t.legs) for (int i = 0; i < g.lat.length; i++) b.include(new LatLng(g.lat[i], g.lon[i]));
        fit(b);
    }

    /** Shows this whole area in the part of the map the panels leave free. */
    private void fit(LatLngBounds.Builder b) {
        follow = false;
        LatLngBounds area = b.build();
        View bottom = findViewById(R.id.sheet), top = findViewById(R.id.tripPanel);
        bottom.post(() -> {
            if (map == null || isDestroyed()) return;
            int below = Math.min(bottom.getHeight() + dp(40), mapView.getHeight() * 6 / 10);
            CameraPosition flat = map.getCameraForLatLngBounds(area, new int[]{dp(40), top.getHeight() + dp(80), dp(70), below}, 0, 0);
            if (flat != null) map.animateCamera(CameraUpdateFactory.newCameraPosition(flat));
        });
    }

    private void showRoute(Route r) {
        route = r;
        layers.route(r);
        TextView main = findViewById(R.id.routeSummary), sub = findViewById(R.id.routeDetail);
        LinearLayout tags = findViewById(R.id.routeTags);
        tags.removeAllViews();
        findViewById(R.id.tagScroll).setVisibility(View.GONE);
        this.<TextView>findViewById(R.id.routeMore).setText("");
        sub.setVisibility(r == null ? View.VISIBLE : View.GONE);
        findViewById(R.id.startNav).setEnabled(r != null);
        findViewById(R.id.startDemo).setEnabled(r != null);
        if (r == null) {
            main.setText("Không tìm được đường");
            sub.setText("Thử chọn phương tiện khác hoặc một điểm gần đường hơn. " + getString(R.string.covers));
            return;
        }
        int cameras = 0, lights = 0, signs = 0;
        StringBuilder zones = new StringBuilder();
        for (Hazard h : r.hazards) {
            if ((h.kind == Hazard.CAMERA && h.value > 0) || h.kind == Hazard.SPEED_CAMERA) cameras++;
            else if (h.kind == Hazard.SIGNAL) lights++;
            else if (h.kind == Hazard.SIGN) signs++;
            else if (h.kind == Hazard.ZONE) zones.append(zones.length() == 0 ? "" : "\n").append("Tuyến phải vào ").append(h.note);
        }
        main.setText(duration(r.seconds));
        this.<TextView>findViewById(R.id.routeMore).setText(distance(r.length) + ", đến lúc " + arrival(r.seconds));
        sub.setVisibility(zones.length() == 0 ? View.GONE : View.VISIBLE);
        sub.setText(zones);
        for (Object[] t : new Object[][]{{cameras, R.drawable.ic_camera, " camera"}, {lights, R.drawable.ic_signal, " đèn"}, {signs, R.drawable.ic_forbidden, " cấm rẽ"}}) {
            if ((int) t[0] > 0) tags.addView(look.label((int) t[1], t[0] + (String) t[2], 14, R.drawable.tag, R.color.ink, 32));
        }
        findViewById(R.id.tagScroll).setVisibility(tags.getChildCount() == 0 ? View.GONE : View.VISIBLE);
        LatLngBounds.Builder b = new LatLngBounds.Builder();
        for (int i = 0; i < r.lat.length; i++) b.include(new LatLng(r.lat[i], r.lon[i]));
        b.include(new LatLng(r.lat[0] + 0.0005, r.lon[0] + 0.0005));
        fit(b);
    }

    private void startDrive(boolean asDemo) {
        if (route == null) return;
        if (!vietnamese && !voice.muted) toast("Giọng đọc không chạy được trên máy này nên app chỉ kêu bíp.");
        navigator = new Navigator(route);
        freeDrive = null;
        demo = asDemo;
        demoAt = 0;
        follow = true;
        rerouting = false;
        show(Screen.DRIVE);
        if (!demo) record();
        voice.say(Collections.singletonList(route.maneuvers.get(0).text));
        if (demo) ui.post(demoStep);
        else if (here != null) drive(here.getLatitude(), here.getLongitude(), here.getAccuracy(), speed(here), course(here));
    }

    private void startFreeDrive() {
        if (pack == null) return;
        if (!vietnamese && !voice.muted) toast("Giọng đọc không chạy được trên máy này nên app chỉ kêu bíp.");
        hideKeyboard();
        showResults(new ArrayList<>());
        navigator = null;
        route = null;
        demo = false;
        freeDrive = new FreeDrive(pack.graph, reports.items, MODES[mode] == RoadGraph.CAR ? RoadGraph.CAR : RoadGraph.MOTO);
        zonesAt = 0;
        follow = true;
        show(Screen.DRIVE);
        record();
        driveMain.setText("Cảnh báo khi lái");
        driveSub.setText(here == null ? "Đang chờ GPS…" : "Không cần chọn điểm đến");
        speedText.setText("–");
        limitView.show(0, false);
        tooFast(false);
        if (here != null) drive(here.getLatitude(), here.getLongitude(), here.getAccuracy(), speed(here), course(here));
    }

    // ---- The record of trips ---------------------------------------------------

    private void record() {
        TrackService.driving(true);
        recording = history.begin(MODES[mode] == BUS ? RoadGraph.MOTO : MODES[mode]);
        movedAt = SystemClock.elapsedRealtime();
        DriveService.start(this);
        SharedPreferences prefs = getPreferences(MODE_PRIVATE);
        if (android.os.Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED && !prefs.getBoolean("askedNotify", false)) {
            prefs.edit().putBoolean("askedNotify", true).apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    private void remember(Location l, double kmh) {
        if (recording == null) return;
        long clock = l.getElapsedRealtimeNanos() / 1_000_000, before = recording.meter.keptMs;
        try {
            history.add(recording, l.getLatitude(), l.getLongitude(), l.getAccuracy(), kmh, System.currentTimeMillis(), clock, pack.graph::roadAt);
        } catch (android.database.SQLException e) {  // a full phone must not stop the warnings
            Log.e(TAG, "history", e);
        }
        if (recording.meter.keptMs != before) movedAt = SystemClock.elapsedRealtime();
    }

    /** @param at the name of the place reached, or null */
    private void endRecord(String at) {
        History.Trip t = recording;
        recording = null;
        if (t != null) TrackService.driving(false);
        if (t == null || t.id == 0) return;
        history.end(t);
        try {
            if (at != null && t.metres >= History.SHORTEST_M) history.name(t.id, at);
        } catch (android.database.SQLException e) {
            Log.e(TAG, "history", e);
        }
        tidyHistory();
        Log.i(TAG, "trip " + Math.round(t.metres) + " m, moving " + Math.round(t.moving) + " s, top " + Math.round(t.top));
        if (visible && t.metres >= History.SHORTEST_M) toast("Đã lưu chuyến đi " + distance(t.metres) + " vào Lịch sử");
    }

    private void tidyHistory() {
        try {
            history.close(pack.graph::roadAt);
        } catch (android.database.SQLException e) {
            Log.e(TAG, "history", e);
        }
    }

    // ---- Recording by itself, in the background (TrackService) ---------------------

    /** Answered once. Later it is a switch in "Lịch sử". */
    private void offerAuto() {
        if (!TrackService.ask(this)) return;
        new MaterialAlertDialogBuilder(this).setTitle("Tự ghi đường đi?")
                .setMessage(getString(R.string.app_name) + " chạy ngầm và tự lưu đường bạn đi, cả khi không mở app. Dữ liệu chỉ nằm trên máy này. Bật tắt lúc nào cũng được trong mục Lịch sử.")
                .setPositiveButton("Bật", (d, w) -> {
                    TrackService.answered(this);
                    askAuto();
                })
                .setNegativeButton("Để sau", (d, w) -> TrackService.answered(this))
                .setOnCancelListener(d -> TrackService.answered(this)).show();
    }

    private void askAuto() {
        List<String> need = new ArrayList<>(Arrays.asList(locationPermissions()));
        if (android.os.Build.VERSION.SDK_INT >= 33) need.add(Manifest.permission.POST_NOTIFICATIONS);
        afterPermission = () -> {
            if (!TrackService.precise(this)) {
                toast("Tự ghi đường đi cần quyền vị trí chính xác.");
                return;
            }
            TrackService.set(this, true);
            if (TrackService.always(this)) toast("Đã bật tự ghi đường đi."); else askAlways();
        };
        permission.launch(need.toArray(new String[0]));
    }

    /** Android wants this asked by itself, after the ordinary location permission. */
    private void askAlways() {
        if (android.os.Build.VERSION.SDK_INT < 29) return;
        new MaterialAlertDialogBuilder(this).setTitle("Chọn Luôn cho phép")
                .setMessage("Ở màn hình tiếp theo, hãy chọn “Luôn cho phép” cho vị trí. Nhờ đó app tự ghi lại được sau khi máy khởi động lại.\n\nVới máy Xiaomi, bạn cũng nên bật Tự khởi chạy và đặt pin của " + getString(R.string.app_name) + " thành Không hạn chế, nếu không hệ thống có thể tắt việc ghi.")
                .setPositiveButton("Tiếp tục", (d, w) -> {
                    askedAlwaysAt = SystemClock.elapsedRealtime();
                    requestPermissions(new String[]{Manifest.permission.ACCESS_BACKGROUND_LOCATION}, 2);
                })
                .setNegativeButton("Để sau", null).show();
    }

    @Override
    public void onRequestPermissionsResult(int code, @NonNull String[] names, @NonNull int[] results) {
        super.onRequestPermissionsResult(code, names, results);
        // After two refusals Android answers at once and shows nothing, so open the page where it can still be set.
        if (code == 2 && !TrackService.always(this) && SystemClock.elapsedRealtime() - askedAlwaysAt < 700) appSettings();
    }

    private void appSettings() {
        startActivity(new android.content.Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS, android.net.Uri.fromParts("package", getPackageName(), null)));
    }

    private void showTrack(List<History.Trip> trips) {
        worker.execute(() -> {
            for (History.Trip t : trips) history.loadLine(t);
            ui.post(() -> {
                if (layers == null || screen == Screen.DRIVE) return;
                show(Screen.TRACK);
                track = trips;
                layers.track(trips);
                History.Trip t = trips.get(0);
                boolean one = trips.size() == 1;
                this.<TextView>findViewById(R.id.trackMain).setText(HistoryPanel.day(t.began) + (one ? "\n" + HistoryPanel.clock(t.began) + " đến " + HistoryPanel.clock(t.ended) + ", " + lower(modeName(t.mode)) : ""));
                this.<TextView>findViewById(R.id.trackSub).setText(one ? HistoryPanel.ends(t) + "\n" + HistoryPanel.numbers(t) : HistoryPanel.total(trips));
                findViewById(R.id.deleteTrack).setVisibility(one ? View.VISIBLE : View.GONE);
                LatLngBounds.Builder b = new LatLngBounds.Builder();
                int points = 0;
                for (History.Trip x : trips) {
                    points += x.lat.length;
                    for (int i = 0; i < x.lat.length; i++) b.include(new LatLng(x.lat[i], x.lon[i]));
                }
                Log.i(TAG, "history shows " + trips.size() + " trips, " + points + " points");
                if (points == 0) return;
                b.include(new LatLng(t.lat[0] + 0.001, t.lon[0] + 0.001));
                fit(b);
            });
        });
    }

    private void deleteTrack() {
        if (track == null || track.size() != 1) return;
        History.Trip t = track.get(0);
        if (history.isLive(t.id)) {
            toast("Chuyến này đang được ghi. Bạn xóa được khi nó kết thúc.");
            return;
        }
        new MaterialAlertDialogBuilder(this).setMessage("Xóa chuyến lúc " + HistoryPanel.clock(t.began) + " khỏi lịch sử? Không lấy lại được.")
                .setPositiveButton("Xóa", (d, w) -> {
                    history.delete(t.id);
                    back();
                }).setNegativeButton("Hủy", null).show();
    }

    private void tooFast(boolean on) {
        findViewById(R.id.speedBox).setBackgroundTintList(on ? look.colour(R.color.danger) : null);
        speedText.setTextColor(on ? android.graphics.Color.WHITE : getColor(R.color.ink));
        this.<TextView>findViewById(R.id.speedUnit).setTextColor(on ? android.graphics.Color.WHITE : getColor(R.color.muted));
    }

    private void stopDrive() {
        ui.removeCallbacks(demoStep);
        endRecord(null);
        DriveService.stop(this);
        navigator = null;
        freeDrive = null;
        demo = false;
        voice.quiet();
        if (map != null) map.animateCamera(CameraUpdateFactory.tiltTo(tilted ? 45 : 0));
    }

    /** Drives the planned route at 40 km/h, shown three times faster, so it can be tried at home. */
    private final Runnable demoStep = new Runnable() {
        @Override public void run() {
            if (!demo || navigator == null) return;
            double[] p = navigator.route().pointAt(demoAt);
            demoAt += 40 / 3.6 * DEMO_STEP_MS / 1000.0 * 3;
            drive(p[0], p[1], 5, 40, p[2]);
            if (demo) ui.postDelayed(this, DEMO_STEP_MS);
        }
    };

    private long demoTime() { return demo ? (long) (demoAt / (40 / 3.6) * 1000) : SystemClock.elapsedRealtime(); }

    private void drive(double lat, double lon, double accuracy, double kmh, double course) {
        speedText.setText(String.valueOf(Math.round(kmh)));
        if (navigator == null) {
            if (freeDrive == null) return;
            if (SystemClock.elapsedRealtime() - zonesAt > 60_000 || zonesAt == 0) {  // the hours of a zone can begin while driving
                zonesAt = SystemClock.elapsedRealtime();
                freeDrive.setClosed(closedZones(MODES[mode] == RoadGraph.CAR ? RoadGraph.CAR : RoadGraph.MOTO, lat, lon));
            }
            FreeDrive.State s = freeDrive.update(lat, lon, course, kmh, SystemClock.elapsedRealtime());
            limitView.show(s.limit, s.limitPosted);
            tooFast(s.overspeed);
            if (recording != null && recording.metres >= History.SHORTEST_M) driveMain.setText(distance(recording.metres) + ", " + duration(recording.moving));
            driveSub.setText(s.road.isEmpty() ? "Đường chưa có tên" : s.road);
            showWarnings(s.ahead, 0);
            voice.say(s.say);
            for (String line : s.say) Log.i(TAG, "say " + line);
            if (s.beep) voice.beep();
            moveCamera(lat, lon, course);
            if (visible) layers.me(lat, lon, Double.isNaN(course) ? 0 : course);
            return;
        }
        Navigator.State s = navigator.update(lat, lon, accuracy, kmh, demoTime());
        turnIcon.show(s.next.turn);
        turnDistance.setText(s.arrived ? "Đã tới" : distance(s.nextIn));
        turnText.setText(s.next.text);
        laneView.show(s.lanes);
        laneText.setVisibility(s.lanes == null ? View.GONE : View.VISIBLE);
        if (s.lanes != null) laneText.setText(sentence(s.lanes.text()) + (s.lanes.mapped ? "" : " (ước đoán, hãy nhìn vạch kẻ)"));
        limitView.show(s.limit, s.limitPosted);
        tooFast(s.overspeed);
        driveMain.setText(duration(s.secondsLeft));
        driveSub.setText((demo ? "Chạy thử, " : "") + distance(s.remaining) + ", đến lúc " + arrival(s.secondsLeft));
        showWarnings(s.ahead, s.progress);
        voice.say(s.say);
        for (String line : s.say) Log.i(TAG, "say " + line);
        if (s.beep) voice.beep();
        if (visible) layers.me(s.lat, s.lon, s.bearing);
        moveCamera(s.lat, s.lon, s.bearing);
        if (s.arrived) {
            ui.removeCallbacks(demoStep);
            endRecord(place == null || place.kind.equals("here") ? null : place.name);
            demo = false;
        } else if (s.needsReroute && !rerouting && !demo) {
            reroute(lat, lon, kmh > 5 ? course : Double.NaN);
        }
    }

    private void reroute(double lat, double lon, double course) {
        rerouting = true;
        Navigator from = navigator;
        double[] end = {place.lat, place.lon};
        int m = MODES[mode];
        voice.say(Collections.singletonList("Đang tìm lại đường"));
        List<LowEmission.Closed> closed = closedZones(m, lat, lon);
        worker.execute(() -> {
            router.setClosed(closed);
            Route r = router.route(lat, lon, course, end[0], end[1], m);
            ui.post(() -> {
                // Wait a little before another try, so a rider in a car park is not spammed.
                ui.postDelayed(() -> rerouting = false, 8000);
                if (navigator != from || r == null) return;
                route = r;
                navigator = new Navigator(r);
                layers.route(r);
                Log.i(TAG, "rerouted " + Math.round(r.length) + " m");
            });
        });
    }

    /** The closest thing the rider must act on in full, up to three others small below it. */
    private void showWarnings(List<Hazard> ahead, double from) {
        Hazard main = null;
        List<Hazard> more = new ArrayList<>();
        for (Hazard h : ahead) {
            if (h.at < from || (h.kind == Hazard.CAMERA && h.value == 0)) continue;
            if (main == null && h.spoken()) main = h;
            else if (more.size() < 3) more.add(h);
        }
        hazardCard.setVisibility(main == null ? View.GONE : View.VISIBLE);
        if (main != null) {
            ImageView icon = findViewById(R.id.hazardIcon);
            icon.setImageResource(Icons.of(main));
            icon.setBackgroundTintList(look.colour(Icons.colour(main)));
            this.<TextView>findViewById(R.id.hazardTitle).setText(main.title());
            this.<TextView>findViewById(R.id.hazardDistance).setText(distance(main.at - from));
        }
        while (hazardMore.getChildCount() > more.size()) hazardMore.removeViewAt(hazardMore.getChildCount() - 1);
        for (int i = 0; i < more.size(); i++) {
            Hazard h = more.get(i);
            TextView t = (TextView) hazardMore.getChildAt(i);
            if (t == null) {
                t = look.label(Icons.of(h), "", 15, R.drawable.button, R.color.ink, 36);
                t.setElevation(dp(3));
                hazardMore.addView(t);
            } else if (!Integer.valueOf(h.kind).equals(t.getTag())) {
                t.setCompoundDrawablesRelative(look.drawable(Icons.of(h), 19), null, null, null);
            }
            t.setTag(h.kind);
            t.setText(distance(h.at - from));
            t.setContentDescription(h.title() + ", " + distance(h.at - from));
        }
    }

    private void moveCamera(double lat, double lon, double bearing) {
        if (map == null || !follow || !visible) return;
        CameraPosition.Builder c = new CameraPosition.Builder(map.getCameraPosition()).target(new LatLng(lat, lon)).zoom(17.3).tilt(tilted ? 55 : 0);
        if (!Double.isNaN(bearing)) c.bearing(bearing);
        // Keep the vehicle in the lower part, so more of the road ahead is visible.
        c.padding(0, mapView.getHeight() * 0.35, 0, 0);
        map.easeCamera(CameraUpdateFactory.newCameraPosition(c.build()), demo ? DEMO_STEP_MS : 900, false);
    }

    // ---- The rider's own points ------------------------------------------------

    private void report() {
        if (pack == null) return;
        boolean driving = screen == Screen.DRIVE && here != null && !demo;
        LatLng c = map == null || map.getCameraPosition().target == null ? center : map.getCameraPosition().target;
        double lat = driving ? here.getLatitude() : c.getLatitude(), lon = driving ? here.getLongitude() : c.getLongitude();
        String[] names = new String[Reports.TYPES.length];
        for (int i = 0; i < names.length; i++) names[i] = (String) Reports.TYPES[i][0];
        int[] icons = new int[names.length];
        for (int i = 0; i < names.length; i++) icons[i] = Icons.of(new Hazard((int) Reports.TYPES[i][1], (int) Reports.TYPES[i][2], (String) Reports.TYPES[i][3], 0, 0));
        look.menu(driving ? "Báo tại vị trí của bạn" : "Thêm vào giữa bản đồ", icons, names, i -> {
            try {
                reports.add(i, lat, lon);
                reportsChanged();
                toast("Đã lưu trên máy này. Xem hoặc xóa trong bảng Bản đồ.");
            } catch (IOException e) {
                toast("Không lưu được: " + e.getMessage());
            }
        });
    }

    private void manageReports() {
        if (reports.items.isEmpty()) {
            toast("Bạn chưa thêm điểm nào");
            return;
        }
        String[] rows = new String[reports.items.size()];
        int[] icons = new int[rows.length];
        for (int i = 0; i < rows.length; i++) {
            Hazard h = reports.items.get(i);
            String road = pack.graph.roadAt(h.lat, h.lon);
            rows[i] = h.title() + (road.isEmpty() ? "" : ", " + road);
            icons[i] = Icons.of(h);
        }
        look.menu("Chọn điểm để xóa", icons, rows, i -> new MaterialAlertDialogBuilder(this)
                .setMessage("Xóa " + rows[i] + "?")
                .setPositiveButton("Xóa", (d2, w) -> {
                    try {
                        reports.remove(i);
                        reportsChanged();
                    } catch (IOException e) {
                        toast("Không xóa được: " + e.getMessage());
                    }
                }).setNegativeButton("Hủy", null).show());
    }

    private void reportsChanged() {
        List<Hazard> copy = new ArrayList<>(reports.items);
        worker.execute(() -> router.setReports(copy));
        if (freeDrive != null) freeDrive = new FreeDrive(pack.graph, copy, MODES[mode] == RoadGraph.CAR ? RoadGraph.CAR : RoadGraph.MOTO);
        zonesAt = 0;
        drawHazards();
    }

    // ---- Location --------------------------------------------------------------

    private static String[] locationPermissions() {
        return new String[]{Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION};
    }

    private boolean allowed() {
        for (String p : locationPermissions()) if (checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED) return true;
        return false;
    }

    private void withLocation(Runnable action) {
        if (allowed()) {
            startGps();
            action.run();
        } else {
            afterPermission = action;
            permission.launch(locationPermissions());
        }
    }

    @SuppressLint("MissingPermission")  // allowed() is checked by every caller
    private void startGps() {
        if (gpsOn || !allowed()) return;
        boolean any = false;
        for (String p : new String[]{LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) {
            try {
                if (!locations.getAllProviders().contains(p)) continue;
                Location last = locations.getLastKnownLocation(p);
                if (last != null && here == null && System.currentTimeMillis() - last.getTime() < 120_000) onLocationChanged(last);
                locations.requestLocationUpdates(p, 1000, 0, this, Looper.getMainLooper());
                any = true;
            } catch (SecurityException | IllegalArgumentException e) {
                Log.w(TAG, p, e);  // approximate location only: the network source still works
            }
        }
        gpsOn = any;
    }

    @Override
    public void onLocationChanged(@NonNull Location l) {
        // A coarse network fix must not replace a recent GPS fix.
        if (here != null && LocationManager.NETWORK_PROVIDER.equals(l.getProvider()) && LocationManager.GPS_PROVIDER.equals(here.getProvider())
                && l.getElapsedRealtimeNanos() - here.getElapsedRealtimeNanos() < 10_000_000_000L) return;
        if (here == null) Log.i(TAG, "first position");
        Location before = here;
        here = l;
        if (layers == null || demo) return;
        if (screen == Screen.DRIVE) {
            double kmh = l.hasSpeed() || before == null ? speed(l) : TripMeter.speed(before.getLatitude(), before.getLongitude(), before.getAccuracy(), before.getElapsedRealtimeNanos() / 1_000_000,
                    l.getLatitude(), l.getLongitude(), l.getAccuracy(), l.getElapsedRealtimeNanos() / 1_000_000);
            remember(l, kmh);
            drive(l.getLatitude(), l.getLongitude(), l.getAccuracy(), kmh, course(l));
            if (!visible && SystemClock.elapsedRealtime() - movedAt > IDLE_MS) {  // forgotten in a pocket: spare the battery
                stopDrive();
                route = null;
                layers.route(null);
                show(place == null ? Screen.BROWSE : Screen.PLACE);
                stopGps();
            }
            return;
        }
        layers.me(l.getLatitude(), l.getLongitude(), l.hasBearing() ? l.getBearing() : 0);
        if (!centred || follow) {
            // Outside the area of this edition the camera stays where it is.
            boolean inside = l.getLatitude() > area[0] && l.getLatitude() < area[2] && l.getLongitude() > area[1] && l.getLongitude() < area[3];
            if (inside && screen == Screen.BROWSE) map.easeCamera(CameraUpdateFactory.newLatLng(new LatLng(l.getLatitude(), l.getLongitude())), 600);
            centred = true;
        }
    }

    @Override public void onProviderEnabled(@NonNull String provider) { }
    @Override public void onProviderDisabled(@NonNull String provider) { }

    private static double speed(Location l) { return l.hasSpeed() ? l.getSpeed() * 3.6 : 0; }
    private static double course(Location l) { return l.hasBearing() ? l.getBearing() : Double.NaN; }

    // ---- Small helpers -----------------------------------------------------------

    private double[] numbers(int id) { return Arrays.stream(getString(id).split(",")).mapToDouble(Double::parseDouble).toArray(); }
    private int dp(float v) { return Math.round(v * getResources().getDisplayMetrics().density); }
    private void toast(String s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }

    private void hideKeyboard() {
        searchText.clearFocus();
        ((InputMethodManager) getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(searchText.getWindowToken(), 0);
    }

    private static String sentence(String s) { return s.substring(0, 1).toUpperCase(Locale.ROOT) + s.substring(1); }

    static String lower(String s) { return s.isEmpty() ? s : s.substring(0, 1).toLowerCase(Locale.ROOT) + s.substring(1); }

    private static String arrival(double seconds) {
        return new java.text.SimpleDateFormat("HH:mm", Locale.ROOT).format(new java.util.Date(System.currentTimeMillis() + (long) (seconds * 1000)));
    }

    /** Black or white, whichever can be read on this colour. */
    private static int inkOn(int back) { return androidx.core.graphics.ColorUtils.calculateLuminance(back) > 0.3 ? 0xFF122033 : 0xFFFFFFFF; }

    static int icon(int m) {
        for (int i = 0; i < MODES.length; i++) if (MODES[i] == m) return MODE_ICONS[i];
        return R.drawable.ic_history;
    }

    static String modeName(int m) {
        for (int i = 0; i < MODES.length; i++) if (MODES[i] == m) return MODE_NAMES[i];
        return m == History.AUTO ? "Tự ghi" : "";
    }

    static String distance(double m) {
        if (m >= 1000) return String.format(Locale.ROOT, "%.1f km", m / 1000).replace('.', ',');
        return (m < 20 ? Math.round(m) : Math.round(m / 10) * 10) + " m";
    }

    static String duration(double seconds) {
        long min = Math.max(1, Math.round(seconds / 60));
        return min < 60 ? min + " phút" : min / 60 + " giờ " + min % 60 + " phút";
    }

    @Override
    protected void onStart() {
        super.onStart();
        mapView.onStart();
        visible = true;
        if (layers != null && allowed()) startGps();
        TrackService.start(this);
    }

    private void stopGps() {
        locations.removeUpdates(this);
        gpsOn = false;
    }

    @Override protected void onResume() { super.onResume(); mapView.onResume(); }
    @Override protected void onPause() { mapView.onPause(); super.onPause(); }
    @Override public void onLowMemory() { super.onLowMemory(); mapView.onLowMemory(); }

    @Override
    protected void onStop() {
        mapView.onStop();
        visible = false;
        // While driving, GPS goes on with the screen off. DriveService holds the notification for it.
        if (screen != Screen.DRIVE || demo) stopGps();
        super.onStop();
    }

    @Override
    protected void onSaveInstanceState(@NonNull Bundle out) {
        super.onSaveInstanceState(out);
        mapView.onSaveInstanceState(out);
        CameraPosition c = map == null ? null : map.getCameraPosition();
        if (c != null && c.target != null) out.putDoubleArray("camera", new double[]{c.target.getLatitude(), c.target.getLongitude(), c.zoom, c.tilt, c.bearing});
    }

    @Override
    protected void onDestroy() {
        if (screen == Screen.DRIVE) {
            endRecord(null);
            DriveService.stop(this);
        }
        stopGps();
        ui.removeCallbacksAndMessages(null);
        worker.shutdown();
        voice.close();
        mapView.onDestroy();
        super.onDestroy();
    }
}
