package com.hanoiselfnav.app;

import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;

import java.util.Locale;

/**
 * Hands a trip to a ride app. The rider checks the price and books there: none of these companies
 * offers a public booking API. Grab's link format is not documented by Grab, so the address is also copied.
 */
final class RideApps {
    static final String[] NAMES = {"Green SM (Xanh SM)", "Grab", "be"};
    private static final String[] PACKAGES = {"com.gsm.customer", "com.grabtaxi.passenger", "xyz.be.customer"};

    private RideApps() {}

    /** @return what to tell the rider */
    static String open(Context context, int app, String name, String detail, double lat, double lon) {
        String address = detail.isEmpty() ? name : name + ", " + detail;
        ((ClipboardManager) context.getSystemService(Context.CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("Điểm đến", address));
        Intent launch = context.getPackageManager().getLaunchIntentForPackage(PACKAGES[app]);
        if (launch == null) {
            try {
                context.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=" + PACKAGES[app])));
            } catch (ActivityNotFoundException e) {
                return "Máy chưa cài " + NAMES[app];
            }
            return "Máy chưa cài " + NAMES[app] + ", đang mở trang tải";
        }
        if (app == 1) {
            Uri trip = Uri.parse(String.format(Locale.ROOT, "grab://open?screenType=BOOKING&dropOffLatitude=%.6f&dropOffLongitude=%.6f&dropOffKeywords=%s",
                    lat, lon, Uri.encode(address)));
            try {
                context.startActivity(new Intent(Intent.ACTION_VIEW, trip).setPackage(PACKAGES[app]));
                return "Kiểm tra điểm đến và giá trong Grab. Nếu trống, dán địa chỉ đã sao chép.";
            } catch (ActivityNotFoundException e) {
                // An app version without this link: open it normally.
            }
        }
        context.startActivity(launch);
        return "Đã sao chép điểm đến. Dán vào ô \"Bạn muốn đi đâu\" trong " + NAMES[app] + ".";
    }
}
