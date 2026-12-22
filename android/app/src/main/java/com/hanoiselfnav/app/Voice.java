package com.hanoiselfnav.app;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.speech.tts.TextToSpeech;

import java.util.List;
import java.util.Locale;

/** Spoken warnings with the phone's own Vietnamese voice. Falls back to a beep when none is installed. */
final class Voice {
    interface Ready { void result(boolean vietnamese); }

    private final TextToSpeech tts;
    private ToneGenerator tone;
    private boolean ok;
    boolean muted;

    Voice(Context context, Ready ready) {
        try {
            tone = new ToneGenerator(AudioManager.STREAM_MUSIC, 70);
        } catch (RuntimeException e) {
            tone = null;  // some devices run out of audio tracks
        }
        TextToSpeech[] self = new TextToSpeech[1];
        self[0] = new TextToSpeech(context.getApplicationContext(), status -> {
            if (status == TextToSpeech.SUCCESS && self[0] != null) {
                ok = self[0].setLanguage(new Locale("vi", "VN")) >= TextToSpeech.LANG_AVAILABLE;
                self[0].setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
                self[0].setSpeechRate(1.1f);
            }
            ready.result(ok);
        });
        tts = self[0];
    }

    void say(List<String> lines) {
        if (muted || lines.isEmpty()) return;
        if (!ok) {
            beep();
            return;
        }
        for (String s : lines) tts.speak(s, TextToSpeech.QUEUE_ADD, null, s);
    }

    void beep() {
        if (!muted && tone != null) tone.startTone(ToneGenerator.TONE_PROP_BEEP2, 200);
    }

    void quiet() { tts.stop(); }

    void close() {
        tts.shutdown();
        if (tone != null) tone.release();
    }
}
