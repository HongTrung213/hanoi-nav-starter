package com.hanoiselfnav.app;

import android.content.Context;
import android.content.res.AssetManager;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.media.ToneGenerator;
import android.speech.tts.TextToSpeech;
import android.util.Log;

import com.hanoiselfnav.nav.Speech;
import com.k2fsa.sherpa.onnx.GenerationConfig;
import com.k2fsa.sherpa.onnx.OfflineTts;
import com.k2fsa.sherpa.onnx.OfflineTtsConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.text.Normalizer;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Spoken guidance with a Vietnamese voice that ships inside the app, so it works on phones with no Vietnamese
 * speech engine and with no internet. If it cannot start, the phone's own voice is used, and then a beep.
 */
final class Voice {
    interface Ready { void result(boolean vietnamese); }

    private static final String TAG = "HanoiNav";
    private static final long STALE_MS = 7000;  // a turn announced this late would only confuse
    private static final AudioAttributes SPEECH = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();

    private static final class Line {
        final String text;
        final long born = android.os.SystemClock.elapsedRealtime();
        Line(String text) { this.text = text; }
    }

    private final Context context;
    private final Ready ready;
    private final AudioManager audio;
    private final AudioFocusRequest focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(SPEECH).build();
    private final ArrayDeque<Line> queue = new ArrayDeque<>();
    private final Map<String, float[]> spoken = new LinkedHashMap<String, float[]>(32, 0.75f, true) {
        @Override protected boolean removeEldestEntry(Map.Entry<String, float[]> e) { return size() > 24; }
    };
    // Kept for as long as the app runs: loading takes a moment, and Android restarts the screen on every rotation.
    private static final Map<String, String> sounds = new HashMap<>();
    private static OfflineTts engine;
    private final Thread worker = new Thread(this::run, "voice");
    private ToneGenerator tone;
    private volatile TextToSpeech phone;
    private volatile boolean closed, starting = true, builtIn, phoneOk;
    private volatile int silenced;
    volatile boolean muted;

    Voice(Context context, Ready ready) {
        this.context = context.getApplicationContext();
        this.ready = ready;
        audio = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
        try {
            tone = new ToneGenerator(AudioManager.STREAM_MUSIC, 70);
        } catch (RuntimeException e) {
            tone = null;  // some devices run out of audio tracks
        }
        worker.start();
    }

    void say(List<String> lines) {
        if (muted || lines.isEmpty()) return;
        if (builtIn || starting) {
            synchronized (queue) {
                while (queue.size() > 2) queue.removeFirst();
                for (String s : lines) queue.add(new Line(s));
                queue.notifyAll();
            }
        } else if (phoneOk) {
            for (String s : lines) phone.speak(s, TextToSpeech.QUEUE_ADD, null, s);
        } else {
            beep();
        }
    }

    void beep() {
        if (!muted && tone != null) tone.startTone(ToneGenerator.TONE_PROP_BEEP2, 200);
    }

    void quiet() {
        synchronized (queue) {
            queue.clear();
            silenced++;
        }
        if (phone != null) phone.stop();
    }

    void close() {
        closed = true;
        quiet();
        worker.interrupt();
        if (phone != null) phone.shutdown();
        if (tone != null) tone.release();
    }

    // ---- The built-in voice, all on its own thread ----------------------------

    private void run() {
        OfflineTts tts;
        AudioTrack track = null;
        try {
            long t = System.nanoTime();
            tts = engine(context.getAssets());
            int rate = tts.sampleRate();
            track = new AudioTrack.Builder().setAudioAttributes(SPEECH)
                    .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_FLOAT).setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setBufferSizeInBytes(Math.max(rate * 2, AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_FLOAT)))
                    .setTransferMode(AudioTrack.MODE_STREAM).build();
            builtIn = true;
            starting = false;
            Log.i(TAG, "voice ready in " + (System.nanoTime() - t) / 1_000_000 + " ms");
            ready.result(true);
            while (!closed) speakNext(tts, track, rate);
        } catch (InterruptedException e) {
            Log.i(TAG, "voice closed");
        } catch (Throwable e) {  // a missing native library is an Error, not an Exception
            Log.e(TAG, "voice", e);
            builtIn = false;
            starting = false;
            if (!closed) usePhoneVoice();
        } finally {
            audio.abandonAudioFocusRequest(focus);
            if (track != null) track.release();
        }
    }

    private static synchronized OfflineTts engine(AssetManager assets) throws IOException {
        if (engine != null) return engine;
        try (BufferedReader in = new BufferedReader(new InputStreamReader(assets.open("voice/syllables.txt"), StandardCharsets.UTF_8))) {
            for (String row; (row = in.readLine()) != null; ) {
                int tab = row.indexOf('\t');
                if (tab > 0) sounds.put(row.substring(0, tab), row.substring(tab + 1));
            }
        }
        OfflineTtsVitsModelConfig vits = new OfflineTtsVitsModelConfig();
        vits.setModel("voice/vi.onnx");
        vits.setTokens("voice/tokens.txt");
        vits.setNoiseScale(0.5f);
        vits.setNoiseScaleW(0.333f);
        OfflineTtsModelConfig model = new OfflineTtsModelConfig();
        model.setVits(vits);
        model.setNumThreads(2);
        OfflineTtsConfig config = new OfflineTtsConfig();
        config.setModel(model);
        return engine = new OfflineTts(assets, config);
    }

    private void speakNext(OfflineTts tts, AudioTrack track, int rate) throws InterruptedException {
        Line line;
        int turn;
        synchronized (queue) {
            while (queue.isEmpty()) queue.wait();
            line = queue.removeFirst();
            turn = silenced;
        }
        if (muted || android.os.SystemClock.elapsedRealtime() - line.born > STALE_MS) return;
        float[] wave = spoken.get(line.text);
        if (wave == null) {
            long t = System.nanoTime();
            wave = synthesize(tts, line.text);
            if (wave.length == 0) return;
            spoken.put(line.text, wave);
            Log.i(TAG, String.format(Locale.ROOT, "voice made %.1f s in %d ms", wave.length / (float) rate, (System.nanoTime() - t) / 1_000_000));
        }
        audio.requestAudioFocus(focus);
        track.play();
        // A short lead-in: Bluetooth headsets swallow the first moment after silence.
        if (track.write(new float[rate / 6], 0, rate / 6, AudioTrack.WRITE_BLOCKING) < 0) throw new IllegalStateException("audio track");
        for (int i = 0; i < wave.length && turn == silenced && !muted; ) {
            int n = track.write(wave, i, Math.min(rate / 8, wave.length - i), AudioTrack.WRITE_BLOCKING);
            if (n < 0) throw new IllegalStateException("audio track " + n);
            i += n;
        }
        if (turn != silenced || muted) {
            track.pause();
            track.flush();
        } else {
            track.stop();  // plays what is left in the buffer
        }
        boolean more;
        synchronized (queue) {
            more = !queue.isEmpty();
        }
        if (!more) {
            if (turn == silenced) Thread.sleep(400);
            audio.abandonAudioFocusRequest(focus);
        }
    }

    private float[] synthesize(OfflineTts tts, String text) {
        StringBuilder b = new StringBuilder();
        for (String w : Speech.words(text)) {
            String s = w.equals(",") ? "," : sounds.get(w);
            if (s == null) {
                Log.w(TAG, "no sound for " + w);
                continue;
            }
            if (b.length() > 0 && !s.equals(",")) b.append(' ');
            b.append(s);
        }
        if (b.length() == 0) return new float[0];
        GenerationConfig how = new GenerationConfig();
        how.setSpeed(0.95f);
        how.setPhonemeCodepoints(new int[][]{Normalizer.normalize(b.append('.'), Normalizer.Form.NFD).codePoints().toArray()});
        float[] wave;
        synchronized (Voice.class) {
            wave = tts.generateWithConfig("", how).getSamples();
        }
        float peak = 0.05f;
        for (float x : wave) peak = Math.max(peak, Math.abs(x));
        for (int i = 0; i < wave.length; i++) wave[i] *= 0.95f / peak;
        return wave;
    }

    private void usePhoneVoice() {
        phone = new TextToSpeech(context, status -> {
            TextToSpeech t = phone;
            if (status == TextToSpeech.SUCCESS && t != null) {
                phoneOk = t.setLanguage(new Locale("vi", "VN")) >= TextToSpeech.LANG_AVAILABLE;
                t.setAudioAttributes(SPEECH);
                t.setSpeechRate(1.1f);
            }
            ready.result(phoneOk);
        });
    }
}
