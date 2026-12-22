"""Download the speech engine and the Vietnamese voice that go into the Android app. Safe to run again.

sherpa-onnx (Apache 2.0) reads phonetic symbols aloud with a Piper voice trained on VAIS-1000 (CC BY 4.0).
Both are too big for git, so they are fetched here and checked against known hashes.
"""
from __future__ import annotations

import hashlib
import io
import shutil
import tarfile
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "android" / "app"
RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
AAR = ("v2.0.4/sherpa-onnx-static-link-onnxruntime-2.0.4.aar", "0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087")
VOICE = ("tts-models/vits-piper-vi_VN-vais1000-medium-int8.tar.bz2", "60e8b82a27cfb9bfa527f5789f0879d02ec73a7397659973b937c823c326d5dd")


def fetch(name: str, sha256: str) -> bytes:
    data = urllib.request.urlopen(RELEASES + name, timeout=300).read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"{name} is not the file we expect. Not using it.")
    return data


def main() -> None:
    aar, model = APP / "libs" / "sherpa-onnx.aar", APP / "src" / "main" / "assets" / "voice" / "vi.onnx"
    if not aar.exists():
        aar.parent.mkdir(parents=True, exist_ok=True)
        aar.write_bytes(fetch(*AAR))
    if not model.exists():
        with tarfile.open(fileobj=io.BytesIO(fetch(*VOICE))) as tar:
            member = next(m for m in tar if m.name.endswith(".onnx"))
            source = tar.extractfile(member)
            assert source
            with model.open("wb") as out:
                shutil.copyfileobj(source, out)
    print(f"{aar.name}: {aar.stat().st_size / 1e6:.1f} MB, {model.name}: {model.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
