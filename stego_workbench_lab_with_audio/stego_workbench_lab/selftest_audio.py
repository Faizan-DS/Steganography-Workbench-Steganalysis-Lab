"""Audio self-test: round trip, wrong key, tamper, capacity, quality, hashes."""
import numpy as np
from core import audio
from core.steganography import build_packet, TYPE_TEXT
from core.metrics import sha256

wav = audio.make_test_wav(3.0)
samples, p = audio.read_wav(wav)
msg = "Meet at the library at 5 pm. LabSec#2026".encode()
pkt = build_packet(TYPE_TEXT, msg)
print(f"cover: {p['rate']} Hz, {samples.size} samples, capacity {audio.capacity_bytes(samples.size)} bytes")
for m, k in (("sequential", ""), ("prng", "LabSec#2026")):
    st = audio.embed(wav, pkt, m, k)
    r = audio.extract(st, m, k)
    assert r.ok and r.data == msg, m
    snr = audio.snr_db(wav, st)
    print(f"{m:10s} ok  MSE={audio.mse(wav, st):.4f}  SNR={snr:.2f} dB  "
          f"hash cover={sha256(wav)[:12]} stego={sha256(st)[:12]}  differs={sha256(wav)!=sha256(st)}")
st = audio.embed(wav, pkt, "prng", "LabSec#2026")
bad = audio.extract(st, "prng", "wrong-key")
assert not bad.ok; print("wrong key  ->", bad.error)
s2, pp = audio.read_wav(st); s2 = s2.copy(); s2[:2000] ^= 1
tam = audio.extract(audio.write_wav(s2, pp), "sequential")
print("tampered sequential ->", tam.error)
st = audio.embed(wav, pkt, "sequential")
s3, pp = audio.read_wav(st); s3[200:400] ^= 1
print("tampered body       ->", audio.extract(audio.write_wav(s3, pp), "sequential").error)
assert not audio.extract(wav, "sequential").ok
try:
    audio.embed(wav, b"x" * 100000, "sequential"); raise SystemExit("capacity check failed")
except Exception as e:
    print("over capacity ->", e)
print("AUDIO SELFTEST PASSED")
