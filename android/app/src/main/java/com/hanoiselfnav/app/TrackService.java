package com.hanoiselfnav.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.hardware.Sensor;
import android.hardware.SensorManager;
import android.hardware.TriggerEvent;
import android.hardware.TriggerEventListener;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;

import androidx.annotation.NonNull;
import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;

import com.hanoiselfnav.nav.AutoTrip;
import com.hanoiselfnav.nav.Geo;
import com.hanoiselfnav.nav.TripMeter;

/**
 * Records trips by itself, also when the app is closed. Off until the rider turns it on in "Lịch sử".
 * GPS runs only while the phone moves. At rest it waits for the motion sensor, another app's position, or a look every few minutes.
 * Nothing leaves the phone.
 */
public final class TrackService extends Service implements LocationListener {
    private static final String TAG = "HanoiNav", CHANNEL = "track", CHECK = "check", OFF = "off";
    private static final long GPS_MS = 2000, LOOK_WITH_SENSOR_MS = 15 * 60_000, LOOK_ALONE_MS = 5 * 60_000;

    private static TrackService running;
    /** The app records the drive itself for now. */
    private static boolean driving;

    private History history;
    private LocationManager locations;
    private SensorManager sensors;
    private Sensor motion;
    private History.Trip trip;
    private Location last;
    private long movedAt;
    private boolean awake;

    // ---- For the rest of the app -------------------------------------------------

    private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("track", MODE_PRIVATE); }
    static boolean isOn(Context c) { return prefs(c).getBoolean("on", false); }

    /** Whether the question to turn this on is still open. It is asked until answered: Android can restart the screen under it. */
    static boolean ask(Context c) { return !isOn(c) && !prefs(c).getBoolean("asked", false); }
    static void answered(Context c) { prefs(c).edit().putBoolean("asked", true).apply(); }

    static void set(Context c, boolean on) {
        prefs(c).edit().putBoolean("on", on).putBoolean("asked", true).apply();
        if (on) start(c); else c.stopService(new Intent(c, TrackService.class));
    }

    /** Call while the app is on screen. */
    static void start(Context c) {
        if (!isOn(c) || running != null || !precise(c)) return;
        try {
            c.startService(new Intent(c, TrackService.class));
        } catch (IllegalStateException e) {
            Log.w(TAG, "track service", e);
        }
    }

    static boolean precise(Context c) { return c.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED; }

    /** "Allow all the time". Android asks for it before a service may start by itself, such as after a restart. */
    static boolean always(Context c) {
        return Build.VERSION.SDK_INT < 29 || c.checkSelfPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    /** A drive started in the app has its own record, so that nothing is counted twice. */
    static void driving(boolean on) {
        if (driving == on) return;
        driving = on;
        if (running == null) return;
        if (on) running.rest(); else running.wake("drive ended");
    }

    /** After the phone restarts or the app is updated, and for the alarm. The alarm must not start the service again:
     *  a service started from the background without "allow all the time" loses its right to GPS. */
    public static final class Starter extends BroadcastReceiver {
        @Override
        public void onReceive(Context c, Intent i) {
            if (CHECK.equals(i.getAction())) {
                if (running != null) running.look();
                return;
            }
            if (!Intent.ACTION_BOOT_COMPLETED.equals(i.getAction()) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction())) return;
            if (!isOn(c) || running != null) return;
            if (!precise(c) || !always(c)) {
                remind(c);
                return;
            }
            try {
                c.startForegroundService(new Intent(c, TrackService.class));
            } catch (IllegalStateException e) {
                Log.w(TAG, "track service", e);
                remind(c);
            }
        }
    }

    // ---- The service -------------------------------------------------------------

    @Override
    public void onCreate() {
        super.onCreate();
        history = History.of(this);
        locations = getSystemService(LocationManager.class);
        sensors = getSystemService(SensorManager.class);
        motion = sensors.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        String what = intent == null ? null : intent.getAction();
        if (OFF.equals(what)) prefs(this).edit().putBoolean("on", false).apply();
        try {
            ServiceCompat.startForeground(this, 2, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);
        } catch (RuntimeException e) {  // restarted by Android without the right to use GPS
            Log.w(TAG, "track service", e);
            remind(this);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!isOn(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (running == null) {
            running = this;
            Log.i(TAG, "track service on, motion sensor " + (motion != null));
            try {  // costs nothing: positions that other apps ask for
                locations.requestLocationUpdates(LocationManager.PASSIVE_PROVIDER, 0, 0, passive, Looper.getMainLooper());
            } catch (SecurityException | IllegalArgumentException e) {
                Log.w(TAG, "passive", e);
            }
            if (driving) rest(); else wake("start");
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        if (running == this) {
            running = null;
            locations.removeUpdates(passive);
            rest();
            if (motion != null) sensors.cancelTriggerSensor(moved, motion);
            getSystemService(AlarmManager.class).cancel(check());
            Log.i(TAG, "track service off");
        }
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    private final TriggerEventListener moved = new TriggerEventListener() {
        @Override public void onTrigger(TriggerEvent e) { wake("motion"); }
    };

    private final LocationListener passive = new LocationListener() {
        private Location still;
        @Override public void onLocationChanged(@NonNull Location l) {
            if (awake || l.getAccuracy() > 40) {
                still = null;
                return;
            }
            if (still == null) still = l;
            // A speed alone can be a stale or odd reading, and each wrong guess costs minutes of GPS.
            float gone = l.distanceTo(still);
            if (gone > 100 || (gone > 30 && l.hasSpeed() && l.getSpeed() > 2.5)) wake("passive");
        }
        @Override public void onProviderEnabled(@NonNull String p) { }
        @Override public void onProviderDisabled(@NonNull String p) { }
        @Override public void onStatusChanged(String p, int s, Bundle b) { }
    };

    private double metres() { return trip == null ? 0 : trip.metres; }

    @SuppressLint("MissingPermission")
    private void wake(String why) {
        if (awake || driving || running != this) return;
        try {
            locations.requestLocationUpdates(LocationManager.GPS_PROVIDER, GPS_MS, 0, this, Looper.getMainLooper());
        } catch (SecurityException | IllegalArgumentException e) {  // the permission was taken back
            Log.w(TAG, "auto", e);
            remind(this);
            stopSelf();
            return;
        }
        awake = true;
        last = null;
        trip = history.begin(History.AUTO);
        movedAt = SystemClock.elapsedRealtime();
        lookIn(AutoTrip.LOOK_MS);
        Log.i(TAG, "auto awake: " + why);
    }

    /** Ends the trip, if there is one, and switches GPS off. */
    private void rest() {
        if (awake) {
            awake = false;
            locations.removeUpdates(this);
            History.Trip t = trip;
            trip = null;
            try {
                boolean kept = history.finishAuto(t);
                Log.i(TAG, "auto trip " + Math.round(t.metres) + " m " + (kept ? "saved" : "dropped"));
            } catch (android.database.SQLException e) {
                Log.e(TAG, "history", e);
            }
        }
        if (running != this || driving) return;
        boolean sensor = motion != null && sensors.requestTriggerSensor(moved, motion);
        lookIn(sensor ? LOOK_WITH_SENSOR_MS : LOOK_ALONE_MS);
    }

    private void look() {
        if (!awake) wake("look"); else if (!restIfStill()) lookIn(AutoTrip.limit(metres()));
    }

    private boolean restIfStill() {
        if (!AutoTrip.over(metres(), SystemClock.elapsedRealtime() - movedAt)) return false;
        rest();
        return true;
    }

    /** Indoors no position comes in to count the time by, so an alarm does. */
    private void lookIn(long ms) {
        getSystemService(AlarmManager.class).setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + ms, check());
    }

    private PendingIntent check() {
        return PendingIntent.getBroadcast(this, 1, new Intent(this, Starter.class).setAction(CHECK), PendingIntent.FLAG_IMMUTABLE);
    }

    @Override
    public void onLocationChanged(@NonNull Location l) {
        if (!awake) return;
        long clock = l.getElapsedRealtimeNanos() / 1_000_000;
        double kmh = l.hasSpeed() ? l.getSpeed() * 3.6 : last == null ? 0 : TripMeter.speed(last.getLatitude(), last.getLongitude(), last.getAccuracy(),
                last.getElapsedRealtimeNanos() / 1_000_000, l.getLatitude(), l.getLongitude(), l.getAccuracy(), clock);
        last = l;
        double before = trip.metres;
        try {
            // Street names are looked up when the history is opened: the map is not in memory here.
            history.add(trip, l.getLatitude(), l.getLongitude(), l.getAccuracy(), kmh, System.currentTimeMillis(), clock, (a, b) -> "");
        } catch (android.database.SQLException e) {
            Log.e(TAG, "history", e);
        }
        if (trip.metres > before) movedAt = SystemClock.elapsedRealtime();
        else restIfStill();
    }

    @Override public void onProviderEnabled(@NonNull String provider) { }
    @Override public void onProviderDisabled(@NonNull String provider) { }
    @Override public void onStatusChanged(String provider, int status, Bundle extras) { }  // Android 9 and older still call it

    // ---- Notifications -------------------------------------------------------------

    private static NotificationCompat.Builder note(Context c, String title, String text) {
        c.getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CHANNEL, "Tự ghi đường đi", NotificationManager.IMPORTANCE_LOW));
        Intent open = c.getPackageManager().getLaunchIntentForPackage(c.getPackageName());
        return new NotificationCompat.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_history)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(open == null ? null : PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE));
    }

    private Notification notification() {
        PendingIntent off = PendingIntent.getService(this, 2, new Intent(this, TrackService.class).setAction(OFF), PendingIntent.FLAG_IMMUTABLE);
        return note(this, getString(R.string.app_name) + " tự ghi đường đi", "Chỉ lưu trên máy này").setOngoing(true).setShowWhen(false).addAction(0, "Tắt", off).build();
    }

    private static void remind(Context c) {
        c.getSystemService(NotificationManager.class).notify(3, note(c, c.getString(R.string.app_name) + " đã ngừng tự ghi đường đi", "Mở app để ghi tiếp").setAutoCancel(true).build());
    }
}
