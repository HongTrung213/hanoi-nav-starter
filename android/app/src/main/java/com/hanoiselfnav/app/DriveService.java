package com.hanoiselfnav.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.IBinder;
import android.util.Log;

import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;

/** Keeps GPS, warnings and the trip record going while the screen is off or another app is in front. It only holds the notification Android asks for. */
public final class DriveService extends Service {
    private static final String CHANNEL = "drive";

    /** Call while the app is on screen. */
    static void start(Context c) {
        try {
            c.startService(new Intent(c, DriveService.class));
        } catch (IllegalStateException e) {
            Log.w("HanoiNav", "drive service", e);
        }
    }

    static void stop(Context c) { c.stopService(new Intent(c, DriveService.class)); }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CHANNEL, "Đang lái xe", NotificationManager.IMPORTANCE_LOW));
        Intent open = getPackageManager().getLaunchIntentForPackage(getPackageName());
        Notification n = new NotificationCompat.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_drive)
                .setContentTitle(getString(R.string.app_name) + " đang chạy")
                .setContentText("Đang cảnh báo và ghi chuyến đi trên máy này")
                .setContentIntent(open == null ? null : PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE))
                .setOngoing(true)
                .build();
        try {
            ServiceCompat.startForeground(this, 1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);
            Log.i("HanoiNav", "drive service on");
        } catch (RuntimeException e) {  // no location permission, or a phone maker's own limit: it still works on screen
            Log.w("HanoiNav", "drive service", e);
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    @Override public void onTaskRemoved(Intent root) { stopSelf(); }
    @Override public IBinder onBind(Intent intent) { return null; }
}
