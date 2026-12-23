package com.hanoiselfnav.app;

import android.content.Context;

import com.hanoiselfnav.nav.RoadGraph;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/** The offline data shipped inside the APK, copied to files/ on first start because it is read by file path. */
final class Pack {
    interface Progress { void at(int percent); }

    private static final String[] FILES = {"hanoi.nav", "hanoi.mbtiles", "dem.mbtiles", "places.db", "style-light.json", "style-dark.json"};

    final RoadGraph graph;
    final Places places;
    private final File dir;

    private Pack(File dir) throws IOException {
        graph = new RoadGraph(new File(dir, "hanoi.nav"));
        places = new Places(new File(dir, "places.db"));
        this.dir = dir;
    }

    String style(boolean dark) throws IOException {
        return new String(read(new java.io.FileInputStream(new File(dir, dark ? "style-dark.json" : "style-light.json"))), StandardCharsets.UTF_8)
                .replace("{pack}", dir.getAbsolutePath());
    }

    private static Pack opened;

    /** One copy per app run: Android can restart the screen while the first one is still unpacking. */
    static synchronized Pack open(Context context, Progress progress) throws Exception {
        if (opened != null) return opened;
        String build = new JSONObject(new String(read(context.getAssets().open("pack/pack.json")), StandardCharsets.UTF_8)).getString("build");
        File dir = new File(context.getFilesDir(), "pack-" + build);
        if (!new File(dir, "done").exists()) {
            File[] old = context.getFilesDir().listFiles((d, name) -> name.startsWith("pack-"));
            if (old != null) for (File f : old) delete(f);
            if (!dir.mkdirs()) throw new IOException("Không tạo được thư mục dữ liệu");
            long done = 0, total = 0;
            for (String f : FILES) total += size(context, f);
            byte[] buffer = new byte[1 << 16];
            for (String f : FILES) {
                try (InputStream in = context.getAssets().open("pack/" + f); OutputStream out = new FileOutputStream(new File(dir, f))) {
                    for (int n; (n = in.read(buffer)) > 0; ) {
                        out.write(buffer, 0, n);
                        done += n;
                        progress.at((int) (100 * done / Math.max(1, total)));
                    }
                }
            }
            if (!new File(dir, "done").createNewFile()) throw new IOException("Không ghi được dữ liệu");
        }
        return opened = new Pack(dir);
    }

    private static long size(Context context, String file) throws IOException {
        try (InputStream in = context.getAssets().open("pack/" + file)) {
            return in.available();
        }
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
