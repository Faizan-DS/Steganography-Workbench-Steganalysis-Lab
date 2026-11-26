"""Statistical steganalysis for spatial-domain LSB embedding.

Score = 0.25 * entropy/bit-balance + 0.25 * chi-square PoV + 0.50 * noise residual (each 0..1),
re-normalised over the checks that were enabled, then scaled to 0-100.
Risk: Low < 35, Moderate 35-65, High > 65.
"""
from __future__ import annotations

import base64
import io
import math

import numpy as np
from PIL import Image

WEIGHTS = {"entropy": 0.25, "chi": 0.25, "residual": 0.50}
RISK_THRESHOLDS = (35, 65)
BLOCK_BITS = 2048


def risk_label(score: float) -> str:
    """Map a 0-100 score to Low / Moderate / High."""
    low, high = RISK_THRESHOLDS
    return "Low" if score < low else ("Moderate" if score <= high else "High")


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return float(min(max(x, lo), hi))


def _entropy(p: float) -> float:
    if p <= 0 or p >= 1:
        return 0.0
    return float(-(p * math.log2(p) + (1 - p) * math.log2(1 - p)))


def _gammaincc(a: float, x: float) -> float:
    """Regularised upper incomplete gamma Q(a, x) (series / continued fraction)."""
    if x <= 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(500):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-12:
                break
        return 1.0 - s * math.exp(-x + a * math.log(x) - gln)
    b = x + 1 - a
    c, d = 1e300, 1.0 / b
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(stat: float, df: int) -> float:
    """Survival function of the chi-square distribution."""
    return _clip(_gammaincc(df / 2.0, stat / 2.0))


def _pov(values: np.ndarray) -> tuple[float, float, int]:
    """Chi-square pair-of-values statistic. Returns (stat, p_value, df)."""
    hist = np.bincount(values, minlength=256).astype(np.float64)
    even, odd = hist[0::2], hist[1::2]
    exp = (even + odd) / 2.0
    keep = exp >= 5
    df = int(keep.sum()) - 1
    if df < 1:
        return 0.0, 0.0, 0
    stat = float((((even - exp) ** 2)[keep] / exp[keep]).sum())
    return stat, chi2_sf(stat, df), df


def _check_entropy(arr: np.ndarray) -> dict:
    lsb = (arr & 1).reshape(-1)
    p1 = float(lsb.mean())
    h = _entropy(p1)
    a = arr & 1
    agree = (float((a[:, 1:] == a[:, :-1]).mean()) + float((a[1:] == a[:-1]).mean())) / 2
    n = (lsb.size // BLOCK_BITS) * BLOCK_BITS
    blocks = lsb[:n].reshape(-1, BLOCK_BITS)
    means = blocks.mean(axis=1)
    agr = (blocks[:, 1:] == blocks[:, :-1]).mean(axis=1)
    random_like = (np.abs(means - 0.5) < 0.04) & (np.abs(agr - 0.5) < 0.05)
    frac = float(random_like.mean()) if len(random_like) else 0.0
    score = _clip(frac / 0.6)
    flagged = score >= 0.6
    return {
        "key": "entropy", "name": "LSB Entropy and Bit-Balance", "score": score,
        "status": "Flagged" if flagged else ("Moderate" if score >= 0.3 else "Clear"),
        "headline": f"{h:.3f} bits",
        "detail": (f"LSB parity {p1 * 100:.1f}% / {(1 - p1) * 100:.1f}%. {frac * 100:.0f}% of 2048-bit blocks look "
                   "random. Natural images keep structure in their lowest bit; random insertion removes it."),
        "metrics": {"entropy_bits": h, "ones_fraction": p1, "neighbor_agreement": agree, "random_block_fraction": frac},
    }


def _check_chi(arr: np.ndarray) -> dict:
    flat = arr.reshape(-1)
    best = (0.0, 0.0, 0)
    for frac in (0.05, 0.1, 0.25, 0.5, 1.0):
        n = max(int(flat.size * frac), 1024)
        stat, p, df = _pov(flat[:n])
        if df and p >= best[1]:
            best = (stat, p, df)
    stat, p, df = best
    score = _clip(p / 0.05)
    return {
        "key": "chi", "name": "Chi-Square Pair-of-Values", "score": score,
        "status": "Flagged" if score >= 0.6 else ("Moderate" if score >= 0.3 else "Clear"),
        "headline": f"p = {p:.3f}" if p >= 0.001 else "p < 0.001",
        "detail": (f"χ² = {stat:.1f} on {df} degrees of freedom. A high p-value means adjacent value pairs "
                   "(2k, 2k+1) are statistically equalised, which is what LSB embedding produces."),
        "metrics": {"chi2": stat, "p_value": p, "df": df},
    }


def _residual(gray: np.ndarray) -> np.ndarray:
    pad = np.pad(gray, 1, mode="edge")
    h, w = gray.shape
    blur = sum(pad[i:i + h, j:j + w] for i in range(3) for j in range(3)) / 9.0
    return gray - blur


def _check_residual(arr: np.ndarray) -> dict:
    full = arr.astype(np.float64).mean(axis=2)
    cleared = (arr & 0xFE).astype(np.float64).mean(axis=2)
    r_full, r_clr = _residual(full), _residual(cleared)
    smooth = np.abs(r_clr) < 1.5  # judge LSB noise only where the image itself is smooth (edges hide it)
    if smooth.sum() < 1000:
        v_full = v_clr = diff = 0.0
    else:
        v_full, v_clr = float(np.mean(r_full[smooth] ** 2)), float(np.mean(r_clr[smooth] ** 2))
        diff = v_full - v_clr
    rel = diff / v_clr if v_clr > 1e-9 else float("inf")
    score = _clip(diff / 0.05)
    pct = f"+{rel * 100:.1f}%" if math.isfinite(rel) and rel < 100 else ">+10000%"
    return {
        "key": "residual", "name": "Noise Residual & Pixel Diff Variance", "score": score,
        "status": "Flagged" if score >= 0.6 else ("Moderate" if score >= 0.3 else "Clear"),
        "headline": f"{pct} residual energy" if diff > 0 else "No LSB noise energy",
        "detail": ("High-frequency residual energy contributed by the lowest bit plane in smooth regions, measured "
                   "against the same image with that plane cleared. Random LSB insertion adds a fixed amount of noise."),
        "metrics": {"residual_var": v_full, "residual_var_cleared": v_clr, "lsb_noise_energy": diff,
                    "smooth_pixel_fraction": float(smooth.mean())},
    }


def _png_b64(a: np.ndarray, max_w: int = 640) -> str:
    im = Image.fromarray(a)
    if im.width > max_w:
        im = im.resize((max_w, max(int(im.height * max_w / im.width), 1)), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def bit_planes(arr: np.ndarray) -> dict[str, str]:
    """LSB plane images for R, G, B and combined RGB."""
    lsb = (arr & 1).astype(np.uint8) * 255
    return {"R": _png_b64(lsb[:, :, 0]), "G": _png_b64(lsb[:, :, 1]), "B": _png_b64(lsb[:, :, 2]), "All": _png_b64(lsb)}


def distribution(arr: np.ndarray) -> list[dict]:
    """Bit-0 / bit-1 frequency (percent) of the LSB plane per channel."""
    out = []
    for i, name in enumerate(("Red Channel", "Green Channel", "Blue Channel")):
        ones = float((arr[:, :, i] & 1).mean()) * 100
        out.append({"channel": name, "bit0": round(100 - ones, 2), "bit1": round(ones, 2)})
    return out


def _heatmap(arr: np.ndarray, grid: int = 8) -> list[list[float]]:
    """Per-region share of random-looking LSB blocks (detailed mode)."""
    h, w = arr.shape[:2]
    cells = []
    for gy in range(grid):
        row = []
        for gx in range(grid):
            blk = arr[gy * h // grid:(gy + 1) * h // grid, gx * w // grid:(gx + 1) * w // grid] & 1
            m = float(blk.mean())
            agree = float((blk[:, 1:] == blk[:, :-1]).mean())
            row.append(round(_clip(1 - abs(m - 0.5) / 0.1) * _clip(1 - abs(agree - 0.5) / 0.1), 3))
        cells.append(row)
    return cells


def analyze(img: Image.Image, checks: tuple[str, ...] = ("entropy", "chi", "residual"), mode: str = "steganalysis") -> dict:
    """Run the enabled checks and return score, risk, check cards, bit-plane images and distribution."""
    arr = np.asarray(img.convert("RGB"), dtype=np.uint8)
    fns = {"entropy": _check_entropy, "chi": _check_chi, "residual": _check_residual}
    chosen = [k for k in fns if k in checks] or list(fns)
    results = [fns[k](arr) for k in chosen]
    wsum = sum(WEIGHTS[r["key"]] for r in results)
    score = 100.0 * sum(WEIGHTS[r["key"]] * r["score"] for r in results) / wsum
    for r in results:
        r["weight"] = round(WEIGHTS[r["key"]] / wsum, 3)
    out = {
        "score": round(score, 1), "risk": risk_label(score), "mode": mode, "checks": results,
        "size": [img.width, img.height], "weights": WEIGHTS, "thresholds": list(RISK_THRESHOLDS),
        "distribution": distribution(arr), "bit_planes": bit_planes(arr),
    }
    if mode == "detailed":
        out["heatmap"] = _heatmap(arr)
    return out


def compare(clean: Image.Image, suspect: Image.Image) -> dict:
    """Pixel-level difference between a clean reference and a suspect image."""
    if clean.size != suspect.size:
        return {"comparable": False, "message": "Reference and suspect images have different dimensions."}
    a = np.asarray(clean.convert("RGB"), dtype=np.int16)
    b = np.asarray(suspect.convert("RGB"), dtype=np.int16)
    d = np.abs(a - b)
    return {
        "comparable": True,
        "changed_pixel_pct": round(float((d.sum(axis=2) > 0).mean()) * 100, 2),
        "max_abs_diff": int(d.max()),
        "lsb_only": bool(d.max() <= 1),
        "mean_abs_diff": round(float(d.mean()), 4),
    }
