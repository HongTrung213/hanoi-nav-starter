#!/usr/bin/env bash
# Builds rust/navcore for the phone into android/app/src/main/jniLibs. Needs Rust and the Android NDK (ANDROID_NDK_HOME).
set -euo pipefail
cd "$(dirname "$0")/../rust/navcore"
BIN=$(ls -d "$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*/bin)
OUT=../../android/app/src/main/jniLibs
rustup target add aarch64-linux-android armv7-linux-androideabi x86_64-linux-android
while read -r target clang abi; do
  VAR=$(echo "$target" | tr 'a-z-' 'A-Z_')
  # 16 KB pages: required by newer phones.
  env "CARGO_TARGET_${VAR}_LINKER=$BIN/${clang}26-clang" "CARGO_TARGET_${VAR}_RUSTFLAGS=-C link-arg=-Wl,-z,max-page-size=16384" \
    cargo build --release --target "$target"
  mkdir -p "$OUT/$abi" && cp "target/$target/release/libnavcore.so" "$OUT/$abi/"
done <<'T'
aarch64-linux-android aarch64-linux-android arm64-v8a
armv7-linux-androideabi armv7a-linux-androideabi armeabi-v7a
x86_64-linux-android x86_64-linux-android x86_64
T
ls -la "$OUT"/*
