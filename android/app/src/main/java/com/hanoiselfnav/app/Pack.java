package com.hanoiselfnav.app;

import android.content.Context;
import android.content.res.AssetFileDescriptor;

import com.hanoiselfnav.nav.RoadGraph;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;

/** The offline data shipped inside the APK. Roads and map tiles are read where they are. Only the place database is copied out: SQLite needs a file. */
final class Pack {
    interface Progress { void at(int percent); }

    final RoadGraph graph;
    final Places places;
    private final Context context;

    private Pack(Context context, File places) throws IOException {
        this.context = context;
        graph = new RoadGraph(map(context, "hanoi.nav"));
        this.places = new Places(places);
    }

    /** An uncompressed file of the APK as memory. Pages are read when they are touched. */
    static ByteBuffer map(Context context, String file) throws IOException {
        try (AssetFileDescriptor fd = context.getAssets().openFd("pack/" + file); FileInputStream in = new FileInputStream(fd.getFileDescriptor())) {
            return in.getChannel().map(FileChannel.MapMode.READ_ONLY, fd.getStartOffset(), fd.getLength());
        }
    }

    String style(boolean dark) throws IOException {
        return new String(read(context.getAssets().open(dark ? "pack/style-dark.json" : "pack/style-light.json")), StandardCharsets.UTF_8);
    }

    private static Pack opened;

    /** One copy per app run: Android can restart the screen while the first one is still unpacking. */
    static synchronized Pack open(Context context, Progress progress) throws Exception {
        if (opened != null) return opened;
        String build = new JSONObject(new String(read(context.getAssets().open("pack/pack.json")), StandardCharsets.UTF_8)).getString("build");
        File file = new File(context.getFilesDir(), "places-" + build + ".db");
        if (!file.exists()) {
            // Also clears the full copies that versions up to 0.16 made.
            File[] old = context.getFilesDir().listFiles((d, name) -> name.startsWith("pack-") || name.startsWith("places-"));
            if (old != null) for (File f : old) delete(f);
            File part = new File(context.getFilesDir(), "places-new");
            byte[] buffer = new byte[1 << 16];
            try (InputStream in = context.getAssets().open("pack/places.db"); OutputStream out = new FileOutputStream(part)) {
                long done = 0, total = Math.max(1, in.available());
                for (int n; (n = in.read(buffer)) > 0; ) {
                    out.write(buffer, 0, n);
                    done += n;
                    progress.at((int) (100 * done / total));
                }
            }
            if (!part.renameTo(file)) throw new IOException("Không ghi được dữ liệu");
        }
        return opened = new Pack(context, file);
    }

    private static void delete(File f) {
        File[] inside = f.listFiles();
        if (inside != null) for (File x : inside) delete(x);
        //noinspection ResultOfMethodCallIgnored
        f.delete();
    }

    static byte[] read(InputStream in) throws IOException {
        try (InputStream source = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            for (int n; (n = source.read(buffer)) > 0; ) out.write(buffer, 0, n);
            return out.toByteArray();
        }
    }
}
