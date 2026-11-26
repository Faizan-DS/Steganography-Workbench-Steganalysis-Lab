# Steganography Workbench and Steganalysis Lab

A localhost-only, fully offline teaching tool. Hide text or files inside PNG/JPEG images, stress-test how well the hidden data survives, and scan images for signs of LSB embedding.

Stack: Python 3.10+, Flask, Pillow, NumPy. No CDN, no web fonts, no external requests.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. On first boot the app creates `storage/history.db`, the `uploads/` and `outputs/` folders and three sample images in `static/samples/`, and seeds the demo user:

| Username | Password | Display name |
|---|---|---|
| `demo` | `demo123` | Maya Lin |

"Quick Demo Login" on the login page signs in as this user. You can also register your own account.

## Run the tests

```bash
python selftest_audio.py     # WAV round trip, wrong key, tamper, capacity, SNR, hashes
python selftest_core.py      # algorithms: round trips, failure states, brute force, BER, lab scoring
python test_backend.py       # 70+ HTTP/DB checks through the Flask test client
```

The browser end-to-end checks used during development drive a real Chromium with Playwright. Playwright is a dev-only tool and is not required to run the app.

## 5-minute demo script

1. **Login** (0:00): click Quick Demo Login. Splash and login both show the status of the local services.
2. **Embed** (0:30): Workbench → Embed. Pick *Smooth Gradient*, type a message, choose *Key-Randomized PRNG*, set the passkey `LabSec#2026`, click Embed. Read the PSNR and MSE, drag the compare slider, then open the report from the toast.
3. **Extract** (1:30): "Send to Extract". Enter a wrong key first and read the friendly failure. Then enter the right key and see the exact message.
4. **Brute force** (2:00): switch Extract to Brute-force, keep the default wordlist, run. The attempt log shows the scheme and key being found.
5. **Stress-test** (2:45): Workbench → Robustness Stress-Test, use the *High-Texture* or *Gradient* cover, run the default matrix. JPEG Q=75 pushes Sequential LSB to about 50% BER. Redundant is clearly lower under Gaussian noise and salt-and-pepper.
6. **Lab** (3:30): Steganalysis Lab → pick the stego image you made, enable "Compare clean vs stego", run Detailed Analysis. Read the three evidence cards, the bit-plane and the heatmap. Save to History.
7. **Dashboard** (4:30): Metrics, History (Table/Timeline, View details), Reports, then export JSON or CSV. Switch the theme in Profile and Settings.

## Algorithms

**Packet.** `"STGL"(4) | type(1: 0 text, 1 file) | length(4) | CRC32(4) | body`. For files the body is `name_len(1) | name | data`. The 13-byte header lets extraction fail safely (wrong key or no payload) instead of returning garbage.

**Methods**

- *Sequential LSB*: replaces the lowest bit of each RGB byte in order. Capacity `W·H·3/8 − 13` bytes.
- *Key-randomized PRNG LSB*: positions come from `random.Random(int(SHA256(key)))`, a prefix-stable unique-position generator. Same capacity.
- *Redundant / majority vote*: each bit is stored three times, a third of the image apart, and read back with a 2-of-3 vote. Capacity is one third.

**Metrics.** MSE, PSNR (shown as "∞ (identical)" when MSE is 0), BER and SHA-256.

**Distortions.** JPEG quality, resize down/up, Gaussian noise (σ in gray levels, default 0.3), salt-and-pepper (%), crop (top rows zeroed, %).

## Audio (WAV) hiding

Open **Audio** in the top menu. The cover is a 16-bit PCM WAV (up to 10 MB) or the built-in 3-second sample tone. The same `STGL` packet and CRC32 check are written into the lowest bit of the samples, either sequentially or in key-randomized positions. Capacity is `samples/8 - 13` bytes. Quality is shown as MSE and SNR (dB), with SHA-256 of the cover and stego files. Extraction with a wrong key or on a modified file fails safely. Test with `python selftest_audio.py`.

## Steganalysis score

Three checks, each producing a 0–1 sub-score:

| Check | Weight | What it measures |
|---|---|---|
| LSB entropy and bit-balance | 0.25 | Fraction of 2048-bit blocks of the LSB plane that look random |
| Chi-square pair-of-values | 0.25 | Whether counts of 2k and 2k+1 are equalized, taking the maximum p-value over prefix fractions |
| Noise residual and pixel difference | 0.50 | LSB noise energy, measured only in smooth regions where natural LSBs should be quiet |

The score is the weighted mean, renormalized over the checks you enable. **Low < 35, Moderate 35–65, High > 65.** Detailed mode adds an 8×8 heatmap. The Lab also shows bit-plane images (R/G/B/All) and per-channel bit distributions.

## Security notes

Passwords are hashed with werkzeug. Session auth with a login-required decorator and a 30-minute inactivity timeout. CSRF token on every state-changing request. Uploads: PNG/JPEG only, max 5 MB, verified by Pillow, secure filenames, files served only to their owner. All SQL is parameterized. Errors show friendly messages, never stack traces. The server binds to 127.0.0.1 only.

## Limitations

- Detection is statistical, not proof. Clean high-texture images can score Moderate (the bundled texture sample scores about 50), and very small payloads (< 1%) may not be flagged.
- LSB hiding is fragile. JPEG at Q=75 destroys Sequential and PRNG payloads (about 50% BER) and the redundant scheme only helps against mild noise.
- Embedding always writes PNG output. A JPEG cover is decoded and re-saved losslessly.
- "Crop" zeroes the top rows instead of changing the image size, so bit positions stay aligned.
- Plans on the Guides page are a demo. No payment is taken.
- The Deep Learning CNN check is shown as "coming soon" and does nothing.
- Single-process development server. Not meant for the internet.
