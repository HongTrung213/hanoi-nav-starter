"""Write how every Vietnamese syllable (and every odd word in a road name) sounds, for the built-in voice.

The voice model reads phonetic symbols, not letters. eSpeak NG works them out here, once, so the app itself
needs only this table. Needs: pip install espeakng-loader. Run again when the map has new road names.
"""
from __future__ import annotations

import ctypes
import re
import sys
import unicodedata
from pathlib import Path

import espeakng_loader
import psycopg

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "android" / "app" / "src" / "main" / "assets" / "voice" / "syllables.txt"
ONSETS = " b c ch d đ g gh gi h k kh l m n ng ngh nh p ph q r s t th tr v x".split(" ")
RIMES = ("a ac ach ai am an ang anh ao ap at au ay ăc ăm ăn ăng ăp ăt âc âm ân âng âp ât âu ây e ec em en eng eo ep et ê êch êm ên ênh êp êt êu "
         "i ia ich iêc iêm iên iêng iêp iêt iêu im in inh ip it iu o oa oac oach oai oam oan oang oanh oao oat oay oăc oăm oăn oăng oăt oc oe oen oeo oet "
         "oi om on ong ooc oong op ot ô ôc ôi ôm ôn ông ôp ôt ơ ơi ơm ơn ơp ơt u ua uân uâng uât uây uc uê uêch uênh ui um un ung uơ up ut uy uya uych uyên uyêt uynh uyt uyu "
         "uôc uôi uôm uôn uông uôt ư ưa ưc ưi ưng ươc ươi ươm ươn ương ươp ươt ươu ưt ưu y yê yên yêm yêt yêu yêng ynh ych yt ua uai uan uang uanh uac uach uat uau uay uăn uăng uăc uăt ue uet ui uit").split()
TONES = ["", "\u0300", "\u0301", "\u0303", "\u0309", "\u0323"]
STOP = re.compile(r"(c|ch|p|t)$")


class Espeak:
    def __init__(self) -> None:
        self.lib = ctypes.CDLL(espeakng_loader.get_library_path())
        self.lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
        if self.lib.espeak_SetVoiceByName(b"vi"):
            raise SystemExit("eSpeak has no Vietnamese")
        self.lib.espeak_TextToPhonemes.restype = ctypes.c_char_p

    def __call__(self, word: str) -> str:
        p, out = ctypes.c_char_p(word.encode()), []
        while p.value:
            out.append((self.lib.espeak_TextToPhonemes(ctypes.byref(p), 1, 2) or b"").decode())
        return unicodedata.normalize("NFD", re.sub(r"\([a-z-]+\)", "", " ".join(out)).strip())


def spellings(rime: str, tone: str):
    """The tone mark goes on one vowel. Both habits exist for oa, oe, uy: hòa and hoà."""
    vowels = [i for i, ch in enumerate(rime) if ch in "aăâeêioôơuưy"]
    marked = [i for i in vowels if rime[i] in "ăâêôơư"]
    if not tone:
        yield rime
        return
    if marked:
        spots = [marked[-1]]
    elif len(vowels) == 1:
        spots = vowels
    elif len(vowels) == 3:
        spots = [vowels[1]]
    else:
        spots = vowels[:2]
    for i in spots:
        yield unicodedata.normalize("NFC", rime[:i + 1] + tone + rime[i + 1:])


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    speak, words = Espeak(), set()
    for onset in ONSETS:
        for rime in RIMES:
            for tone in TONES:
                if STOP.search(rime) and tone not in ("\u0301", "\u0323"):
                    continue
                words.update(onset + s for s in spellings(rime, tone))
    names = []
    for database in ("hanoi_nav", "south_nav"):  # one table serves both editions of the app
        with psycopg.connect(f"postgresql://nav:navpass@127.0.0.1:5432/{database}") as conn:
            names += [r[0] for r in conn.execute("SELECT DISTINCT name FROM road_segment WHERE name IS NOT NULL UNION "
                                                 "SELECT DISTINCT tags->>'destination' FROM road_segment WHERE tags ? 'destination'")]
    road_words = {w for n in names for w in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", n).lower())}
    odd = road_words - words
    print(f"{len(words)} syllables, {len(odd)} other words in {len(names)} road names: {sorted(odd)[:40]}")
    symbols = {line.rsplit(" ", 1)[0] for line in (OUT.parent / "tokens.txt").read_text(encoding="utf-8").splitlines()}
    rows = []
    for w in sorted(words | odd | set("abcdefghijklmnopqrstuvwxyz")):
        ipa = "".join(c for c in speak(w) if c in symbols).strip()
        if ipa:
            rows.append(f"{w}\t{ipa}")
    OUT.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(rows)} rows, {OUT.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
