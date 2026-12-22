package com.hanoiselfnav.app;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class NavApiClient {
    public interface Callback {
        void onSuccess(JSONObject json);
        void onError(String message);
    }

    private final ExecutorService executor = Executors.newSingleThreadExecutor();

    public void health(String baseUrl, Callback callback) {
        request("GET", normalize(baseUrl) + "/health", null, callback);
    }

    public void startSession(String baseUrl, double originLat, double originLon,
                             double destLat, double destLon, String mode, Callback callback) {
        try {
            JSONObject origin = new JSONObject().put("lat", originLat).put("lon", originLon);
            JSONObject destination = new JSONObject().put("lat", destLat).put("lon", destLon);
            JSONObject body = new JSONObject()
                    .put("origin", origin)
                    .put("destination", destination)
                    .put("mode", mode)
                    .put("language", "vi-VN");
            request("POST", normalize(baseUrl) + "/api/navigation/session/start", body, callback);
        } catch (Exception e) {
            callback.onError(e.toString());
        }
    }

    public void search(String baseUrl, String query, double lat, double lon, Callback callback) {
        try {
            request("GET", normalize(baseUrl) + "/api/search?q=" + URLEncoder.encode(query, "UTF-8")
                    + "&lat=" + lat + "&lon=" + lon, null, callback);
        } catch (Exception e) {
            callback.onError(e.toString());
        }
    }

    public void updateLocation(String baseUrl, String sessionId,
                               double lat, double lon, double speedKmh,
                               double bearing, double accuracyM, long timestampMs,
                               Callback callback) {
        try {
            JSONObject body = new JSONObject()
                    .put("lat", lat)
                    .put("lon", lon)
                    .put("speed_kmh", Math.max(0.0, speedKmh))
                    .put("bearing", normalizeBearing(bearing))
                    .put("accuracy_m", Math.max(0.0, accuracyM))
                    .put("timestamp_ms", timestampMs);
            request("POST", normalize(baseUrl) + "/api/navigation/session/" + sessionId + "/location", body, callback);
        } catch (Exception e) {
            callback.onError(e.toString());
        }
    }

    public void stopSession(String baseUrl, String sessionId, Callback callback) {
        request("DELETE", normalize(baseUrl) + "/api/navigation/session/" + sessionId, null, callback);
    }

    private void request(String method, String urlString, JSONObject body, Callback callback) {
        executor.execute(() -> {
            HttpURLConnection conn = null;
            try {
                URL url = new URL(urlString);
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod(method);
                conn.setConnectTimeout(5000);
                conn.setReadTimeout(20000);
                conn.setRequestProperty("Accept", "application/json");
                if (body != null) {
                    byte[] payload = body.toString().getBytes(StandardCharsets.UTF_8);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                    conn.setFixedLengthStreamingMode(payload.length);
                    try (OutputStream out = conn.getOutputStream()) {
                        out.write(payload);
                    }
                }
                int code = conn.getResponseCode();
                InputStream stream = code >= 200 && code < 300 ? conn.getInputStream() : conn.getErrorStream();
                String text = readAll(stream);
                if (code < 200 || code >= 300) {
                    callback.onError("HTTP " + code + ": " + text);
                    return;
                }
                callback.onSuccess(text.isEmpty() ? new JSONObject() : new JSONObject(text));
            } catch (Exception e) {
                callback.onError(e.getClass().getSimpleName() + ": " + e.getMessage());
            } finally {
                if (conn != null) conn.disconnect();
            }
        });
    }

    private static String readAll(InputStream input) throws Exception {
        if (input == null) return "";
        StringBuilder sb = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) sb.append(line);
        }
        return sb.toString();
    }

    static String normalize(String baseUrl) {
        String s = baseUrl == null ? "" : baseUrl.trim();
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s;
    }

    private static double normalizeBearing(double bearing) {
        double b = bearing % 360.0;
        if (b < 0) b += 360.0;
        return b;
    }
}
