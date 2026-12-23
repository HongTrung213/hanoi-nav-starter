package com.hanoiselfnav.app;

import android.content.Context;
import android.util.Log;

import androidx.annotation.NonNull;

import org.maplibre.android.MapLibre;
import org.maplibre.android.module.http.HttpRequestUtil;
import org.maplibre.android.offline.OfflineManager;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.List;
import java.util.zip.GZIPInputStream;

import okhttp3.Interceptor;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Protocol;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * Hands MapLibre its tiles from pack/hanoi.tiles, read in place inside the APK. MapLibre can only open a tile archive that is a file of its
 * own, so the style asks for https://pack.invalid/layer/zoom/x/y and this answers before anything reaches the network.
 */
final class Tiles implements Interceptor {
    /** Layer 0 is the vector map, layer 1 the ground heights. Written by scripts/pack_tiles.py. */
    private static final int HEAD = 12, ROW = 20;
    private static boolean attached;

    private final ByteBuffer all;
    private final int count;

    private Tiles(ByteBuffer all) throws IOException {
        this.all = all.order(ByteOrder.LITTLE_ENDIAN);
        byte[] magic = new byte[8];
        all.duplicate().get(magic);
        if (!"HTIL0001".equals(new String(magic, java.nio.charset.StandardCharsets.US_ASCII))) throw new IOException("Unknown tile pack");
        count = all.getInt(8);
    }

    static synchronized void attach(Context context) {
        if (attached) return;
        try {
            HttpRequestUtil.setOkHttpClient(new OkHttpClient.Builder().addInterceptor(new Tiles(Pack.map(context, "hanoi.tiles"))).build());
            MapLibre.setConnected(true);  // or it would hold back every request while the phone is offline
            OfflineManager.getInstance(context).setMaximumAmbientCacheSize(0, null);  // no second copy of the tiles on the phone
            attached = true;
        } catch (IOException e) {
            Log.e("HanoiNav", "tiles", e);
        }
    }

    @NonNull
    @Override
    public Response intercept(@NonNull Chain chain) throws IOException {
        List<String> path = chain.request().url().pathSegments();
        byte[] body = path.size() == 4 && chain.request().url().host().equals("pack.invalid")
                ? find(number(path.get(0)) << 28 | number(path.get(1)), number(path.get(2)), number(path.get(3))) : null;
        return new Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1).code(body == null ? 404 : 200).message(body == null ? "No tile" : "OK")
                .header("Cache-Control", "max-age=31536000")
                .body(ResponseBody.create(body == null ? new byte[0] : body, MediaType.get("application/octet-stream"))).build();
    }

    private static int number(String s) { return Integer.parseInt(s); }

    private byte[] find(int a, int x, int y) throws IOException {
        int lo = 0, hi = count - 1;
        while (lo <= hi) {
            int mid = (lo + hi) >>> 1, at = HEAD + mid * ROW;
            int d = Integer.compare(all.getInt(at), a);
            if (d == 0) d = Integer.compare(all.getInt(at + 4), x);
            if (d == 0) d = Integer.compare(all.getInt(at + 8), y);
            if (d == 0) {
                byte[] data = new byte[all.getInt(at + 16)];
                ByteBuffer part = all.duplicate();
                part.position(all.getInt(at + 12));
                part.get(data);
                boolean zipped = data.length > 2 && data[0] == 0x1f && data[1] == (byte) 0x8b;
                return zipped ? Pack.read(new GZIPInputStream(new ByteArrayInputStream(data))) : data;
            }
            if (d < 0) lo = mid + 1; else hi = mid - 1;
        }
        return null;
    }
}
