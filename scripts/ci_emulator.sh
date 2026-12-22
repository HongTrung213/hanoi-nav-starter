#!/usr/bin/env bash
# Start an Android emulator on a GitHub runner and wait until it is ready. Log: emulator.log
set -euo pipefail
IMAGE="system-images;android-34;google_apis;x86_64"
export ANDROID_AVD_HOME="$HOME/.android/avd"
mkdir -p "$ANDROID_AVD_HOME"
TOOLS="$ANDROID_HOME/cmdline-tools/latest/bin"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
"$TOOLS/sdkmanager" "$IMAGE" emulator platform-tools < /dev/null | tr "\r" "\n" | tail -1
echo no | "$TOOLS/avdmanager" create avd --force -n phone -k "$IMAGE" -d pixel_6
C="$ANDROID_AVD_HOME/phone.avd/config.ini"
sed -i '/^disk.dataPartition.size/d;/^hw.ramSize/d' "$C"
printf 'disk.dataPartition.size=3072M\nhw.ramSize=3072\n' >> "$C"
nohup "$ANDROID_HOME/emulator/emulator" -avd phone -no-window -no-audio -no-boot-anim -no-snapshot -gpu swiftshader_indirect > emulator.log 2>&1 &
for _ in $(seq 1 120); do
  if [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; then
    for s in window_animation_scale transition_animation_scale animator_duration_scale; do adb shell settings put global $s 0; done
    adb shell settings put global hide_error_dialogs 1  # "System UI is not responding" on a slow runner
    adb shell wm size 720x1600 && adb shell wm density 280  # fewer pixels: the runner draws the map without a GPU
    echo "emulator ready"; exit 0
  fi
  pgrep -f "avd phone" > /dev/null || { echo "emulator stopped"; tail -30 emulator.log; exit 1; }
  sleep 3
done
echo "emulator did not boot"; tail -30 emulator.log; exit 1
