"""Self-test for core/: round trips, failure states, distortions and steganalysis scoring."""
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from core import distortions, metrics, steganalysis as sa, steganography as sg
from core.storage import SAMPLES, Storage, ensure_samples

ok = True


def check(name: str, cond: bool, info: str = "") -> None:
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info else ""))


tmp = Path(tempfile.mkdtemp())
ensure_samples(tmp)
imgs = {k: Image.open(tmp / v["file"]).convert("RGB") for k, v in SAMPLES.items()}
check("samples have the documented sizes", all(imgs[k].size == SAMPLES[k]["size"] for k in imgs))

# 1. round trip text + file for all methods
for m in sg.METHODS:
    key = "k3y!" if m == "prng" else ""
    pk = sg.build_packet(sg.TYPE_TEXT, "Lab_Session_04::AuthToken=9f8a7c2e1b4d héllo".encode())
    st = sg.embed(imgs["gradient"], pk, m, key)
    r = sg.extract(st, m, key)
    check(f"text round trip {m}", r.ok and r.kind == "text" and r.data.decode() == "Lab_Session_04::AuthToken=9f8a7c2e1b4d héllo")
    blob = bytes(range(256)) * 20
    pk = sg.build_packet(sg.TYPE_FILE, blob, "manifest_key.bin")
    st = sg.embed(imgs["texture"], pk, m, key)
    r = sg.extract(st, m, key)
    check(f"file round trip {m}", r.ok and r.kind == "file" and r.data == blob and r.filename == "manifest_key.bin"
          and metrics.sha256(r.data) == metrics.sha256(blob))

# 2. failure states
st = sg.embed(imgs["gradient"], sg.build_packet(sg.TYPE_TEXT, b"secret"), "prng", "right")
r = sg.extract(st, "prng", "wrong")
check("wrong key -> friendly failure", (not r.ok) and r.error == "no_payload" and r.message)
r = sg.extract(imgs["gradient"], "sequential")
check("non-stego image -> friendly failure", not r.ok and r.error == "no_payload")
r = sg.extract(imgs["gradient"], "prng", "")
check("missing key -> friendly failure", not r.ok and r.error == "key_required")
big = sg.build_packet(sg.TYPE_FILE, b"x" * (metrics.capacity_bytes(800, 600, "sequential") + 10), "big.bin")
try:
    sg.embed(imgs["gradient"], big, "sequential")
    check("over capacity blocked", False)
except sg.StegoError as e:
    check("over capacity blocked", "exceeds capacity" in str(e))
tiny = Image.new("RGB", (4, 4))
check("tiny image does not crash", not sg.extract(tiny, "sequential").ok)

# 3. brute force finds method + key
st = sg.embed(imgs["geometric"], sg.build_packet(sg.TYPE_TEXT, b"hunt me"), "prng", "LabSec#2026")
found = None
for m in sg.METHODS:
    for k in (["secret123", "admin2026", "LabSec#2026"] if m == "prng" else [""]):
        r = sg.extract(st, m, k)
        if r.ok:
            found = (m, k)
check("brute force finds prng + LabSec#2026", found == ("prng", "LabSec#2026"), str(found))

# 4. capacity/metrics
check("capacity 800x600 seq", metrics.capacity_bytes(800, 600, "sequential") == 800 * 600 * 3 // 8 - 13)
check("capacity redundant is 1/3", abs(metrics.capacity_bytes(800, 600, "redundant") * 3 - metrics.capacity_bytes(800, 600, "sequential")) < 40)
check("PSNR handles MSE=0", metrics.psnr(0.0) is None and metrics.psnr_label(None).startswith("∞"))
st = sg.embed(imgs["gradient"], sg.build_packet(sg.TYPE_TEXT, b"a" * 40), "sequential")
m_ = metrics.mse(imgs["gradient"], st)
check("MSE/PSNR sane after small embed", 0 < m_ < 0.01 and metrics.psnr(m_) > 60, f"mse={m_:.5f} psnr={metrics.psnr(m_):.1f}")

# 5. BER: JPEG Q75 high for sequential; redundant lower on noise tests
payload = ("Redundancy test payload " * 40).encode()
pkt = sg.build_packet(sg.TYPE_TEXT, payload)
nbits = len(pkt) * 8
bers = {}
for m in sg.METHODS:
    key = "k" if m == "prng" else ""
    st = sg.embed(imgs["texture"], pkt, m, key)
    sent = np.unpackbits(np.frombuffer(pkt, dtype=np.uint8))
    for name, fn in (("jpeg75", lambda i: distortions.jpeg(i, 75)), ("gauss0.3", lambda i: distortions.gaussian(i, 0.3)),
                     ("sp0.5", lambda i: distortions.salt_pepper(i, 0.5))):
        bers[(m, name)] = metrics.ber(sent, sg.extract_bits(fn(st), m, key, nbits))
print({f"{k[0][:3]}:{k[1]}": round(v, 3) for k, v in bers.items()})
check("JPEG Q75: sequential BER is high (>25%)", bers[("sequential", "jpeg75")] > 0.25)
check("Gaussian noise: redundant BER < sequential", bers[("redundant", "gauss0.3")] < bers[("sequential", "gauss0.3")] - 0.05)
check("Salt&pepper: redundant BER < sequential", bers[("redundant", "sp0.5")] < bers[("sequential", "sp0.5")])
check("Redundant is far lower under salt&pepper (<1%)", bers[("redundant", "sp0.5")] < 0.01)

# 6. steganalysis: high-utilisation sequential must clearly beat clean cover
for k, im in imgs.items():
    cap = metrics.capacity_bytes(*im.size, "sequential")
    rng = np.random.default_rng(1)
    pk = sg.build_packet(sg.TYPE_FILE, rng.bytes(int(cap * 0.9)), "full.bin")
    stego = sg.embed(im, pk, "sequential")
    clean_s, stego_s = sa.analyze(im)["score"], sa.analyze(stego)["score"]
    check(f"lab: {k} stego ({stego_s}) > clean ({clean_s}) by 40+", stego_s - clean_s >= 40 and stego_s > 65 and clean_s <= 65,
          f"clean {clean_s} stego {stego_s}")
cmp = sa.compare(imgs["gradient"], stego if False else sg.embed(imgs["gradient"], sg.build_packet(sg.TYPE_TEXT, b"hi"), "sequential"))
check("compare reports lsb-only change", cmp["comparable"] and cmp["lsb_only"])
a = sa.analyze(imgs["gradient"], mode="detailed")
check("detailed mode returns heatmap + bit planes", len(a["heatmap"]) == 8 and set(a["bit_planes"]) == {"R", "G", "B", "All"})
check("chi2 survival sanity", abs(sa.chi2_sf(10, 10) - 0.4405) < 0.001)

# 7. storage
s = Storage(tmp / "t.db")
s.init()
check("demo user seeded", s.user_by_name("demo")["display_name"] == "Maya Lin")
rid, rep = s.log_run(1, "Workbench", "Embed", "a.png", "PSNR dB", 71.9, {"x": 1}, "embed", "Embed Log")
check("run + report logged", s.get_run(1, rid) and s.get_report(1, rep)["payload"]["run_id"] == rid)
check("stats computed from runs", s.stats(1)["embeds"] == 1 and s.stats(1)["avg_psnr"] == 71.9)

print("\nALL CORE TESTS PASSED" if ok else "\nSOME CORE TESTS FAILED")
sys.exit(0 if ok else 1)
